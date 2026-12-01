# AirScribe: deep learning model report

## Model overview

A spatial convolutional neural network was developed to recognise the movements drawn in AirScribe. It classifies a drawing into 11 classes: horizontal line, vertical line, circle, square, triangle, wave, L, T, S, A and other.

The recogniser was trained from random weights using the collected fingertip recordings and training-only augmented versions. MediaPipe handles hand tracking in the browser. The trained model handles recognition on the backend. These are separate parts of the application.

The released model achieved **89.09% accuracy: 98 correct predictions out of 110 real test recordings**.

## How a drawing gets processed

1. The webcam captures the hand, and MediaPipe identifies the index fingertip, landmark 8. This runs in the browser.
2. The fingertip is recorded as `[x, y, t_ms]` along with the camera aspect ratio. Only these coordinates are sent to the backend.
3. The backend validates the points, sorts timestamps, removes duplicates and isolated tracking spikes, converts the camera view to the user's view, and corrects the frame aspect ratio.
4. Still movement at the beginning and end is trimmed. The drawing is centred and scaled while preserving its proportions.
5. The path is drawn as an antialiased **64 x 64 grayscale image**. The spatial CNN reads this image and returns 11 class scores.
6. Softmax converts the scores into probabilities. The class with the highest probability becomes the recognised movement.
7. The app calculates shape similarity and movement smoothness separately, then saves the attempt for the history and clinician views.

The shared preprocessing also produces a 64-step sequence with six features per step: x, y, direction x, direction y, relative time and local slowness. The released spatial model uses the raster image for classification; its prediction does not depend on the requested exercise label.

## Model architecture

Three convolutional blocks were used to extract stroke features. Each block contains two 3 x 3 convolutions, each followed by batch normalisation and ReLU, then 2 x 2 max pooling. The convolutions use padding 1 and no bias.

| Stage | Operation | Output per drawing |
|---|---|---|
| Input | Grayscale drawing | 1 x 64 x 64 |
| Block 1 | Two convolutions, 32 channels; max pooling | 32 x 32 x 32 |
| Block 2 | Two convolutions, 64 channels; max pooling | 64 x 16 x 16 |
| Block 3 | Two convolutions, 128 channels; max pooling | 128 x 8 x 8 |
| Spatial pooling | Adaptive average pooling | 128 x 4 x 4 |
| Flatten | Convert feature grid to vector | 2,048 |
| Projection | Dropout 0.2, linear layer, ReLU | 128 |
| Classifier | Linear layer | 11 logits |

A 4 x 4 spatial grid was retained so the model preserves information about where strokes occur in the drawing. The model has **550,571 trainable parameters**. In the code, this configuration is `AirScribeNet(mode="spatial")`.

## Data and split

The dataset comprised 699 collected recordings from 15 participant IDs, with 20 additional human-labelled `other` recordings included in training. The collected originals were split by participant before augmented examples were generated.

| Partition | Real recordings | Augmented recordings | Total used |
|---|---:|---:|---:|
| Training | 499 | 5,970 | 6,469 |
| Validation | 110 | 0 | 110 |
| Test | 110 | 0 | 110 |
| Total | 719 | 5,970 | 6,689 |

The 499 training originals consist of 479 recordings from the collection and the 20 `other` examples. Validation uses participant IDs P03 and P05; test uses P13 and P27. The collected target-drawing participant groups are disjoint. The legacy `other` examples are a training-only supplement with an unverified identity mapping to the collection.

Validation and test recordings were kept real and unaugmented. Augmented examples retain their original recording's label and source identity.

## Training-data augmentation

Bounded variations of training trajectories were generated: small rotations, spatial scaling, low-amplitude jitter, time-interval changes, duration changes and occasional frame removal. The pipeline requested up to 12 variants per original and retained 5,970 variants after quality checks.

Each retained variant was checked against its own source drawing for shape consistency, path length, duration and valid timestamps. Rotation stayed within 6 degrees in either direction; spatial scale factors were between 0.92 and 1.08. The shape check required normalised aligned RMSE at most 0.15, path-length ratio between 0.85 and 1.20, and duration ratio between 0.65 and 1.40. These variants provide training diversity while preserving the source gesture. They are derived recordings, not additional participants.

## Training configuration

| Setting | Value |
|---|---|
| Initialisation | Random weights |
| Optimiser | AdamW |
| Initial learning rate | 0.001 |
| Weight decay | 0.0001 |
| Scheduler | Cosine annealing, minimum learning rate 0.00001 |
| Loss | Cross-entropy with label smoothing 0.03 |
| Batch size | 32 |
| Sampling | Inverse-frequency class-balanced sampling with replacement |
| Training budget | 40 epochs, 40 batches per epoch |
| Gradient clipping | Maximum norm 5 |
| Early-stopping patience | 15 epochs |
| Checkpoint selection | Highest validation macro-F1; lower validation loss breaks ties |

The run completed 40 epochs, equivalent to 1,600 optimiser updates. The checkpoint from **epoch 30** was selected using validation results and frozen before the test recordings were evaluated. The released run uses the prepared training augmentations without additional online image augmentation.

## Results

| Measure | Result |
|---|---:|
| Validation accuracy | 100% — 110/110 |
| Test accuracy | **89.09% — 98/110** |
| Test macro-F1 | **0.90360** |
| Selected epoch | 30 |

These results describe the existing participant-held-out benchmark, which has been consulted during project development. The test set covers the ten prompted drawing classes; it has no `other` examples. The reported accuracy is recognition accuracy on those recordings, rather than a clinical outcome measure.

## Application integration

The selected model was exported to ONNX and stored in `backend/models/airscribe.onnx`, with its class order and results in `backend/models/airscribe_meta.json`. FastAPI loads it through ONNX Runtime.

The export was checked against the PyTorch model, with a maximum absolute output difference of **6.56e-7**. Batch-size-one inference was also checked because the app submits one drawing at a time. Integration checks covered real model predictions, target-independent recognition, saved sessions and history retrieval after an application restart.

Recognition confidence, shape similarity and smoothness are different outputs. The API field `accuracy_score` contains geometric shape similarity on a 0–100 scale. It is not the model's dataset accuracy.

## Release files

- `ml/airscribe_ml/model.py`: model architecture.
- `ml/airscribe_ml/preprocess.py`: shared drawing preprocessing.
- `ml/train_recorded.py`: recorded-data training and evaluation.
- `ml/data_prep/augment_recordings.py`: split-before-augmentation pipeline.
- `ml/export_onnx.py`: model export and parity checks.
- `backend/app/inference.py`: application inference and scoring.
- `backend/models/airscribe.onnx`: released recogniser.
- `backend/models/airscribe_meta.json`: class order, metrics and provenance.

Selected checkpoint SHA-256: `43376ac2ae6a9cc0b7009cc33c05e7ac163c5c6dc43726132ef6aa1a73b35ded`.
