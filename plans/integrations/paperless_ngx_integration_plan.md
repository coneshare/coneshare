# 🗄️ Feature Plan: Paperless-ngx Archiving Integration (v1)

- **Status:** Implemented (`CE 2.1.0`)
- **Related Issues:** [coneshare/coneshare#553](https://github.com/coneshare/coneshare/issues/553) (originated from [#445](https://github.com/coneshare/coneshare/issues/445), companion to [#552](https://github.com/coneshare/coneshare/issues/552) External Signing)
- **Implemented Components:**
  - `backend/integrations/` *(organization-level DMS/archiving Django app)*:
    - `models.py` (`PaperlessConnection`, `PaperlessArchiveJob`)
    - `client.py` (`PaperlessClient`, SSRF-checked outbound HTTP client, v2.x & v3.x API v10 taxonomy/task helpers)
    - `serializers.py`, `views.py`, `admin_views.py`, `admin_urls.py`, `tasks.py`, `urls.py`, `admin.py`, `migrations/0001_initial.py`
  - `backend/backend/settings.py`, `backend/backend/urls.py`
  - `backend/core/serializers.py` (`paperless_configured` flag on authenticated user profile), `backend/core/views.py`, `backend/core/ssrf.py`, `backend/core/management/commands/reencrypt_data.py`
  - `backend/documents/serializers.py` (`DocumentDetailSerializer` with detail-only `paperless_archive`), `backend/documents/views.py`
  - `backend/sharelinks/serializers.py` (`ExternalSignatureSubmissionSerializer.paperless_archive`), `backend/sharelinks/external_signing_views.py`
  - `backend/tests/integrations/test_paperless.py`, `backend/tests/core/test_reencrypt_data.py`
  - `frontend/src/components/admin/PaperlessIntegrationCard.jsx`
  - `frontend/src/components/dialogs/PaperlessArchiveDialog.jsx`
  - `frontend/src/pages/AdminSettingsPage.jsx`, `frontend/src/pages/DocumentPage.jsx`
  - `frontend/src/components/documents/ExternalSignaturesSection.jsx`, `frontend/src/components/documents/DocumentHeader.jsx`
  - `frontend/src/components/viewer/ExternalSigningBar.jsx`
  - `frontend/src/services/api.js`, `frontend/src/utils/errorTranslator.js`, `frontend/src/locales/` (all 6 locales: `en`, `zh-hans`, `de`, `fr`, `ru`, `nl`)

---

## 1. Executive Summary & Scope

Self-hosted teams and solo operators frequently run [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) as their central DMS, OCR, and long-term archiving system while using Coneshare for controlled external sharing, engagement analytics, and external PDF signing (e.g., MoldSign / MSign / eIDAS local QES tools).

This implementation delivers **v1** of [#553](https://github.com/coneshare/coneshare/issues/553) aligned with community feedback (`@eiacub` in [#445](https://github.com/coneshare/coneshare/issues/445)):

### Scope (Implemented)
- **Organization / Admin-Level Connection Configuration:**
  - Single Paperless-ngx connection per organization configured in **Admin Settings → Integrations**: `is_enabled`, browser-reachable `Base URL` (e.g. `https://paperless.example.com`), encrypted `API Token` (registered in `reencrypt_data` for `SECRET_KEY` rotation), and optional `Default Tags` (selected from live Paperless-ngx tags).
  - For multi-user teams, Admin UI recommends a dedicated Paperless-ngx archiving service account (e.g., `coneshare-bot`) with `Documents`/`Tags`/`Correspondents`/`Document types`/`Paperless tasks: View` permissions and Workflows-based routing.
  - Built-in **Test Connection** action validating reachability, authentication, and API response structure before or after saving.
  - Zero UI clutter when disabled/unconfigured: archiving actions are hidden for organizations that do not use Paperless-ngx.
- **Two Archive Targets on One Shared Job Model:**
  1. **Accepted External Signature Submissions** (`ExternalSignatureSubmission` with `status == 'accepted'`, byte-for-byte original signed PDF with SHA-256 verification).
  2. **Managed Document Primary Versions** (`DocumentVersion` via `DocumentHeader` Actions menu — enables bilateral countersigned final PDFs uploaded via *Upload New Version* as well as collected File Request documents; blocks non-ready documents, unresolved `SecurityThreatEvent`, and unsupported file types such as `video` or `.zip`).
- **External Signing Bilateral UX Polish (`ExternalSigningBar`):**
  - When an external signing submission is `accepted` and the owner uploads a newer document version (e.g., countersigned v3), the viewer drops the numbered `1.` step prefix (`Download Latest PDF (vN)` / `Download PDF`) and renders a neutral status notice while keeping the accepted submission locked.
- **Explicit Manual Trigger Only:**
  - Triggered explicitly by an authorized manager via **"Send to Paperless-ngx"** on an accepted submission row or document header Actions menu.
  - No silent auto-archiving on accept, preventing partially signed bilateral contracts from being pushed prematurely before countersigning.
- **5 Core Paperless-ngx Metadata Fields (In-Dialog, Select-Only Taxonomy):**
  - Populated and reviewed inside the shared `PaperlessArchiveDialog` at push time:
    1. **Title** (`title`, max 128 chars, pre-filled from document name without `.pdf`, editable)
    2. **Correspondent** (`correspondent`, searchable single-select fetched live from Paperless-ngx)
    3. **Document type** (`document_type`, searchable single-select fetched live from Paperless-ngx)
    4. **Document date** (`created`, `YYYY-MM-DD`, pre-filled from `submission.submitted_at` or version timestamp, editable/clearable)
    5. **Tags** (`tags`, searchable multi-select fetched live from Paperless-ngx, pre-selected with Admin's default tags and reconciled against available taxonomy)
  - Strictly select existing Paperless-ngx taxonomy items (no on-the-fly creation) to guarantee classification consistency and prevent duplicate terms.
- **Byte-for-Byte Binary Integrity:**
  - Streams untouched original file bytes directly from internal storage (`submission.storage_key` or `version.original_storage_key || version.storage_key`).
  - Verifies SHA-256 against `submission.sha256_hash` (for submissions) prior to upload. Never watermarks, flattens, or rewrites the PDF, preserving embedded cryptographic signatures (e.g., PAdES / MoldSign).
- **Async Push, Paperless v2/v3 Task Resolution & Destination Pinning:**
  - Celery uploads via `POST /api/documents/post_document/`, records the target `paperless_base_url` and `paperless_task_id`, and polls `GET /api/tasks/?task_id=<uuid>` (supporting both Paperless-ngx v2.x list payloads and v3.x API v10 paginated `result_data.document_id` / `related_document_ids` schemas), plus on-demand manual refresh (`?sync=true`).
  - Resolves final `paperless_document_id` (rendering a clickable `Archived #ID` link built strictly from the job's own `paperless_base_url`, guarded by `isSafeUrl()`) or surfaces Paperless consumer failures (e.g., duplicate hash detection or parse errors).
  - Blocks duplicate pushes once a target has an active (`queued`/`uploading`/`processing`) or `archived` job; allows **Retry** (pre-filled with previous `metadata_snapshot`) when `failed`.

### Deferred (Out of Scope for v1 / Future Roadmap)
- Opt-in automatic archiving rules (e.g., "Accept & finalize" workflow).
- On-the-fly creation of missing Paperless-ngx correspondents, document types, or tags.
- Custom Paperless-ngx fields, title templates, or persistent pre-archive metadata storage on `Document`.
- Archiving Coneshare audit trails / completion certificates alongside the signed PDF.
- Automated post-archival retention/deletion policies in Coneshare.

---

## 2. Architecture & Data Model (`backend/integrations/`)

`backend/integrations/` cleanly separates **organization-level DMS/archiving integrations** from `backend/cloudfiles/` (per-user OAuth cloud storage drives) and is registered in `backend/backend/settings.py` (`INSTALLED_APPS`).

### 2.1 `PaperlessConnection` Model
- `organization`: `OneToOneField(Organization, related_name='paperless_connection')`
- `is_enabled`: `BooleanField(default=False)`
- `base_url`: `URLField(max_length=500, blank=True, default='')` (stripped of trailing `/`)
- `api_token`: `encrypt(models.TextField(blank=True, default=''))` (`django-cryptography`, registered in `backend/core/management/commands/reencrypt_data.py` under `MODELS_AND_FIELDS`; never returned in API responses, Celery args, or logs)
- `default_tag_ids`: `JSONField(default=list, blank=True)` (unique positive ints, max 20)
- `last_tested_at`, `last_test_ok`, `last_test_error`, `updated_by`

### 2.2 `PaperlessArchiveJob` Model
- `organization`: `ForeignKey(Organization, related_name='paperless_archive_jobs')`
- `submission`: nullable `ForeignKey('sharelinks.ExternalSignatureSubmission', related_name='paperless_archive_jobs')`
- `document_version`: nullable `ForeignKey('documents.DocumentVersion', related_name='paperless_archive_jobs')`
- `triggered_by`: nullable `ForeignKey(User, on_delete=SET_NULL)`
- `status`: `queued | uploading | processing | archived | failed` (`db_index=True`)
- `source_sha256`, `metadata_snapshot`
- `paperless_base_url`: required `CharField(max_length=500)` — normalized (`.strip().rstrip('/')`) and validated (`http://`/`https://`) in `save()`, binding every historical job and external document link to the exact Paperless server it targeted
- `paperless_task_id`, `paperless_document_id`, `archived_at`, `error_message`
- **Database Constraints & Indexes:**
  - `CheckConstraint` (`paperless_archive_job_exactly_one_target`): XOR enforcing exactly one of `submission` or `document_version` is set.
  - Partial `UniqueConstraint` (`unique_active_or_archived_paperless_job_per_submission`) and (`unique_active_or_archived_paperless_job_per_doc_version`) on `status in ('queued', 'uploading', 'processing', 'archived')`.
  - Composite indexes `pl_archive_sub_created_idx` and `pl_archive_docver_created_idx`.

---

## 3. Paperless-ngx HTTP Client & Security Guardrails (`backend/integrations/client.py`)

### 3.1 SSRF & Outbound URL Protection
`validate_paperless_base_url(url: str) -> str`:
1. Normalizes whitespace and trailing `/`; parses via `urlsplit` catching `ValueError` (e.g., malformed IPv6 brackets like `https://[bad`) as `serializers.ValidationError`.
2. Rejects query strings, fragments, and single-label Docker-internal hostnames without a dot (while permitting IPv4/IPv6 literals and dotted domains).
3. Delegates protocol (`http`/`https`), credentials-in-URL, port, DNS resolution, and loopback/link-local/cloud-metadata (`127.0.0.1`, `localhost`, `169.254.0.0/16`, `fd00:ec2::/64`) checks to `core.ssrf.validate_outbound_url` (which also catches `urlsplit` `ValueError`).
4. Re-validates `base_url` prior to every outbound request (`PaperlessClient._validated_base_url()`), translating temporary DNS failures (`DestinationResolutionError`) to retryable `PaperlessTransientError` and other validation errors to `PaperlessPermanentError`.
5. Uses `httpx.Client(follow_redirects=False)` so 3xx redirects cannot bypass validation or forward `Authorization: Token` to another host.

### 3.2 `PaperlessClient` Methods
- Headers: `Authorization: Token <api_token>`, `Accept: application/json` (compatible with Paperless-ngx v1.17+, v2.x, and v3.x).
- Timeouts: metadata/test `connect=5s, read/write=15s`; sync `connect/read/write=5s`; upload `connect=10s, read=60s, write=120s`.
- `test_connection()`: `GET /api/tags/?page_size=1` with clear error classification (`401`, `403`, `3xx`, `404`/non-JSON, network/TLS).
- `list_taxonomy(resource, query, max_items=500)`: paginates strictly via explicit `?page=<n>` on the validated `base_url` (ignoring remote `next` URLs).
- `post_document(...)`: sends `multipart/form-data` with preserved `content_type` and repeated `tags` form fields (`Mapping[str, str | list[str]]`).
- `get_task_status(task_id)`: supports both v2.x list payloads (`related_document`) and v3.x API v10 paginated responses (`results[0].result_data.document_id`, `related_document_ids`, lowercase `status`).

### 3.3 Error Classification
- **Transient (retryable):** `DestinationResolutionError`, `httpx.TimeoutException`, `httpx.ConnectError`, `httpx.RemoteProtocolError`, HTTP `429`/`502`/`503`/`504`, fileserver `APIException`/`RequestException`.
- **Permanent (mark `FAILED` immediately):** HTTP `400`/`401`/`403`/`404`/`413`/`422`, `3xx` redirects, non-DNS SSRF validation failures, missing file, SHA-256 mismatch, unsupported file type, unresolved security threat.

---

## 4. Backend API Design

### 4.1 Admin Configuration Endpoints (`backend/integrations/admin_views.py`)
Protected by `[IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission, IsAdmin]`:
- `GET /api/v1/admin/integrations/paperless/` — returns sanitized config (`has_token`, never `api_token`).
- `PUT /api/v1/admin/integrations/paperless/`:
  - Partial updates preserve omitted fields (`is_enabled`, `base_url`, `default_tag_ids`).
  - Changing `base_url` without supplying a new `api_token` is rejected (`400`) even when `is_enabled=False` (prevents stored-token exfiltration across hosts); explicitly clearing `base_url=""` clears `api_token`.
  - Updating `base_url` or rotating `api_token` clears `last_tested_at` / `last_test_ok` / `last_test_error`.
  - Bumps per-org options cache version and logs structured audit trail.
- `DELETE /api/v1/admin/integrations/paperless/` — removes `PaperlessConnection` (preserving historical `PaperlessArchiveJob` rows).
- `POST /api/v1/admin/integrations/paperless/test/` — refuses stored-token reuse when testing a different `base_url`.
- `GET /api/v1/admin/integrations/paperless/tags/` — lists live Paperless-ngx tags for the Admin default-tags picker once URL + token are saved (even before `is_enabled=True`).

### 4.2 User Capability Exposure (`backend/core/serializers.py` & `views.py`)
- Read-only `paperless_configured` on `UserSerializer` (zero direct import from `integrations`; `UserViewSet` uses `select_related('organization__paperless_connection')`).

### 4.3 Taxonomy Options Proxy (`backend/integrations/views.py`)
- `GET /api/v1/integrations/paperless/options/` — inherits global `DEFAULT_PERMISSION_CLASSES`, allowlists `resource`, caches 60s per org with versioned keys, supports `?q=` and `?refresh=true`.

### 4.4 Archive Endpoints & Embedded Serialization
- `POST/GET /api/v1/external-signatures/<submission_id>/archive/paperless/` — inherits global `DEFAULT_PERMISSION_CLASSES`, enforces `_can_user_manage_external_submission`, `status == ACCEPTED`, stale recovery, partial unique constraint (`409`), broker outage handling (`503` + mark failed).
- `POST/GET /api/v1/documents/<document_id>/archive/paperless/` — inherits global `DEFAULT_PERMISSION_CLASSES`, enforces `can_user_modify_document`, `doc.status == 'ready'`, unresolved `SecurityThreatEvent` guard, supported file-type allowlist (`pdf`, `image`, `document`, `spreadsheet`, `markdown`, and `text/plain`/`.txt`), stale recovery, partial unique constraint (`409`).
- `ExternalSignatureSubmissionSerializer` embeds prefetched `paperless_archive`.
- `DocumentDetailSerializer(DocumentSerializer)` embeds prefetched `paperless_archive` ONLY on detail actions (`retrieve`, `update`, `partial_update`, `promote_version`), keeping `GET /api/v1/documents/` and `GET /api/v1/folders/` free of Paperless queries.
- All serializers derive `paperless_document_url` strictly from `job.paperless_base_url` (never borrowing current `connection.base_url`).

---

## 5. Celery Async Pipeline & Recovery (`backend/integrations/tasks.py`)

### 5.1 `archive_submission_to_paperless_task(job_id)`
- Handles both `submission` and `document_version` targets (`max_retries=3`, backoff `10s / 30s / 60s`, `soft_time_limit=240, time_limit=300`).
- Verifies org connection still matches `job.paperless_base_url` before uploading; fails fast if the admin switched servers while the job was queued (never sends old server's taxonomy IDs to a new server).
- Streams original file via internal fileserver (retrying transient `APIException` / `RequestException`), verifies `sha256_hash` for submissions, posts to Paperless-ngx, transitions to `PROCESSING`, and schedules `poll_paperless_archive_task`.

### 5.2 `poll_paperless_archive_task(job_id, attempt)` & `sync_paperless_job_status(job_id)`
- Bounded polling schedule `POLL_DELAYS = (3, 5, 10, 20, 30, 30)`.
- `SUCCESS` → `ARCHIVED` (`paperless_document_id`, `archived_at`); `FAILURE` → `FAILED` (sanitized Paperless error message).
- **Server-switch recovery:** If org connection changed to a different `base_url` while `PROCESSING`, marks `FAILED` with a warning to check the previous server (never polls the new server with the old `task_id` and never deadlocks).
- **Absent task-record recovery:** If `get_task_status` returns `None` after `STALE_IN_FLIGHT_MINUTES` (15 min) elapsed since entering `PROCESSING`, transitions to `FAILED` to unlock retries (while leaving active slow OCR jobs returning `PENDING`/`STARTED` untouched).
- **Orphaned in-flight recovery:** `recover_stale_in_flight_jobs` transitions `QUEUED`/`UPLOADING` jobs with empty `paperless_task_id` older than 15 minutes to `FAILED` on `POST` or `GET ?sync=true`.

---

## 6. Frontend UX & Components

- **`PaperlessIntegrationCard.jsx`** (mounted inside **Admin Settings → Integrations** tab): auto-enables switch when entering initial URL + token unless explicitly toggled off; blocks saving with Retry when initial `GET` fails; clears stale test status on credential edits/save and discards superseded in-flight test responses; surfaces unavailable saved default tag IDs as removable `#ID` checkboxes; disables controls while saving; calls `refreshUser()` on save/disconnect.
- **`PaperlessArchiveDialog.jsx`** (shared by `ExternalSignaturesSection.jsx` and `DocumentPage.jsx` / `DocumentHeader.jsx`): waits for initial options load before enabling submit; reconciles selected tags against returned taxonomy; applies defaults on Reload recovery after initial load failure; preserves edits across background document refreshes; uses `max-h-[90dvh] overflow-y-auto overscroll-contain` for small screens.
- **`ExternalSignaturesSection.jsx` & `DocumentHeader.jsx` / `DocumentPage.jsx`**: hide Paperless controls when unconfigured or unsupported file type (checking `primaryVersion.file_name` fallback for `.txt`); live 4s polling capped at 30 ticks (reset on document/job switch) + manual sync; validate `paperless_document_url` via `isSafeUrl()` before rendering `<a href>`.
- **All 6 Locales (`en`, `zh-hans`, `de`, `fr`, `ru`, `nl`)** synchronized with zero inline `defaultValue` fallbacks in `t()` calls.

---

## 7. Verification Summary

- **Backend:** `tests/integrations/test_paperless.py` (32 passed), `tests/core/test_reencrypt_data.py` (4 passed), `tests/sharelinks/test_external_signing.py` (32 passed), `tests/documents/test_views.py` (135 passed), `mypy integrations` (0 issues).
- **Frontend:** `PaperlessIntegrationCard.test.jsx` (9 passed), `PaperlessArchiveDialog.test.jsx` (5 passed), `ExternalSignaturesSection.paperless.test.jsx` (4 passed), `DocumentHeader.test.jsx` (19 passed), `DocumentPage.test.jsx` (18 passed), `ExternalSigningBar.test.jsx` (8 passed), `AdminSettingsPage.test.jsx` (5 passed), `i18n.test.jsx` (21 passed), ESLint (0 errors), `npm run build` (clean).
- **Live E2E:** Verified end-to-end against Paperless-ngx v3.6.3 behind Nginx (`https://paperless.coneshare.com`) confirming exact byte-for-byte SHA-256 preservation, all 5 metadata fields, and v3 document ID resolution.
