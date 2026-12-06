# File Storage Scalability & Evolution Plan

> **Status:** Phase 1A Implemented (CE 2.0.0); Phase 1B / Phase 2 / Phase 3 in backlog  
> **Database Migration:** None required for Phase 1A  
> **Related Docs:** `docs/features/file-storage.md`, `docs/tech_stack_guidelines.md`, `plans/todo/k8s_horizontal_scaling_architecture_plan.md`

---

## 1. Context & Current Storage Layout

ConeShare separates metadata/access control (Django) from physical file I/O (Go file service in `core/main.go`, persisting under `STORAGE_PATH`, default `/storage`).

- **Original files (`generate_storage_key` in `backend/documents/services.py:287-295`):**
  - Currently stored as `<organization_id>/<uuid[:2]>/<uuid[2:]><ext>` (256 hash buckets per organization).
  - Persisted as full relative paths in `DocumentVersion.original_storage_key` (and initially `DocumentVersion.storage_key`).
- **Derived preview assets (lazy-rendered on first preview):**
  - **Office (`doc`/`docx`/`ppt`/`pptx`):** LibreOffice produces `<base>.pdf` (`backend/documents/tasks.py:85`), followed by Poppler page JPEGs `<base>_page_<N>.jpg` (`backend/documents/tasks.py:314`).
  - **PDF:** Poppler streams page JPEGs `<base>_page_<N>.jpg` (`backend/documents/tasks.py:314`), capped by `MAX_PREVIEW_PAGES = 100` (`backend/backend/settings.py:613`).
  - **Images:** Standard web images (`jpg`, `png`, `gif`, `webp`) are served directly without derived files (`backend/documents/renderers/direct_image.py`); HEIC/HEIF files are transcoded to `<base>_page_1.jpg` (`backend/documents/tasks.py:642`).
  - **Video:** FFmpeg writes HLS playlists and `.ts` segments under a dedicated subdirectory `<base>_hls/playlist.m3u8` + `*.ts` (`backend/documents/tasks.py:552-573`). Go serves them via `/files/preview/{token}/*` and removes the directory via `os.RemoveAll` when the directory suffix is `_hls` (`core/main.go:299-308`).

---

## 2. Scalability Bottlenecks at High File & Page Volumes

1. **Flat per-page files in 256-bucket directories:** Unlike video (`<base>_hls/`), PDF/Office/HEIC page JPEGs (`<base>_page_N.jpg`) are flat siblings inside `<organization_id>/<xx>/`. At 100k+ multi-page documents or a raised `MAX_PREVIEW_PAGES` (e.g., 500 pages), bucket directories grow to tens/hundreds of thousands of entries—slowing `ls`, `rsync`, backups, and filesystem scans while accelerating inode consumption.
2. **Serial per-file HTTP deletion (`O(N)` requests):** Document deletion (`delete_document_and_files`), folder deletion (`delete_folder_and_contents`), and force preview rebuild (`DocumentViewSet.rebuild_preview`) iterate over every `DocumentPage.storage_key` and issue synchronous `POST /internal/v1/delete-file` requests. Deleting a 500-page PDF triggers 501 HTTP calls; deleting a folder of large PDFs can trigger thousands of calls and risk `504` timeouts.
3. **Serial per-page DB inserts during rendering:** `generate_pdf_pages_task` (`backend/documents/tasks.py:313-329`) runs `DocumentPage.objects.create()` on every page iteration instead of batching inserts.
4. **Stateful in-memory `tokenStore` & single-node POSIX disk (`core/main.go:58-61`):** Global mutex-guarded `tokenStore` map grows with multi-page preview URL generation and prevents multi-replica Go deployment; local POSIX disk caps single-host capacity.
5. **`DocumentPage` table & JSON payload growth:** Every rendered page adds a row with `page_links` and full-page `pdftotext` layout JSON (`metadata.text_content`).

---

## 3. Phase 1A — CE 2.0.0 Implementation Spec (Low Risk, 100% Backward Compatible)

Phase 1A delivers the three highest-leverage, lowest-risk structural upgrades ahead of CE 2.0.0 so all new files and page renders immediately adopt the scalable layout without touching preview URL contracts or synchronous deletion semantics.

### 3.1 Backward Compatibility & Coexistence Guarantees

Old 3-segment keys (`<org>/<xx>/<uuid30><ext>`) and legacy flat page keys (`<base>_page_<N>.jpg`) coexist indefinitely with new 4-segment keys (`<org>/<xx>/<yy>/<uuid28><ext>`) and `<base>_pages/page_<N>.jpg` with **zero DB migrations and zero physical file backfill**:

- **Opaque persisted keys:** `Document`, `DocumentVersion`, and `DocumentPage` store complete relative `storage_key` strings; runtime code never reconstructs paths from depth assumptions.
- **Zero filename collisions on disk:** Under `<org>/<xx>/`, new 2-character hex subdirectories (`<yy>/`) cannot collide with legacy 30-character hex filenames (`<uuid30>.<ext>`).
- **Depth-agnostic validation & I/O:**
  - `validate_storage_key` (`backend/documents/services.py:298-325`) verifies organization prefix and path traversal only—not segment count.
  - `core/main.go` `handleUpload` (line 208) and `copyFileHandler` (line 434) call `os.MkdirAll(filepath.Dir(...), 0755)`, auto-creating the second bucket level on demand.
  - `core/main.go` `handleDownload` (lines 505-561) resolves `filepath.Join(StoragePath, cleanKey)` and checks confinement against both `storageRoot` and `filepath.Dir(info.StorageKey)`.
- **Derived assets follow their parent version:** All derived paths in `backend/documents/tasks.py` use `os.path.splitext(version.original_storage_key)`. Legacy documents rendered after upgrading derive cleanly beside their existing path; new documents derive under the 2-level path.
- **Coordinated 2.0.0 upgrade note:** `backend` and `core` must be upgraded together so `core` recognizes `_pages` for `os.RemoveAll` before `backend` creates `_pages/` directories (all-in-one and docker-compose images ship both services in lockstep).

---

### 3.2 Workstream 1A.1 — Two-Level Hash Sharding (`256 → 65,536` Buckets)

- **File:** `backend/documents/services.py` (`generate_storage_key`, lines 287-295)
- **Change:**
  ```python
  def generate_storage_key(organization_id, file_name: str) -> str:
      """
      Generates a unique, two-level partitioned storage key for a new file.
      e.g., "org_.../a1/b2/c3d4...xyz.pdf"
      """
      file_id = uuid.uuid4().hex
      raw_ext = os.path.splitext(file_name)[1]
      file_ext = re.sub(r'[^a-zA-Z0-9._-]', '', raw_ext)
      return f"{organization_id}/{file_id[:2]}/{file_id[2:4]}/{file_id[4:]}{file_ext}"
  ```
- **Scope:** Automatically applies to all new uploads and document copies (`DocumentUploadRequestView`, `DocumentVersionUploadRequestView`, `FileRequestUploadRequestView`, `DataroomViewSet`, `copy_document`, cloud imports).

---

### 3.3 Workstream 1A.2 — `<base>_pages/` Subdirectory & Unified Directory Deletion

#### A. Go File Service (`core/main.go:299-308`)
- In `deleteFileHandler`, extend the recursive directory removal allowlist from `_hls` to both `_hls` and `_pages`:
  ```go
  if fileInfo.IsDir() {
      baseName := filepath.Base(cleanPath)
      if strings.HasSuffix(baseName, "_hls") || strings.HasSuffix(baseName, "_pages") {
          err = os.RemoveAll(cleanPath)
      } else {
          err = os.Remove(cleanPath)
      }
  } else {
      err = os.Remove(cleanPath)
  }
  ```
- Keep the `storageRoot` `safePrefix` confinement check unchanged (`docs/tech_stack_guidelines.md`, Rule 9) and keep `os.Remove` (refusing non-empty arbitrary directories) for all other directory names.

#### B. Page Rendering & Partial Rollback (`backend/documents/tasks.py`)
- Add shared helper:
  ```python
  def get_pages_dir_storage_key(original_storage_key: str) -> str:
      """Return the dedicated directory key for rendered page images."""
      base_path, _ = os.path.splitext(original_storage_key)
      return f"{base_path}_pages"
  ```
- **`generate_pdf_pages_task` (line 314):**
  - Write rendered JPEGs to `f"{pages_dir}/page_{page_num}.jpg"` instead of `f"{base_path}_page_{page_num}.jpg"`.
- **`transcode_heic_image_task` (line 642):**
  - Write transcoded preview JPEG to `f"{pages_dir}/page_1.jpg"` instead of `f"{base_path}_page_1.jpg"`, unifying all `DocumentPage` renderers under one directory convention.
- **`_discard_partial_pages(version, storage_keys)` (lines 223-230):**
  - Collapse any keys under a `*_pages/` directory via `collect_page_deletion_keys(storage_keys)` so a mid-render failure removes `<base>_pages` in a single `fileserver_client.delete_file(pages_dir)` call (while still supporting individual flat keys if passed).

#### C. Reference Checking & Directory Deletion Collapsing (`backend/documents/services.py`)
- Add helper:
  ```python
  def collect_page_deletion_keys(page_storage_keys: Iterable[str]) -> Set[str]:
      """
      Collapses page storage keys located inside dedicated `*_pages/` directories
      into their parent directory key so deletion runs in O(1) per document version,
      while preserving legacy flat `*_page_N.jpg` file keys as-is.
      """
      collapsed: Set[str] = set()
      for key in page_storage_keys:
          if not key:
              continue
          parent_dir = os.path.dirname(key)
          if parent_dir.endswith('_pages'):
              collapsed.add(parent_dir)
          else:
              collapsed.add(key)
      return collapsed
  ```
- **`is_storage_key_referenced` (lines 400-415):**
  - Generalize `if storage_key.endswith('_hls'):` to `if storage_key.endswith('_hls') or storage_key.endswith('_pages'):`.
  - Add prefix lookup on **`DocumentPage`** (critical because `_pages/` assets are referenced via `DocumentPage.storage_key`, not `Document.storage_key`):
    ```python
    if storage_key.endswith('_hls') or storage_key.endswith('_pages'):
        doc_qs = doc_qs | Document.objects.filter(
            Q(organization_id=organization_id) &
            (Q(storage_key__startswith=f"{storage_key}/") | Q(original_storage_key__startswith=f"{storage_key}/"))
        )
        version_qs = version_qs | DocumentVersion.objects.filter(
            Q(document__organization_id=organization_id) &
            (Q(storage_key__startswith=f"{storage_key}/") | Q(original_storage_key__startswith=f"{storage_key}/"))
        )
        page_qs = page_qs | DocumentPage.objects.filter(
            document_version__document__organization_id=organization_id,
            storage_key__startswith=f"{storage_key}/",
        )
    ```
- **`filter_unreferenced_storage_keys` (lines 441-447):**
  - Generalize `hls_keys` to `dir_keys = {k for k in storage_keys if k.endswith('_hls') or k.endswith('_pages')}` and check each with `is_storage_key_referenced`.
- **`delete_folder_and_contents` (lines 632-648):**
  - Replace the per-page `storage_keys_to_delete.add(page.storage_key)` loop with `storage_keys_to_delete.update(collect_page_deletion_keys(p.storage_key for p in pages if p.storage_key))`.
- **`delete_document_and_files` (lines 676-693):**
  - Use `collect_page_deletion_keys(...)` for each `version.pages` so new versions collapse to a single `_pages` directory key (typically 2 keys total per version), while retaining `safe_delete_storage_file(...)` to preserve existing test patch points. (`delete_folder_and_contents` and `DocumentViewSet.rebuild_preview` use batched `filter_unreferenced_storage_keys(...)`.)

#### D. Force Preview Rebuild (`backend/documents/views.py:1365-1382`)
- In `DocumentViewSet.rebuild_preview`:
  - Collapse `page_storage_keys` via `collect_page_deletion_keys(page_storage_keys)` and filter via `filter_unreferenced_storage_keys(..., document.organization_id)` (after `primary_version.pages.all().delete()` commits) before calling `fileserver_client.delete_file(key)`.
  - Reduces force-rebuild cleanup of a 500-page PDF from 500 HTTP delete calls to 1.

---

### 3.4 Workstream 1A.3 — Batched `DocumentPage` Creation (`backend/documents/tasks.py`)

- In `generate_pdf_pages_task` (lines 310-354):
  - Keep Poppler streaming intact (`_iter_pdf_page_images` with `paths_only=True`, uploading one JPEG at a time and unlinking the temp file immediately per `docs/tech_stack_guidelines.md`, Rule 13).
  - Accumulate unsaved `DocumentPage(...)` model instances in `page_records: list[DocumentPage]` during the upload loop instead of calling `DocumentPage.objects.create()` on every page.
  - After all pages upload cleanly, atomically commit DB state inside `with transaction.atomic():`:
    1. `version.pages.all().delete()`
    2. `DocumentPage.objects.bulk_create(page_records, batch_size=100)`
    3. Update `version` (`num_pages`, `has_pages=True`, `render_status=RENDER_READY`, `render_error=''`) and primary `document` (`num_pages`, `storage_key`, `status='ready'`).
  - On exception during the upload loop, `_discard_partial_pages(version, uploaded_keys)` deletes `<base>_pages` in 1 Go call and leaves 0 partial `DocumentPage` rows in DB.

---

### 3.5 Phase 1A Test & Verification Plan

#### Go Tests (`core/main_test.go`)
- Verify `POST /internal/v1/delete-file` recursively removes a non-empty `*_pages` directory (`204 No Content`).
- Verify non-empty directories without `_hls` or `_pages` suffixes are not recursively removed.
- Verify `handleUpload`, `copyFileHandler`, and `handleDownload` handle both 4-segment two-level keys (`org1/a1/b2/uuid.pdf`) and legacy 3-segment keys (`org1/a1/uuid.pdf`).
- Command:
  ```bash
  cd core && go test -v ./...
  ```

#### Backend Tests (`pytest`)
- **`backend/tests/documents/test_services.py`:**
  - Verify `generate_storage_key` outputs 4-segment `<org>/<2hex>/<2hex>/<28hex><ext>` and passes `validate_storage_key`; verify legacy 3-segment keys still pass `validate_storage_key`.
  - Verify `collect_page_deletion_keys`, `is_storage_key_referenced`, and `filter_unreferenced_storage_keys` for `_pages` directories, including cross-document protection when another document references `<base>_pages/page_1.jpg`.
  - Verify `delete_document_and_files` and `delete_folder_and_contents` issue 1 directory delete call for a multi-page `_pages/` document while deleting legacy flat `_page_N.jpg` files individually.
- **`backend/tests/documents/test_tasks.py`:**
  - Update page key assertions to `<base>_pages/page_<N>.jpg`, verify `bulk_create` persists all pages cleanly, and verify mid-render failure triggers a single `delete_file("<base>_pages")` call with 0 remaining `DocumentPage` rows.
- **`backend/tests/documents/test_heic_preview.py`:**
  - Update generation assertions to `docs/photo_pages/page_1.jpg` while keeping legacy flat `docs/photo_page_1.jpg` serving tests intact to verify read compatibility.
- **`backend/tests/documents/test_views.py`:**
  - Add test verifying `rebuild_preview` collapses `_pages/` keys into 1 `delete_file("<base>_pages")` call.
- Verification commands:
  ```bash
  COMPOSE_PROJECT_NAME=coneshare docker-compose exec -T backend pytest -q \
    tests/documents/test_services.py \
    tests/documents/test_tasks.py \
    tests/documents/test_heic_preview.py \
    tests/documents/test_views.py

  make lint.type TARGET="documents/services.py documents/tasks.py"
  ```

---

## 4. Phase 1B — CE 2.0.x Deferred Backlog

Deferred past 2.0.0 to avoid broadening the 2.0.0 regression surface (and because Phase 1A's `_pages/` directory deletion already reduces single-document delete requests by ~99%):

1. **Asynchronous Physical File Cleanup:**
   - Offload `fileserver_client.delete_file` calls from synchronous permanent-delete endpoints into a Celery cleanup task triggered via `transaction.on_commit(...)` with retry & dead-letter logging (relying on Go's idempotent `204` on missing paths).
2. **Directory-Scoped Preview Token for `_pages/`:**
   - Issue one directory-scoped preview token per document version (mirroring HLS `/files/preview/{token}/*` in `core/main.go:107-108`) instead of N individual page tokens, cutting `tokenStore` entries from `O(pages)` to `O(1)`. Best coordinated with Phase 3 stateless HMAC URL signing so the preview URL contract changes only once.

---

## 5. Phase 2 & Phase 3 — Long-Term Roadmap

### Phase 2 — Reduce Small-File Footprint & Render Latency
1. **Prefer Client-Side `PDF_PREVIEW_ENGINE='pdfjs'` Where Eligible:** Skip page-image uploads in `generate_pdf_pages_task` when `pdfjs` mode is active and watermarking is disabled (only extracting link/text metadata as needed).
2. **On-Demand / Windowed Lazy Page Rendering:** Render an initial page window (e.g., pages 1–10) immediately and render remaining page ranges on demand as the viewer navigates.
3. **Cold Preview Asset Eviction (Optional):** Periodic Celery Beat job evicting `_pages/` (and optionally `_hls/`) directories for documents unviewed past a configurable TTL, lazily re-rendering on next view since `original_storage_key` is preserved.

### Phase 3 — Stateless URL Signing & Object Storage (Multi-Node / Large-Scale)
Cross-referenced with `plans/todo/k8s_horizontal_scaling_architecture_plan.md`:
1. Replace `core/main.go`'s in-memory `tokenStore` with stateless HMAC-SHA256 signed URLs for preview/download (and Redis for single-use uploads).
2. Add an S3 / MinIO / Cloudflare R2 storage backend abstraction in `core/` alongside local POSIX disk—keeping the `<org_id>/<xx>/<yy>/<uuid>_pages/` prefix structure for clean prefix deletion and lifecycle policies.
3. Evaluate offloading `DocumentPage.metadata.text_content` JSON payloads if `DocumentPage` reaches tens of millions of rows.

---

## 6. Priority & Decision Triggers

| Trigger / Symptom | Recommended Phase |
| :--- | :--- |
| CE 2.0.0 release prep, raising `MAX_PREVIEW_PAGES > 100`, or slow large-PDF deletion | **Phase 1A** (2-level sharding + `_pages/` directory + batched `bulk_create`) |
| Large bulk folder purges still blocking web workers or high preview token memory | **Phase 1B** (async Celery delete + directory-scoped preview tokens) |
| High disk/inode growth from large PDFs or long time-to-first-page | **Phase 2** (`pdfjs` optimization + windowed lazy rendering + cold eviction) |
| Multi-node Kubernetes deployment or single-host disk limits (>1 TB) | **Phase 3** (stateless HMAC/Redis tokens + S3/MinIO backend) |

---

## 7. Implementation Checklist

### Phase 1A (CE 2.0.0)
- [x] Update `generate_storage_key` in `backend/documents/services.py` to two-level sharding (`<org>/<id[:2]>/<id[2:4]>/<id[4:]><ext>`).
- [x] Extend `deleteFileHandler` in `core/main.go` to allow `os.RemoveAll` for `_pages` directory suffix (preserving `storageRoot` confinement).
- [x] Add `get_pages_dir_storage_key` and `collect_page_deletion_keys` in `backend/documents/storage_utils.py`, and write PDF (`generate_pdf_pages_task`) and HEIC (`transcode_heic_image_task`) pages under `<base>_pages/page_<N>.jpg`.
- [x] Batch `DocumentPage.objects.bulk_create(..., batch_size=100)` inside `transaction.atomic()` in `generate_pdf_pages_task` and clean up failed/stale page renders via `_cleanup_unreferenced_page_keys`.
- [x] Extend `is_storage_key_referenced` (including `DocumentPage` prefix lookup) and `filter_unreferenced_storage_keys` for `_pages` in `backend/documents/services.py`.
- [x] Update `delete_folder_and_contents`, `delete_document_and_files` (`backend/documents/services.py`), and `DocumentViewSet.rebuild_preview` (`backend/documents/views.py`) to collapse `_pages/` keys (retaining `safe_delete_storage_file` in `delete_document_and_files` and using batched `filter_unreferenced_storage_keys` in folder delete and preview rebuild).
- [x] Add/update Go tests (`core/main_test.go`) and backend pytest suites (`test_services.py`, `test_tasks.py`, `test_heic_preview.py`, `test_views.py`) covering both new `_pages/` + 4-segment keys and legacy flat + 3-segment coexistence.
- [x] Run Go tests, targeted pytest suites, and `make lint.type TARGET="documents/services.py documents/tasks.py"`.

### Phase 1B (CE 2.0.x Backlog)
- [ ] Offload physical file/directory deletion to an async Celery task triggered via `transaction.on_commit`.
- [ ] Support directory-scoped preview tokens for `_pages/*` in `core/main.go` and backend preview renderers.

### Phase 2 & Phase 3 (Long-Term Backlog)
- [ ] Skip page-image uploads in `generate_pdf_pages_task` when `PDF_PREVIEW_ENGINE='pdfjs'` and watermarking is disabled.
- [ ] Implement windowed on-demand page rendering and optional cold preview TTL eviction.
- [ ] Migrate `core/main.go` `tokenStore` to stateless HMAC / Redis and add S3/MinIO/R2 backend abstraction.
