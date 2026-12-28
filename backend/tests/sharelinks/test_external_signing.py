import hashlib
import smtplib
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core import mail
from django.db.models.query import QuerySet
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from automations.models import AutomationDelivery, AutomationDestination, AutomationRule
from automations.serializers import AutomationRuleSerializer
from automations.tasks import deliver_automation_delivery_task
from core.models import Organization, User
from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument
from documents.malware_scan import MalwareDetectedError, MalwareScannerUnavailableError
from documents.models import Document, DocumentVersion, Folder
from documents.services import delete_document_and_files, delete_folder_and_contents
from sharelinks.external_signing_views import _inspect_stored_signed_pdf
from sharelinks.models import ExternalSignatureSubmission, ShareLink, Viewer
from sharelinks.tasks import (
    send_external_signature_accepted_email_task,
    send_external_signature_correction_email_task,
    send_external_signature_submitted_email_task,
)


SAMPLE_SIGNED_PDF_BYTES = (
    b"%PDF-1.7\n"
    b"%QES-MOLDSIGN-BINARY-PAYLOAD\x00\x01\x02\xff\xfe\xfd\n"
    b"1 0 obj << /Type /Catalog >> endobj\n"
    b"%%EOF\n"
)


@pytest.fixture(autouse=True)
def _disable_malware_scan_by_default(settings):
    settings.MALWARE_SCAN_ENABLED = False


def _mock_stream_response(payload: bytes):
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.iter_content.return_value = [payload[:16], payload[16:]]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _create_pdf_document(user, name="MSA Contract.pdf"):
    doc = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name=name,
        type="pdf",
        content_type="application/pdf",
        file_size=1024,
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=doc,
        version_number=1,
        is_primary=True,
        original_storage_key=f"{user.organization_id}/orig/{doc.id}_v1.pdf",
        storage_key=f"{user.organization_id}/orig/{doc.id}_v1.pdf",
        file_size=1024,
        content_type="application/pdf",
    )
    return doc, version


def _authorize_signer_session(client: APIClient, link: ShareLink, email: str, method: str = "verified"):
    session = client.session
    session["authorized_share_links"] = {
        str(link.id): {
            "email_verified": True,
            "viewer_email": email,
            "email_method": method,
        }
    }
    session.save()


@pytest.mark.django_db
class TestExternalSigningConfiguration:
    def test_rejects_dataroom_and_non_pdf_links(self, api_client, user):
        room = Dataroom.objects.create(
            organization=user.organization,
            created_by=user,
            name="Deal Room",
        )
        resp_room = api_client.post(
            "/api/v1/share-links/",
            {"dataroom": str(room.id), "name": "Room Link", "enable_external_signing": True},
            format="json",
        )
        assert resp_room.status_code == status.HTTP_400_BAD_REQUEST
        assert "enable_external_signing" in resp_room.data

        img_doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="diagram.png",
            type="image",
            content_type="image/png",
        )
        resp_img = api_client.post(
            "/api/v1/share-links/",
            {"document": str(img_doc.id), "name": "Img Link", "enable_external_signing": True},
            format="json",
        )
        assert resp_img.status_code == status.HTTP_400_BAD_REQUEST
        assert "enable_external_signing" in resp_img.data

    def test_forces_policy_fields_on_create_and_patch(self, api_client, user):
        doc, _ = _create_pdf_document(user)

        # Create with conflicting flags: watermark=True, allow_download=False, requires_email=False
        resp = api_client.post(
            "/api/v1/share-links/",
            {
                "document": str(doc.id),
                "name": "Sign Link",
                "enable_external_signing": True,
                "enable_watermark": True,
                "allow_download": False,
                "requires_email": False,
                "requires_email_verification": False,
            },
            format="json",
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert resp.data["enable_external_signing"] is True
        assert resp.data["requires_email"] is True
        assert resp.data["requires_email_verification"] is True
        assert resp.data["allow_download"] is True
        assert resp.data["enable_watermark"] is False

        # Transition an existing watermarked review link to external signing via PATCH
        review_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Review Link",
            enable_watermark=True,
            watermark_text="CONFIDENTIAL",
            allow_download=False,
            requires_email=False,
            requires_email_verification=False,
        )
        patch_resp = api_client.patch(
            f"/api/v1/share-links/{review_link.id}/",
            {"enable_external_signing": True},
            format="json",
        )
        assert patch_resp.status_code == status.HTTP_200_OK
        assert patch_resp.data["enable_external_signing"] is True
        assert patch_resp.data["requires_email"] is True
        assert patch_resp.data["requires_email_verification"] is True
        assert patch_resp.data["allow_download"] is True
        assert patch_resp.data["enable_watermark"] is False


@pytest.mark.django_db
class TestExternalSigningEndToEndAndSecurity:
    def _create_signing_link(self, user, doc=None):
        if doc is None:
            doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Contract Sign Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        return doc, link

    def test_upload_preserves_bytes_and_sha256_and_downloads_as_attachment(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        doc, link = self._create_signing_link(user)
        signer_client = APIClient()
        _authorize_signer_session(signer_client, link, "Signer@Example.com")

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/upload/1") as mock_up,
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/download/1") as mock_dl,
            patch("sharelinks.external_signing_views.fileserver_client.generate_preview_url") as mock_preview,
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay") as mock_auto,
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay") as mock_email,
        ):
            req_resp = signer_client.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "MSA_signed.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            assert req_resp.status_code == status.HTTP_200_OK
            storage_key = req_resp.data["storage_key"]
            assert storage_key.startswith(f"{user.organization_id}/external_signatures/")
            assert storage_key.endswith(".pdf")
            key_parts = storage_key.split("/")
            assert len(key_parts) == 5
            assert len(key_parts[2]) == 2 and len(key_parts[3]) == 2
            mock_up.assert_called_once_with(
                storage_key,
                is_internal=False,
                max_size_bytes=len(SAMPLE_SIGNED_PDF_BYTES),
            )

            with django_capture_on_commit_callbacks(execute=True):
                fin_resp = signer_client.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": storage_key, "file_name": "MSA_signed.pdf"},
                    format="json",
                )

            assert fin_resp.status_code == status.HTTP_201_CREATED
            sub = ExternalSignatureSubmission.objects.get(id=fin_resp.data["id"])
            assert sub.signer_email == "signer@example.com"
            assert sub.file_size == len(SAMPLE_SIGNED_PDF_BYTES)
            assert sub.sha256_hash == hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest()
            assert sub.source_version_number == 1
            assert sub.status == ExternalSignatureSubmission.Status.SUBMITTED
            mock_auto.assert_called_once()
            assert mock_auto.call_args[0][0] == "document_signature_submitted"
            mock_email.assert_called_once_with(
                str(sub.id),
                expected_submitted_at=sub.submitted_at.isoformat(),
            )

            # Owner downloads signed PDF: must use generate_download_url (attachment), never preview
            dl_resp = api_client.get(f"/api/v1/external-signatures/{sub.id}/download/")
            assert dl_resp.status_code == status.HTTP_200_OK
            assert dl_resp.data["download_url"] == "http://files/download/1"
            mock_dl.assert_called_with(storage_key, is_internal=False, filename="MSA_signed.pdf")
            mock_preview.assert_not_called()

    def test_filename_with_percent_character_passes_upload_and_finalize_preserving_display_name(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        doc, link = self._create_signing_link(user)
        signer_client = APIClient()
        _authorize_signer_session(signer_client, link, "signer@example.com")
        display_name = "100% signed.pdf"

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up/pct"),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl/pct") as mock_dl,
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay"),
        ):
            req_resp = signer_client.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": display_name, "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            assert req_resp.status_code == status.HTTP_200_OK
            storage_key = req_resp.data["storage_key"]
            assert "%" not in storage_key
            assert storage_key.startswith(f"{user.organization_id}/external_signatures/")
            assert storage_key.endswith(".pdf")

            with django_capture_on_commit_callbacks(execute=True):
                fin_resp = signer_client.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": storage_key, "file_name": display_name},
                    format="json",
                )
            assert fin_resp.status_code == status.HTTP_201_CREATED
            sub = ExternalSignatureSubmission.objects.get(id=fin_resp.data["id"])
            assert sub.file_name == display_name

            dl_resp = api_client.get(f"/api/v1/external-signatures/{sub.id}/download/")
            assert dl_resp.status_code == status.HTTP_200_OK
            mock_dl.assert_called_with(storage_key, is_internal=False, filename=display_name)

    def test_session_binding_prevents_cross_signer_hijack_and_replay(self, user):
        doc, link = self._create_signing_link(user)
        signer_a = APIClient()
        signer_b = APIClient()
        _authorize_signer_session(signer_a, link, "alice@example.com")
        _authorize_signer_session(signer_b, link, "bob@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/upload"):
            resp_a = signer_a.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "alice.pdf", "file_size": 100},
                format="json",
            )
            assert resp_a.status_code == status.HTTP_200_OK
            key_a = resp_a.data["storage_key"]

            resp_b = signer_b.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "bob.pdf", "file_size": 100},
                format="json",
            )
            assert resp_b.status_code == status.HTTP_200_OK

        # Signer B attempts to finalize Signer A's storage_key -> 403
        hijack_resp = signer_b.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
            {"storage_key": key_a, "file_name": "alice.pdf"},
            format="json",
        )
        assert hijack_resp.status_code == status.HTTP_403_FORBIDDEN

        # Signer A finalizes once successfully, then replays -> 400 (pending consumed)
        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
        ):
            ok_resp = signer_a.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": key_a, "file_name": "alice.pdf"},
                format="json",
            )
            assert ok_resp.status_code == status.HTTP_201_CREATED

            replay_resp = signer_a.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": key_a, "file_name": "alice.pdf"},
                format="json",
            )
            assert replay_resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_unverified_and_unauthenticated_signers_rejected(self, user):
        _, link = self._create_signing_link(user)
        anon_client = APIClient()
        resp = anon_client.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "x.pdf", "file_size": 100},
            format="json",
        )
        assert resp.status_code == status.HTTP_401_UNAUTHORIZED

        self_reported_client = APIClient()
        _authorize_signer_session(self_reported_client, link, "unverified@example.com", method="self_reported")
        resp2 = self_reported_client.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "x.pdf", "file_size": 100},
            format="json",
        )
        assert resp2.status_code in (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)

    def test_rejects_non_pdf_bytes_and_oversized_actual_file_and_cleans_up(self, user):
        _, link = self._create_signing_link(user)
        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            req1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "fake.pdf", "file_size": 50},
                format="json",
            )
            key1 = req1.data["storage_key"]

            with patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(b"NOT A PDF FILE")):
                fin1 = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": key1, "file_name": "fake.pdf"},
                    format="json",
                )
            assert fin1.status_code == status.HTTP_400_BAD_REQUEST
            mock_del.assert_called_with(key1, user.organization_id)

            # Client lies about small file_size, but stored object exceeds MAX_UPLOAD_FILE_SIZE_MB
            req2 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "big.pdf", "file_size": 50},
                format="json",
            )
            key2 = req2.data["storage_key"]
            with (
                patch("sharelinks.external_signing_views.get_dynamic_setting", return_value=0),
                patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            ):
                fin2 = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": key2, "file_name": "big.pdf"},
                    format="json",
                )
            assert fin2.status_code == status.HTTP_400_BAD_REQUEST
            mock_del.assert_called_with(key2, user.organization_id)

    def test_malware_scan_blocks_and_cleans_up_on_detected_and_unavailable(self, user):
        _, link = self._create_signing_link(user)
        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            req1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "virus.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            key1 = req1.data["storage_key"]
            with patch("sharelinks.external_signing_views.scan_storage_key_or_raise", side_effect=MalwareDetectedError("EICAR")):
                fin1 = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": key1, "file_name": "virus.pdf"},
                    format="json",
                )
            assert fin1.status_code == status.HTTP_400_BAD_REQUEST
            mock_del.assert_called_with(key1, user.organization_id)

            req2 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "unscanned.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            key2 = req2.data["storage_key"]
            with patch("sharelinks.external_signing_views.scan_storage_key_or_raise", side_effect=MalwareScannerUnavailableError("down")):
                fin2 = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": key2, "file_name": "unscanned.pdf"},
                    format="json",
                )
            assert fin2.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
            mock_del.assert_called_with(key2, user.organization_id)


@pytest.mark.django_db
class TestExternalSigningPermissionsStateAndLifecycle:
    def _setup_submission(self, user, status_val=ExternalSignatureSubmission.Status.SUBMITTED):
        doc, v1 = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Exec Agreement Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        sub = ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=link,
            document=doc,
            source_version=v1,
            source_version_number=1,
            share_link_name=link.name,
            signer_email="counterparty@example.com",
            status=status_val,
            storage_key=f"{user.organization_id}/external_signatures/{doc.id}/sub1/signed.pdf",
            file_name="signed.pdf",
            file_size=len(SAMPLE_SIGNED_PDF_BYTES),
            sha256_hash=hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest(),
        )
        return doc, v1, link, sub

    def test_owner_endpoints_enforce_unified_pii_permissions(self, api_client, user):
        doc, _, _, sub = self._setup_submission(user)

        # Unauthenticated -> 401 on all 4 endpoints
        anon = APIClient()
        assert anon.get(f"/api/v1/documents/{doc.id}/external-signatures/").status_code == status.HTTP_401_UNAUTHORIZED
        assert anon.get(f"/api/v1/external-signatures/{sub.id}/download/").status_code == status.HTTP_401_UNAUTHORIZED
        assert anon.post(f"/api/v1/external-signatures/{sub.id}/accept/").status_code == status.HTTP_401_UNAUTHORIZED
        assert anon.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/", {"review_note": "Fix"}
        ).status_code == status.HTTP_401_UNAUTHORIZED

        # Same-org Dataroom collaborator (NOT doc owner, NOT link creator, NOT admin) -> 403 on all 4 endpoints
        collab = User.objects.create_user(
            username="collab@example.com",
            email="collab@example.com",
            password="password123",
            organization=user.organization,
            role="member",
        )
        room = Dataroom.objects.create(organization=user.organization, created_by=user, name="Shared Room")
        DataroomDocument.objects.create(dataroom=room, document=doc)
        DataroomCollaborator.objects.create(dataroom=room, user=collab)
        collab_client = APIClient()
        collab_client.force_authenticate(user=collab)

        assert collab_client.get(f"/api/v1/documents/{doc.id}/external-signatures/").status_code == status.HTTP_404_NOT_FOUND
        assert collab_client.get(f"/api/v1/external-signatures/{sub.id}/download/").status_code == status.HTTP_403_FORBIDDEN
        assert collab_client.post(f"/api/v1/external-signatures/{sub.id}/accept/").status_code == status.HTTP_403_FORBIDDEN
        assert collab_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/", {"review_note": "Fix"}
        ).status_code == status.HTTP_403_FORBIDDEN

        # Cross-organization user -> 404 / 403
        other_org = Organization.objects.create(name="Other Org")
        Folder.objects.create(organization=other_org, name="__root__", parent=None, folder_type=Folder.FOLDER_TYPE_ROOT)
        other_user = User.objects.create_user(
            username="other@otherorg.com",
            email="other@otherorg.com",
            password="password123",
            organization=other_org,
            role="admin",
        )
        other_client = APIClient()
        other_client.force_authenticate(user=other_user)
        assert other_client.get(f"/api/v1/documents/{doc.id}/external-signatures/").status_code == status.HTTP_404_NOT_FOUND
        assert other_client.get(f"/api/v1/external-signatures/{sub.id}/download/").status_code == status.HTTP_403_FORBIDDEN

        # Same-org admin -> 200
        admin_user = User.objects.create_user(
            username="orgadmin@example.com",
            email="orgadmin@example.com",
            password="password123",
            organization=user.organization,
            role="admin",
        )
        admin_client = APIClient()
        admin_client.force_authenticate(user=admin_user)
        list_resp = admin_client.get(f"/api/v1/documents/{doc.id}/external-signatures/")
        assert list_resp.status_code == status.HTTP_200_OK
        assert len(list_resp.data) == 1
        assert list_resp.data[0]["signer_email"] == "counterparty@example.com"

    def test_accept_and_correction_state_machine_and_reupload_replaces_old_file(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        doc, _, link, sub = self._setup_submission(user)

        # Request correction without review_note -> 400
        bad_corr = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "   ", "expected_sha256": sub.sha256_hash},
            format="json",
        )
        assert bad_corr.status_code == status.HTTP_400_BAD_REQUEST

        # Request correction with review_note -> 200 + signer email
        with (
            patch("sharelinks.external_signing_views.send_external_signature_correction_email_task.delay") as mock_corr_email,
            django_capture_on_commit_callbacks(execute=True),
        ):
            corr_resp = api_client.post(
                f"/api/v1/external-signatures/{sub.id}/request-correction/",
                {"review_note": "Please sign page 4 as well.", "expected_sha256": sub.sha256_hash},
                format="json",
            )
        assert corr_resp.status_code == status.HTTP_200_OK
        assert corr_resp.data["status"] == "correction_requested"
        assert corr_resp.data["review_note"] == "Please sign page 4 as well."
        sub.refresh_from_db()
        mock_corr_email.assert_called_once_with(
            str(sub.id),
            expected_reviewed_at=sub.reviewed_at.isoformat(),
        )

        # Cannot accept while in correction_requested -> 400
        assert api_client.post(
            f"/api/v1/external-signatures/{sub.id}/accept/",
            {"expected_sha256": sub.sha256_hash},
            format="json",
        ).status_code == status.HTTP_400_BAD_REQUEST

        # Signer re-uploads corrected PDF -> replaces existing row in place and deletes old physical file
        old_key = sub.storage_key
        signer = APIClient()
        _authorize_signer_session(signer, link, "COUNTERPARTY@example.com")
        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up2"),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl2"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay"),
        ):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "signed_v2.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            new_key = req_resp.data["storage_key"]
            with django_capture_on_commit_callbacks(execute=True):
                fin_resp = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": new_key, "file_name": "signed_v2.pdf"},
                    format="json",
                )
        assert fin_resp.status_code == status.HTTP_200_OK
        assert ExternalSignatureSubmission.objects.filter(share_link=link, signer_email="counterparty@example.com").count() == 1
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.SUBMITTED
        assert sub.storage_key == new_key
        assert sub.review_note == ""
        mock_del.assert_called_once_with(old_key, user.organization_id)

        # Owner accepts -> locks permanently and emits document_signature_accepted
        with (
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay") as mock_auto,
            patch("sharelinks.external_signing_views.send_external_signature_accepted_email_task.delay") as mock_acc_email,
            django_capture_on_commit_callbacks(execute=True),
        ):
            acc_resp = api_client.post(
                f"/api/v1/external-signatures/{sub.id}/accept/",
                {"expected_sha256": sub.sha256_hash},
                format="json",
            )
        assert acc_resp.status_code == status.HTTP_200_OK
        assert acc_resp.data["status"] == "accepted"
        mock_auto.assert_called_once()
        assert mock_auto.call_args[0][0] == "document_signature_accepted"
        sub.refresh_from_db()
        mock_acc_email.assert_called_once_with(
            str(sub.id),
            expected_reviewed_at=sub.reviewed_at.isoformat(),
        )

        # Repeat accept or correction on accepted -> 400
        assert api_client.post(
            f"/api/v1/external-signatures/{sub.id}/accept/",
            {"expected_sha256": sub.sha256_hash},
            format="json",
        ).status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "Too late", "expected_sha256": sub.sha256_hash},
            format="json",
        ).status_code == status.HTTP_400_BAD_REQUEST

        # Signer cannot re-upload after accepted -> 409
        reup_resp = signer.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "again.pdf", "file_size": 100},
            format="json",
        )
        assert reup_resp.status_code == status.HTTP_409_CONFLICT

        # Accepted submission cannot be deleted -> 400
        del_accepted_resp = api_client.delete(f"/api/v1/external-signatures/{sub.id}/")
        assert del_accepted_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert ExternalSignatureSubmission.objects.filter(id=sub.id).exists()

    def test_delete_unaccepted_submission_enforces_permissions_and_cleans_up_storage(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        doc, _, _, sub = self._setup_submission(user, status_val=ExternalSignatureSubmission.Status.SUBMITTED)
        storage_key = sub.storage_key

        # Unauthenticated -> 401
        assert APIClient().delete(f"/api/v1/external-signatures/{sub.id}/").status_code == status.HTTP_401_UNAUTHORIZED

        # Dataroom collaborator (non-owner, non-admin) -> 403
        collab = User.objects.create_user(
            username="delcollab@example.com",
            email="delcollab@example.com",
            password="password123",
            organization=user.organization,
            role="member",
        )
        room = Dataroom.objects.create(organization=user.organization, created_by=user, name="Collab Room")
        DataroomDocument.objects.create(dataroom=room, document=doc)
        DataroomCollaborator.objects.create(dataroom=room, user=collab)
        collab_client = APIClient()
        collab_client.force_authenticate(user=collab)
        assert collab_client.delete(f"/api/v1/external-signatures/{sub.id}/").status_code == status.HTTP_403_FORBIDDEN
        assert ExternalSignatureSubmission.objects.filter(id=sub.id).exists()

        # Owner deletes submitted record -> 204 and physical file deleted on commit
        with (
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
            django_capture_on_commit_callbacks(execute=True),
        ):
            resp = api_client.delete(f"/api/v1/external-signatures/{sub.id}/")
        assert resp.status_code == status.HTTP_204_NO_CONTENT
        assert not ExternalSignatureSubmission.objects.filter(id=sub.id).exists()
        mock_del.assert_called_once_with(storage_key, user.organization_id)

    def test_source_version_outdated_flag_and_link_deletion_and_doc_purge(self, api_client, user):
        doc, v1, link, sub = self._setup_submission(user, status_val=ExternalSignatureSubmission.Status.ACCEPTED)

        # Promote v2 on the document -> v1 submission is flagged is_outdated_version=True
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])
        v2 = DocumentVersion.objects.create(
            document=doc,
            version_number=2,
            is_primary=True,
            original_storage_key=f"{user.organization_id}/orig/{doc.id}_v2.pdf",
            storage_key=f"{user.organization_id}/orig/{doc.id}_v2.pdf",
            file_size=2048,
            content_type="application/pdf",
        )

        # Delete the ShareLink -> submission survives with share_link=None and snapshot share_link_name
        link.delete()
        sub.refresh_from_db()
        assert sub.share_link is None
        assert sub.share_link_name == "Exec Agreement Link"

        list_resp = api_client.get(f"/api/v1/documents/{doc.id}/external-signatures/")
        assert list_resp.status_code == status.HTTP_200_OK
        assert len(list_resp.data) == 1
        assert list_resp.data[0]["source_version_number"] == 1
        assert list_resp.data[0]["is_outdated_version"] is True
        assert list_resp.data[0]["share_link_name"] == "Exec Agreement Link"

        # Rolling back primary version to v1 marks v1 as matching again and a v2 submission as mismatched
        v2_sub = ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=None,
            document=doc,
            source_version=v2,
            source_version_number=2,
            share_link_name="V2 Link",
            signer_email="v2signer@example.com",
            status=ExternalSignatureSubmission.Status.SUBMITTED,
            storage_key=f"{user.organization_id}/external_signatures/{doc.id}/sub2/signed_v2.pdf",
            file_name="signed_v2.pdf",
            file_size=len(SAMPLE_SIGNED_PDF_BYTES),
            sha256_hash=hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest(),
        )
        v2.is_primary = False
        v2.save(update_fields=["is_primary"])
        v1.is_primary = True
        v1.save(update_fields=["is_primary"])
        rollback_resp = api_client.get(f"/api/v1/documents/{doc.id}/external-signatures/")
        assert rollback_resp.status_code == status.HTTP_200_OK
        by_id = {item["id"]: item for item in rollback_resp.data}
        assert by_id[str(sub.id)]["is_outdated_version"] is False
        assert by_id[str(v2_sub.id)]["is_outdated_version"] is True
        v2_sub.delete()

        # Permanent document delete cleans up signed PDF storage key too
        signed_key = sub.storage_key
        with patch("documents.services.fileserver_client.delete_file") as mock_fs_delete:
            delete_document_and_files(doc)
        deleted_keys = {call.args[0] for call in mock_fs_delete.call_args_list}
        assert signed_key in deleted_keys

    def test_disabling_external_signing_and_expired_link_block_uploads(self, api_client, user):
        doc, _, link, sub = self._setup_submission(user)
        signer = APIClient()
        _authorize_signer_session(signer, link, "newsigner@example.com")

        # Disable external signing -> existing submission remains, new upload blocked (403)
        link.enable_external_signing = False
        link.save(update_fields=["enable_external_signing"])
        assert ExternalSignatureSubmission.objects.filter(id=sub.id).exists()
        resp_disabled = signer.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "a.pdf", "file_size": 100},
            format="json",
        )
        assert resp_disabled.status_code == status.HTTP_403_FORBIDDEN

        # Re-enable but expire link -> 410 Gone
        link.enable_external_signing = True
        link.expires_at = timezone.now() - timedelta(minutes=5)
        link.save(update_fields=["enable_external_signing", "expires_at"])
        resp_expired = signer.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "a.pdf", "file_size": 100},
            format="json",
        )
        assert resp_expired.status_code == status.HTTP_410_GONE

    def test_automation_rule_scope_validation(self, user):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(document=doc, created_by=user, name="Sign Link")
        room = Dataroom.objects.create(organization=user.organization, created_by=user, name="Room")
        dest = AutomationDestination.objects.create(
            organization=user.organization,
            created_by=user,
            name="Webhook",
            destination_type=AutomationDestination.DestinationType.WEBHOOK,
            endpoint_url="https://example.com/hook",
        )

        req = MagicMock()
        req.user = user

        # Global scope allowed
        s_global = AutomationRuleSerializer(
            data={
                "name": "Global Sign Hook",
                "scope_type": AutomationRule.ScopeType.GLOBAL,
                "subscribed_events": ["document_signature_submitted", "document_signature_accepted"],
                "destinations": [str(dest.id)],
            },
            context={"request": req},
        )
        assert s_global.is_valid(), s_global.errors

        # ShareLink scope allowed
        s_link = AutomationRuleSerializer(
            data={
                "name": "Link Sign Hook",
                "scope_type": AutomationRule.ScopeType.SHARE_LINK,
                "share_link": str(link.id),
                "subscribed_events": ["document_signature_accepted"],
                "destinations": [str(dest.id)],
            },
            context={"request": req},
        )
        assert s_link.is_valid(), s_link.errors

        # Dataroom scope rejected
        s_room = AutomationRuleSerializer(
            data={
                "name": "Room Sign Hook",
                "scope_type": AutomationRule.ScopeType.DATAROOM,
                "dataroom": str(room.id),
                "subscribed_events": ["document_signature_accepted"],
                "destinations": [str(dest.id)],
            },
            context={"request": req},
        )
        assert not s_room.is_valid()

    def test_accept_vs_reupload_race_preserves_accepted_submission(self, user):
        doc, _, link, sub = self._setup_submission(user)
        accepted_key = sub.storage_key
        signer = APIClient()
        _authorize_signer_session(signer, link, "counterparty@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "race.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
        new_key = req_resp.data["storage_key"]

        # Simulate owner accepting the submission right after finalize starts inspection
        # but before finalize locks the submission row inside transaction.atomic().
        real_inspect = __import__("sharelinks.external_signing_views", fromlist=["_inspect_stored_signed_pdf"])._inspect_stored_signed_pdf

        def _accept_during_inspect(storage_key, max_bytes=None):
            result = real_inspect(storage_key, max_bytes=max_bytes)
            ExternalSignatureSubmission.objects.filter(id=sub.id).update(
                status=ExternalSignatureSubmission.Status.ACCEPTED,
                reviewed_by=user,
                reviewed_at=timezone.now(),
            )
            return result

        with (
            patch("sharelinks.external_signing_views._inspect_stored_signed_pdf", side_effect=_accept_during_inspect),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            fin_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": new_key, "file_name": "race.pdf"},
                format="json",
            )

        assert fin_resp.status_code == status.HTTP_409_CONFLICT
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.ACCEPTED
        assert sub.storage_key == accepted_key
        # Newly uploaded rejected file is cleaned up; accepted file is NOT deleted.
        mock_del.assert_called_once_with(new_key, user.organization_id)

    def test_streaming_size_cap_aborts_early_and_cleans_up(self, user):
        doc, _, link, _ = self._setup_submission(user)
        signer = APIClient()
        _authorize_signer_session(signer, link, "new@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "huge.pdf", "file_size": 50},
                format="json",
            )
        storage_key = req_resp.data["storage_key"]

        def _exploding_chunks(chunk_size=8192):
            yield b"%PDF-1.7\n" + b"A" * 64
            raise AssertionError("Stream should have aborted before reading further chunks")

        mock_resp = MagicMock()
        mock_resp.raise_for_status.return_value = None
        mock_resp.iter_content.side_effect = _exploding_chunks
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False

        with (
            patch("sharelinks.external_signing_views.get_dynamic_setting", return_value=0),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=mock_resp),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            fin_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": storage_key, "file_name": "huge.pdf"},
                format="json",
            )

        assert fin_resp.status_code == status.HTTP_400_BAD_REQUEST
        mock_del.assert_called_once_with(storage_key, user.organization_id)

    def test_orphan_cleanup_runs_on_storage_api_exception(self, user):
        _, _, link, _ = self._setup_submission(user)
        signer = APIClient()
        _authorize_signer_session(signer, link, "orphan@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "orphan.pdf", "file_size": 100},
                format="json",
            )
        storage_key = req_resp.data["storage_key"]

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", side_effect=requests.exceptions.ConnectionError("storage down")),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            fin_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": storage_key, "file_name": "orphan.pdf"},
                format="json",
            )

        assert fin_resp.status_code == status.HTTP_500_INTERNAL_SERVER_ERROR
        mock_del.assert_called_once_with(storage_key, user.organization_id)

    def test_plain_text_emails_do_not_html_escape_and_use_resolved_language(self, user):
        user.language = "de"
        user.save(update_fields=["language"])
        doc, v1 = _create_pdf_document(user, name="A & B's Contract.pdf")
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Contract Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        sub = ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=link,
            document=doc,
            source_version=v1,
            source_version_number=1,
            share_link_name=link.name,
            signer_email="signer@example.com",
            status=ExternalSignatureSubmission.Status.CORRECTION_REQUESTED,
            storage_key=f"{user.organization_id}/external_signatures/{doc.id}/sub_mail/a.pdf",
            file_name="A & B's signed.pdf",
            file_size=123,
            review_note="Don't forget page 3 & 4.",
        )

        mail.outbox.clear()
        with patch("sharelinks.tasks.translation_override", wraps=__import__("django.utils.translation", fromlist=["override"]).override) as mock_override:
            sub.status = ExternalSignatureSubmission.Status.SUBMITTED
            sub.save(update_fields=["status"])
            send_external_signature_submitted_email_task(str(sub.id))
            sub.status = ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
            sub.save(update_fields=["status"])
            send_external_signature_correction_email_task(str(sub.id))
            sub.status = ExternalSignatureSubmission.Status.ACCEPTED
            sub.save(update_fields=["status"])
            send_external_signature_accepted_email_task(str(sub.id))

        assert len(mail.outbox) == 3
        submitted_txt, correction_txt, accepted_txt = (m.body for m in mail.outbox)

        assert "A & B's Contract.pdf" in submitted_txt
        assert f"documents/{doc.id}?tab=signatures" in submitted_txt
        assert "&amp;" not in submitted_txt and "&#x27;" not in submitted_txt

        assert "Don't forget page 3 & 4." in correction_txt
        assert "A & B's Contract.pdf" in correction_txt
        assert "&amp;" not in correction_txt and "&#x27;" not in correction_txt

        assert "A & B's signed.pdf" in accepted_txt
        assert "&amp;" not in accepted_txt and "&#x27;" not in accepted_txt

        # Verify signer emails resolved owner's language ('de') instead of hardcoded 'en'
        override_langs = [call.args[0] for call in mock_override.call_args_list]
        assert override_langs == ["de", "de", "de"]

    def test_signature_email_tasks_configure_bounded_retries_and_do_not_swallow_smtp_errors(self, user):
        doc, v1 = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Retry Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        now = timezone.now()
        sub = ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=link,
            document=doc,
            source_version=v1,
            source_version_number=1,
            share_link_name=link.name,
            signer_email="signer@example.com",
            status=ExternalSignatureSubmission.Status.SUBMITTED,
            storage_key=f"{user.organization_id}/external_signatures/{doc.id}/sub_retry/a.pdf",
            file_name="signed.pdf",
            file_size=123,
            submitted_at=now,
            reviewed_at=now,
            review_note="Fix page 2",
        )

        tasks_and_statuses = [
            (send_external_signature_submitted_email_task, ExternalSignatureSubmission.Status.SUBMITTED),
            (send_external_signature_correction_email_task, ExternalSignatureSubmission.Status.CORRECTION_REQUESTED),
            (send_external_signature_accepted_email_task, ExternalSignatureSubmission.Status.ACCEPTED),
        ]

        for task_fn, required_status in tasks_and_statuses:
            assert task_fn.autoretry_for == (smtplib.SMTPException, OSError)
            assert task_fn.max_retries == 3
            assert task_fn.retry_backoff is True

            sub.status = required_status
            sub.save(update_fields=["status"])
            with patch("sharelinks.tasks.send_mail", side_effect=smtplib.SMTPServerDisconnected("temp down")):
                with pytest.raises(smtplib.SMTPServerDisconnected):
                    task_fn.run(str(sub.id))

    def test_signature_email_tasks_skip_stale_revisions_on_retry(self, user):
        doc, v1 = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Revision Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        t1 = timezone.now() - timedelta(minutes=2)
        t2 = timezone.now()
        sub = ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=link,
            document=doc,
            source_version=v1,
            source_version_number=1,
            share_link_name=link.name,
            signer_email="signer@example.com",
            status=ExternalSignatureSubmission.Status.SUBMITTED,
            storage_key=f"{user.organization_id}/external_signatures/{doc.id}/sub_rev/a.pdf",
            file_name="signed_v2.pdf",
            file_size=123,
            submitted_at=t2,
            reviewed_at=t2,
            review_note="",
        )

        with patch("sharelinks.tasks.send_mail") as mock_send:
            # 1. Submitted email retry with older submitted_at (after re-upload) -> skipped
            send_external_signature_submitted_email_task.run(str(sub.id), expected_submitted_at=t1.isoformat())
            # 2. Correction email retry after signer already re-uploaded (status=submitted) -> skipped
            send_external_signature_correction_email_task.run(str(sub.id), expected_reviewed_at=t1.isoformat())
            # 3. Accepted email retry while status is still submitted -> skipped
            send_external_signature_accepted_email_task.run(str(sub.id), expected_reviewed_at=t1.isoformat())
            mock_send.assert_not_called()

            # Matching revision for submitted -> sends once
            send_external_signature_submitted_email_task.run(str(sub.id), expected_submitted_at=t2.isoformat())
            assert mock_send.call_count == 1

            # Transition to correction_requested at t2: stale t1 skipped, matching t2 sends
            sub.status = ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
            sub.review_note = "Sign page 3"
            sub.reviewed_at = t2
            sub.save(update_fields=["status", "review_note", "reviewed_at"])
            send_external_signature_correction_email_task.run(str(sub.id), expected_reviewed_at=t1.isoformat())
            assert mock_send.call_count == 1
            send_external_signature_correction_email_task.run(str(sub.id), expected_reviewed_at=t2.isoformat())
            assert mock_send.call_count == 2

            # Transition to accepted at t2: submitted retry skipped, stale accepted skipped, matching sends
            sub.status = ExternalSignatureSubmission.Status.ACCEPTED
            sub.reviewed_at = t2
            sub.save(update_fields=["status", "reviewed_at"])
            send_external_signature_submitted_email_task.run(str(sub.id), expected_submitted_at=t2.isoformat())
            send_external_signature_accepted_email_task.run(str(sub.id), expected_reviewed_at=t1.isoformat())
            assert mock_send.call_count == 2
            send_external_signature_accepted_email_task.run(str(sub.id), expected_reviewed_at=t2.isoformat())
            assert mock_send.call_count == 3

    def test_row_locks_restrict_select_for_update_to_self_for_postgresql_outer_joins(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        doc, v1 = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="PG Lock Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        signer = APIClient()
        _authorize_signer_session(signer, link, "pglock@example.com")

        recorded_calls = []
        orig_select_for_update = QuerySet.select_for_update

        def _spy_select_for_update(qs, *args, **kwargs):
            recorded_calls.append((qs.model.__name__, kwargs.get("of")))
            return orig_select_for_update(qs, *args, **kwargs)

        with (
            patch.object(QuerySet, "select_for_update", autospec=True, side_effect=_spy_select_for_update),
            patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file"),
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_correction_email_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_accepted_email_task.delay"),
        ):
            # 1. Finalize upload
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "signed.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            with django_capture_on_commit_callbacks(execute=True):
                fin_resp = signer.post(
                    f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                    {"storage_key": req_resp.data["storage_key"], "file_name": "signed.pdf"},
                    format="json",
                )
            assert fin_resp.status_code == status.HTTP_201_CREATED
            sub_id = fin_resp.data["id"]

            # 2. Request correction
            sub_hash = hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest()
            with django_capture_on_commit_callbacks(execute=True):
                corr_resp = api_client.post(
                    f"/api/v1/external-signatures/{sub_id}/request-correction/",
                    {"review_note": "Fix page 2", "expected_sha256": sub_hash},
                    format="json",
                )
            assert corr_resp.status_code == status.HTTP_200_OK

            # 3. Delete unaccepted submission (detached link too)
            ExternalSignatureSubmission.objects.filter(id=sub_id).update(share_link=None)
            with django_capture_on_commit_callbacks(execute=True):
                del_resp = api_client.delete(f"/api/v1/external-signatures/{sub_id}/")
            assert del_resp.status_code == status.HTTP_204_NO_CONTENT

            # 4. Accept a detached submission (share_link=None)
            detached_sub = ExternalSignatureSubmission.objects.create(
                organization=user.organization,
                share_link=None,
                document=doc,
                source_version=v1,
                source_version_number=1,
                share_link_name="Deleted Link",
                signer_email="detached@example.com",
                status=ExternalSignatureSubmission.Status.SUBMITTED,
                storage_key=f"{user.organization_id}/external_signatures/aa/bb/detached.pdf",
                file_name="detached.pdf",
                file_size=len(SAMPLE_SIGNED_PDF_BYTES),
                sha256_hash=sub_hash,
            )
            with django_capture_on_commit_callbacks(execute=True):
                acc_resp = api_client.post(
                    f"/api/v1/external-signatures/{detached_sub.id}/accept/",
                    {"expected_sha256": sub_hash},
                    format="json",
                )
            assert acc_resp.status_code == status.HTTP_200_OK

        assert len(recorded_calls) >= 5
        for model_name, of_arg in recorded_calls:
            assert of_arg == ("self",), f"{model_name}.select_for_update() must pass of=('self',) for PostgreSQL"

    def test_review_actions_require_matching_sha256_and_reject_stale_file_revision(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        _, _, _, sub = self._setup_submission(user, status_val=ExternalSignatureSubmission.Status.SUBMITTED)
        old_hash = sub.sha256_hash

        # Missing expected_sha256 -> 400 on both review actions
        assert api_client.post(f"/api/v1/external-signatures/{sub.id}/accept/", {}, format="json").status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "Check page 2"},
            format="json",
        ).status_code == status.HTTP_400_BAD_REQUEST

        # Signer replaces the file with a different PDF before owner clicks Accept / Request Correction
        replacement_bytes = SAMPLE_SIGNED_PDF_BYTES + b"%replaced-by-signer\n"
        new_hash = hashlib.sha256(replacement_bytes).hexdigest()
        sub.sha256_hash = new_hash
        sub.save(update_fields=["sha256_hash"])

        # Stale expected_sha256 -> 409 Conflict on both Accept and Request Correction; status remains submitted
        stale_acc = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/accept/",
            {"expected_sha256": old_hash},
            format="json",
        )
        assert stale_acc.status_code == status.HTTP_409_CONFLICT
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.SUBMITTED

        stale_corr = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "Fix page 4", "expected_sha256": old_hash},
            format="json",
        )
        assert stale_corr.status_code == status.HTTP_409_CONFLICT
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.SUBMITTED

        # Matching expected_sha256 -> succeeds
        with (
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_accepted_email_task.delay"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            ok_acc = api_client.post(
                f"/api/v1/external-signatures/{sub.id}/accept/",
                {"expected_sha256": new_hash},
                format="json",
            )
        assert ok_acc.status_code == status.HTTP_200_OK
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.ACCEPTED

    def test_manage_links_endpoint_exposes_enable_external_signing(self, api_client, user):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Managed Sign Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )

        resp = api_client.get("/api/v1/share-links/manage/")
        assert resp.status_code == status.HTTP_200_OK
        results = resp.data.get("results", resp.data)
        row = next(item for item in results if item["id"] == str(link.id))
        assert row["enable_external_signing"] is True

    def test_download_file_binds_version_id_for_external_signing_links_only(self, user):
        doc, v1 = _create_pdf_document(user)
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])
        v2 = DocumentVersion.objects.create(
            document=doc,
            version_number=2,
            is_primary=True,
            original_storage_key=f"{user.organization_id}/orig/{doc.id}_v2.pdf",
            storage_key=f"{user.organization_id}/orig/{doc.id}_v2.pdf",
            file_size=2048,
            content_type="application/pdf",
        )
        other_doc, other_v1 = _create_pdf_document(user, name="Other.pdf")

        sign_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Signing Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        normal_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Normal Link",
            enable_external_signing=False,
            allow_download=True,
        )

        signer = APIClient()
        _authorize_signer_session(signer, sign_link, "signer@example.com")

        with patch(
            "sharelinks.views.fileserver_client.generate_download_url",
            return_value="http://files/dl/bound",
        ) as mock_dl:
            # External signing link with version_id=v1 -> downloads v1
            resp_v1 = signer.get(f"/api/v1/links/{sign_link.slug}/download-file/?version_id={v1.id}")
            assert resp_v1.status_code == status.HTTP_302_FOUND
            assert mock_dl.call_args.args[0] == v1.original_storage_key

            # Cross-document version_id -> 404
            resp_other = signer.get(f"/api/v1/links/{sign_link.slug}/download-file/?version_id={other_v1.id}")
            assert resp_other.status_code == status.HTTP_404_NOT_FOUND

            # Non-external-signing link ignores version_id and serves primary v2
            public_client = APIClient()
            resp_normal = public_client.get(f"/api/v1/links/{normal_link.slug}/download-file/?version_id={v1.id}")
            assert resp_normal.status_code == status.HTTP_302_FOUND
            assert mock_dl.call_args.args[0] == v2.original_storage_key

    def test_folder_deletion_deletes_external_signature_storage_keys(self, user):
        folder = Folder.objects.create(
            organization=user.organization,
            created_by=user,
            name="Contracts Folder",
        )
        doc, v1 = _create_pdf_document(user)
        doc.folder = folder
        doc.save(update_fields=["folder"])

        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Folder Doc Sign Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        sig_key = f"{user.organization_id}/external_signatures/aa/bb/folder-signed.pdf"
        ExternalSignatureSubmission.objects.create(
            organization=user.organization,
            share_link=link,
            document=doc,
            source_version=v1,
            source_version_number=1,
            signer_email="signer@example.com",
            status=ExternalSignatureSubmission.Status.ACCEPTED,
            storage_key=sig_key,
            file_name="folder-signed.pdf",
            file_size=len(SAMPLE_SIGNED_PDF_BYTES),
            sha256_hash=hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest(),
        )

        with patch("documents.services.fileserver_client.delete_file") as mock_delete_file:
            delete_folder_and_contents(folder)

        deleted_keys = {call.args[0] for call in mock_delete_file.call_args_list}
        assert sig_key in deleted_keys
        assert not ExternalSignatureSubmission.objects.filter(storage_key=sig_key).exists()

    def test_correction_request_rejected_when_share_link_deleted_or_inactive(self, api_client, user):
        doc, _, link, sub = self._setup_submission(user)
        valid_body = {"review_note": "Please re-sign page 2", "expected_sha256": sub.sha256_hash}

        # 1. Inactive link
        link.is_active = False
        link.save(update_fields=["is_active"])
        resp_inactive = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            valid_body,
            format="json",
        )
        assert resp_inactive.status_code == status.HTTP_400_BAD_REQUEST

        # 2. Expired link
        link.is_active = True
        link.expires_at = timezone.now() - timedelta(minutes=5)
        link.save(update_fields=["is_active", "expires_at"])
        resp_expired = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            valid_body,
            format="json",
        )
        assert resp_expired.status_code == status.HTTP_400_BAD_REQUEST

        # 3. External signing disabled on link
        link.expires_at = None
        link.enable_external_signing = False
        link.save(update_fields=["expires_at", "enable_external_signing"])
        resp_disabled = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            valid_body,
            format="json",
        )
        assert resp_disabled.status_code == status.HTTP_400_BAD_REQUEST

        # 4. Deleted (detached) link
        link.delete()
        sub.refresh_from_db()
        assert sub.share_link is None
        resp_deleted = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            valid_body,
            format="json",
        )
        assert resp_deleted.status_code == status.HTTP_400_BAD_REQUEST
        sub.refresh_from_db()
        assert sub.status == ExternalSignatureSubmission.Status.SUBMITTED

    def test_automation_email_delivers_signature_events_when_view_notifications_disabled(self, user):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Quiet Sign Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
            receive_email_notification=False,
        )
        dest = AutomationDestination.objects.create(
            organization=user.organization,
            created_by=user,
            name="Owner Email",
            destination_type=AutomationDestination.DestinationType.EMAIL,
            endpoint_url="http://placeholder.email",
        )
        rule = AutomationRule.objects.create(
            organization=user.organization,
            created_by=user,
            name="Signature Alerts",
            scope_type=AutomationRule.ScopeType.SHARE_LINK,
            share_link=link,
            subscribed_events=["document_signature_submitted", "document_signature_accepted"],
        )
        rule.destinations.add(dest)

        for event_type in ("document_signature_submitted", "document_signature_accepted"):
            delivery = AutomationDelivery.objects.create(
                organization=user.organization,
                rule=rule,
                destination=dest,
                event_type=event_type,
                payload={
                    "organization_id": str(user.organization_id),
                    "share_link_id": str(link.id),
                    "document_id": str(doc.id),
                    "document_name": doc.name,
                    "signer_email": "signer@example.com",
                },
            )
            with patch("automations.emails.send_mail") as mock_send_mail:
                deliver_automation_delivery_task(str(delivery.id))
            delivery.refresh_from_db()
            assert delivery.status == AutomationDelivery.Status.SUCCESS
            assert "Skipped" not in (delivery.response_body_excerpt or "")
            mock_send_mail.assert_called_once()

    def test_non_pdf_primary_version_revokes_effective_signing_while_preserving_older_pdf_version(self, user):
        doc, v1 = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Upgraded Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )

        # Replace primary version with a non-PDF document version
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])
        DocumentVersion.objects.create(
            document=doc,
            version_number=2,
            is_primary=True,
            type="document",
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            original_storage_key=f"{user.organization_id}/orig/{doc.id}_v2.docx",
            storage_key=f"{user.organization_id}/orig/{doc.id}_v2.docx",
            file_size=2048,
        )
        doc.type = "document"
        doc.content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        doc.save(update_fields=["type", "content_type"])

        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        # view-data reports effective external signing as disabled for non-PDF primary version
        view_resp = signer.get(f"/api/v1/links/{link.slug}/view-data/")
        assert view_resp.status_code == status.HTTP_200_OK
        assert view_resp.data["external_signing"]["enabled"] is False
        assert view_resp.data["link_settings"]["enable_external_signing"] is False

        # Default upload request targets primary (non-PDF) version -> rejected
        bad_req = signer.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "signed.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
            format="json",
        )
        assert bad_req.status_code == status.HTTP_400_BAD_REQUEST

        # Explicitly selecting the older PDF v1 remains allowed
        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            ok_req = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {
                    "file_name": "signed.pdf",
                    "file_size": len(SAMPLE_SIGNED_PDF_BYTES),
                    "source_version_id": str(v1.id),
                },
                format="json",
            )
        assert ok_req.status_code == status.HTTP_200_OK

    def test_expired_pending_upload_cleans_up_stored_file(self, user):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Expiring Upload Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "late.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
        storage_key = req_resp.data["storage_key"]

        # Backdate pending upload expiration
        session = signer.session
        session["authorized_share_links"][str(link.id)]["pending_ext_sign_upload"]["expires_at"] = (
            timezone.now() - timedelta(minutes=1)
        ).isoformat()
        session.save()

        with patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del:
            fin_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": storage_key, "file_name": "late.pdf"},
                format="json",
            )

        assert fin_resp.status_code == status.HTTP_400_BAD_REQUEST
        mock_del.assert_called_once_with(storage_key, user.organization_id)

    def test_finalize_rejects_trashed_document_inside_lock_and_cleans_up(self, user):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Trashed Mid-Flight Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "midflight.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
        storage_key = req_resp.data["storage_key"]

        def _trash_during_inspect(key, max_bytes=None):
            result = _inspect_stored_signed_pdf(key, max_bytes=max_bytes)
            Document.objects.filter(id=doc.id).update(deleted_at=timezone.now())
            return result

        with (
            patch("sharelinks.external_signing_views._inspect_stored_signed_pdf", side_effect=_trash_during_inspect),
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            fin_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": storage_key, "file_name": "midflight.pdf"},
                format="json",
            )

        assert fin_resp.status_code == status.HTTP_404_NOT_FOUND
        assert not ExternalSignatureSubmission.objects.filter(document=doc).exists()
        mock_del.assert_called_once_with(storage_key, user.organization_id)

    def test_finalize_cas_blocks_stale_replay_after_intervening_replacement(
        self, user, django_capture_on_commit_callbacks
    ):
        doc, _ = _create_pdf_document(user)
        link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Replay CAS Link",
            enable_external_signing=True,
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_watermark=False,
        )
        signer = APIClient()
        _authorize_signer_session(signer, link, "signer@example.com")

        # 1. Request K1 and snapshot pending session state to simulate concurrent duplicate finalize
        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "v1.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
        k1 = req1.data["storage_key"]
        stale_pending_k1 = dict(
            signer.session["authorized_share_links"][str(link.id)]["pending_ext_sign_upload"]
        )

        # 2. Finalize K1 normally
        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            fin1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": k1, "file_name": "v1.pdf"},
                format="json",
            )
        assert fin1.status_code == status.HTTP_201_CREATED

        # 3. Signer uploads replacement K2 (which replaces K1 and deletes K1)
        k2_bytes = SAMPLE_SIGNED_PDF_BYTES + b"%k2-replacement\n"
        with patch("sharelinks.external_signing_views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req2 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "v2.pdf", "file_size": len(k2_bytes)},
                format="json",
            )
        k2 = req2.data["storage_key"]
        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(k2_bytes)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file"),
            patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay"),
            patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay"),
            django_capture_on_commit_callbacks(execute=True),
        ):
            fin2 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": k2, "file_name": "v2.pdf"},
                format="json",
            )
        assert fin2.status_code == status.HTTP_200_OK

        # 4. Delayed duplicate finalize of K1 replays with the old pending binding -> 409 Conflict, K2 preserved!
        session = signer.session
        session["authorized_share_links"][str(link.id)]["pending_ext_sign_upload"] = stale_pending_k1
        session.save()

        with (
            patch("sharelinks.external_signing_views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.external_signing_views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_del,
        ):
            replay = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-finalize/",
                {"storage_key": k1, "file_name": "v1.pdf"},
                format="json",
            )

        assert replay.status_code == status.HTTP_409_CONFLICT
        sub = ExternalSignatureSubmission.objects.get(share_link=link, signer_email="signer@example.com")
        assert sub.storage_key == k2
        assert sub.file_name == "v2.pdf"
        # Cleanup only targets rejected k1, never live k2
        mock_del.assert_called_once_with(k1, user.organization_id)

    def test_accept_on_commit_isolates_automation_dispatch_failure_from_signer_email(
        self, api_client, user, django_capture_on_commit_callbacks
    ):
        _, _, _, sub = self._setup_submission(user)

        with (
            patch(
                "sharelinks.external_signing_views.dispatch_automation_event_task.delay",
                side_effect=RuntimeError("broker unavailable"),
            ),
            patch(
                "sharelinks.external_signing_views.send_external_signature_accepted_email_task.delay"
            ) as mock_email_delay,
            django_capture_on_commit_callbacks(execute=True),
        ):
            resp = api_client.post(
                f"/api/v1/external-signatures/{sub.id}/accept/",
                {"expected_sha256": sub.sha256_hash},
                format="json",
            )

        assert resp.status_code == status.HTTP_200_OK
        mock_email_delay.assert_called_once()

