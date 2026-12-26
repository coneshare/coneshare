import io
from unittest.mock import MagicMock, patch
import pytest
from django.contrib.auth import get_user_model
from rest_framework import status

from cloudfiles.models import CloudConnection
from core.models import Organization
from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument
from datarooms.services import get_or_create_dataroom_storage_folder
from documents.models import Document, DocumentVersion, Folder
from documents.services import QuotaExceededError, process_imported_file
from sharelinks.models import ShareLink

User = get_user_model()

pytestmark = pytest.mark.django_db


def _create_v2_vault_document(*, dataroom, uploader, name="vault-doc.pdf", file_size=2 * 1024 * 1024):
    """Create a v2 dataroom direct-upload document stored in the dataroom vault."""
    vault_folder = get_or_create_dataroom_storage_folder(dataroom, requesting_user=uploader)
    doc = Document.objects.create(
        name=name,
        type="pdf",
        organization=dataroom.organization,
        created_by=uploader,
        folder=vault_folder,
        storage_key=f"{dataroom.organization_id}/aa/bb/{name}",
        original_storage_key=f"{dataroom.organization_id}/aa/bb/{name}",
        file_size=file_size,
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=doc,
        version_number=1,
        is_primary=True,
        storage_key=doc.storage_key,
        original_storage_key=doc.original_storage_key,
        file_size=file_size,
    )
    ddoc = DataroomDocument.objects.create(
        dataroom=dataroom,
        document=doc,
        name=name,
        is_direct_upload=True,
    )
    return doc, version, ddoc, vault_folder


class TestDataroomVaultDocumentIsolation:
    """Behavioral tests for dataroom vault document isolation, permissions, and quota accounting."""

    @patch("documents.views.fileserver_client.generate_download_url", return_value="https://files.example/doc.pdf")
    @patch("documents.views.fileserver_client.generate_upload_url", return_value="https://files.example/upload")
    def test_removed_collaborator_loses_access_across_all_document_endpoints(
        self, _mock_upload_url, _mock_download_url, api_client, user, user2, organization
    ):
        room_a = Dataroom.objects.create(
            name="Deal Room A",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        membership = DataroomCollaborator.objects.create(
            dataroom=room_a,
            user=user2,
            invited_by=user,
        )
        vault_doc, v1, _, _ = _create_v2_vault_document(dataroom=room_a, uploader=user2)
        v2 = DocumentVersion.objects.create(
            document=vault_doc,
            version_number=2,
            is_primary=False,
            storage_key=f"{organization.id}/aa/bb/v2.pdf",
            original_storage_key=f"{organization.id}/aa/bb/v2.pdf",
            file_size=1024,
        )

        # Remove collaborator from Deal Room A
        membership.delete()

        api_client.force_authenticate(user=user2)
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_404_NOT_FOUND
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/download/").status_code == status.HTTP_404_NOT_FOUND
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/preview-data/").status_code == status.HTTP_404_NOT_FOUND
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"name": "renamed.pdf"},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND
        assert api_client.post(f"/api/v1/documents/{vault_doc.id}/copy/").status_code == status.HTTP_404_NOT_FOUND
        assert api_client.post(
            f"/api/v1/documents/{vault_doc.id}/promote_version/",
            {"version_id": str(v2.id)},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND
        assert api_client.post(
            f"/api/v1/documents/{vault_doc.id}/rebuild-preview/",
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND
        assert api_client.post(
            f"/api/v1/uploads/document/{vault_doc.id}/versions/request/",
            {"file_name": "updated-v2.pdf", "file_size": 1024},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND
        assert api_client.post(
            f"/api/v1/uploads/document/{vault_doc.id}/versions/finalize/",
            {"storage_key": f"{organization.id}/aa/bb/new.pdf", "content_type": "application/pdf"},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND
        assert api_client.delete(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_404_NOT_FOUND

        vault_doc.refresh_from_db()
        assert vault_doc.deleted_at is None
        assert v1.is_primary is True

    def test_former_owner_after_transfer_and_removal_loses_vault_document_access(
        self, api_client, user, user2, organization
    ):
        room = Dataroom.objects.create(
            name="Transferred Room",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        DataroomCollaborator.objects.create(dataroom=room, user=user2, invited_by=user)
        vault_doc, _, _, _ = _create_v2_vault_document(dataroom=room, uploader=user)

        # Transfer ownership to user2 and remove former owner
        api_client.force_authenticate(user=user)
        transfer_resp = api_client.post(
            f"/api/v1/datarooms/{room.id}/transfer-ownership/",
            {"new_owner_id": str(user2.id)},
            format="json",
        )
        assert transfer_resp.status_code == status.HTTP_200_OK

        DataroomCollaborator.objects.filter(dataroom=room, user=user).delete()

        # Former owner has no remaining document access or mutation rights
        api_client.force_authenticate(user=user)
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_404_NOT_FOUND
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"description": "Former owner update"},
            format="json",
        ).status_code == status.HTTP_404_NOT_FOUND

        # New owner can read and modify the vault document
        api_client.force_authenticate(user=user2)
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_200_OK
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"description": "New owner update"},
            format="json",
        ).status_code == status.HTTP_200_OK

    def test_removed_collaborator_cannot_attach_vault_document_to_own_dataroom(
        self, api_client, user, user2, organization
    ):
        room_a = Dataroom.objects.create(
            name="Deal Room A",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        room_b = Dataroom.objects.create(
            name="Member Room B",
            organization=organization,
            created_by=user2,
            storage_version=2,
        )
        membership = DataroomCollaborator.objects.create(
            dataroom=room_a,
            user=user2,
            invited_by=user,
        )
        vault_doc, _, _, _ = _create_v2_vault_document(dataroom=room_a, uploader=user2)

        membership.delete()

        api_client.force_authenticate(user=user2)
        resp = api_client.post(
            f"/api/v1/datarooms/{room_b.id}/add-content/",
            {"document_ids": [str(vault_doc.id)]},
            format="json",
        )
        assert resp.status_code == status.HTTP_403_FORBIDDEN
        assert not DataroomDocument.objects.filter(dataroom=room_b, document=vault_doc).exists()

    def test_standalone_share_link_creation_for_vault_document_and_permission_error_consistency(
        self, api_client, user, user2, admin_user, organization
    ):
        other_org = Organization.objects.create(name="External Org")
        external_user = User.objects.create_user(
            username="external@other.com",
            email="external@other.com",
            password="password",
            organization=other_org,
        )
        room_a = Dataroom.objects.create(
            name="Deal Room A",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        membership = DataroomCollaborator.objects.create(
            dataroom=room_a,
            user=user2,
            invited_by=user,
        )
        vault_doc, _, _, _ = _create_v2_vault_document(dataroom=room_a, uploader=user2)
        membership.delete()

        # Removed collaborator receives generic permission error (no vault classification disclosure)
        api_client.force_authenticate(user=user2)
        removed_resp = api_client.post(
            "/api/v1/share-links/",
            {"document": str(vault_doc.id), "name": "Standalone Link"},
            format="json",
        )
        assert removed_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "permission to share" in str(removed_resp.data).lower()

        # Cross-organization user receives the same generic permission error
        api_client.force_authenticate(user=external_user)
        external_resp = api_client.post(
            "/api/v1/share-links/",
            {"document": str(vault_doc.id), "name": "External Link"},
            format="json",
        )
        assert external_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "permission to share" in str(external_resp.data).lower()

        # Dataroom owner and org admin are explicitly blocked from standalone vault document links
        for authorized_user in (user, admin_user):
            api_client.force_authenticate(user=authorized_user)
            resp = api_client.post(
                "/api/v1/share-links/",
                {"document": str(vault_doc.id), "name": "Direct Vault Link"},
                format="json",
            )
            assert resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "vault" in str(resp.data).lower()

        assert not ShareLink.objects.filter(document=vault_doc).exists()

    def test_vault_document_cannot_be_moved_to_personal_library_by_owner_or_collaborator(
        self, api_client, user, user2, organization
    ):
        user.custom_file_size_quota_mb = 1
        user.total_document_size = 0
        user.save(update_fields=["custom_file_size_quota_mb", "total_document_size"])

        room = Dataroom.objects.create(
            name="Quota Test Room",
            organization=organization,
            created_by=user,
            storage_version=2,
            storage_quota_mb=100,
        )
        membership = DataroomCollaborator.objects.create(dataroom=room, user=user2, invited_by=user)

        owner_vault_doc, _, _, vault_folder = _create_v2_vault_document(
            dataroom=room,
            uploader=user,
            name="large-file.pdf",
            file_size=2 * 1024 * 1024,
        )
        collab_vault_doc, _, _, _ = _create_v2_vault_document(
            dataroom=room,
            uploader=user2,
            name="collab-file.pdf",
            file_size=2 * 1024 * 1024,
        )

        # Owner cannot move vault document into personal root folder
        api_client.force_authenticate(user=user)
        owner_move = api_client.post(
            "/api/v1/actions/move/",
            {"document_ids": [str(owner_vault_doc.id)], "folder_ids": [], "destination_folder_id": None},
            format="json",
        )
        assert owner_move.status_code == status.HTTP_403_FORBIDDEN
        owner_vault_doc.refresh_from_db()
        assert owner_vault_doc.folder_id == vault_folder.id
        assert owner_vault_doc.folder.folder_type == Folder.FOLDER_TYPE_VAULT

        # Active collaborator cannot move their uploaded vault document into personal root folder
        api_client.force_authenticate(user=user2)
        active_move = api_client.post(
            "/api/v1/actions/move/",
            {"document_ids": [str(collab_vault_doc.id)], "folder_ids": [], "destination_folder_id": None},
            format="json",
        )
        assert active_move.status_code == status.HTTP_403_FORBIDDEN

        # Removed collaborator also cannot move their uploaded vault document
        membership.delete()
        removed_move = api_client.post(
            "/api/v1/actions/move/",
            {"document_ids": [str(collab_vault_doc.id)], "folder_ids": [], "destination_folder_id": None},
            format="json",
        )
        assert removed_move.status_code == status.HTTP_403_FORBIDDEN
        collab_vault_doc.refresh_from_db()
        assert collab_vault_doc.folder_id == vault_folder.id

    @patch("documents.views.fileserver_client.generate_upload_url", return_value="https://files.example/upload")
    def test_vault_document_role_permissions_copy_and_delete_constraints(
        self, _mock_upload_url, api_client, user, user2, admin_user, organization
    ):
        peer_collab = User.objects.create_user(
            username="peer@example.com",
            email="peer@example.com",
            password="password",
            organization=organization,
        )
        room = Dataroom.objects.create(
            name="Collaborative Deal Room",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        DataroomCollaborator.objects.create(dataroom=room, user=user2, invited_by=user)
        DataroomCollaborator.objects.create(dataroom=room, user=peer_collab, invited_by=user)

        vault_doc, _, _, _ = _create_v2_vault_document(dataroom=room, uploader=user2, name="collab-upload.pdf")
        _create_v2_vault_document(dataroom=room, uploader=user2, name="existing-name.pdf")

        # 1. Active uploader collaborator can rename and upload versions, but cannot copy or direct-delete
        api_client.force_authenticate(user=user2)
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"name": "collab-renamed.pdf", "description": "Updated by uploader"},
            format="json",
        ).status_code == status.HTTP_200_OK
        assert api_client.post(
            f"/api/v1/uploads/document/{vault_doc.id}/versions/request/",
            {"file_name": "v2.pdf", "file_size": 1024},
            format="json",
        ).status_code == status.HTTP_200_OK
        assert api_client.post(f"/api/v1/documents/{vault_doc.id}/copy/").status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.delete(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_400_BAD_REQUEST

        # 2. Active peer collaborator can read, but cannot modify, copy, or delete
        api_client.force_authenticate(user=peer_collab)
        assert api_client.get(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_200_OK
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"description": "Updated by peer"},
            format="json",
        ).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.post(
            f"/api/v1/uploads/document/{vault_doc.id}/versions/request/",
            {"file_name": "peer-v2.pdf", "file_size": 1024},
            format="json",
        ).status_code == status.HTTP_403_FORBIDDEN
        assert api_client.post(f"/api/v1/documents/{vault_doc.id}/copy/").status_code == status.HTTP_403_FORBIDDEN
        assert api_client.delete(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_403_FORBIDDEN

        # 3. Dataroom owner can rename & upload versions; duplicate rename returns 400 (not 500)
        api_client.force_authenticate(user=user)
        dup_resp = api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"name": "existing-name.pdf"},
            format="json",
        )
        assert dup_resp.status_code == status.HTTP_400_BAD_REQUEST

        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"name": "owner-renamed.pdf", "description": "Updated by owner"},
            format="json",
        ).status_code == status.HTTP_200_OK
        assert api_client.post(
            f"/api/v1/uploads/document/{vault_doc.id}/versions/request/",
            {"file_name": "owner-v2.pdf", "file_size": 1024},
            format="json",
        ).status_code == status.HTTP_200_OK
        assert api_client.post(f"/api/v1/documents/{vault_doc.id}/copy/").status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.delete(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_400_BAD_REQUEST

        # 4. Org admin can modify vault doc, but cannot copy or direct-delete
        api_client.force_authenticate(user=admin_user)
        assert api_client.patch(
            f"/api/v1/documents/{vault_doc.id}/",
            {"description": "Updated by admin"},
            format="json",
        ).status_code == status.HTTP_200_OK
        assert api_client.post(f"/api/v1/documents/{vault_doc.id}/copy/").status_code == status.HTTP_400_BAD_REQUEST
        assert api_client.delete(f"/api/v1/documents/{vault_doc.id}/").status_code == status.HTTP_400_BAD_REQUEST

        vault_doc.refresh_from_db()
        assert vault_doc.deleted_at is None
        assert Document.objects.filter(folder=vault_doc.folder).count() == 2

    def test_owner_cannot_attach_vault_document_to_another_dataroom(
        self, api_client, user, organization
    ):
        room_a = Dataroom.objects.create(
            name="Room A",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        room_b = Dataroom.objects.create(
            name="Room B",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        vault_doc, _, _, _ = _create_v2_vault_document(dataroom=room_a, uploader=user)

        api_client.force_authenticate(user=user)
        attach_resp = api_client.post(
            f"/api/v1/datarooms/{room_b.id}/add-content/",
            {"document_ids": [str(vault_doc.id)]},
            format="json",
        )
        assert attach_resp.status_code == status.HTTP_403_FORBIDDEN
        assert not DataroomDocument.objects.filter(dataroom=room_b, document=vault_doc).exists()

    @patch("cloudfiles.views.import_from_cloud_task.delay")
    def test_cloud_import_version_and_refresh_enforce_dataroom_vault_quota(
        self, mock_delay, api_client, user, user2, organization
    ):
        # Owner and original uploader both have full 1 MB personal quotas
        for member in (user, user2):
            member.custom_file_size_quota_mb = 1
            member.total_document_size = 1024 * 1024
            member.save(update_fields=["custom_file_size_quota_mb", "total_document_size"])

        room = Dataroom.objects.create(
            name="Cloud Quota Room",
            organization=organization,
            created_by=user,
            storage_version=2,
            storage_quota_mb=2,
        )
        vault_doc, v1, _, _ = _create_v2_vault_document(
            dataroom=room,
            uploader=user2,
            name="cloud-vault.pdf",
            file_size=500 * 1024,
        )
        conn = CloudConnection.objects.create(
            user=user,
            provider="google_drive",
            email="owner@example.com",
            access_token="token_owner",
        )
        v1.metadata = {
            "cloud_import": {
                "provider": "google_drive",
                "connection_id": str(conn.id),
                "file_id": "remote_file_1",
            }
        }
        v1.save(update_fields=["metadata"])

        api_client.force_authenticate(user=user)

        # Oversize cloud version (> 2 MB dataroom quota) is rejected at pre-flight
        oversize_resp = api_client.post(
            f"/api/v1/cloud/documents/{vault_doc.id}/import_version/",
            {
                "connection_id": str(conn.id),
                "file_id": "remote_file_big",
                "file_name": "cloud-vault-v2.pdf",
                "file_size": 3 * 1024 * 1024,
            },
            format="json",
        )
        assert oversize_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "dataroom storage limit" in str(oversize_resp.data).lower()

        # In-quota cloud version (1.5 MB <= 2 MB room quota) succeeds even though personal quota is full
        ok_resp = api_client.post(
            f"/api/v1/cloud/documents/{vault_doc.id}/import_version/",
            {
                "connection_id": str(conn.id),
                "file_id": "remote_file_ok",
                "file_name": "cloud-vault-v2.pdf",
                "file_size": int(1.5 * 1024 * 1024),
            },
            format="json",
        )
        assert ok_resp.status_code == status.HTTP_202_ACCEPTED
        assert mock_delay.called

        # Cloud refresh succeeds for vault doc even when personal quota is full
        refresh_resp = api_client.post(f"/api/v1/cloud/documents/{vault_doc.id}/refresh/")
        assert refresh_resp.status_code == status.HTTP_202_ACCEPTED

    @patch("documents.services.fileserver_client.delete_file")
    @patch("documents.services.fileserver_client.generate_upload_url", return_value="http://files/upload")
    @patch("documents.services._route_document_for_processing")
    @patch("documents.services.requests.put")
    def test_process_imported_file_for_vault_doc_checks_dataroom_quota_without_mutating_personal_quota(
        self, mock_put, _mock_route, _mock_upload_url, mock_fs_delete, user, user2, organization
    ):
        mock_put.return_value.raise_for_status = MagicMock()
        user2.custom_file_size_quota_mb = 1
        user2.total_document_size = 500 * 1024
        user2.save(update_fields=["custom_file_size_quota_mb", "total_document_size"])

        room = Dataroom.objects.create(
            name="Process Vault Room",
            organization=organization,
            created_by=user,
            storage_version=2,
            storage_quota_mb=2,
        )
        vault_doc, v1, _, _ = _create_v2_vault_document(
            dataroom=room,
            uploader=user2,
            name="vault-cloud.pdf",
            file_size=500 * 1024,
        )
        v2 = DocumentVersion.objects.create(
            document=vault_doc,
            version_number=2,
            is_primary=True,
            file_size=500 * 1024,
        )
        v1.is_primary = False
        v1.save(update_fields=["is_primary"])

        # Actual downloaded size exceeding dataroom quota raises QuotaExceededError and cleans up uploaded file
        oversize_data = {
            "name": "vault-cloud.pdf",
            "content": io.BytesIO(b"x" * 10),
            "size": 3 * 1024 * 1024,
            "etag_or_rev": "rev-oversize",
        }
        with pytest.raises(QuotaExceededError):
            process_imported_file(vault_doc, oversize_data, version_id=v2.id)
        mock_fs_delete.assert_called_once()

        # In-quota actual size (1.5 MB) succeeds and leaves uploader's personal quota untouched
        ok_data = {
            "name": "vault-cloud.pdf",
            "content": io.BytesIO(b"x" * 10),
            "size": int(1.5 * 1024 * 1024),
            "etag_or_rev": "rev-ok",
        }
        process_imported_file(vault_doc, ok_data, version_id=v2.id)

        user2.refresh_from_db()
        assert user2.total_document_size == 500 * 1024
        v2.refresh_from_db()
        assert v2.file_size == int(1.5 * 1024 * 1024)
        assert mock_put.call_args.kwargs.get("timeout") == (10, 120)

    def test_unlinked_vault_document_rejected_on_version_request_and_cloud_import(
        self, api_client, admin_user, organization
    ):
        root_folder = Folder.objects.get_root_for_org(organization)
        vault_root, _ = Folder.objects.get_or_create(
            name="__datarooms__",
            organization=organization,
            parent=root_folder,
            defaults={"created_by": None, "folder_type": Folder.FOLDER_TYPE_VAULT},
        )
        orphan_room_folder = Folder.get_or_create_vault_subfolder(
            organization=organization,
            parent=vault_root,
            name="Unlinked_Room",
        )[0]
        orphan_doc = Document.objects.create(
            name="unlinked-vault.pdf",
            type="pdf",
            organization=organization,
            created_by=admin_user,
            folder=orphan_room_folder,
            storage_key=f"{organization.id}/aa/bb/unlinked-vault.pdf",
            original_storage_key=f"{organization.id}/aa/bb/unlinked-vault.pdf",
            file_size=1024,
            status="ready",
        )
        DocumentVersion.objects.create(
            document=orphan_doc,
            version_number=1,
            is_primary=True,
            storage_key=orphan_doc.storage_key,
            original_storage_key=orphan_doc.original_storage_key,
            file_size=1024,
        )
        conn = CloudConnection.objects.create(
            user=admin_user,
            provider="google_drive",
            email="admin@example.com",
            access_token="token_admin",
        )

        api_client.force_authenticate(user=admin_user)

        ver_resp = api_client.post(
            f"/api/v1/uploads/document/{orphan_doc.id}/versions/request/",
            {"file_name": "v2.pdf", "file_size": 512},
            format="json",
        )
        assert ver_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "not linked to any active dataroom" in str(ver_resp.data).lower()

        cloud_resp = api_client.post(
            f"/api/v1/cloud/documents/{orphan_doc.id}/import_version/",
            {
                "connection_id": str(conn.id),
                "file_id": "remote_file_orphan",
                "file_name": "v2.pdf",
                "file_size": 512,
            },
            format="json",
        )
        assert cloud_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert "not linked to any active dataroom" in str(cloud_resp.data).lower()

    @patch("documents.services.fileserver_client.delete_file")
    @patch("documents.services.fileserver_client.generate_upload_url", return_value="http://files/upload")
    @patch("documents.services.requests.put")
    def test_process_imported_file_cleans_up_uploaded_object_on_transaction_error(
        self, mock_put, _mock_upload_url, mock_fs_delete, user, organization
    ):
        mock_put.return_value.raise_for_status = MagicMock()
        doc = Document.objects.create(
            name="personal.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=None,
            file_size=100,
            status="uploading",
        )
        file_data = {
            "name": "personal.pdf",
            "content": io.BytesIO(b"payload"),
            "size": 7,
            "etag_or_rev": "rev-err",
        }
        # Missing version_id causes DocumentVersion.DoesNotExist inside the atomic block
        with pytest.raises(DocumentVersion.DoesNotExist):
            process_imported_file(doc, file_data, version_id="01NONEXISTENTVERSIONID00000")
        mock_fs_delete.assert_called_once()
