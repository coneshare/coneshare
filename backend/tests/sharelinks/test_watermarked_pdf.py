import pytest
from datetime import timedelta
from io import BytesIO
from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.utils import timezone
from pypdf import PdfReader, PdfWriter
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
    """Patch the file server fetch so the generator sees MINIMAL_PDF."""
    with patch('sharelinks.views.fileserver_client.generate_download_url') as mock_url, \
         patch('sharelinks.views.requests.get') as mock_get:
        mock_url.return_value = "/files/download/token"
        response = MagicMock()
        response.raise_for_status.return_value = None
        response.content = MINIMAL_PDF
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

    def test_advertises_byte_range_support(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """pdf.js only issues range requests if the server says it accepts them."""
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        assert response['Accept-Ranges'] == 'bytes'

    def test_serves_a_leading_byte_range(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        payload = body_of(public_client.get(url, REMOTE_ADDR='192.168.1.1'))

        response = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=0-99')

        assert response.status_code == status.HTTP_206_PARTIAL_CONTENT
        assert body_of(response) == payload[:100]
        assert response['Content-Range'] == f'bytes 0-99/{len(payload)}'
        assert response['Content-Length'] == '100'

    def test_serves_an_open_ended_byte_range(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        payload = body_of(public_client.get(url, REMOTE_ADDR='192.168.1.1'))

        response = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=100-')

        assert response.status_code == status.HTTP_206_PARTIAL_CONTENT
        assert body_of(response) == payload[100:]
        assert response['Content-Range'] == f'bytes 100-{len(payload) - 1}/{len(payload)}'

    def test_serves_a_suffix_byte_range(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """pdf.js reads the trailer from the tail of the file with a suffix range."""
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        payload = body_of(public_client.get(url, REMOTE_ADDR='192.168.1.1'))

        response = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=-50')

        assert response.status_code == status.HTTP_206_PARTIAL_CONTENT
        assert body_of(response) == payload[-50:]
        assert response['Content-Range'] == f'bytes {len(payload) - 50}-{len(payload) - 1}/{len(payload)}'

    def test_rejects_an_unsatisfiable_byte_range(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        payload = body_of(public_client.get(url, REMOTE_ADDR='192.168.1.1'))

        response = public_client.get(
            url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE=f'bytes={len(payload) + 10}-'
        )

        assert response.status_code == status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE
        assert response['Content-Range'] == f'bytes */{len(payload)}'

    def test_ignores_a_multipart_byte_range(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """Multi-range is optional in RFC 9110; fall back to the whole body."""
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        payload = body_of(public_client.get(url, REMOTE_ADDR='192.168.1.1'))

        response = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=0-9,20-29')

        assert response.status_code == status.HTTP_200_OK
        assert body_of(response) == payload

    def test_revalidates_with_an_etag(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)
        first = public_client.get(url, REMOTE_ADDR='192.168.1.1')
        assert first['ETag']

        response = public_client.get(
            url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=first['ETag']
        )

        assert response.status_code == status.HTTP_304_NOT_MODIFIED
        assert response['ETag'] == first['ETag']
        assert response['Cache-Control'] == first['Cache-Control']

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

    def test_generates_the_derivative_only_once_per_viewer(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """Regenerating on every range request would make a large deck a CPU sink."""
        authorize(public_client, watermarked_pdf_link)
        url = URL(watermarked_pdf_link)

        with patch(
            'sharelinks.views._build_pdf_derivative',
            wraps=views._build_pdf_derivative,
        ) as spy:
            public_client.get(url, REMOTE_ADDR='192.168.1.1')
            public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=0-99')
            public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_RANGE='bytes=-50')

        assert spy.call_count == 1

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

        assert data['pdf_preview_url'] == (
            f"http://test.coneshare.com/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/"
        )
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
        assert response.json()['pdf_preview_url'] == (
            f"http://test.coneshare.com/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/"
        )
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

        assert data['pdf_preview_url'] == (
            f"http://test.coneshare.com/api/v1/links/{link.slug}"
            f"/preview-pdf/?dataroom_document_id={ddoc.id}"
        )

    @patch('sharelinks.views.fileserver_client.generate_preview_url')
    def test_honours_a_dataroom_item_watermark_override(
        self, mock_preview_url, public_client, user, dataroom, pdf_document
    ):
        """An item with watermarking turned off and downloads allowed needs no derivative."""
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
        assert data['pdf_preview_url'].endswith(
            f"/api/v1/links/{link.slug}/preview-pdf/?dataroom_document_id={ddoc.id}"
        )
        mock_preview_url.assert_not_called()


class TestParseByteRange:
    """Direct coverage of the range parser's edges, which are awkward to reach via HTTP."""

    @pytest.mark.parametrize(
        'header',
        [
            '', 'items=0-9', 'bytes=0-9,20-29', 'bytes=abc', 'bytes=0',
            # An explicit last-byte-pos below the first is an invalid
            # range-spec; RFC 9110 says ignore the header, not answer 416.
            'bytes=100-50',
        ],
    )
    def test_ignores_headers_it_should_not_act_on(self, header):
        assert views._parse_byte_range(header, 1000) is None

    @pytest.mark.parametrize(
        'header,expected',
        [
            ('bytes=0-99', (0, 99)),
            ('bytes=100-', (100, 999)),
            ('bytes=-50', (950, 999)),
            ('bytes=0-99999', (0, 999)),
            ('bytes=-99999', (0, 999)),
        ],
    )
    def test_resolves_ranges_against_the_body(self, header, expected):
        assert views._parse_byte_range(header, 1000) == expected

    @pytest.mark.parametrize('header', ['bytes=1000-', 'bytes=1500-1600', 'bytes=-0'])
    def test_reports_ranges_outside_the_body(self, header):
        assert views._parse_byte_range(header, 1000) == 'unsatisfiable'

    @pytest.mark.parametrize('header', ['bytes=0-', 'bytes=-50', 'bytes=0-99'])
    def test_reports_every_range_over_an_empty_body(self, header):
        """A zero-length body has no satisfiable range, and must not yield a negative offset."""
        assert views._parse_byte_range(header, 0) == 'unsatisfiable'


@pytest.mark.django_db
@pytest.mark.usefixtures('pdfjs_engine')
class TestWatermarkedPdfAbuseResistance:
    """
    The endpoint caches what it builds, so the number of distinct keys a viewer
    can produce is a memory cost. It should be one per document they can see,
    not one per value they can vary.
    """

    def test_does_not_cache_a_separate_copy_per_ip_when_there_is_no_watermark(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """With no watermark the bytes are identical for everyone; cache once."""
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link)
        _url, mock_get = mock_source_pdf

        for spoofed in ('1.1.1.1', '2.2.2.2', '3.3.3.3'):
            public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP=spoofed)

        assert mock_get.call_count == 1

    def test_does_not_cache_a_separate_copy_per_ip_when_the_watermark_omits_it(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """A template with no {{ip-address}} produces identical bytes per IP."""
        watermarked_pdf_link.watermark_text = "Strictly Confidential"
        watermarked_pdf_link.save()
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        with patch(
            'sharelinks.views._build_pdf_derivative',
            wraps=views._build_pdf_derivative,
        ) as spy:
            for spoofed in ('1.1.1.1', '2.2.2.2', '3.3.3.3'):
                public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP=spoofed)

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
        the number a single session can demand has to be bounded.
        """
        settings.WATERMARKED_PDF_MAX_GENERATIONS = 3
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        codes = [
            public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP=f'10.0.0.{i}').status_code
            for i in range(6)
        ]

        assert codes[:3] == [200, 200, 200]
        assert codes[-1] == status.HTTP_429_TOO_MANY_REQUESTS

    def test_a_capped_session_can_still_reread_what_it_already_has(
        self, public_client, watermarked_pdf_link, mock_source_pdf, settings
    ):
        """The cap must bound new renders, not break an in-progress pdf.js read."""
        settings.WATERMARKED_PDF_MAX_GENERATIONS = 1
        authorize(public_client, watermarked_pdf_link, viewer_email='v@example.com')

        first = public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='10.0.0.1')
        assert first.status_code == status.HTTP_200_OK
        public_client.get(URL(watermarked_pdf_link), HTTP_X_REAL_IP='10.0.0.2')

        again = public_client.get(
            URL(watermarked_pdf_link), HTTP_X_REAL_IP='10.0.0.1', HTTP_RANGE='bytes=0-99'
        )

        assert again.status_code == status.HTTP_206_PARTIAL_CONTENT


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

        assert data['pdf_preview_url'] == (
            f"http://test.coneshare.com/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/"
        )
        mock_preview_url.assert_not_called()

    def test_the_unwatermarked_preview_is_optimized_not_passed_through(
        self, public_client, watermarked_pdf_link, mock_source_pdf
    ):
        """The endpoint must rebuild the file, not proxy the original bytes."""
        watermarked_pdf_link.enable_watermark = False
        watermarked_pdf_link.save()
        mock_source_pdf[1].return_value.content = _uncompressed_pdf(pages=30)
        authorize(public_client, watermarked_pdf_link)

        response = public_client.get(URL(watermarked_pdf_link), REMOTE_ADDR='192.168.1.1')

        body = body_of(response)
        assert response.status_code == status.HTTP_200_OK
        assert body != mock_source_pdf[1].return_value.content, "served the original untouched"
        assert len(body) < len(mock_source_pdf[1].return_value.content) / 2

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
                assert response.json()['pdf_preview_url'] == (
                    f"http://test.coneshare.com/api/v1/links/{watermarked_pdf_link.slug}/preview-pdf/"
                )
