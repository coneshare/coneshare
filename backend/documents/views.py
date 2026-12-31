import logging
import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urljoin

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Prefetch, Sum, Value, CharField, BigIntegerField, F, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import permissions, serializers, status, viewsets, throttling
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, OpenApiResponse, OpenApiParameter

from core.pagination import StandardResultsSetPagination


from .models import (
    Document,
    Folder,
    DocumentVersion,
    resolve_version_filename,
    sanitize_filename,
)
from .serializers import (DocumentDetailSerializer, DocumentSerializer,
                          EnsureFolderPathsSerializer, FolderSerializer,
                          DocumentVersionListSerializer,
                          SyncFolderToDataroomsSerializer,
                          TrashItemSerializer, TrashRestoreResponseSerializer)
from .fileserver import fileserver_client
from .services import (
    _get_unique_folder_name,
    _get_unique_document_name,
    QuotaExceededError,
    can_user_modify_document,
    check_user_quota_on_upload,
    create_document_from_upload,
    create_new_document_version,
    delete_document_and_files,
    delete_folder_and_contents,
    get_document_queryset_for_user,
    soft_delete_document,
    soft_delete_folder,
    restore_item,
    empty_trash,
    generate_storage_key,
    copy_document,
    preview_status_for_render_status,
    promote_document_version,
    touch_folder_ancestors,
    validate_storage_key,
    validate_file_content_type_and_extension,
    ensure_storage_key_not_claimed,
    filter_unreferenced_storage_keys,
    is_dataroom_vault_document,
    enforce_dataroom_storage_quota,
)

from .renderers import get_renderer
from .storage_utils import collect_page_deletion_keys
from sharelinks.models import ViewSession
from sharelinks.serializers import DocumentViewSessionSerializer
from sharelinks.services import get_pages_map_for_sessions


logger = logging.getLogger(__name__)


def _get_accessible_list_folder(organization, user, folder_id) -> Folder:
    """
    Resolves a target folder for document/folder listing and search.
    Permits personal folders owned by `user` or the organization's root folder,
    while rejecting other users' folders and system Vault folders with 404.
    """
    return get_object_or_404(
        Folder.objects.active().filter(
            Q(folder_type=Folder.FOLDER_TYPE_PERSONAL, created_by=user)
            | Q(folder_type=Folder.FOLDER_TYPE_ROOT, name='__root__', parent=None),
            organization=organization,
        ),
        id=folder_id,
    )


def _build_user_folder_parent_map(organization, user) -> dict[str, dict]:
    """Loads all active folders created by `user` in `organization` for in-memory tree walks."""
    return {
        str(row['id']): {
            'id': row['id'],
            'name': row['name'],
            'parent_id': row['parent_id'],
        }
        for row in Folder.objects.active().filter(
            organization=organization,
            created_by=user,
        ).values('id', 'name', 'parent_id')
    }


def _collect_subtree_folder_ids(target_folder: Folder, folder_parent_map: dict[str, dict]) -> list[str]:
    """Returns `target_folder.id` and all active descendant folder IDs via BFS on `folder_parent_map`."""
    children_by_parent: dict[str, list[str]] = {}
    for node_id, node in folder_parent_map.items():
        parent_id = node.get('parent_id')
        if parent_id is not None:
            children_by_parent.setdefault(str(parent_id), []).append(node_id)

    root_id = str(target_folder.id)
    visited = {root_id}
    queue = [root_id]
    idx = 0
    while idx < len(queue):
        current_id = queue[idx]
        idx += 1
        for child_id in children_by_parent.get(current_id, ()):
            if child_id not in visited:
                visited.add(child_id)
                queue.append(child_id)
    return queue


def _get_folder_from_path(requesting_user, folder_path: str) -> Folder | None:
    """
    Finds a folder based on a path string for a specific user, starting from
    the organization's invisible root folder. Returns the final Folder instance or
    None if not found.
    """
    organization = requesting_user.organization
    try:
        parent = Folder.objects.active().get(
            organization=organization, name='__root__', parent=None
        )
    except Folder.DoesNotExist:
        logger.error(f"Invisible root folder not found for organization {organization.id}")
        return None

    path = Path(folder_path)
    target_folder = parent
    for part in path.parts:
        try:
            target_folder = Folder.objects.active().get(
                organization=organization,
                name=part,
                parent=parent,
                created_by=requesting_user
            )
            parent = target_folder
        except Folder.DoesNotExist:
            return None
    return target_folder


# def _get_or_create_folders_from_path(requesting_user, folder_path: str) -> Folder:
#     """
#     Recursively finds or creates folders from a path string, starting from the
#     organization's invisible root folder. Returns the final Folder instance.
#     """
#     try:
#         parent = Folder.objects.get_root_for_org(requesting_user.organization)
#     except Folder.DoesNotExist:
#         logger.error(f"Invisible root folder not found for user {requesting_user.id}'s organization")
#         # This is a critical failure, as the root folder should always exist.
#         # We will let this fail hard, which will result in a 500 error.
#         raise

#     path = Path(folder_path)
#     for part in path.parts:
#         folder, _ = Folder.objects.active().get_or_create(
#             organization=requesting_user.organization,
#             name=part,
#             parent=parent,
#             defaults={'created_by': requesting_user}
#         )
#         parent = folder
#     return parent


@extend_schema(tags=['documents'])
class DocumentUploadRequestView(APIView):
    """
    Requests a temporary, secure URL for uploading a document from the file server.
    """

    class DocumentUploadRequestSerializer(serializers.Serializer):
        file_name = serializers.CharField()
        file_size = serializers.IntegerField(min_value=1)
        # Upload path contract: `path` is root-relative (no leading slash),
        # e.g. "foo.txt" or "folder/sub/file.pdf".
        path = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    class DocumentUploadRequestResponseSerializer(serializers.Serializer):
        upload_url = serializers.CharField()
        storage_key = serializers.CharField()
        unique_name = serializers.CharField()

    @extend_schema(
        request=DocumentUploadRequestSerializer,
        responses={200: DocumentUploadRequestResponseSerializer, 400: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = self.DocumentUploadRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data

        try:
            check_user_quota_on_upload(
                user=request.user,
                new_file_size=validated_data['file_size']
            )
        except QuotaExceededError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        file_name = validated_data['file_name']
        relative_path = validated_data.get('path')

        parent_folder = None
        root_folder = Folder.objects.get_root_for_org(request.user.organization)
        if relative_path:
            folder_path, file_name_from_path = os.path.split(relative_path)
            if folder_path:
                parent_folder = _get_folder_from_path(
                    request.user, folder_path
                )
                if parent_folder is None:
                    return Response(
                        {"detail": f"Folder path '{folder_path}' does not exist."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            if file_name_from_path:
                file_name = file_name_from_path
        else:
            parent_folder = root_folder

        # If path contains only a filename (e.g. "foo.txt"), treat it as root upload.
        if parent_folder is None:
            parent_folder = root_folder

        unique_name = _get_unique_document_name(
            requesting_user=request.user,
            folder=parent_folder,
            original_name=file_name
        )

        storage_key = generate_storage_key(request.user.organization.id, unique_name)

        try:
            upload_url = fileserver_client.generate_upload_url(
                storage_key,
                is_internal=False,
                max_size_bytes=validated_data['file_size'],
            )
        except APIException as e:
            logger.error(f"Failed to get upload URL from file server: {e}")
            return Response({"detail": str(e.detail)}, status=e.status_code)

        return Response({
            'upload_url': upload_url,
            'storage_key': storage_key,
            'unique_name': unique_name,
        }, status=status.HTTP_200_OK)


@extend_schema(tags=['documents'])
class DocumentUploadFinalizeView(APIView):
    """
    Finalizes a document upload after the file has been sent to the file server.
    Creates the Document records and triggers processing.
    """

    class DocumentUploadFinalizeSerializer(serializers.Serializer):
        storage_key = serializers.CharField()
        unique_name = serializers.CharField()
        content_type = serializers.CharField(allow_blank=True)
        # Must follow the same root-relative contract used in request step.
        path = serializers.CharField(required=False, allow_blank=True, allow_null=True)

    @extend_schema(
        request=DocumentUploadFinalizeSerializer,
        responses={202: DocumentSerializer, 400: dict, 500: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = self.DocumentUploadFinalizeSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data
        try:
            validated_data['storage_key'] = validate_storage_key(
                validated_data['storage_key'], request.user.organization.id
            )
            ensure_storage_key_not_claimed(
                validated_data['storage_key'], request.user.organization.id
            )
            validate_file_content_type_and_extension(
                validated_data.get('unique_name', ''),
                validated_data.get('storage_key', ''),
                validated_data.get('content_type', '')
            )
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)

        parent_folder = None
        relative_path = validated_data.get('path')
        root_folder = Folder.objects.get_root_for_org(request.user.organization)

        if relative_path:
            folder_path, _ = os.path.split(relative_path.strip('/'))
            if folder_path:
                parent_folder = _get_folder_from_path(request.user, folder_path)
                if parent_folder is None:
                    return Response(
                        {"detail": f"Destination folder path '{folder_path}' does not exist or is unauthorized."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                parent_folder = root_folder
        else:
            parent_folder = root_folder

        try:
            file_info = fileserver_client.get_file_info(validated_data['storage_key'])
        except APIException as e:
            logger.error(f"Failed to check file info for key {validated_data['storage_key']}: {e}")
            return Response(
                {"detail": "Failed to verify file on storage server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        if not file_info or not file_info.get('exists') or file_info.get('size', 0) <= 0:
            return Response(
                {"detail": "Uploaded file not found on storage server."},
                status=status.HTTP_400_BAD_REQUEST
            )

        actual_file_size = file_info['size']

        try:
            check_user_quota_on_upload(request.user, actual_file_size)
        except QuotaExceededError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            document = create_document_from_upload(
                requesting_user=request.user,
                folder=parent_folder,
                storage_key=validated_data['storage_key'],
                unique_name=validated_data['unique_name'],
                file_size=actual_file_size,
                content_type=validated_data['content_type'],
            )
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Failed to finalize document upload: {e}")
            return Response(
                {"detail": f"Failed to finalize document processing: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        document.refresh_from_db()
        doc_serializer = DocumentSerializer(document, context={'request': request})
        return Response(doc_serializer.data, status=status.HTTP_202_ACCEPTED)


@extend_schema(tags=['documents'])
class EnsureFolderPathsView(APIView):
    """
    A view to ensure multiple folder paths exist, creating them if necessary.
    This is designed to be called once before a batch of folder uploads.
    It's atomic, ensuring that if any path fails, the whole transaction is rolled back.
    """

    class EnsureFolderPathsResponseSerializer(serializers.Serializer):
        detail = serializers.CharField()
        path_mappings = serializers.DictField(child=serializers.CharField())

    @extend_schema(
        request=EnsureFolderPathsSerializer,
        responses={201: EnsureFolderPathsResponseSerializer, 400: dict, 403: dict, 500: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = EnsureFolderPathsSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        paths = serializer.validated_data['paths']
        parent_path = serializer.validated_data.get('parent_path')
        requesting_user = request.user
        organization = requesting_user.organization

        # Determine the root folder for the operation. This could be the org's
        # root or a specific subfolder defined by parent_path.
        # TODO: N+1 query problem!
        try:
            if parent_path:
                path = Path(parent_path)
                current_folder = Folder.objects.get_root_for_org(organization)
                for part in path.parts:
                    current_folder = Folder.objects.active().get(
                        organization=organization,
                        name=part,
                        parent=current_folder,
                        created_by=requesting_user
                    )
                root_folder = current_folder
            else:
                root_folder = Folder.objects.get_root_for_org(organization)
        except Folder.DoesNotExist:
            return Response(
                {"detail": f"Parent path '{parent_path}' not found or you do not have permission to access it."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            with transaction.atomic():
                # 1. Determine unique names for all top-level folders relative to the root_folder.
                top_level_dirs = {Path(p).parts[0] for p in paths if Path(p).parts}
                path_mappings = {}
                for original_name in top_level_dirs:
                    unique_name = _get_unique_folder_name(
                        created_by=requesting_user,
                        parent_folder=root_folder,
                        original_name=original_name
                    )
                    path_mappings[original_name] = unique_name

                # 2. Reconstruct all required paths with potentially renamed top-level folders.
                all_required_paths = set()
                for path_str in paths:
                    p = Path(path_str)
                    if not p.parts:
                        continue

                    original_top_level = p.parts[0]
                    renamed_top_level = path_mappings.get(original_top_level, original_top_level)

                    new_path_parts = [renamed_top_level] + list(p.parts[1:])
                    new_p = Path(*new_path_parts)

                    all_required_paths.add(str(new_p))
                    for parent in new_p.parents:
                        if parent != Path('.'):
                            all_required_paths.add(str(parent))

                # 3. Sort paths to ensure parents are processed before children
                sorted_paths = sorted(list(all_required_paths), key=lambda p: p.count(os.sep))

                # Keep track of created/verified folders to avoid redundant lookups
                path_to_folder_map = {'': root_folder}

                any_created = False
                for path_str in sorted_paths:
                    path = Path(path_str)
                    parent_path_str = str(path.parent) if path.parent != Path('.') else ''

                    parent_folder = path_to_folder_map.get(parent_path_str)
                    if not parent_folder:
                        # This should not happen due to sorting, but as a safeguard.
                        return Response(
                            {"detail": f"An error occurred: parent folder for '{path_str}' not found."},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                        )

                    # Permission check on the parent
                    if parent_folder.created_by is not None and parent_folder.created_by != requesting_user:
                        raise PermissionDenied(
                            {"detail": f"You do not have permission to create items in '{parent_path_str}'."},
                            status=status.HTTP_403_FORBIDDEN
                        )

                    folder_name = path.name
                    folder, created = Folder.objects.active().get_or_create(
                        organization=organization,
                        parent=parent_folder,
                        name=folder_name,
                        created_by=requesting_user
                    )
                    if created:
                        any_created = True

                    path_to_folder_map[path_str] = folder

                if any_created and root_folder:
                    touch_folder_ancestors(root_folder)

            return Response(
                {
                    "detail": "Folder structure ensured successfully.",
                    "path_mappings": path_mappings,
                },
                status=status.HTTP_201_CREATED
            )
        except PermissionDenied:
            # Re-raise to let DRF's exception handler create the 403 response.
            # The transaction is automatically rolled back when an exception
            # is raised from within the `atomic` block.
            raise
        except Folder.DoesNotExist:
            logger.error(f"Invisible root folder not found for user {requesting_user.id}'s organization")
            return Response(
                {"detail": "An unexpected error occurred: root folder missing."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )
        except Exception:
            logger.exception("Failed to ensure folder paths exist for paths: %s", paths)
            return Response(
                {"detail": "An unexpected error occurred while creating the folder structure."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


@extend_schema(tags=['documents'])
class DocumentVersionUploadRequestView(APIView):
    """
    Requests a temporary, secure URL for uploading a new document version.
    """

    class DocumentVersionUploadRequestSerializer(serializers.Serializer):
        file_name = serializers.CharField()
        file_size = serializers.IntegerField(min_value=1)

    class DocumentVersionUploadResponseSerializer(serializers.Serializer):
        upload_url = serializers.CharField()
        storage_key = serializers.CharField()

    @extend_schema(
        request=DocumentVersionUploadRequestSerializer,
        responses={200: DocumentVersionUploadResponseSerializer, 400: dict, 403: dict, 404: dict},
    )
    def post(self, request, document_id, *args, **kwargs):
        try:
            document = get_document_queryset_for_user(request.user).get(id=document_id)
        except Document.DoesNotExist:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)

        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("You do not have permission to modify versions of this document.")

        serializer = self.DocumentVersionUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data

        try:
            if is_dataroom_vault_document(document):
                old_size = document.file_size or 0
                delta = validated_data['file_size'] - old_size
                enforce_dataroom_storage_quota(document, delta, lock=False)
            else:
                check_user_quota_on_upload(
                    user=request.user,
                    new_file_size=validated_data['file_size'],
                    document_to_update=document
                )
        except QuotaExceededError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        file_name = validated_data['file_name']

        storage_key = generate_storage_key(document.organization.id, file_name)

        try:
            upload_url = fileserver_client.generate_upload_url(
                storage_key,
                is_internal=False,
                max_size_bytes=validated_data['file_size'],
            )
        except APIException as e:
            logger.error(f"Failed to get upload URL from file server: {e}")
            return Response({"detail": str(e.detail)}, status=e.status_code)

        return Response({
            'upload_url': upload_url,
            'storage_key': storage_key,
        }, status=status.HTTP_200_OK)


@extend_schema(tags=['documents'])
class DocumentVersionUploadFinalizeView(APIView):
    """
    Finalizes a new document version upload after the file has been sent to the file server.
    """

    class FinalizeSerializer(serializers.Serializer):
        storage_key = serializers.CharField()
        content_type = serializers.CharField(allow_blank=True, required=False, default='')
        file_name = serializers.CharField(allow_blank=True, required=False, default='', max_length=255)

    @extend_schema(
        request=FinalizeSerializer,
        responses={202: DocumentSerializer, 400: dict, 403: dict, 404: dict, 500: dict},
    )
    def post(self, request, document_id, *args, **kwargs):
        try:
            document = get_document_queryset_for_user(request.user).get(id=document_id)
        except Document.DoesNotExist:
            return Response({"detail": "Document not found."}, status=status.HTTP_404_NOT_FOUND)

        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("You do not have permission to modify versions of this document.")

        serializer = self.FinalizeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data

        raw_file_name = validated_data.get('file_name', '')
        clean_file_name = sanitize_filename(raw_file_name) if raw_file_name else None
        version_filename = resolve_version_filename(document.name, validated_data['storage_key'], clean_file_name)

        try:
            validated_data['storage_key'] = validate_storage_key(
                validated_data['storage_key'], document.organization.id
            )
            ensure_storage_key_not_claimed(
                validated_data['storage_key'], document.organization.id
            )
            validate_file_content_type_and_extension(
                version_filename,
                validated_data.get('storage_key', ''),
                validated_data.get('content_type', '')
            )
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)

        try:
            file_info = fileserver_client.get_file_info(validated_data['storage_key'])
        except APIException as e:
            logger.error(f"Failed to check file info for key {validated_data['storage_key']}: {e}")
            return Response(
                {"detail": "Failed to verify file on storage server."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        if not file_info or not file_info.get('exists') or file_info.get('size', 0) <= 0:
            return Response(
                {"detail": "Uploaded file not found on storage server."},
                status=status.HTTP_400_BAD_REQUEST
            )

        actual_file_size = file_info['size']

        try:
            if not is_dataroom_vault_document(document):
                check_user_quota_on_upload(
                    user=request.user,
                    new_file_size=actual_file_size,
                    document_to_update=document
                )
        except QuotaExceededError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        try:
            create_new_document_version(
                document=document,
                requesting_user=request.user,
                storage_key=validated_data['storage_key'],
                file_size=actual_file_size,
                content_type=validated_data['content_type'],
                file_name=clean_file_name,
            )
        except (serializers.ValidationError, QuotaExceededError) as e:
            detail = e.detail if hasattr(e, 'detail') else str(e)
            return Response({'detail': detail} if isinstance(detail, str) else detail, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Failed to finalize document version upload for doc {document_id}: {e}")
            return Response(
                {"detail": f"Failed to finalize document processing: {str(e)}"},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        document.refresh_from_db()
        doc_serializer = DocumentSerializer(document, context={'request': request})
        return Response(doc_serializer.data, status=status.HTTP_202_ACCEPTED)


def prepare_pages_data(
    document,
    primary_version,
    share_link=None,
    dataroom_document_id=None,
    enable_watermark_override=None
):
    """
    Prepares a list of page data with absolute URLs for a given document version.
    Delegates to the active preview renderer.
    """
    renderer = get_renderer(primary_version)
    return renderer.get_preview_pages_data(
        document=document,
        version=primary_version,
        share_link=share_link,
        dataroom_document_id=dataroom_document_id,
        enable_watermark_override=enable_watermark_override,
    )


@extend_schema(tags=['documents'])
class DocumentDownloadView(APIView):
    """
    Provides a temporary, secure URL for downloading a document's original file.
    """

    class DocumentDownloadResponseSerializer(serializers.Serializer):
        download_url = serializers.CharField()

    @extend_schema(
        responses={200: DocumentDownloadResponseSerializer, 404: dict},
    )
    def get(self, request, document_id, *args, **kwargs):
        try:
            document = get_document_queryset_for_user(request.user).get(id=document_id)
        except Document.DoesNotExist:
            return Response(
                {"detail": "Access denied or document not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        primary_version = document.versions.filter(is_primary=True).first()
        if not primary_version:
            return Response(
                {"detail": "Document version not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        try:
            download_url = fileserver_client.generate_download_url(
                primary_version.original_storage_key, is_internal=False, filename=primary_version.get_filename()
            )
            return Response({'download_url': download_url}, status=status.HTTP_200_OK)
        except APIException as e:
            logger.error(f"Failed to get download URL from file server for document {document_id}: {e}")
            return Response({"detail": str(e.detail)}, status=e.status_code)


@extend_schema(tags=['documents'])
class DocumentPreviewDataView(APIView):
    """
    Provides data for rendering an internal document preview.
    """

    class DocumentPreviewResponseSerializer(serializers.Serializer):
        id = serializers.CharField()
        name = serializers.CharField()
        type = serializers.CharField()
        num_pages = serializers.IntegerField(allow_null=True)
        preview_mode = serializers.CharField()
        preview_status = serializers.CharField()
        render_status = serializers.CharField()
        render_error = serializers.CharField(allow_blank=True, allow_null=True)
        pages = serializers.ListField(child=serializers.DictField())
        pdf_preview_url = serializers.CharField(allow_null=True)
        video_preview_url = serializers.CharField(allow_null=True)
        spreadsheet_preview_url = serializers.CharField(allow_null=True)
        markdown_preview_url = serializers.CharField(allow_null=True)
        download_url = serializers.CharField(allow_null=True)

    @extend_schema(
        responses={200: DocumentPreviewResponseSerializer, 400: dict, 404: dict},
    )
    def get(self, request, document_id, *args, **kwargs):
        # Authentication & Authorization is handled by DRF + this query
        try:
            document = get_document_queryset_for_user(request.user).get(id=document_id)
        except Document.DoesNotExist:
            return Response(
                {"detail": "Access denied or document not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        version_id = request.query_params.get('version_id')
        if version_id:
            if document.status == 'uploading':
                return Response(
                    {"detail": "Document is not ready for preview."},
                    status=status.HTTP_400_BAD_REQUEST
                )
        elif document.status != 'ready':
            return Response(
                {"detail": "Document is not ready for preview."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Data Fetching
        if version_id:
            primary_version = get_object_or_404(document.versions, id=version_id)
        else:
            primary_version = document.versions.filter(is_primary=True).first()

        if not primary_version:
            return Response(
                {"detail": "Document version not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        renderer = get_renderer(primary_version)
        preview_mode = renderer.get_preview_mode(primary_version)
        render_status = renderer.enqueue_render_task(primary_version)

        preview_status = preview_status_for_render_status(render_status)
        if preview_mode in {'client_pdf', 'markdown'}:
            preview_status = 'ready'

        # Content Processing and Response Shaping
        pages_data = []
        if renderer.should_serve_pages(primary_version, render_status):
            pages_data = prepare_pages_data(document, primary_version)

        download_url = renderer.get_download_url(document, primary_version, pages_data)

        pdf_preview_url = None
        if preview_mode == 'client_pdf':
            try:
                pdf_preview_url = fileserver_client.generate_preview_url(
                    primary_version.original_storage_key, is_internal=False
                )
            except APIException as e:
                logger.warning(f"Failed to generate client PDF URL for version {primary_version.id}: {e}")
                pdf_preview_url = None

        video_preview_url = None
        if preview_mode == 'video' and render_status == 'ready':
            try:
                video_duration = primary_version.length or 0
                stream_ttl = max(14400, video_duration + 3600)
                playlist_url = fileserver_client.generate_preview_url(
                    primary_version.storage_key, is_internal=False, expiry_seconds=stream_ttl
                )
                video_preview_url = f"{playlist_url}/playlist.m3u8"
            except APIException as e:
                logger.warning(f"Failed to generate client video URL for version {primary_version.id}: {e}")
                video_preview_url = None

        spreadsheet_preview_url = None
        if preview_mode == 'spreadsheet' and render_status == 'ready':
            if hasattr(renderer, 'get_spreadsheet_preview_url'):
                spreadsheet_preview_url = renderer.get_spreadsheet_preview_url(primary_version)

        markdown_preview_url = None
        if preview_mode == 'markdown':
            try:
                source_key = primary_version.original_storage_key or primary_version.storage_key
                markdown_preview_url = fileserver_client.generate_preview_url(
                    source_key, is_internal=False
                )
            except APIException as e:
                logger.warning(f"Failed to generate client Markdown URL for version {primary_version.id}: {e}")
                markdown_preview_url = None

        response_data = {
            "id": document.id,
            "name": document.name,
            "type": document.type,
            "num_pages": document.num_pages,
            "preview_mode": preview_mode,
            "preview_status": preview_status,
            "render_status": render_status,
            "render_error": primary_version.render_error,
            "pages": pages_data,
            "pdf_preview_url": pdf_preview_url,
            "video_preview_url": video_preview_url,
            "spreadsheet_preview_url": spreadsheet_preview_url,
            "markdown_preview_url": markdown_preview_url,
            "download_url": download_url,
        }

        return Response(response_data, status=status.HTTP_200_OK)


@extend_schema(tags=['documents'])
class FolderViewSet(viewsets.ModelViewSet):
    queryset = Folder.objects.active().all()
    serializer_class = FolderSerializer

    def _get_root_folder(self):
        """Helper to get the organization's invisible root folder."""
        try:
            return Folder.objects.get_root_for_org(self.request.user.organization)
        except Folder.DoesNotExist:
            logger.error(f"Invisible root folder not found for organization {self.request.user.organization.id}")
            raise APIException("An unexpected error occurred: root folder missing.",
                               code=status.HTTP_500_INTERNAL_SERVER_ERROR)

    def _get_synced_datarooms_context(self, folders, extra_context=None):
        """
        Precompute synced DataroomFolder references for a batch of folders so
        FolderSerializer avoids N+1 queries (and stays a no-op under DocumentSerializer).
        """
        from datarooms.services import get_synced_datarooms_map_for_folders

        synced_map = get_synced_datarooms_map_for_folders(folders, self.request.user)
        context = {**self.get_serializer_context(), 'synced_datarooms_map': synced_map}
        if extra_context:
            context.update(extra_context)
        return context

    def _get_folder_contents(self, folder, request):
        """Helper to fetch and serialize sub-folders and documents for a given folder."""
        logging.debug('get root folder contents...')
        sub_folders = list(folder.children.active().filter(created_by=request.user))
        logging.debug(f'folders: {sub_folders}')
        documents = list(folder.documents.active().filter(created_by=request.user).prefetch_related(
            'versions',
            'share_links',
            Prefetch('share_links__view_sessions', queryset=ViewSession.objects.select_related('forwarded_from')),
        ).annotate(share_link_view_count=Count('share_links__view_sessions', distinct=True)))
        logging.debug(f'documents: {documents}')

        sub_folders_serializer = FolderSerializer(
            sub_folders,
            many=True,
            context=self._get_synced_datarooms_context(sub_folders),
        )
        sub_folders_data = sub_folders_serializer.data
        logging.debug(f'sub_folders_data: {sub_folders_data}')
        documents_serializer = DocumentSerializer(documents, many=True, context={'request': request})
        documents_data = documents_serializer.data
        logging.debug(f'documents_data: {documents_data}')

        return {
            'sub_folders': sub_folders_data,
            'documents': documents_data,
        }

    def list(self, request, *args, **kwargs):
        """
        Returns the contents of the user's root folder, including its
        subfolders and documents.
        """
        root_folder = self._get_root_folder()
        contents = self._get_folder_contents(root_folder, request)
        return Response({
            'current_folder': None,
            **contents,
        })

    def retrieve(self, request, *args, **kwargs):
        """
        Returns the contents of a specific folder, including its subfolders and documents.
        """
        instance = self.get_object()
        contents = self._get_folder_contents(instance, request)
        current_folder_serializer = self.get_serializer(
            instance,
            context=self._get_synced_datarooms_context([instance]),
        )
        return Response({
            'current_folder': current_folder_serializer.data,
            **contents,
        })

    def get_queryset(self):
        """
        This queryset is used by get_object() to ensure users can only
        access folders they have created within their organization.
        """
        return self.queryset.filter(
            organization=self.request.user.organization,
            created_by=self.request.user
        )

    @action(detail=False, methods=['get'], url_path='search')
    def search(self, request):
        """
        Searches personal folders by name for the authenticated user,
        optionally scoped to a parent folder.
        """
        search_query = (request.query_params.get('search') or '').strip()[:200]
        if not search_query:
            return Response([])

        organization = request.user.organization
        folder_id = request.query_params.get('folder')
        queryset = self.get_queryset().filter(
            folder_type=Folder.FOLDER_TYPE_PERSONAL,
            name__icontains=search_query,
        ).select_related('created_by', 'parent')

        folder_parent_map = _build_user_folder_parent_map(organization, request.user)
        if folder_id:
            target_folder = _get_accessible_list_folder(organization, request.user, folder_id)
            subtree_ids = _collect_subtree_folder_ids(target_folder, folder_parent_map)
            queryset = queryset.filter(parent_id__in=subtree_ids)
        matched_folders = list(queryset.order_by('name', 'id')[:100])
        serializer = self.get_serializer(
            matched_folders,
            many=True,
            context=self._get_synced_datarooms_context(
                matched_folders,
                {'folder_parent_map': folder_parent_map},
            ),
        )
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='sync-datarooms')
    def sync_datarooms(self, request, pk=None):
        """
        Pushes updates from a personal Folder in /documents to all or selected linked DataroomFolders.
        """
        folder = self.get_object()
        if folder.folder_type != Folder.FOLDER_TYPE_PERSONAL or folder.name == '__root__':
            return Response(
                {"detail": "Only personal folders can be synced to datarooms."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = SyncFolderToDataroomsSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        dataroom_folder_ids = serializer.validated_data.get('dataroom_folder_ids')

        from datarooms.services import sync_source_folder_to_datarooms

        try:
            summary = sync_source_folder_to_datarooms(
                folder,
                request.user,
                dataroom_folder_ids=dataroom_folder_ids,
            )
        except ValueError as e:
            return Response({"detail": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        if summary['failed_count'] > 0 and summary['synced_count'] == 0:
            first_error = summary['results'][0].get('detail', 'Failed to sync folder to datarooms.')
            return Response(
                {"detail": first_error, **summary},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(summary, status=status.HTTP_200_OK)

    def perform_create(self, serializer):
        parent = serializer.validated_data.get('parent')
        if parent and (parent.created_by != self.request.user or parent.deleted_at is not None):
            raise serializers.ValidationError(
                {'parent': "You can only create subfolders in your own folders."}
            )

        if not parent:
            parent = self._get_root_folder()
        folder = serializer.save(
            created_by=self.request.user,
            organization=self.request.user.organization,
            parent=parent
        )
        touch_folder_ancestors(folder.parent)

    def update(self, request, *args, **kwargs):
        partial = kwargs.pop('partial', False)
        instance = self.get_object()
        serializer = self.get_serializer(
            instance,
            data=request.data,
            partial=partial,
            context=self._get_synced_datarooms_context([instance]),
        )
        serializer.is_valid(raise_exception=True)
        self.perform_update(serializer)
        if getattr(instance, '_prefetched_objects_cache', None):
            instance._prefetched_objects_cache = {}
        return Response(serializer.data)

    def perform_update(self, serializer):
        parent = serializer.validated_data.get('parent')
        if parent and (parent.created_by != self.request.user or parent.deleted_at is not None):
            raise serializers.ValidationError(
                {'parent': "You can only move folders to destinations you own."}
            )
        old_parent = serializer.instance.parent
        folder = serializer.save()
        touch_folder_ancestors(folder.parent)
        if old_parent and old_parent != folder.parent:
            touch_folder_ancestors(old_parent)

    def destroy(self, request, *args, **kwargs):
        folder = self.get_object()
        try:
            soft_delete_folder(folder, request.user)
        except Exception as e:
            logger.error(f"Error soft deleting folder {folder.id}: {e}")
            return Response(
                {"detail": "An error occurred while deleting the folder."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        return Response(status=status.HTTP_204_NO_CONTENT)


class DocumentCopyRateThrottle(throttling.UserRateThrottle):
    scope = 'document_copy'


@extend_schema(tags=['documents'])
class DocumentViewSet(viewsets.ModelViewSet):
    queryset = Document.objects.active().all()
    serializer_class = DocumentSerializer

    def get_serializer_class(self):
        if self.action in ('retrieve', 'update', 'partial_update', 'promote_version'):
            return DocumentDetailSerializer
        return DocumentSerializer

    def get_queryset(self):
        """
        For 'list' action, only return documents created by the current user to keep
        the personal document library strictly personal.
        For detail actions ('retrieve', 'stats', 'view_sessions', 'versions'),
        include co-managed documents accessible through shared Datarooms.
        """
        if self.action == 'list':
            return self.queryset.filter(
                organization=self.request.user.organization,
                created_by=self.request.user
            ).exclude(
                folder__folder_type=Folder.FOLDER_TYPE_VAULT
            ).select_related('folder').annotate(
                share_link_view_count=Count('share_links__view_sessions', distinct=True)
            ).prefetch_related(
                'versions',
                'share_links',
                Prefetch('share_links__view_sessions', queryset=ViewSession.objects.select_related('forwarded_from')),
            )

        return get_document_queryset_for_user(self.request.user).select_related(
            'folder'
        ).annotate(
            share_link_view_count=Count('share_links__view_sessions', distinct=True)
        ).prefetch_related(
            'versions__paperless_archive_jobs',
            'share_links',
            Prefetch('share_links__view_sessions', queryset=ViewSession.objects.select_related('forwarded_from')),
        )

    def perform_update(self, serializer):
        if not can_user_modify_document(self.request.user, serializer.instance):
            raise PermissionDenied("You do not have permission to modify this document.")
        document = serializer.save()
        touch_folder_ancestors(document.folder)

    def list(self, request, *args, **kwargs):
        """
        Returns a list of documents for the currently authenticated user,
        optionally filtered by a parent folder or search query.
        """
        queryset = self.get_queryset()
        organization = self.request.user.organization
        folder_id = self.request.query_params.get('folder')
        search_query = self.request.query_params.get('search', '').strip()[:200]
        serializer_context = self.get_serializer_context()

        if search_query:
            queryset = queryset.filter(
                Q(name__icontains=search_query) | Q(description__icontains=search_query)
            )
            folder_parent_map = _build_user_folder_parent_map(organization, request.user)
            if folder_id:
                target_folder = _get_accessible_list_folder(organization, request.user, folder_id)
                subtree_ids = _collect_subtree_folder_ids(target_folder, folder_parent_map)
                queryset = queryset.filter(folder_id__in=subtree_ids)
            serializer_context['folder_parent_map'] = folder_parent_map
        else:
            if folder_id:
                # Ensure the requested folder is the org root or belongs to the user
                target_folder = _get_accessible_list_folder(organization, request.user, folder_id)
            else:
                # Default to listing documents in the root folder
                target_folder = get_object_or_404(Folder.objects.active(), organization=organization, name='__root__', parent=None)

            queryset = queryset.filter(folder=target_folder)

        queryset = queryset.order_by('-created_at', '-id')

        if 'page' in request.query_params or 'page_size' in request.query_params:
            paginator = StandardResultsSetPagination()
            page = paginator.paginate_queryset(queryset, request, view=self)
            if page is not None:
                serializer = self.get_serializer(page, many=True, context=serializer_context)
                return paginator.get_paginated_response(serializer.data)

        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = self.get_serializer(page, many=True, context=serializer_context)
            return self.get_paginated_response(serializer.data)

        if search_query:
            queryset = queryset[:100]

        serializer = self.get_serializer(queryset, many=True, context=serializer_context)
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        document = self.get_object()
        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("You do not have permission to delete this document.")
        if is_dataroom_vault_document(document):
            return Response(
                {"detail": "Dataroom vault documents must be removed from within the dataroom."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        soft_delete_document(document, request.user)
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get'])
    def status(self, request, pk=None):
        """
        Returns a lightweight status object containing only status and status_message.
        """
        document = get_object_or_404(
            get_document_queryset_for_user(request.user).only('status', 'status_message'),
            id=pk
        )
        return Response({
            'status': document.status,
            'status_message': document.status_message
        })

    @action(detail=True, methods=['post'], throttle_classes=[DocumentCopyRateThrottle])
    def copy(self, request, *args, **kwargs):
        """
        Creates a copy of the document.
        """
        original_document = self.get_object()
        if not can_user_modify_document(request.user, original_document):
            raise PermissionDenied("You do not have permission to copy this document.")
        if is_dataroom_vault_document(original_document):
            return Response(
                {"detail": "Dataroom vault documents cannot be copied from the document library."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            new_document = copy_document(original_document, request.user)
            serializer = self.get_serializer(new_document)
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        except QuotaExceededError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except APIException as e:
            return Response({'detail': str(e.detail)}, status=e.status_code)
        except Exception:
            logger.exception(f"An unexpected error occurred while copying document {original_document.id}")
            return Response(
                {"detail": "An unexpected error occurred during the copy operation."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

    @action(detail=True, methods=['get'], url_path='view-sessions')
    def view_sessions(self, request, pk=None):
        document = self.get_object()
        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("Only the document owner or an organization admin can view access sessions.")

        view_queryset = ViewSession.objects.filter(
            share_link__document=document
        ).order_by('-viewed_at').select_related(
            'share_link', 'share_link__document', 'viewer', 'forwarded_from'
        ).prefetch_related('page_views', 'link_clicks')

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(view_queryset, request, view=self)
        sessions_to_serialize = page if page is not None else view_queryset

        serializer_context = self.get_serializer_context()
        serializer_context['pages_map'] = get_pages_map_for_sessions(sessions_to_serialize)

        if page is not None:
            serializer = DocumentViewSessionSerializer(page, many=True, context=serializer_context)
            return paginator.get_paginated_response(serializer.data)

        serializer = DocumentViewSessionSerializer(view_queryset, many=True, context=serializer_context)
        return Response(serializer.data)

    @action(detail=True, methods=['get'])
    def stats(self, request, pk=None):
        document = self.get_object()
        # Calculate high-level engagement metrics for the document.
        # Note: total_views includes ALL sessions (including 0-second bounces) so owners know
        # the link was clicked. However, avg_duration_seconds filters out 0-second bounces to prevent
        # brief bounces from artificially deflating the actual reading duration of engaged viewers.
        aggregates = ViewSession.objects.filter(
            share_link__document=document
        ).aggregate(
            total_views=Count('id'),
            total_duration_seconds=Sum('duration_seconds'),
            total_downloads=Count('downloaded_at'),
            engaged_views=Count('id', filter=Q(duration_seconds__gt=0)),
        )

        total_views = aggregates['total_views']
        total_duration = aggregates['total_duration_seconds'] or 0
        engaged_views = aggregates['engaged_views'] or 0
        avg_duration = total_duration / engaged_views if engaged_views > 0 else 0
        total_downloads = aggregates['total_downloads']

        return Response({
            'total_views': total_views,
            'total_duration_seconds': total_duration,
            'avg_duration_seconds': avg_duration,
            'total_downloads': total_downloads,
        })

    @action(detail=True, methods=['post'])
    def promote_version(self, request, pk=None):
        """
        Promotes a specific DocumentVersion to be the active (primary) version of the Document.
        """
        document = self.get_object()
        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("You do not have permission to modify versions of this document.")

        version_id = request.data.get('version_id')
        if not version_id:
            return Response({'detail': 'version_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

        version = get_object_or_404(document.versions, id=version_id)

        try:
            promote_document_version(document, version, request.user)
        except QuotaExceededError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except DjangoValidationError as e:
            return Response(
                {'detail': e.message if hasattr(e, 'message') else str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception:
            logger.exception(f"Failed to promote version {version_id} for document {document.id}")
            return Response(
                {'detail': 'An internal error occurred. Please try again later.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        serializer = self.get_serializer(document)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='rebuild-preview')
    def rebuild_preview(self, request, pk=None):
        """
        Forces a rebuild of the document preview by clearing existing pages and enqueuing render.
        """
        document = self.get_object()
        if not can_user_modify_document(request.user, document):
            raise PermissionDenied("You do not have permission to rebuild preview for this document.")

        version_id = request.data.get('version_id')
        if version_id:
            primary_version = get_object_or_404(document.versions, id=version_id)
        else:
            primary_version = document.versions.filter(is_primary=True).first()

        if not primary_version:
            return Response(
                {"detail": "Document version not found."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Concurrency race guard: reject if rendering is actively in progress.
        # Allow recovery if caller passes force=True or if the task has been stuck
        # beyond the format's expected processing window (indicating a crashed worker).
        is_force = request.data.get('force') in (True, 'true', 'True', 1, '1')
        stale_window = timedelta(minutes=60) if primary_version.type == 'video' else timedelta(minutes=15)
        is_stale = bool(
            primary_version.updated_at
            and primary_version.updated_at < timezone.now() - stale_window
        )
        if primary_version.render_status in {DocumentVersion.RENDER_QUEUED, DocumentVersion.RENDER_PROCESSING}:
            if not (is_force or is_stale):
                return Response(
                    {"detail": "A preview generation is already in progress. Please wait."},
                    status=status.HTTP_409_CONFLICT
                )

        # Collect storage keys before deleting database rows
        page_storage_keys = list(primary_version.pages.values_list('storage_key', flat=True))
        collapsed_page_keys = collect_page_deletion_keys(page_storage_keys)

        with transaction.atomic():
            primary_version.render_status = DocumentVersion.RENDER_NOT_GENERATED
            primary_version.render_error = ''
            primary_version.has_pages = False
            primary_version.num_pages = None
            primary_version.save(update_fields=['render_status', 'render_error', 'has_pages', 'num_pages', 'updated_at'])
            primary_version.pages.all().delete()

        # Clean up fileserver storage outside database transaction
        try:
            keys_to_delete = filter_unreferenced_storage_keys(collapsed_page_keys, document.organization_id)
        except Exception as e:
            logger.error(f"Failed to check references before deleting page files during force rebuild: {e}")
            keys_to_delete = set()

        for storage_key in keys_to_delete:
            try:
                fileserver_client.delete_file(storage_key)
            except Exception as e:
                logger.error(f"Failed to delete page file {storage_key} during force rebuild: {e}")

        # Re-enqueue the background task
        render_status = get_renderer(primary_version).enqueue_render_task(primary_version)
        preview_status = preview_status_for_render_status(render_status)

        return Response({
            "preview_status": preview_status,
            "render_status": render_status,
        }, status=status.HTTP_200_OK)

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        """
        Retrieves a list of DocumentVersions for the given Document.
        """
        document = self.get_object()
        versions = document.versions.all().order_by('-version_number')
        
        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(versions, request, view=self)
        if page is not None:
            serializer = DocumentVersionListSerializer(page, many=True, context={'request': request})
            return paginator.get_paginated_response(serializer.data)
            
        serializer = DocumentVersionListSerializer(versions, many=True, context={'request': request})
        return Response(serializer.data)


@extend_schema(tags=['documents'])
class MoveItemsView(APIView):
    """
    A dedicated view for moving documents and folders to a new location.
    """

    class MoveItemsSerializer(serializers.Serializer):
        document_ids = serializers.ListField(
            child=serializers.CharField(), required=False, allow_empty=True
        )
        folder_ids = serializers.ListField(
            child=serializers.CharField(), required=False, allow_empty=True
        )
        destination_folder_id = serializers.CharField(allow_null=True)

    class MoveItemsResponseSerializer(serializers.Serializer):
        detail = serializers.CharField()

    @extend_schema(
        request=MoveItemsSerializer,
        responses={200: MoveItemsResponseSerializer, 400: dict, 403: dict, 404: dict, 500: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = self.MoveItemsSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data
        doc_ids = validated_data.get('document_ids', [])
        folder_ids = validated_data.get('folder_ids', [])
        dest_id = validated_data.get('destination_folder_id')
        user = request.user
        organization = user.organization

        if not doc_ids and not folder_ids:
            return Response(
                {"detail": "No items selected to move."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            with transaction.atomic():
                # 1. Get and validate destination folder
                if dest_id:
                    destination_folder = Folder.objects.active().get(id=dest_id, created_by=user)
                else:
                    destination_folder = Folder.objects.get_root_for_org(organization)

                # 2. Get and validate source items
                documents_to_move = Document.objects.active().filter(
                    id__in=doc_ids, created_by=user
                ).exclude(folder__folder_type=Folder.FOLDER_TYPE_VAULT)
                if documents_to_move.count() != len(doc_ids):
                    raise PermissionDenied("You do not have permission to move one or more of the selected documents.")

                folders_to_move = Folder.objects.active().filter(id__in=folder_ids, created_by=user)
                if folders_to_move.count() != len(folder_ids):
                    raise PermissionDenied("You do not have permission to move one or more of the selected folders.")

                # 3. Validation: Prevent moving a folder into itself or a descendant
                for folder in folders_to_move:
                    if folder.id == destination_folder.id:
                        raise serializers.ValidationError(
                            f"Cannot move folder '{folder.name}' into itself."
                        )

                    parent = destination_folder
                    visited = set()
                    while parent:
                        if parent.id in visited:
                            raise serializers.ValidationError(
                                "Destination folder hierarchy is invalid."
                            )
                        visited.add(parent.id)
                        if parent.id == folder.id:
                            raise serializers.ValidationError(
                                f"Cannot move folder '{folder.name}' into one of its own subfolders."
                            )
                        parent = parent.parent

                # 4. Perform move for documents
                # TODO: This can lead to performance issues when moving a large number of items,
                # as it results in N database queries for updates. To improve efficiency,
                # you can collect the modified objects and use bulk_update to perform all updates
                # in a single query for documents and another for folders.
                source_folders = set()
                for doc in documents_to_move:
                    if doc.folder:
                        source_folders.add(doc.folder)
                for folder in folders_to_move:
                    if folder.parent:
                        source_folders.add(folder.parent)

                for doc in documents_to_move:
                    doc.name = _get_unique_document_name(
                        requesting_user=user,
                        folder=destination_folder,
                        original_name=doc.name
                    )
                    doc.folder = destination_folder
                    doc.save()

                # 5. Perform move for folders
                for folder in folders_to_move:
                    folder.name = _get_unique_folder_name(
                        created_by=user,
                        parent_folder=destination_folder,
                        original_name=folder.name
                    )
                    folder.parent = destination_folder
                    folder.save()

                for src_folder in source_folders:
                    touch_folder_ancestors(src_folder)
                touch_folder_ancestors(destination_folder)

            return Response({"detail": "Items moved successfully."}, status=status.HTTP_200_OK)

        except Folder.DoesNotExist:
            return Response({"detail": "Destination folder not found."}, status=status.HTTP_404_NOT_FOUND)
        except PermissionDenied as e:
            return Response({"detail": str(e)}, status=status.HTTP_403_FORBIDDEN)
        except serializers.ValidationError as e:
            # e.detail is a dict, so we convert it for a clean message
            error_message = next(iter(e.detail.values()))[0] if isinstance(e.detail, dict) else str(e.detail[0])
            return Response({"detail": error_message}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            logger.exception("An error occurred during move operation.")
            return Response({"detail": "An unexpected error occurred."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@extend_schema(tags=['documents'])
class RootFolderView(APIView):
    """
    Provides the ID of the user's root folder.
    """

    class RootFolderResponseSerializer(serializers.Serializer):
        id = serializers.CharField()

    @extend_schema(
        responses={200: RootFolderResponseSerializer, 404: dict},
    )
    def get(self, request, *args, **kwargs):
        try:
            root_folder = Folder.objects.get_root_for_org(request.user.organization)
            return Response({'id': root_folder.id})
        except Folder.DoesNotExist:
            return Response({'detail': 'Root folder not found.'}, status=status.HTTP_404_NOT_FOUND)


@extend_schema(tags=['trash'])
class TrashViewSet(viewsets.ViewSet):
    serializer_class = TrashItemSerializer

    @extend_schema(
        summary="List trash items",
        responses={200: TrashItemSerializer(many=True)}
    )
    def list(self, request):
        """
        List top-level soft-deleted documents and folders via DB-level SQL UNION ALL pagination.
        Only items whose parent folder is active (or null) are shown as top-level trash entries.
        """
        folders_qs = Folder.objects.deleted().filter(
            deleted_by=request.user
        ).filter(
            Q(parent__isnull=True) | Q(parent__deleted_at__isnull=True) | Q(deleted_at__lt=F('parent__deleted_at'))
        ).annotate(
            item_type=Value('folder', CharField()),
            file_type=Value('folder', CharField()),
            size=Value(None, BigIntegerField()),
            parent_name=F('parent__name'),
            view_count=Value(0, BigIntegerField())
        ).values('id', 'name', 'item_type', 'file_type', 'size', 'deleted_at', 'deleted_by_id', 'parent_name', 'parent_id', 'view_count')

        docs_qs = Document.objects.deleted().filter(
            deleted_by=request.user
        ).filter(
            Q(folder__isnull=True) | Q(folder__deleted_at__isnull=True) | Q(deleted_at__lt=F('folder__deleted_at'))
        ).annotate(
            item_type=Value('document', CharField()),
            file_type=F('type'),
            size=F('file_size'),
            parent_name=F('folder__name'),
            parent_id=F('folder_id'),
            view_count=Count('share_links__view_sessions', distinct=True)
        ).values('id', 'name', 'item_type', 'file_type', 'size', 'deleted_at', 'deleted_by_id', 'parent_name', 'parent_id', 'view_count')

        combined_qs = folders_qs.union(docs_qs).order_by('-deleted_at')

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(combined_qs, request, view=self)
        if page is not None:
            return paginator.get_paginated_response(page)

        return Response(list(combined_qs))

    @extend_schema(
        summary="Restore a soft-deleted document or folder",
        parameters=[
            OpenApiParameter(name="id", type=str, location=OpenApiParameter.PATH, description="Item ID to restore")
        ],
        responses={
            200: TrashRestoreResponseSerializer,
            400: OpenApiResponse(description="Bad Request"),
            404: OpenApiResponse(description="Item not found in trash"),
        }
    )
    @action(detail=True, methods=['post'])
    def restore(self, request, pk=None):
        """Restore a soft-deleted document or folder."""
        # Check both Document and Folder
        item = Folder.objects.deleted().filter(id=pk, deleted_by=request.user).first()
        item_type = 'folder'
        if not item:
            item = Document.objects.deleted().filter(id=pk, deleted_by=request.user).first()
            item_type = 'document'
            if not item:
                return Response({"detail": "Item not found in trash."}, status=status.HTTP_404_NOT_FOUND)

        try:
            restored_item, original_name, was_renamed = restore_item(item, item_type, request.user)
            detail_msg = f'Restored as "{restored_item.name}"' if was_renamed else "Item restored successfully."
            return Response({
                "detail": detail_msg,
                "id": str(restored_item.id),
                "name": restored_item.name,
                "original_name": original_name,
                "was_renamed": was_renamed,
            })
        except (DjangoValidationError, APIException) as e:
            if hasattr(e, 'messages') and e.messages:
                msg = e.messages[0]
            elif hasattr(e, 'detail'):
                msg = e.detail
            else:
                msg = str(e)
            return Response({"detail": str(msg)}, status=status.HTTP_400_BAD_REQUEST)
        except Exception as e:
            logger.error(f"Failed to restore item {pk}: {e}")
            return Response({"detail": "An error occurred during restoration."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @extend_schema(
        summary="Permanently hard-delete an item and its storage binary",
        parameters=[
            OpenApiParameter(name="id", type=str, location=OpenApiParameter.PATH, description="Item ID to permanently delete")
        ],
        responses={
            204: OpenApiResponse(description="No Content"),
            404: OpenApiResponse(description="Item not found in trash"),
        }
    )
    @action(detail=True, methods=['delete'])
    def permanent(self, request, pk=None):
        """Permanently hard-delete an item and its storage binary."""
        item = Folder.objects.deleted().filter(id=pk, deleted_by=request.user).first()
        item_type = 'folder'
        if not item:
            item = Document.objects.deleted().filter(id=pk, deleted_by=request.user).first()
            item_type = 'document'
            if not item:
                return Response({"detail": "Item not found in trash."}, status=status.HTTP_404_NOT_FOUND)

        try:
            if item_type == 'folder':
                delete_folder_and_contents(item)
            else:
                delete_document_and_files(item)
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            logger.error(f"Failed to permanently delete item {pk}: {e}")
            return Response({"detail": "An error occurred during permanent deletion."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    @extend_schema(
        summary="Permanently hard-delete all items in trash",
        responses={
            204: OpenApiResponse(description="No Content"),
        }
    )
    @action(detail=False, methods=['delete'], url_path='empty')
    def empty(self, request):
        """Permanently hard-delete all items in trash."""
        try:
            empty_trash(request.user)
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as e:
            logger.error(f"Failed to empty trash for user {request.user.id}: {e}")
            return Response({"detail": "An error occurred while emptying trash."}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
