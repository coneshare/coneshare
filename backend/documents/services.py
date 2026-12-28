import os
import posixpath
import re
from urllib.parse import unquote
import mimetypes
import logging
import requests
import uuid
from typing import Optional, List, Set, Union
from django.utils import timezone

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import F, Q, Sum, Value
from django.db.models.functions import Greatest
from rest_framework import serializers
from rest_framework.exceptions import APIException


from backend.utils import get_unique_name
from core.models import User
from core.services import get_dynamic_setting
from .fileserver import fileserver_client
from .models import (
    Document,
    DocumentPage,
    DocumentVersion,
    Folder,
    resolve_version_filename,
    sanitize_filename,
)
from .renderers import get_renderer_for_file, normalize_content_type
from .renderers.constants import (
    HEIC_EXTENSIONS,
    HEIC_MIMETYPES,
    IMAGE_MIMETYPES,
    MARKDOWN_EXTENSIONS,
    MARKDOWN_MIMETYPES,
    OFFICE_MIMETYPES,
    PDF_MIMETYPE,
    SPREADSHEET_MIMETYPES,
    VIDEO_MIMETYPES,
)
from .storage_utils import collect_page_deletion_keys
from .tasks import (
    convert_office_to_pdf_task,
    generate_pdf_pages_task,
    generate_video_stream_task,
    transcode_heic_image_task,
)
SERVER_RENDERABLE_TYPES = {'document', 'pdf'}


class QuotaExceededError(Exception):
    """Custom exception for when user quota is exceeded."""
    pass


def touch_folder_ancestors(folder: Folder | None):
    """
    Updates the modification timestamp (updated_at) for the given folder
    and all its ancestor folders up to the root in a single batch UPDATE query.
    """
    if not folder:
        return
    now = timezone.now()
    ancestor_ids = []
    visited = set()
    current: Folder | None = folder
    while current and current.id not in visited:
        visited.add(current.id)
        ancestor_ids.append(current.id)
        current = current.parent
    if ancestor_ids:
        Folder.objects.filter(id__in=ancestor_ids).update(updated_at=now)


def get_document_queryset_for_user(user: User):
    """
    Returns a queryset of active documents accessible to the given user.
    - An Org Admin has overarching supervisor access to all documents in their organization.
    - A standard user has access to:
      1) Non-vault personal/workspace documents they created within their organization.
      2) Documents (including Dataroom Vault direct uploads) included in any active
         Dataroom where they are currently an Owner or Collaborator.
    """
    base_qs = Document.objects.active().filter(organization=user.organization)
    if getattr(user, 'role', '') == 'admin':
        return base_qs

    personal_non_vault_q = Q(created_by=user) & (
        Q(folder__isnull=True) | ~Q(folder__folder_type=Folder.FOLDER_TYPE_VAULT)
    )
    return base_qs.filter(
        personal_non_vault_q |
        Q(dataroomdocument__dataroom__organization=user.organization, dataroomdocument__dataroom__collaborators__user=user) |
        Q(dataroomdocument__dataroom__organization=user.organization, dataroomdocument__dataroom__created_by=user)
    ).distinct()


def can_user_modify_document(user: Optional[User], document: Optional[Document]) -> bool:
    """
    Returns True if the user is permitted to mutate the document:
    - Org Admin in the same organization: always allowed.
    - Dataroom Vault document (folder_type='vault'):
      Allowed for the owner of a dataroom containing this document, or for the
      original uploader (`document.created_by`) while they remain an active
      collaborator of a dataroom containing this document.
    - Personal/workspace document:
      Allowed for the document creator (`document.created_by`).
    """
    if not user or not document or not getattr(user, 'is_authenticated', False):
        return False
    if document.organization_id != user.organization_id:
        return False
    if getattr(user, 'role', '') == 'admin':
        return True

    if is_dataroom_vault_document(document):
        membership_q = Q(dataroom__created_by_id=user.id)
        if document.created_by_id is not None and document.created_by_id == user.id:
            membership_q |= Q(dataroom__collaborators__user_id=user.id)

        return document.dataroomdocument_set.filter(
            membership_q,
            dataroom__organization_id=user.organization_id,
        ).exists()

    return document.created_by_id is not None and document.created_by_id == user.id


def check_user_quota_on_upload(user: User, new_file_size: int, document_to_update: Document = None):
    """
    Checks if a new upload would exceed the user's file size quota.
    Raises a QuotaExceededError if the quota is exceeded.
    """
    file_size_quota_mb = user.effective_file_size_quota_mb
    if file_size_quota_mb == 0:
        return  # 0 means unlimited quota

    quota_in_bytes = file_size_quota_mb * 1024 * 1024
    current_usage = user.total_document_size

    potential_new_usage = current_usage + new_file_size

    if document_to_update:
        # For a version update, the old version's size is subtracted from the total.
        if document_to_update.file_size:
            potential_new_usage -= document_to_update.file_size

    if potential_new_usage > quota_in_bytes:
        raise QuotaExceededError(
            f"Uploading this file would exceed your storage quota of {file_size_quota_mb} MB."
        )


def is_dataroom_vault_document(document: Document) -> bool:
    """
    Returns True if the document belongs to the organization Dataroom storage vault.
    Directly checks the folder's explicit folder_type classification in O(1) without joins or tree traversal.
    """
    if not document or not document.folder_id:
        return False

    folder = document.folder
    return bool(folder and folder.folder_type == Folder.FOLDER_TYPE_VAULT)


def enforce_dataroom_storage_quota(
    document: Document,
    delta_bytes: int,
    lock: bool = True,
    action_verb: str = "Uploading"
):
    """
    Verifies that the vault document is linked to at least one active Dataroom
    and that increasing its file size by delta_bytes does not exceed the storage
    quota of any containing Dataroom.
    Raises QuotaExceededError if the vault document is unlinked or if any
    Dataroom limit is exceeded.
    """
    # Inline imports required to avoid circular dependency loop:
    # datarooms.services imports documents.services at module level.
    from datarooms.models import Dataroom, DataroomDocument
    from datarooms.services import get_dataroom_storage_used_bytes

    dataroom_ids = list(
        DataroomDocument.objects.filter(document=document)
        .values_list('dataroom_id', flat=True)
        .distinct()
    )
    if not dataroom_ids:
        raise QuotaExceededError("This vault document is not linked to any active dataroom.")

    if delta_bytes <= 0:
        return

    if lock:
        # Lock affected datarooms in stable ID order to serialize quota checks and prevent deadlocks
        rooms_qs = list(
            Dataroom.objects.select_for_update()
            .filter(id__in=dataroom_ids)
            .order_by('id')
        )
    else:
        rooms_qs = list(
            Dataroom.objects.filter(id__in=dataroom_ids).order_by('id')
        )

    for droom in rooms_qs:
        if droom.storage_quota_mb and droom.storage_quota_mb > 0:
            room_quota_bytes = droom.storage_quota_mb * 1024 * 1024
            current_usage = get_dataroom_storage_used_bytes(droom)
            if current_usage + delta_bytes > room_quota_bytes:
                raise QuotaExceededError(
                    f"{action_verb} this version would exceed the Dataroom storage limit of {droom.storage_quota_mb} MB."
                )


def recalculate_user_document_size(user: User) -> int:
    """
    Computes and updates the true total_document_size for a user from their active
    and trashed documents (both consume physical storage until permanently purged).
    Excludes documents residing in the organization Dataroom storage vault.
    Returns the corrected size in bytes.

    Uses `folder__folder_type='vault'` to exclude all system vault documents in a single
    atomic SQL query without needing to traverse the folder tree.
    """
    with transaction.atomic():
        locked_user = User.objects.select_for_update().get(pk=user.pk)
        qs = Document.objects.filter(created_by=locked_user).exclude(
            folder__folder_type=Folder.FOLDER_TYPE_VAULT
        )

        actual_size = qs.aggregate(total=Sum('file_size'))['total'] or 0
        locked_user.total_document_size = max(0, actual_size)
        locked_user.save(update_fields=['total_document_size'])
        user.total_document_size = locked_user.total_document_size
        return user.total_document_size


def _get_doc_type_from_content_type(content_type: str, filename: str = '') -> str:
    """Determines the document type from its MIME type and filename."""
    norm_type = normalize_content_type(content_type, filename)
    if norm_type in MARKDOWN_MIMETYPES:
        return 'markdown'
    if filename:
        ext = os.path.splitext(filename)[1].lower()
        if ext in MARKDOWN_EXTENSIONS:
            return 'markdown'
    if norm_type in SPREADSHEET_MIMETYPES:
        return 'spreadsheet'
    elif norm_type in OFFICE_MIMETYPES:
        return 'document'
    elif norm_type == PDF_MIMETYPE:
        return 'pdf'
    elif norm_type in IMAGE_MIMETYPES:
        return 'image'
    elif norm_type in VIDEO_MIMETYPES:
        return 'video'
    return 'file'  # default


def _route_document_for_processing(
    document: Document,
    version: DocumentVersion,
    file_size: int,
    content_type: str,
    filename: Optional[str] = None,
):
    """
    Sets initial metadata and preview rendering states on document and version
    records based on file type and size. Defers heavy processing tasks.
    Delegates to the active preview renderer.
    """
    effective_filename = filename or version.get_filename()
    renderer = get_renderer_for_file(content_type, effective_filename)
    renderer.initialize_metadata(document, version, file_size, content_type)


def preview_status_for_render_status(render_status: str) -> str:
    """Map internal render lifecycle values to coarse frontend preview states."""
    if render_status in {
        DocumentVersion.RENDER_QUEUED,
        DocumentVersion.RENDER_PROCESSING,
    }:
        return 'processing'
    if render_status == DocumentVersion.RENDER_READY:
        return 'ready'
    if render_status == DocumentVersion.RENDER_FAILED:
        return 'failed'
    if render_status == DocumentVersion.RENDER_NOT_GENERATED:
        return 'not_generated'
    return 'not_applicable'


def _get_unique_document_name(requesting_user, folder, original_name: str) -> str:
    """Generates a unique name for a document within a folder to avoid duplicates."""
    filter_kwargs = {'created_by': requesting_user, 'folder': folder}
    return get_unique_name(Document, original_name, filter_kwargs, has_extension=True)


def _get_unique_folder_name(created_by, parent_folder, original_name: str) -> str:
    """Generates a unique name for a folder within a parent folder to avoid duplicates."""
    filter_kwargs = {'created_by': created_by, 'parent': parent_folder}
    return get_unique_name(Folder, original_name, filter_kwargs, has_extension=False)


def generate_storage_key(organization_id, file_name: str) -> str:
    """
    Generates a unique, two-level partitioned storage key for a new file.
    e.g., "org_.../a1/b2/c3d4...xyz.pdf"
    """
    file_id = uuid.uuid4().hex
    raw_ext = os.path.splitext(file_name)[1]
    file_ext = re.sub(r'[^a-zA-Z0-9._-]', '', raw_ext)
    return f"{organization_id}/{file_id[:2]}/{file_id[2:4]}/{file_id[4:]}{file_ext}"


def validate_storage_key(storage_key: str, organization_id) -> str:
    """
    Validates that a client-supplied storage key belongs strictly to the given organization
    and contains no path traversal attempts or malformed path components.
    """
    if not storage_key or not isinstance(storage_key, str):
        raise serializers.ValidationError({"detail": "Invalid or unauthorized storage key for organization."})

    # Convert Windows-style backslashes to forward slashes for uniform cross-platform parsing
    unquoted = unquote(storage_key).replace('\\', '/')

    # Reject null bytes, multi-encoded sequences (residual '%'), or traversal characters
    if '\x00' in unquoted or '%' in unquoted or '..' in unquoted.split('/'):
        raise serializers.ValidationError({"detail": "Invalid or unauthorized storage key for organization."})

    # Normalize redundant slashes and dot components
    normalized_key = posixpath.normpath(unquoted)

    # Reject absolute paths or remaining traversal components
    if normalized_key.startswith('/') or '..' in normalized_key.split('/'):
        raise serializers.ValidationError({"detail": "Invalid or unauthorized storage key for organization."})

    expected_prefix = f"{organization_id}/"
    if not normalized_key.startswith(expected_prefix):
        raise serializers.ValidationError({"detail": "Invalid or unauthorized storage key for organization."})

    return normalized_key


def validate_file_content_type_and_extension(filename: str, storage_key: str, content_type: str):
    """
    Ensures that client-declared content_type and physical storage_key extension
    do not conflict with the document name or masquerade as incompatible previewable types,
    and requires the filename extension to match the storage_key extension.
    """
    storage_ext = os.path.splitext(storage_key)[1].lower() if storage_key else ''
    file_ext = os.path.splitext(filename)[1].lower() if filename else ''

    def _norm_ext(ext: str) -> str:
        """
        Normalizes file extensions for reliable comparison:
        1. Strips whitespace and non-alphanumeric chars to align with generate_storage_key sanitization (e.g. '.p df' -> '.pdf').
        2. Unifies common format synonyms (e.g. '.jpeg' -> '.jpg', '.yml' -> '.yaml').
        3. Exposes obfuscated script extensions for dangerous extension validation (e.g. '.ht ml' -> '.html').
        """
        clean = re.sub(r'[^a-zA-Z0-9._-]', '', ext.lower())
        if clean == '.jpeg':
            return '.jpg'
        if clean == '.yml':
            return '.yaml'
        return clean

    dangerous_script_extensions = ('.html', '.htm', '.xhtml', '.svg', '.xml', '.js', '.mjs', '.php', '.sh')
    exts_to_check = set()
    if filename:
        exts_to_check.add(file_ext)
        exts_to_check.add(_norm_ext(file_ext))
    if storage_key:
        exts_to_check.add(storage_ext)
        exts_to_check.add(_norm_ext(storage_ext))

    if exts_to_check & set(dangerous_script_extensions):
        incompatible_preview_types = (
            'text/markdown', 'text/x-markdown', 'application/pdf',
            'image/png', 'image/jpeg', 'image/webp', 'image/gif',
        )
        if content_type and content_type.lower() in incompatible_preview_types:
            raise serializers.ValidationError(
                {"content_type": "Declared content type conflicts with file extension."}
            )

    if storage_ext and _norm_ext(storage_ext) != _norm_ext(file_ext):
        raise serializers.ValidationError(
            {"file_name": "File extension does not match upload storage key."}
        )


def _fetch_referenced_keys(
    organization_id,
    doc_q: Q,
    page_q: Q,
    exclude_document_ids: Optional[Union[List, Set]] = None,
) -> Set[str]:
    """Fetches storage keys matching the given Document/Version and Page filters in an organization."""
    # Deferred import to avoid circular import between documents.services and sharelinks.models.
    from sharelinks.models import ExternalSignatureSubmission

    doc_qs = Document.objects.filter(Q(organization_id=organization_id) & doc_q)
    version_qs = DocumentVersion.objects.filter(Q(document__organization_id=organization_id) & doc_q)
    page_qs = DocumentPage.objects.filter(
        Q(document_version__document__organization_id=organization_id) & page_q
    )
    ext_sig_qs = ExternalSignatureSubmission.objects.filter(
        Q(organization_id=organization_id) & page_q
    )

    if exclude_document_ids:
        doc_qs = doc_qs.exclude(pk__in=exclude_document_ids)
        version_qs = version_qs.exclude(document_id__in=exclude_document_ids)
        page_qs = page_qs.exclude(document_version__document_id__in=exclude_document_ids)
        ext_sig_qs = ext_sig_qs.exclude(document_id__in=exclude_document_ids)

    keys: Set[str] = set()
    for orig_key, skey in doc_qs.values_list('original_storage_key', 'storage_key'):
        if orig_key:
            keys.add(orig_key)
        if skey:
            keys.add(skey)
    for orig_key, skey in version_qs.values_list('original_storage_key', 'storage_key'):
        if orig_key:
            keys.add(orig_key)
        if skey:
            keys.add(skey)
    for (pkey,) in page_qs.values_list('storage_key'):
        if pkey:
            keys.add(pkey)
    for (skey,) in ext_sig_qs.values_list('storage_key'):
        if skey:
            keys.add(skey)
    return keys


def is_storage_key_referenced(
    storage_key: str,
    organization_id,
    exclude_document_ids: Optional[Union[List, Set]] = None
) -> bool:
    """
    Checks if a storage key is referenced by any document, version, rendered page,
    or external signature submission within the organization, optionally excluding
    specific document IDs.
    """
    if not storage_key or not organization_id:
        return False

    # Deferred import to avoid circular import between documents.services and sharelinks.models.
    from sharelinks.models import ExternalSignatureSubmission

    doc_q = Q(original_storage_key=storage_key) | Q(storage_key=storage_key)
    page_q = Q(storage_key=storage_key)
    if storage_key.endswith('_hls') or storage_key.endswith('_pages'):
        prefix = f"{storage_key}/"
        doc_q |= Q(original_storage_key__startswith=prefix) | Q(storage_key__startswith=prefix)
        page_q |= Q(storage_key__startswith=prefix)

    doc_qs = Document.objects.filter(Q(organization_id=organization_id) & doc_q)
    version_qs = DocumentVersion.objects.filter(Q(document__organization_id=organization_id) & doc_q)
    page_qs = DocumentPage.objects.filter(
        Q(document_version__document__organization_id=organization_id) & page_q
    )
    ext_sig_qs = ExternalSignatureSubmission.objects.filter(
        Q(organization_id=organization_id) & page_q
    )

    if exclude_document_ids:
        doc_qs = doc_qs.exclude(pk__in=exclude_document_ids)
        version_qs = version_qs.exclude(document_id__in=exclude_document_ids)
        page_qs = page_qs.exclude(document_version__document_id__in=exclude_document_ids)
        ext_sig_qs = ext_sig_qs.exclude(document_id__in=exclude_document_ids)

    return doc_qs.exists() or version_qs.exists() or page_qs.exists() or ext_sig_qs.exists()


def ensure_storage_key_not_claimed(storage_key: str, organization_id) -> None:
    """
    Validates that a storage key is not already registered or referenced by any
    existing document, version, or rendered page within the organization.
    """
    if is_storage_key_referenced(storage_key, organization_id):
        raise serializers.ValidationError({"detail": "This storage key has already been registered."})


def filter_unreferenced_storage_keys(
    storage_keys: Set[str],
    organization_id,
    exclude_document_ids: Optional[Union[List, Set]] = None
) -> Set[str]:
    """
    Filters a set of candidate storage keys, returning only those not referenced
    by any other document, version, or page in the organization.
    Executes batched queries to avoid N+1 query patterns.
    """
    if not storage_keys or not organization_id:
        return set()

    referenced_keys: Set[str] = set()
    dir_keys = {k for k in storage_keys if k.endswith('_hls') or k.endswith('_pages')}
    standard_keys = storage_keys - dir_keys

    # Check directory keys (e.g. *_hls, *_pages) using prefix/ancestor reference check
    for dir_key in dir_keys:
        if is_storage_key_referenced(dir_key, organization_id, exclude_document_ids=exclude_document_ids):
            referenced_keys.add(dir_key)

    chunk_size = 500
    key_list = list(standard_keys)
    for i in range(0, len(key_list), chunk_size):
        chunk = key_list[i:i + chunk_size]
        doc_q = Q(original_storage_key__in=chunk) | Q(storage_key__in=chunk)
        page_q = Q(storage_key__in=chunk)
        referenced_keys.update(
            _fetch_referenced_keys(organization_id, doc_q, page_q, exclude_document_ids)
        )

    return storage_keys - referenced_keys


def safe_delete_storage_file(
    storage_key: str,
    organization_id,
    exclude_document_ids: Optional[Union[List, Set]] = None
) -> bool:
    """
    Safely deletes a physical file from the storage server after confirming that
    no other document records within the organization reference it.
    Returns True if deletion was attempted, or False if skipped due to active references.
    """
    if is_storage_key_referenced(storage_key, organization_id, exclude_document_ids=exclude_document_ids):
        logger.warning(
            "Skipped physical file deletion for %s: key is referenced by other documents in organization %s",
            storage_key, organization_id
        )
        return False

    fileserver_client.delete_file(storage_key)
    return True


def create_document_from_upload(
    requesting_user: User,
    folder: Folder,
    storage_key: str,
    unique_name: str,
    file_size: int,
    content_type: str,
    track_user_quota: bool = True,
) -> Document:
    """
    Creates document records from data about a file already uploaded to the
    file server, and routes it for processing.
    """
    ensure_storage_key_not_claimed(storage_key, requesting_user.organization.id)
    validate_file_content_type_and_extension(unique_name, storage_key, content_type)

    if folder is None:
        folder, _ = Folder.objects.get_or_create(
            organization=requesting_user.organization,
            parent=None,
            name='__root__',
            defaults={'created_by': None}
        )

    # Defensive DB Guard: Generate a unique document name at finalize time.
    # While DocumentUploadRequestView predicts unique_name up front for UI progress,
    # another upload might finish concurrently, or an external API/MCP client might pass
    # the original file name in finalize. This retry loop with inner savepoints prevents UNIQUE constraint 500 DB crashes.
    max_retries = 5
    document = None
    target_name = unique_name

    for attempt in range(max_retries):
        target_name = _get_unique_document_name(requesting_user, folder, unique_name)
        content_type = normalize_content_type(content_type, target_name)
        doc_type = _get_doc_type_from_content_type(content_type, target_name)

        try:
            with transaction.atomic():
                document = Document.objects.create(
                    organization=requesting_user.organization,
                    created_by=requesting_user,
                    name=target_name,
                    folder=folder,
                    status='uploading',
                    type=doc_type,
                    content_type=content_type,
                    original_storage_key=storage_key,
                )
                if track_user_quota:
                    User.objects.filter(pk=requesting_user.pk).update(total_document_size=F('total_document_size') + file_size)
            break
        except IntegrityError:
            if attempt == max_retries - 1:
                raise

    assert document is not None
    version = DocumentVersion.objects.create(
        document=document,
        version_number=1,
        original_storage_key=storage_key,
        storage_key=storage_key,
        content_type=content_type,
        file_size=file_size,
        type=doc_type,
        is_primary=True,
        metadata={'file_name': unique_name},
    )

    # Route for processing
    _route_document_for_processing(
        document=document,
        version=version,
        file_size=file_size,
        content_type=content_type,
    )
    touch_folder_ancestors(document.folder)

    return document


logger = logging.getLogger(__name__)


def _collect_version_storage_keys(version: DocumentVersion) -> Set[str]:
    """
    Collects all physical storage keys associated with a document version,
    including the original file, converted/playlist file, and HLS streaming directory.
    """
    keys = set()
    if version.original_storage_key:
        keys.add(version.original_storage_key)
    if version.storage_key and version.storage_key != version.original_storage_key:
        keys.add(version.storage_key)
        if version.type == 'video' or version.storage_key.endswith('/playlist.m3u8') or '_hls' in version.storage_key:
            hls_dir = os.path.dirname(version.storage_key)
            if hls_dir.endswith('_hls'):
                keys.add(hls_dir)
    elif version.type == 'video' and version.original_storage_key:
        base_path, _ = os.path.splitext(version.original_storage_key)
        hls_dir = f"{base_path}_hls"
        keys.add(hls_dir)
    return keys


def delete_folder_and_contents(folder: Folder):
    """
    Deletes a folder and all its contents (subfolders and documents),
    updates the user's total document size, and deletes associated files
    from storage.
    """
    descendants = folder.get_descendants()
    all_folders_to_delete = [folder] + descendants
    documents_to_delete = Document.objects.filter(folder__in=all_folders_to_delete)

    total_size = documents_to_delete.aggregate(total=Sum('file_size'))['total'] or 0

    storage_keys_to_delete = set()
    versions = DocumentVersion.objects.filter(document__in=documents_to_delete)
    pages = DocumentPage.objects.filter(document_version__in=versions)

    for version in versions:
        storage_keys_to_delete.update(_collect_version_storage_keys(version))

    storage_keys_to_delete.update(
        collect_page_deletion_keys(page.storage_key for page in pages if page.storage_key)
    )

    from sharelinks.models import ExternalSignatureSubmission
    submission_keys = (
        ExternalSignatureSubmission.objects.filter(document__in=documents_to_delete)
        .exclude(storage_key='')
        .values_list('storage_key', flat=True)
    )
    storage_keys_to_delete.update(submission_keys)

    deletion_errors = []
    exclude_doc_ids = list(documents_to_delete.values_list('pk', flat=True))
    keys_to_physically_delete = filter_unreferenced_storage_keys(
        storage_keys_to_delete, folder.organization_id, exclude_document_ids=exclude_doc_ids
    )
    for key in keys_to_physically_delete:
        try:
            fileserver_client.delete_file(key)
        except APIException as e:
            logger.error(f"Failed to delete file {key} from file server: {e}")
            deletion_errors.append(key)

    if deletion_errors:
        raise Exception(f"Failed to delete one or more associated files: {', '.join(deletion_errors)}")

    parent_folder = folder.parent
    with transaction.atomic():
        user = folder.created_by
        if user and total_size > 0:
            User.objects.filter(pk=user.pk).update(
                total_document_size=Greatest(Value(0), F('total_document_size') - total_size)
            )
        # Explicitly delete the documents. This will cascade to versions and pages.
        documents_to_delete.delete()
        folder.delete()
        if parent_folder:
            touch_folder_ancestors(parent_folder)


def delete_document_and_files(document: Document, is_vault: Optional[bool] = None):
    """
    Deletes a document, its versions, pages, and all associated files from storage.
    If is_vault is provided, uses it directly to determine whether to skip decrementing
    personal storage quota, avoiding hierarchy traversal queries on bulk deletions.
    """
    storage_keys_to_delete = set()

    for version in document.versions.all():
        storage_keys_to_delete.update(_collect_version_storage_keys(version))
        storage_keys_to_delete.update(
            collect_page_deletion_keys(
                page.storage_key for page in version.pages.all() if page.storage_key
            )
        )

    for submission in document.external_signature_submissions.all():
        if submission.storage_key:
            storage_keys_to_delete.add(submission.storage_key)

    # Delete files from storage
    deletion_errors = []
    for key in storage_keys_to_delete:
        try:
            safe_delete_storage_file(key, document.organization_id, exclude_document_ids=[document.pk])
        except APIException as e:
            logger.error(f"Failed to delete file {key} from file server: {e}")
            deletion_errors.append(key)

    if deletion_errors:
        # If any file failed to delete, do not delete the DB record.
        # Re-raise an exception to be handled by the calling view.
        raise Exception(f"Failed to delete one or more associated files: {', '.join(deletion_errors)}")

    parent_folder = document.folder
    # Atomically update user's total size and delete the document record
    with transaction.atomic():
        user = document.created_by
        is_vault_doc = is_vault if is_vault is not None else is_dataroom_vault_document(document)
        if user and document.file_size and not is_vault_doc:
            User.objects.filter(pk=user.pk).update(
                total_document_size=Greatest(Value(0), F('total_document_size') - document.file_size)
            )
        # Delete the document record, which will cascade to versions, pages, share links etc.
        document.delete()
        if parent_folder:
            touch_folder_ancestors(parent_folder)


def copy_document(original_doc: Document, user: User) -> Document:
    """
    Creates a copy of a document, including its file in storage and database records.
    """
    if not original_doc.file_size:
        raise APIException("Cannot copy a document with no file size.")

    # 1. Check user quota before doing anything else
    try:
        check_user_quota_on_upload(user=user, new_file_size=original_doc.file_size)
    except QuotaExceededError as e:
        # Re-raise to be handled by the view
        raise e

    # 2. Get unique name for the copy
    new_name = _get_unique_document_name(
        requesting_user=user,
        folder=original_doc.folder,
        original_name=original_doc.name
    )
    norm_content_type = normalize_content_type(original_doc.content_type, new_name)
    doc_type = _get_doc_type_from_content_type(norm_content_type, new_name)

    # 3. Generate new storage key for the copied file
    new_storage_key = generate_storage_key(user.organization.id, new_name)

    # 4. Get the primary version of the original document
    original_primary_version = original_doc.versions.filter(is_primary=True).first()
    if not original_primary_version:
        raise APIException("Original document has no primary version to copy.")

    # TODO: Refactor this to use Asynchronous Copy via Celery to avoid blocking
    # Django/Gunicorn request threads on copying large files (like 1GB videos).
    # 5. Copy the file on the file server
    try:
        fileserver_client.copy_file(
            source_storage_key=original_primary_version.original_storage_key,
            destination_storage_key=new_storage_key,
            file_size=original_doc.file_size
        )
    except APIException as e:
        logger.error(f"Failed to copy file in storage for doc {original_doc.id}: {e}")
        # Re-raise the original exception to preserve the status code.
        raise

    try:
        with transaction.atomic():
            # 6. Create new Document and DocumentVersion records
            new_metadata = original_doc.metadata.copy()
            new_metadata.pop('uploader_info', None)

            new_doc = Document.objects.create(
                organization=original_doc.organization,
                folder=original_doc.folder,
                name=new_name,
                description=original_doc.description,
                status='processing',
                storage_key=new_storage_key,
                original_storage_key=new_storage_key,
                type=doc_type,
                content_type=norm_content_type,
                num_pages=original_doc.num_pages,
                file_size=original_doc.file_size,
                download_only=original_doc.is_download_only,
                assistant_enabled=original_doc.assistant_enabled,
                is_starred=False,
                created_by=user,
                metadata=new_metadata,
            )

            new_version = DocumentVersion.objects.create(
                document=new_doc,
                version_number=1,
                is_primary=True,
                storage_key=new_storage_key,
                original_storage_key=new_storage_key,
                content_type=norm_content_type,
                type=doc_type,
                file_size=original_primary_version.file_size,
                num_pages=original_primary_version.num_pages,
                is_vertical=original_primary_version.is_vertical,
                has_pages=False,
            )

            # 7. Update user's total document size
            User.objects.filter(pk=user.pk).update(
                total_document_size=F('total_document_size') + new_doc.file_size
            )

        # 8. Route for processing
        _route_document_for_processing(
            document=new_doc,
            version=new_version,
            file_size=new_doc.file_size,
            content_type=new_doc.content_type
        )
        touch_folder_ancestors(new_doc.folder)

        return new_doc
    except Exception as e:
        logger.error(f"DB operation failed after file copy for doc {original_doc.id}. Cleaning up file. Error: {e}")
        try:
            fileserver_client.delete_file(new_storage_key)
        except APIException as cleanup_e:
            logger.error(f"Failed to cleanup orphaned file {new_storage_key}: {cleanup_e}")
        raise e


def create_new_document_version(
    document: Document,
    requesting_user: User,
    storage_key: str,
    file_size: int,
    content_type: str,
    file_name: Optional[str] = None,
) -> DocumentVersion:
    """
    Handles creating a new version of a document, routing to the correct
    processing task based on file type and size.
    """
    ensure_storage_key_not_claimed(storage_key, document.organization_id)
    clean_file_name = sanitize_filename(file_name) if file_name else None
    version_filename = resolve_version_filename(document.name, storage_key, clean_file_name)
    validate_file_content_type_and_extension(version_filename, storage_key, content_type)

    content_type = normalize_content_type(content_type, version_filename)
    doc_type = _get_doc_type_from_content_type(content_type, version_filename)

    with transaction.atomic():
        locked_doc = Document.objects.select_for_update().get(pk=document.pk)
        old_file_size = locked_doc.file_size or 0
        is_vault_doc = is_dataroom_vault_document(locked_doc)

        # Compute next version number under row lock to prevent concurrent version number conflicts
        latest_version = locked_doc.versions.order_by('-version_number').first()
        new_version_number = (latest_version.version_number if latest_version else 0) + 1

        if is_vault_doc:
            enforce_dataroom_storage_quota(locked_doc, file_size - old_file_size, lock=True)

        # Update user's total document size for personal documents (vault documents are tracked under datarooms)
        if not is_vault_doc and requesting_user and old_file_size != file_size:
            User.objects.filter(pk=requesting_user.pk).update(
                total_document_size=F('total_document_size') - old_file_size + file_size
            )

        # 2. Clear the current primary. After a promote, this may not be the latest version.
        locked_doc.versions.filter(is_primary=True).update(is_primary=False)

        # 3. Create the new version record
        version_metadata = {}
        if clean_file_name:
            version_metadata['file_name'] = clean_file_name

        new_version = DocumentVersion.objects.create(
            document=locked_doc,
            version_number=new_version_number,
            original_storage_key=storage_key,
            storage_key=storage_key,
            is_primary=True,
            content_type=content_type,
            file_size=file_size,
            type=doc_type,
            metadata=version_metadata,
        )

        # 4. Route for processing
        _route_document_for_processing(
            document=locked_doc,
            version=new_version,
            file_size=file_size,
            content_type=content_type,
            filename=version_filename,
        )

        # Refresh caller's document instance after the locked update so callers have up-to-date attributes
        if document and getattr(document, 'pk', None) == locked_doc.pk:
            document.refresh_from_db()

    return new_version


def process_imported_file(document: Document, file_data: dict, version_id=None):
    """
    Processes a file downloaded from a cloud service, saves it to storage,
    and routes it for further processing (e.g., PDF conversion).
    """
    file_name = file_data['name']
    file_content = file_data['content']  # This is an in-memory file
    file_size = file_data['size']
    etag_or_rev = file_data.get('etag_or_rev', '')

    content_type, _ = mimetypes.guess_type(file_name)
    if not content_type:
        content_type = 'application/octet-stream'

    # 1. Store the file via the file server
    storage_key = generate_storage_key(document.organization.id, file_name)

    try:
        upload_url = fileserver_client.generate_upload_url(storage_key)
        # Ensure we read from the start of the file-like object
        file_content.seek(0)
        upload_response = requests.put(upload_url, data=file_content, timeout=(10, 120))
        upload_response.raise_for_status()
        original_storage_key = storage_key
    except (APIException, requests.exceptions.RequestException) as e:
        logger.error(f"Failed to upload imported file to file server for doc {document.id}: {e}")
        raise

    clean_file_name = sanitize_filename(file_name) if file_name else None
    effective_file_name = clean_file_name or resolve_version_filename(document.name, original_storage_key, None)

    # 2. Re-check quota with actual size under row locks and persist version metadata atomically.
    try:
        with transaction.atomic():
            locked_doc = Document.objects.select_for_update(of=('self',)).select_related('folder').get(pk=document.pk)
            old_file_size = locked_doc.file_size or 0
            is_vault_doc = is_dataroom_vault_document(locked_doc)
            quota_user = None

            if is_vault_doc:
                enforce_dataroom_storage_quota(
                    locked_doc,
                    file_size - old_file_size,
                    lock=True,
                )
            elif locked_doc.created_by_id:
                quota_user = User.objects.select_for_update().get(pk=locked_doc.created_by_id)
                check_user_quota_on_upload(
                    user=quota_user,
                    new_file_size=file_size,
                    document_to_update=locked_doc if old_file_size else None,
                )

            if version_id:
                version = locked_doc.versions.get(id=version_id)
            else:
                version = locked_doc.versions.get(version_number=1)

            version.original_storage_key = original_storage_key
            version.storage_key = original_storage_key
            version.content_type = content_type
            version.type = _get_doc_type_from_content_type(content_type, effective_file_name)
            version.file_size = file_size

            # Store the etag/rev and file_name in version metadata
            if not isinstance(version.metadata, dict):
                version.metadata = {}
            if clean_file_name:
                version.metadata['file_name'] = clean_file_name
            elif 'file_name' in version.metadata:
                version.metadata.pop('file_name', None)

            if 'cloud_import' in version.metadata:
                version.metadata['cloud_import']['etag_or_rev'] = etag_or_rev

            version.save()
            _route_document_for_processing(
                document=locked_doc,
                version=version,
                file_size=file_size,
                content_type=content_type,
                filename=effective_file_name,
            )
            if not is_vault_doc and quota_user and old_file_size != file_size:
                User.objects.filter(pk=quota_user.pk).update(
                    total_document_size=Greatest(Value(0), F('total_document_size') - old_file_size + file_size)
                )
            touch_folder_ancestors(locked_doc.folder)
    except QuotaExceededError:
        logger.warning(
            f"Cloud import for doc {document.id} failed: quota exceeded with actual file size. "
            f"Size: {file_size}."
        )
        # Clean up the file that was just uploaded to our storage
        try:
            fileserver_client.delete_file(original_storage_key)
        except APIException as delete_e:
            logger.error(f"Failed to clean up file {original_storage_key} after quota error: {delete_e}")
        raise
    except Exception:
        # Clean up the uploaded object whenever metadata persistence fails before commit
        try:
            fileserver_client.delete_file(original_storage_key)
        except APIException as delete_e:
            logger.error(f"Failed to clean up file {original_storage_key} after import error: {delete_e}")
        raise

    if document and getattr(document, 'pk', None):
        document.refresh_from_db()


def promote_document_version(document: Document, version: DocumentVersion, requesting_user: User):
    """
    Promotes a specific DocumentVersion to be the active (primary) version of the Document.
    Synchronizes parent Document fields with the promoted version's metadata.
    """
    if version.document != document:
        raise ValidationError("The selected version does not belong to this document.")

    if version.is_primary:
        raise ValidationError("This version is already the active version.")

    new_file_size = version.file_size or 0

    with transaction.atomic():
        # Obtain select_for_update lock on document to prevent concurrency issues.
        # Read old_file_size from the locked row (Rule 1: never read quota-sensitive
        # fields from the un-locked argument before acquiring the lock).
        locked_doc = Document.objects.select_for_update().get(pk=document.pk)
        old_file_size = locked_doc.file_size or 0

        is_vault_doc = is_dataroom_vault_document(locked_doc)

        if not is_vault_doc and requesting_user and new_file_size > old_file_size:
            check_user_quota_on_upload(
                user=requesting_user,
                new_file_size=new_file_size,
                document_to_update=locked_doc
            )
        elif is_vault_doc:
            enforce_dataroom_storage_quota(
                locked_doc,
                new_file_size - old_file_size,
                lock=True,
                action_verb="Promoting"
            )



        # Deactivate all current primary versions
        document.versions.filter(is_primary=True).update(is_primary=False)

        # Activate the chosen version
        version.is_primary = True
        version.save(update_fields=['is_primary', 'updated_at'])

        # Sync fields onto the Document
        locked_doc.file_size = new_file_size
        locked_doc.content_type = version.content_type
        locked_doc.type = version.type
        locked_doc.storage_key = version.storage_key
        locked_doc.original_storage_key = version.original_storage_key
        locked_doc.num_pages = version.num_pages

        # Determine download_only based on render capabilities
        max_preview_file_size_mb = get_dynamic_setting('MAX_PREVIEW_FILE_SIZE_MB')
        max_size_bytes = max_preview_file_size_mb * 1024 * 1024
        is_too_large = new_file_size > max_size_bytes

        if version.type == 'video':
            max_video_size_mb = get_dynamic_setting('MAX_VIDEO_PREVIEW_SIZE_MB')
            max_size_bytes = max_video_size_mb * 1024 * 1024
            is_too_large = new_file_size > max_size_bytes
            is_previewable = settings.ENABLE_VIDEO_PREVIEW and not is_too_large
        else:
            is_previewable = version.type != 'file' and not is_too_large

        locked_doc.download_only = not is_previewable

        # Map version's render_status to Document status
        if version.render_status == DocumentVersion.RENDER_FAILED:
            locked_doc.status = 'error'
            locked_doc.status_message = version.render_error or 'An error occurred during preview generation.'
        elif version.render_status in (DocumentVersion.RENDER_QUEUED, DocumentVersion.RENDER_PROCESSING):
            locked_doc.status = 'processing'
            locked_doc.status_message = 'Generating preview...'
        else:
            locked_doc.status = 'ready'
            locked_doc.status_message = ''

        locked_doc.save()

        # Update user's total document size for personal documents (vault documents are tracked under datarooms)
        if not is_vault_doc and requesting_user and old_file_size != new_file_size:
            User.objects.filter(pk=requesting_user.pk).update(
                total_document_size=F('total_document_size') - old_file_size + new_file_size
            )

    # Since locked_doc was retrieved via select_for_update() as a separate Python object instance,
    # changes made and saved to locked_doc won't be visible on the original 'document' instance
    # passed to this function. Refresh from DB to ensure the caller (e.g. view serializer)
    # receives up-to-date metadata in memory.
    document.refresh_from_db()
    touch_folder_ancestors(document.folder)


def soft_delete_document(document: Document, user: User):
    """Soft deletes a document."""
    document.deleted_at = timezone.now()
    document.deleted_by = user
    document.save(update_fields=['deleted_at', 'deleted_by', 'updated_at'])
    touch_folder_ancestors(document.folder)


def soft_delete_folder(folder: Folder, user: User):
    """
    Soft deletes a folder and all its active contents (subfolders and documents).
    Preserves original deleted_at timestamps on items that were soft deleted earlier.
    """
    now = timezone.now()
    with transaction.atomic():
        descendants = folder.get_descendants()
        all_folders = [folder] + descendants
        
        Folder.objects.active().filter(id__in=[f.id for f in all_folders]).update(
            deleted_at=now,
            deleted_by=user
        )
        Document.objects.active().filter(folder__in=all_folders).update(
            deleted_at=now,
            deleted_by=user
        )
        touch_folder_ancestors(folder.parent)


def restore_item(item, item_type: str, user: User):
    """
    Restores a soft-deleted document or folder.
    Handles naming collisions by appending a numerical copy suffix if needed.
    Rejects restoration if parent folder is in Trash.
    Returns (restored_item, original_name, was_renamed).
    """
    original_name = item.name

    if item_type == 'document':
        if item.folder and item.folder.deleted_at is not None:
            active_replacement = Folder.objects.active().filter(
                parent=item.folder.parent,
                name=item.folder.name,
                organization=item.organization,
                created_by=item.created_by
            ).first()
            if active_replacement:
                item.folder = active_replacement
                item.save(update_fields=['folder', 'updated_at'])
            else:
                raise ValidationError(f"Cannot restore '{item.name}' because parent folder '{item.folder.name}' is in Trash. Restore '{item.folder.name}' first.")
    else:
        if item.parent and item.parent.deleted_at is not None:
            active_parent_replacement = Folder.objects.active().filter(
                parent=item.parent.parent,
                name=item.parent.name,
                organization=item.organization,
                created_by=item.created_by
            ).first()
            if active_parent_replacement:
                item.parent = active_parent_replacement
                item.save(update_fields=['parent', 'updated_at'])
            else:
                raise ValidationError(f"Cannot restore '{item.name}' because parent folder '{item.parent.name}' is in Trash. Restore '{item.parent.name}' first.")

    with transaction.atomic():
        if item_type == 'folder':
            descendants = item.get_descendants()
            all_folders = [item] + descendants

            # Check for active name collision on top-level folder
            if Folder.objects.active().filter(parent=item.parent, name=item.name).exists():
                item.name = _get_unique_folder_name(item.created_by, item.parent, item.name)
                item.save(update_fields=['name', 'updated_at'])

            # Handle duplicate document names within each restoring folder
            def _make_unique_in_set(name: str, existing_names: set, has_extension: bool = True) -> str:
                if name not in existing_names:
                    return name
                if has_extension:
                    base, ext = os.path.splitext(name)
                else:
                    base, ext = name, ""
                counter = 1
                new_name = f"{base} ({counter}){ext}"
                while new_name in existing_names:
                    counter += 1
                    new_name = f"{base} ({counter}){ext}"
                return new_name

            folder_deleted_at = item.deleted_at
            # Only restore subfolders and documents that were soft-deleted together with (or after) this folder.
            # Independently soft-deleted items (deleted_at < folder_deleted_at) remain in Trash.
            folders_to_restore = [f for f in all_folders if f.deleted_at is None or (folder_deleted_at is None or f.deleted_at >= folder_deleted_at)]

            for f in folders_to_restore:
                active_doc_names = set(Document.objects.active().filter(folder=f).values_list('name', flat=True))
                doc_filter = {'folder': f}
                if folder_deleted_at is not None:
                    doc_filter['deleted_at__gte'] = folder_deleted_at
                deleted_docs = list(
                    Document.objects.deleted().filter(**doc_filter).order_by('created_at', 'id')
                )

                for doc in deleted_docs:
                    if doc.name in active_doc_names:
                        doc.name = _make_unique_in_set(doc.name, active_doc_names, has_extension=True)
                        doc.save(update_fields=['name', 'updated_at'])
                    active_doc_names.add(doc.name)

            f_filter = {'id__in': [f.id for f in folders_to_restore]}
            if folder_deleted_at is not None:
                f_filter['deleted_at__gte'] = folder_deleted_at
            Folder.objects.deleted().filter(**f_filter).update(
                deleted_at=None,
                deleted_by=None
            )

            d_filter = {'folder__in': folders_to_restore}
            if folder_deleted_at is not None:
                d_filter['deleted_at__gte'] = folder_deleted_at
            Document.objects.deleted().filter(**d_filter).update(
                deleted_at=None,
                deleted_by=None
            )
            item.refresh_from_db()
            touch_folder_ancestors(item.parent)
            touch_folder_ancestors(item)
        else:
            if Document.objects.active().filter(folder=item.folder, name=item.name).exists():
                item.name = _get_unique_document_name(item.created_by, item.folder, item.name)

            item.deleted_at = None
            item.deleted_by = None
            item.save(update_fields=['name', 'deleted_at', 'deleted_by', 'updated_at'])
            item.refresh_from_db()
            touch_folder_ancestors(item.folder)

        was_renamed = (item.name != original_name)
        return item, original_name, was_renamed


def empty_trash(user: User):
    """
    Permanently hard-deletes all soft-deleted items in the user's trash.
    Iterates root-level soft-deleted folders first, then orphaned soft-deleted docs.
    """
    with transaction.atomic():
        root_deleted_folders = Folder.objects.deleted().filter(
            deleted_by=user
        ).filter(
            Q(parent__isnull=True) | Q(parent__deleted_at__isnull=True)
        )
        for folder in list(root_deleted_folders):
            delete_folder_and_contents(folder)

        orphan_deleted_docs = Document.objects.deleted().filter(
            deleted_by=user
        ).filter(
            Q(folder__isnull=True) | Q(folder__deleted_at__isnull=True)
        )
        for doc in list(orphan_deleted_docs):
            delete_document_and_files(doc)
