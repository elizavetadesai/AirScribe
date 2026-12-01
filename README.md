# AirScribe — Physiotherapy Exercise Assistant

AirScribe was developed as a webcam-based exercise assistant for practising hand movements through air drawing. Users draw lines, shapes and letters, receive feedback, and view their saved attempts. Clinicians can follow linked users' progress.

For recognition, a custom **spatial convolutional neural network** was trained from random weights. The released model achieved **89.09% accuracy — 98 correct predictions out of 110 real test recordings**. MediaPipe tracks the fingertip locally in the browser; the trained AirScribe model recognises the drawing on the backend.

The full architecture, preprocessing, training settings, data split and results are in [the model report](ml/MODEL_REPORT.md).

## How it works

```text
Webcam -> browser MediaPipe tracker -> fingertip coordinates [x, y, t]
       -> FastAPI preprocessing -> 64 x 64 drawing image
       -> trained spatial CNN -> recognised movement and confidence
       -> shape similarity and smoothness -> saved session and history
```

Camera frames stay in the browser. The backend receives fingertip coordinates and the camera aspect ratio. The same preprocessing is used for training and application inference.

## Model and training

The architecture uses three convolutional blocks with 32, 64 and 128 channels, followed by 4 x 4 spatial pooling, a 128-unit projection and an 11-class output layer. The model has **550,571 trainable parameters**.

The recognised classes are horizontal line, vertical line, circle, square, triangle, wave, L, T, S, A and other.

The collected recordings were split by participant before augmentation. The training set contains **499 real recordings and 5,970 augmented variants**, for **6,469 training examples**. Validation and test contain **110 real recordings each** and remain unaugmented.

Training was performed with AdamW for 40 epochs. Epoch 30 was selected using validation macro-F1, with validation loss breaking ties. The selected model obtained **110/110 validation accuracy**, **98/110 test accuracy**, and **0.90360 test macro-F1** on the existing project benchmark. The report describes the evaluation scope and class support.

## Application features

- Browser-based fingertip tracking and live drawing trails.
- Guided practice for lines, shapes and letters.
- Recognition confidence, geometric shape similarity and movement smoothness.
- Saved sessions, history and progress views.
- Clinician access to linked users' progress.
- Light and dark themes, keyboard controls and a frontend mock mode.

## Run locally

### Frontend

```bash
npm ci
```

Create `.env.local` from `.env.example`. To use the trained backend:

```dotenv
VITE_API_URL=http://localhost:8000
VITE_USE_MOCK=false
```

```bash
npm run dev
```

Open http://localhost:5173. The startup/build script prepares the pinned MediaPipe runtime and verifies the hand-model download. Camera access requires localhost or HTTPS.

### Backend

Create a Python virtual environment, activate it, then run from the repository root:

```bash
python -m pip install -r backend/requirements.txt
cd backend
python -m uvicorn app.main:app --reload --port 8000
```

The committed model files are under `backend/models/`. Open http://localhost:8000/health to check model loading and http://localhost:8000/docs for the API. Configure backend environment variables as described in [backend/README.md](backend/README.md).

Set `VITE_USE_MOCK=true` when running only the frontend. Mock mode does not use the trained recogniser.

## Project structure

| Location | Purpose |
|---|---|
| `src/` | React interface, camera tracking and practice flow |
| `src/config/targets.js` | Exercise definitions |
| `backend/` | FastAPI, accounts, prediction and session storage |
| `backend/models/` | ONNX recogniser and model metadata |
| `ml/airscribe_ml/` | Model, shared preprocessing and scoring |
| `ml/MODEL_REPORT.md` | Architecture, training and results |

## Build

```bash
npm run build
npm run preview
```

The frontend builds to `dist/`. Set `VITE_API_URL` to the deployed backend HTTPS URL and `VITE_USE_MOCK=false` for model inference. The backend needs persistent database storage and its existing authentication configuration. See [backend deployment instructions](backend/README.md#deploy).

## Technology

React, Vite, Tailwind CSS, MediaPipe Tasks Vision, PyTorch, ONNX Runtime, FastAPI and SQLAlchemy.

AirScribe is a coursework exercise-assistance prototype. Its recognition and movement-feedback metrics describe the application; they are not clinical outcome measurements.
