# 🗄️ Feature Plan: Paperless-ngx Archiving Integration (v1)

- **Status:** Planned (Target: `CE 2.1.0`)
- **Related Issues:** [coneshare/coneshare#553](https://github.com/coneshare/coneshare/issues/553) (originated from [#445](https://github.com/coneshare/coneshare/issues/445), companion to [#552](https://github.com/coneshare/coneshare/issues/552) External Signing)
- **Target Components:**
  - `backend/integrations/` *(new lightweight Django app for organization-level DMS/archiving integrations)*:
    - `models.py` (`PaperlessConnection`, `PaperlessArchiveJob`)
    - `client.py` (`PaperlessClient`, SSRF-checked outbound HTTP client, taxonomy & task helpers)
    - `serializers.py`, `views.py`, `admin_views.py`, `tasks.py`, `urls.py`, `admin.py`
  - `backend/backend/settings.py`, `backend/backend/urls.py`
  - `backend/core/serializers.py` (`paperless_configured` flag on authenticated user profile)
  - `backend/sharelinks/serializers.py` (embed latest `paperless_archive` summary on `ExternalSignatureSubmissionSerializer`)
  - `backend/tests/integrations/` *(new test suite)*
  - `frontend/src/components/admin/PaperlessIntegrationCard.jsx` *(new)*
  - `frontend/src/components/dialogs/PaperlessArchiveDialog.jsx` *(new)*
  - `frontend/src/pages/AdminSettingsPage.jsx`
  - `frontend/src/components/documents/ExternalSignaturesSection.jsx`
  - `frontend/src/services/api.js`, `frontend/src/utils/errorTranslator.js`, `frontend/src/locales/` (all 6 locales: `en`, `zh-hans`, `de`, `fr`, `ru`, `nl`)

---

## 1. Executive Summary & Scope

Self-hosted teams and solo operators frequently run [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) as their central DMS, OCR, and long-term archiving system while using Coneshare for controlled external sharing, engagement analytics, and external PDF signing (e.g., MoldSign / MSign / eIDAS local QES tools).

This plan implements **v1** of [#553](https://github.com/coneshare/coneshare/issues/553) as a focused, minimal closed loop directly aligned with real-world community feedback (`@eiacub` in [#445](https://github.com/coneshare/coneshare/issues/445)):

### Scope (v1 — Included)
- **Organization / Admin-Level Connection Configuration:**
  - Single Paperless-ngx connection per organization configured in **Admin Settings**: `is_enabled`, public/browser-reachable `Base URL` (e.g. `https://paperless.example.com`), encrypted `API Token`, and optional `Default Tags` (selected from live Paperless-ngx tags).
  - For multi-user teams, Admin UI recommends creating a dedicated Paperless-ngx archiving service account (e.g., `coneshare-bot`) with scoped tag/correspondent permissions and routing final ownership/group visibility via Paperless-ngx Workflows, avoiding exposure of a personal admin's private taxonomy.
  - Built-in **Test Connection** action validating reachability, authentication, and permissions before or after saving.
  - Zero UI clutter when disabled/unconfigured: archiving actions are completely hidden for organizations that do not use Paperless-ngx.
- **Archive Target (Minimal Closed Loop):**
  - Strictly scoped in v1 to **Accepted External Signature Submissions** (`ExternalSignatureSubmission` with `status == 'accepted'`).
  - Data model (`PaperlessArchiveJob`) designed cleanly so `Document` and File Request `UploadedFile` targets can be added in v2 without schema rewrites.
- **Explicit Manual Trigger Only:**
  - Triggered explicitly by an authorized manager via **"Send to Paperless-ngx"** on an accepted submission row.
  - No silent auto-archiving on accept in v1, preventing partially signed bilateral contracts from being prematurely pushed before countersigning.
- **5 Core Paperless-ngx Metadata Fields (In-Dialog, Select-Only Taxonomy):**
  - Populated and reviewed inside the **"Send to Paperless-ngx"** dialog at push time:
    1. **Title** (`title`, pre-filled from document name without `.pdf`, editable)
    2. **Correspondent** (`correspondent`, searchable single-select fetched live from Paperless-ngx)
    3. **Document type** (`document_type`, searchable single-select fetched live from Paperless-ngx)
    4. **Document date** (`created`, `YYYY-MM-DD`, pre-filled from `submission.submitted_at`, editable/clearable)
    5. **Tags** (`tags`, searchable multi-select fetched live from Paperless-ngx, pre-selected with Admin's default tags)
  - Strictly select existing Paperless-ngx taxonomy items (no on-the-fly creation) to guarantee classification consistency and avoid duplicate tags/correspondents.
- **Byte-for-Byte Binary Integrity:**
  - Streams the untouched original signed PDF binary directly from `submission.storage_key` via the internal Go fileserver.
  - Verifies SHA-256 against `submission.sha256_hash` (when recorded) prior to upload. Never watermarks, flattens, or rewrites the PDF, preserving embedded cryptographic signatures (e.g., PAdES / MoldSign).
- **Async Push, Paperless Task Resolution & Duplicate Prevention:**
  - Celery uploads the PDF via `POST /api/documents/post_document/`, stores the returned `paperless_task_id`, and runs bounded status polling against `GET /api/tasks/?task_id=<uuid>` (plus on-demand manual refresh).
  - Resolves final `paperless_document_id` (rendering a clickable `Archived (#ID)` link to `{base_url}/documents/{id}/details`) or surfaces Paperless consumer failures (e.g., duplicate hash detection or parse error).
  - Blocks duplicate pushes once a submission has an active (`queued`/`uploading`/`processing`) or `archived` job; allows **Retry** (pre-filled with previous metadata) when a job is `failed`.

### Deferred (Out of Scope for v1 / Future Roadmap)
- Archiving collected File Request `UploadedFile` items and general `Document` versions (e.g., locally countersigned final PDFs re-uploaded as new document versions).
- Opt-in automatic archiving rules (e.g., "Accept & finalize" workflow for multi-step countersigning).
- On-the-fly creation of missing Paperless-ngx correspondents, document types, or tags.
- Custom Paperless-ngx fields, title templates, or persistent pre-archive metadata storage on `Document`.
- Archiving Coneshare audit trails / completion certificates alongside the signed PDF.
- Automated post-archival retention/deletion policies in Coneshare.

---

## 2. Architecture & Data Model (`backend/integrations/`)

Creating a dedicated lightweight app `backend/integrations/` cleanly separates **organization-level DMS/archiving integrations** from `backend/cloudfiles/` (which models per-user OAuth cloud storage drives like Dropbox/Google Drive/Nextcloud) and leaves room for future DMS connectors.

Register `'integrations'` in `backend/backend/settings.py` (`INSTALLED_APPS`).

### 2.1 `PaperlessConnection` Model
```python
class PaperlessConnection(BaseModel):
    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name='paperless_connection',
    )
    is_enabled = models.BooleanField(default=False)
    base_url = models.URLField(max_length=500, blank=True, default='')
    api_token = encrypt(models.TextField(blank=True, default=''))
    default_tag_ids = models.JSONField(default=list, blank=True)

    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_error = models.TextField(blank=True, default='')

    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='paperless_connections_updated',
    )
```

- **Token Security:** `api_token` uses `django_cryptography.fields.encrypt` (already used by `CloudConnection` in `backend/cloudfiles/models.py`). It is **never** returned in any API response, serializer output, Celery task argument, or log line.
- **Normalization:** `base_url` is stripped of trailing slashes (`https://paperless.example.com`) and validated on save and prior to every outbound request.
- **`default_tag_ids`:** Validated list of unique positive integers (e.g., `[3, 7]`).

### 2.2 `PaperlessArchiveJob` Model
```python
class PaperlessArchiveJob(BaseModel):
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        UPLOADING = 'uploading', 'Uploading'
        PROCESSING = 'processing', 'Processing'
        ARCHIVED = 'archived', 'Archived'
        FAILED = 'failed', 'Failed'

    ACTIVE_OR_ARCHIVED_STATUSES = (
        Status.QUEUED,
        Status.UPLOADING,
        Status.PROCESSING,
        Status.ARCHIVED,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='paperless_archive_jobs',
    )
    submission = models.ForeignKey(
        'sharelinks.ExternalSignatureSubmission',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='paperless_archive_jobs',
    )
    triggered_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='paperless_archive_jobs_triggered',
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.QUEUED,
        db_index=True,
    )
    source_sha256 = models.CharField(max_length=64, blank=True, default='')
    metadata_snapshot = models.JSONField(default=dict, blank=True)

    paperless_task_id = models.CharField(max_length=128, blank=True, default='', db_index=True)
    paperless_document_id = models.PositiveIntegerField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['submission', '-created_at'], name='pl_archive_sub_created_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['submission'],
                condition=Q(
                    submission__isnull=False,
                    status__in=['queued', 'uploading', 'processing', 'archived'],
                ),
                name='unique_active_or_archived_paperless_job_per_submission',
            ),
        ]
```

- **Why a partial `UniqueConstraint`?** Guarantees at the database level (in both PostgreSQL and SQLite) that concurrent clicks or race conditions can never create two overlapping active/archived jobs for the same `ExternalSignatureSubmission`, while still preserving historical `failed` rows as an audit trail when retrying.
- **Extensibility Note:** Adding `document` or `uploaded_file` nullable FKs in v2 only requires adding those columns + an XOR `CheckConstraint` and corresponding partial unique constraints—no redesign of job lifecycle or client code.

---

## 3. Paperless-ngx HTTP Client & Security Guardrails (`backend/integrations/client.py`)

### 3.1 SSRF & Outbound URL Protection
`base_url` must be the public / browser-reachable Paperless-ngx URL (e.g., `https://paperless.example.com`) rather than a Docker-internal container hostname (such as `http://paperless:8000`), because Coneshare and Paperless-ngx are typically deployed independently and `base_url` is also used directly to construct clickable `{base_url}/documents/{id}/details` links in the UI.

Add `validate_paperless_base_url(url: str) -> str`:
1. Strip whitespace and trailing `/`. Reject query strings, fragments, or embedded credentials (`user:pass@host`).
2. Call `validate_outbound_url(url)` from `backend/core/ssrf.py` (blocks `http`/`https` violations, `localhost`/`127.0.0.1`/`::1`, link-local `169.254.0.0/16`, multicast, unspecified `0.0.0.0`, and AWS IMDSv6 `fd00:ec2::/64`; additionally reject single-label internal hostnames without a dot such as `paperless` so Docker-internal container aliases cannot be configured).
3. Explicitly reject hosts/origins matching Coneshare's own internal `FILESERVER_URL` (scheme + hostname + port, or resolved IP+port when configured) to prevent an admin misconfiguration from pointing Paperless uploads back at the internal fileserver.
4. Re-validate `base_url` right before every outbound HTTP request (defense against DNS rebinding between save time and execution time).
5. Always pass `follow_redirects=False` on `httpx.Client` (treat 3xx redirects as a configuration error—e.g., instruct admin to use the final `https://` URL—so an open redirect cannot bypass URL validation or forward the `Authorization: Token` header to another host).

### 3.2 `PaperlessClient` Methods
All requests use:
- Header: `Authorization: Token <api_token>`, `Accept: application/json; version=5` (compatible with Paperless-ngx v2.x REST API; fallback-safe since Paperless defaults gracefully if version omitted, or omit version pin and stick to standard `/api/` endpoints verified across Paperless-ngx v1.17–v2.x).
  - *Decision:* Omit strict API version header pin (`Accept: application/json`) so both Paperless-ngx 1.17+ and 2.x instances work cleanly out of the box.
- Explicit timeouts:
  - Metadata / test / task poll: `httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)`
  - Document upload (`post_document`): `httpx.Timeout(connect=10.0, read=60.0, write=120.0, pool=10.0)`

Methods:
1. **`test_connection() -> dict`**:
   - Calls `GET {base_url}/api/tags/?page_size=1`.
   - Distinguishes and translates errors cleanly:
     - `401 Unauthorized` → invalid API token.
     - `403 Forbidden` → token lacks required Paperless-ngx API permissions.
     - `3xx` → redirect detected; ask admin to configure the exact final URL (e.g., `https://...`).
     - `404` / non-JSON → URL does not appear to be a Paperless-ngx API root.
     - Network/TLS/timeout → unreachable host or TLS certificate error.
2. **`list_taxonomy(resource: Literal['correspondents', 'document_types', 'tags'], *, query: str = '', max_items: int = 500) -> list[dict]`**:
   - Fetches `GET {base_url}/api/{resource}/?page_size=100&ordering=name` (and `&name__icontains=<query>` when `query` is provided).
   - Follows pagination up to `max_items` (max 5 pages) while ensuring every `next` page URL is ignored in favor of explicitly constructing `?page=<n>` on the validated `base_url` (never blindly following remote `next` URLs—prevents SSRF via compromised/misconfigured reverse-proxy headers!).
   - Returns compact `[{"id": int, "name": str}]` items (and `color` for tags if desired).
3. **`post_document(*, file_obj, file_name: str, title: str | None = None, created: str | None = None, correspondent_id: int | None = None, document_type_id: int | None = None, tag_ids: list[int] | None = None) -> str`**:
   - Builds `multipart/form-data`:
     - `files = [('document', (file_name, file_obj, 'application/pdf'))]`
     - `data: list[tuple[str, str]] = []`
       - `('title', title)` if non-empty
       - `('created', created)` if non-empty (`YYYY-MM-DD`)
       - `('correspondent', str(correspondent_id))` if set
       - `('document_type', str(document_type_id))` if set
       - For each `tid` in `tag_ids`: `('tags', str(tid))` (Paperless-ngx requires repeated `tags` fields, NOT comma-separated strings).
   - Calls `POST {base_url}/api/documents/post_document/`.
   - Parses returned JSON string (or stripped plain-text UUID) as `paperless_task_id` and returns it.
4. **`get_task_status(task_id: str) -> dict | None`**:
   - Calls `GET {base_url}/api/tasks/?task_id={quote(task_id, safe='')}`.
   - Paperless returns a JSON array (usually 0 or 1 object). Extracts:
     - `status`: `'PENDING' | 'STARTED' | 'SUCCESS' | 'FAILURE'`
     - `related_document`: integer ID parsed safely from string/int (e.g., `"42"` → `42`)
     - `result`: string detail/error message (e.g., duplicate warning or OCR/PDF failure reason).

### 3.3 Error Classification
- **Transient (eligible for Celery upload retry):** `httpx.TimeoutException`, `httpx.ConnectError`, `httpx.RemoteProtocolError`, HTTP `429`, `502`, `503`, `504`.
- **Permanent (mark `FAILED` immediately, no retry):** HTTP `400`, `401`, `403`, `404`, `413` (payload too large), `422`, `3xx` redirect, SSRF validation failure, missing local file, SHA-256 mismatch.

---

## 4. Backend API Design

### 4.1 Admin Configuration Endpoints (`backend/integrations/admin_views.py`)
Restricted to authenticated Organization Admins (inheriting global `DEFAULT_PERMISSION_CLASSES` + `IsAdmin` from `core.permissions`, matching `backend/core/admin_views.py` — do not strip `APIKeyTierPermission` / `OAuth2ScopePermission`).

- **`GET /api/v1/admin/integrations/paperless/`**
  - Returns:
    ```json
    {
      "is_enabled": true,
      "base_url": "https://paperless.example.com",
      "has_token": true,
      "default_tag_ids": [3, 7],
      "last_tested_at": "2026-12-30T10:00:00Z",
      "last_test_ok": true,
      "last_test_error": ""
    }
    ```
  - If no `PaperlessConnection` row exists yet for the org, returns defaults (`is_enabled: false`, `base_url: ""`, `has_token: false`, `default_tag_ids: []`).
- **`PUT /api/v1/admin/integrations/paperless/`**
  - Payload: `{ is_enabled, base_url, api_token (optional), default_tag_ids }`.
  - Validation rules:
    - When `is_enabled=True`: `base_url` must be non-empty and pass `validate_paperless_base_url`; either a non-empty `api_token` must be supplied OR an existing saved token must already exist.
    - When `api_token` is omitted or empty string: preserves the existing encrypted token (so admins can toggle `is_enabled` or edit `default_tag_ids` without re-pasting the token).
    - `default_tag_ids`: list of unique positive ints (max 20).
  - Emits a structured audit log (`logger.info`) recording `admin_user_id`, `organization_id`, `is_enabled`, `base_url`, `token_updated: bool`, `default_tag_ids` (never logging the token value).
- **`DELETE /api/v1/admin/integrations/paperless/`**
  - Deletes or clears `PaperlessConnection` (disables integration, removes stored token and URL); emits audit log. Existing `PaperlessArchiveJob` history records remain intact.
- **`POST /api/v1/admin/integrations/paperless/test/`**
  - Payload (optional overrides): `{ base_url?, api_token? }`.
  - Tests either the unsaved credentials from the request (falling back to the stored token if `api_token` is omitted and `base_url` matches the stored URL!) or the saved connection.
  - **Credential boundary guard:** If `base_url` in the test request differs from the stored `base_url` and `api_token` is omitted, **do NOT send the stored `api_token` to the new URL** (prevents unintended credential reuse across distinct hosts). Require an explicit `api_token` whenever testing a changed `base_url`.
  - Updates `last_tested_at` / `last_test_ok` / `last_test_error` when testing the saved connection, and returns `{ "ok": true/false, "detail": "..." }`.

### 4.2 User Capability Exposure (`backend/core/serializers.py`)
- Add read-only boolean `paperless_configured` to `UserSerializer` (served via `GET /api/v1/users/{id}/`):
  - Returns `True` iff the user's organization has a `PaperlessConnection` with `is_enabled=True`, non-empty `base_url`, and non-empty `api_token`.
  - **Dependency & query hygiene:** Keep `core` free of direct imports from `integrations` (read via `getattr(obj.organization, 'paperless_connection', None)` catching `ObjectDoesNotExist`), and add `select_related('organization__paperless_connection')` on user profile queries to avoid N+1 queries.
- Trigger `refreshUser()` in `AdminSettingsPage.jsx` after saving/deleting Paperless-ngx settings so UI state updates immediately without page reload.

### 4.3 Paperless Taxonomy Options Proxy (`backend/integrations/views.py`)
- **`GET /api/v1/integrations/paperless/options/`**
  - Permission: Inherit global `DEFAULT_PERMISSION_CLASSES` (do not override with bare `[IsAuthenticated]`, preserving `APIKeyTierPermission` and `OAuth2ScopePermission` so OAuth 2.1 tokens remain restricted to `documents.`/`datarooms.`/`sharelinks.`). Active user whose org has an enabled `PaperlessConnection`; returns `400` with code `paperless_not_configured` if not configured/enabled.
  - Optional query params:
    - `q`: optional search string forwarded as `name__icontains`
    - `resource`: optional filter (`all` default, or `correspondents` / `document_types` / `tags`)
    - `refresh`: optional `true` to bypass short cache
  - Short per-org cache (e.g., 60s keyed by `org_id` + `resource` + normalized `q`) to keep dialog opens snappy while reflecting newly added Paperless categories on refresh.
  - Response:
    ```json
    {
      "correspondents": [{"id": 1, "name": "Acme Corp"}],
      "document_types": [{"id": 2, "name": "Contract"}],
      "tags": [{"id": 3, "name": "Signed"}, {"id": 7, "name": "Coneshare"}],
      "default_tag_ids": [3, 7],
      "base_url": "https://paperless.example.com"
    }
    ```
  - Note: Returning `base_url` (never `api_token`) lets the frontend build clickable document links if needed, or even better, the backend serializer directly computes `paperless_document_url` per archived job!

### 4.4 Submission Archive Endpoints (`backend/integrations/views.py`)
- **`POST /api/v1/external-signatures/<submission_id>/archive/paperless/`**
  - Permission & Authorization: Inherit global `DEFAULT_PERMISSION_CLASSES` (enforcing `read_write` tier for API keys and restricting OAuth 2.1 scope prefixes) and reuse `_can_user_manage_external_submission(request.user, submission)` (`404`/`403` otherwise, matching existing external signing endpoints).
  - Preconditions (validated inside `transaction.atomic()` with `select_for_update()` on the `ExternalSignatureSubmission` row — locking only the submission row via `of=('self',)` for PostgreSQL compatibility):
    1. Organization has an enabled, configured `PaperlessConnection` (`400 paperless_not_configured` otherwise).
    2. `submission.status == ExternalSignatureSubmission.Status.ACCEPTED` (`400 submission_not_accepted` otherwise).
    3. **Stale in-flight recovery:** If an existing job for this submission is still in `queued` or `uploading` with empty `paperless_task_id` and `updated_at` older than **15 minutes** (e.g., worker crash/restart mid-upload), mark it `failed` (`"Archiving task timed out before reaching Paperless-ngx. Please retry."`) so the partial `UniqueConstraint` unlocks cleanly.
    4. No remaining `PaperlessArchiveJob` for this submission with `status in ('queued', 'uploading', 'processing', 'archived')` (`409 already_archived_or_in_progress` otherwise).
  - Request payload:
    ```json
    {
      "title": "IT Services Agreement No. 123/2027",
      "document_date": "2026-12-30",
      "correspondent_id": 1,
      "document_type_id": 2,
      "tag_ids": [3, 7]
    }
    ```
    - `title`: optional string (max 128 chars — Paperless-ngx `Document.title` max length is 128; trim whitespace).
    - `document_date`: optional ISO date (`YYYY-MM-DD`, validated via `DateField`).
    - `correspondent_id`: optional positive int (`null` allowed).
    - `document_type_id`: optional positive int (`null` allowed).
    - `tag_ids`: optional list of unique positive ints (max 50).
  - Creates `PaperlessArchiveJob(status='queued', source_sha256=submission.sha256_hash, metadata_snapshot=...)`.
  - Schedules `archive_submission_to_paperless_task.delay(str(job.id))` via `transaction.on_commit(...)` (or after transaction commits, catching broker enqueue failures: if `.delay()` raises, marks the job `FAILED` with `"Archive queue is temporarily unavailable."` and returns `503 paperless_queue_unavailable` so the submission is never stuck in `queued`).
  - Returns `202 Accepted` with the serialized `PaperlessArchiveJob`.

- **`GET /api/v1/external-signatures/<submission_id>/archive/paperless/`**
  - Permission & Authorization: Inherit global `DEFAULT_PERMISSION_CLASSES` and enforce `_can_user_manage_external_submission(request.user, submission)`.
  - Optional query param `?sync=true`:
    - If the latest job is in `queued`/`uploading` with empty `paperless_task_id` and older than 15 minutes, transitions it to `failed` so the user can retry immediately.
    - If the latest job is in `processing` state and has `paperless_task_id`, performs a single synchronous `get_task_status()` check against Paperless-ngx (with short 5s timeout and row lock update) to immediately update `archived` / `failed` when the user clicks "Refresh status".
  - Returns latest `PaperlessArchiveJob` (or `null` / `204` if never archived).

- **Embedded Field on `ExternalSignatureSubmissionSerializer` (`backend/sharelinks/serializers.py`)**:
  - Adds read-only `paperless_archive` field (serialized from prefetched latest `PaperlessArchiveJob` to avoid N+1 queries):
    ```json
    {
      "id": "...",
      "status": "archived",
      "paperless_document_id": 42,
      "paperless_document_url": "https://paperless.example.com/documents/42/details",
      "error_message": "",
      "metadata_snapshot": { ... },
      "archived_at": "2026-12-30T10:05:12Z",
      "created_at": "2026-12-30T10:05:00Z"
    }
    ```
  - `paperless_document_url` is computed only when `paperless_document_id` is set and the org's `PaperlessConnection.base_url` is present.

---

## 5. Celery Async Pipeline & Status Polling (`backend/integrations/tasks.py`)

### 5.1 `archive_submission_to_paperless_task(job_id: str)`
1. Inside `transaction.atomic()`, row-lock `PaperlessArchiveJob` (`select_for_update()`):
   - Guard: only proceed if `job.status == QUEUED`.
   - Re-validate `submission.status == ACCEPTED` and org `PaperlessConnection` is still enabled & configured (fail closed if disabled or revoked while queued).
   - Transition `job.status = UPLOADING` and save.
2. Outside the DB transaction (never hold row locks across network I/O):
   - Fetch internal download URL from `fileserver_client.generate_download_url(submission.storage_key, is_internal=True)`.
   - Stream the raw untouched PDF into a `tempfile.SpooledTemporaryFile(max_size=10 * 1024 * 1024)` while computing SHA-256 on the fly.
   - If `submission.sha256_hash` is non-empty and computed SHA-256 does not match → permanent failure (`"Integrity verification failed: file checksum mismatch."`).
   - Rewind `temp_file.seek(0)` and call `PaperlessClient(connection).post_document(...)` with the exact untouched bytes and metadata from `job.metadata_snapshot`.
3. Handling outcomes:
   - **Success (`paperless_task_id` returned):**
     - Update `job.status = PROCESSING`, `job.paperless_task_id = task_id`, `job.error_message = ''`.
     - Schedule `poll_paperless_archive_task.apply_async(args=[str(job.id), 1], countdown=3)`.
   - **Transient network/5xx error (up to 3 retries with exponential backoff `10s, 30s, 60s`):**
     - Reset `job.status = QUEUED` before raising `self.retry(...)` (if retries remain); on final retry exhaustion, mark `job.status = FAILED` with sanitized error message.
   - **Permanent error (4xx, SSRF, integrity failure, missing file):**
     - Immediately mark `job.status = FAILED` with sanitized, actionable `error_message` (never leaking `api_token`).

### 5.2 `poll_paperless_archive_task(job_id: str, attempt: int = 1)`
- Bounded schedule: `POLL_DELAYS = (3, 5, 10, 20, 30, 30)` (total ~98s coverage for Paperless OCR/consumption).
- Loads job + org `PaperlessConnection`; exits cleanly if job is no longer `PROCESSING` or has no `paperless_task_id`.
- Calls `PaperlessClient(connection).get_task_status(job.paperless_task_id)`:
  - `SUCCESS`: inside `transaction.atomic()` + `select_for_update()`, verify still `PROCESSING`, set `status = ARCHIVED`, `paperless_document_id = related_document`, `archived_at = timezone.now()`, `error_message = ''`.
  - `FAILURE`: set `status = FAILED`, `error_message = result[:1000]` (surfaces Paperless duplicate warnings like `"Not consuming ...: It is a duplicate of ..."` directly to the user).
  - `PENDING` / `STARTED` / not yet indexed / transient poll error:
    - If `attempt < len(POLL_DELAYS)`: schedule `poll_paperless_archive_task.apply_async(args=[str(job.id), attempt + 1], countdown=POLL_DELAYS[attempt])`.
    - Otherwise: leave status as `PROCESSING` (do NOT falsely mark `FAILED` just because OCR took > 98s); user can click **Refresh status** (`?sync=true`) in the UI at any time to sync the final result.

---

## 6. Frontend UX & Components

### 6.1 Admin Settings Card (`frontend/src/components/admin/PaperlessIntegrationCard.jsx`)
Rendered inside `AdminSettingsPage.jsx` (in the Cloud / Integrations area):
- **Fields:**
  - `Enable Paperless-ngx Archiving` switch
  - `Base URL` input (placeholder `https://paperless.example.com`) with concise hint that the URL must be publicly / browser-reachable (used both for API archiving and direct document links)
  - `API Token` password input (when `has_token === true`, displays helper badge *"Token saved — leave blank to keep current token"*) + concise guidance for multi-user teams to use a dedicated Paperless-ngx service account (e.g., `coneshare-bot`) with Workflows rather than a personal superuser token
  - **Test Connection** button → calls `POST /api/v1/admin/integrations/paperless/test/`, shows inline success/error banner with timestamp
  - **Default Tags** multi-select chip/checklist picker (loaded from Paperless-ngx once connected; allows selecting e.g. `Coneshare`, `Signed` as default pre-selected tags for all archive pushes)
  - **Save** and **Disconnect / Clear** buttons
- Calls `refreshUser()` on save/delete so `user.paperless_configured` updates live.

### 6.2 External Signatures Section (`frontend/src/components/documents/ExternalSignaturesSection.jsx`)
- Only renders Paperless-ngx controls when `user?.paperless_configured === true` (or when a submission already has an existing `paperless_archive` record so historical archived badges remain visible even if later disabled).
- On each submission row where `submission.status === 'accepted'`:
  - **No archive job:** Action button **"Send to Paperless-ngx"** (opens `PaperlessArchiveDialog`).
  - **`queued` / `uploading` / `processing`:** Spinning badge **"Archiving..."** / **"Processing in Paperless..."** + small refresh icon button (`GET .../archive/paperless/?sync=true`), plus lightweight UI polling every 4s while the component is mounted and any submission is in-flight (capped cleanly, e.g., up to 2 minutes).
  - **`archived`:** Green badge **"Archived"** (or **"Archived #42"**) wrapped as an external link (`target="_blank" rel="noopener noreferrer"`) only when `paperless_document_url` passes `isSafeUrl()` (`http:`/`https:`). No duplicate-send button.
  - **`failed`:** Destructive badge **"Archive Failed"** with tooltip/inline error detail + **"Retry"** button (re-opens `PaperlessArchiveDialog` pre-populated with `metadata_snapshot` from the failed job).

### 6.3 Archive Metadata Dialog (`frontend/src/components/dialogs/PaperlessArchiveDialog.jsx`)
- Opens when clicking **"Send to Paperless-ngx"** or **"Retry"**.
- Lazy-fetches `GET /api/v1/integrations/paperless/options/` on open (with a manual "Reload options" button and clear error banner if Paperless-ngx is unreachable).
- **5 Core Metadata Fields:**
  1. **Title** (`Input`, max 128 chars) — default: document name with `.pdf` suffix stripped (or failed job's `metadata_snapshot.title` on retry).
  2. **Document Date** (`Input type="date"`) — default: `YYYY-MM-DD` from `submission.submitted_at` (clearable).
  3. **Correspondent** (searchable select combobox over Paperless `correspondents`, optional, "None" option).
  4. **Document Type** (searchable select combobox over Paperless `document_types`, optional, "None" option).
  5. **Tags** (searchable multi-select badge/checkbox list over Paperless `tags`, pre-selected with `default_tag_ids` on first send or previous `tag_ids` on retry).
- **Footer Integrity Note:** Concise muted notice explaining that the original signed PDF binary will be sent untouched to preserve digital signatures.
- **Submit:** Calls `POST /api/v1/external-signatures/{id}/archive/paperless/`, closes dialog on `202`, triggers parent submission list refresh / starts status polling, and displays a toast confirmation.

### 6.4 Internationalization (`frontend/src/locales/`)
- Add all new translation keys across all **6 locales** (`en`, `zh-hans`, `de`, `fr`, `ru`, `nl`) with natural, concise copy and no inline `defaultValue` fallbacks in `t()` calls.

---

## 7. Security & Reliability Checklist

| Risk / Edge Case | Mitigation |
|---|---|
| **Non-admin SSRF / internal host misconfiguration** | Only organization Admins can configure `base_url`. `validate_paperless_base_url` requires a browser-reachable host (rejecting single-label Docker aliases, loopback, cloud metadata `169.254.169.254` / `fd00:ec2::/64`, credentials-in-URL, and Coneshare's own `FILESERVER_URL`). `follow_redirects=False` prevents 302 bypasses. |
| **Credential reuse across distinct hosts in Test Connection** | Testing a *different* `base_url` than the saved one refuses to reuse the stored `api_token`; admin must supply a token explicitly. |
| **Token exposure in DB / API / Celery / Logs** | Encrypted at rest with `django-cryptography`; never serialized to API; never passed as Celery arg (task loads from DB by `job_id`); scrubbed from exception messages. |
| **Unauthorized archiving / global permission bypass** | Views inherit global `DEFAULT_PERMISSION_CLASSES` (`APIKeyTierPermission`, `OAuth2ScopePermission`) and strictly enforce `_can_user_manage_external_submission(request.user, submission)` (same guard as Accept/Download/Delete). |
| **Premature archiving of unaccepted / pending submissions** | Enforced on both API (`400`) and Celery task re-check (`submission.status == ACCEPTED`). |
| **Broken cryptographic signatures (MoldSign / PAdES)** | Reads `submission.storage_key` directly (original uploaded binary), checks SHA-256 against `submission.sha256_hash`, streams untouched bytes to Paperless-ngx. |
| **Double-click / concurrent duplicate pushes** | `transaction.atomic()` + `select_for_update(of=('self',))` on `ExternalSignatureSubmission` + DB partial `UniqueConstraint` on active/archived statuses. |
| **Worker crash leaving job stuck in `queued`/`uploading`** | 15-minute staleness guard on `POST` and `GET ?sync=true` transitions orphaned jobs (without `paperless_task_id`) to `failed`, unlocking the partial `UniqueConstraint` for retries. |
| **Broker down on enqueue** | Catch `.delay()` exception after commit, transition job to `FAILED` (so it doesn't stay stuck in `queued` blocking retries), and return `503`. |
| **Paperless duplicate document rejection** | `poll_paperless_archive_task` parses Paperless `GET /api/tasks/?task_id=...` `FAILURE` payload and displays the exact Paperless reason to the user. |
| **PostgreSQL `FOR UPDATE` + nullable JOIN error** | Always lock explicitly (`select_for_update(of=('self',))`) and never combine `select_for_update()` with nullable `select_related` joins. |
| **DOM-based XSS on external document link** | Validate `paperless_document_url` via `isSafeUrl()` (`http:`/`https:` only) before rendering `<a href>` in `ExternalSignaturesSection.jsx`. |

---

## 8. Implementation Phases & Verification Plan

### Phase 1: Backend Core & Models
1. Scaffold `backend/integrations/` app, add to `INSTALLED_APPS`, create `PaperlessConnection` and `PaperlessArchiveJob` models *(note: migrations are generated/applied manually by the maintainer per workspace policy)*.
2. Implement `PaperlessClient` and `validate_paperless_base_url` in `backend/integrations/client.py`.
3. Implement Admin config/test endpoints (`admin_views.py`), taxonomy proxy (`views.py`), and `paperless_configured` on `UserSerializer` (zero direct import from `integrations`, with `select_related`).

### Phase 2: Async Archiving Pipeline & Submission Integration
1. Implement `POST/GET /api/v1/external-signatures/<id>/archive/paperless/`.
2. Implement `archive_submission_to_paperless_task` and `poll_paperless_archive_task` in `backend/integrations/tasks.py`.
3. Embed prefetched `paperless_archive` summary in `ExternalSignatureSubmissionSerializer`.

### Phase 3: Frontend UI & Locales
1. Add API client methods in `frontend/src/services/api.js` and error codes in `frontend/src/utils/errorTranslator.js`.
2. Build `PaperlessIntegrationCard.jsx` and wire into `AdminSettingsPage.jsx`.
3. Build `PaperlessArchiveDialog.jsx` and wire into `ExternalSignaturesSection.jsx`.
4. Add i18n strings to all 6 locale files (`en`, `zh-hans`, `de`, `fr`, `ru`, `nl`).

### Phase 4: Automated Testing & Real-World Verification
- **Backend (`pytest` in `backend/tests/integrations/`):**
  - Admin config CRUD: non-admin `403`, token encryption & non-exposure, preserving token on blank update, outbound URL validation (single-label Docker aliases, loopback, `169.254.169.254`, `FILESERVER_URL`, redirects), blocking saved-token reuse when testing a changed `base_url`.
  - Taxonomy proxy & global permission guards: pagination via `page=` (ignoring remote `next` URLs), search query forwarding, disabled org `400`, OAuth 2.1 scope restriction (`403` for non-allowed module prefix).
  - Archive submission endpoint: permission checks (non-owner / collaborator `403`, read-only API key `403`), non-accepted submission `400`, duplicate active/archived `409`, stale `queued`/`uploading` job recovery after 15 min, retry allowed after `failed`, broker outage returns `503` and marks job `failed`.
  - Celery upload & polling tasks: byte-for-byte binary equality & SHA-256 mismatch failure, repeated `tags` form fields + all 5 metadata fields sent accurately, transient 503 retries vs permanent 401/400 immediate failure, `GET /api/tasks/` resolving `SUCCESS` → `archived` (`paperless_document_id`) and `FAILURE` (duplicate PDF) → `failed` with error message.
- **Frontend (`vitest` — add new test files to `frontend/vitest.whitelist.json`):**
  - `PaperlessIntegrationCard.test.jsx`: save, blank token preserve, test connection success/error, default tag picker.
  - `PaperlessArchiveDialog.test.jsx`: loads live options, pre-fills title/date/default tags, search/filter correspondent/type/tags, submits payload, retries with prior metadata snapshot.
  - `ExternalSignaturesSection.test.jsx`: hidden when `paperless_configured=false`, renders `Send to Paperless-ngx`, `Processing` refresh, `Archived (#ID)` link, and `Failed` retry flow.
- **Static checks:** `mypy` on backend, `npm run lint` (0 errors, 0 warnings) on frontend.
- **Real-World E2E Checklist (for `@eiacub` MoldSign test build):**
  - Connect local/LAN Paperless-ngx instance via Base URL + API Token → Test Connection green.
  - Upload PDF → External Signing link → download → sign externally with MoldSign Desktop → re-upload → Accept.
  - Click **Send to Paperless-ngx**, pick Correspondent + Document Type + Title + Document Date + Tags → confirm push.
  - Verify `Archived (#ID)` link opens the exact document in Paperless-ngx with all 5 metadata fields applied.
  - Download the archived original PDF from Paperless-ngx and verify the MoldSign digital signature validates intact (byte-for-byte identical SHA-256).
