import re
from datetime import datetime
from urllib.parse import urljoin

from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.models import Organization
from datarooms.models import Dataroom
from documents.models import sanitize_filename
from documents.services import can_user_modify_document, is_dataroom_vault_document
from .audience import normalize_entries
from .models import (DataroomVisit, ExternalSignatureSubmission, PageView, ShareLink,
                     QnAMessage, QnAThread,
                     ShareLinkDataroomSetting, ShareLinkTemplate, Viewer,
                     ViewSession, LinkClick, NDAAcceptance)
from .services import (MANAGER_EMAIL_METHODS,
                       _get_unique_dataroom_share_link_name,
                       _get_unique_share_link_name,
                       can_reuse_persistent_viewer_nda,
                       can_user_edit_share_link,
                       can_user_manage_share_link,
                       is_active_link_manager_by_id)

WATERMARKABLE_DOCUMENT_TYPES = {'pdf', 'document', 'image'}


class RecordVisitSerializer(serializers.Serializer):
    dataroom_document_id = serializers.CharField(required=False, allow_null=True)
    dataroom_folder_id = serializers.CharField(required=False, allow_null=True)

    def validate(self, data):
        doc_id = data.get('dataroom_document_id')
        folder_id = data.get('dataroom_folder_id')

        if not doc_id and not folder_id:
            raise serializers.ValidationError("Either 'dataroom_document_id' or 'dataroom_folder_id' must be provided.")
        if doc_id and folder_id:
            raise serializers.ValidationError("Only one of 'dataroom_document_id' or 'dataroom_folder_id' can be provided.")
        return data


class PageViewSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()

    class Meta:
        model = PageView
        fields = [
            'page_number', 'duration_seconds', 'url', 'created_at', 'media_type',
            'video_start_time', 'video_end_time', 'video_volume', 'is_fullscreen', 'playback_speed',
            'scroll_percentage'
        ]

    def get_url(self, obj) -> str | None:
        pages_map = self.context.get('pages_map')
        if not pages_map:
            return None

        # Resolve target document id:
        # 1. Check Dataroom visit document id
        visit = getattr(obj, 'dataroom_visit', None)
        doc_id = getattr(visit, 'dataroom_document_id', None)

        # 2. Fall back to direct ViewSession share link document id
        if not doc_id:
            session = getattr(obj, 'view_session', None)
            link = getattr(session, 'share_link', None)
            doc_id = getattr(link, 'document_id', None)

        if not doc_id:
            return None

        doc_pages = pages_map.get(str(doc_id))
        return doc_pages.get(obj.page_number) if doc_pages else None


class LinkClickSerializer(serializers.ModelSerializer):
    class Meta:
        model = LinkClick
        fields = ['id', 'url', 'page_number', 'clicked_at']
        read_only_fields = ['id', 'clicked_at']


class DataroomVisitSerializer(serializers.ModelSerializer):
    dataroom_document_name = serializers.SerializerMethodField()
    dataroom_document_type = serializers.SerializerMethodField()
    dataroom_folder_name = serializers.SerializerMethodField()
    item_type = serializers.CharField(read_only=True)
    item_name = serializers.CharField(read_only=True)
    item_path = serializers.CharField(read_only=True)
    item_status = serializers.SerializerMethodField()
    page_views = PageViewSerializer(many=True, read_only=True)
    link_clicks = LinkClickSerializer(many=True, read_only=True)

    class Meta:
        model = DataroomVisit
        fields = [
            'id', 'visited_at', 'downloaded_at', 'dataroom_document_id', 'dataroom_folder_id',
            'dataroom_document_name', 'dataroom_document_type', 'dataroom_folder_name',
            'item_type', 'item_name', 'item_path', 'item_status',
            'page_views', 'link_clicks'
        ]
        read_only_fields = [
            'id', 'visited_at', 'downloaded_at', 'item_type', 'item_name', 'item_path', 'item_status'
        ]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_dataroom_document_name(self, obj) -> str | None:
        # Prefer live item name if exists, fallback to snapshot name
        if obj.dataroom_document:
            if obj.dataroom_document.name:
                return obj.dataroom_document.name
            if obj.dataroom_document.document:
                return obj.dataroom_document.document.name
        if obj.item_type == 'document' or not obj.item_type:
            return obj.item_name or None
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_dataroom_document_type(self, obj) -> str | None:
        if obj.dataroom_document and obj.dataroom_document.document:
            return obj.dataroom_document.document.type
        if obj.item_type == 'document' or not obj.item_type:
            return obj.document_type or None
        return None

    def _get_root_dataroom(self, obj):
        if obj.item_path == '/' and not obj.dataroom_folder_id:
            view_session = getattr(obj, 'view_session', None)
            share_link = getattr(view_session, 'share_link', None)
            return getattr(share_link, 'dataroom', None)
        return None

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_dataroom_folder_name(self, obj) -> str | None:
        if obj.dataroom_folder:
            return obj.dataroom_folder.name
        root_dataroom = self._get_root_dataroom(obj)
        if root_dataroom:
            return root_dataroom.name
        if obj.item_type == 'folder':
            return obj.item_name or None
        return None

    @extend_schema_field(serializers.CharField())
    def get_item_status(self, obj) -> str:
        """Returns 'active', 'deleted', or 'renamed'."""
        if obj.item_type == 'folder' or (not obj.item_type and obj.dataroom_folder_id):
            if not obj.dataroom_folder:
                if obj.item_path == '/' and not obj.dataroom_folder_id:
                    root_dataroom = self._get_root_dataroom(obj)
                    if not root_dataroom:
                        return 'deleted'
                    if obj.item_name and root_dataroom.name != obj.item_name:
                        return 'renamed'
                    return 'active'
                return 'deleted'
            if obj.item_name and obj.dataroom_folder.name != obj.item_name:
                return 'renamed'
            return 'active'

        # Document
        if not obj.dataroom_document:
            return 'deleted'
        current_name = obj.dataroom_document.name or (
            obj.dataroom_document.document.name if obj.dataroom_document.document else ''
        )
        if obj.item_name and current_name and current_name != obj.item_name:
            return 'renamed'
        return 'active'


class ShareLinkDataroomSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShareLinkDataroomSetting
        fields = ['id', 'dataroom_document', 'dataroom_folder', 'is_visible', 'allow_download', 'enable_watermark']


class ShareLinkDataroomSettingUpdateSerializer(serializers.Serializer):
    id = serializers.CharField()
    is_visible = serializers.BooleanField(required=False)
    allow_download = serializers.BooleanField(required=False)
    enable_watermark = serializers.BooleanField(required=False)

    def validate(self, data):
        # Ensure at least one setting is being updated
        if not any(k in data for k in ['is_visible', 'allow_download', 'enable_watermark']):
            raise serializers.ValidationError("At least one setting (is_visible, allow_download, enable_watermark) must be provided for an update.")
        return data


class BaseViewSessionSerializer(serializers.ModelSerializer):
    """
    Base serializer for ViewSession models.
    Encapsulates common session metadata (viewer, IP geo-location, duration, completion rate,
    timestamps, is_owner_view flag) and viewer binding logic across all session contexts.
    """
    share_link_name = serializers.CharField(source='share_link.name', read_only=True)
    is_owner_view = serializers.SerializerMethodField()
    forwarded_from_email = serializers.CharField(source='forwarded_from.viewer_email', read_only=True, default=None)
    forwarded_from_viewed_at = serializers.DateTimeField(source='forwarded_from.viewed_at', read_only=True, default=None)

    class Meta:
        model = ViewSession
        fields = [
            'id', 'share_link', 'viewer', 'viewer_email', 'share_link_name',
            'ip_address', 'user_agent', 'country', 'city', 'latitude', 'longitude',
            'duration_seconds', 'completion_rate', 'viewed_at', 'downloaded_at',
            'is_owner_view', 'email_verification_method',
            'forwarded_from', 'forwarded_from_email', 'forwarded_from_viewed_at',
        ]
        read_only_fields = fields

    def get_is_owner_view(self, obj) -> bool:
        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user.is_authenticated:
            return (obj.viewer_email or '').strip().lower() == request.user.email.strip().lower()
        return False

    def create(self, validated_data):
        email = validated_data.get('viewer_email')
        share_link = validated_data.get('share_link')

        if email and share_link:
            # The organization is derived from the document or dataroom being shared
            if share_link.document:
                organization = share_link.document.organization
            elif share_link.dataroom:
                organization = share_link.dataroom.organization
            else:
                # Should not happen due to model constraints
                return super().create(validated_data)

            email = email.strip().lower()
            viewer, _ = Viewer.objects.get_or_create(
                organization=organization,
                email=email
            )
            # Associate the view with the identified viewer
            validated_data['viewer'] = viewer

        return super().create(validated_data)


class DocumentViewSessionSerializer(BaseViewSessionSerializer):
    """
    Specialized serializer for direct Document view sessions.
    Used by:
      - GET /api/v1/documents/{id}/view_sessions/
      - GET /api/v1/sharelinks/{id}/view_sessions/ (when target is a Document)

    Includes single-document metrics: flat page_views (with preview thumbnails)
    and link_clicks, while omitting dataroom-specific fields (e.g., dataroom_visits).
    """
    document_id = serializers.CharField(source='share_link.document.id', read_only=True)
    document_name = serializers.CharField(source='share_link.document.name', read_only=True)
    document_type = serializers.CharField(source='share_link.document.type', read_only=True, default=None)
    page_views = PageViewSerializer(many=True, read_only=True)
    link_clicks = LinkClickSerializer(many=True, read_only=True)

    class Meta(BaseViewSessionSerializer.Meta):
        fields = BaseViewSessionSerializer.Meta.fields + [
            'document_id', 'document_name', 'document_type',
            'page_views', 'link_clicks'
        ]
        read_only_fields = fields


class DataroomViewSessionSerializer(BaseViewSessionSerializer):
    """
    Specialized serializer for Dataroom activity log sessions.
    Used by:
      - GET /api/v1/datarooms/{id}/view_sessions/
      - GET /api/v1/sharelinks/{id}/view_sessions/ (when target is a Dataroom)

    Focuses on hierarchical folder and document navigation (dataroom_visits), where each visit
    contains its own scoped page_views, while preserving session-level link_clicks and completion_rate.
    """
    dataroom_id = serializers.CharField(source='share_link.dataroom.id', read_only=True, default=None)
    dataroom_name = serializers.CharField(source='share_link.dataroom.name', read_only=True, default=None)
    dataroom_visits = DataroomVisitSerializer(many=True, read_only=True)
    link_clicks = LinkClickSerializer(many=True, read_only=True)

    class Meta(BaseViewSessionSerializer.Meta):
        fields = BaseViewSessionSerializer.Meta.fields + [
            'dataroom_id', 'dataroom_name', 'dataroom_visits', 'link_clicks'
        ]
        read_only_fields = fields


class ViewSessionSerializer(BaseViewSessionSerializer):
    """
    Universal / polymorphic ViewSession serializer (superset of all fields).
    Used by:
      - POST /api/v1/view-sessions/ (polymorphic session creation write endpoint)
      - GET /api/v1/analytics/view-sessions/ (global analytics where sessions mix docs and datarooms)
      - Detail and legacy endpoints requiring full schema backward compatibility.
    """
    page_views = PageViewSerializer(many=True, read_only=True)
    dataroom_visits = DataroomVisitSerializer(many=True, read_only=True)
    link_clicks = LinkClickSerializer(many=True, read_only=True)
    document_id = serializers.CharField(source='share_link.document.id', read_only=True)
    document_name = serializers.CharField(source='share_link.document.name', read_only=True)
    document_type = serializers.CharField(source='share_link.document.type', read_only=True, default=None)
    dataroom_id = serializers.CharField(source='share_link.dataroom.id', read_only=True, default=None)
    dataroom_name = serializers.CharField(source='share_link.dataroom.name', read_only=True, default=None)
    ref = serializers.CharField(write_only=True, required=False, allow_blank=True, allow_null=True)

    class Meta(BaseViewSessionSerializer.Meta):
        fields = [
            'id', 'share_link', 'viewer', 'viewer_email', 'share_link_name', 'document_id', 'document_name', 'document_type',
            'dataroom_id', 'dataroom_name', 'ip_address', 'user_agent', 'country', 'city', 'latitude', 'longitude', 'duration_seconds',
            'completion_rate', 'viewed_at', 'page_views', 'dataroom_visits', 'link_clicks', 'is_owner_view', 'downloaded_at',
            'email_verification_method', 'forwarded_from', 'forwarded_from_email', 'forwarded_from_viewed_at',
            'referral_token', 'ref',
        ]
        read_only_fields = [
            'id', 'viewer', 'duration_seconds', 'completion_rate', 'viewed_at', 'ip_address', 'user_agent',
            'share_link_name', 'document_id', 'document_name', 'document_type', 'dataroom_id', 'dataroom_name',
            'country', 'city', 'latitude', 'longitude', 'page_views', 'dataroom_visits', 'link_clicks',
            'is_owner_view', 'downloaded_at', 'email_verification_method',
            'forwarded_from', 'forwarded_from_email', 'forwarded_from_viewed_at', 'referral_token',
        ]

    def validate_ref(self, value):
        cleaned = (value or '').strip()
        if not cleaned or len(cleaned) > 16:
            return None
        return cleaned

    def create(self, validated_data):
        validated_data.pop('ref', None)
        return super().create(validated_data)


class ViewerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Viewer
        fields = ['id', 'organization', 'email', 'created_at']
        read_only_fields = ['id', 'organization', 'created_at']

    def create(self, validated_data):
        request = self.context.get('request')
        if request and hasattr(request, 'user') and getattr(request.user, 'organization', None):
            validated_data['organization'] = request.user.organization
        else:
            raise serializers.ValidationError({"organization": "Organization context is required."})
        return super().create(validated_data)


class PageViewRecordSerializer(serializers.ModelSerializer):
    """
    Serializer for validating and creating PageView records from tracking data.
    """
    view_session = serializers.PrimaryKeyRelatedField(
        queryset=ViewSession.objects.select_related('share_link__document').all()
    )
    dataroom_visit = serializers.PrimaryKeyRelatedField(
        queryset=DataroomVisit.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = PageView
        fields = [
            'view_session', 'page_number', 'duration_seconds', 'dataroom_visit', 'media_type',
            'video_start_time', 'video_end_time', 'video_volume', 'is_fullscreen', 'playback_speed',
            'scroll_percentage'
        ]
        extra_kwargs = {
            'page_number': {'min_value': 1, 'max_value': 100000},
            'scroll_percentage': {'min_value': 0, 'max_value': 100},
            'duration_seconds': {'min_value': 0, 'max_value': 86400},
            'video_volume': {'min_value': 0, 'max_value': 100},
            'video_start_time': {'min_value': 0.0, 'max_value': 86400.0},
            'video_end_time': {'min_value': 0.0, 'max_value': 86400.0},
            'playback_speed': {'min_value': 0.1, 'max_value': 16.0},
        }

    def validate(self, data):
        view_session = data.get('view_session')
        dataroom_visit = data.get('dataroom_visit')

        if dataroom_visit and view_session:
            if dataroom_visit.view_session != view_session:
                raise serializers.ValidationError(
                    {"dataroom_visit": "This document visit does not belong to the provided view session."}
                )
        return data

    def create(self, validated_data):
        view_session = validated_data.get('view_session')
        dataroom_visit = validated_data.get('dataroom_visit')

        doc_type = 'document'
        if dataroom_visit and dataroom_visit.dataroom_document:
            doc_type = dataroom_visit.dataroom_document.document.type
        elif view_session and view_session.share_link.document:
            doc_type = view_session.share_link.document.type

        # Normalize doc_type to media_type
        if doc_type == 'video':
            validated_data['media_type'] = 'video'
        elif doc_type == 'audio':
            validated_data['media_type'] = 'audio'
        elif doc_type == 'markdown':
            validated_data['media_type'] = 'markdown'
        elif doc_type == 'spreadsheet':
            validated_data['media_type'] = 'spreadsheet'
        else:
            validated_data['media_type'] = 'document'

        return super().create(validated_data)


class LinkClickRecordSerializer(serializers.ModelSerializer):
    """
    Serializer for validating and creating LinkClick records from tracking data.
    """
    view_session = serializers.PrimaryKeyRelatedField(
        queryset=ViewSession.objects.select_related('share_link__document').all()
    )
    dataroom_visit = serializers.PrimaryKeyRelatedField(
        queryset=DataroomVisit.objects.all(), required=False, allow_null=True
    )

    class Meta:
        model = LinkClick
        fields = ['view_session', 'dataroom_visit', 'url', 'page_number']
        extra_kwargs = {
            'page_number': {'min_value': 1, 'max_value': 100000},
            'url': {'max_length': 2048},
        }

    def validate(self, data):
        view_session = data.get('view_session')
        dataroom_visit = data.get('dataroom_visit')
        url = data.get('url')

        if view_session:
            link = view_session.share_link
            if not link.is_active or (link.expires_at and link.expires_at < timezone.now()):
                raise serializers.ValidationError(
                    {"view_session": "The associated share link is inactive or expired."}
                )

        if url:
            cleaned_url = re.sub(r'[\x00-\x1F\x7F-\x9F]', '', url.strip())
            if not (cleaned_url.startswith('http://') or cleaned_url.startswith('https://')):
                raise serializers.ValidationError(
                    {"url": "Only outbound HTTP and HTTPS URLs are allowed."}
                )
            data['url'] = cleaned_url

        if dataroom_visit and view_session:
            if dataroom_visit.view_session != view_session:
                raise serializers.ValidationError(
                    {"dataroom_visit": "This document visit does not belong to the provided view session."}
                )
        return data


class ShareLinkSerializer(serializers.ModelSerializer):
    dataroom = serializers.PrimaryKeyRelatedField(
        queryset=Dataroom.objects.all(), required=False, allow_null=True
    )
    dataroom_settings = ShareLinkDataroomSettingSerializer(many=True, read_only=True)
    has_password = serializers.SerializerMethodField()
    view_count = serializers.SerializerMethodField()
    recent_view_sessions = serializers.SerializerMethodField()
    document_name = serializers.CharField(source='document.name', read_only=True, allow_null=True)
    document_type = serializers.CharField(source='document.type', read_only=True, allow_null=True)
    dataroom_name = serializers.CharField(source='dataroom.name', read_only=True, allow_null=True)
    last_viewed_at = serializers.SerializerMethodField()
    has_accepted_current_nda = serializers.SerializerMethodField()
    can_edit = serializers.SerializerMethodField()

    def get_can_edit(self, obj) -> bool:
        request = self.context.get('request')
        if not request:
            return False
        return can_user_edit_share_link(getattr(request, 'user', None), obj)

    def get_has_accepted_current_nda(self, obj) -> bool:
        request = self.context.get('request')
        if not request:
            return False

        # Owners / Managers / Staff / Org Admins bypass NDA
        if can_user_manage_share_link(getattr(request, 'user', None), obj):
            return True

        # Check session
        session = getattr(request, 'session', None)
        authorized_links = session.get('authorized_share_links', {}) if session is not None else {}
        auth_status = authorized_links.get(str(obj.id)) or {}

        # Re-validate manager-attributed session entries against live privileges
        if auth_status.get('email_method') in MANAGER_EMAIL_METHODS:
            if not is_active_link_manager_by_id(auth_status.get('authorized_user_id'), obj):
                return False

        if auth_status.get('nda_accepted_version') == obj.nda_version:
            return True

        # Check database for verified email acceptances only when email verification is enforced
        viewer_email = auth_status.get('viewer_email')
        if viewer_email and can_reuse_persistent_viewer_nda(obj, auth_status):
            normalized_email = viewer_email.strip().lower()
            if NDAAcceptance.objects.filter(
                share_link=obj,
                viewer__email__iexact=normalized_email,
                nda_version=obj.nda_version,
            ).exists():
                return True

        # Check database strictly by server-side bound view_session_id
        view_session_id = auth_status.get('view_session_id')
        if view_session_id:
            if NDAAcceptance.objects.filter(
                share_link=obj,
                view_session_id=view_session_id,
                nda_version=obj.nda_version,
            ).exists():
                return True

        return False

    def validate(self, data):
        """
        Enforce business rules:
        - A link must point to either a document or a dataroom, but not both.
        - If the associated document is download-only, force allow_download to be true.
        - On update, check for name uniqueness manually.
        """
        document = data.get('document')
        dataroom = data.get('dataroom')

        # On update, targets are immutable. Use instance target state.
        if self.instance:
            if 'document' in data and data['document'] != self.instance.document:
                raise serializers.ValidationError({'document': 'Share link target document cannot be changed after creation.'})
            if 'dataroom' in data and data['dataroom'] != self.instance.dataroom:
                raise serializers.ValidationError({'dataroom': 'Share link target dataroom cannot be changed after creation.'})
            document = self.instance.document
            dataroom = self.instance.dataroom

        if not document and not dataroom:
            raise serializers.ValidationError("A share link must be associated with either a document or a dataroom.")
        if document and dataroom:
            raise serializers.ValidationError("A share link cannot be associated with both a document and a dataroom.")

        request = self.context.get('request')
        if request and hasattr(request, 'user') and request.user and request.user.is_authenticated:
            user = request.user
            is_admin = getattr(user, 'role', '') == 'admin' and (
                (document and document.organization_id == user.organization_id) or
                (dataroom and dataroom.organization_id == user.organization_id) or
                (self.instance and self.instance.organization_id == user.organization_id)
            )
            if not self.instance:
                if document:
                    if not can_user_modify_document(user, document):
                        raise serializers.ValidationError({'document': 'You do not have permission to share this document.'})
                    if is_dataroom_vault_document(document):
                        raise serializers.ValidationError(
                            {'document': 'Dataroom vault documents cannot be shared via standalone document links. Share the dataroom instead.'}
                        )
                if dataroom:
                    is_owner = dataroom.created_by_id is not None and dataroom.created_by_id == user.id
                    is_collaborator = dataroom.collaborators.filter(user=user).exists()
                    if not (is_owner or is_admin or is_collaborator):
                        raise serializers.ValidationError({'dataroom': 'You do not have permission to share this dataroom.'})
        elif not self.instance and document and is_dataroom_vault_document(document):
            raise serializers.ValidationError(
                {'document': 'Dataroom vault documents cannot be shared via standalone document links. Share the dataroom instead.'}
            )

        self._validate_audience(data)
        self._validate_external_signing(data, document, dataroom)

        enable_watermark = data.get('enable_watermark', self.instance.enable_watermark if self.instance else False)
        if document:
            if enable_watermark and document.type not in WATERMARKABLE_DOCUMENT_TYPES:
                raise serializers.ValidationError(
                    "Watermarks are available for PDF, Office, and image documents."
                )
            if document.is_download_only:
                data['allow_download'] = True

        if enable_watermark:
            watermark_text = data.get('watermark_text', self.instance.watermark_text if self.instance else '')
            if not watermark_text or not watermark_text.strip():
                data['watermark_text'] = 'CONFIDENTIAL - {{email}}'

        # Manually handle uniqueness validation on update only.
        # On create, the `create` method handles finding a unique name.
        if self.instance and 'name' in data:
            name = data['name']
            if name:
                queryset = ShareLink.objects.filter(name=name).exclude(pk=self.instance.pk)
                if document:
                    if queryset.filter(document=document).exists():
                        raise serializers.ValidationError(
                            {'name': 'A share link with this name already exists for this document.'}
                        )
                elif dataroom:
                    if queryset.filter(dataroom=dataroom).exists():
                        raise serializers.ValidationError(
                            {'name': 'A share link with this name already exists for this dataroom.'}
                        )

        return data

    def _validate_external_signing(self, data, document, dataroom):
        enable_external_signing = data.get(
            'enable_external_signing',
            self.instance.enable_external_signing if self.instance else False,
        )
        if not enable_external_signing:
            return

        if dataroom or not document:
            raise serializers.ValidationError(
                {'enable_external_signing': 'External signing is only supported for single-document share links.'}
            )
        if document.type != 'pdf':
            raise serializers.ValidationError(
                {'enable_external_signing': 'External signing is only supported for PDF documents.'}
            )

        data['requires_email'] = True
        data['requires_email_verification'] = True
        data['allow_download'] = True
        data['enable_watermark'] = False

    def _validate_audience(self, data):
        was_allowlist = bool(
            self.instance and self.instance.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
        )
        mode = data.get(
            'audience_mode',
            self.instance.audience_mode if self.instance else ShareLink.AUDIENCE_ANYONE,
        )
        if mode == ShareLink.AUDIENCE_ALLOWLIST:
            if 'audience_emails' in data:
                raw_emails = data['audience_emails']
            elif self.instance:
                raw_emails = self.instance.audience_emails
            else:
                raw_emails = []

            try:
                normalized = normalize_entries(raw_emails)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'audience_emails': exc.messages})

            if not normalized:
                raise serializers.ValidationError(
                    {'audience_emails': 'At least one allowed email or domain is required.'}
                )

            data['audience_emails'] = normalized
            data['requires_email'] = True
            if not was_allowlist and 'requires_email_verification' not in data:
                data['requires_email_verification'] = True
        else:
            data['audience_emails'] = []

    created_by_user = serializers.SerializerMethodField()

    @extend_schema_field(serializers.DictField(allow_null=True))
    def get_created_by_user(self, obj):
        if obj.created_by:
            avatar_url = None
            if obj.created_by.avatar and hasattr(obj.created_by.avatar, 'url'):
                avatar_url = urljoin(settings.SITE_DOMAIN, obj.created_by.avatar.url)
            return {
                'id': str(obj.created_by.id),
                'email': obj.created_by.email,
                'name': obj.created_by.name,
                'avatar_url': avatar_url,
            }
        return None

    class Meta:
        model = ShareLink
        fields = [
            'id', 'document', 'dataroom', 'document_name', 'document_type', 'dataroom_name', 'dataroom_settings', 'created_by', 'created_by_user', 'name', 'slug', 'url', 'expires_at',
            'has_password', 'password', 'requires_email', 'requires_email_verification', 'audience_mode', 'audience_emails', 'allow_download', 'enable_qna',
            'enable_watermark', 'watermark_text', 'receive_email_notification', 'is_active', 'created_at', 'updated_at',
            'view_count', 'recent_view_sessions', 'last_viewed_at', 'require_nda', 'nda_text', 'nda_version', 'has_accepted_current_nda',
            'enable_external_signing', 'can_edit',
        ]
        read_only_fields = [
            'id', 'created_by', 'created_by_user', 'slug', 'url', 'created_at', 'updated_at', 'document_name', 'document_type', 'nda_version', 'has_accepted_current_nda', 'can_edit'
        ]
        extra_kwargs = {
            'name': {'required': True, 'allow_blank': True},
            'password': {
                'required': False,
                'allow_blank': True,
                'style': {'input_type': 'password'}
            }
        }
        # Remove the default UniqueTogetherValidator.
        # We handle uniqueness manually in `validate()` for updates and `create()` for creations.
        validators = []

    url = serializers.SerializerMethodField()

    def get_url(self, obj) -> str:
        site_domain = settings.SITE_DOMAIN.rstrip('/')
        return f"{site_domain}/view/{obj.slug}"

    def get_has_password(self, obj) -> bool:
        """Returns True if the link is password-protected."""
        return bool(obj.password)

    def get_view_count(self, obj) -> int:
        """Returns the number of view sessions for the link."""
        # This is efficient because of the prefetch_related in the view.
        if hasattr(obj, 'annotated_view_count'):
            return obj.annotated_view_count
        if hasattr(obj, '_prefetched_objects_cache') and 'view_sessions' in obj._prefetched_objects_cache:
            return len(obj._prefetched_objects_cache['view_sessions'])
        return obj.view_sessions.count()

    def get_recent_view_sessions(self, obj) -> list[dict]:
        """Returns up to 10 most recent view sessions."""
        # This is efficient because of the prefetch_related in the view.
        if hasattr(obj, '_prefetched_objects_cache') and 'view_sessions' in obj._prefetched_objects_cache:
            # Slicing the prefetched list. Relies on the model's Meta ordering.
            sessions = obj._prefetched_objects_cache['view_sessions'][:10]
        else:
            # Fallback to a query if not prefetched. Relies on Meta.ordering.
            sessions = obj.view_sessions.select_related('forwarded_from').all()[:10]

        serializer = ViewSessionSerializer(sessions, many=True, context=self.context)
        return serializer.data

    def get_last_viewed_at(self, obj) -> datetime | None:
        """Returns the timestamp of the most recent view session."""
        # This is efficient because of the prefetch_related in the view.
        # The ViewSession model's Meta ordering is '-viewed_at', so the first session is the latest.
        if hasattr(obj, '_prefetched_objects_cache') and 'view_sessions' in obj._prefetched_objects_cache:
            sessions = obj._prefetched_objects_cache['view_sessions']
            if sessions:
                return sessions[0].viewed_at
        else:
            # Fallback to a query if not prefetched.
            latest_session = obj.view_sessions.first()
            if latest_session:
                return latest_session.viewed_at
        return None

    def create(self, validated_data):
        request = self.context['request']
        validated_data['created_by'] = request.user

        document = validated_data.get('document')
        dataroom = validated_data.get('dataroom')

        original_name = validated_data.get('name') or "Untitled Link"

        if document:
            validated_data['name'] = _get_unique_share_link_name(document, original_name)
        elif dataroom:
            validated_data['name'] = _get_unique_dataroom_share_link_name(dataroom, original_name)

        # The post_save signal will now handle creating settings for dataroom links.
        share_link = super().create(validated_data)

        return share_link

    def update(self, instance, validated_data):
        return super().update(instance, validated_data)


class ShareLinkEmailSerializer(serializers.Serializer):
    """Serializer for the email submission form."""
    email = serializers.EmailField()


class ShareLinkTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShareLinkTemplate
        fields = [
            'id', 'organization', 'name', 'is_default', 'expires_in_days',
            'requires_password', 'requires_email', 'requires_email_verification', 'allow_download',
            'enable_watermark', 'watermark_text', 'receive_email_notification', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'organization', 'created_at', 'updated_at']

    def create(self, validated_data):
        request = self.context['request']
        # Automatically assign the user's organization
        validated_data['organization'] = request.user.organization
        return super().create(validated_data)


class ShareLinkPasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)


class QnAMessageSerializer(serializers.ModelSerializer):
    sender_type = serializers.SerializerMethodField()
    sender_email = serializers.SerializerMethodField()
    sender_name = serializers.SerializerMethodField()

    class Meta:
        model = QnAMessage
        fields = [
            'id', 'thread', 'body', 'sender_type', 'sender_email', 'sender_name',
            'created_at', 'updated_at'
        ]
        read_only_fields = fields

    def get_sender_type(self, obj) -> str:
        return 'user' if obj.sent_by_user_id else 'viewer'

    def get_sender_email(self, obj) -> str:
        if obj.sent_by_user:
            return obj.sent_by_user.email
        if obj.sent_by_viewer:
            return obj.sent_by_viewer.email
        if obj.sent_by_view_session:
            return obj.sent_by_view_session.viewer_email
        return ''

    def get_sender_name(self, obj) -> str:
        if obj.sent_by_user:
            return obj.sent_by_user.name or obj.sent_by_user.email
        return self.get_sender_email(obj) or 'Viewer'


class QnAThreadSerializer(serializers.ModelSerializer):
    messages = QnAMessageSerializer(many=True, read_only=True)
    context_type = serializers.SerializerMethodField()
    context_name = serializers.SerializerMethodField()
    created_by_type = serializers.SerializerMethodField()
    created_by_email = serializers.SerializerMethodField()

    class Meta:
        model = QnAThread
        fields = [
            'id', 'organization', 'share_link', 'dataroom', 'document',
            'dataroom_document', 'dataroom_folder', 'context_type', 'context_name',
            'subject', 'status', 'created_by_type', 'created_by_email',
            'created_at', 'updated_at', 'messages'
        ]
        read_only_fields = fields

    def get_context_type(self, obj) -> str:
        if obj.dataroom_document_id:
            return 'dataroom_document'
        if obj.dataroom_folder_id:
            return 'dataroom_folder'
        if obj.dataroom_id:
            return 'dataroom'
        return 'document'

    def get_context_name(self, obj) -> str:
        if obj.dataroom_document:
            return obj.dataroom_document.name or obj.dataroom_document.document.name
        if obj.dataroom_folder:
            return obj.dataroom_folder.name
        if obj.dataroom:
            return obj.dataroom.name
        if obj.document:
            return obj.document.name
        return ''

    def get_created_by_type(self, obj) -> str:
        return 'user' if obj.created_by_user_id else 'viewer'

    def get_created_by_email(self, obj) -> str:
        if obj.created_by_user:
            return obj.created_by_user.email
        if obj.created_by_viewer:
            return obj.created_by_viewer.email
        if obj.created_by_view_session:
            return obj.created_by_view_session.viewer_email
        return ''


class QnAThreadCreateSerializer(serializers.Serializer):
    subject = serializers.CharField()
    body = serializers.CharField()
    view_session_id = serializers.CharField(required=False, allow_blank=True)
    dataroom_document_id = serializers.CharField(required=False, allow_blank=True)
    dataroom_folder_id = serializers.CharField(required=False, allow_blank=True)

    def validate(self, data):
        doc_id = data.get('dataroom_document_id')
        folder_id = data.get('dataroom_folder_id')
        if doc_id and folder_id:
            raise serializers.ValidationError("Only one of 'dataroom_document_id' or 'dataroom_folder_id' can be provided.")
        return data


class QnAMessageCreateSerializer(serializers.Serializer):
    body = serializers.CharField()
    view_session_id = serializers.CharField(required=False, allow_blank=True)


class QnAOwnerThreadCreateSerializer(QnAThreadCreateSerializer):
    share_link_id = serializers.CharField()


class QnAThreadStatusUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[QnAThread.STATUS_OPEN, QnAThread.STATUS_CLOSED])


class PersonalShareLinkManageSerializer(serializers.ModelSerializer):
    target_type = serializers.SerializerMethodField()
    target_id = serializers.SerializerMethodField()
    target_name = serializers.SerializerMethodField()
    document_type = serializers.CharField(source='document.type', read_only=True, allow_null=True)
    document_download_only = serializers.SerializerMethodField()
    dataroom_enable_qna = serializers.BooleanField(source='dataroom.enable_qna', read_only=True, allow_null=True)
    has_password = serializers.SerializerMethodField()
    is_expired = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    view_count = serializers.IntegerField(read_only=True, default=0)
    last_viewed_at = serializers.DateTimeField(read_only=True, allow_null=True)
    can_edit = serializers.SerializerMethodField()

    @extend_schema_field(serializers.CharField())
    def get_target_type(self, obj) -> str:
        return 'dataroom' if obj.dataroom_id else 'document'

    @extend_schema_field(serializers.CharField())
    def get_target_id(self, obj) -> str:
        return str(obj.dataroom_id or obj.document_id)

    @extend_schema_field(serializers.CharField())
    def get_target_name(self, obj) -> str:
        if obj.dataroom:
            return obj.dataroom.name
        if obj.document:
            return obj.document.name
        return obj.name or ''

    @extend_schema_field(serializers.BooleanField(allow_null=True))
    def get_document_download_only(self, obj) -> bool | None:
        if obj.document:
            return bool(obj.document.is_download_only)
        return None

    @extend_schema_field(serializers.BooleanField())
    def get_has_password(self, obj) -> bool:
        return bool(obj.password)

    @extend_schema_field(serializers.BooleanField())
    def get_is_expired(self, obj) -> bool:
        return bool(obj.expires_at and obj.expires_at <= timezone.now())

    @extend_schema_field(serializers.CharField())
    def get_status(self, obj) -> str:
        if not obj.is_active:
            return 'revoked'
        if obj.expires_at and obj.expires_at <= timezone.now():
            return 'expired'
        return 'active'

    @extend_schema_field(serializers.BooleanField())
    def get_can_edit(self, obj) -> bool:
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if not user or not user.is_authenticated or not getattr(user, 'is_active', True):
            return False
        if user.is_staff:
            return True
        org_id = obj.organization_id
        if not org_id or user.organization_id != org_id:
            return False
        if getattr(user, 'role', '') == 'admin':
            return True
        if obj.document_id:
            return obj.created_by_id == user.id
        if obj.dataroom_id and obj.dataroom:
            if obj.dataroom.created_by_id == user.id:
                return True
            collaborator_ids = self.context.get('collaborator_dataroom_ids')
            if collaborator_ids is not None:
                return obj.created_by_id == user.id and obj.dataroom_id in collaborator_ids
            return (
                obj.created_by_id == user.id
                and obj.dataroom.collaborators.filter(user=user).exists()
            )
        return False

    class Meta:
        model = ShareLink
        fields = [
            'id', 'name', 'slug', 'target_type', 'target_id', 'target_name',
            'document_type', 'document_download_only', 'dataroom_enable_qna',
            'created_at', 'updated_at', 'expires_at',
            'is_active', 'is_expired', 'status',
            'has_password', 'requires_email', 'requires_email_verification',
            'receive_email_notification', 'audience_mode', 'audience_emails',
            'allow_download', 'enable_qna', 'enable_watermark', 'watermark_text',
            'enable_external_signing',
            'require_nda', 'nda_text',
            'view_count', 'last_viewed_at', 'can_edit',
        ]
        read_only_fields = fields


class ExternalSignUploadRequestSerializer(serializers.Serializer):
    file_name = serializers.CharField(max_length=255)
    file_size = serializers.IntegerField(min_value=1)
    source_version_id = serializers.CharField(max_length=64, required=False, allow_blank=True, allow_null=True)

    def validate_file_name(self, value: str) -> str:
        clean = sanitize_filename(value)
        if not clean or not clean.lower().endswith('.pdf'):
            raise serializers.ValidationError('Only PDF files (.pdf) are accepted for external signing.')
        return clean


class ExternalSignUploadFinalizeSerializer(serializers.Serializer):
    storage_key = serializers.CharField(max_length=1024)
    file_name = serializers.CharField(max_length=255)

    def validate_file_name(self, value: str) -> str:
        clean = sanitize_filename(value)
        if not clean or not clean.lower().endswith('.pdf'):
            raise serializers.ValidationError('Only PDF files (.pdf) are accepted for external signing.')
        return clean


class PublicExternalSignatureSubmissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExternalSignatureSubmission
        fields = [
            'id', 'status', 'file_name', 'file_size', 'source_version_number',
            'submitted_at', 'reviewed_at', 'review_note',
        ]
        read_only_fields = fields


class ExternalSignatureSubmissionSerializer(serializers.ModelSerializer):
    share_link_name = serializers.SerializerMethodField()
    reviewed_by_name = serializers.SerializerMethodField()
    is_outdated_version = serializers.SerializerMethodField()
    paperless_archive = serializers.SerializerMethodField()

    class Meta:
        model = ExternalSignatureSubmission
        fields = [
            'id', 'share_link_id', 'share_link_name', 'document_id',
            'source_version_id', 'source_version_number', 'is_outdated_version',
            'signer_email', 'status', 'file_name', 'file_size', 'sha256_hash',
            'submitted_at', 'reviewed_at', 'reviewed_by_name', 'review_note',
            'paperless_archive',
        ]
        read_only_fields = fields

    def get_share_link_name(self, obj: ExternalSignatureSubmission) -> str:
        if obj.share_link:
            return obj.share_link.name or obj.share_link_name
        return obj.share_link_name

    def get_reviewed_by_name(self, obj: ExternalSignatureSubmission) -> str | None:
        if obj.reviewed_by:
            return obj.reviewed_by.name or obj.reviewed_by.email
        return None

    def get_is_outdated_version(self, obj: ExternalSignatureSubmission) -> bool:
        primary_version_number = self.context.get('primary_version_number')
        if primary_version_number is None and obj.document_id:
            primary_version = obj.document.versions.filter(is_primary=True).only('version_number').first()
            primary_version_number = primary_version.version_number if primary_version else None
        if primary_version_number is None:
            return False
        return obj.source_version_number != primary_version_number

    def get_paperless_archive(self, obj: ExternalSignatureSubmission) -> dict | None:
        # Read prefetched reverse relation without importing integrations directly.
        prefetched = getattr(obj, '_prefetched_objects_cache', {})
        if 'paperless_archive_jobs' in prefetched:
            jobs = list(prefetched['paperless_archive_jobs'])
            latest = jobs[0] if jobs else None
        else:
            manager = getattr(obj, 'paperless_archive_jobs', None)
            latest = manager.order_by('-created_at').first() if manager is not None else None

        if latest is None:
            return None

        base_url = self.context.get('paperless_base_url')
        if base_url is None:
            org = getattr(obj, 'organization', None)
            try:
                conn = getattr(org, 'paperless_connection', None) if org is not None else None
            except Exception:
                conn = None
            base_url = getattr(conn, 'base_url', '') if conn is not None else ''

        doc_url = None
        cleaned_base = (base_url or '').strip().rstrip('/')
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


class ExternalSignatureAcceptSerializer(serializers.Serializer):
    expected_sha256 = serializers.CharField(max_length=64, allow_blank=False, trim_whitespace=True)


class ExternalSignatureCorrectionSerializer(serializers.Serializer):
    review_note = serializers.CharField(max_length=2000, allow_blank=False, trim_whitespace=True)
    expected_sha256 = serializers.CharField(max_length=64, allow_blank=False, trim_whitespace=True)
