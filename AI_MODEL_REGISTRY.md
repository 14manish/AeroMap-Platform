# AeroMap Platform — Curated AI Model Registry (`storage/models/`)

**Date:** 2026-12-26  
**Runtime:** `onnxruntime 1.32.0` (`CPUExecutionProvider`) — 100% offline, zero GPU or paid APIs required.  
**Storage Policy:** `.onnx` binaries live in `storage/models/` (gitignored to keep repository clean) and are mounted persistently via Docker volume `aeromap_storage:/app/storage`.

---

## 1. Installed & Numerically Verified ONNX Models

| Model Filename | Categories | Architecture | Source Repo (HF) | License | Training Dataset | Input | Output | Size | PT → ONNX `max_abs_diff` | ORT CPU Speed |
|---|---|---|---|---|---|---|---|---|---|---|
| **`vegetation_openearthmap_unet.onnx`** *(Primary Multi-Class)* | **Building** (`cls 8`), **Road** (`cls 4`), **Vegetation** (`cls 2,5,7`), Water (`cls 6`) | U-Net (`[32,64,128,256,512]`, 9 classes) | `odil111/unet-fine-tuned-on-openearthmap` | **MIT** | OpenEarthMap (high-res aerial) | `[1,3,512,512]` RGB `[0,1]` | `[1,9,512,512]` logits → softmax | `29.61 MB` | **`3.81e-05`** | `0.205 s` *(vs PT `0.354 s`)* |
| **`building_segformer_b0_spacenet.onnx`** | **Building** | SegFormer-B0 (`transformers==4.49.0`) | `Abhatta7/building-footprint-segmentation` | **MIT** | SpaceNet 2 Paris Buildings (`512×512`) | `[1,3,512,512]` RGB min-max | `[1,1,512,512]` sigmoid prob | `14.32 MB` | **`1.38e-07`** | `0.120 s` *(vs PT `0.151 s`)* |
| **`road_unet_massachusetts_256.onnx`** | **Road** | U-Net (`[64,128,256,512,1024]`) | `teohyc/Satellite-Road-Segmentation-UNet` | **MIT** | Massachusetts Roads (`256×256`) | `[1,3,256,256]` RGB `[0,1]` | `[1,1,256,256]` sigmoid prob | `118.39 MB` | **`7.45e-07`** | `0.155 s` *(vs PT `0.264 s`)* |
| **`builtin_exg`** *(No weights)* | **Vegetation** *(NOT NDVI)* | Excess Green `(2g-r-b)/(r+g+b)` | Built-in formula | Public Domain | Deterministic | RGB GeoTIFF | Mask + coverage % | `0 MB` | N/A | `0.45 s` (1536 px) |

**Total installed ONNX weight footprint:** **`162.32 MB`**.

---

## 2. OpenEarthMap 9-Class Channel Mapping (`vegetation_openearthmap_unet.onnx`)

| Index | Class | AeroMap Tool Mapping |
|---|---|---|
| `0` | Background / Nodata | Excluded |
| `1` | Bareland | Excluded |
| `2` | Rangeland / Grass | **Vegetation** |
| `3` | Developed / Parking Lot | Excluded |
| `4` | Road | **Road** |
| `5` | Tree Canopy | **Vegetation** |
| `6` | Water | Overlay-supported (Pond/Water) |
| `7` | Agriculture / Lawn | **Vegetation** |
| `8` | Building | **Building** |

---

## 3. Reproducible Conversion Notes
All three `.onnx` models were converted from their original MIT PyTorch checkpoints using CPU-only PyTorch + `onnx` + `onnxscript` + `transformers==4.49.0` (`opset_version=17`, `do_constant_folding=True`) inside an isolated scratch venv, checked with `onnx.checker.check_model()`, and numerically verified against PyTorch outputs using `onnxruntime.InferenceSession`.

**Not Bundled (License / Format Reasons):**
- `geobase/building-footprint-segmentation` — listed under `"other"` (custom/proprietary license).
- `manish2607/road_extrcation_model_BAH` — PyTorch 2.x TorchScript loader mismatch; MIT `road_unet_massachusetts_256.onnx` used instead.
- `prshntdxt/Forest_Segmentation_Best` / `metabit1000/vegetation_segmentation_models` — `359–497 MB` Keras `.h5`/`.keras` weights (heavier than the verified `29.61 MB` MIT OpenEarthMap U-Net).

---

## 4. Installing into Docker Production Stack
```powershell
docker cp storage\models\building_segformer_b0_spacenet.onnx aeromap-web:/app/storage/models/
docker cp storage\models\road_unet_massachusetts_256.onnx aeromap-web:/app/storage/models/
docker cp storage\models\vegetation_openearthmap_unet.onnx aeromap-web:/app/storage/models/
```
Because `/app/storage` maps to the named Docker volume `aeromap_storage`, models persist across container rebuilds.
