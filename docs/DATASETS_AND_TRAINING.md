# Datasets, model artifacts, evaluation and training

[Back to README](../README.md) · [Architecture](ARCHITECTURE.md) · [Release readiness](RELEASE_READINESS.md)

Artifact inventory refers to the tracked main branch, not a developer's larger local folder.

See the [Phase 7 dataset and model cards](assurance/DATASET_MODEL_CARDS.md) for a versioned evidence summary, provenance limitations, baseline object identities and open acceptance requirements.

Raw data stays out of Git. All commands run from the project folder in PowerShell with the virtual environment active.
**Check each dataset's licence** and note the version, class counts and seed in your report.

## What is already trained and included in this package
| Item | Where | Result |
|---|---|---|
| Fire CNN (MobileNetV2), trained on D-Fire on Colab | `models/fire_cnn_meta.json`, `models/fire_cnn_weights.npz`, `models/metrics/cnn_metrics.json`; full `models/fire_cnn.keras` is optional/local, not in main | 3-class test accuracy 84.1%, fire-vs-rest F1 0.881, recall 0.892, ROC AUC 0.974 (targets F1 0.90, recall 0.92: **not met**) |
| NAB LSTM v1.0.1-event-based (research-only) | `models/temperature_lstm/` including original/compatibility Keras files, scaler, metadata, evaluation and reproduction report | Accuracy 95.64%, F1 0.8711 on held-out readings; not live inference |
| Metrics of the other studies (reference only) | `models/metrics/*.json`, `evaluation/results/` | see below; raw datasets and retrainable model files are not all bundled |

The ML hazard-state / early-warning models (`models/hazard_state.joblib`, `models/early_warning.joblib`) **are included in this repository**. They are scikit-learn/joblib artifacts and should be loaded with a compatible dependency environment; recreate them with `python -m ml.train_ml --runs 700 --seed 42` only when you intentionally want to regenerate the artifacts. Raw UCI, NAB, D-Fire and face datasets are not bundled. The checked-in CNN NPZ weights and metadata reconstruct the inference model; the original Keras artifact and training images are not tracked. The synthetic early-warning model is HistGradientBoostingClassifier, and the hazard-state model is RandomForestClassifier.

## One command for the downloadable datasets
```powershell
python scripts/get_datasets.py --links      # print all links and folders
python scripts/get_datasets.py --all        # UCI gas + NAB temperature + face models
```
UCI is fetched from the UCI repository; if that fails the script falls back to the copy in the project's GitHub repository.
(The UCI primary link could not be tested from the environment that prepared this package; the fallback was tested.)

## 1. Gas: UCI "Gas Sensor Array Drift"
- **What:** 13,910 samples, 16 metal-oxide sensors (128 features), 6 gases, 10 batches over about 3 years.
- **Link:** https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset  (dataset DOI: https://doi.org/10.24432/C5RP6W)
- **Folder:** `data/raw/gas/batch1.dat ... batch10.dat`
- **Commands:**
  ```powershell
  python -m ml.eval_uci_gas --data data/raw/gas             # baseline: 3 protocols (random split, next batch, early-to-late)
  python -m ml.train_gas_uci_pro --data data/raw/gas        # time-aware model selection + final held-out test + deployment model
  ```
- **Outputs when rerun:** `models/metrics/uci_gas_eval.json`, `models/metrics/gas_uci_training.json`, `models/gas_uci_model.joblib` (research model; not used by the runtime). The ZIP contains the recorded metrics JSON, not the raw batch files or the fitted gas-model artifact.
- **Time:** 1 minute and about 10 to 20 minutes (CPU).
- **Result so far:** random split 99.5%, next batch 80.9%, batches 1-5 to 6-10 52.2% (sensor drift). Selected model SVM (RBF, C=30); on the final batches 8-10 pooled accuracy 74.3% against 66.1% for the Random Forest baseline.
- **Caveat:** the runtime has a single MQ-2 channel, not the 128-feature array; this validates the method only.

## 2. Temperature: NAB machine temperature (two distinct studies)
- **What:** 22,695 original points at 5-minute intervals with 4 labelled anomaly windows (the original study's test split holds 2; the later research release groups duplicates and uses a different final split).
- **Link:** https://github.com/numenta/NAB  (`data/realKnownCause/machine_temperature_system_failure.csv`, `labels/combined_windows.json`)
- **Commands:**
  ```powershell
  python -m ml.train_temp_lstm --download-nab               # downloads NAB to data/raw/temperature/
  python -m ml.train_temp_lstm --csv data/raw/temperature/machine_temperature_system_failure.csv --windows data/raw/temperature/combined_windows.json --window-key realKnownCause/machine_temperature_system_failure.csv --seed 42
  ```
- **Outputs when rerun:** `models/temp_lstm.keras`, `models/temp_lstm_meta.json`, `models/metrics/temp_lstm_NAB.json`. The original training path's root-level fitted `temp_lstm.keras` is not tracked. The separate v1.0.1 research-release models under `models/temperature_lstm/` **are** tracked; raw NAB CSV is not bundled.
- **Time:** about 5 to 15 minutes (CPU).
- **Result so far:** LSTM detects 2 of 2 windows with 0.338 false alarms per day; the persistence baseline gives the same event counts and a rolling z-score has fewer false alarms. **No advantage, so the LSTM is not used at runtime.**
- **Later:** retrain on your own device logs (`--source device`) and enable only if it beats the baselines.

### Released research model v1.0.1-event-based (separate from the original study)

The checked-in [research release](../models/temperature_lstm/README.txt) uses 5-minute readings, lookback 50 and frozen MinMax-scaled prediction-error threshold 0.0506867678. Its 3,463 held-out readings include 567 readings in one complete labeled anomaly window; the committed [reproduction report](../models/temperature_lstm/reproduction_report.json) matches the saved metrics: accuracy 0.9564, precision 0.8444, recall 0.8995, F1 0.8711 and ROC-AUC 0.9551 (confusion matrix [[2802,94],[57,510]]). Threshold calibration overlaps training history, so it is not an independent validation set. Do not compare this directly to the earlier point/window experiment or report it as field accuracy.

With optional dependencies installed, `python -m src.research_temperature_lstm` runs a structural smoke test. To reproduce the saved evaluation, obtain the original NAB CSV and use `scripts/verify_temperature_lstm.py`; the script currently expects `Downloads/machine_temperature_system_failure (1).csv` under your home directory. Put the original CSV at that filename or adjust `CSV_PATH` locally, then run `python scripts/verify_temperature_lstm.py`. The script rewrites the report after reproduction. The compatibility Keras copy and scaler are bundled; the scaler version difference is documented in the release README. This model is not loaded by the live 0.5-second sensor pipeline. The separate live `TempAnomaly` adapter requires device-trained root-level artifacts.

## 3. Fire: D-Fire (already trained once; links to repeat or improve)
- **What:** 21,527 images in the recorded split (14,939 train, 3,385 validation, 3,203 test), YOLO labels, class ids 0 = smoke, 1 = fire. Authors: GAIA, https://github.com/gaiasd/DFireDataset
- **Links (from the authors' page):**
  - Images and labels (OneDrive): https://1drv.ms/u/c/c0bd25b6b048b01d/EbLgD7bES4FDvUN37Grxn8QBF5gIBBc7YV2qklF08GCiBw
  - Train / validation / test sets (OneDrive): https://1drv.ms/f/c/c0bd25b6b048b01d/Ema8FFze8mFIlM1Hn81BUUgBE3vnnmK4SQxybS-nHRt2pA?e=6rk0aN
  - Kaggle copy, ready to use: https://www.kaggle.com/datasets/sayedgamal99/smoke-fire-detection-yolo
- **Folder:** `data/raw/fire/<any>/images/*.jpg` with sibling `<any>/labels/*.txt`
- **Where to train:** on a free Colab GPU: open `notebooks/Fire_CNN_Training_Colab.ipynb` (details in `docs/COLAB.md`). CPU training takes hours.
- **Commands (what the notebook runs):**
  ```powershell
  python -m ml.prepare_fire_dataset --root data/raw/fire --out data/fire_manifest.csv --fire-id 1 --smoke-id 0 --seed 42
  python -m ml.train_cnn --manifest data/fire_manifest.csv --epochs-head 5 --epochs-ft 5 --seed 42
  python -m ml.export_fire_weights --model models/fire_cnn.keras      # portable weights for any TensorFlow version
  ```
- **Then measure it properly (before trusting it for a shutdown):**
  ```powershell
  python -m ml.eval_cnn_operating_points --manifest data/fire_manifest.csv
  python -m ml.eval_cnn_operating_points --manifest data/fire_manifest.csv --webcam-neg data/webcam/negatives --webcam-pos data/webcam/fire
  ```
- **Included outputs:** `models/fire_cnn_weights.npz`, `models/fire_cnn_meta.json`, `models/metrics/cnn_metrics.json`. `models/fire_cnn.keras` is generated locally during training and not tracked on main. The NPZ is independently loadable with the inference architecture. `cnn_operating_points.json` is generated only after running the evaluation script; it is not included in this ZIP.
- **Ideas to improve (judge on validation only):** 10 to 15 fine-tuning epochs, 288 or 320 px input, label smoothing, a few hundred labelled frames from your own camera, temperature scaling for calibration.

## 4. Faces: models and your own photos
- **Models:** YuNet (detector) and SFace (recogniser) from the OpenCV Zoo: https://github.com/opencv/opencv_zoo/tree/main/models
  ```powershell
  python scripts/download_face_models.py        # or: python scripts/get_datasets.py --face-models
  python scripts/check_face_setup.py
  ```
- **Your data:** photos of your own team **with consent**: `data/faces/<Person name>/*.jpg` (3 or more people, 5 or more photos each). Keep them out of Git.
  ```powershell
  python -m ml.eval_faces        # false-accept rate per threshold and a suggested threshold
  ```

## 5. Your own hardware data (the most valuable dataset)
- When the sensors run, `data/logs/sensor_log.csv` records every cycle. Label real events (and normal periods), then retrain:
  ```powershell
  python -m ml.train_ml --runs 700 --seed 42        # synthetic bootstrap; replace with real logs as they accumulate
  python -m ml.train_temp_lstm --source device ...   # see the header of ml/train_temp_lstm.py
  ```
- Collect consented normal webcam footage and appropriate recorded positive footage for camera-specific software evaluation. Any physical fire/gas validation requires a qualified, controlled facility and is outside this software baseline. Do not create a hazard for the demo.

## Suggested order
1. `python -m ml.train_ml --runs 700 --seed 42` (needed for the ML signals)
2. `python scripts/get_datasets.py --all`, then the UCI and NAB commands (optional research studies)
3. Re-run `python -m evaluation.run_all`
4. Webcam false-alarm test for the fire CNN; keep the CNN-only CRITICAL guard enabled
5. Hardware bring-up and real data logging, then retrain and repeat the evaluation
