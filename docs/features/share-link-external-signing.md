# Coneshare Share Link External Signing

## Strategy refs
- [Coneshare Share Link View Logic](./share-link-view-logic.md)
- [Coneshare Document Page](./document-page.md)
- [Coneshare Document Versioning](./document-version.md)
- [Coneshare Automations](./automations.md)

## Out of scope
- In-browser drawn or typed e-signatures.
- Automated cryptographic signature verification (X.509 / PAdES / LTV certificate validation).
- Multi-party sequential or parallel countersigning chains on a single copy.
- Dataroom-wide bulk external signing.
- Generating downloadable legal audit certificates or pushing signed files to external DMS systems (e.g., Paperless-ngx archiving is tracked separately).

## Design decisions
- Decision: Keep the external signing workflow completely provider-agnostic and preserve PDF bytes untouched.
  Rationale: Regional eID and Qualified Electronic Signature (QES) tools (such as EU eIDAS providers, Moldova MSign/MoldSign, and local CA / USB-token desktop apps) embed cryptographic seals into the PDF file itself. Any server-side modification (watermarking, re-compression, or PDF rewriting) would invalidate those signatures.
  Tradeoff: Watermarking cannot be enabled at the same time as external signing. Teams that need leak protection during negotiation should follow a two-stage flow: review with a watermarked link first, then switch to (or create) an external signing link for final execution.
- Decision: Place the **External signing** toggle under **Advanced Settings** in the Share Link sheet.
  Rationale: External signing is a specialized contract-execution workflow. Keeping it inside Advanced Settings keeps the default link creation form uncluttered for everyday sharing while auto-expanding whenever an external signing link is edited.
- Decision: Keep one active submission slot per verified signer email per share link, with three clear states (`Submitted`, `Correction Requested`, `Accepted`).
  Rationale: Re-uploads replace the previous unaccepted copy automatically instead of creating clutter, and keeping signed copies separate from the main Documents library prevents them from mixing with editable working files.
  Tradeoff: Once a submission is **Accepted**, it is permanently locked and cannot be reverted or overwritten on that link; signing a newer document version requires a fresh signing link or a new submission on another link.
- Decision: Retain received signed copies even if the original share link is deleted.
  Rationale: Signed agreements are business evidence and must not vanish when a sender cleans up or revokes a share link.
  Tradeoff: Detached submissions (whose link was deleted) can still be downloaded, accepted, or deleted if unaccepted, but senders cannot request a correction because the signer no longer has an active link to re-upload.

---

## Overview

**External Signing** enables senders to share a PDF agreement via a Coneshare share link, let verified recipients review it online with standard page-by-page analytics, download the untouched original PDF, sign it externally with any local or national eID/QES tool, and upload the signed PDF back on the same link for review and acceptance.

---

## User Stories

### 1. Sender Enables External Signing on a PDF Share Link
> **As a** document owner or organization admin,  
> **I want** to enable external signing on a single-document PDF share link (either when creating a new link or when upgrading an existing review link),  
> **so that** counterparties can return a legally signed PDF without switching tools or email threads.

**Behavior:**
- Available only on single-document **PDF** share links (not datarooms or non-PDF files).
- Located inside **Advanced Settings** in the Share Link configuration drawer.
- Turning on **External signing** automatically enables and locks:
  - **Require email** and **Email verification** (ensures verified signer identity).
  - **Allow download** (recipients must be able to download the PDF to sign it externally).
- Automatically disables and locks **Watermark** (so the downloaded PDF stays byte-for-byte untouched).
- If the document is later replaced with a non-PDF primary version, external signing automatically becomes unavailable for that new version.

### 2. Recipient Downloads, Signs Externally, and Uploads the Signed PDF
> **As an** external recipient,  
> **I want** to review the document, download the original PDF, sign it with my local QES/eID tool, and upload the signed copy back on the same link,  
> **so that** my cryptographic signature remains valid and the sender is notified immediately.

**Behavior:**
- The recipient completes the share link's normal access gates (password, verified email, NDA if required).
- An **External Signing** action bar appears above the document viewer (including on download-only or non-previewable PDF links) displaying the current document version (e.g., `v1`):
  1. **Step 1 — Download original PDF:** Downloads the exact untouched PDF for the version currently loaded.
  2. **Step 2 — Upload signed PDF:** Uploads the `.pdf` signed externally (with progress indicator).
- After uploading, the bar updates to **Submitted — awaiting review** and displays the uploaded filename.
- Before the sender accepts the copy, the recipient can still upload a replacement PDF if they notice a mistake.

### 3. Sender Reviews, Accepts, Requests Correction, or Deletes an Unaccepted Copy
> **As a** document owner (or link creator / org admin),  
> **I want** to inspect returned signed PDFs directly on the document page, verify their file fingerprint, and accept or request corrections,  
> **so that** I have one clear place to finalize agreements.

**Behavior:**
- On the **Document Page**, a dedicated **External Signatures** tab appears automatically whenever the document has an external signing link, at least one submission, or a `?tab=signatures` deep link (with a live badge showing how many submissions are awaiting review).
- Each row shows: **Signer Email**, **Document Version**, **Share Link Name** (or *Deleted link* if removed), **Signed File** (name, size, and abbreviated `SHA-256` fingerprint with one-click copy), **Status**, **Submitted Time**, and **Actions**.
- Available sender actions:
  - **Download:** Downloads the exact untouched signed PDF as a file attachment (never rendered inline in the browser) so the sender can verify the signature in Adobe Acrobat or a national QES validator.
  - **Accept:** Opens a confirmation dialog warning that acceptance is permanent and locks the submission. Once accepted, the signer receives a confirmation email and can no longer overwrite the copy.
  - **Request Correction:** Opens a dialog requiring a note explaining what needs to be fixed (available only while the original share link is still active for external signing). The signer receives an email with the note and a link back to `/view/<slug>` to upload a corrected copy.
  - **Delete (unaccepted only):** Allows removing obsolete `Submitted` or `Correction Requested` rows and their uploaded files. `Accepted` rows cannot be deleted individually.
- If the signer uploads a newer file while the sender has the review screen open, attempting to Accept or Request Correction detects the mismatch and prompts the sender to refresh before deciding.

### 4. Handling Document Version Updates and Rollbacks
> **As a** sender or recipient,  
> **I want** clear visibility if the underlying document version changes after a PDF was downloaded or signed,  
> **so that** nobody accidentally treats an agreement signed on `v1` as signed on `v2`.

**Behavior:**
- Each submission permanently records the document version it was signed against (e.g., `v1`), preserving the downloaded version even if the document is updated while the recipient is signing offline.
- When a submission's source version differs from the document's current primary version (due to either a newer upload or a version rollback):
  - **On the Document Page:** The version badge highlights the mismatch with an explanatory tooltip (warning style for pending review; informational style for already accepted copies).
  - **On the Recipient Viewer:** A notice informs the recipient that the document has been updated since their signed copy was submitted or accepted, guiding them to download the new version or request a fresh signing link.

### 5. Multiple Recipients on One Share Link
> **As a** sender sharing a standard agreement (e.g., NDA or participation form) with several external signers on a single link,  
> **I want** each recipient's submission to stay completely isolated,  
> **so that** signers cannot see or overwrite each other's signed copies.

**Behavior:**
- Submissions are strictly isolated per verified email address.
- Each recipient sees only their own status and can only upload/replace their own unaccepted copy.
- All returned submissions appear together in the sender's **External Signatures** tab on the document page.

### 6. Automated Notifications & Webhooks
> **As an** operator or workflow owner,  
> **I want** automatic email updates and webhook triggers for signing milestones,  
> **so that** I can react promptly and integrate with downstream tools.

**Behavior:**
- **Built-in transactional emails:**
  - *Submitted:* Notifies the link owner with a direct link to `/documents/<id>?tab=signatures`.
  - *Accepted:* Confirms acceptance to the signer.
  - *Correction Requested:* Sends the sender's review note and the share link URL back to the signer.
- **Automations & Webhooks:**
  - Supports `document_signature_submitted` and `document_signature_accepted` events for `Global` and `Share Link` automation rules (webhooks and email destinations).
  - Explicit automation email subscriptions for signature events still deliver even when ordinary view-notification emails are turned off on the share link.

---

## End-to-End Functional Flow

```mermaid
flowchart LR
    A["Sender enables External Signing<br/>(Advanced Settings on PDF link)"] --> B["Recipient verifies email<br/>& opens Share Link"]
    B --> C["Step 1: Download untouched PDF<br/>(captures source version)"]
    C --> D["Sign externally<br/>(eIDAS / QES / local CA tool)"]
    D --> E["Step 2: Upload signed PDF<br/>on the same link"]
    E --> F["Sender notified via email<br/>& Automation/Webhook"]
    F --> G{"Sender reviews copy<br/>(Download & verify)"}
    G -->|"Looks good"| H["Accept & Lock<br/>(Signer notified + Webhook)"]
    G -->|"Needs changes"| I["Request Correction + Note<br/>(Signer emailed to re-upload)"]
    I --> E
    G -->|"Obsolete unaccepted copy"| J["Delete submission"]
```

### Submission Status Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Submitted : Recipient uploads signed PDF
    Submitted --> Submitted : Recipient uploads replacement PDF
    Submitted --> CorrectionRequested : Sender requests correction with note
    CorrectionRequested --> Submitted : Recipient uploads corrected PDF
    Submitted --> Accepted : Sender clicks Accept (permanently locked)
    Accepted --> [*]
```

---

## Key Rules & Edge Cases

| Topic | Product Behavior |
| :--- | :--- |
| **Recommended Anti-Leak + Signing Workflow** | Because watermarks cannot be combined with untouched QES signing, share a watermarked link during negotiation/review, then switch to (or issue) an external signing link for final signature execution. |
| **Who Can View & Review Submissions** | Link creator, same-organization admins, and staff (and document owner if the link was deleted). Non-owner dataroom collaborators cannot view signer emails or signed copies. |
| **Disabling External Signing Later** | Existing submissions remain preserved and reviewable on the Document Page; the public signing bar hides and new uploads are blocked. |
| **Deleting a Share Link** | Existing submissions are retained as detached records (showing the saved link name or *Deleted link*). Senders can still download, accept, or delete unaccepted copies, but cannot request corrections. |
| **Deleting a Document or Folder** | Soft-deleting to Trash preserves signed copies. Permanently purging a document or folder (including Empty Trash and scheduled expiry) deletes the associated signed PDFs from storage. |
| **Security & File Checks** | Uploaded files are verified as valid PDFs, checked against upload size and quota limits, optionally scanned by ClamAV when malware scanning is enabled, and always served back as file attachments (never inline). |
