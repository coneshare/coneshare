import threading
import time
from datetime import timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.core.cache import cache
from django.utils import timezone
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, DictionaryObject, NameObject
from rest_framework import status

from datarooms.models import DataroomDocument
from documents.models import Document, DocumentVersion
from sharelinks import views
from sharelinks.models import ShareLink


MINIMAL_PDF = (
    b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n'
    b'2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n'
    b'3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n'
    b'xref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n'
    b'0000000059 00000 n \n0000000112 00000 n \n'
    b'trailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
)


def _pdf_containing(text, pages=1):
    """Build a small real PDF carrying a text layer."""
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792))
    for page in range(pages):
        c.setFont("Helvetica", 12)
        c.drawString(72, 720, f"{text} {page + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def watermark_drawing(pdf_bytes):
    """The drawing operators of the shared watermark form in a stamped PDF."""
    from pypdf.generic import DictionaryObject, NameObject

    page = PdfReader(BytesIO(pdf_bytes)).pages[0]
    xobjects = page[NameObject('/Resources')].get_object()[NameObject('/XObject')].get_object()
    for name, ref in xobjects.items():
        form = ref.get_object()
        if form.get('/Subtype') == '/Form':
            return form.get_data()
    raise AssertionError('no watermark form found on the page')


def _uncompressed_pdf(pages=1, lines=45):
    """reportlab compresses by default; this is the input the optimizer helps most."""
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=(612, 792), pageCompression=0)
    for page in range(pages):
        c.setFont("Helvetica", 11)
        for line in range(lines):
            c.drawString(60, 740 - line * 15, f"Page {page + 1} line {line}: the quick brown fox")
        c.showPage()
    c.save()
    return buf.getvalue()


def _encrypted_pdf(user_password="", owner_password=None):
    """Build an encrypted single-page PDF."""
    reader = PdfReader(BytesIO(_pdf_containing("Confidential board deck")))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.encrypt(user_password=user_password, owner_password=owner_password)
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _pdf_with_outlines_and_acroform():
    """Build a PDF carrying both /Outlines (bookmarks) and /AcroForm."""
    reader = PdfReader(BytesIO(_pdf_containing("Board deck with outline")))
    writer = PdfWriter()
    for page in reader.pages:
        writer.add_page(page)
    writer.add_outline_item("Chapter 1", 0)
    writer._root_object[NameObject('/AcroForm')] = DictionaryObject({
        NameObject('/Fields'): ArrayObject(),
    })
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _assert_preview_pdf_url(url, slug, *, site_domain="http://test.coneshare.com", dataroom_document_id=None):
    parsed = urlparse(url)
    expected_origin = urlparse(site_domain)
    assert parsed.scheme == expected_origin.scheme
    assert parsed.netloc == expected_origin.netloc
    assert parsed.path == f"/api/v1/links/{slug}/preview-pdf/"
    qs = parse_qs(parsed.query)
    assert 'v' in qs and len(qs['v']) == 1 and len(qs['v'][0]) == 12
    if dataroom_document_id is not None:
        assert qs.get('dataroom_document_id') == [str(dataroom_document_id)]
    else:
        assert 'dataroom_document_id' not in qs
    return qs['v'][0]


def URL(link):
    return f'/api/v1/links/{link.slug}/preview-pdf/'


def body_of(response):
    if getattr(response, 'streaming', False):
        return b''.join(response.streaming_content)
    return response.content


def authorize(client, link, viewer_email=''):
    """Put the link in the session the way ShareLinkViewDataView does."""
    session = client.session
    session['authorized_share_links'] = {
        str(link.id): {
            'password_verified': True,
            'email_verified': True,
            'viewer_email': viewer_email,
            'nda_accepted_version': link.nda_version,
        }
    }
    session.save()


@pytest.fixture
def pdf_document(user, organization):
    doc = Document.objects.create(
        name="Deck.pdf",
        organization=organization,
        created_by=user,
        status='ready',
        type='pdf',
        num_pages=1,
    )
    DocumentVersion.objects.create(
        document=doc,
        version_number=1,
        is_primary=True,
        type='pdf',
        original_storage_key="path/to/original.pdf",
        num_pages=1,
        file_size=1024,
    )
    return doc


@pytest.fixture
def watermarked_pdf_link(pdf_document, user):
    return ShareLink.objects.create(
        document=pdf_document,
        created_by=user,
        name="Watermarked PDF link",
        enable_watermark=True,
        watermark_text="Confidential {{email}} {{ip-address}}",
        allow_download=False,
    )


@pytest.fixture
def mock_source_pdf():
    """Patch the file server fetch so both watermarked and streaming paths see MINIMAL_PDF."""
    with patch('sharelinks.views.fileserver_client.generate_download_url') as mock_url, \
         patch('sharelinks.views.requests.get') as mock_get:
        mock_url.return_value = "/files/download/token"
        response = MagicMock()
        response.status_code = status.HTTP_200_OK
        response.raise_for_status.return_value = None
        response.content = MINIMAL_PDF
        response.headers = {
            'Content-Type': 'application/pdf',
            'Content-Disposition': 'attachment; filename="original.pdf"',
            'Content-Security-Policy': "default-src 'none'; sandbox",
        }
        response.iter_content.side_effect = lambda chunk_size=65536: iter(
            [response.content[i:i + chunk_size] for i in range(0, len(response.content), chunk_size)]
        )
        mock_get.return_value = response
        yield mock_url, mock_get


@pytest.fixture(autouse=True)
def clear_derivative_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def pdfjs_engine(settings):
    """client_pdf is only the preview mode when the pdfjs engine is selected."""
    settings.PDF_PREVIEW_ENGINE = 'pdfjs'
    return settings


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestWatermarkedPdfView:
    """The per-viewer watermarked PDF derivative served to pdf.js."""

    def test_returns_watermarked_pdf_for_authorized_viewer(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link, viewer_email='viewer@example.com')

        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/',
            REMOTE_ADDR='192.168.1.1',
        )

        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'application/pdf'
        body = b''.join(response.streaming_content) if response.streaming else response.content
        assert body.startswith(b'%PDF-')
        # The stamped derivative carries the watermark, so it is larger than the source.
        assert len(body) > len(MINIMAL_PDF)

    def test_rejects_viewer_with_no_authorized_session(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/'
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_viewer_who_has_not_cleared_the_password_gate(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """A stale session entry must not survive a password being added to the link."""
        authorize(public_client, watermarked_pdf_link)
        watermarked_pdf_link.password = "hunter2"
        watermarked_pdf_link.save()
        session = public_client.session
        session['authorized_share_links'][str(watermarked_pdf_link.id)]['password_verified'] = False
        session.save()

        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/'
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'password'

    def test_rejects_viewer_who_has_not_cleared_the_email_gate(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        watermarked_pdf_link.requires_email = True
        watermarked_pdf_link.save()
        session = public_client.session
        session['authorized_share_links'][str(watermarked_pdf_link.id)]['email_verified'] = False
        session.save()

        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/'
        )

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'email'

    def test_rejects_viewer_who_has_not_accepted_the_nda(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        watermarked_pdf_link.require_nda = True
        watermarked_pdf_link.nda_text = "Be discreet."
        watermarked_pdf_link.save()

        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/'
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_rejects_expired_link(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        watermarked_pdf_link.expires_at = timezone.now() - timedelta(days=1)
        watermarked_pdf_link.save()

        response = public_client.get(
            f'/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/'
        )

        assert response.status_code == status.HTTP_410_GONE

    def test_rejects_a_viewer_outside_the_email_allowlist(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.audience_mode = ShareLink.AUDIENCE_ALLOWLIST
        watermarked_pdf_link.audience_emails = ["amy@example.com"]
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link, viewer_email='bob@example.com')

        response = public_client.get(URL(watermarked_pdf_link))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'email'
        mock_source_pdf[1].assert_not_called()

    def test_refuses_a_watermarked_preview_over_the_watermark_size_limit(
        self, public_client, watermarked_pdf_link, pdf_document, mock_source_pdf, settings
    ):
        """The original must not be served in place of a watermark that cannot be built."""
        settings.MAX_WATERMARK_FILE_SIZE_MB = 1
        pdf_document.versions.update(file_size=2 * 1024 * 1024)
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        mock_source_pdf[1].assert_not_called()

    def test_falls_back_to_the_default_watermark_when_the_link_has_no_text(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.watermark_text = ""
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link, viewer_email='amy@example.com')

        response = public_client.get(URL(watermarked_pdf_link))

        assert response.status_code == status.HTTP_200_OK
        assert b'CONFIDENTIAL - amy@example.com' in watermark_drawing(body_of(response))

    def test_watermarked_preview_disables_byte_ranges_and_sets_private_cache_headers(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """Watermarked previews always return 200 with Accept-Ranges: none and private no-cache."""
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response['Accept-Ranges'] == 'none'
        assert response['Cache-Control'] == 'private, no-cache'
        assert response['Content-Disposition'].startswith('inline; filename=')

    def test_watermarked_preview_ignores_range_header_and_returns_full_200(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)

        response = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=0-99')

        body = body_of(response)
        assert response.status_code == status.HTTP_200_OK
        assert response['Accept-Ranges'] == 'none'
        assert body.startswith(b'%PDF-')
        assert len(body) > 100
        assert response['Content-Length'] == str(len(body))

    def test_watermarked_preview_never_caches_pdf_bytes_in_redis(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link, viewer_email='viewer@example.com')

        with patch('sharelinks.views.cache.set', wraps=cache.set) as spy_cache_set:
            response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        derivative_writes = [
            call for call in spy_cache_set.call_args_list
            if str(call.args[0]).startswith('derivative:')
        ]
        assert derivative_writes == []

    def test_revalidates_with_an_etag(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        first = public_client.get(url, REMOTE_ADDR='192.168.1.1')
        assert first['ETag']

        with patch('sharelinks.views._build_pdf_derivative', wraps=views._build_pdf_derivative) as spy:
            response = public_client.get(
                url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=first['ETag']
            )

        assert response.status_code == status.HTTP_304_NOT_MODIFIED
        assert response['ETag'] == first['ETag']
        assert response['Cache-Control'] == 'private, no-cache'
        assert spy.call_count == 0

    @pytest.mark.parametrize(
        'header_fn',
        [
            lambda etag: f'W/{etag}',
            lambda etag: f'"other-etag", {etag}',
            lambda etag: '*',
        ],
    )
    def test_revalidates_with_weak_list_and_wildcard_etags(
        self, public_client, watermarked_pdf_link, mock_source_pdf, header_fn
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        first = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        response = public_client.get(
            url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=header_fn(first['ETag'])
        )

        assert response.status_code == status.HTTP_304_NOT_MODIFIED
        assert response['ETag'] == first['ETag']
        assert response['Cache-Control'] == first['Cache-Control']

    def test_stamps_the_viewers_own_email_and_ip(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """The forensic value of the derivative is that it names this viewer."""
        authorize(public_client, watermarked_pdf_link, viewer_email='mole@example.com')

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='203.0.113.7')

        drawn = watermark_drawing(body_of(response))
        assert b'mole@example.com' in drawn
        assert b'203.0.113.7' in drawn

    def test_leaves_the_documents_own_text_selectable(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """
        The point of stamping rather than rasterising: search, selection and
        screen readers keep working on the original text layer.
        """
        source = _pdf_containing("Quarterly revenue grew by eleven percent")
        mock_source_pdf[1].return_value.content = source
        authorize(public_client, watermarked_pdf_link, viewer_email='reader@example.com')

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='198.51.100.9')

        body = body_of(response)
        text = PdfReader(BytesIO(body)).pages[0].extract_text()
        assert "Quarterly revenue grew by eleven percent" in text
        # The watermark itself rides in a shared form, not the page's text layer.
        assert b"reader@example.com" in watermark_drawing(body)

    def test_gives_two_viewers_different_derivatives(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link, viewer_email='first@example.com')
        first = body_of(public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='198.51.100.1'))

        authorize(public_client, watermarked_pdf_link, viewer_email='second@example.com')
        second = body_of(public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='198.51.100.2'))

        assert first != second

    def test_serves_the_document_itself_when_downloads_are_blocked_without_a_watermark(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """
        allow_download=False has to hold with no watermark configured. The bytes
        come from this gate rather than a signed URL, rebuilt rather than proxied,
        and they still have to be the same document.
        """
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        mock_source_pdf[1].return_value.content = _pdf_containing("board minutes")
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        body = body_of(response)
        assert body.startswith(b'%PDF-')
        assert "board minutes" in PdfReader(BytesIO(body)).pages[0].extract_text()

    def test_refuses_documents_that_are_not_client_pdf_previewable(
        self, public_client, watermarked_pdf_link, pdf_document, mock_source_pdf, settings
    ):
        """
        Otherwise the endpoint becomes a way to read a download-only file through a
        link whose whole point is that the file is not previewable.
        """
        settings.MAX_PREVIEW_FILE_SIZE_MB = 1
        version = pdf_document.versions.get(is_primary=True)
        version.file_size = 50 * 1024 * 1024
        version.save()
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_rejects_document_that_is_not_ready(
        self, public_client, watermarked_pdf_link, pdf_document, mock_source_pdf
    ):
        pdf_document.status = 'processing'
        pdf_document.save(update_fields=['status'])
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        mock_source_pdf[1].assert_not_called()

    def test_returns_400_for_user_password_encrypted_pdf_without_falling_back(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        mock_source_pdf[1].return_value.content = _encrypted_pdf(user_password="open-secret")
        authorize(public_client, watermarked_pdf_link, viewer_email='viewer@example.com')

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert b'%PDF-' not in response.content

    def test_watermarks_owner_password_only_pdf_successfully(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        mock_source_pdf[1].return_value.content = _encrypted_pdf(
            user_password="", owner_password="owner-secret"
        )
        authorize(public_client, watermarked_pdf_link, viewer_email='owner-test@example.com')

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert b'owner-test@example.com' in watermark_drawing(body_of(response))


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestWatermarkedPdfDataroomScoping:
    """The endpoint must not widen what a dataroom link exposes."""

    def test_requires_a_dataroom_document_id(
        self, public_client, user, dataroom, pdf_document, mock_source_pdf
    ):
        DataroomDocument.objects.create(dataroom=dataroom, document=pdf_document)
        link = ShareLink.objects.create(
            dataroom=dataroom, created_by=user, enable_watermark=True, watermark_text="X"
        )
        authorize(public_client, link)

        response = public_client.get(URL(link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_rejects_a_document_from_another_dataroom(
        self, public_client, user, organization, dataroom, pdf_document, mock_source_pdf
    ):
        from datarooms.models import Dataroom

        other_room = Dataroom.objects.create(
            name="Other", organization=organization, created_by=user
        )
        foreign = DataroomDocument.objects.create(dataroom=other_room, document=pdf_document)
        DataroomDocument.objects.create(dataroom=dataroom, document=pdf_document)
        link = ShareLink.objects.create(
            dataroom=dataroom, created_by=user, enable_watermark=True, watermark_text="X"
        )
        authorize(public_client, link)

        response = public_client.get(
            f'{URL(link)}?dataroom_document_id={foreign.id}', REMOTE_ADDR='192.168.1.1'
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestViewDataPdfPreviewUrl:
    """Which URL view-data hands the pdf.js viewer."""

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_points_at_the_watermarked_endpoint_when_watermarking_is_on(
        self, mock_preview_url, public_client, watermarked_pdf_link, settings
    ):
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        mock_preview_url.return_value = "http://files/signed/original.pdf"

        data = public_client.get(f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/').json()

        _assert_preview_pdf_url(data['pdf_preview_url'], watermarked_pdf_link.slug)
        mock_preview_url.assert_not_called()

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_never_exposes_the_original_when_downloads_are_blocked(
        self, mock_preview_url, public_client, watermarked_pdf_link, pdf_document, settings
    ):
        """The whole point: no response body may carry a URL to original_storage_key."""
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.allow_download = False
        watermarked_pdf_link.save()
        mock_preview_url.return_value = "http://files/signed/original.pdf"

        response = public_client.get(f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/')

        original_key = pdf_document.versions.get(is_primary=True).original_storage_key
        assert original_key not in response.content.decode()
        _assert_preview_pdf_url(response.json()['pdf_preview_url'], watermarked_pdf_link.slug)
        mock_preview_url.assert_not_called()

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_carries_the_dataroom_document_id(
        self, mock_preview_url, public_client, user, dataroom, pdf_document, settings
    ):
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        mock_preview_url.return_value = "http://files/signed/original.pdf"
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=pdf_document)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="Confidential {{email}}",
        )

        data = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}'
        ).json()

        _assert_preview_pdf_url(
            data['pdf_preview_url'],
            link.slug,
            dataroom_document_id=ddoc.id,
        )

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_honours_a_dataroom_item_watermark_override(
        self, mock_preview_url, public_client, user, dataroom, pdf_document, settings
    ):
        """An item with watermarking turned off still routes through /preview-pdf/ with ?v=."""
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        mock_preview_url.return_value = "http://files/signed/original.pdf"
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=pdf_document)
        link = ShareLink.objects.create(
            dataroom=dataroom, created_by=user, enable_watermark=True, watermark_text="X"
        )
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.enable_watermark = False
        setting.allow_download = True
        setting.save(update_fields=['enable_watermark', 'allow_download'])

        data = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}'
        ).json()

        assert data['link_settings']['enable_watermark'] is False
        _assert_preview_pdf_url(
            data['pdf_preview_url'],
            link.slug,
            dataroom_document_id=ddoc.id,
        )
        mock_preview_url.assert_not_called()

    def test_pdf_preview_url_version_param_changes_on_new_primary_version(
        self, public_client, watermarked_pdf_link, pdf_document, settings
    ):
        """Uploading a new primary version must change ?v= to bust browser private cache."""
        settings.SITE_DOMAIN = "http://test.coneshare.com"

        first = public_client.get(f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/').json()
        v1 = _assert_preview_pdf_url(first['pdf_preview_url'], watermarked_pdf_link.slug)

        pdf_document.versions.update(is_primary=False)
        DocumentVersion.objects.create(
            document=pdf_document,
            version_number=2,
            is_primary=True,
            type='pdf',
            original_storage_key="path/to/v2.pdf",
            num_pages=2,
            file_size=2048,
        )

        second = public_client.get(f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/').json()
        v2 = _assert_preview_pdf_url(second['pdf_preview_url'], watermarked_pdf_link.slug)

        assert v1 != v2


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestUnwatermarkedStreamingPassthrough:
    """Path A: unwatermarked previews stream original bytes directly from Go core."""

    def test_streams_original_bytes_with_outlines_acroform_and_encrypted_pdf_without_pypdf(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)

        for sample in (_pdf_with_outlines_and_acroform(), _encrypted_pdf(user_password="secret")):
            mock_source_pdf[1].return_value.content = sample
            with patch('sharelinks.views._build_pdf_derivative') as mock_build:
                response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
                body = body_of(response)

            assert response.status_code == status.HTTP_200_OK
            assert response['Accept-Ranges'] == 'bytes'
            assert response['Cache-Control'] == 'private, max-age=60, must-revalidate'
            assert body == sample
            mock_build.assert_not_called()

    def test_matching_if_range_forwards_only_range_and_returns_206(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        first = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        body_of(first)
        etag = first['ETag']

        partial = MagicMock()
        partial.status_code = status.HTTP_206_PARTIAL_CONTENT
        partial.content = MINIMAL_PDF[:50]
        partial.headers = {
            'Content-Type': 'application/pdf',
            'Content-Length': '50',
            'Content-Range': f'bytes 0-49/{len(MINIMAL_PDF)}',
            'Content-Disposition': 'attachment; filename="original.pdf"',
            'Content-Security-Policy': "default-src 'none'; sandbox",
        }
        partial.iter_content.side_effect = lambda chunk_size=65536: iter([MINIMAL_PDF[:50]])
        mock_get.return_value = partial

        response = public_client.get(
            URL(watermarked_pdf_link),
            REMOTE_ADDR='192.168.1.1',
            HTTP_RANGE='bytes=0-49',
            HTTP_IF_RANGE=etag,
        )

        assert response.status_code == status.HTTP_206_PARTIAL_CONTENT
        assert body_of(response) == MINIMAL_PDF[:50]
        assert response['Content-Range'] == f'bytes 0-49/{len(MINIMAL_PDF)}'
        assert response['Content-Length'] == '50'
        forwarded_headers = mock_get.call_args.kwargs['headers']
        assert forwarded_headers == {'Range': 'bytes=0-49'}
        assert 'If-Range' not in forwarded_headers
        partial.close.assert_called_once()

    @pytest.mark.parametrize('bad_if_range', ['"stale-etag"', 'W/"weak-etag"'])
    def test_mismatched_or_weak_if_range_forwards_neither_header_and_returns_200(
        self, public_client, watermarked_pdf_link, mock_source_pdf, bad_if_range
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        response = public_client.get(
            URL(watermarked_pdf_link),
            REMOTE_ADDR='192.168.1.1',
            HTTP_RANGE='bytes=0-49',
            HTTP_IF_RANGE=bad_if_range,
        )

        assert response.status_code == status.HTTP_200_OK
        assert body_of(response) == MINIMAL_PDF
        forwarded_headers = mock_get.call_args.kwargs['headers']
        assert forwarded_headers == {}

    def test_whitelists_response_headers_and_strips_go_sandbox_csp(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        body_of(response)

        assert response['Content-Disposition'].startswith('inline; filename="Deck.pdf"')
        assert 'Content-Security-Policy' not in response

    def test_forces_application_pdf_content_type_even_if_upstream_returns_html(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        mock_source_pdf[1].return_value.headers = {
            'Content-Type': 'text/html; charset=utf-8',
            'Content-Disposition': 'inline; filename="evil.html"',
            'Content-Security-Policy': "default-src 'none'; sandbox",
        }

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        body_of(response)

        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'application/pdf'
        assert response['X-Content-Type-Options'] == 'nosniff'

    def test_upstream_416_returns_416_and_closes_upstream(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        unsatisfiable = MagicMock()
        unsatisfiable.status_code = status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE
        unsatisfiable.headers = {'Content-Range': f'bytes */{len(MINIMAL_PDF)}'}
        mock_get.return_value = unsatisfiable

        response = public_client.get(
            URL(watermarked_pdf_link),
            REMOTE_ADDR='192.168.1.1',
            HTTP_RANGE='bytes=999999-',
        )

        assert response.status_code == status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE
        assert response['Content-Range'] == f'bytes */{len(MINIMAL_PDF)}'
        unsatisfiable.close.assert_called_once()

    def test_closes_upstream_response_when_stream_is_closed_early(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        upstream = MagicMock()
        upstream.status_code = status.HTTP_200_OK
        upstream.headers = {'Content-Type': 'application/pdf'}
        upstream.iter_content.return_value = iter([b'chunk-1', b'chunk-2'])
        mock_get.return_value = upstream

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        iterator = iter(response.streaming_content)
        assert next(iterator) == b'chunk-1'
        response.close()

        upstream.close.assert_called_once()

    def test_multi_range_header_is_ignored_and_returns_full_pdf(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        response = public_client.get(
            URL(watermarked_pdf_link),
            REMOTE_ADDR='192.168.1.1',
            HTTP_RANGE='bytes=0-9,20-29',
        )

        body = body_of(response)
        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'application/pdf'
        assert body.startswith(b'%PDF-')
        _, call_kwargs = mock_get.call_args
        assert 'Range' not in (call_kwargs.get('headers') or {})


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestWatermarkedPdfAbuseResistance:
    """
    Watermarked previews build on demand with zero Redis PDF caching, protected
    by global concurrency slots and an atomic per-viewer generation budget.
    """

    def test_unwatermarked_preview_produces_stable_etag_across_ips_without_pypdf(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)

        with patch('sharelinks.views._build_pdf_derivative') as mock_build:
            etags = []
            for spoofed in ('1.1.1.1', '2.2.2.2', '3.3.3.3'):
                resp = public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP=spoofed)
                body_of(resp)
                etags.append(resp['ETag'])

        assert len(set(etags)) == 1
        mock_build.assert_not_called()

    def test_watermark_omitting_ip_produces_stable_etag_for_304_revalidation(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """A template with no {{ip-address}} yields the same ETag across IPs so 304 avoids rebuilds."""
        watermarked_pdf_link.watermark_text = "Strictly Confidential"
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        with patch(
            'sharelinks.views._build_pdf_derivative',
            wraps=views._build_pdf_derivative,
        ) as spy:
            first = public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='1.1.1.1')
            second = public_client.get(
                URL(watermarked_pdf_link),
                HTTP_X_REAL_IP='2.2.2.2',
                HTTP_IF_NONE_MATCH=first['ETag'],
            )
            third = public_client.get(
                URL(watermarked_pdf_link),
                HTTP_X_REAL_IP='3.3.3.3',
                HTTP_IF_NONE_MATCH=first['ETag'],
            )

        assert first.status_code == status.HTTP_200_OK
        assert second.status_code == status.HTTP_304_NOT_MODIFIED
        assert third.status_code == status.HTTP_304_NOT_MODIFIED
        assert spy.call_count == 1

    def test_still_varies_by_ip_when_the_watermark_shows_it(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """The forensic case must keep working: different IP, different stamp."""
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        first = body_of(public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='1.1.1.1'))
        second = body_of(public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='2.2.2.2'))

        assert b'1.1.1.1' in watermark_drawing(first)
        assert b'2.2.2.2' in watermark_drawing(second)

    def test_caps_how_many_derivatives_one_session_can_force(
        self, public_client, watermarked_pdf_link, mock_source_pdf, settings
    ):
        """
        A spoofed IP still forces a fresh render when the watermark shows it, so
        the number a single session can demand has to be bounded atomically.
        """
        settings.WATERMARKED_PDF_MAX_GENERATIONS = 3
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        codes = [
            public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP=f'10.0.0.{i}').status_code
            for i in range(6)
        ]

        assert codes[:3] == [200, 200, 200]
        assert codes[-1] == status.HTTP_429_TOO_MANY_REQUESTS

    def test_a_capped_session_can_still_revalidate_via_304(
        self, public_client, watermarked_pdf_link, mock_source_pdf, settings
    ):
        """304 revalidation must not be blocked by the generation budget."""
        settings.WATERMARKED_PDF_MAX_GENERATIONS = 1
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        first = public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='10.0.0.1')
        assert first.status_code == status.HTTP_200_OK
        capped = public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='10.0.0.2')
        assert capped.status_code == status.HTTP_429_TOO_MANY_REQUESTS

        again = public_client.get(
            URL(watermarked_pdf_link),
            HTTP_X_REAL_IP='10.0.0.1',
            HTTP_IF_NONE_MATCH=first['ETag'],
        )

        assert again.status_code == status.HTTP_304_NOT_MODIFIED

    def test_sessionless_viewers_bucket_budget_by_ip(
        self, watermarked_pdf_link
    ):
        from django.test import RequestFactory

        factory = RequestFactory()
        req_a = factory.get(URL(watermarked_pdf_link), REMOTE_ADDR='198.51.100.10')
        req_b = factory.get(URL(watermarked_pdf_link), REMOTE_ADDR='198.51.100.20')
        req_a.session = MagicMock(session_key=None)
        req_b.session = MagicMock(session_key=None)

        key_a = views._preview_pdf_budget_key(watermarked_pdf_link, req_a)
        key_b = views._preview_pdf_budget_key(watermarked_pdf_link, req_b)

        assert key_a != key_b
        assert key_a.endswith(':198.51.100.10')
        assert key_b.endswith(':198.51.100.20')

    def test_concurrency_slot_timeout_returns_503_without_charging_budget(
        self, public_client, watermarked_pdf_link, mock_source_pdf, settings
    ):
        settings.WATERMARKED_PDF_CONCURRENCY = 2
        settings.WATERMARKED_PDF_WAIT_SECONDS = 0.05
        settings.WATERMARKED_PDF_MAX_GENERATIONS = 1
        cache.set('derivative_build_slot:0', 'held-0', timeout=60)
        cache.set('derivative_build_slot:1', 'held-1', timeout=60)
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        busy = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        assert busy.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert busy['Retry-After'] == '2'

        # Release slots: because 503 did not charge the 1-request budget, retry must succeed.
        cache.delete('derivative_build_slot:0')
        cache.delete('derivative_build_slot:1')
        ok = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        assert ok.status_code == status.HTTP_200_OK

    def test_concurrency_slot_bounded_wait_succeeds_when_slot_frees(
        self, public_client, watermarked_pdf_link, mock_source_pdf, settings
    ):
        settings.WATERMARKED_PDF_CONCURRENCY = 1
        settings.WATERMARKED_PDF_WAIT_SECONDS = 2.0
        cache.set('derivative_build_slot:0', 'held-0', timeout=60)
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        def release_soon():
            time.sleep(0.15)
            cache.delete('derivative_build_slot:0')

        releaser = threading.Thread(target=release_soon)
        releaser.start()
        try:
            response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
        finally:
            releaser.join()

        assert response.status_code == status.HTTP_200_OK

    def test_budget_and_slot_cache_errors_fail_open(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        failing_cache = MagicMock()
        failing_cache.get.side_effect = RuntimeError("redis down")
        failing_cache.add.side_effect = RuntimeError("redis down")
        failing_cache.incr.side_effect = RuntimeError("redis down")
        failing_cache.delete.side_effect = RuntimeError("redis down")

        with patch('sharelinks.views.cache', failing_cache):
            response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestWatermarkedPdfLinkScoping:

    def test_a_session_for_one_link_cannot_read_another_links_document(
        self, public_client, watermarked_pdf_link, user, organization, mock_source_pdf
    ):
        """Authorization is per link, and must not generalise across links."""
        other_doc = Document.objects.create(
            name="Secret.pdf", organization=organization, created_by=user,
            status='ready', type='pdf', num_pages=1,
        )
        DocumentVersion.objects.create(
            document=other_doc, version_number=1, is_primary=True, type='pdf',
            original_storage_key="path/to/secret.pdf", num_pages=1, file_size=1024,
        )
        other_link = ShareLink.objects.create(
            document=other_doc, created_by=user, name="Other", enable_watermark=True,
            watermark_text="X", allow_download=False,
        )
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(other_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_rejects_a_deactivated_link(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        watermarked_pdf_link.is_active = False
        watermarked_pdf_link.save()

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_watermarks_every_page_of_a_multipage_document(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """Every fixture elsewhere is one page; the grid is sized from page 1."""
        from pypdf.generic import NameObject

        mock_source_pdf[1].return_value.content = _pdf_containing("body", pages=4)
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        reader = PdfReader(BytesIO(body_of(response)))
        assert len(reader.pages) == 4
        for page in reader.pages:
            xobjects = page[NameObject('/Resources')].get_object().get(NameObject('/XObject'))
            assert xobjects is not None, "a page was left unwatermarked"
            assert any(r.get_object().get('/Subtype') == '/Form' for r in xobjects.get_object().values())


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestEveryPreviewIsOptimized:
    """
    An unwatermarked preview used to be a signed URL to the untouched original,
    which is why turning watermarking off made the viewer slower.
    """

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_unwatermarked_preview_goes_through_the_endpoint(
        self, mock_preview_url, public_client, watermarked_pdf_link, settings
    ):
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.allow_download = True
        watermarked_pdf_link.save()
        mock_preview_url.return_value = "http://files/signed/original.pdf"

        data = public_client.get(f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/').json()

        _assert_preview_pdf_url(data['pdf_preview_url'], watermarked_pdf_link.slug)
        mock_preview_url.assert_not_called()

    def test_the_unwatermarked_preview_streams_original_bytes_untouched(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """Path A streams the original PDF without entering pypdf."""
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        original = _uncompressed_pdf(pages=5)
        mock_source_pdf[1].return_value.content = original
        authorize(public_client, watermarked_pdf_link)

        with patch('sharelinks.views._build_pdf_derivative') as mock_build:
            response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')
            body = body_of(response)

        assert response.status_code == status.HTTP_200_OK
        assert body == original
        mock_build.assert_not_called()

    def test_no_preview_response_leaks_the_original_key_at_any_setting(
        self, public_client, watermarked_pdf_link, pdf_document, settings
    ):
        settings.SITE_DOMAIN = "http://test.coneshare.com"
        original_key = pdf_document.versions.get(is_primary=True).original_storage_key

        with patch('sharelinks.views.fileserver_client.generate_preview_url',
                   return_value=f"http://files/{original_key}"):
            for watermark, download in ((True, True), (True, False), (False, True), (False, False)):
                watermarked_pdf_link.enable_watermark = watermark
                watermarked_pdf_link.allow_download = download
                watermarked_pdf_link.save()

                response = public_client.get(
                    f'/api/v1/links/{watermarked_pdf_link.slug}/view-data/'
                )
                assert response.status_code == status.HTTP_200_OK, (
                    f"expected 200 at watermark={watermark} download={download}, got {response.status_code}"
                )
                body = response.content.decode()
                assert original_key not in body, f"leaked at watermark={watermark} download={download}"
                _assert_preview_pdf_url(response.json()['pdf_preview_url'], watermarked_pdf_link.slug)
