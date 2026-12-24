# ✍️ Feature Plan: External Signing Workflow for Share Links (eIDAS / Local QES Support)

- **Status:** Proposed / Pending Implementation
- **Target Milestone:** `CE 2.1.0`
- **Related Issues:** [coneshare/coneshare#552](https://github.com/coneshare/coneshare/issues/552) (split from [#445](https://github.com/coneshare/coneshare/issues/445); pairs with [#553](https://github.com/coneshare/coneshare/issues/553) Paperless-ngx Archiving)
- **Target Components:**
  - `backend/sharelinks/` (`models.py`, `serializers.py`, `views.py`, `urls.py`, `tasks.py`, `templates/sharelinks/`)
  - `backend/automations/` (`serializers.py`, `emails.py`, `tasks.py`)
  - `backend/documents/` (`services.py`)
  - `backend/backend/settings.py`
  - `frontend/src/components/links/LinkSheet.jsx`
  - `frontend/src/pages/ShareLinkViewerPage.jsx`
  - `frontend/src/pages/DocumentPage.jsx`
  - `frontend/src/pages/AutomationsPage.jsx`
  - `frontend/src/components/documents/ExternalSignaturesSection.jsx` (new)
  - `frontend/src/components/viewer/ExternalSigningBar.jsx` (new)
  - `frontend/src/services/api.js`, `frontend/src/utils/errorTranslator.js`, `frontend/src/locales/`

---

## 1. Executive Summary & Scope

In jurisdictions with established national eID / Qualified Electronic Signature (QES) infrastructure (e.g., Moldova's MSign/MoldSign, EU eIDAS providers, local CA / USB token desktop tools), agreements must be signed externally with government-backed or local cryptographic certificates rather than drawn/typed browser signatures.

This plan implements a lean, provider-agnostic **External Signing** workflow on single-document Share Links so recipients can review a document with full page-by-page engagement tracking, download the untouched original PDF, sign it externally, and upload the signed PDF back on the same link—while preserving exact binary bytes so embedded cryptographic signatures remain valid.

### Scope (`CE 2.1.0` MVP)
- **Included:**
  - `enable_external_signing` on single-document PDF `ShareLink`s (supported on both newly created links and existing review links for seamless *Review → Signing* transition).
  - Automatic policy enforcement when enabled: `requires_email=True`, `requires_email_verification=True`, `allow_download=True`, `enable_watermark=False`.
  - Dedicated `ExternalSignatureSubmission` model (1 row per `(share_link, signer_email)`, 3 states: `submitted`, `correction_requested`, `accepted`) storing returned signed PDFs independently of the root Documents library, recording `source_version_number` (e.g., `v1`) and `sha256_hash`.
  - Two-step direct upload (`upload-request` → Go `core` file server → `upload-finalize`) bound to `request.session`, with strict byte-for-byte preservation (zero PDF rewriting, merging, compression, or watermarking).
  - Sender review actions under the original Document detail view: **Download Original Signed PDF** (attachment only), **Accept** (permanently locks submission), and **Request Correction** (notifies recipient to re-upload on the same link).
  - Unified `snake_case` Automation/Webhook events (`document_signature_submitted`, `document_signature_accepted`) and transactional email notifications.
  - Full 6-locale i18n (`en`, `zh-hans`, `de`, `fr`, `ru`, `nl`) and TDD backend (`pytest`) + frontend (`vitest`) test coverage.
- **Deferred (Out of Scope for `CE 2.1.0`):**
  - Multi-party sequential/parallel external signing workflows and countersigning chains.
  - Automated X.509 / PAdES cryptographic signature validation.
  - Downloadable legal audit certificates & enterprise audit log exports.
  - Dataroom-wide bulk external signing.
  - Paperless-ngx archiving push (tracked separately in [#553](https://github.com/coneshare/coneshare/issues/553)).

---

## 2. Data Model & Migration (`backend/sharelinks/models.py`)

### 2.1 `ShareLink` Extension
Add one field to `ShareLink`:

```python
enable_external_signing = models.BooleanField(default=False)
```

- **Backward Compatibility:** Existing `ShareLink` rows default to `enable_external_signing=False`.
- **Target Constraint:** Valid only for single-document PDF links (`document is not None`, `dataroom is None`, `document.type == 'pdf'`).

### 2.2 New `ExternalSignatureSubmission` Model
Store signed PDF submissions separately from the root `Document` table so returned copies never clutter `/documents/` and never enter preview rasterization or watermarking pipelines. Maintain **one row per `(share_link, signer_email)`** (re-uploads update in place and delete the replaced physical file on commit), keeping the state machine to 3 clean states.

```python
class ExternalSignatureSubmission(BaseModel):
    class Status(models.TextChoices):
        SUBMITTED = 'submitted', 'Submitted'
        CORRECTION_REQUESTED = 'correction_requested', 'Correction Requested'
        ACCEPTED = 'accepted', 'Accepted'

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name='external_signature_submissions'
    )
    share_link = models.ForeignKey(
        'ShareLink', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    document = models.ForeignKey(
        'documents.Document', on_delete=models.CASCADE,
        related_name='external_signature_submissions'
    )
    source_version = models.ForeignKey(
        'documents.DocumentVersion', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    source_version_number = models.PositiveIntegerField(default=1)

    # Snapshot so records remain readable if the ShareLink is later deleted
    share_link_name = models.CharField(max_length=255, blank=True, default='')

    viewer = models.ForeignKey(
        'Viewer', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    view_session = models.ForeignKey(
        'ViewSession', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    signer_email = models.EmailField()

    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.SUBMITTED, db_index=True
    )

    # Byte-for-byte original signed PDF metadata (computed server-side on finalize)
    storage_key = models.CharField(max_length=1024, unique=True)
    file_name = models.CharField(max_length=255)
    file_size = models.BigIntegerField()
    content_type = models.CharField(max_length=255, default='application/pdf')
    sha256_hash = models.CharField(max_length=64, blank=True, default='')

    # Review metadata
    submitted_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signatures_reviewed'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-submitted_at']
        indexes = [
            models.Index(fields=['document', '-submitted_at'], name='extsig_doc_submitted_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['share_link', 'signer_email'],
                condition=Q(share_link__isnull=False),
                name='unique_extsig_per_link_signer',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.signer_email:
            self.signer_email = self.signer_email.strip().lower()
        if self.share_link_id and not self.share_link_name:
            self.share_link_name = self.share_link.name or ''
        super().save(*args, **kwargs)
```

- **Storage Lifecycle, Deletion Safety & Quota:**
  - Storage key layout: `{org_id}/external_signatures/{document_id}/{ulid}/{sanitized_filename}.pdf`.
  - Check `MAX_UPLOAD_FILE_SIZE_MB` and `check_user_quota_on_upload(share_link.created_by, ...)` at `upload-request` and again at `upload-finalize` using the actual stored object size.
  - **Rate Limiting:** Reuse the existing `PerSlugScopedRateThrottle` (`backend/sharelinks/views.py`) on `upload-request` with `'external_sign_upload': '10/hour'` in `backend/backend/settings.py` `DEFAULT_THROTTLE_RATES`.
  - **Replacement Cleanup:** When a signer re-uploads before acceptance, update the existing submission row in place (`submitted_at = timezone.now()`, `status = 'submitted'`, `review_note = ''`) and delete the replaced physical object via `safe_delete_storage_file(old_storage_key, org_id)` inside `transaction.on_commit(...)`, keeping net storage bounded.
  - **Link Deletion Safety:** Deleting a `ShareLink` sets `share_link = NULL` and **never** deletes submissions or signed PDFs; `share_link_name` preserves link context on the Document detail page.
  - **Document Deletion:** Soft-deleting a `Document` (`deleted_at`) never deletes signed PDFs. Permanent Trash purge (`delete_document_and_files` in `backend/documents/services.py`) deletes associated signed PDF files via `safe_delete_storage_file` alongside the document's other files, consistent with `ShareLink`, `ViewSession`, and `NDAAcceptance`.
- **Database Migration Required:** Per workspace policy, do **not** run `makemigrations` or `migrate` autonomously; flag the required `sharelinks` migration for the maintainer to generate and apply manually.

---

## 3. Serializer Validation & Gate Linkage (`backend/sharelinks/serializers.py`)

### 3.1 `ShareLinkSerializer` Updates
1. Expose `enable_external_signing` in `ShareLinkSerializer.Meta.fields`.
2. Add `_validate_external_signing(self, data)` in `ShareLinkSerializer.validate()`:
   - Resolve effective `enable_external_signing`, `document`, and `dataroom` (handling partial `PATCH` updates against `self.instance`).
   - When `enable_external_signing` is `True`:
     - Reject Dataroom links (`ValidationError`: *"External signing is only supported for single-document share links."*).
     - Reject non-PDF documents (`document.type != 'pdf'`, `ValidationError`: *"External signing is only supported for PDF documents."*).
     - **Force-normalize policy fields unconditionally** (matching existing `is_download_only` and `audience_mode=allowlist` behavior):
       - `data['requires_email'] = True`
       - `data['requires_email_verification'] = True`
       - `data['allow_download'] = True`
       - `data['enable_watermark'] = False`
     - Return the effective normalized fields in the serializer response so the frontend UI stays in sync.
3. Never expose submission details before email verification completes.

### 3.2 New Serializers
- `ExternalSignUploadRequestSerializer`: validates `file_name` (non-empty, `.pdf` extension case-insensitive), `file_size` (positive integer within `MAX_UPLOAD_FILE_SIZE_MB`), and optional `source_version_id` (validated against the link's `document.versions`).
- `ExternalSignUploadFinalizeSerializer`: validates `storage_key` and `file_name` (never trusts client-supplied `file_size` or `sha256_hash`).
- `ExternalSignatureSubmissionSerializer`: exposes `id`, `share_link_id`, `share_link_name`, `document_id`, `source_version_id`, `source_version_number`, `is_outdated_version`, `signer_email`, `status`, `file_name`, `file_size`, `sha256_hash`, `submitted_at`, `reviewed_at`, `reviewed_by_name`, `review_note`.
- `ExternalSignatureCorrectionSerializer`: validates required non-empty `review_note` (max 2000 chars).

---

## 4. Strict Binary Preservation & Upload Security

To guarantee that eIDAS / MoldSign / Adobe Acrobat cryptographic signatures remain 100% valid end-to-end:

1. **Untouched Original Download:**
   - Because `enable_watermark` is forced to `False` and `allow_download` is `True`, both `ShareLinkViewDataView` (`download_url`) and `ShareLinkFileDownloadView` serve the primary `DocumentVersion`'s untouched `original_storage_key` directly via Go `fileserver_client.generate_download_url(...)`.
2. **Session-Bound Untouched Signed PDF Upload (`upload-request` → `upload-finalize`):**
   - At `upload-request`:
     - Resolve `source_version`: use validated `source_version_id` from the request (captured when the viewer loaded the document), falling back to the current primary `DocumentVersion`.
     - Generate `storage_key = f"{org_id}/external_signatures/{document_id}/{ulid}/{sanitized_name}"`.
     - Store `pending_ext_sign_upload = { storage_key, signer_email, source_version_id, source_version_number, expires_at }` inside `request.session['authorized_share_links'][str(link.id)]` (TTL 30 minutes).
     - Return `{ upload_url, storage_key }` from Go `core` file service (zero Django RAM buffering).
   - At `upload-finalize`:
     - **Exact Session Binding & Single-Use Check:** Pop `pending_ext_sign_upload` from `request.session['authorized_share_links'][str(link.id)]`. Require it to exist, not be expired, and match `request.data['storage_key']` and the session's normalized verified `viewer_email` exactly. Reject mismatch/replay with `400`/`403`.
     - **Rule 8 (`docs/tech_stack_guidelines.md`):** Validate `storage_key` with `validate_storage_key(storage_key, organization_id)` and `ensure_storage_key_not_claimed(storage_key, organization_id)` (extending `is_storage_key_referenced` to also check `ExternalSignatureSubmission.storage_key`).
     - **Server-Computed Size, Integrity & Safety Checks (Read-Only):**
       - Stream-read the stored object from `fileserver_client` in chunks to:
         1. Verify the leading `%PDF-` magic header,
         2. Compute authoritative `actual_file_size` and `sha256_hash` directly from the stored object,
         3. Re-verify `actual_file_size <= MAX_UPLOAD_FILE_SIZE_MB` and `check_user_quota_on_upload(share_link.created_by, actual_file_size)`.
       - If `MALWARE_SCAN_ENABLED` is `True` (`backend/documents/malware_scan.py`), run `scan_storage_key_or_raise(storage_key)`:
         - `MalwareDetectedError` → delete via `safe_delete_storage_file`, log warning, return `400 Bad Request`.
         - `MalwareScannerUnavailableError` → follows `MALWARE_SCAN_FAIL_MODE` (`'closed'` by default → delete file, log error, return `503 Service Unavailable`; `'open'` → allow through).
       - On any PDF header, quota, or scan failure, immediately delete the uploaded object via `safe_delete_storage_file(storage_key, organization_id)` and return `400`/`413`/`503`.
     - **Never** run `pypdf`, `ReportLab`, Ghostscript, Poppler, or watermarking on the uploaded signed PDF.
3. **Untouched Signed PDF Download & Stored PDF XSS Safety (`ExternalSignatureDownloadView`):**
   - Serve **exclusively** via Go `fileserver_client.generate_download_url(submission.storage_key, is_internal=False, filename=...)` (`Content-Type: application/pdf`, `Content-Disposition: attachment` with RFC 6266 ASCII fallback per **Rule 11**, `X-Content-Type-Options: nosniff`).
   - **Never** call `generate_preview_url` or serve uploaded signed PDFs `inline` on the app origin, since uploaded PDFs can contain embedded JavaScript.

---

## 5. API Endpoints & State Machine

### 5.1 Recipient Public Endpoints (`backend/sharelinks/urls.py`)

| Method | Path | Purpose & Guards |
| :--- | :--- | :--- |
| `GET` | `/api/v1/links/<slug>/view-data/` | Extended for single-document links with `external_signing: { enabled, current_version: { id, version_number }, current_submission }` (scoped strictly to the authenticated session's normalized verified `viewer_email`). |
| `POST` | `/api/v1/links/<slug>/external-sign/upload-request/` | Throttled via `PerSlugScopedRateThrottle` (`external_sign_upload`). Requires `_verify_share_link_session_authorization`, `link.enable_external_signing == True`, and verified `viewer_email` (`email_method == 'verified'`). Rejects `409 Conflict` if this `(share_link, signer_email)` already has `status == 'accepted'`. Stores pending upload binding in `request.session` and returns `{ upload_url, storage_key }`. |
| `POST` | `/api/v1/links/<slug>/external-sign/upload-finalize/` | Requires `_verify_share_link_session_authorization`, `link.enable_external_signing == True`, exact match with session `pending_ext_sign_upload`, Rule 8 checks, read-only `%PDF-` + server `file_size` / `sha256_hash` + quota re-check + optional ClamAV scan. Inside `transaction.atomic()`, acquires `ShareLink.objects.select_for_update().get(pk=share_link.pk)`; rejects `409` if existing submission is `accepted`; creates or updates the `(share_link, signer_email)` submission to `status='submitted'`; schedules old-file cleanup (if replacing), owner notification email, and `document_signature_submitted` automation event inside `transaction.on_commit(...)`. |

### 5.2 Mid-Flight Edge Cases & Lifecycle Rules
- **Version Promotion (`v1 → v2`):** Promoting `v2` never alters `source_version_number` on existing submissions. Because `upload-request` captures the `source_version_id` the viewer loaded when downloading `v1`, an upload signed against `v1` is recorded as `v1` and shown as `v1 (Outdated)` in the owner's `ExternalSignaturesSection` so the owner can decide whether to **Accept** or **Request Correction**.
- **Disabling `enable_external_signing` After Submissions Exist:** Allowed. Existing submissions and signed PDFs remain preserved and reviewable on `DocumentPage`; public `view-data` hides `<ExternalSigningBar />` and `upload-request`/`upload-finalize` return `403`.
- **Link Expires or Is Revoked Mid-Flow:** `_verify_share_link_session_authorization` and `_get_active_share_link` reject both `upload-request` and `upload-finalize` (`404`/`410`), while existing submissions remain reviewable by the owner.
- **Irreversibility of `accepted`:** Final and permanent in `CE 2.1.0`. The frontend **Accept** confirmation dialog explicitly warns that accepting permanently locks the submission.
- **Forwarded-View Tracking:** Forwarded viewers receive an isolated `ViewSession` and must independently verify their email (and pass `audience_mode=allowlist` if set). Because submissions and session bindings are scoped to `(share_link, normalized signer_email)`, forwarded viewers cannot view or overwrite another signer's submission.

### 5.3 Owner Management & Review Endpoints

**Unified Authorization Policy (PII Protection):** Because `signer_email` is PII, **all four** owner endpoints enforce the same rule using `can_user_manage_share_link` (`backend/sharelinks/services.py`):
- When `submission.share_link` is present: `can_user_manage_share_link(request.user, submission.share_link)` — allows **link creator**, **same-org admin (`role == 'admin'`)**, and **`is_staff`**; explicitly **excludes** non-owner Dataroom collaborators.
- When `submission.share_link` is `None` (deleted link): allows **`submission.document.created_by_id == request.user.id`**, **same-org admin**, and **`is_staff`**.

| Method | Path | Purpose & Guards |
| :--- | :--- | :--- |
| `GET` | `/api/v1/documents/<doc_id>/external-signatures/` | Returns submissions for the document strictly filtered by the unified authorization policy (no cross-user, cross-org, or Dataroom-collaborator PII leakage). |
| `GET` | `/api/v1/external-signatures/<id>/download/` | Enforces unified authorization policy. Returns `{ download_url }` from Go `core` (`Content-Disposition: attachment`, never inline). |
| `POST` | `/api/v1/external-signatures/<id>/accept/` | Enforces unified authorization policy. Inside `transaction.atomic()` with `select_for_update()` (**Rule 1**): guards `submission.status == 'submitted'` (**Rule 3**; returns `400` otherwise). Sets `status='accepted'`, `reviewed_by`, `reviewed_at`; dispatches signer confirmation email + `document_signature_accepted` event inside `transaction.on_commit(...)`. |
| `POST` | `/api/v1/external-signatures/<id>/request-correction/` | Enforces unified authorization policy. Inside `transaction.atomic()` with `select_for_update()`: guards `submission.status == 'submitted'`. Requires `review_note`. Sets `status='correction_requested'`, `reviewed_by`, `reviewed_at`, `review_note`; dispatches signer correction email inside `transaction.on_commit(...)`. |

*(Note: Omit `permission_classes` on authenticated ViewSets/APIViews where global `DEFAULT_PERMISSION_CLASSES` including `APIKeyTierPermission` should apply.)*

### 5.4 Submission State Machine

```mermaid
stateDiagram-v2
    [*] --> submitted : Recipient uploads signed PDF
    submitted --> accepted : Sender clicks Accept (Locked)
    submitted --> correction_requested : Sender requests correction
    submitted --> submitted : Recipient re-uploads (replaces file)
    correction_requested --> submitted : Recipient re-uploads corrected PDF (replaces file)
    accepted --> [*]
```

---

## 6. Notifications & Automation / Webhook Events

### 6.1 Unified `snake_case` Automation Events
Register two new events in `ALLOWED_AUTOMATION_EVENTS` ([backend/automations/serializers.py](file:///Users/xiez/coneshare/backend/automations/serializers.py)):
- `document_signature_submitted`
- `document_signature_accepted`

**Allowed Rule Scopes & Dispatch Timing:**
- Allowed `AutomationRule.scope_type`: **`global` and `share_link` only** (reject `dataroom` scope with `400 ValidationError`).
- Always dispatch `dispatch_automation_event_task.delay(...)` and Celery emails inside **`transaction.on_commit(...)`**.
- Payload includes: `organization_id`, `owner_user_id`, `share_link_id`, `share_link_name`, `share_link_slug`, `document_id`, `document_name`, `source_version_number`, `submission_id`, `status`, `signer_email`, `file_name`, `file_size`, `sha256_hash`, `submitted_at`, `reviewed_at`.
- Update `backend/automations/tasks.py`, `backend/automations/emails.py`, and [frontend/src/pages/AutomationsPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/AutomationsPage.jsx).

### 6.2 Direct Transactional Emails (`backend/sharelinks/tasks.py`)
Add localized Celery email tasks (using `translation_override`):
1. `send_external_signature_submitted_email_task(submission_id)` → notifies link owner (`resolve_notification_recipient(share_link)`) when a signed PDF is uploaded.
2. `send_external_signature_accepted_email_task(submission_id)` → notifies `signer_email` that their signed copy was accepted.
3. `send_external_signature_correction_email_task(submission_id)` → notifies `signer_email` with `review_note` and a link back to `/view/<slug>` to re-upload.

---

## 7. Frontend UI & UX

### 7.1 Share Link Configuration ([frontend/src/components/links/LinkSheet.jsx](file:///Users/xiez/coneshare/frontend/src/components/links/LinkSheet.jsx))
- Show **External Signing (eIDAS / QES)** toggle on single-document PDF links (both create and edit, enabling *Review → Signing* transition on existing links).
- When toggled on: automatically enable & lock `requires_email`, `requires_email_verification`, and `allow_download`; disable & lock `enable_watermark` with concise helper text.

### 7.2 Recipient Public Viewer ([frontend/src/pages/ShareLinkViewerPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/ShareLinkViewerPage.jsx) + `ExternalSigningBar.jsx`)
- Keep existing PDF preview and `RecordPageView` analytics unchanged.
- When `viewData.external_signing?.enabled` is `true`, render `<ExternalSigningBar />` above the viewer:
  - **Step 1:** Download untouched original PDF (shows document version, e.g., `v1`).
  - **Step 2:** Upload signed PDF (`.pdf` only, two-step direct upload with progress bar, passing loaded `source_version_id`).
  - Dynamic status display from `current_submission`:
    - `null`: Ready to download & upload.
    - `submitted`: Badge *"Submitted — awaiting sender review"* + filename/timestamp + *"Upload replacement"* button.
    - `correction_requested`: Warning callout showing `review_note` + *"Upload corrected PDF"* button.
    - `accepted`: Success badge *"Signed copy accepted"* + locked state (upload disabled).

### 7.3 Document Detail View ([frontend/src/pages/DocumentPage.jsx](file:///Users/xiez/coneshare/frontend/src/pages/DocumentPage.jsx) + `ExternalSignaturesSection.jsx`)
- Render `<ExternalSignaturesSection />` on `DocumentPage` when the document has any external signing link or at least one submission:
  - Table columns: Signer Email, Source Version (`v1`, with `Outdated` tag when older than current primary version), Link Name (uses snapshot `share_link_name` if deleted), File Name & Size, Status Badge, Submitted At.
  - Row actions:
    - **Download** (untouched signed PDF as attachment)
    - **Accept** (confirmation dialog with explicit irreversible-lock warning)
    - **Request Correction** (dialog with required reason textarea)

### 7.4 Error Translation & Internationalization (Rule 7 & Rule 10)
- Add new error mappings to `frontend/src/utils/errorTranslator.js`.
- Add all new UI strings to all 6 locale catalogs (`frontend/src/locales/{en,zh-hans,de,fr,ru,nl}/translation.json`).
- Call `t('key')` directly in JSX without inline `defaultValue` fallbacks (**Rule 10**).

---

## 8. Testing & Verification Strategy (TDD)

### 8.1 Backend (`backend/tests/sharelinks/test_external_signing.py`)
- **Configuration & Linkage:** Dataroom / non-PDF rejected (`400`); PDF forces `requires_email=True`, `requires_email_verification=True`, `allow_download=True`, `enable_watermark=False` (including `PATCH` on existing review links).
- **Binary Byte-for-Byte Preservation:** Upload PDF with arbitrary signature bytes → finalize → owner download → verify bytes and `sha256_hash` match byte-for-byte; download serves `attachment` (never `inline`).
- **Security & Negative-Path Isolation (Rule 8 & Rule 14):**
  - Unauthenticated / unverified-email session attempting upload → `401`/`403`.
  - Cross-signer key hijacking or replaying consumed session upload key → `400`/`403`.
  - `storage_key` with `..`, wrong org prefix, or already-claimed key → `400`.
  - Client lying about `file_size` (uploading oversized file) → rejected at finalize using actual stored size and file deleted.
  - Non-PDF bytes → rejected and storage file deleted.
  - Malware scanning (`MALWARE_SCAN_ENABLED=True`): `MalwareDetectedError` deletes file (`400`); `MalwareScannerUnavailableError` with `MALWARE_SCAN_FAIL_MODE='closed'` deletes file (`503`).
  - Cross-user, cross-organization, and non-owner Dataroom collaborator access to all 4 owner endpoints → `403`/`404`; unauthenticated → `401`; same-org admin & link creator succeed.
  - Automation scope validation: `global` and `share_link` allowed; `dataroom` returns `400`.
- **State Machine, Concurrency, Versioning & Deletion Safety (Rule 1 & Rule 3):**
  - Concurrent first-time `upload-finalize` for the same `(share_link, signer_email)` (including mixed-case emails) never creates duplicate rows.
  - Source version accuracy: viewer loads `v1` → owner promotes `v2` → upload passes `v1` → submission records `source_version_number=1` (`is_outdated_version=True`).
  - Link deletion sets `share_link=None`, preserves `share_link_name` snapshot, and keeps signed PDF downloadable.
  - Disabling `enable_external_signing` preserves existing submissions while blocking new uploads (`403`); expired/revoked link blocks uploads.
  - Accept transitions `submitted → accepted` and emits `document_signature_accepted`; repeat accept or correction on `accepted` → `400`; correction without `review_note` → `400`.
  - Re-upload after `correction_requested` (or before review) updates the row to `submitted` and deletes the replaced physical file on commit; re-upload after `accepted` → `409`.

### 8.2 Frontend (Vitest)
- `frontend/src/tests/components/links/LinkSheet.externalSigning.test.jsx`
- `frontend/src/tests/components/viewer/ExternalSigningBar.test.jsx`
- `frontend/src/tests/components/documents/ExternalSignaturesSection.test.jsx`
- Register all new test files in `frontend/vitest.whitelist.json`.

---

## 9. Forward Compatibility with #553 (Paperless-ngx Archiving)

- `ExternalSignatureSubmission` stores an immutable `storage_key`, `sha256_hash`, `file_name`, and explicit `status='accepted'` state.
- In [#553](https://github.com/coneshare/coneshare/issues/553), Paperless-ngx archiving can stream directly from `submission.storage_key` to `/api/documents/post_document/` via a manual **"Send to Paperless-ngx"** button or an opt-in rule on `document_signature_accepted`.

---

## 10. Implementation Checklist

- [ ] **Phase 1 — Models & Serializers:** Add `enable_external_signing` to `ShareLink`, create `ExternalSignatureSubmission`, add serializers & `external_sign_upload` throttle rate (remind maintainer to run `makemigrations` / `migrate`).
- [ ] **Phase 2 — Recipient Upload & Download Flow:** Implement `upload-request`, `upload-finalize` (session binding, Rule 8, `%PDF-` + `sha256`, `MALWARE_SCAN_ENABLED`), and `view-data` updates.
- [ ] **Phase 3 — Owner Review Endpoints, Cleanup & Events:** Implement list/download/accept/request-correction views (`can_user_manage_share_link`, `select_for_update()`), permanent-delete cleanup hook, Celery email tasks, and `document_signature_submitted` / `document_signature_accepted` automation events (`transaction.on_commit`).
- [ ] **Phase 4 — Backend Tests:** Write and run `pytest tests/sharelinks/test_external_signing.py` + `mypy`.
- [ ] **Phase 5 — Frontend UI & i18n:** Update `LinkSheet.jsx`, add `ExternalSigningBar.jsx` & `ExternalSignaturesSection.jsx`, wire `ShareLinkViewerPage.jsx`, `DocumentPage.jsx`, `AutomationsPage.jsx`, `api.js`, `errorTranslator.js`, and all 6 locale JSON files.
- [ ] **Phase 6 — Frontend Tests & Lint:** Add Vitest specs, register in `frontend/vitest.whitelist.json`, run targeted Vitest + ESLint.
