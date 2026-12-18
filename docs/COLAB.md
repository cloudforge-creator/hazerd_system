# Training the fire CNN on Google Colab (free GPU)

CPU training of MobileNetV2 on ~21k images can take hours; hosted GPU availability and duration vary. The current checked-in inference baseline uses portable NPZ weights and metadata, not a tracked full Keras file. For recorded training/runtime versions and metrics, see [DATASETS_AND_TRAINING.md](DATASETS_AND_TRAINING.md). Follow the included notebook and record the environment version.

1. Colab -> Runtime -> Change runtime type -> **T4 GPU**.
2. Put the D-Fire dataset on Google Drive (folder `DFire` containing `train/images`, `train/labels`,
   `test/images`, `test/labels`) and upload a ZIP of the project to Drive as well (rename it `hazard_system.zip` for the example). A GitHub ZIP usually extracts to `hazerd_system-main`; replace the `%cd` path below with the actual extracted folder.
3. Run in Colab cells (example environment; record the actual resolved versions):
```python
from google.colab import drive; drive.mount('/content/drive')
!unzip -q /content/drive/MyDrive/hazard_system.zip -d /content
%cd /content/hazard_system
!pip install -q tensorflow==2.18.0 opencv-python pillow scikit-learn pandas
!python -m ml.prepare_fire_dataset --root /content/drive/MyDrive/DFire --out data/fire_manifest.csv
!python -m ml.train_cnn --manifest data/fire_manifest.csv --epochs-head 5 --epochs-ft 5
```
4. Export portable weights with `python -m ml.export_fire_weights --model models/fire_cnn.keras`. Download `models/fire_cnn.keras` (local optional), `models/fire_cnn_weights.npz`, `models/fire_cnn_meta.json` and `models/metrics/cnn_metrics.json`
   (right-click in the Files panel) into the same folders in your local project.
5. `pip install -r requirements-ml.txt` installs the declared TensorFlow 2.18 runtime; the saved CNN metadata records 2.21 training. A compatible local Keras file can be used or the loader can reconstruct inference from the exported NPZ + matching metadata. Verify startup status; do not assume version compatibility.
6. Try it without a webcam: `python -m src.main --sim --scenario fire --camera path\to\fire_video.mp4 --no-notify`
   (a video file loops; a folder of images cycles).

Read `models/metrics/cnn_metrics.json`: the target is fire-vs-rest F1 >= 0.90 and recall >= 0.92 on the TEST
split. If it is not met, report the real numbers and what you tried; do not tune on the test split.
