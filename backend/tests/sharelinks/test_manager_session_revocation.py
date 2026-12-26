from unittest.mock import patch
import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from core.tokens import ConeshareRefreshToken
from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument, DataroomFolder
from documents.models import Document, DocumentPage, DocumentVersion
from sharelinks.models import (
    EmailVerificationToken,
    PreviewSession,
    ShareLink,
    ShareLinkDataroomSetting,
    ViewSession,
)

pytestmark = pytest.mark.django_db


def _bearer_headers(user):
    token = str(ConeshareRefreshToken.for_user(user).access_token)
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


def _create_protected_dataroom_link(
    owner,
    collaborator,
    organization,
    *,
    link_creator=None,
    audience_mode=ShareLink.AUDIENCE_ALLOWLIST,
    audience_emails=None,
    requires_email_verification=False,
    enable_watermark=False,
):
    doc = Document.objects.create(
        name="BoardDeck.pdf",
        type="pdf",
        organization=organization,
        created_by=owner,
        storage_key=f"{organization.id}/aa/bb/BoardDeck.pdf",
        original_storage_key=f"{organization.id}/aa/bb/BoardDeck.pdf",
        file_size=1024,
        status="ready",
        num_pages=1,
    )
    version = DocumentVersion.objects.create(
        document=doc,
        version_number=1,
        is_primary=True,
        storage_key=doc.storage_key,
        original_storage_key=doc.original_storage_key,
        file_size=1024,
        has_pages=True,
    )
    DocumentPage.objects.create(
        document_version=version,
        page_number=1,
        storage_key=f"{organization.id}/aa/bb/BoardDeck_pages/page_1.jpg",
    )
    room = Dataroom.objects.create(
        name="Confidential Room",
        organization=organization,
        created_by=owner,
        storage_version=2,
    )
    membership = DataroomCollaborator.objects.create(
        dataroom=room,
        user=collaborator,
        invited_by=owner,
    )
    dfolder = DataroomFolder.objects.create(
        dataroom=room,
        name="Financials",
    )
    ddoc = DataroomDocument.objects.create(
        dataroom=room,
        folder=dfolder,
        document=doc,
        name=doc.name,
    )
    link = ShareLink.objects.create(
        dataroom=room,
        created_by=link_creator or owner,
        password="RoomPassword123!",
        requires_email=True,
        requires_email_verification=requires_email_verification,
        audience_mode=audience_mode,
        audience_emails=audience_emails if audience_emails is not None else (
            ["allowed@external.com"] if audience_mode == ShareLink.AUDIENCE_ALLOWLIST else []
        ),
        require_nda=True,
        nda_text="Confidential NDA terms.",
        nda_version=1,
        allow_download=True,
        enable_watermark=enable_watermark,
        watermark_text="Confidential {{email}}" if enable_watermark else "",
        enable_qna=True,
    )
    ShareLinkDataroomSetting.objects.update_or_create(
        share_link=link,
        dataroom_folder=dfolder,
        defaults={
            "is_visible": True,
            "allow_download": True,
            "enable_watermark": enable_watermark,
        },
    )
    ShareLinkDataroomSetting.objects.update_or_create(
        share_link=link,
        dataroom_document=ddoc,
        defaults={
            "is_visible": True,
            "allow_download": True,
            "enable_watermark": enable_watermark,
        },
    )
    return room, membership, dfolder, ddoc, link


def _establish_manager_cookie_client(link, manager_user):
    """Return a fresh APIClient with an active manager cookie session for `link`."""
    client = APIClient()
    resp = client.get(f"/api/v1/links/{link.slug}/view-data/", **_bearer_headers(manager_user))
    assert resp.status_code == status.HTTP_200_OK
    assert str(link.id) in client.session.get("authorized_share_links", {})
    return client


class TestManagerSessionRevocation:
    """Behavioral tests verifying manager session authorization is re-validated after role or account changes."""

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/board.pdf")
    def test_removed_collaborator_cookie_session_loses_access_on_each_endpoint_independently(
        self, _mock_download_url, user, user2, organization
    ):
        _room, membership, dfolder, ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        vs = ViewSession.objects.create(share_link=link, viewer_email=user2.email)

        # Allocate one fresh cookie client per endpoint while user2 is still an active collaborator
        endpoints = [
            ("view-data", "get", f"/api/v1/links/{link.slug}/view-data/", None, status.HTTP_401_UNAUTHORIZED),
            (
                "download-file",
                "get",
                f"/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}",
                None,
                status.HTTP_401_UNAUTHORIZED,
            ),
            ("download-dataroom", "get", f"/api/v1/links/{link.slug}/download-dataroom/", None, status.HTTP_401_UNAUTHORIZED),
            (
                "download-folder",
                "get",
                f"/api/v1/links/{link.slug}/download-folder/{dfolder.id}/",
                None,
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "preview-pdf",
                "get",
                f"/api/v1/links/{link.slug}/preview-pdf/?dataroom_document_id={ddoc.id}",
                None,
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "page",
                "get",
                f"/api/v1/links/{link.slug}/page/1/?dataroom_document_id={ddoc.id}",
                None,
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "render-page",
                "get",
                f"/api/v1/links/{link.slug}/render-page/1/?dataroom_document_id={ddoc.id}",
                None,
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "view-sessions",
                "post",
                "/api/v1/view-sessions/",
                {"share_link": str(link.id), "viewer_email": user2.email},
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "record-page-view",
                "post",
                "/api/v1/page-views/record/",
                {"view_session": str(vs.id), "page_number": 1, "duration_seconds": 5},
                status.HTTP_401_UNAUTHORIZED,
            ),
            (
                "qna-threads",
                "post",
                f"/api/v1/links/{link.slug}/qna-threads/",
                {"view_session_id": str(vs.id), "subject": "Follow-up", "body": "Question"},
                status.HTTP_403_FORBIDDEN,
            ),
        ]
        clients = {name: _establish_manager_cookie_client(link, user2) for name, *_ in endpoints}

        # Remove collaborator; each endpoint receives a live stale manager cookie as its FIRST hit
        membership.delete()

        for name, method, url, payload, expected_status in endpoints:
            client = clients[name]
            if method == "get":
                resp = client.get(url)
            else:
                resp = client.post(url, payload, format="json")
            assert resp.status_code == expected_status, f"{name} returned {resp.status_code}, expected {expected_status}"
            assert str(link.id) not in client.session.get("authorized_share_links", {}), (
                f"{name} did not purge manager session entry"
            )

    def test_public_meta_revalidates_and_purges_stale_manager_nda_state(
        self, user, user2, organization
    ):
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        client = _establish_manager_cookie_client(link, user2)

        membership.delete()

        meta_resp = client.get(f"/api/v1/links/{link.slug}/public-meta/")
        assert meta_resp.status_code == status.HTTP_200_OK
        assert meta_resp.data["has_accepted_current_nda"] is False
        assert str(link.id) not in client.session.get("authorized_share_links", {})

    def test_collaborator_created_dataroom_link_owner_method_session_revoked_on_removal(
        self, user, user2, organization
    ):
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(
            user, user2, organization, link_creator=user2
        )
        client = _establish_manager_cookie_client(link, user2)
        assert client.session["authorized_share_links"][str(link.id)]["email_method"] == "owner"

        membership.delete()

        resp = client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client.session.get("authorized_share_links", {})

    def test_re_entering_email_via_request_access_resets_revoked_manager_gates(
        self, user, user2, organization
    ):
        """Submitting email after losing manager access must not retain password or NDA flags."""
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(
            user,
            user2,
            organization,
            audience_mode=ShareLink.AUDIENCE_ANYONE,
            requires_email_verification=False,
        )
        client = _establish_manager_cookie_client(link, user2)
        membership.delete()

        # Re-enter email directly via /request-access/ without hitting /view-data/ first
        req_resp = client.post(
            f"/api/v1/links/{link.slug}/request-access/",
            {"email": user2.email},
            format="json",
        )
        assert req_resp.status_code == status.HTTP_200_OK

        # Password gate must still be enforced
        view_resp = client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert view_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert view_resp.data.get("protectionType") == "password"

        # After verifying password, NDA gate must still be enforced
        pwd_resp = client.post(
            f"/api/v1/links/{link.slug}/verify-password/",
            {"password": "RoomPassword123!"},
            format="json",
        )
        assert pwd_resp.status_code == status.HTTP_200_OK

        after_pwd_resp = client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert after_pwd_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert after_pwd_resp.data.get("protectionType") == "nda"

    def test_confirming_email_verification_resets_revoked_manager_gates(
        self, user, user2, organization
    ):
        """Confirming email verification after losing manager access must not retain password or NDA flags."""
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(
            user,
            user2,
            organization,
            audience_mode=ShareLink.AUDIENCE_ANYONE,
            requires_email_verification=True,
        )
        client = _establish_manager_cookie_client(link, user2)
        membership.delete()

        verification = EmailVerificationToken.objects.create(
            share_link=link,
            email=user2.email,
            token="verify-tok-reset-123",
            expires_at=timezone.now() + timezone.timedelta(minutes=15),
        )

        # Follow magic link confirmation flow with the stale manager cookie
        pending_resp = client.get(f"/api/v1/links/{link.slug}/view-data/?accessToken={verification.token}")
        assert pending_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert pending_resp.data.get("requiresConfirmation") is True

        confirm_resp = client.post(
            f"/api/v1/links/{link.slug}/verify-access-token/confirm/",
            {"token": verification.token},
            format="json",
        )
        assert confirm_resp.status_code == status.HTTP_200_OK

        # Password gate must still be enforced
        view_resp = client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert view_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert view_resp.data.get("protectionType") == "password"

        # After verifying password, NDA gate must still be enforced
        pwd_resp = client.post(
            f"/api/v1/links/{link.slug}/verify-password/",
            {"password": "RoomPassword123!"},
            format="json",
        )
        assert pwd_resp.status_code == status.HTTP_200_OK

        after_pwd_resp = client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert after_pwd_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert after_pwd_resp.data.get("protectionType") == "nda"

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/board.pdf")
    def test_removed_collaborator_with_jwt_cannot_access_downstream_endpoints_directly(
        self, _mock_download_url, user, user2, organization
    ):
        _room, membership, _dfolder, ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        client = _establish_manager_cookie_client(link, user2)

        # Remove collaborator; caller keeps JWT and hits download endpoint directly without calling view-data
        membership.delete()

        download_resp = client.get(
            f"/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}",
            **_bearer_headers(user2),
        )
        assert download_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client.session.get("authorized_share_links", {})

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/doc.pdf")
    def test_deactivated_owner_cookie_session_is_revoked_immediately(
        self, _mock_download_url, user, document
    ):
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="DocPassword123!",
            require_nda=True,
            nda_text="Terms",
            nda_version=1,
            allow_download=True,
        )
        client_view = _establish_manager_cookie_client(link, user)
        client_dl = _establish_manager_cookie_client(link, user)

        # Deactivate user account and send cookie-only requests
        user.is_active = False
        user.save(update_fields=["is_active"])

        assert client_view.get(f"/api/v1/links/{link.slug}/view-data/").status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client_view.session.get("authorized_share_links", {})
        assert client_dl.get(f"/api/v1/links/{link.slug}/download-file/").status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client_dl.session.get("authorized_share_links", {})

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/doc.pdf")
    def test_demoted_admin_document_link_session_is_revoked(
        self, _mock_download_url, user, admin_user, document
    ):
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="DocPassword123!",
            requires_email=True,
            audience_mode=ShareLink.AUDIENCE_ALLOWLIST,
            audience_emails=["allowed@external.com"],
            allow_download=True,
        )
        headers = _bearer_headers(admin_user)
        client_jwt = _establish_manager_cookie_client(link, admin_user)
        client_cookie = _establish_manager_cookie_client(link, admin_user)

        # Admin is demoted to standard member
        admin_user.role = "member"
        admin_user.save(update_fields=["role"])

        assert client_jwt.get(f"/api/v1/links/{link.slug}/view-data/", **headers).status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client_jwt.session.get("authorized_share_links", {})
        assert client_cookie.get(f"/api/v1/links/{link.slug}/download-file/").status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in client_cookie.session.get("authorized_share_links", {})

    def test_legacy_manager_session_without_authorized_user_id_fails_closed(
        self, public_client, user, document
    ):
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="DocPassword123!",
            require_nda=True,
            nda_text="Terms",
            nda_version=1,
            allow_download=True,
        )

        session = public_client.session
        session["authorized_share_links"] = {
            str(link.id): {
                "password_verified": True,
                "email_verified": True,
                "viewer_email": user.email,
                "email_method": "account",
                "nda_accepted_version": link.nda_version,
            }
        }
        session.save()

        resp = public_client.get(f"/api/v1/links/{link.slug}/view-data/")
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert str(link.id) not in public_client.session.get("authorized_share_links", {})

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/board.pdf")
    def test_stale_preview_session_cookie_revoked_after_collaborator_removal(
        self, _mock_download_url, public_client, user, user2, organization
    ):
        _room, membership, _dfolder, ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        preview = PreviewSession.objects.create(
            token="preview-session-tok-123",
            share_link=link,
            user=user2,
            expires_at=timezone.now() + timezone.timedelta(minutes=5),
        )

        # Collaborator uses one-time preview token on download-file (sets preview_link_id in session)
        dl_resp = public_client.get(
            f"/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}&previewToken={preview.token}"
        )
        assert dl_resp.status_code in (status.HTTP_200_OK, status.HTTP_302_FOUND)
        assert public_client.session.get("preview_link_id") == str(link.id)

        # Collaborator is removed; stale preview markers must be cleared and rejected
        membership.delete()
        vs_resp = public_client.post(
            "/api/v1/view-sessions/",
            {"share_link": str(link.id), "viewer_email": user2.email},
            format="json",
        )
        assert vs_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert "preview_link_id" not in public_client.session
        assert "preview_owner_email" not in public_client.session
        assert "preview_user_id" not in public_client.session

    @patch("sharelinks.views.fileserver_client.generate_download_url", return_value="https://files.example/board.pdf")
    def test_active_collaborator_retains_cookie_access_while_member(
        self, _mock_download_url, user, user2, organization
    ):
        _room, _membership, _dfolder, ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        client = _establish_manager_cookie_client(link, user2)

        # Subsequent cookie-only request succeeds while user2 remains an active collaborator
        assert client.get(f"/api/v1/links/{link.slug}/view-data/").status_code == status.HTTP_200_OK
        dl_resp = client.get(
            f"/api/v1/links/{link.slug}/download-file/?dataroom_document_id={ddoc.id}"
        )
        assert dl_resp.status_code in (status.HTTP_200_OK, status.HTTP_302_FOUND)

    def test_revoked_preview_token_is_rejected_and_deleted_on_use(
        self, public_client, user, user2, organization
    ):
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        preview = PreviewSession.objects.create(
            token="unredeemed-preview-tok-456",
            share_link=link,
            user=user2,
            expires_at=timezone.now() + timezone.timedelta(minutes=5),
        )

        membership.delete()

        # Presenting the revoked token on view-data rejects access and deletes the token
        view_resp = public_client.get(f"/api/v1/links/{link.slug}/view-data/?previewToken={preview.token}")
        assert view_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert not PreviewSession.objects.filter(token=preview.token).exists()

        # Even on view-sessions with another revoked token, access is rejected
        preview2 = PreviewSession.objects.create(
            token="unredeemed-preview-tok-789",
            share_link=link,
            user=user2,
            expires_at=timezone.now() + timezone.timedelta(minutes=5),
        )
        vs_resp = public_client.post(
            f"/api/v1/view-sessions/?previewToken={preview2.token}",
            {"share_link": str(link.id), "viewer_email": user2.email},
            format="json",
        )
        assert vs_resp.status_code == status.HTTP_401_UNAUTHORIZED

    def test_removed_collaborator_cannot_use_stale_manager_session_for_nda_acceptance(
        self, user, user2, organization
    ):
        _room, membership, _dfolder, _ddoc, link = _create_protected_dataroom_link(user, user2, organization)
        client = _establish_manager_cookie_client(link, user2)

        # Remove collaborator and bump NDA version
        membership.delete()
        link.nda_version = 2
        link.save(update_fields=["nda_version"])

        nda_resp = client.post(f"/api/v1/links/{link.slug}/accept-nda/", {}, format="json")
        assert nda_resp.status_code == status.HTTP_401_UNAUTHORIZED
        assert nda_resp.data.get("protectionType") == "email"
        assert str(link.id) not in client.session.get("authorized_share_links", {})

    def test_authenticated_non_manager_retains_legitimate_visitor_session(
        self, public_client, user, user2, document
    ):
        link = ShareLink.objects.create(
            document=document,
            created_by=user,
            password="VisitorPassword123!",
            requires_email=True,
            audience_mode=ShareLink.AUDIENCE_ALLOWLIST,
            audience_emails=[user2.email],
        )

        # user2 (not a manager) satisfies gates legitimately as a regular external visitor
        session = public_client.session
        session["authorized_share_links"] = {
            str(link.id): {
                "password_verified": True,
                "email_verified": True,
                "viewer_email": user2.email,
                "email_method": "verified",
                "nda_accepted_version": 0,
            }
        }
        session.save()

        # Authenticated request as user2 does not discard their legitimate visitor authorization
        resp = public_client.get(
            f"/api/v1/links/{link.slug}/view-data/",
            **_bearer_headers(user2),
        )
        assert resp.status_code == status.HTTP_200_OK
