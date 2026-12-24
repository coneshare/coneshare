import hashlib
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests
from django.core import mail
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from automations.models import AutomationDestination, AutomationRule
from automations.serializers import AutomationRuleSerializer
from core.models import Organization, User
from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument
from documents.malware_scan import MalwareDetectedError, MalwareScannerUnavailableError
from documents.models import Document, DocumentVersion, Folder
from documents.services import delete_document_and_files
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
            patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/upload/1") as mock_up,
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/download/1") as mock_dl,
            patch("sharelinks.views.fileserver_client.generate_preview_url") as mock_preview,
            patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.views.dispatch_automation_event_task.delay") as mock_auto,
            patch("sharelinks.views.send_external_signature_submitted_email_task.delay") as mock_email,
        ):
            req_resp = signer_client.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "MSA_signed.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            assert req_resp.status_code == status.HTTP_200_OK
            storage_key = req_resp.data["storage_key"]
            assert storage_key.startswith(f"{user.organization_id}/external_signatures/{doc.id}/")
            mock_up.assert_called_once()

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
            mock_email.assert_called_once_with(str(sub.id))

            # Owner downloads signed PDF: must use generate_download_url (attachment), never preview
            dl_resp = api_client.get(f"/api/v1/external-signatures/{sub.id}/download/")
            assert dl_resp.status_code == status.HTTP_200_OK
            assert dl_resp.data["download_url"] == "http://files/download/1"
            mock_dl.assert_called_with(storage_key, is_internal=False, filename="MSA_signed.pdf")
            mock_preview.assert_not_called()

    def test_session_binding_prevents_cross_signer_hijack_and_replay(self, user):
        doc, link = self._create_signing_link(user)
        signer_a = APIClient()
        signer_b = APIClient()
        _authorize_signer_session(signer_a, link, "alice@example.com")
        _authorize_signer_session(signer_b, link, "bob@example.com")

        with patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/upload"):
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
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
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
            patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up"),
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
        ):
            req1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "fake.pdf", "file_size": 50},
                format="json",
            )
            key1 = req1.data["storage_key"]

            with patch("sharelinks.views.requests.get", return_value=_mock_stream_response(b"NOT A PDF FILE")):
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
                patch("sharelinks.views.get_dynamic_setting", return_value=0),
                patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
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
            patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up"),
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
        ):
            req1 = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "virus.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
            key1 = req1.data["storage_key"]
            with patch("sharelinks.views.scan_storage_key_or_raise", side_effect=MalwareDetectedError("EICAR")):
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
            with patch("sharelinks.views.scan_storage_key_or_raise", side_effect=MalwareScannerUnavailableError("down")):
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
            {"review_note": "   "},
            format="json",
        )
        assert bad_corr.status_code == status.HTTP_400_BAD_REQUEST

        # Request correction with review_note -> 200 + signer email
        with (
            patch("sharelinks.views.send_external_signature_correction_email_task.delay") as mock_corr_email,
            django_capture_on_commit_callbacks(execute=True),
        ):
            corr_resp = api_client.post(
                f"/api/v1/external-signatures/{sub.id}/request-correction/",
                {"review_note": "Please sign page 4 as well."},
                format="json",
            )
        assert corr_resp.status_code == status.HTTP_200_OK
        assert corr_resp.data["status"] == "correction_requested"
        assert corr_resp.data["review_note"] == "Please sign page 4 as well."
        mock_corr_email.assert_called_once_with(str(sub.id))

        # Cannot accept while in correction_requested -> 400
        assert api_client.post(f"/api/v1/external-signatures/{sub.id}/accept/").status_code == status.HTTP_400_BAD_REQUEST

        # Signer re-uploads corrected PDF -> replaces existing row in place and deletes old physical file
        old_key = sub.storage_key
        signer = APIClient()
        _authorize_signer_session(signer, link, "COUNTERPARTY@example.com")
        with (
            patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up2"),
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl2"),
            patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
            patch("sharelinks.views.dispatch_automation_event_task.delay"),
            patch("sharelinks.views.send_external_signature_submitted_email_task.delay"),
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
            patch("sharelinks.views.dispatch_automation_event_task.delay") as mock_auto,
            patch("sharelinks.views.send_external_signature_accepted_email_task.delay") as mock_acc_email,
            django_capture_on_commit_callbacks(execute=True),
        ):
            acc_resp = api_client.post(f"/api/v1/external-signatures/{sub.id}/accept/")
        assert acc_resp.status_code == status.HTTP_200_OK
        assert acc_resp.data["status"] == "accepted"
        mock_auto.assert_called_once()
        assert mock_auto.call_args[0][0] == "document_signature_accepted"
        mock_acc_email.assert_called_once_with(str(sub.id))

        # Repeat accept or correction on accepted -> 400
        assert api_client.post(f"/api/v1/external-signatures/{sub.id}/accept/").status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "Too late"},
            format="json",
        ).status_code == status.HTTP_400_BAD_REQUEST

        # Signer cannot re-upload after accepted -> 409
        reup_resp = signer.post(
            f"/api/v1/links/{link.slug}/external-sign/upload-request/",
            {"file_name": "again.pdf", "file_size": 100},
            format="json",
        )
        assert reup_resp.status_code == status.HTTP_409_CONFLICT

    def test_source_version_outdated_flag_and_link_deletion_and_doc_purge(self, api_client, user):
        doc, v1, link, sub = self._setup_submission(user, status_val=ExternalSignatureSubmission.Status.ACCEPTED)

        # Promote v2 on the document -> v1 submission is flagged is_outdated_version=True
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])
        DocumentVersion.objects.create(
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

        with patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "race.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
                format="json",
            )
        new_key = req_resp.data["storage_key"]

        # Simulate owner accepting the submission right after finalize starts inspection
        # but before finalize locks the submission row inside transaction.atomic().
        real_inspect = __import__("sharelinks.views", fromlist=["_inspect_stored_signed_pdf"])._inspect_stored_signed_pdf

        def _accept_during_inspect(storage_key, max_bytes=None):
            result = real_inspect(storage_key, max_bytes=max_bytes)
            ExternalSignatureSubmission.objects.filter(id=sub.id).update(
                status=ExternalSignatureSubmission.Status.ACCEPTED,
                reviewed_by=user,
                reviewed_at=timezone.now(),
            )
            return result

        with (
            patch("sharelinks.views._inspect_stored_signed_pdf", side_effect=_accept_during_inspect),
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.requests.get", return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES)),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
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

        with patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up"):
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
            patch("sharelinks.views.get_dynamic_setting", return_value=0),
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.requests.get", return_value=mock_resp),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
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

        with patch("sharelinks.views.fileserver_client.generate_upload_url", return_value="http://files/up"):
            req_resp = signer.post(
                f"/api/v1/links/{link.slug}/external-sign/upload-request/",
                {"file_name": "orphan.pdf", "file_size": 100},
                format="json",
            )
        storage_key = req_resp.data["storage_key"]

        with (
            patch("sharelinks.views.fileserver_client.generate_download_url", return_value="http://files/dl"),
            patch("sharelinks.views.requests.get", side_effect=requests.exceptions.ConnectionError("storage down")),
            patch("sharelinks.views.safe_delete_storage_file") as mock_del,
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
            send_external_signature_submitted_email_task(str(sub.id))
            send_external_signature_correction_email_task(str(sub.id))
            send_external_signature_accepted_email_task(str(sub.id))

        assert len(mail.outbox) == 3
        submitted_txt, correction_txt, accepted_txt = (m.body for m in mail.outbox)

        assert "A & B's Contract.pdf" in submitted_txt
        assert "&amp;" not in submitted_txt and "&#x27;" not in submitted_txt

        assert "Don't forget page 3 & 4." in correction_txt
        assert "A & B's Contract.pdf" in correction_txt
        assert "&amp;" not in correction_txt and "&#x27;" not in correction_txt

        assert "A & B's signed.pdf" in accepted_txt
        assert "&amp;" not in accepted_txt and "&#x27;" not in accepted_txt

        # Verify signer emails resolved owner's language ('de') instead of hardcoded 'en'
        override_langs = [call.args[0] for call in mock_override.call_args_list]
        assert override_langs == ["de", "de", "de"]

