# Dataset and model cards — prototype documentation v1

**Baseline:** application v0.6.0, source commit [72a8726](https://github.com/cloudforge-creator/hazerd_system/commit/72a8726addda22d8abb7e5d01a9e67655bfc9704), reviewed 18 December 2026. These are recorded experiments, not newly trained or re-evaluated models. The Compose image has **no ML, camera or hardware path** enabled. Native runtime has optional trained models. See [datasets and training](../DATASETS_AND_TRAINING.md) for preparation and commands.

## Dataset cards

| Dataset / provenance | Recorded split / labels | Intended use | Limitations / missing provenance |
|---|---|---|---|
| Synthetic scenario generator, [ml/synth.py](../../ml/synth.py), seed 42 | 700 runs: 489 train / 105 validation / 106 test; rule/threshold-derived labels and critical horizon | Bootstrap RF state and gradient-boosted warning research; reproducible software exercises | Not independent physical labels; circular target dependence, synthetic noise/events and no device/room holdout. Separate C1–C5 evaluation uses different runs/seed. |
| [UCI Gas Sensor Array Drift](https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset) | 13,910 rows, 10 temporal batches, 128 features, six gas labels; separate batch protocols | Research on temporal drift and classifier selection | 16-sensor array is not the single MQ-2 ADC input. Raw data and fitted UCI model not tracked; license/version and real deployment comparability need review. |
| [NAB machine temperature](https://github.com/numenta/NAB), original study | 22,695 points, chronological indices 0–12,482 / 12,482–15,886 / 15,886–22,695 (half-open), 5-minute spacing, external anomaly windows | Compare LSTM residuals with persistence/rolling-z baselines | Only two held-out anomaly windows; not device stream and not seconds-scale. Distinct from research release below. |
| NAB research release v1.0.1-event-based | 15,878 training rows; calibration history 19,220 rows including those training rows; 3,463 held-out readings with one anomaly window (567 anomalous) | Reproduce saved offline model evaluation | Training/calibration overlap; single event; cannot claim robust event-level generalization. |
| D-Fire / Kaggle copy (see [dataset reference](../DATASETS_AND_TRAINING.md#3-fire-d-fire-already-trained-once-links-to-repeat-or-improve)) | 21,527 images: train 14,939; val 3,385; test 3,203; none/smoke/fire derived from YOLO labels | MobileNetV2 classification, recorded dataset-level fire operating point | Exact source release manifest and raw images absent; group-dedup preparation intended but original groups cannot be independently rechecked here. Camera/room/device holdout not established. Confirm license before redistribution. |
| OpenCV Zoo YuNet / SFace; local consented gallery | Pretrained external detector/recognizer; no representative local gallery evaluation tracked | Optional prototype presence/zone and identity experiments | False acceptance, rejection, demographics, consent, retention and real camera performance need review. No images/templates should be committed. |
| Future final-device gas/temp/flame/camera dataset | TBD; split by device, room, time and event group **before** model tuning | Independent validation of deployment-specific performance and drift | Not acquired or approved; independent labels, calibrated references, permissions and data card required. |

Raw images, gas batches, NAB CSV and personal data are excluded from the repository. The provenance links above are from existing repository documentation; upstream file versions and licenses were not independently authenticated in this phase. Before collecting data, define permissions, device/room IDs, time interval, source/license, labelling and dispute policy, dedup/group split, consent and retention, uncertainty, reference instrument, missing-data treatment and reproducible manifest with hashes. Do not create a hazardous exposure for data collection; qualified facilities must determine procedures.

## Model cards

| Model / identifier | Role, input, outputs | Recorded metrics (not new results) | Current acceptance and use |
|---|---|---|---|
| Synthetic hazard-state RandomForestClassifier; `models/hazard_state.joblib` | Time-window sensor features → severity; advisory weighted RF slot | 106-run held-out synthetic split: accuracy 0.9849, macro-F1 0.9173; rule baseline macro-F1 0.8992 | Rule-derived labels; no field accuracy claim. Model alone cannot cause CRITICAL. |
| Synthetic early-warning HistGradientBoostingClassifier; `models/early_warning.joblib` | Feature window 60, horizon 10 s, probability/debounced warning; threshold 0.8 in saved training metrics | 26/31 critical runs detected (0.8387); 3/75 clean runs alarmed (0.04); trend baseline 0.8387 detection, 0.1067 false alarm | Detection target 0.90 not met in **this** experiment; separate integrated C2 November rule+ML: 0.9764 / 0.1612 (false alarms fail). Do not mix protocols. |
| Fire MobileNetV2, 224x224, raw RGB 0–255, 3 classes; NPZ portable artifact plus metadata, fire cutoff 0.38 | Camera classifier; fire probability may raise WARNING without independent physical corroboration | Recorded test 3-class accuracy 0.8411, macro-F1 0.8420; fire vs rest precision 0.8704, recall 0.8919, F1 0.8810, AUC 0.9737 | F1 ≥0.90 and recall ≥0.92 not both met; real-camera validation pending. Optional native runtime only. |
| UCI gas drift study, research-only | RBF SVM selected by time-aware protocol; array features → gas type | Random split baseline acc 0.995, next-batch mean acc 0.8091, early-to-late 0.522; selected-model pooled late-batch accuracy 0.743 (RF baseline 0.661) | Different protocols and different input hardware; not live gas model. |
| Original NAB LSTM study, research-only | Lookback 50, 5-minute residual model | Detected 2/2 event windows, 0.338 false alarm segments/day; persistence same event results; rolling-z 0.254/day | No advantage established; not selected for live pipeline. |
| NAB research release v1.0.1-event-based | 50-step MinMax-scaled next-reading prediction; absolute error threshold 0.0506867678 | 3,463 test readings, precision 0.8444, recall 0.8995, F1 0.8711, AUC 0.9551, accuracy 0.9564; one labelled held-out event; saved reproduction matches | Threshold calibration overlaps training. Not live 0.5-second input; live adapter requires device-trained separate artifacts. |
| YuNet / SFace | Optional face locator / embedding matcher | No accepted in-domain metric report | Consent, false-accept/reject and privacy gates open. Never a protection channel. |

**Evidence sources:** [synthetic model metrics](../../models/metrics/ml_metrics.json), [CNN metrics](../../models/metrics/cnn_metrics.json), [gas baseline](../../models/metrics/uci_gas_eval.json), [gas selection study](../../models/metrics/gas_uci_training.json), [original NAB metrics](../../models/metrics/temp_lstm_NAB.json), [NAB research metadata](../../models/temperature_lstm/metadata.json), [research evaluation](../../models/temperature_lstm/evaluation.json), [reproduction report](../../models/temperature_lstm/reproduction_report.json), [integrated November C1–C5 report](../../evaluation/ci-results/REPORT.md).

## Baseline artifact identity

Git blob IDs below identify the objects in the baseline commit, useful for traceability, **not** independent cryptographic publisher signatures or evidence of model performance. They were read from the repository tree; large model bytes were not independently reloaded/rehashed in this Phase 7 source-only run. Inspect locally with `git ls-tree -r 72a8726 models`.

| Artifact path (under models/) | Git blob ID |
|---|---|
| hazard_state.joblib | `a02b02070330a9d63adad543c0d3f0e36a61aa7e` |
| early_warning.joblib | `7b1e1d25b99e3a5fdfa4799fb0030bdd3e2b2af6` |
| fire_cnn_weights.npz | `0853095fa6f3e05c16ed658a78b61ce9be1c1202` |
| fire_cnn_meta.json | `045bae243eeedd325f9a9ac78e5562cfd1d03dc3` |
| temperature_lstm/temperature_lstm.keras | `e62fa38facf8e475cfa33241c76e75275ae4beb3` |
| temperature_lstm/temperature_lstm_keras3_compat.keras | `8a28826b7667591245dc5fad8034eaebed00a9d1` |
| temperature_lstm/temperature_scaler.joblib | `3551a8c03db5bd9f2a6eb71bbf9cfcbbe646d381` |
| face/face_detection_yunet_2023mar.onnx | `f9beb3044f3791affe1c2f0932af31927e2e4705` |
| face/face_recognition_sface_2021dec.onnx | `6767be0994fb116658a8838a58c3fe3779185f32` |

Only load trusted artifacts: these formats and dependencies are not a verified sandbox for arbitrary files. Record model ID, source commit/hash, training dataset manifest/split, seed, framework/dependency versions, thresholds and approval status before enabling experimental native models. Do not silently substitute stale or unavailable models; report status and fall back to intended rule-only software behavior. Automatic comprehensive drift monitoring and stale-model rejection remain open (EV-003). Model age and revalidation policy are to be approved.

## Evaluation and promotion gates

No model promotion based solely on accuracy. Use independent real-device annotations rather than rules as labels, train/validation/test split before tuning (group by room/device/session/event time), compare against simple baselines, report denominators, confidence intervals using an appropriate grouped sampling method, detection and false-alarm rates by scenario and device, latency and missing model behavior. Document disagreements and test set failures without retuning on held-out test data. Both early-warning and CNN target pairs must pass on appropriate data, followed by independent review. No claim of model retraining, new accuracy, calibration or certification is made here.
