"""Verify real ONNX inference, API auth, saved sessions and persistence.

Uses an isolated temporary SQLite database, not the user's session history.
"""
import json
import argparse
import os
from pathlib import Path
import sys
import tempfile
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "ml"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", type=Path, default=ROOT / "ml/models/recorded_augmented")
    parser.add_argument("--data", type=Path, default=ROOT / "ml/data/processed/recorded_augmented")
    parser.add_argument("--out", type=Path, default=ROOT / "ml/runs/recorded_augmented/integration_check.json")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="airscribe-verify-") as temp:
        os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(temp) / "verify.db")
        os.environ["JWT_SECRET"] = "local-verification-secret-at-least-32-characters"
        os.environ["MODEL_DIR"] = str(args.model_dir.resolve())
        from fastapi.testclient import TestClient
        from app.main import app, STATE
        from app.db import engine
        import gzip
        # Training examples for integration only; held-out metrics live separately.
        with gzip.open(args.data / 'train.jsonl.gz', 'rt', encoding='utf-8') as source:
            rows = [json.loads(line) for line in source if line.strip()]
        examples = [next(s for s in rows if s["label"] == c and not s["synthetic"])
                    for c in ("hline", "vline", "circle", "square", "triangle", "wave", "L", "T", "S", "A")]
        timings, outcomes = [], []
        with TestClient(app) as client:
            health = client.get("/health").json()
            assert health["model_loaded"], health
            response = client.post("/auth/register", json={"email":"verification@example.com",
                "password":"verification-only-password", "role":"patient"})
            assert response.status_code == 201, response.text
            auth = {"Authorization": "Bearer " + response.json()["token"]}
            for s in examples:
                # Convert user-view equal-axis coordinates back to webcam contract.
                points = [[1-x/(16/9), y, t] for x,y,t in s["points"]]
                t0 = time.perf_counter()
                result = client.post("/predict", headers=auth, json={"target_letter":s["label"],
                    "points":points, "frame_aspect":16/9})
                timings.append((time.perf_counter()-t0)*1000)
                assert result.status_code == 200, result.text
                r = result.json()
                # The requested exercise must not supply the answer to the
                # recognizer. Only geometric feedback may depend on target.
                alternate = "circle" if s["label"] != "circle" else "square"
                alternate_result = STATE["predictor"].predict(alternate, points, aspect=16/9)
                assert alternate_result["letter"] == r["letter"]
                assert alternate_result["probabilities"] == r["probabilities"]
                assert all(np.isfinite(r[k]) for k in ("confidence", "accuracy_score", "smoothness_score"))
                assert 0 <= r["accuracy_score"] <= 100 and 0 <= r["smoothness_score"] <= 100
                assert abs(r["accuracy_score"] - 100*r["shape_similarity"]) <= .11
                outcomes.append({"target":s["label"], "prediction":r["letter"], "model_ms":r["timing_ms"]["model"]})
            history = client.get("/history", headers=auth).json()
            assert len(history) == len(examples)
        # Re-enter application lifespan, reload model, retain database and token.
        with TestClient(app) as client:
            reloaded = client.get("/history", headers=auth)
            assert reloaded.status_code == 200 and len(reloaded.json()) == len(examples)
        engine.dispose()
        report = dict(real_onnx=True, saved_sessions=len(examples), restart_persistence=True,
            recognition_independent_of_requested_target=True,
            finite_scores=True, shape_score_independent_of_confidence=True,
            request_latency_ms=dict(median=float(np.median(timings)), p95=float(np.percentile(timings,95))),
            examples=outcomes, scope="Integration check on training originals; NOT an accuracy evaluation")
        out = args.out
        out.write_text(json.dumps(report, indent=2))
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
