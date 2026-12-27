import pytest
from unittest.mock import patch
from rest_framework import status
from django.utils import timezone
from datetime import timedelta

from core.models import Organization
from datarooms.models import Dataroom
from datarooms.services import get_or_create_dataroom_storage_folder
from documents.models import Document, Folder
from documents.services import QuotaExceededError
from filerequests.models import FileRequest, SecurityThreatEvent, UploadedFile

pytestmark = pytest.mark.django_db


class TestFileRequestViewSet:
    def test_create_file_request_success(self, api_client, user, organization):
        """Test a user can create a file request for their own folder."""
        root_folder = Folder.objects.get_root_for_org(organization)
        data = {
            "name": "Q1 Reports Upload",
            "folder": str(root_folder.id),
        }
        response = api_client.post('/api/v1/file-requests/', data)

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data['name'] == "Q1 Reports Upload"
        assert response.data['folder_name'] == "__root__"
        assert FileRequest.objects.count() == 1

    def test_create_file_request_with_custom_fields(self, api_client, user, organization):
        root_folder = Folder.objects.get_root_for_org(organization)
        data = {
            "name": "Case Intake",
            "folder": str(root_folder.id),
            "custom_fields": [
                {
                    "id": "case_number",
                    "label": "Case Number",
                    "type": "text",
                    "required": True,
                    "placeholder": "CASE-2026-001",
                },
                {
                    "id": "document_type",
                    "label": "Document Type",
                    "type": "select",
                    "required": True,
                    "options": ["Invoice", "Contract"],
                },
            ],
        }

        response = api_client.post('/api/v1/file-requests/', data, format='json')

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data['custom_fields'][0]['id'] == 'case_number'
        assert response.data['custom_fields'][1]['options'] == ["Invoice", "Contract"]

    def test_create_file_request_rejects_invalid_custom_field_schema(self, api_client, user, organization):
        root_folder = Folder.objects.get_root_for_org(organization)
        data = {
            "name": "Bad Intake",
            "folder": str(root_folder.id),
            "custom_fields": [
                {
                    "id": "document_type",
                    "label": "Document Type",
                    "type": "select",
                    "required": True,
                    "options": [],
                },
            ],
        }

        response = api_client.post('/api/v1/file-requests/', data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "requires at least one option" in str(response.data)

    def test_create_file_request_for_other_user_folder_fails(self, api_client, user2, organization):
        """Test a user cannot create a file request for a folder they don't own."""
        other_user_folder = Folder.objects.create(name="User2 Folder", created_by=user2, organization=organization)
        data = {
            "name": "Illegal Upload",
            "folder": str(other_user_folder.id),
        }
        response = api_client.post('/api/v1/file-requests/', data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "You can only create file requests for your own folders" in str(response.data)

    def test_create_and_update_file_request_rejects_vault_folders(
        self, api_client, user, user2, admin_user, organization
    ):
        """File requests cannot target dataroom vault root or room vault subfolders."""
        room = Dataroom.objects.create(
            name="Client Room",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        room_vault = get_or_create_dataroom_storage_folder(room, requesting_user=user)
        vault_root = room_vault.parent
        assert vault_root.folder_type == Folder.FOLDER_TYPE_VAULT

        # Owner, another regular member, and org admin are all rejected for vault folders
        for caller in (user, user2, admin_user):
            api_client.force_authenticate(user=caller)
            for target_folder in (vault_root, room_vault):
                resp = api_client.post(
                    '/api/v1/file-requests/',
                    {"name": "Vault Intake", "folder": str(target_folder.id)},
                )
                assert resp.status_code == status.HTTP_400_BAD_REQUEST
                assert 'folder' in resp.data
        assert FileRequest.objects.count() == 0

        # Updating an existing file request to point at a vault folder is also rejected
        root_folder = Folder.objects.get_root_for_org(organization)
        existing = FileRequest.objects.create(
            name="Root Intake",
            folder=root_folder,
            created_by=user,
        )
        api_client.force_authenticate(user=user)
        patch_resp = api_client.patch(
            f'/api/v1/file-requests/{existing.id}/',
            {"folder": str(room_vault.id)},
        )
        assert patch_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'folder' in patch_resp.data
        existing.refresh_from_db()
        assert existing.folder_id == root_folder.id

    def test_create_and_update_file_request_rejects_soft_deleted_folder(
        self, api_client, user, organization
    ):
        """File requests cannot target soft-deleted personal folders, but non-folder edits still work."""
        root_folder = Folder.objects.get_root_for_org(organization)
        deleted_folder = Folder.objects.create(
            name="Deleted Folder",
            organization=organization,
            parent=root_folder,
            created_by=user,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
            deleted_at=timezone.now(),
            deleted_by=user,
        )

        create_resp = api_client.post(
            '/api/v1/file-requests/',
            {"name": "Deleted Folder Intake", "folder": str(deleted_folder.id)},
        )
        assert create_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'folder' in create_resp.data
        assert FileRequest.objects.count() == 0

        existing = FileRequest.objects.create(
            name="Valid Intake",
            folder=root_folder,
            created_by=user,
        )
        patch_resp = api_client.patch(
            f'/api/v1/file-requests/{existing.id}/',
            {"folder": str(deleted_folder.id)},
        )
        assert patch_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert 'folder' in patch_resp.data

        # Disabling a file request whose existing folder was moved to trash still succeeds
        trashed_request = FileRequest.objects.create(
            name="Trashed Target Intake",
            folder=deleted_folder,
            created_by=user,
            is_active=True,
        )
        disable_resp = api_client.patch(
            f'/api/v1/file-requests/{trashed_request.id}/',
            {"is_active": False},
        )
        assert disable_resp.status_code == status.HTTP_200_OK
        trashed_request.refresh_from_db()
        assert trashed_request.is_active is False

    def test_create_file_request_for_own_personal_folder_succeeds(
        self, api_client, user, organization
    ):
        """Users can create file requests for their own active personal folders."""
        root_folder = Folder.objects.get_root_for_org(organization)
        personal_folder = Folder.objects.create(
            name="Client Uploads",
            organization=organization,
            parent=root_folder,
            created_by=user,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )
        resp = api_client.post(
            '/api/v1/file-requests/',
            {"name": "Personal Intake", "folder": str(personal_folder.id)},
        )
        assert resp.status_code == status.HTTP_201_CREATED
        assert str(resp.data['folder']) == str(personal_folder.id)

    def test_list_file_requests_is_scoped_to_user_and_ordered(self, api_client, user, user2, organization):
        """
        Test that listing file requests only returns items created by the
        authenticated user and that they are ordered by creation date descending.
        """
        root_folder = Folder.objects.get_root_for_org(organization)
        # These are created sequentially, so request2 is newer
        FileRequest.objects.create(name="My First Request", folder=root_folder, created_by=user)
        FileRequest.objects.create(name="My Second Request", folder=root_folder, created_by=user)
        FileRequest.objects.create(name="Other User Request", folder=root_folder, created_by=user2)

        response = api_client.get('/api/v1/file-requests/')
        assert response.status_code == status.HTTP_200_OK
        assert response.data['count'] == 2
        results = response.data['results']
        assert len(results) == 2
        assert results[0]['name'] == "My Second Request"
        assert results[1]['name'] == "My First Request"

    def test_update_file_request(self, api_client, file_request):
        """Test that a user can update their own file request."""
        new_name = "Updated Name"
        expires_at = timezone.now() + timedelta(days=7)
        data = {
            "name": new_name,
            "expires_at": expires_at.isoformat(),
        }
        response = api_client.patch(f'/api/v1/file-requests/{file_request.id}/', data)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['name'] == new_name
        
        file_request.refresh_from_db()
        assert file_request.name == new_name
        assert file_request.expires_at is not None

    def test_delete_file_request(self, api_client, file_request):
        """Test that a user can delete their own file request."""
        response = api_client.delete(f'/api/v1/file-requests/{file_request.id}/')
        assert response.status_code == status.HTTP_204_NO_CONTENT
        assert not FileRequest.objects.filter(id=file_request.id).exists()

    def test_create_file_request_for_other_organization_folder_fails(self, api_client, user):
        """A user cannot create a file request for a folder in another organization."""
        other_org = Organization.objects.create(name="Other Org")
        other_org_root_folder = Folder.objects.get_root_for_org(other_org)

        data = {
            "name": "Cross-Org Upload",
            "folder": str(other_org_root_folder.id),
        }
        response = api_client.post('/api/v1/file-requests/', data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "You can only select folders within your own organization" in str(response.data)


class TestPublicFileRequestViews:
    @pytest.fixture(autouse=True)
    def mock_fileserver_get_info(self):
        with patch('filerequests.views.fileserver_client.get_file_info') as mock_info:
            mock_info.return_value = {'exists': True, 'size': 54321}
            yield mock_info

    def test_get_public_details_success(self, public_client, file_request):
        """Test retrieving public details of an active file request."""
        file_request.name = "Public Name"
        file_request.save()
        url = f'/api/v1/public/file-requests/{file_request.slug}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['name'] == "Public Name"

    def test_get_public_details_includes_custom_fields(self, public_client, file_request):
        file_request.custom_fields = [
            {
                "id": "case_number",
                "label": "Case Number",
                "type": "text",
                "required": True,
            }
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/'
        response = public_client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['custom_fields'][0]['id'] == 'case_number'

    def test_get_public_details_inactive(self, public_client, file_request):
        """Test an inactive file request returns 404."""
        file_request.is_active = False
        file_request.save()
        url = f'/api/v1/public/file-requests/{file_request.slug}/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_get_public_details_expired(self, public_client, file_request):
        """Test an expired file request returns 400."""
        file_request.expires_at = timezone.now() - timedelta(days=1)
        file_request.save()
        url = f'/api/v1/public/file-requests/{file_request.slug}/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_get_public_details_folder_in_trash(self, public_client, file_request):
        file_request.folder.deleted_at = timezone.now()
        file_request.folder.save(update_fields=['deleted_at'])
        url = f'/api/v1/public/file-requests/{file_request.slug}/'
        response = public_client.get(url)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "trash" in response.data['detail'].lower()

    def test_request_upload_url_folder_in_trash(self, public_client, file_request):
        file_request.folder.deleted_at = timezone.now()
        file_request.folder.save(update_fields=['deleted_at'])
        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'test.pdf', 'file_size': 12345}
        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "trash" in response.data['detail'].lower()

    def test_finalize_upload_folder_in_trash(self, public_client, file_request):
        file_request.folder.deleted_at = timezone.now()
        file_request.folder.save(update_fields=['deleted_at'])
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': 'test/key',
            'unique_name': 'test.pdf',
            'file_size': 100,
            'content_type': 'application/pdf',
            'uploader_name': 'Test User',
            'uploader_email': 'test@example.com',
        }
        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "trash" in response.data['detail'].lower()

    def test_public_endpoints_reject_disallowed_target_folders(
        self, public_client, user, user2, organization
    ):
        """Public metadata, upload request, and finalize reject vault, other-user, and cross-org folders."""
        room = Dataroom.objects.create(
            name="Legacy Room",
            organization=organization,
            created_by=user,
            storage_version=2,
        )
        room_vault = get_or_create_dataroom_storage_folder(room, requesting_user=user)
        other_user_folder = Folder.objects.create(
            name="Other Member Folder",
            organization=organization,
            parent=Folder.objects.get_root_for_org(organization),
            created_by=user2,
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
        )
        other_org = Organization.objects.create(name="External Org")
        other_org_root = Folder.objects.get_root_for_org(other_org)

        for idx, disallowed_folder in enumerate((room_vault, other_user_folder, other_org_root)):
            disallowed_request = FileRequest.objects.create(
                name=f"Disallowed Target {idx}",
                folder=disallowed_folder,
                created_by=user,
            )

            meta_resp = public_client.get(f'/api/v1/public/file-requests/{disallowed_request.slug}/')
            assert meta_resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "Target folder is not available" in meta_resp.data['detail']

            req_resp = public_client.post(
                f'/api/v1/public/file-requests/{disallowed_request.slug}/request-upload/',
                {"file_name": "report.pdf", "file_size": 1024},
                format='json',
            )
            assert req_resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "Target folder is not available" in req_resp.data['detail']

            fin_resp = public_client.post(
                f'/api/v1/public/file-requests/{disallowed_request.slug}/finalize-upload/',
                {
                    "storage_key": f"{organization.id}/aa/bb/report_{idx}.pdf",
                    "unique_name": "report.pdf",
                    "content_type": "application/pdf",
                    "uploader_name": "External User",
                    "uploader_email": "user@example.com",
                },
                format='json',
            )
            assert fin_resp.status_code == status.HTTP_400_BAD_REQUEST
            assert "Target folder is not available" in fin_resp.data['detail']

        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    @patch('filerequests.views.fileserver_client.generate_upload_url')
    def test_request_upload_url_success(self, mock_generate_url, public_client, file_request):
        """Test successfully requesting an upload URL."""
        mock_generate_url.return_value = "http://fileserver/upload/token"
        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'test.pdf', 'file_size': 12345}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['upload_url'] == "http://fileserver/upload/token"
        assert 'storage_key' in response.data
        assert 'unique_name' in response.data
        mock_generate_url.assert_called_once()

    @patch('filerequests.views.fileserver_client.generate_upload_url')
    def test_request_upload_url_with_string_file_size(self, mock_generate_url, public_client, file_request):
        """Test that file_size as a string is handled correctly."""
        mock_generate_url.return_value = "http://fileserver/upload/token"
        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'test.pdf', 'file_size': '12345'}  # file_size as string
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['upload_url'] == "http://fileserver/upload/token"
        
    @patch('filerequests.views.fileserver_client.generate_upload_url')
    def test_request_upload_url_binds_token_to_declared_file_size(self, mock_generate_url, public_client, file_request):
        """Test that declared file_size is forwarded as max_size_bytes to bind the upload token."""
        file_request.max_file_size = 2048
        file_request.save(update_fields=['max_file_size'])
        mock_generate_url.return_value = "http://fileserver/upload/bounded-token"

        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        response = public_client.post(url, {'file_name': 'small.pdf', 'file_size': 1024})

        assert response.status_code == status.HTTP_200_OK
        _, kwargs = mock_generate_url.call_args
        assert kwargs['is_internal'] is False
        assert kwargs['max_size_bytes'] == 1024

    def test_request_upload_url_exceeds_size_limit(self, public_client, file_request):
        """Test request fails if file size exceeds the link's limit."""
        file_request.max_file_size = 1000
        file_request.save()

        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'large-file.pdf', 'file_size': 1001}
        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "exceeds the maximum allowed" in response.data['detail']

    def test_request_upload_url_disallowed_file_type(self, public_client, file_request):
        """Test request fails if file extension is not allowed by file request policy."""
        file_request.allowed_file_types = ['pdf', '.docx']
        file_request.save(update_fields=['allowed_file_types'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'archive.zip', 'file_size': 123}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "File type not allowed" in response.data['detail']
        assert ".pdf" in response.data['detail']
        assert ".docx" in response.data['detail']

    @patch('filerequests.views.fileserver_client.generate_upload_url')
    def test_request_upload_url_allowed_file_type_normalized(self, mock_generate_url, public_client, file_request):
        """Test extension checks are case-insensitive and normalize missing leading dot."""
        file_request.allowed_file_types = ['pdf', '.docx']
        file_request.save(update_fields=['allowed_file_types'])
        mock_generate_url.return_value = "http://fileserver/upload/token"

        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'Quarterly.PDF', 'file_size': 12345}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['upload_url'] == "http://fileserver/upload/token"

    @patch('filerequests.views.fileserver_client.generate_upload_url')
    def test_request_upload_url_allows_multi_part_extension(self, mock_generate_url, public_client, file_request):
        """Test file names are matched against full allowed extension suffixes (e.g., .tar.gz)."""
        file_request.allowed_file_types = ['.tar.gz']
        file_request.save(update_fields=['allowed_file_types'])
        mock_generate_url.return_value = "http://fileserver/upload/token"

        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'backup.TAR.GZ', 'file_size': 4096}
        response = public_client.post(url, data)

        assert response.status_code == status.HTTP_200_OK
        assert response.data['upload_url'] == "http://fileserver/upload/token"

    @patch('filerequests.views.check_user_quota_on_upload')
    def test_request_upload_url_exceeds_user_quota(self, mock_check_quota, public_client, file_request):
        """Test request fails if owner's quota is exceeded."""
        from documents.services import QuotaExceededError
        mock_check_quota.side_effect = QuotaExceededError("Quota exceeded")
        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        data = {'file_name': 'test.pdf', 'file_size': 12345}
        response = public_client.post(url, data)
        
        # It should return a generic error.
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "storage limit" in response.data['detail']

    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.transaction.on_commit', side_effect=lambda fn: fn())
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_success_and_creates_document(
        self,
        _mock_scan,
        _mock_on_commit,
        mock_dispatch_automation,
        mock_task_delay,
        public_client,
        file_request,
    ):
        """Test finalizing an upload creates a Document and an UploadedFile record."""
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',

            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }
        
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0
        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert Document.objects.count() == 1
        assert UploadedFile.objects.count() == 1
        
        doc = Document.objects.first()
        assert doc.name == 'final-doc.pdf'
        assert doc.created_by == file_request.created_by
        assert doc.folder == file_request.folder
        
        uploaded_file = UploadedFile.objects.first()
        assert uploaded_file.document == doc
        assert uploaded_file.file_request == file_request
        assert uploaded_file.uploader_name == 'John Doe'
        assert uploaded_file.uploader_email == 'john.doe@example.com'

        # Preview rendering is deferred until first preview access.
        mock_task_delay.assert_not_called()
        mock_dispatch_automation.assert_called_once()
        event_type, payload = mock_dispatch_automation.call_args.args
        assert event_type == 'file_request_uploaded'
        assert payload['organization_id'] == str(file_request.created_by.organization_id)
        assert payload['file_request_id'] == str(file_request.id)
        assert payload['document_id'] == str(doc.id)
        assert payload['uploaded_by_email'] == 'john.doe@example.com'
        assert payload['event_datetime'] is not None
        assert payload['visitor_ip'] is not None
        assert payload['visitor_country'] is None
        assert payload['visitor_city'] is None
        assert payload['visitor_latitude'] is None
        assert payload['visitor_longitude'] is None

    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_rejects_invalid_or_unauthorized_storage_key(
        self,
        _mock_scan,
        public_client,
        file_request,
    ):
        """Finalizing a file request upload with an invalid, unauthorized, or traversing storage key returns HTTP 400."""
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        org_id = file_request.created_by.organization.id

        invalid_keys = [
            '../run/secrets/app/secret_key',
            f"{org_id}/../secret.txt",
            f"{org_id}/%2e%2e/secret.txt",
            f"{org_id}/%252e%252e/secret.txt",
            'other_org/ab/external.pdf',
            'no_prefix_key.pdf',
        ]

        for key in invalid_keys:
            data = {
                'storage_key': key,
                'unique_name': 'test.pdf',
                'file_size': 1234,
                'content_type': 'application/pdf',
                'uploader_name': 'External User',
                'uploader_email': 'user@example.com',
            }
            response = public_client.post(url, data)
            assert response.status_code == status.HTTP_400_BAD_REQUEST, f"Key {key} should have been rejected with 400, got {response.status_code}"

    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.transaction.on_commit', side_effect=lambda fn: fn())
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_persists_custom_field_values(

        self,
        _mock_scan,
        _mock_on_commit,
        _mock_dispatch_automation,
        _mock_task_delay,
        api_client,
        public_client,
        file_request,
    ):
        file_request.custom_fields = [
            {"id": "case_number", "label": "Case Number", "type": "text", "required": True},
            {"id": "document_type", "label": "Document Type", "type": "select", "required": True, "options": ["Contract", "Invoice"]},
            {"id": "due_date", "label": "Due Date", "type": "date", "required": False},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {
                'case_number': ' CASE-2026-001 ',
                'document_type': 'Contract',
                'due_date': '2026-05-28',
            },
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_202_ACCEPTED
        uploaded_file = UploadedFile.objects.get()
        expected_values = {
            'case_number': 'CASE-2026-001',
            'document_type': 'Contract',
            'due_date': '2026-05-28',
        }
        expected_snapshot = {
            'case_number': {'label': 'Case Number', 'type': 'text', 'value': 'CASE-2026-001'},
            'document_type': {'label': 'Document Type', 'type': 'select', 'value': 'Contract'},
            'due_date': {'label': 'Due Date', 'type': 'date', 'value': '2026-05-28'},
        }
        assert uploaded_file.submitted_fields == expected_snapshot
        assert uploaded_file.document.metadata['file_request_fields'] == uploaded_file.submitted_fields

        detail_response = api_client.get(f'/api/v1/file-requests/{file_request.id}/')
        assert detail_response.status_code == status.HTTP_200_OK
        assert detail_response.data['uploaded_files'][0]['submitted_fields'] == uploaded_file.submitted_fields
        _event_type, payload = _mock_dispatch_automation.call_args.args
        assert payload['custom_field_values'] == expected_values

    def test_finalize_upload_rejects_missing_required_custom_field(self, public_client, file_request):
        file_request.custom_fields = [
            {"id": "case_number", "label": "Case Number", "type": "text", "required": True},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',

            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {},
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data['custom_field_values']['case_number'] == 'Case Number is required.'
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    def test_finalize_upload_rejects_required_checkbox_when_false(self, public_client, file_request):
        file_request.custom_fields = [
            {"id": "confirm_accuracy", "label": "Confirm Accuracy", "type": "checkbox", "required": True},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {'confirm_accuracy': False},
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data['custom_field_values']['confirm_accuracy'] == 'Confirm Accuracy must be checked.'
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    def test_finalize_upload_rejects_boolean_for_number_field(self, public_client, file_request):
        file_request.custom_fields = [
            {"id": "invoice_total", "label": "Invoice Total", "type": "number", "required": True},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {'invoice_total': True},
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data['custom_field_values']['invoice_total'] == 'Invoice Total must be a valid number.'
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    @pytest.mark.parametrize('non_finite_value', ['NaN', 'Infinity', '-Infinity'])
    def test_finalize_upload_rejects_non_finite_number_field(self, public_client, file_request, non_finite_value):
        file_request.custom_fields = [
            {"id": "invoice_total", "label": "Invoice Total", "type": "number", "required": True},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {'invoice_total': non_finite_value},
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data['custom_field_values']['invoice_total'] == 'Invoice Total must be a finite number.'
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.transaction.on_commit', side_effect=lambda fn: fn())
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_allows_optional_checkbox_when_false(
        self,
        _mock_scan,
        _mock_on_commit,
        _mock_dispatch_automation,
        _mock_task_delay,
        public_client,
        file_request,
    ):
        file_request.custom_fields = [
            {"id": "subscribe_updates", "label": "Subscribe Updates", "type": "checkbox", "required": False},
        ]
        file_request.save(update_fields=['custom_fields'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.pdf",
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
            'custom_field_values': {'subscribe_updates': False},
        }

        response = public_client.post(url, data, format='json')

        assert response.status_code == status.HTTP_202_ACCEPTED
        uploaded_file = UploadedFile.objects.get()
        assert uploaded_file.submitted_fields['subscribe_updates'] == {
            'label': 'Subscribe Updates',
            'type': 'checkbox',
            'value': False,
        }

    def test_finalize_upload_disallowed_file_type(self, public_client, file_request):
        """Test finalize is blocked when file extension violates allowed_file_types."""
        file_request.allowed_file_types = ['.pdf']
        file_request.save(update_fields=['allowed_file_types'])
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/some-key.exe",
            'unique_name': 'payload.exe',

            'file_size': 54321,
            'content_type': 'application/octet-stream',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "File type not allowed" in response.data['detail']
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0

    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.transaction.on_commit', side_effect=lambda fn: fn())
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_allows_multi_part_extension(
        self,
        _mock_scan,
        _mock_on_commit,
        mock_dispatch_automation,
        mock_task_delay,
        public_client,
        file_request,
    ):
        """Test finalize accepts full suffix matches like .tar.gz."""
        file_request.allowed_file_types = ['tar.gz']
        file_request.save(update_fields=['allowed_file_types'])
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        data = {
            'storage_key': f"{file_request.created_by.organization.id}/archive.tar.gz",
            'unique_name': 'archive.tar.gz',
            'file_size': 54321,
            'content_type': 'application/gzip',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert Document.objects.count() == 1
        assert UploadedFile.objects.count() == 1
        mock_task_delay.assert_not_called()
        mock_dispatch_automation.assert_called_once()

    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.fileserver_client.delete_file')
    def test_finalize_upload_rejects_malicious_file(
        self,
        mock_delete_file,
        mock_dispatch_automation,
        _mock_task_delay,
        mock_scan,
        public_client,
        file_request,
    ):
        """Test finalize rejects files flagged by malware scanner."""
        from documents.malware_scan import MalwareDetectedError
        mock_scan.side_effect = MalwareDetectedError(
            "Upload blocked: security scan detected a potentially malicious file."
        )

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/malicious-key.pdf"
        data = {
            'storage_key': storage_key,
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "security scan detected" in response.data['detail']
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0
        assert SecurityThreatEvent.objects.count() == 1
        threat = SecurityThreatEvent.objects.first()
        assert threat.event_type == SecurityThreatEvent.EventType.MALWARE_DETECTED
        assert threat.severity == SecurityThreatEvent.Severity.HIGH
        assert threat.storage_cleanup_status == SecurityThreatEvent.StorageCleanupStatus.DELETED
        assert threat.storage_cleanup_at is not None
        assert threat.storage_cleanup_error == ''
        mock_delete_file.assert_called_once_with(storage_key)
        mock_dispatch_automation.assert_called_once()
        event_type, payload = mock_dispatch_automation.call_args.args
        assert event_type == 'file_request_malware_detected'
        assert payload['file_request_id'] == str(file_request.id)
        assert payload['uploaded_file_name'] == 'final-doc.pdf'
        assert payload['threat_event_id'] == str(threat.id)

    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('documents.services.generate_pdf_pages_task.delay')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.fileserver_client.delete_file')
    def test_finalize_upload_malicious_file_cleanup_failure_is_recorded(
        self,
        mock_delete_file,
        mock_dispatch_automation,
        _mock_task_delay,
        mock_scan,
        public_client,
        file_request,
    ):
        from documents.malware_scan import MalwareDetectedError
        mock_scan.side_effect = MalwareDetectedError(
            "Upload blocked: security scan detected a potentially malicious file."
        )
        mock_delete_file.side_effect = Exception('delete failed')

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/malicious-key-2.pdf"
        data = {
            'storage_key': storage_key,
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert SecurityThreatEvent.objects.count() == 1
        threat = SecurityThreatEvent.objects.first()
        assert threat.storage_cleanup_status == SecurityThreatEvent.StorageCleanupStatus.FAILED
        assert 'delete failed' in threat.storage_cleanup_error
        mock_dispatch_automation.assert_called_once()

    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.fileserver_client.delete_file')
    def test_finalize_upload_scanner_unavailable_dispatches_security_event(
        self,
        mock_delete_file,
        mock_dispatch_automation,
        mock_scan,
        public_client,
        file_request,
    ):
        from documents.malware_scan import MalwareScannerUnavailableError
        mock_scan.side_effect = MalwareScannerUnavailableError(
            "Upload could not be verified by security scanner. Please try again later."
        )

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/scanner-down-key.pdf"
        data = {
            'storage_key': storage_key,
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert "security scanner" in response.data['detail']
        assert Document.objects.count() == 0
        assert UploadedFile.objects.count() == 0
        assert SecurityThreatEvent.objects.count() == 1
        threat = SecurityThreatEvent.objects.first()
        assert threat.event_type == SecurityThreatEvent.EventType.SCAN_FAILED
        assert threat.severity == SecurityThreatEvent.Severity.MEDIUM
        assert threat.storage_cleanup_status == SecurityThreatEvent.StorageCleanupStatus.DELETED
        assert threat.storage_cleanup_at is not None
        assert threat.storage_cleanup_error == ''
        mock_delete_file.assert_called_once_with(storage_key)
        mock_dispatch_automation.assert_called_once()
        event_type, payload = mock_dispatch_automation.call_args.args
        assert event_type == 'file_request_scan_failed'
        assert payload['file_request_id'] == str(file_request.id)
        assert payload['threat_event_id'] == str(threat.id)

    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.fileserver_client.delete_file')
    def test_finalize_upload_scanner_unavailable_cleanup_failure_is_recorded(
        self,
        mock_delete_file,
        mock_dispatch_automation,
        mock_scan,
        public_client,
        file_request,
    ):
        from documents.malware_scan import MalwareScannerUnavailableError
        mock_scan.side_effect = MalwareScannerUnavailableError(
            "Upload could not be verified by security scanner. Please try again later."
        )
        mock_delete_file.side_effect = Exception('delete failed')

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/scanner-down-key-2.pdf"
        data = {
            'storage_key': storage_key,
            'unique_name': 'final-doc.pdf',
            'file_size': 54321,
            'content_type': 'application/pdf',
            'uploader_name': 'John Doe',
            'uploader_email': 'john.doe@example.com',
        }

        response = public_client.post(url, data)
        assert response.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert SecurityThreatEvent.objects.count() == 1
        threat = SecurityThreatEvent.objects.first()
        assert threat.storage_cleanup_status == SecurityThreatEvent.StorageCleanupStatus.FAILED
        assert 'delete failed' in threat.storage_cleanup_error
        mock_dispatch_automation.assert_called_once()


@pytest.mark.django_db
class TestFileRequestUploadConstraints:
    """FileRequest upload request and finalize file size validation tests."""

    def test_request_upload_rejects_negative_and_zero_file_size(self, public_client, file_request):
        url = f'/api/v1/public/file-requests/{file_request.slug}/request-upload/'
        # Negative
        res_neg = public_client.post(url, {
            'file_name': 'test.pdf',
            'file_size': -100,
        }, format='json')
        assert res_neg.status_code == status.HTTP_400_BAD_REQUEST
        assert 'file_size' in res_neg.data

        # Zero
        res_zero = public_client.post(url, {
            'file_name': 'test.pdf',
            'file_size': 0,
        }, format='json')
        assert res_zero.status_code == status.HTTP_400_BAD_REQUEST
        assert 'file_size' in res_zero.data

    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('filerequests.views.fileserver_client.get_file_info')
    def test_finalize_upload_verifies_storage_file_size_and_ignores_client_value(self, mock_get_info, _mock_scan, public_client, file_request):
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/test-key.pdf"

        # Missing or zero size on storage server
        mock_get_info.return_value = {'exists': False, 'size': 0}
        res_missing = public_client.post(url, {
            'storage_key': storage_key,
            'unique_name': 'test.pdf',
            'content_type': 'application/pdf',
            'uploader_name': 'Alice',
            'uploader_email': 'alice@example.com',
        }, format='json')
        assert res_missing.status_code == status.HTTP_400_BAD_REQUEST
        assert 'Uploaded file not found' in res_missing.data['detail']

        # Physical file exists with size 2048, client supplies custom 10
        mock_get_info.return_value = {'exists': True, 'size': 2048}
        res_ok = public_client.post(url, {
            'storage_key': storage_key,
            'unique_name': 'test.pdf',
            'file_size': 10,  # client-provided value is ignored in favor of physical file size
            'content_type': 'application/pdf',
            'uploader_name': 'Alice',
            'uploader_email': 'alice@example.com',
        }, format='json')
        assert res_ok.status_code == status.HTTP_202_ACCEPTED
        created_doc = Document.objects.get(name='test.pdf')
        assert created_doc.file_size == 2048

    @patch('filerequests.views.safe_delete_storage_file')
    @patch('filerequests.views.fileserver_client.get_file_info')
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_enforces_max_file_size_and_owner_quota(
        self, _mock_scan, mock_get_info, mock_safe_delete, public_client, file_request
    ):
        file_request.max_file_size = 1000  # 1000 bytes max
        file_request.save(update_fields=['max_file_size'])

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/exceed-key.pdf"

        # Finalize when physical file size > max_file_size
        mock_get_info.return_value = {'exists': True, 'size': 5000}
        res_exceed = public_client.post(url, {
            'storage_key': storage_key,
            'unique_name': 'test.pdf',
            'file_size': 500,  # client-provided size is ignored; server uses physical file size
            'content_type': 'application/pdf',
            'uploader_name': 'Alice',
            'uploader_email': 'alice@example.com',
        }, format='json')
        assert res_exceed.status_code == status.HTTP_400_BAD_REQUEST
        assert 'File size exceeds' in res_exceed.data['detail']
        mock_safe_delete.assert_called_once_with(storage_key, file_request.created_by.organization.id)

    @patch('filerequests.views.safe_delete_storage_file')
    @patch('filerequests.views.fileserver_client.get_file_info', return_value={'exists': True, 'size': 2048})
    @patch('filerequests.views.check_user_quota_on_upload')
    def test_finalize_upload_cleans_up_object_on_quota_and_policy_rejections(
        self, mock_check_quota, mock_get_info, mock_safe_delete, public_client, file_request
    ):
        """Rejected finalize requests delete unclaimed uploaded objects from storage."""
        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        org_id = file_request.created_by.organization.id

        # 1. Quota rejection cleans up storage object
        mock_check_quota.side_effect = QuotaExceededError("Quota exceeded")
        quota_key = f"{org_id}/quota-rejected.pdf"
        resp_quota = public_client.post(url, {
            'storage_key': quota_key,
            'unique_name': 'quota.pdf',
            'content_type': 'application/pdf',
            'uploader_name': 'Alice',
            'uploader_email': 'alice@example.com',
        }, format='json')
        assert resp_quota.status_code == status.HTTP_400_BAD_REQUEST
        mock_get_info.assert_called_once_with(quota_key)
        mock_check_quota.assert_called_once_with(
            user=file_request.created_by,
            new_file_size=2048,
        )
        mock_safe_delete.assert_called_once_with(quota_key, org_id)

        # 2. Disallowed file type rejection cleans up storage object
        mock_safe_delete.reset_mock()
        file_request.allowed_file_types = ['.pdf']
        file_request.save(update_fields=['allowed_file_types'])
        disallowed_key = f"{org_id}/disallowed.exe"
        resp_type = public_client.post(url, {
            'storage_key': disallowed_key,
            'unique_name': 'disallowed.exe',
            'content_type': 'application/octet-stream',
            'uploader_name': 'Alice',
            'uploader_email': 'alice@example.com',
        }, format='json')
        assert resp_type.status_code == status.HTTP_400_BAD_REQUEST
        mock_safe_delete.assert_called_once_with(disallowed_key, org_id)

    @patch('filerequests.views.safe_delete_storage_file')
    @patch('filerequests.views.scan_storage_key_or_raise')
    def test_finalize_upload_rejects_already_claimed_storage_key(
        self, _mock_scan, mock_safe_delete, public_client, file_request
    ):
        """Finalizing an upload with a storage key already registered in the organization returns HTTP 400 before scanning."""
        org_id = file_request.created_by.organization.id
        claimed_key = f"{org_id}/existing/document.pdf"

        Document.objects.create(
            name="Existing.pdf",
            organization=file_request.created_by.organization,
            created_by=file_request.created_by,
            original_storage_key=claimed_key,
            storage_key=claimed_key,
        )

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        response = public_client.post(url, {
            'storage_key': claimed_key,
            'unique_name': 'submitted.pdf',
            'content_type': 'application/pdf',
            'uploader_name': 'External User',
            'uploader_email': 'user@example.com',
        }, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert 'This storage key has already been registered.' in response.data['detail']
        _mock_scan.assert_not_called()
        mock_safe_delete.assert_not_called()

    @patch('filerequests.views.fileserver_client.get_file_info', return_value={'exists': True, 'size': 1024})
    @patch('filerequests.views.scan_storage_key_or_raise')
    @patch('filerequests.views.dispatch_automation_event_task.delay')
    @patch('filerequests.views.safe_delete_storage_file', return_value=False)
    def test_finalize_upload_skipped_deletion_recorded_as_failed(
        self,
        mock_safe_delete,
        mock_dispatch_automation,
        mock_scan,
        mock_get_info,
        public_client,
        file_request,
    ):
        """When safe_delete_storage_file skips deletion, storage_cleanup_status must be FAILED, not DELETED."""
        from documents.malware_scan import MalwareDetectedError
        mock_scan.side_effect = MalwareDetectedError("Threat detected.")

        url = f'/api/v1/public/file-requests/{file_request.slug}/finalize-upload/'
        storage_key = f"{file_request.created_by.organization.id}/threat-key.pdf"

        response = public_client.post(url, {
            'storage_key': storage_key,
            'unique_name': 'doc.pdf',
            'content_type': 'application/pdf',
            'uploader_name': 'External User',
            'uploader_email': 'user@example.com',
        }, format='json')

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        threat = SecurityThreatEvent.objects.first()
        assert threat.storage_cleanup_status == SecurityThreatEvent.StorageCleanupStatus.FAILED
        assert "skipped" in threat.storage_cleanup_error.lower()




