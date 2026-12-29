# ✉️ Feature Plan: Direct Email Distribution for Share Links & File Requests (with Optional Admin Archive BCC)

- **Status:** Planned (Backlog — Post `CE 2.1.0`)
- **Related Issues:** [coneshare/coneshare#557](https://github.com/coneshare/coneshare/issues/557) (also references [#108](https://github.com/coneshare/coneshare/issues/108) File Requests and [#552](https://github.com/coneshare/coneshare/issues/552) External Signing)
- **Target Components:**
  - `backend/core/` (`settings_registry.py`, `services.py`, `serializers.py`, `views.py`, `admin_views.py`)
  - `backend/sharelinks/` (`views.py`, `serializers.py`, `tasks.py`, `services.py`, `templates/sharelinks/`)
  - `backend/filerequests/` (`views.py`, `serializers.py`, `tasks.py`, `templates/filerequests/` *(new directory)*)
  - `backend/backend/settings.py` (DRF throttle scope, default dynamic settings)
  - `backend/tests/sharelinks/`, `backend/tests/filerequests/`, `backend/tests/core/`
  - `frontend/src/components/dialogs/SendLinkEmailDialog.jsx` *(new)*
  - `frontend/src/components/documents/LinkActionsDropdown.jsx`
  - `frontend/src/pages/LinksPage.jsx`
  - `frontend/src/pages/FileRequestsPage.jsx`, `frontend/src/pages/FileRequestDetailPage.jsx`
  - `frontend/src/pages/AdminSettingsPage.jsx`
  - `frontend/src/services/api.js`, `frontend/src/utils/errorTranslator.js`, `frontend/src/locales/`

---

## 1. Executive Summary & Scope

Self-hosted Coneshare deployments already configure SMTP for verification and notification emails, yet sharing a document, dataroom, external signing link, or file request still requires manually copying the URL, switching to an external mail client, composing an invitation, and sending it.

This plan delivers **Phase 1** of [#557](https://github.com/coneshare/coneshare/issues/557): a lightweight, **zero-migration** **Send via Email** workflow backed by existing SMTP + Celery infrastructure, paired with an optional **admin-configured Archive BCC address** so self-hosters can preserve outgoing correspondence in a Sent/archive mailbox via server-side mail rules (e.g., Sieve) without Coneshare needing an IMAP client.

### Scope (Phase 1)
- **Included:**
  - **Direct Email Distribution ("Send via Email")** alongside **Copy Link** for all four sharing contexts:
    1. Document Share Links
    2. Dataroom Share Links
    3. External Signing Links (`ShareLink.enable_external_signing=True`)
    4. File Requests
  - **Celery asynchronous delivery** with **zero database migrations** (no email history table in Phase 1), atomic single-enqueue dispatch (`503` on broker outage), transient-only SMTP retry policy, and send-time link re-validation.
  - **Individual per-recipient emails** (recipients never see each other's addresses), `From` aligned with `DEFAULT_FROM_EMAIL` for SPF/DKIM safety, and `Reply-To` set to the sending user's email.
  - **Optional "Send a copy to me"**: sends a single summary copy to the sender (listing all recipients, custom message, and shared link) to prevent inbox spam when sending to multiple recipients.
  - **Optional Admin-Configured Archive BCC (`EMAIL_ARCHIVE_BCC_ADDRESS`)** in Admin Settings: disabled by default, validated via a dedicated email validator hook in `settings_registry.py`, audit-logged on change, attached **only** to outgoing recipient invitation emails (never to auth/verification/password-reset emails, sender summary copies, or future reminder emails), with `X-Coneshare-Mail-Type` and `X-Coneshare-Sender` headers for Sieve filtering.
  - **Admin Feature Toggle & Anti-Abuse Controls**:
    - Admin setting `ENABLE_DIRECT_EMAIL_SHARING` (default `True`; managed directly in Admin Settings without `.env` override).
    - Configurable per-send recipient cap (`MAX_EMAIL_INVITATION_RECIPIENTS`, default `20`), per-user request throttle (`30/hour`), **per-user daily recipient quota** (Redis/cache counter, e.g., `100` recipients/day), and structured audit log emission on every send.
  - **Security & Policy Alignment**:
    - Strict edit/manage authorization: `can_user_edit_share_link(request.user, link)` (`403` for non-creator dataroom collaborators / viewers).
    - Never include link passwords in invitation emails; use neutral access copy that never implies pre-authorization for email-verification or NDA links.
    - Enforce active/non-expired/non-deleted state at both enqueue time and send time.
    - For `audience_mode='allowlist'` links, offer quick-pick prefill of concrete allowlist emails and strictly reject non-allowlisted recipients on both frontend and backend without mutating link permissions.
    - Graceful unconfigured-SMTP / feature-disabled handling: button remains visible but disabled with tooltip; backend returns `503` (unconfigured SMTP) or `403` (feature disabled).
  - **Compose Dialog UX**:
    - Lightweight **Compose / Approximate Preview** tab switcher with instant client-side branded email card preview.
    - **Email Language selector** (defaults to current user's language; validated against `settings.LANGUAGES`).
- **Deferred (Out of Scope for Phase 1):**
  - Persistent email send-history tables / delivery status tracking UI.
  - IMAP client integration for directly appending messages to remote Sent folders.
  - Reusable custom email template CRUD / placeholder editors.
  - Scheduled or automated follow-up reminders for unopened links or unfulfilled File Requests.

---

## 2. Backend Design

### 2.1 SMTP Configuration Detection & Authenticated Capability Exposure
- Add helper `is_email_delivery_configured() -> bool` in `backend/core/services.py`:
  - Returns `False` if `not (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip()`.
  - Returns `False` when `settings.EMAIL_BACKEND == 'django.core.mail.backends.smtp.EmailBackend'` and `not (getattr(settings, 'EMAIL_HOST', '') or '').strip()`.
  - Returns `True` for configured SMTP hosts (with non-empty `DEFAULT_FROM_EMAIL`) and non-SMTP backends (`console`, `locmem`, `filebased`) so local development and automated test suites work seamlessly.
- Expose `email_configured: bool`, `direct_email_sharing_enabled: bool`, and `max_email_invitation_recipients: int` on the authenticated user profile endpoint (`GET /api/v1/users/{id}/` via `UserViewSet` / `UserSerializer`), rather than on unauthenticated public config endpoints, to avoid leaking server mail configuration to anonymous visitors.
- Because `frontend/src/contexts/UserProvider.jsx` caches the fetched user profile in React state, trigger a user profile refresh in `AdminSettingsPage.jsx` after saving email-related settings so UI capability flags stay in sync without requiring a full page reload.

### 2.2 Admin Dynamic Settings & Validator Hook
Extend `backend/core/settings_registry.py` (which currently supports `string`, `int`, `bool`, and `json` coercion only) with an optional `'validator'` hook checked inside `coerce_to_typed_value()` (starting with `'email'`):
- **`ENABLE_DIRECT_EMAIL_SHARING`** (`type: 'bool'`, default `True` in `settings.py`, managed via Admin Settings).
- **`MAX_EMAIL_INVITATION_RECIPIENTS`** (`type: 'int'`, `min: 1`, default `20`).
- **`EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA`** (`type: 'int'`, `min: 0`, default `100`; `0` means unlimited).
- **`EMAIL_ARCHIVE_BCC_ADDRESS`** (`type: 'string'`, `validator: 'email'`, default `''` disabled):
  - Empty string (after `.strip()`) is valid and disables archiving.
  - Non-empty value must pass Django `validate_email`, contain no `\r`/`\n`/`,`/`;` characters, and be normalized (`.strip().lower()`).
- **Admin Audit Logging (`backend/core/admin_views.py`):**
  - In `AdminSettingsViewSet.update()`, log a structured audit entry (`logger.info`) whenever sensitive email/security settings (specifically `EMAIL_ARCHIVE_BCC_ADDRESS`, `ENABLE_DIRECT_EMAIL_SHARING`, etc.) are modified, recording `admin_user_id`, `admin_email`, `setting_key`, and old/new value.
- Restrict read/write to organization admins via existing `AdminSettingsViewSet` permissions.

### 2.3 API Endpoints

#### A. Share Link Invitation Endpoint
- `POST /api/v1/share-links/{id}/send-email/` (custom `@action(detail=True, methods=['post'], url_path='send-email')` on `ShareLinkViewSet`)
- **Permissions (Explicit Edit Check Required):**
  - `ShareLinkViewSet.get_queryset()` returns all links the user can *view* (including links created by other users in shared datarooms via `dataroom_id` or `get_accessible_share_links_q`).
  - Therefore, after `link = self.get_object()`, the action **must explicitly call `can_user_edit_share_link(request.user, link)`** (`backend/sharelinks/services.py`), matching `perform_update` and `perform_destroy`. Raise `PermissionDenied` (`403`) on failure.

#### B. File Request Invitation Endpoint
- `POST /api/v1/file-requests/{id}/send-email/` (custom `@action(detail=True, methods=['post'], url_path='send-email')` on `FileRequestViewSet`)
- **Permissions:** Reuses `FileRequestViewSet.get_queryset()` (`created_by=request.user`).

#### C. Request & Response Contract (Shared Serializer Schema)
```json
// Request
{
  "recipients": ["alice@example.com", "bob@example.com"],
  "subject": "Optional custom subject (max 200 chars)",
  "message": "Optional plain-text personal message (max 2000 chars)",
  "language": "en",
  "send_copy_to_sender": false
}
```

```json
// Response: 202 Accepted
{
  "queued_recipients": 2,
  "send_copy_to_sender": false
}
```

### 2.4 Validation, Quotas & Security Rules
1. **Feature Toggle & SMTP Check:**
   - If `not get_dynamic_setting('ENABLE_DIRECT_EMAIL_SHARING')`, return `403 Forbidden` (`direct_email_sharing_disabled`).
   - If `not is_email_delivery_configured()`, return `503 Service Unavailable` (`email_not_configured`).
2. **Throttling & Recipient Quota:**
   - Register `'send_invitation_email': '30/hour'` in `REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']` (`backend/backend/settings.py`, where `ScopedRateThrottle` is already enabled in `DEFAULT_THROTTLE_CLASSES`) and set `throttle_scope = 'send_invitation_email'` on both `send-email` actions.
   - Enforce **per-user daily recipient quota** (`EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA`, default `100` recipients/day) via Redis/Django cache key `email_inv_quota:{user.id}:{YYYY-MM-DD}` (with 24h+ TTL), returning `429 Too Many Requests` when `used + len(recipients) > daily_quota`. Increment atomically only after validation passes (and roll back / do not charge on broker enqueue failure).
3. **Target State Checks (at Enqueue Time):**
   - Reject (`400`) if `is_active` is `False`.
   - Reject (`400`) if `expires_at` is set and `expires_at <= timezone.now()`.
   - For `ShareLink`: reject (`400`) if target `document` is soft-deleted (`deleted_at is not None`).
   - For `ShareLink` with `enable_external_signing=True`: reject (`400`) if the linked document is no longer eligible (deleted or non-PDF current/effective target).
4. **Recipients Validation:**
   - Required list of email addresses; strip whitespace, lowercase, deduplicate while preserving order.
   - Must contain `1` to `get_dynamic_setting('MAX_EMAIL_INVITATION_RECIPIENTS')` (default `20`) unique valid emails (`validate_email`), rejecting CR/LF characters.
5. **Allowlist Enforcement (`ShareLink` only):**
   - When `share_link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST`, validate every recipient against `share_link.audience_emails` using `backend/sharelinks/audience.py` (supporting both exact emails and `@domain.com` rules).
   - If any recipients do not match, return `400 Bad Request` listing the disallowed addresses (`{"recipients": [...], "disallowed_recipients": [...]}`). Never auto-append emails to `audience_emails`.
6. **Subject, Message & Language Validation:**
   - `subject`: optional string, max `200` chars; reject any containing `\r` or `\n` (header injection defense). If omitted/blank, fallback to localized default subject for the selected `language`. Note: the default subject includes the document/dataroom/request name and sender name; the sender always sees and can edit/approve the subject in the dialog before sending.
   - `message`: optional string, max `2000` chars; rendered as escaped plain text (`linebreaksbr` in HTML template, raw text in `.txt` template — no raw HTML allowed).
   - `language`: optional string; validated directly against `[code for code, _ in settings.LANGUAGES]` (`en`, `zh-hans`, `ru`, `de`, `fr`, `nl`), defaulting to `request.user.language or 'en'`. Note: Django natively maps `'zh-hans'` in `settings.LANGUAGES` to the on-disk `backend/locale/zh_Hans/` directory; no custom code mapping is needed.
7. **Structured Send Audit Log:**
   - After successful enqueue, emit a structured log entry via `logger.info` capturing `user_id`, `organization_id`, `target_type`, `target_id`, `recipient_count`, `send_copy_to_sender`, `archive_bcc_enabled`, and `language` (without logging personal message bodies).

### 2.5 Email Delivery Semantics, Atomic Enqueue & Celery Tasks

#### A. Atomic Enqueue (Broker Outage Handling)
- To avoid partial enqueue or unhandled `500`s when Redis/broker is unavailable, the HTTP view performs **a single `.delay()` call** to a lightweight coordinator task (`dispatch_share_link_invitation_emails_task` / `dispatch_file_request_invitation_emails_task`) passing **only primitive IDs and validated payload** (`target_id`, `sender_id`, `recipients`, `subject`, `message`, `language`, `send_copy_to_sender`).
- Wrap `.delay()` in `try ... except Exception`: if broker submission fails, roll back the daily recipient quota increment, log the error, and return `503 Service Unavailable` (`email_queue_unavailable`).
- Inside the coordinator task, fan out **1 child delivery task per recipient** + (if `send_copy_to_sender=True`) **1 separate child task for the sender's summary copy**, guaranteeing per-recipient retry isolation so a single failing recipient never duplicates emails to other recipients.

#### B. Transient-Only Retry Policy
- **Do NOT** blindly retry `smtplib.SMTPException` (which includes permanent failures like `SMTPRecipientsRefused` / 550 User Unknown, `SMTPSenderRefused`, `SMTPAuthenticationError`, and 5xx `SMTPDataError` that would repeatedly send bounce-bound mail and harm domain reputation).
- Implement helper `_is_transient_smtp_error(exc: Exception) -> bool`:
  - Returns `True` for `(smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError)`.
  - For `smtplib.SMTPResponseException` (including `SMTPDataError`, `SMTPSenderRefused`), returns `True` **only** when `400 <= getattr(exc, 'smtp_code', 0) < 500`.
  - For `smtplib.SMTPRecipientsRefused`, returns `True` **only** if all refused recipient codes are `4xx` (`400 <= code < 500`).
  - Returns `False` for `SMTPAuthenticationError` and all `5xx` permanent errors (log warning/error and drop without retry).
- Use manual `self.retry(exc=exc, countdown=...)` with exponential backoff (`max_retries=3`, max backoff `300s`) only when `_is_transient_smtp_error(exc)` is `True`.

#### C. Send-Time State Re-Validation
- Because a link or file request can be deactivated, deleted, expired, or have its allowlist changed while a task waits in the queue or retries:
  - Each delivery task accepts **IDs (`share_link_id` / `file_request_id`, `sender_id`)** — never serialized ORM objects.
  - Before sending, re-fetch the target from the DB and verify:
    - Target still exists, `is_active=True`, not expired (`expires_at is None or expires_at > now`).
    - For `ShareLink`: `document` (if document link) has `deleted_at is None`; if `audience_mode == 'allowlist'`, re-check that `recipient_email` still matches `audience_emails`.
    - Sender user still exists and is active (`is_active=True`).
  - If any check fails, log and abort cleanly without sending or retrying.

#### D. Link URL Construction, `EmailMultiAlternatives`, Headers & Templates
- **Mail Class:** Use `django.core.mail.EmailMultiAlternatives` (with `msg.attach_alternative(html_content, 'text/html')`) rather than `send_mail`, because `send_mail` does not support `bcc`, `reply_to`, or custom `headers`.
- **Link URLs:** Construct absolute URLs using `settings.SITE_DOMAIN` (matching existing `backend/sharelinks/tasks.py` and verified frontend routes in `frontend/src/App.jsx`):
  - Share Link: `urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"view/{share_link.slug}")`
  - File Request: `urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"upload/{file_request.slug}")`
- **Headers & Addressing:**
  - `From`: `formataddr((display_name, from_addr))` where `from_addr` is parsed from `settings.DEFAULT_FROM_EMAIL` and `display_name` is sanitized (CR/LF stripped before `formataddr` quotes/escapes commas, quotes, and non-ASCII characters per RFC 5322) e.g. `"{sender_name} via {brand_name}"` (fallback `brand_name` or `"Coneshare"`).
  - `Reply-To`: `[sender.email]`.
  - `To`: `[recipient_email]` (strictly 1 recipient per message).
  - `BCC` (outgoing recipient invitations only):
    - Read `EMAIL_ARCHIVE_BCC_ADDRESS` dynamically via `get_dynamic_setting('EMAIL_ARCHIVE_BCC_ADDRESS')`.
    - Attach `bcc=[archive_bcc]` if non-empty and `archive_bcc.lower() != recipient_email.lower()`. (Note: intentionally *do* keep BCC when `archive_bcc == sender.email` on outgoing recipient emails so solo self-hosters archiving into their own mailbox still receive the archived copy.)
    - **Never** attach to sender summary copies, auth/verification/password-reset emails, or any future Phase 2/3 reminder emails.
  - Custom Headers (outgoing recipient invitations only):
    - `X-Coneshare-Mail-Type`: one of `document_share`, `dataroom_share`, `external_signing`, `file_request`.
    - `X-Coneshare-Sender`: `sender.email` (aids Sieve server-side routing; note this header is visible to recipients, conveying the same sender address already exposed in `Reply-To`).
- **Sender Summary Copy (`send_copy_to_sender=True`):**
  - Sent as a **single email** directly to `sender.email` (`To: [sender.email]`, **no archive BCC**).
  - If `recipients` contains **only** `sender.email` (case-insensitive), skip sending the redundant `[Copy]` summary email so the sender does not receive two duplicate emails.
  - Localized subject prefix e.g. `[Copy] <subject>`; body lists all invited recipient addresses, personal message, target link, and expiration/access details.
- **Templates (`.html` + `.txt`):**
  - Create `backend/sharelinks/templates/sharelinks/share_link_invitation_email.{html,txt}` and `share_link_invitation_copy_email.{html,txt}`.
  - Create **new directory** `backend/filerequests/templates/filerequests/` with `file_request_invitation_email.{html,txt}` and `file_request_invitation_copy_email.{html,txt}`.
  - Rendered under `translation_override(language)`.
  - Includes:
    - Organization branding (`brand_logo` absolute URL via `SITE_DOMAIN` if configured, `brand_name`, `brand_website_url`).
    - Context headline (Document shared / Dataroom shared / Signature requested / File request).
    - Optional personal message block (safely escaped plain text).
    - Primary CTA button + raw clickable fallback URL.
    - Neutral access instructions block (when applicable):
      - Expiration date/time.
      - Password-protected notice (*without* the password: `"This link is password-protected. Please obtain the password separately from the sender."`).
      - Email verification / NDA notice using **neutral language that does not imply pre-authorization** (e.g., `"Access may require verifying your email address and accepting an NDA before viewing."`).
      - External signing instructions (`"Download the original PDF, sign it externally with your certificate or signing tool, and upload the signed copy back on the same link."`).
      - File Request upload guidelines (allowed file types / max size when configured).

---

## 3. Frontend Design

### 3.1 Shared Dialog Component: `SendLinkEmailDialog.jsx`
Reusable modal supporting both `ShareLink` (document / dataroom / external signing) and `FileRequest` targets.

- **Tab Switcher:** `Compose` | `Preview`
- **Compose Tab:**
  1. **Recipients Input:**
     - Supports entering multiple emails via Enter, comma, semicolon, or pasting newline/comma-separated lists as removable chips/tags (with live inline error highlighting for invalid addresses and `count / maxRecipients` indicator).
     - **Allowlist Helper (ShareLink with `audience_mode === 'allowlist'`):**
       - Displays an informational banner noting that only allowlisted emails/domains can access this link.
       - Lists concrete email addresses from `audience_emails` as one-click "Add all" / chip quick-pick buttons.
       - Validates entered recipients client-side against `audience_emails` (exact match + `@domain` suffix match) and blocks submission with a clear message instructing the user to update link allowlist settings first.
  2. **Email Language Selector:**
     - Fetches supported languages via existing `/api/v1/languages/` endpoint (cached).
     - Defaults to current authenticated user's language (`user.language`).
     - Switching language automatically updates the pre-filled default subject *unless* the user has manually edited the subject field.
  3. **Subject Input:**
     - Context-aware localized default subject (e.g., `"{sender} shared '{name}' with you"`, `"Signature requested: '{name}'"`, `"{sender} requested files: '{name}'"`), always visible and editable up to 200 characters so the sender explicitly reviews/approves any potentially sensitive document or dataroom name.
  4. **Personal Message Textarea:**
     - Optional plain text, up to 2,000 characters with counter.
  5. **Access Summary Notice (Read-only):**
     - Compact muted box summarizing what will automatically be included in the email (link expiration, password-excluded note if password-protected, neutral NDA/email-verification/external-signing hint).
  6. **Checkbox:** `Send a copy to me ({user.email})`.
- **Preview Tab (Approximate Preview):**
  - Client-side live email card preview clearly labeled as an **approximate preview** (since the final email is rendered server-side from Django templates and backend `.po` locales), displaying organization logo/brand name, `Reply-To`, `Subject`, personal message with preserved line breaks, CTA button + URL, and expiration/access notes in the selected language.

### 3.2 UI Entry Points & Disabled States
Add **"Send via Email"** (`Mail` icon) alongside **"Copy Link"** in:
1. `frontend/src/components/documents/LinkActionsDropdown.jsx` (covers Document Page and Dataroom Page link tables — note: only enable for links where the user has edit/manage permission if applicable, with backend `403` as final source of truth)
2. `frontend/src/pages/LinksPage.jsx` (personal managed links table)
3. `frontend/src/pages/FileRequestsPage.jsx` (File Requests list actions dropdown)
4. `frontend/src/pages/FileRequestDetailPage.jsx` (header action button next to Copy Link)

**Disabled State & Tooltips:**
- If `!user.direct_email_sharing_enabled`: hide or disable with tooltip `"Direct email sharing has been disabled by an administrator."`
- If `!user.email_configured`: visible but disabled, tooltip explains `"SMTP is not configured. Ask an administrator to configure email settings."`
- If `!link.is_active`: disabled, tooltip explains `"Inactive links cannot be sent via email."`
- If link/request is expired (`expires_at <= now`): disabled, tooltip explains `"Expired links cannot be sent via email."`

### 3.3 Admin Settings UI (`AdminSettingsPage.jsx`)
- Add `ENABLE_DIRECT_EMAIL_SHARING`, `MAX_EMAIL_INVITATION_RECIPIENTS`, `EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA`, and `EMAIL_ARCHIVE_BCC_ADDRESS` to `SETTING_GROUP_BY_KEY` (under a dedicated `email` group or `security` group).
- Refresh `UserProvider` after saving email-related settings so `direct_email_sharing_enabled` and `max_email_invitation_recipients` update immediately across the UI.
- For `EMAIL_ARCHIVE_BCC_ADDRESS`, show placeholder (`archive@example.com`), email validation feedback, and a clear security disclaimer reminding admins that invitation emails contain access links (and passwordless links grant direct access), so the archive mailbox must have restricted access.

---

## 4. Localization (i18n)
- Add new UI strings across all 6 frontend locales (`en`, `zh-hans`, `de`, `fr`, `ru`, `nl`).
- Add gettext strings for backend invitation email templates (`.html`/`.txt`) and default subjects across `backend/locale/{de,en,fr,nl,ru,zh_Hans}/LC_MESSAGES/django.po` and compile `.mo` files.

---

## 5. Verification & Test Plan

### 5.1 Backend Tests (`pytest`)
1. **ShareLink Email Sending (`backend/tests/sharelinks/test_send_link_email.py`):**
   - Document link, Dataroom link, and External Signing link send individual emails per recipient (verify `len(mail.outbox) == N`, single `to`, `Reply-To == sender.email`, `From` uses `DEFAULT_FROM_EMAIL`, `SITE_DOMAIN` URL format `/view/{slug}`, `X-Coneshare-Mail-Type`, `X-Coneshare-Sender`).
   - **Authorization:** Dataroom collaborator who did *not* create the link receives **`403 Forbidden`** (enforcing `can_user_edit_share_link`); link creator, dataroom owner, and org admin succeed; cross-org user receives `404`/`403`.
   - Password-protected link includes neutral password notice and **never** leaks plaintext password; email-verification/NDA copy does not imply pre-authorization.
   - `send_copy_to_sender=True` with 3 recipients sends 3 individual recipient emails + **1** summary copy to sender; when `recipients == [sender.email]` and `send_copy_to_sender=True`, only **1** email is sent (no duplicate sender copy).
   - Display-name sanitization: sender/brand names containing quotes, commas, Unicode, or CR/LF produce valid RFC 5322 `From` headers without header injection.
   - Allowlist link accepts matching concrete emails and `@domain.com` recipients; rejects non-matching recipients with `400` and does **not** mutate `share_link.audience_emails`.
   - Inactive link, expired link, or soft-deleted document returns `400` at enqueue time **and** aborts cleanly at send time if state changes while queued/retrying.
   - Retry classification: transient errors (`SMTPServerDisconnected`, `SMTPConnectError`, `OSError`, 4xx `SMTPDataError`) schedule retry; permanent errors (`SMTPRecipientsRefused` with 550, `SMTPAuthenticationError`, 5xx `SMTPDataError`) drop without retry.
   - Broker outage: mocked `.delay()` raising `OperationalError` returns `503` and does not consume daily recipient quota.
   - Guardrails: per-send recipient cap (`MAX_EMAIL_INVITATION_RECIPIENTS`), daily per-user recipient quota (`EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA` -> `429`), request throttle (`429`, with cache cleared and `DEFAULT_THROTTLE_RATES['send_invitation_email']` overridden to a small deterministic limit in test), duplicate deduplication, invalid email, CR/LF header injection in subject, and HTML escaping of `<script>` in `message`.
   - Selected `language` (including `'zh-hans'`) renders translated subject & template body via `locale/zh_Hans/`.
   - Feature disabled (`ENABLE_DIRECT_EMAIL_SHARING=False`) returns `403`; SMTP unconfigured (`EMAIL_BACKEND=smtp` with empty `EMAIL_HOST`, or empty `DEFAULT_FROM_EMAIL`) returns `503`.
2. **FileRequest Email Sending (`backend/tests/filerequests/test_send_file_request_email.py`):**
   - Owner can send invitation with `SITE_DOMAIN` `/upload/{slug}` URL, custom subject/message, expiry/file restrictions summary, and `X-Coneshare-Mail-Type: file_request`.
   - Inactive/expired FileRequest rejected (`400`) at enqueue time and aborted at send time if changed while queued; non-owner rejected (`404`).
3. **Admin Settings & Archive BCC (`backend/tests/core/test_email_archive_bcc.py`):**
   - Admin can set/clear `EMAIL_ARCHIVE_BCC_ADDRESS`; invalid email, CR/LF, or comma-separated list rejected (`400`) via new `settings_registry` email validator hook; non-admin rejected (`403`); update emits structured audit log.
   - When configured, BCC is attached to outgoing ShareLink & FileRequest recipient emails; skipped if recipient equals archive address; **never** attached to sender summary copy; **never** attached to signup verification, viewer email verification, or password-reset emails.

### 5.2 Frontend Tests (`vitest`)
1. **`SendLinkEmailDialog.test.jsx`:**
   - Multi-email parsing (comma/newline/Enter), deduplication, and configurable recipient cap validation.
   - Allowlist quick-pick buttons and client-side rejection of non-allowlisted recipients.
   - Language switching updates default subject when unedited, and preserves custom subject once edited.
   - Compose ↔ Approximate Preview tab renders message, branding, CTA link, and neutral access hints without leaking passwords.
   - Calls `sendShareLinkEmail` / `sendFileRequestEmail` with expected payload and shows success toast.
2. **Entry Point Tests (`LinkActionsDropdown`, `LinksPage`, `FileRequestsPage`, `FileRequestDetailPage`):**
   - Disabled states + tooltips when `!email_configured`, `!direct_email_sharing_enabled`, inactive, or expired.
   - Opens `SendLinkEmailDialog` for active links when enabled & configured.

---

## 6. Phasing & Future Extensions (Post-Phase 1)
- **Phase 2 (Optional):** Lightweight `InvitationEmailLog` table for per-link send history, delivery status badges, and one-click resend/reminder on File Requests (reminders excluded from Archive BCC by default).
- **Phase 3 (Optional):** Reusable organization-level email templates with variable placeholders.
