# AirScribe deep learning model

A spatial CNN was trained from random weights to recognise 11 air-drawing classes. The released model achieved **89.09% accuracy (98/110)** and **0.90360 macro-F1** on the existing real-recording test benchmark.

See [the model report](MODEL_REPORT.md) for the architecture, preprocessing, augmentation, participant split, training configuration and application integration.

The release uses `AirScribeNet(mode="spatial")`, with three convolutional blocks and a retained 4 x 4 feature grid. Training uses 6,469 examples: 499 real recordings plus 5,970 training-only variants. Validation and test each contain 110 real recordings. The selected checkpoint is epoch 30 from a 40-epoch run.

The backend loads `backend/models/airscribe.onnx` with ONNX Runtime. Its metadata is in `backend/models/airscribe_meta.json`. MediaPipe provides browser hand tracking; the trained CNN provides drawing recognition.
