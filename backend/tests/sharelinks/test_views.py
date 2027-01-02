import pytest
import requests
from unittest.mock import patch, mock_open, MagicMock, call
from datetime import timedelta
from rest_framework.test import APIClient

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import override_settings
from rest_framework.settings import api_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.text import get_valid_filename
from rest_framework import status

from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument, DataroomFolder, DataroomItemOrder
from documents.models import Document, DocumentPage, DocumentVersion, Folder
from documents.renderers.base import BasePreviewRenderer
from documents.services import restore_item, soft_delete_document, soft_delete_folder
from sharelinks.models import (DataroomVisit, EmailVerificationToken, PageView,
                               PreviewSession, ShareLink,
                               ShareLinkDataroomSetting, ViewSession, LinkClick)
from sharelinks.serializers import (DocumentViewSessionSerializer,
                                   DataroomViewSessionSerializer,
                                   ViewSessionSerializer,
                                   PageViewSerializer)
from sharelinks.services import get_pages_map_for_sessions
from sharelinks.views import (
    DATAROOM_VIEWDATA_DEFAULT_LIMIT,
    FILESERVER_FETCH_TIMEOUT,
    FLATTEN_PDF_BATCH_TIMEOUT,
    _build_dataroom_breadcrumbs,
    _is_dataroom_folder_path_visible,
    _resolve_dataroom_document_setting,
)
from pathlib import Path
import zipfile
from io import BytesIO
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject, NameObject
try:
    from PIL import Image
except ImportError:
    Image = None

User = get_user_model()

@pytest.fixture
def document_factory(user, organization):
    def _create_document(**kwargs):
        defaults = {
            "created_by": user,
            "organization": organization,
            "status": "ready",
        }
        defaults.update(kwargs)
        doc = Document.objects.create(**defaults)
        DocumentVersion.objects.create(document=doc, version_number=1, is_primary=True, original_storage_key="path/to/original.pdf")
        return doc
    return _create_document


@pytest.fixture
def dataroom_with_link_and_content(user, dataroom, document_factory):
    """
    Sets up a dataroom with a document, a folder, a dataroom document link,
    and a share link for the dataroom.
    """
    doc = document_factory(name="Test Doc.pdf")
    folder = DataroomFolder.objects.create(dataroom=dataroom, name="Test Folder")
    ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=folder)
    link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
    return {
        "link": link,
        "folder": folder,
        "ddoc": ddoc,
        "document": doc,
    }


pytestmark = pytest.mark.django_db


@pytest.mark.django_db
class TestRecordPageView:
    @staticmethod
    def _authorize_link_session(client, link, viewer_email=''):
        session = client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'password_verified': True,
                'email_verified': True,
                'viewer_email': viewer_email,
            }
        }
        session.save()

    def test_record_page_view_success(self, public_client, share_link):
        """Test that a page view is recorded successfully."""
        self._authorize_link_session(public_client, share_link)
        # 1. Create a View session
        view_session = ViewSession.objects.create(share_link=share_link, duration_seconds=10)
        assert PageView.objects.count() == 0

        # 2. Send tracking data
        data = {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5
        }
        response = public_client.post('/api/v1/page-views/record/', data)

        # 3. Assertions
        assert response.status_code == status.HTTP_200_OK
        assert PageView.objects.count() == 1

        page_view = PageView.objects.first()
        assert page_view.view_session == view_session
        assert page_view.page_number == 1
        assert page_view.duration_seconds == 5

        view_session.refresh_from_db()
        assert view_session.duration_seconds == 15  # 10 + 5

    def test_record_page_view_with_scroll_percentage_and_markdown(self, public_client, user):
        """Test recording page view with scroll_percentage on a markdown document."""
        doc = Document.objects.create(name="README.md", type="markdown", created_by=user, organization=user.organization)
        link = ShareLink.objects.create(document=doc, created_by=user)
        self._authorize_link_session(public_client, link)
        view_session = ViewSession.objects.create(share_link=link)

        data = {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 12,
            'scroll_percentage': 85
        }
        response = public_client.post('/api/v1/page-views/record/', data)

        assert response.status_code == status.HTTP_200_OK
        page_view = PageView.objects.get(view_session=view_session)
        assert page_view.page_number == 1
        assert page_view.duration_seconds == 12
        assert page_view.scroll_percentage == 85
        assert page_view.media_type == 'markdown'

        view_session.refresh_from_db()
        assert view_session.completion_rate == 0.85

    def test_record_page_view_with_spreadsheet_document(self, public_client, user):
        """Test recording page view preserves media_type spreadsheet for spreadsheet documents."""
        doc = Document.objects.create(name="Report.xlsx", type="spreadsheet", created_by=user, organization=user.organization)
        link = ShareLink.objects.create(document=doc, created_by=user)
        self._authorize_link_session(public_client, link)
        view_session = ViewSession.objects.create(share_link=link)

        data = {
            'view_session': view_session.id,
            'page_number': 2,
            'duration_seconds': 15,
            'media_type': 'spreadsheet'
        }
        response = public_client.post('/api/v1/page-views/record/', data)

        assert response.status_code == status.HTTP_200_OK
        page_view = PageView.objects.get(view_session=view_session)
        assert page_view.page_number == 2
        assert page_view.duration_seconds == 15
        assert page_view.media_type == 'spreadsheet'

    def test_record_page_view_scroll_percentage_range_validation(self, public_client, user):
        """Test that scroll_percentage outside 0-100 returns 400 Bad Request."""
        doc = Document.objects.create(name="README.md", type="markdown", created_by=user, organization=user.organization)
        link = ShareLink.objects.create(document=doc, created_by=user)
        self._authorize_link_session(public_client, link)
        view_session = ViewSession.objects.create(share_link=link)

        # > 100 should fail
        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5,
            'scroll_percentage': 101
        })
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'scroll_percentage' in response.data

        # < 0 should fail
        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5,
            'scroll_percentage': -1
        })
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'scroll_percentage' in response.data

    def test_record_page_view_markdown_without_scroll_percentage_does_not_set_100_percent(self, public_client, user):
        """Test that markdown document without scroll_percentage does not falsely set completion_rate to 1.0."""
        doc = Document.objects.create(name="README.md", type="markdown", created_by=user, organization=user.organization)
        link = ShareLink.objects.create(document=doc, created_by=user)
        self._authorize_link_session(public_client, link)
        view_session = ViewSession.objects.create(share_link=link)

        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5,
        })
        assert response.status_code == status.HTTP_200_OK

        view_session.refresh_from_db()
        assert view_session.completion_rate is None or view_session.completion_rate == 0.0

    def test_record_page_view_invalid_view_id(self, public_client):
        """Test that recording a page view with an invalid view ID fails."""
        data = {
            'view_session': '01J4Z7YJ8ZJ4Z7YJ8ZJ4Z7YJ8Z',  # A valid but non-existent ULID
            'page_number': 1,
            'duration_seconds': 5
        }
        response = public_client.post('/api/v1/page-views/record/', data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        # It's a validation error because the view does not exist.
        assert 'view_session' in response.data
        assert PageView.objects.count() == 0

    def test_record_page_view_missing_data(self, public_client, share_link):
        """Test that recording a page view with missing data fails."""
        view_session = ViewSession.objects.create(share_link=share_link)
        data = {
            'view_session': view_session.id,
            # 'page_number' is missing
            'duration_seconds': 5
        }
        response = public_client.post('/api/v1/page-views/record/', data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'page_number' in response.data
        assert PageView.objects.count() == 0

    def test_record_page_view_updates_completion_rate(self, public_client, document, share_link):
        """
        Test that recording page views correctly updates the parent ViewSession's
        completion rate.
        """
        # Set the total number of pages on the document
        document.num_pages = 4
        document.save()

        self._authorize_link_session(public_client, share_link)
        view_session = ViewSession.objects.create(share_link=share_link)
        assert view_session.completion_rate == 0.0

        # View page 1
        public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 1, 'duration_seconds': 5
        })
        view_session.refresh_from_db()
        assert view_session.completion_rate == 0.25  # 1 of 4 pages viewed

        # View page 2
        public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 2, 'duration_seconds': 5
        })
        view_session.refresh_from_db()
        assert view_session.completion_rate == 0.50  # 2 of 4 pages viewed

        # View page 1 again (should not increase completion rate)
        public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 1, 'duration_seconds': 10
        })
        view_session.refresh_from_db()
        assert view_session.completion_rate == 0.50  # Still 2 unique pages viewed

        # View page 4
        public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 4, 'duration_seconds': 8
        })
        view_session.refresh_from_db()
        assert view_session.completion_rate == 0.75  # 3 of 4 pages viewed

    def test_record_page_view_with_dataroom_visit(self, public_client, dataroom_with_link_and_content):
        """
        Test that a page view can be correctly associated with a dataroom document visit.
        """
        link = dataroom_with_link_and_content['link']
        ddoc = dataroom_with_link_and_content['ddoc']
        self._authorize_link_session(public_client, link)
        session = ViewSession.objects.create(share_link=link)
        visit = DataroomVisit.objects.create(view_session=session, dataroom_document=ddoc)
        
        assert PageView.objects.count() == 0

        data = {
            'view_session': session.id,
            'page_number': 1,
            'duration_seconds': 15,
            'dataroom_visit': visit.id
        }
        response = public_client.post('/api/v1/page-views/record/', data)
        
        assert response.status_code == status.HTTP_200_OK
        assert PageView.objects.count() == 1
        page_view = PageView.objects.first()
        assert page_view.view_session == session
        assert page_view.dataroom_visit == visit
        assert page_view.page_number == 1
        assert page_view.duration_seconds == 15

    def test_record_page_view_with_mismatched_dataroom_visit_fails(self, public_client, dataroom_with_link_and_content):
        """
        Test that associating a page view with a dataroom visit from a
        different view session is not allowed.
        """
        link = dataroom_with_link_and_content['link']
        ddoc = dataroom_with_link_and_content['ddoc']
        self._authorize_link_session(public_client, link)
        
        # Session A and its visit
        session_a = ViewSession.objects.create(share_link=link)
        visit_from_a = DataroomVisit.objects.create(view_session=session_a, dataroom_document=ddoc)
        
        # Session B (for the same link)
        session_b = ViewSession.objects.create(share_link=link)

        data = {
            'view_session': session_b.id,  # Trying to record for session B
            'page_number': 1,
            'duration_seconds': 15,
            'dataroom_visit': visit_from_a.id  # But using visit from session A
        }
        response = public_client.post('/api/v1/page-views/record/', data)
        
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'dataroom_visit' in response.data
        assert "does not belong to the provided view session" in response.data['dataroom_visit'][0]
        assert PageView.objects.count() == 0

    def test_record_page_view_without_authorized_session_fails(self, public_client, share_link):
        """Test that recording a page view fails when session is not authorized for a protected link."""
        share_link.password = 'testpass'
        share_link.save(update_fields=['password'])

        view_session = ViewSession.objects.create(share_link=share_link)
        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5
        })
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data.get('protectionType') == 'password'
        assert PageView.objects.count() == 0

    def test_record_page_view_inactive_link_fails(self, public_client, share_link):
        """Test that recording a page view fails when the share link is inactive."""
        self._authorize_link_session(public_client, share_link)
        share_link.is_active = False
        share_link.save(update_fields=['is_active'])

        view_session = ViewSession.objects.create(share_link=share_link)
        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5
        })
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.data.get('detail') == 'This link is not available.'

    def test_record_page_view_expired_link_fails(self, public_client, share_link):
        """Test that recording a page view fails when the share link is expired."""
        self._authorize_link_session(public_client, share_link)
        share_link.expires_at = timezone.now() - timedelta(hours=1)
        share_link.save(update_fields=['expires_at'])

        view_session = ViewSession.objects.create(share_link=share_link)
        response = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 5
        })
        assert response.status_code == status.HTTP_410_GONE
        assert response.data.get('message') == 'This link has expired.'

    def test_record_page_view_duration_seconds_bounds(self, public_client, share_link):
        """Test duration_seconds allows zero (fast scroll exit) and enforces upper cap."""
        self._authorize_link_session(public_client, share_link)
        view_session = ViewSession.objects.create(share_link=share_link)

        # 0 seconds should succeed (e.g. fast markdown scroll depth flush)
        resp_zero = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 0
        })
        assert resp_zero.status_code == status.HTTP_200_OK

        # Exceeding 86400 (24h) cap should fail
        resp_over = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id,
            'page_number': 1,
            'duration_seconds': 86401
        })
        assert resp_over.status_code == status.HTTP_400_BAD_REQUEST
        assert 'duration_seconds' in resp_over.data

    def test_record_page_view_numeric_range_validations(self, public_client, share_link):
        """Test range validation bounds on page_number and video numeric telemetry fields."""
        self._authorize_link_session(public_client, share_link)
        view_session = ViewSession.objects.create(share_link=share_link)

        # page_number: 0 (< 1) should fail
        resp = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 0, 'duration_seconds': 5
        })
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'page_number' in resp.data

        # page_number: > 100000 should fail
        resp = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 100001, 'duration_seconds': 5
        })
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'page_number' in resp.data

        # video_volume: > 100 should fail
        resp = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 1, 'duration_seconds': 5, 'video_volume': 101
        })
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'video_volume' in resp.data

        # playback_speed: < 0.1 should fail
        resp = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session.id, 'page_number': 1, 'duration_seconds': 5, 'playback_speed': 0.05
        })
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'playback_speed' in resp.data

    def test_create_session_stores_false_flags_and_rejects_subsequently_added_password(self, public_client, share_link):
        """Test that session flags store False on create, allowing access on unprotected links

        but rejecting subsequent access if a password protection gate is added later.
        """
        # Create view session through endpoint on open link
        resp_create = public_client.post('/api/v1/view-sessions/', {'share_link': share_link.id})
        assert resp_create.status_code == status.HTTP_201_CREATED
        view_session_id = resp_create.data['id']

        # Assert flags in session are False (not prematurely pre-verified)
        auth_status = public_client.session.get('authorized_share_links', {}).get(str(share_link.id), {})
        assert auth_status.get('password_verified') is False
        assert auth_status.get('email_verified') is False

        # Recording page view succeeds while link is unprotected
        resp_view = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session_id, 'page_number': 1, 'duration_seconds': 5
        })
        assert resp_view.status_code == status.HTTP_200_OK

        # Owner adds a password requirement to the link
        share_link.password = 'securepass'
        share_link.save(update_fields=['password'])

        # Subsequent tracking request on existing session is rejected until password is authenticated
        resp_blocked = public_client.post('/api/v1/page-views/record/', {
            'view_session': view_session_id, 'page_number': 1, 'duration_seconds': 5
        })
        assert resp_blocked.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_blocked.data.get('protectionType') == 'password'


@pytest.mark.django_db
class TestRecordLinkClick:
    def test_record_link_click_success(self, public_client, share_link):
        """Test that a link click is recorded successfully."""
        view_session = ViewSession.objects.create(share_link=share_link, duration_seconds=10)
        assert LinkClick.objects.count() == 0

        data = {
            'view_session': view_session.id,
            'url': 'https://google.com',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)

        assert response.status_code == status.HTTP_200_OK
        assert LinkClick.objects.count() == 1

        link_click = LinkClick.objects.first()
        assert link_click.view_session == view_session
        assert link_click.url == 'https://google.com'
        assert link_click.page_number == 1

    def test_record_link_click_dataroom_visit_mismatch(self, public_client, share_link):
        """Test that recording a link click fails if the dataroom visit doesn't belong to the view session."""
        view_session = ViewSession.objects.create(share_link=share_link)
        other_session = ViewSession.objects.create(share_link=share_link)
        
        dataroom_visit = DataroomVisit.objects.create(view_session=other_session)

        data = {
            'view_session': view_session.id,
            'dataroom_visit': dataroom_visit.id,
            'url': 'https://google.com',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'dataroom_visit' in response.data
        assert "does not belong to the provided view session" in response.data['dataroom_visit'][0]
        assert LinkClick.objects.count() == 0

    def test_record_link_click_invalid_url_protocol(self, public_client, share_link):
        """Test that recording a link click with an invalid URL protocol returns 400 Bad Request."""
        view_session = ViewSession.objects.create(share_link=share_link)
        assert LinkClick.objects.count() == 0

        data = {
            'view_session': view_session.id,
            'url': 'javascript:alert(1)',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'url' in response.data
        assert "Only outbound HTTP and HTTPS URLs are allowed" in response.data['url'][0]
        assert LinkClick.objects.count() == 0

    def test_record_link_click_whitespace_bypass(self, public_client, share_link):
        """Test that recording a link click with leading whitespace is validated and rejected if invalid."""
        view_session = ViewSession.objects.create(share_link=share_link)
        data = {
            'view_session': view_session.id,
            'url': '   javascript:alert(1)',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'url' in response.data
        assert "Only outbound HTTP and HTTPS URLs are allowed" in response.data['url'][0]
        assert LinkClick.objects.count() == 0

    def test_record_link_click_data_uri(self, public_client, share_link):
        """Test that recording a link click with data URI is rejected."""
        view_session = ViewSession.objects.create(share_link=share_link)
        data = {
            'view_session': view_session.id,
            'url': 'data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'url' in response.data
        assert "Only outbound HTTP and HTTPS URLs are allowed" in response.data['url'][0]
        assert LinkClick.objects.count() == 0

    def test_record_link_click_http_success(self, public_client, share_link):
        """Test that recording a link click with http protocol succeeds."""
        view_session = ViewSession.objects.create(share_link=share_link)
        data = {
            'view_session': view_session.id,
            'url': 'http://example.com',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_200_OK
        assert LinkClick.objects.count() == 1
        assert LinkClick.objects.first().url == 'http://example.com'

    def test_record_link_click_inactive_link_rejected(self, public_client, share_link):
        """Test that recording a link click for an inactive share link is rejected."""
        share_link.is_active = False
        share_link.save()
        view_session = ViewSession.objects.create(share_link=share_link)
        data = {
            'view_session': view_session.id,
            'url': 'https://google.com',
            'page_number': 1
        }
        response = public_client.post('/api/v1/link-clicks/record/', data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'view_session' in response.data
        assert "inactive or expired" in response.data['view_session'][0]

    def test_record_link_click_enforces_gates_deleted_document_and_page_bounds(
        self, public_client, share_link, user, user2
    ):
        """Link click recording enforces email/password/NDA gates, url/page_number bounds, preview/manager checks, and soft-deleted document checks."""
        share_link.requires_email = True
        share_link.password = 'secret'
        share_link.require_nda = True
        share_link.nda_text = 'Sign NDA'
        share_link.nda_version = 1
        share_link.save()
        view_session = ViewSession.objects.create(share_link=share_link)

        # 1. Blocked before email verification
        resp_email = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 1},
            format='json',
        )
        assert resp_email.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_email.data.get('protectionType') == 'email'
        assert LinkClick.objects.count() == 0

        # 2. Email satisfied, blocked before password verification
        session = public_client.session
        session['authorized_share_links'] = {
            str(share_link.id): {'email_verified': True, 'viewer_email': 'visitor@example.com'}
        }
        session.save()
        resp_pw = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 1},
            format='json',
        )
        assert resp_pw.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_pw.data.get('protectionType') == 'password'

        # 3. Password satisfied, still blocked by NDA gate
        session = public_client.session
        session['authorized_share_links'] = {
            str(share_link.id): {
                'email_verified': True,
                'viewer_email': 'visitor@example.com',
                'password_verified': True,
            }
        }
        session.save()
        resp_nda = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 1},
            format='json',
        )
        assert resp_nda.status_code == status.HTTP_403_FORBIDDEN
        assert resp_nda.data.get('protectionType') == 'nda'

        # 4. Stale/revoked manager session fails closed; valid preview session succeeds
        session = public_client.session
        session['authorized_share_links'] = {
            str(share_link.id): {
                'email_verified': True,
                'email_method': 'owner',
                'authorized_user_id': str(user2.id),
                'password_verified': True,
                'nda_accepted_version': share_link.nda_version,
            }
        }
        session.save()
        resp_revoked = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 1},
            format='json',
        )
        assert resp_revoked.status_code == status.HTTP_401_UNAUTHORIZED

        session = public_client.session
        session['preview_link_id'] = str(share_link.id)
        session['preview_user_id'] = str(user.id)
        session.save()
        resp_preview = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 1},
            format='json',
        )
        assert resp_preview.status_code == status.HTTP_200_OK
        assert LinkClick.objects.count() == 1

        # 5. Clear preview, satisfy all gates; verify url max_length and page_number bounds
        share_link.refresh_from_db()
        session = public_client.session
        session.pop('preview_link_id', None)
        session.pop('preview_user_id', None)
        session['authorized_share_links'] = {
            str(share_link.id): {
                'email_verified': True,
                'viewer_email': 'visitor@example.com',
                'password_verified': True,
                'nda_accepted_version': share_link.nda_version,
            }
        }
        session.save()
        resp_long_url = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com/' + ('a' * 2040), 'page_number': 1},
            format='json',
        )
        assert resp_long_url.status_code == status.HTTP_400_BAD_REQUEST
        assert 'url' in resp_long_url.data

        for bad_page in (0, -1, 100001):
            resp_bad = public_client.post(
                '/api/v1/link-clicks/record/',
                {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': bad_page},
                format='json',
            )
            assert resp_bad.status_code == status.HTTP_400_BAD_REQUEST
            assert 'page_number' in resp_bad.data

        resp_ok = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 2},
            format='json',
        )
        assert resp_ok.status_code == status.HTTP_200_OK
        assert LinkClick.objects.count() == 2

        # 6. Soft-deleted document is rejected with 404
        soft_delete_document(share_link.document, user)
        resp_deleted = public_client.post(
            '/api/v1/link-clicks/record/',
            {'view_session': view_session.id, 'url': 'https://example.com', 'page_number': 3},
            format='json',
        )
        assert resp_deleted.status_code == status.HTTP_404_NOT_FOUND
        assert LinkClick.objects.count() == 2




@pytest.mark.django_db
class TestViewSessionViewSet:
    @patch('sharelinks.views.settings.GEOIP')
    def test_create_view_records_ip_and_user_agent(self, mock_geoip, public_client, share_link):
        """Test that creating a view session records the IP, User-Agent, and location."""
        # Mock the GeoIP2 lookup
        mock_city_data = {
            'city': 'Mountain View',
            'country_name': 'United States',
            'latitude': 37.422,
            'longitude': -122.084,
        }
        mock_geoip.city.return_value = mock_city_data
        assert ViewSession.objects.count() == 0

        user_agent = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/100.0.0.0 Safari/537.36"

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
            HTTP_USER_AGENT=user_agent,
            REMOTE_ADDR='98.137.11.155'  # Example public IP for Yahoo
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert ViewSession.objects.count() == 1

        view_session = ViewSession.objects.first()
        assert view_session.share_link == share_link
        assert view_session.ip_address == '98.137.11.155'
        assert view_session.user_agent == user_agent
        assert view_session.city == 'Mountain View'
        assert view_session.country == 'United States'
        assert view_session.latitude == 37.422
        assert view_session.longitude == -122.084

    @patch('sharelinks.views.settings.GEOIP')
    def test_create_view_records_ip_from_trusted_proxy_x_real_ip(self, mock_geoip, public_client, share_link):
        """Test that X-Real-IP header is respected when sent by a trusted proxy."""
        mock_geoip.city.return_value = {}  # Mock to avoid errors, not testing location here

        real_ip = "1.2.3.4"
        proxy_ip = "127.0.0.1"

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
            HTTP_X_REAL_IP=real_ip,
            REMOTE_ADDR=proxy_ip
        )

        assert response.status_code == status.HTTP_201_CREATED
        view_session = ViewSession.objects.first()
        assert view_session.ip_address == real_ip

    @patch('sharelinks.views.settings.GEOIP')
    def test_create_view_ignores_spoofed_x_real_ip_from_untrusted_remote(self, mock_geoip, public_client, share_link):
        """Test that client-controlled X-Real-IP from untrusted client is ignored."""
        mock_geoip.city.return_value = {}

        spoofed_ip = "203.0.113.7"
        untrusted_remote = "98.137.11.155"

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
            HTTP_X_REAL_IP=spoofed_ip,
            HTTP_X_FORWARDED_FOR=f'{spoofed_ip}, {untrusted_remote}',
            REMOTE_ADDR=untrusted_remote
        )

        assert response.status_code == status.HTTP_201_CREATED
        view_session = ViewSession.objects.first()
        assert view_session.ip_address == untrusted_remote


    @patch('sharelinks.views.settings.GEOIP')
    def test_create_view_handles_geoip_city_none(self, mock_geoip, public_client, share_link):
        """GeoIP may return city=None; this must not cause DB IntegrityError."""
        mock_geoip.city.return_value = {
            'city': None,
            'country_name': 'China',
            'latitude': 34.7732,
            'longitude': 113.722,
        }

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
            REMOTE_ADDR='39.184.107.177'
        )

        assert response.status_code == status.HTTP_201_CREATED
        view_session = ViewSession.objects.get(id=response.data['id'])
        assert view_session.city == ''
        assert view_session.country == 'China'
        assert view_session.latitude == 34.7732
        assert view_session.longitude == 113.722

    def test_record_download_for_view_session(self, public_client, share_link):
        """Test that a download can be recorded for a view session."""
        share_link.allow_download = True
        share_link.save()
        primary_version = share_link.document.versions.filter(is_primary=True).first()
        primary_version.original_storage_key = 'org/doc/original.pdf'
        primary_version.save(update_fields=['original_storage_key'])
        # 1. Create a View session
        view_session = ViewSession.objects.create(share_link=share_link)
        assert view_session.downloaded_at is None

        # 2. Record the download via GET download-file
        url = f'/api/v1/links/{share_link.slug}/download-file/?view_session_id={view_session.id}'
        with patch(
            'sharelinks.views.fileserver_client.generate_download_url',
            return_value='https://files.example.com/download/token',
        ):
            response = public_client.get(url)
            assert response.status_code == status.HTTP_302_FOUND

            # 3. Verify the timestamp is set
            view_session.refresh_from_db()
            assert view_session.downloaded_at is not None
            first_download_time = view_session.downloaded_at

            # 4. Try to download again - top level timestamp remains first download time
            response_2 = public_client.get(url)
            assert response_2.status_code == status.HTTP_302_FOUND
        view_session.refresh_from_db()
        assert view_session.downloaded_at == first_download_time

    def test_record_download_disabled_endpoint_returns_404(self, public_client, share_link):
        """Test that the legacy /record-download/ POST endpoint is disabled and returns 404."""
        view_session = ViewSession.objects.create(share_link=share_link)
        url = f'/api/v1/view-sessions/{view_session.id}/record-download/'
        response = public_client.post(url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_create_view_session_for_authenticated_user_records_email(self, api_client, share_link, user):
        """
        Test that creating a view session as a logged-in user records their email,
        even if the link does not require an email.
        """
        assert ViewSession.objects.count() == 0

        response = api_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
        )

        assert response.status_code == status.HTTP_201_CREATED
        assert ViewSession.objects.count() == 1
        vs = ViewSession.objects.first()
        assert vs.share_link == share_link
        assert vs.viewer_email == user.email

    @patch('sharelinks.views._dispatch_automation_event')
    def test_create_view_session_triggers_email_notification(self, mock_dispatch, public_client, share_link):
        """
        Test that creating a view session for a link triggers dispatch automation.
        """
        share_link.receive_email_notification = True
        share_link.save()

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
        )
        
        assert response.status_code == status.HTTP_201_CREATED
        vs = ViewSession.objects.first()
        assert vs is not None

        mock_dispatch.assert_called_once_with(share_link, 'document_viewed', {'view_session_id': str(vs.id), 'viewer_email': ''}, view_session=vs)

    @patch('sharelinks.views._dispatch_automation_event')
    def test_create_view_session_does_not_trigger_email_notification(self, mock_dispatch, public_client, share_link):
        """
        Test that creating a view session still triggers dispatch automation even if individual notifications are disabled
        (since custom organization rules could still trigger).
        """
        share_link.receive_email_notification = False
        share_link.save()

        response = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id},
        )
        
        assert response.status_code == status.HTTP_201_CREATED
        mock_dispatch.assert_called_once()


@pytest.mark.django_db
class TestShareLinkViewDataView:
    """Tests for the public ShareLinkViewDataView endpoint."""

    @pytest.fixture
    def document_with_pages(self, document):
        """Fixture for a document that has pages."""
        version = document.versions.get(is_primary=True)
        version.has_pages = True
        version.num_pages = 1
        version.save()
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key="pages/shared_1.png"
        )
        document.num_pages = 1
        document.save()
        return document

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_get_share_link_data_with_watermark_direct_document(self, public_client, share_link, document_with_pages):
        """
        Test that requesting a direct document share link with a watermark enabled
        does not crash with a NameError due to the viewer_email variable.
        """
        # Setup: Enable watermark on a direct document link
        share_link.enable_watermark = True
        share_link.watermark_text = "Test Watermark {{email}}"
        share_link.save()

        # Action: Request the view data
        # This will crash with a NameError if viewer_email is not defined in the direct document path.
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')

        # Assertions
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['link_settings']['enable_watermark'] is True
        assert data['link_settings']['watermark_text'] == "Test Watermark {{email}}"
        assert data['link_settings']['resolved_watermark_text'] == "Test Watermark N/A"

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_get_share_link_data_success(self, public_client, share_link, document_with_pages):
        """
        Test successful retrieval of public share link data, ensuring it
        returns secure, proxied page URLs instead of direct storage links.
        """
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['id'] == str(document_with_pages.id)
        assert data['name'] == document_with_pages.name
        assert data['num_pages'] == 1
        assert len(data['pages']) == 1

        expected_url = f"http://test.coneshare.com/api/v1/links/{share_link.slug}/page/1/"
        assert data['pages'][0]['url'] == expected_url
        assert data['link_settings']['allow_download'] == share_link.allow_download

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_get_share_link_data_markdown_document(self, public_client, user):
        """Test retrieval of share link data for markdown document exposes markdown_preview_url."""
        doc = Document.objects.create(name="README.md", type="markdown", status="ready", created_by=user, organization=user.organization)
        DocumentVersion.objects.create(
            document=doc, version_number=1, is_primary=True, original_storage_key="org_1/notes.md",
            content_type="text/markdown", file_size=1024, render_status="ready"
        )
        link = ShareLink.objects.create(document=doc, created_by=user)

        with patch('documents.fileserver.fileserver_client.generate_preview_url', return_value="http://test.coneshare.com/files/preview/abc123"):
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['preview_mode'] == 'markdown'
        assert data['preview_status'] == 'ready'
        assert data['markdown_preview_url'] == "http://test.coneshare.com/files/preview/abc123"
        assert data['pages'] == []

    @override_settings(SITE_DOMAIN="http://test.coneshare.com", ENABLE_VIDEO_PREVIEW=True)
    def test_get_share_link_data_video_stream_ttl(self, public_client, user):
        """Test that video stream URL generation passes extended TTL calculated from video length."""
        doc = Document.objects.create(
            name="presentation.mp4",
            type="video",
            status="ready",
            created_by=user,
            organization=user.organization,
        )
        version = DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            is_primary=True,
            original_storage_key="org_1/presentation.mp4",
            storage_key="org_1/hls/presentation_hls",
            content_type="video/mp4",
            file_size=1024 * 1024,
            render_status="ready",
            length=18000,  # 5 hours
        )
        link = ShareLink.objects.create(document=doc, created_by=user)

        with patch('sharelinks.views.fileserver_client.generate_preview_url', return_value="http://test.coneshare.com/files/preview/stream123") as mock_preview_url:
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
            assert response.status_code == status.HTTP_200_OK
            data = response.json()
            assert data['preview_mode'] == 'video'
            assert data['video_preview_url'] == "http://test.coneshare.com/files/preview/stream123/playlist.m3u8"
            mock_preview_url.assert_called_with("org_1/hls/presentation_hls", is_internal=False, expiry_seconds=21600)

            # Test short duration falls back to 14400 (4 hours)
            version.length = 300
            version.save()
            mock_preview_url.reset_mock()

            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
            assert response.status_code == status.HTTP_200_OK
            mock_preview_url.assert_called_with("org_1/hls/presentation_hls", is_internal=False, expiry_seconds=14400)

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_share_link_data_includes_download_url(self, mock_fs_download_url, public_client, share_link):
        """Test that the view data includes a correctly constructed download_url."""
        # Setup
        primary_version = share_link.document.versions.get(is_primary=True)
        primary_version.original_storage_key = "path/to/original.pdf"
        primary_version.save()
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"

        # Action
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')

        # Assertions
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "download_url" in data
        assert data["download_url"] == "http://test.coneshare.com/files/download/some-token"

        mock_fs_download_url.assert_called_once_with("path/to/original.pdf", is_internal=False, filename=share_link.document.name)

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_share_link_data_uses_version_filename_when_different_from_doc_name(
        self, mock_fs_download_url, public_client, share_link
    ):
        """Test that download_url uses the active version's file name rather than parent document name."""
        primary_version = share_link.document.versions.get(is_primary=True)
        primary_version.original_storage_key = "path/to/video.mp4"
        primary_version.type = "video"
        primary_version.metadata = {"file_name": "clip.mp4"}
        primary_version.save()
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/video-token"

        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        assert mock_fs_download_url.call_args == call(
            "path/to/video.mp4", is_internal=False, filename="clip.mp4"
        )

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('documents.fileserver.fileserver_client.generate_download_url')
    def test_get_share_link_data_for_spreadsheet(self, mock_fs_download_url, public_client, user):
        """Test that public share link returns spreadsheet_preview_url and preview_mode='spreadsheet'."""
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/sheet.json"
        doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="forecast.xlsx",
            type="spreadsheet",
            status="ready",
            num_pages=3
        )
        ver = DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            type="spreadsheet",
            is_primary=True,
            has_pages=False,
            num_pages=3,
            storage_key="documents/1/forecast_spreadsheet.json",
            original_storage_key="documents/1/forecast.xlsx",
            render_status="ready"
        )
        link = ShareLink.objects.create(
            created_by=user,
            document=doc,
            slug="sheet-slug-123"
        )
        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['type'] == 'spreadsheet'
        assert data['preview_mode'] == 'spreadsheet'
        assert data['preview_status'] == 'ready'
        assert data['spreadsheet_preview_url'] == "http://test.coneshare.com/files/download/sheet.json"
        assert data['num_pages'] == 3

    @patch.object(BasePreviewRenderer, 'enqueue_render_task')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_share_link_data_hides_download_url_when_downloads_disabled(
        self, mock_fs_download_url, mock_enqueue_preview, public_client, share_link
    ):
        """Pending lazy previews must not expose original-file URLs when downloads are disabled."""
        share_link.allow_download = False
        share_link.save()

        document = share_link.document
        document.type = 'pdf'
        document.content_type = 'application/pdf'
        document.download_only = False
        document.save()

        primary_version = document.versions.get(is_primary=True)
        primary_version.original_storage_key = "path/to/original.pdf"
        primary_version.storage_key = "path/to/original.pdf"
        primary_version.type = 'pdf'
        primary_version.render_status = DocumentVersion.RENDER_NOT_GENERATED
        primary_version.has_pages = False
        primary_version.save()
        mock_fs_download_url.return_value = 'https://...'
        mock_enqueue_preview.return_value = DocumentVersion.RENDER_QUEUED

        with override_settings(PDF_PREVIEW_ENGINE='server_pages'):
            response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')

            assert response.status_code == status.HTTP_200_OK
            data = response.json()
            assert data["preview_status"] == "processing"
            assert data["download_url"] is None
            mock_enqueue_preview.assert_called_once_with(primary_version)
            mock_fs_download_url.assert_not_called()

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_get_share_link_data_for_image_document(self, public_client, image_document_with_content, user):
        """
        Test successful retrieval of share link data for an image, ensuring it
        returns a secure, proxied page URL.
        """
        # Setup
        image_share_link = ShareLink.objects.create(
            document=image_document_with_content,
            created_by=user
        )

        # Action
        response = public_client.get(f'/api/v1/links/{image_share_link.slug}/view-data/')

        # Assertions
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['id'] == str(image_document_with_content.id)
        assert data['type'] == 'image'
        assert data['num_pages'] == 1
        assert len(data['pages']) == 1

        page_data = data['pages'][0]
        assert page_data['page_number'] == 1

        expected_url = f"http://test.coneshare.com/api/v1/links/{image_share_link.slug}/page/1/"
        assert page_data['url'] == expected_url

    def test_get_share_link_data_not_found(self, public_client):
        """Test getting a link with a non-existent slug returns 404."""
        response = public_client.get('/api/v1/links/non-existent-slug/view-data/')
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_get_share_link_data_inactive(self, public_client, share_link):
        """Test that an inactive link returns 404."""
        share_link.is_active = False
        share_link.save()
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.json()["message"] == "This link is not available."

    def test_get_share_link_data_expired(self, public_client, share_link):
        """Test that an expired link returns 410 Gone."""
        share_link.expires_at = timezone.now() - timedelta(days=1)
        share_link.save()
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_410_GONE

    def test_get_share_link_data_password_protected(self, public_client, share_link_with_password):
        """Test that a password-protected link returns 401 Unauthorized."""
        response = public_client.get(f'/api/v1/links/{share_link_with_password.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_get_share_link_data_dataroom_catalog_populates_effective_watermark_text(self, public_client, dataroom, user):
        """
        Verify that fetching dataroom catalog view data populates effective and resolved
        watermark text when enable_watermark=True but watermark_text is empty.
        """
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="",
        )
        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['link_type'] == 'dataroom'
        link_settings = data['link_settings']
        assert link_settings['enable_watermark'] is True
        assert link_settings['watermark_text'] == 'CONFIDENTIAL - {{email}}'
        assert link_settings['resolved_watermark_text'] != ''

    def test_get_share_link_data_dataroom_catalog_gates_allow_download_on_watermark_size_and_video(
        self, public_client, dataroom, user, document_factory
    ):
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            allow_download=True,
            enable_watermark=True,
        )

        # 1. Normal PDF within size limit
        doc_normal = document_factory(name="Normal.pdf", type='pdf')
        v_normal = doc_normal.versions.filter(is_primary=True).first()
        v_normal.file_size = 5 * 1024 * 1024  # 5 MB
        v_normal.save()
        ddoc_normal = DataroomDocument.objects.create(dataroom=dataroom, document=doc_normal)

        # 2. Oversized PDF exceeding max watermark limit (100 MB)
        doc_oversized = document_factory(name="Oversized.pdf", type='pdf')
        v_oversized = doc_oversized.versions.filter(is_primary=True).first()
        v_oversized.file_size = 150 * 1024 * 1024  # 150 MB
        v_oversized.save()
        ddoc_oversized = DataroomDocument.objects.create(dataroom=dataroom, document=doc_oversized)

        # 3. Video (cannot be watermarked, so allow_download must be False)
        doc_video = document_factory(name="Movie.mp4", type='video')
        v_video = doc_video.versions.filter(is_primary=True).first()
        v_video.file_size = 20 * 1024 * 1024
        v_video.save()
        ddoc_video = DataroomDocument.objects.create(dataroom=dataroom, document=doc_video)

        # 4. Folder
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Presentations")

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        items = data['items']

        doc_map = {item['id']: item for item in items if item['type'] == 'document'}
        folder_map = {item['id']: item for item in items if item['type'] == 'folder'}

        # Normal PDF must allow download
        assert doc_map[str(ddoc_normal.id)]['allow_download'] is True
        # Oversized PDF must have allow_download forced to False
        assert doc_map[str(ddoc_oversized.id)]['allow_download'] is False
        # Video in watermark link must have allow_download forced to False
        assert doc_map[str(ddoc_video.id)]['allow_download'] is False
        # Folder must have allow_download True (since link.allow_download is True)
        assert folder_map[str(folder.id)]['allow_download'] is True

    def test_get_share_link_data_dataroom_catalog_gates_allow_download_on_link_allow_download_false(
        self, public_client, dataroom, user, document_factory
    ):
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            allow_download=False,
            enable_watermark=False,
        )

        doc = document_factory(name="Doc.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc)
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Docs")

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        items = data['items']

        for item in items:
            assert item['allow_download'] is False


@pytest.mark.django_db
class TestDataroomVisitTracking:
    @pytest.fixture
    def dataroom_link_with_content(self, user, dataroom, document_factory):
        doc = document_factory(name="Test Doc.pdf")
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Test Folder")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=folder)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        session = ViewSession.objects.create(share_link=link)
        return {
            "session": session,
            "folder": folder,
            "ddoc": ddoc,
        }

    def test_record_dataroom_document_visit(self, public_client, dataroom_link_with_content):
        """
        Test that a visit to a dataroom document is recorded and the created
        object is returned.
        """
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        
        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_document_id': str(ddoc.id)}
        
        assert DataroomVisit.objects.count() == 0
        response = public_client.post(url, data)
        
        assert response.status_code == status.HTTP_201_CREATED
        assert DataroomVisit.objects.count() == 1
        visit = DataroomVisit.objects.first()
        assert visit.view_session == session
        assert visit.dataroom_document == ddoc
        assert visit.dataroom_folder is None

        # Check response data
        response_data = response.json()
        assert response_data['id'] == str(visit.id)
        assert response_data['dataroom_document_id'] == str(ddoc.id)
        assert response_data['item_type'] == 'document'
        assert response_data['item_name'] == ddoc.document.name
        assert response_data['item_path'] == '/Test Folder'
        assert response_data['item_status'] == 'active'

    def test_record_dataroom_folder_visit(self, public_client, dataroom_link_with_content):
        """Test that a visit to a dataroom folder is recorded."""
        session = dataroom_link_with_content['session']
        folder = dataroom_link_with_content['folder']
        
        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_folder_id': str(folder.id)}
        
        assert DataroomVisit.objects.count() == 0
        response = public_client.post(url, data)
        
        assert response.status_code == status.HTTP_201_CREATED
        assert DataroomVisit.objects.count() == 1
        visit = DataroomVisit.objects.first()
        assert visit.view_session == session
        assert visit.dataroom_folder == folder
        assert visit.dataroom_document is None
        assert visit.item_type == 'folder'
        assert visit.item_name == folder.name
        assert visit.item_path == '/Test Folder'

        response_data = response.json()
        assert response_data['item_type'] == 'folder'
        assert response_data['item_name'] == folder.name
        assert response_data['item_path'] == '/Test Folder'
        assert response_data['item_status'] == 'active'

    def test_folder_get_full_path_hierarchy(self, dataroom):
        """Test hierarchical path calculation on DataroomFolder."""
        root = DataroomFolder.objects.create(dataroom=dataroom, name="Financials")
        sub1 = DataroomFolder.objects.create(dataroom=dataroom, parent=root, name="2026")
        sub2 = DataroomFolder.objects.create(dataroom=dataroom, parent=sub1, name="Q1")

        assert root.get_full_path() == "/Financials"
        assert sub1.get_full_path() == "/Financials/2026"
        assert sub2.get_full_path() == "/Financials/2026/Q1"

    def test_audit_trail_preserved_when_dataroom_document_deleted(self, api_client, dataroom_link_with_content):
        """
        Test that deleting a DataroomDocument preserves the historical document name,
        type, and path in the activity log, with item_status='deleted'.
        """
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        link = session.share_link
        doc_name = ddoc.document.name

        visit = DataroomVisit.objects.create(view_session=session, dataroom_document=ddoc)
        assert visit.item_name == doc_name
        assert visit.item_path == "/Test Folder"
        assert visit.document_type == ddoc.document.type

        # Now delete the dataroom document (simulates removal from room)
        ddoc.delete()

        # Fetch the session via API as the owner
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = data['results'][0]['dataroom_visits'][0]

        # Audit trail must preserve original metadata even though FK was set to NULL
        assert visit_data['dataroom_document_id'] is None
        assert visit_data['dataroom_document_name'] == doc_name
        assert visit_data['item_name'] == doc_name
        assert visit_data['item_path'] == "/Test Folder"
        assert visit_data['item_status'] == 'deleted'

    def test_audit_trail_when_dataroom_document_renamed(self, api_client, dataroom_link_with_content):
        """
        Test that renaming a DataroomDocument preserves the original historical name,
        reports the current live name, and sets item_status='renamed'.
        """
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        link = session.share_link
        original_name = ddoc.document.name

        visit = DataroomVisit.objects.create(view_session=session, dataroom_document=ddoc)
        assert visit.item_name == original_name

        # Rename the dataroom document alias
        ddoc.name = "Renamed Contract.pdf"
        ddoc.save()

        # Fetch the session via API as the owner
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = data['results'][0]['dataroom_visits'][0]

        assert visit_data['dataroom_document_name'] == "Renamed Contract.pdf"
        assert visit_data['item_name'] == original_name
        assert visit_data['item_status'] == 'renamed'

    def test_audit_trail_preserved_when_dataroom_folder_deleted(self, api_client, dataroom_link_with_content):
        """
        Test that deleting a DataroomFolder preserves the historical folder name,
        type, and path in the activity log, with item_status='deleted'.
        """
        session = dataroom_link_with_content['session']
        folder = dataroom_link_with_content['folder']
        link = session.share_link
        folder_name = folder.name

        visit = DataroomVisit.objects.create(view_session=session, dataroom_folder=folder)
        assert visit.item_name == folder_name
        assert visit.item_type == 'folder'

        # Delete the folder
        folder.delete()

        # Fetch the session via API
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = data['results'][0]['dataroom_visits'][0]

        assert visit_data['dataroom_folder_id'] is None
        assert visit_data['dataroom_folder_name'] == folder_name
        assert visit_data['item_name'] == folder_name
        assert visit_data['item_status'] == 'deleted'

    def test_audit_trail_when_dataroom_folder_renamed(self, api_client, dataroom_link_with_content):
        """
        Test that renaming a DataroomFolder reports the live folder name,
        preserves the original snapshot name, and sets item_status='renamed'.
        """
        session = dataroom_link_with_content['session']
        folder = dataroom_link_with_content['folder']
        link = session.share_link
        original_name = folder.name

        visit = DataroomVisit.objects.create(view_session=session, dataroom_folder=folder)
        assert visit.item_name == original_name

        # Rename the folder
        folder.name = "2026 Archived Financials"
        folder.save()

        # Fetch the session via API
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = data['results'][0]['dataroom_visits'][0]

        assert visit_data['dataroom_folder_name'] == "2026 Archived Financials"
        assert visit_data['item_name'] == original_name
        assert visit_data['item_status'] == 'renamed'

    def test_audit_trail_preserved_when_dataroom_document_moved(self, api_client, dataroom_link_with_content, dataroom):
        """
        Test that moving a document to a different folder preserves the historical item_path
        in the activity log.
        """
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        link = session.share_link

        visit = DataroomVisit.objects.create(view_session=session, dataroom_document=ddoc)
        assert visit.item_path == "/Test Folder"

        # Move document to a new folder
        new_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Archive")
        ddoc.folder = new_folder
        ddoc.save()

        # Fetch session via API
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = data['results'][0]['dataroom_visits'][0]

        # Audit trail must preserve the path at time of access
        assert visit_data['item_path'] == "/Test Folder"

    def test_audit_trail_preserved_when_dataroom_folder_moved(self, api_client, dataroom_link_with_content, dataroom):
        """
        Test that moving a folder to a different parent preserves the historical item_path
        in the activity log.
        """
        session = dataroom_link_with_content['session']
        link = session.share_link

        parent_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Parent")
        child_folder = DataroomFolder.objects.create(dataroom=dataroom, parent=parent_folder, name="Child")

        visit = DataroomVisit.objects.create(view_session=session, dataroom_folder=child_folder)
        assert visit.item_path == "/Parent/Child"

        # Move child_folder to a different parent folder
        new_parent = DataroomFolder.objects.create(dataroom=dataroom, name="Archive")
        child_folder.parent = new_parent
        child_folder.save()

        # Fetch session via API
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = [v for v in data['results'][0]['dataroom_visits'] if v['id'] == str(visit.id)][0]

        # Audit trail must preserve the original historical path
        assert visit_data['item_path'] == "/Parent/Child"

    def test_audit_trail_root_dataroom_download_item_status(self, api_client, dataroom_link_with_content):
        """
        Validate that a root dataroom archive download visit (item_path='/' and dataroom_folder=None)
        reports item_status='active' when the dataroom exists, rather than 'deleted'.
        """
        session = dataroom_link_with_content['session']
        link = session.share_link
        dataroom = link.dataroom
        now = timezone.now()

        visit = DataroomVisit.objects.create(
            view_session=session,
            item_type='folder',
            item_name=dataroom.name,
            item_path='/',
            visited_at=now,
            downloaded_at=now,
        )

        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = [v for v in data['results'][0]['dataroom_visits'] if v['id'] == str(visit.id)][0]

        assert visit_data['item_status'] == 'active'
        assert visit_data['dataroom_folder_name'] == dataroom.name
        assert visit_data['item_name'] == dataroom.name

    def test_audit_trail_root_dataroom_download_when_renamed(self, api_client, dataroom_link_with_content):
        """
        Validate that renaming the dataroom sets item_status='renamed' while preserving original item_name.
        """
        session = dataroom_link_with_content['session']
        link = session.share_link
        dataroom = link.dataroom
        original_name = dataroom.name
        now = timezone.now()

        visit = DataroomVisit.objects.create(
            view_session=session,
            item_type='folder',
            item_name=original_name,
            item_path='/',
            visited_at=now,
            downloaded_at=now,
        )

        dataroom.name = "Renamed Project"
        dataroom.save()

        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        visit_data = [v for v in data['results'][0]['dataroom_visits'] if v['id'] == str(visit.id)][0]

        assert visit_data['item_status'] == 'renamed'
        assert visit_data['dataroom_folder_name'] == "Renamed Project"
        assert visit_data['item_name'] == original_name

    def test_record_visit_for_hidden_document_fails_with_404(self, public_client, dataroom_link_with_content):
        """Test that recording a visit for a document with is_visible=False fails with 404."""
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        link = session.share_link

        # Hide the document on this share link
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.is_visible = False
        setting.save()

        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_document_id': str(ddoc.id)}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert DataroomVisit.objects.filter(view_session=session).count() == 0

    def test_record_visit_for_document_in_hidden_folder_fails_with_404(self, public_client, dataroom_link_with_content):
        """Test that recording a visit for a document inside a hidden folder fails with 404."""
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        folder = dataroom_link_with_content['folder']
        link = session.share_link

        # Hide the parent folder on this share link
        folder_setting = link.dataroom_settings.get(dataroom_folder=folder)
        folder_setting.is_visible = False
        folder_setting.save()

        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_document_id': str(ddoc.id)}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert DataroomVisit.objects.filter(view_session=session).count() == 0

    def test_record_visit_for_hidden_folder_fails_with_404(self, public_client, dataroom_link_with_content):
        """Test that recording a visit for a hidden folder fails with 404."""
        session = dataroom_link_with_content['session']
        folder = dataroom_link_with_content['folder']
        link = session.share_link

        # Hide the folder on this share link
        folder_setting = link.dataroom_settings.get(dataroom_folder=folder)
        folder_setting.is_visible = False
        folder_setting.save()

        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_folder_id': str(folder.id)}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert DataroomVisit.objects.filter(view_session=session).count() == 0

    def test_record_visit_deeply_nested_document_path(self, public_client, dataroom_link_with_content, dataroom, document):
        """Test that recording a visit for a deeply nested document correctly resolves full path without error."""
        session = dataroom_link_with_content['session']
        link = session.share_link

        l1 = DataroomFolder.objects.create(dataroom=dataroom, name="Level1")
        l2 = DataroomFolder.objects.create(dataroom=dataroom, parent=l1, name="Level2")
        l3 = DataroomFolder.objects.create(dataroom=dataroom, parent=l2, name="Level3")
        l4 = DataroomFolder.objects.create(dataroom=dataroom, parent=l3, name="Level4")
        deep_doc = DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=l4, name="Nested Doc")
        # Note: signals already created ShareLinkDataroomSetting with is_visible=True for link

        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_document_id': str(deep_doc.id)}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_201_CREATED
        res_data = response.json()
        assert res_data['item_name'] == "Nested Doc"
        assert res_data['item_path'] == "/Level1/Level2/Level3/Level4"

    def test_record_visit_for_non_dataroom_link_fails(self, public_client, share_link):
        """Test that recording a visit fails for a regular document share link."""
        session = ViewSession.objects.create(share_link=share_link)
        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_folder_id': 'some_id'}
        response = public_client.post(url, data)
        
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_record_visit_with_invalid_id_fails(self, public_client, dataroom_link_with_content):
        """Test recording a visit with an ID for an item not in the dataroom fails."""
        session = dataroom_link_with_content['session']
        
        url = f'/api/v1/view-sessions/{session.id}/record-visit/'
        data = {'dataroom_document_id': 'ddoc_00000000000000000000000000'}
        response = public_client.post(url, data)
        
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_record_visit_enforces_link_lifecycle_and_access_gates(
        self, public_client, dataroom_link_with_content, user, user2
    ):
        """record-visit enforces email/password/NDA gates, preview/manager checks, expiration, and active status without leaking item metadata."""
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        folder = dataroom_link_with_content['folder']
        link = session.share_link
        url = f'/api/v1/view-sessions/{session.id}/record-visit/'

        # 1. Email gate blocks visit and does not echo item name/path
        link.requires_email = True
        link.password = 'secret'
        link.save(update_fields=['requires_email', 'password'])
        resp_email = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_email.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_email.data.get('protectionType') == 'email'
        assert ddoc.document.name not in str(resp_email.content)
        assert folder.name not in str(resp_email.content)
        assert DataroomVisit.objects.count() == 0

        # 2. Email satisfied, password gate blocks visit
        sess = public_client.session
        sess['authorized_share_links'] = {
            str(link.id): {'email_verified': True, 'viewer_email': 'visitor@example.com'}
        }
        sess.save()
        resp_pw = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_pw.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_pw.data.get('protectionType') == 'password'
        assert ddoc.document.name not in str(resp_pw.content)
        assert folder.name not in str(resp_pw.content)

        # 3. NDA gate blocks visit even after email and password are verified
        link.require_nda = True
        link.nda_text = 'Sign NDA'
        link.nda_version = 1
        link.save(update_fields=['require_nda', 'nda_text', 'nda_version'])
        sess = public_client.session
        sess['authorized_share_links'] = {
            str(link.id): {
                'email_verified': True,
                'viewer_email': 'visitor@example.com',
                'password_verified': True,
            }
        }
        sess.save()
        resp_nda = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_nda.status_code == status.HTTP_403_FORBIDDEN
        assert resp_nda.data.get('protectionType') == 'nda'

        # 4. Stale manager session fails closed; valid preview session succeeds
        sess = public_client.session
        sess['authorized_share_links'] = {
            str(link.id): {
                'email_verified': True,
                'email_method': 'owner',
                'authorized_user_id': str(user2.id),
                'password_verified': True,
                'nda_accepted_version': link.nda_version,
            }
        }
        sess.save()
        resp_revoked = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_revoked.status_code == status.HTTP_401_UNAUTHORIZED

        sess = public_client.session
        sess['preview_link_id'] = str(link.id)
        sess['preview_user_id'] = str(user.id)
        sess.save()
        resp_preview = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_preview.status_code == status.HTTP_201_CREATED
        assert DataroomVisit.objects.count() == 1

        # 5. Clear preview; expired link returns 410
        link.refresh_from_db()
        sess = public_client.session
        sess.pop('preview_link_id', None)
        sess.pop('preview_user_id', None)
        sess['authorized_share_links'] = {
            str(link.id): {
                'email_verified': True,
                'viewer_email': 'visitor@example.com',
                'password_verified': True,
                'nda_accepted_version': link.nda_version,
            }
        }
        sess.save()
        link.expires_at = timezone.now() - timedelta(hours=1)
        link.save(update_fields=['expires_at'])
        resp_exp = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_exp.status_code == status.HTTP_410_GONE

        # 6. Inactive link returns 404
        link.expires_at = None
        link.is_active = False
        link.save(update_fields=['expires_at', 'is_active'])
        resp_inactive = public_client.post(url, {'dataroom_document_id': str(ddoc.id)}, format='json')
        assert resp_inactive.status_code == status.HTTP_404_NOT_FOUND
        assert DataroomVisit.objects.count() == 1

    def test_view_sessions_for_dataroom_includes_page_views(self, api_client, dataroom_link_with_content):
        """
        Test that the view-sessions endpoint for a dataroom share link correctly
        serializes nested page views within each dataroom visit.
        """
        session = dataroom_link_with_content['session']
        ddoc = dataroom_link_with_content['ddoc']
        link = dataroom_link_with_content['session'].share_link

        # Create a visit and a page view for it
        visit = DataroomVisit.objects.create(view_session=session, dataroom_document=ddoc)
        PageView.objects.create(
            view_session=session,
            dataroom_visit=visit,
            page_number=1,
            duration_seconds=30
        )
        
        # The user who created the link is fetching the sessions
        url = f'/api/v1/share-links/{link.id}/view-sessions/'
        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['count'] == 1
        
        session_data = data['results'][0]
        assert 'dataroom_visits' in session_data
        assert len(session_data['dataroom_visits']) == 1
        
        visit_data = session_data['dataroom_visits'][0]
        assert 'page_views' in visit_data
        assert len(visit_data['page_views']) == 1
        
        page_view_data = visit_data['page_views'][0]
        assert page_view_data['page_number'] == 1
        assert page_view_data['duration_seconds'] == 30

    def test_get_share_link_data_document_not_ready(self, public_client, share_link, document):
        """Test link for a document that isn't ready returns 400."""
        document.status = 'processing'
        document.save()
        response = public_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_get_dataroom_link_data_hides_content_in_invisible_folder(self, public_client, user, organization, document_factory):
        """
        Test that if a folder is invisible, its contents are not shown in the
        public view data, regardless of their individual visibility settings.
        """
        # 1. Setup Dataroom and content
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        parent_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Parent Folder")
        sub_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Subfolder", parent=parent_folder)
        doc_in_subfolder = document_factory(name="Secret.pdf")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc_in_subfolder, folder=sub_folder)

        # 2. Create share link (this will trigger signal to create settings)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        
        # 3. Update settings: make parent folder invisible, but document and subfolder visible
        parent_folder_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_folder=parent_folder)
        parent_folder_setting.is_visible = False
        parent_folder_setting.save()

        doc_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc)
        doc_setting.is_visible = True
        doc_setting.save()

        sub_folder_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_folder=sub_folder)
        sub_folder_setting.is_visible = True
        sub_folder_setting.save()
        
        # 4. Access public data
        url = f'/api/v1/links/{link.slug}/view-data/'
        response = public_client.get(url)
        
        # 5. Assertions
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        
        # The parent folder and its children (subfolder and document) should not be present
        item_names = {item.get('name') for item in data['items']}

        assert "Parent Folder" not in item_names
        assert "Subfolder" not in item_names
        assert "Secret.pdf" not in item_names

    def test_view_data_with_duplicate_dataroom_setting_does_not_500(
        self, public_client, user, organization, document_factory
    ):
        """Bug 6: If duplicate ShareLinkDataroomSetting records exist, view-data must not crash with MultipleObjectsReturned 500."""
        dataroom = Dataroom.objects.create(name="Duplicate Settings Dataroom", created_by=user, organization=organization)
        doc = document_factory(name="Doc.pdf")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=None)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # Signal already created one setting row
        setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc)

        # Test defensive resolution: simulate multiple matching records in the queryset
        mock_qs = MagicMock()
        mock_qs.filter.return_value = mock_qs
        mock_qs.order_by.return_value.first.return_value = setting

        with patch.object(type(link.dataroom_settings), 'select_related', return_value=mock_qs):
            resolved = _resolve_dataroom_document_setting(link, str(ddoc.id))
            assert resolved == setting

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}')
        assert response.status_code == status.HTTP_200_OK


    def test_get_dataroom_link_data_root_scope_returns_only_root_direct_children(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        root_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Root Folder")
        child_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Child Folder", parent=root_folder)
        root_doc = document_factory(name="Root Doc.pdf")
        child_doc = document_factory(name="Child Doc.pdf")
        DataroomDocument.objects.create(dataroom=dataroom, document=root_doc, folder=None)
        DataroomDocument.objects.create(dataroom=dataroom, document=child_doc, folder=child_folder)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        assert data['current_parent_id'] is None
        assert data['breadcrumbs'] == []
        assert data['updated_at'] == dataroom.updated_at.isoformat()
        assert data['link_settings']['require_nda'] is False
        assert data['link_settings']['has_password'] is False
        assert data['link_settings']['is_restricted'] is False
        item_names = {item['name'] for item in data['items']}
        assert item_names == {"Root Folder", "Root Doc.pdf"}

    def test_get_dataroom_link_data_nested_scope_returns_direct_children(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        parent = DataroomFolder.objects.create(dataroom=dataroom, name="Parent")
        child_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Child Folder", parent=parent)
        child_doc = document_factory(name="Child Doc.pdf")
        grandchild_doc = document_factory(name="Grandchild Doc.pdf")
        child_ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=child_doc, folder=parent)
        DataroomDocument.objects.create(dataroom=dataroom, document=grandchild_doc, folder=child_folder)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?parent_id={parent.id}')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        assert data['current_parent_id'] == str(parent.id)
        assert data['breadcrumbs'] == [{'id': str(parent.id), 'name': 'Parent'}]
        assert data['updated_at'] == dataroom.updated_at.isoformat()
        ids = {(item['type'], item['id']) for item in data['items']}
        assert ('folder', str(child_folder.id)) in ids
        assert ('document', str(child_ddoc.id)) in ids
        assert len(ids) == 2

    def test_get_dataroom_link_data_folder_item_count_respects_visibility_and_soft_delete(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Counts Dataroom", created_by=user, organization=organization)
        other_dataroom = Dataroom.objects.create(name="Other Dataroom", created_by=user, organization=organization)

        folder_a = DataroomFolder.objects.create(dataroom=dataroom, name="Folder A")
        empty_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Empty Folder")
        visible_sub = DataroomFolder.objects.create(dataroom=dataroom, name="Visible Sub", parent=folder_a)
        hidden_sub = DataroomFolder.objects.create(dataroom=dataroom, name="Hidden Sub", parent=folder_a)
        DataroomFolder.objects.create(dataroom=other_dataroom, name="Foreign Folder")

        visible_doc = document_factory(name="Visible.pdf")
        hidden_doc = document_factory(name="Hidden.pdf")
        deleted_doc = document_factory(name="Deleted.pdf")
        grandchild_doc = document_factory(name="Grandchild.pdf")

        DataroomDocument.objects.create(dataroom=dataroom, document=visible_doc, folder=folder_a)
        hidden_ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=hidden_doc, folder=folder_a)
        DataroomDocument.objects.create(dataroom=dataroom, document=deleted_doc, folder=folder_a)
        DataroomDocument.objects.create(dataroom=dataroom, document=grandchild_doc, folder=visible_sub)

        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        other_link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # Hide one subfolder and one document for this share link only
        hidden_sub_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_folder=hidden_sub)
        hidden_sub_setting.is_visible = False
        hidden_sub_setting.save(update_fields=['is_visible'])

        hidden_doc_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=hidden_ddoc)
        hidden_doc_setting.is_visible = False
        hidden_doc_setting.save(update_fields=['is_visible'])

        # Soft-delete one document even while its share-link setting remains is_visible=True
        deleted_doc.deleted_at = timezone.now()
        deleted_doc.save(update_fields=['deleted_at'])

        root_response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert root_response.status_code == status.HTTP_200_OK
        root_folders = {
            item['id']: item
            for item in root_response.json()['items']
            if item['type'] == 'folder'
        }
        # Only visible_sub + visible_doc count on `link` (excludes hidden_sub, hidden_ddoc, deleted_doc, grandchild_doc, and other_link settings)
        assert root_folders[str(folder_a.id)]['item_count'] == 2
        assert root_folders[str(empty_folder.id)]['item_count'] == 0

        # On `other_link` (all settings default is_visible=True), both subfolders and both non-deleted docs count
        other_root_response = public_client.get(f'/api/v1/links/{other_link.slug}/view-data/')
        assert other_root_response.status_code == status.HTTP_200_OK
        other_root_folders = {
            item['id']: item
            for item in other_root_response.json()['items']
            if item['type'] == 'folder'
        }
        assert other_root_folders[str(folder_a.id)]['item_count'] == 4
        assert other_root_folders[str(empty_folder.id)]['item_count'] == 0

        nested_response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?parent_id={folder_a.id}')
        assert nested_response.status_code == status.HTTP_200_OK
        nested_folders = {
            item['id']: item
            for item in nested_response.json()['items']
            if item['type'] == 'folder'
        }
        assert nested_folders[str(visible_sub.id)]['item_count'] == 1
        assert str(hidden_sub.id) not in nested_folders

    def test_get_dataroom_link_data_uses_safe_default_pagination(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Paged Dataroom", created_by=user, organization=organization)
        for i in range(60):
            doc = document_factory(name=f"Doc {i}.pdf")
            DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=None)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        assert len(data['items']) == DATAROOM_VIEWDATA_DEFAULT_LIMIT
        assert data['pagination']['limit'] == DATAROOM_VIEWDATA_DEFAULT_LIMIT
        assert data['pagination']['offset'] == 0
        assert data['pagination']['count'] == 60
        assert data['pagination']['has_more'] is True
        assert data['pagination']['next_offset'] == DATAROOM_VIEWDATA_DEFAULT_LIMIT

    def test_get_dataroom_link_data_nested_scope_pagination_limit_and_offset(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Nested Paged Dataroom", created_by=user, organization=organization)
        parent = DataroomFolder.objects.create(dataroom=dataroom, name="Parent")
        for i in range(35):
            doc = document_factory(name=f"Nested Doc {i}.pdf")
            DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=parent)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response_page_1 = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?parent_id={parent.id}&limit=20&offset=0'
        )
        assert response_page_1.status_code == status.HTTP_200_OK
        data_page_1 = response_page_1.json()
        assert len(data_page_1['items']) == 20
        assert data_page_1['pagination']['count'] == 35
        assert data_page_1['pagination']['next_offset'] == 20

        response_page_2 = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?parent_id={parent.id}&limit=20&offset=20'
        )
        assert response_page_2.status_code == status.HTTP_200_OK
        data_page_2 = response_page_2.json()
        assert len(data_page_2['items']) == 15
        assert data_page_2['pagination']['count'] == 35
        assert data_page_2['pagination']['has_more'] is False
        assert data_page_2['pagination']['next_offset'] is None

    def test_get_dataroom_link_data_rejects_foreign_or_invisible_parent_id(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        visible_parent = DataroomFolder.objects.create(dataroom=dataroom, name="Visible")
        invisible_parent = DataroomFolder.objects.create(dataroom=dataroom, name="Invisible")
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        invisible_setting = ShareLinkDataroomSetting.objects.get(
            share_link=link,
            dataroom_folder=invisible_parent,
        )
        invisible_setting.is_visible = False
        invisible_setting.save(update_fields=['is_visible'])

        other_dataroom = Dataroom.objects.create(name="Other", created_by=user, organization=organization)
        foreign_folder = DataroomFolder.objects.create(dataroom=other_dataroom, name="Foreign")

        response_invisible = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?parent_id={invisible_parent.id}'
        )
        assert response_invisible.status_code == status.HTTP_403_FORBIDDEN

        response_foreign = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?parent_id={foreign_folder.id}'
        )
        assert response_foreign.status_code == status.HTTP_403_FORBIDDEN

        # sanity check: visible parent should still be allowed
        response_visible = public_client.get(
            f'/api/v1/links/{link.slug}/view-data/?parent_id={visible_parent.id}'
        )
        assert response_visible.status_code == status.HTTP_200_OK

    def test_get_dataroom_link_data_scope_ordering_uses_item_order_and_fallback(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        doc_a = document_factory(name="A.pdf")
        doc_b = document_factory(name="B.pdf")
        ddoc_a = DataroomDocument.objects.create(dataroom=dataroom, document=doc_a)
        ddoc_b = DataroomDocument.objects.create(dataroom=dataroom, document=doc_b)
        folder_a = DataroomFolder.objects.create(dataroom=dataroom, name="Folder A")
        folder_b = DataroomFolder.objects.create(dataroom=dataroom, name="Folder B")
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # Only create order rows for a subset. Remaining items should still be returned via fallback.
        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=None,
            item_type=DataroomItemOrder.ITEM_TYPE_DOCUMENT,
            dataroom_document=ddoc_b,
            position=0,
        )
        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=None,
            item_type=DataroomItemOrder.ITEM_TYPE_FOLDER,
            folder=folder_a,
            position=1,
        )

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK
        items = response.json()['items']

        assert (items[0]['type'], items[0]['id']) == ('document', str(ddoc_b.id))
        assert (items[1]['type'], items[1]['id']) == ('folder', str(folder_a.id))
        returned = {(item['type'], item['id']) for item in items}
        assert ('document', str(ddoc_a.id)) in returned
        assert ('folder', str(folder_b.id)) in returned

    def test_get_dataroom_link_data_includes_nested_breadcrumbs(
        self, public_client, user, organization
    ):
        dataroom = Dataroom.objects.create(name="Test Dataroom", created_by=user, organization=organization)
        level1 = DataroomFolder.objects.create(dataroom=dataroom, name="Level 1")
        level2 = DataroomFolder.objects.create(dataroom=dataroom, name="Level 2", parent=level1)
        level3 = DataroomFolder.objects.create(dataroom=dataroom, name="Level 3", parent=level2)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?parent_id={level3.id}')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['current_parent_id'] == str(level3.id)
        assert data['breadcrumbs'] == [
            {'id': str(level1.id), 'name': 'Level 1'},
            {'id': str(level2.id), 'name': 'Level 2'},
            {'id': str(level3.id), 'name': 'Level 3'},
        ]

    def test_get_dataroom_link_data_large_scope_perf_smoke(
        self, public_client, user, organization, document_factory
    ):
        dataroom = Dataroom.objects.create(name="Perf Dataroom", created_by=user, organization=organization)
        root = DataroomFolder.objects.create(dataroom=dataroom, name="Root")

        for i in range(120):
            DataroomFolder.objects.create(dataroom=dataroom, name=f"Folder {i}", parent=root)
        for i in range(180):
            doc = document_factory(name=f"Doc {i}.pdf")
            DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=root)

        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # Mark one child folder invisible to keep visibility-path logic active.
        hidden_folder = DataroomFolder.objects.filter(dataroom=dataroom, parent=root).first()
        hidden_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_folder=hidden_folder)
        hidden_setting.is_visible = False
        hidden_setting.save(update_fields=["is_visible"])

        with CaptureQueriesContext(connection) as captured:
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?parent_id={root.id}')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["current_parent_id"] == str(root.id)
        assert data["breadcrumbs"] == [{"id": str(root.id), "name": "Root"}]
        # Smoke threshold: ensure scoped listing does not explode with fixture size.
        assert len(captured) <= 20

    def test_get_document_from_dataroom_link_returns_item_specific_settings(self, public_client, user, dataroom, document):
        """
        Test that fetching a document from a dataroom link returns the item-specific
        settings, not the parent link's settings.
        """
        # 1. Setup dataroom with content and a link where settings differ.
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            allow_download=True  # Link default is TRUE
        )

        # 2. Modify the specific setting to be different from the link's default.
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.allow_download = False  # Item-specific is FALSE
        setting.save()

        # 3. Request the document through the dataroom link.
        url = f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}"
        response = public_client.get(url)

        # 4. Assertions.
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "link_settings" in data
        assert data['link_settings']['allow_download'] is False  # Should reflect the specific setting

    def test_get_document_from_dataroom_link_returns_dataroom_context(self, public_client, user, dataroom, document):
        """
        Test that fetching a document from a dataroom link returns the parent dataroom
        branding context and correct parent folder ID.
        """
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Nested Folder")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=folder)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        url = f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}"
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "dataroom_context" in data
        ctx = data["dataroom_context"]
        assert ctx["id"] == str(dataroom.id)
        assert ctx["name"] == dataroom.name
        assert ctx["parent_folder_id"] == str(folder.id)
        assert ctx["brand_primary_color"] == dataroom.brand_primary_color
        assert ctx["banner_mode"] == "single"
        assert ctx["banner_images"] == []
        assert ctx["logo_mode"] == "org"
        assert "resolved_brand_logo_url" in ctx

    def test_get_dataroom_root_link_returns_banner_and_logo_data(self, public_client, user, dataroom):
        from datarooms.models import DataroomBannerImage
        from django.core.files.uploadedfile import SimpleUploadedFile

        dataroom.banner_mode = "gallery"
        dataroom.logo_mode = "dataroom"
        dataroom.brand_logo_override = SimpleUploadedFile("override.png", b"testpngbytes", content_type="image/png")
        dataroom.save()

        img = SimpleUploadedFile("g1.png", b"testimg", content_type="image/png")
        DataroomBannerImage.objects.create(dataroom=dataroom, image=img, caption="Gallery 1", position=0)

        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        url = f"/api/v1/links/{link.slug}/view-data/"
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["banner_mode"] == "gallery"
        assert len(data["banner_images"]) == 1
        assert data["banner_images"][0]["caption"] == "Gallery 1"
        assert data["logo_mode"] == "dataroom"
        assert data["brand_logo_override"] is not None
        assert data["resolved_brand_logo_url"] is not None

    def test_get_standalone_document_link_does_not_return_dataroom_context(self, public_client, user, document):
        """
        Test that fetching a standalone document link does not return dataroom_context.
        """
        link = ShareLink.objects.create(document=document, created_by=user)
        url = f"/api/v1/links/{link.slug}/view-data/"
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "dataroom_context" not in data

    @patch.object(BasePreviewRenderer, 'enqueue_render_task')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_dataroom_document_hides_download_url_when_item_downloads_disabled(
        self, mock_fs_download_url, mock_enqueue_preview, public_client, user, dataroom, document
    ):
        """Dataroom item-specific download restrictions apply to lazy preview fallbacks."""
        document.type = 'pdf'
        document.content_type = 'application/pdf'
        document.download_only = False
        document.save()

        primary_version = document.versions.get(is_primary=True)
        primary_version.original_storage_key = "path/to/original.pdf"
        primary_version.storage_key = "path/to/original.pdf"
        primary_version.type = 'pdf'
        primary_version.render_status = DocumentVersion.RENDER_NOT_GENERATED
        primary_version.has_pages = False
        primary_version.save()

        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, allow_download=True)
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.allow_download = False
        setting.save()
        mock_fs_download_url.return_value = 'https://...'
        mock_enqueue_preview.return_value = DocumentVersion.RENDER_QUEUED

        with override_settings(PDF_PREVIEW_ENGINE='server_pages'):
            response = public_client.get(f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}")
     
            assert response.status_code == status.HTTP_200_OK
            data = response.json()
            assert data["preview_status"] == "processing"
            assert data["link_settings"]["allow_download"] is False
            assert data["download_url"] is None
            mock_enqueue_preview.assert_called_once_with(primary_version)
            mock_fs_download_url.assert_not_called()

    def test_get_dataroom_document_by_document_id_is_rejected(
        self, public_client, user, dataroom, document
    ):
        """Document.id is not accepted for dataroom document queries."""
        folder_a = DataroomFolder.objects.create(dataroom=dataroom, name="Folder A")
        folder_b = DataroomFolder.objects.create(dataroom=dataroom, name="Folder B")
        DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=folder_a)
        DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=folder_b)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={document.id}")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_get_dataroom_document_by_dataroom_item_id_is_unambiguous(
        self, public_client, user, dataroom, document
    ):
        folder_a = DataroomFolder.objects.create(dataroom=dataroom, name="Folder A")
        folder_b = DataroomFolder.objects.create(dataroom=dataroom, name="Folder B")
        first_item = DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=folder_a)
        DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=folder_b)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        response = public_client.get(f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={first_item.id}")
        assert response.status_code == status.HTTP_200_OK

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_get_dataroom_document_with_watermark_returns_correct_download_url(self, public_client, user, dataroom, document):
        """
        Test that fetching a document from a watermarked dataroom link returns
        a download_url with the correct document_id query parameter.
        """
        # 1. Setup dataroom with content and a watermarked link.
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL"
        )

        # 2. Request the document through the dataroom link.
        url = f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}"
        response = public_client.get(url)

        # 3. Assertions.
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert "download_url" in data
        
        expected_url = f"http://test.coneshare.com/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}"
        assert data['download_url'] == expected_url

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_dataroom_document_watermark_override_disables_watermarked_page_url(
        self, public_client, user, dataroom, image_document_with_content
    ):
        """
        A dataroom document's item-level watermark setting must override the
        parent link watermark setting when generating page URLs.
        """
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=image_document_with_content)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
        )
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.enable_watermark = False
        setting.save(update_fields=["enable_watermark"])

        response = public_client.get(f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["link_settings"]["enable_watermark"] is False
        assert data["pages"][0]["url"] == f"http://test.coneshare.com/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}"

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    def test_dataroom_document_watermark_enabled_generates_render_page_url(
        self, public_client, user, dataroom, image_document_with_content
    ):
        """
        When watermarking is enabled for a dataroom document, view-data must
        generate render-page URLs preserving the dataroom_document_id param.
        """
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=image_document_with_content)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
        )
        response = public_client.get(f"/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}")
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data["link_settings"]["enable_watermark"] is True
        assert data["pages"][0]["url"] == f"http://test.coneshare.com/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}"


    def test_render_page_rejects_dataroom_document_when_item_watermark_is_disabled(
        self, public_client, user, dataroom, image_document_with_content
    ):
        """
        The watermark render endpoint must reject dataroom documents whose
        item-level watermark is disabled, even if link-level watermark is enabled.
        """
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=image_document_with_content)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
        )
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.enable_watermark = False
        setting.save(update_fields=["enable_watermark"])
        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'password_verified': True,
                'email_verified': True,
                'viewer_email': '',
            }
        }
        session.save()

        response = public_client.get(
            f"/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}"
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.json()["message"] == "Watermarking is not enabled for this file."

@pytest.mark.django_db
class TestShareLinkPreview:
    """Tests for the Share Link Preview functionality."""

    def test_create_preview_session_for_share_link(self, api_client, share_link):
        """
        Verify that a preview session can be created for a share link.
        """
        url = f'/api/v1/share-links/{share_link.id}/preview/'
        response = api_client.post(url)

        assert response.status_code == status.HTTP_201_CREATED
        assert 'previewToken' in response.data
        assert PreviewSession.objects.filter(share_link=share_link).exists()

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_preview_token_bypasses_share_link_security(self, mock_fs_download, api_client, share_link_with_password, public_client):
        """
        Verify that a valid preview token bypasses share link security, allows
        page viewing, and is single-use.
        """
        # Add a page to the document for testing
        doc = share_link_with_password.document
        version = doc.versions.get(is_primary=True)
        version.has_pages = True
        version.save()
        DocumentPage.objects.create(document_version=version, page_number=1, storage_key="pages/preview_1.png")

        # 1. Create a preview session as the owner
        url_create = f'/api/v1/share-links/{share_link_with_password.id}/preview/'
        response_create = api_client.post(url_create)
        assert response_create.status_code == status.HTTP_201_CREATED
        token = response_create.data['previewToken']
        assert PreviewSession.objects.count() == 1

        # 2. Use the token to view the data - should succeed and consume the token
        url_view = f'/api/v1/links/{share_link_with_password.slug}/view-data/?previewToken={token}'
        response_view = public_client.get(url_view)

        assert response_view.status_code == status.HTTP_200_OK
        assert response_view.data['id'] == str(doc.id)
        assert PreviewSession.objects.count() == 0  # Token should be deleted

        # 3. Now, try to view the page - should succeed because the session is authorized
        mock_fs_download.return_value = "http://test.coneshare.com/files/download/some-token"
        url_page = f'/api/v1/links/{share_link_with_password.slug}/page/1/'
        response_page = public_client.get(url_page)
        assert response_page.status_code == status.HTTP_302_FOUND

        # 4. Try to use the token again for view-data - should fail (revert to password protection)
        # Use a new client to ensure a completely clean session.
        unauthorized_client = APIClient()
        response_view_2 = unauthorized_client.get(url_view)
        assert response_view_2.status_code == status.HTTP_401_UNAUTHORIZED

@pytest.mark.django_db
class TestShareLinkPasswordProtection:
    """Tests for password-protected share links."""

    def test_view_data_requires_password(self, public_client, share_link_with_password):
        """Accessing data for a password-protected link should fail with 401."""
        url = f'/api/v1/links/{share_link_with_password.slug}/view-data/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'password'

    def test_verify_password_wrong_password(self, public_client, share_link_with_password):
        """Submitting an incorrect password should fail."""
        url = f'/api/v1/links/{share_link_with_password.slug}/verify-password/'
        response = public_client.post(url, {'password': 'wrong-password'})

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert 'Invalid password' in response.json()['message']

    def test_verify_password_and_view_data_success(self, public_client, share_link_with_password):
        """
        Submitting the correct password should grant access for subsequent requests
        within the same session.
        """
        # Step 1: Verify the password
        verify_url = f'/api/v1/links/{share_link_with_password.slug}/verify-password/'
        response_verify = public_client.post(verify_url, {'password': 'password123'})

        assert response_verify.status_code == status.HTTP_200_OK
        assert 'verified successfully' in response_verify.json()['message']

        # Step 2: Access the data with the authorized session
        view_data_url = f'/api/v1/links/{share_link_with_password.slug}/view-data/'
        response_view = public_client.get(view_data_url)

        assert response_view.status_code == status.HTTP_200_OK
        assert 'id' in response_view.json()
        assert response_view.json()['id'] == str(share_link_with_password.document.id)

    def test_verify_password_for_non_protected_link(self, public_client, share_link):
        """Attempting to verify a password for a non-protected link should fail."""
        url = f'/api/v1/links/{share_link.slug}/verify-password/'
        response = public_client.post(url, {'password': 'any-password'})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'not password protected' in response.json()['message']

    def test_password_verification_is_rate_limited(self, public_client, share_link_with_password):
        """Test that the password verification endpoint is rate-limited."""
        url = f'/api/v1/links/{share_link_with_password.slug}/verify-password/'
        data = {'password': 'wrong-password'}
        configured_limit = int(api_settings.DEFAULT_THROTTLE_RATES['password_verify'].split('/')[0])

        for i in range(configured_limit):
            response = public_client.post(url, data)
            # Attempts inside the configured throttle window should fail auth, not rate limit.
            assert response.status_code == status.HTTP_401_UNAUTHORIZED

        # The next attempt should be rate-limited.
        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    def test_public_meta_returns_owner_info(self, public_client, share_link):
        url = f'/api/v1/links/{share_link.slug}/public-meta/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        assert payload['slug'] == share_link.slug
        expected_owner_name = (share_link.created_by.name or "").strip() or "Shared by owner"
        assert payload['owner_name'] == expected_owner_name
        assert 'owner_email_masked' in payload
        assert payload['organization_name'] == share_link.created_by.organization.name
        assert payload['has_password'] is False
        assert payload['is_restricted'] is False

    def test_public_meta_includes_protection_and_restriction_flags(self, public_client, share_link_with_password):
        url = f'/api/v1/links/{share_link_with_password.slug}/public-meta/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        payload = response.json()
        assert payload['has_password'] is True
        assert payload['is_restricted'] is True

        share_link_with_password.password = ''
        share_link_with_password.requires_email = False
        share_link_with_password.requires_email_verification = False
        share_link_with_password.save()
        res_unprotected = public_client.get(url)
        payload_unprotected = res_unprotected.json()
        assert payload_unprotected['has_password'] is False
        assert payload_unprotected['is_restricted'] is False

    def test_public_meta_for_unknown_slug_returns_404(self, public_client):
        response = public_client.get('/api/v1/links/non-existent/public-meta/')
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_public_meta_for_expired_link_returns_410(self, public_client, share_link):
        """Test that an expired link returns 410 Gone and does not disclose metadata."""
        share_link.expires_at = timezone.now() - timedelta(days=1)
        share_link.save()
        response = public_client.get(f'/api/v1/links/{share_link.slug}/public-meta/')
        assert response.status_code == status.HTTP_410_GONE
        assert response.json()["message"] == "This link has expired."

    def test_verify_password_for_expired_link_returns_410(self, public_client, share_link_with_password):
        """Test that verifying password on an expired link returns 410 Gone."""
        share_link_with_password.expires_at = timezone.now() - timedelta(days=1)
        share_link_with_password.save()
        response = public_client.post(
            f'/api/v1/links/{share_link_with_password.slug}/verify-password/',
            {'password': 'password123'}
        )
        assert response.status_code == status.HTTP_410_GONE
        assert response.json()["message"] == "This link has expired."

    def test_request_access_for_expired_link_returns_410(self, public_client, share_link_with_password_and_email):
        """Test that requesting access on an expired link returns 410 Gone."""
        share_link_with_password_and_email.expires_at = timezone.now() - timedelta(days=1)
        share_link_with_password_and_email.save()
        response = public_client.post(
            f'/api/v1/links/{share_link_with_password_and_email.slug}/request-access/',
            {'email': 'viewer@example.com'}
        )
        assert response.status_code == status.HTTP_410_GONE
        assert response.json()["message"] == "This link has expired."

    def test_accept_nda_for_expired_link_returns_410(self, public_client, user, document):
        """Test that accepting NDA on an expired link returns 410 Gone."""
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            require_nda=True,
            nda_text="Confidential terms.",
            nda_version=1,
            expires_at=timezone.now() - timedelta(days=1)
        )
        response = public_client.post(f'/api/v1/links/{link.slug}/accept-nda/', {})
        assert response.status_code == status.HTTP_410_GONE
        assert response.json()["message"] == "This link has expired."


    def test_public_meta_dataroom_logo_mode_and_resolved_logo(self, public_client, user, dataroom):
        from django.core.files.uploadedfile import SimpleUploadedFile

        # Case 1: default 'org', organization has logo
        org = user.organization
        org.brand_logo = SimpleUploadedFile("org_logo.png", b"orgbytes", content_type="image/png")
        org.save()

        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        res = public_client.get(f'/api/v1/links/{link.slug}/public-meta/')
        assert res.status_code == status.HTTP_200_OK
        data = res.json()
        assert data["logo_mode"] == "org"
        assert data["resolved_brand_logo_url"] is not None

        # Case 2: 'dataroom', dataroom has custom logo
        dataroom.logo_mode = "dataroom"
        dataroom.brand_logo_override = SimpleUploadedFile("room_logo.png", b"testpngbytes", content_type="image/png")
        dataroom.save()

        res2 = public_client.get(f'/api/v1/links/{link.slug}/public-meta/')
        assert res2.status_code == status.HTTP_200_OK
        data2 = res2.json()
        assert data2["logo_mode"] == "dataroom"
        assert data2["resolved_brand_logo_url"].endswith(".png")

        # Case 3: 'dataroom' mode without custom logo falls back to org brand logo
        dataroom.brand_logo_override = None
        dataroom.save()

        res3 = public_client.get(f'/api/v1/links/{link.slug}/public-meta/')
        assert res3.status_code == status.HTTP_200_OK
        data3 = res3.json()
        assert data3["resolved_brand_logo_url"] is not None


@pytest.mark.django_db
class TestShareLinkViewSet:
    def test_list_share_links_is_scoped_to_user(self, api_client, user, user2):
        """Test retrieving a list of share links is scoped to the current user."""
        doc1 = Document.objects.create(organization=user.organization, created_by=user)
        doc2 = Document.objects.create(organization=user.organization, created_by=user2)
        ShareLink.objects.create(document=doc1, created_by=user, name="My Link")
        ShareLink.objects.create(document=doc2, created_by=user2, name="Other's Link")

        response = api_client.get('/api/v1/share-links/')
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]['name'] == "My Link"

    def test_admin_can_patch_and_delete_teammate_document_share_link(self, api_client, user, user2, organization):
        """
        Test that an organization administrator can view, PATCH, and DELETE document share links
        created by teammates within the same organization.
        """
        user.role = 'admin'
        user.save(update_fields=['role'])

        doc = Document.objects.create(organization=organization, created_by=user2, name="Teammate Doc.pdf")
        link = ShareLink.objects.create(document=doc, created_by=user2, name="Teammate Link")

        # 1. Admin should be able to retrieve the link
        url = f'/api/v1/share-links/{link.id}/'
        resp_get = api_client.get(url)
        assert resp_get.status_code == status.HTTP_200_OK

        # 2. Admin should be able to PATCH the link
        resp_patch = api_client.patch(url, {'name': 'Admin Renamed Link'})
        assert resp_patch.status_code == status.HTTP_200_OK
        link.refresh_from_db()
        assert link.name == 'Admin Renamed Link'

        # 3. Admin should be able to DELETE the link
        resp_delete = api_client.delete(url)
        assert resp_delete.status_code == status.HTTP_204_NO_CONTENT
        assert not ShareLink.objects.filter(id=link.id).exists()

    def test_list_share_links_can_be_filtered_by_dataroom(self, api_client, dataroom, document, user):
        """
        Test that the share link list endpoint can be filtered by a dataroom_id.
        """
        # A link for the dataroom
        ShareLink.objects.create(dataroom=dataroom, name="Dataroom Link", created_by=user)
        # A link for a regular document
        ShareLink.objects.create(document=document, name="Document Link", created_by=user)

        # 1. No filter: should return both links
        url = '/api/v1/share-links/'
        response_all = api_client.get(url)
        assert response_all.status_code == status.HTTP_200_OK
        assert len(response_all.data) == 2

        # 2. Filter by dataroom_id: should return only the dataroom link
        url_filtered = f'/api/v1/share-links/?dataroom_id={dataroom.id}'
        response_filtered = api_client.get(url_filtered)
        assert response_filtered.status_code == status.HTTP_200_OK
        assert len(response_filtered.data) == 1
        assert response_filtered.data[0]['name'] == "Dataroom Link"

    def test_list_share_links_ordered_by_created_at_desc(self, api_client, dataroom, document, user):
        """
        Test that share links are ordered by -created_at descending.
        """
        import datetime
        from django.utils import timezone
        now = timezone.now()
        link1 = ShareLink.objects.create(dataroom=dataroom, name="Link 1", created_by=user)
        ShareLink.objects.filter(id=link1.id).update(created_at=now - datetime.timedelta(hours=2))

        link2 = ShareLink.objects.create(dataroom=dataroom, name="Link 2", created_by=user)
        ShareLink.objects.filter(id=link2.id).update(created_at=now - datetime.timedelta(hours=1))

        link3 = ShareLink.objects.create(dataroom=dataroom, name="Link 3", created_by=user)
        ShareLink.objects.filter(id=link3.id).update(created_at=now)

        resp = api_client.get(f'/api/v1/share-links/?dataroom_id={dataroom.id}')
        assert resp.status_code == status.HTTP_200_OK
        assert [l['name'] for l in resp.data] == ["Link 3", "Link 2", "Link 1"]

        doc_link1 = ShareLink.objects.create(document=document, name="Doc Link 1", created_by=user)
        ShareLink.objects.filter(id=doc_link1.id).update(created_at=now - datetime.timedelta(hours=2))

        doc_link2 = ShareLink.objects.create(document=document, name="Doc Link 2", created_by=user)
        ShareLink.objects.filter(id=doc_link2.id).update(created_at=now)

        doc_resp = api_client.get(f'/api/v1/documents/{document.id}/')
        assert doc_resp.status_code == status.HTTP_200_OK
        assert [l['name'] for l in doc_resp.data['share_links']] == ["Doc Link 2", "Doc Link 1"]

    def test_bulk_update_dataroom_settings(self, api_client, dataroom, document, user):
        """
        Test bulk updating visibility and permissions for items in a dataroom
        share link.
        """
        # Setup dataroom with content
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        other_doc = Document.objects.create(name="Other.pdf", organization=user.organization, created_by=user)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=other_doc)

        # Create share link for dataroom
        link = ShareLink.objects.create(dataroom=dataroom, name="DR Link", created_by=user)
        assert link.dataroom_settings.count() == 2

        setting1 = link.dataroom_settings.get(dataroom_document=ddoc1)
        setting2 = link.dataroom_settings.get(dataroom_document=ddoc2)

        # Initial state
        assert setting1.is_visible is True
        assert setting1.allow_download is True
        assert setting2.is_visible is True
        assert setting2.allow_download is True

        # Update settings: make ddoc1 not visible, and ddoc2 not downloadable
        update_data = [
            {'id': str(setting1.id), 'is_visible': False},
            {'id': str(setting2.id), 'allow_download': False}
        ]

        url = f'/api/v1/share-links/{link.id}/dataroom-settings/'
        response = api_client.patch(url, update_data, format='json')

        assert response.status_code == status.HTTP_200_OK

        setting1.refresh_from_db()
        setting2.refresh_from_db()

        assert setting1.is_visible is False
        assert setting1.allow_download is True  # Unchanged
        assert setting2.is_visible is True  # Unchanged
        assert setting2.allow_download is False

    def test_bulk_update_dataroom_settings_for_document_link_fails(self, api_client, share_link):
        """
        Test that the endpoint rejects attempts to update settings on a link
        that is not for a dataroom.
        """
        url = f'/api/v1/share-links/{share_link.id}/dataroom-settings/'
        response = api_client.patch(url, [{'id': 'any', 'is_visible': False}], format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_bulk_update_dataroom_settings_for_other_user_link_fails(self, api_client, user, user2, organization, document):
        """
        Test that a user cannot update settings for a share link they do not own.
        """
        other_dataroom = Dataroom.objects.create(name="Other Dataroom", organization=organization, created_by=user2)
        DataroomDocument.objects.create(dataroom=other_dataroom, document=document)
        link_by_user2 = ShareLink.objects.create(dataroom=other_dataroom, created_by=user2)
        setting = link_by_user2.dataroom_settings.first()
        assert setting is not None

        # api_client (logged in as user) tries to update it
        url = f'/api/v1/share-links/{link_by_user2.id}/dataroom-settings/'
        response = api_client.patch(url, [{'id': str(setting.id), 'is_visible': False}], format='json')

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_bulk_update_dataroom_settings_is_atomic(self, api_client, dataroom, document, user):
        """
        Test that a bulk update is atomic. If one update fails, none should be applied.
        """
        DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        setting = link.dataroom_settings.first()
        assert setting.is_visible is True

        # Update with one valid setting and one non-existent one
        update_data = [
            {'id': str(setting.id), 'is_visible': False},
            {'id': 'sds_00000000000000000000000000', 'allow_download': False}
        ]

        url = f'/api/v1/share-links/{link.id}/dataroom-settings/'
        response = api_client.patch(url, update_data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        
        # Verify that the valid change was rolled back
        setting.refresh_from_db()
        assert setting.is_visible is True

    def test_bulk_update_dataroom_settings_is_scoped_to_link(self, api_client, dataroom, document, user):
        """
        Test that a user cannot update a setting that does not belong to the
        specified share link.
        """
        # Create two links for the same dataroom
        DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link1 = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        link2 = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        setting_from_link2 = link2.dataroom_settings.first()
        assert setting_from_link2 is not None

        # Try to update link2's setting via link1's endpoint
        update_data = [{'id': str(setting_from_link2.id), 'is_visible': False}]
        url = f'/api/v1/share-links/{link1.id}/dataroom-settings/'
        response = api_client.patch(url, update_data, format='json')

        # The server should report that the ID was not found within the scope of this link
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        setting_from_link2.refresh_from_db()
        assert setting_from_link2.is_visible is True

    def test_bulk_update_dataroom_folder_settings(self, api_client, dataroom, user):
        """Test bulk updating settings for a dataroom folder."""
        # Setup dataroom with a folder
        dr_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Test DR Folder")
        link = ShareLink.objects.create(dataroom=dataroom, name="DR Link", created_by=user)
        assert link.dataroom_settings.count() == 1

        setting = link.dataroom_settings.get(dataroom_folder=dr_folder)
        assert setting.is_visible is True

        # Update the folder setting
        update_data = [{'id': str(setting.id), 'is_visible': False}]
        url = f'/api/v1/share-links/{link.id}/dataroom-settings/'
        response = api_client.patch(url, update_data, format='json')

        assert response.status_code == status.HTTP_200_OK
        setting.refresh_from_db()
        assert setting.is_visible is False

    def test_bulk_update_dataroom_settings_enabling_watermark_populates_default_text(self, api_client, dataroom, document, user):
        """
        Verify that enabling watermark on a dataroom item populates default watermark text
        if link watermark_text is empty.
        """
        DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=False,
            watermark_text="",
        )
        setting = link.dataroom_settings.first()
        assert setting is not None

        url = f'/api/v1/share-links/{link.id}/dataroom-settings/'
        update_data = [{'id': str(setting.id), 'enable_watermark': True}]
        response = api_client.patch(url, update_data, format='json')

        assert response.status_code == status.HTTP_200_OK
        link.refresh_from_db()
        assert link.watermark_text == 'CONFIDENTIAL - {{email}}'

    def test_bulk_update_dataroom_settings_malformed_data(self, api_client, dataroom, document, user):
        """Test that requests with malformed data are rejected."""
        DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        setting = link.dataroom_settings.first()
        url = f'/api/v1/share-links/{link.id}/dataroom-settings/'

        # Case 1: Missing 'id'
        data_no_id = [{'is_visible': False}]
        response_no_id = api_client.patch(url, data_no_id, format='json')
        assert response_no_id.status_code == status.HTTP_400_BAD_REQUEST

        # Case 2: No settings provided
        data_no_settings = [{'id': str(setting.id)}]
        response_no_settings = api_client.patch(url, data_no_settings, format='json')
        assert response_no_settings.status_code == status.HTTP_400_BAD_REQUEST

        # Case 3: Invalid boolean value
        data_invalid_bool = [{'id': str(setting.id), 'is_visible': 'not-a-bool'}]
        response_invalid_bool = api_client.patch(url, data_invalid_bool, format='json')
        assert response_invalid_bool.status_code == status.HTTP_400_BAD_REQUEST

    def test_update_dataroom_link_with_same_name_as_document_link_succeeds(self, api_client, user, document, dataroom):
        """
        Test that updating a dataroom link does not fail validation when a
        document link with the same name exists.
        """
        # 1. Create a document link
        ShareLink.objects.create(document=document, name="Test Link", created_by=user)
        
        # 2. Create a dataroom link with the same name
        dataroom_link = ShareLink.objects.create(dataroom=dataroom, name="Test Link", created_by=user)
        
        # 3. Attempt to update the dataroom link. This will trigger validation.
        # The bug would cause this to fail with a 400 error.
        url = f'/api/v1/share-links/{dataroom_link.id}/'
        response = api_client.patch(url, {'is_active': False}, format='json')
        
        # 4. Assert that the update succeeds
        assert response.status_code == status.HTTP_200_OK
        dataroom_link.refresh_from_db()
        assert dataroom_link.is_active is False

    def test_patch_dataroom_link_cascades_download_and_watermark_to_existing_settings(
        self, api_client, public_client, dataroom, user, document_factory
    ):
        """
        Updating allow_download or enable_watermark on a Dataroom ShareLink
        should propagate to all existing ShareLinkDataroomSetting rows and
        populate default watermark_text when enabling watermarking with blank text.
        """
        doc = document_factory(name="Deck.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc)
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Financials")

        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            name="DR Link",
            allow_download=False,
            enable_watermark=False,
            watermark_text="",
        )
        doc_setting = link.dataroom_settings.get(dataroom_document=ddoc)
        folder_setting = link.dataroom_settings.get(dataroom_folder=folder)
        folder_setting.is_visible = False
        folder_setting.save(update_fields=['is_visible'])

        url = f'/api/v1/share-links/{link.id}/'

        # 1. Enable allow_download -> cascades to both doc and folder settings, preserving is_visible
        resp_dl = api_client.patch(url, {'allow_download': True}, format='json')
        assert resp_dl.status_code == status.HTTP_200_OK

        doc_setting.refresh_from_db()
        folder_setting.refresh_from_db()
        assert doc_setting.allow_download is True
        assert doc_setting.enable_watermark is False
        assert folder_setting.allow_download is True
        assert folder_setting.enable_watermark is False
        assert folder_setting.is_visible is False

        resp_settings = {s['id']: s for s in resp_dl.data['dataroom_settings']}
        assert resp_settings[str(doc_setting.id)]['allow_download'] is True
        assert resp_settings[str(folder_setting.id)]['allow_download'] is True

        # 2. Enable enable_watermark -> cascades and sets default watermark_text
        resp_wm = api_client.patch(url, {'enable_watermark': True}, format='json')
        assert resp_wm.status_code == status.HTTP_200_OK

        link.refresh_from_db()
        doc_setting.refresh_from_db()
        folder_setting.refresh_from_db()
        assert link.enable_watermark is True
        assert link.watermark_text == 'CONFIDENTIAL - {{email}}'
        assert doc_setting.enable_watermark is True
        assert doc_setting.allow_download is True
        assert folder_setting.enable_watermark is True
        assert folder_setting.allow_download is True

        # 3. Public view-data endpoint reflects the updated permissions
        view_resp = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert view_resp.status_code == status.HTTP_200_OK
        items = view_resp.json()['items']
        assert len(items) == 1
        assert items[0]['id'] == str(ddoc.id)
        assert items[0]['allow_download'] is True
        assert items[0]['enable_watermark'] is True

        # 4. Disable both -> cascades False to both settings
        resp_off = api_client.patch(
            url, {'allow_download': False, 'enable_watermark': False}, format='json'
        )
        assert resp_off.status_code == status.HTTP_200_OK

        doc_setting.refresh_from_db()
        folder_setting.refresh_from_db()
        assert doc_setting.allow_download is False
        assert doc_setting.enable_watermark is False
        assert folder_setting.allow_download is False
        assert folder_setting.enable_watermark is False

    def test_patch_dataroom_link_preserves_item_overrides_when_permissions_unchanged(
        self, api_client, dataroom, user, document_factory
    ):
        """
        Editing unrelated fields or submitting unchanged allow_download /
        enable_watermark values must preserve granular per-item overrides.
        """
        doc1 = document_factory(name="Doc1.pdf", type='pdf')
        doc2 = document_factory(name="Doc2.pdf", type='pdf')
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=doc1)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2)
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Folder")

        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            name="Original Name",
            allow_download=True,
            enable_watermark=False,
        )
        s_doc1 = link.dataroom_settings.get(dataroom_document=ddoc1)
        s_doc2 = link.dataroom_settings.get(dataroom_document=ddoc2)
        s_folder = link.dataroom_settings.get(dataroom_folder=folder)

        # Configure granular per-item overrides
        bulk_resp = api_client.patch(
            f'/api/v1/share-links/{link.id}/dataroom-settings/',
            [
                {'id': str(s_doc1.id), 'allow_download': False, 'enable_watermark': True},
                {'id': str(s_doc2.id), 'is_visible': False},
                {'id': str(s_folder.id), 'allow_download': False},
            ],
            format='json',
        )
        assert bulk_resp.status_code == status.HTTP_200_OK

        url = f'/api/v1/share-links/{link.id}/'

        # 1. Partial PATCH on unrelated field only
        resp_rename = api_client.patch(url, {'name': 'Renamed Link'}, format='json')
        assert resp_rename.status_code == status.HTTP_200_OK

        s_doc1.refresh_from_db()
        s_doc2.refresh_from_db()
        s_folder.refresh_from_db()
        assert s_doc1.allow_download is False
        assert s_doc1.enable_watermark is True
        assert s_doc2.is_visible is False
        assert s_folder.allow_download is False

        # 2. Full LinkSheet-style payload with unchanged allow_download and enable_watermark
        resp_full = api_client.patch(
            url,
            {
                'name': 'Renamed Again',
                'allow_download': True,
                'enable_watermark': False,
                'watermark_text': '',
            },
            format='json',
        )
        assert resp_full.status_code == status.HTTP_200_OK

        s_doc1.refresh_from_db()
        s_doc2.refresh_from_db()
        s_folder.refresh_from_db()
        assert s_doc1.allow_download is False
        assert s_doc1.enable_watermark is True
        assert s_doc2.is_visible is False
        assert s_folder.allow_download is False

        # 3. Change only enable_watermark while allow_download remains unchanged ->
        #    only enable_watermark cascades, preserving per-item allow_download overrides
        resp_wm_only = api_client.patch(
            url,
            {
                'name': 'Watermark Enabled',
                'allow_download': True,
                'enable_watermark': True,
                'watermark_text': '',
            },
            format='json',
        )
        assert resp_wm_only.status_code == status.HTTP_200_OK

        s_doc1.refresh_from_db()
        s_doc2.refresh_from_db()
        s_folder.refresh_from_db()
        assert s_doc1.enable_watermark is True
        assert s_doc2.enable_watermark is True
        assert s_folder.enable_watermark is True
        assert s_doc1.allow_download is False
        assert s_doc2.allow_download is True
        assert s_doc2.is_visible is False
        assert s_folder.allow_download is False

    def test_patch_document_link_updates_link_without_touching_dataroom_settings(
        self, api_client, dataroom, user, document_factory
    ):
        """
        Updating allow_download or enable_watermark on a non-dataroom (document)
        ShareLink should succeed without creating or modifying ShareLinkDataroomSetting rows.
        """
        doc = document_factory(name="Standalone.pdf", type='pdf')
        doc_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Doc Link",
            allow_download=False,
            enable_watermark=False,
        )

        # Separate dataroom link whose settings must remain untouched
        dr_doc = document_factory(name="RoomDoc.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=dr_doc)
        dr_link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            name="DR Link",
            allow_download=False,
            enable_watermark=False,
        )
        dr_setting = dr_link.dataroom_settings.get(dataroom_document=ddoc)

        url = f'/api/v1/share-links/{doc_link.id}/'
        response = api_client.patch(
            url, {'allow_download': True, 'enable_watermark': True}, format='json'
        )
        assert response.status_code == status.HTTP_200_OK

        doc_link.refresh_from_db()
        dr_setting.refresh_from_db()
        assert doc_link.allow_download is True
        assert doc_link.enable_watermark is True
        assert ShareLinkDataroomSetting.objects.filter(share_link=doc_link).count() == 0
        assert dr_setting.allow_download is False
        assert dr_setting.enable_watermark is False

    def test_patch_dataroom_link_without_edit_permission_returns_403_and_does_not_cascade(
        self, api_client, dataroom, user, user2, document_factory
    ):
        """
        A dataroom collaborator without edit permission on another user's link
        should receive 403 Forbidden with no cascade to ShareLinkDataroomSetting.
        """
        doc = document_factory(name="Protected.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            name="Owner Link",
            allow_download=False,
            enable_watermark=False,
        )
        setting = link.dataroom_settings.get(dataroom_document=ddoc)

        DataroomCollaborator.objects.create(dataroom=dataroom, user=user2)
        api_client.force_authenticate(user=user2)

        url = f'/api/v1/share-links/{link.id}/'
        response = api_client.patch(
            url, {'allow_download': True, 'enable_watermark': True}, format='json'
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

        link.refresh_from_db()
        setting.refresh_from_db()
        assert link.allow_download is False
        assert link.enable_watermark is False
        assert setting.allow_download is False
        assert setting.enable_watermark is False


@pytest.mark.django_db
class TestShareLinkEmailProtection:
    """Tests for email-protected share links."""

    @pytest.fixture
    def dataroom_link_requires_email(self, dataroom, user):
        """Fixture for a dataroom share link that requires email but not verification."""
        return ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            requires_email=True,
            requires_email_verification=False
        )

    @pytest.fixture
    def dataroom_link_requires_email_verification(self, dataroom, user):
        """Fixture for a dataroom share link that requires email and verification."""
        return ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            requires_email=True,
            requires_email_verification=True
        )

    def test_view_data_requires_email(self, public_client, share_link_requires_email):
        """Accessing data for an email-protected link should fail with 401."""
        url = f'/api/v1/links/{share_link_requires_email.slug}/view-data/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'email'

    def test_request_access_for_non_protected_link(self, public_client, share_link):
        """Attempting to request access for a non-protected link should fail."""
        url = f'/api/v1/links/{share_link.slug}/request-access/'
        response = public_client.post(url, {'email': 'viewer@example.com'})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'does not require an email' in response.json()['message']

    def test_request_access_no_verification_success(self, public_client, share_link_requires_email):
        """
        Requesting access for a link that requires email (but not verification)
        should grant access immediately.
        """
        # Step 1: Request access
        request_url = f'/api/v1/links/{share_link_requires_email.slug}/request-access/'
        response_request = public_client.post(request_url, {'email': 'viewer@example.com'})

        assert response_request.status_code == status.HTTP_200_OK
        assert response_request.json()['verification_required'] is False

        # Step 2: Access the data with the authorized session
        view_data_url = f'/api/v1/links/{share_link_requires_email.slug}/view-data/'
        response_view = public_client.get(view_data_url)

        assert response_view.status_code == status.HTTP_200_OK
        assert 'id' in response_view.json()

    @patch('sharelinks.views.send_mail')
    def test_request_access_with_verification_success(self, mock_send_mail, public_client, share_link_requires_email_verification):
        """
        Requesting access for a link that requires email verification should
        trigger an email and not grant immediate access.
        """
        request_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/request-access/'
        response_request = public_client.post(request_url, {'email': 'viewer@example.com'})

        assert response_request.status_code == status.HTTP_200_OK
        assert response_request.json()['verification_required'] is True
        
        # Check that an email was sent and a token was created
        mock_send_mail.assert_called_once()
        assert EmailVerificationToken.objects.count() == 1
        
        # Check that immediate access is not granted
        view_data_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/'
        response_view = public_client.get(view_data_url)
        assert response_view.status_code == status.HTTP_401_UNAUTHORIZED

    @patch('sharelinks.views.send_mail')
    def test_request_access_replaces_existing_token_case_insensitively(
        self, mock_send_mail, public_client, share_link_requires_email_verification
    ):
        """
        Requesting access again should invalidate any existing tokens for that email,
        even if the existing token was saved with uppercase casing (pre-deploy state).
        """
        old_token = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer@example.com',
        )
        # Simulate pre-deploy database state with uppercase casing
        EmailVerificationToken.objects.filter(id=old_token.id).update(email='Viewer@Example.COM')

        request_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/request-access/'
        response = public_client.post(request_url, {'email': 'viewer@example.com'})

        assert response.status_code == status.HTTP_200_OK
        assert response.json()['verification_required'] is True

        tokens = EmailVerificationToken.objects.filter(share_link=share_link_requires_email_verification)
        assert tokens.count() == 1
        new_token = tokens.first()
        assert new_token.id != old_token.id
        assert new_token.email == 'viewer@example.com'

    def test_email_verification_token_save_normalizes_email(self, share_link_requires_email_verification):
        token = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='  Viewer.Case@Example.COM  '
        )
        assert token.email == 'viewer.case@example.com'
        token.refresh_from_db()
        assert token.email == 'viewer.case@example.com'

    def test_view_data_with_valid_access_token(self, public_client, share_link_requires_email_verification):
        """
        Using a valid access token from an email magic link should NOT grant access immediately on GET.
        It should return 401 requiring confirmation, then after POST confirm, access is granted.
        """
        # Step 1: Create a token manually (as if an email was sent)
        token = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer@example.com'
        )
        assert EmailVerificationToken.objects.count() == 1

        # Step 2: Access the data with the token via GET - should require confirmation (HTTP 401)
        view_data_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/?accessToken={token.token}'
        response_view = public_client.get(view_data_url)

        assert response_view.status_code == status.HTTP_401_UNAUTHORIZED
        assert response_view.json()['requiresConfirmation'] is True
        assert response_view.json()['emailToConfirm'] == 'viewer@example.com'
        
        # Token is still in DB (not consumed by GET)
        assert EmailVerificationToken.objects.count() == 1

        # Step 3: Confirm the token via POST
        confirm_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/verify-access-token/confirm/'
        response_confirm = public_client.post(confirm_url, {'token': token.token}, format='json')
        assert response_confirm.status_code == status.HTTP_200_OK

        # Token is now consumed/deleted
        assert EmailVerificationToken.objects.count() == 0

        # Step 4: Subsequent access without the token should be allowed due to session
        response_view_2 = public_client.get(f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/')
        assert response_view_2.status_code == status.HTTP_200_OK

    def test_confirm_access_token_mismatch_fails(self, public_client, share_link_requires_email_verification):
        """Confirming a token without a valid session context or mismatched token fails."""
        token = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer@example.com'
        )
        confirm_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/verify-access-token/confirm/'
        response_confirm = public_client.post(confirm_url, {'token': token.token}, format='json')
        
        # Fails with 400 because GET view-data was never called to set the pending token in this session
        assert response_confirm.status_code == status.HTTP_400_BAD_REQUEST
        assert 'context mismatch' in response_confirm.json()['message']

    def test_confirm_access_multiple_tabs_no_collision(self, public_client, share_link_requires_email_verification):
        """Opening multiple verification links in different tabs should not overwrite pending verifications."""
        token_a = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer_a@example.com'
        )
        token_b = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer_b@example.com'
        )

        # GET request for Token A (simulating opening Tab A)
        view_data_url_a = f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/?accessToken={token_a.token}'
        response_a = public_client.get(view_data_url_a)
        assert response_a.status_code == status.HTTP_401_UNAUTHORIZED

        # GET request for Token B (simulating opening Tab B)
        view_data_url_b = f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/?accessToken={token_b.token}'
        response_b = public_client.get(view_data_url_b)
        assert response_b.status_code == status.HTTP_401_UNAUTHORIZED

        # Confirm Token A via POST (confirming Tab A)
        confirm_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/verify-access-token/confirm/'
        response_confirm_a = public_client.post(confirm_url, {'token': token_a.token}, format='json')
        assert response_confirm_a.status_code == status.HTTP_200_OK

        # Confirm Token B via POST (confirming Tab B)
        response_confirm_b = public_client.post(confirm_url, {'token': token_b.token}, format='json')
        assert response_confirm_b.status_code == status.HTTP_200_OK

    def test_view_data_with_expired_access_token(self, public_client, share_link_requires_email_verification):
        """An expired access token should not grant access."""
        # Create an expired token
        expired_time = timezone.now() - timedelta(minutes=30)
        token = EmailVerificationToken.objects.create(
            share_link=share_link_requires_email_verification,
            email='viewer@example.com',
            expires_at=expired_time
        )

        view_data_url = f'/api/v1/links/{share_link_requires_email_verification.slug}/view-data/?accessToken={token.token}'
        response_view = public_client.get(view_data_url)

        assert response_view.status_code == status.HTTP_401_UNAUTHORIZED
        assert 'protectionType' in response_view.json()
        assert response_view.json()['protectionType'] == 'email'

    def test_request_access_for_dataroom_no_verification_success(self, public_client, dataroom_link_requires_email):
        """
        Requesting access for a dataroom link that requires email should grant access.
        """
        # Step 1: Request access
        request_url = f'/api/v1/links/{dataroom_link_requires_email.slug}/request-access/'
        response_request = public_client.post(request_url, {'email': 'viewer@example.com'})

        assert response_request.status_code == status.HTTP_200_OK
        assert response_request.json()['verification_required'] is False

        # Step 2: Access the data with the authorized session
        view_data_url = f'/api/v1/links/{dataroom_link_requires_email.slug}/view-data/'
        response_view = public_client.get(view_data_url)

        assert response_view.status_code == status.HTTP_200_OK
        assert 'id' in response_view.json()

    @patch('sharelinks.views.send_mail')
    def test_request_access_for_dataroom_with_verification_success(self, mock_send_mail, public_client, dataroom_link_requires_email_verification):
        """
        Requesting access for a dataroom link that requires email verification
        should trigger an email with the correct dataroom name.
        """
        request_url = f'/api/v1/links/{dataroom_link_requires_email_verification.slug}/request-access/'
        response_request = public_client.post(request_url, {'email': 'viewer@example.com'})

        assert response_request.status_code == status.HTTP_200_OK
        assert response_request.json()['verification_required'] is True

        mock_send_mail.assert_called_once()

        # Check that the email subject and body contain the dataroom name
        _, call_kwargs = mock_send_mail.call_args
        dataroom_name = dataroom_link_requires_email_verification.dataroom.name
        assert f"view '{dataroom_name}'" in call_kwargs['subject']
        assert f"view '{dataroom_name}'" in call_kwargs['message']


@pytest.mark.django_db
class TestOwnerPreviewFlag:

    def test_owner_preview_is_flagged_in_view_sessions(self, api_client, public_client, user, document):
        """
        Verify that a view session created from an owner's preview is correctly
        flagged as 'is_owner_view' in the analytics.
        """
        # 1. User (owner) creates a share link.
        share_link = ShareLink.objects.create(document=document, created_by=user)

        # 2. User creates a preview session for the link.
        preview_url = f'/api/v1/share-links/{share_link.id}/preview/'
        response_preview = api_client.post(preview_url)
        assert response_preview.status_code == status.HTTP_201_CREATED
        preview_token = response_preview.data['previewToken']

        # 3. User "views" the document using the preview token with the public client.
        # This simulates a browser session that will be used to create the view.
        view_data_url = f'/api/v1/links/{share_link.slug}/view-data/?previewToken={preview_token}'
        response_view_data = public_client.get(view_data_url)
        assert response_view_data.status_code == status.HTTP_200_OK

        # 4. The frontend would then create a ViewSession. We simulate this.
        # The public_client now has the 'preview_owner_email' in its session.
        response_create_view = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id}
        )
        assert response_create_view.status_code == status.HTTP_201_CREATED
        view_session = ViewSession.objects.get(id=response_create_view.data['id'])
        assert view_session.viewer_email == user.email

        # 5. As the authenticated owner, fetch the view sessions for the document.
        sessions_url = f'/api/v1/documents/{document.id}/view-sessions/'
        response_sessions = api_client.get(sessions_url)
        assert response_sessions.status_code == status.HTTP_200_OK

        # 6. Verify the 'is_owner_view' flag is true.
        results = response_sessions.json()['results']
        assert len(results) == 1
        assert results[0]['is_owner_view'] is True
        assert results[0]['viewer_email'] == user.email

    def test_non_owner_view_is_not_flagged(self, api_client, public_client, user, document):
        """
        Verify that a view session from a regular viewer is not flagged as 'is_owner_view'.
        """
        # 1. User (owner) creates a share link that requires email.
        share_link = ShareLink.objects.create(
            document=document,
            created_by=user,
            requires_email=True,
            requires_email_verification=False  # for simplicity
        )

        # 2. A different person requests access to the link.
        viewer_email = "random.viewer@example.com"
        request_access_url = f'/api/v1/links/{share_link.slug}/request-access/'
        response_access = public_client.post(request_access_url, {'email': viewer_email})
        assert response_access.status_code == status.HTTP_200_OK

        # 3. Frontend creates a ViewSession with the now-authorized public_client.
        response_create_view = public_client.post(
            '/api/v1/view-sessions/',
            {'share_link': share_link.id}
        )
        assert response_create_view.status_code == status.HTTP_201_CREATED

        # 4. As the authenticated owner, fetch the view sessions.
        sessions_url = f'/api/v1/documents/{document.id}/view-sessions/'
        response_sessions = api_client.get(sessions_url)
        assert response_sessions.status_code == status.HTTP_200_OK

        # 5. Verify the 'is_owner_view' flag is false for this external viewer.
        results = response_sessions.json()['results']
        assert len(results) == 1
        assert results[0]['is_owner_view'] is False
        assert results[0]['viewer_email'] == viewer_email

    def test_owner_view_flagged_when_user_email_has_uppercase_letters(
        self, api_client, user, document
    ):
        """
        Verify that is_owner_view evaluates to True even when request.user.email
        contains uppercase characters and ViewSession.viewer_email is lowercase.
        """
        user.email = "OwnerAdmin@Example.COM"
        user.save(update_fields=['email'])

        share_link = ShareLink.objects.create(document=document, created_by=user)
        ViewSession.objects.create(
            share_link=share_link,
            viewer_email="owneradmin@example.com",
            duration_seconds=10,
        )

        api_client.force_authenticate(user=user)
        sessions_url = f'/api/v1/documents/{document.id}/view-sessions/'
        response_sessions = api_client.get(sessions_url)
        assert response_sessions.status_code == status.HTTP_200_OK

        results = response_sessions.json()['results']
        assert len(results) == 1
        assert results[0]['is_owner_view'] is True



@pytest.mark.django_db
class TestShareLinkPageView:
    """Tests for the new secure, non-watermarked page serving view."""

    @pytest.fixture
    def document_with_pages(self, document):
        version = document.versions.get(is_primary=True)
        version.has_pages = True
        version.num_pages = 2
        version.save()
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key="pages/page_1.png"
        )
        DocumentPage.objects.create(
            document_version=version, page_number=2, storage_key="pages/page_2.png"
        )
        document.num_pages = 2
        document.save()
        return document

    @pytest.fixture
    def authorized_client(self, public_client, share_link_with_password):
        # Create a client and authorize its session by verifying a password.
        # This simulates a viewer who has already passed the first security step.
        verify_url = f'/api/v1/links/{share_link_with_password.slug}/verify-password/'
        response_verify = public_client.post(verify_url, {'password': 'password123'})
        assert response_verify.status_code == status.HTTP_200_OK
        return public_client

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_success_redirects(self, mock_fs_download_url, authorized_client, share_link_with_password, document_with_pages):
        """
        Test that an authorized request to the page endpoint successfully
        redirects to a temporary URL from the file server.
        """
        share_link_with_password.document = document_with_pages
        share_link_with_password.save()
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"

        url = f'/api/v1/links/{share_link_with_password.slug}/page/1/'
        response = authorized_client.get(url)

        assert response.status_code == status.HTTP_302_FOUND
        assert response.url == "http://test.coneshare.com/files/download/some-token"
        page = DocumentPage.objects.get(page_number=1)
        mock_fs_download_url.assert_called_once_with(page.storage_key, is_internal=False)

    def test_get_page_unauthorized_fails(self, public_client, share_link, document_with_pages):
        """
        Test that a request to the page endpoint without an authorized session
        is rejected.
        """
        share_link.document = document_with_pages
        share_link.save()

        url = f'/api/v1/links/{share_link.slug}/page/1/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_for_public_link_succeeds_after_view_data(self, mock_fs_download_url, public_client, share_link, document_with_pages):
        """
        Tests that viewing a public link (no password/email) authorizes the session
        to then successfully view pages.
        """
        share_link.document = document_with_pages
        share_link.save()

        # 1. Call view-data first to authorize the session
        view_data_url = f'/api/v1/links/{share_link.slug}/view-data/'
        response_view = public_client.get(view_data_url)
        assert response_view.status_code == status.HTTP_200_OK

        # 2. Now request the page - it should succeed
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"
        page_url = f'/api/v1/links/{share_link.slug}/page/1/'
        response_page = public_client.get(page_url)

        assert response_page.status_code == status.HTTP_302_FOUND
        assert response_page.url == "http://test.coneshare.com/files/download/some-token"

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_for_dataroom_success(self, mock_fs_download_url, dataroom, document_with_pages, user):
        """
        Test that a page for a document within a dataroom can be successfully retrieved.
        """
        client = APIClient()
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document_with_pages)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            password="password123"
        )
        # Authorize the client session
        verify_url = f'/api/v1/links/{link.slug}/verify-password/'
        response_verify = client.post(verify_url, {'password': 'password123'})
        assert response_verify.status_code == status.HTTP_200_OK

        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"
        url = f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}'
        response = client.get(url)

        assert response.status_code == status.HTTP_302_FOUND
        assert response.url == "http://test.coneshare.com/files/download/some-token"

    def test_get_page_for_dataroom_missing_doc_id(self, authorized_client, dataroom, share_link_with_password):
        """
        Test that a request to a dataroom link's page endpoint without a
        document_id fails.
        """
        share_link_with_password.dataroom = dataroom
        share_link_with_password.document = None
        share_link_with_password.save()

        url = f'/api/v1/links/{share_link_with_password.slug}/page/1/'
        response = authorized_client.get(url)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_get_non_existent_page_fails(self, authorized_client, share_link_with_password, document_with_pages):
        """Test that requesting a page number that does not exist returns a 404."""
        share_link_with_password.document = document_with_pages
        share_link_with_password.save()

        url = f'/api/v1/links/{share_link_with_password.slug}/page/99/'
        response = authorized_client.get(url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_requires_password_verification_when_email_configured(self, mock_fs_download_url, public_client, share_link_with_password_and_email, document_with_pages):
        """
        Test that accessing a document page on a password-protected link requires
        prior password verification, even when email access has been requested.
        """
        share_link_with_password_and_email.document = document_with_pages
        share_link_with_password_and_email.save()
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"

        # Request access with email without verifying password
        request_url = f'/api/v1/links/{share_link_with_password_and_email.slug}/request-access/'
        public_client.post(request_url, {'email': 'viewer@example.com'})

        # Page endpoint requires password verification
        page_url = f'/api/v1/links/{share_link_with_password_and_email.slug}/page/1/'
        response_page = public_client.get(page_url)
        assert response_page.status_code == status.HTTP_401_UNAUTHORIZED

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_requires_password_verification_when_nda_configured(self, mock_fs_download_url, public_client, user, document_with_pages):
        """
        Test that accessing a document page on a password-protected link requires
        prior password verification, even if an NDA acceptance has been submitted.
        """
        link = ShareLink.objects.create(
            document=document_with_pages,
            created_by=user,
            password="secretpassword",
            require_nda=True,
            nda_text="Confidential terms.",
            nda_version=1
        )
        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"

        accept_url = f'/api/v1/links/{link.slug}/accept-nda/'
        public_client.post(accept_url, {})

        # Access without password verification must be rejected
        page_url = f'/api/v1/links/{link.slug}/page/1/'
        response_page = public_client.get(page_url)
        assert response_page.status_code == status.HTTP_401_UNAUTHORIZED

    def test_request_access_allowed_as_first_gate_when_password_configured(self, public_client, share_link_with_password_and_email):
        """
        Verify that submitting email on request-access is accepted as the first gate
        even when the share link is password-protected (Issue #405).
        """
        # Step 1: Initial view-data prompts for email first
        view_data_url = f'/api/v1/links/{share_link_with_password_and_email.slug}/view-data/'
        response_view = public_client.get(view_data_url)
        assert response_view.status_code == status.HTTP_401_UNAUTHORIZED
        assert response_view.data.get('protectionType') == 'email'

        # Step 2: request-access with email succeeds without requiring password first
        request_url = f'/api/v1/links/{share_link_with_password_and_email.slug}/request-access/'
        response = public_client.post(request_url, {'email': 'viewer@example.com'})
        assert response.status_code == status.HTTP_200_OK

    def test_verify_password_requires_email_verification_when_email_configured(self, public_client, share_link_with_password_and_email):
        """
        Verify that submitting password on verify-password requires prior email verification
        when the share link requires email.
        """
        verify_url = f'/api/v1/links/{share_link_with_password_and_email.slug}/verify-password/'
        response = public_client.post(verify_url, {'password': 'testpassword'})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data.get('protectionType') == 'email'

    def test_magic_link_confirmation_preserves_password_gate(self, public_client, user, document):
        """
        Verify that confirming an email verification magic link does not grant
        password verification on a password-protected share link and preserves
        existing session authorization keys.
        """
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="secretpassword",
            requires_email=True,
            requires_email_verification=True,
            require_nda=True,
            nda_text="Terms",
            nda_version=1,
        )
        token = EmailVerificationToken.objects.create(share_link=link, email="viewer@example.com")

        # Pre-seed session with an existing key (e.g. nda_accepted_version) to verify in-place preservation
        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'nda_accepted_version': 1,
            }
        }
        session.save()

        # Step 1: GET view-data with token stages verification
        view_url = f'/api/v1/links/{link.slug}/view-data/?accessToken={token.token}'
        resp_stage = public_client.get(view_url)
        assert resp_stage.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_stage.data.get('protectionType') == 'email'
        assert resp_stage.data.get('requiresConfirmation') is True

        # Step 2: POST confirm-access consumes token
        confirm_url = f'/api/v1/links/{link.slug}/verify-access-token/confirm/'
        resp_confirm = public_client.post(confirm_url, {'token': token.token})
        assert resp_confirm.status_code == status.HTTP_200_OK

        # Verify existing session keys were preserved and not overwritten
        session_after = public_client.session
        auth_status = session_after.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('email_verified') is True
        assert auth_status.get('viewer_email') == 'viewer@example.com'
        assert auth_status.get('nda_accepted_version') == 1
        assert auth_status.get('password_verified') is not True

        # Step 3: Verify that session continues to require password verification
        resp_view_after = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert resp_view_after.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_view_after.data.get('protectionType') == 'password'

        # Step 4: After verifying password, access is granted (since NDA was pre-accepted in session)
        resp_pw = public_client.post(f'/api/v1/links/{link.slug}/verify-password/', {'password': 'secretpassword'})
        assert resp_pw.status_code == status.HTTP_200_OK

        resp_final = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert resp_final.status_code == status.HTTP_200_OK

    def test_sequential_gates_email_then_password_then_nda_end_to_end(self, public_client, user, document):
        """
        Verify end-to-end sequential gate progression: Email -> Password -> NDA.
        """
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            requires_email=True,
            requires_email_verification=False,
            password="secretpassword",
            require_nda=True,
            nda_text="Confidential terms.",
            nda_version=1,
        )

        view_url = f'/api/v1/links/{link.slug}/view-data/'

        # Gate 1: Email prompted first
        resp1 = public_client.get(view_url)
        assert resp1.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp1.data.get('protectionType') == 'email'

        # Attempting later gates directly fails
        resp_pw_early = public_client.post(f'/api/v1/links/{link.slug}/verify-password/', {'password': 'secretpassword'})
        assert resp_pw_early.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_pw_early.data.get('protectionType') == 'email'

        resp_nda_early = public_client.post(f'/api/v1/links/{link.slug}/accept-nda/', {})
        assert resp_nda_early.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_nda_early.data.get('protectionType') == 'email'

        # Satisfy Gate 1: Email
        resp_email = public_client.post(f'/api/v1/links/{link.slug}/request-access/', {'email': 'viewer@example.com'})
        assert resp_email.status_code == status.HTTP_200_OK

        # Gate 2: Password prompted second
        resp2 = public_client.get(view_url)
        assert resp2.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp2.data.get('protectionType') == 'password'

        # Attempting NDA before password fails
        resp_nda_before_pw = public_client.post(f'/api/v1/links/{link.slug}/accept-nda/', {})
        assert resp_nda_before_pw.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_nda_before_pw.data.get('protectionType') == 'password'

        # Satisfy Gate 2: Password
        resp_pw = public_client.post(f'/api/v1/links/{link.slug}/verify-password/', {'password': 'secretpassword'})
        assert resp_pw.status_code == status.HTTP_200_OK

        # Gate 3: NDA prompted third
        resp3 = public_client.get(view_url)
        assert resp3.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp3.data.get('protectionType') == 'nda'

        # Satisfy Gate 3: NDA
        resp_nda = public_client.post(f'/api/v1/links/{link.slug}/accept-nda/', {})
        assert resp_nda.status_code == status.HTTP_200_OK

        # All gates satisfied -> 200 OK
        resp_final = public_client.get(view_url)
        assert resp_final.status_code == status.HTTP_200_OK

    def test_accept_nda_requires_password_verification_when_password_configured(self, public_client, user, document):
        """
        Test that accepting an NDA requires prior password verification when the link has a password.
        """
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="secretpassword",
            require_nda=True,
            nda_text="Confidential terms.",
            nda_version=1
        )
        accept_url = f'/api/v1/links/{link.slug}/accept-nda/'
        response = public_client.post(accept_url, {})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data.get('protectionType') == 'password'

    def test_accept_nda_requires_email_verification_when_email_configured(self, public_client, user, document):
        """
        Test that accepting an NDA requires email verification when the link requires an email.
        """
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            requires_email=True,
            require_nda=True,
            nda_text="Confidential terms.",
            nda_version=1
        )
        accept_url = f'/api/v1/links/{link.slug}/accept-nda/'
        response = public_client.post(accept_url, {})
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data.get('protectionType') == 'email'

        # After verifying email, accepting NDA succeeds
        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'email_verified': True,
                'viewer_email': 'viewer@example.com'
            }
        }
        session.save()
        response_after = public_client.post(accept_url, {})
        assert response_after.status_code == status.HTTP_200_OK

    def test_get_page_when_watermark_enabled_on_document_link_returns_403(self, authorized_client, share_link_with_password, document_with_pages):
        """
        Test that accessing unwatermarked page image returns 403 Forbidden
        when watermarking is enabled on a document share link.
        """
        share_link_with_password.document = document_with_pages
        share_link_with_password.enable_watermark = True
        share_link_with_password.watermark_text = "Confidential {{email}}"
        share_link_with_password.save()

        url = f'/api/v1/links/{share_link_with_password.slug}/page/1/'
        response = authorized_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.data.get('message') == "Watermarking is enabled for this file. Unwatermarked pages cannot be served directly."

    def test_get_page_when_watermark_enabled_on_dataroom_setting_returns_403(self, dataroom, document_with_pages, user):
        """
        Test that accessing unwatermarked page image returns 403 Forbidden
        when watermarking is enabled on a dataroom document setting.
        """
        client = APIClient()
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document_with_pages)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            password="password123",
            watermark_text="Confidential {{email}}"
        )
        setting, _ = ShareLinkDataroomSetting.objects.get_or_create(share_link=link, dataroom_document=ddoc)
        setting.enable_watermark = True
        setting.is_visible = True
        setting.save()

        verify_url = f'/api/v1/links/{link.slug}/verify-password/'
        response_verify = client.post(verify_url, {'password': 'password123'})
        assert response_verify.status_code == status.HTTP_200_OK

        url = f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}'
        response = client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.data.get('message') == "Watermarking is enabled for this file. Unwatermarked pages cannot be served directly."

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_when_watermark_disabled_on_dataroom_setting_succeeds(self, mock_fs_download_url, dataroom, document_with_pages, user):
        """
        Test that accessing unwatermarked page image succeeds (302) when watermarking
        is disabled on a dataroom document setting, even if the link has watermark_text.
        """
        client = APIClient()
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document_with_pages)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            password="password123",
            watermark_text="Confidential {{email}}"
        )
        setting, _ = ShareLinkDataroomSetting.objects.get_or_create(share_link=link, dataroom_document=ddoc)
        setting.enable_watermark = False
        setting.is_visible = True
        setting.save()

        verify_url = f'/api/v1/links/{link.slug}/verify-password/'
        response_verify = client.post(verify_url, {'password': 'password123'})
        assert response_verify.status_code == status.HTTP_200_OK

        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"
        url = f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}'
        response = client.get(url)

        assert response.status_code == status.HTTP_302_FOUND

    @override_settings(SITE_DOMAIN="http://test.coneshare.com")
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_get_page_when_watermark_enabled_but_no_watermark_text_fails(self, mock_fs_download_url, authorized_client, share_link_with_password, document_with_pages):
        """
        Test that if enable_watermark is True, unwatermarked page serving is rejected
        even if watermark_text was initially empty.
        """
        share_link_with_password.document = document_with_pages
        share_link_with_password.enable_watermark = True
        share_link_with_password.watermark_text = ""
        share_link_with_password.save()

        mock_fs_download_url.return_value = "http://test.coneshare.com/files/download/some-token"
        url = f'/api/v1/links/{share_link_with_password.slug}/page/1/'
        response = authorized_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "Watermarking is enabled for this file" in response.data['message']


@pytest.mark.django_db
class TestWatermarkingViews:
    """Tests for the dynamic watermarking endpoints."""

    @staticmethod
    def _authorize_link_session(client, link, viewer_email=''):
        session = client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'password_verified': True,
                'email_verified': True,
                'viewer_email': viewer_email,
            }
        }
        session.save()

    @pytest.fixture
    def document_with_page(self, document):
        """Fixture for a document that has one page."""
        version = document.versions.get(is_primary=True)
        version.has_pages = True
        version.num_pages = 1
        version.original_storage_key = "path/to/original.pdf"
        version.save()
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key="pages/page_1.png"
        )
        document.num_pages = 1
        document.type = 'pdf'
        document.save()
        return document

    @pytest.fixture
    def watermarked_link(self, share_link_with_watermark, document_with_page):
        """Connects the watermarked link to the document with a page."""
        share_link_with_watermark.document = document_with_page
        share_link_with_watermark.save()
        return share_link_with_watermark

    @pytest.fixture
    def office_document(self, document_factory):
        """Fixture for an office document."""
        doc = document_factory(name="Test Office.docx", type='document')
        # We need to give the version a storage_key, which for office docs is the converted PDF key
        version = doc.versions.get(is_primary=True)
        version.storage_key = "path/to/converted.pdf"
        version.save()
        return doc

    @pytest.fixture
    def watermarked_office_link(self, office_document, user):
        """Fixture for a watermarked link to an office document."""
        return ShareLink.objects.create(
            document=office_document,
            created_by=user,
            enable_watermark=True,
            watermark_text="Office Confidential",
            allow_download=True
        )

    @pytest.fixture
    def watermarked_image_link(self, image_document_with_content, user):
        """Fixture for a watermarked link to an image document."""
        return ShareLink.objects.create(
            document=image_document_with_content,
            created_by=user,
            enable_watermark=True,
            watermark_text="Image Confidential",
            allow_download=True
        )

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_success(self, mock_fs_download_url, mock_requests_get, public_client, watermarked_link):
        """Test that a watermarked page image is rendered successfully."""
        self._authorize_link_session(public_client, watermarked_link)
        mock_fs_download_url.return_value = "/files/download/token"
        img = Image.new('RGB', (100, 100), color='white')
        buffer = BytesIO()
        img.save(buffer, 'JPEG')
        buffer.seek(0)

        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = buffer.getvalue()
        mock_requests_get.return_value = mock_response

        url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'image/jpeg'

        page = DocumentPage.objects.get(page_number=1)
        mock_fs_download_url.assert_called_once_with(page.storage_key, is_internal=True)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_watermarked_pdf_file_success(self, mock_fs_download_url, mock_requests_get, public_client, watermarked_link):
        """Test that a watermarked PDF file is generated and served for download with the correct extension."""
        mock_fs_download_url.return_value = "/files/download/token"
        pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = pdf_content
        mock_requests_get.return_value = mock_response

        url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'application/pdf'
        # The document name is "Test Document.pdf". The view logic should produce "Test_Document.pdf".
        assert 'attachment; filename="Test_Document.pdf"' in response.get('Content-Disposition')

        assert response.content.startswith(b'%PDF-')
        assert len(response.content) > len(pdf_content)

        version = watermarked_link.document.versions.get(is_primary=True)
        mock_fs_download_url.assert_called_once_with(version.original_storage_key, is_internal=True)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_watermarked_pdf_file_inline_disposition_for_printing(self, mock_fs_download_url, mock_requests_get, public_client, watermarked_link):
        """Test that passing inline=true produces Content-Disposition: inline for printing."""
        mock_fs_download_url.return_value = "/files/download/token"
        pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = pdf_content
        mock_requests_get.return_value = mock_response

        url = f'/api/v1/links/{watermarked_link.slug}/download-file/?inline=true'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'application/pdf'
        assert 'inline; filename="Test_Document.pdf"' in response.get('Content-Disposition')

    @staticmethod
    def _mock_render_pdf_pages(recorded_calls=None, existing_jpegs_on_next_batch=None):
        """Return a convert_from_path side_effect writing real JPEG files into output_folder."""
        def _render(pdf_path, dpi, fmt, first_page, last_page, output_folder, paths_only, timeout=None):
            assert fmt == 'jpeg'
            assert paths_only is True
            assert timeout == FLATTEN_PDF_BATCH_TIMEOUT
            assert Path(pdf_path).exists()
            if existing_jpegs_on_next_batch is not None:
                existing_jpegs_on_next_batch.append(len(list(Path(output_folder).glob('*.jpg'))))
            if recorded_calls is not None:
                recorded_calls.append((first_page, last_page, dpi))
            paths = []
            for page_num in range(first_page, last_page + 1):
                img_path = Path(output_folder) / f"page_{page_num}.jpg"
                Image.new('RGB', (100, 100), color='white').save(img_path, format='JPEG')
                paths.append(str(img_path))
            return paths
        return _render

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_success(self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link):
        """Test that a watermarked PDF file is generated, flattened, and served for download."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True):
            mock_fs_download_url.return_value = "/files/download/token"
            pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = pdf_content
            mock_requests_get.return_value = mock_response

            mock_convert.side_effect = self._mock_render_pdf_pages()

            url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
            response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert response.status_code == status.HTTP_200_OK
            assert response.get('Content-Type') == 'application/pdf'
            assert 'attachment; filename="Test_Document.pdf"' in response.get('Content-Disposition')
            assert response.content.startswith(b'%PDF-')
            mock_convert.assert_called_once()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_batched_rendering_and_cleanup(
        self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link
    ):
        """Test that multi-page PDFs are rasterized in bounded batches with immediate temp file cleanup."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=10):
            mock_fs_download_url.return_value = "/files/download/token"
            pdf_writer = PdfWriter()
            for _ in range(7):
                pdf_writer.add_blank_page(width=200, height=200)
            src_buf = BytesIO()
            pdf_writer.write(src_buf)

            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = src_buf.getvalue()
            mock_requests_get.return_value = mock_response

            recorded_calls = []
            leftover_jpegs_at_batch_start = []
            mock_convert.side_effect = self._mock_render_pdf_pages(
                recorded_calls=recorded_calls,
                existing_jpegs_on_next_batch=leftover_jpegs_at_batch_start,
            )

            url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
            response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert response.status_code == status.HTTP_200_OK
            assert response.get('Content-Type') == 'application/pdf'
            assert recorded_calls == [(1, 5, 150), (6, 7, 150)]
            assert leftover_jpegs_at_batch_start == [0, 0]
            output_reader = PdfReader(BytesIO(response.content))
            assert len(output_reader.pages) == 7

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_fallback_on_oversized_canvas(
        self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link
    ):
        """PDFs with oversized page canvases (direct MediaBox or /UserUnit scaling) fall back to vector watermarking."""
        url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
        mock_fs_download_url.return_value = "/files/download/token"

        oversized_direct = PdfWriter()
        oversized_direct.add_blank_page(width=14400, height=14400)
        direct_buf = BytesIO()
        oversized_direct.write(direct_buf)

        oversized_user_unit = PdfWriter()
        scaled_page = oversized_user_unit.add_blank_page(width=612, height=792)
        scaled_page[NameObject('/UserUnit')] = FloatObject(100)
        unit_buf = BytesIO()
        oversized_user_unit.write(unit_buf)

        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=10):
            for payload in (direct_buf.getvalue(), unit_buf.getvalue()):
                mock_response = MagicMock()
                mock_response.raise_for_status.return_value = None
                mock_response.content = payload
                mock_requests_get.return_value = mock_response

                response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

                assert response.status_code == status.HTTP_200_OK
                assert response.get('Content-Type') == 'application/pdf'
                assert response.content.startswith(b'%PDF-')
                mock_convert.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_rejects_partial_batch(
        self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link
    ):
        """Test that PDF flattening raises WatermarkingError (500) if a batch returns fewer pages than requested."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=10):
            mock_fs_download_url.return_value = "/files/download/token"
            pdf_writer = PdfWriter()
            for _ in range(7):
                pdf_writer.add_blank_page(width=200, height=200)
            src_buf = BytesIO()
            pdf_writer.write(src_buf)

            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = src_buf.getvalue()
            mock_requests_get.return_value = mock_response

            full_render = self._mock_render_pdf_pages()

            def _partial_render(pdf_path, dpi, fmt, first_page, last_page, output_folder, paths_only, timeout=None):
                paths = full_render(
                    pdf_path, dpi, fmt, first_page, last_page, output_folder, paths_only, timeout=timeout
                )
                # Simulate Poppler failing partway through the first batch (3 of 5 pages written)
                return paths[:3] if first_page == 1 else paths

            mock_convert.side_effect = _partial_render

            url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
            response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert response.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
            mock_convert.assert_called_once()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_fallback_on_page_limit(self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link):
        """Test that PDF flattening falls back to vector watermarking when page limit is exceeded."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=5):
            mock_fs_download_url.return_value = "/files/download/token"
            pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = pdf_content
            mock_requests_get.return_value = mock_response

            # Mock primary version to have a page count exceeding MAX_PREVIEW_PAGES
            version = watermarked_link.document.versions.get(is_primary=True)
            version.num_pages = 10
            version.save()

            url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
            response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert response.status_code == status.HTTP_200_OK
            assert response.get('Content-Type') == 'application/pdf'

            # Since it falls back to vector watermarking, poppler convert_from_path should NOT be called
            mock_convert.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_watermarked_pdf_file_flattened_fallback_when_num_pages_missing(
        self, mock_convert, mock_fs_download_url, mock_requests_get, public_client, watermarked_link
    ):
        """Test that PDF flattening falls back to vector watermarking when version.num_pages is None but actual PDF exceeds MAX_PREVIEW_PAGES."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=2):
            mock_fs_download_url.return_value = "/files/download/token"
            pdf_writer = PdfWriter()
            for _ in range(3):
                pdf_writer.add_blank_page(width=200, height=200)
            src_buf = BytesIO()
            pdf_writer.write(src_buf)

            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = src_buf.getvalue()
            mock_requests_get.return_value = mock_response

            version = watermarked_link.document.versions.get(is_primary=True)
            version.num_pages = None
            version.save()

            url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
            response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

            assert response.status_code == status.HTTP_200_OK
            assert response.get('Content-Type') == 'application/pdf'
            assert len(PdfReader(BytesIO(response.content)).pages) == 3
            mock_convert.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_watermarked_office_file_as_pdf(self, mock_fs_download_url, mock_requests_get, public_client, watermarked_office_link):
        """Test that a watermarked office doc is generated as a PDF for download with the correct extension."""
        mock_fs_download_url.return_value = "/files/download/token"
        pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = pdf_content
        mock_requests_get.return_value = mock_response

        document = watermarked_office_link.document
        assert document.name.endswith('.docx')

        url = f'/api/v1/links/{watermarked_office_link.slug}/download-file/'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'application/pdf'
        assert 'attachment; filename="Test_Office.pdf"' in response.get('Content-Disposition')
        mock_fs_download_url.assert_called_once_with(document.versions.get(is_primary=True).storage_key, is_internal=True)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_watermarked_image_file_success(self, mock_fs_download_url, mock_requests_get, public_client, watermarked_image_link):
        """Test that a watermarked image is generated as a JPEG for download with the correct extension."""
        mock_fs_download_url.return_value = "/files/download/token"
        # Simulate a 1x1 transparent GIF being downloaded from storage
        img_content = (
            b'GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00'
            b'!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01'
            b'\x00\x00\x02\x02D\x01\x00;'
        )

        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = img_content
        mock_requests_get.return_value = mock_response

        document = watermarked_image_link.document
        assert document.name.endswith('.gif')

        url = f'/api/v1/links/{watermarked_image_link.slug}/download-file/'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'image/jpeg'
        assert 'attachment; filename="test_image.jpg"' in response.get('Content-Disposition')
        
        # Verify the generated image is valid
        try:
            Image.open(BytesIO(response.content))
        except Exception:
            pytest.fail("The response content is not a valid image.")

    def test_download_watermarked_file_not_allowed(self, public_client, watermarked_link):
        """Test that downloading is forbidden if allow_download is false."""
        watermarked_link.allow_download = False
        watermarked_link.save()

        url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "not allowed for this item" in response.data['message']

    def test_download_video_with_watermark_enabled_returns_403(self, public_client, document_with_page):
        """
        Test that downloading a video is blocked (403 Forbidden) if watermarking
        is enabled on the link.
        """
        # Change the document to a video
        document_with_page.type = 'video'
        document_with_page.save()

        # Create a share link with watermarking enabled.
        # We bypass serializer validation by creating the model instance directly in test setup
        # to simulate a dataroom link or admin update scenario.
        link = ShareLink.objects.create(
            document=document_with_page,
            created_by=document_with_page.created_by,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
            allow_download=True
        )

        url = f'/api/v1/links/{link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "not allowed for this item" in response.data['message']

    def test_download_file_watermark_blocked_when_exceeds_size_limit(self, public_client, watermarked_link):
        """
        Test that downloading a watermarked document is blocked (403 Forbidden)
        if its file size exceeds the MAX_WATERMARK_FILE_SIZE_MB threshold to prevent worker OOM.
        """
        version = watermarked_link.document.versions.get(is_primary=True)
        version.file_size = 500 * 1024 * 1024  # 500MB
        version.save()
        watermarked_link.document.file_size = 500 * 1024 * 1024
        watermarked_link.document.save()

        url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "exceeds the maximum" in response.data['message']

    def test_view_data_disables_download_when_watermarked_file_exceeds_size_limit(self, public_client, watermarked_link):
        """
        Test that view-data sets allow_download=False when watermarking is enabled
        on a document that exceeds the watermark size limit.
        """
        version = watermarked_link.document.versions.get(is_primary=True)
        version.file_size = 500 * 1024 * 1024  # 500MB
        version.save()
        watermarked_link.document.file_size = 500 * 1024 * 1024
        watermarked_link.document.save()

        url = f'/api/v1/links/{watermarked_link.slug}/view-data/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['link_settings']['allow_download'] is False

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_non_watermarked_file_redirects(self, mock_fs_download_url, public_client, document_with_page):
        """
        Test that downloading a non-watermarked file redirects to a secure
        download URL.
        """
        link = ShareLink.objects.create(
            document=document_with_page,
            created_by=document_with_page.created_by,
            enable_watermark=False,
            allow_download=True
        )
        version = document_with_page.versions.get(is_primary=True)

        mock_fs_download_url.return_value = "http://fileserver.test/download/some-token"

        url = f'/api/v1/links/{link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_302_FOUND
        assert response.url == "http://fileserver.test/download/some-token"
        mock_fs_download_url.assert_called_once_with(version.original_storage_key, is_internal=False, filename=document_with_page.name)

    def test_download_non_watermarked_file_not_allowed(self, public_client, document_with_page):
        """Test that downloading is forbidden if allow_download is false for a non-watermarked link."""
        link = ShareLink.objects.create(
            document=document_with_page,
            created_by=document_with_page.created_by,
            enable_watermark=False,
            allow_download=False
        )
        url = f'/api/v1/links/{link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "not allowed for this item" in response.data['message']

    def test_render_page_for_link_without_watermark_fails(self, public_client, share_link):
        """Test that the render endpoint fails if watermarking is not enabled."""
        self._authorize_link_session(public_client, share_link)
        url = f'/api/v1/links/{share_link.slug}/render-page/1/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'Watermarking is not enabled' in response.data['message']

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_returns_caching_headers(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """Test that the initial response for a watermarked page includes ETag and Cache-Control headers."""
        self._authorize_link_session(public_client, watermarked_link)
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        img = Image.new('RGB', (100, 100), color='white')
        buffer = BytesIO()
        img.save(buffer, 'JPEG')
        buffer.seek(0)
        mock_response.content = buffer.getvalue()
        mock_requests_get.return_value = mock_response

        url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response = public_client.get(url, REMOTE_ADDR='192.168.1.1')

        assert response.status_code == status.HTTP_200_OK
        assert 'ETag' in response
        assert response['ETag'] is not None
        assert 'Cache-Control' in response
        assert response['Cache-Control'] == 'private, no-cache'
        mock_requests_get.assert_called_once_with(
            "http://core:8080/files/download/token",
            timeout=FILESERVER_FETCH_TIMEOUT,
        )

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_rejects_direct_image_exceeding_watermark_size_limit(
        self, mock_fs_download, mock_requests_get, public_client, user
    ):
        """Direct images exceeding MAX_WATERMARK_FILE_SIZE_MB return 400 before fetching storage."""
        doc = Document.objects.create(
            name="large-photo.png",
            type="image",
            content_type="image/png",
            download_only=False,
            file_size=30 * 1024 * 1024,
            organization=user.organization,
            created_by=user,
            status="ready",
        )
        DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            is_primary=True,
            type="image",
            content_type="image/png",
            original_storage_key=f"{user.organization.id}/large-photo.png",
            file_size=30 * 1024 * 1024,
            has_pages=True,
        )
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            enable_watermark=True,
            watermark_text="Confidential",
        )
        self._authorize_link_session(public_client, link)

        with override_settings(MAX_PREVIEW_FILE_SIZE_MB=100, MAX_WATERMARK_FILE_SIZE_MB=25):
            response = public_client.get(f'/api/v1/links/{link.slug}/render-page/1/')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'maximum limit (25MB)' in response.data['message']
        mock_fs_download.assert_not_called()
        mock_requests_get.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_rejects_oversized_direct_image_without_pages(
        self, mock_fs_download, mock_requests_get, public_client, user
    ):
        """Oversized direct images with has_pages=False return 404 from render-page without fetching storage."""
        doc = Document.objects.create(
            name="oversized.png",
            type="image",
            content_type="image/png",
            download_only=True,
            file_size=500 * 1024 * 1024,
            organization=user.organization,
            created_by=user,
            status="ready",
        )
        DocumentVersion.objects.create(
            document=doc,
            version_number=1,
            is_primary=True,
            type="image",
            content_type="image/png",
            original_storage_key=f"{user.organization.id}/oversized.png",
            file_size=500 * 1024 * 1024,
            has_pages=False,
        )
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            enable_watermark=True,
            watermark_text="Confidential",
        )
        self._authorize_link_session(public_client, link)

        response = public_client.get(f'/api/v1/links/{link.slug}/render-page/1/')

        assert response.status_code == status.HTTP_404_NOT_FOUND
        mock_fs_download.assert_not_called()
        mock_requests_get.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_with_etag_returns_304(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """Test that sending a valid ETag in If-None-Match returns a 304 Not Modified."""
        self._authorize_link_session(public_client, watermarked_link)
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        img = Image.new('RGB', (100, 100), color='white')
        buffer = BytesIO()
        img.save(buffer, 'JPEG')
        buffer.seek(0)
        mock_response.content = buffer.getvalue()
        mock_requests_get.return_value = mock_response

        # First request to get the ETag
        url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response1 = public_client.get(url, REMOTE_ADDR='192.168.1.1')
        assert response1.status_code == status.HTTP_200_OK
        etag = response1['ETag']

        # Second request with the ETag
        response2 = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=etag)
        assert response2.status_code == status.HTTP_304_NOT_MODIFIED
        assert response2['ETag'] == etag
        assert response2['Cache-Control'] == 'private, no-cache'

        # Weak/multi-ETag If-None-Match header also returns 304 with private cache headers
        response3 = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=f'"other", W/{etag}')
        assert response3.status_code == status.HTTP_304_NOT_MODIFIED
        assert response3['ETag'] == etag
        assert response3['Cache-Control'] == 'private, no-cache'

        # Ensure the file was only fetched once
        mock_fs_download.assert_called_once()
        mock_requests_get.assert_called_once()

        # After NDA version bump, presenting the previously valid ETag is rejected instead of 304
        watermarked_link.require_nda = True
        watermarked_link.nda_text = "Updated NDA"
        watermarked_link.save()
        response4 = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=etag)
        assert response4.status_code == status.HTTP_403_FORBIDDEN

    @patch('sharelinks.views._generate_watermarked_image')
    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_watermarked_file_download_sets_private_no_store_cache_control(
        self, mock_wm_pdf, mock_wm_image, public_client, watermarked_link
    ):
        """Watermarked image and PDF downloads emit Cache-Control: private, no-store."""
        self._authorize_link_session(public_client, watermarked_link)
        watermarked_link.allow_download = True
        watermarked_link.save()

        # 1. PDF watermarked download
        mock_wm_pdf.return_value = BytesIO(b'%PDF-1.4 test')
        pdf_resp = public_client.get(f'/api/v1/links/{watermarked_link.slug}/download-file/?inline=true')
        assert pdf_resp.status_code == status.HTTP_200_OK
        assert pdf_resp['Cache-Control'] == 'private, no-store'

        # 2. Image watermarked download
        watermarked_link.document.type = 'image'
        watermarked_link.document.save(update_fields=['type'])
        mock_wm_image.return_value = (BytesIO(b'fake-jpeg'), 'image/jpeg')
        img_resp = public_client.get(f'/api/v1/links/{watermarked_link.slug}/download-file/?inline=true')
        assert img_resp.status_code == status.HTTP_200_OK
        assert img_resp['Cache-Control'] == 'private, no-store'

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_with_changed_link_returns_200(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """
        Test that ETag validation fails and returns a new 200 response if the
        link's watermark text has changed.
        """
        self._authorize_link_session(public_client, watermarked_link)
        def setup_mocks(*args, **kwargs):
            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            img = Image.new('RGB', (100, 100), color='white')
            buffer = BytesIO()
            img.save(buffer, 'JPEG')
            buffer.seek(0)
            mock_response.content = buffer.getvalue()
            mock_requests_get.return_value = mock_response

        mock_fs_download.return_value = "http://core:8080/files/download/token"
        setup_mocks()

        # First request to get the ETag
        url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response1 = public_client.get(url, REMOTE_ADDR='192.168.1.1')
        assert response1.status_code == status.HTTP_200_OK
        etag1 = response1['ETag']

        # Change the watermark text, which should invalidate the ETag
        watermarked_link.watermark_text = "New Watermark"
        watermarked_link.save()

        # Second request with the old ETag
        response2 = public_client.get(url, REMOTE_ADDR='192.168.1.1', HTTP_IF_NONE_MATCH=etag1)
        assert response2.status_code == status.HTTP_200_OK
        etag2 = response2['ETag']

        assert etag1 != etag2

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_etag_varies_by_email(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """
        Test that the ETag for a watermarked page is different for different
        viewers when the {{email}} variable is used.
        """
        watermarked_link.requires_email = True
        watermarked_link.watermark_text = "Viewed by {{email}}"
        watermarked_link.save()

        def setup_mocks(*args, **kwargs):
            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            img = Image.new('RGB', (100, 100), color='white')
            buffer = BytesIO()
            img.save(buffer, 'JPEG')
            buffer.seek(0)
            mock_response.content = buffer.getvalue()
            mock_requests_get.return_value = mock_response

        mock_fs_download.return_value = "http://core:8080/files/download/token"
        setup_mocks()

        # --- Viewer 1 ---
        # Authorize viewer 1
        request_url = f'/api/v1/links/{watermarked_link.slug}/request-access/'
        public_client.post(request_url, {'email': 'viewer1@example.com'})

        # Get ETag for viewer 1
        render_url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response1 = public_client.get(render_url, REMOTE_ADDR='192.168.1.1')
        assert response1.status_code == status.HTTP_200_OK
        etag1 = response1['ETag']

        # --- Viewer 2 ---
        # Use a new client to simulate a new viewer with a clean session
        client2 = APIClient()
        request_url = f'/api/v1/links/{watermarked_link.slug}/request-access/'
        client2.post(request_url, {'email': 'viewer2@example.com'})

        # Get ETag for viewer 2
        response2 = client2.get(render_url, REMOTE_ADDR='192.168.1.1')
        assert response2.status_code == status.HTTP_200_OK
        etag2 = response2['ETag']

        assert etag1 is not None
        assert etag2 is not None
        assert etag1 != etag2

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_etag_varies_by_x_real_ip(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """
        Test that the ETag for a watermarked page is different for different
        viewers when the IP address is taken from X-Real-IP.
        """
        self._authorize_link_session(public_client, watermarked_link)
        watermarked_link.watermark_text = "Viewed from {{ip-address}}"
        watermarked_link.save()

        def setup_mocks(*args, **kwargs):
            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            img = Image.new('RGB', (100, 100), color='white')
            buffer = BytesIO()
            img.save(buffer, 'JPEG')
            buffer.seek(0)
            mock_response.content = buffer.getvalue()
            mock_requests_get.return_value = mock_response

        mock_fs_download.return_value = "http://core:8080/files/download/token"
        setup_mocks()

        # --- Viewer 1 ---
        render_url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response1 = public_client.get(render_url, HTTP_X_REAL_IP='1.1.1.1', REMOTE_ADDR='127.0.0.1')
        assert response1.status_code == status.HTTP_200_OK
        etag1 = response1['ETag']

        # --- Viewer 2 ---
        # Use the same client but a different X-Real-IP from trusted proxy
        response2 = public_client.get(render_url, HTTP_X_REAL_IP='2.2.2.2', REMOTE_ADDR='127.0.0.1')
        assert response2.status_code == status.HTTP_200_OK
        etag2 = response2['ETag']

        assert etag1 is not None
        assert etag2 is not None
        assert etag1 != etag2

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_from_dataroom_success(self, mock_fs_download, mock_requests_get, public_client, dataroom_with_watermarked_link):
        """Test that a watermarked page can be rendered from a dataroom link."""
        self._authorize_link_session(public_client, dataroom_with_watermarked_link['link'])
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        img = Image.new('RGB', (100, 100), color='white')
        buffer = BytesIO()
        img.save(buffer, 'JPEG')
        buffer.seek(0)
        mock_response.content = buffer.getvalue()
        mock_requests_get.return_value = mock_response

        link = dataroom_with_watermarked_link['link']
        ddoc = dataroom_with_watermarked_link['ddoc']

        url = f'/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'image/jpeg'

    def test_render_watermarked_page_without_authorized_session_fails(self, public_client, watermarked_link):
        """Direct access to render-page must require an authorized session."""
        url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data['message'] == 'Authorization required to view this content.'

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_render_watermarked_page_requires_password_verification_when_email_configured(self, mock_fs_download, mock_requests_get, public_client, watermarked_link):
        """
        Test that rendering a watermarked page on a password-protected link requires
        password verification even when email capture is configured.
        """
        watermarked_link.password = "secretpassword"
        watermarked_link.requires_email = True
        watermarked_link.requires_email_verification = False
        watermarked_link.save()

        # Request access with email without verifying password
        request_url = f'/api/v1/links/{watermarked_link.slug}/request-access/'
        public_client.post(request_url, {'email': 'viewer@example.com'})

        # Render watermarked page requires password verification
        render_url = f'/api/v1/links/{watermarked_link.slug}/render-page/1/'
        response = public_client.get(render_url)
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.fixture
    def dataroom_with_watermarked_link(self, dataroom, user, document_with_page):
        """
        Sets up a dataroom with a document and a watermarked share link.
        """
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document_with_page)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
            allow_download=True  # Link-level setting
        )
        return {
            'link': link,
            'document': document_with_page,
            'ddoc': ddoc,
        }

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_watermarked_file_from_dataroom_success(self, mock_fs_download, mock_requests_get, public_client, dataroom_with_watermarked_link):
        """Test that a watermarked file can be downloaded from a dataroom link."""
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
        mock_response.content = pdf_content
        mock_requests_get.return_value = mock_response

        link = dataroom_with_watermarked_link['link']
        document = dataroom_with_watermarked_link['document']
        ddoc = dataroom_with_watermarked_link['ddoc']

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.get('Content-Type') == 'application/pdf'
        assert f'attachment; filename="{get_valid_filename(document.name)}"' in response.get('Content-Disposition')
        assert len(response.content) > len(pdf_content)

    def test_download_watermarked_file_from_dataroom_permission_denied(self, public_client, dataroom_with_watermarked_link):
        """Test download is denied if dataroom item setting is allow_download=False."""
        link = dataroom_with_watermarked_link['link']
        ddoc = dataroom_with_watermarked_link['ddoc']

        # Override setting for this item
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.allow_download = False
        setting.save()

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "not allowed for this item" in response.data['message']

    def test_download_watermarked_video_from_dataroom_fails(self, public_client, dataroom_with_watermarked_link):
        """Test that downloading a video from a watermarked dataroom is blocked (403 Forbidden)."""
        link = dataroom_with_watermarked_link['link']
        document = dataroom_with_watermarked_link['document']
        ddoc = dataroom_with_watermarked_link['ddoc']

        # Change document type to video
        document.type = 'video'
        document.save()

        # Ensure the dataroom setting inherits enable_watermark=True and allow_download=True
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.allow_download = True
        setting.enable_watermark = True
        setting.save()

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "not allowed for this item" in response.data['message']

    def test_download_watermarked_file_from_dataroom_missing_doc_id(self, public_client, dataroom_with_watermarked_link):
        """Test that calling the download endpoint for a dataroom link without a dataroom_document_id fails."""
        link = dataroom_with_watermarked_link['link']
        url = f'/api/v1/links/{link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "dataroom_document_id is required" in response.data['message']

    def test_download_watermarked_file_from_dataroom_invalid_doc_id(self, public_client, dataroom_with_watermarked_link):
        """Test that downloading with a document_id not in the dataroom link fails."""
        link = dataroom_with_watermarked_link['link']
        invalid_doc_id = 'doc_00000000000000000000000000'
        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={invalid_doc_id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "permission to download" in response.data['message']

    def test_download_from_dataroom_denied_if_not_visible(self, public_client, dataroom_with_watermarked_link):
        """Test download is denied if dataroom document is not visible, even if download is allowed."""
        link = dataroom_with_watermarked_link['link']
        ddoc = dataroom_with_watermarked_link['ddoc']

        # Override setting for this item to be invisible, but downloadable
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.is_visible = False
        setting.allow_download = True
        setting.save()

        # Attacker tries to download it directly
        download_url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        response = public_client.get(download_url)

        # Before the fix, this would be 200 OK. After, it should be 403 Forbidden.
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "permission to download" in response.data['message']

    def test_dataroom_soft_deleted_document_denied_across_all_item_endpoints(
        self, public_client, user, dataroom_with_watermarked_link
    ):
        """
        Regression test: Moving a document to Trash (soft delete) must block all per-item
        dataroom share link endpoints (view-data, page, render-page, download-file, record-visit),
        and restoring it from Trash should make it accessible again.
        """
        link = dataroom_with_watermarked_link['link']
        document = dataroom_with_watermarked_link['document']
        ddoc = dataroom_with_watermarked_link['ddoc']

        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.is_visible = True
        setting.allow_download = True
        setting.enable_watermark = False
        setting.save()

        self._authorize_link_session(public_client, link)
        view_session = ViewSession.objects.create(share_link=link)

        # Soft-delete the underlying document (move to Trash)
        soft_delete_document(document, user)

        # 1. Root listing must omit it
        listing_resp = public_client.get(f'/api/v1/links/{link.slug}/view-data/')
        assert listing_resp.status_code == status.HTTP_200_OK
        assert listing_resp.data['items'] == []

        # 2. Per-item view-data must deny access
        view_resp = public_client.get(f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}')
        assert view_resp.status_code == status.HTTP_403_FORBIDDEN

        # 3. Direct page image endpoint (unwatermarked) must deny access
        page_resp = public_client.get(f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}')
        assert page_resp.status_code == status.HTTP_403_FORBIDDEN

        # 4. Watermarked page render endpoint must deny access
        setting.enable_watermark = True
        setting.save()
        render_resp = public_client.get(f'/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}')
        assert render_resp.status_code == status.HTTP_403_FORBIDDEN

        # 5. File download endpoint must deny access
        download_resp = public_client.get(f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}')
        assert download_resp.status_code == status.HTTP_403_FORBIDDEN

        # 6. Visit recording endpoint must reject deleted document
        visit_resp = public_client.post(
            f'/api/v1/view-sessions/{view_session.id}/record-visit/',
            {'dataroom_document_id': str(ddoc.id)},
            format='json',
        )
        assert visit_resp.status_code == status.HTTP_404_NOT_FOUND

        # Restoring from Trash makes it accessible again
        restore_item(document, 'document', user)
        restored_resp = public_client.get(f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}')
        assert restored_resp.status_code == status.HTTP_200_OK

    def test_dataroom_document_in_soft_deleted_folder_denied(
        self, public_client, user, dataroom, document_with_page
    ):
        """
        Regression test: Soft-deleting a personal folder cascades deleted_at to its documents,
        which must also block access via dataroom share links.
        """
        root_folder = Folder.objects.get_root_for_org(user.organization)
        personal_folder = Folder.objects.create(
            name="Confidential Folder",
            organization=user.organization,
            created_by=user,
            parent=root_folder,
        )
        document_with_page.folder = personal_folder
        document_with_page.save(update_fields=['folder'])

        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document_with_page)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, allow_download=True)
        self._authorize_link_session(public_client, link)

        soft_delete_folder(personal_folder, user)

        view_resp = public_client.get(f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}')
        assert view_resp.status_code == status.HTTP_403_FORBIDDEN

        download_resp = public_client.get(f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}')
        assert download_resp.status_code == status.HTTP_403_FORBIDDEN

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_dataroom_item_watermark_enforced_when_link_watermark_text_empty(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_watermarked_link
    ):
        """
        Verify that an item with enable_watermark=True enforces watermarking even if link.watermark_text is empty.
        """
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        pdf_content = b'%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\nxref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000059 00000 n \n0000000112 00000 n \ntrailer<</Size 4/Root 1 0 R>>\nstartxref\n178\n%%EOF'
        img = Image.new('RGB', (100, 100), color='white')
        img_buffer = BytesIO()
        img.save(img_buffer, 'JPEG')
        img_buffer.seek(0)

        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = img_buffer.getvalue()
        mock_requests_get.return_value = mock_response

        link = dataroom_with_watermarked_link['link']
        document = dataroom_with_watermarked_link['document']
        ddoc = dataroom_with_watermarked_link['ddoc']

        # Empty the link-level watermark
        link.enable_watermark = False
        link.watermark_text = ""
        link.save()

        # Enable watermark on the item
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        setting.enable_watermark = True
        setting.allow_download = True
        setting.save()

        self._authorize_link_session(public_client, link)

        # 1. view-data: must flag watermark, use render-page URL, and strip text_content
        url_view_data = f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc.id}'
        resp_view_data = public_client.get(url_view_data)
        assert resp_view_data.status_code == status.HTTP_200_OK
        assert resp_view_data.data['link_settings']['enable_watermark'] is True
        assert resp_view_data.data['link_settings']['resolved_watermark_text'] != ''
        assert '/render-page/1/' in resp_view_data.data['pages'][0]['url']
        assert resp_view_data.data['pages'][0]['text_content'] == {'lines': []}

        # 2. direct page access (/page/1/): must return 403 Forbidden
        url_page = f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}'
        resp_page = public_client.get(url_page)
        assert resp_page.status_code == status.HTTP_403_FORBIDDEN

        # 3. render-page (/render-page/1/): must return watermarked image
        url_render = f'/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}'
        resp_render = public_client.get(url_render, REMOTE_ADDR='192.168.1.1')
        assert resp_render.status_code == status.HTTP_200_OK
        assert resp_render.get('Content-Type') == 'image/jpeg'

        # 4. download-file: must generate and serve watermarked PDF
        mock_response.content = pdf_content

        url_download = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        resp_download = public_client.get(url_download, REMOTE_ADDR='192.168.1.1')
        assert resp_download.status_code == status.HTTP_200_OK
        assert resp_download.get('Content-Type') == 'application/pdf'
        assert resp_download.content.startswith(b'%PDF-')
        assert len(resp_download.content) > len(pdf_content)

    def test_sharelink_file_download_view_records_dataroom_visit_downloaded_at(self, public_client, dataroom, user, document):
        """Test that GET download-file records downloaded_at on DataroomVisit when view_session_id is present."""
        from datarooms.models import DataroomDocument
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, allow_download=True)
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        setting, _ = ShareLinkDataroomSetting.objects.get_or_create(share_link=link, dataroom_document=ddoc)
        setting.is_visible = True
        setting.allow_download = True
        setting.save()

        primary_version = document.versions.filter(is_primary=True).first()
        primary_version.original_storage_key = 'org/doc/original.pdf'
        primary_version.save(update_fields=['original_storage_key'])

        view_session = ViewSession.objects.create(share_link=link)

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}&view_session_id={view_session.id}'
        with patch(
            'sharelinks.views.fileserver_client.generate_download_url',
            return_value='https://files.example.com/download/token',
        ):
            response = public_client.get(url)

        assert response.status_code == status.HTTP_302_FOUND
        view_session.refresh_from_db()
        assert view_session.downloaded_at is not None

        visit = DataroomVisit.objects.filter(view_session=view_session, dataroom_document=ddoc).first()
        assert visit is not None
        assert visit.downloaded_at is not None
        assert visit.item_type == 'document'
        assert visit.item_name == document.name
        assert visit.item_path == '/'
        assert visit.document_type == document.type

    def test_download_file_password_protected_fails_without_auth(self, public_client, watermarked_link):
        """Test that downloading from a password-protected link without an authorized session fails."""
        watermarked_link.password = 'password123'
        watermarked_link.save()

        url = f'/api/v1/links/{watermarked_link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data['protectionType'] == 'password'

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_non_watermarked_file_succeeds_with_auth(self, mock_fs_download_url, public_client, document_with_page, user):
        """Test that downloading from a password-protected link succeeds after session authorization."""
        link = ShareLink.objects.create(
            document=document_with_page,
            created_by=user,
            password="password123",
            allow_download=True
        )
        version = document_with_page.versions.get(is_primary=True)
        mock_fs_download_url.return_value = "http://fileserver.test/download/some-token"

        # 1. First, try to download without auth - should fail
        download_url = f'/api/v1/links/{link.slug}/download-file/'
        response_fail = public_client.get(download_url)
        assert response_fail.status_code == status.HTTP_401_UNAUTHORIZED

        # 2. Now, authorize the session
        verify_url = f'/api/v1/links/{link.slug}/verify-password/'
        public_client.post(verify_url, {'password': 'password123'})

        # 3. Try to download again - should succeed
        response_success = public_client.get(download_url)
        assert response_success.status_code == status.HTTP_302_FOUND
        mock_fs_download_url.assert_called_once_with(version.original_storage_key, is_internal=False, filename=document_with_page.name)

    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_non_watermarked_dataroom_file_redirects(self, mock_fs_download_url, public_client, user, dataroom, document_factory):
        """Test that downloading a non-watermarked document within a dataroom redirects to the correct URL."""
        from datarooms.models import DataroomDocument
        doc = document_factory(name="Test Dataroom Doc.pdf")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc)
        link = ShareLink.objects.create(
            dataroom=dataroom,
            created_by=user,
            allow_download=True,
            enable_watermark=False
        )
        version = doc.versions.get(is_primary=True)
        mock_fs_download_url.return_value = "http://fileserver.test/download/some-token"

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_302_FOUND
        assert response.url == "http://fileserver.test/download/some-token"
        mock_fs_download_url.assert_called_once_with(
            version.original_storage_key, is_internal=False, filename=doc.name
        )

    def test_download_file_email_protected_fails_without_auth(self, public_client, document_with_page, user):
        """Test that downloading from an email-protected link without an authorized session fails."""
        link = ShareLink.objects.create(
            document=document_with_page,
            created_by=user,
            requires_email=True,
            allow_download=True
        )

        url = f'/api/v1/links/{link.slug}/download-file/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.data['protectionType'] == 'email'


@pytest.fixture
def dataroom_with_content_and_link(dataroom, user, document_factory, image_document_with_content):
    """
    Sets up a dataroom with a nested structure, documents of various types,
    and a share link.
    """
    # Create folder structure
    root_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Root Folder")
    subfolder = DataroomFolder.objects.create(dataroom=dataroom, name="Subfolder", parent=root_folder)

    # Create documents of different types
    doc_pdf = document_factory(name="Doc A.pdf", type='pdf')
    doc_office = document_factory(name="Doc B.docx", type='document')
    doc_image = image_document_with_content
    invisible_doc = document_factory(name="Invisible.pdf", type='pdf')
    not_downloadable_doc = document_factory(name="Not Downloadable.pdf", type='pdf')

    # Add documents to dataroom
    ddoc_pdf = DataroomDocument.objects.create(dataroom=dataroom, document=doc_pdf, folder=root_folder)
    ddoc_office = DataroomDocument.objects.create(dataroom=dataroom, document=doc_office, folder=subfolder)
    ddoc_image = DataroomDocument.objects.create(dataroom=dataroom, document=doc_image, folder=root_folder)
    ddoc_invisible = DataroomDocument.objects.create(dataroom=dataroom, document=invisible_doc, folder=root_folder)
    ddoc_not_downloadable = DataroomDocument.objects.create(dataroom=dataroom, document=not_downloadable_doc, folder=root_folder)

    # Create share link, which will auto-generate settings
    link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

    return {
        'link': link,
        'root_folder': root_folder,
        'subfolder': subfolder,
        'ddoc_pdf': ddoc_pdf,
        'ddoc_office': ddoc_office,
        'ddoc_image': ddoc_image,
        'ddoc_invisible': ddoc_invisible,
        'ddoc_not_downloadable': ddoc_not_downloadable,
    }


@pytest.mark.django_db
class TestDataroomFolderDownloadView:
    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_folder_success(self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'application/zip'
        assert 'attachment; filename="Root_Folder.zip"' in response['Content-Disposition']

        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            names = zf.namelist()
            assert 'Root Folder/' in names
            assert 'Root Folder/Doc A.pdf' in names
            assert 'Root Folder/test_image.gif' in names
            assert 'Root Folder/Subfolder/' in names
            assert 'Root Folder/Subfolder/Doc B.docx' in names

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_folder_edge_case_names_do_not_crash(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        root_folder = DataroomFolder.objects.create(dataroom=link.dataroom, name=".")
        s = link.dataroom_settings.get(dataroom_folder=root_folder)
        s.is_visible = True
        s.allow_download = True
        s.save()

        doc = document_factory(name="test.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=link.dataroom, document=doc, folder=root_folder)
        sd = link.dataroom_settings.get(dataroom_document=ddoc)
        sd.is_visible = True
        sd.allow_download = True
        sd.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        # Must not crash with 500 SuspiciousFileOperation
        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            assert any('test.pdf' in n for n in zf.namelist())

    def test_download_folder_permission_denied(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        # Make the root folder not downloadable
        setting = link.dataroom_settings.get(dataroom_folder=root_folder)
        setting.allow_download = False
        setting.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_folder_succeeds_when_folder_allow_download_is_true_even_if_link_allow_download_is_false(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        # Folder setting allows download, but link disables download
        link.allow_download = False
        link.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_zip_archive_respects_permissions(self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link):
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        ddoc_invisible = dataroom_with_content_and_link['ddoc_invisible']
        ddoc_not_downloadable = dataroom_with_content_and_link['ddoc_not_downloadable']

        # Update settings for specific documents
        setting_invisible = link.dataroom_settings.get(dataroom_document=ddoc_invisible)
        setting_invisible.is_visible = False
        setting_invisible.save()

        setting_not_downloadable = link.dataroom_settings.get(dataroom_document=ddoc_not_downloadable)
        setting_not_downloadable.allow_download = False
        setting_not_downloadable.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK

        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            names = zf.namelist()
            assert 'Root Folder/Doc A.pdf' in names
            assert 'Root Folder/Invisible.pdf' not in names
            assert 'Root Folder/Not Downloadable.pdf' not in names

    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_zip_archive_includes_watermarked_pdf(self, mock_generate_pdf, public_client, dataroom_with_content_and_link):
        """Tests that a watermarked PDF inside a folder download has the correct .pdf extension."""
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        ddoc_pdf = dataroom_with_content_and_link['ddoc_pdf']

        link.enable_watermark = True
        link.watermark_text = "TEST"
        link.save()

        setting_pdf = link.dataroom_settings.get(dataroom_document=ddoc_pdf)
        setting_pdf.enable_watermark = True
        setting_pdf.save()

        mock_generate_pdf.return_value = BytesIO(b"watermarked pdf content")

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        mock_generate_pdf.assert_called_once()

        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            content = zf.read('Root Folder/Doc A.pdf')
            assert content == b"watermarked pdf content"

    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_zip_archive_includes_watermarked_office_file_as_pdf(self, mock_generate_pdf, public_client, dataroom_with_content_and_link):
        """Tests that a watermarked Office doc inside a folder download has the correct .pdf extension."""
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        ddoc_office = dataroom_with_content_and_link['ddoc_office']
        # Office doc needs its converted PDF key set
        version = ddoc_office.document.versions.get(is_primary=True)
        version.storage_key = "path/to/converted_office.pdf"
        version.save()

        link.enable_watermark = True
        link.watermark_text = "TEST"
        link.save()

        setting_office = link.dataroom_settings.get(dataroom_document=ddoc_office)
        setting_office.enable_watermark = True
        setting_office.save()

        mock_generate_pdf.return_value = BytesIO(b"watermarked office content")

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        mock_generate_pdf.assert_called_once()

        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            names = zf.namelist()
            assert 'Root Folder/Subfolder/Doc B.pdf' in names
            assert 'Root Folder/Subfolder/Doc B.docx' not in names
            content = zf.read('Root Folder/Subfolder/Doc B.pdf')
            assert content == b"watermarked office content"

    @patch('sharelinks.views._generate_watermarked_image')
    def test_zip_archive_includes_watermarked_image(self, mock_generate_image, public_client, dataroom_with_content_and_link):
        """Tests that a watermarked image inside a folder download has the correct .jpg extension."""
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        ddoc_image = dataroom_with_content_and_link['ddoc_image']

        link.enable_watermark = True
        link.watermark_text = "TEST"
        link.save()

        setting_image = link.dataroom_settings.get(dataroom_document=ddoc_image)
        setting_image.enable_watermark = True
        setting_image.save()

        mock_generate_image.return_value = (BytesIO(b"watermarked image content"), 'image/jpeg')

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        mock_generate_image.assert_called_once()

        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            names = zf.namelist()
            assert 'Root Folder/test_image.jpg' in names
            assert 'Root Folder/test_image.gif' not in names
            content = zf.read('Root Folder/test_image.jpg')
            assert content == b"watermarked image content"

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_download_folder_applies_watermark_when_link_watermark_text_empty(
        self, mock_generate_pdf, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        """
        Verify that folder ZIP download watermarks documents where enable_watermark=True
        even if link.watermark_text is empty.
        """
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        ddoc_pdf = dataroom_with_content_and_link['ddoc_pdf']

        link.watermark_text = ""
        link.save()

        setting = link.dataroom_settings.get(dataroom_document=ddoc_pdf)
        setting.enable_watermark = True
        setting.save()

        mock_generate_pdf.return_value = BytesIO(b"watermarked pdf content")

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        _ = getattr(response, 'content', None) or b"".join(response.streaming_content)
        mock_generate_pdf.assert_called_once()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    @patch('sharelinks.views.convert_from_path')
    def test_download_folder_watermarked_flattened_respects_page_limit_when_num_pages_missing(
        self, mock_convert, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        """Verify folder ZIP archive download falls back to vector watermarking when num_pages is None and PDF exceeds MAX_PREVIEW_PAGES."""
        with override_settings(FLATTEN_WATERMARKED_DOWNLOADS=True, MAX_PREVIEW_PAGES=2):
            mock_fs_download.return_value = "http://core:8080/files/download/token"
            pdf_writer = PdfWriter()
            for _ in range(3):
                pdf_writer.add_blank_page(width=200, height=200)
            src_buf = BytesIO()
            pdf_writer.write(src_buf)

            mock_response = MagicMock()
            mock_response.raise_for_status.return_value = None
            mock_response.content = src_buf.getvalue()
            mock_requests_get.return_value = mock_response

            link = dataroom_with_content_and_link['link']
            root_folder = dataroom_with_content_and_link['root_folder']
            ddoc_pdf = dataroom_with_content_and_link['ddoc_pdf']
            ddoc_office = dataroom_with_content_and_link['ddoc_office']

            ddoc_pdf.document.num_pages = None
            ddoc_pdf.document.save()
            version = ddoc_pdf.document.versions.get(is_primary=True)
            version.num_pages = None
            version.save()

            # Isolate test to watermarked PDF only
            office_setting = link.dataroom_settings.get(dataroom_document=ddoc_office)
            office_setting.allow_download = False
            office_setting.save()

            link.enable_watermark = True
            link.watermark_text = "TEST"
            link.save()

            setting = link.dataroom_settings.get(dataroom_document=ddoc_pdf)
            setting.enable_watermark = True
            setting.save()

            url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
            response = public_client.get(url)

            assert response.status_code == status.HTTP_200_OK
            content = getattr(response, 'content', None) or b"".join(response.streaming_content)
            mock_convert.assert_not_called()
            with zipfile.ZipFile(BytesIO(content), 'r') as zf:
                pdf_bytes = zf.read('Root Folder/Doc A.pdf')
                assert len(PdfReader(BytesIO(pdf_bytes)).pages) == 3

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_folder_excludes_oversized_watermarked_document(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        link.enable_watermark = True
        link.save()

        root_folder = dataroom_with_content_and_link['root_folder']
        link.dataroom_settings.update(enable_watermark=True, allow_download=True, is_visible=True)

        # Create normal doc (1MB)
        normal_doc = document_factory(name="FolderNormal.pdf", type='pdf')
        normal_v = normal_doc.versions.get(is_primary=True)
        normal_v.file_size = 1 * 1024 * 1024
        normal_v.save()
        normal_doc.file_size = 1 * 1024 * 1024
        normal_doc.save()
        DataroomDocument.objects.create(dataroom=link.dataroom, document=normal_doc, folder=root_folder)

        # Create oversized doc (500MB)
        huge_doc = document_factory(name="FolderHuge.pdf", type='pdf')
        huge_v = huge_doc.versions.get(is_primary=True)
        huge_v.file_size = 500 * 1024 * 1024
        huge_v.save()
        huge_doc.file_size = 500 * 1024 * 1024
        huge_doc.save()
        DataroomDocument.objects.create(dataroom=link.dataroom, document=huge_doc, folder=root_folder)

        # Refresh link settings for newly created docs
        for ddoc in DataroomDocument.objects.filter(dataroom=link.dataroom):
            s, _ = ShareLinkDataroomSetting.objects.get_or_create(share_link=link, dataroom_document=ddoc)
            s.is_visible = True
            s.allow_download = True
            s.enable_watermark = True
            s.save()

        with patch('sharelinks.views._generate_watermarked_pdf') as mock_gen_pdf:
            mock_gen_pdf.return_value = BytesIO(b"watermarked pdf stream")
            url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
            response = public_client.get(url)

            assert response.status_code == status.HTTP_200_OK
            content = getattr(response, 'content', None) or b"".join(response.streaming_content)
            with zipfile.ZipFile(BytesIO(content), 'r') as zf:
                names = zf.namelist()
                assert any('FolderNormal.pdf' in n for n in names)
                assert not any('FolderHuge.pdf' in n for n in names)

    def test_download_folder_password_protected_fails(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        link.password = "password123"
        link.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_download_folder_denied_when_folder_not_visible(self, public_client, dataroom_with_content_and_link):
        """
        Verify that folder download is denied when the target folder setting has is_visible=False.
        """
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        setting = link.dataroom_settings.get(dataroom_folder=root_folder)
        setting.is_visible = False
        setting.allow_download = True
        setting.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_download_folder_denied_when_ancestor_folder_not_visible(self, public_client, dataroom_with_content_and_link):
        """
        Verify that folder download is denied when an ancestor folder in the path has is_visible=False.
        """
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        subfolder = dataroom_with_content_and_link['subfolder']

        # Root folder is hidden, but subfolder is marked visible and downloadable
        root_setting = link.dataroom_settings.get(dataroom_folder=root_folder)
        root_setting.is_visible = False
        root_setting.save()

        sub_setting = link.dataroom_settings.get(dataroom_folder=subfolder)
        sub_setting.is_visible = True
        sub_setting.allow_download = True
        sub_setting.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{subfolder.id}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch('sharelinks.views._dispatch_automation_event')
    def test_download_folder_no_downloadable_items_does_not_record_visit_or_dispatch_automation(
        self, mock_dispatch, public_client, dataroom_with_content_and_link
    ):
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        # Set all document settings to allow_download = False
        link.dataroom_settings.filter(dataroom_document__isnull=False).update(allow_download=False)

        session = ViewSession.objects.create(share_link=link, viewer_email='viewer@example.com')

        url = f'/api/v1/links/{link.slug}/download-folder/{root_folder.id}/?view_session_id={session.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "No downloadable files available in this folder" in response.data['message']

        session.refresh_from_db()
        assert session.downloaded_at is None
        assert not DataroomVisit.objects.filter(view_session=session).exists()
        mock_dispatch.assert_not_called()

    def test_view_data_document_in_hidden_folder_denied(self, public_client, dataroom_with_content_and_link):
        """
        Verify that fetching document view data is denied when its parent folder is not visible.
        """
        link = dataroom_with_content_and_link['link']
        subfolder = dataroom_with_content_and_link['subfolder']
        ddoc_office = dataroom_with_content_and_link['ddoc_office']

        sub_setting = link.dataroom_settings.get(dataroom_folder=subfolder)
        sub_setting.is_visible = False
        sub_setting.save()

        doc_setting = link.dataroom_settings.get(dataroom_document=ddoc_office)
        doc_setting.is_visible = True
        doc_setting.save()

        url = f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc_office.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_page_view_document_in_hidden_folder_denied(self, public_client, dataroom_with_content_and_link):
        """
        Verify that page view rendering is denied when the document resides in a hidden folder.
        """
        link = dataroom_with_content_and_link['link']
        subfolder = dataroom_with_content_and_link['subfolder']
        ddoc_office = dataroom_with_content_and_link['ddoc_office']

        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {'password_verified': True, 'email_verified': True}
        }
        session.save()

        sub_setting = link.dataroom_settings.get(dataroom_folder=subfolder)
        sub_setting.is_visible = False
        sub_setting.save()

        doc_setting = link.dataroom_settings.get(dataroom_document=ddoc_office)
        doc_setting.is_visible = True
        doc_setting.save()

        url = f'/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc_office.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_file_download_document_in_hidden_folder_denied(self, public_client, dataroom_with_content_and_link):
        """
        Verify that direct file download is denied when the document resides in a hidden folder.
        """
        link = dataroom_with_content_and_link['link']
        subfolder = dataroom_with_content_and_link['subfolder']
        ddoc_office = dataroom_with_content_and_link['ddoc_office']

        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {'password_verified': True, 'email_verified': True}
        }
        session.save()

        sub_setting = link.dataroom_settings.get(dataroom_folder=subfolder)
        sub_setting.is_visible = False
        sub_setting.save()

        doc_setting = link.dataroom_settings.get(dataroom_document=ddoc_office)
        doc_setting.is_visible = True
        doc_setting.allow_download = True
        doc_setting.save()

        url = f'/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc_office.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_is_dataroom_folder_path_visible_only_queries_ancestor_path(self, dataroom_with_content_and_link):
        """
        Verify that _is_dataroom_folder_path_visible only queries visibility settings
        for the folder and its ancestors, avoiding full-table scans of all dataroom folders.
        """
        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']
        subfolder = dataroom_with_content_and_link['subfolder']

        link.dataroom_settings.filter(dataroom_folder__in=[root_folder, subfolder]).update(is_visible=True)

        table_name = ShareLinkDataroomSetting._meta.db_table

        with CaptureQueriesContext(connection) as ctx:
            is_visible = _is_dataroom_folder_path_visible(link, subfolder)

        assert is_visible is True
        queries = [q['sql'] for q in ctx.captured_queries]
        # Must query dataroom_settings filtering by ancestor IDs
        settings_queries = [q for q in queries if table_name in q.lower()]
        assert len(settings_queries) == 1
        assert 'dataroom_folder_id' in settings_queries[0]
        folder_table = DataroomFolder._meta.db_table
        # Must NOT load all folders in the dataroom via DataroomFolder.objects.filter(dataroom=...)
        assert not any(f'FROM "{folder_table}" WHERE' in q for q in queries)

    def test_view_data_single_document_does_not_scan_all_folders(self, public_client, dataroom_with_content_and_link):
        """
        Verify that fetching single document view-data builds breadcrumbs using
        the prefetched folder hierarchy without scanning all dataroom folders.
        """
        link = dataroom_with_content_and_link['link']
        ddoc_office = dataroom_with_content_and_link['ddoc_office']

        with CaptureQueriesContext(connection) as ctx:
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?dataroom_document_id={ddoc_office.id}')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert len(data['dataroom_context']['breadcrumbs']) > 0
        queries = [q['sql'] for q in ctx.captured_queries]
        folder_table = DataroomFolder._meta.db_table
        # Must NOT perform full-table scan of dataroom_folders
        assert not any(f'FROM "{folder_table}" WHERE' in q for q in queries)

    def test_view_data_catalog_root_does_not_scan_all_folders(self, public_client, dataroom_with_content_and_link):
        """
        Verify that browsing the dataroom root catalog does not load all folders
        or all folder visibility settings.
        """
        link = dataroom_with_content_and_link['link']

        with CaptureQueriesContext(connection) as ctx:
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['current_parent_id'] is None
        assert data['breadcrumbs'] == []
        queries = [q['sql'] for q in ctx.captured_queries]
        folder_table = DataroomFolder._meta.db_table
        direct_folder_queries = [q for q in queries if f'FROM "{folder_table}" WHERE' in q]
        assert len(direct_folder_queries) == 1
        assert 'parent_id" IS NULL' in direct_folder_queries[0]
        # Must NOT load all folder visibility settings without scoping to folder IDs
        assert not any('WHERE "sharelinks_sharelinkdataroomsetting"."dataroom_folder_id" IS NOT NULL' in q for q in queries)

    def test_view_data_catalog_subfolder_only_queries_ancestor_path(self, public_client, dataroom_with_content_and_link):
        """
        Verify that browsing a subfolder only queries the target folder and its ancestor visibility.
        """
        link = dataroom_with_content_and_link['link']
        subfolder = dataroom_with_content_and_link['subfolder']

        with CaptureQueriesContext(connection) as ctx:
            response = public_client.get(f'/api/v1/links/{link.slug}/view-data/?parent_id={subfolder.id}')

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['current_parent_id'] == str(subfolder.id)
        assert len(data['breadcrumbs']) == 2
        queries = [q['sql'] for q in ctx.captured_queries]
        folder_table = DataroomFolder._meta.db_table
        folder_queries = [q for q in queries if f'FROM "{folder_table}"' in q]
        assert len(folder_queries) == 2
        for q in folder_queries:
            where_part = q.split('WHERE', 1)[1] if 'WHERE' in q else ''
            assert 'parent_id" =' in where_part or f'"{folder_table}"."id" =' in where_part
        assert not any(f'FROM "{folder_table}" WHERE "{folder_table}"."dataroom_id" =' in q and 'AND' not in q for q in queries)

    def test_build_dataroom_breadcrumbs_deep_hierarchy(self, dataroom, user):
        """
        Verify that building breadcrumbs for a hierarchy deeper than 4 levels
        still produces correct top-down breadcrumbs.
        """
        folders = []
        parent = None
        for i in range(1, 7):
            folder = DataroomFolder.objects.create(
                dataroom=dataroom,
                name=f"Level {i}",
                parent=parent,
                created_by=user,
            )
            folders.append(folder)
            parent = folder

        deepest_folder = folders[-1]
        breadcrumbs = _build_dataroom_breadcrumbs(deepest_folder, dataroom=dataroom)

        assert len(breadcrumbs) == 6
        assert [b['name'] for b in breadcrumbs] == [f"Level {i}" for i in range(1, 7)]
        assert [b['id'] for b in breadcrumbs] == [str(f.id) for f in folders]

        # Also verify resolution when passing folder ID string
        breadcrumbs_by_id = _build_dataroom_breadcrumbs(str(deepest_folder.id), dataroom=dataroom)
        assert len(breadcrumbs_by_id) == 6
        assert [b['name'] for b in breadcrumbs_by_id] == [f"Level {i}" for i in range(1, 7)]

    def test_non_admin_cannot_create_share_link_for_creatorless_document(self, api_client, user, organization):
        """
        Test that a non-admin user cannot create a share link for a document where created_by is None.
        """
        user.role = 'member'
        user.save(update_fields=['role'])

        doc = Document.objects.create(organization=organization, created_by=None, name="Orphan Doc.pdf")
        url = '/api/v1/share-links/'
        data = {
            'document': str(doc.id),
            'name': 'Hacker Link'
        }
        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'document' in response.data

    def test_admin_can_create_share_link_for_creatorless_document(self, api_client, user, organization):
        """
        Test that an organization administrator can create a share link for a document where created_by is None.
        """
        user.role = 'admin'
        user.save(update_fields=['role'])

        doc = Document.objects.create(organization=organization, created_by=None, name="System Doc.pdf")
        url = '/api/v1/share-links/'
        data = {
            'document': str(doc.id),
            'name': 'Admin System Link'
        }
        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data['name'] == 'Admin System Link'

    def test_removed_dataroom_collaborator_cannot_view_update_or_delete_dataroom_share_link(
        self, api_client, user, user2, dataroom
    ):
        """
        Test that when a collaborator who created a dataroom share link is removed from that dataroom,
        they immediately lose all read/update/delete/settings access to that share link,
        while the dataroom owner retains full control.
        """
        from datarooms.models import DataroomCollaborator
        # Add user2 as collaborator
        collab = DataroomCollaborator.objects.create(dataroom=dataroom, user=user2, invited_by=user)

        # Collaborator creates a share link for this dataroom
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user2, name="Collab Dataroom Link")

        # Now remove collaborator from dataroom
        collab.delete()

        # 1. Removed collaborator's list query should NOT contain this dataroom link
        api_client.force_authenticate(user=user2)
        resp_list = api_client.get('/api/v1/share-links/')
        assert resp_list.status_code == status.HTTP_200_OK
        results = resp_list.data.get('results', resp_list.data) if isinstance(resp_list.data, dict) else resp_list.data
        returned_ids = [item['id'] for item in results]
        assert str(link.id) not in returned_ids

        # 2. Removed collaborator cannot GET details (404)
        resp_get = api_client.get(f'/api/v1/share-links/{link.id}/')
        assert resp_get.status_code == status.HTTP_404_NOT_FOUND

        # 3. Removed collaborator cannot PATCH (404)
        resp_patch = api_client.patch(f'/api/v1/share-links/{link.id}/', {'name': 'Hacked Name'})
        assert resp_patch.status_code == status.HTTP_404_NOT_FOUND

        # 4. Removed collaborator cannot DELETE (404)
        resp_delete = api_client.delete(f'/api/v1/share-links/{link.id}/')
        assert resp_delete.status_code == status.HTTP_404_NOT_FOUND

        # 5. Dataroom owner retains full management control
        api_client.force_authenticate(user=user)
        owner_resp_get = api_client.get(f'/api/v1/share-links/{link.id}/')
        assert owner_resp_get.status_code == status.HTTP_200_OK
        assert owner_resp_get.data['name'] == "Collab Dataroom Link"


@pytest.mark.django_db
class TestViewSessionAndViewerAccessControl:
    """Behavioral tests for view session and viewer access boundaries and field constraints."""

    def test_view_session_list_and_detail_scoped_to_accessible_share_links(self, api_client, user, user2, document_factory):
        doc1 = document_factory(created_by=user, name="Doc1.pdf")
        link1 = ShareLink.objects.create(document=doc1, created_by=user, name="User1 Link")
        session1 = ViewSession.objects.create(share_link=link1)

        doc2 = document_factory(created_by=user2, name="Doc2.pdf")
        link2 = ShareLink.objects.create(document=doc2, created_by=user2, name="User2 Link")
        session2 = ViewSession.objects.create(share_link=link2)

        api_client.force_authenticate(user=user2)
        resp = api_client.get('/api/v1/view-sessions/')
        assert resp.status_code == status.HTTP_200_OK
        results = resp.data.get('results', resp.data) if isinstance(resp.data, dict) else resp.data
        session_ids = [str(item['id']) for item in results]
        assert str(session2.id) in session_ids
        assert str(session1.id) not in session_ids

        detail_resp = api_client.get(f'/api/v1/view-sessions/{session1.id}/')
        assert detail_resp.status_code == status.HTTP_404_NOT_FOUND

    def test_view_session_mutation_actions_disallowed(self, api_client, user, share_link):
        session = ViewSession.objects.create(share_link=share_link)
        api_client.force_authenticate(user=user)

        patch_resp = api_client.patch(f'/api/v1/view-sessions/{session.id}/', {'duration_seconds': 500}, format='json')
        assert patch_resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        put_resp = api_client.put(f'/api/v1/view-sessions/{session.id}/', {'duration_seconds': 500}, format='json')
        assert put_resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        delete_resp = api_client.delete(f'/api/v1/view-sessions/{session.id}/')
        assert delete_resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_view_session_creation_rejects_client_supplied_metrics(self, public_client, share_link):
        payload = {
            'share_link': str(share_link.id),
            'duration_seconds': 9999,
            'completion_rate': 88.5,
        }
        resp = public_client.post('/api/v1/view-sessions/', payload, format='json')
        assert resp.status_code == status.HTTP_201_CREATED

        session = ViewSession.objects.get(id=resp.data['id'])
        assert session.duration_seconds is None or session.duration_seconds == 0
        assert session.completion_rate is None or session.completion_rate == 0.0

    def test_view_session_creation_requires_active_unexpired_link_and_gate_verification(self, public_client, user, document):
        # 1. Expired link should be rejected
        expired_link = ShareLink.objects.create(
            document=document,
            created_by=user,
            expires_at=timezone.now() - timedelta(days=1),
        )
        resp_expired = public_client.post('/api/v1/view-sessions/', {'share_link': str(expired_link.id)}, format='json')
        assert resp_expired.status_code in [status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND, status.HTTP_410_GONE]

        # 2. Inactive link should be rejected
        inactive_link = ShareLink.objects.create(
            document=document,
            created_by=user,
            is_active=False,
        )
        resp_inactive = public_client.post('/api/v1/view-sessions/', {'share_link': str(inactive_link.id)}, format='json')
        assert resp_inactive.status_code in [status.HTTP_400_BAD_REQUEST, status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND]

        # 3. Password-protected link without session gate verification should be rejected
        protected_link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password='Password123!',
        )
        resp_protected = public_client.post('/api/v1/view-sessions/', {'share_link': str(protected_link.id)}, format='json')
        assert resp_protected.status_code in [status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN]

    def test_viewer_viewset_is_read_only_and_org_scoped(self, api_client, user, organization):
        from sharelinks.models import Viewer
        viewer1 = Viewer.objects.create(organization=organization, email='viewer1@example.com')

        api_client.force_authenticate(user=user)
        post_resp = api_client.post('/api/v1/viewers/', {'email': 'newviewer@example.com'}, format='json')
        assert post_resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        del_resp = api_client.delete(f'/api/v1/viewers/{viewer1.id}/')
        assert del_resp.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

        list_resp = api_client.get('/api/v1/viewers/')
        assert list_resp.status_code == status.HTTP_200_OK

    def test_preview_session_bypass_is_bound_to_link_id(self, public_client, user, document):
        link_a = ShareLink.objects.create(document=document, created_by=user, name="Link A")
        link_b = ShareLink.objects.create(document=document, created_by=user, name="Link B", password="Password123!")

        preview = PreviewSession.objects.create(
            share_link=link_a,
            user=user,
            token="valid-preview-token-link-a",
            expires_at=timezone.now() + timedelta(minutes=5)
        )

        # Consume preview for Link A
        resp_preview = public_client.get(f'/api/v1/links/{link_a.slug}/view-data/?previewToken={preview.token}')
        assert resp_preview.status_code == status.HTTP_200_OK

        # Session should work for Link A view session
        resp_a = public_client.post('/api/v1/view-sessions/', {'share_link': str(link_a.id)}, format='json')
        assert resp_a.status_code == status.HTTP_201_CREATED

        # Session must NOT bypass password protection for Link B
        resp_b = public_client.post('/api/v1/view-sessions/', {'share_link': str(link_b.id)}, format='json')
        assert resp_b.status_code == status.HTTP_401_UNAUTHORIZED

    def test_viewer_serializer_rejects_missing_organization(self):
        from rest_framework import serializers as drf_serializers
        from sharelinks.serializers import ViewerSerializer
        serializer = ViewerSerializer(data={'email': 'unscoped@example.com'})
        assert serializer.is_valid()
        with pytest.raises(drf_serializers.ValidationError):
            serializer.save()

    def test_viewer_list_scoped_to_accessible_links_for_non_admin(self, api_client, user, user2, admin_user, document_factory, organization):
        from sharelinks.models import Viewer
        doc1 = document_factory(created_by=user, name="Doc1.pdf")
        link1 = ShareLink.objects.create(document=doc1, created_by=user, name="Link1")
        viewer1 = Viewer.objects.create(organization=organization, email="viewer1@example.com")
        ViewSession.objects.create(share_link=link1, viewer=viewer1)

        doc2 = document_factory(created_by=user2, name="Doc2.pdf")
        link2 = ShareLink.objects.create(document=doc2, created_by=user2, name="Link2")
        viewer2 = Viewer.objects.create(organization=organization, email="viewer2@example.com")
        ViewSession.objects.create(share_link=link2, viewer=viewer2)

        # User2 (regular member) can only see viewer2
        api_client.force_authenticate(user=user2)
        resp2 = api_client.get('/api/v1/viewers/')
        assert resp2.status_code == status.HTTP_200_OK
        results2 = resp2.data.get('results', resp2.data) if isinstance(resp2.data, dict) else resp2.data
        emails2 = [v['email'] for v in results2]
        assert "viewer2@example.com" in emails2
        assert "viewer1@example.com" not in emails2

        # Admin user can see both viewers
        api_client.force_authenticate(user=admin_user)
        resp_admin = api_client.get('/api/v1/viewers/')
        assert resp_admin.status_code == status.HTTP_200_OK
        results_admin = resp_admin.data.get('results', resp_admin.data) if isinstance(resp_admin.data, dict) else resp_admin.data
        emails_admin = [v['email'] for v in results_admin]
        assert "viewer1@example.com" in emails_admin
        assert "viewer2@example.com" in emails_admin


@pytest.mark.django_db
class TestDataroomDownloadAllView:
    """
    Tests for GET /api/v1/links/<slug>/download-dataroom/ whole-dataroom streaming downloads.
    """

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_success(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        dataroom.name = "Test Dataroom"
        dataroom.save()

        # Add a root-level document (folder=None)
        root_doc = document_factory(name="Root Doc.txt", type='text')
        ddoc_root = DataroomDocument.objects.create(dataroom=dataroom, document=root_doc, folder=None)
        setting_root = link.dataroom_settings.get(dataroom_document=ddoc_root)
        setting_root.is_visible = True
        setting_root.allow_download = True
        setting_root.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response['Content-Type'] == 'application/zip'
        assert 'attachment; filename="Test_Dataroom.zip"' in response['Content-Disposition']

        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        zip_buffer = BytesIO(content)
        with zipfile.ZipFile(zip_buffer, 'r') as zf:
            names = zf.namelist()
            assert 'Test Dataroom/' in names
            assert 'Test Dataroom/Root Folder/' in names
            assert 'Test Dataroom/Root Folder/Doc A.pdf' in names
            assert 'Test Dataroom/Root Folder/test_image.gif' in names
            assert 'Test Dataroom/Root Folder/Subfolder/' in names
            assert 'Test Dataroom/Root Folder/Subfolder/Doc B.docx' in names
            assert 'Test Dataroom/Root Doc.txt' in names

    def test_download_dataroom_permission_denied_when_link_download_disabled(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        link.allow_download = False
        link.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "You are not allowed to download files" in response.data['message']

    def test_download_dataroom_expired_fails(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        link.expires_at = timezone.now() - timedelta(days=1)
        link.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_410_GONE

    def test_download_dataroom_password_protected_fails(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        link.password = "secret123"
        link.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_respects_document_visibility_and_download_flags(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"file content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        ddoc_invisible = dataroom_with_content_and_link['ddoc_invisible']
        ddoc_not_downloadable = dataroom_with_content_and_link['ddoc_not_downloadable']

        setting_invisible = link.dataroom_settings.get(dataroom_document=ddoc_invisible)
        setting_invisible.is_visible = False
        setting_invisible.save()

        setting_not_downloadable = link.dataroom_settings.get(dataroom_document=ddoc_not_downloadable)
        setting_not_downloadable.allow_download = False
        setting_not_downloadable.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            assert any('Doc A.pdf' in n for n in names)
            assert not any('Invisible.pdf' in n for n in names)
            assert not any('Not Downloadable.pdf' in n for n in names)

    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_download_dataroom_watermarks_pdf(self, mock_generate_pdf, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        ddoc_pdf = dataroom_with_content_and_link['ddoc_pdf']

        link.enable_watermark = True
        link.watermark_text = "CONFIDENTIAL"
        link.save()

        setting_pdf = link.dataroom_settings.get(dataroom_document=ddoc_pdf)
        setting_pdf.enable_watermark = True
        setting_pdf.save()

        mock_generate_pdf.return_value = BytesIO(b"watermarked pdf stream")

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        mock_generate_pdf.assert_called_once()

        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            target_name = [n for n in zf.namelist() if 'Doc A.pdf' in n][0]
            assert zf.read(target_name) == b"watermarked pdf stream"

    @patch('sharelinks.views._dispatch_automation_event')
    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_records_visit_and_dispatches_automation(
        self, mock_fs_download, mock_requests_get, mock_dispatch, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        session = ViewSession.objects.create(share_link=link, viewer_email='viewer@example.com')

        url = f'/api/v1/links/{link.slug}/download-dataroom/?view_session_id={session.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        _ = getattr(response, 'content', None) or b"".join(response.streaming_content)

        session.refresh_from_db()
        assert session.downloaded_at is not None

        visit = DataroomVisit.objects.filter(view_session=session, item_type='folder', item_path='/').first()
        assert visit is not None
        assert visit.item_name == link.dataroom.name
        assert visit.downloaded_at is not None

        mock_dispatch.assert_called_once_with(
            link,
            'document_downloaded',
            {
                'view_session_id': str(session.id),
                'viewer_email': 'viewer@example.com',
                'dataroom_id': str(link.dataroom.id),
                'dataroom_name': link.dataroom.name,
                'status': 'download_started',
            },
            view_session=session,
        )

    def test_download_dataroom_no_downloadable_items_returns_400(self, public_client, dataroom_with_content_and_link):
        link = dataroom_with_content_and_link['link']
        # Set all settings to allow_download = False
        link.dataroom_settings.update(allow_download=False)

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "No downloadable files available" in response.data['message']

    @patch('sharelinks.views._dispatch_automation_event')
    def test_download_dataroom_no_downloadable_items_does_not_record_visit_or_dispatch_automation(
        self, mock_dispatch, public_client, dataroom_with_content_and_link
    ):
        link = dataroom_with_content_and_link['link']
        link.dataroom_settings.update(allow_download=False)

        session = ViewSession.objects.create(share_link=link, viewer_email='viewer@example.com')

        url = f'/api/v1/links/{link.slug}/download-dataroom/?view_session_id={session.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "No downloadable files available" in response.data['message']

        session.refresh_from_db()
        assert session.downloaded_at is None
        assert not DataroomVisit.objects.filter(view_session=session).exists()
        mock_dispatch.assert_not_called()

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_renamed_does_not_create_duplicate_root_visit(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "http://core:8080/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        dataroom.name = "Initial Room Name"
        dataroom.save()

        session = ViewSession.objects.create(share_link=link, viewer_email='viewer@example.com')
        initial_visit = DataroomVisit.objects.create(
            view_session=session,
            item_type='folder',
            item_name="Initial Room Name",
            item_path='/',
            visited_at=timezone.now() - timedelta(minutes=5),
        )

        # Room is renamed before download
        dataroom.name = "Renamed Room Name"
        dataroom.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/?view_session_id={session.id}'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        _ = getattr(response, 'content', None) or b"".join(response.streaming_content)

        # Must not create a duplicate root visit
        root_visits = DataroomVisit.objects.filter(view_session=session, item_type='folder', item_path='/')
        assert root_visits.count() == 1

        initial_visit.refresh_from_db()
        assert initial_visit.downloaded_at is not None

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_filename_collisions(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        root_folder = dataroom_with_content_and_link['root_folder']

        # Add a second document with distinct physical Document name, but same DataroomDocument display name
        doc_dup = document_factory(name="Other Doc.pdf", type='pdf')
        ddoc_dup = DataroomDocument.objects.create(dataroom=link.dataroom, document=doc_dup, folder=root_folder, name="Doc A.pdf")
        setting_dup = link.dataroom_settings.get(dataroom_document=ddoc_dup)
        setting_dup.is_visible = True
        setting_dup.allow_download = True
        setting_dup.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            assert any('Doc A.pdf' in n for n in names)
            assert any('Doc A (1).pdf' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_excludes_non_downloadable_subfolder(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        subfolder = dataroom_with_content_and_link['subfolder']

        # Set allow_download = False on the subfolder
        subfolder_setting = link.dataroom_settings.get(dataroom_folder=subfolder)
        subfolder_setting.allow_download = False
        subfolder_setting.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Root items and root folder items should exist
            assert any('Doc A.pdf' in n for n in names)
            # The non-downloadable subfolder and its contents must be excluded
            assert not any('Subfolder' in n for n in names)
            assert not any('Doc_B.docx' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_non_ascii_name_header_encoding(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        link.dataroom.name = "财务数据室"
        link.dataroom.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        cd_header = response['Content-Disposition']
        # Must be Latin-1 encodable to prevent Gunicorn WSGI 500 crash
        cd_header.encode('latin-1')
        assert f'filename="dataroom_{link.slug}.zip"' in cd_header
        assert "filename*=UTF-8''%E8%B4%A2%E5%8A%A1%E6%95%B0%E6%8D%AE%E5%AE%A4.zip" in cd_header

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_preserves_spaces_and_punctuation(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        dataroom.name = "Due Diligence (Project Apollo)"
        dataroom.save()

        # Create folder with spaces, parentheses and brackets
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Q1 Reports (2024)")
        setting_folder = link.dataroom_settings.get(dataroom_folder=folder)
        setting_folder.is_visible = True
        setting_folder.allow_download = True
        setting_folder.save()

        # Create document with spaces and punctuation
        doc = document_factory(name="Financial Summary [Final] - Draft.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=folder)
        setting_doc = link.dataroom_settings.get(dataroom_document=ddoc)
        setting_doc.is_visible = True
        setting_doc.allow_download = True
        setting_doc.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            assert 'Due Diligence (Project Apollo)/' in names
            assert 'Due Diligence (Project Apollo)/Q1 Reports (2024)/' in names
            assert 'Due Diligence (Project Apollo)/Q1 Reports (2024)/Financial Summary [Final] - Draft.pdf' in names

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_sibling_folder_collisions(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        dataroom.name = "Collision Dataroom"
        dataroom.save()

        # Two sibling folders with spaces vs underscores: "Q1 Reports" and "Q1_Reports"
        f1 = DataroomFolder.objects.create(dataroom=dataroom, name="Q1 Reports")
        s1 = link.dataroom_settings.get(dataroom_folder=f1)
        s1.is_visible = True
        s1.allow_download = True
        s1.save()

        f2 = DataroomFolder.objects.create(dataroom=dataroom, name="Q1_Reports")
        s2 = link.dataroom_settings.get(dataroom_folder=f2)
        s2.is_visible = True
        s2.allow_download = True
        s2.save()

        # A third folder with identical name "Q1 Reports"
        f3 = DataroomFolder.objects.create(dataroom=dataroom, name="Q1 Reports")
        s3 = link.dataroom_settings.get(dataroom_folder=f3)
        s3.is_visible = True
        s3.allow_download = True
        s3.save()

        doc1 = document_factory(name="doc1.pdf", type='pdf')
        dd1 = DataroomDocument.objects.create(dataroom=dataroom, document=doc1, folder=f1)
        s_d1 = link.dataroom_settings.get(dataroom_document=dd1)
        s_d1.is_visible = True
        s_d1.allow_download = True
        s_d1.save()

        doc2 = document_factory(name="doc2.pdf", type='pdf')
        dd2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, folder=f2)
        s_d2 = link.dataroom_settings.get(dataroom_document=dd2)
        s_d2.is_visible = True
        s_d2.allow_download = True
        s_d2.save()

        doc3 = document_factory(name="doc3.pdf", type='pdf')
        dd3 = DataroomDocument.objects.create(dataroom=dataroom, document=doc3, folder=f3)
        s_d3 = link.dataroom_settings.get(dataroom_document=dd3)
        s_d3.is_visible = True
        s_d3.allow_download = True
        s_d3.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Folders must NOT be merged together
            assert 'Collision Dataroom/Q1 Reports/' in names
            assert 'Collision Dataroom/Q1_Reports/' in names
            assert 'Collision Dataroom/Q1 Reports (1)/' in names

            assert 'Collision Dataroom/Q1 Reports/doc1.pdf' in names
            assert 'Collision Dataroom/Q1_Reports/doc2.pdf' in names
            assert 'Collision Dataroom/Q1 Reports (1)/doc3.pdf' in names

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_edge_case_names_do_not_crash(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        dataroom.name = "???"
        dataroom.save()

        # Folder named "."
        dot_folder = DataroomFolder.objects.create(dataroom=dataroom, name=".")
        setting_folder = link.dataroom_settings.get(dataroom_folder=dot_folder)
        setting_folder.is_visible = True
        setting_folder.allow_download = True
        setting_folder.save()

        # Document named with special chars and path separators
        slash_doc = document_factory(name="path/to/my:report?.pdf", type='pdf')
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=slash_doc, folder=dot_folder)
        setting_doc = link.dataroom_settings.get(dataroom_document=ddoc)
        setting_doc.is_visible = True
        setting_doc.allow_download = True
        setting_doc.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Path separators and invalid chars are sanitized, no traversal or SuspiciousFileOperation
            assert not any('/to/' in n for n in names)
            assert not any('..' in n for n in names)
            assert any('path-to-my-report-.pdf' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_excludes_oversized_watermarked_document(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        link.enable_watermark = True
        link.save()

        root_folder = dataroom_with_content_and_link['root_folder']
        link.dataroom_settings.update(enable_watermark=True, allow_download=True, is_visible=True)

        # Create normal doc (1MB)
        normal_doc = document_factory(name="Normal.pdf", type='pdf')
        normal_v = normal_doc.versions.get(is_primary=True)
        normal_v.file_size = 1 * 1024 * 1024
        normal_v.save()
        normal_doc.file_size = 1 * 1024 * 1024
        normal_doc.save()
        DataroomDocument.objects.create(dataroom=link.dataroom, document=normal_doc, folder=root_folder)

        # Create oversized doc (500MB)
        huge_doc = document_factory(name="Huge_Oversized.pdf", type='pdf')
        huge_v = huge_doc.versions.get(is_primary=True)
        huge_v.file_size = 500 * 1024 * 1024
        huge_v.save()
        huge_doc.file_size = 500 * 1024 * 1024
        huge_doc.save()
        DataroomDocument.objects.create(dataroom=link.dataroom, document=huge_doc, folder=root_folder)

        # Refresh link settings for newly created docs
        for ddoc in DataroomDocument.objects.filter(dataroom=link.dataroom):
            s, _ = ShareLinkDataroomSetting.objects.get_or_create(share_link=link, dataroom_document=ddoc)
            s.is_visible = True
            s.allow_download = True
            s.enable_watermark = True
            s.save()

        with patch('sharelinks.views._generate_watermarked_pdf') as mock_gen_pdf:
            mock_gen_pdf.return_value = BytesIO(b"watermarked pdf stream")
            url = f'/api/v1/links/{link.slug}/download-dataroom/'
            response = public_client.get(url)

            assert response.status_code == status.HTTP_200_OK
            content = getattr(response, 'content', None) or b"".join(response.streaming_content)
            with zipfile.ZipFile(BytesIO(content), 'r') as zf:
                names = zf.namelist()
                # Normal document must be included
                assert any('Normal.pdf' in n for n in names)
                # Oversized document must be excluded from watermarked archive to prevent worker OOM
                assert not any('Huge_Oversized.pdf' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_raw_stream_failure_writes_error_file_and_masks_token(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        secret_token = "secret-token-hmac-signed-xyz123"
        download_url = f"http://core:8080/files/download/{secret_token}"
        mock_fs_download.return_value = download_url

        # Simulate requests.get failure raising HTTPError containing the full URL and secret token
        mock_response = MagicMock()
        http_error = requests.exceptions.HTTPError(
            f"404 Client Error: Not Found for url: {download_url}",
            response=mock_response
        )
        mock_requests_get.side_effect = http_error

        link = dataroom_with_content_and_link['link']
        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)

        # Token must NOT leak into archive content under any circumstance (PR #438 Comment #6)
        assert secret_token.encode('utf-8') not in content
        assert b"http://core:8080" not in content

        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Separate _error.txt entry must exist in the archive (PR #438 Comment #5)
            error_entry = next((n for n in names if n.endswith('Doc A_error.txt')), None)
            assert error_entry is not None, f"Expected Doc A_error.txt in {names}"

            error_text = zf.read(error_entry).decode('utf-8')
            assert "[Coneshare Archive Note]" in error_text
            assert "Reason: HTTPError" in error_text

            # The original target file must NOT contain plaintext archive note
            pdf_entry = next((n for n in names if n.endswith('Doc A.pdf')), None)
            assert pdf_entry is not None
            pdf_bytes = zf.read(pdf_entry)
            assert b"[Coneshare Archive Note]" not in pdf_bytes

    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_download_dataroom_watermark_failure_writes_error_file(
        self, mock_generate_pdf, public_client, dataroom_with_content_and_link
    ):
        link = dataroom_with_content_and_link['link']
        ddoc_pdf = dataroom_with_content_and_link['ddoc_pdf']

        link.enable_watermark = True
        link.watermark_text = "CONFIDENTIAL"
        link.save()

        setting_pdf = link.dataroom_settings.get(dataroom_document=ddoc_pdf)
        setting_pdf.enable_watermark = True
        setting_pdf.save()

        # Watermark rendering fails with RuntimeError
        mock_generate_pdf.side_effect = RuntimeError("Watermark rendering engine internal failure")

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)

        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Separate _error.txt entry must exist in the archive (PR #438 Comment #5)
            error_entry = next((n for n in names if n.endswith('Doc A_error.txt')), None)
            assert error_entry is not None, f"Expected Doc A_error.txt in {names}"

            error_text = zf.read(error_entry).decode('utf-8')
            assert "[Coneshare Archive Note]" in error_text
            assert "Reason: RuntimeError" in error_text

            # The original target file must NOT contain plaintext archive note
            pdf_entry = next((n for n in names if n.endswith('Doc A.pdf')), None)
            assert pdf_entry is not None
            pdf_bytes = zf.read(pdf_entry)
            assert b"[Coneshare Archive Note]" not in pdf_bytes

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_midstream_failure_writes_error_file_and_preserves_partial_bytes(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        secret_token = "secret-token-hmac-signed-midstream"
        download_url = f"http://core:8080/files/download/{secret_token}"
        mock_fs_download.return_value = download_url

        # Simulate requests.get returning a response whose iter_content yields 1 chunk and then fails
        def faulty_iter_content(chunk_size=64 * 1024):
            yield b"PARTIAL_CONTENT_CHUNK_1"
            raise requests.exceptions.ChunkedEncodingError("Connection broken mid-stream")

        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.iter_content = faulty_iter_content
        mock_response.__enter__.return_value = mock_response
        mock_response.__exit__.return_value = None
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)

        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Separate _error.txt entry must exist in the archive (PR #438 Comment #5)
            error_entry = next((n for n in names if n.endswith('Doc A_error.txt')), None)
            assert error_entry is not None, f"Expected Doc A_error.txt in {names}"

            error_text = zf.read(error_entry).decode('utf-8')
            assert "[Coneshare Archive Note]" in error_text
            assert "Reason: ChunkedEncodingError" in error_text
            assert "Transfer was interrupted mid-stream after 23 bytes" in error_text

            # The original target file must have the partial content streamed before failure,
            # but MUST NOT have the plaintext archive note appended to it.
            pdf_entry = next((n for n in names if n.endswith('Doc A.pdf')), None)
            assert pdf_entry is not None
            pdf_bytes = zf.read(pdf_entry)
            assert pdf_bytes == b"PARTIAL_CONTENT_CHUNK_1"
            assert b"[Coneshare Archive Note]" not in pdf_bytes

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_detects_content_length_truncation_and_writes_error_file(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "http://core:8080/files/download/token"

        # Content-Length is 500, but stream yields only 100 bytes and cleanly exits
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.headers = {'Content-Length': '500'}
        mock_response.iter_content = lambda chunk_size=64 * 1024: [b"A" * 100]
        mock_response.__enter__.return_value = mock_response
        mock_response.__exit__.return_value = None
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        content = getattr(response, 'content', None) or b"".join(response.streaming_content)

        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            error_entry = next((n for n in names if n.endswith('Doc A_error.txt')), None)
            assert error_entry is not None
            error_text = zf.read(error_entry).decode('utf-8')
            assert "Reason: OSError" in error_text
            assert "Transfer was interrupted mid-stream after 100 bytes" in error_text

    def test_sanitize_zip_entry_name_windows_reserved_names(self):
        from sharelinks.archive import sanitize_zip_entry_name
        assert sanitize_zip_entry_name("CON") == "_CON"
        assert sanitize_zip_entry_name("con.pdf") == "_con.pdf"
        assert sanitize_zip_entry_name("AUX") == "_AUX"
        assert sanitize_zip_entry_name("aux.tar.gz") == "_aux.tar.gz"
        assert sanitize_zip_entry_name("nul") == "_nul"
        assert sanitize_zip_entry_name("COM1") == "_COM1"
        assert sanitize_zip_entry_name("com9.txt") == "_com9.txt"
        assert sanitize_zip_entry_name("LPT1") == "_LPT1"
        assert sanitize_zip_entry_name("lpt8.log") == "_lpt8.log"
        assert sanitize_zip_entry_name("normal_file.pdf") == "normal_file.pdf"

    def test_unique_zip_path_disambiguates_file_and_directory_collision(self):
        from sharelinks.archive import _get_unique_zip_path, _get_unique_dir_path

        # Case 1: Directory added first, then extensionless file with same name
        seen_paths = set()
        dir_path = _get_unique_dir_path(seen_paths, "parent", "data")
        assert dir_path == "parent/data"
        assert "parent/data/" in seen_paths

        file_path = _get_unique_zip_path(seen_paths, "parent", "data")
        assert file_path == "parent/data (1)"

        # Case 2: Extensionless file added first, then directory with same name
        seen_paths2 = set()
        file_path2 = _get_unique_zip_path(seen_paths2, "parent", "reports")
        assert file_path2 == "parent/reports"
        assert "parent/reports" in seen_paths2

        dir_path2 = _get_unique_dir_path(seen_paths2, "parent", "reports")
        assert dir_path2 == "parent/reports (1)"
        assert "parent/reports (1)/" in seen_paths2

    @patch('sharelinks.archive.logger.error')
    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_resilient_generator_logger_does_not_leak_url_or_traceback(
        self, mock_fs_download, mock_requests_get, mock_logger_error, public_client, dataroom_with_content_and_link
    ):
        secret_token = "secret-token-hmac-signed-masked-check"
        download_url = f"http://core:8080/files/download/{secret_token}"
        mock_fs_download.return_value = download_url

        mock_requests_get.side_effect = requests.exceptions.HTTPError(
            f"500 Server Error: Internal Server Error for url: {download_url}"
        )

        link = dataroom_with_content_and_link['link']
        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        _ = getattr(response, 'content', None) or b"".join(response.streaming_content)

        # Ensure logger.error was called
        assert mock_logger_error.called
        # Check all logger.error calls: none should contain the secret token, raw URL, or exc_info=True
        for call_args in mock_logger_error.call_args_list:
            args, kwargs = call_args
            assert kwargs.get('exc_info') is not True
            for arg in args:
                assert secret_token not in str(arg)
                assert "http://core:8080" not in str(arg)

    @patch('sharelinks.views._generate_watermarked_pdf')
    def test_download_dataroom_skips_unwatermarkable_types_and_unconverted_docs(
        self, mock_generate_pdf, public_client, dataroom, user, document_factory
    ):
        # Setup dataroom with watermark enabled
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, enable_watermark=True, watermark_text="CONF")

        # 1. Valid PDF
        doc_valid = document_factory(name="Valid.pdf", type='pdf')
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_valid)

        # 2. Spreadsheet (cannot be watermarked on download, must be skipped)
        doc_spreadsheet = document_factory(name="Financials.xlsx", type='spreadsheet')
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_spreadsheet)

        # 3. Office document without converted PDF storage_key (cannot be watermarked, must be skipped)
        doc_office_unconverted = document_factory(name="Unconverted.docx", type='document')
        v_office = doc_office_unconverted.versions.filter(is_primary=True).first()
        v_office.storage_key = ""  # No converted PDF
        v_office.save()
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_office_unconverted)

        # 4. Office document with converted PDF storage_key (can be watermarked, must be included)
        doc_office_converted = document_factory(name="Converted.docx", type='document')
        v_conv = doc_office_converted.versions.filter(is_primary=True).first()
        v_conv.storage_key = "path/to/converted.pdf"
        v_conv.save()
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_office_converted)

        mock_generate_pdf.return_value = BytesIO(b"watermarked-pdf-content")

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK

        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # Valid PDF was included
            assert any('Valid.pdf' in n for n in names)
            # Converted office document was included as PDF
            assert any('Converted.pdf' in n for n in names)
            # Spreadsheet was skipped
            assert not any('Financials' in n for n in names)
            # Unconverted document was skipped
            assert not any('Unconverted' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_skips_keyless_doc_without_reserving_name(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link, document_factory
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        dataroom = link.dataroom
        link.enable_watermark = False
        link.save()

        # Doc 1: has empty original_storage_key
        doc_keyless = document_factory(name="DocKeyless.pdf", type="document")
        v1 = doc_keyless.versions.filter(is_primary=True).first()
        v1.original_storage_key = ""
        v1.save()
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_keyless, name="Important.pdf")

        # Doc 2: has same dataroom display name but valid original_storage_key
        doc_valid = document_factory(name="DocValid.pdf", type="document")
        v2 = doc_valid.versions.filter(is_primary=True).first()
        v2.original_storage_key = "path/to/important.pdf"
        v2.save()
        DataroomDocument.objects.create(dataroom=dataroom, document=doc_valid, name="Important.pdf")

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK

        content = getattr(response, 'content', None) or b"".join(response.streaming_content)
        with zipfile.ZipFile(BytesIO(content), 'r') as zf:
            names = zf.namelist()
            # The valid document MUST get Important.pdf directly, NOT Important (1).pdf
            assert any(n.endswith('/Important.pdf') or n == 'Important.pdf' for n in names)
            assert not any('(1)' in n for n in names)

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_dataroom_filename_star_uses_safe_empty(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        link.dataroom.name = "Alice's Project / Vault"
        link.dataroom.save()

        url = f'/api/v1/links/{link.slug}/download-dataroom/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        cd_header = response['Content-Disposition']
        cd_header.encode('latin-1')
        assert "%27" in cd_header
        assert "%2F" in cd_header

    @patch('sharelinks.views.requests.get')
    @patch('sharelinks.views.fileserver_client.generate_download_url')
    def test_download_folder_filename_star_uses_safe_empty(
        self, mock_fs_download, mock_requests_get, public_client, dataroom_with_content_and_link
    ):
        mock_fs_download.return_value = "/files/download/token"
        mock_response = MagicMock()
        mock_response.raise_for_status.return_value = None
        mock_response.content = b"content"
        mock_requests_get.return_value = mock_response

        link = dataroom_with_content_and_link['link']
        folder = dataroom_with_content_and_link['root_folder']
        folder.name = "Bob's / Files"
        folder.save()

        url = f'/api/v1/links/{link.slug}/download-folder/{folder.id}/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_200_OK
        cd_header = response['Content-Disposition']
        cd_header.encode('latin-1')
        assert "%27" in cd_header
        assert "%2F" in cd_header


class TestWatermarkErrorLoggingAndSizeLimit:
    def test_generate_watermarked_image_logs_exception_type_without_leaking_url(self, caplog, document_factory):
        from sharelinks.views import _generate_watermarked_image, WatermarkingError
        import logging
        doc = document_factory(name="test.jpg", type="image")
        version = doc.versions.filter(is_primary=True).first()
        version.file_size = 1000
        version.storage_key = "test_key.jpg"
        version.save()

        secret_token = "secret-hmac-token-12345"
        sensitive_url = f"http://core:8080/files/download/{secret_token}"

        with patch('sharelinks.views.fileserver_client.generate_download_url', return_value=sensitive_url):
            with patch('sharelinks.views.requests.get', side_effect=requests.HTTPError(f"403 Client Error: Forbidden for url: {sensitive_url}")):
                with caplog.at_level(logging.ERROR):
                    with pytest.raises(WatermarkingError):
                        _generate_watermarked_image(doc, version, "Watermark", None, "viewer@test.com")

        assert secret_token not in caplog.text
        assert sensitive_url not in caplog.text
        assert "Failed to apply watermark to image: HTTPError" in caplog.text

    def test_generate_watermarked_pdf_logs_exception_type_without_leaking_url(self, caplog, document_factory):
        from sharelinks.views import _generate_watermarked_pdf, WatermarkingError
        import logging
        doc = document_factory(name="test.pdf", type="document")
        version = doc.versions.filter(is_primary=True).first()
        version.file_size = 1000
        version.storage_key = "test_key.pdf"
        version.save()

        secret_token = "secret-hmac-token-67890"
        sensitive_url = f"http://core:8080/files/download/{secret_token}"

        with patch('sharelinks.views.fileserver_client.generate_download_url', return_value=sensitive_url):
            with patch('sharelinks.views.requests.get', side_effect=requests.HTTPError(f"500 Server Error: {sensitive_url}")):
                with caplog.at_level(logging.ERROR):
                    with pytest.raises(WatermarkingError):
                        _generate_watermarked_pdf(doc, version, "Watermark", None, "viewer@test.com")

        assert secret_token not in caplog.text
        assert sensitive_url not in caplog.text
        assert "Failed to apply watermark to PDF: HTTPError" in caplog.text

    def test_watermark_generation_blocked_when_max_size_zero(self, document_factory):
        from sharelinks.views import _generate_watermarked_image, _generate_watermarked_pdf, WatermarkingError
        doc = document_factory(name="small.jpg", type="image")
        version = doc.versions.filter(is_primary=True).first()
        version.file_size = 100  # 100 bytes
        version.storage_key = "small.jpg"
        version.save()

        with patch('sharelinks.views.get_max_watermark_file_size_mb', return_value=0):
            with pytest.raises(WatermarkingError, match="exceeds the maximum limit"):
                _generate_watermarked_image(doc, version, "Watermark", None, "viewer@test.com")

            with pytest.raises(WatermarkingError, match="exceeds the maximum limit"):
                _generate_watermarked_pdf(doc, version, "Watermark", None, "viewer@test.com")

    def test_view_session_serializer_specialization(self, user, document_factory):
        doc = document_factory(created_by=user, name="Doc1.pdf")
        DocumentPage.objects.create(
            document_version=doc.versions.first(),
            page_number=1,
            storage_key="pages/p1.png"
        )
        link_doc = ShareLink.objects.create(document=doc, created_by=user, name="Doc Link")
        session_doc = ViewSession.objects.create(share_link=link_doc, viewer_email="doc_viewer@test.com", duration_seconds=120)
        pv = PageView.objects.create(view_session=session_doc, page_number=1, duration_seconds=60)

        # 1. DocumentViewSessionSerializer
        doc_ser = DocumentViewSessionSerializer(session_doc, context={'pages_map': {str(doc.id): {1: 'http://test/p1.png'}}})
        doc_data = doc_ser.data
        assert doc_data['document_id'] == str(doc.id)
        assert doc_data['document_name'] == "Doc1.pdf"
        assert 'completion_rate' in doc_data
        assert 'page_views' in doc_data
        assert doc_data['page_views'][0]['url'] == 'http://test/p1.png'
        assert 'dataroom_visits' not in doc_data
        assert 'dataroom_id' not in doc_data

        # 2. DataroomViewSessionSerializer
        room = Dataroom.objects.create(name="Room 1", organization=user.organization, created_by=user)
        ddoc = DataroomDocument.objects.create(dataroom=room, document=doc)
        link_room = ShareLink.objects.create(dataroom=room, created_by=user, name="Room Link")
        session_room = ViewSession.objects.create(share_link=link_room, viewer_email="room_viewer@test.com", duration_seconds=300)
        visit = DataroomVisit.objects.create(view_session=session_room, dataroom_document=ddoc, item_type='document', item_name=doc.name)
        pv_room = PageView.objects.create(view_session=session_room, dataroom_visit=visit, page_number=1, duration_seconds=90)

        room_ser = DataroomViewSessionSerializer(session_room, context={
            'pages_map': {str(ddoc.id): {1: 'http://test/room_p1.png'}}
        })
        room_data = room_ser.data
        assert room_data['dataroom_id'] == str(room.id)
        assert room_data['dataroom_name'] == "Room 1"
        assert 'dataroom_visits' in room_data
        assert len(room_data['dataroom_visits']) == 1
        assert room_data['dataroom_visits'][0]['page_views'][0]['url'] == 'http://test/room_p1.png'
        assert 'document_id' not in room_data
        assert 'completion_rate' in room_data
        assert 'link_clicks' in room_data
        assert 'page_views' not in room_data  # top-level page_views is omitted to avoid redundancy

        # 3. ViewSessionSerializer (Unified full serializer)
        full_ser_doc = ViewSessionSerializer(session_doc)
        full_data_doc = full_ser_doc.data
        assert full_data_doc['document_id'] == str(doc.id)
        assert 'page_views' in full_data_doc
        assert 'dataroom_visits' in full_data_doc

        full_ser_room = ViewSessionSerializer(session_room)
        full_data_room = full_ser_room.data
        assert full_data_room['dataroom_id'] == str(room.id)
        assert 'page_views' in full_data_room
        assert 'dataroom_visits' in full_data_room

        # 4. get_pages_map_for_sessions helper
        unified_map = get_pages_map_for_sessions([session_doc, session_room])
        assert str(doc.id) in unified_map
        assert str(ddoc.id) in unified_map
        assert str(ddoc.document_id) in unified_map

    def test_page_view_serializer_no_cross_contamination_when_one_doc_has_no_pages(self, user, document_factory):
        """
        Regression test: Verify PageViewSerializer does NOT falsely assign Doc A's preview
        URL to Doc B's page views when len(pages_map) == 1 (e.g. Doc B is a non-paged media or failed render).
        """
        doc_a = document_factory(created_by=user, name="DocA_with_pages.pdf")
        doc_b = document_factory(created_by=user, name="DocB_without_pages.pdf")

        link_a = ShareLink.objects.create(document=doc_a, created_by=user, name="Link A")
        link_b = ShareLink.objects.create(document=doc_b, created_by=user, name="Link B")

        session_a = ViewSession.objects.create(share_link=link_a)
        session_b = ViewSession.objects.create(share_link=link_b)

        pv_a = PageView.objects.create(view_session=session_a, page_number=1, duration_seconds=30)
        pv_b = PageView.objects.create(view_session=session_b, page_number=1, duration_seconds=45)

        # pages_map only contains Doc A because Doc B has no pages
        pages_map = {
            str(doc_a.id): {1: 'https://test/doc_a_page1.png'}
        }
        assert len(pages_map) == 1

        ser_a = PageViewSerializer(pv_a, context={'pages_map': pages_map})
        ser_b = PageViewSerializer(pv_b, context={'pages_map': pages_map})

        # Doc A must get its thumbnail
        assert ser_a.data['url'] == 'https://test/doc_a_page1.png'
        # Doc B must NOT receive Doc A's thumbnail!
        assert ser_b.data['url'] is None



