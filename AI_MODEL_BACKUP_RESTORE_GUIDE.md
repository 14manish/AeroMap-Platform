# AeroMap Platform V1.1 — AI Model Backup & Restore Guide

**Persistent Docker Volume:** `aeromap-ai-main_aeromap_storage` (`/app/storage/models` inside `aeromap-web` & `aeromap-worker`)  
**Expected Total Raw Size:** `170,209,951` bytes (`162.32 MiB`) · Compressed `.tar.gz`: `~150.4 MiB`

---

## 1. Read-Only Backup Procedure (Zero Production Disruption)
```powershell
$backupDir = "C:\AeroMapBackups\models"
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
docker run --rm `
  -v aeromap-ai-main_aeromap_storage:/src:ro `
  -v "${backupDir}:/backup" `
  alpine:3.20 `
  sh -c "tar -czf /backup/aeromap_models_backup.tar.gz -C /src/models . && sha256sum /backup/aeromap_models_backup.tar.gz > /backup/aeromap_models_backup.sha256"
```

## 2. Isolated Verification / Restore Drill (Never Overwrites Production)
```powershell
docker volume create aeromap_models_restore_test
docker run --rm `
  -v aeromap_models_restore_test:/dst `
  -v "C:\AeroMapBackups\models:/backup:ro" `
  alpine:3.20 `
  sh -c "tar -xzf /backup/aeromap_models_backup.tar.gz -C /dst && sha256sum /dst/*.onnx"

# Confirm loadability offline (--network none)
docker run --rm --network none `
  -v aeromap_models_restore_test:/app/storage/models:ro `
  aeromap-ai-main-web `
  python -c "import ai_intelligence as ai; print([(m['name'], m['loadable'], m['size_mb']) for m in ai.list_installed_models()])"

# Clean up temporary test volume
docker volume rm aeromap_models_restore_test
```

## 3. Production Restore Procedure (Fresh Server or Recovery)
1. Stop only `web` and `worker` (`docker compose stop web worker`).
2. Extract the verified `.tar.gz` into `aeromap-ai-main_aeromap_storage:/models`:
   ```powershell
   docker run --rm `
     -v aeromap-ai-main_aeromap_storage:/dst `
     -v "C:\AeroMapBackups\models:/backup:ro" `
     alpine:3.20 `
     sh -c "mkdir -p /dst/models && tar -xzf /backup/aeromap_models_backup.tar.gz -C /dst/models && sha256sum /dst/models/*.onnx"
   ```
3. Start `web` and `worker` (`docker compose start web worker`) and verify `/ai` displays `weights: 3` (`Loadable`).

## 4. Verified Drill Evidence (2026-12-27)
- **Archive created (read-only mount):** `aeromap_models_backup.tar.gz` (`150.4M`, SHA-256 `f163d4a8acedf8ead7a08a6e5e12a5422abaccd3360cedd968e0a0f32aa237f3`)
- **Restored into isolated volume `aeromap_models_restore_test` — SHA-256 exact match (3/3):**
  - `ef524e0bfb5d6d570dba3a2296b12fd2c01b1a00b2876d41a5457a1daf912fc1` — `building_segformer_b0_spacenet.onnx`
  - `7a3b96e3e76fc361521d1a48f82745b35f8c7db49284d0717aea18adafe6503c` — `road_unet_massachusetts_256.onnx`
  - `df5de85f83e5eff513277e9e01225f5ceeac8ef96f7cc7eb608b1f21724818b1` — `vegetation_openearthmap_unet.onnx`
- **Offline ONNX Runtime load test (`--network none`):** `3/3` returned `loadable=True` (`14.32`, `118.39`, `29.61` MiB). Temporary volume & archive cleaned up after test.
