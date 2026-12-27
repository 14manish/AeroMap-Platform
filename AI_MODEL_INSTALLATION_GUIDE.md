# AeroMap Platform V1.1 — AI Model Installation & Provenance Guide

**Storage Location (Persistent Volume):** `aeromap-ai-main_aeromap_storage:/app/storage/models`  
**Runtime:** `onnxruntime 1.32.0` (`CPUExecutionProvider`) — 100% offline, zero GPU or cloud APIs required.  
**Git Policy:** `.onnx` binaries are gitignored and distributed internally via Wingspann's backup archive or reproduced from upstream MIT checkpoints.

---

## 1. Installed Models, SHA-256 Checksums & Exact Sizes

| Filename | Exact Size | SHA-256 Checksum | Default For |
|---|---|---|---|
| `vegetation_openearthmap_unet.onnx` | `31,052,745` bytes (`29.61 MiB`) | `df5de85f83e5eff513277e9e01225f5ceeac8ef96f7cc7eb608b1f21724818b1` | **Building (`cls 8`), Road (`cls 4`), Vegetation (`cls 2,5,7`)** |
| `building_segformer_b0_spacenet.onnx` | `15,020,478` bytes (`14.32 MiB`) | `ef524e0bfb5d6d570dba3a2296b12fd2c01b1a00b2876d41a5457a1daf912fc1` | Alternate Building (dense urban) |
| `road_unet_massachusetts_256.onnx` | `124,136,728` bytes (`118.39 MiB`) | `7a3b96e3e76fc361521d1a48f82745b35f8c7db49284d0717aea18adafe6503c` | Alternate Road (high-res road grid) |

*Total footprint: `170,209,951` bytes (`162.32 MiB`).*

---

## 2. Provenance & Separate License Verification (Code vs Weights vs Dataset)

| Model | Source Repository (Hugging Face) | Code / Repo License | Pretrained Weights | Training Dataset & Terms |
|---|---|---|---|---|
| `vegetation_openearthmap_unet.onnx` | `odil111/unet-fine-tuned-on-openearthmap` | **MIT** | Derived from U-Net fine-tuned on OpenEarthMap (MIT repo) | **OpenEarthMap** — verify dataset attribution/terms for any external publication (internal research/mapping use permitted; retain attribution to OpenEarthMap benchmark authors). |
| `building_segformer_b0_spacenet.onnx` | `Abhatta7/building-footprint-segmentation` | **MIT** | SegFormer-B0 (`transformers==4.49.0`) fine-tuned weights (MIT repo) | **SpaceNet 2 Paris** (CC-BY-SA 4.0 for SpaceNet imagery — retain attribution if distributing derived data). |
| `road_unet_massachusetts_256.onnx` | `teohyc/Satellite-Road-Segmentation-UNet` | **MIT** | U-Net fine-tuned weights (MIT repo) | **Massachusetts Roads Dataset** (academic/public benchmark compiled from MassGIS public-domain aerial orthoimagery; verify attribution for external distribution). |

> **Legal Note:** This table is a technical provenance inventory, not legal advice. For internal Wingspann company operations, retain all source attributions and `THIRD_PARTY_LICENSES.md`. Do **not** install models with unclear/proprietary licenses (e.g., `geobase/building-footprint-segmentation` listed as `"other"` was intentionally rejected).

---

## 3. Reproducible Fresh Installation Procedure

### Option A — Restore from Wingspann Verified Archive (Recommended, 100% Offline)
See [AI_MODEL_BACKUP_RESTORE_GUIDE.md](AI_MODEL_BACKUP_RESTORE_GUIDE.md).

### Option B — Copy Local `.onnx` Files into Persistent Docker Volume
```powershell
# 1. Start the Compose stack so aeromap-ai-main_aeromap_storage exists
docker compose up -d

# 2. Copy all three ONNX files into aeromap-web (shared with aeromap-worker)
docker cp storage\models\vegetation_openearthmap_unet.onnx aeromap-web:/app/storage/models/
docker cp storage\models\building_segformer_b0_spacenet.onnx aeromap-web:/app/storage/models/
docker cp storage\models\road_unet_massachusetts_256.onnx aeromap-web:/app/storage/models/

# 3. Verify identical SHA-256 checksums in BOTH web and worker
docker exec aeromap-web sh -c "sha256sum /app/storage/models/*.onnx"
docker exec aeromap-worker sh -c "sha256sum /app/storage/models/*.onnx"
```

### Option C — Upload via Web UI (Admin / `nodes.manage` Role Required)
1. Sign in as `admin` or `super_admin` and open `/ai`.
2. Use **Upload & Validate `.onnx` Model** — AeroMap validates the ONNX graph with `onnxruntime.InferenceSession` before saving into `/app/storage/models/`.

---

## 4. Original Conversion Parameters (Reproducibility Reference)
All three models were exported from their original MIT PyTorch checkpoints using CPU-only PyTorch + `onnx` + `onnxscript` + `transformers==4.49.0` (`opset_version=17`, `do_constant_folding=True`) and verified numerically against PyTorch:
- `building_segformer_b0_spacenet.onnx`: `[1,3,512,512]` min-max RGB → `[1,1,512,512]` sigmoid (`max_abs_diff = 1.38e-07`, `ORT = 0.120 s`)
- `road_unet_massachusetts_256.onnx`: `[1,3,256,256]` `[0,1]` RGB → `[1,1,256,256]` sigmoid (`max_abs_diff = 7.45e-07`, `ORT = 0.155 s`)
- `vegetation_openearthmap_unet.onnx`: `[1,3,512,512]` `[0,1]` RGB → `[1,9,512,512]` logits → softmax (`max_abs_diff = 3.81e-05`, `ORT = 0.205 s`)
