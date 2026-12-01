"""Audit recordings, split ORIGINALS, then augment training originals only.

No learned generator, pretrained weights, or external inference service.
See ../MODEL_REPORT.md for the released data preparation and evaluation.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np

from common import PROCESSED, preview_grid, save_jsonl_gz
from airscribe_ml.classes import CLASSES
from airscribe_ml.preprocess import prepare, rasterize, sequence_features, resample_arclength
from airscribe_ml.templates import fit_unit_box


def fingerprint(points):
    a = np.asarray(points, dtype=float).copy()
    a[:, 2] -= a[0, 2]
    return hashlib.sha256(np.round(a, 6).tobytes()).hexdigest()[:24]


def read_originals(files):
    records, seen, rejected = [], {}, []
    for path in files:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
        samples = doc.get("samples", []) if isinstance(doc, dict) else doc
        if not isinstance(samples, list):
            raise ValueError(f"{path}: expected a list of samples")
        for index, s in enumerate(samples):
            try:
                if s.get("label") not in CLASSES:
                    raise ValueError("missing or unsupported human label")
                a = np.asarray(s["points"], dtype=float)
                if a.ndim != 2 or a.shape[1] != 3 or not np.isfinite(a).all():
                    raise ValueError("points must be finite [x,y,t] triples")
                if len(a) < 10 or np.any(np.diff(a[:, 2]) <= 0):
                    raise ValueError("too short or non-increasing timestamps")
                aspect = float(s.get("aspect", s.get("frame_aspect", 16 / 9)))
                if not 0.2 <= aspect <= 5:
                    raise ValueError("invalid frame aspect")
                identity = fingerprint(a)
                if identity in seen:
                    if seen[identity] != s["label"]:
                        raise RuntimeError(f"Conflicting labels for identical recording {identity}")
                    raise ValueError("duplicate recording")
                seen[identity] = s["label"]
                clean = prepare(a, aspect=aspect, from_webcam=True)
                participant = str(s.get("participant", "UNKNOWN")).strip().upper() or "UNKNOWN"
                records.append(dict(id=identity, parent_id=identity, label=s["label"],
                    points=clean.tolist(), source="own", participant=participant,
                    created=s.get("created", ""), hand=s.get("hand", "unknown"),
                    source_file=path.name, source_index=index, synthetic=False))
            except (KeyError, ValueError, TypeError) as e:
                rejected.append(dict(file=path.name, index=index, reason=str(e)))
    if not records:
        raise ValueError("No valid originals")
    return records, rejected


def split_originals(records, seed, allow_within_person=False):
    people = sorted({s["participant"] for s in records})
    rng = np.random.default_rng(seed)
    if len(people) >= 3 and "UNKNOWN" not in people:
        # Assignment uses labels/group counts only, never model outcomes.
        observed_classes = {s["label"] for s in records}
        participant_counts = Counter(s["participant"] for s in records)
        # One-record visitors do not constitute useful evaluation participants.
        eligible = {p for p in people if participant_counts[p] >= 10}
        best = None
        for _ in range(500):
            order = rng.permutation(people).tolist()
            n_hold = max(1, round(len(people) * .15))
            test, val = set(order[:n_hold]), set(order[n_hold:2*n_hold])
            if len(eligible) >= 2*n_hold and not (test | val) <= eligible:
                continue
            splits = {k: [] for k in ("train", "val", "test")}
            for s in records:
                key = "test" if s["participant"] in test else "val" if s["participant"] in val else "train"
                splits[key].append(s)
            missing = sum(len(observed_classes - {s["label"] for s in v}) for v in splits.values())
            # Prefer approximately 70/15/15 rows as well as disjoint people;
            # otherwise two tiny participants could form an unhelpful test set.
            imbalance = sum(abs(len(splits[k])/len(records)-fraction)
                            for k, fraction in (("train",.7),("val",.15),("test",.15)))
            score = (missing, imbalance)
            if best is None or score < best[0]:
                best = score, splits
        splits, strategy = best[1], "participant-held-out"
    else:
        if not allow_within_person:
            raise ValueError("Fewer than 3 known participant IDs. Use --allow-within-person explicitly for a limited demo split.")
        splits = {k: [] for k in ("train", "val", "test")}
        # Chronological blocks WITHIN each class, not augmented siblings.
        for label in CLASSES:
            rows = sorted([s for s in records if s["label"] == label],
                          key=lambda s: (s["created"] or "", s["source_file"], s["source_index"]))
            if len(rows) < 5:
                raise ValueError(f"Need at least 5 real originals for {label}; found {len(rows)}")
            n = max(1, round(len(rows) * .15))
            splits["train"].extend(rows[:-2*n])
            splits["val"].extend(rows[-2*n:-n])
            splits["test"].extend(rows[-n:])
        strategy = "within-person chronological blocks per class; NOT unseen-person evaluation"
    if {s["label"] for s in records} - {s["label"] for s in splits["train"]}:
        raise ValueError("Training split lacks a class; collect more data or specify a different seed")
    return splits, strategy


def augment(points, rng):
    a = np.asarray(points, dtype=float)
    xy = a[:, :2] - a[:, :2].mean(0)
    angle = float(rng.uniform(-6, 6))
    theta = np.deg2rad(angle)
    scale = rng.uniform(.92, 1.08, 2)
    rot = np.array([[np.cos(theta), -np.sin(theta)], [np.sin(theta), np.cos(theta)]])
    xy = (xy * scale) @ rot.T
    extent = max(float(np.ptp(xy, axis=0).max()), 1e-6)
    # Bound added noise by the parent's observed sampling step, so dense/slow
    # recordings do not acquire artificial high-frequency zigzags.
    typical_step = float(np.median(np.linalg.norm(np.diff(xy, axis=0), axis=1))) / extent
    jitter_cap = min(.004, max(.0001, typical_step * .20))
    jitter = float(rng.uniform(jitter_cap * .25, jitter_cap))
    xy += rng.normal(0, jitter * extent, xy.shape)
    # Smooth positive interval multipliers preserve order and monotonic time.
    knots = rng.uniform(.85, 1.15, 5)
    dt = np.diff(a[:, 2])
    warp = np.interp(np.linspace(0, 1, len(dt)), np.linspace(0, 1, 5), knots)
    duration_scale = float(rng.uniform(.8, 1.2))
    t = np.r_[0., np.cumsum(dt * warp * duration_scale)]
    result = np.column_stack([xy, t])
    # Small sampling variations; keep endpoints and never reorder/crop strokes.
    keep = rng.random(len(result)) > .03
    keep[0] = keep[-1] = True
    if keep.sum() >= 10:
        result = result[keep]
    result = prepare(result, from_webcam=False)
    return result, dict(rotation_deg=angle, scale=scale.tolist(), jitter_fraction=jitter,
                        time_knots=knots.tolist(), duration_scale=duration_scale)


def fidelity(parent, child):
    """Conservative per-parent engineering gates, not clinical validation."""
    a, b = np.asarray(parent, float), np.asarray(child, float)
    if not np.isfinite(b).all() or len(b) < 10 or np.any(np.diff(b[:, 2]) <= 0):
        return False, {"reason": "invalid timing/coordinates"}
    ax = resample_arclength(fit_unit_box(a[:, :2]), 128)
    bx = resample_arclength(fit_unit_box(b[:, :2]), 128)
    length_a = np.linalg.norm(np.diff(a[:, :2], axis=0), axis=1).sum()
    length_b = np.linalg.norm(np.diff(b[:, :2], axis=0), axis=1).sum()
    result = dict(ordered_shape_rmse=float(np.sqrt(np.mean(np.sum((ax-bx)**2, axis=1)))),
                  path_length_ratio=float(length_b/max(length_a, 1e-12)),
                  duration_ratio=float((b[-1,2]-b[0,2])/max(a[-1,2]-a[0,2], 1e-12)))
    # Ordered comparison preserves stroke order; rotation/reflection/permutation
    # cannot hide behind an unordered point-cloud match.
    ok = (result["ordered_shape_rmse"] <= .15 and
          .85 <= result["path_length_ratio"] <= 1.20 and
          .65 <= result["duration_ratio"] <= 1.40)
    return bool(ok), result


def distribution_audit(originals, generated):
    def features(s):
        a = np.asarray(s["points"])
        xy = fit_unit_box(a[:,:2])
        length = np.linalg.norm(np.diff(xy, axis=0), axis=1).sum()
        return [float((a[-1,2]-a[0,2])/1000), float(length),
                float(np.linalg.norm(xy[-1]-xy[0])/max(length,1e-12))]
    report = {}
    for label in CLASSES:
        groups = [[features(s) for s in rows if s["label"] == label] for rows in (originals, generated)]
        report[label] = {}
        for name, values in zip(("real_training", "derived_training"), groups):
            report[label][name] = {metric:dict(zip(("p05","median","p95"),
                np.quantile(np.asarray(values)[:,i], [.05,.5,.95]).tolist()))
                for i,metric in enumerate(("duration_seconds","normalized_path_length","straightness"))} if values else {}
    return report


def write_bundle(files, out, seed=42, variants=12, allow_within_person=False, other_supplement=None):
    if (out / "manifest.json").exists():
        raise ValueError("Dataset version already exists; choose a new --out directory")
    records, rejected = read_originals(files)
    splits, strategy = split_originals(records, seed, allow_within_person)
    supplement = []
    if other_supplement:
        candidates, supplement_rejected = read_originals(other_supplement)
        rejected += supplement_rejected
        supplement = [s for s in candidates if s["label"] == "other"]
        if not supplement:
            raise ValueError("Supplement has no human-labelled 'other' recordings")
        existing_ids = {s["id"] for s in records}
        if existing_ids & {s["id"] for s in supplement}:
            raise ValueError("Supplement overlaps primary recordings")
        # Legacy unknown movements are training-only. Their participant identity
        # may not correspond to server IDs; no unseen-user claim is made for them.
        supplement = [{**s, "source": "legacy_other_train_only"} for s in supplement]
        splits["train"].extend(supplement)
    if set(CLASSES) - {s["label"] for s in splits["train"]}:
        raise ValueError("Training lacks a class. Supply labelled other examples with --other-supplement.")
    out.mkdir(parents=True, exist_ok=True)
    train = list(splits["train"])
    rng = np.random.default_rng(seed)
    rejected_variants, missing_variants = 0, []
    for s in splits["train"]:
        for j in range(variants):
            for attempt in range(50):
                a, params = augment(s["points"], rng)
                accepted, metrics = fidelity(s["points"], a)
                if accepted:
                    train.append({**s, "id": f"{s['id']}-aug-{j:03d}", "points": a.tolist(),
                                  "source": "own_augmented", "synthetic": True,
                                  "augmentation": params, "fidelity": metrics})
                    break
                rejected_variants += 1
            else:
                missing_variants.append(dict(parent_id=s["id"], variant=j))
    all_splits = {"train": train, "val": splits["val"], "test": splits["test"]}
    ids = {k: {s["parent_id"] for s in v} for k, v in all_splits.items()}
    assert not (ids["train"] & ids["val"] or ids["train"] & ids["test"] or ids["val"] & ids["test"])
    if strategy == "participant-held-out":
        groups = {k:{s["participant"] for s in rows} for k,rows in all_splits.items()}
        assert not (groups["train"] & groups["val"] or groups["train"] & groups["test"] or groups["val"] & groups["test"])
    audit = dict(rejected_candidates=rejected_variants, unfilled_variants=missing_variants,
        thresholds=dict(ordered_shape_rmse_max=.15, path_length_ratio=[.85,1.20], duration_ratio=[.65,1.40]),
        distributions=distribution_audit(splits["train"], [s for s in train if s["synthetic"]]),
        scope="Training originals and their derivatives only. No test statistics used. Engineering checks do not establish clinical realism.")
    (out / "augmentation_audit.json").write_text(json.dumps(audit, indent=2))
    for key, rows in all_splits.items():
        save_jsonl_gz(rows, out / f"{key}.jsonl.gz")
        images = np.stack([rasterize(np.asarray(s["points"]))[None] for s in rows])
        seq = np.stack([sequence_features(np.asarray(s["points"])) for s in rows])
        assert np.isfinite(images).all() and np.isfinite(seq).all()
        np.savez_compressed(out / f"{key}.npz", image=images, sequence=seq,
            label=np.array([CLASSES.index(s["label"]) for s in rows], dtype=np.int64),
            parent_id=np.array([s["parent_id"] for s in rows]),
            synthetic=np.array([s["synthetic"] for s in rows]))
    preview = []
    for label in CLASSES:
        original = next(s for s in splits["train"] if s["label"] == label)
        preview += [original] + [s for s in train if s["parent_id"] == original["id"] and s["synthetic"]][:5]
    preview_grid([rasterize(np.asarray(s["points"])) for s in preview],
                 [s["label"] for s in preview], out / "augmentation_preview.png", per_class=6)
    manifest = dict(version=3, seed=seed, variants_per_original=variants, strategy=strategy,
        augmentation_quality=dict(rejected_candidates=rejected_variants, unfilled=len(missing_variants), audit_file="augmentation_audit.json"),
        classes=CLASSES, input_files=[dict(name=p.name, sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in files],
        originals=len(records), rejected=rejected, participants=dict(Counter(s["participant"] for s in records)),
        train_only_supplement=dict(count=len(supplement), label="other", files=[dict(name=p.name,
            sha256=hashlib.sha256(p.read_bytes()).hexdigest()) for p in (other_supplement or [])]),
        splits={k: dict(count=len(v), originals=sum(not s["synthetic"] for s in v),
                       classes=dict(Counter(s["label"] for s in v)), parent_ids=sorted(ids[k]),
                       participants=sorted({s["participant"] for s in v})) for k,v in all_splits.items()},
        limitations=["Augmented variants are not independent participants.",
                      "Only original, unaugmented recordings are evaluated.",
                      "Coordinates cannot train an image-based hand tracker."])
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in manifest.items() if k not in ("splits", "rejected")}, indent=2))
    return manifest


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, default=PROCESSED / "recorded_augmented")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--variants", type=int, default=12)
    ap.add_argument("--allow-within-person", action="store_true")
    ap.add_argument("--other-supplement", nargs="+", type=Path,
                    help="Legacy exports: only labelled other movements are used, in training only")
    args = ap.parse_args()
    if args.variants < 0:
        ap.error("--variants must be nonnegative")
    write_bundle(args.files, args.out, args.seed, args.variants, args.allow_within_person, args.other_supplement)
