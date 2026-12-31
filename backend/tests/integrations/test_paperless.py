from datetime import timedelta
import hashlib
import socket
from unittest.mock import MagicMock, patch

import httpx
import pytest
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from oauth2_provider.models import AccessToken, Application
from rest_framework import serializers as drf_serializers, status
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from core.authentication import generate_raw_api_key
from core.models import APIKey, Organization, User
from core.ssrf import validate_outbound_url
from documents.models import DocumentVersion, Folder
from filerequests.models import FileRequest, SecurityThreatEvent
from integrations.client import (
    PaperlessClient,
    PaperlessTransientError,
    validate_paperless_base_url,
)
from integrations.models import PaperlessArchiveJob, PaperlessConnection
from integrations.tasks import (
    STALE_IN_FLIGHT_MINUTES,
    archive_submission_to_paperless_task,
    poll_paperless_archive_task,
    sync_paperless_job_status,
)
from sharelinks.models import ExternalSignatureSubmission, ShareLink


@pytest.fixture(autouse=True)
def clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def external_signing_link(document, user):
    return ShareLink.objects.create(
        document=document,
        created_by=user,
        name="External Sign Link",
        enable_external_signing=True,
        requires_email=True,
        requires_email_verification=True,
        allow_download=True,
    )


@pytest.fixture
def accepted_submission(organization, document, external_signing_link, user):
    raw_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    sha256 = hashlib.sha256(raw_pdf).hexdigest()
    sub = ExternalSignatureSubmission.objects.create(
        organization=organization,
        share_link=external_signing_link,
        document=document,
        source_version=document.versions.filter(is_primary=True).first(),
        source_version_number=1,
        signer_email="signer@example.com",
        status=ExternalSignatureSubmission.Status.ACCEPTED,
        storage_key=f"org_{organization.id}/extsig/signed.pdf",
        file_name="Contract_Signed.pdf",
        file_size=len(raw_pdf),
        sha256_hash=sha256,
        reviewed_by=user,
        reviewed_at=timezone.now(),
    )
    sub._raw_pdf = raw_pdf  # test helper attribute
    return sub


@pytest.fixture
def paperless_connection(organization, admin_user):
    return PaperlessConnection.objects.create(
        organization=organization,
        is_enabled=True,
        base_url="https://paperless.example.com",
        api_token="super-secret-paperless-token",
        default_tag_ids=[3, 7],
        updated_by=admin_user,
    )


def _mock_dns_public(hostname, port, *args, **kwargs):
    return [(2, 1, 6, "", ("93.184.216.34", port))]


@pytest.mark.django_db
class TestPaperlessBaseUrlValidation:
    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_accepts_public_domain_and_strips_trailing_slash(self, _m1):
        assert validate_paperless_base_url("https://paperless.example.com/") == "https://paperless.example.com"

    @patch("core.ssrf.socket.getaddrinfo")
    def test_accepts_ipv6_literal(self, m_ssrf_dns):
        m_ssrf_dns.return_value = [(10, 1, 6, "", ("fd7a:115c:a1e0::1", 8000, 0, 0))]
        assert validate_paperless_base_url("http://[fd7a:115c:a1e0::1]:8000/") == "http://[fd7a:115c:a1e0::1]:8000"

    def test_rejects_single_label_container_alias(self):
        with pytest.raises(Exception) as exc:
            validate_paperless_base_url("http://paperless:8000")
        assert "single-label" in str(exc.value).lower()

    def test_rejects_malformed_ipv6_url_as_validation_error(self, admin_user):
        with pytest.raises(drf_serializers.ValidationError):
            validate_paperless_base_url("https://[bad")
        with pytest.raises(drf_serializers.ValidationError):
            validate_outbound_url("https://[bad")

        client = APIClient()
        client.force_authenticate(user=admin_user)

        put_res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {"is_enabled": True, "base_url": "https://[bad", "api_token": "tok"},
            format="json",
        )
        assert put_res.status_code == status.HTTP_400_BAD_REQUEST

        test_res = client.post(
            "/api/v1/admin/integrations/paperless/test/",
            {"base_url": "https://[bad", "api_token": "tok"},
            format="json",
        )
        assert test_res.status_code == status.HTTP_400_BAD_REQUEST

    def test_rejects_loopback_and_cloud_metadata_and_credentials(self):
        for bad_url in (
            "http://127.0.0.1:8000",
            "http://localhost:8000",
            "http://169.254.169.254",
            "https://user:pass@paperless.example.com",
            "https://paperless.example.com?foo=bar",
        ):
            with pytest.raises(Exception):
                validate_paperless_base_url(bad_url)

    @patch("core.ssrf.socket.getaddrinfo", side_effect=socket.gaierror("Temporary failure in name resolution"))
    def test_temporary_dns_failure_is_classified_as_transient_and_keeps_polling(
        self, _m1, user, accepted_submission, paperless_connection
    ):
        client = PaperlessClient("https://paperless.example.com", "secret-token")
        with pytest.raises(PaperlessTransientError):
            client._validated_base_url()

        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.PROCESSING,
            paperless_base_url=paperless_connection.base_url,
            paperless_task_id="dns-retry-task",
        )
        with patch("integrations.tasks.poll_paperless_archive_task.apply_async") as mock_next_poll:
            poll_paperless_archive_task(str(job.id), attempt=1)
        mock_next_poll.assert_called_once()


@pytest.mark.django_db
class TestAdminPaperlessEndpoints:
    def test_unauthenticated_and_non_admin_denied(self, user):
        anon = APIClient()
        assert anon.get("/api/v1/admin/integrations/paperless/").status_code == status.HTTP_401_UNAUTHORIZED

        client = APIClient()
        client.force_authenticate(user=user)
        assert client.get("/api/v1/admin/integrations/paperless/").status_code == status.HTTP_403_FORBIDDEN
        assert client.put("/api/v1/admin/integrations/paperless/", {}).status_code == status.HTTP_403_FORBIDDEN

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_admin_crud_preserves_token_and_never_exposes_it(self, _m1, admin_user, organization):
        client = APIClient()
        client.force_authenticate(user=admin_user)

        # Initial empty state
        res = client.get("/api/v1/admin/integrations/paperless/")
        assert res.status_code == status.HTTP_200_OK
        assert res.data["is_enabled"] is False
        assert res.data["has_token"] is False

        # Save connection
        res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {
                "is_enabled": True,
                "base_url": "https://paperless.example.com/",
                "api_token": "my-secret-token-123",
                "default_tag_ids": [5, 2, 5],
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        assert res.data["is_enabled"] is True
        assert res.data["base_url"] == "https://paperless.example.com"
        assert res.data["has_token"] is True
        assert res.data["default_tag_ids"] == [5, 2]
        assert "api_token" not in res.data
        assert "my-secret-token-123" not in str(res.data)

        # Update without re-sending token preserves existing encrypted token
        res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {
                "is_enabled": True,
                "base_url": "https://paperless.example.com",
                "api_token": "",
                "default_tag_ids": [9],
            },
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        conn = PaperlessConnection.objects.get(organization=organization)
        assert conn.api_token == "my-secret-token-123"
        assert conn.default_tag_ids == [9]

        # User profile exposes paperless_configured=True
        profile = client.get(f"/api/v1/users/{admin_user.id}/")
        assert profile.status_code == status.HTTP_200_OK
        assert profile.data["paperless_configured"] is True

        # Delete clears connection
        del_res = client.delete("/api/v1/admin/integrations/paperless/")
        assert del_res.status_code == status.HTTP_200_OK
        assert del_res.data["has_token"] is False

        profile_after = client.get(f"/api/v1/users/{admin_user.id}/")
        assert profile_after.data["paperless_configured"] is False

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_test_connection_blocks_stored_token_reuse_for_different_url(
        self, _m1, admin_user, paperless_connection
    ):
        client = APIClient()
        client.force_authenticate(user=admin_user)

        res = client.post(
            "/api/v1/admin/integrations/paperless/test/",
            {"base_url": "https://evil.example.com"},
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data["code"] == "paperless_token_required_for_new_url"

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_put_rejects_changing_base_url_without_new_token_even_when_disabled(
        self, _m1, admin_user, paperless_connection
    ):
        client = APIClient()
        client.force_authenticate(user=admin_user)

        for enabled in (True, False):
            res = client.put(
                "/api/v1/admin/integrations/paperless/",
                {
                    "is_enabled": enabled,
                    "base_url": "https://attacker.example.com",
                    "api_token": "",
                },
                format="json",
            )
            assert res.status_code == status.HTTP_400_BAD_REQUEST
            assert "api_token" in res.data

        # Clearing base_url while disabled also wipes stored token so it cannot be reused later
        clear_res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {"is_enabled": False, "base_url": "", "api_token": ""},
            format="json",
        )
        assert clear_res.status_code == status.HTTP_200_OK
        assert clear_res.data["has_token"] is False
        paperless_connection.refresh_from_db()
        assert paperless_connection.api_token == ""

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_partial_put_preserves_omitted_connection_fields(
        self, _m1, admin_user, paperless_connection
    ):
        paperless_connection.last_tested_at = timezone.now()
        paperless_connection.last_test_ok = True
        paperless_connection.save(update_fields=["last_tested_at", "last_test_ok"])

        client = APIClient()
        client.force_authenticate(user=admin_user)

        # Partial PUT omitting base_url and default_tag_ids must not wipe saved settings
        res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {"is_enabled": False},
            format="json",
        )
        assert res.status_code == status.HTTP_200_OK
        assert res.data["is_enabled"] is False
        assert res.data["base_url"] == "https://paperless.example.com"
        assert res.data["has_token"] is True
        assert res.data["default_tag_ids"] == [3, 7]
        assert res.data["last_test_ok"] is True

        paperless_connection.refresh_from_db()
        assert paperless_connection.base_url == "https://paperless.example.com"
        assert paperless_connection.api_token == "super-secret-paperless-token"
        assert paperless_connection.default_tag_ids == [3, 7]

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_test_connection_rejects_redirect(self, _m1, admin_user, paperless_connection):
        client = APIClient()
        client.force_authenticate(user=admin_user)

        redirect_resp = httpx.Response(302, headers={"Location": "https://other.example.com"})
        with patch("integrations.client.httpx.Client.request", return_value=redirect_resp):
            res = client.post("/api/v1/admin/integrations/paperless/test/", {}, format="json")

        assert res.status_code == status.HTTP_200_OK
        assert res.data["ok"] is False
        assert "redirect" in res.data["detail"].lower()

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_updating_credentials_clears_saved_test_status(
        self, _m1, admin_user, paperless_connection
    ):
        tested_at = timezone.now()
        paperless_connection.last_tested_at = tested_at
        paperless_connection.last_test_ok = True
        paperless_connection.last_test_error = ""
        paperless_connection.save(update_fields=["last_tested_at", "last_test_ok", "last_test_error"])

        client = APIClient()
        client.force_authenticate(user=admin_user)

        # Updating non-credential fields preserves saved test result
        res_tags = client.put(
            "/api/v1/admin/integrations/paperless/",
            {
                "is_enabled": True,
                "base_url": paperless_connection.base_url,
                "default_tag_ids": [3, 7],
            },
            format="json",
        )
        assert res_tags.status_code == status.HTTP_200_OK
        assert res_tags.data["last_test_ok"] is True
        assert res_tags.data["last_tested_at"] is not None

        # Changing base_url clears saved test status
        res_url = client.put(
            "/api/v1/admin/integrations/paperless/",
            {
                "is_enabled": True,
                "base_url": "https://paperless-new.example.com",
                "api_token": paperless_connection.api_token,
                "default_tag_ids": [3, 7],
            },
            format="json",
        )
        assert res_url.status_code == status.HTTP_200_OK
        assert res_url.data["last_tested_at"] is None
        assert res_url.data["last_test_ok"] is None
        assert res_url.data["last_test_error"] == ""

        # Rotating api_token also clears saved test status
        paperless_connection.refresh_from_db()
        paperless_connection.last_tested_at = tested_at
        paperless_connection.last_test_ok = False
        paperless_connection.last_test_error = "Invalid token"
        paperless_connection.save(update_fields=["last_tested_at", "last_test_ok", "last_test_error"])

        res_tok = client.put(
            "/api/v1/admin/integrations/paperless/",
            {
                "is_enabled": True,
                "base_url": paperless_connection.base_url,
                "api_token": "rotated-secret-token",
                "default_tag_ids": [3, 7],
            },
            format="json",
        )
        assert res_tok.status_code == status.HTTP_200_OK
        assert res_tok.data["last_tested_at"] is None
        assert res_tok.data["last_test_ok"] is None
        assert res_tok.data["last_test_error"] == ""

    def test_api_key_tier_and_oauth_guards_preserved_on_admin_endpoints(self, admin_user):
        rw_raw, rw_prefix, rw_hash = generate_raw_api_key()
        APIKey.objects.create(
            user=admin_user,
            name="RW Key",
            prefix=rw_prefix,
            hashed_key=rw_hash,
            tier="read_write",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {rw_raw}")
        res = client.put(
            "/api/v1/admin/integrations/paperless/",
            {"is_enabled": False, "base_url": ""},
            format="json",
        )
        assert res.status_code == status.HTTP_403_FORBIDDEN

        fa_raw, fa_prefix, fa_hash = generate_raw_api_key()
        APIKey.objects.create(
            user=admin_user,
            name="FA Key",
            prefix=fa_prefix,
            hashed_key=fa_hash,
            tier="full_access",
        )
        fa_client = APIClient()
        fa_client.credentials(HTTP_AUTHORIZATION=f"Bearer {fa_raw}")
        fa_res = fa_client.put(
            "/api/v1/admin/integrations/paperless/",
            {"is_enabled": False, "base_url": ""},
            format="json",
        )
        assert fa_res.status_code == status.HTTP_200_OK


@pytest.mark.django_db
class TestPaperlessOptionsAndPermissions:
    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_options_proxy_paginates_safely_and_validates_resource(self, _m1, user, paperless_connection):
        client = APIClient()
        client.force_authenticate(user=user)

        # Invalid resource allowlist -> 400
        bad = client.get("/api/v1/integrations/paperless/options/?resource=users")
        assert bad.status_code == status.HTTP_400_BAD_REQUEST

        requested_urls = []

        def fake_request(self_client, method, url, **kwargs):
            requested_urls.append((url, kwargs.get("params")))
            page = (kwargs.get("params") or {}).get("page", 1)
            if "/api/tags/" in url and page == 1:
                return httpx.Response(
                    200,
                    json={
                        "count": 101,
                        "next": "http://169.254.169.254/latest/meta-data/",
                        "results": [{"id": i, "name": f"Tag {i}"} for i in range(1, 101)],
                    },
                )
            if "/api/tags/" in url and page == 2:
                return httpx.Response(
                    200,
                    json={
                        "count": 101,
                        "next": None,
                        "results": [{"id": 101, "name": "Tag 101"}],
                    },
                )
            return httpx.Response(200, json={"count": 1, "next": None, "results": [{"id": 1, "name": "Acme"}]})

        with patch("integrations.client.httpx.Client.request", new=fake_request):
            res = client.get("/api/v1/integrations/paperless/options/?resource=tags")

        assert res.status_code == status.HTTP_200_OK
        assert len(res.data["tags"]) == 101
        assert all(u.startswith("https://paperless.example.com/api/tags/") for u, _ in requested_urls)

    def test_oauth_token_blocked_by_global_scope_permission(self, settings, user, paperless_connection):
        settings.CONESHARE_OAUTH_ENABLED = True
        app = Application.objects.create(
            name="Test MCP",
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            user=user,
        )
        token = AccessToken.objects.create(
            user=user,
            application=app,
            token="oauth-test-token-123",
            expires=timezone.now() + timedelta(hours=1),
            scope="read write",
        )
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.token}")
        res = client.get("/api/v1/integrations/paperless/options/")
        assert res.status_code == status.HTTP_403_FORBIDDEN


@pytest.mark.django_db
class TestSubmissionArchiveEndpointAndTasks:
    def test_non_owner_and_readonly_apikey_rejected(self, user, user2, accepted_submission, paperless_connection):
        other_client = APIClient()
        other_client.force_authenticate(user=user2)
        res = other_client.post(
            f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
            {"title": "Contract"},
            format="json",
        )
        assert res.status_code == status.HTTP_404_NOT_FOUND

        ro_raw, ro_prefix, ro_hash = generate_raw_api_key()
        APIKey.objects.create(
            user=user,
            name="RO Key",
            prefix=ro_prefix,
            hashed_key=ro_hash,
            tier="read_only",
        )
        ro_client = APIClient()
        ro_client.credentials(HTTP_AUTHORIZATION=f"Bearer {ro_raw}")
        res_ro = ro_client.post(
            f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
            {"title": "Contract"},
            format="json",
        )
        assert res_ro.status_code == status.HTTP_403_FORBIDDEN

    def test_non_accepted_submission_rejected(self, user, accepted_submission, paperless_connection):
        accepted_submission.status = ExternalSignatureSubmission.Status.SUBMITTED
        accepted_submission.save(update_fields=["status"])

        client = APIClient()
        client.force_authenticate(user=user)
        res = client.post(
            f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
            {"title": "Draft"},
            format="json",
        )
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert res.data["code"] == "submission_not_accepted"

    def test_archive_enqueue_duplicate_conflict_and_stale_recovery(
        self, user, accepted_submission, paperless_connection
    ):
        client = APIClient()
        client.force_authenticate(user=user)

        with patch("integrations.views.archive_submission_to_paperless_task.delay") as mock_delay:
            res = client.post(
                f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
                {
                    "title": "IT Services Agreement No. 123/2027",
                    "document_date": "2026-12-30",
                    "correspondent_id": 10,
                    "document_type_id": 4,
                    "tag_ids": [3, 7],
                },
                format="json",
            )
        assert res.status_code == status.HTTP_202_ACCEPTED
        assert res.data["status"] == PaperlessArchiveJob.Status.QUEUED
        mock_delay.assert_called_once()

        # Duplicate push while queued -> 409
        dup = client.post(
            f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
            {"title": "Duplicate"},
            format="json",
        )
        assert dup.status_code == status.HTTP_409_CONFLICT
        assert dup.data["code"] == "already_archived_or_in_progress"

        # Age the stuck job beyond 15 minutes -> stale recovery unlocks retry
        stale_time = timezone.now() - timedelta(minutes=STALE_IN_FLIGHT_MINUTES + 1)
        PaperlessArchiveJob.objects.filter(id=res.data["id"]).update(updated_at=stale_time)

        with patch("integrations.views.archive_submission_to_paperless_task.delay") as mock_delay2:
            retry_res = client.post(
                f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
                {"title": "Recovered Retry"},
                format="json",
            )
        assert retry_res.status_code == status.HTTP_202_ACCEPTED
        mock_delay2.assert_called_once()
        old_job = PaperlessArchiveJob.objects.get(id=res.data["id"])
        assert old_job.status == PaperlessArchiveJob.Status.FAILED

    def test_broker_outage_marks_job_failed_and_returns_503(
        self, user, accepted_submission, paperless_connection
    ):
        client = APIClient()
        client.force_authenticate(user=user)
        with patch(
            "integrations.views.archive_submission_to_paperless_task.delay",
            side_effect=ConnectionError("Redis down"),
        ):
            res = client.post(
                f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
                {"title": "Contract"},
                format="json",
            )
        assert res.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert res.data["code"] == "paperless_queue_unavailable"
        job = PaperlessArchiveJob.objects.get(submission=accepted_submission)
        assert job.status == PaperlessArchiveJob.Status.FAILED

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_celery_upload_byte_for_byte_and_poll_success_and_list_embedding(
        self, _m1, user, document, accepted_submission, paperless_connection
    ):
        raw_pdf = accepted_submission._raw_pdf
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.QUEUED,
            paperless_base_url=paperless_connection.base_url,
            source_sha256=accepted_submission.sha256_hash,
            metadata_snapshot={
                "title": "IT Services Agreement",
                "document_date": "2026-12-30",
                "correspondent_id": 11,
                "document_type_id": 22,
                "tag_ids": [3, 7],
            },
        )

        mock_download_resp = MagicMock()
        mock_download_resp.__enter__.return_value = mock_download_resp
        mock_download_resp.raise_for_status.return_value = None
        mock_download_resp.iter_content.return_value = [raw_pdf[:10], raw_pdf[10:]]

        captured_upload = {}

        def fake_post_request(self_client, method, url, **kwargs):
            captured_upload["method"] = method
            captured_upload["url"] = url
            captured_upload["data"] = kwargs.get("data")
            files = kwargs.get("files")
            file_tuple = files[0][1]
            captured_upload["file_name"] = file_tuple[0]
            captured_upload["file_bytes"] = file_tuple[1].read()
            return httpx.Response(200, json="task-uuid-1234")

        with patch("integrations.tasks.fileserver_client.generate_download_url", return_value="http://internal/dl"), \
             patch("integrations.tasks.requests.get", return_value=mock_download_resp), \
             patch("integrations.client.httpx.Client.request", new=fake_post_request), \
             patch("integrations.tasks.poll_paperless_archive_task.apply_async") as mock_poll_sched:
            archive_submission_to_paperless_task(str(job.id))

        assert captured_upload["url"] == "https://paperless.example.com/api/documents/post_document/"
        assert captured_upload["file_bytes"] == raw_pdf
        assert captured_upload["data"]["title"] == "IT Services Agreement"
        assert captured_upload["data"]["created"] == "2026-12-30"
        assert captured_upload["data"]["correspondent"] == "11"
        assert captured_upload["data"]["document_type"] == "22"
        assert captured_upload["data"]["tags"] == ["3", "7"]

        # Verify httpx actually encodes repeated multipart `tags` fields
        built = httpx.Request(
            "POST",
            captured_upload["url"],
            data=captured_upload["data"],
            files=[("document", ("test.pdf", raw_pdf, "application/pdf"))],
        )
        raw_body = built.read()
        assert b'name="tags"\r\n\r\n3\r\n' in raw_body
        assert b'name="tags"\r\n\r\n7\r\n' in raw_body

        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.PROCESSING
        assert job.paperless_task_id == "task-uuid-1234"
        mock_poll_sched.assert_called_once()

        # Poll returns SUCCESS with related_document=42
        poll_resp = httpx.Response(
            200,
            json=[
                {
                    "task_id": "task-uuid-1234",
                    "status": "SUCCESS",
                    "related_document": "42",
                    "result": "Success. New document id 42 created",
                }
            ],
        )
        with patch("integrations.client.httpx.Client.request", return_value=poll_resp):
            poll_paperless_archive_task(str(job.id), attempt=1)

        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.ARCHIVED
        assert job.paperless_document_id == 42
        assert job.archived_at is not None

        # Document external signatures list embeds paperless_archive cleanly
        api_client = APIClient()
        api_client.force_authenticate(user=user)
        list_res = api_client.get(f"/api/v1/documents/{document.id}/external-signatures/")
        assert list_res.status_code == status.HTTP_200_OK
        assert len(list_res.data) == 1
        embedded = list_res.data[0]["paperless_archive"]
        assert embedded["status"] == "archived"
        assert embedded["paperless_document_id"] == 42
        assert embedded["paperless_document_url"] == "https://paperless.example.com/documents/42/details"

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_celery_sha256_mismatch_fails_permanently_without_uploading(
        self, _m1, user, accepted_submission, paperless_connection
    ):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.QUEUED,
            paperless_base_url=paperless_connection.base_url,
            source_sha256=accepted_submission.sha256_hash,
        )

        mock_download_resp = MagicMock()
        mock_download_resp.__enter__.return_value = mock_download_resp
        mock_download_resp.raise_for_status.return_value = None
        mock_download_resp.iter_content.return_value = [b"%PDF-1.4 tampered bytes"]

        with patch("integrations.tasks.fileserver_client.generate_download_url", return_value="http://internal/dl"), \
             patch("integrations.tasks.requests.get", return_value=mock_download_resp), \
             patch("integrations.client.httpx.Client.request") as mock_http:
            archive_submission_to_paperless_task(str(job.id))

        mock_http.assert_not_called()
        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.FAILED
        assert "checksum" in job.error_message.lower()

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_poll_surfaces_paperless_duplicate_failure(self, _m1, user, accepted_submission, paperless_connection):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.PROCESSING,
            paperless_base_url=paperless_connection.base_url,
            paperless_task_id="dup-task-999",
        )
        poll_resp = httpx.Response(
            200,
            json=[
                {
                    "task_id": "dup-task-999",
                    "status": "FAILURE",
                    "related_document": None,
                    "result": "Not consuming Contract_Signed.pdf: It is a duplicate of Contract (#12)",
                }
            ],
        )
        with patch("integrations.client.httpx.Client.request", return_value=poll_resp):
            poll_paperless_archive_task(str(job.id), attempt=1)

        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.FAILED
        assert "duplicate" in job.error_message.lower()

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_poll_supports_paperless_v3_api_v10_task_schema(
        self, _m1, user, accepted_submission, paperless_connection
    ):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.PROCESSING,
            paperless_base_url=paperless_connection.base_url,
            paperless_task_id="644710f1-8833-4ac4-b4bc-ec9b9256a86e",
        )
        v3_resp = httpx.Response(
            200,
            json={
                "count": 1,
                "next": None,
                "previous": None,
                "results": [
                    {
                        "id": 9,
                        "task_id": "644710f1-8833-4ac4-b4bc-ec9b9256a86e",
                        "status": "success",
                        "result_data": {"document_id": 2},
                        "related_document_ids": [2],
                    }
                ],
            },
        )
        with patch("integrations.client.httpx.Client.request", return_value=v3_resp):
            poll_paperless_archive_task(str(job.id), attempt=1)

        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.ARCHIVED
        assert job.paperless_document_id == 2

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_poll_supports_paperless_v3_failed_status_and_result_message(
        self, _m1, user, accepted_submission, paperless_connection
    ):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.PROCESSING,
            paperless_base_url=paperless_connection.base_url,
            paperless_task_id="v3-fail-1",
        )
        v3_fail_resp = httpx.Response(
            200,
            json={
                "count": 1,
                "results": [
                    {
                        "id": 10,
                        "task_id": "v3-fail-1",
                        "status": "failed",
                        "result_data": {"error": "Unsupported PDF structure"},
                        "related_document_ids": [],
                    }
                ],
            },
        )
        with patch("integrations.client.httpx.Client.request", return_value=v3_fail_resp):
            poll_paperless_archive_task(str(job.id), attempt=1)

        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.FAILED
        assert "unsupported pdf structure" in job.error_message.lower()

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_missing_paperless_task_record_fails_after_grace_window_while_active_slow_task_continues(
        self, _m1, user, accepted_submission, paperless_connection
    ):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.PROCESSING,
            paperless_base_url=paperless_connection.base_url,
            paperless_task_id="missing-task-1",
        )

        # Fresh PROCESSING job with absent task record stays PROCESSING (Paperless may not have recorded it yet)
        empty_resp = httpx.Response(200, json={"count": 0, "results": []})
        with patch("integrations.client.httpx.Client.request", return_value=empty_resp):
            synced, should_continue = sync_paperless_job_status(str(job.id))
        assert should_continue is True
        assert synced.status == PaperlessArchiveJob.Status.PROCESSING

        # Backdate past STALE_IN_FLIGHT_MINUTES
        stale_ts = timezone.now() - timedelta(minutes=STALE_IN_FLIGHT_MINUTES + 1)
        PaperlessArchiveJob.objects.filter(id=job.id).update(updated_at=stale_ts)

        # Slow OCR job that still exists in Paperless stays PROCESSING even past 15 minutes
        pending_resp = httpx.Response(
            200,
            json={"count": 1, "results": [{"task_id": "missing-task-1", "status": "PENDING"}]},
        )
        with patch("integrations.client.httpx.Client.request", return_value=pending_resp):
            synced_slow, cont_slow = sync_paperless_job_status(str(job.id))
        assert cont_slow is True
        assert synced_slow.status == PaperlessArchiveJob.Status.PROCESSING

        # Absent task record past STALE_IN_FLIGHT_MINUTES transitions to FAILED to unlock retries
        with patch("integrations.client.httpx.Client.request", return_value=empty_resp):
            synced_stale, cont_stale = sync_paperless_job_status(str(job.id))
        assert cont_stale is False
        assert synced_stale.status == PaperlessArchiveJob.Status.FAILED
        assert "not found" in synced_stale.error_message.lower()

    def test_celery_retries_transient_fileserver_download_url_failure(
        self, user, accepted_submission, paperless_connection
    ):
        job = PaperlessArchiveJob.objects.create(
            organization=accepted_submission.organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.QUEUED,
            paperless_base_url=paperless_connection.base_url,
            source_sha256=accepted_submission.sha256_hash,
        )

        class RetryTriggered(Exception):
            pass

        with patch(
            "integrations.tasks.fileserver_client.generate_download_url",
            side_effect=APIException("File server is unavailable: timeout"),
        ), patch.object(
            archive_submission_to_paperless_task,
            "retry",
            side_effect=RetryTriggered,
        ) as mock_retry:
            with pytest.raises(RetryTriggered):
                archive_submission_to_paperless_task(str(job.id))

        mock_retry.assert_called_once()
        job.refresh_from_db()
        assert job.status == PaperlessArchiveJob.Status.QUEUED
        assert "unavailable" in job.error_message.lower()


@pytest.mark.django_db
class TestDocumentVersionPaperlessArchiving:
    def test_document_archive_permissions_and_guards(self, user, user2, organization, document, paperless_connection):
        primary_ver = document.versions.filter(is_primary=True).first()
        primary_ver.original_storage_key = f"org_{organization.id}/docs/contract_v1.pdf"
        primary_ver.content_type = "application/pdf"
        primary_ver.save(update_fields=["original_storage_key", "content_type"])

        # Another user cannot archive someone else's personal document
        other_client = APIClient()
        other_client.force_authenticate(user=user2)
        res_other = other_client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Stolen"},
            format="json",
        )
        assert res_other.status_code == status.HTTP_404_NOT_FOUND

        # Non-ready document rejected
        document.status = "processing"
        document.save(update_fields=["status"])
        owner_client = APIClient()
        owner_client.force_authenticate(user=user)
        res_not_ready = owner_client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Not Ready"},
            format="json",
        )
        assert res_not_ready.status_code == status.HTTP_400_BAD_REQUEST
        assert res_not_ready.data["code"] == "document_not_ready"

        # Restore ready, add unresolved SecurityThreatEvent -> blocked
        document.status = "ready"
        document.save(update_fields=["status"])
        folder = document.folder or organization.folders.first()
        if folder is None:
            folder = Folder.objects.create(name="Intake", organization=organization, created_by=user)
        file_req = FileRequest.objects.create(folder=folder, created_by=user, name="Intake")
        SecurityThreatEvent.objects.create(
            organization=organization,
            owner_user=user,
            file_request=file_req,
            event_type=SecurityThreatEvent.EventType.MALWARE_DETECTED,
            severity=SecurityThreatEvent.Severity.HIGH,
            status=SecurityThreatEvent.Status.NEW,
            storage_key=primary_ver.original_storage_key,
        )
        res_blocked = owner_client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Malicious"},
            format="json",
        )
        assert res_blocked.status_code == status.HTTP_400_BAD_REQUEST
        assert res_blocked.data["code"] == "document_blocked_security_scan"

    @patch("core.ssrf.socket.getaddrinfo", side_effect=_mock_dns_public)
    def test_document_version_archive_full_flow_and_new_version_unlock(
        self, _m1, user, organization, document, paperless_connection
    ):
        v1 = document.versions.filter(is_primary=True).first()
        v1.original_storage_key = f"org_{organization.id}/docs/contract_v1.pdf"
        v1.content_type = "application/pdf"
        v1.save(update_fields=["original_storage_key", "content_type"])

        client = APIClient()
        client.force_authenticate(user=user)

        with patch("integrations.views.archive_submission_to_paperless_task.delay") as mock_delay:
            res = client.post(
                f"/api/v1/documents/{document.id}/archive/paperless/",
                {
                    "title": "Countersigned Contract Final",
                    "document_date": "2026-12-30",
                    "correspondent_id": 5,
                    "document_type_id": 2,
                    "tag_ids": [3, 7],
                },
                format="json",
            )
        assert res.status_code == status.HTTP_202_ACCEPTED
        job_id = res.data["id"]
        mock_delay.assert_called_once_with(job_id)

        # Duplicate archive for the same version -> 409
        dup = client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Dup"},
            format="json",
        )
        assert dup.status_code == status.HTTP_409_CONFLICT

        # Run Celery upload + poll -> archived #77
        raw_bytes = b"%PDF-1.7\ncountersigned-final-binary\n%%EOF\n"
        mock_dl = MagicMock()
        mock_dl.__enter__.return_value = mock_dl
        mock_dl.raise_for_status.return_value = None
        mock_dl.iter_content.return_value = [raw_bytes]

        captured = {}

        def fake_upload(self_client, method, url, **kwargs):
            captured["url"] = url
            captured["data"] = kwargs.get("data")
            captured["bytes"] = kwargs.get("files")[0][1][1].read()
            return httpx.Response(200, json="doc-task-77")

        with patch("integrations.tasks.fileserver_client.generate_download_url", return_value="http://internal/dl"), \
             patch("integrations.tasks.requests.get", return_value=mock_dl), \
             patch("integrations.client.httpx.Client.request", new=fake_upload), \
             patch("integrations.tasks.poll_paperless_archive_task.apply_async"):
            archive_submission_to_paperless_task(job_id)

        assert captured["bytes"] == raw_bytes
        assert captured["data"]["title"] == "Countersigned Contract Final"

        poll_resp = httpx.Response(
            200,
            json={"count": 1, "results": [{"task_id": "doc-task-77", "status": "success", "related_document_ids": [77]}]},
        )
        with patch("integrations.client.httpx.Client.request", return_value=poll_resp):
            poll_paperless_archive_task(job_id, attempt=1)

        # Document detail endpoint embeds paperless_archive for v1
        doc_res = client.get(f"/api/v1/documents/{document.id}/")
        assert doc_res.status_code == status.HTTP_200_OK
        assert doc_res.data["paperless_archive"]["status"] == "archived"
        assert doc_res.data["paperless_archive"]["paperless_document_id"] == 77
        assert doc_res.data["paperless_archive"]["paperless_document_url"] == "https://paperless.example.com/documents/77/details"

        # Uploading a new primary version (v2) allows archiving v2 independently
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])
        DocumentVersion.objects.create(
            document=document,
            version_number=2,
            is_primary=True,
            original_storage_key=f"org_{organization.id}/docs/contract_v2.pdf",
            content_type="application/pdf",
        )
        doc_v2 = client.get(f"/api/v1/documents/{document.id}/")
        assert doc_v2.data["paperless_archive"] is None

        with patch("integrations.views.archive_submission_to_paperless_task.delay") as mock_delay_v2:
            res_v2 = client.post(
                f"/api/v1/documents/{document.id}/archive/paperless/",
                {"title": "Countersigned Contract v2"},
                format="json",
            )
        assert res_v2.status_code == status.HTTP_202_ACCEPTED
        mock_delay_v2.assert_called_once()

    def test_document_archive_rejects_unsupported_file_types_and_allows_txt(
        self, user, organization, document, paperless_connection
    ):
        ver = document.versions.filter(is_primary=True).first()
        ver.original_storage_key = f"org_{organization.id}/docs/demo.mp4"
        ver.type = "video"
        ver.content_type = "video/mp4"
        ver.save(update_fields=["original_storage_key", "type", "content_type"])
        document.type = "video"
        document.name = "demo.mp4"
        document.content_type = "video/mp4"
        document.save(update_fields=["type", "name", "content_type"])

        client = APIClient()
        client.force_authenticate(user=user)
        res_video = client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Demo Video"},
            format="json",
        )
        assert res_video.status_code == status.HTTP_400_BAD_REQUEST
        assert res_video.data["code"] == "unsupported_file_type"

        # Generic .zip archive also rejected
        ver.type = "file"
        ver.content_type = "application/zip"
        ver.save(update_fields=["type", "content_type"])
        document.type = "file"
        document.name = "bundle.zip"
        document.content_type = "application/zip"
        document.save(update_fields=["type", "name", "content_type"])
        res_zip = client.post(
            f"/api/v1/documents/{document.id}/archive/paperless/",
            {"title": "Bundle"},
            format="json",
        )
        assert res_zip.status_code == status.HTTP_400_BAD_REQUEST
        assert res_zip.data["code"] == "unsupported_file_type"

        # Plain text (.txt) is allowed
        ver.type = "file"
        ver.content_type = "text/plain"
        ver.save(update_fields=["type", "content_type"])
        document.name = "notes.txt"
        document.content_type = "text/plain"
        document.save(update_fields=["name", "content_type"])
        with patch("integrations.views.archive_submission_to_paperless_task.delay") as mock_delay:
            res_txt = client.post(
                f"/api/v1/documents/{document.id}/archive/paperless/",
                {"title": "Notes"},
                format="json",
            )
        assert res_txt.status_code == status.HTTP_202_ACCEPTED
        mock_delay.assert_called_once()

    def test_paperless_archive_omitted_from_list_and_folder_contents_with_no_archive_queries(
        self, user, organization, document, paperless_connection
    ):
        v1 = document.versions.filter(is_primary=True).first()
        PaperlessArchiveJob.objects.create(
            organization=organization,
            document_version=v1,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.ARCHIVED,
            paperless_base_url=paperless_connection.base_url,
            paperless_document_id=88,
        )

        client = APIClient()
        client.force_authenticate(user=user)

        # Detail endpoint includes paperless_archive
        detail_res = client.get(f"/api/v1/documents/{document.id}/")
        assert detail_res.status_code == status.HTTP_200_OK
        assert detail_res.data["paperless_archive"]["paperless_document_id"] == 88

        # Document list endpoint omits paperless_archive and never queries Paperless tables
        with CaptureQueriesContext(connection) as list_queries:
            list_res = client.get("/api/v1/documents/")
        assert list_res.status_code == status.HTTP_200_OK
        items = list_res.data["results"] if isinstance(list_res.data, dict) else list_res.data
        assert len(items) >= 1
        assert "paperless_archive" not in items[0]
        assert not any("integrations_paperless" in q["sql"] for q in list_queries)

        # Folder contents endpoint omits paperless_archive and never queries Paperless tables
        with CaptureQueriesContext(connection) as folder_queries:
            folder_res = client.get("/api/v1/folders/")
        assert folder_res.status_code == status.HTTP_200_OK
        folder_docs = folder_res.data["documents"]
        assert len(folder_docs) >= 1
        assert "paperless_archive" not in folder_docs[0]
        assert not any("integrations_paperless" in q["sql"] for q in folder_queries)

    def test_archived_links_preserve_original_server_and_omit_link_when_unknown(
        self, user, organization, document, accepted_submission, paperless_connection
    ):
        paperless_connection.base_url = "https://paperless-a.example.com"
        paperless_connection.save(update_fields=["base_url"])

        v1 = document.versions.filter(is_primary=True).first()
        v1.original_storage_key = f"org_{organization.id}/docs/server_a.pdf"
        v1.content_type = "application/pdf"
        v1.save(update_fields=["original_storage_key", "content_type"])

        client = APIClient()
        client.force_authenticate(user=user)

        # Archive both a document version and an accepted submission to server A
        with patch("integrations.views.archive_submission_to_paperless_task.delay"):
            doc_post = client.post(
                f"/api/v1/documents/{document.id}/archive/paperless/",
                {"title": "Server A Doc"},
                format="json",
            )
            sub_post = client.post(
                f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/",
                {"title": "Server A Sub"},
                format="json",
            )
        assert doc_post.status_code == status.HTTP_202_ACCEPTED
        assert sub_post.status_code == status.HTTP_202_ACCEPTED

        doc_job = PaperlessArchiveJob.objects.get(id=doc_post.data["id"])
        doc_job.status = PaperlessArchiveJob.Status.ARCHIVED
        doc_job.paperless_document_id = 77
        doc_job.save(update_fields=["status", "paperless_document_id"])

        sub_job = PaperlessArchiveJob.objects.get(id=sub_post.data["id"])
        sub_job.status = PaperlessArchiveJob.Status.ARCHIVED
        sub_job.paperless_document_id = 42
        sub_job.save(update_fields=["status", "paperless_document_id"])

        # Admin switches organization connection to a different Paperless server B
        paperless_connection.base_url = "https://paperless-b.example.com"
        paperless_connection.save(update_fields=["base_url"])

        # Document detail & archive endpoints must keep server A's URL, never combine with server B
        doc_detail = client.get(f"/api/v1/documents/{document.id}/")
        assert doc_detail.status_code == status.HTTP_200_OK
        assert doc_detail.data["paperless_archive"]["paperless_document_url"] == "https://paperless-a.example.com/documents/77/details"

        doc_status = client.get(f"/api/v1/documents/{document.id}/archive/paperless/")
        assert doc_status.status_code == status.HTTP_200_OK
        assert doc_status.data["paperless_document_url"] == "https://paperless-a.example.com/documents/77/details"

        # External signatures list & archive endpoints must also keep server A's URL
        sig_list = client.get(f"/api/v1/documents/{document.id}/external-signatures/")
        assert sig_list.status_code == status.HTTP_200_OK
        assert sig_list.data[0]["paperless_archive"]["paperless_document_url"] == "https://paperless-a.example.com/documents/42/details"

        sub_status = client.get(f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/")
        assert sub_status.status_code == status.HTTP_200_OK
        assert sub_status.data["paperless_document_url"] == "https://paperless-a.example.com/documents/42/details"

        # Creating or saving a job with blank or non-http(s) paperless_base_url fails fast at the model layer
        for bad_url in ("", "   ", "javascript:alert(1)", "paperless.example.com"):
            with pytest.raises(ValueError, match="paperless_base_url"):
                PaperlessArchiveJob.objects.create(
                    organization=organization,
                    document_version=v1,
                    triggered_by=user,
                    status=PaperlessArchiveJob.Status.FAILED,
                    paperless_base_url=bad_url,
                )

        # Trailing slashes and surrounding whitespace are normalized on save
        normalized_job = PaperlessArchiveJob.objects.create(
            organization=organization,
            document_version=v1,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.FAILED,
            paperless_base_url="  https://paperless-norm.example.com///  ",
        )
        assert normalized_job.paperless_base_url == "https://paperless-norm.example.com"
        normalized_job.delete()

        # If a legacy row has an unknown destination (blank paperless_base_url), do not borrow the current connection
        PaperlessArchiveJob.objects.filter(id=doc_job.id).update(paperless_base_url="")
        PaperlessArchiveJob.objects.filter(id=sub_job.id).update(paperless_base_url="")

        assert client.get(f"/api/v1/documents/{document.id}/").data["paperless_archive"]["paperless_document_url"] is None
        assert client.get(f"/api/v1/documents/{document.id}/archive/paperless/").data["paperless_document_url"] is None
        assert client.get(f"/api/v1/documents/{document.id}/external-signatures/").data[0]["paperless_archive"]["paperless_document_url"] is None
        assert client.get(f"/api/v1/external-signatures/{accepted_submission.id}/archive/paperless/").data["paperless_document_url"] is None

        # A processing job recorded against server A must not poll server B after the connection changes
        # and must transition to FAILED so retries against server B are unlocked.
        sub_job.status = PaperlessArchiveJob.Status.PROCESSING
        sub_job.paperless_task_id = "server-a-task-1"
        sub_job.paperless_base_url = "https://paperless-a.example.com"
        sub_job.save(update_fields=["status", "paperless_task_id", "paperless_base_url"])

        with patch("integrations.client.PaperlessClient.get_task_status") as mock_poll:
            synced_sub, should_continue = sync_paperless_job_status(str(sub_job.id))
        assert should_continue is False
        mock_poll.assert_not_called()
        assert synced_sub.status == PaperlessArchiveJob.Status.FAILED
        assert "previous server" in synced_sub.error_message.lower()

        # A queued job created for server A must not be silently retargeted to server B with A's metadata IDs
        queued_a = PaperlessArchiveJob.objects.create(
            organization=organization,
            submission=accepted_submission,
            triggered_by=user,
            status=PaperlessArchiveJob.Status.QUEUED,
            paperless_base_url="https://paperless-a.example.com",
            metadata_snapshot={"title": "Server A Queued", "tag_ids": [99]},
        )
        with patch("integrations.tasks.fileserver_client.generate_download_url") as mock_dl_url, \
             patch("integrations.client.httpx.Client.request") as mock_http:
            archive_submission_to_paperless_task(str(queued_a.id))
        mock_dl_url.assert_not_called()
        mock_http.assert_not_called()
        queued_a.refresh_from_db()
        assert queued_a.status == PaperlessArchiveJob.Status.FAILED
        assert queued_a.paperless_base_url == "https://paperless-a.example.com"
        assert "server changed" in queued_a.error_message.lower()
