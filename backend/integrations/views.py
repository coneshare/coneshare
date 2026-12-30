import logging

from django.core.cache import cache
from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from documents.models import Document, DocumentVersion
from documents.services import can_user_modify_document
from sharelinks.external_signing_views import _can_user_manage_external_submission
from sharelinks.models import ExternalSignatureSubmission
from .client import PaperlessClient, PaperlessError, sanitize_error_message
from .models import PaperlessArchiveJob, PaperlessConnection
from .serializers import PaperlessArchiveJobSerializer, PaperlessArchiveRequestSerializer
from .tasks import (
    archive_submission_to_paperless_task,
    has_unresolved_security_threat,
    is_paperless_supported_document_version,
    recover_stale_in_flight_jobs,
    sync_paperless_job_status,
)

logger = logging.getLogger(__name__)

ALLOWED_TAXONOMY_RESOURCES = {'all', 'correspondents', 'document_types', 'tags'}
OPTIONS_CACHE_TTL_SECONDS = 60


def _get_options_cache_key(org_id: str, resource: str, query: str) -> str:
    ver_key = f"paperless:options:ver:{org_id}"
    version = cache.get(ver_key) or 0
    return f"paperless:options:v{version}:{org_id}:{resource}:{query.lower()}"


@extend_schema(tags=['integrations'])
class PaperlessOptionsView(APIView):
    """
    Proxies Paperless-ngx taxonomy options (correspondents, document types, tags)
    for authenticated organization members without exposing the API token.
    Inherits global DEFAULT_PERMISSION_CLASSES (APIKeyTierPermission, OAuth2ScopePermission).
    """

    def get(self, request, *args, **kwargs):
        resource = (request.query_params.get('resource') or 'all').strip().lower()
        if resource not in ALLOWED_TAXONOMY_RESOURCES:
            return Response(
                {
                    'detail': f"Invalid resource '{resource}'. Allowed values: all, correspondents, document_types, tags.",
                    'code': 'invalid_resource',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        query = (request.query_params.get('q') or '').strip()[:100]
        force_refresh = (request.query_params.get('refresh') or '').strip().lower() in ('1', 'true', 'yes')

        org = request.user.organization
        conn = PaperlessConnection.objects.filter(organization=org).first()
        if not conn or not conn.is_configured:
            return Response(
                {
                    'detail': 'Paperless-ngx integration is not configured for this organization.',
                    'code': 'paperless_not_configured',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        cache_key = _get_options_cache_key(str(org.id), resource, query)
        if not force_refresh:
            cached = cache.get(cache_key)
            if cached is not None:
                return Response(cached, status=status.HTTP_200_OK)

        client = PaperlessClient(conn.base_url, conn.api_token)
        try:
            payload: dict = {
                'default_tag_ids': list(conn.default_tag_ids or []),
                'base_url': conn.base_url,
            }
            if resource in ('all', 'correspondents'):
                payload['correspondents'] = client.list_taxonomy('correspondents', query=query)
            if resource in ('all', 'document_types'):
                payload['document_types'] = client.list_taxonomy('document_types', query=query)
            if resource in ('all', 'tags'):
                payload['tags'] = client.list_taxonomy('tags', query=query)
        except PaperlessError as exc:
            return Response(
                {
                    'detail': sanitize_error_message(str(exc), conn.api_token),
                    'code': 'paperless_upstream_error',
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )

        try:
            cache.set(cache_key, payload, timeout=OPTIONS_CACHE_TTL_SECONDS)
        except Exception as exc:
            logger.warning("Failed to cache Paperless options for org %s: %s", org.id, exc)

        return Response(payload, status=status.HTTP_200_OK)


@extend_schema(tags=['integrations'])
class ExternalSignaturePaperlessArchiveView(APIView):
    """
    Triggers or inspects Paperless-ngx archiving for an accepted external signature submission.
    Inherits global DEFAULT_PERMISSION_CLASSES (APIKeyTierPermission, OAuth2ScopePermission).
    """

    def _get_authorized_submission(self, request, submission_id: str) -> ExternalSignatureSubmission | None:
        submission = (
            ExternalSignatureSubmission.objects.select_related('share_link__document', 'document', 'organization')
            .filter(id=submission_id)
            .first()
        )
        if not submission or not _can_user_manage_external_submission(request.user, submission):
            return None
        return submission

    def get(self, request, submission_id: str, *args, **kwargs):
        submission = self._get_authorized_submission(request, submission_id)
        if not submission:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

        should_sync = (request.query_params.get('sync') or '').strip().lower() in ('1', 'true', 'yes')
        if should_sync:
            recover_stale_in_flight_jobs(str(submission.id))

        latest_job = (
            PaperlessArchiveJob.objects.filter(submission=submission)
            .order_by('-created_at')
            .first()
        )
        if not latest_job:
            return Response(None, status=status.HTTP_204_NO_CONTENT)

        if should_sync and latest_job.status == PaperlessArchiveJob.Status.PROCESSING and latest_job.paperless_task_id:
            try:
                synced_job, _ = sync_paperless_job_status(str(latest_job.id), short_timeout=True)
                if synced_job is not None:
                    latest_job = synced_job
            except PaperlessError as exc:
                logger.info("On-demand Paperless status sync failed for job %s: %s", latest_job.id, exc)

        conn = PaperlessConnection.objects.filter(organization_id=submission.organization_id).first()
        serializer = PaperlessArchiveJobSerializer(
            latest_job,
            context={'paperless_base_url': conn.base_url if conn else ''},
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, submission_id: str, *args, **kwargs):
        submission = self._get_authorized_submission(request, submission_id)
        if not submission:
            return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

        req_serializer = PaperlessArchiveRequestSerializer(data=request.data)
        req_serializer.is_valid(raise_exception=True)
        validated = req_serializer.validated_data

        conn = PaperlessConnection.objects.filter(organization_id=submission.organization_id).first()
        if not conn or not conn.is_configured:
            return Response(
                {
                    'detail': 'Paperless-ngx integration is not configured for this organization.',
                    'code': 'paperless_not_configured',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        document_date = validated.get('document_date')
        metadata_snapshot = {
            'title': validated.get('title', ''),
            'document_date': document_date.isoformat() if document_date else None,
            'correspondent_id': validated.get('correspondent_id'),
            'document_type_id': validated.get('document_type_id'),
            'tag_ids': list(validated.get('tag_ids') or []),
        }

        try:
            with transaction.atomic():
                locked_sub = (
                    ExternalSignatureSubmission.objects.select_for_update(of=('self',))
                    .filter(id=submission.id)
                    .first()
                )
                if not locked_sub:
                    return Response({'detail': 'Submission not found.'}, status=status.HTTP_404_NOT_FOUND)

                if locked_sub.status != ExternalSignatureSubmission.Status.ACCEPTED:
                    return Response(
                        {
                            'detail': 'Only accepted external signature submissions can be archived to Paperless-ngx.',
                            'code': 'submission_not_accepted',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                recover_stale_in_flight_jobs(str(locked_sub.id))

                existing_active = (
                    PaperlessArchiveJob.objects.filter(
                        submission=locked_sub,
                        status__in=PaperlessArchiveJob.ACTIVE_OR_ARCHIVED_STATUSES,
                    ).first()
                )
                if existing_active:
                    return Response(
                        {
                            'detail': 'This submission is already archived or currently being archived to Paperless-ngx.',
                            'code': 'already_archived_or_in_progress',
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                job = PaperlessArchiveJob.objects.create(
                    organization_id=locked_sub.organization_id,
                    submission=locked_sub,
                    triggered_by=request.user,
                    status=PaperlessArchiveJob.Status.QUEUED,
                    source_sha256=locked_sub.sha256_hash or '',
                    metadata_snapshot=metadata_snapshot,
                )
        except IntegrityError:
            return Response(
                {
                    'detail': 'This submission is already archived or currently being archived to Paperless-ngx.',
                    'code': 'already_archived_or_in_progress',
                },
                status=status.HTTP_409_CONFLICT,
            )

        try:
            archive_submission_to_paperless_task.delay(str(job.id))
        except Exception as exc:
            logger.error("Failed to enqueue Paperless archive task for job %s: %s", job.id, exc)
            try:
                PaperlessArchiveJob.objects.filter(id=job.id, status=PaperlessArchiveJob.Status.QUEUED).update(
                    status=PaperlessArchiveJob.Status.FAILED,
                    error_message="Archive queue is temporarily unavailable. Please try again later.",
                )
            except Exception as cleanup_exc:
                logger.warning("Failed to mark Paperless job %s failed after enqueue error: %s", job.id, cleanup_exc)
            return Response(
                {
                    'detail': 'Archive queue is temporarily unavailable. Please try again later.',
                    'code': 'paperless_queue_unavailable',
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        serializer = PaperlessArchiveJobSerializer(
            job,
            context={'paperless_base_url': conn.base_url},
        )
        return Response(serializer.data, status=status.HTTP_202_ACCEPTED)


@extend_schema(tags=['integrations'])
class DocumentPaperlessArchiveView(APIView):
    """
    Triggers or inspects Paperless-ngx archiving for the active primary version
    (or an explicitly specified version_id) of a managed Document.
    Covers countersigned final versions uploaded as new versions and collected
    File Request documents.
    Inherits global DEFAULT_PERMISSION_CLASSES (APIKeyTierPermission, OAuth2ScopePermission).
    """

    def _get_authorized_document(self, request, document_id: str) -> Document | None:
        document = (
            Document.objects.active()
            .select_related('organization')
            .filter(id=document_id)
            .first()
        )
        if not document or not can_user_modify_document(request.user, document):
            return None
        return document

    def _resolve_target_version(self, document: Document, version_id: str | None) -> DocumentVersion | None:
        if version_id:
            return document.versions.filter(id=version_id).first()
        return document.versions.filter(is_primary=True).first()

    def get(self, request, document_id: str, *args, **kwargs):
        document = self._get_authorized_document(request, document_id)
        if not document:
            return Response({'detail': 'Document not found.'}, status=status.HTTP_404_NOT_FOUND)

        version_id = (request.query_params.get('version_id') or '').strip() or None
        version = self._resolve_target_version(document, version_id)
        if not version:
            return Response({'detail': 'Document version not found.'}, status=status.HTTP_404_NOT_FOUND)

        should_sync = (request.query_params.get('sync') or '').strip().lower() in ('1', 'true', 'yes')
        if should_sync:
            recover_stale_in_flight_jobs(document_version_id=str(version.id))

        latest_job = (
            PaperlessArchiveJob.objects.filter(document_version=version)
            .order_by('-created_at')
            .first()
        )
        if not latest_job:
            return Response(None, status=status.HTTP_204_NO_CONTENT)

        if should_sync and latest_job.status == PaperlessArchiveJob.Status.PROCESSING and latest_job.paperless_task_id:
            try:
                synced_job, _ = sync_paperless_job_status(str(latest_job.id), short_timeout=True)
                if synced_job is not None:
                    latest_job = synced_job
            except PaperlessError as exc:
                logger.info("On-demand Paperless status sync failed for job %s: %s", latest_job.id, exc)

        conn = PaperlessConnection.objects.filter(organization_id=document.organization_id).first()
        serializer = PaperlessArchiveJobSerializer(
            latest_job,
            context={'paperless_base_url': conn.base_url if conn else ''},
        )
        return Response(serializer.data, status=status.HTTP_200_OK)

    def post(self, request, document_id: str, *args, **kwargs):
        document = self._get_authorized_document(request, document_id)
        if not document:
            return Response({'detail': 'Document not found.'}, status=status.HTTP_404_NOT_FOUND)

        req_serializer = PaperlessArchiveRequestSerializer(data=request.data)
        req_serializer.is_valid(raise_exception=True)
        validated = req_serializer.validated_data

        conn = PaperlessConnection.objects.filter(organization_id=document.organization_id).first()
        if not conn or not conn.is_configured:
            return Response(
                {
                    'detail': 'Paperless-ngx integration is not configured for this organization.',
                    'code': 'paperless_not_configured',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_version_id = request.data.get('version_id')
        version_id = str(raw_version_id).strip() if raw_version_id else None
        version = self._resolve_target_version(document, version_id)
        if not version:
            return Response({'detail': 'Document version not found.'}, status=status.HTTP_404_NOT_FOUND)

        document_date = validated.get('document_date')
        metadata_snapshot = {
            'title': validated.get('title', ''),
            'document_date': document_date.isoformat() if document_date else None,
            'correspondent_id': validated.get('correspondent_id'),
            'document_type_id': validated.get('document_type_id'),
            'tag_ids': list(validated.get('tag_ids') or []),
        }

        try:
            with transaction.atomic():
                locked_ver = (
                    DocumentVersion.objects.select_for_update(of=('self',))
                    .select_related('document')
                    .filter(id=version.id, document_id=document.id)
                    .first()
                )
                if not locked_ver or locked_ver.document.deleted_at is not None:
                    return Response({'detail': 'Document version not found.'}, status=status.HTTP_404_NOT_FOUND)

                locked_doc = locked_ver.document
                if locked_doc.status != 'ready':
                    return Response(
                        {
                            'detail': 'Document is not ready for archiving yet.',
                            'code': 'document_not_ready',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                storage_key = (locked_ver.original_storage_key or locked_ver.storage_key or '').strip()
                if not storage_key:
                    return Response(
                        {
                            'detail': 'Original file is not available for this document version.',
                            'code': 'document_file_unavailable',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if has_unresolved_security_threat(locked_doc, locked_ver):
                    return Response(
                        {
                            'detail': 'Archiving is blocked due to an unresolved security threat on this document.',
                            'code': 'document_blocked_security_scan',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if not is_paperless_supported_document_version(locked_doc, locked_ver):
                    return Response(
                        {
                            'detail': 'This file type is not supported for Paperless-ngx archiving.',
                            'code': 'unsupported_file_type',
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                recover_stale_in_flight_jobs(document_version_id=str(locked_ver.id))

                existing_active = (
                    PaperlessArchiveJob.objects.filter(
                        document_version=locked_ver,
                        status__in=PaperlessArchiveJob.ACTIVE_OR_ARCHIVED_STATUSES,
                    ).first()
                )
                if existing_active:
                    return Response(
                        {
                            'detail': 'This document version is already archived or currently being archived to Paperless-ngx.',
                            'code': 'already_archived_or_in_progress',
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                job = PaperlessArchiveJob.objects.create(
                    organization_id=locked_doc.organization_id,
                    document_version=locked_ver,
                    triggered_by=request.user,
                    status=PaperlessArchiveJob.Status.QUEUED,
                    metadata_snapshot=metadata_snapshot,
                )
        except IntegrityError:
            return Response(
                {
                    'detail': 'This document version is already archived or currently being archived to Paperless-ngx.',
                    'code': 'already_archived_or_in_progress',
                },
                status=status.HTTP_409_CONFLICT,
            )

        try:
            archive_submission_to_paperless_task.delay(str(job.id))
        except Exception as exc:
            logger.error("Failed to enqueue Paperless archive task for document job %s: %s", job.id, exc)
            try:
                PaperlessArchiveJob.objects.filter(id=job.id, status=PaperlessArchiveJob.Status.QUEUED).update(
                    status=PaperlessArchiveJob.Status.FAILED,
                    error_message="Archive queue is temporarily unavailable. Please try again later.",
                )
            except Exception as cleanup_exc:
                logger.warning("Failed to mark Paperless job %s failed after enqueue error: %s", job.id, cleanup_exc)
            return Response(
                {
                    'detail': 'Archive queue is temporarily unavailable. Please try again later.',
                    'code': 'paperless_queue_unavailable',
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        serializer = PaperlessArchiveJobSerializer(
            job,
            context={'paperless_base_url': conn.base_url},
        )
        return Response(serializer.data, status=status.HTTP_202_ACCEPTED)
