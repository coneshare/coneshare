"""Downloads resolve through the same derivative machinery as previews."""
import pytest
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from PIL import Image
from pypdf import PdfReader
from reportlab.pdfgen import canvas
from rest_framework import status

from documents.models import Document, DocumentVersion
from sharelinks import views
from sharelinks.derivatives import DerivativeRecipe
from sharelinks.models import ShareLink, ViewSession


def source_pdf(text="quarterly results", pages=1):
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), pageCompression=0)
    for page in range(pages):
        c.setFont("Helvetica", 12)
        c.drawString(72, 720, f"{text} {page + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def pdf_doc(user, organization):
    doc = Document.objects.create(
        name="Report.pdf", organization=organization, created_by=user,
        status='ready', type='pdf', num_pages=1,
    )
    DocumentVersion.objects.create(
        document=doc, version_number=1, is_primary=True, type='pdf',
        original_storage_key="path/to/report.pdf", num_pages=1, file_size=2048,
    )
    return doc


@pytest.fixture
def watermarked_download_link(pdf_doc, user):
    return ShareLink.objects.create(
        document=pdf_doc, created_by=user, name="Download link",
        enable_watermark=True, watermark_text="Confidential {{email}}",
        allow_download=True,
    )


@pytest.fixture
def served_source():
    with patch('sharelinks.views.fileserver_client.generate_download_url') as mock_url, \
         patch('sharelinks.views.requests.get') as mock_get:
        mock_url.return_value = "/files/download/token"
        response = MagicMock()
        response.raise_for_status.return_value = None
        response.content = source_pdf()
        mock_get.return_value = response
        yield mock_url, mock_get


def rasterize_blank_pages(pdf_path, *, first_page, last_page, output_folder, **kwargs):
    paths = []
    for number in range(first_page, last_page + 1):
        path = Path(output_folder) / f"page-{number}.jpg"
        Image.new('RGB', (120, 160), color='white').save(path, 'JPEG')
        paths.append(str(path))
    return paths


def authorize(client, link, viewer_email=''):
    session = client.session
    session['authorized_share_links'] = {
        str(link.id): {
            'password_verified': True, 'email_verified': True,
            'viewer_email': viewer_email, 'nda_accepted_version': link.nda_version,
        }
    }
    session.save()


@pytest.mark.django_db
class TestWatermarkedDownloadUsesTheDerivativeLayer:

    def test_a_watermarked_download_builds_on_demand_without_caching_pdf_bytes_in_redis(
        self, public_client, watermarked_download_link, served_source
    ):
        """Watermarked downloads build on demand and must never write derivative:* payloads to cache."""
        authorize(public_client, watermarked_download_link, viewer_email='amy@example.com')
        url = f'/api/v1/links/{watermarked_download_link.slug}/download-file/'

        with patch('sharelinks.views.cache.set', wraps=cache.set) as spy_cache_set:
            first = public_client.get(url, REMOTE_ADDR='192.168.1.1')
            second = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert first.status_code == status.HTTP_200_OK
        assert second.status_code == status.HTTP_200_OK
        assert first.content.startswith(b'%PDF-')
        assert second.content.startswith(b'%PDF-')
        derivative_writes = [
            call for call in spy_cache_set.call_args_list
            if str(call.args[0]).startswith('derivative:')
        ]
        assert derivative_writes == []

    def test_download_shares_global_pdf_concurrency_slot_and_returns_503_when_busy(
        self, public_client, watermarked_download_link, served_source, settings
    ):
        settings.WATERMARKED_PDF_CONCURRENCY = 2
        settings.WATERMARKED_PDF_WAIT_SECONDS = 0.05
        cache.set('derivative_build_slot:0', 'other-worker-0', timeout=60)
        cache.set('derivative_build_slot:1', 'other-worker-1', timeout=60)
        authorize(public_client, watermarked_download_link, viewer_email='amy@example.com')

        response = public_client.get(
            f'/api/v1/links/{watermarked_download_link.slug}/download-file/',
            REMOTE_ADDR='192.168.1.1',
        )

        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert response['Retry-After'] == '2'

    def test_busy_503_download_does_not_record_download_or_dispatch_event(
        self, public_client, watermarked_download_link, served_source, settings
    ):
        settings.WATERMARKED_PDF_CONCURRENCY = 2
        settings.WATERMARKED_PDF_WAIT_SECONDS = 0.05
        cache.set('derivative_build_slot:0', 'other-worker-0', timeout=60)
        cache.set('derivative_build_slot:1', 'other-worker-1', timeout=60)
        session = ViewSession.objects.create(share_link=watermarked_download_link)
        authorize(public_client, watermarked_download_link, viewer_email='amy@example.com')

        url = (
            f'/api/v1/links/{watermarked_download_link.slug}/download-file/'
            f'?view_session_id={session.id}'
        )
        with patch('sharelinks.views._dispatch_automation_event') as mock_dispatch:
            busy_response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert busy_response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
            session.refresh_from_db()
            assert session.downloaded_at is None
            mock_dispatch.assert_not_called()

            cache.delete('derivative_build_slot:0')
            cache.delete('derivative_build_slot:1')
            ok_response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert ok_response.status_code == status.HTTP_200_OK
            session.refresh_from_db()
            assert session.downloaded_at is not None
            mock_dispatch.assert_called_once()

    def test_a_watermarked_download_still_names_the_viewer(
        self, public_client, watermarked_download_link, served_source
    ):
        authorize(public_client, watermarked_download_link, viewer_email='amy@example.com')

        response = public_client.get(
            f'/api/v1/links/{watermarked_download_link.slug}/download-file/',
            REMOTE_ADDR='192.168.1.1',
        )

        reader = PdfReader(BytesIO(response.content))
        xobjects = reader.pages[0]['/Resources']['/XObject'].get_object()
        drawn = next(r.get_object().get_data() for r in xobjects.values()
                     if r.get_object().get('/Subtype') == '/Form')
        assert b'amy@example.com' in drawn

    def test_two_viewers_do_not_share_a_watermarked_download(
        self, public_client, watermarked_download_link, served_source
    ):
        url = f'/api/v1/links/{watermarked_download_link.slug}/download-file/'

        authorize(public_client, watermarked_download_link, viewer_email='amy@example.com')
        first = public_client.get(url, REMOTE_ADDR='192.168.1.1').content
        authorize(public_client, watermarked_download_link, viewer_email='bob@example.com')
        second = public_client.get(url, REMOTE_ADDR='192.168.1.1').content

        assert first != second


@pytest.mark.django_db
class TestResolveHandlesEveryDerivativeKind:
    """One generator, dispatching on the recipe, rather than four branches."""

    def test_flattened_output_is_rasterized_on_demand_without_caching_in_redis(self, served_source):
        recipe = DerivativeRecipe(
            source_key='path/to/report.pdf', source_version='v1',
            watermark_text='Confidential', optimize=True, flatten=True,
        )

        with patch('sharelinks.views.convert_from_path', side_effect=rasterize_blank_pages) as mock_convert, \
             patch('sharelinks.views.cache.set', wraps=cache.set) as spy_cache_set:
            out = views.resolve_derivative(recipe)

        assert out.startswith(b'%PDF-')
        assert mock_convert.call_count == 1
        derivative_writes = [
            call for call in spy_cache_set.call_args_list
            if str(call.args[0]).startswith('derivative:')
        ]
        assert derivative_writes == []

    def test_flattened_output_has_no_text_layer(self, served_source):
        """Rasterizing is the point: the text must not survive."""
        recipe = DerivativeRecipe(
            source_key='path/to/report.pdf', source_version='v1',
            watermark_text='Confidential', optimize=True, flatten=True,
        )

        with patch('sharelinks.views.convert_from_path', side_effect=rasterize_blank_pages):
            out = views.resolve_derivative(recipe)

        assert 'quarterly results' not in PdfReader(BytesIO(out)).pages[0].extract_text()

    def test_image_output_is_a_watermarked_jpeg(self, served_source):
        buf = BytesIO()
        Image.new('RGB', (200, 200), color='white').save(buf, 'PNG')
        served_source[1].return_value.content = buf.getvalue()
        recipe = DerivativeRecipe(
            source_key='path/to/photo.png', source_version='v1',
            watermark_text='Confidential', output='jpeg',
        )

        out = views.resolve_derivative(recipe)

        assert out.startswith(b'\xff\xd8'), "expected a JPEG"
        assert Image.open(BytesIO(out)).size == (200, 200)

    def test_image_output_bypasses_pdf_concurrency_slots(self, served_source, settings):
        settings.WATERMARKED_PDF_CONCURRENCY = 2
        settings.WATERMARKED_PDF_WAIT_SECONDS = 0.05
        cache.set('derivative_build_slot:0', 'other-worker-0', timeout=60)
        cache.set('derivative_build_slot:1', 'other-worker-1', timeout=60)

        buf = BytesIO()
        Image.new('RGB', (100, 100), color='white').save(buf, 'PNG')
        served_source[1].return_value.content = buf.getvalue()
        recipe = DerivativeRecipe(
            source_key='path/to/photo.png', source_version='v1',
            watermark_text='Confidential', output='jpeg',
        )

        out = views.resolve_derivative(recipe)

        assert out.startswith(b'\xff\xd8')
