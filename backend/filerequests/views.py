import logging

from geoip2.errors import AddressNotFoundError
from django.conf import settings
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import permissions, status, viewsets
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import serializers
from rest_framework.decorators import action
from drf_spectacular.utils import extend_schema

from backend.utils import get_client_ip
from core.email_utils import (
    SendInvitationEmailSerializer,
    check_and_reserve_daily_email_quota,
    get_archive_bcc_address,
    is_email_delivery_configured,
    rollback_daily_email_quota,
)
from core.pagination import StandardResultsSetPagination
from core.services import get_dynamic_setting
from documents.models import Folder
from documents.services import (
    QuotaExceededError,
    check_user_quota_on_upload,
    create_document_from_upload,
    _get_unique_document_name,
    generate_storage_key,
    validate_storage_key,
    ensure_storage_key_not_claimed,
    safe_delete_storage_file,
)

from documents.fileserver import fileserver_client
from documents.malware_scan import (
    MalwareDetectedError,
    MalwareScannerUnavailableError,
    scan_storage_key_or_raise,
)
from cloudfiles.models import CloudConnection
from automations.tasks import dispatch_automation_event_task
from .models import FileRequest, SecurityThreatEvent, UploadedFile, UploadExportJob
from .serializers import (
    FileRequestSerializer,
    FileRequestDetailSerializer,
    PublicFileRequestSerializer,
    FileRequestUploadFinalizeSerializer,
    UploadExportJobSerializer,
    ExportRequestSerializer,
    build_custom_field_snapshot,
    validate_custom_field_values,
)
from .tasks import (
    dispatch_file_request_invitation_emails_task,
    export_upload_to_cloud_task,
)

logger = logging.getLogger(__name__)


def _normalize_allowed_extension(value):
    normalized = str(value or "").strip().lower()
    if not normalized:
        return None
    if not normalized.startswith('.'):
        normalized = f'.{normalized}'
    return normalized


def _validate_allowed_file_types(file_request, file_name):
    if not file_request.allowed_file_types:
        return None

    allowed = {
        normalized for normalized in
        (_normalize_allowed_extension(item) for item in file_request.allowed_file_types)
        if normalized
    }
    if not allowed:
        return None

    normalized_file_name = str(file_name or "").strip().lower()
    if any(normalized_file_name.endswith(allowed_extension) for allowed_extension in allowed):
        return None

    allowed_text = ", ".join(sorted(allowed))
    return (
        f"File type not allowed. Allowed file types: {allowed_text}. "
        "Matching is case-insensitive and accepts values with or without a leading dot."
    )


def _get_visitor_context(request):
    location_data = {}
    visitor_ip = get_client_ip(request)

    if visitor_ip and settings.GEOIP:
        try:
            location_data = settings.GEOIP.city(visitor_ip)
        except AddressNotFoundError:
            pass
        except Exception as e:
            logger.error("GeoIP2 lookup failed for file request upload: %s", e)

    return {
        'visitor_ip': visitor_ip or None,
        'visitor_country': location_data.get('country_name') or None,
        'visitor_city': location_data.get('city') or None,
        'visitor_latitude': location_data.get('latitude'),
        'visitor_longitude': location_data.get('longitude'),
    }


@extend_schema(tags=['filerequests'])
class FileRequestViewSet(viewsets.ModelViewSet):
    """
    API endpoint for managing File Requests.
    """
    serializer_class = FileRequestSerializer
    pagination_class = StandardResultsSetPagination
    throttle_scope = None

    def get_serializer_class(self):
        if self.action == 'retrieve':
            return FileRequestDetailSerializer
        return FileRequestSerializer

    def get_queryset(self):
        """
        This view should return a list of all the file requests
        for the currently authenticated user.
        """
        queryset = FileRequest.objects.filter(
            created_by=self.request.user
        ).select_related('folder').annotate(
            uploaded_files_count=Count('uploaded_files')
        ).order_by('-created_at')
        if self.action == 'retrieve':
            queryset = queryset.prefetch_related('uploaded_files', 'uploaded_files__document__folder')
        return queryset

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    @extend_schema(
        methods=['GET'],
        responses={200: UploadExportJobSerializer(many=True)}
    )
    @extend_schema(
        methods=['POST'],
        request=ExportRequestSerializer,
        responses={201: UploadExportJobSerializer(many=True), 400: dict, 404: dict}
    )
    @action(detail=True, methods=['get', 'post'], url_path='exports')
    def handle_exports(self, request, pk=None):
        file_request = self.get_object()
        if request.method == 'GET':
            jobs = UploadExportJob.objects.filter(
                uploaded_file__file_request=file_request
            ).select_related('uploaded_file__document', 'connection')
            serializer = UploadExportJobSerializer(jobs, many=True)
            return Response(serializer.data, status=status.HTTP_200_OK)

        elif request.method == 'POST':
            serializer = ExportRequestSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)

            connection_id = serializer.validated_data['connection_id']
            uploaded_file_ids = serializer.validated_data['uploaded_file_ids']
            unique_file_ids = list(set(uploaded_file_ids))
            destination_folder_id = serializer.validated_data['destination_folder_id']

            try:
                connection = CloudConnection.objects.get(id=connection_id, user=request.user)
            except CloudConnection.DoesNotExist:
                return Response({"connection_id": ["Cloud connection not found."]}, status=status.HTTP_400_BAD_REQUEST)

            uploaded_files = UploadedFile.objects.filter(
                file_request=file_request,
                id__in=unique_file_ids
            ).select_related('document')

            if len(uploaded_files) != len(unique_file_ids):
                return Response({"uploaded_file_ids": ["Some uploaded file IDs are invalid or do not belong to this request."]}, status=status.HTTP_400_BAD_REQUEST)

            not_ready_files = [uf for uf in uploaded_files if not uf.document or uf.document.status != 'ready']
            if not_ready_files:
                return Response(
                    {"detail": "One or more selected files are still being processed or scanned. Please wait until they are ready."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            created_jobs = []
            with transaction.atomic():
                for uploaded_file in uploaded_files:
                    job = UploadExportJob.objects.create(
                        uploaded_file=uploaded_file,
                        connection=connection,
                        destination_folder_id=destination_folder_id,
                        status=UploadExportJob.Status.QUEUED
                    )
                    created_jobs.append(job)

            for job in created_jobs:
                export_upload_to_cloud_task.delay(job.id)

            response_serializer = UploadExportJobSerializer(created_jobs, many=True)
            return Response(response_serializer.data, status=status.HTTP_201_CREATED)

    @extend_schema(
        request=SendInvitationEmailSerializer,
        responses={202: dict, 400: dict, 403: dict, 429: dict, 503: dict},
    )
    @action(
        detail=True,
        methods=['post'],
        url_path='send-email',
        throttle_scope='send_invitation_email',
    )
    def send_email(self, request, pk=None):
        """
        Queues direct email invitations for a FileRequest to one or more recipients.
        """
        if not get_dynamic_setting('ENABLE_DIRECT_EMAIL_SHARING'):
            return Response(
                {
                    'detail': _("Direct email sharing has been disabled by an administrator."),
                    'code': 'direct_email_sharing_disabled',
                },
                status=status.HTTP_403_FORBIDDEN,
            )

        if not is_email_delivery_configured():
            return Response(
                {
                    'detail': _("Email delivery is not configured on this server."),
                    'code': 'email_not_configured',
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        file_request = self.get_object()

        if not file_request.is_active:
            return Response(
                {'detail': _("Inactive file requests cannot be sent via email."), 'code': 'file_request_inactive'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if file_request.expires_at and file_request.expires_at <= timezone.now():
            return Response(
                {'detail': _("Expired file requests cannot be sent via email."), 'code': 'file_request_expired'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not file_request.folder or file_request.folder.deleted_at is not None:
            return Response(
                {'detail': _("Cannot send an invitation for a file request whose folder was deleted."), 'code': 'folder_deleted'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = SendInvitationEmailSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        recipients = serializer.validated_data['recipients']
        subject = serializer.validated_data.get('subject', '')
        message = serializer.validated_data.get('message', '')
        language = serializer.validated_data.get('language') or getattr(request.user, 'language', '') or 'en'
        send_copy_to_sender = serializer.validated_data.get('send_copy_to_sender', False)

        allowed, used, daily_quota, reservation_key = check_and_reserve_daily_email_quota(
            str(request.user.id), len(recipients)
        )
        if not allowed:
            return Response(
                {
                    'detail': _("Daily email recipient quota exceeded (%(used)d/%(quota)d used).") % {
                        'used': used,
                        'quota': daily_quota,
                    },
                    'code': 'daily_email_quota_exceeded',
                },
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        try:
            dispatch_file_request_invitation_emails_task.delay(
                file_request_id=str(file_request.id),
                sender_id=str(request.user.id),
                recipients=recipients,
                subject=subject,
                message=message,
                language=language,
                send_copy_to_sender=send_copy_to_sender,
            )
        except Exception as exc:
            rollback_daily_email_quota(reservation_key, len(recipients))
            logger.error("Failed to enqueue file request invitation email task for %s: %s", file_request.id, exc)
            return Response(
                {
                    'detail': _("Email queue is temporarily unavailable. Please try again later."),
                    'code': 'email_queue_unavailable',
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        logger.info(
            "Direct email invitation queued: user_id=%s org_id=%s target_type=file_request target_id=%s recipient_count=%d send_copy_to_sender=%s archive_bcc_enabled=%s language=%s",
            request.user.id,
            request.user.organization_id,
            file_request.id,
            len(recipients),
            send_copy_to_sender,
            bool(get_archive_bcc_address()),
            language,
        )

        return Response(
            {
                'queued_recipients': len(recipients),
                'send_copy_to_sender': send_copy_to_sender,
            },
            status=status.HTTP_202_ACCEPTED,
        )


def _validate_file_request_target_folder(file_request):
    """
    Validates that a file request's target folder is active and satisfies the
    target-folder allowlist (org root or a personal folder owned by the request creator).
    Returns a 400 Response on failure, or None when valid.
    """
    folder = file_request.folder
    if not folder or folder.deleted_at is not None:
        return Response(
            {"detail": "Target folder has been moved to trash."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    owner = file_request.created_by
    is_allowed_root = (
        folder.folder_type == Folder.FOLDER_TYPE_ROOT
        and folder.organization_id == owner.organization_id
    )
    is_allowed_personal = (
        folder.folder_type == Folder.FOLDER_TYPE_PERSONAL
        and folder.organization_id == owner.organization_id
        and folder.created_by_id == owner.id
    )
    if not (is_allowed_root or is_allowed_personal):
        return Response(
            {"detail": "Target folder is not available for file requests."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return None


@extend_schema(tags=['filerequests'])
class PublicFileRequestView(APIView):
    """
    Provides public details about a file request link.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: PublicFileRequestSerializer, 400: dict, 404: dict},
    )
    def get(self, request, slug, *args, **kwargs):
        try:
            file_request = FileRequest.objects.select_related('created_by', 'folder').get(slug=slug, is_active=True)
        except FileRequest.DoesNotExist:
            return Response({"detail": "File request not found or has been disabled."}, status=status.HTTP_404_NOT_FOUND)

        if file_request.expires_at and file_request.expires_at < timezone.now():
            return Response({"detail": "This file request has expired."}, status=status.HTTP_400_BAD_REQUEST)

        folder_error = _validate_file_request_target_folder(file_request)
        if folder_error is not None:
            return folder_error

        serializer = PublicFileRequestSerializer(file_request)
        return Response(serializer.data, status=status.HTTP_200_OK)


@extend_schema(tags=['filerequests'])
class FileRequestUploadRequestView(APIView):
    """
    Handles the first step of a public upload: requesting a pre-signed URL.
    """
    permission_classes = [permissions.AllowAny]

    class FileRequestUploadRequestSerializer(serializers.Serializer):
        file_name = serializers.CharField()
        file_size = serializers.IntegerField(min_value=1)

    class FileRequestUploadResponseSerializer(serializers.Serializer):
        upload_url = serializers.CharField()
        storage_key = serializers.CharField()
        unique_name = serializers.CharField()

    @extend_schema(
        request=FileRequestUploadRequestSerializer,
        responses={200: FileRequestUploadResponseSerializer, 400: dict, 404: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            file_request = FileRequest.objects.select_related('folder', 'created_by').get(slug=slug, is_active=True)
        except FileRequest.DoesNotExist:
            return Response({"detail": "File request not found or has been disabled."}, status=status.HTTP_404_NOT_FOUND)

        if file_request.expires_at and file_request.expires_at < timezone.now():
            return Response({"detail": "This file request has expired."}, status=status.HTTP_400_BAD_REQUEST)

        folder_error = _validate_file_request_target_folder(file_request)
        if folder_error is not None:
            return folder_error

        serializer = self.FileRequestUploadRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        file_name = serializer.validated_data['file_name']
        file_size = serializer.validated_data['file_size']

        # Validate against link constraints
        if file_request.max_file_size and file_size > file_request.max_file_size:
            return Response({"detail": "File size exceeds the maximum allowed for this link."}, status=status.HTTP_400_BAD_REQUEST)
        file_type_error = _validate_allowed_file_types(file_request=file_request, file_name=file_name)
        if file_type_error:
            return Response({"detail": file_type_error}, status=status.HTTP_400_BAD_REQUEST)

        # Validate against owner's quota
        try:
            check_user_quota_on_upload(user=file_request.created_by, new_file_size=file_size)
        except QuotaExceededError as e:
            # We return a generic error to avoid leaking information.
            return Response({'detail': "Upload failed due to a server-side storage limit."}, status=status.HTTP_400_BAD_REQUEST)

        unique_name = _get_unique_document_name(
            requesting_user=file_request.created_by,
            folder=file_request.folder,
            original_name=file_name
        )
        storage_key = generate_storage_key(file_request.created_by.organization.id, unique_name)

        try:
            upload_url = fileserver_client.generate_upload_url(
                storage_key,
                is_internal=False,
                max_size_bytes=file_size,
            )
        except APIException as e:
            logger.error(f"Failed to get upload URL from file server for file request {slug}: {e}")
            return Response({"detail": str(e.detail)}, status=e.status_code)

        return Response({
            'upload_url': upload_url,
            'storage_key': storage_key,
            'unique_name': unique_name,
        }, status=status.HTTP_200_OK)


@extend_schema(tags=['filerequests'])
class FileRequestUploadFinalizeView(APIView):
    """
    Finalizes a document upload made via a file request link.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=FileRequestUploadFinalizeSerializer,
        responses={202: dict, 400: dict, 404: dict, 500: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            file_request = FileRequest.objects.select_related('folder', 'created_by').get(slug=slug, is_active=True)
        except FileRequest.DoesNotExist:
            return Response({"detail": "File request not found or has been disabled."}, status=status.HTTP_404_NOT_FOUND)

        if file_request.expires_at and file_request.expires_at < timezone.now():
            return Response({"detail": "This file request has expired."}, status=status.HTTP_400_BAD_REQUEST)

        folder_error = _validate_file_request_target_folder(file_request)
        if folder_error is not None:
            return folder_error

        serializer = FileRequestUploadFinalizeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
        validated_data = serializer.validated_data
        try:
            validated_data['storage_key'] = validate_storage_key(
                validated_data['storage_key'], file_request.created_by.organization.id
            )
            ensure_storage_key_not_claimed(
                validated_data['storage_key'], file_request.created_by.organization.id
            )
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)

        def _cleanup_orphaned_upload(reason: str) -> None:
            try:
                safe_delete_storage_file(
                    validated_data['storage_key'],
                    file_request.created_by.organization.id,
                )
            except Exception as cleanup_error:
                logger.warning(
                    "Failed to clean up rejected upload for file request %s (reason=%s): %s",
                    file_request.slug,
                    reason,
                    type(cleanup_error).__name__,
                )

        try:
            custom_field_values = validate_custom_field_values(

                file_request.custom_fields,
                validated_data.get('custom_field_values') or {},
            )
            custom_field_snapshot = build_custom_field_snapshot(
                file_request.custom_fields,
                custom_field_values,
            )
        except serializers.ValidationError as e:
            _cleanup_orphaned_upload('invalid_custom_fields')
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)

        file_type_error = _validate_allowed_file_types(
            file_request=file_request,
            file_name=validated_data['unique_name'],
        )
        if file_type_error:
            _cleanup_orphaned_upload('disallowed_file_type')
            return Response({"detail": file_type_error}, status=status.HTTP_400_BAD_REQUEST)

        try:
            file_info = fileserver_client.get_file_info(validated_data['storage_key'])
        except APIException as e:
            logger.error(f"Failed to check file info for key {validated_data['storage_key']}: {e}")
            return Response(
                {"detail": "Failed to verify file on storage server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        if not file_info or not file_info.get('exists') or file_info.get('size', 0) <= 0:
            if file_info and file_info.get('exists'):
                _cleanup_orphaned_upload('empty_file')
            return Response(
                {"detail": "Uploaded file not found on storage server."},
                status=status.HTTP_400_BAD_REQUEST
            )

        actual_file_size = file_info['size']

        visitor_context = _get_visitor_context(request)
        security_event_payload = {
            'organization_id': str(file_request.created_by.organization_id),
            'owner_user_id': str(file_request.created_by_id),
            'file_request_id': str(file_request.id),
            'file_request_slug': file_request.slug,
            'folder_id': str(file_request.folder_id),
            'uploaded_by_name': validated_data['uploader_name'],
            'uploaded_by_email': validated_data['uploader_email'],
            'uploaded_file_name': validated_data['unique_name'],
            'uploaded_file_size': actual_file_size,
            'event_datetime': timezone.now().isoformat(),
            **visitor_context,
        }

        # Validate against link constraints and owner quota on finalize
        if file_request.max_file_size and actual_file_size > file_request.max_file_size:
            _cleanup_orphaned_upload('max_file_size_exceeded')
            return Response(
                {"detail": "File size exceeds the maximum allowed for this link."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            check_user_quota_on_upload(
                user=file_request.created_by,
                new_file_size=actual_file_size
            )
        except QuotaExceededError:
            _cleanup_orphaned_upload('quota_exceeded')
            return Response(
                {'detail': "Upload failed due to a server-side storage limit."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            scan_storage_key_or_raise(validated_data['storage_key'])
            with transaction.atomic():
                document = create_document_from_upload(
                    requesting_user=file_request.created_by,
                    folder=file_request.folder,
                    storage_key=validated_data['storage_key'],
                    unique_name=validated_data['unique_name'],
                    file_size=actual_file_size,
                    content_type=validated_data['content_type'],
                )
                # Store uploader info in the document's metadata
                document.metadata = {
                    'uploader_info': {
                        'name': validated_data['uploader_name'],
                        'email': validated_data['uploader_email'],
                    },
                    'file_request_fields': custom_field_snapshot,
                }
                document.save(update_fields=['metadata'])
                # Create the link record
                UploadedFile.objects.create(
                    file_request=file_request,
                    document=document,
                    uploader_name=validated_data['uploader_name'],
                    uploader_email=validated_data['uploader_email'],
                    submitted_fields=custom_field_snapshot,
                )
                payload = {
                    'organization_id': str(file_request.created_by.organization_id),
                    'owner_user_id': str(file_request.created_by_id),
                    'file_request_id': str(file_request.id),
                    'file_request_slug': file_request.slug,
                    'folder_id': str(file_request.folder_id),
                    'document_id': str(document.id),
                    'uploaded_by_name': validated_data['uploader_name'],
                    'uploaded_by_email': validated_data['uploader_email'],
                    'uploaded_file_name': document.name,
                    'uploaded_file_size': actual_file_size,
                    'custom_field_values': custom_field_values,
                    'event_datetime': timezone.now().isoformat(),
                    **visitor_context,
                }
                transaction.on_commit(
                    lambda: dispatch_automation_event_task.delay('file_request_uploaded', payload)
                )
        except MalwareDetectedError as e:
            threat_event = SecurityThreatEvent.objects.create(
                organization=file_request.created_by.organization,
                owner_user=file_request.created_by,
                file_request=file_request,
                event_type=SecurityThreatEvent.EventType.MALWARE_DETECTED,
                severity=SecurityThreatEvent.Severity.HIGH,
                storage_key=validated_data['storage_key'],
                file_name=validated_data['unique_name'],
                file_size=actual_file_size,
                content_type=validated_data['content_type'],
                uploader_name=validated_data['uploader_name'],
                uploader_email=validated_data['uploader_email'],
                scanner_message=str(e),
            )
            try:
                deleted = safe_delete_storage_file(validated_data['storage_key'], file_request.created_by.organization.id)
                if deleted:
                    threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.DELETED
                    threat_event.storage_cleanup_at = timezone.now()
                else:
                    threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.FAILED
                    threat_event.storage_cleanup_error = "File deletion skipped: key is referenced by another document."
                threat_event.save(update_fields=['storage_cleanup_status', 'storage_cleanup_at', 'storage_cleanup_error'])
            except Exception as cleanup_error:
                logger.error(
                    "Failed to delete malicious uploaded object for file request %s storage_key=%s: %s",
                    file_request.slug,
                    validated_data['storage_key'],
                    cleanup_error,
                )
                threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.FAILED
                threat_event.storage_cleanup_error = str(cleanup_error)
                threat_event.save(update_fields=['storage_cleanup_status', 'storage_cleanup_error'])
            malware_payload = {
                **security_event_payload,
                'threat_event_id': str(threat_event.id),
                'scan_error': str(e),
            }
            dispatch_automation_event_task.delay('file_request_malware_detected', malware_payload)
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except MalwareScannerUnavailableError as e:
            threat_event = SecurityThreatEvent.objects.create(
                organization=file_request.created_by.organization,
                owner_user=file_request.created_by,
                file_request=file_request,
                event_type=SecurityThreatEvent.EventType.SCAN_FAILED,
                severity=SecurityThreatEvent.Severity.MEDIUM,
                storage_key=validated_data['storage_key'],
                file_name=validated_data['unique_name'],
                file_size=actual_file_size,
                content_type=validated_data['content_type'],
                uploader_name=validated_data['uploader_name'],
                uploader_email=validated_data['uploader_email'],
                scanner_message=str(e),
            )
            try:
                deleted = safe_delete_storage_file(validated_data['storage_key'], file_request.created_by.organization.id)
                if deleted:
                    threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.DELETED
                    threat_event.storage_cleanup_at = timezone.now()
                else:
                    threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.FAILED
                    threat_event.storage_cleanup_error = "File deletion skipped: key is referenced by another document."
                threat_event.save(update_fields=['storage_cleanup_status', 'storage_cleanup_at', 'storage_cleanup_error'])
            except Exception as cleanup_error:
                logger.error(
                    "Failed to delete unscanned uploaded object for file request %s storage_key=%s: %s",
                    file_request.slug,
                    validated_data['storage_key'],
                    cleanup_error,
                )
                threat_event.storage_cleanup_status = SecurityThreatEvent.StorageCleanupStatus.FAILED
                threat_event.storage_cleanup_error = str(cleanup_error)
                threat_event.save(update_fields=['storage_cleanup_status', 'storage_cleanup_error'])
            scanner_failed_payload = {
                **security_event_payload,
                'threat_event_id': str(threat_event.id),
                'scan_error': str(e),
            }
            dispatch_automation_event_task.delay('file_request_scan_failed', scanner_failed_payload)
            return Response({"detail": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except Exception as e:
            logger.error(f"Failed to finalize document upload for file request {slug}: {e}")
            _cleanup_orphaned_upload('finalize_error')
            return Response(
                {"detail": f"Failed to finalize document processing: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return Response({"detail": "Upload successful."}, status=status.HTTP_202_ACCEPTED)
