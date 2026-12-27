from io import BytesIO
import json
import logging
import subprocess
import tempfile as real_tempfile
import shutil
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest
from pdf2image.exceptions import PDFPageCountError
from pypdf import PdfWriter
from pypdf.generic import FloatObject, NameObject
from django.conf import settings
from django.test import override_settings

from django.core.management import call_command

from documents.models import Document, DocumentVersion, DocumentPage
from documents.pdf_utils import extract_text_layout_for_pdf
from documents.renderers import normalize_content_type
from documents.services import promote_document_version
from documents.tasks import (
    FFPROBE_TIMEOUT_SECONDS,
    INTERNAL_FILESERVER_TIMEOUT,
    PDF_PREVIEW_MAX_DIMENSION,
    PDF_PREVIEW_PAGE_TIMEOUT,
    PDF_PREVIEW_RENDER_DPI,
    _extract_video_duration,
    convert_office_to_pdf_task,
    generate_pdf_pages_task,
    generate_video_stream_task,
    _is_encrypted_ooxml_file,
    _iter_pdf_page_images,
    _resolve_pdf_object,
)
from documents.views import prepare_pages_data


@pytest.mark.django_db
class TestGeneratePdfPagesTask:
    @staticmethod
    def _mock_render_page(content_by_page=None, empty_pages=None):
        """Return a convert_from_path side_effect writing JPEG bytes into output_folder."""
        empty_pages = set(empty_pages or ())

        def _render(pdf_path, dpi, fmt, first_page, last_page, output_folder, paths_only, timeout=None, size=None):
            assert dpi == PDF_PREVIEW_RENDER_DPI
            assert fmt == 'jpeg'
            assert paths_only is True
            assert timeout == PDF_PREVIEW_PAGE_TIMEOUT
            if first_page in empty_pages:
                return []
            data = (
                content_by_page[first_page]
                if content_by_page is not None
                else f"img{first_page}".encode()
            )
            img_path = Path(output_folder) / f"page_{first_page}.jpg"
            img_path.write_bytes(data)
            return [str(img_path)]

        return _render

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    def test_task_processes_pdf_and_updates_db(self, mock_convert, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_pdfinfo, user):
        # Setup test-specific data
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="test.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/original.pdf",
            storage_key="path/to/original.pdf",
            is_primary=True,
        )
        sample_pdf_bytes = b"dummy-pdf-content"

        # Configure mocks
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = sample_pdf_bytes
        mock_requests_get.return_value = mock_get_response
        mock_convert.side_effect = self._mock_render_page()
        mock_pdfinfo.return_value = {'Pages': 2}
        mock_fs_upload_url.side_effect = ["/upload/page1", "/upload/page2"]
        mock_put_response = MagicMock()
        mock_put_response.raise_for_status.return_value = None
        mock_requests_put.return_value = mock_put_response

        # Call the task function directly with the version ID
        generate_pdf_pages_task(version.id)

        # 1. Assert that file server download was called
        mock_fs_download_url.assert_called_once_with(version.storage_key)
        mock_requests_get.assert_called_once()

        # 2. Assert that each page was rendered on its own with paths_only=True
        assert mock_convert.call_count == 2
        temp_folders = set()
        for page_num, call in enumerate(mock_convert.call_args_list, start=1):
            temp_folders.add(call.kwargs['output_folder'])
            assert call.kwargs['fmt'] == 'jpeg'
            assert call.kwargs['first_page'] == page_num
            assert call.kwargs['last_page'] == page_num
            assert call.kwargs['paths_only'] is True
        assert len(temp_folders) == 1
        assert not Path(next(iter(temp_folders))).exists()

        # 3. Assert that file server upload was called with raw JPEG bytes for each page
        assert mock_fs_upload_url.call_count == 2
        assert mock_requests_put.call_count == 2
        assert mock_requests_put.call_args_list[0].kwargs['data'] == b'img1'
        assert mock_requests_put.call_args_list[1].kwargs['data'] == b'img2'

        # 4. Assert that two DocumentPage objects were created
        assert DocumentPage.objects.count() == 2
        assert DocumentPage.objects.filter(document_version=version, page_number=1).exists()
        assert DocumentPage.objects.filter(document_version=version, page_number=2).exists()
        page1 = DocumentPage.objects.get(document_version=version, page_number=1)
        assert page1.page_links == {"links": []}

        # 5. Refresh model instances from DB to check updated fields
        document.refresh_from_db()
        version.refresh_from_db()

        # 6. Verify the Document status is updated to 'ready'
        assert document.status == 'ready'

        # 7. Verify the DocumentVersion metadata is updated
        assert version.num_pages == 2
        assert version.has_pages
        assert version.render_status == DocumentVersion.RENDER_READY
        assert version.render_error == ''

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    def test_task_does_not_restore_stale_version_as_primary(
        self,
        mock_convert,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_pdfinfo,
        user,
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="versioned.pdf",
            status='ready',
            storage_key="path/to/current.pdf",
            num_pages=7,
            status_message="Current version is ready.",
        )
        stale_version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/stale.pdf",
            storage_key="path/to/stale.pdf",
            is_primary=False,
            render_status=DocumentVersion.RENDER_PROCESSING,
        )
        current_version = DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="path/to/current.pdf",
            storage_key="path/to/current.pdf",
            is_primary=True,
            num_pages=7,
        )

        sample_pdf_bytes = b"dummy-pdf-content"
        mock_convert.side_effect = self._mock_render_page()
        mock_pdfinfo.return_value = {'Pages': 1}
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = sample_pdf_bytes
        mock_requests_get.return_value = mock_get_response
        mock_fs_upload_url.return_value = "/upload/page1"
        mock_put_response = MagicMock()
        mock_put_response.raise_for_status.return_value = None
        mock_requests_put.return_value = mock_put_response

        generate_pdf_pages_task(stale_version.id)

        document.refresh_from_db()
        stale_version.refresh_from_db()
        current_version.refresh_from_db()

        assert stale_version.is_primary is False
        assert stale_version.has_pages is True
        assert stale_version.render_status == DocumentVersion.RENDER_READY
        assert current_version.is_primary is True
        assert document.storage_key == "path/to/current.pdf"
        assert document.num_pages == 7
        assert document.status_message == "Current version is ready."

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @override_settings(MAX_PREVIEW_PAGES=10)
    def test_task_skips_large_pdf(self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user):
        # Setup test-specific data
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="large_doc.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/large.pdf",
            storage_key="path/to/large.pdf",
            is_primary=True,
        )
        
        # Configure mocks
        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"large-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 11} # Exceeds MAX_PREVIEW_PAGES

        # Call the task function
        generate_pdf_pages_task(version.id)

        # 1. Assert file was fetched to check page count
        mock_fs_download.assert_called_once_with(version.storage_key)
        mock_requests_get.assert_called_once()
        mock_pdfinfo.assert_called_once()

        # 2. Assert that expensive conversion was NOT called
        mock_convert.assert_not_called()

        # 3. Refresh models from DB to check fields
        document.refresh_from_db()
        version.refresh_from_db()

        # 4. Verify Document/Version fields preserve file access and fail only render state
        assert document.status == 'ready'
        assert document.download_only is False
        assert document.num_pages == 11
        assert document.status_message == "Document has too many pages to generate a preview."
        assert version.num_pages == 11
        assert version.has_pages is False
        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error == "Document has too many pages to generate a preview."

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @override_settings(MAX_PREVIEW_PAGES=10)
    def test_task_does_not_update_document_when_stale_version_exceeds_page_limit(
        self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="versioned-large.pdf",
            status='ready',
            storage_key="path/to/current.pdf",
            num_pages=7,
            status_message="Current version is ready.",
        )
        stale_version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/stale.pdf",
            storage_key="path/to/stale.pdf",
            is_primary=False,
            render_status=DocumentVersion.RENDER_PROCESSING,
        )
        current_version = DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="path/to/current.pdf",
            storage_key="path/to/current.pdf",
            is_primary=True,
            num_pages=7,
        )

        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"large-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 11}

        generate_pdf_pages_task(stale_version.id)

        document.refresh_from_db()
        stale_version.refresh_from_db()
        current_version.refresh_from_db()

        mock_convert.assert_not_called()
        assert stale_version.is_primary is False
        assert stale_version.num_pages == 11
        assert stale_version.render_status == DocumentVersion.RENDER_FAILED
        assert current_version.is_primary is True
        assert document.storage_key == "path/to/current.pdf"
        assert document.num_pages == 7
        assert document.status_message == "Current version is ready."

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_task_handles_password_protected_pdf_gracefully(
        self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user, caplog
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="encrypted.pdf",
            status='processing',
            storage_key="path/to/previous.pdf",
            num_pages=10,
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="path/to/encrypted.pdf",
            storage_key="path/to/encrypted.pdf",
            is_primary=True,
        )

        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"encrypted-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.side_effect = PDFPageCountError(
            "Unable to get page count.\nCommand Line Error: Incorrect password"
        )

        with caplog.at_level(logging.INFO, logger='tasks'):
            generate_pdf_pages_task(version.id)

        mock_convert.assert_not_called()
        document.refresh_from_db()
        version.refresh_from_db()

        assert version.has_pages is False
        assert version.num_pages is None
        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error == "Password-protected PDFs cannot be previewed."
        assert document.status == 'ready'
        assert document.num_pages is None
        assert document.storage_key == "path/to/encrypted.pdf"
        assert document.status_message == "Password-protected PDFs cannot be previewed."

        error_records = [r for r in caplog.records if r.levelno >= logging.ERROR]
        assert error_records == []
        info_records = [r for r in caplog.records if r.levelno == logging.INFO]
        assert any("password-protected" in r.getMessage().lower() for r in info_records)

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_task_detects_password_protected_pdf_via_pypdf_fallback(
        self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user, caplog
    ):
        writer = PdfWriter()
        writer.add_blank_page(width=200, height=200)
        writer.encrypt("secret-password")
        encrypted_buffer = BytesIO()
        writer.write(encrypted_buffer)

        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="encrypted-fallback.pdf",
            status='processing',
            storage_key="path/to/encrypted-fallback.pdf",
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/encrypted-fallback.pdf",
            storage_key="path/to/encrypted-fallback.pdf",
            is_primary=True,
        )

        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = encrypted_buffer.getvalue()
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.side_effect = PDFPageCountError(
            "Unable to get page count. Localized or changed Poppler message"
        )

        with caplog.at_level(logging.INFO, logger='tasks'):
            generate_pdf_pages_task(version.id)

        mock_convert.assert_not_called()
        document.refresh_from_db()
        version.refresh_from_db()

        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error == "Password-protected PDFs cannot be previewed."
        assert document.status == 'ready'
        assert document.status_message == "Password-protected PDFs cannot be previewed."
        assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_task_does_not_update_document_when_stale_version_is_password_protected(
        self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="versioned-encrypted.pdf",
            status='ready',
            storage_key="path/to/current.pdf",
            num_pages=5,
            status_message="Current version is ready.",
        )
        stale_version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/stale-encrypted.pdf",
            storage_key="path/to/stale-encrypted.pdf",
            is_primary=False,
            render_status=DocumentVersion.RENDER_PROCESSING,
        )
        DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="path/to/current.pdf",
            storage_key="path/to/current.pdf",
            is_primary=True,
            num_pages=5,
        )

        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"encrypted-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.side_effect = PDFPageCountError(
            "Unable to get page count. Command Line Error: Incorrect password"
        )

        generate_pdf_pages_task(stale_version.id)

        mock_convert.assert_not_called()
        document.refresh_from_db()
        stale_version.refresh_from_db()

        assert stale_version.render_status == DocumentVersion.RENDER_FAILED
        assert stale_version.render_error == "Password-protected PDFs cannot be previewed."
        assert document.status == 'ready'
        assert document.num_pages == 5
        assert document.status_message == "Current version is ready."

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_task_logs_error_for_non_password_pdf_page_count_error(
        self, mock_fs_download, mock_requests_get, mock_convert, mock_pdfinfo, user, caplog
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="corrupted.pdf",
            status='processing',
            storage_key="path/to/corrupted.pdf",
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/corrupted.pdf",
            storage_key="path/to/corrupted.pdf",
            is_primary=True,
        )

        mock_fs_download.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"corrupted-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.side_effect = PDFPageCountError(
            "Unable to get page count. Syntax Error: Document stream is empty"
        )

        with caplog.at_level(logging.ERROR, logger='tasks'):
            generate_pdf_pages_task(version.id)

        mock_convert.assert_not_called()
        version.refresh_from_db()

        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert "Syntax Error: Document stream is empty" in version.render_error
        assert any(r.levelno >= logging.ERROR for r in caplog.records)

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.PdfReader')
    def test_task_extracts_links_successfully(
        self,
        mock_pdf_reader_class,
        mock_convert,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_pdfinfo,
        user,
    ):
        """Test that generate_pdf_pages_task extracts links from PDF annotations and stores them."""
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="test_links.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/original.pdf",
            storage_key="path/to/original.pdf",
            is_primary=True,
        )

        # 1. Mock Poppler conversion (1 page)
        mock_convert.side_effect = self._mock_render_page()
        mock_pdfinfo.return_value = {'Pages': 1}

        # 2. Mock pypdf PdfReader
        mock_reader = MagicMock()
        mock_pdf_reader_class.return_value = mock_reader

        class MockPdfObject(dict):
            def get_object(self):
                return self

        class MockPage(dict):
            def __init__(self, width, height, annots):
                super().__init__()
                self.mediabox = MagicMock()
                self.mediabox.width = width
                self.mediabox.height = height
                if annots:
                    self["/Annots"] = annots

        # Mock Annotation structure
        action = MockPdfObject({
            "/S": "/URI",
            "/URI": "https://example.com/target"
        })
        
        obj = MockPdfObject({
            "/Subtype": "/Link",
            "/A": action,
            "/Rect": [120.0, 120.0, 60.0, 80.0]  # Reversed coordinates (x1 > x2, y1 > y2) to test normalization
        })
        
        annot = MockPdfObject()
        annot.get_object = lambda: obj

        # Create the mock page
        mock_page = MockPage(600, 800, [annot])
        mock_reader.pages = [mock_page]

        # Configure network mocks
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"fake-pdf"
        mock_requests_get.return_value = mock_get_response
        mock_fs_upload_url.return_value = "/upload/page1"
        mock_requests_put.return_value = MagicMock()

        # Run task
        generate_pdf_pages_task(version.id)

        # Assert DocumentPage was created and has correct page_links mapping
        assert DocumentPage.objects.filter(document_version=version, page_number=1).exists()
        page = DocumentPage.objects.get(document_version=version, page_number=1)
        
        expected_links = {
            "links": [
                {
                    "url": "https://example.com/target",
                    "bbox": {
                        "left": (60.0 / 600.0) * 100,  # 10.0%
                        "top": ((800.0 - 120.0) / 800.0) * 100,  # 85.0%
                        "width": ((120.0 - 60.0) / 600.0) * 100,  # 10.0%
                        "height": ((120.0 - 80.0) / 800.0) * 100  # 5.0%
                    }
                }
            ]
        }
        assert page.page_links == expected_links

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.PdfReader')
    def test_task_extracts_links_with_indirect_objects(
        self,
        mock_pdf_reader_class,
        mock_convert,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_pdfinfo,
        user,
    ):
        """Test that generate_pdf_pages_task resolves nested indirect objects and byte strings in PDF annotations."""
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="test_indirect_links.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/original.pdf",
            storage_key="path/to/original.pdf",
            is_primary=True,
        )

        mock_convert.side_effect = self._mock_render_page()
        mock_pdfinfo.return_value = {'Pages': 1}

        mock_reader = MagicMock()
        mock_pdf_reader_class.return_value = mock_reader

        class MockPdfObject(dict):
            def get_object(self):
                return self

        # Mock nested indirect objects
        class MockIndirectObject:
            def __init__(self, target):
                self.target = target
            def get_object(self):
                return self.target

        class MockPage(dict):
            def __init__(self, width, height, annots):
                super().__init__()
                self.mediabox = MagicMock()
                self.mediabox.width = width
                self.mediabox.height = height
                if annots:
                    self["/Annots"] = annots

        # The URI is a byte string inside an indirect object
        uri_bytes_indirect = MockIndirectObject(b"https://example.com/indirect-target")
        action = MockPdfObject({
            "/S": "/URI",
            "/URI": uri_bytes_indirect
        })
        
        # Coordinates are indirect objects
        rect = [
            MockIndirectObject(120.0),
            MockIndirectObject(120.0),
            MockIndirectObject(60.0),
            MockIndirectObject(80.0)
        ]

        obj = MockPdfObject({
            "/Subtype": "/Link",
            "/A": action,
            "/Rect": rect
        })
        
        annot = MockIndirectObject(obj)

        mock_page = MockPage(600, 800, [annot])
        mock_reader.pages = [mock_page]

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.content = b"fake-pdf"
        mock_requests_get.return_value = mock_get_response
        mock_fs_upload_url.return_value = "/upload/page1"
        mock_requests_put.return_value = MagicMock()

        # Run task - this must execute without raising TypeError
        generate_pdf_pages_task(version.id)

        # Assert page was created with resolved links
        page = DocumentPage.objects.get(document_version=version, page_number=1)
        expected_links = {
            "links": [
                {
                    "url": "https://example.com/indirect-target",
                    "bbox": {
                        "left": (60.0 / 600.0) * 100,
                        "top": ((800.0 - 120.0) / 800.0) * 100,
                        "width": ((120.0 - 60.0) / 600.0) * 100,
                        "height": ((120.0 - 80.0) / 800.0) * 100
                    }
                }
            ]
        }
        assert page.page_links == expected_links

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    def test_task_renders_and_uploads_one_page_at_a_time(self, mock_convert, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_pdfinfo, user):
        """
        Rendering all pages in one call keeps every page image in memory at once
        (~16 MB per A4 page at 200 dpi), so long documents get the worker OOM-killed.
        Each page must be rendered and uploaded before the next one is rendered.
        """
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="long.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/long.pdf",
            storage_key="path/to/long.pdf",
            is_primary=True,
        )
        sample_pdf_bytes = b"dummy-pdf-content"
        events = []

        def render_page(pdf_path, dpi, fmt, first_page, last_page, output_folder, paths_only, timeout=None, size=None):
            assert dpi == PDF_PREVIEW_RENDER_DPI
            assert fmt == 'jpeg'
            assert paths_only is True
            assert timeout == PDF_PREVIEW_PAGE_TIMEOUT
            assert Path(pdf_path).read_bytes() == sample_pdf_bytes
            if first_page > 1:
                # Previous page file must already be deleted after upload
                assert not (Path(output_folder) / f"page_{first_page - 1}.jpg").exists()
            events.append(('render', first_page))
            img_path = Path(output_folder) / f"page_{first_page}.jpg"
            img_path.write_bytes(f'img{first_page}'.encode())
            return [str(img_path)]

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.content = sample_pdf_bytes
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 3}
        mock_convert.side_effect = render_page
        mock_fs_upload_url.side_effect = lambda key: f"/upload/{key}"
        mock_requests_put.side_effect = lambda url, data, **kwargs: events.append(('upload', data)) or MagicMock()

        generate_pdf_pages_task(version.id)

        assert events == [
            ('render', 1), ('upload', b'img1'),
            ('render', 2), ('upload', b'img2'),
            ('render', 3), ('upload', b'img3'),
        ]
        assert list(
            DocumentPage.objects.filter(document_version=version).order_by('page_number').values_list('page_number', flat=True)
        ) == [1, 2, 3]
        assert list(
            DocumentPage.objects.filter(document_version=version).order_by('page_number').values_list('storage_key', flat=True)
        ) == [
            "path/to/long_pages/page_1.jpg",
            "path/to/long_pages/page_2.jpg",
            "path/to/long_pages/page_3.jpg",
        ]
        version.refresh_from_db()
        assert version.num_pages == 3
        assert version.render_status == DocumentVersion.RENDER_READY

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.fileserver_client.delete_file')
    def test_task_marks_version_failed_when_a_page_renders_empty(self, mock_delete_file, mock_convert, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_pdfinfo, user):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="broken.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/broken.pdf",
            storage_key="path/to/broken.pdf",
            is_primary=True,
        )
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.content = b"dummy-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 2}
        mock_convert.side_effect = self._mock_render_page(empty_pages={2})
        mock_fs_upload_url.return_value = "/upload/page"
        mock_requests_put.return_value = MagicMock()

        generate_pdf_pages_task(version.id)

        version.refresh_from_db()
        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert "page 2" in version.render_error
        assert not version.has_pages
        # Pages from the failed attempt must not be left behind
        assert not DocumentPage.objects.filter(document_version=version).exists()
        mock_delete_file.assert_called_once_with("path/to/broken_pages")

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.fileserver_client.delete_file')
    def test_rerendering_legacy_flat_pages_deletes_old_flat_files_after_commit(
        self, mock_delete_file, mock_convert, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_pdfinfo, user
    ):
        org_id = user.organization.id
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="legacy.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key=f"{org_id}/a1/legacy.pdf",
            storage_key=f"{org_id}/a1/legacy.pdf",
            is_primary=True,
            has_pages=False,
        )
        DocumentPage.objects.create(document_version=version, page_number=1, storage_key=f"{org_id}/a1/legacy_page_1.jpg")
        DocumentPage.objects.create(document_version=version, page_number=2, storage_key=f"{org_id}/a1/legacy_page_2.jpg")

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.content = b"dummy-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 2}
        mock_convert.side_effect = self._mock_render_page()
        mock_fs_upload_url.return_value = "/upload/page"
        mock_requests_put.return_value = MagicMock()

        generate_pdf_pages_task(version.id)

        assert list(
            DocumentPage.objects.filter(document_version=version).order_by('page_number').values_list('storage_key', flat=True)
        ) == [
            f"{org_id}/a1/legacy_pages/page_1.jpg",
            f"{org_id}/a1/legacy_pages/page_2.jpg",
        ]
        deleted_keys = {call.args[0] for call in mock_delete_file.call_args_list}
        assert deleted_keys == {
            f"{org_id}/a1/legacy_page_1.jpg",
            f"{org_id}/a1/legacy_page_2.jpg",
        }
        assert f"{org_id}/a1/legacy_pages" not in deleted_keys

    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.fileserver_client.delete_file')
    def test_failed_rerender_with_legacy_flat_pages_cleans_both_partial_and_legacy_files(
        self, mock_delete_file, mock_convert, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_pdfinfo, user
    ):
        org_id = user.organization.id
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="broken_legacy.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key=f"{org_id}/a1/broken_legacy.pdf",
            storage_key=f"{org_id}/a1/broken_legacy.pdf",
            is_primary=True,
            has_pages=False,
        )
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key=f"{org_id}/a1/broken_legacy_page_1.jpg"
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.content = b"dummy-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 2}
        mock_convert.side_effect = self._mock_render_page(empty_pages={2})
        mock_fs_upload_url.return_value = "/upload/page"
        mock_requests_put.return_value = MagicMock()

        generate_pdf_pages_task(version.id)

        assert not DocumentPage.objects.filter(document_version=version).exists()
        deleted_keys = {call.args[0] for call in mock_delete_file.call_args_list}
        assert deleted_keys == {
            f"{org_id}/a1/broken_legacy_pages",
            f"{org_id}/a1/broken_legacy_page_1.jpg",
        }

    @patch('documents.services.filter_unreferenced_storage_keys', side_effect=RuntimeError("transient db error"))
    @patch('documents.tasks.pdfinfo_from_bytes')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.convert_from_path')
    @patch('documents.tasks.fileserver_client.delete_file')
    def test_rerender_preserves_ready_status_when_cleanup_reference_check_fails(
        self,
        mock_delete_file,
        mock_convert,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_pdfinfo,
        mock_filter_unreferenced,
        user,
    ):
        org_id = user.organization.id
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="legacy_cleanup_err.pdf",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key=f"{org_id}/a1/legacy_cleanup_err.pdf",
            storage_key=f"{org_id}/a1/legacy_cleanup_err.pdf",
            is_primary=True,
            has_pages=False,
        )
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key=f"{org_id}/a1/legacy_cleanup_err_page_1.jpg"
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.content = b"dummy-pdf-content"
        mock_requests_get.return_value = mock_get_response
        mock_pdfinfo.return_value = {'Pages': 1}
        mock_convert.side_effect = self._mock_render_page()
        mock_fs_upload_url.return_value = "/upload/page"
        mock_requests_put.return_value = MagicMock()

        generate_pdf_pages_task(version.id)

        version.refresh_from_db()
        assert version.render_status == DocumentVersion.RENDER_READY
        assert version.has_pages is True
        assert list(
            DocumentPage.objects.filter(document_version=version).values_list('storage_key', flat=True)
        ) == [f"{org_id}/a1/legacy_cleanup_err_pages/page_1.jpg"]
        mock_filter_unreferenced.assert_called_once()
        mock_delete_file.assert_not_called()

    def test_iter_pdf_page_images_streams_real_poppler_jpeg(self):
        """Smoke test verifying real pdftoppm + paths_only produces readable JPEG files and cleans them up."""
        writer = PdfWriter()
        writer.add_blank_page(width=72, height=72)
        pdf_buf = BytesIO()
        writer.write(pdf_buf)

        yielded = []
        for page_num, image_path in _iter_pdf_page_images(pdf_buf.getvalue(), 1):
            assert page_num == 1
            assert isinstance(image_path, Path)
            assert image_path.suffix == ".jpg"
            assert image_path.exists()
            jpeg_bytes = image_path.read_bytes()
            # Valid JPEG SOI header (FF D8 FF)
            assert jpeg_bytes.startswith(b"\xff\xd8\xff")
            yielded.append(image_path)

        assert len(yielded) == 1
        assert not yielded[0].exists()
        assert not yielded[0].parent.exists()


@pytest.mark.django_db
class TestGenerateVideoStreamTask:
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_task(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="test.mp4",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/original.mp4",
            storage_key="path/to/original.mp4",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1", b"chunk2"]
        mock_requests_get.return_value = mock_get_response

        # Mock ffprobe and ffmpeg calls
        mock_probe_duration = MagicMock()
        mock_probe_duration.stdout = "120.5\n"
        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "pix_fmt": "yuv420p"
            }]
        })
        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "aac\n"

        mock_subprocess.side_effect = [
            mock_probe_duration,  # Duration probe
            mock_probe_vcodec,    # Video codec probe
            mock_probe_acodec,    # Audio codec probe
            MagicMock(),          # ffmpeg run
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        # Create a real temp directory for the test duration
        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)

        # Setup mock context manager for TemporaryDirectory
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        # Write dummy files to the temp directory so the task finds and uploads them
        playlist_file = real_dir_path / "playlist.m3u8"
        playlist_file.write_text("#EXTM3U\n")
        chunk_file = real_dir_path / "playlist0.ts"
        chunk_file.write_bytes(b"ts-chunk")

        try:
            # Run task
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        # Assert document status and fields updated
        document.refresh_from_db()
        version.refresh_from_db()

        assert document.status == 'ready'
        assert version.render_status == DocumentVersion.RENDER_READY
        assert version.length == 120
        assert version.storage_key == "path/to/original_hls/playlist.m3u8"

        # Assert ffmpeg command uses stream copying for both streams
        ffmpeg_cmd = mock_subprocess.call_args_list[3][0][0]
        assert "-vcodec" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-vcodec") + 1] == "copy"
        assert "-acodec" in ffmpeg_cmd and ffmpeg_cmd[ffmpeg_cmd.index("-acodec") + 1] == "copy"
        assert "-threads" in ffmpeg_cmd

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_non_h264_optimization(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="clip.mov",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/clip.mov",
            storage_key="path/to/clip.mov",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1"]
        mock_requests_get.return_value = mock_get_response

        # Mock ffprobe and ffmpeg calls: HEVC video, AAC audio
        mock_probe_duration = MagicMock()
        mock_probe_duration.stdout = "30.0\n"
        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "hevc",
                "width": 2560,
                "height": 1440,
                "pix_fmt": "yuv420p10le"
            }]
        })
        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "aac\n"
        mock_ffmpeg_run = MagicMock()

        mock_subprocess.side_effect = [
            mock_probe_duration,
            mock_probe_vcodec,
            mock_probe_acodec,
            mock_ffmpeg_run,
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        (real_dir_path / "playlist.m3u8").write_text("#EXTM3U\n")
        (real_dir_path / "playlist0.ts").write_bytes(b"ts-chunk")

        try:
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        # Inspect the ffmpeg command executed
        assert mock_subprocess.call_count == 4
        ffmpeg_cmd = mock_subprocess.call_args_list[3][0][0]

        # Verify performance & compatibility optimizations are applied
        i_idx = ffmpeg_cmd.index("-i")

        # Global filtergraph threads
        assert "-filter_threads" in ffmpeg_cmd
        ft_idx = ffmpeg_cmd.index("-filter_threads")
        assert ft_idx < i_idx
        assert ffmpeg_cmd[ft_idx + 1] == str(settings.VIDEO_TRANSCODE_THREADS)

        # Pre-input decoder threads and post-input encoder threads
        assert ffmpeg_cmd.count("-threads") == 2
        pre_threads_idx = ffmpeg_cmd.index("-threads")
        assert pre_threads_idx < i_idx
        assert ffmpeg_cmd[pre_threads_idx + 1] == str(settings.VIDEO_TRANSCODE_THREADS)

        post_threads_idx = ffmpeg_cmd.index("-threads", i_idx)
        assert ffmpeg_cmd[post_threads_idx + 1] == str(settings.VIDEO_TRANSCODE_THREADS)

        assert "-preset" in ffmpeg_cmd
        preset_idx = ffmpeg_cmd.index("-preset")
        assert ffmpeg_cmd[preset_idx + 1] == settings.VIDEO_TRANSCODE_PRESET

        assert "-pix_fmt" in ffmpeg_cmd
        pix_fmt_idx = ffmpeg_cmd.index("-pix_fmt")
        assert ffmpeg_cmd[pix_fmt_idx + 1] == "yuv420p"

        assert "-vf" in ffmpeg_cmd

        # When audio is already AAC, it should be copied rather than re-encoded
        acodec_idx = ffmpeg_cmd.index("-acodec")
        assert ffmpeg_cmd[acodec_idx + 1] == "copy"

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_h264_exceeds_bounds_transcodes(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="4k_h264.mp4",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/4k_h264.mp4",
            storage_key="path/to/4k_h264.mp4",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1"]
        mock_requests_get.return_value = mock_get_response

        # Mock ffprobe: 4K H.264 video (3840x2160), exceeds MAX_WIDTH (1920)
        mock_probe_duration = MagicMock()
        mock_probe_duration.stdout = "60.0\n"

        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "h264",
                "width": 3840,
                "height": 2160,
                "pix_fmt": "yuv420p"
            }]
        })

        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "aac\n"
        mock_ffmpeg_run = MagicMock()

        mock_subprocess.side_effect = [
            mock_probe_duration,
            mock_probe_vcodec,
            mock_probe_acodec,
            mock_ffmpeg_run,
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        (real_dir_path / "playlist.m3u8").write_text("#EXTM3U\n")
        (real_dir_path / "playlist0.ts").write_bytes(b"ts-chunk")

        try:
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        # Inspect the ffprobe and ffmpeg commands executed
        assert mock_subprocess.call_count == 4
        v_probe_cmd = mock_subprocess.call_args_list[1][0][0]
        assert any("width" in arg for arg in v_probe_cmd)
        assert any("pix_fmt" in arg for arg in v_probe_cmd)

        ffmpeg_cmd = mock_subprocess.call_args_list[3][0][0]

        # 4K H.264 must NOT be stream copied; it must be transcoded with downscale filter
        assert "-vcodec" in ffmpeg_cmd
        vcodec_idx = ffmpeg_cmd.index("-vcodec")
        assert ffmpeg_cmd[vcodec_idx + 1] == "libx264"
        assert "-vf" in ffmpeg_cmd
        assert "-pix_fmt" in ffmpeg_cmd
        assert ffmpeg_cmd[ffmpeg_cmd.index("-pix_fmt") + 1] == "yuv420p"

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_h264_non_yuv420p_transcodes(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="10bit_h264.mp4",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/10bit_h264.mp4",
            storage_key="path/to/10bit_h264.mp4",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1"]
        mock_requests_get.return_value = mock_get_response

        # Mock ffprobe: 1080p H.264 video with 10-bit High 10 profile (yuv420p10le)
        mock_probe_duration = MagicMock()
        mock_probe_duration.stdout = "60.0\n"

        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "pix_fmt": "yuv420p10le"
            }]
        })

        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "aac\n"
        mock_ffmpeg_run = MagicMock()

        mock_subprocess.side_effect = [
            mock_probe_duration,
            mock_probe_vcodec,
            mock_probe_acodec,
            mock_ffmpeg_run,
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        (real_dir_path / "playlist.m3u8").write_text("#EXTM3U\n")
        (real_dir_path / "playlist0.ts").write_bytes(b"ts-chunk")

        try:
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        # Inspect the ffprobe and ffmpeg commands executed
        assert mock_subprocess.call_count == 4
        ffmpeg_cmd = mock_subprocess.call_args_list[3][0][0]

        # 10-bit H.264 must NOT be stream copied; it must be transcoded to 8-bit yuv420p
        assert "-vcodec" in ffmpeg_cmd
        vcodec_idx = ffmpeg_cmd.index("-vcodec")
        assert ffmpeg_cmd[vcodec_idx + 1] == "libx264"
        assert "-pix_fmt" in ffmpeg_cmd
        assert ffmpeg_cmd[ffmpeg_cmd.index("-pix_fmt") + 1] == "yuv420p"

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_webm_missing_container_duration_fallback_stream(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        """Test that browser MediaRecorder WebM files where format=duration is N/A fall back to stream duration."""
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="recorded_screen.webm",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/recorded_screen.webm",
            storage_key="path/to/recorded_screen.webm",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1"]
        mock_requests_get.return_value = mock_get_response

        # Subprocess mock outputs:
        # 1. Container duration: N/A (simulating browser MediaRecorder)
        mock_container_dur = MagicMock()
        mock_container_dur.stdout = "N/A\n"
        # 2. Stream duration fallback: 42.0
        mock_stream_dur = MagicMock()
        mock_stream_dur.stdout = "42.0\n"
        # 3. Video codec probe
        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "vp8",
                "width": 1280,
                "height": 720,
                "pix_fmt": "yuv420p"
            }]
        })
        # 4. Audio codec probe
        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "opus\n"
        # 5. FFmpeg run
        mock_ffmpeg_run = MagicMock()

        mock_subprocess.side_effect = [
            mock_container_dur,
            mock_stream_dur,
            mock_probe_vcodec,
            mock_probe_acodec,
            mock_ffmpeg_run,
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        playlist_file = real_dir_path / "playlist.m3u8"
        playlist_file.write_text("#EXTM3U\n#EXTINF:42.0,\nplaylist0.ts\n#EXT-X-ENDLIST\n")

        try:
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        document.refresh_from_db()
        version.refresh_from_db()

        assert document.status == 'ready'
        assert version.render_status == DocumentVersion.RENDER_READY
        assert version.length == 42
        assert version.render_error == ''

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    @patch('documents.tasks.tempfile.TemporaryDirectory')
    def test_video_transcoding_webm_missing_all_durations_fallback_playlist(
        self,
        mock_temp_dir,
        mock_fs_download_url,
        mock_requests_get,
        mock_fs_upload_url,
        mock_requests_put,
        mock_subprocess,
        user
    ):
        """Test that browser MediaRecorder WebM files where all probes return N/A calculate duration from generated HLS playlist."""
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="webcam_note.webm",
            type="video",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="path/to/webcam_note.webm",
            storage_key="path/to/webcam_note.webm",
            is_primary=True,
            type="video",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_response = MagicMock()
        mock_get_response.raise_for_status.return_value = None
        mock_get_response.iter_content.return_value = [b"chunk1"]
        mock_requests_get.return_value = mock_get_response

        # Subprocess mock outputs:
        # 1. Container duration: N/A
        mock_container_dur = MagicMock()
        mock_container_dur.stdout = "N/A\n"
        # 2. Stream duration: N/A
        mock_stream_dur = MagicMock()
        mock_stream_dur.stdout = "N/A\n"
        # 3. Video codec probe
        mock_probe_vcodec = MagicMock()
        mock_probe_vcodec.stdout = json.dumps({
            "streams": [{
                "codec_name": "vp9",
                "width": 1920,
                "height": 1080,
                "pix_fmt": "yuv420p"
            }]
        })
        # 4. Audio codec probe
        mock_probe_acodec = MagicMock()
        mock_probe_acodec.stdout = "opus\n"
        # 5. FFmpeg run
        mock_ffmpeg_run = MagicMock()

        mock_subprocess.side_effect = [
            mock_container_dur,
            mock_stream_dur,
            mock_probe_vcodec,
            mock_probe_acodec,
            mock_ffmpeg_run,
        ]

        mock_fs_upload_url.return_value = "/upload/hls-file"
        mock_requests_put.return_value = MagicMock()

        real_dir = real_tempfile.mkdtemp()
        real_dir_path = Path(real_dir)
        mock_context = MagicMock()
        mock_context.__enter__.return_value = real_dir
        mock_temp_dir.return_value = mock_context

        # Generated playlist has 2 segments: 10.0s + 8.5s = 18.5s -> int(18)
        playlist_file = real_dir_path / "playlist.m3u8"
        playlist_file.write_text("#EXTM3U\n#EXTINF:10.000000,\nplaylist0.ts\n#EXTINF:8.500000,\nplaylist1.ts\n#EXT-X-ENDLIST\n")

        try:
            generate_video_stream_task(version.id)
        finally:
            shutil.rmtree(real_dir)

        document.refresh_from_db()
        version.refresh_from_db()

        assert document.status == 'ready'
        assert version.render_status == DocumentVersion.RENDER_READY
        assert version.length == 18
        assert version.render_error == ''


def test_normalize_content_type():
    # Generic or empty types should be guessed from filename
    assert normalize_content_type('', 'video.mov') == 'video/quicktime'
    assert normalize_content_type('application/octet-stream', 'movie.mp4') == 'video/mp4'
    # Existing valid types should be preserved
    assert normalize_content_type('video/mp4', 'movie.mov') == 'video/mp4'
    assert normalize_content_type('application/pdf', 'doc.pdf') == 'application/pdf'


def test_resolve_pdf_object_circular_reference():
    class MockCircularObject:
        def __init__(self, name):
            self.name = name
            self.next_obj = None

        def get_object(self):
            return self.next_obj

    # Create two objects pointing to each other
    obj_a = MockCircularObject("A")
    obj_b = MockCircularObject("B")
    obj_a.next_obj = obj_b
    obj_b.next_obj = obj_a

    # Resolving obj_a should break cycle and return safely
    result = _resolve_pdf_object(obj_a)
    assert result in (obj_a, obj_b)


def test_extract_text_layout_for_pdf_valid_xml():
    sample_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "http://www.w3.org/TR/xhtml1/DTD/xhtml1-transitional.dtd">
    <html xmlns="http://www.w3.org/1999/xhtml">
      <head><title>test</title></head>
      <body>
        <doc>
          <page width="600.0" height="800.0">
            <flow>
              <block xMin="60.0" yMin="80.0" xMax="300.0" yMax="100.0">
                <line xMin="60.0" yMin="80.0" xMax="300.0" yMax="100.0">
                  <word xMin="60.0" yMin="80.0" xMax="120.0" yMax="100.0">Quarterly</word>
                  <word xMin="125.0" yMin="80.0" xMax="200.0" yMax="100.0">Revenue</word>
                  <word xMin="205.0" yMin="80.0" xMax="300.0" yMax="100.0">Summary</word>
                </line>
              </block>
            </flow>
          </page>
        </doc>
      </body>
    </html>
    """
    with patch("documents.pdf_utils._run_pdftotext") as mock_run:
        mock_run.return_value = sample_xml
        result = extract_text_layout_for_pdf(b"dummy_pdf_bytes")

    assert 1 in result
    lines = result[1]["lines"]
    assert len(lines) == 1
    assert lines[0]["text"] == "Quarterly Revenue Summary"
    assert lines[0]["bbox"]["left"] == 10.0  # 60 / 600 * 100
    assert lines[0]["bbox"]["top"] == 10.0   # 80 / 800 * 100
    assert lines[0]["bbox"]["width"] == 40.0 # (300 - 60) / 600 * 100
    assert lines[0]["bbox"]["height"] == 2.5 # (100 - 80) / 800 * 100
    assert lines[0]["font_size_pt"] == 20.0  # 100 - 80


def test_extract_text_layout_for_pdf_inverted_coordinates():
    sample_xml = b"""
    <html xmlns="http://www.w3.org/1999/xhtml">
      <body>
        <doc>
          <page width="500.0" height="1000.0">
            <flow>
              <block>
                <line xMin="250.0" yMin="200.0" xMax="50.0" yMax="100.0">
                  <word>Inverted</word>
                  <word>Line</word>
                </line>
              </block>
            </flow>
          </page>
        </doc>
      </body>
    </html>
    """
    with patch("documents.pdf_utils._run_pdftotext") as mock_run:
        mock_run.return_value = sample_xml
        result = extract_text_layout_for_pdf(b"dummy_pdf_bytes")

    assert 1 in result
    line = result[1]["lines"][0]
    assert line["text"] == "Inverted Line"
    assert line["bbox"]["left"] == 10.0  # min(250, 50) / 500 * 100
    assert line["bbox"]["top"] == 10.0   # min(200, 100) / 1000 * 100
    assert line["bbox"]["width"] == 40.0 # (250 - 50) / 500 * 100
    assert line["bbox"]["height"] == 10.0 # (200 - 100) / 1000 * 100
    assert line["font_size_pt"] == 100.0


def test_extract_text_layout_for_pdf_error_handling():
    # Empty bytes
    assert extract_text_layout_for_pdf(b"") == {}

    # Subprocess/extraction error
    with patch("documents.pdf_utils._run_pdftotext", side_effect=Exception("poppler error")):
        assert extract_text_layout_for_pdf(b"bad_bytes") == {}

    # Corrupt XML
    with patch("documents.pdf_utils._run_pdftotext") as mock_run:
        mock_run.return_value = b"<malformed xml"
        assert extract_text_layout_for_pdf(b"bytes") == {}


def test_run_pdftotext_bounded_output():
    from documents.pdf_utils import _run_pdftotext

    mock_proc = MagicMock()
    mock_proc.poll.side_effect = [None, None, 0]
    mock_proc.returncode = 0

    def mock_popen(args, stdout, stderr, **kwargs):
        stdout.write(b"x" * 2000)
        stdout.flush()
        return mock_proc

    with patch("documents.pdf_utils.tempfile.NamedTemporaryFile"), \
         patch("documents.pdf_utils.subprocess.Popen", side_effect=mock_popen):
        # max_bytes = 1500; total will be 2000 -> exceeds threshold
        result = _run_pdftotext(b"dummy_pdf", max_bytes=1500)
        assert result == b""
        mock_proc.kill.assert_called_once()


def test_run_pdftotext_timeout():
    from documents.pdf_utils import _run_pdftotext

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None

    with patch("documents.pdf_utils.tempfile.NamedTemporaryFile"), \
         patch("documents.pdf_utils.subprocess.Popen", return_value=mock_proc):
        result = _run_pdftotext(b"dummy_pdf", timeout=0.01)
        assert result == b""
        mock_proc.kill.assert_called_once()


@pytest.mark.django_db
def test_prepare_pages_data_watermark_suppression(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_text_watermark.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    page = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="test_page_1.png",
        metadata={
            "custom_meta": "keep_this",
            "text_content": {
                "lines": [
                    {
                        "text": "Confidential internal report",
                        "bbox": {"left": 10, "top": 10, "width": 80, "height": 5},
                        "font_size_pt": 12,
                    }
                ]
            },
        },
    )

    # 1. Non-watermarked preview: returns text_content and safe metadata
    pages_unwatermarked = prepare_pages_data(document, version, share_link=None)
    assert len(pages_unwatermarked) == 1
    assert pages_unwatermarked[0]["text_content"] == {
        "lines": [
            {
                "text": "Confidential internal report",
                "bbox": {"left": 10, "top": 10, "width": 80, "height": 5},
                "font_size_pt": 12,
            }
        ]
    }
    # safe_metadata does not leak text_content but preserves other metadata
    assert "text_content" not in pages_unwatermarked[0]["metadata"]
    assert pages_unwatermarked[0]["metadata"].get("custom_meta") == "keep_this"

    # 2. Watermarked share link: strictly suppresses text_content and strips from metadata
    mock_link = MagicMock()
    mock_link.enable_watermark = True
    mock_link.watermark_text = "CONFIDENTIAL"
    mock_link.slug = "secret-slug"
    mock_link.dataroom = None

    pages_watermarked = prepare_pages_data(document, version, share_link=mock_link)
    assert len(pages_watermarked) == 1
    assert pages_watermarked[0]["text_content"] == {"lines": []}
    assert "text_content" not in pages_watermarked[0]["metadata"]
    assert pages_watermarked[0]["metadata"].get("custom_meta") == "keep_this"


@pytest.mark.django_db
def test_backfill_page_text_management_command(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_backfill.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        storage_key="docs/test_backfill.pdf",
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    page = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="docs/test_backfill_page_1.png",
        metadata={},
    )

    sample_lines = [
        {"text": "Backfilled Text", "bbox": {"left": 5, "top": 5, "width": 50, "height": 2}, "font_size_pt": 14}
    ]

    with patch("documents.management.commands.backfill_page_text.fileserver_client.generate_download_url") as mock_url, \
         patch("documents.management.commands.backfill_page_text.requests.get") as mock_get, \
         patch("documents.management.commands.backfill_page_text.extract_text_layout_for_pdf") as mock_extract:

        mock_url.return_value = "https://files.example.com/test_backfill.pdf"
        mock_resp = MagicMock()
        mock_resp.content = b"%PDF-dummy"
        mock_get.return_value = mock_resp
        mock_extract.return_value = {1: {"lines": sample_lines}}

        call_command("backfill_page_text", document_id=str(document.id))

    page.refresh_from_db()
    assert page.text_content == {"lines": sample_lines}


@pytest.mark.django_db
def test_backfill_page_text_does_not_overwrite_on_extraction_failure(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_existing.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        storage_key="docs/test_existing.pdf",
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    existing_lines = [{"text": "Original Valid Text", "bbox": {"left": 10, "top": 10, "width": 50, "height": 5}, "font_size_pt": 12}]
    page = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="docs/test_existing_page_1.png",
        metadata={"text_content": {"lines": existing_lines}},
    )

    with patch("documents.management.commands.backfill_page_text.fileserver_client.generate_download_url") as mock_url, \
         patch("documents.management.commands.backfill_page_text.requests.get") as mock_get, \
         patch("documents.management.commands.backfill_page_text.extract_text_layout_for_pdf") as mock_extract:

        mock_url.return_value = "https://files.example.com/test_existing.pdf"
        mock_resp = MagicMock()
        mock_resp.content = b"%PDF-dummy"
        mock_get.return_value = mock_resp
        # Simulate extraction failure returning empty dict {}
        mock_extract.return_value = {}

        call_command("backfill_page_text", document_id=str(document.id), force=True)

    page.refresh_from_db()
    # Verifies original text was preserved and not overwritten with empty lines
    assert page.text_content == {"lines": existing_lines}


@pytest.mark.django_db
def test_backfill_page_text_without_arguments_shows_help():
    with patch("documents.management.commands.backfill_page_text.Command.print_help") as mock_help:
        call_command("backfill_page_text")
        mock_help.assert_called_once()


@pytest.mark.django_db
def test_backfill_page_text_all_flag(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_all.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        storage_key="docs/test_all.pdf",
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    page = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="docs/test_all_page_1.png",
        metadata={},
    )
    sample_lines = [{"text": "All Docs Text", "bbox": {"left": 5, "top": 5, "width": 50, "height": 2}, "font_size_pt": 14}]

    with patch("documents.management.commands.backfill_page_text.fileserver_client.generate_download_url") as mock_url, \
         patch("documents.management.commands.backfill_page_text.requests.get") as mock_get, \
         patch("documents.management.commands.backfill_page_text.extract_text_layout_for_pdf") as mock_extract:

        mock_url.return_value = "https://files.example.com/test_all.pdf"
        mock_resp = MagicMock()
        mock_resp.content = b"%PDF-dummy"
        mock_get.return_value = mock_resp
        mock_extract.return_value = {1: {"lines": sample_lines}}

        call_command("backfill_page_text", all=True)

    page.refresh_from_db()
    assert page.text_content == {"lines": sample_lines}


@pytest.mark.django_db
def test_backfill_page_text_skips_blank_pages_when_already_processed(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_blank.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        storage_key="docs/test_blank.pdf",
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    # Page has empty lines but has been processed (contains "text_content")
    page = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="docs/test_blank_page_1.png",
        metadata={"text_content": {"lines": []}},
    )

    with patch("documents.management.commands.backfill_page_text.requests.get") as mock_get:
        call_command("backfill_page_text", all=True)
        # Should be skipped without downloading PDF
        mock_get.assert_not_called()


@pytest.mark.django_db
def test_backfill_page_text_preserves_existing_text_without_force(user):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name="test_preserve.pdf",
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        storage_key="docs/test_preserve.pdf",
        has_pages=True,
        render_status=DocumentVersion.RENDER_READY,
    )
    existing_lines = [{"text": "Keep Me", "bbox": {"left": 5, "top": 5, "width": 50, "height": 2}, "font_size_pt": 14}]
    page1 = DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key="docs/test_preserve_page_1.png",
        metadata={"text_content": {"lines": existing_lines}},
    )
    page2 = DocumentPage.objects.create(
        document_version=version,
        page_number=2,
        storage_key="docs/test_preserve_page_2.png",
        metadata={},  # missing text_content
    )
    new_page2_lines = [{"text": "Page 2 Text", "bbox": {"left": 5, "top": 5, "width": 50, "height": 2}, "font_size_pt": 12}]

    with patch("documents.management.commands.backfill_page_text.fileserver_client.generate_download_url") as mock_url, \
         patch("documents.management.commands.backfill_page_text.requests.get") as mock_get, \
         patch("documents.management.commands.backfill_page_text.extract_text_layout_for_pdf") as mock_extract:

        mock_url.return_value = "https://files.example.com/test_preserve.pdf"
        mock_resp = MagicMock()
        mock_resp.content = b"%PDF-dummy"
        mock_get.return_value = mock_resp
        # Extraction returns empty lines for page 1, and text for page 2
        mock_extract.return_value = {1: {"lines": []}, 2: {"lines": new_page2_lines}}

        call_command("backfill_page_text", document_id=str(document.id))

    page1.refresh_from_db()
    page2.refresh_from_db()
    # Page 1 preserved its existing lines
    assert page1.text_content == {"lines": existing_lines}
    # Page 2 was backfilled
    assert page2.text_content == {"lines": new_page2_lines}


@pytest.mark.django_db
class TestConvertOfficeToPdfTask:
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.fileserver_client.generate_upload_url')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_office_to_pdf_conversion_uses_isolated_user_profile(
        self, mock_fs_download_url, mock_requests_get, mock_fs_upload_url, mock_requests_put, mock_subprocess, user
    ):
        """Validates that LibreOffice is called with an isolated UserInstallation profile directory."""
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="presentation.pptx",
            status='processing',
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="org/presentation.pptx",
            storage_key="org/presentation.pptx",
            is_primary=True,
            content_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_resp = MagicMock()
        mock_get_resp.iter_content.return_value = [b"mock pptx content"]
        mock_requests_get.return_value = mock_get_resp

        mock_fs_upload_url.return_value = "/files/upload/token"
        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status.return_value = None
        mock_requests_put.return_value = mock_put_resp

        def fake_subprocess_run(cmd, **kwargs):
            outdir = cmd[cmd.index("--outdir") + 1]
            pdf_path = Path(outdir) / "presentation.pdf"
            pdf_path.write_bytes(b"%PDF-1.4 mock pdf content")
            return MagicMock(returncode=0)

        mock_subprocess.side_effect = fake_subprocess_run

        convert_office_to_pdf_task(version.id)

        mock_subprocess.assert_called_once()
        cmd = mock_subprocess.call_args[0][0]
        assert "libreoffice" in cmd
        assert "--convert-to" in cmd
        assert "pdf" in cmd
        # Must isolate LibreOffice user profile per conversion call to prevent concurrency race conditions
        assert any(str(arg).startswith("-env:UserInstallation=file://") for arg in cmd)

    @patch('documents.tasks.generate_pdf_pages_task.delay')
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_office_to_pdf_handles_password_protected_ooxml_gracefully(
        self, mock_fs_download_url, mock_requests_get, mock_subprocess, mock_generate_pages, user, caplog
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="confidential.docx",
            status='processing',
            storage_key="org/previous.docx",
            num_pages=6,
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="org/confidential.docx",
            storage_key="org/confidential.docx",
            is_primary=True,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )

        encrypted_ooxml = (
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
            + b"\x00" * 64
            + "EncryptionInfo".encode("utf-16le")
            + b"\x00" * 32
            + "EncryptedPackage".encode("utf-16le")
        )
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_resp = MagicMock()
        mock_get_resp.raise_for_status.return_value = None
        mock_get_resp.iter_content.return_value = [encrypted_ooxml]
        mock_requests_get.return_value = mock_get_resp

        with caplog.at_level(logging.INFO, logger='tasks'):
            convert_office_to_pdf_task(version.id)

        mock_subprocess.assert_not_called()
        mock_generate_pages.assert_not_called()
        document.refresh_from_db()
        version.refresh_from_db()

        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error == "Password-protected Office documents cannot be previewed."
        assert version.num_pages is None
        assert document.status == 'ready'
        assert document.num_pages is None
        assert document.storage_key == "org/confidential.docx"
        assert document.status_message == "Password-protected Office documents cannot be previewed."
        assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []

    @patch('documents.tasks.generate_pdf_pages_task.delay')
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_office_to_pdf_handles_password_protected_legacy_office_via_libreoffice_stderr(
        self, mock_fs_download_url, mock_requests_get, mock_subprocess, mock_generate_pages, user, caplog
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="legacy.doc",
            status='processing',
            storage_key="org/legacy.doc",
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="org/legacy.doc",
            storage_key="org/legacy.doc",
            is_primary=True,
            content_type="application/msword",
        )

        # Legacy OLE2 .doc without OOXML EncryptionInfo/EncryptedPackage markers
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_resp = MagicMock()
        mock_get_resp.raise_for_status.return_value = None
        mock_get_resp.iter_content.return_value = [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64]
        mock_requests_get.return_value = mock_get_resp
        mock_subprocess.side_effect = subprocess.CalledProcessError(
            returncode=1,
            cmd=["libreoffice", "--headless"],
            stderr="Error: Document is encrypted and requires a password",
        )

        with caplog.at_level(logging.INFO, logger='tasks'):
            convert_office_to_pdf_task(version.id)

        mock_subprocess.assert_called_once()
        mock_generate_pages.assert_not_called()
        document.refresh_from_db()
        version.refresh_from_db()

        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error == "Password-protected Office documents cannot be previewed."
        assert document.status == 'ready'
        assert document.status_message == "Password-protected Office documents cannot be previewed."
        assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
        assert any(r.levelno == logging.WARNING for r in caplog.records)

    @patch('documents.tasks.generate_pdf_pages_task.delay')
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_office_to_pdf_logs_error_for_non_password_failure_with_password_in_filename(
        self, mock_fs_download_url, mock_requests_get, mock_subprocess, mock_generate_pages, user, caplog
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="password_reset_guide.doc",
            status='processing',
            storage_key="org/password_reset_guide.doc",
        )
        version = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="org/password_reset_guide.doc",
            storage_key="org/password_reset_guide.doc",
            is_primary=True,
            content_type="application/msword",
        )

        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_resp = MagicMock()
        mock_get_resp.raise_for_status.return_value = None
        mock_get_resp.iter_content.return_value = [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64]
        mock_requests_get.return_value = mock_get_resp
        mock_subprocess.side_effect = subprocess.CalledProcessError(
            returncode=1,
            cmd=["libreoffice", "--headless"],
            stderr="Error: source file could not be loaded: /tmp/password_reset_guide.doc",
        )

        with caplog.at_level(logging.ERROR, logger='tasks'):
            convert_office_to_pdf_task(version.id)

        mock_generate_pages.assert_not_called()
        version.refresh_from_db()

        assert version.render_status == DocumentVersion.RENDER_FAILED
        assert version.render_error != "Password-protected Office documents cannot be previewed."
        assert any(r.levelno >= logging.ERROR for r in caplog.records)

    def test_is_encrypted_ooxml_file_requires_both_markers(self, tmp_path):
        single_marker_doc = tmp_path / "plain_with_one_marker.doc"
        single_marker_doc.write_bytes(
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
            + b"\x00" * 32
            + "EncryptionInfo".encode("utf-16le")
        )
        assert _is_encrypted_ooxml_file(single_marker_doc) is False

        plain_ole2 = tmp_path / "plain.doc"
        plain_ole2.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
        assert _is_encrypted_ooxml_file(plain_ole2) is False

    @patch('documents.tasks.generate_pdf_pages_task.delay')
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_download_url')
    def test_promote_restores_num_pages_and_storage_key_after_encrypted_version_fails(
        self, mock_fs_download_url, mock_requests_get, mock_subprocess, mock_generate_pages, user
    ):
        document = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="proposal.docx",
            type="pdf",
            file_size=5000,
            storage_key="org/v1.pdf",
            original_storage_key="org/v1.docx",
            num_pages=5,
            status='ready',
        )
        v1 = DocumentVersion.objects.create(
            document=document,
            version_number=1,
            original_storage_key="org/v1.docx",
            storage_key="org/v1.pdf",
            file_size=5000,
            type="pdf",
            content_type="application/pdf",
            num_pages=5,
            has_pages=True,
            is_primary=False,
            render_status=DocumentVersion.RENDER_READY,
        )
        v2_encrypted = DocumentVersion.objects.create(
            document=document,
            version_number=2,
            original_storage_key="org/v2_encrypted.docx",
            storage_key="org/v2_encrypted.docx",
            file_size=6000,
            type="document",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            is_primary=True,
            render_status=DocumentVersion.RENDER_QUEUED,
        )

        encrypted_ooxml = (
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
            + b"\x00" * 64
            + "EncryptionInfo".encode("utf-16le")
            + b"\x00" * 32
            + "EncryptedPackage".encode("utf-16le")
        )
        mock_fs_download_url.return_value = "/files/download/token"
        mock_get_resp = MagicMock()
        mock_get_resp.raise_for_status.return_value = None
        mock_get_resp.iter_content.return_value = [encrypted_ooxml]
        mock_requests_get.return_value = mock_get_resp

        convert_office_to_pdf_task(v2_encrypted.id)
        document.refresh_from_db()
        assert document.num_pages is None
        assert document.storage_key == "org/v2_encrypted.docx"
        assert document.status_message == "Password-protected Office documents cannot be previewed."

        # Restoring v1 must reset storage_key, num_pages, and status_message cleanly
        promote_document_version(document, v1, user)
        document.refresh_from_db()
        assert document.num_pages == 5
        assert document.storage_key == "org/v1.pdf"
        assert document.status == 'ready'
        assert document.status_message == ''


@pytest.mark.django_db
class TestTaskResourceBoundsAndTimeouts:
    @patch('documents.tasks.convert_from_path')
    def test_iter_pdf_page_images_bounds_oversized_and_unparseable_pages_without_upscaling_normal_pages(
        self, mock_convert
    ):
        """Normal pages omit size (no upscaling); oversized canvases and unparseable PDFs pass size=2560."""
        recorded_kwargs = []

        def _fake_convert(pdf_path, **kwargs):
            recorded_kwargs.append(dict(kwargs))
            img_path = Path(kwargs['output_folder']) / f"p_{kwargs['first_page']}.jpg"
            img_path.write_bytes(b"jpeg")
            return [str(img_path)]

        mock_convert.side_effect = _fake_convert

        writer = PdfWriter()
        writer.add_blank_page(width=612, height=792)      # Standard Letter
        writer.add_blank_page(width=14400, height=14400)  # Oversized canvas
        scaled_page = writer.add_blank_page(width=612, height=792)
        scaled_page[NameObject('/UserUnit')] = FloatObject(100)  # Standard MediaBox scaled by /UserUnit
        buf = BytesIO()
        writer.write(buf)

        list(_iter_pdf_page_images(buf.getvalue(), 3))
        assert len(recorded_kwargs) == 3
        assert recorded_kwargs[0]['dpi'] == PDF_PREVIEW_RENDER_DPI
        assert recorded_kwargs[0]['timeout'] == PDF_PREVIEW_PAGE_TIMEOUT
        assert 'size' not in recorded_kwargs[0]
        assert recorded_kwargs[1]['dpi'] == PDF_PREVIEW_RENDER_DPI
        assert recorded_kwargs[1]['timeout'] == PDF_PREVIEW_PAGE_TIMEOUT
        assert recorded_kwargs[1]['size'] == PDF_PREVIEW_MAX_DIMENSION
        assert recorded_kwargs[2]['dpi'] == PDF_PREVIEW_RENDER_DPI
        assert recorded_kwargs[2]['timeout'] == PDF_PREVIEW_PAGE_TIMEOUT
        assert recorded_kwargs[2]['size'] == PDF_PREVIEW_MAX_DIMENSION

        # Unparseable PDF bytes fail safe with size cap
        recorded_kwargs.clear()
        list(_iter_pdf_page_images(b"not-a-valid-pdf", 1))
        assert len(recorded_kwargs) == 1
        assert recorded_kwargs[0]['size'] == PDF_PREVIEW_MAX_DIMENSION
        assert recorded_kwargs[0]['timeout'] == PDF_PREVIEW_PAGE_TIMEOUT

    @patch('documents.tasks.subprocess.run')
    def test_extract_video_duration_passes_timeout_to_ffprobe(self, mock_run):
        mock_run.side_effect = [
            MagicMock(stdout="N/A\n"),
            MagicMock(stdout="42.5\n"),
        ]
        assert _extract_video_duration(Path("/tmp/sample.mp4")) == 42
        assert mock_run.call_count == 2
        for call_obj in mock_run.call_args_list:
            assert call_obj.kwargs['timeout'] == FFPROBE_TIMEOUT_SECONDS

    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_upload_url', return_value='http://core/upload/hls')
    @patch('documents.tasks.fileserver_client.generate_download_url', return_value='http://core/download/vid')
    def test_video_stream_task_passes_timeouts_to_http_and_ffprobe(
        self, _mock_dl, _mock_ul, mock_get, mock_put, mock_run, user
    ):
        doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="clip.mp4",
            type="video",
            status="processing",
        )
        ver = DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            original_storage_key="org/clip.mp4",
            storage_key="org/clip.mp4",
            is_primary=True,
            type="video",
            render_status=DocumentVersion.RENDER_QUEUED,
        )

        mock_get_resp = MagicMock()
        mock_get_resp.__enter__.return_value = mock_get_resp
        mock_get_resp.iter_content.return_value = [b"fake-video"]
        mock_get.return_value = mock_get_resp

        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status.return_value = None
        mock_put.return_value = mock_put_resp

        def _run_side_effect(cmd, **kwargs):
            if cmd[0] == "ffprobe":
                assert kwargs['timeout'] == FFPROBE_TIMEOUT_SECONDS
                if "format=duration" in cmd:
                    return MagicMock(stdout="10.0\n")
                if "json" in cmd:
                    return MagicMock(stdout=json.dumps({
                        "streams": [{"codec_name": "h264", "width": 1280, "height": 720, "pix_fmt": "yuv420p"}]
                    }))
                return MagicMock(stdout="aac\n")
            # ffmpeg call: write dummy playlist file into temp_dir
            playlist_path = Path(cmd[-1])
            playlist_path.write_text("#EXTM3U\n#EXTINF:10.0,\nseg0.ts\n", encoding="utf-8")
            return MagicMock(stdout="")

        mock_run.side_effect = _run_side_effect

        generate_video_stream_task(ver.id)

        assert mock_get.call_args.kwargs['timeout'] == INTERNAL_FILESERVER_TIMEOUT
        assert mock_put.call_count >= 1
        for call_obj in mock_put.call_args_list:
            assert call_obj.kwargs['timeout'] == INTERNAL_FILESERVER_TIMEOUT

    @patch('documents.tasks.generate_pdf_pages_task.delay')
    @patch('documents.tasks.subprocess.run')
    @patch('documents.tasks.requests.put')
    @patch('documents.tasks.requests.get')
    @patch('documents.tasks.fileserver_client.generate_upload_url', return_value='http://core/upload/pdf')
    @patch('documents.tasks.fileserver_client.generate_download_url', return_value='http://core/download/doc')
    def test_convert_office_to_pdf_task_passes_timeouts_to_http_calls(
        self, _mock_dl, _mock_ul, mock_get, mock_put, mock_run, _mock_delay, user
    ):
        doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="memo.docx",
            type="document",
            status="processing",
        )
        ver = DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            original_storage_key="org/memo.docx",
            storage_key="org/memo.docx",
            is_primary=True,
            type="document",
            render_status=DocumentVersion.RENDER_QUEUED,
        )

        mock_get_resp = MagicMock()
        mock_get_resp.raise_for_status.return_value = None
        mock_get_resp.iter_content.return_value = [b"not-encrypted-docx"]
        mock_get.return_value = mock_get_resp

        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status.return_value = None
        mock_put.return_value = mock_put_resp

        def _fake_libreoffice(cmd, **kwargs):
            outdir = Path(cmd[cmd.index("--outdir") + 1])
            (outdir / "memo.pdf").write_bytes(b"%PDF-1.4\n%%EOF")
            return MagicMock(stdout="", stderr="")

        mock_run.side_effect = _fake_libreoffice

        convert_office_to_pdf_task(ver.id)

        assert mock_get.call_args.kwargs['timeout'] == INTERNAL_FILESERVER_TIMEOUT
        assert mock_put.call_args.kwargs['timeout'] == INTERNAL_FILESERVER_TIMEOUT
        mock_get_resp.close.assert_called_once()

