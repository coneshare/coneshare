import json
import logging
from typing import Any, Iterable, cast
import os
import tempfile
import subprocess
import requests
from pathlib import Path
from io import BytesIO
from celery import shared_task
from pdf2image import convert_from_path, pdfinfo_from_bytes
from pdf2image.exceptions import PDFPageCountError
from pypdf import PdfReader
from PIL import Image, ImageOps

from contextlib import ExitStack
from datetime import timedelta
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.db.models import Q

from core.services import get_dynamic_setting
from .fileserver import fileserver_client
from .models import Document, DocumentPage, DocumentVersion, Folder
from .pdf_utils import extract_text_layout_for_pdf, get_pdf_page_max_edge_pt
from .storage_utils import collect_page_deletion_keys, get_pages_dir_storage_key


logger = logging.getLogger('tasks')

PASSWORD_PROTECTED_PDF_ERROR = "Password-protected PDFs cannot be previewed."
PASSWORD_PROTECTED_OFFICE_ERROR = "Password-protected Office documents cannot be previewed."

PDF_PREVIEW_RENDER_DPI = 150
PDF_PREVIEW_MAX_DIMENSION = 2560
PDF_PREVIEW_PAGE_TIMEOUT = 60
FFPROBE_TIMEOUT_SECONDS = 30
INTERNAL_FILESERVER_TIMEOUT = (10, 120)

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_OOXML_ENCRYPTION_INFO_MARKER = "EncryptionInfo".encode("utf-16le")
_OOXML_ENCRYPTED_PACKAGE_MARKER = "EncryptedPackage".encode("utf-16le")
_LIBREOFFICE_PASSWORD_PHRASES = (
    "incorrect password",
    "wrong password",
    "password required",
    "requires a password",
    "needs a password",
    "password-protected",
    "password protected",
    "is encrypted",
)


def _has_ole2_header(file_path: Path) -> bool:
    try:
        with open(file_path, "rb") as f:
            return f.read(len(_OLE2_MAGIC)) == _OLE2_MAGIC
    except OSError:
        return False


def _is_password_protected_pdf_error(exc: Exception, pdf_bytes: bytes) -> bool:
    """
    Detect password-protected PDFs when Poppler's pdfinfo fails.
    Checks Poppler's standard stderr message first, then falls back to pypdf
    encryption inspection in case Poppler's message changes or is localized.
    """
    if "incorrect password" in str(exc).lower():
        return True
    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        return reader.is_encrypted and reader.decrypt("") == 0
    except Exception:
        return False


def _is_encrypted_ooxml_file(file_path: Path) -> bool:
    """
    Detect password-protected OOXML files (.docx, .pptx, .xlsx) without external dependencies.
    Encrypted OOXML files are wrapped in an OLE2 Compound File Binary container containing
    both `EncryptionInfo` and `EncryptedPackage` UTF-16LE directory entries.
    """
    try:
        with open(file_path, "rb") as f:
            header = f.read(len(_OLE2_MAGIC))
            if header != _OLE2_MAGIC:
                return False

            found_info = False
            found_package = False
            overlap = b""
            overlap_len = max(len(_OOXML_ENCRYPTION_INFO_MARKER), len(_OOXML_ENCRYPTED_PACKAGE_MARKER))

            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                buf = overlap + chunk
                if not found_info and _OOXML_ENCRYPTION_INFO_MARKER in buf:
                    found_info = True
                if not found_package and _OOXML_ENCRYPTED_PACKAGE_MARKER in buf:
                    found_package = True
                if found_info and found_package:
                    return True
                overlap = buf[-overlap_len:]
            return False
    except OSError:
        return False


def _is_password_protected_libreoffice_error(stderr: str, file_path: Path) -> bool:
    """
    Detect password-protected legacy Office files from LibreOffice stderr.
    Requires an OLE2 header and an explicit password/encryption phrase to avoid
    false positives when filenames or unrelated error messages contain 'password'.
    """
    if not _has_ole2_header(file_path):
        return False
    lower = stderr.lower()
    return any(phrase in lower for phrase in _LIBREOFFICE_PASSWORD_PHRASES)


def _mark_version_password_protected(
    version: DocumentVersion,
    document: Document,
    error_message: str,
) -> bool:
    """
    Atomically mark a version as failed due to password protection and sync
    primary Document metadata under the standard Document -> DocumentVersion lock order.
    Returns False if the parent Document was deleted concurrently.
    """
    with transaction.atomic():
        locked_doc = Document.objects.select_for_update().filter(pk=document.pk).first()
        if locked_doc is None:
            return False
        version.refresh_from_db(fields=['is_primary'])
        version.num_pages = None
        version.render_status = DocumentVersion.RENDER_FAILED
        version.render_error = error_message
        version.save(update_fields=['num_pages', 'render_status', 'render_error', 'updated_at'])

        if version.is_primary:
            locked_doc.status = 'ready'
            locked_doc.num_pages = None
            locked_doc.storage_key = version.storage_key
            locked_doc.status_message = error_message
            locked_doc.save(update_fields=[
                'status', 'num_pages', 'storage_key', 'status_message', 'updated_at'
            ])
        return True


@shared_task
def convert_office_to_pdf_task(version_id):
    """
    Converts an office document (e.g., .docx, .pptx) to a PDF.
    This is the first stage in a two-stage processing pipeline.
    """
    try:
        version = DocumentVersion.objects.select_related('document').get(id=version_id)
        document = version.document

        if version.has_pages:
            version.render_status = DocumentVersion.RENDER_READY
            version.render_error = ''
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
            return

        version.render_status = DocumentVersion.RENDER_PROCESSING
        version.render_error = ''
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)
            
            original_file_name = Path(version.original_storage_key).name
            original_file_path = temp_dir_path / original_file_name

            # 1. Download original file from storage
            download_url = fileserver_client.generate_download_url(version.original_storage_key)
            response = requests.get(download_url, stream=True, timeout=INTERNAL_FILESERVER_TIMEOUT)
            try:
                response.raise_for_status()
                with open(original_file_path, 'wb') as f_out:
                    for chunk in response.iter_content(chunk_size=8192):
                        f_out.write(chunk)
            finally:
                response.close()

            # 2. Check for password-protected OOXML before invoking LibreOffice
            if _is_encrypted_ooxml_file(original_file_path):
                if _mark_version_password_protected(version, document, PASSWORD_PROTECTED_OFFICE_ERROR):
                    logger.info(
                        f"Skipping Office conversion for password-protected document {document.id} (version {version.id})."
                    )
                return

            # 3. Convert to PDF using LibreOffice with an isolated user profile
            profile_dir = temp_dir_path / "lo_profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            try:
                subprocess.run(
                    [
                        "libreoffice",
                        f"-env:UserInstallation={profile_dir.as_uri()}",
                        "--headless",
                        "--convert-to", "pdf",
                        "--outdir", temp_dir,
                        str(original_file_path),
                    ],
                    check=True, timeout=300, capture_output=True, text=True  # 5 minute timeout
                )
            except subprocess.CalledProcessError as proc_err:
                # Step 2 only detects modern encrypted OOXML (.docx/.pptx/.xlsx) via OLE2
                # EncryptionInfo/EncryptedPackage markers. Legacy binary formats (.doc/.ppt)
                # store encryption flags inside format-specific streams and reach LibreOffice,
                # so we check LibreOffice stderr here as a best-effort fallback for them.
                stderr_text = (proc_err.stderr or "").strip()
                if _is_password_protected_libreoffice_error(stderr_text, original_file_path):
                    if _mark_version_password_protected(version, document, PASSWORD_PROTECTED_OFFICE_ERROR):
                        logger.warning(
                            f"Skipping Office conversion for password-protected document {document.id} "
                            f"(version {version.id}): {stderr_text[:300]}"
                        )
                    return
                raise
            
            pdf_path = temp_dir_path / f"{original_file_path.stem}.pdf"
            if not pdf_path.exists():
                raise FileNotFoundError("LibreOffice did not create a PDF file.")

            # 3. Upload new PDF to storage
            # TODO(refactor): Migrate to fileserver_client.upload_file(new_storage_key, pdf_file) in a separate chore PR
            base_path, _ = os.path.splitext(version.original_storage_key)
            new_storage_key = f"{base_path}.pdf"

            upload_url = fileserver_client.generate_upload_url(new_storage_key)
            with open(pdf_path, 'rb') as pdf_file:
                upload_response = requests.put(upload_url, data=pdf_file, timeout=INTERNAL_FILESERVER_TIMEOUT)
                upload_response.raise_for_status()

            # 4. Update the document version to point to the new PDF
            version.storage_key = new_storage_key
            version.content_type = 'application/pdf'
            version.type = 'pdf'
            version.save(update_fields=['storage_key', 'content_type', 'type', 'updated_at'])
            
            # 5. Trigger the next stage of processing
            generate_pdf_pages_task.delay(version.id)

    except DocumentVersion.DoesNotExist:
        return
    except Exception as e:
        if 'version' in locals():
            version.render_status = DocumentVersion.RENDER_FAILED
            version.render_error = str(e)[:1000]
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
        logger.error(f"Error converting document version {version_id}: {e}")


def _resolve_pdf_object(obj):
    # NOTE: We use id() as a best-effort cycle guard. CPython may reuse addresses
    # for collected objects, but the while-loop's resolved-is-obj identity check
    # provides a secondary safety net.
    visited = set()
    while hasattr(obj, "get_object"):
        obj_id = id(obj)
        if obj_id in visited:
            break
        visited.add(obj_id)
        resolved = obj.get_object()
        if resolved is obj:
            break
        obj = resolved
    return obj


def _extract_links_for_page(pdf_page, page_num):
    """
    Helper to extract and normalize link annotations from a single PDF page.
    """
    media_box = pdf_page.mediabox
    page_w = float(media_box.width) if media_box.width else 0.0
    page_h = float(media_box.height) if media_box.height else 0.0

    links: list[dict[str, Any]] = []
    if page_w <= 0 or page_h <= 0:
        return links

    annots_obj = _resolve_pdf_object(pdf_page.get("/Annots"))
    if not annots_obj:
        return links

    try:
        annots_iter = iter(annots_obj)
    except TypeError:
        logger.warning(f"Page {page_num} annotations object is not iterable.")
        return links

    for annot in annots_iter:
        try:
            obj = _resolve_pdf_object(annot)
            if not obj or _resolve_pdf_object(obj.get("/Subtype")) != "/Link":
                continue

            action = _resolve_pdf_object(obj.get("/A"))
            rect = _resolve_pdf_object(obj.get("/Rect"))
            uri = None
            if action and _resolve_pdf_object(action.get("/S")) == "/URI":
                uri_obj = _resolve_pdf_object(action.get("/URI"))
                if isinstance(uri_obj, bytes):
                    uri = uri_obj.decode("utf-8", errors="ignore")
                elif isinstance(uri_obj, str):
                    uri = uri_obj

            if not rect or not uri:
                continue

            # Rect: [v1, v2, v3, v4] (origin at bottom-left).
            # PDF specs allow these coordinates to be written in arbitrary order.
            # We use min/max to normalize coordinates and prevent negative widths/heights.
            rect_values = [float(_resolve_pdf_object(v)) for v in rect]
            v1, v2, v3, v4 = rect_values
            x1 = min(v1, v3)
            y1 = min(v2, v4)
            x2 = max(v1, v3)
            y2 = max(v2, v4)

            links.append({
                "url": uri,
                "bbox": {
                    "left": (x1 / page_w) * 100,
                    "top": ((page_h - y2) / page_h) * 100,
                    "width": ((x2 - x1) / page_w) * 100,
                    "height": ((y2 - y1) / page_h) * 100
                }
            })
        except Exception as annot_err:
            logger.warning(f"Error parsing annot for link on page {page_num}: {annot_err}")

    return links


def _extract_pdf_page_max_edges_pt(pdf_bytes: bytes) -> dict[int, float | None]:
    """Return 1-indexed map of page_number -> effective longest mediabox dimension in PDF points."""
    try:
        reader = PdfReader(BytesIO(pdf_bytes))
        return {
            idx + 1: get_pdf_page_max_edge_pt(page)
            for idx, page in enumerate(reader.pages)
        }
    except Exception:
        return {}


def _iter_pdf_page_images(
    pdf_bytes,
    page_count,
    page_max_edges_pt: dict[int, float | None] | None = None,
):
    """
    Yield (page_number, Path) for each page, rendering a single page per
    pdftoppm call as a JPEG inside a managed temporary directory.

    Normal pages render at PDF_PREVIEW_RENDER_DPI without upscaling; pages whose
    rendered long edge (including /UserUnit scaling) would exceed
    PDF_PREVIEW_MAX_DIMENSION—or whose dimensions could not be parsed—are bounded
    with `size=PDF_PREVIEW_MAX_DIMENSION`.
    """
    if page_max_edges_pt is None:
        page_max_edges_pt = _extract_pdf_page_max_edges_pt(pdf_bytes)

    with tempfile.TemporaryDirectory() as temp_dir:
        pdf_path = Path(temp_dir) / 'input.pdf'
        pdf_path.write_bytes(pdf_bytes)
        for page_num in range(1, page_count + 1):
            convert_kwargs: dict[str, Any] = {
                'dpi': PDF_PREVIEW_RENDER_DPI,
                'fmt': 'jpeg',
                'first_page': page_num,
                'last_page': page_num,
                'output_folder': temp_dir,
                'paths_only': True,
                'timeout': PDF_PREVIEW_PAGE_TIMEOUT,
            }
            max_edge_pt = page_max_edges_pt.get(page_num)
            if (
                max_edge_pt is None
                or max_edge_pt <= 0
                or (max_edge_pt * PDF_PREVIEW_RENDER_DPI / 72.0) > PDF_PREVIEW_MAX_DIMENSION
            ):
                convert_kwargs['size'] = PDF_PREVIEW_MAX_DIMENSION

            image_paths = convert_from_path(str(pdf_path), **convert_kwargs)
            if not image_paths:
                raise ValueError(f"Rendering returned no image for page {page_num} of {page_count}.")
            # pdf2image lacks a @overload for paths_only=True and types the list elements as PIL Image.
            page_path = Path(cast(Any, image_paths[0]))
            try:
                yield page_num, page_path
            finally:
                page_path.unlink(missing_ok=True)


def _cleanup_unreferenced_page_keys(
    candidate_keys: Iterable[str],
    organization_id,
    keep_keys: Iterable[str] = (),
) -> None:
    """Best-effort removal of unreferenced page files or `_pages` directories."""
    deletion_keys = collect_page_deletion_keys(candidate_keys) - set(keep_keys)
    if not deletion_keys:
        return
    # Deferred import avoids circular import while services.py re-exports task symbols.
    from .services import filter_unreferenced_storage_keys

    try:
        keys_to_delete = filter_unreferenced_storage_keys(deletion_keys, organization_id)
    except Exception as e:
        logger.warning(f"Could not check references before cleaning stale page files {deletion_keys}: {e}")
        return

    for storage_key in keys_to_delete:
        try:
            fileserver_client.delete_file(storage_key)
        except Exception as e:
            logger.warning(f"Could not delete stale page file {storage_key}: {e}")


@shared_task
def generate_pdf_pages_task(version_id):
    """
    A Celery task to process a PDF file from a DocumentVersion, extract its pages
    as images, and save them to storage.
    """
    try:
        version = DocumentVersion.objects.select_related('document').get(id=version_id)
        document = version.document
    except DocumentVersion.DoesNotExist:
        return  # Or log an error

    try:
        if version.has_pages:
            version.render_status = DocumentVersion.RENDER_READY
            version.render_error = ''
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
            return

        version.render_status = DocumentVersion.RENDER_PROCESSING
        version.render_error = ''
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])

        # 1. Fetch PDF from storage
        download_url = fileserver_client.generate_download_url(version.storage_key)
        response = requests.get(download_url, timeout=(5, 60))
        response.raise_for_status()
        pdf_bytes = response.content

        # Get page count before full conversion
        try:
            info = pdfinfo_from_bytes(pdf_bytes, timeout=60)
        except PDFPageCountError as exc:
            if not _is_password_protected_pdf_error(exc, pdf_bytes):
                raise
            if _mark_version_password_protected(version, document, PASSWORD_PROTECTED_PDF_ERROR):
                logger.info(
                    f"Skipping page generation for password-protected PDF document {document.id} (version {version.id})."
                )
            return

        page_count = info.get("Pages", 0)

        max_pages = get_dynamic_setting('MAX_PREVIEW_PAGES')
        if page_count > max_pages:
            with transaction.atomic():
                locked_doc = Document.objects.select_for_update().filter(pk=document.pk).first()
                if locked_doc is None:
                    return
                version.refresh_from_db(fields=['is_primary'])
                version.num_pages = page_count
                version.render_status = DocumentVersion.RENDER_FAILED
                version.render_error = "Document has too many pages to generate a preview."
                version.save(update_fields=['num_pages', 'render_status', 'render_error', 'updated_at'])

                if version.is_primary:
                    locked_doc.status = 'ready'
                    locked_doc.num_pages = page_count
                    locked_doc.storage_key = version.storage_key
                    locked_doc.status_message = "Document has too many pages to generate a preview."
                    locked_doc.save(update_fields=[
                        'status', 'num_pages', 'storage_key', 'status_message', 'updated_at'
                    ])

            logger.info(f"Skipping page generation for document {document.id}, page count ({page_count}) > {max_pages}.")
            return

        # Extract links using pypdf (best-effort)
        # We wrap the entire block in a single outer try-except. This catches document-level parsing
        # issues (e.g. invalid PDF header on PdfReader initialization, or metadata index errors)
        # and lets the task fallback gracefully to rendering page JPEGs without crashing.
        page_links_by_num = {}
        page_max_edges_pt: dict[int, float | None] = {}
        try:
            reader = PdfReader(BytesIO(pdf_bytes))
            num_pdf_pages = len(reader.pages)
            for idx in range(num_pdf_pages):
                page_num = idx + 1
                try:
                    pdf_page = reader.pages[idx]
                    page_max_edges_pt[page_num] = get_pdf_page_max_edge_pt(pdf_page)
                    links = _extract_links_for_page(pdf_page, page_num)
                    if links:
                        page_links_by_num[page_num] = {"links": links}
                except Exception as page_err:
                    logger.warning(f"Error extracting links from page {page_num}: {page_err}")
        except Exception as reader_err:
            logger.warning(f"Failed to parse PDF annotations/links via pypdf: {reader_err}")

        # Extract text layout using pdftotext (best-effort)
        page_text_by_num = extract_text_layout_for_pdf(pdf_bytes)

        # 2. Render each page to JPEG, upload it and collect its DB record.
        # Pages are rendered one at a time via paths_only=True so that Poppler
        # writes compressed JPEGs directly to disk without decoding into Pillow bitmaps.
        pages_dir = get_pages_dir_storage_key(version.original_storage_key)
        uploaded_keys: list[str] = []
        page_records: list[DocumentPage] = []
        try:
            for page_num, image_path in _iter_pdf_page_images(
                pdf_bytes, page_count, page_max_edges_pt=page_max_edges_pt
            ):
                page_storage_key = f"{pages_dir}/page_{page_num}.jpg"
                image_bytes = Path(image_path).read_bytes()

                # TODO(refactor): Migrate to fileserver_client.upload_file(page_storage_key, image_bytes) in a separate chore PR
                upload_url = fileserver_client.generate_upload_url(page_storage_key)
                upload_response = requests.put(upload_url, data=image_bytes, timeout=(5, 60))
                upload_response.raise_for_status()
                uploaded_keys.append(page_storage_key)

                page_records.append(
                    DocumentPage(
                        document_version=version,
                        page_number=page_num,
                        storage_key=page_storage_key,
                        page_links=page_links_by_num.get(page_num, {"links": []}),
                        metadata={"text_content": page_text_by_num.get(page_num, {"lines": []})},
                    )
                )

            # 3. Persist pages and finalize status atomically
            # Acquire Document lock before updating DocumentVersion to match the lock order
            # used by promote_document_version and create_new_document_version.
            num_pages = page_count
            doc_deleted = False
            old_page_keys: list[str] = []
            with transaction.atomic():
                locked_doc = Document.objects.select_for_update().filter(pk=document.pk).first()
                if locked_doc is None:
                    doc_deleted = True
                else:
                    old_page_keys = list(version.pages.values_list('storage_key', flat=True))
                    version.pages.all().delete()
                    DocumentPage.objects.bulk_create(page_records, batch_size=100)
                    version.refresh_from_db(fields=['is_primary'])
                    version.num_pages = num_pages
                    version.has_pages = True
                    version.render_status = DocumentVersion.RENDER_READY
                    version.render_error = ''
                    version.save(update_fields=[
                        'num_pages', 'has_pages', 'render_status', 'render_error', 'updated_at'
                    ])

                    if version.is_primary:
                        locked_doc.num_pages = num_pages
                        locked_doc.storage_key = version.storage_key
                        locked_doc.status = 'ready'
                        locked_doc.status_message = ''
                        locked_doc.save(update_fields=[
                            'num_pages', 'storage_key', 'status', 'status_message', 'updated_at'
                        ])

            if doc_deleted:
                _cleanup_unreferenced_page_keys(uploaded_keys, document.organization_id)
                return
        except Exception:
            # Pages are uploaded as they are rendered, so a failure part-way through
            # must not leave the pages of this attempt behind.
            existing_keys = list(version.pages.values_list('storage_key', flat=True))
            version.pages.all().delete()
            _cleanup_unreferenced_page_keys(
                uploaded_keys + existing_keys,
                document.organization_id,
            )
            raise

        _cleanup_unreferenced_page_keys(old_page_keys, document.organization_id, keep_keys={pages_dir})

    except Exception as e:
        version.render_status = DocumentVersion.RENDER_FAILED
        version.render_error = str(e)[:1000]
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])
        logger.exception(f"Error processing document version {version_id}: {e}")


def _extract_video_duration(original_file_path: Path) -> int:
    """
    Extract duration of the video in seconds using ffprobe.
    Handles files without container duration (such as browser MediaRecorder WebM files)
    by falling back to stream duration.
    """
    # 1. Try container format=duration
    try:
        d_probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(original_file_path)],
            capture_output=True, text=True, check=False, timeout=FFPROBE_TIMEOUT_SECONDS
        )
        val = d_probe.stdout.strip()
        if val and val != "N/A":
            parsed = float(val)
            if parsed > 0:
                return int(parsed)
    except (ValueError, TypeError, subprocess.SubprocessError) as e:
        logger.warning(f"Failed to probe container duration for {original_file_path}: {e}")

    # 2. Fallback to stream duration (v:0)
    try:
        s_probe = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(original_file_path)],
            capture_output=True, text=True, check=False, timeout=FFPROBE_TIMEOUT_SECONDS
        )
        val = s_probe.stdout.strip()
        if val and val != "N/A":
            parsed = float(val)
            if parsed > 0:
                return int(parsed)
    except (ValueError, TypeError, subprocess.SubprocessError) as e:
        logger.warning(f"Failed to probe stream duration for {original_file_path}: {e}")

    return 0


def _calculate_playlist_duration(playlist_path: Path) -> int:
    """
    Calculate the total duration of an HLS playlist by summing #EXTINF tags.
    Used as post-transcoding fallback when input container lacked duration metadata (e.g. browser WebM).
    """
    if not playlist_path.exists():
        return 0
    total_seconds = 0.0
    try:
        with open(playlist_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line.startswith('#EXTINF:'):
                    # Format: #EXTINF:10.000000,
                    dur_str = line[len('#EXTINF:'):].split(',')[0].strip()
                    total_seconds += float(dur_str)
    except Exception as e:
        logger.warning(f"Failed to calculate playlist duration from {playlist_path}: {e}")
    return int(total_seconds)


@shared_task
def generate_video_stream_task(version_id):
    """
    A Celery task to process an uploaded video file, transcode/segment it into
    HLS format, and save the playlist and segments to the file system.
    """
    try:
        version = DocumentVersion.objects.select_related('document').get(id=version_id)
        document = version.document
    except DocumentVersion.DoesNotExist:
        return

    try:
        if version.render_status == DocumentVersion.RENDER_READY:
            return

        version.render_status = DocumentVersion.RENDER_PROCESSING
        version.render_error = ''
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])

        # 1. Fetch original video from storage
        download_url = fileserver_client.generate_download_url(version.original_storage_key)

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)
            original_file_name = Path(version.original_storage_key).name
            original_file_path = temp_dir_path / original_file_name

            with requests.get(download_url, stream=True, timeout=INTERNAL_FILESERVER_TIMEOUT) as response:
                response.raise_for_status()
                with open(original_file_path, 'wb') as f_out:
                    for chunk in response.iter_content(chunk_size=8192):
                        f_out.write(chunk)

            # 2. Extract duration of the video using ffprobe
            duration = _extract_video_duration(original_file_path)

            # 3. Detect video attributes (codec, dimensions, pixel format) and audio codec
            v_probe = subprocess.run(
                [
                    "ffprobe", "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=codec_name,width,height,pix_fmt",
                    "-of", "json", str(original_file_path)
                ],
                capture_output=True, text=True, check=True, timeout=FFPROBE_TIMEOUT_SECONDS
            )
            v_codec = ""
            v_width = 0
            v_height = 0
            v_pix_fmt = ""
            try:
                probe_data = json.loads(v_probe.stdout)
                streams = probe_data.get("streams", [])
                if streams:
                    v_codec = streams[0].get("codec_name", "") or ""
                    v_width = int(streams[0].get("width", 0) or 0)
                    v_height = int(streams[0].get("height", 0) or 0)
                    v_pix_fmt = streams[0].get("pix_fmt", "") or ""
            except (json.JSONDecodeError, ValueError, TypeError):
                v_codec = v_probe.stdout.strip()

            a_probe = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1", str(original_file_path)],
                capture_output=True, text=True, check=False, timeout=FFPROBE_TIMEOUT_SECONDS
            )
            a_codec = a_probe.stdout.strip()

            # 4. Formulate the ffmpeg command.
            transcode_preset = settings.VIDEO_TRANSCODE_PRESET
            transcode_threads = str(settings.VIDEO_TRANSCODE_THREADS)
            max_width = settings.VIDEO_TRANSCODE_MAX_WIDTH
            max_height = settings.VIDEO_TRANSCODE_MAX_HEIGHT
            scale_filter = (
                f"scale='min({max_width},iw)':min'({max_height},ih)':force_original_aspect_ratio=decrease,"
                f"scale=trunc(iw/2)*2:trunc(ih/2)*2"
            )

            playlist_name = "playlist.m3u8"
            # Bound filter graph threads, input decoder threads, and output encoder threads
            ffmpeg_cmd = [
                "nice", "-n", "19",
                "ffmpeg",
                "-filter_threads", transcode_threads,
                "-threads", transcode_threads,
                "-i", str(original_file_path),
                "-threads", transcode_threads,
            ]

            # Video stream handling: only copy if already web-standard H.264, 8-bit YUV 4:2:0, and within bounds
            can_copy_video = (
                v_codec == 'h264'
                and v_pix_fmt == 'yuv420p'
                and 0 < v_width <= max_width
                and 0 < v_height <= max_height
            )

            if can_copy_video:
                ffmpeg_cmd += ["-vcodec", "copy"]
            else:
                ffmpeg_cmd += [
                    "-vcodec", "libx264",
                    "-preset", transcode_preset,
                    "-pix_fmt", "yuv420p",
                    "-vf", scale_filter,
                ]

            # Audio stream handling
            if a_codec in ('aac', 'mp3', ''):
                ffmpeg_cmd += ["-acodec", "copy"]
            else:
                ffmpeg_cmd += ["-acodec", "aac"]

            # HLS segmenting options
            ffmpeg_cmd += [
                "-start_number", "0",
                "-hls_time", "10",
                "-hls_list_size", "0",
                "-f", "hls",
                str(temp_dir_path / playlist_name)
            ]

            subprocess.run(ffmpeg_cmd, check=True, timeout=900)  # 15 min timeout max for video encoding

            # If duration could not be extracted before transcoding (e.g. browser WebM),
            # calculate exact duration from the generated HLS playlist.
            if duration <= 0:
                duration = _calculate_playlist_duration(temp_dir_path / playlist_name)

            # 5. Save output HLS files (.m3u8 and .ts) to local file server
            base_path, _ = os.path.splitext(version.original_storage_key)
            hls_prefix = f"{base_path}_hls"

            # Scan the temporary directory for generated HLS files
            for file_path in temp_dir_path.iterdir():
                if not file_path.is_file():
                    continue
                if file_path.name == original_file_name:
                    continue  # skip input file
                
                # The output file storage key
                # TODO(refactor): Migrate to fileserver_client.upload_file(storage_key, f_in) in a separate chore PR
                storage_key = f"{hls_prefix}/{file_path.name}"
                upload_url = fileserver_client.generate_upload_url(storage_key)
                
                with open(file_path, 'rb') as f_in:
                    upload_response = requests.put(upload_url, data=f_in, timeout=INTERNAL_FILESERVER_TIMEOUT)
                    upload_response.raise_for_status()

            # 6. Update database record
            version.refresh_from_db(fields=['is_primary'])
            version.storage_key = f"{hls_prefix}/{playlist_name}"
            version.length = duration
            version.render_status = DocumentVersion.RENDER_READY
            version.render_error = ''
            version.save(update_fields=['storage_key', 'length', 'render_status', 'render_error', 'updated_at'])

            if version.is_primary:
                document.storage_key = version.storage_key
                document.status = 'ready'
                document.status_message = ''
                document.save(update_fields=['storage_key', 'status', 'status_message', 'updated_at'])

    except Exception as e:
        logger.error(f"Error processing video version {version_id}: {e}")
        try:
            version.render_status = DocumentVersion.RENDER_FAILED
            version.render_error = str(e)[:1000]
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
        except Exception:
            pass


@shared_task
def transcode_heic_image_task(version_id):
    """Transcodes a HEIC/HEIF image into a web-safe JPEG preview asset."""
    uploaded_page_key: str | None = None
    organization_id = None
    try:
        version = DocumentVersion.objects.select_related('document').get(id=version_id)
        document = version.document
        organization_id = document.organization_id

        if version.has_pages:
            version.render_status = DocumentVersion.RENDER_READY
            version.render_error = ''
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
            return

        version.render_status = DocumentVersion.RENDER_PROCESSING
        version.render_error = ''
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])

        # 1. Download original HEIC file
        download_url = fileserver_client.generate_download_url(version.original_storage_key)
        response = requests.get(download_url, timeout=(10, 120))
        response.raise_for_status()

        # 2. Decode and normalize
        with ExitStack() as stack, BytesIO() as buffer:
            raw_img = stack.enter_context(Image.open(BytesIO(response.content)))
            img = ImageOps.exif_transpose(raw_img)
            if img is not raw_img:
                stack.callback(img.close)

            # Convert palette/transparency to RGB for JPEG
            if img.mode in ('RGBA', 'LA', 'P'):
                rgb_img = Image.new('RGB', img.size, (255, 255, 255))
                stack.callback(rgb_img.close)
                rgb_img.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
                img = rgb_img
            elif img.mode != 'RGB':
                img = img.convert('RGB')
                stack.callback(img.close)

            # Mandatory 2560px downsampling guard (OOM and load time protection)
            max_dimension = 2560
            if img.width > max_dimension or img.height > max_dimension:
                img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)

            # 3. Export to JPEG buffer
            img.save(buffer, format='JPEG', quality=88, optimize=True)
            img_width, img_height = img.width, img.height
            jpeg_payload = buffer.getvalue()

        # 4. Upload preview asset (using tasks.py storage key naming convention)
        pages_dir = get_pages_dir_storage_key(version.original_storage_key)
        page_storage_key = f"{pages_dir}/page_1.jpg"
        fileserver_client.upload_file(page_storage_key, jpeg_payload, content_type='image/jpeg')
        uploaded_page_key = page_storage_key

        # 5. Persist DocumentPage and update version atomically
        # Acquire Document lock before updating DocumentVersion to match the lock order
        # used by promote_document_version and create_new_document_version.
        doc_deleted = False
        old_page_keys: list[str] = []
        with transaction.atomic():
            locked_doc = Document.objects.select_for_update().filter(pk=document.pk).first()
            if locked_doc is None:
                doc_deleted = True
            else:
                old_page_keys = list(version.pages.values_list('storage_key', flat=True))
                version.pages.all().delete()
                DocumentPage.objects.create(
                    document_version=version,
                    page_number=1,
                    storage_key=page_storage_key,
                    metadata={"width": img_width, "height": img_height},
                    page_links={"links": []},
                )

                version.refresh_from_db(fields=['is_primary'])
                version.num_pages = 1
                version.has_pages = True
                version.render_status = DocumentVersion.RENDER_READY
                version.render_error = ''
                version.save(update_fields=['num_pages', 'has_pages', 'render_status', 'render_error', 'updated_at'])

                if version.is_primary:
                    locked_doc.num_pages = 1
                    locked_doc.status = 'ready'
                    locked_doc.status_message = ''
                    locked_doc.save(update_fields=['num_pages', 'status', 'status_message', 'updated_at'])

        if doc_deleted:
            _cleanup_unreferenced_page_keys([page_storage_key], organization_id)
            return

        uploaded_page_key = None
        _cleanup_unreferenced_page_keys(old_page_keys, organization_id, keep_keys={pages_dir})

    except Exception as e:
        logger.exception(f"Failed to transcode HEIC version {version_id}: {e}")
        if uploaded_page_key and organization_id is not None:
            _cleanup_unreferenced_page_keys([uploaded_page_key], organization_id)
        try:
            version = DocumentVersion.objects.get(id=version_id)
            version.render_status = DocumentVersion.RENDER_FAILED
            version.render_error = f"Failed to transcode HEIC image: {str(e)}"
            version.save(update_fields=['render_status', 'render_error', 'updated_at'])
        except Exception:
            pass


@shared_task
def purge_expired_trash_documents_task():
    """
    Daily Celery task to permanently purge soft-deleted items that have been
    in the trash for more than 30 days.
    """
    # Inline import required here to prevent circular import loop with documents.services
    from .services import delete_document_and_files, delete_folder_and_contents

    threshold = timezone.now() - timedelta(days=30)

    expired_folders = Folder.objects.deleted().filter(
        deleted_at__lt=threshold
    ).filter(
        Q(parent__isnull=True) | Q(parent__deleted_at__isnull=True)
    )
    for folder in list(expired_folders):
        try:
            delete_folder_and_contents(folder)
        except Exception as e:
            logger.error(f"Failed to auto-purge expired folder {folder.id}: {e}")

    expired_docs = Document.objects.deleted().filter(
        deleted_at__lt=threshold
    ).filter(
        Q(folder__isnull=True) | Q(folder__deleted_at__isnull=True)
    )
    for doc in list(expired_docs):
        try:
            delete_document_and_files(doc)
        except Exception as e:
            logger.error(f"Failed to auto-purge expired document {doc.id}: {e}")


@shared_task
def generate_spreadsheet_preview_task(version_id):
    """
    A Celery task to parse an uploaded spreadsheet file (.xlsx, .csv),
    convert it to a sanitized, multi-sheet JSON structure, and save it to storage.
    """
    try:
        version = DocumentVersion.objects.select_related('document').get(id=version_id)
        document = version.document
    except DocumentVersion.DoesNotExist:
        return

    try:
        # Check if already generated
        if (
            version.storage_key
            and version.storage_key.endswith('_spreadsheet.json')
            and version.render_status == DocumentVersion.RENDER_READY
        ):
            return

        version.render_status = DocumentVersion.RENDER_PROCESSING
        version.render_error = ''
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])

        with tempfile.TemporaryDirectory() as temp_dir:
            temp_dir_path = Path(temp_dir)
            original_file_name = Path(version.original_storage_key).name
            original_file_path = temp_dir_path / original_file_name

            # 1. Download original file from storage
            download_url = fileserver_client.generate_download_url(version.original_storage_key)
            response = requests.get(download_url, stream=True, timeout=(5, 60))
            try:
                response.raise_for_status()
                with open(original_file_path, 'wb') as f_out:
                    for chunk in response.iter_content(chunk_size=8192):
                        f_out.write(chunk)
            finally:
                response.close()

            # 2. Check for password-protected OOXML before parsing or converting
            if _is_encrypted_ooxml_file(original_file_path):
                if _mark_version_password_protected(version, document, PASSWORD_PROTECTED_OFFICE_ERROR):
                    logger.info(
                        f"Skipping spreadsheet preview for password-protected document {document.id} (version {version.id})."
                    )
                return

            # 3. Parse into preview JSON
            from .spreadsheet_utils import parse_xlsx_to_preview_data, parse_csv_to_preview_data
            ext = original_file_path.suffix.lower()
            doc_name = document.name if document else original_file_name

            if version.content_type == 'text/csv' or ext == '.csv':
                preview_data = parse_csv_to_preview_data(str(original_file_path), doc_name)
            elif ext == '.xls' or version.content_type == 'application/vnd.ms-excel':
                # Convert legacy .xls to modern .xlsx using headless LibreOffice in an isolated directory
                conv_dir = temp_dir_path / "converted"
                conv_dir.mkdir(parents=True, exist_ok=True)
                profile_dir = temp_dir_path / "lo_profile"
                profile_dir.mkdir(parents=True, exist_ok=True)
                try:
                    subprocess.run(
                        [
                            "libreoffice",
                            f"-env:UserInstallation={profile_dir.as_uri()}",
                            "--headless",
                            "--convert-to", "xlsx",
                            "--outdir", str(conv_dir),
                            str(original_file_path),
                        ],
                        check=True, timeout=120, capture_output=True, text=True
                    )
                except subprocess.CalledProcessError as proc_err:
                    # Step 2 only detects modern encrypted .xlsx; legacy encrypted .xls
                    # reaches LibreOffice, so check stderr as a best-effort fallback.
                    err_msg = proc_err.stderr.strip() if proc_err.stderr else str(proc_err)
                    if _is_password_protected_libreoffice_error(err_msg, original_file_path):
                        if _mark_version_password_protected(version, document, PASSWORD_PROTECTED_OFFICE_ERROR):
                            logger.warning(
                                f"Skipping spreadsheet preview for password-protected document {document.id} "
                                f"(version {version.id}): {err_msg[:300]}"
                            )
                        return
                    logger.error(f"LibreOffice conversion failed for version {version_id}: {err_msg}")
                    raise RuntimeError(f"LibreOffice conversion failed: {err_msg}") from proc_err
                converted_xlsx = conv_dir / f"{original_file_path.stem}.xlsx"
                if not converted_xlsx.exists():
                    xlsx_matches = list(conv_dir.glob("*.xlsx"))
                    if xlsx_matches:
                        converted_xlsx = xlsx_matches[0]
                    else:
                        raise FileNotFoundError(f"LibreOffice failed to convert {original_file_name} to XLSX.")
                preview_data = parse_xlsx_to_preview_data(str(converted_xlsx), doc_name)
            else:
                preview_data = parse_xlsx_to_preview_data(str(original_file_path), doc_name)

            json_bytes = json.dumps(preview_data, separators=(',', ':')).encode('utf-8')

            # 3. Upload JSON to storage
            base_path, _ = os.path.splitext(version.original_storage_key)
            new_storage_key = f"{base_path}_spreadsheet.json"

            upload_url = fileserver_client.generate_upload_url(new_storage_key)
            upload_response = requests.put(upload_url, data=json_bytes, timeout=(5, 60))
            upload_response.raise_for_status()

            # 4. Finalize metadata and status
            sheet_count = len(preview_data.get('sheets', []))
            version.refresh_from_db(fields=['is_primary'])
            version.storage_key = new_storage_key
            version.type = 'spreadsheet'
            version.content_type = 'application/json'
            version.num_pages = sheet_count
            version.has_pages = False
            version.render_status = DocumentVersion.RENDER_READY
            version.render_error = ''
            version.save(update_fields=[
                'storage_key', 'type', 'content_type', 'num_pages', 'has_pages',
                'render_status', 'render_error', 'updated_at'
            ])

            if version.is_primary:
                document.type = 'spreadsheet'
                document.num_pages = sheet_count
                document.status = 'ready'
                document.status_message = ''
                document.save(update_fields=['type', 'num_pages', 'status', 'status_message', 'updated_at'])

    except Exception as e:
        version.render_status = DocumentVersion.RENDER_FAILED
        version.render_error = str(e)[:1000]
        version.save(update_fields=['render_status', 'render_error', 'updated_at'])
        logger.error(f"Error processing spreadsheet version {version_id}: {e}")


