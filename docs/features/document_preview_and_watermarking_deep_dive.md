# Coneshare Document Preview, Watermarking & Security Deep Dive

This document compiles the architectures, lifecycles, and security evaluations of Coneshare's document preview and watermarking systems.

---

## 1. Document Processing & Server Rendering Logic

Coneshare separates document availability (allowing downloads) from heavy preview asset generation. For self-hosted performance on lower-resource machines, server-side document rendering and video transcoding are **lazy**: preview assets and HLS video streams are generated only when the item is first viewed.

### High-Level Flow Diagram

The following sequence diagram shows the lifecycles from upload to first view to rendering/transcoding:

```mermaid
sequenceDiagram
    autonumber
    actor Client
    participant API as Django API
    participant DB as PostgreSQL DB
    participant Queue as Redis Queue
    participant Worker as Celery Worker
    participant Storage as File Server / MinIO

    Note over Client, Storage: Phase 1: Eager Upload & Deferred Render
    Client->>API: POST /api/v1/documents/ (file upload)
    API->>Storage: Store original file
    API->>DB: Create Document & DocumentVersion
    Note over API, DB: Set document.status = 'ready'<br/>Set version.render_status = 'not_generated'
    API-->>Client: 201 Created (File available for download/sharing immediately)

    Note over Client, Storage: Phase 2: First Access (Lazy Trigger)
    Client->>API: GET /api/v1/documents/{id}/preview-data/
    API->>DB: Check version.render_status
    alt render_status is 'not_generated'
        Note over API, DB: Atomic DB Update (Claim job):<br/>set render_status = 'queued'
        API->>Queue: Push convert_office_to_pdf_task, generate_pdf_pages_task, OR generate_video_stream_task
    end
    API-->>Client: 200 OK (preview_status: 'processing', pages: [])
    Note over Client: Client displays "Preparing preview"<br/>and begins polling (every 2s)

    Note over Client, Storage: Phase 3: Background Worker Processing
    Worker->>Queue: Fetch task
    Worker->>DB: Update render_status = 'processing'
    Worker->>Storage: Download original file
    
    alt If Office Document (.docx, .pptx, etc.)
        Worker->>Worker: Run LibreOffice convert to PDF
        Worker->>Storage: Upload converted PDF
        Worker->>DB: Update version.storage_key, version.type = 'pdf'
        Worker->>Queue: Enqueue generate_pdf_pages_task
    else If PDF Document
        Worker->>Worker: Run pdf2image to extract page PNGs
        loop For each page
            Worker->>Storage: Upload page PNG
            Worker->>DB: Create DocumentPage record
        end
        Worker->>DB: Update version.has_pages = True, render_status = 'ready'
    else If Video File (.mp4, .avi, etc.)
        Worker->>Worker: Run ffmpeg to transcode & segment to HLS
        Worker->>Storage: Upload playlist.m3u8 and .ts segments
        Worker->>DB: Update version.storage_key, version.render_status = 'ready'
        Note over DB: If version is primary,<br/>set document.storage_key & status = 'ready'
    end

    Note over Client, Storage: Phase 4: Resolution & Display
    Client->>API: Poll GET /api/v1/documents/{id}/preview-data/
    API->>DB: Fetch DocumentPages/HLS playlist & generate signed URLs
    API-->>Client: 200 OK (preview_status: 'ready', pages: [signed urls...]/hls_url)
    Note over Client: Client renders pages page-by-page or plays video stream
```

### Core Service Components & Files

The server rendering logic is implemented across three primary modules:

1. **Routing & Upload Handler**: 
   * **Location**: [backend/documents/services.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/services.py#L74-L116)
   * **Responsibility**: Checks if the file is previewable based on type and size limits (`MAX_PREVIEW_FILE_SIZE_MB`). Marks PDFs/Office files and videos with `render_status = DocumentVersion.RENDER_NOT_GENERATED` and `has_pages = False`.
2. **Lazy Enqueue Handler**: 
   * **Location**: [backend/documents/services.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/services.py#L202-L245)
   * **Responsibility**: Invoked on preview access. Uses an atomic `QuerySet.update()` filter to claim the job idempotently, preventing concurrent visitor views from spawning multiple Celery tasks.
3. **Background Pipelines**: 
   * **Location**: [backend/documents/tasks.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/tasks.py)
   * **Responsibility**: Handles file downloading, external process invocation (`libreoffice`), page conversion (`pdf2image`), database record population (`DocumentPage`), and video HLS segmentation (`generate_video_stream_task`).

### Database State Machine (`render_status`)

The `DocumentVersion.render_status` field follows this state machine:

| Current State | Event / Trigger | Target State | Action Taken |
| :--- | :--- | :--- | :--- |
| **`not_generated`** | First user/visitor view request | **`queued`** | Atomic DB check claims job; triggers Celery tasks (`convert_office_to_pdf_task`, `generate_pdf_pages_task`, or `generate_video_stream_task`). |
| **`queued`** | Worker thread dequeues task | **`processing`** | Worker starts file download and image/PDF conversions or video transcoding. |
| **`processing`** | Conversion/Transcoding finishes successfully | **`ready`** | Converted pages are written to MinIO; `DocumentPage` records created (or HLS files uploaded); `has_pages = True` (for documents). |
| **`processing`** | Exception caught or page/time limit exceeded | **`failed`** | Writes the traceback/cause to `render_error`. |
| **`failed`** | Manual retry by owner | **`queued`** / **`processing`** | Resubmits version for processing. |

---

## 2. Watermarking Architecture & Flow

Coneshare applies dynamic, personalized watermarks (injecting viewer information like `{{email}}` and `{{ip-address}}`) using two distinct strategies depending on the selected preview engine.

### A. Server-Side Watermarked Image Serving (`server_pages` engine)

When the document preview engine is set to `server_pages`, the system renders the watermark directly onto the underlying page images. This is **tamper-proof** because the client browser only ever receives rasterized JPEG files containing the embedded watermark.

```
Original Page Image (from MinIO) ──┐
                                  ├──► Pillow (alpha_composite) ──► Output image/jpeg with tiled text
Personalized Watermark Text  ─────┘
```

#### The Flow:
1. **URL Construction**:
   * When fetching page metadata, [backend/documents/views.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/views.py#L503-L549) checks if watermarking is enabled for the share link or dataroom item.
   * If yes, the image endpoint transitions from `/page/{page_number}/` to `/render-page/{page_number}/`.
2. **Dynamic Rendering (`WatermarkedPageRenderView`)**:
   * **Endpoint Location**: [backend/sharelinks/views.py](https://github.com/coneshare/coneshare/blob/main/backend/sharelinks/views.py#L1739)
   * Resolves template placeholders (e.g., `{{email}}` to the viewer's email and `{{ip-address}}` to their remote IP address).
   * Downloads the original page PNG from storage, converts it to an RGBA Pillow image layer.
   * Generates a tiled, rotated text tile using `ImageFont.truetype` and overlay composites it on the page using `Image.alpha_composite`.
   * Converts the merged image to RGB and returns a compressed JPEG response (`quality=85`).
3. **Caching**:
   * Generates a specific `ETag` based on the file content key, the link's config, and the viewer's IP/email to leverage browser caching (HTTP 304).

### B. Client-Side PDF.js Serving & Server-Side Vector Watermarking (`pdfjs` engine)

When the preview engine is set to `pdfjs` (client-side rendering), every **share-link** `client_pdf` preview comes from `/api/v1/links/{slug}/preview-pdf/?v=<token>`. No signed URL to `original_storage_key` reaches the browser on share-link previews at any link setting. (Internal workspace document previews in `backend/documents/views.py` still use a signed URL to `original_storage_key`.)

`ShareLinkPreviewPdfView` re-runs the link's email/allowlist, password and NDA gates through the same session check as the other content endpoints, and splits handling into two paths without storing PDF payloads in Redis:

* **Watermarking disabled (Path A — controlled streaming passthrough)**: Django streams the original PDF in 64 KiB chunks directly from the internal Go file server without entering `pypdf`. Original `/Outlines` (bookmarks), `/AcroForm` (fillable fields), password-protected PDFs, and native `Accept-Ranges: bytes` (`206`/`416`) are preserved. Django validates `If-Range` locally against its strong `ETag` (forwarding only `Range` on a match), whitelists only `Content-Length` and `Content-Range` from upstream, hardcodes `Content-Type: application/pdf` (with `X-Content-Type-Options: nosniff`), sets `Content-Disposition: inline`, and omits the file server's `Content-Security-Policy: sandbox` header.
* **Watermarking enabled (Path B — on-demand vector build, zero Redis PDF cache)**: the vector watermark is stamped per viewer using the link's configured template, defaulting to `CONFIDENTIAL - {{email}}` (IP is only included when `{{ip-address}}` is configured in the template; missing viewer email or IP values render as `N/A`). Responses always return `200 OK` with `Accept-Ranges: none`, strong `ETag`, and `Cache-Control: private, no-cache` so browsers revalidate via `ETag`/`304` (taking link expiry or revocation into effect immediately without rebuilding the PDF), while the `?v=` query parameter from `view-data` busts the browser cache immediately when a new primary version or watermark config is saved. Because watermarked previews are not linearized, PDF.js downloads the full watermarked file before rendering, and clicking Download after previewing builds the watermarked derivative on demand again rather than reading cached PDF bytes from Redis.

**Resource & Abuse Protections (2C/2GB Self-Hosted Guidance)**:
* **Zero PDF bytes in Redis**: Redis stores only lightweight rate-limit counters and short-lived concurrency lease slots (`< 1 MB` total), eliminating Redis OOM risk.
* **Global PDF build concurrency cap**: `resolve_derivative`'s PDF branch (shared across watermarked previews, single-file downloads, folder ZIPs, and `download-all`, excluding lightweight JPEG image watermarking) enforces `WATERMARKED_PDF_CONCURRENCY` (default `2`, lock timeout `WATERMARKED_PDF_LOCK_TIMEOUT_SECONDS=120`, bounded polling `WATERMARKED_PDF_WAIT_SECONDS=5`), returning `503 Service Unavailable` with `Retry-After: 2` on timeout without charging the viewer's generation budget. In streaming ZIP archives (folder download / `download-all`), a PDF that times out waiting for a slot degrades gracefully by recording a `<name>_error.txt` entry rather than aborting the entire ZIP stream.
* **Per-visitor generation budget**: Watermarked preview builds use an atomic `cache.add` + `cache.incr` counter bucketed by `session_key` (falling back to client IP for sessionless requests). An anonymous client rotating sessions can bypass the per-session bucket, while overall host memory remains protected by the global concurrency cap.
* **Recommended size limit on 2C/2GB hosts**: Lower `MAX_WATERMARK_FILE_SIZE_MB` to `25` MB in admin settings. On watermarked links, PDFs above this limit return `403 Forbidden` and cannot be previewed in `pdfjs` mode (never falling back to an unwatermarked original).

A **best-effort CSS watermark overlay** is also applied in the frontend. Where a watermark is configured it is cosmetic reinforcement of one already inside the file.

```
┌──────────────────────────────────────────────┐
│  [ PDF Page Container ]                      │
│                                              │
│  ┌────────────────────────────────────────┐  │
│  │ Pointer-Events: None Overlay Layer     │  │
│  │ Tiled SVG Background:                  │  │
│  │ "viewer@email.com - 192.168.1.1"       │  │
│  │ (Rotated & Opacity: 0.15)              │  │
│  └────────────────────────────────────────┘  │
│                                              │
└──────────────────────────────────────────────┘
```

#### The Flow:
1. **Dynamic SVG Creation**:
   * **Location**: [frontend/src/components/documents/PdfJsViewer.jsx](https://github.com/coneshare/coneshare/blob/main/frontend/src/components/documents/PdfJsViewer.jsx#L287)
   * The `buildWatermarkSvg(text)` function builds a raw SVG string containing a `<pattern>` with diagonal rotated text matching the viewer credentials.
2. **CSS Injection**:
   * Absolute positions a `div` element over the PDF container with `pointer-events: none` (allowing clicks to pass through to the document below).
   * Sets the SVG as a CSS `background-image` using a data URL:
     ```js
     backgroundImage: `url("data:image/svg+xml,${encodeURIComponent(buildWatermarkSvg(watermarkText))}")`
     ```

> [!WARNING]
> Client-side watermarking is best-effort. It can be inspected and deleted via browser Developer Tools, or bypassed if the viewer downloads the underlying raw PDF via the signed preview URL.

### C. Watermarked PDF Download Generation
If a visitor downloads a document from a watermarked folder or link:
* **Location**: [backend/sharelinks/views.py](https://github.com/coneshare/coneshare/blob/main/backend/sharelinks/views.py#L1942)
* The backend intercepts the file stream and uses **pypdf** and **reportlab** to dynamically modify the PDF file itself.
* It overlays a transparent, rotated, and tiled text canvas on every page of the original PDF, ensuring any downloaded copy retains the dynamic watermark.

---

## 3. Server-Side PDF Layer Watermarking (Dynamic Merging)

Applying watermarks on the server using PDF vector tools offers a middle ground in terms of capability and performance, but introduces important security trade-offs.

### How It Works
Instead of rasterizing to JPEGs, the server overlays a transparent PDF page containing the rotated/tiled watermark text directly onto the original page using Python libraries like `pypdf` and `reportlab` (already dependencies of Coneshare).

1. The server reads the PDF bytes.
2. It uses `reportlab` to create a transparent PDF page containing the watermark text.
3. It uses `pypdf` (`PageObject.merge_page`) to overlay (stamp) the transparent watermark layer on top of the original page's content.
4. It serves the resulting PDF.

### Advantages
* **Preserves Hyperlinks and Text Selection**: Because the file remains a PDF, all vector elements, searchable text, and clickable hyperlinks `/Annots` remain fully functional.
* **Low Server Overhead**: Unlike converting a PDF to page JPEGs, merging PDF page layers is a metadata merge that runs in milliseconds and uses very little RAM.

### Security Vulnerabilities
While highly functional, watermarks applied as vector layers inside a PDF are **not secure against determined users**:
* **The Watermark Can Be Stripped**: Because the watermark is a separate vector layer or text object, a user can open the PDF in a vector editor (like Adobe Acrobat Pro, Illustrator, Inkscape, or Figma), select the watermark layer directly, delete it, and save a clean PDF.
* **Text Copy-Paste**: Since the original text layer remains intact underneath the watermark, a user can select all text (`Ctrl+A`), copy it, and paste it into a text document, completely bypassing the visual watermark.

---

## 4. Security Analysis: Client-Side PDF Previews (Signed URLs)

Sending a short-lived, signed PDF link to the client for rendering (using PDF.js or browser-native viewers) is highly efficient and preserves hyperlinks natively, but changes the security boundary of the application.

### Key Security Risks

These risks describe the signed-URL path (which `server_pages` page images and internal workspace previews still use). Share-link `client_pdf` previews now go through `/api/v1/links/{slug}/preview-pdf/` instead of a signed storage URL, which changes — but does not eliminate — each risk depending on whether watermarking is enabled:

* **Raw File Exfiltration (Bypassing Download Restrictions)**: The client browser still needs the full PDF binary to render it in PDF.js. Even if `allow_download=False` hides the "Download" button, an authorized viewer can inspect the **Network tab (DevTools)** and save the PDF bytes returned by `/preview-pdf/`. *Note: disabling downloads without enabling watermarking does **not** prevent an authorized viewer from obtaining an unwatermarked PDF copy. When `enable_watermark=True`, the bytes received by the browser already carry the vector watermark.*
* **Watermark Bypass**: When a watermark is only a frontend CSS/SVG overlay, users can remove it in DevTools or save the raw PDF. *Mitigated when `enable_watermark=True`: the watermark is embedded into the PDF itself, so it survives DevTools — though it remains strippable in a PDF editor, per the vector-layer caveats above.*
* **Link Sharing (Replay Attacks)**: Signed URLs remain valid until their expiration, allowing a recipient to forward the storage URL to another device without authenticating again. *Mitigated for share-link `client_pdf` previews: `/preview-pdf/` requires the recipient's own authorized session, and when watermarking is enabled the copy served is stamped with the viewer's own identity.*
* **Analytics Forgery**: Because the client downloads the PDF file directly, the server cannot naturally track page transitions. The frontend must report page views to the API via JavaScript event listeners, which can be blocked or forged.

---

## 5. Summary Matrix & Preserving Links

To preserve clickable links in the document viewer, Coneshare implements HTML link overlays dynamically generated from database-cached annotation coordinates.

| Criteria | Server-Side Rasterization (`server_pages` engine) | Client-Side PDF (`pdfjs` share-link `/preview-pdf/`) | Vector PDF Layer (`pypdf` / `reportlab` merge) |
| :--- | :--- | :--- | :--- |
| **Preserves Links?** | **Yes** (via client HTML overlays) | **Yes** (native annotations + HTML overlays) | **Yes** (native PDF annotations remain) |
| **Selectable/Searchable Text?** | No (becomes flat image pixels) | **Yes** (native PDF text remains) | **Yes** (native PDF text remains) |
| **Watermark Security** | **High** (burned into the pixels; cannot be removed) | **None / Low** when `enable_watermark=False` (even if `allow_download=False`, authorized viewers receive unwatermarked PDF bytes); **Medium** when `enable_watermark=True` (vector watermark embedded in PDF bytes via `/preview-pdf/`, surviving DevTools but still strippable in PDF editors) | **Low** (can be deleted/stripped via PDF editors) |
| **Server Resource Cost** | High CPU & Memory | **Extremely Low** | **Extremely Low** |

---

## 6. System Optimizations & Security Audits

During the link extraction and watermarking implementation, the following key engineering optimizations and security measures were deployed:

### A. Coordinate Normalization
PDF coordinate rectangles (`/Rect`) can be written in any arbitrary order (e.g. `x1 > x2` or `y1 > y2`) depending on the PDF generating software. 
* **Implementation**: The backend [tasks.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/tasks.py) normalizes these arrays using `min()` and `max()` to prevent negative CSS widths or heights in the frontend.

### B. DOM-Based XSS Prevention
When rendering link destinations into the `href` attribute of overlay elements (`<a>`), malicious PDFs could inject scripts using `javascript:`, `data:`, or `vbscript:` protocols.
* **Normalisation Bypass Mitigation**: Because browsers strip leading whitespaces and invisible control characters before executing links, the [isSafeUrl](https://github.com/coneshare/coneshare/blob/main/frontend/src/lib/utils.js#L62-L75) function trims inputs and cleans out ASCII control characters (`/[\u0000-\u001F\u007F-\u009F]/g`) before running protocol checks. 
* **Parity**: Both `PreviewViewer` and `PdfJsViewer` enforce this sanitization.

### C. Pillow Image Memory Leak Prevention
During PDF watermarked download flattening, Poppler rasterizes PDFs to JPEGs.
* **Standard loop conversion**: The list comprehension `converted_images = [img.convert('RGB') for img in pages]` was replaced with a standard `for` loop. This ensures that if a conversion fails mid-document (e.g. OOM), all successfully converted images are registered in `converted_images` and closed in the `finally` block using `img.close()`.

### D. PDF Flattening OOM Protection
Flattening large documents consumes massive amounts of RAM in the synchronous Django request thread.
* **Page-Count Guard**: If a document's page count exceeds `MAX_PREVIEW_PAGES`, the flattening downloader falls back to serving a secure vector-watermarked PDF (via `pypdf`/`reportlab` merge), preventing Django worker crashes.

### E. O(1) Page Metadata Lookup inside rendering loops
* **Optimization**: Instead of running a linear `.find()` for every single page iteration ($O(N^2)$ complexity), `PdfJsViewer.jsx` checks the direct index `pageNumber - 1` first, falling back to `.find()` only if pages are missing or misaligned.

### F. Migration Policy
To retroactively extract link overlays for existing ready documents, a Django data migration [0004_reset_legacy_previews.py](https://github.com/coneshare/coneshare/blob/main/backend/documents/migrations/0004_reset_legacy_previews.py) resets ready PDF/Office versions back to `not_generated` and deletes their existing page models, allowing the lazy rendering system to regenerate pages and extract annotations on their next preview view.
