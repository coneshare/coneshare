import hashlib
from unittest.mock import MagicMock, patch

import pytest
from django.contrib.auth import get_user_model
from pytest_bdd import given, parsers, scenario, then, when
from rest_framework import status
from rest_framework.test import APIClient

from datarooms.models import Dataroom, DataroomCollaborator, DataroomDocument
from documents.models import Document, DocumentVersion
from sharelinks.models import (
    EmailVerificationToken,
    ExternalSignatureSubmission,
    ShareLink,
)

pytest_plugins = "bdd.step_definitions.common_steps"

User = get_user_model()

SAMPLE_SIGNED_PDF_BYTES = (
    b"%PDF-1.7\n"
    b"%EXTERNAL-SIGNATURE-BDD-PAYLOAD\x00\x01\x02\n"
    b"1 0 obj << /Type /Catalog >> endobj\n"
    b"%%EOF\n"
)


@pytest.fixture(autouse=True)
def _disable_malware_scan(settings):
    settings.MALWARE_SCAN_ENABLED = False


@pytest.fixture
def external_signing_mocks():
    with (
        patch("sharelinks.views.dispatch_automation_event_task.delay"),
        patch("sharelinks.external_signing_views.dispatch_automation_event_task.delay") as mock_auto,
        patch("sharelinks.external_signing_views.send_external_signature_submitted_email_task.delay") as mock_sub_email,
        patch("sharelinks.external_signing_views.send_external_signature_correction_email_task.delay") as mock_corr_email,
        patch("sharelinks.external_signing_views.send_external_signature_accepted_email_task.delay") as mock_acc_email,
    ):
        yield {
            "automation": mock_auto,
            "submitted_email": mock_sub_email,
            "correction_email": mock_corr_email,
            "accepted_email": mock_acc_email,
        }


def _mock_stream_response(payload: bytes):
    resp = MagicMock()
    resp.raise_for_status.return_value = None
    resp.iter_content.return_value = [payload[:16], payload[16:]]
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _create_pdf_document(user, name: str):
    document = Document.objects.create(
        organization=user.organization,
        created_by=user,
        name=name,
        type="pdf",
        content_type="application/pdf",
        file_size=1024,
        status="ready",
    )
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        is_primary=True,
        original_storage_key=f"{user.organization_id}/orig/{document.id}_v1.pdf",
        storage_key=f"{user.organization_id}/orig/{document.id}_v1.pdf",
        file_size=1024,
        content_type="application/pdf",
    )
    return document, version


def _get_signer_client(ctx: dict, email: str) -> APIClient:
    normalized = email.strip().lower()
    signers = ctx.setdefault("signers", {})
    if normalized not in signers:
        signers[normalized] = APIClient()
    return signers[normalized]


def _complete_email_verification(client: APIClient, share_link: ShareLink, email: str):
    with patch("sharelinks.views.send_mail") as mock_send_mail:
        req_resp = client.post(
            f"/api/v1/links/{share_link.slug}/request-access/",
            {"email": email},
            format="json",
        )
    assert req_resp.status_code == status.HTTP_200_OK, req_resp.data
    assert req_resp.data["verification_required"] is True
    mock_send_mail.assert_called_once()

    token_obj = (
        EmailVerificationToken.objects.filter(share_link=share_link, email=email.strip().lower())
        .order_by("-created_at")
        .first()
    )
    assert token_obj is not None

    view_resp = client.get(f"/api/v1/links/{share_link.slug}/view-data/?accessToken={token_obj.token}")
    assert view_resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert view_resp.data["requiresConfirmation"] is True

    confirm_resp = client.post(
        f"/api/v1/links/{share_link.slug}/verify-access-token/confirm/",
        {"token": token_obj.token},
        format="json",
    )
    assert confirm_resp.status_code == status.HTTP_200_OK, confirm_resp.data


def _upload_signed_pdf(
    ctx: dict,
    email: str,
    file_name: str,
    django_capture_on_commit_callbacks,
    payload: bytes = SAMPLE_SIGNED_PDF_BYTES,
):
    client = _get_signer_client(ctx, email)
    share_link = ctx["share_link"]

    with patch(
        "sharelinks.external_signing_views.fileserver_client.generate_upload_url",
        return_value="http://files/upload/signed",
    ):
        req_resp = client.post(
            f"/api/v1/links/{share_link.slug}/external-sign/upload-request/",
            {"file_name": file_name, "file_size": len(payload)},
            format="json",
        )
    assert req_resp.status_code == status.HTTP_200_OK, req_resp.data
    storage_key = req_resp.data["storage_key"]

    with (
        patch(
            "sharelinks.external_signing_views.fileserver_client.generate_download_url",
            return_value="http://files/download/signed",
        ),
        patch(
            "sharelinks.external_signing_views.requests.get",
            return_value=_mock_stream_response(payload),
        ),
        patch("sharelinks.external_signing_views.safe_delete_storage_file") as mock_delete,
        django_capture_on_commit_callbacks(execute=True),
    ):
        fin_resp = client.post(
            f"/api/v1/links/{share_link.slug}/external-sign/upload-finalize/",
            {"storage_key": storage_key, "file_name": file_name},
            format="json",
        )

    assert fin_resp.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED), fin_resp.data
    ctx["last_response"] = fin_resp
    ctx["last_delete_mock"] = mock_delete
    ctx["deleted_keys"] = [call.args[0] for call in mock_delete.call_args_list]
    ctx.setdefault("storage_keys", {})[email.strip().lower()] = storage_key
    return fin_resp


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "Verified signer submits a signed PDF and owner accepts it",
)
def test_verified_signer_submits_and_owner_accepts():
    pass


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "Owner requests correction and signer re-submits an updated signed PDF",
)
def test_owner_requests_correction_and_signer_resubmits():
    pass


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "External signing enforces email verification, password, and NDA gates in order",
)
def test_external_signing_enforces_multi_step_gates():
    pass


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "Multiple signers on the same external signing link remain isolated",
)
def test_multiple_signers_remain_isolated():
    pass


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "Accepted signature remains auditable and flagged outdated after document update and link deletion",
)
def test_accepted_signature_persists_after_version_update_and_link_deletion():
    pass


@pytest.mark.django_db
@scenario(
    "../features/share_link_external_signing.feature",
    "Dataroom collaborator cannot access or manage external signatures while organization admin can",
)
def test_collaborator_denied_and_org_admin_allowed():
    pass


@given(parsers.parse('I have a PDF document "{doc_name}"'), target_fixture="signing_context")
def have_pdf_document(user_context, external_signing_mocks, doc_name):
    user = user_context["user"]
    document, version = _create_pdf_document(user, doc_name)
    return {
        "user": user,
        "api_client": user_context["api_client"],
        "document": document,
        "version": version,
        "mocks": external_signing_mocks,
        "signers": {},
    }


@given(
    parsers.parse('I have a PDF document "{doc_name}" with an external signing share link'),
    target_fixture="signing_context",
)
def have_pdf_document_with_signing_link(user_context, external_signing_mocks, doc_name):
    user = user_context["user"]
    document, version = _create_pdf_document(user, doc_name)
    share_link = ShareLink.objects.create(
        document=document,
        created_by=user,
        name=f"{doc_name} Signing Link",
        enable_external_signing=True,
        requires_email=True,
        requires_email_verification=True,
        allow_download=True,
        enable_watermark=False,
    )
    return {
        "user": user,
        "api_client": user_context["api_client"],
        "document": document,
        "version": version,
        "share_link": share_link,
        "mocks": external_signing_mocks,
        "signers": {},
    }


@given(
    parsers.parse(
        'I have a PDF document "{doc_name}" with an external signing share link named "{link_name}"'
    ),
    target_fixture="signing_context",
)
def have_pdf_document_with_named_signing_link(user_context, external_signing_mocks, doc_name, link_name):
    ctx = have_pdf_document_with_signing_link(user_context, external_signing_mocks, doc_name)
    ctx["share_link"].name = link_name
    ctx["share_link"].save(update_fields=["name"])
    return ctx


@given(
    parsers.parse(
        'I have a PDF document "{doc_name}" with a password and NDA protected external signing share link'
    ),
    target_fixture="signing_context",
)
def have_protected_signing_link(user_context, external_signing_mocks, doc_name):
    user = user_context["user"]
    document, version = _create_pdf_document(user, doc_name)
    share_link = ShareLink.objects.create(
        document=document,
        created_by=user,
        name=f"{doc_name} Protected Signing Link",
        enable_external_signing=True,
        requires_email=True,
        requires_email_verification=True,
        allow_download=True,
        enable_watermark=False,
        password="signpass",
        require_nda=True,
        nda_text="External signing NDA terms.",
        nda_version=1,
    )
    return {
        "user": user,
        "api_client": user_context["api_client"],
        "document": document,
        "version": version,
        "share_link": share_link,
        "mocks": external_signing_mocks,
        "signers": {},
    }


@when(parsers.parse('I create an external signing share link for "{doc_name}"'))
def create_external_signing_link(signing_context, doc_name):
    api_client = signing_context["api_client"]
    document = signing_context["document"]
    assert document.name == doc_name

    # Pass conflicting policy flags to verify server-side normalization
    resp = api_client.post(
        "/api/v1/share-links/",
        {
            "document": str(document.id),
            "name": f"{doc_name} Sign Link",
            "enable_external_signing": True,
            "requires_email": False,
            "requires_email_verification": False,
            "allow_download": False,
            "enable_watermark": True,
        },
        format="json",
    )
    assert resp.status_code == status.HTTP_201_CREATED, resp.data
    signing_context["create_link_response"] = resp
    signing_context["share_link"] = ShareLink.objects.get(id=resp.data["id"])


@then("the share link should enforce verified email, downloads enabled, and watermark disabled")
def check_link_enforces_signing_policy(signing_context):
    data = signing_context["create_link_response"].data
    assert data["enable_external_signing"] is True
    assert data["requires_email"] is True
    assert data["requires_email_verification"] is True
    assert data["allow_download"] is True
    assert data["enable_watermark"] is False


@given(parsers.parse('external signer "{email}" completes email verification for the signing link'))
@when(parsers.parse('external signer "{email}" completes email verification for the signing link'))
def signer_completes_email_verification(signing_context, email):
    client = _get_signer_client(signing_context, email)
    _complete_email_verification(client, signing_context["share_link"], email)


@given(parsers.parse('external signer "{email}" has submitted a signed PDF "{file_name}"'))
def signer_has_submitted_signed_pdf(signing_context, email, file_name, django_capture_on_commit_callbacks):
    client = _get_signer_client(signing_context, email)
    _complete_email_verification(client, signing_context["share_link"], email)
    _upload_signed_pdf(signing_context, email, file_name, django_capture_on_commit_callbacks)
    signing_context["previous_storage_key"] = signing_context["storage_keys"][email.strip().lower()]


@when(parsers.parse('external signer "{email}" uploads a signed PDF "{file_name}"'))
def signer_uploads_signed_pdf(signing_context, email, file_name, django_capture_on_commit_callbacks):
    _upload_signed_pdf(signing_context, email, file_name, django_capture_on_commit_callbacks)


@when(parsers.parse('external signer "{email}" uploads a replacement signed PDF "{file_name}"'))
def signer_uploads_replacement_pdf(signing_context, email, file_name, django_capture_on_commit_callbacks):
    replacement_bytes = SAMPLE_SIGNED_PDF_BYTES + b"%corrected-page-4\n"
    _upload_signed_pdf(
        signing_context,
        email,
        file_name,
        django_capture_on_commit_callbacks,
        payload=replacement_bytes,
    )


@when(parsers.parse('external signer "{email}" starts a signed PDF upload "{file_name}"'))
def signer_starts_upload(signing_context, email, file_name):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    with patch(
        "sharelinks.external_signing_views.fileserver_client.generate_upload_url",
        return_value="http://files/upload/pending",
    ):
        resp = client.post(
            f"/api/v1/links/{share_link.slug}/external-sign/upload-request/",
            {"file_name": file_name, "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
            format="json",
        )
    assert resp.status_code == status.HTTP_200_OK, resp.data
    signing_context.setdefault("pending_keys", {})[email.strip().lower()] = resp.data["storage_key"]


@when(parsers.parse('external signer "{other_email}" tries to finalize using "{owner_email}"\'s upload key'))
def other_signer_tries_to_finalize_foreign_key(signing_context, other_email, owner_email):
    client = _get_signer_client(signing_context, other_email)
    share_link = signing_context["share_link"]
    foreign_key = signing_context["pending_keys"][owner_email.strip().lower()]
    resp = client.post(
        f"/api/v1/links/{share_link.slug}/external-sign/upload-finalize/",
        {"storage_key": foreign_key, "file_name": "other.pdf"},
        format="json",
    )
    signing_context["last_response"] = resp


@when(parsers.parse('external signer "{email}" finalizes their signed PDF upload "{file_name}"'))
def signer_finalizes_started_upload(signing_context, email, file_name, django_capture_on_commit_callbacks):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    storage_key = signing_context["pending_keys"][email.strip().lower()]
    with (
        patch(
            "sharelinks.external_signing_views.fileserver_client.generate_download_url",
            return_value="http://files/download/signed",
        ),
        patch(
            "sharelinks.external_signing_views.requests.get",
            return_value=_mock_stream_response(SAMPLE_SIGNED_PDF_BYTES),
        ),
        django_capture_on_commit_callbacks(execute=True),
    ):
        resp = client.post(
            f"/api/v1/links/{share_link.slug}/external-sign/upload-finalize/",
            {"storage_key": storage_key, "file_name": file_name},
            format="json",
        )
    assert resp.status_code in (status.HTTP_200_OK, status.HTTP_201_CREATED), resp.data
    signing_context["last_response"] = resp


@when(parsers.parse('external signer "{email}" tries to request a new signed PDF upload'))
def signer_tries_to_request_upload(signing_context, email):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    with patch(
        "sharelinks.external_signing_views.fileserver_client.generate_upload_url",
        return_value="http://files/upload/retry",
    ):
        resp = client.post(
            f"/api/v1/links/{share_link.slug}/external-sign/upload-request/",
            {"file_name": "retry.pdf", "file_size": len(SAMPLE_SIGNED_PDF_BYTES)},
            format="json",
        )
    signing_context["last_response"] = resp


@when(parsers.parse('external signer "{email}" verifies the share link password "{password}"'))
def signer_verifies_password(signing_context, email, password):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    resp = client.post(
        f"/api/v1/links/{share_link.slug}/verify-password/",
        {"password": password},
        format="json",
    )
    assert resp.status_code == status.HTTP_200_OK, resp.data


@when(parsers.parse('external signer "{email}" accepts the share link NDA'))
def signer_accepts_nda(signing_context, email):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    resp = client.post(f"/api/v1/links/{share_link.slug}/accept-nda/", {}, format="json")
    assert resp.status_code == status.HTTP_200_OK, resp.data


@given(parsers.parse('the owner accepts the external signature submission from "{email}"'))
@when(parsers.parse('the owner accepts the external signature submission from "{email}"'))
def owner_accepts_submission(signing_context, email, django_capture_on_commit_callbacks):
    api_client = signing_context["api_client"]
    sub = ExternalSignatureSubmission.objects.get(
        share_link=signing_context["share_link"],
        signer_email=email.strip().lower(),
    )
    with django_capture_on_commit_callbacks(execute=True):
        resp = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/accept/",
            {"expected_sha256": sub.sha256_hash},
            format="json",
        )
    assert resp.status_code == status.HTTP_200_OK, resp.data
    signing_context["last_response"] = resp


@when(parsers.parse('the owner requests a correction for "{email}" with note "{note}"'))
def owner_requests_correction(signing_context, email, note, django_capture_on_commit_callbacks):
    api_client = signing_context["api_client"]
    sub = ExternalSignatureSubmission.objects.get(
        share_link=signing_context["share_link"],
        signer_email=email.strip().lower(),
    )
    with django_capture_on_commit_callbacks(execute=True):
        resp = api_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": note, "expected_sha256": sub.sha256_hash},
            format="json",
        )
    assert resp.status_code == status.HTTP_200_OK, resp.data
    sub.refresh_from_db()
    signing_context["mocks"]["correction_email"].assert_called_with(
        str(sub.id),
        expected_reviewed_at=sub.reviewed_at.isoformat(),
    )
    signing_context["last_response"] = resp


@when("a newer version 2 is promoted for the document")
def promote_version_2(signing_context):
    document = signing_context["document"]
    old_version = signing_context["version"]
    old_version.is_primary = False
    old_version.save(update_fields=["is_primary"])
    DocumentVersion.objects.create(
        document=document,
        version_number=2,
        is_primary=True,
        original_storage_key=f"{document.organization_id}/orig/{document.id}_v2.pdf",
        storage_key=f"{document.organization_id}/orig/{document.id}_v2.pdf",
        file_size=2048,
        content_type="application/pdf",
    )


@when("the owner deletes the external signing share link")
def owner_deletes_signing_link(signing_context):
    api_client = signing_context["api_client"]
    share_link = signing_context["share_link"]
    resp = api_client.delete(f"/api/v1/share-links/{share_link.id}/")
    assert resp.status_code == status.HTTP_204_NO_CONTENT, resp.data


@given(parsers.parse('the document is shared in a dataroom with collaborator "{collab_email}"'))
def share_document_in_dataroom_with_collaborator(signing_context, collab_email):
    owner = signing_context["user"]
    document = signing_context["document"]
    collaborator = User.objects.create_user(
        username=collab_email,
        email=collab_email,
        password="password123",
        organization=owner.organization,
        role="member",
    )
    room = Dataroom.objects.create(
        organization=owner.organization,
        created_by=owner,
        name="Shared Deal Room",
    )
    DataroomDocument.objects.create(dataroom=room, document=document)
    DataroomCollaborator.objects.create(dataroom=room, user=collaborator)
    signing_context["collaborator"] = collaborator


@when(
    parsers.parse(
        'collaborator "{collab_email}" attempts to list, download, accept, or request correction on the submission'
    )
)
def collaborator_attempts_all_owner_actions(signing_context, collab_email):
    collaborator = signing_context["collaborator"]
    assert collaborator.email == collab_email
    document = signing_context["document"]
    sub = ExternalSignatureSubmission.objects.get(document=document)

    collab_client = APIClient()
    collab_client.force_authenticate(user=collaborator)

    signing_context["collaborator_responses"] = {
        "list": collab_client.get(f"/api/v1/documents/{document.id}/external-signatures/"),
        "download": collab_client.get(f"/api/v1/external-signatures/{sub.id}/download/"),
        "accept": collab_client.post(f"/api/v1/external-signatures/{sub.id}/accept/", format="json"),
        "correction": collab_client.post(
            f"/api/v1/external-signatures/{sub.id}/request-correction/",
            {"review_note": "Unauthorized change"},
            format="json",
        ),
    }


@when(parsers.parse('an organization admin "{admin_email}" lists and downloads the submission'))
def org_admin_lists_and_downloads(signing_context, admin_email):
    owner = signing_context["user"]
    document = signing_context["document"]
    sub = ExternalSignatureSubmission.objects.get(document=document)
    admin_user = User.objects.create_user(
        username=admin_email,
        email=admin_email,
        password="password123",
        organization=owner.organization,
        role="admin",
    )
    admin_client = APIClient()
    admin_client.force_authenticate(user=admin_user)

    list_resp = admin_client.get(f"/api/v1/documents/{document.id}/external-signatures/")
    with patch(
        "sharelinks.external_signing_views.fileserver_client.generate_download_url",
        return_value="http://files/download/admin-signed",
    ):
        dl_resp = admin_client.get(f"/api/v1/external-signatures/{sub.id}/download/")

    signing_context["admin_list_response"] = list_resp
    signing_context["admin_download_response"] = dl_resp


@then(
    parsers.parse(
        'an external signature submission should exist for "{email}" with status "{expected_status}"'
    )
)
def submission_exists_with_status(signing_context, email, expected_status):
    sub = ExternalSignatureSubmission.objects.get(
        share_link=signing_context["share_link"],
        signer_email=email.strip().lower(),
    )
    assert sub.status == expected_status
    assert sub.sha256_hash == hashlib.sha256(SAMPLE_SIGNED_PDF_BYTES).hexdigest()
    assert sub.source_version_number == 1


@then(parsers.parse('the external signature submission for "{email}" should have status "{expected_status}"'))
def submission_has_status(signing_context, email, expected_status):
    sub = ExternalSignatureSubmission.objects.get(
        share_link=signing_context["share_link"],
        signer_email=email.strip().lower(),
    )
    assert sub.status == expected_status


@then(parsers.parse('a "{event_type}" automation event should be dispatched'))
def automation_event_dispatched(signing_context, event_type):
    mock_auto = signing_context["mocks"]["automation"]
    matching = [call for call in mock_auto.call_args_list if call.args and call.args[0] == event_type]
    assert len(matching) == 1, f"Expected 1 {event_type} event, got {mock_auto.call_args_list}"
    _, payload = matching[0].args
    assert payload["share_link_id"] == str(signing_context["share_link"].id)


@then(parsers.parse('the owner should be able to list and download the signed PDF from "{email}"'))
def owner_can_list_and_download(signing_context, email):
    api_client = signing_context["api_client"]
    document = signing_context["document"]
    list_resp = api_client.get(f"/api/v1/documents/{document.id}/external-signatures/")
    assert list_resp.status_code == status.HTTP_200_OK
    assert len(list_resp.data) == 1
    assert list_resp.data[0]["signer_email"] == email.strip().lower()

    sub_id = list_resp.data[0]["id"]
    with (
        patch(
            "sharelinks.external_signing_views.fileserver_client.generate_download_url",
            return_value="http://files/download/owner-signed",
        ) as mock_dl,
        patch("sharelinks.external_signing_views.fileserver_client.generate_preview_url") as mock_preview,
    ):
        dl_resp = api_client.get(f"/api/v1/external-signatures/{sub_id}/download/")
    assert dl_resp.status_code == status.HTTP_200_OK
    assert dl_resp.data["download_url"] == "http://files/download/owner-signed"
    mock_dl.assert_called_once()
    mock_preview.assert_not_called()


@then("the external signing request should fail with conflict")
def external_signing_request_conflict(signing_context):
    assert signing_context["last_response"].status_code == status.HTTP_409_CONFLICT


@then("the external signing request should be forbidden")
def external_signing_request_forbidden(signing_context):
    assert signing_context["last_response"].status_code == status.HTTP_403_FORBIDDEN


@then(parsers.parse('the external signing request should require "{protection_type}" authentication'))
def external_signing_request_requires_gate(signing_context, protection_type):
    resp = signing_context["last_response"]
    assert resp.status_code == status.HTTP_401_UNAUTHORIZED
    assert resp.data["protectionType"] == protection_type


@then(parsers.parse('external signer "{email}" should see correction note "{note}" on the share link'))
def signer_sees_correction_note(signing_context, email, note):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    resp = client.get(f"/api/v1/links/{share_link.slug}/view-data/")
    assert resp.status_code == status.HTTP_200_OK, resp.data
    submission = resp.data["external_signing"]["current_submission"]
    assert submission is not None
    assert submission["status"] == ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
    assert submission["review_note"] == note


@then(
    parsers.parse(
        'there should be {count:d} external signature submission for "{email}" with status "{expected_status}" and cleared review note'
    )
)
def single_submission_with_cleared_note(signing_context, count, email, expected_status):
    qs = ExternalSignatureSubmission.objects.filter(
        share_link=signing_context["share_link"],
        signer_email=email.strip().lower(),
    )
    assert qs.count() == count
    sub = qs.first()
    assert sub is not None
    assert sub.status == expected_status
    assert sub.review_note == ""


@then("the previous signed PDF file should be deleted from storage")
def previous_signed_pdf_deleted(signing_context):
    assert signing_context["previous_storage_key"] in signing_context["deleted_keys"]


@then(parsers.parse('external signer "{email}" should see no submission on the share link'))
def signer_sees_no_submission(signing_context, email):
    client = _get_signer_client(signing_context, email)
    share_link = signing_context["share_link"]
    resp = client.get(f"/api/v1/links/{share_link.slug}/view-data/")
    assert resp.status_code == status.HTTP_200_OK, resp.data
    assert resp.data["external_signing"]["enabled"] is True
    assert resp.data["external_signing"]["current_submission"] is None


@then(
    parsers.parse(
        'the owner should still see the accepted submission for "{email}" labeled "{link_name}" marked as outdated'
    )
)
def owner_sees_outdated_detached_submission(signing_context, email, link_name):
    api_client = signing_context["api_client"]
    document = signing_context["document"]
    resp = api_client.get(f"/api/v1/documents/{document.id}/external-signatures/")
    assert resp.status_code == status.HTTP_200_OK, resp.data
    assert len(resp.data) == 1
    item = resp.data[0]
    assert item["signer_email"] == email.strip().lower()
    assert item["status"] == ExternalSignatureSubmission.Status.ACCEPTED
    assert item["share_link_name"] == link_name
    assert item["source_version_number"] == 1
    assert item["is_outdated_version"] is True


@then("all collaborator external signature requests should be denied")
def collaborator_requests_denied(signing_context):
    responses = signing_context["collaborator_responses"]
    assert responses["list"].status_code == status.HTTP_404_NOT_FOUND
    assert responses["download"].status_code == status.HTTP_403_FORBIDDEN
    assert responses["accept"].status_code == status.HTTP_403_FORBIDDEN
    assert responses["correction"].status_code == status.HTTP_403_FORBIDDEN


@then(parsers.parse('the organization admin should see and download the submission from "{email}"'))
def org_admin_sees_and_downloads_submission(signing_context, email):
    list_resp = signing_context["admin_list_response"]
    dl_resp = signing_context["admin_download_response"]
    assert list_resp.status_code == status.HTTP_200_OK, list_resp.data
    assert len(list_resp.data) == 1
    assert list_resp.data[0]["signer_email"] == email.strip().lower()
    assert dl_resp.status_code == status.HTTP_200_OK, dl_resp.data
    assert dl_resp.data["download_url"] == "http://files/download/admin-signed"
