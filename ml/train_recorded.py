"""Bounded, reproducible training on an audited augmentation bundle.

Trains from random weights. Test data is opened ONLY with --evaluate-test,
after selecting a final checkpoint using validation results.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import random
import time
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.utils.data import DataLoader, TensorDataset, WeightedRandomSampler

from airscribe_ml.classes import CLASSES
from airscribe_ml.model import AirScribeNet, count_params
from train import device_auto, plot_history
from airscribe_ml.training_augmentation import augment_training_images, STROKE_CONFIG
from airscribe_ml.optim import make_optimizer


def dataset(path, real_only=False):
    with np.load(path, allow_pickle=False) as d:
        keep = ~d["synthetic"] if real_only else np.ones(len(d["label"]), dtype=bool)
        image, sequence, label = d["image"][keep], d["sequence"][keep], d["label"][keep]
    if not len(label) or not np.isfinite(image).all() or not np.isfinite(sequence).all():
        raise ValueError(f"Empty or nonfinite inputs: {path}")
    assert image.shape[1:] == (1, 64, 64) and sequence.shape[1:] == (64, 6)
    assert label.min() >= 0 and label.max() < len(CLASSES)
    return TensorDataset(torch.from_numpy(image), torch.from_numpy(sequence), torch.from_numpy(label))


@torch.no_grad()
def evaluate(model, loader, device):
    model.eval()
    confusion = np.zeros((len(CLASSES), len(CLASSES)), dtype=int)
    loss_sum, n = 0., 0
    for image, sequence, y in loader:
        logits = model(image.to(device), sequence.to(device))
        if not torch.isfinite(logits).all():
            raise ValueError("Nonfinite predictions")
        loss_sum += nn.functional.cross_entropy(logits, y.to(device)).item() * len(y)
        pred = logits.argmax(1).cpu().numpy()
        np.add.at(confusion, (y.numpy(), pred), 1)
        n += len(y)
    tp = confusion.diagonal()
    precision = tp / np.maximum(confusion.sum(0), 1)
    recall = tp / np.maximum(confusion.sum(1), 1)
    f1 = 2 * tp / np.maximum(confusion.sum(0) + confusion.sum(1), 1)
    present = confusion.sum(1) > 0
    return dict(n=n, loss=loss_sum/n, accuracy=float(tp.sum()/n),
                macro_f1=float(f1[present].mean()), confusion=confusion.tolist(),
                per_class={c:dict(precision=float(precision[i]), recall=float(recall[i]),
                                  f1=float(f1[i]), support=int(confusion[i].sum())) for i,c in enumerate(CLASSES)})


def grouped_evaluation(model, tensors, metadata_path, device, batch):
    with gzip.open(metadata_path, "rt") as f:
        rows = [json.loads(line) for line in f]
    if len(rows) != len(tensors):
        raise ValueError("Metadata/tensor row count mismatch")
    report = {}
    for person in sorted({s["participant"] for s in rows}):
        indices = torch.tensor([i for i,s in enumerate(rows) if s["participant"] == person])
        subset = TensorDataset(*(x[indices] for x in tensors.tensors))
        result = evaluate(model, DataLoader(subset, batch_size=batch), device)
        report[person] = {k:result[k] for k in ("n", "accuracy", "macro_f1")}
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("data/processed/recorded_augmented"))
    ap.add_argument("--out", type=Path, default=Path("runs/recorded_fusion"))
    ap.add_argument("--mode", choices=["cnn", "gru", "fusion", "spatial", "spatial_fusion", "geometry", "residual_spatial"], default="fusion")
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--batch", type=int, default=32)
    ap.add_argument("--steps", type=int, default=25)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--patience", type=int, default=10)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--real-only", action="store_true")
    ap.add_argument("--evaluate-test", action="store_true")
    ap.add_argument("--image-augmentation", choices=["none", "stroke"], default="none")
    ap.add_argument("--tie-break-loss", action="store_true", help="At equal validation macro-F1, retain the lower validation cross-entropy checkpoint")
    ap.add_argument("--init-cnn",type=Path,help="External-only pretrained spatial CNN branch")
    ap.add_argument("--cnn-lr-scale",type=float,default=1.0)
    args = ap.parse_args()
    if args.cnn_lr_scale!=1 and not args.init_cnn:raise ValueError('Lower CNN rate requires external initialization')
    if args.image_augmentation != "none" and args.mode not in ("cnn", "spatial"):
        raise ValueError("Image-only augmentation requires a single image branch")
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    random.seed(args.seed)
    device = device_auto()
    manifest_path = args.data / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.evaluate_test:
        ck = torch.load(args.out / "best.pt", map_location=device, weights_only=False)
        if ck["dataset_sha256"] != manifest_hash:
            raise ValueError("Checkpoint and dataset manifest do not match")
        model = AirScribeNet(ck["mode"]).to(device)
        model.load_state_dict(ck["model"])
        test = dataset(args.data / "test.npz", real_only=True)
        metrics = evaluate(model, DataLoader(test, batch_size=args.batch), device)
        metrics["per_participant"] = grouped_evaluation(model, test, args.data / "test.jsonl.gz", device, args.batch)
        metrics["mean_participant_accuracy"] = float(np.mean([r["accuracy"] for r in metrics["per_participant"].values()]))
        metrics["unsupported_evaluation_classes"] = [c for c,r in metrics["per_class"].items() if r["support"] == 0]
        metrics.update(evaluated_on=manifest["strategy"], dataset_sha256=manifest_hash,
                       checkpoint_sha256=hashlib.sha256((args.out / "best.pt").read_bytes()).hexdigest())
        (args.out / "test_metrics.json").write_text(json.dumps(metrics, indent=2))
        print(json.dumps(metrics, indent=2))
        return
    if (args.out / "best.pt").exists():
        raise ValueError("Output already contains a checkpoint; choose a fresh --out to preserve experiments")
    train = dataset(args.data / "train.npz", args.real_only)
    val = dataset(args.data / "val.npz", real_only=True)
    labels = train.tensors[2].numpy()
    counts = np.bincount(labels, minlength=len(CLASSES))
    weights = torch.as_tensor(1 / counts[labels], dtype=torch.double)
    sampler = WeightedRandomSampler(weights, args.steps * args.batch, replacement=True)
    loader = DataLoader(train, batch_size=args.batch, sampler=sampler, num_workers=0)
    val_loader = DataLoader(val, batch_size=args.batch, num_workers=0)
    model = AirScribeNet(args.mode).to(device)
    init_hash = None
    if args.init_cnn:
        if args.mode != 'spatial': raise ValueError('External transfer requires spatial mode')
        initial = torch.load(args.init_cnn,map_location=device,weights_only=False)
        model.cnn.load_state_dict({k[4:]:v for k,v in initial['model'].items() if k.startswith('cnn.')},strict=True)
        init_hash=hashlib.sha256(args.init_cnn.read_bytes()).hexdigest()
    optimizer = make_optimizer(model,args.cnn_lr_scale)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-5)
    criterion = nn.CrossEntropyLoss(label_smoothing=.03)
    print(f"device={device} torch={torch.__version__} params={count_params(model):,} train={len(train)} val={len(val)}", flush=True)
    print(f"evaluation scope: {manifest['strategy']}", flush=True)
    history, best, stale = [], -1., 0
    best_loss = float("inf")
    for epoch in range(1, args.epochs + 1):
        model.train()
        t0, total, correct, n = time.perf_counter(), 0., 0, 0
        for image, seq, y in loader:
            image, seq, y = image.to(device), seq.to(device), y.to(device)
            optimizer.zero_grad(set_to_none=True)
            logits = model(augment_training_images(image, args.image_augmentation), seq)
            loss = criterion(logits, y)
            if not torch.isfinite(loss):
                raise ValueError("Nonfinite training loss")
            loss.backward()
            if epoch == 1 and n == 0:
                gradients = [p.grad for p in model.parameters() if p.requires_grad]
                if any(g is None or not torch.isfinite(g).all() for g in gradients):
                    raise ValueError("Missing/nonfinite trainable gradients")
            nn.utils.clip_grad_norm_(model.parameters(), 5.)
            optimizer.step()
            total += loss.item() * len(y)
            correct += (logits.argmax(1) == y).sum().item()
            n += len(y)
        metrics = evaluate(model, val_loader, device)
        scheduler.step()
        row = dict(epoch=epoch, train_loss=total/n, train_acc=correct/n,
                   val_loss=metrics["loss"], val_acc=metrics["accuracy"], val_f1=metrics["macro_f1"],
                   seconds=round(time.perf_counter()-t0, 2))
        history.append(row)
        print(json.dumps(row), flush=True)
        improves = metrics["macro_f1"] > best
        if args.tie_break_loss and metrics["macro_f1"] == best and metrics["loss"] < best_loss:
            improves = True
        if improves:
            best, stale = metrics["macro_f1"], 0
            best_loss = metrics["loss"]
            ck = dict(model=model.state_dict(), mode=args.mode, classes=CLASSES, epoch=epoch,
                      val=metrics, dataset_sha256=manifest_hash, split_strategy=manifest["strategy"],
                      args={k:str(v) if isinstance(v, Path) else v for k,v in vars(args).items()},
                      test_people=manifest["splits"]["test"].get("participants", []),
                      val_people=manifest["splits"]["val"].get("participants", []), initialized_from=str(args.init_cnn) if args.init_cnn else "random weights", init_cnn_sha256=init_hash,
                      augmentation_config=STROKE_CONFIG if args.image_augmentation=="stroke" else None)
            torch.save(ck, args.out / "best.pt")
        else:
            stale += 1
        with (args.out / "history.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(row))
            writer.writeheader()
            writer.writerows(history)
        if stale >= args.patience:
            break
    ck = torch.load(args.out / "best.pt", map_location=device, weights_only=False)
    reloaded = AirScribeNet(ck["mode"]).to(device)
    reloaded.load_state_dict(ck["model"])
    final = evaluate(reloaded, val_loader, device)
    final["per_participant"] = grouped_evaluation(reloaded, val, args.data / "val.jsonl.gz", device, args.batch)
    assert abs(final["macro_f1"] - best) < 1e-9
    (args.out / "validation_metrics.json").write_text(json.dumps(final, indent=2))
    (args.out / "summary.json").write_text(json.dumps(dict(best_val_f1=best, epochs=len(history),
        params=count_params(model), device=str(device), torch=torch.__version__, dataset_sha256=manifest_hash,
        split_strategy=manifest["strategy"], real_only=args.real_only, checkpoint_reload_verified=True), indent=2))
    plot_history(history, args.out / "curves.png", args.out.name)
    print(f"DONE: best validation macro-F1={best:.4f}; checkpoint reload verified; test unopened", flush=True)


if __name__ == "__main__":
    main()
