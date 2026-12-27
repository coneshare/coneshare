import os
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.test import APIClient

from core.models import Organization, User
from datarooms.models import Dataroom, DataroomDocument, DataroomFolder, DataroomItemOrder
from datarooms.serializers import DataroomFolderSerializer
from datarooms.services import (
    get_dataroom_storage_used_bytes,
    is_direct_upload_dataroom_document,
    sync_dataroom_folder_rename,
    touch_dataroom,
    touch_dataroom_folder_ancestors,
)
from datarooms.utils import get_dataroom_storage_folder_name
from documents.models import Document, Folder, DocumentPage
from documents.services import recalculate_user_document_size, is_dataroom_vault_document
from sharelinks.models import DataroomVisit, ShareLink, ShareLinkDataroomSetting, ViewSession, PageView

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def mock_dataroom_fileserver_get_info():
    with patch('datarooms.views.fileserver_client.get_file_info') as mock_info:
        def side_effect(storage_key):
            if 'overflow.pdf' in storage_key:
                return {'exists': True, 'size': 5 * 1024 * 1024}
            if 'big_deal_deck.pdf' in storage_key:
                return {'exists': True, 'size': 50 * 1024 * 1024}
            if 'sub_doc.pdf' in storage_key:
                return {'exists': True, 'size': 1 * 1024 * 1024}
            if 'doc.pdf' in storage_key:
                return {'exists': True, 'size': 2 * 1024 * 1024}
            if 'test_file.pdf' in storage_key:
                return {'exists': True, 'size': 331697}
            if 'orphan_file.pdf' in storage_key:
                return {'exists': True, 'size': 2048}
            if 'temp.txt' in storage_key:
                return {'exists': True, 'size': 12}
            return {'exists': True, 'size': 1024}

        mock_info.side_effect = side_effect
        yield mock_info


class TestDataroomViewSet:
    def test_list_datarooms_scoped_to_user(self, api_client, user, user2, organization):
        """
        Test retrieving datarooms is scoped to the user who created them.
        """
        Dataroom.objects.create(name="My Dataroom", organization=organization, created_by=user)
        Dataroom.objects.create(name="Other's Dataroom", organization=organization, created_by=user2)

        response = api_client.get('/api/v1/datarooms/')
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]['name'] == "My Dataroom"

    def test_list_datarooms_ordered_by_created_at_desc(self, api_client, user, organization):
        """
        Test that datarooms are returned in descending order of creation time (newest first).
        """
        dr1 = Dataroom.objects.create(name="First Room", organization=organization, created_by=user)
        dr2 = Dataroom.objects.create(name="Second Room", organization=organization, created_by=user)
        dr3 = Dataroom.objects.create(name="Third Room", organization=organization, created_by=user)

        Dataroom.objects.filter(id=dr1.id).update(created_at=timezone.now() - timedelta(days=2))
        Dataroom.objects.filter(id=dr2.id).update(created_at=timezone.now() - timedelta(days=1))
        Dataroom.objects.filter(id=dr3.id).update(created_at=timezone.now())

        response = api_client.get('/api/v1/datarooms/')
        assert response.status_code == status.HTTP_200_OK
        names = [item['name'] for item in response.data]
        assert names == ["Third Room", "Second Room", "First Room"]

    def test_create_dataroom(self, api_client, user, organization):
        """Test creating a new dataroom."""
        assert Dataroom.objects.count() == 0
        data = {'name': 'New API Dataroom'}
        response = api_client.post('/api/v1/datarooms/', data)

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data['name'] == 'New API Dataroom'
        assert Dataroom.objects.count() == 1

        dataroom = Dataroom.objects.first()
        assert dataroom.organization == organization
        assert dataroom.created_by == user

    def test_update_dataroom_branding_fields(self, api_client, dataroom):
        url = f'/api/v1/datarooms/{dataroom.id}/'
        response = api_client.patch(url, {
            "brand_primary_color": "#112233",
            "brand_secondary_color": "#445566",
            "brand_accent_color": "#778899AA",
            "show_file_index": False,
        }, format="json")

        assert response.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert dataroom.brand_primary_color == "#112233"
        assert dataroom.brand_secondary_color == "#445566"
        assert dataroom.brand_accent_color == "#778899AA"
        assert dataroom.show_file_index is False

    def test_update_dataroom_branding_invalid_color_fails(self, api_client, dataroom):
        url = f'/api/v1/datarooms/{dataroom.id}/'
        response = api_client.patch(url, {"brand_primary_color": "blue"}, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "brand_primary_color" in response.data

    def test_remove_dataroom_banner(self, api_client, dataroom):
        dataroom.branding_banner = SimpleUploadedFile("banner.jpg", b"fake-image-bytes", content_type="image/jpeg")
        dataroom.save()
        assert dataroom.branding_banner

        url = f'/api/v1/datarooms/{dataroom.id}/'
        response = api_client.patch(url, {"remove_branding_banner": True}, format="multipart")
        assert response.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert not dataroom.branding_banner

    def test_retrieve_dataroom_detail(self, api_client, dataroom, document):
        """Test retrieving a specific dataroom's contents."""
        # Add a document and a folder to the dataroom root
        dataroom_document = DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=None, name=document.name)
        DataroomFolder.objects.create(dataroom=dataroom, name="Subfolder", parent=None)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=dataroom.created_by)
        session = ViewSession.objects.create(share_link=link)
        DataroomVisit.objects.create(view_session=session, dataroom_document=dataroom_document)

        response = api_client.get(f'/api/v1/datarooms/{dataroom.id}/')
        assert response.status_code == status.HTTP_200_OK

        data = response.json()
        assert data['id'] == str(dataroom.id)
        assert len(data['items']) == 2
        assert data['items'][0]['type'] == 'folder'
        assert data['items'][1]['type'] == 'document'
        assert data['items'][1]['dataroom_view_count'] == 1

    def test_cannot_access_other_users_dataroom_folders(self, api_client, user2, organization):
        """A user cannot list or retrieve folders from a dataroom created by another user."""
        other_dataroom = Dataroom.objects.create(name="Other DR", organization=organization, created_by=user2)
        other_folder = DataroomFolder.objects.create(name="Other Folder", dataroom=other_dataroom)

        # 1. Test listing: should not appear in the general list
        list_url = '/api/v1/dataroom-folders/'
        response = api_client.get(list_url)
        assert response.status_code == status.HTTP_200_OK
        assert not any(f['id'] == str(other_folder.id) for f in response.data)

        # 2. Test direct retrieval: should return 404
        retrieve_url = f'/api/v1/dataroom-folders/{other_folder.id}/'
        response = api_client.get(retrieve_url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_retrieve_folder_contents_is_performant(self, api_client, dataroom, organization, user, django_assert_num_queries):
        """
        Test retrieving a nested folder's contents to check for N+1 query problems,
        especially in the ancestor retrieval logic.
        """
        # Create a nested folder structure to test ancestor lookups
        level1 = DataroomFolder.objects.create(dataroom=dataroom, name="Level 1")
        level2 = DataroomFolder.objects.create(dataroom=dataroom, name="Level 2", parent=level1)
        target_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Target", parent=level2)

        # Create 5 documents in the target folder
        for i in range(5):
            doc = Document.objects.create(name=f"Doc {i}", organization=organization, created_by=user)
            DataroomDocument.objects.create(dataroom=dataroom, document=doc, folder=target_folder, name=doc.name)

        # The number of queries should remain constant regardless of document count.
        # Current expected queries:
        # 1 (get folder + dataroom + parent + source_folder via select_related) + 1 (get children)
        # + 1 (get documents) + 1 (for remaining ancestor level1) + 1 (check item-order rows for this scope) = 5
        with django_assert_num_queries(5):
            url = f'/api/v1/dataroom-folders/{target_folder.id}/'
            response = api_client.get(url)
            print(response.json()['ancestors'])
            assert response.status_code == status.HTTP_200_OK
            assert len(response.json()['documents']) == 5
            assert len(response.json()['ancestors']) == 2

    def test_delete_dataroom_permission_denied(self, api_client, user2, organization):
        """Test that a user cannot delete another user's dataroom."""
        dataroom_by_user2 = Dataroom.objects.create(
            organization=organization,
            created_by=user2,
            name="User2's Dataroom"
        )

        response = api_client.delete(f'/api/v1/datarooms/{dataroom_by_user2.id}/')
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert Dataroom.objects.filter(id=dataroom_by_user2.id).exists()

    def test_delete_dataroom_success(self, api_client, dataroom):
        """Test a user can delete their own dataroom."""
        dataroom_id = dataroom.id
        response = api_client.delete(f'/api/v1/datarooms/{dataroom.id}/')

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not Dataroom.objects.filter(id=dataroom_id).exists()

    @patch('documents.services.fileserver_client.delete_file')
    def test_delete_dataroom_with_direct_upload_quota_balance(self, mock_fs_delete, api_client, dataroom, user):
        """
        Reproduction Test:
        1. New user with 0 documents, total_document_size = 0.
        2. Create dataroom and upload a file (~331KB).
        3. Delete the dataroom.
        4. User's total_document_size must be 0, not -331697.
        """
        user.total_document_size = 0
        user.save()

        file_size = 331697
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f"{dataroom.organization.id}/uploads/test_file.pdf",
            'unique_name': 'test_file.pdf',
            'file_size': file_size,
            'content_type': 'application/pdf',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        user.refresh_from_db()
        assert user.total_document_size == 0

        # Delete dataroom
        res_delete = api_client.delete(f'/api/v1/datarooms/{dataroom.id}/')
        assert res_delete.status_code == status.HTTP_204_NO_CONTENT

        user.refresh_from_db()
        assert user.total_document_size == 0, f"Expected total_document_size to be 0, got {user.total_document_size}"

    @patch('documents.services.fileserver_client.generate_upload_url', return_value='http://fileserver/upload')
    @patch('documents.services.fileserver_client.delete_file')
    def test_direct_upload_does_not_consume_user_personal_quota(self, mock_fs_delete, mock_fs_upload, api_client, user, organization):
        """
        Option A verification:
        A user has a 10 MB personal quota.
        The dataroom has a 500 MB capacity.
        Uploading a 50 MB file directly to the dataroom must NOT be blocked by the user's personal quota,
        must NOT increment the user's personal total_document_size, and must NOT block subsequent uploads
        to the user's personal workspace.
        """
        user.custom_file_size_quota_mb = 10
        user.total_document_size = 0
        user.save()

        dataroom = Dataroom.objects.create(
            name="Deal Dataroom",
            organization=organization,
            created_by=user,
            storage_quota_mb=500,
            storage_version=2
        )

        file_size = 50 * 1024 * 1024  # 50 MB (exceeds user's 10 MB personal quota)
        url_request = f'/api/v1/datarooms/{dataroom.id}/uploads/request/'
        data_request = {
            'file_name': 'big_deal_deck.pdf',
            'file_size': file_size,
        }
        res_req = api_client.post(url_request, data_request, format='json')
        assert res_req.status_code == status.HTTP_200_OK, f"Expected 200, got {res_req.status_code}: {res_req.data}"

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f"{dataroom.organization.id}/uploads/big_deal_deck.pdf",
            'unique_name': res_req.data.get('unique_name', 'big_deal_deck.pdf'),
            'file_size': file_size,
            'content_type': 'application/pdf',
        }

        res_fin = api_client.post(url_finalize, data_finalize, format='json')
        assert res_fin.status_code == status.HTTP_202_ACCEPTED

        # 1. User's personal total_document_size must remain 0
        user.refresh_from_db()
        assert user.total_document_size == 0, f"Expected user personal quota usage to be 0, got {user.total_document_size}"

        # 2. Recalculating user quota must also yield 0
        assert recalculate_user_document_size(user) == 0

        # 3. Dataroom's storage usage must record the 50 MB
        assert get_dataroom_storage_used_bytes(dataroom) == file_size

        # 4. User should still be able to upload to their personal workspace (5 MB <= 10 MB)
        res_personal = api_client.post('/api/v1/uploads/document/request/', {
            'file_name': 'personal_notes.pdf',
            'file_size': 5 * 1024 * 1024,
        }, format='json')
        assert res_personal.status_code == status.HTTP_200_OK

    @patch('documents.services.fileserver_client.generate_upload_url', return_value='http://fileserver/upload')
    @patch('documents.services.fileserver_client.delete_file')
    def test_legacy_v1_direct_upload_consumes_user_personal_quota(self, mock_fs_delete, mock_fs_upload, api_client, user, organization):
        """
        Legacy v1 verification:
        Legacy v1 datarooms store direct uploads under personal storage ('Dataroom Uploads').
        1. Direct upload request checks personal quota and blocks if exceeded.
        2. Successful v1 upload increments user.total_document_size.
        3. Recalculate includes legacy personal files.
        4. Upgrading the dataroom to v2 moves files to '__datarooms__' vault and frees personal quota upon recalculation.
        """
        user.custom_file_size_quota_mb = 10
        user.total_document_size = 0
        user.save()

        dataroom = Dataroom.objects.create(
            name="Legacy Room",
            organization=organization,
            created_by=user,
            storage_quota_mb=500,
            storage_version=1
        )

        # 1. Attempt upload that exceeds personal quota (15 MB > 10 MB) -> must fail with 400
        url_request = f'/api/v1/datarooms/{dataroom.id}/uploads/request/'
        res_fail = api_client.post(url_request, {'file_name': 'too_big.pdf', 'file_size': 15 * 1024 * 1024}, format='json')
        assert res_fail.status_code == status.HTTP_400_BAD_REQUEST
        assert "exceed your storage quota" in res_fail.data['detail']

        # 2. Upload a file at root and a file in a subfolder within personal quota
        file_size = 2 * 1024 * 1024
        res_ok = api_client.post(url_request, {'file_name': 'doc.pdf', 'file_size': file_size}, format='json')
        assert res_ok.status_code == status.HTTP_200_OK

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        res_fin = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/doc.pdf',
            'unique_name': res_ok.data.get('unique_name', 'doc.pdf'),
            'file_size': file_size,
            'content_type': 'application/pdf',
        }, format='json')
        assert res_fin.status_code == status.HTTP_202_ACCEPTED

        # Upload a second file inside a subfolder
        finance_folder = DataroomFolder.objects.create(dataroom=dataroom, name='Finance', created_by=user)
        subfolder_file_size = 1 * 1024 * 1024
        res_sub_req = api_client.post(url_request, {'file_name': 'sub_doc.pdf', 'file_size': subfolder_file_size, 'destination_folder_id': finance_folder.id}, format='json')
        assert res_sub_req.status_code == status.HTTP_200_OK

        res_sub_fin = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/sub_doc.pdf',
            'unique_name': res_sub_req.data.get('unique_name', 'sub_doc.pdf'),
            'file_size': subfolder_file_size,
            'content_type': 'application/pdf',
            'destination_folder_id': finance_folder.id
        }, format='json')
        assert res_sub_fin.status_code == status.HTTP_202_ACCEPTED

        total_uploaded = file_size + subfolder_file_size
        user.refresh_from_db()
        assert user.total_document_size == total_uploaded
        assert recalculate_user_document_size(user) == total_uploaded

        # 3. Upgrade dataroom to v2 (moves backing documents including subfolders to __datarooms__ vault)
        res_upgrade = api_client.post(f'/api/v1/datarooms/{dataroom.id}/upgrade-storage/')
        assert res_upgrade.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert dataroom.storage_version == 2

        # 4. Upgrading automatically recalculated and freed the uploader's personal quota
        user.refresh_from_db()
        assert user.total_document_size == 0
        assert recalculate_user_document_size(user) == 0

    @patch('documents.services.fileserver_client.delete_file')
    def test_delete_dataroom_with_shared_direct_upload_preserves_shared_document(self, mock_fs_delete, api_client, dataroom, user, organization):

        """
        Test that deleting a dataroom preserves backing documents that are also linked
        in another dataroom.
        """
        second_dataroom = Dataroom.objects.create(
            name="Second Dataroom",
            organization=organization,
            created_by=user
        )

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/shared_file.pdf',
            'unique_name': 'shared_file.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
        }

        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        doc = Document.objects.get(name='shared_file.pdf')

        # Link the document to the second dataroom as well
        DataroomDocument.objects.create(
            dataroom=second_dataroom,
            document=doc,
            name='shared_file.pdf'
        )

        # Delete the first dataroom
        res_delete = api_client.delete(f'/api/v1/datarooms/{dataroom.id}/')
        assert res_delete.status_code == status.HTTP_204_NO_CONTENT

        # The document and storage files must be preserved for second_dataroom
        assert Document.objects.filter(id=doc.id).exists()
        assert DataroomDocument.objects.filter(dataroom=second_dataroom, document=doc).exists()
        mock_fs_delete.assert_not_called()

    @patch('documents.services.fileserver_client.delete_file')
    def test_delete_dataroom_with_colliding_shared_documents_handles_name_collisions_gracefully(self, mock_fs_delete, api_client, dataroom, user, organization):
        """
        Test that delete_dataroom handles name collisions gracefully when relocating multiple
        surviving documents (with the same name in different subfolders) to the system vault.
        """
        from documents.models import Folder
        from datarooms.services import get_or_create_dataroom_storage_folder
        second_dataroom = Dataroom.objects.create(
            name="Second Dataroom",
            organization=organization,
            created_by=user
        )

        storage_folder = get_or_create_dataroom_storage_folder(dataroom)
        system_vault = storage_folder.parent

        # Create two physical subfolders in storage_folder
        sub1, _ = Folder.get_or_create_vault_subfolder(
            organization=organization,
            parent=storage_folder,
            name="Sub1",
        )
        sub2, _ = Folder.get_or_create_vault_subfolder(
            organization=organization,
            parent=storage_folder,
            name="Sub2",
        )

        # Create two physical documents with the same name in different subfolders
        doc1 = Document.objects.create(name="Contract.pdf", folder=sub1, created_by=user, organization=organization)
        doc2 = Document.objects.create(name="Contract.pdf", folder=sub2, created_by=user, organization=organization)

        # Link both to the dataroom being deleted as direct uploads
        DataroomDocument.objects.create(dataroom=dataroom, document=doc1, name="Contract.pdf", is_direct_upload=True)
        DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name="Contract.pdf", is_direct_upload=True)

        # Also link both to second_dataroom so they are preserved
        DataroomDocument.objects.create(dataroom=second_dataroom, document=doc1, name="Contract.pdf")
        DataroomDocument.objects.create(dataroom=second_dataroom, document=doc2, name="Contract.pdf")

        # Delete the first dataroom - should succeed with 204 without IntegrityError 500
        res_delete = api_client.delete(f'/api/v1/datarooms/{dataroom.id}/')
        assert res_delete.status_code == status.HTTP_204_NO_CONTENT

        # Both documents must still exist and be relocated under system_vault with distinct names
        doc1.refresh_from_db()
        doc2.refresh_from_db()
        assert doc1.folder == system_vault
        assert doc2.folder == system_vault
        assert doc1.name != doc2.name
        assert {doc1.name, doc2.name} == {"Contract.pdf", "Contract (2).pdf"}

    @patch('documents.services.fileserver_client.delete_file')
    def test_delete_dataroom_when_created_by_is_none(self, mock_fs_delete, api_client, dataroom, user):
        """
        Test that delete_dataroom cleans up storage and backing folders even if
        dataroom.created_by is None (e.g. user was deleted).
        """
        from datarooms.services import delete_dataroom

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        storage_key = f'{dataroom.organization.id}/uploads/orphan_file.pdf'
        data_finalize = {
            'storage_key': storage_key,
            'unique_name': 'orphan_file.pdf',
            'file_size': 2048,
            'content_type': 'application/pdf',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED
        doc = Document.objects.get(name='orphan_file.pdf')

        # Simulate user deletion where created_by is SET_NULL
        dataroom.created_by = None
        dataroom.save()

        delete_dataroom(dataroom)

        assert not Document.objects.filter(id=doc.id).exists()
        assert not Dataroom.objects.filter(id=dataroom.id).exists()
        mock_fs_delete.assert_called_with(storage_key)

    def test_add_content_to_dataroom(self, api_client, dataroom, document):
        """Test adding documents to a dataroom."""
        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        data = {'document_ids': [str(document.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document).exists()
        ddoc = DataroomDocument.objects.get(dataroom=dataroom, document=document)
        assert ddoc.name == document.name

    def test_add_content_exceeding_dataroom_storage_quota_is_rejected(self, api_client, dataroom, user, organization):
        """Test adding workspace content that would exceed dataroom storage_quota_mb is rejected with 400."""
        dataroom.storage_quota_mb = 10  # 10 MB cap
        dataroom.save(update_fields=['storage_quota_mb'])

        doc = Document.objects.create(
            name="Large Contract.pdf",
            organization=organization,
            created_by=user,
            file_size=15 * 1024 * 1024  # 15 MB
        )

        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response = api_client.post(url, {'document_ids': [str(doc.id)]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "storage limit" in response.json()['detail'].lower()
        assert not DataroomDocument.objects.filter(dataroom=dataroom, document=doc).exists()

    def test_upload_finalize_exceeding_dataroom_storage_quota_is_rejected(self, api_client, dataroom, user, organization):
        """Test that upload_finalize enforces dataroom storage_quota_mb under transaction lock."""
        dataroom.storage_quota_mb = 10  # 10 MB cap
        dataroom.save(update_fields=['storage_quota_mb'])

        # Pre-fill 8 MB
        existing_doc = Document.objects.create(
            name="Existing.pdf",
            organization=organization,
            created_by=user,
            file_size=8 * 1024 * 1024
        )
        DataroomDocument.objects.create(dataroom=dataroom, document=existing_doc, name="Existing.pdf")

        # Try to finalize an upload of 5 MB (total 13 MB > 10 MB)
        url = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data = {
            'storage_key': f'{dataroom.organization.id}/uploads/overflow.pdf',
            'unique_name': 'overflow.pdf',
            'file_size': 5 * 1024 * 1024,
            'content_type': 'application/pdf',
        }

        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "storage limit" in response.json()['detail'].lower()

    def test_add_folder_content_exceeding_dataroom_storage_quota_is_rejected(self, api_client, dataroom, user, organization):
        """Test adding workspace folder with documents that would exceed dataroom storage_quota_mb is rejected."""
        from documents.models import Folder
        dataroom.storage_quota_mb = 10  # 10 MB cap
        dataroom.save(update_fields=['storage_quota_mb'])

        root_folder = Folder.objects.get(name="__root__", organization=organization, parent=None)
        folder = Folder.objects.create(name="Contracts", parent=root_folder, created_by=user, organization=organization)
        subfolder = Folder.objects.create(name="2026", parent=folder, created_by=user, organization=organization)

        Document.objects.create(
            name="Contract A.pdf",
            folder=subfolder,
            organization=organization,
            created_by=user,
            file_size=12 * 1024 * 1024  # 12 MB > 10 MB
        )

        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response = api_client.post(url, {'folder_ids': [str(folder.id)]})

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "storage limit" in response.json()['detail'].lower()
        assert not DataroomFolder.objects.filter(dataroom=dataroom, name="Contracts").exists()

    def test_add_existing_document_to_another_folder_does_not_double_count_quota(self, api_client, dataroom, user, organization):
        """Test that linking an existing document into a second folder doesn't fail quota when space is available."""
        dataroom.storage_quota_mb = 10  # 10 MB cap
        dataroom.save(update_fields=['storage_quota_mb'])

        doc = Document.objects.create(
            name="Shared Doc.pdf",
            organization=organization,
            created_by=user,
            file_size=8 * 1024 * 1024  # 8 MB <= 10 MB
        )
        DataroomDocument.objects.create(dataroom=dataroom, document=doc, name="Shared Doc.pdf")

        # Create a second visual folder
        folder2 = DataroomFolder.objects.create(dataroom=dataroom, name="Folder 2")

        # Adding the same doc to Folder 2 adds 0 bytes of new physical storage
        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response = api_client.post(url, {'document_ids': [str(doc.id)], 'destination_folder_id': str(folder2.id)})

        assert response.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=doc).count() == 2

    def test_add_content_permission_denied_for_other_user_content(self, api_client, user, user2, document):
        """
        Test that a user cannot add documents or folders owned by another user
        to their dataroom.
        """
        # `document` is created by `user`
        assert document.created_by == user

        # `user2` creates a dataroom that they own
        dataroom_by_user2 = Dataroom.objects.create(name="User2's Dataroom", organization=user2.organization, created_by=user2)

        # `user2` logs in
        api_client.force_authenticate(user=user2)

        # `user2` tries to add `user`'s document to their dataroom
        url = f'/api/v1/datarooms/{dataroom_by_user2.id}/add-content/'
        data = {'document_ids': [str(document.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "You do not have permission" in response.data['detail']
        assert DataroomDocument.objects.count() == 0

    def test_add_content_updates_existing_share_links(self, api_client, dataroom, document, user):
        """
        Test that adding content to a dataroom automatically updates existing
        share links with the new item settings.
        """
        # 1. Create a share link for the dataroom while it's empty.
        link = ShareLink.objects.create(dataroom=dataroom, name="Existing Link", created_by=user)
        assert link.dataroom_settings.count() == 0

        # 2. Add a document to the dataroom via the API.
        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        data = {'document_ids': [str(document.id)]}
        response = api_client.post(url, data)
        assert response.status_code == status.HTTP_200_OK

        # 3. Verify the existing share link now has a setting for the new document.
        link.refresh_from_db()
        assert link.dataroom_settings.count() == 1
        setting = link.dataroom_settings.first()
        assert setting.dataroom_document.document == document

    def test_add_folder_content_to_dataroom(self, api_client, dataroom, user, organization, document):
        """Test adding a folder with its contents to a dataroom."""
        root_folder = Folder.objects.get_root_for_org(organization)
        source_folder = Folder.objects.create(name="Source", created_by=user, organization=organization, parent=root_folder)
        # Put the document inside the source folder
        document.folder = source_folder
        document.save()

        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        data = {'folder_ids': [str(source_folder.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert DataroomFolder.objects.filter(dataroom=dataroom, name="Source").exists()
        dataroom_folder = DataroomFolder.objects.get(dataroom=dataroom, name="Source")
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document, folder=dataroom_folder).exists()
        ddoc = DataroomDocument.objects.get(dataroom=dataroom, document=document, folder=dataroom_folder)
        assert ddoc.name == document.name

    def test_add_document_with_name_conflict_is_renamed(self, api_client, dataroom, document, user, organization):
        """
        Test adding a different document to a dataroom folder where a document with the
        same name already exists results in renaming.
        """
        root_folder = Folder.objects.get_root_for_org(organization)
        other_folder = Folder.objects.create(
            name="Other Folder", parent=root_folder, organization=organization, created_by=user
        )
        duplicate_name_doc = Document.objects.create(
            name=document.name,
            folder=other_folder,
            organization=organization,
            created_by=user,
            file_size=1024,
        )

        # 1. Add the first document.
        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response1 = api_client.post(url, {'document_ids': [str(document.id)]})
        assert response1.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, name=document.name).count() == 1

        # 2. Add a distinct document with the same name to the same location.
        response2 = api_client.post(url, {'document_ids': [str(duplicate_name_doc.id)]})
        assert response2.status_code == status.HTTP_200_OK

        # 3. Verify both documents exist and the second one is renamed.
        assert DataroomDocument.objects.filter(dataroom=dataroom).count() == 2
        base, ext = os.path.splitext(document.name)
        new_name = f"{base} (2){ext}"
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=duplicate_name_doc, name=new_name).exists()

    def test_readding_same_document_to_same_scope_is_idempotent(self, api_client, dataroom, document):
        """
        Re-adding the exact same Document to the same (dataroom, destination_folder) scope
        skips duplicate creation at both root and subfolder instead of cloning or throwing 500.
        """
        from datarooms.models import DataroomItemOrder

        dest_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Dest")
        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'

        # Root scope: first add succeeds, second add skips without creating "(2)".
        assert api_client.post(url, {'document_ids': [str(document.id)]}).status_code == status.HTTP_200_OK
        root_ddoc = DataroomDocument.objects.get(dataroom=dataroom, document=document, folder=None)
        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=None,
            item_type=DataroomItemOrder.ITEM_TYPE_DOCUMENT,
            dataroom_document=root_ddoc,
            position=0,
        )

        res_root_again = api_client.post(url, {'document_ids': [str(document.id)]})
        assert res_root_again.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document, folder=None).count() == 1
        assert DataroomItemOrder.objects.filter(dataroom=dataroom, parent_folder=None).count() == 1

        # Subfolder scope: first add succeeds, second add returns 200 (not IntegrityError -> 500).
        sub_payload = {'document_ids': [str(document.id)], 'destination_folder_id': str(dest_folder.id)}
        assert api_client.post(url, sub_payload).status_code == status.HTTP_200_OK
        res_sub_again = api_client.post(url, sub_payload)
        assert res_sub_again.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document, folder=dest_folder).count() == 1

    def test_add_folder_without_sync_deduplicates_conflicting_folder_name(
        self, api_client, dataroom, user, organization
    ):
        """Adding an unsynced folder to a scope that already has a same-named folder renames cleanly."""
        root_folder = Folder.objects.get_root_for_org(organization)
        source_folder = Folder.objects.create(
            name="Legal", created_by=user, organization=organization, parent=root_folder
        )
        DataroomFolder.objects.create(dataroom=dataroom, name="Legal", created_by=user)

        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response = api_client.post(
            url,
            {'folder_ids': [str(source_folder.id)], 'sync_folders': False},
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK
        root_names = list(
            DataroomFolder.objects.filter(dataroom=dataroom, parent=None)
            .order_by('name')
            .values_list('name', flat=True)
        )
        assert root_names == ["Legal", "Legal (2)"]

    def test_add_content_deduplicates_request_ids_and_skips_existing_docs_for_quota(
        self, api_client, dataroom, user, organization
    ):
        """Repeated IDs in one request don't trigger 403 and existing docs don't break mixed payloads under quota."""
        dataroom.storage_quota_mb = 10
        dataroom.save(update_fields=['storage_quota_mb'])

        existing_doc = Document.objects.create(
            name="Existing.pdf", organization=organization, created_by=user, file_size=6 * 1024 * 1024
        )
        DataroomDocument.objects.create(dataroom=dataroom, document=existing_doc, name=existing_doc.name)

        new_doc = Document.objects.create(
            name="New.pdf", organization=organization, created_by=user, file_size=3 * 1024 * 1024
        )
        root_folder = Folder.objects.get_root_for_org(organization)
        source_folder = Folder.objects.create(
            name="Sub", created_by=user, organization=organization, parent=root_folder
        )

        url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        response = api_client.post(
            url,
            {
                'document_ids': [str(existing_doc.id), str(existing_doc.id), str(new_doc.id)],
                'folder_ids': [str(source_folder.id), str(source_folder.id)],
                'sync_folders': False,
            },
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=existing_doc).count() == 1
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=new_doc).count() == 1
        assert DataroomFolder.objects.filter(dataroom=dataroom, name="Sub").count() == 1

    def test_add_same_document_to_multiple_locations(self, api_client, dataroom, document):
        """
        Test that the same source document can be added to multiple locations
        (e.g., root and a subfolder) inside a dataroom.
        """
        # 1. Create a destination folder in the dataroom.
        dest_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")

        # 2. Add the document to the root of the dataroom.
        add_to_root_url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        add_to_root_data = {'document_ids': [str(document.id)]}
        api_client.post(add_to_root_url, add_to_root_data)

        # 3. Add the same document to the destination folder.
        add_to_folder_url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        add_to_folder_data = {
            'document_ids': [str(document.id)],
            'destination_folder_id': str(dest_folder.id)
        }
        api_client.post(add_to_folder_url, add_to_folder_data)

        # 4. Assert that two DataroomDocument entries now exist for the same source document.
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document).count() == 2
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document, folder=None).exists()
        assert DataroomDocument.objects.filter(dataroom=dataroom, document=document, folder=dest_folder).exists()

    def test_remove_content_from_dataroom(self, api_client, dataroom, document):
        """Test removing content from a dataroom."""
        dd = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        assert DataroomDocument.objects.count() == 1

        url = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data = {'dataroom_document_ids': [str(dd.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert DataroomDocument.objects.count() == 0

    def test_remove_document_from_dataroom_by_document_id(self, api_client, dataroom, document):
        """Test removing a document using workspace Document.id in dataroom_document_ids."""
        dd = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        assert DataroomDocument.objects.count() == 1

        url = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data = {'dataroom_document_ids': [str(document.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert DataroomDocument.objects.count() == 0

    def test_remove_document_with_wrong_key_returns_clean_400(self, api_client, dataroom, document):
        """When client sends wrong keys (e.g. document_ids instead of dataroom_document_ids), return clean 400."""
        url = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data = {'document_ids': [str(document.id)]}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        err_msg = str(response.json())
        assert "Either 'dataroom_document_ids' or 'dataroom_folder_ids' must be provided" in err_msg

    def test_remove_content_with_empty_payload_returns_400(self, api_client, dataroom):
        """Test that removing content with no IDs returns 400 Bad Request."""
        url = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        response = api_client.post(url, {'dataroom_document_ids': []})
        assert response.status_code == status.HTTP_400_BAD_REQUEST



    def test_move_document_to_folder(self, api_client, dataroom, document):
        """Test moving a document into a folder within a dataroom."""
        dataroom_doc = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        dataroom_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")

        url = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        data = {
            'dataroom_document_ids': [str(dataroom_doc.id)],
            'destination_folder_id': str(dataroom_folder.id)
        }
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        dataroom_doc.refresh_from_db()
        assert dataroom_doc.folder == dataroom_folder

    def test_move_folder_to_root(self, api_client, dataroom):
        """Test moving a folder back to the dataroom root."""
        parent = DataroomFolder.objects.create(dataroom=dataroom, name="Parent")
        child = DataroomFolder.objects.create(dataroom=dataroom, name="Child", parent=parent)

        url = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        data = {
            'dataroom_folder_ids': [str(child.id)],
            'destination_folder_id': ''
        }
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        child.refresh_from_db()
        assert child.parent is None

    def test_move_folder_into_itself_fails(self, api_client, dataroom):
        """Test that moving a folder into itself is not allowed."""
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Folder")
        url = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        data = {
            'dataroom_folder_ids': [str(folder.id)],
            'destination_folder_id': str(folder.id)
        }
        response = api_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_move_folder_with_conflict_resolves_name(self, api_client, dataroom):
        """Test that moving a folder into a location with a name conflict results in renaming."""
        folder_to_move = DataroomFolder.objects.create(dataroom=dataroom, name="My Folder")
        destination_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")
        
        # Create conflicting folders in the destination
        DataroomFolder.objects.create(dataroom=dataroom, parent=destination_folder, name="My Folder")
        DataroomFolder.objects.create(dataroom=dataroom, parent=destination_folder, name="My Folder (2)")

        url = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        data = {
            'dataroom_folder_ids': [str(folder_to_move.id)],
            'destination_folder_id': str(destination_folder.id)
        }
        response = api_client.post(url, data)
        
        assert response.status_code == status.HTTP_200_OK
        folder_to_move.refresh_from_db()
        assert folder_to_move.parent == destination_folder
        assert folder_to_move.name == "My Folder (3)"

    def test_reorder_items_mixed_root_success(self, api_client, dataroom, document, user, organization):
        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)
        folder_a = DataroomFolder.objects.create(dataroom=dataroom, name="A")
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        folder_b = DataroomFolder.objects.create(dataroom=dataroom, name="B")
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name)
        dataroom.show_file_index = True
        dataroom.save(update_fields=["show_file_index"])

        url = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        response = api_client.post(url, {
            "ordered_items": [
                {"type": "document", "id": str(ddoc2.id)},
                {"type": "folder", "id": str(folder_b.id)},
                {"type": "document", "id": str(ddoc1.id)},
                {"type": "folder", "id": str(folder_a.id)},
            ],
        }, format="json")

        assert response.status_code == status.HTTP_200_OK
        assert DataroomItemOrder.objects.filter(dataroom=dataroom, parent_folder__isnull=True).count() == 4
        ordered_rows = list(
            DataroomItemOrder.objects.filter(dataroom=dataroom, parent_folder__isnull=True)
            .order_by("position")
        )
        assert ordered_rows[0].item_type == DataroomItemOrder.ITEM_TYPE_DOCUMENT
        assert str(ordered_rows[0].dataroom_document_id) == str(ddoc2.id)
        assert ordered_rows[1].item_type == DataroomItemOrder.ITEM_TYPE_FOLDER
        assert str(ordered_rows[1].folder_id) == str(folder_b.id)
        assert ordered_rows[2].item_type == DataroomItemOrder.ITEM_TYPE_DOCUMENT
        assert str(ordered_rows[2].dataroom_document_id) == str(ddoc1.id)
        assert ordered_rows[3].item_type == DataroomItemOrder.ITEM_TYPE_FOLDER
        assert str(ordered_rows[3].folder_id) == str(folder_a.id)

    def test_reorder_items_requires_full_scope_ids(self, api_client, dataroom, document):
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="A")
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        dataroom.show_file_index = True
        dataroom.save(update_fields=["show_file_index"])

        url = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        response = api_client.post(url, {
            "ordered_items": [
                {"type": "folder", "id": str(folder.id)},
            ],
        }, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "ordered_items" in response.data["detail"]

    def test_dataroom_root_items_excludes_soft_deleted_documents(self, api_client, dataroom, document, user, organization):
        doc_active = document
        doc_trashed = Document.objects.create(name="Trashed Doc", organization=organization, created_by=user, deleted_at=timezone.now())
        ddoc_active = DataroomDocument.objects.create(dataroom=dataroom, document=doc_active, name=doc_active.name)
        ddoc_trashed = DataroomDocument.objects.create(dataroom=dataroom, document=doc_trashed, name=doc_trashed.name)

        # 1. Check GET /api/v1/datarooms/{id}/ does not return trashed document in items
        detail_url = f'/api/v1/datarooms/{dataroom.id}/'
        detail_res = api_client.get(detail_url)
        assert detail_res.status_code == status.HTTP_200_OK
        returned_item_ids = [item['id'] for item in detail_res.data['items']]
        assert str(ddoc_active.id) in returned_item_ids
        assert str(ddoc_trashed.id) not in returned_item_ids

        # 2. Check reorder-items succeeds when passing only active items returned from detail
        reorder_url = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        reorder_res = api_client.post(reorder_url, {
            "ordered_items": [
                {"type": "document", "id": str(ddoc_active.id)},
            ],
        }, format="json")
        assert reorder_res.status_code == status.HTTP_200_OK

    def test_reorder_items_other_user_dataroom_returns_404(self, api_client, user2, organization, document):
        other_room = Dataroom.objects.create(name="Other", organization=organization, created_by=user2)
        ddoc = DataroomDocument.objects.create(dataroom=other_room, document=document, name=document.name)

        url = f'/api/v1/datarooms/{other_room.id}/reorder-items/'
        response = api_client.post(url, {
            "ordered_items": [
                {"type": "document", "id": str(ddoc.id)},
            ],
        }, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_reorder_items_works_when_file_index_disabled(self, api_client, dataroom, document):
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        assert dataroom.show_file_index is True
        dataroom.show_file_index = False
        dataroom.save(update_fields=["show_file_index"])

        url = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        response = api_client.post(url, {
            "ordered_items": [
                {"type": "document", "id": str(ddoc.id)},
            ],
        }, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert DataroomItemOrder.objects.filter(
            dataroom=dataroom,
            parent_folder__isnull=True,
            dataroom_document=ddoc,
            position=0,
        ).exists()

        # Check that GET detail endpoint returns items with position and respects custom order
        detail_res = api_client.get(f'/api/v1/datarooms/{dataroom.id}/')
        assert detail_res.status_code == status.HTTP_200_OK
        assert detail_res.data["items"][0]["id"] == str(ddoc.id)
        assert detail_res.data["items"][0]["position"] == 0

    def test_dataroom_folder_retrieve_preserves_item_order_when_file_index_disabled(self, api_client, dataroom, document, user, organization):
        parent_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Parent", parent=None)
        sub_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Sub", parent=parent_folder)
        doc2 = Document.objects.create(name="Doc In Folder", organization=organization, created_by=user)
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name, folder=parent_folder)
        dataroom.show_file_index = False
        dataroom.save(update_fields=["show_file_index"])

        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=parent_folder,
            item_type=DataroomItemOrder.ITEM_TYPE_DOCUMENT,
            dataroom_document=ddoc,
            position=0,
        )
        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=parent_folder,
            item_type=DataroomItemOrder.ITEM_TYPE_FOLDER,
            folder=sub_folder,
            position=1,
        )

        folder_url = f'/api/v1/dataroom-folders/{parent_folder.id}/'
        response = api_client.get(folder_url)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["items"][0]["type"] == "document"
        assert response.data["items"][0]["id"] == str(ddoc.id)
        assert response.data["items"][0]["position"] == 0
        assert response.data["items"][1]["type"] == "folder"
        assert response.data["items"][1]["id"] == str(sub_folder.id)
        assert response.data["items"][1]["position"] == 1

    def test_dataroom_folder_retrieve_excludes_soft_deleted_documents(self, api_client, dataroom, document, user, organization):
        parent_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Parent Folder", parent=None)
        doc_active = document
        doc_trashed = Document.objects.create(name="Trashed Doc in Folder", organization=organization, created_by=user, deleted_at=timezone.now())
        ddoc_active = DataroomDocument.objects.create(dataroom=dataroom, document=doc_active, name=doc_active.name, folder=parent_folder)
        ddoc_trashed = DataroomDocument.objects.create(dataroom=dataroom, document=doc_trashed, name=doc_trashed.name, folder=parent_folder)

        folder_url = f'/api/v1/dataroom-folders/{parent_folder.id}/'
        response = api_client.get(folder_url)
        assert response.status_code == status.HTTP_200_OK
        returned_item_ids = [item['id'] for item in response.data['items']]
        assert str(ddoc_active.id) in returned_item_ids
        assert str(ddoc_trashed.id) not in returned_item_ids

    def test_reorder_items_after_moving_content_should_succeed(self, api_client, dataroom, document, user, organization):
        # 1. Setup a destination folder and a document inside it.
        folder_dest = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name, folder=folder_dest)
        
        # 2. Call reorder endpoint once to initialize order rows for folder_dest.
        url_reorder = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        response_reorder_init = api_client.post(url_reorder, {
            "parent_id": str(folder_dest.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
            ],
        }, format="json")
        assert response_reorder_init.status_code == status.HTTP_200_OK
        
        # Verify that DataroomItemOrder row exists for folder_dest and ddoc1.
        assert DataroomItemOrder.objects.filter(
            dataroom=dataroom,
            parent_folder=folder_dest,
            dataroom_document=ddoc1
        ).exists()

        # 3. Create another document in the root.
        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name)

        # 4. Move ddoc2 into folder_dest.
        url_move = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        response_move = api_client.post(url_move, {
            "dataroom_document_ids": [str(ddoc2.id)],
            "destination_folder_id": str(folder_dest.id)
        }, format="json")
        assert response_move.status_code == status.HTTP_200_OK

        # 5. Call reorder endpoint with all items in the target scope.
        # This should succeed, but currently fails with 409 because ddoc2 has no order row.
        response_reorder = api_client.post(url_reorder, {
            "parent_id": str(folder_dest.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
                {"type": "document", "id": str(ddoc2.id)},
            ],
        }, format="json")
        assert response_reorder.status_code == status.HTTP_200_OK

    def test_reorder_source_folder_after_moving_item_avoids_orphaned_row_integrity_error(self, api_client, dataroom, user, organization):
        """
        Bug 5: Moving an item from folder_src to folder_dest must not leave an orphaned
        DataroomItemOrder record in folder_src that causes IntegrityError 500 when folder_src
        is reordered.
        """
        folder_src = DataroomFolder.objects.create(dataroom=dataroom, name="Source")
        folder_dest = DataroomFolder.objects.create(dataroom=dataroom, name="Dest")

        doc1 = Document.objects.create(name="Doc 1", organization=organization, created_by=user)
        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)

        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=doc1, name=doc1.name, folder=folder_src)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name, folder=folder_src)

        url_reorder = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'

        # 1. Order folder_src: ddoc1 at 0, ddoc2 at 1
        res1 = api_client.post(url_reorder, {
            "parent_id": str(folder_src.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
                {"type": "document", "id": str(ddoc2.id)},
            ],
        }, format="json")
        assert res1.status_code == status.HTTP_200_OK

        # 2. Move ddoc1 to folder_dest
        url_move = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        res_move = api_client.post(url_move, {
            "dataroom_document_ids": [str(ddoc1.id)],
            "destination_folder_id": str(folder_dest.id),
        }, format="json")
        assert res_move.status_code == status.HTTP_200_OK

        # 3. Reorder folder_src with remaining item (ddoc2 at pos 0).
        # Before fix, ddoc1 still occupies pos 0 in folder_src, causing IntegrityError 500.
        res_reorder_src = api_client.post(url_reorder, {
            "parent_id": str(folder_src.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc2.id)},
            ],
        }, format="json")
        assert res_reorder_src.status_code == status.HTTP_200_OK

    def test_move_content_does_not_delete_order_rows_in_other_datarooms(self, api_client, dataroom, user, organization):
        """
        Finding 2: Deleting order rows during move-content must be strictly scoped to the
        target dataroom. Passing foreign item IDs must not delete DataroomItemOrder in other datarooms.
        """
        from datarooms.models import DataroomItemOrder
        dataroom2 = Dataroom.objects.create(name="Other Dataroom", organization=organization, created_by=user)
        folder2 = DataroomFolder.objects.create(dataroom=dataroom2, name="Folder in Room 2")
        doc2 = Document.objects.create(name="Doc Room 2", organization=organization, created_by=user)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom2, document=doc2, name=doc2.name, folder=folder2)

        order_row = DataroomItemOrder.objects.create(
            dataroom=dataroom2,
            parent_folder=folder2,
            item_type=DataroomItemOrder.ITEM_TYPE_DOCUMENT,
            dataroom_document=ddoc2,
            position=0,
        )

        # Call move-content on dataroom 1, maliciously or mistakenly passing ddoc2.id from dataroom 2
        url_move = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        api_client.post(url_move, {
            "dataroom_document_ids": [str(ddoc2.id)],
            "dataroom_folder_ids": [],
            "destination_folder_id": None,
        }, format="json")

        # The order row in dataroom 2 must NOT be deleted
        assert DataroomItemOrder.objects.filter(id=order_row.id).exists()

    def test_move_content_within_same_folder_preserves_custom_order(self, api_client, dataroom, user, organization):
        """
        Review Comment #2: Moving items to the same folder where they already reside
        must not delete and destroy their saved custom order.
        """
        from datarooms.models import DataroomItemOrder
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Ordered Folder")
        doc1 = Document.objects.create(name="Doc 1", organization=organization, created_by=user)
        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=doc1, name=doc1.name, folder=folder)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name, folder=folder)

        # Custom order: ddoc1 at 0, ddoc2 at 1
        url_reorder = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        res_reorder = api_client.post(url_reorder, {
            "parent_id": str(folder.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
                {"type": "document", "id": str(ddoc2.id)},
            ],
        }, format="json")
        assert res_reorder.status_code == status.HTTP_200_OK

        # Call move-content moving both docs to the same folder they already reside in
        url_move = f'/api/v1/datarooms/{dataroom.id}/move-content/'
        res_move = api_client.post(url_move, {
            "dataroom_document_ids": [str(ddoc1.id), str(ddoc2.id)],
            "dataroom_folder_ids": [],
            "destination_folder_id": str(folder.id),
        }, format="json")
        assert res_move.status_code == status.HTTP_200_OK

        # Order rows must still exist and maintain their positions
        orders = list(DataroomItemOrder.objects.filter(dataroom=dataroom, parent_folder=folder).order_by('position'))
        assert len(orders) == 2
        assert orders[0].dataroom_document_id == ddoc1.id
        assert orders[0].position == 0
        assert orders[1].dataroom_document_id == ddoc2.id
        assert orders[1].position == 1


    def test_reorder_items_after_adding_content_should_succeed(self, api_client, dataroom, document, user, organization):
        # 1. Setup a folder and a document inside it.
        folder_dest = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name, folder=folder_dest)
        
        # 2. Call reorder endpoint once to initialize order rows for folder_dest.
        url_reorder = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        response_reorder_init = api_client.post(url_reorder, {
            "parent_id": str(folder_dest.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
            ],
        }, format="json")
        assert response_reorder_init.status_code == status.HTTP_200_OK

        # 3. Create an item directly without a DataroomItemOrder row to verify reorder tolerates missing order rows.
        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name=doc2.name, folder=folder_dest)

        # Confirm there's no DataroomItemOrder record for ddoc2.
        assert not DataroomItemOrder.objects.filter(
            dataroom=dataroom,
            parent_folder=folder_dest,
            dataroom_document=ddoc2
        ).exists()

        # 4. Attempt to reorder items inside folder_dest.
        # This should succeed, including items that lacked order rows.
        response_reorder = api_client.post(url_reorder, {
            "parent_id": str(folder_dest.id),
            "ordered_items": [
                {"type": "document", "id": str(ddoc1.id)},
                {"type": "document", "id": str(ddoc2.id)},
            ],
        }, format="json")
        assert response_reorder.status_code == status.HTTP_200_OK

    def test_add_content_and_create_folder_append_item_order_regardless_of_show_file_index(
        self, api_client, dataroom, document, user, organization
    ):
        folder_dest = DataroomFolder.objects.create(dataroom=dataroom, name="Destination")
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name, folder=folder_dest)

        url_reorder = f'/api/v1/datarooms/{dataroom.id}/reorder-items/'
        res_reorder = api_client.post(url_reorder, {
            "parent_id": str(folder_dest.id),
            "ordered_items": [{"type": "document", "id": str(ddoc1.id)}],
        }, format="json")
        assert res_reorder.status_code == status.HTTP_200_OK

        dataroom.show_file_index = False
        dataroom.save(update_fields=["show_file_index"])

        doc2 = Document.objects.create(name="Doc 2", organization=organization, created_by=user)
        res_add = api_client.post(f'/api/v1/datarooms/{dataroom.id}/add-content/', {
            "document_ids": [str(doc2.id)],
            "destination_folder_id": str(folder_dest.id),
        }, format="json")
        assert res_add.status_code == status.HTTP_200_OK

        ddoc2 = DataroomDocument.objects.get(dataroom=dataroom, document=doc2, folder=folder_dest)
        assert DataroomItemOrder.objects.filter(
            dataroom=dataroom, parent_folder=folder_dest, dataroom_document=ddoc2, position=1
        ).exists()

        res_create_folder = api_client.post('/api/v1/dataroom-folders/', {
            'name': 'Subfolder With Order',
            'dataroom': str(dataroom.id),
            'parent': str(folder_dest.id),
        }, format='json')
        assert res_create_folder.status_code == status.HTTP_201_CREATED
        assert DataroomItemOrder.objects.filter(
            dataroom=dataroom, parent_folder=folder_dest, folder_id=res_create_folder.data['id'], position=2
        ).exists()

    def test_item_order_append_paths_lock_dataroom_row(
        self, api_client, dataroom, document, user, organization
    ):
        from unittest.mock import patch
        from django.db import connection
        from datarooms import views as dataroom_views

        folder_dest = DataroomFolder.objects.create(dataroom=dataroom, name="OrderedDest")
        other_folder = DataroomFolder.objects.create(dataroom=dataroom, name="OtherScope")
        doc2 = Document.objects.create(name="MoveDoc.pdf", organization=organization, created_by=user)
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name, folder=folder_dest)
        ddoc_to_move = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name="MoveMe.pdf", folder=other_folder)

        res_reorder = api_client.post(f'/api/v1/datarooms/{dataroom.id}/reorder-items/', {
            "parent_id": str(folder_dest.id),
            "ordered_items": [{"type": "document", "id": str(ddoc1.id)}],
        }, format="json")
        assert res_reorder.status_code == status.HTTP_200_OK

        real_select_for_update = Dataroom.objects.select_for_update
        real_append_item_order = dataroom_views.append_item_order
        events = []

        def tracked_select_for_update(*args, **kwargs):
            assert connection.in_atomic_block
            events.append('lock')
            return real_select_for_update(*args, **kwargs)

        def tracked_append_item_order(*args, **kwargs):
            assert connection.in_atomic_block
            events.append('append')
            return real_append_item_order(*args, **kwargs)

        with (
            patch.object(Dataroom.objects, 'select_for_update', side_effect=tracked_select_for_update),
            patch.object(dataroom_views, 'append_item_order', side_effect=tracked_append_item_order),
        ):
            events.clear()
            r1 = api_client.post('/api/v1/dataroom-folders/', {
                'name': 'Locked Create',
                'dataroom': str(dataroom.id),
                'parent': str(folder_dest.id),
            }, format='json')
            assert r1.status_code == status.HTTP_201_CREATED
            assert events == ['lock', 'append']

            events.clear()
            r2 = api_client.post(f'/api/v1/datarooms/{dataroom.id}/ensure-paths/', {
                'paths': ['Locked Ensure'],
                'parent_folder_id': str(folder_dest.id),
            }, format='json')
            assert r2.status_code == status.HTTP_201_CREATED
            assert events == ['lock', 'append']

            events.clear()
            r3 = api_client.post(f'/api/v1/datarooms/{dataroom.id}/move-content/', {
                'dataroom_document_ids': [str(ddoc_to_move.id)],
                'dataroom_folder_ids': [],
                'destination_folder_id': str(folder_dest.id),
            }, format='json')
            assert r3.status_code == status.HTTP_200_OK
            assert events == ['lock', 'append']


    def test_list_view_sessions_for_dataroom(self, api_client, user, dataroom, organization):
        """
        Test that the view-sessions endpoint returns paginated view sessions
        scoped to the correct dataroom.
        """
        # Dataroom and link we are testing
        link1 = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        ViewSession.objects.create(share_link=link1, viewer_email="viewer1@test.com")

        # Other dataroom and link to ensure isolation
        other_dataroom = Dataroom.objects.create(name="Other Dataroom", organization=organization, created_by=user)
        other_link = ShareLink.objects.create(dataroom=other_dataroom, created_by=user)
        ViewSession.objects.create(share_link=other_link, viewer_email="other_viewer@test.com")

        url = f'/api/v1/datarooms/{dataroom.id}/view-sessions/'
        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()

        assert data['count'] == 1
        assert len(data['results']) == 1
        res = data['results'][0]
        assert res['viewer_email'] == 'viewer1@test.com'
        assert 'dataroom_visits' in res
        assert 'page_views' not in res

    def test_view_sessions_dataroom_nested_page_views_thumbnail_url(self, api_client, user, dataroom, document, monkeypatch):
        """
        Test that Dataroom view-sessions endpoint generates thumbnail URLs in pages_map
        for nested page_views inside dataroom_visits.
        """
        # Ensure document has primary version and page
        primary_version = document.versions.filter(is_primary=True).first()
        DocumentPage.objects.create(
            document_version=primary_version,
            page_number=1,
            storage_key="test/pages/page_1.png"
        )
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        session = ViewSession.objects.create(share_link=link, viewer_email="investor@example.com")
        visit = DataroomVisit.objects.create(
            view_session=session,
            dataroom_document=ddoc,
            item_type='document',
            item_name=document.name
        )
        PageView.objects.create(
            view_session=session,
            dataroom_visit=visit,
            page_number=1,
            duration_seconds=42
        )

        url = f'/api/v1/datarooms/{dataroom.id}/view-sessions/'
        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['count'] == 1
        session_data = data['results'][0]
        assert len(session_data['dataroom_visits']) == 1
        visit_data = session_data['dataroom_visits'][0]
        assert len(visit_data['page_views']) == 1
        pv = visit_data['page_views'][0]
        assert pv['page_number'] == 1
        assert pv['duration_seconds'] == 42
        assert pv['url'] is not None
        assert pv['url'].startswith("http")
        assert "/files/download/" in pv['url']

    def test_updating_link_to_disallow_downloads_does_not_cascade(self, dataroom, document, user):
        """
        Test that updating a parent share link's `allow_download` setting
        does not cascade to existing item settings.
        """
        # 1. Create a dataroom document and a share link.
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, allow_download=True)

        # 2. Verify the initial setting is correct.
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        assert setting.allow_download is True

        # 3. Update the parent link.
        link.allow_download = False
        link.save()

        # 4. Verify the item setting has not changed.
        setting.refresh_from_db()
        assert setting.allow_download is True

    def test_updating_link_to_disable_watermarking_does_not_cascade(self, dataroom, document, user):
        """
        Test that updating a parent share link's `enable_watermark` setting
        does not cascade to existing item settings.
        """
        # 1. Create a dataroom document and a share link with watermarking enabled.
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user, enable_watermark=True)

        # 2. Verify the initial setting is correct.
        setting = link.dataroom_settings.get(dataroom_document=ddoc)
        assert setting.enable_watermark is True

        # 3. Update the parent link.
        link.enable_watermark = False
        link.save()

        # 4. Verify the item setting has not changed.
        setting.refresh_from_db()
        assert setting.enable_watermark is True

    def test_ensure_paths_in_dataroom(self, api_client, dataroom):
        """
        Test ensuring folder structures in a dataroom.
        """
        url = f'/api/v1/datarooms/{dataroom.id}/ensure-paths/'
        
        # 1. Post valid paths to ensure
        data = {
            'paths': [
                'Folder A',
                'Folder A/Subfolder B',
                'Folder C'
            ]
        }
        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_201_CREATED, response.json()
        
        # Verify response structure
        resp_data = response.json()
        assert resp_data['detail'] == "Folder structure ensured successfully."
        assert 'Folder A' in resp_data['path_mappings']
        assert 'Folder C' in resp_data['path_mappings']
        
        # Verify folders exist in database
        folder_a_name = resp_data['path_mappings']['Folder A']
        folder_c_name = resp_data['path_mappings']['Folder C']
        
        folder_a = DataroomFolder.objects.get(dataroom=dataroom, name=folder_a_name, parent=None)
        folder_c = DataroomFolder.objects.get(dataroom=dataroom, name=folder_c_name, parent=None)
        subfolder_b = DataroomFolder.objects.get(dataroom=dataroom, name='Subfolder B', parent=folder_a)

        # 2. Ensure checking parent folder works
        data_nested = {
            'paths': ['Sub-Subfolder D'],
            'parent_folder_id': str(folder_a.id)
        }
        response_nested = api_client.post(url, data_nested, format='json')
        assert response_nested.status_code == status.HTTP_201_CREATED
        nested_name = response_nested.json()['path_mappings']['Sub-Subfolder D']
        assert DataroomFolder.objects.filter(dataroom=dataroom, name=nested_name, parent=folder_a).exists()

        # 3. Test validation error with a folder belonging to another dataroom
        from datarooms.models import Dataroom
        other_dr = Dataroom.objects.create(name="Other DR", organization=dataroom.organization, created_by=dataroom.created_by)
        other_folder = DataroomFolder.objects.create(dataroom=other_dr, name="Other Folder")
        
        data_invalid = {
            'paths': ['Some Folder'],
            'parent_folder_id': str(other_folder.id)
        }
        response_invalid = api_client.post(url, data_invalid, format='json')
        assert response_invalid.status_code == status.HTTP_400_BAD_REQUEST
        assert "Parent folder does not belong to this dataroom." in response_invalid.json()['detail']

    def test_upload_request_in_dataroom(self, api_client, dataroom):
        """
        Test requesting upload URLs in a dataroom.
        """
        from unittest.mock import patch
        with patch('documents.fileserver.fileserver_client.generate_upload_url') as mock_generate_url:
            mock_generate_url.return_value = "https://fileserver.example.com/upload-token"

            # 1. Test request without a specific folder path (root upload)
            url = f'/api/v1/datarooms/{dataroom.id}/uploads/request/'
            data = {
                'file_name': 'test_file.pdf',
                'file_size': 1024,
            }
            response = api_client.post(url, data, format='json')
            assert response.status_code == status.HTTP_200_OK, response.json()
            resp_data = response.json()
            assert resp_data['upload_url'] == "https://fileserver.example.com/upload-token"
            assert 'storage_key' in resp_data
            assert resp_data['unique_name'] == 'test_file.pdf'
            assert mock_generate_url.call_args.kwargs['is_internal'] is False
            assert mock_generate_url.call_args.kwargs['max_size_bytes'] == 1024

            # 2. Test request inside an ensured folder path in the dataroom
            folder = DataroomFolder.objects.create(dataroom=dataroom, name="Uploads")
            data_nested = {
                'file_name': 'nested_file.txt',
                'file_size': 512,
                'path': 'Uploads/nested_file.txt',
            }
            response_nested = api_client.post(url, data_nested, format='json')
            assert response_nested.status_code == status.HTTP_200_OK
            resp_nested = response_nested.json()
            assert resp_nested['unique_name'] == 'nested_file.txt'

            # 3. Test validation error if the path does not exist
            data_non_existent = {
                'file_name': 'nested_file.txt',
                'file_size': 512,
                'path': 'NonExistent/nested_file.txt',
            }
            response_non_existent = api_client.post(url, data_non_existent, format='json')
            assert response_non_existent.status_code == status.HTTP_400_BAD_REQUEST
            assert "Folder path 'NonExistent' does not exist in this dataroom." in response_non_existent.json()['detail']

            # 4. Test dataroom storage quota exceeded
            dataroom.storage_quota_mb = 1
            dataroom.save()
            data_oversized = {
                'file_name': 'oversized.pdf',
                'file_size': 2 * 1024 * 1024,
            }
            response_quota = api_client.post(url, data_oversized, format='json')
            assert response_quota.status_code == status.HTTP_400_BAD_REQUEST
            assert "exceed the Dataroom storage limit" in response_quota.json()['detail']

    @patch('documents.fileserver.fileserver_client.generate_upload_url')
    def test_upload_request_inside_folder_with_path(self, mock_generate_url, api_client, dataroom):
        """
        Represents the issue where uploading a file inside an existing folder
        with its path set (relative to root) causes a DoesNotExist error.
        """
        mock_generate_url.return_value = "https://fileserver.example.com/upload-token"

        # 1. Create a folder 'png' in the dataroom at root
        folder_png = DataroomFolder.objects.create(dataroom=dataroom, name="png", parent=None)

        # 2. Request upload for a file 'photo.png' inside folder 'png'
        # The frontend sends: destination_folder_id = folder_png.id, path = 'png/photo.png'
        url = f'/api/v1/datarooms/{dataroom.id}/uploads/request/'
        data = {
            'file_name': 'photo.png',
            'file_size': 1024,
            'destination_folder_id': str(folder_png.id),
            'path': 'png/photo.png'
        }
        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_200_OK, response.json()
        assert response.json()['unique_name'] == 'photo.png'

    def test_upload_finalize_in_dataroom(self, api_client, dataroom):
        """
        Test finalizing a direct upload to a dataroom.
        """
        url = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        
        # 1. Finalize root upload (no path, no parent folder)
        data = {
            'storage_key': f'{dataroom.organization.id}/uploads/test_file.pdf',
            'unique_name': 'test_file.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
        }
        
        response = api_client.post(url, data, format='json')
        assert response.status_code == status.HTTP_202_ACCEPTED, response.json()

        # Check standard document was created in '__datarooms__/<dataroom_id>' system vault
        from documents.models import Document, Folder
        doc = Document.objects.get(name='test_file.pdf')
        assert doc.folder.name == str(dataroom.id)
        assert doc.folder.parent.name == "__datarooms__"
        assert doc.folder.parent.parent.name == "__root__"

        # Verify system vault folder is system-owned (created_by=None) while document has creator attribution
        assert doc.folder.created_by is None
        assert doc.created_by == dataroom.created_by

        # Check DataroomDocument reference was created
        assert DataroomDocument.objects.filter(
            dataroom=dataroom,
            document=doc,
            folder=None,
            name='test_file.pdf'
        ).exists()

        # 2. Finalize nested upload with path
        # First ensure the visual folder path exists in Dataroom
        ensure_url = f'/api/v1/datarooms/{dataroom.id}/ensure-paths/'
        ensure_response = api_client.post(ensure_url, {'paths': ['Folder A/Folder B']}, format='json')
        assert ensure_response.status_code == status.HTTP_201_CREATED

        folder_a_name = ensure_response.json()['path_mappings']['Folder A']
        folder_a = DataroomFolder.objects.get(dataroom=dataroom, name=folder_a_name, parent=None)
        folder_b = DataroomFolder.objects.get(dataroom=dataroom, name='Folder B', parent=folder_a)

        data_nested = {
            'storage_key': f'{dataroom.organization.id}/uploads/test_nested.pdf',
            'unique_name': 'test_nested.pdf',
            'file_size': 2048,
            'content_type': 'application/pdf',
            'path': f'{folder_a_name}/Folder B/test_nested.pdf',
        }
        response_nested = api_client.post(url, data_nested, format='json')
        assert response_nested.status_code == status.HTTP_202_ACCEPTED

        # Check standard document was created in the nested library folder
        doc_nested = Document.objects.get(name='test_nested.pdf')
        assert doc_nested.folder.name == "Folder B"
        assert doc_nested.folder.parent.name == folder_a_name
        assert doc_nested.folder.parent.parent.name == str(dataroom.id)

        # Check DataroomDocument reference was created under visual folder_b
        assert DataroomDocument.objects.filter(
            dataroom=dataroom,
            document=doc_nested,
            folder=folder_b,
            name='test_nested.pdf'
        ).exists()

    def test_dataroom_rename_updates_library_folder(self, api_client, dataroom):
        """
        Test that renaming a legacy (v1) dataroom renames the library folder under Dataroom Uploads,
        while a modern (v2) dataroom keeps the immutable system vault folder intact.
        """
        # Test legacy v1 rename
        dataroom.storage_version = 1
        dataroom.save(update_fields=['storage_version'])

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/temp.txt',
            'unique_name': 'temp.txt',
            'file_size': 12,
            'content_type': 'text/plain',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        from documents.models import Folder
        org = dataroom.created_by.organization
        root_folder = Folder.objects.get_root_for_org(org)
        dataroom_uploads = Folder.objects.get(organization=org, parent=root_folder, name="Dataroom Uploads")
        assert Folder.objects.filter(organization=org, parent=dataroom_uploads, name=get_dataroom_storage_folder_name(dataroom.name, dataroom)).exists()

        # Update the dataroom name via PATCH
        url_patch = f'/api/v1/datarooms/{dataroom.id}/'
        old_name = dataroom.name
        new_name = "Brand New Dataroom Name"
        res_patch = api_client.patch(url_patch, {'name': new_name}, format='json')
        assert res_patch.status_code == status.HTTP_200_OK

        assert Folder.objects.filter(organization=org, parent=dataroom_uploads, name=get_dataroom_storage_folder_name(new_name, dataroom)).exists()
        assert not Folder.objects.filter(organization=org, parent=dataroom_uploads, name=get_dataroom_storage_folder_name(old_name, dataroom)).exists()

    def test_dataroom_deletion_cleans_uploads(self, api_client, dataroom):
        """
        Test that deleting a dataroom recursively deletes the library folder and its contents.
        """
        from unittest.mock import patch
        with patch('documents.services.fileserver_client.delete_file') as mock_delete_file:
            # 1. Finalize an upload to create the library folder structure and document
            url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
            data_finalize = {
                'storage_key': f'{dataroom.organization.id}/uploads/temp.txt',
                'unique_name': 'temp.txt',
                'file_size': 12,
                'content_type': 'text/plain',
            }
            res = api_client.post(url_finalize, data_finalize, format='json')
            assert res.status_code == status.HTTP_202_ACCEPTED

            # Verify documents and library folders are in DB
            from documents.models import Document, Folder
            assert Document.objects.filter(name='temp.txt').exists()

            # 2. Delete the dataroom
            url_delete = f'/api/v1/datarooms/{dataroom.id}/'
            response = api_client.delete(url_delete)
            assert response.status_code == status.HTTP_204_NO_CONTENT

            # 3. Assert mock_delete_file was called with the storage key
            mock_delete_file.assert_called_with(f'{dataroom.organization.id}/uploads/temp.txt')

            # 4. Verify standard document and library folder are deleted
            assert not Document.objects.filter(name='temp.txt').exists()
            org = dataroom.created_by.organization
            root_folder = Folder.objects.get_root_for_org(org)
            system_vault = Folder.objects.filter(organization=org, parent=root_folder, name="__datarooms__").first()
            if system_vault:
                assert not Folder.objects.filter(organization=org, parent=system_vault, name=str(dataroom.id)).exists()

    @patch('documents.services.fileserver_client.delete_file')
    def test_direct_upload_deletion_removes_library_document(self, mock_delete_file, api_client, dataroom):
        """
        Test that deleting a directly uploaded dataroom document recursively deletes the backing Document
        model and file from storage, allowing it to be uploaded again.
        """
        # 1. Finalize an upload to create the library folder structure and document
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/test_file.pdf',
            'unique_name': 'test_file.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        # Verify standard document and DataroomDocument are in DB
        from documents.models import Document
        assert Document.objects.filter(name='test_file.pdf').exists()
        dataroom_doc = DataroomDocument.objects.get(name='test_file.pdf', dataroom=dataroom)

        # 2. Remove the document from the dataroom (delete/remove-content)
        url_remove = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data_remove = {
            'dataroom_document_ids': [str(dataroom_doc.id)],
            'dataroom_folder_ids': []
        }
        response_remove = api_client.post(url_remove, data_remove, format='json')
        assert response_remove.status_code == status.HTTP_204_NO_CONTENT

        # 3. Assert mock_delete_file was called with the storage key
        mock_delete_file.assert_called_with(f'{dataroom.organization.id}/uploads/test_file.pdf')

        # 4. Verify standard document is deleted from library
        assert not Document.objects.filter(name='test_file.pdf').exists()

        # 5. Finalize the same upload again (to prove no UNIQUE constraint failed error occurs)
        res_again = api_client.post(url_finalize, data_finalize, format='json')
        assert res_again.status_code == status.HTTP_202_ACCEPTED
        assert Document.objects.filter(name='test_file.pdf').exists()

    @patch('documents.services.fileserver_client.delete_file', side_effect=APIException("Storage service unavailable"))
    def test_remove_content_resilient_to_storage_delete_failure(self, mock_delete_file, api_client, dataroom):
        """
        Test that removing content from a dataroom succeeds with 204 even if the fileserver
        storage deletion encounters an exception.
        """
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/resilient_test.pdf',
            'unique_name': 'resilient_test.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        dataroom_doc = DataroomDocument.objects.get(name='resilient_test.pdf', dataroom=dataroom)

        # Remove the document
        url_remove = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data_remove = {
            'dataroom_document_ids': [str(dataroom_doc.id)],
            'dataroom_folder_ids': []
        }
        response_remove = api_client.post(url_remove, data_remove, format='json')
        # Must return 204 without raising 500
        assert response_remove.status_code == status.HTTP_204_NO_CONTENT
        assert not DataroomDocument.objects.filter(id=dataroom_doc.id).exists()

    @patch('documents.services.fileserver_client.delete_file')
    def test_direct_upload_deletion_with_multiple_dataroom_uploads_folders(self, mock_delete_file, api_client, dataroom, user2):
        """
        Test that direct upload deletion does not crash when multiple 'Dataroom Uploads' folders
        exist (created by different users in the same organization).
        """
        # Ensure user2 is in the same organization as dataroom creator
        org = dataroom.created_by.organization
        user2.organization = org
        user2.save()

        # 1. Create two 'Dataroom Uploads' folders (one for each user)
        root_folder = Folder.objects.get_root_for_org(org)
        Folder.objects.create(
            organization=org,
            parent=root_folder,
            name="Dataroom Uploads",
            created_by=dataroom.created_by
        )
        Folder.objects.create(
            organization=org,
            parent=root_folder,
            name="Dataroom Uploads",
            created_by=user2
        )

        # Verify we now have 2 'Dataroom Uploads' folders in this org under root
        assert Folder.objects.filter(organization=org, parent=root_folder, name="Dataroom Uploads").count() == 2

        # 2. Finalize an upload for the dataroom (creates the first 'Dataroom Uploads' folder for dataroom.created_by)
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/test_file_multiple.pdf',
            'unique_name': 'test_file_multiple.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        dataroom_doc = DataroomDocument.objects.get(name='test_file_multiple.pdf', dataroom=dataroom)

        # 3. Remove the document from the dataroom (triggers pre_delete signal)
        url_remove = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data_remove = {
            'dataroom_document_ids': [str(dataroom_doc.id)],
            'dataroom_folder_ids': []
        }
        response_remove = api_client.post(url_remove, data_remove, format='json')

        # This should succeed without raising MultipleObjectsReturned exception!
        assert response_remove.status_code == status.HTTP_204_NO_CONTENT
        assert not Document.objects.filter(name='test_file_multiple.pdf').exists()

    @patch('documents.services.fileserver_client.delete_file')
    def test_remove_content_cleans_backing_document_when_both_direct_and_linked_associations_exist(
        self, mock_delete_file, api_client, dataroom
    ):
        """
        If a document has both a direct upload association and a linked association
        in the same dataroom, removing content cleans up the backing document and storage files
        regardless of the query traversal order.
        """
        from documents.models import Document
        from datarooms.models import DataroomFolder

        # 1. Finalize direct upload into dataroom subfolder
        subfolder = DataroomFolder.objects.create(name="SubFolder", dataroom=dataroom)
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/dual_assoc.pdf',
            'unique_name': 'dual_assoc.pdf',
            'file_size': 1024,
            'content_type': 'application/pdf',
            'destination_folder_id': str(subfolder.id),
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED
        direct_ddoc = DataroomDocument.objects.get(name='dual_assoc.pdf', dataroom=dataroom, folder=subfolder)
        backing_doc = direct_ddoc.document
        assert direct_ddoc.is_direct_upload is True

        # 2. Simulate secondary linked association in root folder (e.g. added via API or legacy import)
        linked_ddoc = DataroomDocument.objects.create(
            dataroom=dataroom,
            document=backing_doc,
            folder=None,
            name="dual_assoc_linked.pdf",
            is_direct_upload=False,
        )

        # 3. Remove both associations (sending linked_ddoc first to test order independence)
        url_remove = f'/api/v1/datarooms/{dataroom.id}/remove-content/'
        data_remove = {
            'dataroom_document_ids': [str(linked_ddoc.id), str(direct_ddoc.id)],
            'dataroom_folder_ids': []
        }
        response_remove = api_client.post(url_remove, data_remove, format='json')
        assert response_remove.status_code == status.HTTP_204_NO_CONTENT

        # 4. Assert backing document and files are deleted
        mock_delete_file.assert_called_with(f'{dataroom.organization.id}/uploads/dual_assoc.pdf')
        assert not Document.objects.filter(id=backing_doc.id).exists()
        assert not DataroomDocument.objects.filter(id__in=[direct_ddoc.id, linked_ddoc.id]).exists()



class TestDataroomFolderViewSet:
    def test_create_dataroom_folder(self, api_client, dataroom):
        """Test creating a folder inside a dataroom."""
        url = '/api/v1/dataroom-folders/'
        data = {'name': 'New Dataroom Folder', 'dataroom': str(dataroom.id)}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_201_CREATED
        assert DataroomFolder.objects.filter(dataroom=dataroom, name='New Dataroom Folder').exists()

    def test_create_folder_with_show_file_index_and_existing_orders(self, api_client, dataroom):
        """
        Test creating a folder in a dataroom that has show_file_index=True and existing order rows.
        Guards against FieldError: Cannot resolve keyword 'order' in DataroomFolderViewSet._append_item_order.
        """
        dataroom.show_file_index = True
        dataroom.save(update_fields=['show_file_index'])

        existing_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Existing Folder")
        DataroomItemOrder.objects.create(
            dataroom=dataroom,
            parent_folder=None,
            item_type=DataroomItemOrder.ITEM_TYPE_FOLDER,
            folder=existing_folder,
            position=0
        )

        url = '/api/v1/dataroom-folders/'
        data = {'name': 'New Subfolder', 'dataroom': str(dataroom.id)}
        response = api_client.post(url, data)
        assert response.status_code == status.HTTP_201_CREATED
        assert DataroomItemOrder.objects.filter(dataroom=dataroom, position=1).exists()

    def test_list_dataroom_folders_scoped_to_dataroom(self, api_client, dataroom, user2, organization):
        """Test listing folders is correctly filtered by dataroom ID."""
        DataroomFolder.objects.create(name="Folder 1", dataroom=dataroom)

        other_dataroom = Dataroom.objects.create(name="Other DR", organization=organization, created_by=user2)
        DataroomFolder.objects.create(name="Other Folder", dataroom=other_dataroom)

        url = f'/api/v1/dataroom-folders/?dataroom_id={dataroom.id}'
        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) == 1
        assert response.data[0]['name'] == "Folder 1"

    def test_create_dataroom_folder_permission_denied(self, api_client, user2, organization):
        """A user cannot create a folder in a dataroom from another organization."""
        other_org = organization.__class__.objects.create(name="Other Org")
        other_dataroom = Dataroom.objects.create(name="Other DR", organization=other_org, created_by=user2)

        url = '/api/v1/dataroom-folders/'
        data = {'name': 'My Folder in their DR', 'dataroom': str(other_dataroom.id)}
        response = api_client.post(url, data)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_retrieve_folder_contents(self, api_client, dataroom, document):
        """Test retrieving a folder's contents, including subfolders and documents."""
        parent_folder = DataroomFolder.objects.create(dataroom=dataroom, name="Parent")
        DataroomFolder.objects.create(dataroom=dataroom, name="Sub", parent=parent_folder)
        dataroom_document = DataroomDocument.objects.create(dataroom=dataroom, document=document, folder=parent_folder, name=document.name)
        direct_link = ShareLink.objects.create(document=document, created_by=dataroom.created_by)
        ViewSession.objects.create(share_link=direct_link)
        dataroom_link = ShareLink.objects.create(dataroom=dataroom, created_by=dataroom.created_by)
        dataroom_session = ViewSession.objects.create(share_link=dataroom_link)
        DataroomVisit.objects.create(view_session=dataroom_session, dataroom_document=dataroom_document)

        url = f'/api/v1/dataroom-folders/{parent_folder.id}/'
        response = api_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        data = response.json()
        assert data['name'] == "Parent"
        assert len(data['sub_folders']) == 1
        assert data['sub_folders'][0]['name'] == "Sub"
        assert len(data['documents']) == 1
        assert data['documents'][0]['name'] == document.name
        assert data['documents'][0]['dataroom_view_count'] == 1
        assert len(data['items']) == 2
        assert data['items'][0]['type'] == 'folder'
        assert data['items'][1]['type'] == 'document'
        assert data['items'][1]['dataroom_view_count'] == 1

    def test_rename_folder_success(self, api_client, dataroom):
        """Test renaming a dataroom folder successfully."""
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Original Name")
        url = f'/api/v1/dataroom-folders/{folder.id}/'
        data = {'name': 'New Name'}
        response = api_client.patch(url, data)
        assert response.status_code == status.HTTP_200_OK
        folder.refresh_from_db()
        assert folder.name == 'New Name'

    def test_rename_folder_with_conflict_fails(self, api_client, dataroom):
        """Test renaming a folder to a name that already exists in the same location fails."""
        DataroomFolder.objects.create(dataroom=dataroom, name="Existing Name")
        folder_to_rename = DataroomFolder.objects.create(dataroom=dataroom, name="Original Name")

        url = f'/api/v1/dataroom-folders/{folder_to_rename.id}/'
        data = {'name': 'Existing Name'}
        response = api_client.patch(url, data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'already exists' in str(response.json())

    def test_toggle_folder_star_success(self, api_client, dataroom):
        """Test toggling a dataroom folder's starred status."""
        folder = DataroomFolder.objects.create(dataroom=dataroom, name="Folder", is_starred=False)
        url = f'/api/v1/dataroom-folders/{folder.id}/'

        response = api_client.patch(url, {'is_starred': True})
        assert response.status_code == status.HTTP_200_OK
        assert response.json()['is_starred'] is True

        folder.refresh_from_db()
        assert folder.is_starred is True

    def test_rename_direct_uploaded_folder_propagates(self, api_client, dataroom):
        """Test that renaming a direct uploaded dataroom folder renames its backing library folder."""
        # 1. Finalize an upload to create visual folder and backing library folder path
        ensure_url = f'/api/v1/datarooms/{dataroom.id}/ensure-paths/'
        res_ensure = api_client.post(ensure_url, {'paths': ['subfolder']}, format='json')
        assert res_ensure.status_code == status.HTTP_201_CREATED

        # Finalize a file inside subfolder to materialize the backing library folder
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/subfile.txt',
            'unique_name': 'subfile.txt',
            'file_size': 12,
            'content_type': 'text/plain',
            'path': 'subfolder/subfile.txt',
        }
        res_finalize = api_client.post(url_finalize, data_finalize, format='json')
        assert res_finalize.status_code == status.HTTP_202_ACCEPTED

        # Retrieve the created visual folder and verify backing standard folder exists
        dfolder = DataroomFolder.objects.get(dataroom=dataroom, name='subfolder')
        org = dataroom.created_by.organization
        root_folder = Folder.objects.get_root_for_org(org)
        system_vault = Folder.objects.get(organization=org, parent=root_folder, name="__datarooms__")
        backing_dataroom_root = Folder.objects.get(organization=org, parent=system_vault, name=str(dataroom.id))
        backing_folder = Folder.objects.get(organization=org, parent=backing_dataroom_root, name='subfolder')

        # 2. Rename DataroomFolder via PATCH
        url_patch = f'/api/v1/dataroom-folders/{dfolder.id}/'
        res_patch = api_client.patch(url_patch, {'name': 'renamed_subfolder'}, format='json')
        assert res_patch.status_code == status.HTTP_200_OK

        # 3. Verify renaming propagated to backing Folder
        dfolder.refresh_from_db()
        assert dfolder.name == 'renamed_subfolder'
        backing_folder.refresh_from_db()
        assert backing_folder.name == 'renamed_subfolder'

    def test_rename_direct_uploaded_folder_handles_existing_vault_folder_collision(self, api_client, dataroom):
        """Renaming a direct-uploaded folder to a name already occupied in the backing vault should not raise IntegrityError."""
        ensure_url = f'/api/v1/datarooms/{dataroom.id}/ensure-paths/'
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'

        # 1. Upload folder A to materialize backing vault folder A
        assert api_client.post(ensure_url, {'paths': ['A']}, format='json').status_code == status.HTTP_201_CREATED
        res_a = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/file_a.txt',
            'unique_name': 'file_a.txt',
            'file_size': 12,
            'content_type': 'text/plain',
            'path': 'A/file_a.txt',
        }, format='json')
        assert res_a.status_code == status.HTTP_202_ACCEPTED

        dfolder_a = DataroomFolder.objects.get(dataroom=dataroom, name='A')
        dataroom.refresh_from_db()
        backing_folder_a = Folder.objects.get(
            organization=dataroom.organization,
            parent=dataroom.vault_folder,
            name='A',
            folder_type=Folder.FOLDER_TYPE_VAULT,
        )

        # 2. Delete visual DataroomFolder A (backing vault folder A remains active)
        res_delete = api_client.delete(f'/api/v1/dataroom-folders/{dfolder_a.id}/')
        assert res_delete.status_code == status.HTTP_204_NO_CONTENT

        # 3. Upload folder B to materialize backing vault folder B
        assert api_client.post(ensure_url, {'paths': ['B']}, format='json').status_code == status.HTTP_201_CREATED
        res_b = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/file_b.txt',
            'unique_name': 'file_b.txt',
            'file_size': 12,
            'content_type': 'text/plain',
            'path': 'B/file_b.txt',
        }, format='json')
        assert res_b.status_code == status.HTTP_202_ACCEPTED

        dfolder_b = DataroomFolder.objects.get(dataroom=dataroom, name='B')
        backing_folder_b = Folder.objects.get(
            organization=dataroom.organization,
            parent=dataroom.vault_folder,
            name='B',
            folder_type=Folder.FOLDER_TYPE_VAULT,
        )

        # 4. Rename visual folder B -> A; must succeed with 200 and deduplicate backing vault folder name
        res_patch = api_client.patch(f'/api/v1/dataroom-folders/{dfolder_b.id}/', {'name': 'A'}, format='json')
        assert res_patch.status_code == status.HTTP_200_OK

        dfolder_b.refresh_from_db()
        assert dfolder_b.name == 'A'
        backing_folder_a.refresh_from_db()
        assert backing_folder_a.name == 'A'
        backing_folder_b.refresh_from_db()
        assert backing_folder_b.name == 'A (2)'

    def test_sync_dataroom_folder_rename_handles_integrity_error_race(self, api_client, dataroom, caplog):
        """A concurrent IntegrityError while syncing backing vault folder rename is logged without raising."""
        ensure_url = f'/api/v1/datarooms/{dataroom.id}/ensure-paths/'
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'

        assert api_client.post(ensure_url, {'paths': ['race_src']}, format='json').status_code == status.HTTP_201_CREATED
        res = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/race_file.txt',
            'unique_name': 'race_file.txt',
            'file_size': 12,
            'content_type': 'text/plain',
            'path': 'race_src/race_file.txt',
        }, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        dfolder = DataroomFolder.objects.get(dataroom=dataroom, name='race_src')

        with caplog.at_level('WARNING'):
            with patch.object(Folder, 'save', side_effect=IntegrityError('duplicate key value violates unique constraint')):
                sync_dataroom_folder_rename(dfolder, 'race_src', 'race_dst')

        assert 'Failed to rename physical backing folder' in caplog.text

    def test_dataroom_upload_finalize_rejects_invalid_or_unauthorized_storage_key(self, api_client, dataroom):
        """Test finalizing a dataroom upload with an invalid, unauthorized, or traversing storage key returns HTTP 400."""
        api_client.force_authenticate(user=dataroom.created_by)
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        org_id = dataroom.created_by.organization.id

        invalid_keys = [
            '../run/secrets/app/secret_key',
            f"{org_id}/../secret.txt",
            f"{org_id}/%2e%2e/secret.txt",
            f"{org_id}/%252e%252e/secret.txt",
            'other_org/ab/malicious.pdf',
            'no_prefix_key.pdf',
        ]

        for key in invalid_keys:
            data = {
                'storage_key': key,
                'unique_name': 'test.pdf',
                'file_size': 100,
                'content_type': 'application/pdf',
            }
            response = api_client.post(url_finalize, data, format='json')
            assert response.status_code == status.HTTP_400_BAD_REQUEST, f"Key {key} should have been rejected with 400, got {response.status_code}"

    @patch('datarooms.views.fileserver_client.get_file_info', return_value={'exists': True, 'size': 1024})
    def test_dataroom_upload_finalize_rejects_already_claimed_storage_key(self, mock_get_info, api_client, dataroom):
        """Finalizing a dataroom upload with an already registered storage key returns HTTP 400."""
        api_client.force_authenticate(user=dataroom.created_by)
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        org_id = dataroom.created_by.organization.id
        claimed_key = f"{org_id}/dataroom/claimed.pdf"

        Document.objects.create(
            name="ExistingDataroomDoc.pdf",
            organization=dataroom.created_by.organization,
            created_by=dataroom.created_by,
            original_storage_key=claimed_key,
            storage_key=claimed_key,
        )

        data = {
            'storage_key': claimed_key,
            'unique_name': 'duplicate_dataroom.pdf',
            'content_type': 'application/pdf',
        }
        response = api_client.post(url_finalize, data, format='json')
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'This storage key has already been registered.' in response.data['detail']




class TestDataroomDocumentViewSet:

    def test_rename_document_success(self, api_client, dataroom, document):
        """Test successfully renaming a dataroom document."""
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name)
        url = f'/api/v1/dataroom-documents/{ddoc.id}/'
        data = {'name': 'New Document Name.pdf'}

        response = api_client.patch(url, data)
        assert response.status_code == status.HTTP_200_OK
        assert response.json()['name'] == 'New Document Name.pdf'

        ddoc.refresh_from_db()
        assert ddoc.name == 'New Document Name.pdf'

    def test_rename_document_duplicate_name_in_same_folder_fails(self, api_client, dataroom, document):
        """Test renaming a document to a name that already exists in the same folder returns 400."""
        doc2 = Document.objects.create(name='Doc B.pdf', organization=dataroom.organization, created_by=dataroom.created_by)
        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, document=document, name='Doc A.pdf')
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, document=doc2, name='Doc B.pdf')

        url = f'/api/v1/dataroom-documents/{ddoc2.id}/'
        data = {'name': 'Doc A.pdf'}

        response = api_client.patch(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'name' in response.json()

    def test_rename_direct_upload_document_physical_name_collision_handled_gracefully(self, api_client, dataroom, user, organization):
        """
        Test that renaming a direct upload document in visual folder 2 to the same name
        as a direct upload in visual folder 1 (both sharing the physical system vault folder)
        does not crash with IntegrityError (500) and updates the visual name smoothly.
        """
        from datarooms.services import get_or_create_dataroom_storage_folder
        storage_folder = get_or_create_dataroom_storage_folder(dataroom, requesting_user=user)

        # 2 direct upload documents in the same physical vault folder by the same user
        doc1 = Document.objects.create(name='contract.pdf', organization=organization, created_by=user, folder=storage_folder)
        doc2 = Document.objects.create(name='other.pdf', organization=organization, created_by=user, folder=storage_folder)

        # 2 different visual folders in the dataroom
        vfolder1 = DataroomFolder.objects.create(dataroom=dataroom, name="Folder 1")
        vfolder2 = DataroomFolder.objects.create(dataroom=dataroom, name="Folder 2")

        ddoc1 = DataroomDocument.objects.create(dataroom=dataroom, folder=vfolder1, document=doc1, name='contract.pdf', is_direct_upload=True)
        ddoc2 = DataroomDocument.objects.create(dataroom=dataroom, folder=vfolder2, document=doc2, name='other.pdf', is_direct_upload=True)

        url = f'/api/v1/dataroom-documents/{ddoc2.id}/'
        data = {'name': 'contract.pdf'}

        response = api_client.patch(url, data)
        assert response.status_code == status.HTTP_200_OK
        ddoc2.refresh_from_db()
        assert ddoc2.name == 'contract.pdf'

    def test_rename_document_other_user_dataroom_returns_404(self, api_client, user2, organization, document):
        """Test user cannot rename document in another user's dataroom."""
        other_room = Dataroom.objects.create(name="Other Room", organization=organization, created_by=user2)
        ddoc = DataroomDocument.objects.create(dataroom=other_room, document=document, name='Doc.pdf')

        url = f'/api/v1/dataroom-documents/{ddoc.id}/'
        data = {'name': 'New Name'}
        response = api_client.patch(url, data)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_toggle_document_star_success(self, api_client, dataroom, document):
        """Test toggling a dataroom document's starred status."""
        ddoc = DataroomDocument.objects.create(dataroom=dataroom, document=document, name=document.name, is_starred=False)
        url = f'/api/v1/dataroom-documents/{ddoc.id}/'

        response = api_client.patch(url, {'is_starred': True})
        assert response.status_code == status.HTTP_200_OK
        assert response.json()['is_starred'] is True

        ddoc.refresh_from_db()
        assert ddoc.is_starred is True

    def test_rename_direct_uploaded_document_propagates(self, api_client, dataroom):
        """Test that renaming a direct uploaded dataroom document renames its backing library document."""
        # 1. Finalize an upload to create backing Document
        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        data_finalize = {
            'storage_key': f'{dataroom.organization.id}/uploads/temp.txt',
            'unique_name': 'temp.txt',
            'file_size': 12,
            'content_type': 'text/plain',
        }
        res = api_client.post(url_finalize, data_finalize, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        # Find the DataroomDocument and its backing Document
        ddoc = DataroomDocument.objects.get(dataroom=dataroom, name='temp.txt')
        backing_doc = ddoc.document
        assert backing_doc.name == 'temp.txt'

        # 2. Rename DataroomDocument via PATCH
        url_patch = f'/api/v1/dataroom-documents/{ddoc.id}/'
        res_patch = api_client.patch(url_patch, {'name': 'renamed_temp.txt'}, format='json')
        assert res_patch.status_code == status.HTTP_200_OK

        # 3. Verify renaming propagated
        ddoc.refresh_from_db()
        assert ddoc.name == 'renamed_temp.txt'
        backing_doc.refresh_from_db()
        assert backing_doc.name == 'renamed_temp.txt'

    def test_dataroom_name_collision_isolates_library_folders(self, api_client, dataroom):
        """
        Test that multiple datarooms with the same name do not share library folders,
        and deleting one does not delete the other's backing library folder.
        """
        from documents.models import Folder
        from unittest.mock import patch

        org = dataroom.created_by.organization
        root_folder = Folder.objects.get_root_for_org(org)

        # 1. Create a second dataroom with the exact same name
        from datarooms.models import Dataroom
        second_dataroom = Dataroom.objects.create(
            organization=org,
            name=dataroom.name,
            created_by=dataroom.created_by
        )

        # 2. Finalize upload for first dataroom
        url_finalize_1 = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        res_1 = api_client.post(url_finalize_1, {
            'storage_key': f'{dataroom.organization.id}/uploads/temp1.txt',
            'unique_name': 'temp1.txt',
            'file_size': 12,
            'content_type': 'text/plain',
        }, format='json')
        assert res_1.status_code == status.HTTP_202_ACCEPTED

        # 3. Finalize upload for second dataroom
        url_finalize_2 = f'/api/v1/datarooms/{second_dataroom.id}/uploads/finalize/'
        res_2 = api_client.post(url_finalize_2, {
            'storage_key': f'{second_dataroom.organization.id}/uploads/temp2.txt',
            'unique_name': 'temp2.txt',
            'file_size': 15,
            'content_type': 'text/plain',
        }, format='json')
        assert res_2.status_code == status.HTTP_202_ACCEPTED

        # 4. Verify two distinct library folders exist under system vault __datarooms__
        system_vault = Folder.objects.get(organization=org, parent=root_folder, name="__datarooms__")
        assert Folder.objects.filter(
            organization=org, parent=system_vault, name=str(dataroom.id)
        ).exists()
        assert Folder.objects.filter(
            organization=org, parent=system_vault, name=str(second_dataroom.id)
        ).exists()

        # 5. Delete the first dataroom
        with patch('documents.services.fileserver_client.delete_file') as mock_delete:
            url_delete = f'/api/v1/datarooms/{dataroom.id}/'
            response = api_client.delete(url_delete)
            assert response.status_code == status.HTTP_204_NO_CONTENT

        # 6. Verify first library folder is deleted but the second library folder still exists!
        assert not Folder.objects.filter(
            organization=org, parent=system_vault, name=str(dataroom.id)
        ).exists()
        assert Folder.objects.filter(
            organization=org, parent=system_vault, name=str(second_dataroom.id)
        ).exists()

    def test_delete_dataroom_without_created_by_cleans_up_backing_folder(self, api_client, organization, user):
        """
        Test that delete_dataroom cleans up the backing folder even if dataroom.created_by is None.
        """
        from documents.models import Folder
        from datarooms.models import Dataroom
        from datarooms.services import delete_dataroom
        from datarooms.utils import get_dataroom_storage_folder_name

        root_folder = Folder.objects.get_root_for_org(organization)
        user_uploads = Folder.objects.create(
            organization=organization,
            parent=root_folder,
            name="Dataroom Uploads",
            created_by=user,
        )

        dr = Dataroom.objects.create(
            organization=organization,
            name="No Creator Dataroom",
            created_by=None,
        )

        storage_folder_name = get_dataroom_storage_folder_name(dr.name, dr)
        dr_folder = Folder.objects.create(
            organization=organization,
            parent=user_uploads,
            name=storage_folder_name,
            created_by=user,
        )

        assert Folder.objects.filter(id=dr_folder.id).exists()

        delete_dataroom(dr)

        assert not Dataroom.objects.filter(id=dr.id).exists()
        assert not Folder.objects.filter(id=dr_folder.id).exists()


class TestDataroomFolderMtimeUpdates:
    def test_touch_dataroom_folder_ancestors_updates_tree(self, dataroom):
        """Test that touch_dataroom_folder_ancestors updates the timestamp of dataroom folder and ancestors."""
        past_time = timezone.now() - timedelta(days=2)
        root_folder = DataroomFolder.objects.create(name="DR Root", dataroom=dataroom)
        sub1 = DataroomFolder.objects.create(name="DR Sub1", parent=root_folder, dataroom=dataroom)
        sub2 = DataroomFolder.objects.create(name="DR Sub2", parent=sub1, dataroom=dataroom)

        DataroomFolder.objects.filter(id__in=[root_folder.id, sub1.id, sub2.id]).update(updated_at=past_time)
        root_folder.refresh_from_db()
        sub1.refresh_from_db()
        sub2.refresh_from_db()
        assert root_folder.updated_at == past_time
        assert sub1.updated_at == past_time
        assert sub2.updated_at == past_time

        touch_dataroom_folder_ancestors(sub2)

        root_folder.refresh_from_db()
        sub1.refresh_from_db()
        sub2.refresh_from_db()
        assert root_folder.updated_at > past_time
        assert sub1.updated_at > past_time
        assert sub2.updated_at > past_time

    def test_create_dataroom_folder_touches_parent(self, api_client, dataroom):
        """Test creating a subfolder in dataroom touches its parent DataroomFolder."""
        api_client.force_authenticate(user=dataroom.created_by)
        parent_folder = DataroomFolder.objects.create(name="Parent", dataroom=dataroom)
        past_time = timezone.now() - timedelta(days=2)
        DataroomFolder.objects.filter(id=parent_folder.id).update(updated_at=past_time)
        parent_folder.refresh_from_db()
        assert parent_folder.updated_at == past_time

        res = api_client.post('/api/v1/dataroom-folders/', {
            'name': 'New Child Folder',
            'parent': parent_folder.id,
            'dataroom': dataroom.id
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED

        parent_folder.refresh_from_db()
        assert parent_folder.updated_at > past_time

    def test_move_dataroom_items_touches_source_and_dest_folders(self, api_client, dataroom, document):
        """Test moving dataroom items touches both source and destination DataroomFolders."""
        api_client.force_authenticate(user=dataroom.created_by)
        source_folder = DataroomFolder.objects.create(name="Source DR", dataroom=dataroom)
        dest_folder = DataroomFolder.objects.create(name="Dest DR", dataroom=dataroom)
        ddoc = DataroomDocument.objects.create(name="file.pdf", dataroom=dataroom, folder=source_folder, document=document)

        past_time = timezone.now() - timedelta(days=2)
        DataroomFolder.objects.filter(id__in=[source_folder.id, dest_folder.id]).update(updated_at=past_time)
        source_folder.refresh_from_db()
        dest_folder.refresh_from_db()
        assert source_folder.updated_at == past_time
        assert dest_folder.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/move-content/', {
            'dataroom_document_ids': [ddoc.id],
            'dataroom_folder_ids': [],
            'destination_folder_id': dest_folder.id
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        source_folder.refresh_from_db()
        dest_folder.refresh_from_db()
        assert source_folder.updated_at > past_time
        assert dest_folder.updated_at > past_time

    def test_remove_nested_folder_with_documents_succeeds(self, api_client, dataroom, document):
        """
        Regression test: Deleting a parent folder that contains subfolders with documents
        must not crash with DataroomFolder.DoesNotExist when attempting to touch deleted subfolder parents.
        """
        api_client.force_authenticate(user=dataroom.created_by)
        parent_folder = DataroomFolder.objects.create(name="Parent Folder", dataroom=dataroom)
        child_folder = DataroomFolder.objects.create(name="Child Folder", parent=parent_folder, dataroom=dataroom)
        DataroomDocument.objects.create(name="child_doc.pdf", dataroom=dataroom, folder=child_folder, document=document)

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/remove-content/', {
            'dataroom_document_ids': [],
            'dataroom_folder_ids': [parent_folder.id]
        }, format='json')
        assert res.status_code == status.HTTP_204_NO_CONTENT
        assert not DataroomFolder.objects.filter(id__in=[parent_folder.id, child_folder.id]).exists()

    def test_touch_dataroom_folder_ancestors_with_cycle_safely_terminates(self, dataroom):
        """Test that touch_dataroom_folder_ancestors does not infinite-loop if there is a cycle."""
        f1 = DataroomFolder.objects.create(name="F1", dataroom=dataroom)
        f2 = DataroomFolder.objects.create(name="F2", parent=f1, dataroom=dataroom)
        # Mock a cycle in memory
        f1.parent = f2
        touch_dataroom_folder_ancestors(f2)  # Should terminate cleanly without hanging

    def test_upload_finalize_touches_destination_folder_mtime(self, api_client, dataroom):
        """Test that finalizing direct dataroom upload touches destination DataroomFolder updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        dest_folder = DataroomFolder.objects.create(name="Upload Target", dataroom=dataroom)
        past_time = timezone.now() - timedelta(days=2)
        DataroomFolder.objects.filter(id=dest_folder.id).update(updated_at=past_time)
        dest_folder.refresh_from_db()
        assert dest_folder.updated_at == past_time

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        res = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/test_file.pdf',
            'unique_name': 'test_file.pdf',
            'file_size': 100,
            'content_type': 'application/pdf',
            'destination_folder_id': dest_folder.id,
        }, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        dest_folder.refresh_from_db()
        assert dest_folder.updated_at > past_time

    def test_ensure_paths_touches_parent_folder_mtime(self, api_client, dataroom):
        """Test that ensure_paths creates child folders and touches parent_folder updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        parent_folder = DataroomFolder.objects.create(name="Base Folder", dataroom=dataroom)
        past_time = timezone.now() - timedelta(days=2)
        DataroomFolder.objects.filter(id=parent_folder.id).update(updated_at=past_time)
        parent_folder.refresh_from_db()
        assert parent_folder.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/ensure-paths/', {
            'paths': ['SubDir/NestedDir'],
            'parent_folder_id': parent_folder.id,
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED

        parent_folder.refresh_from_db()
        assert parent_folder.updated_at > past_time

    def test_add_content_touches_destination_folder_mtime(self, api_client, dataroom, document):
        """Test that adding library content to a dataroom folder touches destination DataroomFolder updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        dest_folder = DataroomFolder.objects.create(name="Add Content Target", dataroom=dataroom)
        past_time = timezone.now() - timedelta(days=2)
        DataroomFolder.objects.filter(id=dest_folder.id).update(updated_at=past_time)
        dest_folder.refresh_from_db()
        assert dest_folder.updated_at == past_time

        add_to_folder_url = f'/api/v1/datarooms/{dataroom.id}/add-content/'
        res = api_client.post(add_to_folder_url, {
            'document_ids': [str(document.id)],
            'destination_folder_id': str(dest_folder.id)
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dest_folder.refresh_from_db()
        assert dest_folder.updated_at > past_time

    def test_touch_dataroom_directly(self, dataroom):
        """Test touch_dataroom updates dataroom updated_at timestamp."""
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        touch_dataroom(dataroom)
        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_touch_dataroom_folder_ancestors_touches_dataroom(self, dataroom):
        """Test touch_dataroom_folder_ancestors bubbles up and updates Dataroom updated_at."""
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        sub_folder = DataroomFolder.objects.create(name="SubFolder", dataroom=dataroom)
        DataroomFolder.objects.filter(id=sub_folder.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        sub_folder.refresh_from_db()
        assert dataroom.updated_at == past_time
        assert sub_folder.updated_at == past_time

        touch_dataroom_folder_ancestors(sub_folder)
        dataroom.refresh_from_db()
        sub_folder.refresh_from_db()
        assert sub_folder.updated_at > past_time
        assert dataroom.updated_at > past_time

    def test_create_root_folder_touches_dataroom(self, api_client, dataroom):
        """Test creating a root folder in dataroom touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.post('/api/v1/dataroom-folders/', {
            'name': 'Root Folder',
            'dataroom': dataroom.id
        }, format='json')
        assert res.status_code == status.HTTP_201_CREATED

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_upload_finalize_root_touches_dataroom(self, api_client, dataroom):
        """Test finalizing an upload in dataroom root touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        url_finalize = f'/api/v1/datarooms/{dataroom.id}/uploads/finalize/'
        res = api_client.post(url_finalize, {
            'storage_key': f'{dataroom.organization.id}/uploads/root_file.pdf',
            'unique_name': 'root_file.pdf',
            'file_size': 100,
            'content_type': 'application/pdf',
        }, format='json')
        assert res.status_code == status.HTTP_202_ACCEPTED

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_add_content_root_touches_dataroom(self, api_client, dataroom, document):
        """Test adding workspace content to dataroom root touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/add-content/', {
            'document_ids': [str(document.id)],
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_remove_root_content_touches_dataroom(self, api_client, dataroom, document):
        """Test removing content from dataroom root touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        ddoc = DataroomDocument.objects.create(name="root_doc.pdf", dataroom=dataroom, folder=None, document=document)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/remove-content/', {
            'dataroom_document_ids': [ddoc.id],
            'dataroom_folder_ids': [],
        }, format='json')
        assert res.status_code == status.HTTP_204_NO_CONTENT

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_reorder_items_root_touches_dataroom(self, api_client, dataroom, document):
        """Test reordering items at root touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        ddoc1 = DataroomDocument.objects.create(name="doc1.pdf", dataroom=dataroom, folder=None, document=document)
        f1 = DataroomFolder.objects.create(name="folder1", dataroom=dataroom, parent=None)
        DataroomItemOrder.objects.create(dataroom=dataroom, parent_folder=None, item_type="document", dataroom_document=ddoc1, position=0)
        DataroomItemOrder.objects.create(dataroom=dataroom, parent_folder=None, item_type="folder", folder=f1, position=1)

        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/reorder-items/', {
            'parent_id': None,
            'ordered_items': [
                {'id': f1.id, 'type': 'folder'},
                {'id': ddoc1.id, 'type': 'document'},
            ]
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_rename_dataroom_document_touches_dataroom(self, api_client, dataroom, document):
        """Test renaming a DataroomDocument touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        ddoc = DataroomDocument.objects.create(name="old_name.pdf", dataroom=dataroom, folder=None, document=document)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.patch(f'/api/v1/dataroom-documents/{ddoc.id}/', {
            'name': 'new_name.pdf',
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_move_items_touches_dataroom(self, api_client, dataroom, document):
        """Test moving items inside a dataroom touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        source_folder = DataroomFolder.objects.create(name="Src Folder", dataroom=dataroom)
        dest_folder = DataroomFolder.objects.create(name="Dst Folder", dataroom=dataroom)
        ddoc = DataroomDocument.objects.create(name="doc.pdf", dataroom=dataroom, folder=source_folder, document=document)

        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/move-content/', {
            'dataroom_document_ids': [ddoc.id],
            'dataroom_folder_ids': [],
            'destination_folder_id': dest_folder.id
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_rename_dataroom_folder_touches_dataroom(self, api_client, dataroom):
        """Test renaming a DataroomFolder touches Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        folder = DataroomFolder.objects.create(name="Original Name", dataroom=dataroom)
        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        assert dataroom.updated_at == past_time

        res = api_client.patch(f'/api/v1/dataroom-folders/{folder.id}/', {
            'name': 'Renamed Folder',
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.updated_at > past_time

    def test_reorder_items_nested_folder_touches_dataroom_and_parent_folder(self, api_client, dataroom, document):
        """Test reordering items within a nested folder touches both the parent folder and Dataroom updated_at."""
        api_client.force_authenticate(user=dataroom.created_by)
        parent_folder = DataroomFolder.objects.create(name="Nested Scope", dataroom=dataroom)
        ddoc1 = DataroomDocument.objects.create(name="doc1.pdf", dataroom=dataroom, folder=parent_folder, document=document)
        f1 = DataroomFolder.objects.create(name="child1", dataroom=dataroom, parent=parent_folder)
        DataroomItemOrder.objects.create(dataroom=dataroom, parent_folder=parent_folder, item_type="document", dataroom_document=ddoc1, position=0)
        DataroomItemOrder.objects.create(dataroom=dataroom, parent_folder=parent_folder, item_type="folder", folder=f1, position=1)

        past_time = timezone.now() - timedelta(days=3)
        Dataroom.objects.filter(id=dataroom.id).update(updated_at=past_time)
        DataroomFolder.objects.filter(id=parent_folder.id).update(updated_at=past_time)
        dataroom.refresh_from_db()
        parent_folder.refresh_from_db()
        assert dataroom.updated_at == past_time
        assert parent_folder.updated_at == past_time

        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/reorder-items/', {
            'parent_id': parent_folder.id,
            'ordered_items': [
                {'id': f1.id, 'type': 'folder'},
                {'id': ddoc1.id, 'type': 'document'},
            ]
        }, format='json')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        parent_folder.refresh_from_db()
        assert parent_folder.updated_at > past_time
        assert dataroom.updated_at > past_time

    def test_dataroom_storage_quota_settings_and_enforcement(self, api_client, dataroom, user, user2):
        """Test setting storage quota and enforcing it on uploads."""
        api_client.force_authenticate(user=user)

        # 1. Update storage quota as owner
        res = api_client.patch(f'/api/v1/datarooms/{dataroom.id}/', {'storage_quota_mb': 100})
        assert res.status_code == status.HTTP_200_OK
        assert res.data['storage_quota_mb'] == 100

        # 2. Update storage quota as collaborator is rejected (403 Forbidden)
        from datarooms.models import DataroomCollaborator
        DataroomCollaborator.objects.create(dataroom=dataroom, user=user2)
        api_client.force_authenticate(user=user2)
        res = api_client.patch(f'/api/v1/datarooms/{dataroom.id}/', {'storage_quota_mb': 200})
        assert res.status_code == status.HTTP_403_FORBIDDEN

        # 3. Negative quota rejected
        api_client.force_authenticate(user=user)
        res = api_client.patch(f'/api/v1/datarooms/{dataroom.id}/', {'storage_quota_mb': -5})
        assert res.status_code == status.HTTP_400_BAD_REQUEST

        # 4. Upload exceeding dataroom quota is rejected
        dataroom.storage_quota_mb = 10  # 10 MB limit
        dataroom.save()

        with patch('datarooms.views.fileserver_client.generate_upload_url', return_value='http://mocked/upload'):
            # 12 MB upload exceeds 10 MB limit
            res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/uploads/request/', {
                'file_name': 'large_video.mp4',
                'file_size': 12 * 1024 * 1024,
                'content_type': 'video/mp4'
            })
            assert res.status_code == status.HTTP_400_BAD_REQUEST
            assert 'exceed the Dataroom storage limit of 10 MB' in res.data['detail']

            # 5 MB upload within 10 MB limit succeeds
            res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/uploads/request/', {
                'file_name': 'small_file.pdf',
                'file_size': 5 * 1024 * 1024,
                'content_type': 'application/pdf'
            })
            assert res.status_code == status.HTTP_200_OK

    def test_dataroom_storage_version_defaults_and_vault_hierarchy(self, api_client, user, organization):
        """Test newly created dataroom defaults to storage_version=2 and uses __datarooms__ vault."""
        api_client.force_authenticate(user=user)
        res = api_client.post('/api/v1/datarooms/', {'name': 'Modern Vault Dataroom'})
        assert res.status_code == status.HTTP_201_CREATED
        assert res.data['storage_version'] == 2

        dataroom = Dataroom.objects.get(id=res.data['id'])
        assert dataroom.storage_version == 2

        # Finalize direct upload into v2 dataroom
        from datarooms.views import DataroomViewSet
        view = DataroomViewSet()
        vault_folder = view._ensure_library_folder_path(user, dataroom, relative_path="Subfolder/file.pdf")
        assert vault_folder.parent.name == str(dataroom.id)
        assert vault_folder.parent.parent.name == "__datarooms__"
        assert vault_folder.parent.created_by is None

    def test_v1_dataroom_feature_gating_and_upgrade(self, api_client, user, user2, organization):
        """Test that v1 dataroom gates collaboration/transfer and can be upgraded to v2."""
        api_client.force_authenticate(user=user)
        dataroom = Dataroom.objects.create(name="Legacy Dataroom", organization=organization, created_by=user, storage_version=1)

        # 1. Attempt adding collaborator on v1 dataroom -> rejected
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/collaborators/', {'user_ids': [str(user2.id)]})
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert 'legacy storage (v1)' in res.data['detail']

        # 2. Attempt transfer ownership on v1 dataroom -> rejected
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/transfer-ownership/', {'new_owner_id': str(user2.id)})
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert 'legacy storage (v1)' in res.data['detail']

        # 3. Upgrade dataroom to v2
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/upgrade-storage/')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['storage_version'] == 2

        dataroom.refresh_from_db()
        assert dataroom.storage_version == 2

        # 4. Now adding collaborator on upgraded room succeeds
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/collaborators/', {'user_ids': [str(user2.id)]})
        assert res.status_code == status.HTTP_201_CREATED

    def test_v1_dataroom_upgrade_with_duplicate_document_names_in_legacy_folders(self, api_client, user, organization):
        """Test that upgrading a v1 dataroom handles duplicate document and folder names across legacy backing roots without IntegrityError."""
        api_client.force_authenticate(user=user)
        dataroom = Dataroom.objects.create(name="Project Omega", organization=organization, created_by=user, storage_version=1)

        root_folder = Folder.objects.get_root_for_org(organization)
        from core.models import User
        user2 = User.objects.create_user(
            username="collab_legacy",
            email="collab_legacy@example.com",
            password="password123",
            organization=organization,
        )
        # Create two legacy "Dataroom Uploads" roots (from different users' legacy paths)
        legacy_uploads_1 = Folder.objects.create(
            organization=organization,
            parent=root_folder,
            name="Dataroom Uploads",
            created_by=user,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )
        legacy_uploads_2 = Folder.objects.create(
            organization=organization,
            parent=root_folder,
            name="Dataroom Uploads",
            created_by=user2,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )

        legacy_name = get_dataroom_storage_folder_name(dataroom.name, dataroom)
        old_folder_1 = Folder.objects.create(
            organization=organization,
            parent=legacy_uploads_1,
            name=legacy_name,
            created_by=user,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )
        old_folder_2 = Folder.objects.create(
            organization=organization,
            parent=legacy_uploads_2,
            name=legacy_name,
            created_by=user2,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )

        # Create two documents with the exact same name created by the same user in different legacy folders
        doc1 = Document.objects.create(
            organization=organization,
            folder=old_folder_1,
            name="Confidential_Report.pdf",
            type="document",
            content_type="application/pdf",
            status="ready",
            created_by=user
        )
        doc2 = Document.objects.create(
            organization=organization,
            folder=old_folder_2,
            name="Confidential_Report.pdf",
            type="document",
            content_type="application/pdf",
            status="ready",
            created_by=user
        )

        # Create two subfolders with the same name created by the same user in different legacy folders
        subf1 = Folder.objects.create(
            organization=organization,
            parent=old_folder_1,
            name="Financials",
            created_by=user,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )
        subf2 = Folder.objects.create(
            organization=organization,
            parent=old_folder_2,
            name="Financials",
            created_by=user2,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )

        # Perform upgrade
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/upgrade-storage/')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.storage_version == 2

        doc1.refresh_from_db()
        doc2.refresh_from_db()
        subf1.refresh_from_db()
        subf2.refresh_from_db()

        # Both documents should now be in the new vault folder with distinct names
        assert doc1.folder_id == doc2.folder_id
        assert doc1.name != doc2.name

        # Both subfolders should now be in the new vault folder with distinct names
        assert subf1.parent_id == subf2.parent_id

    def test_v1_dataroom_upgrade_clears_created_by_on_subfolders_and_deducts_user_quota(self, api_client, user, organization):
        """Test that upgrading a v1 dataroom clears created_by on subfolders and descendants to obey the vault invariant and deducts user quota."""
        api_client.force_authenticate(user=user)
        dataroom = Dataroom.objects.create(name="Project Beta", organization=organization, created_by=user, storage_version=1)

        root_folder = Folder.objects.get_root_for_org(organization)
        legacy_uploads = Folder.objects.create(organization=organization, parent=root_folder, name="Dataroom Uploads", created_by=user)
        legacy_name = get_dataroom_storage_folder_name(dataroom.name, dataroom)
        old_folder = Folder.objects.create(organization=organization, parent=legacy_uploads, name=legacy_name, created_by=user)

        # Create child subfolder and nested subfolder in the legacy backing directory
        subf = Folder.objects.create(organization=organization, parent=old_folder, name="Reports", created_by=user)
        nested_subf = Folder.objects.create(organization=organization, parent=subf, name="2026", created_by=user)

        # Direct doc under dataroom root
        doc_root = Document.objects.create(
            organization=organization, folder=old_folder, name="Root.pdf",
            type="document", content_type="application/pdf", file_size=1000,
            status="ready", created_by=user
        )
        # Doc in subfolder
        doc_sub = Document.objects.create(
            organization=organization, folder=subf, name="Sub.pdf",
            type="document", content_type="application/pdf", file_size=2000,
            status="ready", created_by=user
        )
        # Doc in nested subfolder
        doc_nested = Document.objects.create(
            organization=organization, folder=nested_subf, name="Nested.pdf",
            type="document", content_type="application/pdf", file_size=2000,
            status="ready", created_by=user
        )
        # Personal document outside dataroom
        personal_folder = Folder.objects.create(organization=organization, parent=root_folder, name="My Private Docs", created_by=user)
        personal_doc = Document.objects.create(
            organization=organization, folder=personal_folder, name="Personal.pdf",
            type="document", content_type="application/pdf", file_size=500,
            status="ready", created_by=user
        )

        user.total_document_size = 5500
        user.save(update_fields=['total_document_size'])

        # Perform upgrade
        res = api_client.post(f'/api/v1/datarooms/{dataroom.id}/upgrade-storage/')
        assert res.status_code == status.HTTP_200_OK

        dataroom.refresh_from_db()
        assert dataroom.storage_version == 2

        subf.refresh_from_db()
        nested_subf.refresh_from_db()
        assert subf.created_by is None
        assert nested_subf.created_by is None

        doc_root.refresh_from_db()
        doc_sub.refresh_from_db()
        doc_nested.refresh_from_db()
        assert is_dataroom_vault_document(doc_root) is True
        assert is_dataroom_vault_document(doc_sub) is True
        assert is_dataroom_vault_document(doc_nested) is True

        user.refresh_from_db()
        assert user.total_document_size == 500

    def test_dataroom_stats(self, api_client, user, organization):
        """
        Test retrieving aggregate stats for a dataroom (total_views, unique_viewers, duration, downloads).
        """
        dataroom = Dataroom.objects.create(name="Analytics Room", organization=organization, created_by=user)
        link1 = ShareLink.objects.create(dataroom=dataroom, created_by=user)
        link2 = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # 4 sessions across 2 links: 3 unique non-empty emails (alice, bob, bounce), 1 empty email
        s1 = ViewSession.objects.create(
            share_link=link1,
            viewer_email="alice@example.com",
            duration_seconds=120,
            downloaded_at=timezone.now(),
        )
        s2 = ViewSession.objects.create(
            share_link=link1,
            viewer_email="bob@example.com",
            duration_seconds=60,
        )
        s3 = ViewSession.objects.create(
            share_link=link2,
            viewer_email="",
            duration_seconds=30,
        )
        # 0-second bounce session
        s4 = ViewSession.objects.create(
            share_link=link2,
            viewer_email="bounce@example.com",
            duration_seconds=0,
        )

        # 1 visit download under session 2
        DataroomVisit.objects.create(
            view_session=s2,
            downloaded_at=timezone.now(),
        )

        response = api_client.get(f'/api/v1/datarooms/{dataroom.id}/stats/')
        assert response.status_code == status.HTTP_200_OK
        data = response.data
        # total_views includes the 0s bounce (4 total)
        assert data['total_views'] == 4
        assert data['unique_viewers'] == 3
        assert data['total_duration_seconds'] == 210
        # avg_duration_seconds uses 3 engaged sessions: 210 / 3 = 70.0 (not 210 / 4 = 52.5)
        assert data['avg_duration_seconds'] == 70.0
        assert data['total_downloads'] == 2  # 1 session download + 1 visit download

    def test_dataroom_stats_empty(self, api_client, user, organization):
        """
        Test dataroom stats when no sessions exist.
        """
        dataroom = Dataroom.objects.create(name="Empty Stats Room", organization=organization, created_by=user)
        response = api_client.get(f'/api/v1/datarooms/{dataroom.id}/stats/')
        assert response.status_code == status.HTTP_200_OK
        assert response.data == {
            'total_views': 0,
            'unique_viewers': 0,
            'total_duration_seconds': 0,
            'avg_duration_seconds': 0,
            'total_downloads': 0,
        }

    def test_dataroom_stats_with_anonymous_viewers(self, api_client, user, organization):
        """
        Test that unique_viewers correctly counts anonymous viewers by IP address,
        deduplicates multiple sessions from the same IP, and omits records where both
        email and IP are missing.
        """
        dataroom = Dataroom.objects.create(name="Anonymous Stats Room", organization=organization, created_by=user)
        link = ShareLink.objects.create(dataroom=dataroom, created_by=user)

        # 1. Identified viewer (Alice) from IP 1.1.1.1
        ViewSession.objects.create(share_link=link, viewer_email="alice@example.com", ip_address="1.1.1.1", duration_seconds=60)
        # 2. Identified viewer (Alice) again from another IP 2.2.2.2 (should deduplicate to 1 Alice)
        ViewSession.objects.create(share_link=link, viewer_email="alice@example.com", ip_address="2.2.2.2", duration_seconds=45)
        # 3. Anonymous viewer from IP 1.1.1.1 (should be distinct from email:alice@example.com)
        ViewSession.objects.create(share_link=link, viewer_email="", ip_address="1.1.1.1", duration_seconds=30)
        # 4. Same anonymous viewer from IP 1.1.1.1 (should deduplicate with #3)
        ViewSession.objects.create(share_link=link, viewer_email="", ip_address="1.1.1.1", duration_seconds=20)
        # 5. Different anonymous viewer from IP 3.3.3.3
        ViewSession.objects.create(share_link=link, viewer_email="", ip_address="3.3.3.3", duration_seconds=15)
        # 6. Anonymous session with no IP (None) -> omitted from unique_viewers
        ViewSession.objects.create(share_link=link, viewer_email="", ip_address=None, duration_seconds=10)
        # 7. Anonymous session with empty string IP ("") -> omitted from unique_viewers
        ViewSession.objects.create(share_link=link, viewer_email="", ip_address="", duration_seconds=5)

        response = api_client.get(f'/api/v1/datarooms/{dataroom.id}/stats/')
        assert response.status_code == status.HTTP_200_OK
        data = response.data

        # Total views counts all 7 sessions
        assert data['total_views'] == 7
        # Unique viewers: 1 (alice) + 1 (anon 1.1.1.1) + 1 (anon 3.3.3.3) = 3 (unidentified IPs omitted)
        assert data['unique_viewers'] == 3


def _make_test_png():
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
    )


class TestDataroomBannerGalleryAndBrandingViews:
    def test_update_banner_mode_and_logo_mode(self, api_client, dataroom):
        url = f'/api/v1/datarooms/{dataroom.id}/'
        response = api_client.patch(url, {
            "banner_mode": "gallery",
            "logo_mode": "dataroom",
        }, format="json")
        assert response.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert dataroom.banner_mode == "gallery"
        assert dataroom.logo_mode == "dataroom"

    def test_upload_and_remove_brand_logo_override(self, api_client, dataroom):
        url = f'/api/v1/datarooms/{dataroom.id}/'
        logo_file = SimpleUploadedFile("brand.png", _make_test_png(), content_type="image/png")

        # 1. Upload logo override
        response = api_client.patch(url, {"brand_logo_override": logo_file}, format="multipart")
        assert response.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert dataroom.brand_logo_override
        assert response.data["brand_logo_override"] is not None

        # 2. Retrieve detail includes brand_logo_override URL
        detail_res = api_client.get(url)
        assert detail_res.status_code == status.HTTP_200_OK
        assert detail_res.data["brand_logo_override"] is not None

        # 3. Remove logo override
        remove_res = api_client.patch(url, {"remove_brand_logo_override": True}, format="multipart")
        assert remove_res.status_code == status.HTTP_200_OK
        dataroom.refresh_from_db()
        assert not dataroom.brand_logo_override

    def test_upload_svg_brand_logo_override_rejected(self, api_client, dataroom):
        url = f'/api/v1/datarooms/{dataroom.id}/'
        logo_file = SimpleUploadedFile("brand.svg", b"<svg></svg>", content_type="image/svg+xml")
        response = api_client.patch(url, {"brand_logo_override": logo_file}, format="multipart")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "brand_logo_override" in response.data

    def test_banner_images_crud_and_max_limit(self, api_client, dataroom, user2):
        from datarooms.models import DataroomBannerImage

        list_create_url = f'/api/v1/datarooms/{dataroom.id}/banner-images/'

        # 1. List initially empty
        res = api_client.get(list_create_url)
        assert res.status_code == status.HTTP_200_OK
        assert res.data == []

        # 2. Add first banner image
        img_file1 = SimpleUploadedFile("b1.png", _make_test_png(), content_type="image/png")
        res1 = api_client.post(list_create_url, {"image": img_file1, "caption": "Banner 1"}, format="multipart")
        assert res1.status_code == status.HTTP_201_CREATED
        assert res1.data["caption"] == "Banner 1"
        assert res1.data["position"] == 0
        banner1_id = res1.data["id"]

        # 3. Add second banner image (position automatically increments to 1)
        img_file2 = SimpleUploadedFile("b2.png", _make_test_png(), content_type="image/png")
        res2 = api_client.post(list_create_url, {"image": img_file2, "caption": "Banner 2"}, format="multipart")
        assert res2.status_code == status.HTTP_201_CREATED
        assert res2.data["position"] == 1
        banner2_id = res2.data["id"]

        # 4. Collaborator forbidden from uploading
        from datarooms.models import DataroomCollaborator
        DataroomCollaborator.objects.create(dataroom=dataroom, user=user2, role=DataroomCollaborator.ROLE_COLLABORATOR)
        api_client.force_authenticate(user=user2)
        img_fail = SimpleUploadedFile("fail.png", _make_test_png(), content_type="image/png")
        res_fail = api_client.post(list_create_url, {"image": img_fail}, format="multipart")
        assert res_fail.status_code == status.HTTP_403_FORBIDDEN

        # Switch back to owner
        api_client.force_authenticate(user=dataroom.created_by)

        # 5. Update banner image (PATCH)
        detail_url1 = f'/api/v1/datarooms/{dataroom.id}/banner-images/{banner1_id}/'
        patch_res = api_client.patch(detail_url1, {"caption": "Updated Banner 1"}, format="json")
        assert patch_res.status_code == status.HTTP_200_OK
        assert patch_res.data["caption"] == "Updated Banner 1"

        # 6. Delete banner image (DELETE)
        del_res = api_client.delete(detail_url1)
        assert del_res.status_code == status.HTTP_204_NO_CONTENT
        assert not DataroomBannerImage.objects.filter(id=banner1_id).exists()

        # 7. Test max limit of 10 banner images
        # Currently 1 banner exists (banner2). Add 9 more to reach 10.
        for i in range(3, 12):
            img = SimpleUploadedFile(f"b{i}.png", _make_test_png(), content_type="image/png")
            r = api_client.post(list_create_url, {"image": img, "caption": f"Banner {i}"}, format="multipart")
            assert r.status_code == status.HTTP_201_CREATED

        assert DataroomBannerImage.objects.filter(dataroom=dataroom).count() == 10

        # Attempting to add an 11th image must fail with 400 Bad Request
        img_11 = SimpleUploadedFile("b11.png", _make_test_png(), content_type="image/png")
        r_overflow = api_client.post(list_create_url, {"image": img_11}, format="multipart")
        assert r_overflow.status_code == status.HTTP_400_BAD_REQUEST
        assert "Maximum of 10 banner images allowed" in r_overflow.data["detail"]

    def test_reorder_banner_images(self, api_client, dataroom):
        from datarooms.models import DataroomBannerImage

        list_create_url = f'/api/v1/datarooms/{dataroom.id}/banner-images/'
        reorder_url = f'/api/v1/datarooms/{dataroom.id}/banner-images/reorder/'

        # Create 3 images
        ids = []
        for i in range(3):
            img = SimpleUploadedFile(f"b{i}.png", _make_test_png(), content_type="image/png")
            r = api_client.post(list_create_url, {"image": img, "caption": f"Img {i}"}, format="multipart")
            assert r.status_code == status.HTTP_201_CREATED
            ids.append(r.data["id"])

        # Reorder them: reverse order [ids[2] -> 0, ids[1] -> 1, ids[0] -> 2]
        payload = [
            {"id": ids[2], "position": 0},
            {"id": ids[1], "position": 1},
            {"id": ids[0], "position": 2},
        ]
        reorder_res = api_client.post(reorder_url, payload, format="json")
        assert reorder_res.status_code == status.HTTP_200_OK
        reordered_data = reorder_res.data
        assert [item["id"] for item in reordered_data] == [ids[2], ids[1], ids[0]]
        assert [item["position"] for item in reordered_data] == [0, 1, 2]

        # Reorder with dict { "items": [...] } format also works
        payload_dict = {
            "items": [
                {"id": ids[0], "position": 0},
                {"id": ids[1], "position": 1},
                {"id": ids[2], "position": 2},
            ]
        }
        reorder_dict_res = api_client.post(reorder_url, payload_dict, format="json")
        assert reorder_dict_res.status_code == status.HTTP_200_OK

        # Reorder with non-existent banner ID returns 400
        invalid_payload = [{"id": "01NONEXISTENTID", "position": 0}]
        invalid_res = api_client.post(reorder_url, invalid_payload, format="json")
        assert invalid_res.status_code == status.HTTP_400_BAD_REQUEST

    def test_reorder_banner_images_rejects_duplicate_ids_and_positions(self, api_client, dataroom):
        list_create_url = f'/api/v1/datarooms/{dataroom.id}/banner-images/'
        reorder_url = f'/api/v1/datarooms/{dataroom.id}/banner-images/reorder/'

        img1 = SimpleUploadedFile("b1.png", _make_test_png(), content_type="image/png")
        img2 = SimpleUploadedFile("b2.png", _make_test_png(), content_type="image/png")
        r1 = api_client.post(list_create_url, {"image": img1}, format="multipart")
        r2 = api_client.post(list_create_url, {"image": img2}, format="multipart")
        id1, id2 = r1.data["id"], r2.data["id"]

        # Duplicate ID
        dup_id_payload = [{"id": id1, "position": 0}, {"id": id1, "position": 1}]
        res_dup_id = api_client.post(reorder_url, dup_id_payload, format="json")
        assert res_dup_id.status_code == status.HTTP_400_BAD_REQUEST
        assert "Duplicate banner image id" in res_dup_id.data["detail"]

        # Duplicate Position
        dup_pos_payload = [{"id": id1, "position": 0}, {"id": id2, "position": 0}]
        res_dup_pos = api_client.post(reorder_url, dup_pos_payload, format="json")
        assert res_dup_pos.status_code == status.HTTP_400_BAD_REQUEST
        assert "Duplicate position" in res_dup_pos.data["detail"]


@pytest.mark.django_db
class TestDataroomFolderHierarchyAndScopeBoundary:
    """Tests for dataroom folder hierarchy cycle prevention and scope boundary validation."""

    def test_dataroom_folder_cannot_set_parent_to_self(self, api_client, user, dataroom):
        from datarooms.models import DataroomFolder
        df1 = DataroomFolder.objects.create(name="DF1", dataroom=dataroom, created_by=user)

        api_client.force_authenticate(user=user)
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'parent': str(df1.id)}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_dataroom_folder_cannot_set_parent_to_descendant(self, api_client, user, dataroom):
        from datarooms.models import DataroomFolder
        df1 = DataroomFolder.objects.create(name="DF1", dataroom=dataroom, created_by=user)
        df2 = DataroomFolder.objects.create(name="DF2", dataroom=dataroom, parent=df1, created_by=user)
        df3 = DataroomFolder.objects.create(name="DF3", dataroom=dataroom, parent=df2, created_by=user)

        api_client.force_authenticate(user=user)
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'parent': str(df3.id)}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_dataroom_folder_cannot_change_dataroom_on_update(self, api_client, user, dataroom):
        from datarooms.models import Dataroom, DataroomFolder
        dataroom2 = Dataroom.objects.create(name="Other Room", organization=user.organization, created_by=user)
        df1 = DataroomFolder.objects.create(name="DF1", dataroom=dataroom, created_by=user)

        api_client.force_authenticate(user=user)
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'dataroom': str(dataroom2.id)}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_dataroom_folder_cannot_create_with_parent_from_different_dataroom(self, api_client, user, dataroom):
        from datarooms.models import Dataroom, DataroomFolder
        dataroom2 = Dataroom.objects.create(name="Other Room 2", organization=user.organization, created_by=user)
        df_other = DataroomFolder.objects.create(name="Other DF", dataroom=dataroom2, created_by=user)

        api_client.force_authenticate(user=user)
        resp = api_client.post('/api/v1/dataroom-folders/', {
            'name': 'SubDF',
            'dataroom': str(dataroom.id),
            'parent': str(df_other.id),
        }, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST

    def test_dataroom_folder_move_rejects_duplicate_sibling_name_on_parent_only_patch(self, api_client, user, dataroom):
        # Create folder1 at root named "Documents"
        df1 = DataroomFolder.objects.create(name="Documents", dataroom=dataroom, created_by=user)
        # Create target_parent at root named "Archive"
        target_parent = DataroomFolder.objects.create(name="Archive", dataroom=dataroom, created_by=user)
        # Create sibling inside target_parent with same name "Documents"
        DataroomFolder.objects.create(name="Documents", dataroom=dataroom, parent=target_parent, created_by=user)

        api_client.force_authenticate(user=user)
        # Move df1 into target_parent without specifying name in payload
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'parent': str(target_parent.id)}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'already exists' in str(resp.data)

        # Non-conflicting move succeeds
        target_empty = DataroomFolder.objects.create(name="EmptyFolder", dataroom=dataroom, created_by=user)
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'parent': str(target_empty.id)}, format='json')
        assert resp.status_code == status.HTTP_200_OK

        # Patch without changing parent or name (e.g. is_starred) succeeds
        resp = api_client.patch(f'/api/v1/dataroom-folders/{df1.id}/', {'is_starred': True}, format='json')
        assert resp.status_code == status.HTTP_200_OK
        df1.refresh_from_db()
        assert df1.is_starred is True

    def test_dataroom_list_search_matches_name(self, api_client, user, organization):
        """Test GET /api/v1/datarooms/?search= filters datarooms by name."""
        Dataroom.objects.create(name="Alpha Acquisition Room", organization=organization, created_by=user)
        Dataroom.objects.create(name="Beta Series B", organization=organization, created_by=user)

        response = api_client.get('/api/v1/datarooms/', {'search': 'alpha'})
        assert response.status_code == status.HTTP_200_OK
        names = [room['name'] for room in response.data]
        assert names == ["Alpha Acquisition Room"]

    def test_dataroom_content_search_returns_matching_items_with_location(self, api_client, user, organization):
        """
        Test GET /api/v1/datarooms/{id}/search/?q= returns matching folders and documents
        with relative parent path in `location`, without injecting non-matching parent folders.
        """
        room = Dataroom.objects.create(name="Deal Room", organization=organization, created_by=user)
        contracts = DataroomFolder.objects.create(dataroom=room, name="Contracts", created_by=user)
        legal = DataroomFolder.objects.create(
            dataroom=room, name="Legal", parent=contracts, created_by=user
        )
        matched_subfolder = DataroomFolder.objects.create(
            dataroom=room, name="Budget Schedules", parent=contracts, created_by=user
        )
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')
        doc1 = Document.objects.create(
            name="2026_Budget.pdf",
            description="Annual financial forecast",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status='ready',
        )
        doc2 = Document.objects.create(
            name="Welcome.pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status='ready',
        )
        DataroomDocument.objects.create(
            dataroom=room,
            document=doc1,
            folder=legal,
            name="Master Budget Plan.pdf",
        )
        DataroomDocument.objects.create(
            dataroom=room,
            document=doc2,
            name="Welcome.pdf",
        )

        response = api_client.get(f'/api/v1/datarooms/{room.id}/search/', {'q': 'budget'})
        assert response.status_code == status.HTTP_200_OK
        items = response.data['items']
        by_name = {item['name']: item for item in items}

        # Only items matching 'budget' are returned (non-matching 'Legal' folder is not injected)
        assert set(by_name.keys()) == {"Budget Schedules", "Master Budget Plan.pdf"}
        assert by_name["Budget Schedules"]['type'] == 'folder'
        assert by_name["Budget Schedules"]['location'] == "Contracts"
        assert by_name["Master Budget Plan.pdf"]['type'] == 'document'
        assert by_name["Master Budget Plan.pdf"]['location'] == "Contracts / Legal"

    def test_dataroom_content_search_accepts_search_param_and_empty_query(self, api_client, user, organization):
        """
        Regression test: /datarooms/{id}/search/?search=budget must not filter out
        the dataroom itself when the room name does not match the query, and an
        empty query returns {'items': []}.
        """
        room = Dataroom.objects.create(name="Deal Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')
        doc = Document.objects.create(
            name="2026_Budget.pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status='ready',
        )
        DataroomDocument.objects.create(dataroom=room, document=doc, name="2026_Budget.pdf")

        # Regression for #2: ?search= on search_content should return 200, not 404
        response = api_client.get(f'/api/v1/datarooms/{room.id}/search/', {'search': 'budget'})
        assert response.status_code == status.HTTP_200_OK
        assert [item['name'] for item in response.data['items']] == ["2026_Budget.pdf"]

        empty_response = api_client.get(f'/api/v1/datarooms/{room.id}/search/', {'q': '   '})
        assert empty_response.status_code == status.HTTP_200_OK
        assert empty_response.data == {'items': []}

    def test_dataroom_content_search_returns_404_for_non_collaborator_and_cross_org(self, api_client, user, organization):
        """Test non-collaborator in same org and user in another org receive 404 on /datarooms/{id}/search/."""
        room = Dataroom.objects.create(name="Private Room", organization=organization, created_by=user)
        peer = User.objects.create_user(
            username="peer_dr", email="peer_dr@test.com", password="password123", organization=organization
        )
        other_org = Organization.objects.create(name="Other Org")
        outsider = User.objects.create_user(
            username="outsider_dr", email="outsider_dr@test.com", password="password123", organization=other_org
        )

        for unauthorized_user in (peer, outsider):
            api_client.force_authenticate(user=unauthorized_user)
            response = api_client.get(f'/api/v1/datarooms/{room.id}/search/', {'q': 'anything'})
            assert response.status_code == status.HTTP_404_NOT_FOUND


class TestDataroomMoveTightensShareLinkSettings:
    """Regression tests for Issue #514: fail-closed tightening of ShareLinkDataroomSetting on moves."""

    def test_move_content_tightens_docs_and_subtree_across_links_and_blocks_download(
        self, api_client, user, organization
    ):
        room = Dataroom.objects.create(name="Deal Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        dest_folder = DataroomFolder.objects.create(dataroom=room, name="Restricted Folder", created_by=user)
        src_folder = DataroomFolder.objects.create(dataroom=room, name="Open Folder", created_by=user)
        nested_folder = DataroomFolder.objects.create(
            dataroom=room, parent=src_folder, name="Nested Folder", created_by=user
        )

        root_doc = Document.objects.create(
            name="root.pdf",
            type="pdf",
            content_type="application/pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        nested_doc = Document.objects.create(
            name="nested.pdf",
            type="pdf",
            content_type="application/pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        ddoc_root = DataroomDocument.objects.create(dataroom=room, document=root_doc, name="root.pdf")
        ddoc_nested = DataroomDocument.objects.create(
            dataroom=room, document=nested_doc, folder=nested_folder, name="nested.pdf"
        )

        link_restricted = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Restricted Link",
            allow_download=True,
            enable_watermark=False,
        )
        link_hidden = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Hidden Folder Link",
            allow_download=True,
            enable_watermark=False,
        )

        # Configure destination folder differently per share link
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_restricted, dataroom_folder=dest_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_hidden, dataroom_folder=dest_folder
        ).update(is_visible=False, allow_download=True, enable_watermark=False)

        response = api_client.post(
            f'/api/v1/datarooms/{room.id}/move-content/',
            {
                'dataroom_document_ids': [str(ddoc_root.id)],
                'dataroom_folder_ids': [str(src_folder.id)],
                'destination_folder_id': str(dest_folder.id),
            },
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK

        # Verify tightening on link_restricted for all moved items and descendants
        for target_kwargs in (
            {'dataroom_document': ddoc_root},
            {'dataroom_folder': src_folder},
            {'dataroom_folder': nested_folder},
            {'dataroom_document': ddoc_nested},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=link_restricted, **target_kwargs)
            assert setting.is_visible is True
            assert setting.allow_download is False
            assert setting.enable_watermark is True

        # Verify tightening on link_hidden (is_visible=False, allow_download stays True, watermark stays False)
        for target_kwargs in (
            {'dataroom_document': ddoc_root},
            {'dataroom_folder': src_folder},
            {'dataroom_folder': nested_folder},
            {'dataroom_document': ddoc_nested},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=link_hidden, **target_kwargs)
            assert setting.is_visible is False
            assert setting.allow_download is True
            assert setting.enable_watermark is False

        # End-to-end check: public download endpoint must reject downloading the moved document
        public_client = APIClient()
        dl_response = public_client.get(
            f'/api/v1/links/{link_restricted.slug}/download-file/',
            {'dataroom_document_id': str(ddoc_root.id)},
        )
        assert dl_response.status_code == status.HTTP_403_FORBIDDEN

    def test_patch_dataroom_folder_parent_tightens_folder_and_descendants(
        self, api_client, user, organization
    ):
        room = Dataroom.objects.create(name="Patch Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        dest_folder = DataroomFolder.objects.create(dataroom=room, name="Vault", created_by=user)
        src_folder = DataroomFolder.objects.create(dataroom=room, name="Source", created_by=user)
        child_folder = DataroomFolder.objects.create(
            dataroom=room, parent=src_folder, name="Child", created_by=user
        )
        doc = Document.objects.create(
            name="child.pdf",
            type="pdf",
            content_type="application/pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        child_doc = DataroomDocument.objects.create(
            dataroom=room, document=doc, folder=child_folder, name="child.pdf"
        )

        link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Patch Link",
            allow_download=True,
            enable_watermark=False,
        )
        ShareLinkDataroomSetting.objects.filter(
            share_link=link, dataroom_folder=dest_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=True)

        response = api_client.patch(
            f'/api/v1/dataroom-folders/{src_folder.id}/',
            {'parent': str(dest_folder.id)},
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK

        for target_kwargs in (
            {'dataroom_folder': src_folder},
            {'dataroom_folder': child_folder},
            {'dataroom_document': child_doc},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=link, **target_kwargs)
            assert setting.is_visible is True
            assert setting.allow_download is False
            assert setting.enable_watermark is True

    def test_moving_restricted_items_to_open_folder_or_root_preserves_restrictions(
        self, api_client, user, organization
    ):
        room = Dataroom.objects.create(name="No Unlock Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        open_dest = DataroomFolder.objects.create(dataroom=room, name="Open Dest", created_by=user)
        restricted_folder = DataroomFolder.objects.create(dataroom=room, name="Restricted Dir", created_by=user)
        doc_root = Document.objects.create(
            name="secret_root.pdf",
            type="pdf",
            content_type="application/pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        doc_child = Document.objects.create(
            name="secret_child.pdf",
            type="pdf",
            content_type="application/pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        ddoc_root = DataroomDocument.objects.create(dataroom=room, document=doc_root, name="secret_root.pdf")
        ddoc_child = DataroomDocument.objects.create(
            dataroom=room, document=doc_child, folder=restricted_folder, name="secret_child.pdf"
        )

        link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Open Link",
            allow_download=True,
            enable_watermark=False,
        )

        # Restrict items explicitly
        ShareLinkDataroomSetting.objects.filter(
            share_link=link, dataroom_document__in=[ddoc_root, ddoc_child]
        ).update(is_visible=False, allow_download=False, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link, dataroom_folder=restricted_folder
        ).update(is_visible=False, allow_download=False, enable_watermark=True)

        # Move restricted doc and folder into open destination folder via move-content
        res_move = api_client.post(
            f'/api/v1/datarooms/{room.id}/move-content/',
            {
                'dataroom_document_ids': [str(ddoc_root.id)],
                'dataroom_folder_ids': [str(restricted_folder.id)],
                'destination_folder_id': str(open_dest.id),
            },
            format='json',
        )
        assert res_move.status_code == status.HTTP_200_OK

        for target_kwargs in (
            {'dataroom_document': ddoc_root},
            {'dataroom_folder': restricted_folder},
            {'dataroom_document': ddoc_child},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=link, **target_kwargs)
            assert setting.is_visible is False
            assert setting.allow_download is False
            assert setting.enable_watermark is True

        # Also move restricted folder back to root (parent=None) via PATCH
        res_patch = api_client.patch(
            f'/api/v1/dataroom-folders/{restricted_folder.id}/',
            {'parent': None},
            format='json',
        )
        assert res_patch.status_code == status.HTTP_200_OK

        for target_kwargs in (
            {'dataroom_folder': restricted_folder},
            {'dataroom_document': ddoc_child},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=link, **target_kwargs)
            assert setting.is_visible is False
            assert setting.allow_download is False
            assert setting.enable_watermark is True

    def test_move_content_preserves_download_only_document_allow_download(
        self, api_client, user, organization
    ):
        room = Dataroom.objects.create(name="Download Only Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')
        dest_folder = DataroomFolder.objects.create(dataroom=room, name="No Download Dest", created_by=user)

        raw_doc = Document.objects.create(
            name="archive.zip",
            type="file",
            content_type="application/zip",
            download_only=False,
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        oversized_pdf = Document.objects.create(
            name="oversized.pdf",
            type="pdf",
            content_type="application/pdf",
            file_size=500 * 1024 * 1024,
            download_only=False,
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        stale_flag_pdf = Document.objects.create(
            name="stale_flag.pdf",
            type="pdf",
            content_type="application/pdf",
            file_size=1024,
            download_only=True,
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        restricted_download_only_doc = Document.objects.create(
            name="already_disabled.zip",
            type="file",
            content_type="application/zip",
            download_only=False,
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )

        assert oversized_pdf.is_download_only is True
        assert stale_flag_pdf.is_download_only is False

        ddoc_raw = DataroomDocument.objects.create(dataroom=room, document=raw_doc, name="archive.zip")
        ddoc_oversized = DataroomDocument.objects.create(
            dataroom=room, document=oversized_pdf, name="oversized.pdf"
        )
        ddoc_stale = DataroomDocument.objects.create(
            dataroom=room, document=stale_flag_pdf, name="stale_flag.pdf"
        )
        ddoc_restricted = DataroomDocument.objects.create(
            dataroom=room, document=restricted_download_only_doc, name="already_disabled.zip"
        )

        link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Download Only Link",
            allow_download=True,
            enable_watermark=False,
        )
        ShareLinkDataroomSetting.objects.filter(
            share_link=link, dataroom_folder=dest_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link, dataroom_document=ddoc_restricted
        ).update(is_visible=True, allow_download=False, enable_watermark=False)

        response = api_client.post(
            f'/api/v1/datarooms/{room.id}/move-content/',
            {
                'dataroom_document_ids': [
                    str(ddoc_raw.id),
                    str(ddoc_oversized.id),
                    str(ddoc_stale.id),
                    str(ddoc_restricted.id),
                ],
                'dataroom_folder_ids': [],
                'destination_folder_id': str(dest_folder.id),
            },
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK

        raw_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc_raw)
        assert raw_setting.is_visible is True
        assert raw_setting.allow_download is True
        assert raw_setting.enable_watermark is True

        oversized_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc_oversized)
        assert oversized_setting.is_visible is True
        assert oversized_setting.allow_download is True
        assert oversized_setting.enable_watermark is True

        # Rule 5: stale persisted download_only=True on a now-previewable PDF must still be tightened
        stale_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc_stale)
        assert stale_setting.is_visible is True
        assert stale_setting.allow_download is False
        assert stale_setting.enable_watermark is True

        restricted_setting = ShareLinkDataroomSetting.objects.get(share_link=link, dataroom_document=ddoc_restricted)
        assert restricted_setting.is_visible is True
        assert restricted_setting.allow_download is False
        assert restricted_setting.enable_watermark is True

    def test_move_content_inherits_restrictions_from_ancestor_folders(
        self, api_client, user, organization
    ):
        """Moving items into a nested folder must enforce fail-closed restrictions from any ancestor folder."""
        room = Dataroom.objects.create(name="Ancestor Move Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        top_folder = DataroomFolder.objects.create(dataroom=room, name="Top Restricted", created_by=user)
        mid_folder = DataroomFolder.objects.create(
            dataroom=room, name="Mid Open", parent=top_folder, created_by=user
        )
        moved_folder = DataroomFolder.objects.create(dataroom=room, name="Moved Subtree", created_by=user)

        doc1 = Document.objects.create(
            name="loose.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        doc2 = Document.objects.create(
            name="nested_child.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        ddoc1 = DataroomDocument.objects.create(dataroom=room, document=doc1, name="loose.pdf")
        ddoc2 = DataroomDocument.objects.create(
            dataroom=room, document=doc2, folder=moved_folder, name="nested_child.pdf"
        )

        link_restricted = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Restricted Top Link",
            allow_download=True,
            enable_watermark=False,
        )
        link_hidden = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Hidden Top Link",
            allow_download=True,
            enable_watermark=False,
        )

        # Restrict only top_folder while leaving mid_folder unrestricted
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_restricted, dataroom_folder=top_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_restricted, dataroom_folder=mid_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=False)

        ShareLinkDataroomSetting.objects.filter(
            share_link=link_hidden, dataroom_folder=top_folder
        ).update(is_visible=False, allow_download=True, enable_watermark=False)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_hidden, dataroom_folder=mid_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=False)

        response = api_client.post(
            f'/api/v1/datarooms/{room.id}/move-content/',
            {
                'dataroom_document_ids': [str(ddoc1.id)],
                'dataroom_folder_ids': [str(moved_folder.id)],
                'destination_folder_id': str(mid_folder.id),
            },
            format='json',
        )
        assert response.status_code == status.HTTP_200_OK

        for target_filter in (
            {'dataroom_document': ddoc1},
            {'dataroom_folder': moved_folder},
            {'dataroom_document': ddoc2},
        ):
            r_setting = ShareLinkDataroomSetting.objects.get(share_link=link_restricted, **target_filter)
            assert r_setting.allow_download is False
            assert r_setting.enable_watermark is True

            h_setting = ShareLinkDataroomSetting.objects.get(share_link=link_hidden, **target_filter)
            assert h_setting.is_visible is False

    def test_new_items_in_nested_folder_inherit_ancestor_restrictions(self, user, organization):
        """Creating documents or subfolders inside a nested folder must inherit ancestor restrictions."""
        room = Dataroom.objects.create(name="Ancestor Signal Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        top_folder = DataroomFolder.objects.create(dataroom=room, name="Top Restricted", created_by=user)
        mid_folder = DataroomFolder.objects.create(
            dataroom=room, name="Mid Open", parent=top_folder, created_by=user
        )

        link_restricted = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Restricted Top Signal Link",
            allow_download=True,
            enable_watermark=False,
        )
        link_hidden = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Hidden Top Signal Link",
            allow_download=True,
            enable_watermark=False,
        )

        ShareLinkDataroomSetting.objects.filter(
            share_link=link_restricted, dataroom_folder=top_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_restricted, dataroom_folder=mid_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=False)

        ShareLinkDataroomSetting.objects.filter(
            share_link=link_hidden, dataroom_folder=top_folder
        ).update(is_visible=False, allow_download=True, enable_watermark=False)
        ShareLinkDataroomSetting.objects.filter(
            share_link=link_hidden, dataroom_folder=mid_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=False)

        new_pdf = Document.objects.create(
            name="fresh.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        new_zip = Document.objects.create(
            name="archive.zip",
            type="file",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        new_ddoc = DataroomDocument.objects.create(
            dataroom=room, document=new_pdf, folder=mid_folder, name="fresh.pdf"
        )
        new_zip_ddoc = DataroomDocument.objects.create(
            dataroom=room, document=new_zip, folder=mid_folder, name="archive.zip"
        )
        new_subfolder = DataroomFolder.objects.create(
            dataroom=room, name="Deep Subfolder", parent=mid_folder, created_by=user
        )

        for target_filter in (
            {'dataroom_document': new_ddoc},
            {'dataroom_folder': new_subfolder},
        ):
            r_setting = ShareLinkDataroomSetting.objects.get(share_link=link_restricted, **target_filter)
            assert r_setting.allow_download is False
            assert r_setting.enable_watermark is True

            h_setting = ShareLinkDataroomSetting.objects.get(share_link=link_hidden, **target_filter)
            assert h_setting.is_visible is False

        zip_setting = ShareLinkDataroomSetting.objects.get(
            share_link=link_restricted, dataroom_document=new_zip_ddoc
        )
        assert zip_setting.allow_download is True
        assert zip_setting.enable_watermark is True

    def test_download_only_doc_respects_view_only_link_and_split_ancestor_restrictions(
        self, api_client, user, organization
    ):
        """
        1. Adding a download-only doc preserves link-level allow_download=False.
        2. Restrictions split across different ancestor levels combine fail-closed.
        3. Reparenting a folder via PATCH /dataroom-folders/{id}/ inherits ancestor restrictions.
        """
        room = Dataroom.objects.create(name="Split Ancestor Room", organization=organization, created_by=user)
        root_folder = Folder.objects.get(organization=organization, parent=None, name='__root__')

        top_folder = DataroomFolder.objects.create(dataroom=room, name="Top No Download", created_by=user)
        mid_folder = DataroomFolder.objects.create(
            dataroom=room, name="Mid Watermark", parent=top_folder, created_by=user
        )
        deep_folder = DataroomFolder.objects.create(
            dataroom=room, name="Deep Open", parent=mid_folder, created_by=user
        )
        reparent_folder = DataroomFolder.objects.create(dataroom=room, name="Reparent Target", created_by=user)
        reparent_doc = Document.objects.create(
            name="reparent_child.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        reparent_ddoc = DataroomDocument.objects.create(
            dataroom=room, document=reparent_doc, folder=reparent_folder, name="reparent_child.pdf"
        )

        view_only_link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="View Only Link",
            allow_download=False,
            enable_watermark=False,
        )
        split_link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Split Ancestors Link",
            allow_download=True,
            enable_watermark=False,
        )

        # Split restrictions across ancestor levels: top sets allow_download=False, mid sets enable_watermark=True
        ShareLinkDataroomSetting.objects.filter(
            share_link=split_link, dataroom_folder=top_folder
        ).update(is_visible=True, allow_download=False, enable_watermark=False)
        ShareLinkDataroomSetting.objects.filter(
            share_link=split_link, dataroom_folder=mid_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=True)
        ShareLinkDataroomSetting.objects.filter(
            share_link=split_link, dataroom_folder=deep_folder
        ).update(is_visible=True, allow_download=True, enable_watermark=False)

        # 1. New download-only doc at root and inside deep_folder must keep allow_download=False on view_only_link
        zip_doc_root = Document.objects.create(
            name="root_archive.zip",
            type="file",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        zip_doc_nested = Document.objects.create(
            name="nested_archive.zip",
            type="file",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        ddoc_zip_root = DataroomDocument.objects.create(
            dataroom=room, document=zip_doc_root, name="root_archive.zip"
        )
        ddoc_zip_nested = DataroomDocument.objects.create(
            dataroom=room, document=zip_doc_nested, folder=deep_folder, name="nested_archive.zip"
        )

        assert ShareLinkDataroomSetting.objects.get(
            share_link=view_only_link, dataroom_document=ddoc_zip_root
        ).allow_download is False
        assert ShareLinkDataroomSetting.objects.get(
            share_link=view_only_link, dataroom_document=ddoc_zip_nested
        ).allow_download is False

        # 2. New regular PDF in deep_folder inherits BOTH top_folder (allow_download=False) and mid_folder (enable_watermark=True)
        deep_pdf = Document.objects.create(
            name="deep_combined.pdf",
            type="pdf",
            organization=organization,
            created_by=user,
            folder=root_folder,
            status="ready",
        )
        deep_ddoc = DataroomDocument.objects.create(
            dataroom=room, document=deep_pdf, folder=deep_folder, name="deep_combined.pdf"
        )
        deep_setting = ShareLinkDataroomSetting.objects.get(
            share_link=split_link, dataroom_document=deep_ddoc
        )
        assert deep_setting.allow_download is False
        assert deep_setting.enable_watermark is True

        # 3. Reparenting reparent_folder into deep_folder via PATCH /dataroom-folders/{id}/ inherits both restrictions
        patch_resp = api_client.patch(
            f'/api/v1/dataroom-folders/{reparent_folder.id}/',
            {'parent': str(deep_folder.id)},
            format='json',
        )
        assert patch_resp.status_code == status.HTTP_200_OK

        for target_filter in (
            {'dataroom_folder': reparent_folder},
            {'dataroom_document': reparent_ddoc},
        ):
            setting = ShareLinkDataroomSetting.objects.get(share_link=split_link, **target_filter)
            assert setting.allow_download is False
            assert setting.enable_watermark is True


@pytest.mark.django_db
class TestFolderHierarchyCycleHardening:
    def test_folder_update_revalidates_cycle_under_dataroom_lock(self, api_client, user, organization):
        """If a concurrent move alters parent hierarchy after serializer validation, perform_update rejects cycles under lock."""
        api_client.force_authenticate(user=user)
        room = Dataroom.objects.create(name="Cycle Lock Room", organization=organization, created_by=user)
        folder_a = DataroomFolder.objects.create(dataroom=room, name="A")
        folder_b = DataroomFolder.objects.create(dataroom=room, name="B")

        original_validate = DataroomFolderSerializer.validate

        def _validate_then_simulate_concurrent_move(self_ser, data):
            validated = original_validate(self_ser, data)
            # Simulate a concurrent request moving B under A before perform_update acquires the lock
            DataroomFolder.objects.filter(pk=folder_b.pk).update(parent=folder_a)
            return validated

        with patch.object(DataroomFolderSerializer, 'validate', _validate_then_simulate_concurrent_move):
            response = api_client.patch(
                f'/api/v1/dataroom-folders/{folder_a.id}/',
                {'parent': str(folder_b.id)},
                format='json',
            )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'parent' in response.data
        folder_a.refresh_from_db()
        assert folder_a.parent_id is None

    def test_folder_rename_preserves_concurrent_move_under_dataroom_lock(self, api_client, user, organization):
        """A rename-only PATCH refreshes serializer.instance under lock so a concurrent move is not overwritten."""
        api_client.force_authenticate(user=user)
        room = Dataroom.objects.create(name="Concurrent Rename Room", organization=organization, created_by=user)
        folder_a = DataroomFolder.objects.create(dataroom=room, name="A")
        folder_b = DataroomFolder.objects.create(dataroom=room, name="B")

        original_validate = DataroomFolderSerializer.validate

        def _validate_then_move_a_into_b(self_ser, data):
            validated = original_validate(self_ser, data)
            DataroomFolder.objects.filter(pk=folder_a.pk).update(parent=folder_b)
            return validated

        with patch.object(DataroomFolderSerializer, 'validate', _validate_then_move_a_into_b):
            response = api_client.patch(
                f'/api/v1/dataroom-folders/{folder_a.id}/',
                {'name': 'A Renamed'},
                format='json',
            )

        assert response.status_code == status.HTTP_200_OK
        folder_a.refresh_from_db()
        assert folder_a.name == 'A Renamed'
        assert folder_a.parent_id == folder_b.id

    def test_folder_update_returns_404_when_deleted_concurrently(self, api_client, user, organization):
        """If a folder is deleted after serializer validation and before perform_update acquires the lock, return 404."""
        api_client.force_authenticate(user=user)
        room = Dataroom.objects.create(name="Concurrent Delete Room", organization=organization, created_by=user)
        folder_a = DataroomFolder.objects.create(dataroom=room, name="A")

        original_validate = DataroomFolderSerializer.validate

        def _validate_then_delete_a(self_ser, data):
            validated = original_validate(self_ser, data)
            DataroomFolder.objects.filter(pk=folder_a.pk).delete()
            return validated

        with patch.object(DataroomFolderSerializer, 'validate', _validate_then_delete_a):
            response = api_client.patch(
                f'/api/v1/dataroom-folders/{folder_a.id}/',
                {'name': 'A Renamed'},
                format='json',
            )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_folder_descendants_and_dataroom_helpers_terminate_on_cycles(self, user, organization):
        """Folder.get_descendants, is_direct_upload_dataroom_document, and sync_dataroom_folder_rename guard against cycles."""
        root = Folder.objects.get_root_for_org(organization)
        f1 = Folder.objects.create(name="f1", organization=organization, created_by=user, parent=root)
        f2 = Folder.objects.create(name="f2", organization=organization, created_by=user, parent=f1)
        # Artificially inject a DB cycle f1 <-> f2
        Folder.objects.filter(pk=f1.pk).update(parent=f2)
        f1.refresh_from_db()

        descendants = f1.get_descendants()
        assert [f.id for f in descendants] == [f2.id]

        room = Dataroom.objects.create(name="Cycle Traversal Room", organization=organization, created_by=user)
        doc = Document.objects.create(
            name="cycled.pdf",
            organization=organization,
            created_by=user,
            folder=f1,
            status="ready",
        )
        ddoc = DataroomDocument.objects.create(dataroom=room, document=doc, name="cycled.pdf")
        DataroomDocument.objects.filter(pk=ddoc.pk).update(is_direct_upload=None)
        ddoc.refresh_from_db()
        assert is_direct_upload_dataroom_document(ddoc) is False

        df1 = DataroomFolder.objects.create(dataroom=room, name="DF1")
        df2 = DataroomFolder.objects.create(dataroom=room, name="DF2", parent=df1)
        DataroomFolder.objects.filter(pk=df1.pk).update(parent=df2)
        df1.refresh_from_db()

        # Must terminate cleanly without infinite loop or MemoryError
        sync_dataroom_folder_rename(df1, "DF1", "DF1 Renamed")
