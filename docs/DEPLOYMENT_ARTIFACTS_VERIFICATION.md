# Security Architecture: Verifiable Deployment Artifacts & Model Integrity

**Initiative**: #151 - Security Hardening
**Tracking Plan**: I1 (F6, F8) | **Priority**: P1
**Associated Design Decision**: D3 (Hosting, Operations & Cutover)
**GitHub Reference**: `Closes #166`

---

## 1. Executive Summary

Document IA processes sensitive user documents using Python dependencies, native system libraries (Tesseract OCR, libmagic, OpenCV, Zlib), and pre-trained AI/OCR model weights (`yolov8m-world.pt`, `ViT-B-32.pt`, `qrdet-s.pt`, `fra.traineddata`).

Prior to Issue #166:
- Model weights were downloaded during `post_compile` by instantiating `YOLOWorld()` and `QRDetector()` (which immediately executed `torch.load` / `pickle` without cryptographic digest verification) or via unverified `curl` calls against moving branches (`main`).
- Calling `YOLOWorld.set_classes()` at runtime triggered an implicit `clip.load("ViT-B/32")` download (~338 MiB `ViT-B-32.pt`) from `openaipublic.azureedge.net`.
- Cached weights in `.models/` were never re-verified across builds.
- Runtime model loading (`yoloworld_crop.py`, `extract_barcode_2ddoc_data.py`, `main.py`) did not verify SHA-256 digests before deserialization, allowed implicit runtime network downloads when files were missing, and logged a non-fatal warning in `_prewarm_models()` (*fail-open*).
- Container images and system packages were not locked by a reproducible cryptographic manifest.

This document specifies the architecture implemented for **I1 (#166)**:
1. **Cryptographic Pinning & Fail-Closed Runtime Verification (`model_artifacts.py`)**: All four AI/OCR artifacts are pinned to immutable upstream URLs, SHA-256 digests, and exact byte sizes, and verified at build time, container startup, and before any `torch.load`, `clip.load`, or Tesseract execution.
2. **Offline Execution Enforcement (`yoloworld_crop.py`)**: `YOLO_OFFLINE="true"` and `YOLO_CONFIG_DIR="/tmp/Ultralytics"` are enforced, `ultralytics` `WEIGHTS_DIR` is pointed at the verified `.models/` directory, and the active `set_classes()` state is cached under a reentrant lock so `clip.load` never triggers runtime network downloads.
3. **Unified Python Workspace Lock (`uv.lock`)**: All direct and transitive Python dependencies across the monorepo are locked in the root `uv.lock`, with `pyright` isolated to `dev` dependency groups and `uv run --no-project` enforced in `post_compile`.
4. **Hardened Multi-Stage Nix Container Artifacts (`flake.nix` + `flake.lock` + `Dockerfile`)**: System packages (`python314`, `tesseract`, `file`/`libmagic`, `glib`, `libGL`, `zlib`, `openssl`, `cacert`) and model derivations (`pkgs.fetchurl`) are locked in `flake.lock`. All 6 role-specific container images are built in multi-stage Dockerfiles (`nixos/nix:2.28.5` pinned by SHA-256 digest as `builder`, exporting only the strict `nix-store -qR /nix-env` runtime closure into `FROM scratch`) with zero build tools (`nix`, `uv`, `git`) at runtime and read-only `/app`, `.venv`, and `.models/` owned by `root:root` (`0:0`) for UID `10001:10001`.

---

## 2. Pinned AI & OCR Model Artifacts

All model artifacts are defined in [`document-ia-worker/src/document_ia_worker/core/model_artifacts.py`](../document-ia-worker/src/document_ia_worker/core/model_artifacts.py) and mirrored in [`flake.nix`](../flake.nix):

| Artifact Key | File Name | Relative Path in `.models/` | Immutable Source URL | SHA-256 Digest | Size (Bytes) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `yoloworld` | `yolov8m-world.pt` | `yolov8m-world.pt` | `https://github.com/ultralytics/assets/releases/download/v8.4.0/yolov8m-world.pt` | `8ede3cfa80c243608a9ef14d54f55030efc9d7a8635af245fc6d67efdf294aaa` | `58,610,242` |
| `clip` | `ViT-B-32.pt` | `clip/ViT-B-32.pt` | `https://openaipublic.azureedge.net/clip/models/40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af/ViT-B-32.pt` | `40d365715913c9da98579312b702a82c18be219cc2a73407c4526f58eba950af` | `353,976,522` |
| `qrdet` | `qrdet-s.pt` | `qrdet/qrdet-s.pt` | `https://github.com/Eric-Canas/qrdet/releases/download/v2.0_release/qrdet-s.pt` | `50a9113970a878a51206d5caabcc2c758856f751944199a2c371d872fd768af1` | `23,970,659` |
| `tesseract_fra` | `fra.traineddata` | `tessdata/fra.traineddata` | `https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/fra.traineddata` | `ced037562e8c80c13122dece28dd477d399af80911a28791a66a63ac1e3445ca` | `1,130,365` |

### Role of `ViT-B-32.pt` and Scalingo Slug Size Note
- **Why `ViT-B-32.pt` is pinned**: When `YOLOWorld.set_classes([class_name])` is called in `yoloworld_crop.py`, Ultralytics invokes `clip.load("ViT-B/32", download_root=str(WEIGHTS_DIR / "clip"))`. Pinning `ViT-B-32.pt` under `.models/clip/ViT-B-32.pt` and pointing Ultralytics `WEIGHTS_DIR` and `SETTINGS["weights_dir"]` to the verified `.models/` root guarantees zero implicit downloads at runtime.
- **Scalingo slug size impact**: `ViT-B-32.pt` adds ~338 MiB to `.models/` (bringing the 4 bundled model artifacts to ~418 MiB total). When deploying via the Scalingo Python buildpack, monitor compressed slug size limits if additional models or large dependencies are introduced.
- **QRDet release marker**: `qrdet/current_release.txt` is written and verified with exact content `https://github.com/Eric-Canas/qrdet/releases/download/v2.0_release` (without trailing newline) so `QRDetector` never attempts an outbound HTTP check at runtime.

---

## 3. Verification Lifecycle (Buildpack & Nix Container -> Runtime)

```mermaid
sequenceDiagram
    autonumber
    participant Build as Build (Scalingo post_compile / Nix Docker build)
    participant Manifest as SHA-256 Manifest (model_artifacts.py & flake.nix)
    participant Store as Local Storage (.models/)
    participant Boot as Worker Startup (start_worker.sh & main.py)
    participant Loader as Runtime Loaders (YOLOWorld / CLIP / QRDetector / Tesseract)

    Build->>Manifest: Read pinned URLs, expected sizes & SHA-256 digests
    alt Cached artifact exists in .models/
        Build->>Store: Verify size & SHA-256 of cached file
        alt Digest or size mismatch
            Build->>Store: Remove corrupted file & re-download from allowlisted HTTPS host to .part temp file
        end
    else Artifact missing
        Build->>Store: Download raw bytes to .part temp file (max_bytes enforced, no torch.load)
    end
    Build->>Store: Verify size & SHA-256 of .part before atomic rename + write current_release.txt
    Note over Build,Store: Any digest/size/host mismatch aborts the build immediately (exit 1)

    Boot->>Manifest: model_artifacts --verify on .models/
    Note over Boot: Missing or altered artifact -> exit 1 (Fail-Closed)
    Boot->>Loader: _prewarm_models_and_trust_store() at worker startup (loads YOLO-World + set_classes(["book"]) + CLIP + QRDet + 2D-Doc PKI trust store)
    Loader->>Manifest: verify_file_sha256() before any torch.load(), clip.load(), or OCR call
    Note over Loader: Implicit runtime downloads are strictly forbidden (YOLO_OFFLINE=true)
```

### Runtime Verification API

- `get_default_models_dir() -> Path`:
  Resolves `MODELS_DIR` from the environment with fallback to `DEFAULT_MODELS_DIR` (`document-ia-worker/.models`).
- `verify_file_sha256(path: Path, expected_sha256: str, artifact_name: str, expected_size_bytes: int | None = None) -> Path`:
  Validates file existence, regular file status, exact `expected_size_bytes` (when provided), and SHA-256 digest (wrapping any `OSError` into `ModelArtifactIntegrityError` so callers cannot fail open). Caches verified results in memory keyed by `(resolved_path, st_mtime_ns, st_size, expected_sha256)`.
- `resolve_and_verify_yoloworld_path(models_dir: Path | None = None) -> Path`:
  Called by `get_yoloworld_model()` in `yoloworld_crop.py` prior to `YOLOWorld(str(verified_path))`.
- `resolve_and_verify_clip_path(models_dir: Path | None = None) -> Path`:
  Supports `CLIP_WEIGHTS_PATH` and `MODELS_DIR`; called by `ensure_yoloworld_classes()` / `detect_boxes()` in `yoloworld_crop.py` and `_prewarm_models_and_trust_store()` in `main.py` prior to `set_classes()`.
- `resolve_and_verify_qrdet_dir(model_size: str = "s", models_dir: Path | None = None) -> Path`:
  Called by `_get_qrdet_detector()` in `extract_barcode_2ddoc_data.py` prior to `QRDetector(...)`. Rejects any unpinned `model_size`.
- `resolve_and_verify_tesseract_lang_data(lang: str = "fra", models_dir: Path | None = None) -> Path | None`:
  Called by `_prewarm_models_and_trust_store()` in `main.py` and `ExtractContentOcrStep._prepare_step()` in `extract_content_ocr.py`.
- `_download_file(url: str, destination: Path, *, max_bytes: int | None = None) -> None`:
  Enforces HTTPS, an explicit allowlist of upstream hostnames (`github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `openaipublic.azureedge.net`), and streaming byte-limit enforcement.

### CLI Usage

```bash
# Download missing or repair corrupted artifacts in .models/ and verify SHA-256 digests
PYTHONPATH=document-ia-worker/src uv run --no-project python -m document_ia_worker.core.model_artifacts \
  --download-and-verify \
  --models-dir document-ia-worker/.models

# Strictly verify existing artifacts without network access (returns 0 if valid, 1 otherwise)
PYTHONPATH=document-ia-worker/src uv run --no-project python -m document_ia_worker.core.model_artifacts \
  --verify \
  --models-dir document-ia-worker/.models

# Print JSON inventory of verified model artifacts
PYTHONPATH=document-ia-worker/src uv run --no-project python -m document_ia_worker.core.model_artifacts \
  --print-inventory \
  --models-dir document-ia-worker/.models
```

---

## 4. Reproducible Multi-Stage Nix Container Artifacts & Dual-Registry CD Pipeline (GHCR + Scaleway)

To eliminate unpinned OS package installation (`apt-get`), strip build tools from production containers, and satisfy target hosting requirements (**Decision D3**, including Scaleway Kapsule Kubernetes nodes), all 6 deployment images are built for **`linux/amd64`** using **multi-stage Nix** (`flake.nix` + `flake.lock`) and locked `uv sync`:

1. **Pinned Builder Stage**: `FROM nixos/nix:2.28.5@sha256:e2bff159b88c242722022a273d3832a4392f01dba35b796204d852b89042526e AS builder` builds the role's `runtime-*` environment (without `uv` or `git`) and `build-tools` separately. Python dependencies are cached in two layers (`uv sync --locked --no-dev --no-install-workspace` on manifests, then `uv sync --locked --no-dev --no-editable` on source code).
2. **Minimal `FROM scratch` Runtime Stage**: Only the strict Nix runtime closure (`nix-store -qR /nix-env`) and `/app` are copied into `FROM scratch`. Neither `nix`, `uv`, nor `git` is present in any production image, and model weights in `worker` are never duplicated in `/nix/store`.
3. **Least-Privilege Permissions**: `/app`, `.venv`, and `.models/` are owned by `root:root` (`0:0`) with read-only permissions for execution UID `10001:10001` (`chmod -R a-w,a+rX` on `.models/`). Only `/tmp`, `/home/appuser`, `/app/document-ia-evals/.streamlit` (for runtime `secrets.toml` generation), and `/app/document-ia-evals/src/document_ia_evals/static/review-pdfs` (for the PDF preview cache) are writable by `appuser`; all application source files remain read-only.
4. **Explicit Architecture Pinning (`linux/amd64`)**: `docker/build-push-action` explicitly pins `platforms: linux/amd64` with `load: true`, ensuring full binary compatibility with Scaleway Kapsule worker nodes (`DEV1-M`, `PRO2-XXS`).

| Component | GHCR Repository | Scaleway Private Registry (`SCW_REGISTRY_ENDPOINT`) | Dockerfile / Target | Role / Entrypoint |
| :--- | :--- | :--- | :--- | :--- |
| `document-ia-api` | `ghcr.io/etalab-ia/document-ia-api` | `<endpoint>/document-ia-api` | `document-ia-api/Dockerfile` *(default)* | FastAPI / Gunicorn + Uvicorn workers (`main:app`) |
| `document-ia-worker` | `ghcr.io/etalab-ia/document-ia-worker` | `<endpoint>/document-ia-worker` | `document-ia-worker/Dockerfile` (`worker`) | Redis Stream worker + Tesseract + OpenCV + 4 verified models (`./bin/start_worker.sh`) |
| `document-ia-remove-ppi` | `ghcr.io/etalab-ia/document-ia-remove-ppi` | `<endpoint>/document-ia-remove-ppi` | `document-ia-worker/Dockerfile` (`remove_ppi`) | Cron job `0 3 * * *` (`src/document_ia_task_scheduler/task/remove_ppi/main.py`) |
| `document-ia-replicate-analytics` | `ghcr.io/etalab-ia/document-ia-replicate-analytics` | `<endpoint>/document-ia-replicate-analytics` | `document-ia-worker/Dockerfile` (`replicate_analytics`) | Cron job `0 5 * * *` (`src/document_ia_task_scheduler/task/replicate_analytics/main.py`) |
| `document-ia-evals` | `ghcr.io/etalab-ia/document-ia-evals` | `<endpoint>/document-ia-evals` | `document-ia-evals/Dockerfile` *(default)* | Streamlit evaluation dashboard (`./start_evals.sh`) |
| `document-ia-auto-scaler` | `ghcr.io/etalab-ia/document-ia-auto-scaler` | *Excluded (replaced by KEDA on Kapsule)* | `document-ia-auto-scaler/Dockerfile` *(default)* | Queue-lag auto-scaler daemon (`python -m document_ia_auto_scaler.main`) |

### Local Build & Verification Commands

```bash
# Build all 6 linux/amd64 images from the repository root
docker build --platform linux/amd64 -f document-ia-api/Dockerfile -t document-ia-api:local .
docker build --platform linux/amd64 -f document-ia-worker/Dockerfile --target worker -t document-ia-worker:local .
docker build --platform linux/amd64 -f document-ia-worker/Dockerfile --target remove_ppi -t document-ia-remove-ppi:local .
docker build --platform linux/amd64 -f document-ia-worker/Dockerfile --target replicate_analytics -t document-ia-replicate-analytics:local .
docker build --platform linux/amd64 -f document-ia-evals/Dockerfile -t document-ia-evals:local .
docker build --platform linux/amd64 -f document-ia-auto-scaler/Dockerfile -t document-ia-auto-scaler:local .
```

### Multi-Environment Continuous Delivery & Scaleway Registry Retention

CD orchestration and Scaleway Container Registry retention are modularized across shared stdlib Python scripts and a reusable GitHub Actions workflow to eliminate YAML duplication and keep all planning, release-note, PR preview comment, and retention logic covered by `ruff`, `pyright`, and `pytest`:

- [`.github/workflows/document-ia-ci.yml`](../.github/workflows/document-ia-ci.yml): Full CI suite (Ruff lint/format, Pytest across all 6 subprojects, Gitleaks secret scanning, `uv` workspace lock check, and non-blocking Pyright).
- [`.github/workflows/document-ia-cd.yml`](../.github/workflows/document-ia-cd.yml): Multi-environment CD pipeline (`release`, `push` on `sandbox`/`develop`, `pull_request` labeled `build-preview` on internal PRs, and `workflow_dispatch`), verifying existing `document-ia API CI` Check Runs in `plan` via the GitHub API before any container build (without re-running tests).
- [`.github/workflows/_scw-registry-prune.yml`](../.github/workflows/_scw-registry-prune.yml): Reusable `workflow_call` workflow encapsulating Scaleway registry pruning (`contents: read`, sparse checkout pinned to the trusted default branch via `inputs.script_ref || github.event.repository.default_branch`, fail-closed checks, and Step Summary).
- [`.github/workflows/registry-cleanup.yml`](../.github/workflows/registry-cleanup.yml): Automated cleanup on closed internal PRs (`pull_request: types: [closed]`), weekly TTL safety net (`schedule: "0 4 * * 0"`), and manual `workflow_dispatch` (default `dry_run: true`).
- [`scripts/cd_workflow_tools.py`](../scripts/cd_workflow_tools.py): Zero-dependency Python stdlib CLI powering the `plan` dynamic-matrix job, `update-release-notes`, and `comment-pr-preview`.
- [`scripts/prune_scw_registry.py`](../scripts/prune_scw_registry.py): Zero-dependency Python stdlib client for Scaleway Container Registry API v1 with double fail-closed allowlists and HTTP redirect blocking (`_NoRedirectHandler`) to protect `X-Auth-Token`.

```mermaid
flowchart TD
    TRIG["Triggers: release (released) / push (sandbox, develop) / pull_request (labeled: build-preview, internal PRs) / workflow_dispatch"] --> PLAN

    subgraph PLAN["Job 1: plan (timeout: 20m)<br/>permissions: contents: read, pull-requests: read, checks: read"]
        P1["scripts/cd_workflow_tools.py plan<br/>- Semver v* & origin/main ancestry (release)<br/>- Label build-preview + internal repo + PR head SHA check (pull_request)<br/>- PR auto-detection or pr_number check (dispatch)<br/>- Fail-fast SCW_REGISTRY_ENDPOINT & SCW_REGISTRY_SECRET_KEY check<br/>- Verify existing document-ia API CI Check Runs via GitHub API (pull_request & push develop; fail-fast if failed, bounded wait if in progress, never re-runs CI)<br/>- Dynamic matrix (5 or 6 images)"]
    end

    PLAN -->|"needs: [plan]<br/>strategy.matrix: fromJson(needs.plan.outputs.matrix)"| BUILD

    subgraph BUILD["Job 2: build-verify-and-publish (5 or 6 runners)<br/>permissions: contents: read, packages: write"]
        B1["Build Nix image (platforms: linux/amd64, load: true)"] --> B2["Hardening + Negative Integrity + Offline Smoke Tests"]
        B2 --> B3["Push GHCR (if ghcr_should_push == true)"]
        B3 --> B4["Push Scaleway (if scw_should_push == true — NEVER :latest)"]
        B4 --> B5["Generate JSON inventory + Step Summary + Upload artifact"]
    end

    BUILD -->|"if: success() && release"| REL["Job 3a: update-release-notes<br/>permissions: contents: write<br/>(scripts/cd_workflow_tools.py update-release-notes)"]
    BUILD -->|"if: success() && push develop"| PRUNE["Job 3b: prune-staging<br/>uses: ./.github/workflows/_scw-registry-prune.yml<br/>(mode: staging, keep_staging: 2)"]
    BUILD -->|"if: always() && pull_request (build-preview, internal repo)"| FINPR["Job 3c: finalize-pr-preview<br/>permissions: contents: read, pull-requests: write<br/>(on build success: scripts/cd_workflow_tools.py comment-pr-preview;<br/>always: gh pr edit --remove-label build-preview)"]

    CL["registry-cleanup.yml<br/>(PR closed / weekly cron / manual)"] -->|"uses: ./.github/workflows/_scw-registry-prune.yml"| RW["_scw-registry-prune.yml<br/>-> scripts/prune_scw_registry.py"]
```

#### Environment Tagging & Image Scope Matrix

Let `short_sha` be the first 7 hex characters of `GITHUB_SHA` and `sha12` the first 12:

| Trigger Event | Built Images (Dynamic Matrix) | GHCR Push | Scaleway Push | Scaleway Tags | Post-Job |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `release` (`released`) | **6** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`, `auto-scaler`) | **6** (`<tag>`, `sha-<12>`, `latest`) | **5** (`!= auto-scaler`) | `<release_tag>`, `sha-<12>` *(never `:latest`)* | `update-release-notes` |
| `push` on `sandbox` | **5** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`) | No | **5** | `sandbox-<short_sha>` | None *(protected)* |
| `push` on `develop` | **5** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`) | No | **5** | `staging-<short_sha>` | `prune-staging` (`keep=2`) |
| `pull_request` (`labeled: build-preview`, internal PRs only) | **5** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`) | No | **5** | `pr-<num>-<head_short_sha>` | `finalize-pr-preview` *(idempotent PR comment with Scaleway tags/digests + remove label; cleaned on PR close / 7d TTL)* |
| `workflow_dispatch` (`push_to_scaleway=true`) | **5** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`) | No | **5** | `pr-<num>-<short_sha>` *(auto-detected or explicit `pr_number`, fallback `pr-<short_sha>`)* | None *(cleaned on PR close / 7d TTL)* |
| `workflow_dispatch` (`push_to_scaleway=false`) | **5** (`api`, `worker`, `remove-ppi`, `replicate-analytics`, `evals`) | No | No | *(dry-run verification only)* | None |

> Using `pull_request` (`types: [labeled]`, never `pull_request_target`) gated on `github.event.pull_request.head.repo.full_name == github.repository` (and verified fail-closed in `scripts/cd_workflow_tools.py`) alongside `workflow_dispatch` guarantees that external fork pull requests can never access `SCW_REGISTRY_SECRET_KEY`.

#### Repository Configuration Required for Scaleway Publishing & Retention

| GitHub Setting | Name | Example / Format | Security / Fail-Closed Behavior |
| :--- | :--- | :--- | :--- |
| Repository Variable | `SCW_REGISTRY_ENDPOINT` | `rg.fr-par.scw.cloud/registry-documentia-shared` | Must strictly match the Scaleway host allowlist `rg.<region>.scw.cloud/<namespace>` (without `http(s)://`, `//`, extra path segments, or trailing `/`) to prevent `SCW_REGISTRY_SECRET_KEY` exfiltration to third-party registries. Empty or malformed values abort the `plan` or `prune` job (`exit 1`) before any Docker build or push. |
| Repository Secret | `SCW_REGISTRY_SECRET_KEY` | Scaleway IAM API secret key (`ContainerRegistryFullAccess` on `fr-par`, `username: nologin`) | Checked as non-empty in `plan` (fail-fast before builds/GHCR push) and in `_scw-registry-prune.yml`. Passed only via environment variables, never CLI args, and never echoed or logged (redacted from HTTP errors). Docker credentials are automatically logged out by `docker/login-action`. |

#### Execution Stages & Least-Privilege Controls

All workflows enforce `permissions: {}` at root, zero `${{ ... }}` interpolation inside `run:` blocks, and 40-character commit SHA pinning on every third-party action:

1. **Dynamic Matrix Planning, Fail-Fast Guardrails & Existing CI Check-Run Verification (`plan` -> `scripts/cd_workflow_tools.py plan`)**:
   - Runs once per workflow execution (`timeout-minutes: 20`, `permissions: { contents: read, pull-requests: read, checks: read }`) to avoid spawning an unnecessary runner for `auto-scaler` outside production releases.
   - On `release`, enforces lowercase semver (`^v[0-9]+\.[0-9]+\.[0-9]+([.-][0-9A-Za-z.-]+)?$`) and `origin/main` ancestry via `git merge-base --is-ancestor`, failing closed otherwise.
   - On `pull_request` (`types: [labeled]`), gated at the job level by `github.event.label.name == 'build-preview' && github.event.pull_request.head.repo.full_name == github.repository` and enforced fail-closed inside `compute_plan()` (verifying `PR_LABEL_NAME == 'build-preview'`, `PR_HEAD_REPO == GITHUB_REPOSITORY`, `PR_NUMBER` against `^[1-9][0-9]*$`, and `PR_HEAD_SHA` against 40-char hex SHA) to emit the 5 Scaleway-supported images tagged `pr-<num>-<head_short_sha>`.
   - On `workflow_dispatch`, validates an explicit `pr_number` (`^[1-9][0-9]*$`) or auto-detects a unique open PR on the current branch via the GitHub REST API (falling back to `pr-<short_sha>`).
   - Validates `SCW_REGISTRY_ENDPOINT` and `SCW_REGISTRY_SECRET_KEY` fail-fast whenever at least one matrix image targets Scaleway.
   - **Existing CI Check-Run Gate (no duplicate CI runs)**: On `pull_request` (`build-preview`, targeting `PR_HEAD_SHA || GITHUB_SHA`) and `push` on `develop` (`GITHUB_SHA`), queries `GET /repos/{owner}/{repo}/commits/{sha}/check-runs` to verify that all 8 blocking checks from `document-ia API CI` (`Ruff lint and Pytest` for all 6 subprojects, `Gitleaks (historique complet)`, and `uv (verrou de workspace)`) have `status == "completed"` and `conclusion == "success"` (deduplicating re-runs by highest `id`). It fails fast immediately (0s wait) if any required check failed, succeeds immediately if all 8 are already green, and polls with a bounded timeout (`15s` interval, up to `15m`) if CI is still starting or `in_progress` — without ever re-running unit tests. `sandbox` pushes and manual `workflow_dispatch` runs are not blocked by this check.
2. **Build, Hardening, Verification & Dual-Registry Push (`build-verify-and-publish`)**:
   - Environment-agnostic matrix job (`needs: [plan]`, `permissions: { contents: read, packages: write }`) executing `platforms: linux/amd64` Nix builds, container hardening checks, worker negative model-integrity tests, and offline smoke tests (`--network none`).
   - Pushes to GHCR only when `matrix.ghcr_should_push == 'true'` and to Scaleway only when `matrix.scw_should_push == 'true'`, extracting exact registry digests with fixed-string `.RepoDigests` filtering (`grep -F`).
   - Emits per-component JSON inventories (`dist/inventory/<artifact>-inventory.json`), uploads `inventory-<artifact>`, and writes GHCR/Scaleway digests to `$GITHUB_STEP_SUMMARY`.
3. **Automated Release Enrichment (`update-release-notes` -> `scripts/cd_workflow_tools.py update-release-notes`)**:
   - Runs only on `success() && github.event_name == 'release'`; it is the **only** job granted `permissions: { contents: write }` (using sparse-checkout on `scripts/cd_workflow_tools.py` with `persist-credentials: false`).
   - Downloads all 6 `inventory-*` artifacts, verifies component completeness and `git_sha` consistency, generates `dist/release-images-inventory.json`, idempotently updates the GitHub Release body between `<!-- document-ia-cd-images:start -->` and `<!-- document-ia-cd-images:end -->`, and uploads `release-images-inventory.json` (`--clobber`).
4. **PR Preview Commenting & Automatic Label Removal (`finalize-pr-preview` -> `scripts/cd_workflow_tools.py comment-pr-preview`)**:
   - Isolated post-execution job running on `always() && github.event_name == 'pull_request' && github.event.label.name == 'build-preview' && github.event.pull_request.head.repo.full_name == github.repository`, granted strictly `permissions: { contents: read, pull-requests: write }`.
   - When `needs.build-verify-and-publish.result == 'success'`, performs a sparse checkout of `scripts/cd_workflow_tools.py` (`persist-credentials: false`), downloads the 5 `inventory-*` artifacts into `dist/inventory`, and runs `comment-pr-preview` to idempotently post or update (via `<!-- document-ia-cd-preview -->`) a PR comment listing each Scaleway-supported image, its full Scaleway tag (`<endpoint>/<artifact>:pr-<N>-<head_short_sha>`), its immutable digest (`@sha256:...`), the workflow run link, and the automatic retention notice.
   - Always (`if: ${{ always() }}`) removes the `build-preview` label via `gh pr edit "${PR_NUMBER}" --remove-label "build-preview" || true` — even when `plan` fails due to a red CI check — so reviewers or authors can re-trigger a preview build on subsequent commits with a single click.
5. **Scaleway Container Registry Retention (`scripts/prune_scw_registry.py` & `_scw-registry-prune.yml`)**:
   - **Trusted script checkout**: `_scw-registry-prune.yml` checks out `scripts/prune_scw_registry.py` from `inputs.script_ref || github.event.repository.default_branch` (with `persist-credentials: false`), ensuring `cleanup-pr` on closed PRs always executes the reviewed script from the protected default branch rather than unreviewed PR code.
   - **HTTP redirect blocking**: `ScalewayRegistryClient` uses a custom `OpenerDirector` with `_NoRedirectHandler` that fails closed on any 3xx redirect so the `X-Auth-Token` header is never forwarded to another origin.
   - **Strict image allowlist**: Only touches the 5 Document IA images (`document-ia-api`, `document-ia-worker`, `document-ia-remove-ppi`, `document-ia-replicate-analytics`, `document-ia-evals`) within the exact matching namespace (`registry-documentia-shared`); `metabase` and any other registry image are never queried for deletion.
   - **Strict deletable-tag allowlist (double fail-closed guard)**: Only `staging-*` and `pr-*` tags can ever be deleted; `v*`, `sandbox-*`, `sha-*`, `latest`, and unknown tags are unconditionally protected both during candidate selection and by a final pre-`DELETE` assertion. Tags with `status == "deleting"` or missing/invalid `created_at` timestamps are safely skipped.
   - **Three retention triggers**:
     - Post-push on `develop` (`prune-staging`, only on `success()`): `--mode staging --keep-staging 2` (retains current + `N-1` for rollback).
     - Closed internal PR (`registry-cleanup.yml` -> `cleanup-pr`, excluding forks via `head.repo.full_name == github.repository`): `--mode pr-closed --pr-number <N>` (strict prefix `pr-<N>-`, never matching `pr-<N>0-*`).
     - Weekly cron (`0 4 * * 0` UTC) & manual dispatch (`registry-cleanup.yml` -> `cleanup-scheduled`, default `dry_run: true`): `--mode ttl --pr-max-age-days 7 --keep-staging 2`.

```bash
# Local dry-run inspection of Scaleway registry retention (requires SCW_REGISTRY_SECRET_KEY in env)
python3 scripts/prune_scw_registry.py   --endpoint rg.fr-par.scw.cloud/registry-documentia-shared   --mode ttl --pr-max-age-days 7 --keep-staging 2 --dry-run
```

---

## 5. Procedure for Updating a Pinned Model Artifact

To update any of the four pinned model weights (`yolov8m-world.pt`, `ViT-B-32.pt`, `qrdet-s.pt`, or `fra.traineddata`):

1. **Select an Immutable Upstream Release**:
   - Only immutable version tags, content-addressed URLs, or commit SHAs from authorized upstream hosts (`github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `openaipublic.azureedge.net`) are permitted. Moving branch references (such as `main` or `latest`) are prohibited.
2. **Compute and Verify the SHA-256 Digest**:
   ```bash
   curl -fSL "<IMMUTABLE_RELEASE_URL>" -o /tmp/candidate_artifact
   shasum -a 256 /tmp/candidate_artifact
   wc -c /tmp/candidate_artifact
   ```
3. **Update Both Manifests Atomically**:
   - Update `url`, `sha256`, and `size_bytes` in [`document-ia-worker/src/document_ia_worker/core/model_artifacts.py`](../document-ia-worker/src/document_ia_worker/core/model_artifacts.py).
   - Update the matching `pkgs.fetchurl` block (`url` and `sha256`) in [`flake.nix`](../flake.nix).
4. **Refresh Local Cache & Run Parity Tests**:
   ```bash
   PYTHONPATH=document-ia-worker/src uv run --no-project python -m document_ia_worker.core.model_artifacts \
     --download-and-verify --models-dir document-ia-worker/.models
   cd document-ia-worker && uv run pytest tests/unit/test_model_artifacts_integrity.py tests/unit/test_extract_content_ocr_step.py tests/unit/test_extract_barcode_data.py tests/unit/test_yoloworld_crop.py
   ```

---

## 6. Dual Delivery Path (Scalingo Buildpack vs. Nix Containers) & Reproducibility Scope

### 6.1. Current Scalingo Hosting (Buildpack Path)
On Scalingo, deployments run through the Python buildpack:
- Python dependencies are installed from the locked root [`uv.lock`](../uv.lock).
- [`document-ia-worker/bin/post_compile`](../document-ia-worker/bin/post_compile) invokes `python -m document_ia_worker.core.model_artifacts --download-and-verify` using `uv run --no-project` (preventing any secondary dependency resolution) and verifies SHA-256 digests and sizes even when `.models/` is restored from the Scalingo build cache.
- [`document-ia-worker/bin/start_worker.sh`](../document-ia-worker/bin/start_worker.sh) exports `YOLO_OFFLINE="true"`, `YOLO_CONFIG_DIR="/tmp/Ultralytics"`, and `CLIP_WEIGHTS_PATH`, and along with `_prewarm_models_and_trust_store()` re-verifies all four SHA-256 digests and loads the bundled 2D-Doc PKI trust store at boot before loading weights into memory.

### 6.2. Verifiability vs. Bit-for-Bit Reproducibility
- **Guaranteed Verifiability**: Every input to the build is cryptographically pinned (`flake.lock` NAR hashes for Nix system packages, `uv.lock` wheel/sdist SHA-256 hashes for Python packages, and SHA-256 digests + byte sizes for all four AI/OCR models). Each CD release run publishes the resulting container image digest (`sha256:...`), GHCR `repo_digest`, Scaleway `scw_repo_digest`, per-component inventory JSON artifacts, and a consolidated `release-images-inventory.json` asset attached to the GitHub Release.
- **Explicit Scope Limit on Bit-for-Bit Reproducibility**: While input derivations are locked via Nix and `uv.lock`, Docker/BuildKit layer assembly (`RUN uv sync` filesystem timestamps and OCI layer metadata) is **not** claimed to be bit-for-bit identical across independent builds unless explicitly measured. Consumers and operators must verify deployments against the published Scaleway / GHCR immutable image digests (`@sha256:...`) and the release inventory artifact.
