### [Initial Configuration] Active Workspace Constraints
- **Category:** Architecture Choice / Workflow Policy
- **Context/Implication:** Avoid cluttered database schema states during iterative code generation.
- **Resolution/Action:** Do not create Django migration files unless explicitly requested or supplied by the maintainer. When schema changes need migrations, call that out in the final session summary instead of generating files.

### [Target Execution Reference] Containerized Test Inventory
- **Category:** Custom Multi-Step Command Triggers
- **Context/Implication:** Running isolated backend or frontend test suites within the localized Docker environment.
- **Resolution/Action:** Use these exact target strings when executing sub-suite tests for the user:

#### Targeted Backend Test (pytest inside container)
```bash
COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/filerequests/test_views.py
```

#### Targeted Frontend Test (Vitest inside container)
```bash
COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npm test -- --run src/tests/pages/PublicUploadPage.test.jsx
```

### 2026-06-28 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Clicking folders in the document viewer's sibling sidebar navigated the user away to the folder list, disrupting the viewing context.
- **Resolution/Action:** Converted the sibling sidebar to a recursive, expandable folder tree using lazy-loaded folder content endpoints. Implemented test coverage in `DataroomViewer.test.jsx`.

### 2026-06-30 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Frontend container tests are run against a specific whitelist. If newly created or updated frontend test files are not added to `vitest.whitelist.json`, they will be skipped during `make test.front` and CI/CD validation.
- **Resolution/Action:** Always append any newly added or modified Vitest test paths to the `whitelist` array inside `frontend/vitest.whitelist.json`.

### 2026-06-30 Session Entry
- **Category:** Gotcha
- **Context/Implication:** In Radix UI (`DropdownMenu.Item`), calling `e.preventDefault()` inside the `onSelect` callback prevents the default dropdown dismissal behavior, leaving the menu stuck open on the screen after the action is clicked.
- **Resolution/Action:** Avoid `e.preventDefault()` in `onSelect` when the dropdown should dismiss. Use only `e.stopPropagation()` if you need to prevent the click from bubbling to parent row event handlers, and add test assertions to check that the dropdown menu is dismissed upon clicking.

### 2026-07-01 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Retaining clickable links and secure watermarking for server-side document previews.
- **Resolution/Action:** Created the hybrid plan at `plans/hybrid-preview-download-plan.md` using server-rendered image overlays for viewer links, and a configurable flattened rasterizer for high-security PDF downloads.

### 2026-07-01 Session Entry
- **Category:** Workflow Policy
- **Context/Implication:** Coding Style guidelines regarding Python imports.
- **Resolution/Action:** Imports should always be placed at the head of files, unless an import loop (circular import) issue requires inline/deferred imports.

### 2026-07-02 Session Entry
- **Category:** Command Trigger
- **Context/Implication:** Commands to run full and targeted test suites inside Docker containers.
- **Resolution/Action:**
  - **Full Backend Suite:** `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest`
  - **Targeted Backend Test File:** `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest <path_to_test_file>.py`
  - **Targeted Backend Test Case:** `COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest <path_to_test_file>.py -k <test_case_name>`
  - **Full Frontend Suite (Whitelist):** `COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npm run test:whitelist`
  - **Targeted Frontend Test File:** `COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npx vitest run <path_to_test_file>.test.jsx`

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Rendering raw URLs extracted from PDF annotations or other untrusted metadata directly into HTML `href` overlays allows DOM-based XSS attacks via `javascript:`, `data:`, or `vbscript:` protocols.
- **Resolution/Action:** 
  1. Always filter/sanitize link URLs using the `isSafeUrl` utility to permit only safe protocols (`http:`, `https:`, `mailto:`, `tel:`) or safe relative paths (`/`).
  2. **[Policy]** During coding and planning phases for any overlay or dynamic rendering feature, explicitly audit and document DOM-based Cross-Site Scripting (XSS) considerations for HTML attributes (such as `href`, `src`, `action`).

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Synchronously rasterizing entire large PDFs in-memory (specifically during download of watermarked PDFs) triggers Out-of-Memory (OOM) process crashes or gateway timeouts. Additionally, unclosed Pillow `Image` objects leak memory in the request thread.
- **Resolution/Action:** 
  1. Enforce a page limit check in `_generate_flattened_watermarked_pdf` using `MAX_PREVIEW_PAGES` and fallback to vector-watermarked PDFs for download if the limit is exceeded.
  2. Always explicitly close source and converted PIL `Image` objects (`img.close()`) in a `finally` block to release bitmap memory immediately.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** PDFs can write bounding box rectangle coordinates (`/Rect`) in arbitrary order (e.g. `x1 > x2` or `y1 > y2`), which translates to negative widths/heights and broken positioning in CSS overlays.
- **Resolution/Action:** Extract coordinates using `min` and `max` (e.g. `x1 = min(v1, v3)`) to guarantee positive dimensions before computing layout percentages.

### 2026-07-02 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** `generate_pdf_pages_task` is triggered on first preview for all PDFs regardless of the active `PDF_PREVIEW_ENGINE`. While this ensures `page_links` metadata is harvested for overlays, it also forces page-image PNG rasterization and MinIO upload even when client-side `pdfjs` is rendering the raw file.
- **Resolution/Action:** **[Question/Later]** Revisit if we should optimize `generate_pdf_pages_task` to skip Poppler image generation and storage writes when `PDF_PREVIEW_ENGINE = 'pdfjs'` and watermarking is disabled, while continuing to parse and store link annotations.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Browsers normalize URLs in anchor `href` attributes by stripping leading/trailing whitespace and control characters (such as tabs, newlines, or invisible bytes). This allows scripting payloads like `"   javascript:alert(1)"` or `"java\nscript:alert(1)"` to bypass simple prefix or regex checks but still execute on click.
- **Resolution/Action:** Always trim URL strings and strip ASCII/Unicode control characters (`/[\u0000-\u001F\u007F-\u009F]/g`) before running protocol validation checks.

### 2026-07-02 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Calling `.find()` inside the page rendering loop on every document page creates $O(N^2)$ complexity, which can cause severe performance lag and browser hangs on large documents.
- **Resolution/Action:** Optimize page metadata lookups inside rendering loops (like `PdfJsViewer.jsx`) to attempt direct index lookups first (checking `pages[pageNumber - 1]`), resorting to linear searches only as a fallback.

### 2026-07-02 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Supporting watermarked video previews and avoiding Celery queue bottlenecks.
- **Resolution/Action:** 
  1. Add a separate `MAX_VIDEO_PREVIEW_SIZE_MB` dynamic setting to regulate video preview processing.
  2. Implement HLS proxy streaming via the Go service for authenticated playback.
  3. If watermarking is enabled, forcefully disable raw downloads for all videos (returning `403 Forbidden`). If a video exceeds the preview size limit and watermarking is active, access is restricted entirely.
  4. Isolate video transcoding by routing `generate_video_stream_task` to a dedicated `video_processing` Celery queue, keeping the default `celery` queue unblocked. Limit the `video_processing` worker to a concurrency of 1 to protect CPU.
  5. Introduce an `ENABLE_VIDEO_PREVIEW` feature flag (default: `false` in `.env.template`) to completely toggle video streaming previews off on low-spec host machines.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** In backend unit tests, passing MagicMock objects (such as patched iterdir results) to built-in path or file operations like `open()` causes Python to coerce the mock to an integer, raising a silent `OSError: [Errno 9] Bad file descriptor`.
- **Resolution/Action:** Avoid mocking iterdir/Path with MagicMocks for built-in file operations. Instead, mock `tempfile.TemporaryDirectory` to return a controlled path, and write real dummy files in the test setup.

### 2026-07-02 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Replaced page-based video heartbeats with contiguous video playback segment tracking. Video events now record Event Time, Video Timespan (start/end positions), Audio (muted/unmuted), Screen (fullscreen/standard), and Speed (1x, 1.25x, etc.).
- **Resolution/Action:** Added `media_type` and video engagement columns to the `PageView` Django model, ran migrations, updated serializers to auto-resolve `media_type` from view session scopes, configured `VideoViewer.jsx` to flush tracking data on state transitions, and updated `PageViewsChart.jsx` to render a custom video watch logs table.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** AI coding assistants should not run database migrations (`makemigrations`, `migrate`) autonomously to prevent untracked schema states or sync issues.
- **Resolution/Action:** Let the user run all database migrations manually. Do not invoke `makemigrations` or `migrate` shell commands.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Running the entire frontend whitelist test suite on every minor change is slow and unnecessary.
- **Resolution/Action:** Run only the specific test files or test cases related to the modified components/files. Do not run the full whitelist test command.

### 2026-07-02 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Large video files transcoding could cause OOM issues if the whole file is buffered in RAM during transcoding tasks.
- **Resolution/Action:** The background transcoding Celery task `generate_video_stream_task` uses end-to-end stream processing. Downloads are chunked in 8KB buffers, FFmpeg decodes/encodes frame-by-frame on disk with constant low memory usage (~50-100MB), and generated `.ts` chunks are uploaded individually using stream generators.

### 2026-07-02 Session Entry [SUPERSEDES 2026-07-02]
- **Category:** Gotcha
- **Context/Implication:** Docker Compose variables configured via `${VAR:-default}` override Celery default auto-concurrency (core count) with the hardcoded fallback value. Additionally, workers for custom queues remain active even if the features using them are disabled.
- **Resolution/Action:** **[OVERRIDE]** Documented default fallbacks (`4` and `1`) clearly in `.env.template` to avoid confusion. If video previewing is disabled via `ENABLE_VIDEO_PREVIEW=false`, the `video_worker` container remains idle and consumes negligible resources.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** In chi wildcard routes `/*` serving files via Go proxy, validating paths against the main storage root allows unauthorized users to traverse directories using `../` to access other files or organizations.
- **Resolution/Action:** Restrict `strings.HasPrefix` validation against the absolute path of the specific token's authorized directory (`filepath.Join(StoragePath, filepath.Dir(StorageKey))`) plus the separator suffix, rather than the general storage root.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Video files do not support overlay watermarks (trivially bypassed in DevTools). If a parent dataroom link enforces watermarks, letting users download the raw video allows unwatermarked leaks.
- **Resolution/Action:** Skip watermarks during the video preview player, but forcefully set `allow_download = False` (returning `403 Forbidden`) on video downloads if `enable_watermark = True` at the link/dataroom level.

### 2026-07-02 Session Entry
- **Category:** Gotcha
- **Context/Implication:** On native HLS playback (like Safari/iOS), simply unmounting the React player without cleaning the native source can cause background network buffering to continue and leak media decoder instances.
- **Resolution/Action:** In the cleanup of `VideoViewer.jsx`, if the native HLS player was used, explicitly call `video.removeAttribute('src')` followed by `video.load()` to force the browser to release the media decoder and stop buffering.

### 2026-07-04 Session Entry
- **Category:** Gotcha
- **Context/Implication:** The `<Button />` UI component's default variant is hardcoded to `bg-gray-900` and `text-gray-50` instead of utilizing the semantic Tailwind variables `bg-primary` and `text-primary-foreground`. As a result, buttons do not dynamically update when changing HSL variables in `index.css`.
- **Resolution/Action:** In a future session, refactor `frontend/src/components/ui/Button.jsx` default variant to `"bg-primary text-primary-foreground hover:bg-primary/90"`.

### 2026-07-04 Session Entry
- **Category:** Tooling Update
- **Context/Implication:** User requested a strict TDD (Test-Driven Development) cycle whenever fixing an error or bug.
- **Resolution/Action:** When addressing a bug or error, first revert the code fix to replicate the issue, write a test case confirming the failure, and then re-apply the fix to confirm the test succeeds.

### 2026-07-04 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Decided to store cloud file import tracking metadata (`cloud_import` containing connection details and `etag_or_rev` version checksums) on the `DocumentVersion` model rather than the `Document` model. This keeps the data history intact for version restoring and periodic auto-sync tracking.
- **Resolution/Action:** Added `metadata = JSONField(default=dict, blank=True)` to `DocumentVersion` model, created API endpoints to refresh document and import version, and exposed the metadata dynamically via a serializer method field in `DocumentSerializer`.

### 2026-07-05 Session Entry
- **Category:** Gotcha
- **Context/Implication:** The connection ID primary keys (like `CloudConnection.id`) are represented as string Hashids at the API layer. Defining serializing payload fields for connections (e.g., `connection_id` in `ImportVersionSerializer`) as `IntegerField` causes validation failures with code `invalid` ("A valid integer is required").
- **Resolution/Action:** Always declare connection ID serializer fields as `CharField` rather than `IntegerField` to support Hashid string parameters.

### 2026-07-05 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Under the lazy preview mode, the function name `_route_document_for_processing` was misleading as it no longer queues Celery processing tasks eagerly.
- **Resolution/Action:** Updated the function's docstring to clarify its role (initializing DB records and deferring heavy processing) and added a `TODO` to rename it to something like `_initialize_document_metadata_and_states`.

### 2026-07-05 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Queries for version creation (`latest_version` and setting `primary_version.is_primary = False`) were done outside a database lock, exposing the endpoints to race conditions if concurrent refresh/import requests were made.
- **Resolution/Action:** Wrapped version creation inside `transaction.atomic()` and used `Document.objects.select_for_update().get(id=document_id)` to lock the document row during version increments inside `CloudRefreshView` and `CloudImportVersionView`.

### 2026-07-05 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Google Workspace editor files (Docs/Sheets/Slides) cannot be downloaded directly via `get_media` and throw a `403 fileNotDownloadable` error. Also, when updating an existing document version fails, the document became broken because the failed version was left as `is_primary=True`.
- **Resolution/Action:**
  1. Updated `GoogleDriveProvider.download_file` to use `export_media` for Google apps files (Docs to PDF, Sheets to Excel, Slides to PowerPoint) and calculate size from the downloaded buffer.
  2. Implemented `_handle_import_failure` inside `tasks.py` to revert the document status to `ready`, restore the previous version as `is_primary=True`, and delete the failed version.

### 2026-07-05 Session Entry
- **Category:** Tooling Update
- **Context/Implication:** Running the full backend test suite on every change is slow and resource-heavy.
- **Resolution/Action:** Do not run the full backend test suite (`make test`); instead, target only the related test files (e.g. `pytest tests/cloudfiles/test_tasks.py`).

### 2026-07-05 Session Entry [SUPERSEDES 2026-07-05]
- **Category:** Gotcha
- **Context/Implication:** The original import failure rollback was queried outside the transaction block (leading to potential stale read race conditions) and unconditionally set document status to `'ready'` even if the previous version was missing.
- **Resolution/Action:** **[OVERRIDE]** Queried `prev_version` inside the `transaction.atomic()` block after acquiring the `select_for_update()` lock. Revert the document status to `'ready'` only if a valid previous version exists; otherwise, fall back to `'error'`.

### 2026-07-06 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Displaying Version History inline on the document details page cluttered the layout. Additionally, listing version histories via the full document details endpoint was inefficient, and promoting larger document versions without validating storage quotas could bypass user storage limits.
- **Resolution/Action:** 
  1. Placed Version History on a dedicated page `/documents/:documentId/versions` ([DocumentVersionsPage](file:///Users/xiez/coneshare/frontend/src/pages/DocumentVersionsPage.jsx)), retrieving paginated versions via a new backend endpoint `GET /api/v1/documents/{id}/versions/` ([views.py](file:///Users/xiez/coneshare/backend/documents/views.py)) that instantiates `StandardResultsSetPagination()` manually to support server-side pagination.
  2. Updated [VersionHistoryTable](file:///Users/xiez/coneshare/frontend/src/components/documents/VersionHistoryTable.jsx) to support server-side pagination, render the primary `Active` status badge next to the version name, render fallback labels for unknown statuses (like `not_generated`), and wrap the `Error` badge in a `Tooltip` showing the `render_error` message on hover.
  3. Integrated `check_user_quota_on_upload` check entirely before the `transaction.atomic()` block in `promote_document_version` ([services.py](file:///Users/xiez/coneshare/backend/documents/services.py)) to prevent storage quota bypass during version promotion without keeping database locks open unnecessarily.

### 2026-07-12 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Mocking `window.location` in frontend Vitest pages with an incomplete object (e.g. `{ href: "" }`) will crash React Router's `<NavLink>` component during component rendering with `Error: No window.location.(origin|href) available`.
- **Resolution/Action:** Always populate the mocked `window.location` with standard properties: `origin`, `pathname`, `search`, `hash`, and helper methods like `assign: vi.fn()`.

### 2026-07-12 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Telemetry tracking requests sent via standard `fetch()` during anchor clicks can get cancelled by the browser when navigation happens.
- **Resolution/Action:** Always use `navigator.sendBeacon` or `fetch()` with `keepalive: true` to ensure outbound click telemetry requests complete successfully.

### 2026-07-12 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Diligence workflows require NDAs before viewing. Storing acceptance requires auditing.
- **Resolution/Action:** Implemented the `NDAAcceptance` model tracking `share_link`, `nda_version`, `view_session`, and `viewer` with check constraints. Configured the NDA acceptance check on `view-data`, `page-view`, `page-render`, and `download` views to prompt/block access, and created the frontend `NDAForm` rendering on `protectionType === 'nda'` that registers acceptance and retries data fetching.

### 2026-07-12 Session Entry
- **Context/Implication:** Coneshare models use string-based ULID keys (instead of standard UUIDs), which means defining UUID serialization validation will cause requests to fail validation with 400 Bad Request.
- **Resolution/Action:** Configured `ExportRequestSerializer` fields (`connection_id` and `uploaded_file_ids`) to use `CharField` (max_length=26) instead of `UUIDField` to support ULID keys.

### 2026-07-16 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Consolidation of email notification routing under the generic event automation system.
- **Resolution/Action:** Decided to implement a **Single Global Rule** design per user to avoid database rules bloat. Individual preferences are stored as simple boolean flags on the `ShareLink` model and checked dynamically. Destination recipient addresses are resolved dynamically via user profile queries (`created_by.email`) at delivery time to secure data paths.

### 2026-07-21 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Persisting a document's previewability snapshot at upload time meant settings updates (like raising video size limits) would not apply to existing files unless they were re-uploaded.
- **Resolution/Action:** Switched to fully dynamic read-time evaluation of document previewability. Replaced model `download_only` database checks with a new `is_download_only` property on the `Document` model that evaluates thresholds in real-time, and mapped the API serialization field `download_only` to this property.

### 2026-07-21 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Enforcing clean unidirectional import patterns where the `core` app holds no runtime dependencies on feature apps (`documents`, `sharelinks`, etc.) to prevent app registry and circular import issues.
- **Resolution/Action:** Relocated `StandardResultsSetPagination` from `documents.views` to `core.pagination.py` and redirected all backend views to utilize the new core import path. This ensures all feature apps can safely import from core modules at the file-module level.


### 2026-07-21 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Standard HTML5 Drag-and-Drop does not populate `webkitRelativePath` on dropped files from folders. Additionally, rendering `<DocumentsList />` without an `onFilesDrop` handler prop (e.g. read-only list states or missing props) crashes the app with a `TypeError` on file drops, and rendering static empty placeholders outside the list component or having a small number of items restricts the height of the drop zone, making it difficult to drop files.
- **Resolution/Action:** 
  1. Integrated the `getFilesFromEvent` callback in `react-dropzone` within [DocumentsList.jsx](file:///Users/xiez/coneshare/frontend/src/components/documents/DocumentsList.jsx) to recursively traverse dropped folder structures via `webkitGetAsEntry` and custom-emulate `webkitRelativePath` on files.
  2. Guarded the `onDrop` handler in the list component and configured the dropzone hook to auto-disable itself when `onFilesDrop` is not provided (`disabled: isReadOnly || !onFilesDrop`).
  3. Added an `emptyState` prop to `DocumentsList` to render custom empty placeholder nodes inside the dropzone container.
  4. Hooked up the missing `onFilesDrop={handleFileUploads}` handler and passed the empty state view to the `emptyState` prop in [DataroomPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DataroomPage.jsx) while rendering the list container unconditionally.
  5. Added `min-h-[400px] pb-8` to the `<DocumentsList />` dropzone wrapper to guarantee a spacious drop target, and placed `border-b` on the actual rows container (and loading skeleton container) instead of the outer dropzone wrapper to avoid floating lines on empty states and short lists.
  6. Updated [EmptyDocuments.jsx](file:///Users/xiez/coneshare/frontend/src/components/documents/EmptyDocuments.jsx) and the dataroom empty state inside [DataroomPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DataroomPage.jsx) visual text instructions to explicitly notify users about the drag-and-drop capability.

### 2026-07-21 Session Entry [SUPERSEDES 2026-07-21]
- **Category:** Gotcha
- **Context/Implication:** Files finalized during upload with `render_status = RENDER_NOT_APPLICABLE` (due to small size limits) remained unpreviewable when size limits were dynamically raised, because the persisted database value blocked preview task enqueuing.
- **Resolution/Action:** **[OVERRIDE]** Implemented the pre-enqueuer database state reset (Option 3). If a document or video was finalized as `RENDER_NOT_APPLICABLE` but is now dynamically previewable under new settings, `enqueue_server_preview_render` updates the database status to `RENDER_NOT_GENERATED` before performing the atomic enqueuing operation. This keeps `get_effective_render_status` as a pure, clean, and magic-free status mapper.

### 2026-07-21 Session Entry
- **Category:** Gotcha / Architecture Choice
- **Context/Implication:** User quota, avatar image, and name rendered in the sidebar became stale and out-of-sync when uploads/deletions occurred or when the user modified their profile at the settings page.
- **Resolution/Action:** Exposed a `refreshUser` callback from [UserProvider](file:///Users/xiez/coneshare/frontend/src/contexts/UserProvider.jsx) and called it inside successful handling paths for uploads, deletions (including single-item deletes via `onDataRefresh`), cloud imports, version promotions, and user settings updates across [DocumentsPage](file:///Users/xiez/coneshare/frontend/src/pages/DocumentsPage.jsx), [DocumentPage](file:///Users/xiez/coneshare/frontend/src/pages/DocumentPage.jsx), [DocumentVersionsPage](file:///Users/xiez/coneshare/frontend/src/pages/DocumentVersionsPage.jsx), and [UserSettingsPage](file:///Users/xiez/coneshare/frontend/src/pages/UserSettingsPage.jsx).

### 2026-07-22 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Refactored download event logging from explicit frontend POST calls (`/record-download/`) to server-side logging inside Django file/folder download views (`ShareLinkFileDownloadView` and `DataroomFolderDownloadView`).
- **Resolution/Action:** Added `downloaded_at` timestamp field to `DataroomVisit` model/serializer, logged file/folder visits server-side upon download GET requests, disabled legacy `@action` endpoint `/api/v1/view-sessions/{id}/record-download/`, and removed unused `recordDownload` frontend code.

### 2026-07-31 Session Entry
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** Storing plaintext or symmetric-encrypted API keys derived from SECRET_KEY exposed keys to database leaks and bricked active tokens upon SECRET_KEY rotation. Additionally, raising PermissionDenied inside DRF authentication classes coerced 401s into 403s, breaking frontend automatic token refresh.
- **Resolution/Action:** 
  1. Implemented HMAC-SHA256 one-way key hashing (`cs_live_<32 hex chars>`, truncated 12-char `prefix` `cs_live_c069`, and `unique=True` prefix index for O(1) single-query lookup).
  2. Moved scope tier enforcement (`read_only`, `read_write`, `full_access`) to a dedicated DRF permission class (`APIKeyTierPermission`).
  3. Added `authenticate_header()` returning `'Bearer realm="api"'` to `APIKeyAuthentication` to preserve HTTP 401 Unauthorized status code challenges for downstream JWT auto-refresh interceptors.

### 2026-07-31 Session Entry
- **Category:** Gotcha / Architecture Choice
- **Context/Implication:** Explicitly declaring `permission_classes = [permissions.IsAuthenticated]` on DRF ViewSets completely overrides and discards `REST_FRAMEWORK['DEFAULT_PERMISSION_CLASSES']` from `settings.py`, accidentally stripping custom global permission guards like `APIKeyTierPermission`.
- **Resolution/Action:** Omit `permission_classes` on standard protected ViewSets so they implicitly inherit all global `DEFAULT_PERMISSION_CLASSES`. For ViewSets with dynamic `get_permissions()`, return `super().get_permissions()` for authenticated non-public actions instead of hardcoding `[IsAuthenticated()]`.

### 2026-08-08 Session Entry
- **Category:** Gotcha
- **Context/Implication:** `ShareLinkSerializer` validated `document` and `dataroom` existence but omitted target ownership checks, allowing an authenticated user to generate a public share link for another user's private document or dataroom if the target ULID was known.
- **Resolution/Action:** Enforced user-scoped ownership validation in `ShareLinkSerializer.validate()` (`if document.created_by_id != user.id: raise ValidationError`), restricting share link creation strictly to resources owned by the requesting user.

### 2026-08-10 Session Entry
- **Category:** Gotcha / Tooling Update
- **Context/Implication:** The Docker backend container lacks GNU `msgfmt` binary required by `django-admin compilemessages`. Additionally, custom `.po` parsing requires unescaping literal `\n` sequences into ASCII 0x0A so standard Python `gettext` parses the `Content-Type: text/plain; charset=UTF-8` header correctly.
- **Resolution/Action:** Created `backend/compile_po.py` script to parse `.po` files and emit binary `.mo` catalogs directly in Python without `msgfmt`. Execute `docker-compose exec -T backend python compile_po.py` to compile translation catalogs.

### 2026-08-13 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Django backend exceptions (e.g. Google Drive cloud provider token errors) return raw un-translated English detail strings which bypassed frontend i18n when displayed in toasts or dialogs.
- **Resolution/Action:** Route backend error messages through `frontend/src/utils/errorTranslator.js` (`getLocalizedErrorMessage`) inside the global Axios response interceptor (`api.js`) and dialog error handlers to map raw backend strings to localized `errors.*` translation keys.

### 2026-08-16 Session Entry (Documents List Sorting Persistence)
- **Category:** Architecture Choice
- **Context/Implication:** The documents list reset to default sorting upon page reloads. In contrast, Datarooms rely on manual index/position order for due diligence workflows.
- **Resolution/Action:** Added optional `storageKey` persistence to `useSortedList` (`frontend/src/hooks/useSortedList.js`) with validation and fallback to defaults. Enabled `coneshare_documents_sort` on `DocumentsPage` (`frontend/src/pages/DocumentsPage.jsx`) while intentionally keeping `DataroomPage` (`frontend/src/pages/DataroomPage.jsx`) unpersisted to preserve canonical position ordering on reloads.

### 2026-08-16 Session Entry (Dataroom Re-ordering & Position Preservation)
- **Category:** Gotcha
- **Context/Implication:** Custom item ordering in Dataroom was previously gated behind `show_file_index` and a strict `len(scope_rows) == total_items` check in `DataroomDetailSerializer.get_items` and `DataroomFolderViewSet.retrieve`. When index number badges were disabled (`show_file_index=False`) or when new items lacked order rows, the `position` field was omitted and custom ordering was discarded, reverting the list to `created_at`.
- **Resolution/Action:** Apply `DataroomItemOrder` unconditionally across root and subfolder serializers regardless of `show_file_index`, attaching sequential fallback `position` values for newly added items so manual item ordering is always preserved.

### 2026-08-22 Session Entry
- **Category:** Gotcha
- **Context/Implication:** `delete_folder_and_contents` subtracts the aggregate size of all documents inside a folder from `folder.created_by`. While regular user folders and datarooms are strictly single-user in the current architecture, folders with `created_by=None` (such as the organization `__root__` folder) will not deduct quota from document owners if deleted directly.
- **Resolution/Action:** Be aware that multi-user shared folders or root-level folder deletions in future features will require grouping quota deductions by `created_by` across the deleted documents.

### 2026-08-28 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Dataroom collaborators opening a teammate's document previously encountered 404 "Document not found" due to strict personal queryset scoping on `DocumentViewSet`.
- **Resolution/Action:** Expanded `DocumentViewSet` and helper read queries (`get_document_queryset_for_user`) to include documents in active Datarooms where the user is an owner/collaborator. Kept the `/documents/` personal library list strictly creator-scoped, enforced `403 Forbidden` on mutation endpoints for non-owners, and added a view-only mode (`canManage=false`) on `DocumentPage`/`DocumentHeader`.

### 2026-08-29 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Dataroom direct file uploads are refactored from user-scoped 'Dataroom Uploads' folders to an organization-level system vault storage hierarchy under `__root__/__datarooms__/<dataroom_id>/` (storage_version=2). Legacy datarooms remain on storage_version=1 with collaboration and transfer gated behind a 1-click in-app upgrade endpoint `POST /api/v1/datarooms/{id}/upgrade-storage/`.
- **Resolution/Action:** Direct uploads are resolved via `get_or_create_dataroom_storage_folder(dataroom, requesting_user)`. New datarooms default to `storage_version=2`, keeping backing storage completely decoupled from users' personal `/documents` view while preserving uploader attribution on `Document.created_by`.

### 2026-08-31 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Enterprise virtual dataroom governance required admin oversight, storage quota management, and ownership transfer without creating circular dependencies between `core` and `datarooms` or cluttering standard user workspaces.
- **Resolution/Action:** Implemented domain-scoped admin routing via `backend/datarooms/admin_views.py` mounted at `/api/v1/admin/datarooms/`, with `IsAdmin` in `core.permissions`. Standard user workspace `GET /api/v1/datarooms/` strictly returns participating rooms (`created_by` or `collaborator`), while `/admin/datarooms` (`AdminDataroomsPage.jsx`) handles organization-wide governance, KPI metrics, quota adjustments, and vault upgrades.

### 2026-08-31 Session Entry (Django ORM Nested Subquery Gotcha)
- **Category:** Gotcha
- **Context/Implication:** In Django ORM, nesting a `Subquery` within another `Subquery` (e.g. `Document.objects.filter(id__in=Subquery(DataroomDocument.objects.filter(...)))`) causes a single `OuterRef('pk')` to bind to the immediate parent query instead of the root/grandparent model. This silently evaluated dataroom storage usage sums to 0.
- **Resolution/Action:** Use `OuterRef(OuterRef('pk'))` to traverse two nesting levels up to reference the root model in multi-tier subqueries. Also, replace multi-table Cartesian joins with isolated correlated scalar subqueries to avoid quadratic row expansion and achieve sub-10ms response times.

### 2026-09-03 Session Entry
- **Category:** Architecture Choice / Debugging Break
- **Context/Implication:** `GET /api/v1/analytics/dashboard/` incurred ~1s response times and 550+ SQL queries due to recursive serializer over-fetching (`ShareLinkSerializer` invoking full `ViewSessionSerializer` with nested pageviews and dataroom visits) and unindexed correlated subqueries.
- **Resolution/Action:** Created dedicated lightweight serializers in `backend/analytics/serializers.py` (`DashboardRecentViewSessionSerializer` and `DashboardRecentLinkSerializer`), added batch prefetching and annotations in `DashboardSummaryView`, and added composite index `models.Index(fields=['share_link', '-viewed_at'])` to `ViewSession.Meta`.
### 2026-09-04 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Direct uploads into a Dataroom (`__datarooms__/<id>` vault storage) previously incremented the uploader's `user.total_document_size`, causing personal quota lockouts when uploading large files to high-capacity datarooms.
- **Resolution/Action:** Decoupled direct Dataroom uploads from personal quota. Direct Dataroom uploads are governed solely by `dataroom.storage_quota_mb`. `create_document_from_upload(..., track_user_quota=False)` bypasses personal quota tracking, and `delete_document_and_files()` as well as `recalculate_user_document_size()` exclude vault-stored files via `is_dataroom_vault_document()`.

### 2026-09-05 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Removing or renaming documents and folders in a Dataroom broke the View Sessions activity log (rendering empty "Viewed document: " strings or retroactively mutating historical names).
- **Resolution/Action:** Added point-in-time snapshot fields (`item_type`, `item_name`, `item_path`, `document_type`) to `DataroomVisit` populated at access/download time, with `get_full_path()` hierarchy tracking on `DataroomFolder`. `DataroomVisitSerializer` falls back to snapshots when foreign keys are null and outputs `item_status` (`active`, `deleted`, `renamed`). The frontend renders subtle `[Deleted]` and `[Renamed]` status badges and path tooltips. Data backfill migration `0010` backfills existing live rows and omits `elidable=True` so squashed migrations preserve the backfill for unmigrated environments.

### 2026-09-05 Session Entry
- **Category:** Gotcha
- **Context/Implication:** In `upgrade_dataroom_to_v2()`, reparenting legacy backing subfolders into the system vault (`__datarooms__/<id>/`) did not clear `created_by` on the subfolders or their descendants. Because the vault invariant relies on `folder.created_by_id is None and folder.parent_id is not None` to identify vault documents in $O(1)$, documents inside subfolders were not excluded by `recalculate_user_document_size()`, leaving the uploader's personal quota inflated.
- **Resolution/Action:** In `upgrade_dataroom_to_v2()`, pass `created_by=None` to `_get_unique_folder_name()`, set `subf.created_by = None`, and batch-update all descendant folders with `Folder.objects.filter(id__in=descendant_ids).update(created_by=None)`.

### 2026-09-06 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Document version promotion (`promote_document_version`) was unconditionally checking the requesting user's personal quota and updating `user.total_document_size`, causing version promotions on org vault / v2 Dataroom files to fail or pollute personal quota counters.
- **Resolution/Action:** Guarded `promote_document_version` with `is_dataroom_vault_document(locked_doc)`. When true, bypass personal quota checks and `user.total_document_size` updates, and instead enforce `droom.storage_quota_mb` checks against the associated Dataroom(s).

### 2026-09-06 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Implemented explicit folder classification (`root`, `personal`, `vault`) and `Dataroom.vault_folder` OneToOne link, replacing implicit column nullability heuristics.
- **Resolution/Action:** Folders require explicit `folder_type=Folder.FOLDER_TYPE_VAULT` on vault creation (`Folder.get_or_create_vault_subfolder`). Personal folders require `created_by IS NOT NULL`. Migrations are consolidated per app (`documents.0008` and `datarooms.0006`) with strict DAG dependency.

### 2026-09-08 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** After introducing Dataroom collaboration, outbound link notifications could cause missed alerts or duplicate noise between link creators and room owners.
- **Resolution/Action:** Implemented Phase 1 notification resolution: link creators receive link alerts by default; room owners can subscribe to all room activity via DATAROOM-scoped AutomationRules; if a collaborator leaves or is deactivated, notifications automatically fall back to the Dataroom owner.

### 2026-09-25 Session Entry
- **Category:** Gotcha
- **Context/Implication:** Server-rendered document previews rasterize PDFs at 200 DPI (e.g. 2339px height for A4), while CSS fixed points (`pt`) assume 96 DPI. On unconstrained full-screen views (e.g., public share link viewer), text layer spans with fixed `font_size_pt` caused text selection highlights to render at ~50% of the image text height and misalign upwards.
- **Resolution/Action:** Configured `.text-layer` with `container-type: size;` and scaled `fontSize` dynamically to `${line.bbox.height}cqh` (with fallback to `font_size_pt`). This ensures text selection glyphs scale responsively across all viewport and container dimensions.

### 2026-10-07 Session Entry
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** Added 0-delay client-side Markdown previewing and reading depth analytics. Standard Python `mimetypes.guess_type` returns `(None, None)` for `.md`/`.markdown`, which originally forced Markdown files into `download_only`. Additionally, custom DOMPurify hooks must explicitly preserve `#` internal fragment anchors without setting `target="_blank"` while validating outbound links with `isSafeUrl`.
- **Resolution/Action:** Created `MarkdownRenderer` with synchronous lifecycle bypassing Celery tasks; explicitly resolved `.md`/`.markdown` extensions to `text/markdown` in `normalize_content_type`; built `MarkdownViewer.jsx` with copy protection, watermark overlay, throttled scroll percentage tracking (`scroll_percentage`), and smooth internal anchor scrolling. Registered test in `vitest.whitelist.json`.

### 2026-10-12 Session Entry
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** Public share link page image and watermark render endpoints (`ShareLinkPageView`, `WatermarkedPageRenderView`) previously only verified basic session dictionary presence (`if not auth_status`), rather than enforcing sequential credential verification (`password_verified`, `email_verified`, NDA). This created an inconsistency with `/view-data/` when multiple link protections (e.g. password + email/NDA) were combined.
- **Resolution/Action:** Extracted sequential authorization checks (expiration -> password -> email -> NDA) into a unified helper `_verify_share_link_session_authorization`, enforced it across page rendering, watermark, and download views, and aligned pre-check guards in `/request-access/` and `/accept-nda/`. Added regression test cases in `backend/tests/sharelinks/test_views.py`.

### 2026-10-15 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Dataroom branding supports banner modes (`single`, `gallery`, `none`) and per-dataroom logo modes (`org`, `dataroom`). "No Logo" was intentionally omitted because datarooms always require an identity anchor across viewer headers, access gates (Password/Email/NDA), and internal listings. In the internal dataroom list, custom logos replace the generic folder icon for immediate visual recognition.
- **Resolution/Action:** Canonical enum for custom dataroom logo is `logo_mode = 'dataroom'`. Frontend `DataroomCardIcon` renders `dataroom.brand_logo_override` when `logo_mode === 'dataroom'` with graceful fallback to `<Folder />` on image load error (`onError`). Viewers always fall back to the organization's verified logo if no custom logo is configured.

### 2026-10-20 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Redesigned external Dataroom Viewer (`/view/:slug`) into a modern customer portal matching Stitch Screen 4 with Hero Banner, Featured Resources, Folder Cards, and Document List/Grid views.
- **Resolution/Action:**
  1. Added `DataroomFeaturedGrid` above `DataroomFolderGrid` for `is_starred` resources with 3-column highlight cards (dual-display in regular lists, hidden when empty). Top-left displays file/folder icon and top-right displays file type badge.
  2. Exposed `is_starred` and `updated_at` on `PublicDataroomDocumentSerializer` and `PublicDataroomFolderSerializer`.
  3. Structured folder cards with horizontal divider line, bottom timestamp, chevron right navigation affordance, and consolidated download into 3-dots actions menu.
  4. Aligned Watermarked badge to neutral muted theme (`text-gray-500 dark:text-gray-400`) and synchronized translations across all 6 locales.

### 2026-10-21 Session Entry
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** Frontend production bundle was ~2.94MB and initial Dataroom visits triggered 29 HTTP requests. Route-level splitting alone caused severe Rollup chunk fragmentation (20+ <1KB micro-chunks for individual Lucide icons and UI primitives). Additionally, static viewer imports in `ShareLinkViewerPage` and `DataroomViewer` eagerly downloaded 933KB of `vendor-pdfjs` and `vendor-hls` on initial folder views before opening any document.
- **Resolution/Action:** 1. Consolidated `lucide-react` into `vendor-icons` and `@radix-ui` into `vendor-ui` in `vite.config.js` manualChunks to eliminate micro-requests. 2. Implemented component-level `React.lazy()` with `<Suspense>` for `PdfJsViewer`, `VideoViewer`, `MarkdownViewer`, and `SpreadsheetViewer` in `ShareLinkViewerPage.jsx` and `DataroomViewer.jsx`. Documented strategy in `docs/strategy/frontend-bundle-optimization-strategy.md`.

### 2026-10-21 Session Entry [SUPERSEDES 2026-10-21]
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** 1. `experimentalMinChunkSize` in Rollup caused route cross-contamination where small pages (`PasswordSettingsPage`, `AdminLoginActivityPage`) were merged into shared UI chunks, causing public Dataroom visitors to download admin code. 2. Statically importing `DataroomViewer` in `ShareLinkViewerPage` caused password/email/NDA protected link gates to eagerly download the entire dataroom list engine before authentication.
- **Resolution/Action:** **[OVERRIDE]** 1. Replaced `experimentalMinChunkSize` with explicit `shared-ui` in `vite.config.js` `manualChunks` to safely group UI primitives. 2. Lazy-loaded `DataroomViewer` via `React.lazy()` with `<Suspense>`, keeping gatekeeper views lightweight (~39KB). 3. Created `DataroomLoadingProgress` with an animated eased progress bar and dynamic phased status messages to reduce perceived waiting time. Documented full strategy in `docs/strategy/frontend-bundle-optimization-strategy.md`.

### [2026-10-24] Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** GitHub Issue #373 identified that expired share links leaked target document names and owner info via `/public-meta/` and pre-access verification endpoints because `_get_active_share_link` did not check `expires_at`.
- **Resolution/Action:** Enforced unconditional `expires_at` check in `_get_active_share_link` raising `LinkExpired` (HTTP 410 Gone) across all public share link endpoints without exceptions. In the frontend viewer, intercept 410 responses to render a dedicated, privacy-safe "Link Expired" state with multi-language i18n support across all 6 locales.

### [2026-10-24] Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Frontend `t()` calls repeatedly included inline `defaultValue: '...'` parameters, duplicating strings already present in `locales/*/translation.json` and causing text drift between JSX components and locale catalogs.
- **Resolution/Action:** Prohibited inline `defaultValue` or fallback string parameters in frontend `t('key')` calls (documented as Rule 10 in `docs/tech_stack_guidelines.md`). All user-facing strings must be maintained exclusively in the 6 locale catalogs (`frontend/src/locales/*/translation.json`) and called directly via `t('key')`.

### [2026-10-25] Session Entry
- **Category:** Tooling Update / Workflow Policy
- **Context/Implication:** 1. Maintainer explicitly manages git staging/unstaging manually; autonomous agents are forbidden from executing `git add`, `git restore --staged`, or `git reset`. 2. Test cases, docstrings, and test fixtures must maintain a professional and neutral tone, avoiding alarmist or sensitive security phrasing.
- **Resolution/Action:**
  1. **Git Staging Policy**: Autonomous agents must not execute `git add`, `git restore --staged`, or `git reset`. All file modifications must remain in the working tree for the maintainer to inspect, stage, and commit manually.
  2. **Neutral Testing & Documentation Standards**:
     - Strictly remove sensitive terms such as "vulnerability", "attack", "tampering", "forgery", "hacked", "spoofed".
     - Frame docstrings and test descriptions as neutral behavioral specifications (e.g., "validate read-only field constraints and physical file size verification", "relative path boundary check").
     - Use standard neutral identifiers for test paths and mock identities (e.g., `custom/storage.pdf`, `other/target.pdf`, `External User`).

### [2026-10-25] Session Entry
- **Category:** Architecture Choice / Gotcha
- **Context/Implication:** In-flight streaming uploads in Go core service exposed partial files on disk if `/finalize` or `/internal/v1/file-info` was called concurrently, bypassing physical size validation and leaving corrupt partial files on connection drop.
- **Resolution/Action:** Updated `handleUpload` to stream into a temporary part file (`%s.part-%s`) in the same directory and execute an atomic `os.Rename` only after `io.Copy` finishes successfully. Aborted streams automatically delete temporary part files in a deferred cleanup hook.

### [2026-11-03] Session Entry
- **Category:** Tooling Update
- **Context/Implication:** Vitest 5.x dropped support for Node 20 (`requires node: ^22.12.0 || ^24.0.0 || >=26.0.0`), producing `EBADENGINE` warnings and potential incompatibilities when running in `node:20-alpine`.
- **Resolution/Action:** Upgraded the frontend base images (`frontend/Dockerfile` and `frontend/Dockerfile-dev`) to `node:22-alpine`, and updated GitHub Actions CI (`.github/workflows/build-ci.yml`) frontend test job to `node-version: '22'`.

### [2026-11-05] Session Entry
- **Category:** Gotcha
- **Context/Implication:** `kombu 5.7.0+` requires `redis>=6.1.0` at runtime, but `celery[redis]==5.4.0` specifies `redis < 6.0.0, >= 4.5.2` (installing `redis==5.3.1`). When `kombu` is unpinned, pip installs `kombu 5.7.0`, causing Celery workers to crash on startup with `kombu.exceptions.VersionMismatch: Redis transport requires redis-py versions 6.1.0 or later. You have 5.3.1`.
- **Resolution/Action:** Pin `kombu==5.6.2` (or `<5.7.0`) in `backend/requirements.txt` until `celery` is upgraded to a version supporting `redis-py 6.x`.

### [2026-11-05] Session Entry
- **Category:** Tooling Update
- **Context/Implication:** Next.js 16 completely removed `next lint`. Invoking `next lint` treats "lint" as a directory parameter and crashes with `Invalid project directory provided: /app/lint`.
- **Resolution/Action:** Installed `eslint` and `eslint-config-next` into `portal/package.json`, migrated to flat config (`portal/eslint.config.mjs`), and executed linting and builds via Docker container targets (`make lint.portal`, `make test.portal`, `make portal`).

### 2026-11-05 Session Entry
- **Category:** Gotcha / Tooling Update
- **Context/Implication:** Running Playwright E2E tests in background tasks or non-interactive shells hangs indefinitely on failure because the default HTML reporter launches a local web server and waits for interactive Ctrl+C.
- **Resolution/Action:** Configure `reporter: [['html', { open: 'never' }], ['list']]` in `e2e/playwright.config.js` to ensure the process exits cleanly with code 1 upon test failure.


### 2026-11-10 Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** The home dashboard's Latest View Sessions needed to display page-by-page duration charts and preview thumbnails, but `GET /api/v1/analytics/dashboard/` must strictly maintain its 4-query performance baseline without eager-loading nested page views.
- **Resolution/Action:** Adopted a progressive implementation:
  1. Scope: Preserved existing backend endpoints and contracts for `document`, `dataroom`, and `all-view-sessions` unchanged.
  2. Implementation: Updated the frontend `ViewSessionsTable` component so that when a session row lacks upfront `page_views` (e.g. on the homepage), clicking the expand button asynchronously fetches session details on-demand via `GET /api/v1/analytics/view-sessions/{id}/` and caches the result locally.
  3. Outcome: The home dashboard immediately supports expanding rows to view page duration charts and preview thumbnails without impacting backend query budgets or existing tests.


### [2026-11-11] Session Entry
- **Category:** Tooling Update
- **Context/Implication:** Introduced Python static type checking with mypy targeting services, utils, tasks, renderers, fileserver, and archive modules.
- **Resolution/Action:** Configured `backend/mypy.ini` with `django-stubs` and added `make lint.type` (optional: `TARGET=<path>`) in `Makefile` to enforce type safety across 29 core backend logic files.

### [2026-11-18] Session Entry
- **Category:** Gotcha
- **Context/Implication:** Connecting remote MCP OAuth 2.1 clients (Google Gemini Custom Apps / OpenAuth, ChatGPT Connectors) against `django-oauth-toolkit` 3.4.1 and FastMCP `RemoteAuthProvider` failed during discovery and client registration due to three subtle protocol mismatches:
  1. FastMCP `ProtectedResourceMetadata` serializes `authorization_servers` via Pydantic `AnyHttpUrl`, which appends a trailing `/` to bare origins (`"https://app.coneshare.com/"`), requiring Django's `OAUTH_ISSUER` (`OIDC_ISS_ENDPOINT`) to also end with `/` for exact RFC 8414 string matching.
  2. Google OpenAuth registers callbacks under `*.googleusercontent.com` (`oauth-redirect*.googleusercontent.com`), which was blocked when `DEFAULT_OAUTH_ALLOWED_CLIENT_DOMAINS` only listed `.gemini.google.com`.
  3. ChatGPT publishes `token_endpoint_auth_method: "private_key_jwt"` in its CIMD `client.json`, which DOT 3.4's `cimd.py` rejects (`CIMD clients must be public; got 'private_key_jwt'`).
- **Resolution/Action:** Keep `CIMD_ENABLED: False` so clients use RFC 7591 DCR; include `.google.com` and `.googleusercontent.com` in `DEFAULT_OAUTH_ALLOWED_CLIENT_DOMAINS`; and format `OAUTH_ISSUER` with a trailing slash (`f"{SITE_DOMAIN.rstrip('/')}/"`).

### [2026-11-22] Session Entry
- **Category:** Architecture Choice
- **Context/Implication:** Narrow millisecond-level concurrency windows in standard CRUD endpoints add heavy locking complexity with negligible real-world risk.
- **Resolution/Action:** Do not optimize for or add locking around millisecond-level race windows unless the race causes major impact, system security exposure, or account/permission bypasses.


### [2026-12-02] Session Entry
- **Category:** Gotcha
- **Context/Implication:** 1. In BuildKit (`frontend/dockerui/namedcontext.go`), `NamedContext()` strips `:latest` before looking up `context:<name>`. Registering `docker-bake.hcl` `contexts` keys with `:latest` (e.g. `"coneshare-frontend:latest" = "target:frontend"`) causes a key miss and falls back to Docker Hub (`pull access denied`). 2. In GitHub Actions expressions, comparing `inputs.<bool> != false` on `schedule` events evaluates `null != false` as `0 != 0` (`false`), silently skipping scheduled jobs/steps.
- **Resolution/Action:** 1. Keep `docker-bake.hcl` `contexts` keys and corresponding `backend/Dockerfile` `FROM` references untagged (`coneshare-core`, `coneshare-frontend`), which works for both `docker buildx bake` and local `make dist`. 2. Gate optional `workflow_dispatch` boolean inputs in scheduled workflows with `github.event_name != 'workflow_dispatch' || inputs.<name>` instead of `inputs.<name> != false`.


### [2026-12-06] Session Entry
- **Category:** Gotcha
- **Context/Implication:** In `MainLayout`, neither `<main className="overflow-auto">` nor the outer `h-screen` container had `position: relative` (or outer `overflow-hidden`). As a result, `position: absolute` elements such as Tailwind's `.sr-only` spans inside `<Pagination>` buttons (rendered outside `<Table>`'s `relative` wrapper and below `100vh` on long paginated tables) escaped all the way to the `<html>` initial containing block, inflating `document.documentElement.scrollHeight` beyond `100vh`. Scrolling then moved the entire `h-screen` layout (including the sidebar) upward and exposed a blank white strip at the bottom of the viewport.
- **Resolution/Action:** Added `overflow-hidden` to the outer `h-screen` grid and `relative` to `<main>` in `frontend/src/components/layout/MainLayout.jsx`, and added `relative` to the `<nav>` wrapper in `frontend/src/components/ui/Pagination.jsx` so `.sr-only` and other `position: absolute` descendants stay contained inside their scroll/layout containers.


### [2026-12-26] Session Entry [SUPERSEDES 2026-11-18]
- **Category:** Architecture Choice
- **Context/Implication:** Using the wildcard `.googleusercontent.com` in `DEFAULT_OAUTH_ALLOWED_CLIENT_DOMAINS` allows arbitrary user-hosted `*.googleusercontent.com` subdomains as OAuth redirect URIs, and OAuth 2.1 tokens do not declare or require access to `cloudfiles.*`, `filerequests.*`, or dataroom collaborator governance endpoints.
- **Resolution/Action:** **[OVERRIDE]** Keep `CIMD_ENABLED: False` and trailing-slash `OAUTH_ISSUER`, but replace `.googleusercontent.com` with exact hosts `oauth-redirect.googleusercontent.com` and `oauth-redirect-sandbox.googleusercontent.com` in `DEFAULT_OAUTH_ALLOWED_CLIENT_DOMAINS` (and `.env.template`). Reject raw whitespace, C0/C1 control chars, userinfo, `#`/fragments, and invalid ports in `is_trusted_oauth_redirect_uri`, keep `/api/v1/oauth/introspect/` unmounted, and limit `OAuth2ScopePermission._ALLOWED_MODULE_PREFIXES` to `documents.`, `datarooms.`, and `sharelinks.`.


### [2026-12-28] Session Entry
- **Category:** Gotcha
- **Context/Implication:** Backend unit tests in CI (`.github/workflows/build-ci.yml`) run on SQLite, while production and `docker-compose.prod-ci.yml` run on PostgreSQL. SQLite silently ignores `FOR UPDATE` clauses and accepts unrestricted `select_for_update()` combined with `select_related()` on nullable foreign keys (e.g., `ShareLink.document`, `ExternalSignatureSubmission.share_link`, `reviewed_by`), whereas PostgreSQL raises `NotSupportedError: FOR UPDATE cannot be applied to the nullable side of an outer join` at runtime. In addition, SQLite masks row-locking contention, and setting cleanup/commit flags inside `with transaction.atomic():` can leave flags stale if PostgreSQL fails at the `COMMIT` boundary.
- **Resolution/Action:** Whenever combining `select_for_update()` with `select_related()` that touches any nullable `ForeignKey`, always restrict the lock via `select_for_update(of=('self',))` (or fetch nullable relations separately outside the lock) and cover the `of=('self',)` contract in unit tests so SQLite CI catches PostgreSQL incompatibilities. Keep read-only queries outside `transaction.atomic()`, and assign `committed = True` only after the `transaction.atomic()` block exits successfully.
