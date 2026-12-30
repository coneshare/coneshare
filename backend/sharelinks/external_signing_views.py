import hashlib
import logging
import uuid
from datetime import datetime, timedelta

import requests
from django.db import transaction
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, status
from rest_framework.exceptions import APIException, NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from automations.tasks import dispatch_automation_event_task
from core.services import get_dynamic_setting
from documents.fileserver import fileserver_client
from documents.malware_scan import (
    MalwareDetectedError,
    MalwareScannerUnavailableError,
    scan_storage_key_or_raise,
)
from documents.models import Document, DocumentVersion
from documents.services import (
    QuotaExceededError,
    check_user_quota_on_upload,
    ensure_storage_key_not_claimed,
    safe_delete_storage_file,
    validate_storage_key,
)
from .models import ExternalSignatureSubmission, ShareLink, Viewer, ViewSession
from .serializers import (
    ExternalSignatureAcceptSerializer,
    ExternalSignatureCorrectionSerializer,
    ExternalSignatureSubmissionSerializer,
    ExternalSignUploadFinalizeSerializer,
    ExternalSignUploadRequestSerializer,
    PublicExternalSignatureSubmissionSerializer,
)
from .services import (
    can_user_manage_share_link,
    is_pdf_document_version,
    resolve_notification_recipient,
)
from .tasks import (
    send_external_signature_accepted_email_task,
    send_external_signature_correction_email_task,
    send_external_signature_submitted_email_task,
)
from .views import (
    LinkExpired,
    PerSlugScopedRateThrottle,
    _get_active_share_link,
    _verify_share_link_session_authorization,
)

logger = logging.getLogger(__name__)


def _require_verified_external_signer(link: ShareLink, request):
    """
    Validates that the request has passed all share link gates, external signing
    is enabled on a single-document link, and the session holds a verified email.
    Returns (error_response, auth_status, normalized_signer_email).
    """
    auth_error, auth_status = _verify_share_link_session_authorization(
        link, request, is_preview=False, require_session=True
    )
    if auth_error:
        return auth_error, None, ''

    if not link.enable_external_signing or not link.document_id or link.dataroom_id:
        return Response(
            {"detail": "External signing is not enabled for this link."},
            status=status.HTTP_403_FORBIDDEN,
        ), None, ''

    signer_email = (auth_status.get('viewer_email') or '').strip().lower()
    if auth_status.get('email_method') != 'verified' or not signer_email:
        return Response(
            {"detail": "A verified email address is required for external signing."},
            status=status.HTTP_403_FORBIDDEN,
        ), None, ''

    return None, auth_status, signer_email


def _can_user_manage_external_submission(user, submission: ExternalSignatureSubmission) -> bool:
    """
    Unified PII-safe authorization check for external signature submissions:
    - If linked to a live ShareLink: delegates to can_user_manage_share_link
      (link creator, same-org admin, staff; excludes non-owner Dataroom collaborators).
    - If detached (ShareLink deleted): allows document creator, same-org admin, or staff.
    """
    if not user or not user.is_authenticated or not getattr(user, 'is_active', True):
        return False

    if submission.share_link_id and submission.share_link:
        return can_user_manage_share_link(user, submission.share_link)

    if user.is_staff:
        return True

    if submission.organization_id != user.organization_id:
        return False

    if getattr(user, 'role', '') == 'admin':
        return True

    return submission.document.created_by_id == user.id


def _get_locked_submission_for_manager(
    submission_id: str,
    user,
    *,
    select_related: tuple[str, ...] = ('share_link', 'document', 'organization', 'reviewed_by'),
):
    """
    Fetches and row-locks an ExternalSignatureSubmission (locking only the
    submission row via of=('self',) so PostgreSQL allows nullable outer joins
    such as detached share_link=None or reviewed_by=None) and verifies manager
    authorization. Must be called inside transaction.atomic().
    """
    submission = (
        ExternalSignatureSubmission.objects.select_related(*select_related)
        .select_for_update(of=('self',))
        .filter(id=submission_id)
        .first()
    )
    if not submission:
        return None, Response(
            {"detail": "External signature submission not found."},
            status=status.HTTP_404_NOT_FOUND,
        )
    if not _can_user_manage_external_submission(user, submission):
        return None, Response(
            {"detail": "You do not have permission to review this signed copy."},
            status=status.HTTP_403_FORBIDDEN,
        )
    return submission, None


def _build_external_signature_event_payload(submission: ExternalSignatureSubmission) -> dict:
    owner_user = (
        resolve_notification_recipient(submission.share_link)
        if submission.share_link
        else submission.document.created_by
    )
    return {
        'organization_id': str(submission.organization_id),
        'owner_user_id': str(owner_user.id) if owner_user else (
            str(submission.document.created_by_id) if submission.document.created_by_id else None
        ),
        'share_link_id': str(submission.share_link_id) if submission.share_link_id else None,
        'share_link_name': submission.share_link.name if submission.share_link else submission.share_link_name,
        'share_link_slug': submission.share_link.slug if submission.share_link else '',
        'document_id': str(submission.document_id),
        'document_name': submission.document.name,
        'source_version_number': submission.source_version_number,
        'submission_id': str(submission.id),
        'status': submission.status,
        'signer_email': submission.signer_email,
        'viewer_email': submission.signer_email,
        'file_name': submission.file_name,
        'file_size': submission.file_size,
        'sha256_hash': submission.sha256_hash,
        'submitted_at': submission.submitted_at.isoformat() if submission.submitted_at else None,
        'reviewed_at': submission.reviewed_at.isoformat() if submission.reviewed_at else None,
        'event_datetime': timezone.now().isoformat(),
    }


def _inspect_stored_signed_pdf(storage_key: str, max_bytes: int | None = None) -> tuple[int, str]:
    """
    Read-only streaming inspection of an uploaded signed PDF from the file server:
    verifies the %PDF- magic header and computes authoritative byte size and SHA-256
    without mutating or rewriting the stored bytes. Stops streaming immediately if
    max_bytes is exceeded.
    """
    download_url = fileserver_client.generate_download_url(storage_key, is_internal=True)
    hasher = hashlib.sha256()
    total_bytes = 0
    header_bytes = b''

    try:
        with requests.get(download_url, stream=True, timeout=30) as response:
            response.raise_for_status()
            for chunk in response.iter_content(chunk_size=8192):
                if not chunk:
                    continue
                if len(header_bytes) < 5:
                    header_bytes += chunk[:5 - len(header_bytes)]
                total_bytes += len(chunk)
                if max_bytes is not None and total_bytes > max_bytes:
                    raise serializers.ValidationError(
                        {"detail": "File size exceeds the maximum allowed limit."}
                    )
                hasher.update(chunk)
    except requests.exceptions.RequestException as exc:
        logger.error("Failed to inspect uploaded signed PDF %s: %s", storage_key, exc)
        raise APIException("Uploaded file could not be verified on storage.") from exc

    if total_bytes == 0 or not header_bytes.startswith(b'%PDF-'):
        raise serializers.ValidationError({"detail": "Uploaded file is not a valid PDF document."})

    return total_bytes, hasher.hexdigest()


@extend_schema(tags=['sharelinks'])
class ExternalSignUploadRequestView(APIView):
    """
    Issues a presigned Go file-server upload URL for a verified external signer
    and binds the generated storage_key to the signer's session.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [PerSlugScopedRateThrottle]
    throttle_scope = 'external_sign_upload'

    @extend_schema(
        request=ExternalSignUploadRequestSerializer,
        responses={200: dict, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 410: dict, 429: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_410_GONE)

        error_resp, _, signer_email = _require_verified_external_signer(link, request)
        if error_resp:
            return error_resp

        existing_submission = (
            ExternalSignatureSubmission.objects.filter(
                share_link=link,
                signer_email=signer_email,
            )
            .only('status', 'storage_key')
            .first()
        )
        if existing_submission and existing_submission.status == ExternalSignatureSubmission.Status.ACCEPTED:
            return Response(
                {"detail": "Your signed copy has already been accepted and locked."},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ExternalSignUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_size = serializer.validated_data['file_size']
        source_version_id = serializer.validated_data.get('source_version_id')

        max_upload_mb = get_dynamic_setting('MAX_UPLOAD_FILE_SIZE_MB')
        if file_size > max_upload_mb * 1024 * 1024:
            return Response(
                {"detail": f"File size exceeds the maximum allowed limit of {max_upload_mb}MB."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            check_user_quota_on_upload(link.created_by, file_size)
        except QuotaExceededError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        document = link.document
        if not document:
            return Response(
                {"detail": "External signing is not enabled for this link."},
                status=status.HTTP_403_FORBIDDEN,
            )

        if source_version_id:
            source_version = DocumentVersion.objects.filter(
                id=source_version_id, document=document
            ).first()
            if not source_version:
                return Response(
                    {"detail": "Invalid source_version_id for this document."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            source_version = document.versions.filter(is_primary=True).first()
            if not source_version:
                return Response(
                    {"detail": "Document version not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

        if not is_pdf_document_version(source_version, document):
            return Response(
                {"detail": "External signing is only supported for PDF documents."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        file_id = uuid.uuid4().hex
        storage_key = f"{link.organization_id}/external_signatures/{file_id[:2]}/{file_id[2:4]}/{file_id[4:]}.pdf"
        upload_url = fileserver_client.generate_upload_url(
            storage_key,
            is_internal=False,
            max_size_bytes=file_size,
        )

        authorized_links = request.session.get('authorized_share_links', {})
        link_state = dict(authorized_links.get(str(link.id), {}))
        link_state['pending_ext_sign_upload'] = {
            'storage_key': storage_key,
            'signer_email': signer_email,
            'source_version_id': str(source_version.id),
            'source_version_number': source_version.version_number,
            'expected_replaced_storage_key': existing_submission.storage_key if existing_submission else '',
            'expires_at': (timezone.now() + timedelta(minutes=30)).isoformat(),
        }
        authorized_links[str(link.id)] = link_state
        request.session['authorized_share_links'] = authorized_links
        request.session.modified = True

        return Response(
            {
                'upload_url': upload_url,
                'storage_key': storage_key,
            },
            status=status.HTTP_200_OK,
        )


@extend_schema(tags=['sharelinks'])
class ExternalSignUploadFinalizeView(APIView):
    """
    Finalizes an externally signed PDF upload: verifies session binding, Rule 8
    storage key invariants, read-only %PDF- header + SHA-256 + actual size,
    optional ClamAV malware scan, and atomically records the submission.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=ExternalSignUploadFinalizeSerializer,
        responses={200: PublicExternalSignatureSubmissionSerializer, 201: PublicExternalSignatureSubmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict, 410: dict, 503: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_410_GONE)

        error_resp, auth_status, signer_email = _require_verified_external_signer(link, request)
        if error_resp:
            return error_resp

        serializer = ExternalSignUploadFinalizeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        raw_storage_key = serializer.validated_data['storage_key']
        file_name = serializer.validated_data['file_name']

        # Enforce exact single-use session binding before touching storage
        authorized_links = request.session.get('authorized_share_links', {})
        link_state = dict(authorized_links.get(str(link.id), {}))
        pending = link_state.pop('pending_ext_sign_upload', None)
        authorized_links[str(link.id)] = link_state
        request.session['authorized_share_links'] = authorized_links
        request.session.modified = True

        if not isinstance(pending, dict):
            return Response(
                {"detail": "No pending external signature upload found for this session."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expires_at_raw = pending.get('expires_at')
        try:
            expires_at = datetime.fromisoformat(expires_at_raw) if expires_at_raw else None
        except (TypeError, ValueError):
            expires_at = None

        if not expires_at or expires_at < timezone.now():
            expired_key = pending.get('storage_key')
            if isinstance(expired_key, str) and expired_key:
                try:
                    validated_expired_key = validate_storage_key(expired_key, link.organization_id)
                    safe_delete_storage_file(validated_expired_key, link.organization_id)
                except Exception as cleanup_err:
                    logger.warning(
                        "Failed to clean up expired external signature upload %s: %s",
                        expired_key,
                        cleanup_err,
                    )
            return Response(
                {"detail": "Upload session has expired. Please upload the signed PDF again."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if pending.get('storage_key') != raw_storage_key or pending.get('signer_email') != signer_email:
            return Response(
                {"detail": "Upload storage key does not match the authorized signing session."},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Rule 8: strict org-scoped storage key and unclaimed checks
        storage_key = validate_storage_key(raw_storage_key, link.organization_id)
        ensure_storage_key_not_claimed(storage_key, link.organization_id)

        def _cleanup_new_upload():
            try:
                safe_delete_storage_file(storage_key, link.organization_id)
            except Exception as cleanup_err:
                logger.error("Failed to clean up rejected external signature file %s: %s", storage_key, cleanup_err)

        max_upload_mb = get_dynamic_setting('MAX_UPLOAD_FILE_SIZE_MB')
        max_upload_bytes = max_upload_mb * 1024 * 1024

        committed = False
        try:
            # Read-only stream verification (%PDF- magic, authoritative file_size & sha256, early cap)
            try:
                actual_file_size, sha256_hash = _inspect_stored_signed_pdf(
                    storage_key, max_bytes=max_upload_bytes
                )
            except serializers.ValidationError as exc:
                return Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)

            try:
                check_user_quota_on_upload(link.created_by, actual_file_size)
            except QuotaExceededError as exc:
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

            try:
                scan_storage_key_or_raise(storage_key)
            except MalwareDetectedError as exc:
                logger.warning(
                    "Malware detected in external signature upload for link=%s signer=%s key=%s: %s",
                    link.slug, signer_email, storage_key, exc,
                )
                return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
            except MalwareScannerUnavailableError as exc:
                logger.error(
                    "Malware scanner unavailable during external signature upload for link=%s signer=%s key=%s: %s",
                    link.slug, signer_email, storage_key, exc,
                )
                return Response({"detail": str(exc)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)

            viewer = Viewer.objects.filter(
                organization_id=link.organization_id,
                email=signer_email,
            ).first()

            view_session = None
            view_session_id = auth_status.get('view_session_id')
            if view_session_id:
                view_session = ViewSession.objects.filter(
                    id=view_session_id,
                    share_link_id=link.id,
                ).first()

            source_version = DocumentVersion.objects.filter(
                id=pending.get('source_version_id'),
                document_id=link.document_id,
            ).first()
            if source_version and not is_pdf_document_version(source_version, link.document):
                return Response(
                    {"detail": "External signing is only supported for PDF documents."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            source_version_number = int(
                pending.get('source_version_number')
                or (source_version.version_number if source_version else 1)
            )

            with transaction.atomic():
                # Lock order: ShareLink -> ExternalSignatureSubmission (prevents race with Accept/Correction).
                # Restrict lock to 'self' so PostgreSQL permits nullable outer join on ShareLink.document.
                locked_link = (
                    ShareLink.objects.select_for_update(of=('self',))
                    .select_related('document')
                    .get(pk=link.pk)
                )
                if not locked_link.is_active or (locked_link.expires_at and locked_link.expires_at < timezone.now()):
                    return Response({"detail": "This link is no longer active."}, status=status.HTTP_410_GONE)
                locked_document = locked_link.document
                if not locked_link.enable_external_signing or not locked_document:
                    return Response(
                        {"detail": "External signing is not enabled for this link."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
                if locked_document.deleted_at is not None:
                    return Response(
                        {"detail": "This link is no longer active."},
                        status=status.HTTP_404_NOT_FOUND,
                    )

                existing = (
                    ExternalSignatureSubmission.objects.select_for_update(of=('self',))
                    .filter(share_link=locked_link, signer_email=signer_email)
                    .first()
                )
                if existing and existing.status == ExternalSignatureSubmission.Status.ACCEPTED:
                    return Response(
                        {"detail": "Your signed copy has already been accepted and locked."},
                        status=status.HTTP_409_CONFLICT,
                    )

                expected_replaced_key = pending.get('expected_replaced_storage_key', '')
                current_storage_key = existing.storage_key if existing else ''
                if current_storage_key != expected_replaced_key:
                    return Response(
                        {
                            "detail": (
                                "This upload session has already been consumed or superseded. "
                                "Please upload the signed PDF again."
                            )
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                now = timezone.now()
                submission_fields = {
                    'source_version': source_version,
                    'source_version_number': source_version_number,
                    'viewer': viewer,
                    'view_session': view_session,
                    'status': ExternalSignatureSubmission.Status.SUBMITTED,
                    'storage_key': storage_key,
                    'file_name': file_name,
                    'file_size': actual_file_size,
                    'content_type': 'application/pdf',
                    'sha256_hash': sha256_hash,
                    'submitted_at': now,
                }

                old_storage_key = None
                if existing:
                    old_storage_key = existing.storage_key
                    for field, value in submission_fields.items():
                        setattr(existing, field, value)
                    existing.share_link_name = locked_link.name or existing.share_link_name
                    existing.reviewed_by = None
                    existing.reviewed_at = None
                    existing.review_note = ''
                    existing.save()
                    submission = existing
                    response_status = status.HTTP_200_OK
                else:
                    submission = ExternalSignatureSubmission.objects.create(
                        organization_id=locked_link.organization_id,
                        share_link=locked_link,
                        document=locked_document,
                        share_link_name=locked_link.name or '',
                        signer_email=signer_email,
                        **submission_fields,
                    )
                    response_status = status.HTTP_201_CREATED

                payload = _build_external_signature_event_payload(submission)
                submission_id = str(submission.id)
                submitted_at_iso = submission.submitted_at.isoformat() if submission.submitted_at else None
                org_id = locked_link.organization_id

                def _on_commit():
                    if old_storage_key:
                        try:
                            safe_delete_storage_file(old_storage_key, org_id)
                        except Exception as err:
                            logger.error("Failed to delete replaced signed PDF %s: %s", old_storage_key, err)
                    try:
                        dispatch_automation_event_task.delay('document_signature_submitted', payload)
                    except Exception as err:
                        logger.error("Failed to enqueue submitted automation event for %s: %s", submission_id, err)
                    try:
                        send_external_signature_submitted_email_task.delay(
                            submission_id,
                            expected_submitted_at=submitted_at_iso,
                        )
                    except Exception as err:
                        logger.error("Failed to enqueue submitted email task for %s: %s", submission_id, err)

                transaction.on_commit(_on_commit)
            committed = True
        finally:
            if not committed:
                _cleanup_new_upload()

        return Response(
            PublicExternalSignatureSubmissionSerializer(submission).data,
            status=response_status,
        )


@extend_schema(tags=['sharelinks'])
class DocumentExternalSignatureListView(APIView):
    """
    Lists external signature submissions grouped under the original document.
    Strictly enforces unified PII-safe authorization (link creator, document owner
    for detached links, same-org admin, or staff; excludes non-owner Dataroom collaborators).
    """

    @extend_schema(responses={200: ExternalSignatureSubmissionSerializer(many=True), 401: dict, 403: dict, 404: dict})
    def get(self, request, document_id, *args, **kwargs):
        user = request.user
        doc_qs = Document.objects.filter(id=document_id)
        if not user.is_staff:
            doc_qs = doc_qs.filter(organization_id=user.organization_id)
        document = doc_qs.first()
        if not document:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)

        is_admin_or_owner = (
            user.is_staff
            or getattr(user, 'role', '') == 'admin'
            or document.created_by_id == user.id
        )
        has_manageable_link = (
            is_admin_or_owner
            or ShareLink.objects.filter(document=document, created_by=user).exists()
        )
        if not has_manageable_link:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)

        submissions = list(
            ExternalSignatureSubmission.objects.filter(document=document)
            .select_related('share_link__document', 'document', 'reviewed_by', 'organization__paperless_connection')
            .prefetch_related('paperless_archive_jobs')
            .order_by('-submitted_at')
        )
        visible_submissions = [
            sub for sub in submissions if _can_user_manage_external_submission(user, sub)
        ]

        primary_version = document.versions.filter(is_primary=True).only('version_number').first()
        primary_version_number = primary_version.version_number if primary_version else None

        serializer = ExternalSignatureSubmissionSerializer(
            visible_submissions,
            many=True,
            context={'request': request, 'primary_version_number': primary_version_number},
        )
        return Response(serializer.data, status=status.HTTP_200_OK)


@extend_schema(tags=['sharelinks'])
class ExternalSignatureDownloadView(APIView):
    """
    Returns an attachment-only download URL for the untouched signed PDF.
    Never serves uploaded PDFs inline on the application origin.
    """

    @extend_schema(responses={200: dict, 401: dict, 403: dict, 404: dict, 503: dict})
    def get(self, request, submission_id, *args, **kwargs):
        submission = ExternalSignatureSubmission.objects.select_related(
            'share_link', 'document', 'organization'
        ).filter(id=submission_id).first()
        if not submission:
            return Response({"detail": "External signature submission not found."}, status=status.HTTP_404_NOT_FOUND)

        if not _can_user_manage_external_submission(request.user, submission):
            return Response(
                {"detail": "You do not have permission to download this signed copy."},
                status=status.HTTP_403_FORBIDDEN,
            )

        download_url = fileserver_client.generate_download_url(
            submission.storage_key,
            is_internal=False,
            filename=submission.file_name,
        )
        return Response({"download_url": download_url}, status=status.HTTP_200_OK)


@extend_schema(tags=['sharelinks'])
class ExternalSignatureAcceptView(APIView):
    """
    Permanently accepts and locks a submitted external signature copy, emitting
    the `document_signature_accepted` automation event and notifying the signer.
    """

    @extend_schema(
        request=ExternalSignatureAcceptSerializer,
        responses={200: ExternalSignatureSubmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
    )
    def post(self, request, submission_id, *args, **kwargs):
        with transaction.atomic():
            submission, error_resp = _get_locked_submission_for_manager(submission_id, request.user)
            if error_resp:
                return error_resp

            req_serializer = ExternalSignatureAcceptSerializer(data=request.data)
            req_serializer.is_valid(raise_exception=True)
            expected_sha256 = req_serializer.validated_data['expected_sha256']

            if submission.status != ExternalSignatureSubmission.Status.SUBMITTED:
                raise serializers.ValidationError(
                    {"detail": "Only submitted signatures can be accepted."}
                )

            if expected_sha256.lower() != (submission.sha256_hash or '').lower():
                return Response(
                    {
                        "detail": (
                            "This signed PDF was replaced while you were reviewing it. "
                            "Refresh and review the latest copy before continuing."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            submission.status = ExternalSignatureSubmission.Status.ACCEPTED
            submission.reviewed_by = request.user
            submission.reviewed_at = timezone.now()
            submission.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'updated_at'])

            payload = _build_external_signature_event_payload(submission)
            sub_id = str(submission.id)
            reviewed_at_iso = submission.reviewed_at.isoformat() if submission.reviewed_at else None

            def _on_commit():
                try:
                    dispatch_automation_event_task.delay('document_signature_accepted', payload)
                except Exception as err:
                    logger.error("Failed to enqueue accepted automation event for %s: %s", sub_id, err)
                try:
                    send_external_signature_accepted_email_task.delay(
                        sub_id,
                        expected_reviewed_at=reviewed_at_iso,
                    )
                except Exception as err:
                    logger.error("Failed to enqueue accepted email task for %s: %s", sub_id, err)

            transaction.on_commit(_on_commit)

        return Response(
            ExternalSignatureSubmissionSerializer(submission, context={'request': request}).data,
            status=status.HTTP_200_OK,
        )


@extend_schema(tags=['sharelinks'])
class ExternalSignatureRequestCorrectionView(APIView):
    """
    Requests a correction on a submitted external signature copy and emails
    the signer with the review note and link to re-upload.
    """

    @extend_schema(
        request=ExternalSignatureCorrectionSerializer,
        responses={200: ExternalSignatureSubmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict},
    )
    def post(self, request, submission_id, *args, **kwargs):
        with transaction.atomic():
            submission, error_resp = _get_locked_submission_for_manager(submission_id, request.user)
            if error_resp:
                return error_resp

            req_serializer = ExternalSignatureCorrectionSerializer(data=request.data)
            req_serializer.is_valid(raise_exception=True)
            review_note = req_serializer.validated_data['review_note']
            expected_sha256 = req_serializer.validated_data['expected_sha256']

            if submission.status != ExternalSignatureSubmission.Status.SUBMITTED:
                raise serializers.ValidationError(
                    {"detail": "Correction can only be requested for submitted signatures."}
                )

            link = submission.share_link
            if (
                not link
                or not link.is_active
                or not link.enable_external_signing
                or (link.expires_at and link.expires_at < timezone.now())
            ):
                raise serializers.ValidationError(
                    {
                        "detail": (
                            "Correction cannot be requested because the original share link "
                            "is no longer active for external signing."
                        )
                    }
                )

            if expected_sha256.lower() != (submission.sha256_hash or '').lower():
                return Response(
                    {
                        "detail": (
                            "This signed PDF was replaced while you were reviewing it. "
                            "Refresh and review the latest copy before continuing."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            submission.status = ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
            submission.reviewed_by = request.user
            submission.reviewed_at = timezone.now()
            submission.review_note = review_note
            submission.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_note', 'updated_at'])

            sub_id = str(submission.id)
            reviewed_at_iso = submission.reviewed_at.isoformat() if submission.reviewed_at else None
            transaction.on_commit(
                lambda: send_external_signature_correction_email_task.delay(
                    sub_id,
                    expected_reviewed_at=reviewed_at_iso,
                )
            )

        return Response(
            ExternalSignatureSubmissionSerializer(submission, context={'request': request}).data,
            status=status.HTTP_200_OK,
        )


@extend_schema(tags=['sharelinks'])
class ExternalSignatureDeleteView(APIView):
    """
    Deletes an unaccepted external signature submission (submitted or
    correction_requested) and removes its stored PDF file on commit.
    Accepted submissions are permanently locked and cannot be deleted.
    """

    @extend_schema(responses={204: None, 400: dict, 401: dict, 403: dict, 404: dict})
    def delete(self, request, submission_id, *args, **kwargs):
        with transaction.atomic():
            submission, error_resp = _get_locked_submission_for_manager(
                submission_id,
                request.user,
                select_related=('share_link', 'document', 'organization'),
            )
            if error_resp:
                return error_resp

            if submission.status == ExternalSignatureSubmission.Status.ACCEPTED:
                raise serializers.ValidationError(
                    {"detail": "Accepted signatures cannot be deleted."}
                )

            storage_key = submission.storage_key
            org_id = submission.organization_id
            submission.delete()

            def _cleanup_deleted_file():
                if not storage_key:
                    return
                try:
                    safe_delete_storage_file(storage_key, org_id)
                except Exception as cleanup_err:
                    logger.error(
                        "Failed to clean up deleted external signature file %s: %s",
                        storage_key,
                        cleanup_err,
                    )

            transaction.on_commit(_cleanup_deleted_file)

        return Response(status=status.HTTP_204_NO_CONTENT)
