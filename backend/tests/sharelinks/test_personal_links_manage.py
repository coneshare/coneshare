from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from core.models import Organization, User
from datarooms.models import Dataroom, DataroomCollaborator
from documents.models import Document
from sharelinks.models import ShareLink, ViewSession


@pytest.mark.django_db
class TestPersonalShareLinkManageAPI:
    def _create_member(self, org, email, name="Member"):
        return User.objects.create_user(
            username=email,
            email=email,
            password="password123",
            name=name,
            organization=org,
            role="member",
        )

    def test_lists_all_personal_links_including_inactive_expired_and_zero_views(self, api_client, user):
        now = timezone.now()
        doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="Pitch Deck.pdf",
            type="pdf",
        )
        room = Dataroom.objects.create(
            organization=user.organization,
            created_by=user,
            name="Series A Room",
        )

        active_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Active Pitch",
            is_active=True,
            expires_at=now + timedelta(days=3),
        )
        ViewSession.objects.create(share_link=active_link, viewer_email="vc@example.com")

        revoked_link = ShareLink.objects.create(
            document=doc,
            created_by=user,
            name="Revoked Pitch",
            is_active=False,
        )
        expired_link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Expired Room Link",
            is_active=True,
            expires_at=now - timedelta(days=1),
        )

        # Another user's private document link must NOT be returned
        other_user = self._create_member(user.organization, "other@example.com", "Other")
        other_doc = Document.objects.create(
            organization=user.organization,
            created_by=other_user,
            name="Private Other.pdf",
            type="pdf",
        )
        other_link = ShareLink.objects.create(
            document=other_doc,
            created_by=other_user,
            name="Other User Link",
            is_active=True,
        )

        response = api_client.get("/api/v1/share-links/manage/")
        assert response.status_code == status.HTTP_200_OK

        data = response.data
        returned_ids = {item["id"] for item in data["results"]}
        assert str(active_link.id) in returned_ids
        assert str(revoked_link.id) in returned_ids
        assert str(expired_link.id) in returned_ids
        assert str(other_link.id) not in returned_ids

        assert data["count"] == 3
        assert data["metrics"]["total_links"] == 3
        assert data["metrics"]["active_links"] == 1
        assert data["metrics"]["revoked_links"] == 1
        assert data["metrics"]["expired_links"] == 1
        assert data["metrics"]["document_links"] == 2
        assert data["metrics"]["dataroom_links"] == 1

        by_id = {item["id"]: item for item in data["results"]}
        assert by_id[str(active_link.id)]["status"] == "active"
        assert by_id[str(active_link.id)]["view_count"] == 1
        assert by_id[str(active_link.id)]["can_edit"] is True
        assert by_id[str(active_link.id)]["document_download_only"] is False
        assert by_id[str(revoked_link.id)]["status"] == "revoked"
        assert by_id[str(revoked_link.id)]["view_count"] == 0
        assert by_id[str(expired_link.id)]["status"] == "expired"
        assert by_id[str(expired_link.id)]["target_type"] == "dataroom"
        assert by_id[str(expired_link.id)]["document_download_only"] is None

    def test_collaborator_can_edit_flag_matches_permissions(self, api_client, user):
        member = self._create_member(user.organization, "collab@example.com", "Collaborator")
        room = Dataroom.objects.create(
            organization=user.organization,
            created_by=user,
            name="Shared Room",
        )
        DataroomCollaborator.objects.create(dataroom=room, user=member)

        owner_link = ShareLink.objects.create(
            dataroom=room,
            created_by=user,
            name="Owner Created Link",
            is_active=True,
        )
        collab_link = ShareLink.objects.create(
            dataroom=room,
            created_by=member,
            name="Collaborator Created Link",
            is_active=True,
        )

        api_client.force_authenticate(user=member)
        response = api_client.get("/api/v1/share-links/manage/")
        assert response.status_code == status.HTTP_200_OK

        by_id = {item["id"]: item for item in response.data["results"]}
        assert str(owner_link.id) in by_id
        assert str(collab_link.id) in by_id
        assert by_id[str(owner_link.id)]["can_edit"] is False
        assert by_id[str(collab_link.id)]["can_edit"] is True

    def test_search_status_target_type_expiration_and_sort(self, api_client, user):
        now = timezone.now()
        doc_a = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="Alpha Financials.xlsx",
            type="spreadsheet",
        )
        room_b = Dataroom.objects.create(
            organization=user.organization,
            created_by=user,
            name="Beta Data Room",
        )

        expiring_soon = ShareLink.objects.create(
            document=doc_a,
            created_by=user,
            name="Q4 Expiring Soon",
            is_active=True,
            expires_at=now + timedelta(days=2),
        )
        no_expiry = ShareLink.objects.create(
            dataroom=room_b,
            created_by=user,
            name="Evergreen Room",
            is_active=True,
            expires_at=None,
        )
        ViewSession.objects.create(share_link=no_expiry, viewer_email="a@example.com")
        ViewSession.objects.create(share_link=no_expiry, viewer_email="b@example.com")

        revoked = ShareLink.objects.create(
            document=doc_a,
            created_by=user,
            name="Old Revoked",
            is_active=False,
        )

        # Search by target document name
        res = api_client.get("/api/v1/share-links/manage/", {"search": "Alpha"})
        assert {i["id"] for i in res.data["results"]} == {str(expiring_soon.id), str(revoked.id)}

        # Filter by target_type=dataroom
        res = api_client.get("/api/v1/share-links/manage/", {"target_type": "dataroom"})
        assert [i["id"] for i in res.data["results"]] == [str(no_expiry.id)]

        # Filter by status=revoked
        res = api_client.get("/api/v1/share-links/manage/", {"status": "revoked"})
        assert [i["id"] for i in res.data["results"]] == [str(revoked.id)]

        # Filter by expiration=expiring_soon
        res = api_client.get("/api/v1/share-links/manage/", {"expiration": "expiring_soon"})
        assert [i["id"] for i in res.data["results"]] == [str(expiring_soon.id)]

        # Filter by expiration=no_expiration
        res = api_client.get("/api/v1/share-links/manage/", {"expiration": "no_expiration"})
        assert {i["id"] for i in res.data["results"]} == {str(no_expiry.id), str(revoked.id)}

        # Sort by view_count desc
        res = api_client.get("/api/v1/share-links/manage/", {"sort": "view_count", "direction": "desc"})
        assert res.data["results"][0]["id"] == str(no_expiry.id)

    def test_unauthenticated_request_returns_401(self):
        anon_client = APIClient()
        response = anon_client.get("/api/v1/share-links/manage/")
        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_cross_organization_isolation_excludes_other_org_links_from_results_and_metrics(self, api_client, user):
        own_doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="Own Doc.pdf",
            type="pdf",
        )
        own_link = ShareLink.objects.create(
            document=own_doc,
            created_by=user,
            name="Own Link",
            is_active=True,
        )

        other_org = Organization.objects.create(name="Other Org")
        other_org_user = self._create_member(other_org, "external@otherorg.com", "External")
        other_org_doc = Document.objects.create(
            organization=other_org,
            created_by=other_org_user,
            name="External Doc.pdf",
            type="pdf",
        )
        other_org_room = Dataroom.objects.create(
            organization=other_org,
            created_by=other_org_user,
            name="External Room",
        )
        ShareLink.objects.create(
            document=other_org_doc,
            created_by=other_org_user,
            name="External Doc Link",
            is_active=True,
        )
        ShareLink.objects.create(
            dataroom=other_org_room,
            created_by=other_org_user,
            name="External Room Link",
            is_active=True,
        )

        response = api_client.get("/api/v1/share-links/manage/")
        assert response.status_code == status.HTTP_200_OK
        assert [item["id"] for item in response.data["results"]] == [str(own_link.id)]
        assert response.data["count"] == 1
        assert response.data["metrics"]["total_links"] == 1
        assert response.data["metrics"]["document_links"] == 1
        assert response.data["metrics"]["dataroom_links"] == 0

    def test_pagination_page_size_capping_and_invalid_filter_fallback(self, api_client, user):
        doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="Paginated.pdf",
            type="pdf",
        )
        for idx in range(12):
            ShareLink.objects.create(
                document=doc,
                created_by=user,
                name=f"Link {idx:02d}",
                is_active=True,
            )

        # Default page size is 10
        page1 = api_client.get("/api/v1/share-links/manage/")
        assert page1.status_code == status.HTTP_200_OK
        assert page1.data["count"] == 12
        assert page1.data["total_pages"] == 2
        assert len(page1.data["results"]) == 10

        page2 = api_client.get("/api/v1/share-links/manage/", {"page": 2})
        assert page2.status_code == status.HTTP_200_OK
        assert len(page2.data["results"]) == 2

        # Excessive page_size is capped by AdminPagination.max_page_size (100)
        capped = api_client.get("/api/v1/share-links/manage/", {"page_size": 9999})
        assert capped.status_code == status.HTTP_200_OK
        assert capped.data["page_size"] == 100
        assert len(capped.data["results"]) == 12

        # Unknown enumerated filter/sort/direction values return 400 Bad Request
        invalid_cases = [
            {"status": "unknown_status"},
            {"target_type": "unknown_type"},
            {"expiration": "unknown_exp"},
            {"sort": "nonexistent_field"},
            {"sort_by": "nonexistent_field"},
            {"direction": "sideways"},
            {"order": "sideways"},
        ]
        for params in invalid_cases:
            bad_res = api_client.get("/api/v1/share-links/manage/", params)
            assert bad_res.status_code == status.HTTP_400_BAD_REQUEST, params

        # Blank query parameters are treated as defaults (200)
        blank_res = api_client.get(
            "/api/v1/share-links/manage/",
            {"status": "", "target_type": "", "expiration": "", "sort": "", "direction": ""},
        )
        assert blank_res.status_code == status.HTTP_200_OK
        assert blank_res.data["count"] == 12

    def test_exposes_computed_document_download_only_flag(self, api_client, user):
        download_only_doc = Document.objects.create(
            organization=user.organization,
            created_by=user,
            name="archive.zip",
            type="file",
            download_only=True,
        )
        link = ShareLink.objects.create(
            document=download_only_doc,
            created_by=user,
            name="Archive Link",
            is_active=True,
        )

        res = api_client.get("/api/v1/share-links/manage/")
        assert res.status_code == status.HTTP_200_OK
        by_id = {item["id"]: item for item in res.data["results"]}
        assert by_id[str(link.id)]["document_download_only"] is True
