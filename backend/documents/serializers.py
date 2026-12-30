from django.utils.translation import gettext_lazy as _
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from .models import (Document, DocumentPage, DocumentVersion, Folder)
from .services import _get_unique_folder_name, can_user_modify_document


def _serialize_version_paperless_archive(version, document, request) -> dict | None:
    """
    Serializes the latest PaperlessArchiveJob for a DocumentVersion without importing
    `integrations` directly. Strictly gated to users permitted to manage the document.
    """
    if version is None or document is None:
        return None
    if request and hasattr(request, 'user') and request.user and request.user.is_authenticated:
        if not can_user_modify_document(request.user, document):
            return None

    prefetched = getattr(version, '_prefetched_objects_cache', {})
    if 'paperless_archive_jobs' in prefetched:
        jobs = list(prefetched['paperless_archive_jobs'])
        latest = jobs[0] if jobs else None
    else:
        manager = getattr(version, 'paperless_archive_jobs', None)
        latest = manager.order_by('-created_at').first() if manager is not None else None

    if latest is None:
        return None

    org = getattr(document, 'organization', None)
    try:
        conn = getattr(org, 'paperless_connection', None) if org is not None else None
    except Exception:
        conn = None
    base_url = getattr(conn, 'base_url', '') if conn is not None else ''
    cleaned_base = (base_url or '').strip().rstrip('/')
    doc_url = None
    if latest.paperless_document_id and cleaned_base.startswith(('http://', 'https://')):
        doc_url = f"{cleaned_base}/documents/{latest.paperless_document_id}/details"

    return {
        'id': str(latest.id),
        'status': latest.status,
        'paperless_task_id': latest.paperless_task_id or '',
        'paperless_document_id': latest.paperless_document_id,
        'paperless_document_url': doc_url,
        'error_message': latest.error_message or '',
        'metadata_snapshot': latest.metadata_snapshot or {},
        'archived_at': latest.archived_at.isoformat() if latest.archived_at else None,
        'created_at': latest.created_at.isoformat() if latest.created_at else None,
        'updated_at': latest.updated_at.isoformat() if latest.updated_at else None,
    }


class EnsureFolderPathsSerializer(serializers.Serializer):
    """
    Serializer for validating paths for the ensure-paths endpoint.
    """
    paths = serializers.ListField(
        child=serializers.CharField(max_length=1024, allow_blank=False),
        allow_empty=False
    )
    parent_path = serializers.CharField(
        max_length=1024, allow_blank=True, required=False, allow_null=True
    )


class FolderSerializer(serializers.ModelSerializer):
    ancestors = serializers.SerializerMethodField()
    created_by = serializers.SerializerMethodField()
    synced_datarooms = serializers.SerializerMethodField()

    class Meta:
        model = Folder
        fields = [
            'id', 'name', 'parent', 'organization', 'created_at', 'updated_at',
            'ancestors', 'is_starred', 'created_by', 'synced_datarooms'
        ]
        read_only_fields = [
            'id', 'organization', 'created_at', 'updated_at',
            'ancestors', 'created_by', 'synced_datarooms'
        ]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_synced_datarooms(self, obj) -> list[dict]:
        synced_map = self.context.get('synced_datarooms_map')
        if not synced_map:
            return []
        return synced_map.get(str(obj.id), [])

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_created_by(self, obj):
        if obj.created_by:
            return {
                'id': str(obj.created_by.id),
                'name': obj.created_by.name,
                'email': obj.created_by.email,
                'avatar_url': getattr(obj.created_by, 'avatar_url', None),
            }
        return None

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_ancestors(self, obj):
        """
        Returns a list of ancestor folders, from the root down to the
        immediate parent. Excludes the invisible __root__ folder.
        """
        folder_parent_map = self.context.get('folder_parent_map')
        if folder_parent_map is not None:
            ancestors = []
            visited = set()
            node_id = str(obj.parent_id) if obj.parent_id else None
            while node_id and node_id not in visited:
                visited.add(node_id)
                parent_node = folder_parent_map.get(node_id)
                if not parent_node or parent_node['name'] == '__root__':
                    break
                ancestors.append({'id': str(parent_node['id']), 'name': parent_node['name']})
                parent_id = parent_node.get('parent_id')
                node_id = str(parent_id) if parent_id else None
            return list(reversed(ancestors))

        ancestors = []
        visited = set()
        parent = obj.parent
        while parent and parent.name != '__root__':
            if str(parent.id) in visited:
                break
            visited.add(str(parent.id))
            ancestors.append({'id': str(parent.id), 'name': parent.name})
            parent = parent.parent
        return list(reversed(ancestors))

    def validate(self, data):
        """
        Manually enforce uniqueness for a folder's name within its parent,
        accounting for the invisible __root__ folder, and prevent cycle loops.
        """
        request = self.context.get('request')
        if not request or not hasattr(request, 'user'):
            return data

        organization = request.user.organization
        name = data.get('name', self.instance.name if self.instance else None)

        RESERVED_FOLDER_NAMES = {"__root__", "__datarooms__"}
        if name and name.strip() in RESERVED_FOLDER_NAMES:
            raise serializers.ValidationError({
                'name': _("This folder name is reserved by the system.")
            })

        # Prevent self-referencing or cyclic folder hierarchy
        if self.instance and 'parent' in data:
            new_parent = data.get('parent')
            if new_parent:
                if str(new_parent.id) == str(self.instance.id):
                    raise serializers.ValidationError({
                        'parent': "A folder cannot be its own parent."
                    })
                visited = {str(self.instance.id)}
                curr = new_parent
                while curr:
                    if str(curr.id) in visited:
                        raise serializers.ValidationError({
                            'parent': "Cannot move a folder into itself or one of its subfolders."
                        })
                    visited.add(str(curr.id))
                    curr = curr.parent

        # On update, parent might not be in payload. We get it from instance.
        parent = data.get('parent', self.instance.parent if self.instance else None)

        if parent is None:
            # If no parent is specified, the logical parent is the invisible root.
            try:
                parent = Folder.objects.get_root_for_org(organization)
            except Folder.DoesNotExist:
                raise serializers.ValidationError({
                    'non_field_errors': [
                        "A server configuration error occurred: organization root folder is missing."
                    ]
                })

        # On folder creation, we auto-rename if a duplicate exists.
        # On folder update, we want to raise an error if the new name is a duplicate.
        if self.instance:
            queryset = Folder.objects.filter(
                created_by=request.user, parent=parent, name=name
            ).exclude(pk=self.instance.pk)

            if queryset.exists():
                raise serializers.ValidationError({
                    'name': _("A folder with this name already exists in this location.")
                })
        return data

    def create(self, validated_data):
        # organization and created_by are passed from FolderViewSet.perform_create
        organization = validated_data['organization']
        parent = validated_data.get('parent')
        original_name = validated_data['name']

        if parent is None:
            try:
                parent = Folder.objects.get_root_for_org(organization)
                validated_data['parent'] = parent
            except Folder.DoesNotExist:
                raise serializers.ValidationError("Organization root folder is missing.")

        unique_name = _get_unique_folder_name(
            created_by=validated_data['created_by'],
            parent_folder=parent,
            original_name=original_name
        )
        validated_data['name'] = unique_name

        return super().create(validated_data)


class DocumentPageSerializer(serializers.ModelSerializer):
    class Meta:
        model = DocumentPage
        fields = ['id', 'page_number', 'storage_key', 'created_at']
        read_only_fields = fields


class DocumentVersionSerializer(serializers.ModelSerializer):
    pages = DocumentPageSerializer(many=True, read_only=True)
    cloud_import = serializers.SerializerMethodField()
    file_name = serializers.SerializerMethodField()

    class Meta:
        model = DocumentVersion
        fields = [
            'id', 'version_number', 'file_name', 'file_size', 'num_pages',
            'is_primary', 'has_pages', 'render_status', 'render_error',
            'pages', 'cloud_import', 'created_at'
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_file_name(self, obj) -> str:
        return obj.get_filename()

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_paperless_archive(self, obj) -> dict | None:
        prefetched = getattr(obj, '_prefetched_objects_cache', {})
        primary_version = None
        if 'versions' in prefetched:
            for ver in prefetched['versions']:
                if getattr(ver, 'is_primary', False):
                    primary_version = ver
                    break
        else:
            primary_version = obj.versions.filter(is_primary=True).first()
        return _serialize_version_paperless_archive(primary_version, obj, self.context.get('request'))

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_cloud_import(self, obj) -> dict:
        """
        Exposes display-safe cloud import details. Raw metadata is filtered
        to prevent leaking sensitive connection details (e.g. connection_id).
        """
        if isinstance(obj.metadata, dict):
            ci = obj.metadata.get('cloud_import')
            if isinstance(ci, dict):
                return {
                    'provider': ci.get('provider'),
                    'provider_display': ci.get('provider_display'),
                    'file_name': ci.get('file_name'),
                    'file_path': ci.get('file_path') or ci.get('file_id'),
                }
        return None


class DocumentVersionListSerializer(serializers.ModelSerializer):
    cloud_import = serializers.SerializerMethodField()
    file_name = serializers.SerializerMethodField()

    class Meta:
        model = DocumentVersion
        fields = [
            'id', 'version_number', 'file_name', 'file_size', 'num_pages',
            'is_primary', 'has_pages', 'render_status', 'render_error',
            'cloud_import', 'created_at'
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_file_name(self, obj) -> str:
        return obj.get_filename()

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_paperless_archive(self, obj) -> dict | None:
        prefetched = getattr(obj, '_prefetched_objects_cache', {})
        primary_version = None
        if 'versions' in prefetched:
            for ver in prefetched['versions']:
                if getattr(ver, 'is_primary', False):
                    primary_version = ver
                    break
        else:
            primary_version = obj.versions.filter(is_primary=True).first()
        return _serialize_version_paperless_archive(primary_version, obj, self.context.get('request'))

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_cloud_import(self, obj) -> dict:
        """
        Exposes display-safe cloud import details. Raw metadata is filtered
        to prevent leaking sensitive connection details (e.g. connection_id).
        """
        if isinstance(obj.metadata, dict):
            ci = obj.metadata.get('cloud_import')
            if isinstance(ci, dict):
                return {
                    'provider': ci.get('provider'),
                    'provider_display': ci.get('provider_display'),
                    'file_name': ci.get('file_name'),
                    'file_path': ci.get('file_path') or ci.get('file_id'),
                }
        return None


class DocumentSerializer(serializers.ModelSerializer):
    versions = DocumentVersionSerializer(many=True, read_only=True)
    share_links = serializers.SerializerMethodField()
    uploader_info = serializers.SerializerMethodField()
    share_link_view_count = serializers.SerializerMethodField()
    cloud_import = serializers.SerializerMethodField()
    paperless_archive = serializers.SerializerMethodField()
    download_only = serializers.BooleanField(source='is_download_only', read_only=True)
    folder = FolderSerializer(read_only=True)

    created_by_user = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = [
            'id', 'organization', 'folder', 'name', 'description', 'status',
            'status_message', 'storage_key', 'original_storage_key', 'type', 'content_type',
            'num_pages', 'file_size', 'download_only', 'assistant_enabled', 'is_starred', 'created_by',
            'created_by_user',
            'created_at', 'updated_at', 'versions', 'share_links', 'uploader_info', 'share_link_view_count',
            'cloud_import', 'paperless_archive'
        ]
        read_only_fields = [
            'id', 'organization', 'folder', 'status', 'status_message',
            'storage_key', 'original_storage_key', 'type', 'content_type',
            'num_pages', 'file_size', 'download_only',
            'created_by', 'created_by_user', 'created_at', 'updated_at',
        ]

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_created_by_user(self, instance):
        if instance.created_by:
            return {
                'id': str(instance.created_by.id),
                'name': instance.created_by.name,
                'email': instance.created_by.email,
                'avatar_url': getattr(instance.created_by, 'avatar_url', None),
            }
        return None

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_share_links(self, instance):
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user and request.user.is_authenticated:
            user = request.user
            is_owner = instance.created_by_id == user.id
            is_admin = getattr(user, 'role', '') == 'admin' and instance.organization_id == user.organization_id
            if not (is_owner or is_admin):
                return []

        from sharelinks.serializers import ShareLinkSerializer
        # The 'share_links' related manager is often prefetched in the viewset,
        # so this should be efficient.
        if hasattr(instance, '_prefetched_objects_cache') and 'share_links' in instance._prefetched_objects_cache:
            links = sorted(instance._prefetched_objects_cache['share_links'], key=lambda l: l.created_at, reverse=True)
        else:
            links = instance.share_links.order_by('-created_at')
        return ShareLinkSerializer(links, many=True, context=self.context).data

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_uploader_info(self, obj) -> dict:
        return obj.metadata.get('uploader_info', None)

    @extend_schema_field(serializers.IntegerField())
    def get_share_link_view_count(self, obj) -> int:
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user and request.user.is_authenticated:
            user = request.user
            is_owner = obj.created_by_id == user.id
            is_admin = getattr(user, 'role', '') == 'admin' and obj.organization_id == user.organization_id
            if not (is_owner or is_admin):
                return 0

        annotated_count = getattr(obj, 'share_link_view_count', None)
        if annotated_count is not None:
            return annotated_count

        from sharelinks.models import ViewSession
        return ViewSession.objects.filter(share_link__document=obj).count()

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_paperless_archive(self, obj) -> dict | None:
        prefetched = getattr(obj, '_prefetched_objects_cache', {})
        primary_version = None
        if 'versions' in prefetched:
            for ver in prefetched['versions']:
                if getattr(ver, 'is_primary', False):
                    primary_version = ver
                    break
        else:
            primary_version = obj.versions.filter(is_primary=True).first()
        return _serialize_version_paperless_archive(primary_version, obj, self.context.get('request'))

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_cloud_import(self, obj) -> dict:
        """
        Exposes display-safe cloud import details from the active primary version.
        Raw metadata is filtered to prevent leaking sensitive connection details (e.g. connection_id).
        """
        # Retrieve the currently active/primary version
        primary_version = obj.versions.filter(is_primary=True).first()
        if primary_version and isinstance(primary_version.metadata, dict):
            ci = primary_version.metadata.get('cloud_import')
            if isinstance(ci, dict):
                return {
                    'provider': ci.get('provider'),
                    'provider_display': ci.get('provider_display'),
                    'file_name': ci.get('file_name'),
                    'file_path': ci.get('file_path') or ci.get('file_id'),
                    'file_id': ci.get('file_id'),
                    'etag_or_rev': ci.get('etag_or_rev'),
                }
        return None

    def validate(self, data):
        data = super().validate(data)
        request = self.context.get('request')
        if not request or not request.user:
            return data

        name = data.get('name')
        if self.instance and name:
            folder = self.instance.folder
            queryset = Document.objects.filter(
                created_by=self.instance.created_by,
                folder=folder,
                name=name,
                deleted_at__isnull=True
            ).exclude(pk=self.instance.pk)

            if queryset.exists():
                raise serializers.ValidationError({
                    'name': _("A document with this name already exists in this location.")
                })

        return data

    def create(self, validated_data):
        request = self.context['request']
        # Automatically assign the user's organization and the user
        validated_data['organization'] = request.user.organization
        validated_data['created_by'] = request.user
        if 'folder' not in validated_data or validated_data['folder'] is None:
            validated_data['folder'] = Folder.objects.get_root_for_org(request.user.organization)
        return super().create(validated_data)


class TrashItemSerializer(serializers.Serializer):
    id = serializers.CharField()
    name = serializers.CharField()
    item_type = serializers.CharField()
    file_type = serializers.CharField(allow_null=True)
    size = serializers.IntegerField(allow_null=True)
    deleted_at = serializers.DateTimeField()
    deleted_by_id = serializers.CharField()
    parent_name = serializers.CharField(allow_null=True)
    parent_id = serializers.CharField(allow_null=True)
    view_count = serializers.IntegerField()


class TrashRestoreResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()
    id = serializers.CharField()
    name = serializers.CharField()
    original_name = serializers.CharField()
    was_renamed = serializers.BooleanField()


class SyncFolderToDataroomsSerializer(serializers.Serializer):
    dataroom_folder_ids = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_null=True,
    )
