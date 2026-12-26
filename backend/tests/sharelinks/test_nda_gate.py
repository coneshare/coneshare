import pytest
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory
from django.contrib.auth.models import AnonymousUser
from django.utils import timezone
from sharelinks.models import EmailVerificationToken, ShareLink, NDAAcceptance, ViewSession, Viewer
from sharelinks.serializers import ShareLinkSerializer
from documents.models import Document, DocumentVersion, DocumentPage

@pytest.fixture
def nda_share_link(user, document):
    # Setup document pages for viewing tests
    version = document.versions.get(is_primary=True)
    version.has_pages = True
    version.num_pages = 1
    version.save()
    DocumentPage.objects.create(
        document_version=version, page_number=1, storage_key="pages/shared_1.png"
    )
    document.num_pages = 1
    document.save()

    link = ShareLink.objects.create(
        document=document,
        created_by=user,
        require_nda=True,
        nda_text="Please sign this NDA text.",
        nda_version=1
    )
    return link

@pytest.mark.django_db
class TestShareLinkNDAGate:
    def test_public_meta_includes_nda_info(self, public_client, nda_share_link):
        """Test that public meta endpoint returns NDA requirements."""
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/public-meta/')
        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['require_nda'] is True
        assert data['nda_text'] == "Please sign this NDA text."
        assert data['nda_version'] == 1
        assert data['has_accepted_current_nda'] is False

    def test_view_data_gated_by_nda(self, public_client, nda_share_link):
        """Test that view-data returns 401 when NDA is not accepted."""
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        data = response.json()
        assert data['protectionType'] == 'nda'
        assert data['require_nda'] is True
        assert data['nda_text'] == "Please sign this NDA text."
        assert data['nda_version'] == 1

    def test_accept_nda_creates_session_and_acceptance(self, public_client, nda_share_link):
        """Test that accepting NDA creates a ViewSession and NDAAcceptance record."""
        assert NDAAcceptance.objects.count() == 0
        assert ViewSession.objects.count() == 0

        # Accept NDA without providing view_session_id (anonymous flow)
        response = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response.status_code == status.HTTP_200_OK
        
        data = response.json()
        assert 'view_session_id' in data
        view_session_id = data['view_session_id']

        # Verify DB records
        assert NDAAcceptance.objects.count() == 1
        assert ViewSession.objects.count() == 1
        
        acceptance = NDAAcceptance.objects.first()
        assert acceptance.share_link == nda_share_link
        assert acceptance.nda_version == 1
        assert str(acceptance.view_session_id) == view_session_id

        # Now view-data should pass
        response_view = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': view_session_id}
        )
        assert response_view.status_code == status.HTTP_200_OK

    def test_pages_and_renders_gated_by_nda(self, public_client, nda_share_link):
        """Test that page viewing and watermarked rendering block access until NDA is accepted."""
        # 1. Page view blocks
        response_page = public_client.get(f'/api/v1/links/{nda_share_link.slug}/page/1/')
        assert response_page.status_code == status.HTTP_401_UNAUTHORIZED # requires authorized session
        
        # Now authorize password/email but not NDA
        # Let's populate the session to simulate authorized password/email
        session = public_client.session
        session['authorized_share_links'] = {
            str(nda_share_link.id): {
                'password_verified': True,
                'email_verified': True,
                'viewer_email': 'test@example.com',
                'nda_accepted_version': 0
            }
        }
        session.save()

        # Page view should return 403 Forbidden due to NDA gate
        response_page = public_client.get(f'/api/v1/links/{nda_share_link.slug}/page/1/')
        assert response_page.status_code == status.HTTP_403_FORBIDDEN

        # Render watermarked page should return 403 Forbidden
        response_render = public_client.get(f'/api/v1/links/{nda_share_link.slug}/render-page/1/')
        assert response_render.status_code == status.HTTP_403_FORBIDDEN

        # Accept NDA
        response_accept = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response_accept.status_code == status.HTTP_200_OK

        # Page view should pass (with redirects/mock pages or storage link redirects)
        # Note: view-page endpoint redirects to file server, which returns 302
        response_page = public_client.get(f'/api/v1/links/{nda_share_link.slug}/page/1/')
        assert response_page.status_code in (status.HTTP_200_OK, status.HTTP_302_FOUND)

    def test_nda_version_increment_requires_reacceptance(self, public_client, nda_share_link):
        """Test that updating NDA text increments the version and requires re-acceptance."""
        # 1. Accept first NDA version
        response = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response.status_code == status.HTTP_200_OK
        view_session_id = response.json()['view_session_id']

        # Verify access is open
        response_view = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': view_session_id}
        )
        assert response_view.status_code == status.HTTP_200_OK

        # 2. Update NDA text
        nda_share_link.nda_text = "New NDA agreement terms."
        nda_share_link.save()
        assert nda_share_link.nda_version == 2

        # 3. Verify access is gated again
        response_view = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': view_session_id}
        )
        assert response_view.status_code == status.HTTP_401_UNAUTHORIZED
        assert response_view.json()['nda_version'] == 2

        # 4. Accept version 2
        response = public_client.post(
            f'/api/v1/links/{nda_share_link.slug}/accept-nda/',
            data={'view_session_id': view_session_id}
        )
        assert response.status_code == status.HTTP_200_OK

        # 5. Access should be open again
        response_view = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': view_session_id}
        )
        assert response_view.status_code == status.HTTP_200_OK

    def test_accept_nda_triggers_notifications_and_automation(self, public_client, nda_share_link):
        """Test that accepting NDA triggers notifications and dispatch events if no session existed."""
        from unittest.mock import patch
        nda_share_link.receive_email_notification = True
        nda_share_link.save()

        with patch('sharelinks.views._dispatch_automation_event') as mock_dispatch:
            response = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
            assert response.status_code == status.HTTP_200_OK
            mock_dispatch.assert_called_once()

    def test_nda_save_update_fields_increments_version(self, nda_share_link):
        """Test that update_fields=['nda_text'] save triggers version increment and updates database."""
        assert nda_share_link.nda_version == 1
        
        nda_share_link.nda_text = "Third NDA text terms."
        nda_share_link.save(update_fields=['nda_text'])
        
        nda_share_link.refresh_from_db()
        assert nda_share_link.nda_version == 2
        assert nda_share_link.nda_text == "Third NDA text terms."

    def test_accept_nda_email_verified_flow(self, public_client, nda_share_link):
        """Test that accepting NDA when email verification is required satisfies constraints (XOR check)."""
        org = nda_share_link.document.organization
        Viewer.objects.create(organization=org, email='viewer@example.com')

        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = True
        nda_share_link.save()

        # Step 1: Ensure email verification is prompted first
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'email'

        # Step 2: Simulate successful email verification by setting session variables
        session = public_client.session
        session['authorized_share_links'] = {
            str(nda_share_link.id): {
                'email_verified': True,
                'email_method': 'verified',
                'viewer_email': 'viewer@example.com'
            }
        }
        session.save()

        # Step 3: Call view-data, which should now prompt for NDA
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'nda'

        # Step 4: Accept NDA
        response_accept = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response_accept.status_code == status.HTTP_200_OK

        # Step 5: Verify the database NDAAcceptance record satisfies XOR check constraint
        assert NDAAcceptance.objects.count() == 1
        acceptance = NDAAcceptance.objects.first()
        assert acceptance.viewer is not None
        assert acceptance.viewer.email == 'viewer@example.com'
        assert acceptance.view_session is None  # <--- Satisfies the XOR constraint!

    def test_nda_acceptance_recognized_with_different_email_casing(self, public_client, nda_share_link):
        """
        When a verified viewer signs an NDA with uppercase email (e.g. Viewer@Example.COM),
        a subsequent verified session with lowercase email (viewer@example.com) recognizes the NDA.
        """
        org = nda_share_link.document.organization
        Viewer.objects.create(organization=org, email='Viewer@Example.COM')

        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = True
        nda_share_link.save()

        # 1. Verified user with uppercase email accepts NDA
        session = public_client.session
        session['authorized_share_links'] = {
            str(nda_share_link.id): {
                'email_verified': True,
                'email_method': 'verified',
                'viewer_email': 'Viewer@Example.COM'
            }
        }
        session.save()

        response_accept = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response_accept.status_code == status.HTTP_200_OK

        # 2. Fresh verified browser session accesses later with lowercase email
        client_b = APIClient()
        session_b = client_b.session
        session_b['authorized_share_links'] = {
            str(nda_share_link.id): {
                'email_verified': True,
                'email_method': 'verified',
                'viewer_email': 'viewer@example.com'
            }
        }
        session_b.save()

        response_view = client_b.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response_view.status_code == status.HTTP_200_OK


    def test_accept_nda_password_verified_flow(self, public_client, nda_share_link):
        """Test that accepting NDA when password verification is required allows access."""
        nda_share_link.password = "secret123"
        nda_share_link.save()

        # Step 1: Ensure password verification is prompted first
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'password'

        # Step 2: Simulate successful password verification
        session = public_client.session
        session['authorized_share_links'] = {
            str(nda_share_link.id): {
                'password_verified': True,
                'nda_accepted_version': 0
            }
        }
        session.save()

        # Step 3: Call view-data, which should now prompt for NDA
        response = public_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'nda'

        # Step 4: Accept NDA
        response_accept = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response_accept.status_code == status.HTTP_200_OK

        # Step 5: Verify access is now open
        view_session_id = response_accept.json()['view_session_id']
        response_view = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': view_session_id}
        )
        assert response_view.status_code == status.HTTP_200_OK

    def test_accept_nda_twice_reuses_view_session(self, public_client, nda_share_link):
        """Test that accepting NDA twice does not create a duplicate ViewSession."""
        assert ViewSession.objects.count() == 0

        # Accept NDA first time
        response1 = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response1.status_code == status.HTTP_200_OK
        assert ViewSession.objects.count() == 1
        session_id1 = response1.json()['view_session_id']

        # Accept NDA second time (simulated retry / double-click without passing id in query)
        response2 = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert response2.status_code == status.HTTP_200_OK
        assert ViewSession.objects.count() == 1  # Should not create a second one!
        session_id2 = response2.json()['view_session_id']
        assert session_id1 == session_id2

    def test_preview_token_invalid_bypass_fails(self, public_client, nda_share_link):
        """Test that passing an invalid/fake previewToken does not bypass the NDA gate."""
        response = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'previewToken': 'invalid-token-123'}
        )
        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert response.json()['protectionType'] == 'nda'

    def test_preview_token_valid_bypass_succeeds(self, public_client, nda_share_link):
        """Test that passing a valid previewToken successfully bypasses the NDA gate."""
        from sharelinks.models import PreviewSession
        import secrets
        from datetime import timedelta
        
        token = secrets.token_urlsafe(32)
        PreviewSession.objects.create(
            share_link=nda_share_link,
            user=nda_share_link.created_by,
            token=token,
            expires_at=timezone.now() + timedelta(minutes=5)
        )

        response = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'previewToken': token}
        )
        assert response.status_code == status.HTTP_200_OK

        # Verify that subsequent calls to the page endpoint bypass the NDA check
        response_page = public_client.get(
            f'/api/v1/links/{nda_share_link.slug}/page/1/'
        )
        assert response_page.status_code != status.HTTP_403_FORBIDDEN
        assert response_page.status_code != status.HTTP_401_UNAUTHORIZED

    def test_owner_clean_link_access_populates_session(self, api_client, nda_share_link):
        """Test that the owner accessing their clean link automatically authorizes the session."""
        # Force authentication as owner
        api_client.force_authenticate(user=nda_share_link.created_by)

        # GET view-data (owner bypasses checks)
        response = api_client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert response.status_code == status.HTTP_200_OK

        # Verify that their session cookie is authorized
        session = api_client.session
        auth_status = session.get('authorized_share_links', {}).get(str(nda_share_link.id), {})
        assert auth_status.get('nda_accepted_version') == nda_share_link.nda_version
        assert auth_status.get('password_verified') is True

    def test_nda_gate_ignores_other_viewer_session_id_query_param(self, public_client, nda_share_link):
        """A separate browser opening a link with another viewer's view_session_id must still accept NDA independently."""
        # Client A accepts NDA and obtains session A
        resp_a = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert resp_a.status_code == status.HTTP_200_OK
        session_a_id = resp_a.json()['view_session_id']

        # Client B (fresh browser session) requests view-data with Client A's view_session_id in query params
        client_b = APIClient()
        resp_b_view = client_b.get(
            f'/api/v1/links/{nda_share_link.slug}/view-data/',
            data={'view_session_id': session_a_id},
        )
        assert resp_b_view.status_code == status.HTTP_401_UNAUTHORIZED
        assert resp_b_view.json()['protectionType'] == 'nda'

        # When Client B accepts NDA even while sending Client A's view_session_id in body, a distinct ViewSession is created
        resp_b_accept = client_b.post(
            f'/api/v1/links/{nda_share_link.slug}/accept-nda/',
            data={'view_session_id': session_a_id},
            format='json',
        )
        assert resp_b_accept.status_code == status.HTTP_200_OK
        session_b_id = resp_b_accept.json()['view_session_id']
        assert session_b_id != session_a_id
        assert ViewSession.objects.count() == 2

    def test_view_data_does_not_inherit_email_from_other_viewer_session_query_param(self, user, document):
        """A separate browser passing another viewer's view_session_id must not inherit that viewer's email in watermarks."""
        version = document.versions.get(is_primary=True)
        version.has_pages = True
        version.num_pages = 1
        version.save()
        DocumentPage.objects.create(
            document_version=version, page_number=1, storage_key="pages/wm_1.png"
        )
        document.num_pages = 1
        document.save()

        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            enable_watermark=True,
            watermark_text="CONFIDENTIAL - {{email}}",
        )
        session_a = ViewSession.objects.create(
            share_link=link,
            viewer_email="viewer.a@example.com",
        )

        client_b = APIClient()
        resp = client_b.get(
            f'/api/v1/links/{link.slug}/view-data/',
            data={'view_session_id': str(session_a.id)},
        )
        assert resp.status_code == status.HTTP_200_OK
        resolved_wm = resp.json()['link_settings'].get('resolved_watermark_text', '')
        assert "viewer.a@example.com" not in resolved_wm

    def test_create_view_session_binds_session_id_in_server_session(self, public_client, user, document):
        """POST /api/v1/view-sessions/ stores the created view_session_id in server-side request.session."""
        link = ShareLink.objects.create(document=document, created_by=user)

        resp = public_client.post('/api/v1/view-sessions/', {'share_link': str(link.id)}, format='json')
        assert resp.status_code == status.HTTP_201_CREATED
        created_id = str(resp.json()['id'])

        auth_status = public_client.session.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('view_session_id') == created_id

    def test_email_auth_clears_anonymous_view_session_so_nda_and_qna_use_authorized_email(
        self, public_client, user, document
    ):
        """Authorizing an email clears a previously bound anonymous view session so NDA and Q&A use the verified email."""
        link = ShareLink.objects.create(document=document, created_by=user, enable_qna=True)

        # 1. Anonymous visitor opens the link and gets an anonymous ViewSession bound in session
        resp_create = public_client.post('/api/v1/view-sessions/', {'share_link': str(link.id)}, format='json')
        assert resp_create.status_code == status.HTTP_201_CREATED
        anon_session_id = str(resp_create.json()['id'])
        assert ViewSession.objects.get(id=anon_session_id).viewer_email == ''

        # 2. Owner enables email gate and NDA on the link
        link.requires_email = True
        link.requires_email_verification = False
        link.require_nda = True
        link.nda_text = "Sign NDA"
        link.nda_version = 1
        link.save()

        # 3. Visitor authorizes email; stale anonymous view_session_id must be cleared
        resp_email = public_client.post(
            f'/api/v1/links/{link.slug}/request-access/',
            {'email': 'viewer@example.com'},
            format='json',
        )
        assert resp_email.status_code == status.HTTP_200_OK
        auth_status = public_client.session.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('view_session_id') is None

        # 4. Visitor accepts NDA; a new ViewSession with the authorized email is created
        resp_nda = public_client.post(f'/api/v1/links/{link.slug}/accept-nda/')
        assert resp_nda.status_code == status.HTTP_200_OK
        nda_session_id = resp_nda.json()['view_session_id']
        assert nda_session_id != anon_session_id
        assert ViewSession.objects.get(id=nda_session_id).viewer_email == 'viewer@example.com'

        # 5. Q&A accepts the NDA-returned view_session_id
        resp_qna = public_client.get(
            f'/api/v1/links/{link.slug}/qna-summary/?view_session_id={nda_session_id}'
        )
        assert resp_qna.status_code == status.HTTP_200_OK

    def test_email_auth_preserves_matching_view_session_and_keeps_nda_when_previous_email_empty(
        self, public_client, user, document
    ):
        """Email auth clears mismatched/anonymous view sessions, preserves matching ones, and keeps nda_accepted_version when previous_email is empty."""
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            requires_email=True,
            requires_email_verification=False,
            require_nda=True,
            nda_text="Sign NDA",
            nda_version=1,
        )
        anon_session = ViewSession.objects.create(share_link=link, viewer_email='')

        # Seed session with anonymous view_session_id, empty viewer_email, and nda_accepted_version=1
        session = public_client.session
        session['authorized_share_links'] = {
            str(link.id): {
                'password_verified': False,
                'email_verified': False,
                'viewer_email': '',
                'nda_accepted_version': 1,
                'view_session_id': str(anon_session.id),
            }
        }
        session.save()

        # Authorizing email clears the anonymous view_session_id without resetting nda_accepted_version
        resp = public_client.post(
            f'/api/v1/links/{link.slug}/request-access/',
            {'email': 'viewer@example.com'},
            format='json',
        )
        assert resp.status_code == status.HTTP_200_OK
        auth_status = public_client.session.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('view_session_id') is None
        assert auth_status.get('nda_accepted_version') == 1

        # Re-authorizing with the same email (case-insensitive) preserves a matching ViewSession
        matching_session = ViewSession.objects.create(share_link=link, viewer_email='viewer@example.com')
        session = public_client.session
        session['authorized_share_links'][str(link.id)]['view_session_id'] = str(matching_session.id)
        session['authorized_share_links'][str(link.id)]['nda_accepted_version'] = 1
        session.save()

        resp_same = public_client.post(
            f'/api/v1/links/{link.slug}/request-access/',
            {'email': 'VIEWER@example.com'},
            format='json',
        )
        assert resp_same.status_code == status.HTTP_200_OK
        auth_status = public_client.session.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('view_session_id') == str(matching_session.id)
        assert auth_status.get('nda_accepted_version') == 1

        # Authorizing a different email clears view_session_id and resets nda_accepted_version
        resp_other = public_client.post(
            f'/api/v1/links/{link.slug}/request-access/',
            {'email': 'other@example.com'},
            format='json',
        )
        assert resp_other.status_code == status.HTTP_200_OK
        auth_status = public_client.session.get('authorized_share_links', {}).get(str(link.id), {})
        assert auth_status.get('view_session_id') is None
        assert auth_status.get('nda_accepted_version') == 0

    def test_self_reported_email_nda_is_scoped_to_view_session_and_not_reused_across_sessions(
        self, public_client, nda_share_link
    ):
        """Self-reported email NDA acceptance stays bound to its ViewSession and is not reused by another browser."""
        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = False
        nda_share_link.save()

        # Browser A submits self-reported email and accepts NDA
        resp_email_a = public_client.post(
            f'/api/v1/links/{nda_share_link.slug}/request-access/',
            {'email': 'alice@example.com'},
            format='json',
        )
        assert resp_email_a.status_code == status.HTTP_200_OK

        resp_nda_a = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert resp_nda_a.status_code == status.HTTP_200_OK
        session_a_id = resp_nda_a.json()['view_session_id']

        acceptance = NDAAcceptance.objects.get(share_link=nda_share_link)
        assert acceptance.viewer is None
        assert str(acceptance.view_session_id) == session_a_id
        view_session = ViewSession.objects.get(id=session_a_id)
        assert view_session.viewer_email == 'alice@example.com'
        assert view_session.viewer is not None
        assert view_session.viewer.email == 'alice@example.com'

        # Browser B submits the same self-reported email and must still be gated by NDA
        client_b = APIClient()
        resp_email_b = client_b.post(
            f'/api/v1/links/{nda_share_link.slug}/request-access/',
            {'email': 'alice@example.com'},
            format='json',
        )
        assert resp_email_b.status_code == status.HTTP_200_OK

        meta_b = client_b.get(f'/api/v1/links/{nda_share_link.slug}/public-meta/')
        assert meta_b.status_code == status.HTTP_200_OK
        assert meta_b.json()['has_accepted_current_nda'] is False

        view_b = client_b.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert view_b.status_code == status.HTTP_401_UNAUTHORIZED
        assert view_b.json()['protectionType'] == 'nda'

        page_b = client_b.get(f'/api/v1/links/{nda_share_link.slug}/page/1/')
        assert page_b.status_code == status.HTTP_403_FORBIDDEN

    def test_self_reported_email_does_not_reuse_existing_viewer_nda_acceptance(
        self, nda_share_link
    ):
        """A self-reported email session must not match an existing Viewer-scoped NDAAcceptance."""
        org = nda_share_link.document.organization
        viewer = Viewer.objects.create(organization=org, email='alice@example.com')
        NDAAcceptance.objects.create(
            share_link=nda_share_link,
            nda_version=nda_share_link.nda_version,
            viewer=viewer,
            view_session=None,
        )

        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = False
        nda_share_link.save()

        client = APIClient()
        resp_email = client.post(
            f'/api/v1/links/{nda_share_link.slug}/request-access/',
            {'email': 'alice@example.com'},
            format='json',
        )
        assert resp_email.status_code == status.HTTP_200_OK

        meta = client.get(f'/api/v1/links/{nda_share_link.slug}/public-meta/')
        assert meta.status_code == status.HTTP_200_OK
        assert meta.json()['has_accepted_current_nda'] is False

        view_resp = client.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert view_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert view_resp.json()['protectionType'] == 'nda'

    def test_verified_email_nda_reused_across_sessions_when_verification_required(
        self, nda_share_link
    ):
        """When email verification is enabled, verified email NDA acceptance persists across browser sessions."""
        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = True
        nda_share_link.save()

        def verify_email_for_client(client, email):
            resp_req = client.post(
                f'/api/v1/links/{nda_share_link.slug}/request-access/',
                {'email': email},
                format='json',
            )
            assert resp_req.status_code == status.HTTP_200_OK
            token = EmailVerificationToken.objects.get(share_link=nda_share_link, email=email).token
            resp_init = client.get(
                f'/api/v1/links/{nda_share_link.slug}/view-data/',
                data={'accessToken': token},
            )
            assert resp_init.status_code == status.HTTP_401_UNAUTHORIZED
            resp_confirm = client.post(
                f'/api/v1/links/{nda_share_link.slug}/verify-access-token/confirm/',
                {'token': token},
                format='json',
            )
            assert resp_confirm.status_code == status.HTTP_200_OK

        client_a = APIClient()
        verify_email_for_client(client_a, 'verified@example.com')

        resp_nda = client_a.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert resp_nda.status_code == status.HTTP_200_OK
        acceptance = NDAAcceptance.objects.get(share_link=nda_share_link)
        assert acceptance.viewer is not None
        assert acceptance.viewer.email == 'verified@example.com'
        assert acceptance.view_session is None

        client_b = APIClient()
        verify_email_for_client(client_b, 'verified@example.com')

        meta_b = client_b.get(f'/api/v1/links/{nda_share_link.slug}/public-meta/')
        assert meta_b.status_code == status.HTTP_200_OK
        assert meta_b.json()['has_accepted_current_nda'] is True

        view_b = client_b.get(f'/api/v1/links/{nda_share_link.slug}/view-data/')
        assert view_b.status_code == status.HTTP_200_OK

    def test_share_link_serializer_has_accepted_current_nda_enforces_verified_email_and_server_session(
        self, nda_share_link, user2
    ):
        """ShareLinkSerializer.has_accepted_current_nda ignores query view_session_id, stale manager entries, and unverified viewer acceptances."""
        org = nda_share_link.document.organization
        viewer = Viewer.objects.create(organization=org, email='alice@example.com')
        accepted_session = ViewSession.objects.create(share_link=nda_share_link, viewer_email='')
        NDAAcceptance.objects.create(
            share_link=nda_share_link,
            nda_version=nda_share_link.nda_version,
            view_session=accepted_session,
            viewer=None,
        )
        NDAAcceptance.objects.create(
            share_link=nda_share_link,
            nda_version=nda_share_link.nda_version,
            viewer=viewer,
            view_session=None,
        )

        factory = APIRequestFactory()

        # 1. Passing accepted view_session_id only via query param must return False
        req_query = factory.get(f'/api/v1/share-links/?view_session_id={accepted_session.id}')
        req_query.user = AnonymousUser()
        req_query.session = {}
        assert ShareLinkSerializer(nda_share_link, context={'request': req_query}).data['has_accepted_current_nda'] is False

        # 2. Explicit None entry in authorized_share_links is handled safely
        req_none = factory.get('/api/v1/share-links/')
        req_none.user = AnonymousUser()
        req_none.session = {'authorized_share_links': {str(nda_share_link.id): None}}
        assert ShareLinkSerializer(nda_share_link, context={'request': req_none}).data['has_accepted_current_nda'] is False

        # 3. Stale manager-attributed session entry for a non-manager returns False
        req_stale_mgr = factory.get('/api/v1/share-links/')
        req_stale_mgr.user = AnonymousUser()
        req_stale_mgr.session = {
            'authorized_share_links': {
                str(nda_share_link.id): {
                    'email_verified': True,
                    'email_method': 'owner',
                    'authorized_user_id': str(user2.id),
                    'nda_accepted_version': nda_share_link.nda_version,
                }
            }
        }
        assert ShareLinkSerializer(nda_share_link, context={'request': req_stale_mgr}).data['has_accepted_current_nda'] is False

        # 4. Server-bound view_session_id in request.session returns True
        req_bound_session = factory.get('/api/v1/share-links/')
        req_bound_session.user = AnonymousUser()
        req_bound_session.session = {
            'authorized_share_links': {
                str(nda_share_link.id): {
                    'view_session_id': str(accepted_session.id),
                }
            }
        }
        assert ShareLinkSerializer(nda_share_link, context={'request': req_bound_session}).data['has_accepted_current_nda'] is True

        # 5. Self-reported session (and verified method when verification disabled) must not match persistent viewer NDAAcceptance
        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = False
        nda_share_link.save()
        for method in ('self_reported', 'verified'):
            req_unverified = factory.get('/api/v1/share-links/')
            req_unverified.user = AnonymousUser()
            req_unverified.session = {
                'authorized_share_links': {
                    str(nda_share_link.id): {
                        'email_verified': True,
                        'email_method': method,
                        'viewer_email': 'alice@example.com',
                    }
                }
            }
            assert ShareLinkSerializer(nda_share_link, context={'request': req_unverified}).data['has_accepted_current_nda'] is False

        # 6. Verified session requires both email_verified=True and email_method='verified' when verification is enforced
        nda_share_link.requires_email_verification = True
        nda_share_link.save()
        req_partial = factory.get('/api/v1/share-links/')
        req_partial.user = AnonymousUser()
        req_partial.session = {
            'authorized_share_links': {
                str(nda_share_link.id): {
                    'email_verified': False,
                    'email_method': 'verified',
                    'viewer_email': 'alice@example.com',
                }
            }
        }
        assert ShareLinkSerializer(nda_share_link, context={'request': req_partial}).data['has_accepted_current_nda'] is False

        req_verified = factory.get('/api/v1/share-links/')
        req_verified.user = AnonymousUser()
        req_verified.session = {
            'authorized_share_links': {
                str(nda_share_link.id): {
                    'email_verified': True,
                    'email_method': 'verified',
                    'viewer_email': 'ALICE@example.com',
                }
            }
        }
        assert ShareLinkSerializer(nda_share_link, context={'request': req_verified}).data['has_accepted_current_nda'] is True

    def test_accept_nda_creates_missing_viewer_for_verified_email_session(self, public_client, nda_share_link):
        """Verified email sessions recreate a missing Viewer row on NDA acceptance so persistence is preserved."""
        nda_share_link.requires_email = True
        nda_share_link.requires_email_verification = True
        nda_share_link.save()

        session = public_client.session
        session['authorized_share_links'] = {
            str(nda_share_link.id): {
                'email_verified': True,
                'email_method': 'verified',
                'viewer_email': 'missing.viewer@example.com',
            }
        }
        session.save()

        resp = public_client.post(f'/api/v1/links/{nda_share_link.slug}/accept-nda/')
        assert resp.status_code == status.HTTP_200_OK
        acceptance = NDAAcceptance.objects.get(share_link=nda_share_link)
        assert acceptance.viewer is not None
        assert acceptance.viewer.email == 'missing.viewer@example.com'
        assert acceptance.view_session is None

