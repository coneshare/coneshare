import hashlib
import logging
import math
import os
import re
import secrets
import tempfile
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urljoin

import requests
from pdf2image import convert_from_path
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import send_mail
from django.db import transaction
from django.http import HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _, override as translation_override
from django.utils.http import parse_etags, quote_etag
from django.utils.text import get_valid_filename
from rest_framework import mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, APIException, PermissionDenied
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from django.db.models import Count, F, Max, Q
from geoip2.errors import AddressNotFoundError
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema, inline_serializer

from backend.utils import get_client_ip
from .derivatives import DerivativeRecipe
from core.fields import generate_ulid
from core.i18n_utils import resolve_email_language
from core.services import get_dynamic_setting, get_max_watermark_file_size_mb
from datarooms.models import (Dataroom, DataroomDocument, DataroomFolder, DataroomItemOrder)
from datarooms.serializers import (PublicDataroomDocumentSerializer,
                                   PublicDataroomFolderSerializer)
from datarooms.views import get_dataroom_queryset_for_user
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
    preview_status_for_render_status,
    safe_delete_storage_file,
    validate_storage_key,
)
from core.pagination import AdminPagination, StandardResultsSetPagination
from documents.renderers import get_renderer
from documents.views import prepare_pages_data
from automations.tasks import dispatch_automation_event_task
from .models import (DataroomVisit, EmailVerificationToken, ExternalSignatureSubmission,
                     PreviewSession, QnAMessage, QnAThread, ShareLink,
                     ShareLinkDataroomSetting, ShareLinkTemplate, Viewer,
                     ViewSession, NDAAcceptance)
from .serializers import (DataroomVisitSerializer, PageViewRecordSerializer,
                          LinkClickRecordSerializer, RecordVisitSerializer,
                          QnAMessageCreateSerializer, QnAMessageSerializer,
                          QnAOwnerThreadCreateSerializer,
                          QnAThreadCreateSerializer, QnAThreadSerializer,
                          QnAThreadStatusUpdateSerializer,
                          ShareLinkDataroomSettingUpdateSerializer,
                          ShareLinkEmailSerializer, ShareLinkPasswordSerializer,
                          ShareLinkTemplateSerializer, ShareLinkSerializer,
                          PersonalShareLinkManageSerializer,
                          ExternalSignUploadRequestSerializer,
                          ExternalSignUploadFinalizeSerializer,
                          ExternalSignatureSubmissionSerializer,
                          PublicExternalSignatureSubmissionSerializer,
                          ExternalSignatureCorrectionSerializer,
                          ViewerSerializer, ViewSessionSerializer,
                          DocumentViewSessionSerializer, DataroomViewSessionSerializer)
from .services import (
    can_user_edit_share_link,
    can_user_manage_share_link,
    get_accessible_share_links_q,
    get_pages_map_for_sessions,
    resolve_notification_recipient,
)
from .tasks import (
    send_external_signature_accepted_email_task,
    send_external_signature_correction_email_task,
    send_external_signature_submitted_email_task,
)
from .archive import generate_dataroom_archive_stream, sanitize_zip_entry_name
from .audience import email_matches

logger = logging.getLogger(__name__)

DATAROOM_VIEWDATA_DEFAULT_LIMIT = 40
DATAROOM_VIEWDATA_MAX_LIMIT = 200

DEFAULT_WATERMARK_TEMPLATE = "CONFIDENTIAL - {{email}}"
UNAUTHORIZED_EMAIL_MESSAGE = "This email address is not authorized to access this link."


def _is_email_in_link_audience(link: ShareLink, email: str) -> bool:
    if link.audience_mode == ShareLink.AUDIENCE_ANYONE:
        return True
    if link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST:
        return email_matches(email, link.audience_emails or [])
    return False


def _is_session_email_authorized_for_link(link: ShareLink, auth_status: dict) -> bool:
    if auth_status.get('email_method') in ('owner', 'account'):
        return True
    if link.requires_email_verification and auth_status.get('email_method') == 'self_reported':
        return False
    if link.audience_mode == ShareLink.AUDIENCE_ANYONE:
        return True
    return _is_email_in_link_audience(link, auth_status.get('viewer_email', ''))


def _set_authorized_session_email(request, link: ShareLink, email: str, method: str) -> None:
    normalized_email = (email or '').strip().lower()
    authorized_links = request.session.get('authorized_share_links', {})
    current_status = dict(authorized_links.get(str(link.id), {}))
    previous_email = (current_status.get('viewer_email') or '').strip().lower()
    if previous_email and previous_email != normalized_email:
        current_status['nda_accepted_version'] = 0

    # Retain a bound view_session_id only if its recorded viewer_email matches
    # the newly authorized email. Clearing this independently of previous_email
    # removes anonymous or mismatched bindings without altering NDA reset behavior.
    existing_session_id = current_status.get('view_session_id')
    if existing_session_id:
        bound_session_email = (
            ViewSession.objects.filter(id=existing_session_id, share_link=link)
            .values_list('viewer_email', flat=True)
            .first()
        )
        if not normalized_email or (bound_session_email or '').strip().lower() != normalized_email:
            current_status.pop('view_session_id', None)

    current_status['email_verified'] = True
    current_status['viewer_email'] = normalized_email
    current_status['email_method'] = method
    authorized_links[str(link.id)] = current_status
    request.session['authorized_share_links'] = authorized_links


def _normalize_ref_token(raw_ref) -> str:
    if not isinstance(raw_ref, str):
        return ''
    token = raw_ref.strip()
    if not token or len(token) > 16:
        return ''
    return token


def _resolve_forwarded_from_session(
    request,
    share_link: ShareLink | None,
    raw_ref: str | None = None,
    *,
    is_preview: bool = False,
) -> ViewSession | None:
    """
    Resolve an optional referral token into the source ViewSession on the same
    share link. Preview requests return early without consuming pending refs;
    real session creation consumes any pending ref saved during email
    verification and returns None on invalid, cross-link, or self-referencing tokens.
    """
    if not share_link or is_preview:
        return None

    pending_ref = None
    if hasattr(request, 'session'):
        pending_refs = request.session.get('pending_share_link_refs', {})
        link_key = str(share_link.id)
        if link_key in pending_refs:
            pending_ref = pending_refs.pop(link_key, None)
            request.session['pending_share_link_refs'] = pending_refs

    token = _normalize_ref_token(raw_ref) or _normalize_ref_token(pending_ref)
    if not token:
        return None

    source = ViewSession.objects.filter(
        referral_token=token,
        share_link=share_link,
    ).first()
    if not source:
        return None

    if hasattr(request, 'session'):
        current_session_id = (
            request.session.get('authorized_share_links', {})
            .get(str(share_link.id), {})
            .get('view_session_id')
        )
        if current_session_id and str(source.id) == str(current_session_id):
            return None

    return source


def get_effective_watermark_text(link: ShareLink | None) -> str:
    """
    Returns the configured watermark template text or falls back to the default
    CONFIDENTIAL template when link.watermark_text is empty.
    """
    if not link:
        return DEFAULT_WATERMARK_TEMPLATE
    text = (link.watermark_text or "").strip()
    return text if text else DEFAULT_WATERMARK_TEMPLATE


def _is_dataroom_folder_path_visible(link: ShareLink, folder: DataroomFolder | None) -> bool:
    """
    Check if a folder and all its ancestor folders are visible under the given share link.
    Traverses up the hierarchy via `folder.parent` and only queries visibility settings
    for the specific ancestor path instead of querying all folders in the dataroom.
    """
    if not folder:
        return True

    if folder.dataroom_id and link.dataroom_id and folder.dataroom_id != link.dataroom_id:
        return False

    ancestor_ids = []
    curr = folder
    visited = set()
    while curr and str(curr.id) not in visited:
        visited.add(str(curr.id))
        ancestor_ids.append(str(curr.id))
        curr = curr.parent

    visibility_rows = link.dataroom_settings.filter(
        dataroom_folder_id__in=ancestor_ids,
    ).values_list('dataroom_folder_id', 'is_visible')
    visibility_map = {
        str(row[0]): row[1]
        for row in visibility_rows
    }

    for folder_id in ancestor_ids:
        if not visibility_map.get(folder_id, False):
            return False
    return True


def _resolve_dataroom_document_setting(link: ShareLink, requested_dataroom_document_id: str, visible_only: bool = True):
    """
    Resolve the per-link setting row for one dataroom item.

    Always excludes soft-deleted documents in Trash (`deleted_at` is set).
    `requested_dataroom_document_id` must be a DataroomDocument.id (not Document.id).
    """
    # Prefetch document and up to 4 ancestor folder levels so get_full_path()
    # resolves in a single DB round-trip during visit/download snapshot generation.
    base_qs = link.dataroom_settings.select_related(
        'dataroom_document__document',
        'dataroom_document__folder__parent__parent__parent__parent',
    ).filter(dataroom_document__document__deleted_at__isnull=True)
    if visible_only:
        # Public document/page/download endpoints should only operate on visible items.
        base_qs = base_qs.filter(is_visible=True)

    # Resolve target setting defensively: use .filter().order_by('-updated_at').first()
    # to guard against MultipleObjectsReturned if duplicate legacy rows ever exist.
    # DoesNotExist is handled by callers as a permission failure.
    setting = base_qs.filter(dataroom_document_id=requested_dataroom_document_id).order_by('-updated_at').first()
    if not setting:
        raise ShareLinkDataroomSetting.DoesNotExist()
    if visible_only and setting.dataroom_document.folder:
        if not _is_dataroom_folder_path_visible(link, setting.dataroom_document.folder):
            raise ShareLinkDataroomSetting.DoesNotExist()
    return setting


def _to_iso_datetime(value):
    if not value:
        return None
    return value.isoformat()


def _build_visitor_context(view_session=None):
    if not view_session:
        return {
            'event_datetime': _to_iso_datetime(timezone.now()),
            'visitor_ip': None,
            'visitor_country': None,
            'visitor_city': None,
            'visitor_latitude': None,
            'visitor_longitude': None,
        }

    return {
        'view_session_id': str(view_session.id),
        'event_datetime': _to_iso_datetime(view_session.viewed_at or timezone.now()),
        'visitor_ip': view_session.ip_address or None,
        'visitor_country': view_session.country or None,
        'visitor_city': view_session.city or None,
        'visitor_latitude': view_session.latitude,
        'visitor_longitude': view_session.longitude,
        'email_verification_method': view_session.email_verification_method or None,
    }


def _dispatch_automation_event(share_link, event_type: str, extra_payload=None, view_session=None):
    """
    Queue an automation event without blocking user-facing request flow.
    """
    if not share_link:
        return

    document_name = None
    dataroom_name = None
    dataroom_owner_user_id = None

    if share_link.document_id:
        document_name = share_link.document.name
    if share_link.dataroom_id:
        dataroom_name = share_link.dataroom.name
        if share_link.dataroom and share_link.dataroom.created_by_id:
            dataroom_owner_user_id = str(share_link.dataroom.created_by_id)

    effective_owner = resolve_notification_recipient(share_link)
    effective_owner_id = str(effective_owner.id) if effective_owner else str(share_link.created_by_id)

    payload = {
        'organization_id': str(share_link.created_by.organization_id),
        'owner_user_id': effective_owner_id,
        'dataroom_owner_user_id': dataroom_owner_user_id,
        'share_link_id': str(share_link.id),
        'dataroom_id': str(share_link.dataroom_id) if share_link.dataroom_id else None,
        'dataroom_name': dataroom_name,
        'document_id': str(share_link.document_id) if share_link.document_id else None,
        'document_name': document_name,
        **_build_visitor_context(view_session=view_session),
    }
    if extra_payload:
        payload.update(extra_payload)

    dispatch_automation_event_task.delay(event_type, payload)


# --- Watermarking Constants ---
# WATERMARK_FONT_FILE = "DejaVuSans.ttf" # This is replaced by settings.WATERMARK_FONT_PATH
WATERMARK_MIN_FONT_SIZE = 12
WATERMARK_FONT_SIZE_RATIO = 40
WATERMARK_FILL_COLOR = (0, 0, 0, 60)
WATERMARK_ROTATION_ANGLE = 45
WATERMARK_JPEG_QUALITY = 90
# WATERMARK_PDF_FONT = "Helvetica" # This is replaced by settings.WATERMARK_FONT_PATH
WATERMARK_PDF_ALPHA = 0.1
FLATTEN_PDF_DPI = 150
FLATTEN_PDF_BATCH_SIZE = 5
# --- End Watermarking Constants ---


class WatermarkingError(Exception):
    """Custom exception for watermarking failures."""
    pass

class WatermarkingDependenciesMissingError(WatermarkingError):
    """Raised when required libraries for watermarking are not installed."""
    pass

class InvalidDocumentForWatermarkingError(WatermarkingError):
    """Raised when the document type is not suitable for watermarking."""
    pass

class WatermarkSourceUnavailableError(WatermarkingError):
    """Raised when the file server cannot supply the source file."""
    pass


class DerivativeBuildBusyError(WatermarkingError):
    """Raised when all concurrent PDF derivative build slots are occupied."""
    pass


class DerivativeBudgetExceededError(WatermarkingError):
    """Raised when a viewer exceeds the watermarked PDF generation budget."""
    pass


try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None
try:
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import FileNotDecryptedError
    from pypdf.generic import (ArrayObject, DecodedStreamObject,
                               DictionaryObject, FloatObject, NameObject,
                               NumberObject)
except ImportError:
    PdfReader = None
    PdfWriter = None
    FileNotDecryptedError = None
try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
except ImportError:
    canvas = None
    pdfmetrics = None
    TTFont = None


class LinkExpired(APIException):
    status_code = status.HTTP_410_GONE
    default_detail = "This link has expired."
    default_code = "link_expired"


def _get_active_share_link(slug: str) -> ShareLink:
    """
    Retrieves an active ShareLink by its slug, or raises an appropriate
    DRF exception if it's not found, inactive, or expired.
    """
    try:
        # select_related is an optimization for views that access link targets
        link = ShareLink.objects.select_related('document', 'dataroom').get(slug=slug)
    except ShareLink.DoesNotExist:
        raise NotFound(detail="Link not found.")

    if not link.is_active or (link.document and link.document.deleted_at is not None):
        # Treat inactive links or links targeting soft-deleted documents as "not found"
        raise NotFound(detail="This link is not available.")

    if link.expires_at and link.expires_at < timezone.now():
        raise LinkExpired()

    return link


def _is_nda_accepted(link: ShareLink, request, auth_status) -> bool:
    if not link.require_nda:
        return True

    # Owners / Staff / Admin bypass NDA
    if can_user_manage_share_link(request.user, link):
        return True

    # Preview mode bypasses NDA
    preview_token = request.query_params.get('previewToken') if hasattr(request, 'query_params') else None
    if preview_token:
        is_valid_preview = PreviewSession.objects.filter(
            share_link=link, token=preview_token
        ).exclude(expires_at__lt=timezone.now()).exists()
        if is_valid_preview:
            return True

    # 1. Check if accepted in session
    if auth_status.get('nda_accepted_version') == link.nda_version:
        return True

    # 2. Check NDAAcceptance by viewer email
    viewer_email = auth_status.get('viewer_email')
    if viewer_email:
        normalized_viewer_email = viewer_email.strip().lower()
        if NDAAcceptance.objects.filter(share_link=link, viewer__email=normalized_viewer_email, nda_version=link.nda_version).exists():
            # Update session
            authorized_links = request.session.get('authorized_share_links', {})
            if str(link.id) in authorized_links:
                authorized_links[str(link.id)]['nda_accepted_version'] = link.nda_version
                request.session['authorized_share_links'] = authorized_links
            return True

    # 3. Check by server-side bound ViewSession ID only (ignore query params)
    view_session_id = auth_status.get('view_session_id')
    if view_session_id:
        if NDAAcceptance.objects.filter(share_link=link, view_session_id=view_session_id, nda_version=link.nda_version).exists():
            # Update session
            authorized_links = request.session.get('authorized_share_links', {})
            if str(link.id) in authorized_links:
                authorized_links[str(link.id)]['nda_accepted_version'] = link.nda_version
                request.session['authorized_share_links'] = authorized_links
            return True

    return False


def _get_share_link_organization(link: ShareLink):
    if link.document_id:
        return link.document.organization
    if link.dataroom_id:
        return link.dataroom.organization
    return None


def _resolve_dataroom_brand_logo_url(dataroom, org) -> str | None:
    if not dataroom:
        return None
    mode = getattr(dataroom, 'logo_mode', 'org') or 'org'
    if mode in ('dataroom', 'override') and dataroom.brand_logo_override:
        return urljoin(settings.SITE_DOMAIN, dataroom.brand_logo_override.url)
    if org and org.brand_logo:
        return urljoin(settings.SITE_DOMAIN, org.brand_logo.url)
    return None


def _build_dataroom_branding_payload(dataroom, org=None) -> dict:
    if not dataroom:
        return {}
    banner_images = []
    if dataroom.banner_mode == 'gallery':
        banner_images = [
            {
                'id': str(img.id),
                'image': urljoin(settings.SITE_DOMAIN, img.image.url) if img.image else None,
                'caption': img.caption,
                'position': img.position,
            }
            for img in dataroom.banner_images.all().order_by('position', 'created_at')
        ]
    brand_logo_override_url = (
        urljoin(settings.SITE_DOMAIN, dataroom.brand_logo_override.url)
        if (dataroom.logo_mode in ('dataroom', 'override') and dataroom.brand_logo_override)
        else None
    )
    resolved_brand_logo_url = _resolve_dataroom_brand_logo_url(dataroom, org)
    branding_banner_url = urljoin(settings.SITE_DOMAIN, dataroom.branding_banner.url) if dataroom.branding_banner else None

    return {
        'branding_banner': branding_banner_url,
        'banner_mode': dataroom.banner_mode,
        'banner_images': banner_images,
        'logo_mode': dataroom.logo_mode,
        'brand_logo_override': brand_logo_override_url,
        'resolved_brand_logo_url': resolved_brand_logo_url,
        'brand_primary_color': dataroom.brand_primary_color,
        'brand_secondary_color': dataroom.brand_secondary_color,
        'brand_accent_color': dataroom.brand_accent_color,
    }


def _build_share_link_public_meta(link: ShareLink, request=None) -> dict:
    owner = link.created_by
    owner_name = (owner.name or "").strip() or "Shared by owner"
    owner_avatar_url = None
    if owner.avatar and hasattr(owner.avatar, 'url'):
        owner_avatar_url = urljoin(settings.SITE_DOMAIN, owner.avatar.url)

    owner_email = owner.email or ""
    owner_email_masked = ""
    if owner_email and '@' in owner_email:
        local, domain = owner_email.split('@', 1)
        if local:
            owner_email_masked = f"{local[0]}***@{domain}"

    target_name = ""
    target_type = "document"
    logo_mode = "org"
    resolved_brand_logo_url = None
    org = _get_share_link_organization(link)
    if link.document:
        target_name = link.document.name
        if org and org.brand_logo:
            resolved_brand_logo_url = urljoin(settings.SITE_DOMAIN, org.brand_logo.url)
    elif link.dataroom:
        target_type = "dataroom"
        target_name = link.dataroom.name
        logo_mode = link.dataroom.logo_mode or "org"
        resolved_brand_logo_url = _resolve_dataroom_brand_logo_url(link.dataroom, org)

    has_accepted_current_nda = False
    if request:
        authorized_links = request.session.get('authorized_share_links', {})
        auth_status = authorized_links.get(str(link.id), {})
        has_accepted_current_nda = _is_nda_accepted(link, request, auth_status)

    return {
        "id": str(link.id),
        "slug": link.slug,
        "target_type": target_type,
        "target_name": target_name,
        "owner_name": owner_name,
        "owner_email_masked": owner_email_masked,
        "owner_avatar_url": owner_avatar_url,
        "organization_name": owner.organization.name if owner.organization else "",
        "require_nda": link.require_nda,
        "nda_text": link.nda_text,
        "nda_version": link.nda_version,
        "has_accepted_current_nda": has_accepted_current_nda,
        "logo_mode": logo_mode,
        "resolved_brand_logo_url": resolved_brand_logo_url,
        "has_password": bool(link.password),
        "requires_email": bool(link.requires_email),
        "requires_email_verification": bool(link.requires_email_verification),
        "is_restricted": bool(
            link.password
            or link.requires_email
            or link.requires_email_verification
            or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
        ),
    }


def _build_dataroom_breadcrumbs(start_folder_or_id, dataroom=None, raise_on_missing=False):
    """
    Builds the breadcrumbs list from a start folder ID or DataroomFolder instance climbing up to the root parent.
    Returns a list of dicts: [{'id': ..., 'name': ...}, ...] in top-down order.
    Raises PermissionDenied if raise_on_missing is True and a folder is missing.
    """
    if not start_folder_or_id:
        return []

    # 1. Normalize to a DataroomFolder instance (resolve from DB if passed an ID)
    if isinstance(start_folder_or_id, DataroomFolder):
        folder = start_folder_or_id
    else:
        qs = DataroomFolder.objects.filter(id=start_folder_or_id).select_related('parent__parent__parent__parent')
        if dataroom:
            qs = qs.filter(dataroom=dataroom)
        try:
            folder = qs.first()
        except (ValueError, DjangoValidationError):
            folder = None

        if not folder:
            if raise_on_missing:
                raise PermissionDenied("You do not have permission to view this folder through this link.")
            return []

    # 2. Traverse ancestors in memory via .parent and construct top-down breadcrumbs
    ancestors = []
    curr = folder
    visited = set()
    while curr and str(curr.id) not in visited:
        visited.add(str(curr.id))
        ancestors.append({'id': str(curr.id), 'name': curr.name})
        curr = curr.parent

    return list(reversed(ancestors))


def _resolve_qna_context_for_link(link: ShareLink, dataroom_document_id=None, dataroom_folder_id=None):
    """
    Resolve and permission-check a Q&A context for a public share link.
    Raises DRF ValidationError for malformed context and PermissionDenied-style
    APIException for inaccessible context.
    """
    if link.document_id:
        if dataroom_document_id or dataroom_folder_id:
            raise serializers.ValidationError(
                "Dataroom context fields are not valid for a document share link."
            )
        return {'document': link.document}

    if not link.dataroom_id:
        raise serializers.ValidationError("This link does not point to a valid Q&A target.")

    if dataroom_document_id and dataroom_folder_id:
        raise serializers.ValidationError(
            "Only one of 'dataroom_document_id' or 'dataroom_folder_id' can be provided."
        )

    if not dataroom_document_id and not dataroom_folder_id:
        return {'dataroom': link.dataroom}

    if dataroom_document_id:
        try:
            setting = _resolve_dataroom_document_setting(
                link, str(dataroom_document_id), visible_only=True
            )
        except ShareLinkDataroomSetting.DoesNotExist:
            raise PermissionDenied("You do not have permission to access Q&A for this document.")
        return {
            'dataroom': link.dataroom,
            'dataroom_document': setting.dataroom_document,
        }

    setting = link.dataroom_settings.filter(
        dataroom_folder_id=dataroom_folder_id,
        is_visible=True,
    ).select_related('dataroom_folder').first()
    if not setting or not _is_dataroom_folder_path_visible(link, setting.dataroom_folder):
        raise PermissionDenied("You do not have permission to access Q&A for this folder.")
    return {
        'dataroom': link.dataroom,
        'dataroom_folder': setting.dataroom_folder,
    }


def _verify_share_link_session_authorization(
    link: ShareLink,
    request,
    is_preview: bool = False,
    require_session: bool = True,
    nda_status_code: int = status.HTTP_401_UNAUTHORIZED
):
    """
    Verifies that the session has satisfied all required sequential protections
    (expiration, password, email, NDA) for the given share link.
    Returns a tuple of (error_response, auth_status).
    If authorization fails, returns (Response, None).
    If authorized, returns (None, auth_status).
    """
    if is_preview:
        return None, {}

    if link.expires_at and link.expires_at < timezone.now():
        return Response({"message": "This link has expired."}, status=status.HTTP_410_GONE), None

    authorized_links = request.session.get('authorized_share_links', {})
    auth_status = authorized_links.get(str(link.id))

    if require_session and not auth_status:
        return Response(
            {"message": "Authorization required to view this content."},
            status=status.HTTP_401_UNAUTHORIZED
        ), None

    auth_status_dict = auth_status or {}

    requires_email_gate = link.requires_email or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
    if requires_email_gate:
        if not auth_status_dict.get('email_verified'):
            return Response(
                {"message": "This link requires an email address to view.", "protectionType": "email"},
                status=status.HTTP_401_UNAUTHORIZED
            ), None
        if not _is_session_email_authorized_for_link(link, auth_status_dict):
            if str(link.id) in authorized_links:
                updated_status = dict(authorized_links[str(link.id)])
                updated_status['email_verified'] = False
                updated_status['viewer_email'] = ''
                updated_status['email_method'] = ''
                updated_status['nda_accepted_version'] = 0
                updated_status.pop('view_session_id', None)
                authorized_links[str(link.id)] = updated_status
                request.session['authorized_share_links'] = authorized_links
            return Response(
                {"message": "This link requires an email address to view.", "protectionType": "email"},
                status=status.HTTP_401_UNAUTHORIZED
            ), None

    if link.password and not auth_status_dict.get('password_verified'):
        return Response(
            {"message": "This link is password-protected. Please enter the password to continue.", "protectionType": "password"},
            status=status.HTTP_401_UNAUTHORIZED
        ), None

    if link.require_nda and not _is_nda_accepted(link, request, auth_status_dict):
        return Response(
            {
                "message": "NDA acceptance is required to view this content." if nda_status_code == status.HTTP_401_UNAUTHORIZED else "NDA acceptance is required.",
                "protectionType": "nda",
                "require_nda": True,
                "nda_text": link.nda_text,
                "nda_version": link.nda_version,
            },
            status=nda_status_code
        ), None

    return None, auth_status_dict


def _check_sequential_gate_prerequisites(link: ShareLink, auth_status: dict, target_gate: str):
    """
    Verify that prior sequential gates (email -> password) have been satisfied
    before performing the action for `target_gate` ('password', 'nda').
    Returns an error Response or None.
    """
    requires_email_gate = link.requires_email or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
    if target_gate in ('password', 'nda'):
        if requires_email_gate and (
            not auth_status.get('email_verified')
            or not _is_session_email_authorized_for_link(link, auth_status)
        ):
            return Response(
                {"message": "This link requires an email address to view.", "protectionType": "email"},
                status=status.HTTP_401_UNAUTHORIZED
            )
    if target_gate == 'nda':
        if link.password and not auth_status.get('password_verified'):
            return Response(
                {"message": "This link is password-protected. Please enter the password to continue.", "protectionType": "password"},
                status=status.HTTP_401_UNAUTHORIZED
            )
    return None


def _get_authorized_qna_view_session(request, link: ShareLink, view_session_id: str | None):
    # Every public Q&A endpoint authorizes its view session here, so this is the
    # single gate for the dataroom-level and link-level Q&A switches.
    if not link.qna_enabled:
        raise PermissionDenied("Q&A is disabled for this link.")

    if not view_session_id:
        raise serializers.ValidationError({"view_session_id": "This field is required."})

    if link.expires_at and link.expires_at < timezone.now():
        raise PermissionDenied("This link has expired.")

    auth_status = request.session.get('authorized_share_links', {}).get(str(link.id), {})
    requires_email_gate = link.requires_email or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
    if requires_email_gate and not auth_status.get('email_verified'):
        raise PermissionDenied("Email verification is required before using Q&A.")
    if requires_email_gate and not _is_session_email_authorized_for_link(link, auth_status):
        raise PermissionDenied(UNAUTHORIZED_EMAIL_MESSAGE)
    if link.password and not auth_status.get('password_verified'):
        raise PermissionDenied("Password verification is required before using Q&A.")
    if link.require_nda and not _is_nda_accepted(link, request, auth_status):
        raise PermissionDenied("NDA acceptance is required before using Q&A.")

    view_session = ViewSession.objects.select_related('viewer', 'share_link').filter(
        id=view_session_id,
        share_link=link,
    ).first()
    if not view_session:
        raise serializers.ValidationError({"view_session_id": "Invalid view session for this share link."})
    if requires_email_gate:
        verified_email = (auth_status.get('viewer_email') or '').strip().lower()
        session_email = (view_session.viewer_email or '').strip().lower()
        if not verified_email or not session_email or verified_email != session_email:
            raise PermissionDenied("This Q&A session does not match the verified viewer.")
    return view_session


def _get_thread_context_filter(link: ShareLink, context: dict):
    if link.document_id:
        return Q(document=link.document)
    if context.get('dataroom_document'):
        return Q(dataroom_document=context['dataroom_document'])
    if context.get('dataroom_folder'):
        return Q(dataroom_folder=context['dataroom_folder'])
    return Q(
        dataroom=context['dataroom'],
        dataroom_document__isnull=True,
        dataroom_folder__isnull=True,
    )


def _build_qna_event_payload(thread: QnAThread, message: QnAMessage | None = None, sender_type: str | None = None) -> dict:
    payload = {
        'thread_id': str(thread.id),
        'thread_subject': thread.subject,
        'thread_status': thread.status,
        'sender_type': sender_type,
    }

    if message:
        payload['message_id'] = str(message.id)
    if thread.dataroom_document_id:
        payload['dataroom_document_id'] = str(thread.dataroom_document_id)
        payload['document_id'] = str(thread.dataroom_document.document_id)
        payload['document_name'] = thread.dataroom_document.name or thread.dataroom_document.document.name
    if thread.dataroom_folder_id:
        payload['dataroom_folder_id'] = str(thread.dataroom_folder_id)
        payload['dataroom_folder_name'] = thread.dataroom_folder.name
    if thread.created_by_view_session_id:
        payload['view_session_id'] = str(thread.created_by_view_session_id)
    if message and message.sent_by_view_session_id:
        payload['view_session_id'] = str(message.sent_by_view_session_id)
        payload['viewer_email'] = message.sent_by_view_session.viewer_email
    elif thread.created_by_view_session_id:
        payload['viewer_email'] = thread.created_by_view_session.viewer_email

    return payload


@extend_schema(tags=['sharelinks'])
class ShareLinkTemplateViewSet(viewsets.ModelViewSet):
    queryset = ShareLinkTemplate.objects.all()
    serializer_class = ShareLinkTemplateSerializer

    def get_queryset(self):
        return ShareLinkTemplate.objects.filter(organization=self.request.user.organization)


@extend_schema(tags=['sharelinks'])
class ShareLinkViewSet(viewsets.ModelViewSet):
    queryset = ShareLink.objects.all()
    serializer_class = ShareLinkSerializer

    def get_queryset(self):
        user = self.request.user
        dataroom_id = self.request.query_params.get('dataroom_id')
        if dataroom_id:
            accessible_datarooms = get_dataroom_queryset_for_user(user)
            dataroom = get_object_or_404(accessible_datarooms, id=dataroom_id)
            return ShareLink.objects.filter(dataroom=dataroom).prefetch_related('dataroom_settings').order_by('-created_at')

        if self.action != 'list':
            if getattr(user, 'role', '') == 'admin' and getattr(user, 'organization_id', None):
                return ShareLink.objects.filter(
                    Q(document__organization_id=user.organization_id) |
                    Q(dataroom__organization_id=user.organization_id)
                ).distinct().prefetch_related('dataroom_settings').order_by('-created_at')

        return ShareLink.objects.filter(get_accessible_share_links_q(user)).distinct().prefetch_related('dataroom_settings').order_by('-created_at')

    def perform_update(self, serializer):
        instance = self.get_object()
        if not can_user_edit_share_link(self.request.user, instance):
            raise PermissionDenied("You do not have permission to update this share link.")

        with transaction.atomic():
            locked_instance = ShareLink.objects.select_for_update().get(pk=instance.pk)
            changed_fields = {}
            if locked_instance.dataroom_id:
                vdata = serializer.validated_data
                for field in ('allow_download', 'enable_watermark'):
                    if field in vdata and vdata[field] != getattr(locked_instance, field):
                        changed_fields[field] = vdata[field]

            updated_instance = serializer.save()

            if changed_fields:
                if (
                    changed_fields.get('enable_watermark') is True
                    and not (updated_instance.watermark_text or '').strip()
                ):
                    updated_instance.watermark_text = DEFAULT_WATERMARK_TEMPLATE
                    updated_instance.save(update_fields=['watermark_text'])
                ShareLinkDataroomSetting.objects.filter(
                    share_link=updated_instance
                ).update(**changed_fields, updated_at=timezone.now())

    def perform_destroy(self, instance):
        instance = self.get_object()
        if not can_user_edit_share_link(self.request.user, instance):
            raise PermissionDenied("You do not have permission to delete this share link.")
        instance.delete()

    @action(detail=False, methods=['get'], url_path='manage')
    def manage(self, request):
        """
        Paginated personal share link management endpoint scoped to links
        accessible by the authenticated user (including inactive, expired, and
        zero-view links), with search, target/status/expiration filters, sorting,
        and summary metrics.
        """
        user = request.user
        now = timezone.now()

        # Validate enumerated query parameters against strict allowlists (Rule 14)
        allowed_target_types = {'document', 'dataroom'}
        allowed_statuses = {'active', 'revoked', 'expired'}
        allowed_expirations = {'expiring_soon', 'has_expiration', 'no_expiration', 'expired'}
        sort_map = {
            'created_at': 'created_at',
            'created': 'created_at',
            'updated_at': 'updated_at',
            'name': 'name',
            'view_count': 'view_count',
            'last_viewed_at': 'last_viewed_at',
            'expires_at': 'expires_at',
        }
        allowed_directions = {'asc', 'desc'}

        target_type = (request.query_params.get('target_type') or '').strip()
        if target_type and target_type not in allowed_target_types:
            return Response(
                {'detail': f"Invalid target_type '{target_type}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        status_param = (request.query_params.get('status') or '').strip()
        if status_param and status_param not in allowed_statuses:
            return Response(
                {'detail': f"Invalid status '{status_param}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        expiration_param = (request.query_params.get('expiration') or '').strip()
        if expiration_param and expiration_param not in allowed_expirations:
            return Response(
                {'detail': f"Invalid expiration '{expiration_param}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        raw_sort_by = (request.query_params.get('sort_by') or '').strip()
        raw_sort = (request.query_params.get('sort') or '').strip()
        if raw_sort_by and raw_sort_by not in sort_map:
            return Response(
                {'detail': f"Invalid sort_by '{raw_sort_by}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if raw_sort and raw_sort not in sort_map:
            return Response(
                {'detail': f"Invalid sort '{raw_sort}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        sort_field = raw_sort_by or raw_sort or 'created_at'

        raw_order = (request.query_params.get('order') or '').strip().lower()
        raw_direction = (request.query_params.get('direction') or '').strip().lower()
        if raw_order and raw_order not in allowed_directions:
            return Response(
                {'detail': f"Invalid order '{raw_order}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if raw_direction and raw_direction not in allowed_directions:
            return Response(
                {'detail': f"Invalid direction '{raw_direction}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        sort_direction = raw_order or raw_direction or 'desc'

        base_qs = ShareLink.objects.filter(get_accessible_share_links_q(user)).distinct()

        metrics = base_qs.aggregate(
            total_links=Count('id'),
            active_links=Count('id', filter=Q(is_active=True) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))),
            dataroom_links=Count('id', filter=Q(dataroom__isnull=False)),
            document_links=Count('id', filter=Q(document__isnull=False)),
            revoked_links=Count('id', filter=Q(is_active=False)),
            expired_links=Count('id', filter=Q(is_active=True, expires_at__lte=now)),
        )

        qs = base_qs.select_related('document', 'dataroom').annotate(
            view_count=Count('view_sessions', distinct=True),
            last_viewed_at=Max('view_sessions__viewed_at'),
        )

        # Search filter (name, slug, target document/dataroom name)
        query = request.query_params.get('search') or request.query_params.get('q')
        if query:
            query = query.strip()[:200]
            if query:
                qs = qs.filter(
                    Q(name__icontains=query) |
                    Q(slug__icontains=query) |
                    Q(document__name__icontains=query) |
                    Q(dataroom__name__icontains=query)
                )

        # Target type filter
        if target_type == 'document':
            qs = qs.filter(document__isnull=False)
        elif target_type == 'dataroom':
            qs = qs.filter(dataroom__isnull=False)

        # Status filter
        if status_param == 'active':
            qs = qs.filter(is_active=True).filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
        elif status_param == 'revoked':
            qs = qs.filter(is_active=False)
        elif status_param == 'expired':
            qs = qs.filter(is_active=True, expires_at__lte=now)

        # Expiration filter
        if expiration_param == 'expiring_soon':
            qs = qs.filter(expires_at__gt=now, expires_at__lte=now + timedelta(days=7))
        elif expiration_param == 'has_expiration':
            qs = qs.filter(expires_at__isnull=False)
        elif expiration_param == 'no_expiration':
            qs = qs.filter(expires_at__isnull=True)
        elif expiration_param == 'expired':
            qs = qs.filter(expires_at__lte=now)

        # Sorting
        order_key = sort_map[sort_field]
        is_desc = sort_direction == 'desc'
        order_expr = F(order_key).desc(nulls_last=True) if is_desc else F(order_key).asc(nulls_last=True)
        qs = qs.order_by(order_expr, '-id')

        paginator = AdminPagination()
        paginator.metrics = metrics
        page = paginator.paginate_queryset(qs, request, view=self)

        collaborator_dataroom_ids = set(
            Dataroom.objects.filter(
                collaborators__user=user,
                organization=user.organization,
            ).values_list('id', flat=True)
        )
        serializer_context = self.get_serializer_context()
        serializer_context['collaborator_dataroom_ids'] = collaborator_dataroom_ids

        serializer = PersonalShareLinkManageSerializer(
            page if page is not None else qs,
            many=True,
            context=serializer_context,
        )
        if page is not None:
            return paginator.get_paginated_response(serializer.data)
        return Response(serializer.data)

    @action(detail=True, methods=['get'], url_path='view-sessions')
    def view_sessions(self, request, pk=None):
        share_link = self.get_object()
        is_dataroom = bool(share_link.dataroom_id)
        serializer_class = DataroomViewSessionSerializer if is_dataroom else DocumentViewSessionSerializer

        view_queryset = share_link.view_sessions.select_related(
            'share_link', 'share_link__document', 'share_link__dataroom', 'viewer', 'forwarded_from'
        ).prefetch_related(
            'page_views',
            'link_clicks',
            'dataroom_visits__page_views',
            'dataroom_visits__link_clicks'
        ).all()

        paginator = StandardResultsSetPagination()
        page = paginator.paginate_queryset(view_queryset, request, view=self)
        sessions_to_serialize = page if page is not None else view_queryset

        serializer_context = self.get_serializer_context()
        serializer_context['pages_map'] = get_pages_map_for_sessions(sessions_to_serialize)

        if page is not None:
            serializer = serializer_class(page, many=True, context=serializer_context)
            return paginator.get_paginated_response(serializer.data)

        serializer = serializer_class(view_queryset, many=True, context=serializer_context)
        return Response(serializer.data)

    @action(detail=True, methods=['post'], url_path='preview')
    def create_preview_session(self, request, pk=None):
        """
        Creates a short-lived, single-use preview session for the share link owner.
        """
        share_link = self.get_object()  # This correctly uses the scoped get_queryset

        # Clean up any old, expired sessions for this link to prevent clutter
        share_link.preview_sessions.filter(expires_at__lt=timezone.now()).delete()

        session = PreviewSession.objects.create(
            share_link=share_link,
            user=request.user,
            token=secrets.token_urlsafe(32),
            expires_at=timezone.now() + timedelta(minutes=5)
        )
        return Response({'previewToken': session.token}, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['patch'], url_path='dataroom-settings')
    def dataroom_settings(self, request, pk=None):
        """
        Bulk updates settings for items within a dataroom share link.
        """
        share_link = self.get_object()
        if not share_link.dataroom:
            return Response(
                {"detail": "This share link is not for a dataroom."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Permission check: Active Link creator, Dataroom Owner, or Org Admin
        if not can_user_edit_share_link(request.user, share_link):
            raise PermissionDenied("You do not have permission to update settings for this share link.")

        serializer = ShareLinkDataroomSettingUpdateSerializer(data=request.data, many=True)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        settings_to_update = serializer.validated_data
        setting_ids = [item['id'] for item in settings_to_update]

        # Fetch all settings that match the provided IDs AND the share link.
        valid_settings_count = ShareLinkDataroomSetting.objects.filter(
            id__in=setting_ids, share_link=share_link
        ).count()

        # If the number of valid settings found doesn't match the number of IDs
        # provided, it means some IDs were invalid or didn't belong to this link.
        if valid_settings_count != len(setting_ids):
            return Response(
                {"detail": "One or more setting IDs are invalid or do not belong to this share link."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            with transaction.atomic():
                has_watermark_enabled = any(item.get('enable_watermark') is True for item in settings_to_update)
                if has_watermark_enabled and not (share_link.watermark_text or '').strip():
                    share_link.watermark_text = DEFAULT_WATERMARK_TEMPLATE
                    share_link.save(update_fields=['watermark_text'])

                # TODO: potential N+1 query problem!
                for item in settings_to_update:
                    setting_id = item.pop('id')
                    ShareLinkDataroomSetting.objects.filter(id=setting_id, share_link=share_link).update(**item)

            return Response({"detail": "Settings updated successfully."}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Failed to bulk update dataroom settings for link {pk}: {e}")
            return Response(
                {"detail": "An internal server error occurred."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


@extend_schema(tags=['sharelinks'])
class ShareLinkViewDataView(APIView):
    """
    Provides the data needed for a public viewer to render a document from a share link.
    This view includes all necessary security checks.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: dict, 401: dict, 403: dict, 404: dict, 410: dict},
    )
    def get(self, request, slug, *args, **kwargs):
        is_preview = False
        preview_token = request.query_params.get('previewToken')
        access_token = request.query_params.get('accessToken')

        if preview_token:
            try:
                with transaction.atomic():
                    session = PreviewSession.objects.select_related('user', 'share_link__created_by').select_for_update().get(token=preview_token)
                    if not session.is_expired() and session.share_link.slug == slug:
                        # Security check: Ensure the user who created the preview session
                        # is an authorized manager of the share link.
                        if can_user_manage_share_link(session.user, session.share_link):
                            is_preview = True
                            request.session['preview_owner_email'] = session.user.email
                            request.session['preview_link_id'] = str(session.share_link.id)
                            
                            # Authorize the link in the session for page requests
                            authorized_links = request.session.get('authorized_share_links', {})
                            is_owner = (session.user == session.share_link.created_by)
                            authorized_links[str(session.share_link.id)] = {
                                'password_verified': True,
                                'email_verified': True,
                                'viewer_email': session.user.email,
                                'email_method': 'owner' if is_owner else 'account',
                                'nda_accepted_version': session.share_link.nda_version,
                            }
                            request.session['authorized_share_links'] = authorized_links

                            session.delete()  # Invalidate token after use
            except PreviewSession.DoesNotExist:
                # Token is invalid, proceed with normal access checks.
                pass

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        # If the user is the owner/creator or staff, automatically authorize the session
        # in the cookie context so that subsequent anonymous page/image requests pass.
        if can_user_manage_share_link(request.user, link):
            authorized_links = request.session.get('authorized_share_links', {})
            existing_status = authorized_links.get(str(link.id), {})
            is_owner = (request.user == link.created_by)
            updated_status = {
                'password_verified': True,
                'email_verified': True,
                'viewer_email': request.user.email,
                'email_method': 'owner' if is_owner else 'account',
                'nda_accepted_version': link.nda_version,
            }
            # Preserve a validated same-link session binding for this manager so
            # opening their own referral URL in a fresh tab is rejected as self-referral.
            existing_session_id = existing_status.get('view_session_id')
            if existing_session_id:
                bound_email = (
                    ViewSession.objects.filter(id=existing_session_id, share_link=link)
                    .values_list('viewer_email', flat=True)
                    .first()
                )
                if (bound_email or '').strip().lower() == (request.user.email or '').strip().lower():
                    updated_status['view_session_id'] = existing_session_id
            authorized_links[str(link.id)] = updated_status
            request.session['authorized_share_links'] = authorized_links
        elif request.user and request.user.is_authenticated and link.dataroom_id:
            authorized_links = request.session.get('authorized_share_links', {})
            if str(link.id) in authorized_links:
                del authorized_links[str(link.id)]
                request.session['authorized_share_links'] = authorized_links

        if access_token:
            try:
                with transaction.atomic():
                    verification = EmailVerificationToken.objects.select_for_update().get(token=access_token)
                    if not verification.is_expired() and verification.share_link == link:
                        if not _is_email_in_link_audience(link, verification.email):
                            verification.delete()
                            pending_verifications = request.session.get('pending_email_verifications', {})
                            if access_token in pending_verifications:
                                del pending_verifications[access_token]
                                request.session['pending_email_verifications'] = pending_verifications
                            return Response(
                                {
                                    "message": UNAUTHORIZED_EMAIL_MESSAGE,
                                    "protectionType": "email",
                                },
                                status=status.HTTP_403_FORBIDDEN,
                            )
                        # Store the pending verification in request.session instead of authorizing/consuming on GET
                        pending_verifications = request.session.get('pending_email_verifications', {})
                        pending_verifications[access_token] = {
                            'email': verification.email,
                            'link_id': str(link.id)
                        }
                        request.session['pending_email_verifications'] = pending_verifications
                        return Response({
                            "message": "Verification token is valid. Please confirm access.",
                            "protectionType": "email",
                            "requiresConfirmation": True,
                            "emailToConfirm": verification.email,
                        }, status=status.HTTP_401_UNAUTHORIZED)
            except EmailVerificationToken.DoesNotExist:
                logger.debug(f"Invalid or expired access token used for share link {slug}: {access_token}")
                pass  # Token is invalid, proceed with normal checks.

        # --- SERVER-SIDE ACCESS CONTROL ---
        auth_error, _ = _verify_share_link_session_authorization(link, request, is_preview=is_preview, require_session=False)
        if auth_error:
            return auth_error

        # If all checks passed (or there were none), authorize the session for page views.
        auth_status = request.session.get('authorized_share_links', {}).get(str(link.id), {})
        if not auth_status:
            authorized_links = request.session.get('authorized_share_links', {})
            # Store False for password_verified and email_verified rather than True.
            # An entry exists (truthy non-empty dict), satisfying require_session checks for
            # unprotected links. If the owner later adds a password or email gate, the session
            # will not falsely inherit bypass privileges and will be rejected until the real gate runs.
            authorized_links[str(link.id)] = {
                'password_verified': False,
                'email_verified': False,
                'viewer_email': '',
                'nda_accepted_version': 0,
            }
            request.session['authorized_share_links'] = authorized_links

        # If all checks pass, proceed to fetch and return data based on link type.
        dataroom_document_id = request.query_params.get('dataroom_document_id')

        document_to_return = None
        dataroom_setting = None  # To hold the setting if it's a dataroom link
        dataroom_context = None
        # Case 1: Fetching a specific document from within a dataroom link.
        if link.dataroom and dataroom_document_id:
            try:
                # Security check: ensure the requested document is part of this dataroom
                # and is visible according to the link's settings.
                setting = _resolve_dataroom_document_setting(
                    link, dataroom_document_id, visible_only=True
                )
                document_to_return = setting.dataroom_document.document
                dataroom_setting = setting
                
                dataroom = link.dataroom
                
                folder = setting.dataroom_document.folder
                parent_folder_id = folder.id if folder else None
                breadcrumbs = _build_dataroom_breadcrumbs(folder, dataroom=dataroom)

                org = _get_share_link_organization(link)
                branding_data = _build_dataroom_branding_payload(dataroom, org)

                dataroom_context = {
                    'id': dataroom.id,
                    'name': dataroom.name,
                    'show_file_index': dataroom.show_file_index,
                    'updated_at': dataroom.updated_at.isoformat(),
                    **branding_data,
                    'parent_folder_id': parent_folder_id,
                    'breadcrumbs': breadcrumbs,
                }
            except serializers.ValidationError as e:
                return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
            except ShareLinkDataroomSetting.DoesNotExist:
                return Response({"detail": "You do not have permission to view this document through this link."}, status=status.HTTP_403_FORBIDDEN)

        # Case 2: Fetching a direct document link.
        elif link.document:
            document_to_return = link.document

        if document_to_return:
            document = document_to_return
            primary_version = document.versions.filter(is_primary=True).first()

            authorized_links = request.session.get('authorized_share_links', {})
            auth_status = authorized_links.get(str(link.id), {})
            view_session_id = auth_status.get('view_session_id')
            dataroom_visit_id = request.query_params.get('dataroom_visit_id')
            viewer_email = auth_status.get('viewer_email', '')
            view_session = None
            
            if view_session_id:
                view_session = ViewSession.objects.filter(
                    id=view_session_id,
                    share_link=link,
                ).only(
                    'viewer_email',
                    'viewed_at',
                    'ip_address',
                    'country',
                    'city',
                    'latitude',
                    'longitude',
                ).first()
                if not viewer_email and view_session:
                    viewer_email = view_session.viewer_email

            if not primary_version or document.status != 'ready':
                return Response(
                    {"message": "Document is not yet ready for viewing."},
                    status=status.HTTP_400_BAD_REQUEST
                )

            if link.dataroom and dataroom_document_id:
                session_identifier = view_session_id
                if not session_identifier:
                    if not request.session.session_key:
                        request.session.save()
                    session_identifier = request.session.session_key

                dedup_key = f"dataroom_doc_viewed:{link.id}:{session_identifier}:{document.id}"
                if cache.add(dedup_key, True, timeout=7200):
                    extra_payload = {
                        'document_id': str(document.id),
                        'document_name': document.name,
                    }
                    if viewer_email:
                        extra_payload['viewer_email'] = viewer_email
                    if view_session_id:
                        extra_payload['view_session_id'] = view_session_id
                    if dataroom_visit_id:
                        extra_payload['dataroom_visit_id'] = dataroom_visit_id
                    _dispatch_automation_event(link, 'document_viewed', extra_payload, view_session=view_session)

            renderer = get_renderer(primary_version)
            preview_mode = renderer.get_preview_mode(primary_version)
            render_status = renderer.enqueue_render_task(primary_version)

            preview_status = preview_status_for_render_status(render_status)
            if preview_mode in {'client_pdf', 'markdown'}:
                preview_status = 'ready'

            # Determine the correct settings to use (link vs. item-specific)
            allow_download = link.allow_download
            enable_watermark = link.enable_watermark

            if dataroom_setting:
                allow_download = dataroom_setting.allow_download
                enable_watermark = dataroom_setting.enable_watermark

            # Forcefully disable video downloading if watermarking is enabled
            if document.type == 'video' and enable_watermark:
                allow_download = False

            # Forcefully disable downloading if watermarking is enabled but file exceeds watermark size limit
            max_watermark_mb = get_max_watermark_file_size_mb()
            file_size = (primary_version.file_size if primary_version else 0) or getattr(document, 'file_size', 0) or 0
            if enable_watermark and file_size > (max_watermark_mb * 1024 * 1024):
                allow_download = False

            # Watermarking is not supported for video previews
            if document.type == 'video':
                enable_watermark = False

            pages_data = []
            if renderer.should_serve_pages(primary_version, render_status):
                pages_data = prepare_pages_data(
                    document,
                    primary_version,
                    share_link=link,
                    dataroom_document_id=(
                        dataroom_setting.dataroom_document_id if dataroom_setting else None
                    ),
                    enable_watermark_override=(
                        dataroom_setting.enable_watermark if dataroom_setting else None
                    ),
                )

            download_url = None
            effective_watermark_text = get_effective_watermark_text(link)
            is_watermarked = bool(enable_watermark)
            if allow_download:
                if is_watermarked:
                    base_url = f"/api/v1/links/{link.slug}/download-file/"
                    if link.dataroom:
                        download_url = urljoin(
                            settings.SITE_DOMAIN,
                            f"{base_url}?dataroom_document_id={dataroom_setting.dataroom_document_id}"
                        )
                    else:
                        download_url = urljoin(settings.SITE_DOMAIN, base_url)
                elif document.type == 'image' and pages_data:
                    # For images, the download URL is the same as the single page's URL.
                    download_url = pages_data[0]['url']
                elif primary_version and primary_version.original_storage_key:
                    try:
                        download_url = fileserver_client.generate_download_url(
                            primary_version.original_storage_key, is_internal=False, filename=primary_version.get_filename()
                        )
                    except APIException:
                        # If file server is down, we can't generate a download URL.
                        download_url = None

            # Resolve watermark template tokens for the frontend CSS overlay and
            # preview cache-busting query param. The raw template (e.g.
            # "{{ip-address}} {{email}}") is resolved here so the client does
            # not need to know the viewer's email or IP.
            resolved_watermark_text = (
                _render_watermark_text(effective_watermark_text, request, viewer_email=viewer_email)
                if is_watermarked else ''
            )

            # Every share-link PDF.js preview comes from the session-gated
            # /preview-pdf/ endpoint, never a signed URL to the original.
            # Append a short version token so replacing the primary version or
            # watermark config immediately busts the browser's private cache.
            pdf_preview_url = None
            if preview_mode == 'client_pdf':
                version_token = _build_pdf_preview_version_token(
                    document, primary_version, is_watermarked, resolved_watermark_text
                )
                base_url = f"/api/v1/links/{link.slug}/preview-pdf/"
                if link.dataroom:
                    base_url = (
                        f"{base_url}?dataroom_document_id="
                        f"{dataroom_setting.dataroom_document_id}&v={version_token}"
                    )
                else:
                    base_url = f"{base_url}?v={version_token}"
                pdf_preview_url = urljoin(settings.SITE_DOMAIN, base_url)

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
                "link_type": "document",
                "id": document.id,
                "name": (dataroom_setting.dataroom_document.name or document.name) if dataroom_setting else document.name,
                "type": document.type,
                "num_pages": document.num_pages,
                "download_only": document.is_download_only,
                "file_size": primary_version.file_size if primary_version else None,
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
                "link_settings": {
                    "id": link.id,
                    "allow_download": allow_download,
                    "enable_qna": link.qna_enabled,
                    "enable_watermark": enable_watermark,
                    # Configured template string (e.g. "CONFIDENTIAL - {{email}}") for metadata and backward compatibility.
                    "watermark_text": effective_watermark_text if is_watermarked else link.watermark_text,
                    # Interpolated final text (with {{email}}, {{ip-address}}, etc.) for client-side visual overlays (PDF.js, Markdown, Spreadsheet).
                    "resolved_watermark_text": resolved_watermark_text,
                    "require_nda": link.require_nda,
                    "has_password": bool(link.password),
                    "requires_email": bool(link.requires_email),
                    "requires_email_verification": bool(link.requires_email_verification),
                    "enable_external_signing": bool(link.enable_external_signing),
                    "is_restricted": bool(
                        link.password
                        or link.requires_email
                        or link.requires_email_verification
                        or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
                    ),
                }
            }
            if link.document_id and not link.dataroom_id:
                session_auth = request.session.get('authorized_share_links', {}).get(str(link.id), {})
                current_submission_data = None
                if (
                    link.enable_external_signing
                    and session_auth.get('email_method') == 'verified'
                    and viewer_email
                ):
                    current_submission = ExternalSignatureSubmission.objects.filter(
                        share_link=link,
                        signer_email=viewer_email.strip().lower(),
                    ).first()
                    if current_submission:
                        current_submission_data = PublicExternalSignatureSubmissionSerializer(current_submission).data
                response_data["external_signing"] = {
                    "enabled": bool(link.enable_external_signing),
                    "max_upload_file_size_mb": get_dynamic_setting('MAX_UPLOAD_FILE_SIZE_MB'),
                    "current_version": (
                        {
                            "id": str(primary_version.id),
                            "version_number": primary_version.version_number,
                        }
                        if primary_version else None
                    ),
                    "current_submission": current_submission_data,
                }
            if dataroom_context:
                response_data["dataroom_context"] = dataroom_context
            return Response(response_data, status=status.HTTP_200_OK)

        # Case 3: Fetching the content list for a dataroom link.
        elif link.dataroom:
            dataroom = link.dataroom
            parent_id = request.query_params.get('parent_id')
            try:
                limit = int(request.query_params.get('limit', DATAROOM_VIEWDATA_DEFAULT_LIMIT))
            except (TypeError, ValueError):
                limit = DATAROOM_VIEWDATA_DEFAULT_LIMIT
            try:
                offset = int(request.query_params.get('offset', 0))
            except (TypeError, ValueError):
                offset = 0
            limit = max(1, min(limit, DATAROOM_VIEWDATA_MAX_LIMIT))
            offset = max(0, offset)
            current_parent_id = None
            breadcrumbs = []
            if parent_id:
                try:
                    requested_parent = DataroomFolder.objects.filter(
                        id=parent_id, dataroom=dataroom
                    ).select_related('parent__parent__parent__parent').first()
                except (ValueError, DjangoValidationError):
                    requested_parent = None

                if not requested_parent:
                    return Response(
                        {"detail": "You do not have permission to view this folder through this link."},
                        status=status.HTTP_403_FORBIDDEN
                    )
                if not _is_dataroom_folder_path_visible(link, requested_parent):
                    return Response(
                        {"detail": "You do not have permission to view this folder through this link."},
                        status=status.HTTP_403_FORBIDDEN
                    )
                current_parent_id = requested_parent.id
                breadcrumbs = _build_dataroom_breadcrumbs(requested_parent, dataroom=dataroom, raise_on_missing=True)

            # Fetch only direct children within the requested scope.
            folders_qs = DataroomFolder.objects.filter(dataroom=dataroom)
            docs_qs = DataroomDocument.objects.filter(
                dataroom=dataroom, document__deleted_at__isnull=True
            ).select_related('document', 'folder').prefetch_related('document__versions')
            if current_parent_id:
                folders_qs = folders_qs.filter(parent_id=current_parent_id)
                docs_qs = docs_qs.filter(folder_id=current_parent_id)
            else:
                folders_qs = folders_qs.filter(parent__isnull=True)
                docs_qs = docs_qs.filter(folder__isnull=True)
            scoped_folders = list(folders_qs.order_by('created_at', 'id'))
            scoped_docs = list(docs_qs.order_by('created_at', 'id'))
            scoped_folder_ids = [folder.id for folder in scoped_folders]
            scoped_doc_ids = [doc.id for doc in scoped_docs]

            folder_settings = {
                str(row['dataroom_folder_id']): {
                    'allow_download': row['allow_download'],
                    'enable_watermark': row['enable_watermark'],
                    'is_visible': row['is_visible'],
                }
                for row in link.dataroom_settings.filter(
                    dataroom_folder_id__in=scoped_folder_ids
                ).values('dataroom_folder_id', 'is_visible', 'allow_download', 'enable_watermark')
            }
            doc_settings = {
                str(row['dataroom_document_id']): {
                    'allow_download': row['allow_download'],
                    'enable_watermark': row['enable_watermark'],
                    'is_visible': row['is_visible'],
                }
                for row in link.dataroom_settings.filter(
                    dataroom_document_id__in=scoped_doc_ids
                ).values('dataroom_document_id', 'is_visible', 'allow_download', 'enable_watermark')
            }

            scope_folders = [
                folder for folder in scoped_folders
                if folder_settings.get(str(folder.id), {}).get('is_visible', False)
            ]
            scope_docs = [
                doc for doc in scoped_docs
                if doc_settings.get(str(doc.id), {}).get('is_visible', False)
            ]

            max_watermark_mb = get_max_watermark_file_size_mb()
            max_watermark_bytes = max_watermark_mb * 1024 * 1024

            folder_settings_map = {}
            for folder in scope_folders:
                folder_row = folder_settings[str(folder.id)]
                folder_effective_download = bool(folder_row['allow_download'])
                folder_settings_map[folder.id] = {
                    'allow_download': folder_effective_download,
                    'enable_watermark': folder_row['enable_watermark'],
                }

            doc_settings_map = {}
            for doc in scope_docs:
                doc_row = doc_settings[str(doc.id)]
                doc_effective_download = bool(doc_row['allow_download'])
                doc_watermark = doc_row['enable_watermark']

                if doc_effective_download and doc_watermark:
                    d = doc.document
                    if not d or d.type == 'video':
                        doc_effective_download = False
                    else:
                        primary_version = next((v for v in d.versions.all() if v.is_primary), None)
                        file_size = (primary_version.file_size if primary_version else 0) or getattr(d, 'file_size', 0) or 0
                        if file_size > max_watermark_bytes:
                            doc_effective_download = False
                        elif d.type not in {'image', 'pdf'} and not (d.type == 'document' and bool(primary_version and primary_version.storage_key)):
                            doc_effective_download = False

                doc_settings_map[doc.id] = {
                    'allow_download': doc_effective_download,
                    'enable_watermark': doc_watermark,
                }

            settings_map = {**folder_settings_map, **doc_settings_map}

            # Use context to pass settings to serializers
            serializer_context = {'request': request, 'settings_map': settings_map}
            serialized_docs = PublicDataroomDocumentSerializer(scope_docs, many=True, context=serializer_context).data
            serialized_folders = PublicDataroomFolderSerializer(scope_folders, many=True, context=serializer_context).data

            merged_items = (
                [{'type': 'folder', **item} for item in serialized_folders] +
                [{'type': 'document', **item} for item in serialized_docs]
            )
            order_rows = list(
                DataroomItemOrder.objects.filter(
                    dataroom=dataroom,
                    parent_folder_id=current_parent_id,
                ).order_by('position', 'created_at', 'id')
            )
            if order_rows:
                item_map = {(item['type'], str(item['id'])): item for item in merged_items}
                ordered_items = []
                used_keys = set()
                for row in order_rows:
                    if row.item_type == DataroomItemOrder.ITEM_TYPE_FOLDER and row.folder_id:
                        key = ('folder', str(row.folder_id))
                    elif row.item_type == DataroomItemOrder.ITEM_TYPE_DOCUMENT and row.dataroom_document_id:
                        key = ('document', str(row.dataroom_document_id))
                    else:
                        continue
                    item = item_map.get(key)
                    if item:
                        ordered_items.append({**item, 'position': row.position})
                        used_keys.add(key)
                remaining_items = [
                    item for item in merged_items if (item['type'], str(item['id'])) not in used_keys
                ]
                remaining_items.sort(key=lambda i: (i.get('updated_at', ''), str(i.get('id', ''))))
                next_position = (max((i.get('position', 0) for i in ordered_items), default=-1) + 1)
                for idx, item in enumerate(remaining_items):
                    ordered_items.append({**item, 'position': next_position + idx})
                merged_items = ordered_items
            else:
                merged_items.sort(key=lambda i: (i.get('updated_at', ''), str(i.get('id', ''))))
                merged_items = [{**item, 'position': idx} for idx, item in enumerate(merged_items)]

            # NOTE: Pagination is currently applied in-memory after assembling
            # and ordering the full visible scope. This keeps behavior simple
            # and stable for mixed folder/document ordering.
            #
            # Future optimization path:
            # 1) page IDs from DB in scope order (prefer DataroomItemOrder),
            # 2) fetch only page targets + their settings,
            # 3) preserve the same response contract.
            total_count = len(merged_items)
            paginated_items = merged_items[offset: offset + limit]
            next_offset = offset + limit if (offset + limit) < total_count else None

            org = _get_share_link_organization(link)
            branding_data = _build_dataroom_branding_payload(dataroom, org)

            authorized_links = request.session.get('authorized_share_links', {})
            auth_status = authorized_links.get(str(link.id), {})
            viewer_email = auth_status.get('viewer_email', '')
            effective_watermark_text = get_effective_watermark_text(link)
            resolved_watermark_text = (
                _render_watermark_text(effective_watermark_text, request, viewer_email=viewer_email)
                if link.enable_watermark else ''
            )

            response_data = {
                'link_type': 'dataroom',
                'id': dataroom.id,
                'name': dataroom.name,
                'show_file_index': dataroom.show_file_index,
                'updated_at': dataroom.updated_at.isoformat(),
                **branding_data,
                'current_parent_id': current_parent_id,
                'breadcrumbs': breadcrumbs,
                'items': paginated_items,
                'pagination': {
                    # Contract intentionally mirrors common limit/offset APIs.
                    # This allows frontend load-more without assuming page numbers.
                    'limit': limit,
                    'offset': offset,
                    'count': total_count,
                    'has_more': next_offset is not None,
                    'next_offset': next_offset,
                },
                'link_settings': {
                    'id': link.id,
                    'allow_download': link.allow_download,
                    'enable_qna': link.qna_enabled,
                    'enable_watermark': link.enable_watermark,
                    # Configured template string (e.g. "CONFIDENTIAL - {{email}}") for metadata and backward compatibility.
                    'watermark_text': effective_watermark_text if link.enable_watermark else link.watermark_text,
                    # Interpolated final text (with {{email}}, {{ip-address}}, etc.) for client-side visual overlays (PDF.js, Markdown, Spreadsheet).
                    'resolved_watermark_text': resolved_watermark_text,
                    'require_nda': link.require_nda,
                    'has_password': bool(link.password),
                    'requires_email': bool(link.requires_email),
                    'requires_email_verification': bool(link.requires_email_verification),
                    'is_restricted': bool(
                        link.password
                        or link.requires_email
                        or link.requires_email_verification
                        or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST
                    ),
                }
            }
            return Response(response_data, status=status.HTTP_200_OK)

        return Response({"detail": "This link does not point to a valid resource."}, status=status.HTTP_404_NOT_FOUND)


class PerSlugScopedRateThrottle(ScopedRateThrottle):
    """
    A custom throttle that scopes the rate limit to a combination of the user's
    IP address and the share link's slug. This prevents a single IP from being
    blocked across all links if it targets just one.
    """
    def get_cache_key(self, request, view):
        # The 'slug' is retrieved from the URL kwargs.
        slug = view.kwargs.get('slug')

        # Use a more robust identifier that combines the standard IP-based ident
        # with the slug for per-link throttling.
        ident = self.get_ident(request)

        return self.cache_format % {
            'scope': self.scope,
            'ident': f"{ident}:{slug}"
        }


@extend_schema(tags=['sharelinks'])
class ShareLinkPublicMetaView(APIView):
    """Provides safe public metadata for password/email pre-access screens."""
    permission_classes = [permissions.AllowAny]

    @extend_schema(responses={200: dict, 404: dict, 410: dict})
    def get(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        return Response(_build_share_link_public_meta(link, request=request), status=status.HTTP_200_OK)


@extend_schema(tags=['sharelinks'])
class ShareLinkQnAThreadListCreateView(APIView):
    permission_classes = [permissions.AllowAny]

    def _get_context_from_request(self, link, request):
        return _resolve_qna_context_for_link(
            link,
            dataroom_document_id=request.data.get('dataroom_document_id') or request.query_params.get('dataroom_document_id'),
            dataroom_folder_id=request.data.get('dataroom_folder_id') or request.query_params.get('dataroom_folder_id'),
        )

    @extend_schema(responses={200: QnAThreadSerializer(many=True), 404: dict, 410: dict})
    def get(self, request, slug, *args, **kwargs):
        # TODO: Normalize Q&A errors through DRF's exception handler so public
        # Q&A endpoints consistently return {"detail": ...} payloads.
        try:
            link = _get_active_share_link(slug)
            _get_authorized_qna_view_session(request, link, request.query_params.get('view_session_id'))
            context = self._get_context_from_request(link, request)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        queryset = (
            QnAThread.objects.filter(share_link=link)
            .filter(_get_thread_context_filter(link, context))
            .select_related(
                'share_link', 'dataroom', 'document', 'dataroom_document__document',
                'dataroom_folder', 'created_by_user', 'created_by_viewer',
                'created_by_view_session',
            )
            .prefetch_related('messages__sent_by_user', 'messages__sent_by_viewer', 'messages__sent_by_view_session')
        )
        serializer = QnAThreadSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        request=QnAThreadCreateSerializer,
        responses={201: QnAThreadSerializer, 404: dict, 410: dict}
    )
    def post(self, request, slug, *args, **kwargs):
        serializer = QnAThreadCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # TODO: Normalize Q&A errors through DRF's exception handler so public
        # Q&A endpoints consistently return {"detail": ...} payloads.
        try:
            link = _get_active_share_link(slug)
            view_session = _get_authorized_qna_view_session(
                request,
                link,
                serializer.validated_data.get('view_session_id'),
            )
            context = _resolve_qna_context_for_link(
                link,
                dataroom_document_id=serializer.validated_data.get('dataroom_document_id'),
                dataroom_folder_id=serializer.validated_data.get('dataroom_folder_id'),
            )
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        organization = _get_share_link_organization(link)
        viewer = view_session.viewer
        if not viewer and view_session.viewer_email and organization:
            viewer, _created = Viewer.objects.get_or_create(
                organization=organization,
                email=view_session.viewer_email.strip().lower(),
            )
            view_session.viewer = viewer
            view_session.save(update_fields=['viewer'])

        with transaction.atomic():
            thread = QnAThread.objects.create(
                organization=organization,
                share_link=link,
                created_by_viewer=viewer,
                created_by_view_session=view_session,
                subject=serializer.validated_data['subject'],
                **context,
            )
            message = QnAMessage.objects.create(
                thread=thread,
                body=serializer.validated_data['body'],
                sent_by_viewer=viewer,
                sent_by_view_session=view_session,
            )

        _dispatch_automation_event(
            link,
            'qna_thread_created',
            _build_qna_event_payload(thread, message, sender_type='viewer'),
            view_session=view_session,
        )
        response = QnAThreadSerializer(thread, context={'request': request})
        return Response(response.data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['sharelinks'])
class ShareLinkQnASummaryView(APIView):
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={
            200: inline_serializer(
                name='ShareLinkQnASummaryResponse',
                fields={
                    'thread_count': serializers.IntegerField(),
                    'open_thread_count': serializers.IntegerField(),
                    'message_count': serializers.IntegerField(),
                }
            )
        }
    )
    def get(self, request, slug, *args, **kwargs):
        # TODO: Normalize Q&A errors through DRF's exception handler so public
        # Q&A endpoints consistently return {"detail": ...} payloads.
        try:
            link = _get_active_share_link(slug)
            _get_authorized_qna_view_session(request, link, request.query_params.get('view_session_id'))
            context = _resolve_qna_context_for_link(
                link,
                dataroom_document_id=request.query_params.get('dataroom_document_id'),
                dataroom_folder_id=request.query_params.get('dataroom_folder_id'),
            )
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        summary = (
            QnAThread.objects.filter(share_link=link)
            .filter(_get_thread_context_filter(link, context))
            .aggregate(
                thread_count=Count('id', distinct=True),
                open_thread_count=Count('id', filter=Q(status=QnAThread.STATUS_OPEN), distinct=True),
                message_count=Count('messages', distinct=True),
            )
        )
        return Response(summary, status=status.HTTP_200_OK)


@extend_schema(tags=['sharelinks'])
class ShareLinkQnAMessageListCreateView(APIView):
    permission_classes = [permissions.AllowAny]

    def _get_thread_for_viewer(self, request, slug, thread_id, view_session_id):
        link = _get_active_share_link(slug)
        view_session = _get_authorized_qna_view_session(request, link, view_session_id)
        thread = (
            QnAThread.objects.filter(id=thread_id, share_link=link)
            .select_related(
                'share_link', 'dataroom', 'document', 'dataroom_document__document',
                'dataroom_document__folder', 'dataroom_folder',
            )
            .first()
        )
        if not thread:
            raise NotFound(detail="Q&A thread not found.")

        if link.dataroom_id:
            if thread.dataroom_document_id:
                _resolve_qna_context_for_link(link, dataroom_document_id=thread.dataroom_document_id)
            elif thread.dataroom_folder_id:
                _resolve_qna_context_for_link(link, dataroom_folder_id=thread.dataroom_folder_id)
        return link, view_session, thread

    @extend_schema(responses={200: QnAMessageSerializer(many=True), 404: dict, 410: dict})
    def get(self, request, slug, thread_id, *args, **kwargs):
        # TODO: Normalize Q&A errors through DRF's exception handler so public
        # Q&A endpoints consistently return {"detail": ...} payloads.
        try:
            _, _, thread = self._get_thread_for_viewer(
                request,
                slug,
                thread_id,
                request.query_params.get('view_session_id'),
            )
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        queryset = thread.messages.select_related('sent_by_user', 'sent_by_viewer', 'sent_by_view_session')
        serializer = QnAMessageSerializer(queryset, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    @extend_schema(
        request=QnAMessageCreateSerializer,
        responses={201: QnAMessageSerializer, 404: dict, 410: dict}
    )
    def post(self, request, slug, thread_id, *args, **kwargs):
        serializer = QnAMessageCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        # TODO: Normalize Q&A errors through DRF's exception handler so public
        # Q&A endpoints consistently return {"detail": ...} payloads.
        try:
            link, view_session, thread = self._get_thread_for_viewer(
                request,
                slug,
                thread_id,
                serializer.validated_data.get('view_session_id'),
            )
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        if thread.status == QnAThread.STATUS_CLOSED:
            return Response({"detail": "This Q&A thread is closed."}, status=status.HTTP_403_FORBIDDEN)

        organization = _get_share_link_organization(link)
        viewer = view_session.viewer
        if not viewer and view_session.viewer_email and organization:
            viewer, _created = Viewer.objects.get_or_create(
                organization=organization,
                email=view_session.viewer_email.strip().lower(),
            )
            view_session.viewer = viewer
            view_session.save(update_fields=['viewer'])

        message = QnAMessage.objects.create(
            thread=thread,
            body=serializer.validated_data['body'],
            sent_by_viewer=viewer,
            sent_by_view_session=view_session,
        )
        thread.save(update_fields=['updated_at'])
        _dispatch_automation_event(
            link,
            'qna_message_created',
            _build_qna_event_payload(thread, message, sender_type='viewer'),
            view_session=view_session,
        )
        response = QnAMessageSerializer(message, context={'request': request})
        return Response(response.data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['sharelinks'])
class QnAThreadViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    # Dummy queryset for OpenAPI schema generation to infer lookup field type without executing get_queryset().
    queryset = QnAThread.objects.none()
    serializer_class = QnAThreadSerializer

    def get_queryset(self):
        queryset = (
            QnAThread.objects.filter(organization=self.request.user.organization)
            .select_related(
                'share_link', 'dataroom', 'document', 'dataroom_document__document',
                'dataroom_folder', 'created_by_user', 'created_by_viewer',
                'created_by_view_session',
            )
            .prefetch_related('messages__sent_by_user', 'messages__sent_by_viewer', 'messages__sent_by_view_session')
        )
        if self.request.user.role != 'admin':
            accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(self.request.user))
            accessible_datarooms = get_dataroom_queryset_for_user(self.request.user)
            queryset = queryset.filter(
                Q(share_link__in=accessible_links)
                | Q(document__created_by=self.request.user)
                | Q(dataroom__in=accessible_datarooms)
            )

        share_link_id = self.request.query_params.get('share_link_id')
        document_id = self.request.query_params.get('document_id')
        dataroom_id = self.request.query_params.get('dataroom_id')
        thread_status = self.request.query_params.get('status')
        if share_link_id:
            queryset = queryset.filter(share_link_id=share_link_id)
        if document_id:
            # Document-level owner inbox should include both direct document
            # links and dataroom entries that wrap the same underlying document.
            queryset = queryset.filter(
                Q(document_id=document_id)
                | Q(dataroom_document__document_id=document_id)
            )
        if dataroom_id:
            queryset = queryset.filter(dataroom_id=dataroom_id)
        if thread_status:
            queryset = queryset.filter(status=thread_status)
        return queryset

    def _get_manageable_share_link(self, share_link_id):
        queryset = ShareLink.objects.select_related('document', 'dataroom', 'created_by').filter(
            id=share_link_id,
            created_by__organization=self.request.user.organization,
        )
        if self.request.user.role != 'admin':
            queryset = queryset.filter(get_accessible_share_links_q(self.request.user))
        link = queryset.first()
        if not link:
            raise NotFound(detail="Share link not found.")
        return link

    def create(self, request, *args, **kwargs):
        serializer = QnAOwnerThreadCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            link = self._get_manageable_share_link(serializer.validated_data['share_link_id'])
            if not link.qna_enabled:
                raise serializers.ValidationError(
                    {'message': 'Q&A is disabled for this link.'}
                )
            # Owner-created threads are intentionally limited to the current
            # document or dataroom page. Item-level dataroom context remains a
            # viewer-only workflow until owner item-level Q&A is designed.
            if (
                serializer.validated_data.get('dataroom_document_id')
                or serializer.validated_data.get('dataroom_folder_id')
            ):
                raise serializers.ValidationError(
                    {'message': 'Owner-created Q&A threads must use the share link root context.'}
                )
            if link.document_id:
                context = {'document': link.document}
            elif link.dataroom_id:
                context = {'dataroom': link.dataroom}
            else:
                raise serializers.ValidationError(
                    {'message': 'Share link is not attached to a document or dataroom.'}
                )
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except serializers.ValidationError as e:
            return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except PermissionDenied as e:
            return Response({"detail": str(e.detail)}, status=status.HTTP_403_FORBIDDEN)

        with transaction.atomic():
            thread = QnAThread.objects.create(
                organization=self.request.user.organization,
                share_link=link,
                created_by_user=self.request.user,
                subject=serializer.validated_data['subject'],
                **context,
            )
            message = QnAMessage.objects.create(
                thread=thread,
                body=serializer.validated_data['body'],
                sent_by_user=self.request.user,
            )

        _dispatch_automation_event(
            link,
            'qna_thread_created',
            _build_qna_event_payload(thread, message, sender_type='user'),
        )
        return Response(QnAThreadSerializer(thread, context={'request': request}).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        thread = self.get_object()
        serializer = QnAThreadStatusUpdateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        new_status = serializer.validated_data['status']
        old_status = thread.status
        if old_status != new_status:
            thread.status = new_status
            thread.save(update_fields=['status', 'updated_at'])
            event_type = 'qna_thread_closed' if new_status == QnAThread.STATUS_CLOSED else 'qna_thread_reopened'
            _dispatch_automation_event(
                thread.share_link,
                event_type,
                _build_qna_event_payload(thread, sender_type='user'),
            )

        return Response(QnAThreadSerializer(thread, context={'request': request}).data, status=status.HTTP_200_OK)

    @action(detail=True, methods=['post'], url_path='messages')
    def create_message(self, request, pk=None):
        thread = self.get_object()
        serializer = QnAMessageCreateSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        message = QnAMessage.objects.create(
            thread=thread,
            body=serializer.validated_data['body'],
            sent_by_user=self.request.user,
        )
        thread.save(update_fields=['updated_at'])
        _dispatch_automation_event(
            thread.share_link,
            'qna_message_created',
            _build_qna_event_payload(thread, message, sender_type='user'),
        )
        return Response(QnAMessageSerializer(message, context={'request': request}).data, status=status.HTTP_201_CREATED)


@extend_schema(tags=['sharelinks'])
class ShareLinkVerifyPasswordView(APIView):
    """
    Verifies the password for a share link and authorizes the session.
    """
    throttle_classes = [PerSlugScopedRateThrottle]
    throttle_scope = 'password_verify'
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=ShareLinkPasswordSerializer,
        responses={200: dict, 400: dict, 401: dict, 404: dict, 410: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        if not link.password:
            return Response(
                {"message": "This link is not password protected."},
                status=status.HTTP_400_BAD_REQUEST
            )

        authorized_links = request.session.get('authorized_share_links', {})
        auth_status = authorized_links.get(str(link.id)) or {}
        gate_error = _check_sequential_gate_prerequisites(link, auth_status, target_gate='password')
        if gate_error:
            return gate_error

        serializer = ShareLinkPasswordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        password = serializer.validated_data['password']
        if secrets.compare_digest(password, link.password):
            # Password is correct. Store granular authorization in the session without duplicate session read.
            current_status = authorized_links.get(str(link.id), {})
            current_status['password_verified'] = True
            authorized_links[str(link.id)] = current_status
            request.session['authorized_share_links'] = authorized_links
            return Response({"message": "Password verified successfully."}, status=status.HTTP_200_OK)
        else:
            return Response(
                {"message": "Invalid password.", "protectionType": "password"},
                status=status.HTTP_401_UNAUTHORIZED
            )


@extend_schema(tags=['sharelinks'])
class ShareLinkAcceptNDAView(APIView):
    """
    Accepts the NDA for a share link and authorizes the session.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=inline_serializer(
            name='ShareLinkAcceptNDASerializer',
            fields={
                'view_session_id': serializers.CharField(required=False, allow_null=True, allow_blank=True),
                'ref': serializers.CharField(required=False, allow_null=True, allow_blank=True),
            }
        ),
        responses={200: dict, 400: dict, 404: dict, 410: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        if not link.require_nda:
            return Response(
                {"message": "This link does not require an NDA."},
                status=status.HTTP_400_BAD_REQUEST
            )

        authorized_links = request.session.get('authorized_share_links', {})
        auth_status = authorized_links.get(str(link.id)) or {}
        gate_error = _check_sequential_gate_prerequisites(link, auth_status, target_gate='nda')
        if gate_error:
            return gate_error

        # Resolve viewer and view_session strictly from server-side session context
        viewer = None
        viewer_email = auth_status.get('viewer_email')
        if viewer_email:
            try:
                org = _get_share_link_organization(link)
                viewer = Viewer.objects.get(organization=org, email=viewer_email.strip().lower())
            except Viewer.DoesNotExist:
                pass

        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:255]

        view_session = None
        view_session_id = None
        existing_session_id = auth_status.get('view_session_id')
        if existing_session_id:
            try:
                candidate = ViewSession.objects.get(id=existing_session_id, share_link=link)
                # Reuse an existing bound session only when no email is authorized yet or
                # its recorded email matches, so email-gated flows (e.g. Q&A) do not reuse
                # an anonymous or mismatched ViewSession.
                normalized_viewer_email = (viewer_email or '').strip().lower()
                candidate_email = (candidate.viewer_email or '').strip().lower()
                if not normalized_viewer_email or candidate_email == normalized_viewer_email:
                    view_session = candidate
                    view_session_id = str(view_session.id)
            except ViewSession.DoesNotExist:
                pass

        # If no view_session exists (e.g. anonymous link or first-time viewer),
        # create a ViewSession on the fly for them so we can tie the NDAAcceptance.
        if not view_session:
            email_val = viewer.email if viewer else (viewer_email or '')
            
            # GeoIP lookup
            location_data = {}
            if ip_address and settings.GEOIP:
                try:
                    location_data = settings.GEOIP.city(ip_address)
                except AddressNotFoundError:
                    pass
                except Exception as e:
                    logger.error(f"GeoIP2 lookup failed: {e}")

            email_method = auth_status.get('email_method', '')
            if not email_val and request.user.is_authenticated:
                email_val = request.user.email
                is_owner = (request.user == link.created_by)
                email_method = 'owner' if is_owner else 'account'

            raw_ref = _normalize_ref_token(request.data.get('ref')) or _normalize_ref_token(
                request.query_params.get('ref')
            )
            forwarded_from = _resolve_forwarded_from_session(request, link, raw_ref)

            view_session = ViewSession.objects.create(
                share_link=link,
                viewer=viewer,
                viewer_email=email_val,
                email_verification_method=email_method if email_val else '',
                forwarded_from=forwarded_from,
                ip_address=ip_address,
                user_agent=user_agent,
                country=location_data.get('country_name') or '',
                city=location_data.get('city') or '',
                latitude=location_data.get('latitude'),
                longitude=location_data.get('longitude')
            )
            view_session_id = str(view_session.id)

            # Trigger automation events
            base_payload = {
                'view_session_id': view_session_id,
                'viewer_email': email_val,
            }
            if link.document_id:
                _dispatch_automation_event(link, 'document_viewed', base_payload, view_session=view_session)
            elif link.dataroom_id:
                _dispatch_automation_event(link, 'dataroom_opened', base_payload, view_session=view_session)

        # Create NDAAcceptance record
        NDAAcceptance.objects.create(
            share_link=link,
            nda_version=link.nda_version,
            view_session=None if viewer else view_session,
            viewer=viewer,
            ip_address=ip_address,
            user_agent=user_agent
        )

        if str(link.id) not in authorized_links:
            authorized_links[str(link.id)] = {}
        authorized_links[str(link.id)]['nda_accepted_version'] = link.nda_version
        authorized_links[str(link.id)]['view_session_id'] = view_session_id
        request.session['authorized_share_links'] = authorized_links

        return Response(
            {
                "message": "NDA accepted successfully.",
                "view_session_id": view_session_id,
                "referral_token": view_session.referral_token,
            },
            status=status.HTTP_200_OK
        )


@extend_schema(tags=['sharelinks'])
class ShareLinkRequestAccessView(APIView):
    """
    Handles a viewer's request to access a link that requires an email.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=ShareLinkEmailSerializer,
        responses={200: dict, 400: dict, 403: dict, 404: dict, 410: dict, 500: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        if not (link.requires_email or link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST):
            return Response(
                {"message": "This link does not require an email address."},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = ShareLinkEmailSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        email = serializer.validated_data['email'].strip().lower()

        if not _is_email_in_link_audience(link, email):
            return Response(
                {"message": UNAUTHORIZED_EMAIL_MESSAGE},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Ensure viewer record exists for tracking purposes
        if link.document:
            organization = link.document.organization
        elif link.dataroom:
            organization = link.dataroom.organization
        else:
            # This case should be prevented by model constraints but is a safeguard.
            logger.error(f"ShareLink {link.id} has no document or dataroom associated.")
            return Response(
                {"message": "An unexpected error occurred: link target is missing."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        Viewer.objects.get_or_create(
            organization=organization,
            email=email
        )

        if not link.requires_email_verification:
            # Just authorize the session and grant access immediately.
            _set_authorized_session_email(request, link, email, 'self_reported')
            _dispatch_automation_event(
                link,
                'email_identified',
                {'viewer_email': email, 'email_verification_method': 'self_reported'},
            )
            return Response({"message": "Access granted.", "verification_required": False}, status=status.HTTP_200_OK)
        else:
            raw_ref = _normalize_ref_token(request.data.get('ref')) or _normalize_ref_token(
                request.query_params.get('ref')
            )

            # To prevent database bloat and user confusion from multiple valid links,
            # atomically delete any existing tokens for this email and link before creating a new one.
            EmailVerificationToken.objects.filter(share_link=link, email__iexact=email).delete()
            verification = EmailVerificationToken.objects.create(share_link=link, email=email)

            if raw_ref:
                token_refs = request.session.get('pending_email_verification_refs', {})
                token_refs[verification.token] = raw_ref
                request.session['pending_email_verification_refs'] = token_refs
            
            # Construct magic link URL
            access_url = urljoin(
                settings.SITE_DOMAIN,
                f"/view/{link.slug}?accessToken={verification.token}"
            )
            # Determine language for email (external viewer falls back to 'en' per i18n plan)
            target_lang = resolve_email_language(
                accept_header=request.META.get('HTTP_ACCEPT_LANGUAGE', ''),
                default_lang='en',
            )

            # Send email
            try:
                target_name = link.document.name if link.document else link.dataroom.name
                
                context = {
                    'target_name': target_name,
                    'access_url': access_url,
                }
                
                with translation_override(target_lang):
                    subject = _("Verify your email to view '%(target_name)s'") % {'target_name': target_name}
                    text_content = render_to_string('sharelinks/verification_email.txt', context)
                    html_content = render_to_string('sharelinks/verification_email.html', context)
                
                send_mail(
                    subject=subject,
                    message=text_content,
                    from_email=settings.DEFAULT_FROM_EMAIL,
                    recipient_list=[email],
                    fail_silently=False,
                    html_message=html_content
                )
            except Exception as e:
                logger.exception("Failed to send verification email")
                return Response(
                    {"message": "Could not send verification email. Please try again later."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR
                )

            return Response(
                {"message": "Verification link sent. Please check your email to continue.", "verification_required": True},
                status=status.HTTP_200_OK
            )


class ShareLinkConfirmAccessView(APIView):
    """
    Finalizes the email verification using a magic link access token.
    This sets the session authorization and deletes the token.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        request=dict,
        responses={200: dict, 400: dict, 403: dict, 404: dict, 410: dict},
    )
    def post(self, request, slug, *args, **kwargs):
        token = request.data.get('token')
        if not token:
            return Response({"message": "Token is required."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        # Retrieve the pending verification details from session to bind it to the same browser context
        pending_verifications = request.session.get('pending_email_verifications', {})
        pending = pending_verifications.get(token)
        if not pending or pending.get('link_id') != str(link.id):
            return Response(
                {"message": "Verification context mismatch. Please request a new verification link."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            with transaction.atomic():
                verification = EmailVerificationToken.objects.select_for_update().get(token=token)
                if verification.is_expired() or verification.share_link != link:
                    return Response({"message": "The verification link has expired or is invalid."}, status=status.HTTP_400_BAD_REQUEST)

                if not _is_email_in_link_audience(link, verification.email):
                    verification.delete()
                    if token in pending_verifications:
                        del pending_verifications[token]
                        request.session['pending_email_verifications'] = pending_verifications
                    token_refs = request.session.get('pending_email_verification_refs', {})
                    if token in token_refs:
                        token_refs.pop(token, None)
                        request.session['pending_email_verification_refs'] = token_refs
                    return Response(
                        {
                            "message": UNAUTHORIZED_EMAIL_MESSAGE,
                            "protectionType": "email",
                        },
                        status=status.HTTP_403_FORBIDDEN,
                    )

                # Authorize the session for email verification only
                _set_authorized_session_email(request, link, verification.email, 'verified')

                # Transfer the referral bound to this specific verification token (if any)
                # into pending_share_link_refs for consumption when the session is created.
                token_refs = dict(request.session.get('pending_email_verification_refs', {}))
                confirmed_ref = token_refs.pop(token, None)
                if token in request.session.get('pending_email_verification_refs', {}):
                    request.session['pending_email_verification_refs'] = token_refs
                pending_refs = dict(request.session.get('pending_share_link_refs', {}))
                link_key = str(link.id)
                if confirmed_ref:
                    pending_refs[link_key] = confirmed_ref
                    request.session['pending_share_link_refs'] = pending_refs
                elif link_key in pending_refs:
                    pending_refs.pop(link_key, None)
                    request.session['pending_share_link_refs'] = pending_refs

                _dispatch_automation_event(
                    link,
                    'email_identified',
                    {'viewer_email': verification.email, 'email_verification_method': 'verified'},
                )
                
                # Delete the token to consume it
                verification.delete()
                
                # Clear the pending verification in the session
                if token in pending_verifications:
                    del pending_verifications[token]
                    request.session['pending_email_verifications'] = pending_verifications

                return Response({"message": "Access granted successfully."}, status=status.HTTP_200_OK)
        except EmailVerificationToken.DoesNotExist:
            return Response({"message": "The verification link has already been used or is invalid."}, status=status.HTTP_400_BAD_REQUEST)


def _calculate_watermark_grid_params(page_width, page_height, rotated_tile_width, rotated_tile_height):
    """
    Calculates spacing and drawing range for a tiled watermark grid.
    This logic is shared between Pillow (image) and ReportLab (PDF) generation.
    """
    x_spacing = int(rotated_tile_width + page_width / 5)
    y_spacing = int(rotated_tile_height + page_height / 5)

    x_range = range(-int(rotated_tile_width), int(page_width) + x_spacing, x_spacing)
    y_range = range(-int(rotated_tile_height), int(page_height) + y_spacing, y_spacing)

    return {
        'x_range': x_range,
        'y_range': y_range,
    }


def _render_watermark_text(template_string: str, request, viewer_email: str = '') -> str:
    """Renders a watermark template string with dynamic variables."""
    ip_address = get_client_ip(request) or 'N/A'
    email = viewer_email or 'N/A'
    # Add more variables here in the future if needed
    rendered_text = template_string.replace('{{ip-address}}', ip_address)
    rendered_text = rendered_text.replace('{{email}}', email)
    return rendered_text


@extend_schema(tags=['sharelinks'])
class ShareLinkPageView(APIView):
    """
    Serves a single, non-watermarked page image for a document accessed
    via a public share link. It performs all necessary security checks
    for each page request and serves the file from storage.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={302: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict, 503: dict},
    )
    def get(self, request, slug, page_number, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, _ = _verify_share_link_session_authorization(link, request, nda_status_code=status.HTTP_403_FORBIDDEN)
        if auth_error:
            return auth_error

        document = None
        watermark_enabled = False
        if link.dataroom:
            dataroom_document_id = request.query_params.get('dataroom_document_id')
            if not dataroom_document_id:
                return Response({"message": "dataroom_document_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            try:
                setting = _resolve_dataroom_document_setting(link, dataroom_document_id, visible_only=True)
                document = setting.dataroom_document.document
                watermark_enabled = setting.enable_watermark
            except serializers.ValidationError as e:
                return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
            except ShareLinkDataroomSetting.DoesNotExist:
                return Response({"message": "You do not have permission to view this document."}, status=status.HTTP_403_FORBIDDEN)
        elif link.document:
            document = link.document
            watermark_enabled = link.enable_watermark
        else:
            return Response({"message": "Invalid link target."}, status=status.HTTP_400_BAD_REQUEST)

        if document.type == 'video':
            watermark_enabled = False

        if watermark_enabled:
            return Response(
                {"message": "Watermarking is enabled for this file. Unwatermarked pages cannot be served directly."},
                status=status.HTTP_403_FORBIDDEN,
            )

        primary_version = document.versions.filter(is_primary=True).first()
        if not primary_version:
            return Response({"message": "Document version not found."}, status=status.HTTP_404_NOT_FOUND)

        renderer = get_renderer(primary_version)
        source_image_key = renderer.get_page_storage_key(primary_version, page_number)
        if not source_image_key:
            return Response({"message": "Page not found."}, status=status.HTTP_404_NOT_FOUND)

        try:
            download_url = fileserver_client.generate_download_url(source_image_key, is_internal=False)
            return HttpResponseRedirect(download_url)
        except APIException as e:
            logger.error(f"Failed to get download URL from file server for {source_image_key}: {e}")
            return Response(
                {"detail": "Could not retrieve file. Please try again later."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )


@extend_schema(tags=['sharelinks'])
class WatermarkedPageRenderView(APIView):
    """
    Dynamically renders a watermarked image for a document page.
    This is a public endpoint, but it checks for an active share link.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: None, 304: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict, 500: dict, 503: dict},
    )
    def get(self, request, slug, page_number, *args, **kwargs):
        if not Image:
            logger.error("Pillow is not installed. Watermarking is not available.")
            return Response(
                {"detail": "Watermarking service is currently unavailable."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, auth_status = _verify_share_link_session_authorization(link, request, nda_status_code=status.HTTP_403_FORBIDDEN)
        if auth_error:
            return auth_error

        document = None
        watermark_enabled_for_item = False
        if link.dataroom:
            dataroom_document_id = request.query_params.get('dataroom_document_id')
            if not dataroom_document_id:
                return Response({"message": "dataroom_document_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            try:
                # Security check: ensure the requested document is part of this dataroom
                # and is visible according to the link's settings.
                setting = _resolve_dataroom_document_setting(link, dataroom_document_id, visible_only=True)
                document = setting.dataroom_document.document
                watermark_enabled_for_item = setting.enable_watermark
            except serializers.ValidationError as e:
                return Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
            except ShareLinkDataroomSetting.DoesNotExist:
                return Response({"message": "You do not have permission to view this document."}, status=status.HTTP_403_FORBIDDEN)
        elif link.document:
            document = link.document
            watermark_enabled_for_item = link.enable_watermark
        else:
            return Response({"message": "Invalid link target."}, status=status.HTTP_400_BAD_REQUEST)

        if not watermark_enabled_for_item:
            return Response({"message": "Watermarking is not enabled for this file."}, status=status.HTTP_400_BAD_REQUEST)

        primary_version = document.versions.filter(is_primary=True).first()

        if not primary_version:
            return Response({"message": "Document version not found."}, status=status.HTTP_404_NOT_FOUND)

        # Get source image
        renderer = get_renderer(primary_version)
        source_image_key = renderer.get_page_storage_key(primary_version, page_number)
        if not source_image_key:
            return Response({"message": "Page not found."}, status=status.HTTP_404_NOT_FOUND)

        viewer_email = auth_status.get('viewer_email', '')
        effective_watermark_text = get_effective_watermark_text(link)

        # Generate an ETag based on factors that would change the output image.
        ip_address = get_client_ip(request) or ''
        etag_source = f"{source_image_key}-{link.updated_at.isoformat()}-{effective_watermark_text}-{ip_address}-{viewer_email}"
        etag = hashlib.md5(etag_source.encode()).hexdigest()

        # Check against the If-None-Match header from the client.
        if_none_match = request.META.get('HTTP_IF_NONE_MATCH')
        if if_none_match and quote_etag(etag) == if_none_match:
            return HttpResponse(status=304)

        # Render watermark
        try:
            download_url = fileserver_client.generate_download_url(source_image_key, is_internal=True)
            response = requests.get(download_url)
            response.raise_for_status()
            image = Image.open(BytesIO(response.content)).convert("RGBA")

            watermark_text = _render_watermark_text(effective_watermark_text, request, viewer_email=viewer_email)
            
            watermarked_image = _apply_watermark_to_image(image, watermark_text)

            # Save to buffer and return as response
            buffer = BytesIO()
            watermarked_image.convert("RGB").save(buffer, format="JPEG", quality=WATERMARK_JPEG_QUALITY)
            buffer.seek(0)

            response = HttpResponse(buffer.getvalue(), content_type="image/jpeg")
            response["Content-Length"] = str(len(buffer.getvalue()))
            response["Content-Disposition"] = f'inline; filename="{document.id}_page_{page_number}.jpg"'

            # Set caching headers with the new ETag
            response['ETag'] = quote_etag(etag)
            response['Cache-Control'] = 'public, max-age=60, must-revalidate'

            return response

        except Exception as e:
            logger.error("Failed to apply watermark for page: %s", type(e).__name__)
            return Response(
                {"message": "An error occurred while generating the watermark."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


def _apply_watermark_to_image(image: Image, watermark_text: str) -> Image:
    """
    Applies a tiled, rotated watermark to a given Pillow Image object.
    """
    txt_layer = Image.new('RGBA', image.size, (255, 255, 255, 0))
    draw = ImageDraw.Draw(txt_layer)

    try:
        font_path = getattr(settings, 'WATERMARK_FONT_PATH', None)
        if not font_path or not os.path.exists(font_path):
            fallback_noto = '/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc'
            if os.path.exists(fallback_noto):
                font_path = fallback_noto
            else:
                raise IOError("Font file not found at specified WATERMARK_FONT_PATH")
        font_size = max(WATERMARK_MIN_FONT_SIZE, int(image.width / WATERMARK_FONT_SIZE_RATIO))
        font = ImageFont.truetype(font_path, size=font_size)
    except (IOError, AttributeError):
        logger.warning("Watermark font not found or failed to load. Falling back to default font.")
        font = ImageFont.load_default()

    # --- Tiled & Rotated Watermark Logic ---
    text_bbox = draw.textbbox((0, 0), watermark_text, font=font)
    text_width = text_bbox[2] - text_bbox[0]
    text_height = text_bbox[3] - text_bbox[1]

    text_tile = Image.new('RGBA', (text_width, text_height), (255, 255, 255, 0))
    text_tile_draw = ImageDraw.Draw(text_tile)
    text_tile_draw.text((-text_bbox[0], -text_bbox[1]), watermark_text, font=font, fill=WATERMARK_FILL_COLOR)

    rotated_tile = text_tile.rotate(WATERMARK_ROTATION_ANGLE, resample=Image.BICUBIC, expand=True)

    grid_params = _calculate_watermark_grid_params(
        page_width=image.width,
        page_height=image.height,
        rotated_tile_width=rotated_tile.width,
        rotated_tile_height=rotated_tile.height
    )

    for x in grid_params['x_range']:
        for y in grid_params['y_range']:
            txt_layer.alpha_composite(rotated_tile, (x, y))

    return Image.alpha_composite(image, txt_layer)


def _generate_watermarked_image(document, primary_version, watermark_text_template, request, viewer_email):
    """
    Generates a watermarked image in-memory and returns it as a BytesIO buffer and content type.
    """
    if not Image:
        raise WatermarkingDependenciesMissingError("Pillow is not installed. Watermarking is not available.")

    max_watermark_mb = get_max_watermark_file_size_mb()
    file_size = getattr(primary_version, 'file_size', None) or getattr(document, 'file_size', 0) or 0
    if file_size > (max_watermark_mb * 1024 * 1024):
        raise WatermarkingError(f"Image size ({file_size // (1024 * 1024)}MB) exceeds the maximum limit ({max_watermark_mb}MB) for watermarking.")

    # For images, the original storage key is the one we want.
    source_image_key = primary_version.original_storage_key
    if not source_image_key:
        raise WatermarkingError("Source image for watermarking not found.")

    recipe = DerivativeRecipe(
        source_key=source_image_key,
        source_version=primary_version.updated_at.isoformat(),
        watermark_text=_render_watermark_text(watermark_text_template, request, viewer_email),
        output='jpeg',
    )
    return BytesIO(resolve_derivative(recipe)), 'image/jpeg'


WATERMARK_FORM_NAME = '/ConeshareWatermark'


def _page_resources(page):
    """
    The page's own /Resources, materialising an inherited one if needed.

    /Resources is inheritable from the /Pages tree. Writing a fresh dictionary
    onto a page that was relying on an inherited one would shadow it and strip
    the page of its own fonts, so an inherited dictionary is copied down first.
    """
    resources = page.get(NameObject('/Resources'))
    if resources is not None:
        return resources.get_object()

    parent = page.get('/Parent')
    while parent is not None:
        parent = parent.get_object()
        inherited = parent.get(NameObject('/Resources'))
        if inherited is not None:
            copied = DictionaryObject()
            copied.update(inherited.get_object())
            page[NameObject('/Resources')] = copied
            return copied
        parent = parent.get('/Parent')

    created = DictionaryObject()
    page[NameObject('/Resources')] = created
    return created


def _unclosed_graphics_states(contents) -> int:
    """
    How many ``q`` operators a content stream leaves open.

    Counted over parsed operators rather than raw bytes, because ``q`` and ``Q``
    also occur inside text strings.
    """
    if contents is None:
        return 0
    depth = 0
    for _operands, operator in contents.operations:
        if operator == b'q':
            depth += 1
        elif operator == b'Q' and depth > 0:
            depth -= 1
    return depth


def _stamp_watermark_on_pages(reader, writer, watermark_page):
    """
    Draw one shared watermark Form XObject onto every page.

    ``merge_page`` splices the watermark's drawing operators into each page's
    own content stream, so a deck pays for the whole watermark once per page.
    A Form XObject is stored once and invoked per page instead.

    The form is written before the pages on purpose. Every page depends on it,
    so if it trails the pages then page 1 is not renderable until nearly the
    whole file has arrived, which wastes the endpoint's byte-range support.
    """
    box = watermark_page.mediabox
    form = DecodedStreamObject()
    form.set_data(watermark_page.get_contents().get_data())
    form[NameObject('/Type')] = NameObject('/XObject')
    form[NameObject('/Subtype')] = NameObject('/Form')
    form[NameObject('/FormType')] = NumberObject(1)
    form[NameObject('/BBox')] = ArrayObject([
        FloatObject(box.left), FloatObject(box.bottom),
        FloatObject(box.right), FloatObject(box.top),
    ])
    # The form carries its own font, so it cannot collide with the page's.
    form[NameObject('/Resources')] = watermark_page[NameObject('/Resources')].clone(writer)
    # pypdf exposes no public API for adding an indirect object; the pinned
    # version's _add_object is the supported route in practice.
    form_ref = writer._add_object(form.flate_encode())

    for page in reader.pages:
        writer.add_page(page)

    for page in writer.pages:
        resources = _page_resources(page)
        xobjects = resources.get(NameObject('/XObject'))
        if xobjects is None:
            xobjects = DictionaryObject()
            resources[NameObject('/XObject')] = xobjects
        else:
            xobjects = xobjects.get_object()

        name = NameObject(WATERMARK_FORM_NAME)
        suffix = 0
        while name in xobjects:
            suffix += 1
            name = NameObject(f"{WATERMARK_FORM_NAME}{suffix}")
        xobjects[name] = form_ref

        contents = page.get_contents()
        original = contents.get_data() if contents is not None else b''
        page_box = page.mediabox
        stamped = DecodedStreamObject()
        # Balance the page's own graphics state before invoking the form, so an
        # unclosed transform or clip in the source cannot displace the watermark.
        # A single q/Q wrap (what pypdf's isolate_graphics_state does) is not
        # enough: source streams do leave q operators open, so unwind them all.
        unwind = b'Q\n' * (1 + _unclosed_graphics_states(contents))
        stamped.set_data(
            b'q\n' + original + b'\n' + unwind
            + f"q 1 0 0 1 {float(page_box.left)} {float(page_box.bottom)} cm ".encode()
            + name.encode() + b' Do Q\n'
        )
        page.replace_contents(stamped)
        # Writing the rebuilt stream uncompressed costs several times the bytes
        # over the wire for no gain.
        page.compress_content_streams()


def _previewable_pdf_source_key(document, primary_version) -> str:
    """
    The storage key of the PDF a watermark should be stamped onto.

    Office documents are watermarked via the PDF they were converted to, so they
    use the version's storage_key rather than the original upload.
    """
    if document.type == 'pdf':
        return primary_version.original_storage_key
    if document.type == 'document' and primary_version.storage_key:
        return primary_version.storage_key
    raise InvalidDocumentForWatermarkingError("A previewable PDF is not available for this document type.")


def _watermarked_pdf_recipe(document, primary_version, watermark_text, request, viewer_email, flatten=False):
    max_watermark_mb = get_max_watermark_file_size_mb()
    file_size = getattr(primary_version, 'file_size', None) or getattr(document, 'file_size', 0) or 0
    if file_size > (max_watermark_mb * 1024 * 1024):
        raise WatermarkingError(f"Document size ({file_size // (1024 * 1024)}MB) exceeds the maximum limit ({max_watermark_mb}MB) for watermarking.")

    # optimize matches the preview's recipe, so a viewer who reads a document
    # and then downloads it reuses the build rather than paying for it twice.
    return DerivativeRecipe(
        source_key=_previewable_pdf_source_key(document, primary_version),
        source_version=primary_version.updated_at.isoformat(),
        watermark_text=_render_watermark_text(watermark_text, request, viewer_email),
        optimize=True,
        flatten=flatten,
    )


def _generate_watermarked_pdf(document, primary_version, watermark_text, request, viewer_email):
    """
    Generates a watermarked PDF in-memory and returns it as a BytesIO buffer.
    """
    recipe = _watermarked_pdf_recipe(document, primary_version, watermark_text, request, viewer_email)
    return BytesIO(resolve_derivative(recipe))


def _generate_flattened_watermarked_pdf(document, primary_version, watermark_text, request, viewer_email):
    """
    Generates a flattened, watermarked PDF, falling back to the vector one past
    MAX_PREVIEW_PAGES.
    """
    if not Image or not PdfReader or not PdfWriter:
        logger.error("Pillow or pypdf is not installed. Flattened PDF watermarking is not available.")
        raise WatermarkingDependenciesMissingError("PDF watermarking service is currently unavailable.")

    # Fast path when page metadata exists; _flatten_pdf re-checks the real count.
    max_pages = get_dynamic_setting('MAX_PREVIEW_PAGES')
    known_pages = primary_version.num_pages or getattr(document, 'num_pages', None)
    flatten = True
    if known_pages and max_pages is not None and known_pages > max_pages:
        logger.warning(
            f"Document {document.id} has {known_pages} pages, "
            f"exceeding MAX_PREVIEW_PAGES ({max_pages}). Falling back to vector watermarking."
        )
        flatten = False

    recipe = _watermarked_pdf_recipe(
        document, primary_version, watermark_text, request, viewer_email, flatten=flatten
    )
    return BytesIO(resolve_derivative(recipe))


_PDF_WATERMARK_FONT_LOCK = threading.Lock()
_REGISTERED_PDF_WATERMARK_FONTS: dict[str, str] = {}


def _get_pdf_watermark_font_name() -> str:
    """
    Register and cache a TrueType watermark font with ReportLab once per path.
    Falls back to Helvetica if the configured font cannot be loaded.
    """
    font_path = getattr(settings, 'WATERMARK_FONT_PATH', None)
    if not font_path:
        return 'Helvetica'

    with _PDF_WATERMARK_FONT_LOCK:
        cached_name = _REGISTERED_PDF_WATERMARK_FONTS.get(font_path)
        if cached_name and (cached_name == 'Helvetica' or cached_name in pdfmetrics.getRegisteredFontNames()):
            return cached_name

        font_name = f"WatermarkFont_{hashlib.sha256(font_path.encode()).hexdigest()[:12]}"
        try:
            if not os.path.exists(font_path):
                raise IOError("Font file not found at specified WATERMARK_FONT_PATH")
            pdfmetrics.registerFont(TTFont(font_name, font_path))
            _REGISTERED_PDF_WATERMARK_FONTS[font_path] = font_name
            return font_name
        except (IOError, AttributeError, Exception) as e:
            _REGISTERED_PDF_WATERMARK_FONTS[font_path] = 'Helvetica'
            logger.warning(f"Could not register TTF font for PDF watermarking: {e}. Falling back to Helvetica.")
            return 'Helvetica'


def _build_pdf_derivative(source_bytes: bytes, resolved_watermark_text: str, optimize: bool) -> bytes:
    """
    Build a PDF derivative from source bytes.

    Takes the watermark text already resolved, so this does no templating and
    has no notion of a viewer. Both the watermarked and the plain optimized
    preview come through here; the difference is whether there is text to stamp.
    """
    if not PdfReader or not canvas or not pdfmetrics or not TTFont:
        missing = []
        if not PdfReader: missing.append("pypdf")
        if not canvas: missing.append("reportlab")
        logger.error(f"{', '.join(missing)} is not installed. PDF watermarking is not available.")
        raise WatermarkingDependenciesMissingError("PDF watermarking service is currently unavailable.")

    try:
        reader = PdfReader(BytesIO(source_bytes))
        writer = PdfWriter()

        if not reader.pages:
            raise InvalidDocumentForWatermarkingError("Cannot apply watermark to an empty PDF.")

        if not resolved_watermark_text:
            for page in reader.pages:
                writer.add_page(page)
            if optimize:
                for page in writer.pages:
                    page.compress_content_streams()
            output_buffer = BytesIO()
            writer.write(output_buffer)
            return output_buffer.getvalue()

        # Create a watermark page in memory
        watermark_buffer = BytesIO()
        first_page_box = reader.pages[0].mediabox
        page_width, page_height = (float(first_page_box.width), float(first_page_box.height))

        # --- Logic mirrored from Pillow implementation ---
        font_size = max(WATERMARK_MIN_FONT_SIZE, int(page_width / WATERMARK_FONT_SIZE_RATIO))

        # Register (once per path) and use the configured TrueType watermark font.
        font_name = _get_pdf_watermark_font_name()

        # Use a temporary canvas to get text dimensions
        temp_canvas = canvas.Canvas(BytesIO())
        temp_canvas.setFont(font_name, font_size)
        text_width = temp_canvas.stringWidth(resolved_watermark_text, font_name, font_size)
        text_height = font_size  # Approximation

        # Calculate bounding box of rotated text
        rad_angle = 45 * (math.pi / 180)
        cos_a = math.cos(rad_angle)
        sin_a = math.sin(rad_angle)
        rotated_width = text_width * cos_a + text_height * sin_a
        rotated_height = text_width * sin_a + text_height * cos_a

        grid_params = _calculate_watermark_grid_params(
            page_width=page_width,
            page_height=page_height,
            rotated_tile_width=rotated_width,
            rotated_tile_height=rotated_height
        )

        # --- Create the actual watermark page ---
        p = canvas.Canvas(watermark_buffer, pagesize=(page_width, page_height))
        p.setFont(font_name, font_size)
        p.setFillColor(colors.black, alpha=WATERMARK_PDF_ALPHA)

        # Draw rotated text at each grid position
        for x in grid_params['x_range']:
            for y in grid_params['y_range']:
                p.saveState()
                p.translate(x, y)
                p.rotate(WATERMARK_ROTATION_ANGLE)
                p.drawCentredString(0, 0, resolved_watermark_text)
                p.restoreState()
        p.save()
        watermark_buffer.seek(0)

        watermark_pdf = PdfReader(watermark_buffer)
        watermark_page = watermark_pdf.pages[0]

        _stamp_watermark_on_pages(reader, writer, watermark_page)

        output_buffer = BytesIO()
        writer.write(output_buffer)
        return output_buffer.getvalue()
    except (WatermarkingDependenciesMissingError, InvalidDocumentForWatermarkingError):
        raise
    except FileNotDecryptedError as e:
        raise InvalidDocumentForWatermarkingError(
            "Password-protected PDFs cannot be watermarked or rebuilt for preview."
        ) from e
    except Exception as e:
        logger.error("Failed to apply watermark to PDF: %s", type(e).__name__)
        raise WatermarkingError("An error occurred while generating the watermarked file.") from e


def _append_image_file_as_pdf_page(writer: "PdfWriter", page_path: Path, dpi: int) -> None:
    """
    Encodes a single JPEG page image into a 1-page PDF and appends it to `writer`,
    closing intermediate Pillow/BytesIO resources and deleting the source image immediately.
    """
    img = None
    rgb_img = None
    page_pdf_buf = None
    try:
        try:
            img = Image.open(page_path)
            target_img = img if img.mode == 'RGB' else img.convert('RGB')
            if target_img is not img:
                rgb_img = target_img
            page_pdf_buf = BytesIO()
            target_img.save(page_pdf_buf, format="PDF", resolution=float(dpi))
            page_pdf_buf.seek(0)
            writer.append(page_pdf_buf)
        finally:
            if page_pdf_buf is not None:
                page_pdf_buf.close()
            if rgb_img is not None:
                rgb_img.close()
            if img is not None:
                img.close()
    finally:
        page_path.unlink(missing_ok=True)


def _flatten_pdf(pdf_bytes: bytes) -> bytes:
    """
    Rasterize a PDF so its watermark cannot be selected out.

    Pages are rendered in batches to temporary JPEG files via Poppler and
    assembled incrementally, so only one page image is decoded in memory at a
    time. A PDF over MAX_PREVIEW_PAGES comes back unflattened.
    """
    try:
        page_count = len(PdfReader(BytesIO(pdf_bytes)).pages)
    except Exception as e:
        logger.error("Failed to inspect watermarked PDF page count: %s", type(e).__name__)
        raise WatermarkingError("An error occurred while generating the flattened watermarked file.") from e

    if not page_count:
        raise WatermarkingError("Failed to rasterize watermarked PDF pages.")

    # Covers a version whose num_pages was not yet populated when the recipe was chosen.
    max_pages = get_dynamic_setting('MAX_PREVIEW_PAGES')
    if max_pages is not None and page_count > max_pages:
        logger.warning(
            f"PDF has {page_count} pages, exceeding MAX_PREVIEW_PAGES ({max_pages}). "
            "Falling back to vector watermarking."
        )
        return pdf_bytes

    try:
        writer = PdfWriter()
        with tempfile.TemporaryDirectory() as temp_dir:
            pdf_path = Path(temp_dir) / 'watermarked.pdf'
            pdf_path.write_bytes(pdf_bytes)

            for batch_start in range(1, page_count + 1, FLATTEN_PDF_BATCH_SIZE):
                batch_end = min(batch_start + FLATTEN_PDF_BATCH_SIZE - 1, page_count)
                image_paths = convert_from_path(
                    str(pdf_path),
                    dpi=FLATTEN_PDF_DPI,
                    fmt='jpeg',
                    first_page=batch_start,
                    last_page=batch_end,
                    output_folder=temp_dir,
                    paths_only=True,
                )
                expected_count = batch_end - batch_start + 1
                if not image_paths or len(image_paths) != expected_count:
                    raise WatermarkingError("Failed to rasterize watermarked PDF pages.")

                for raw_path in image_paths:
                    _append_image_file_as_pdf_page(writer, Path(raw_path), FLATTEN_PDF_DPI)

        flattened_buffer = BytesIO()
        writer.write(flattened_buffer)
        return flattened_buffer.getvalue()
    except WatermarkingError:
        raise
    except Exception as e:
        logger.error("Failed to flatten watermarked PDF: %s", type(e).__name__)
        raise WatermarkingError("An error occurred while generating the flattened watermarked file.") from e


def _build_image_derivative(source_bytes: bytes, resolved_watermark_text: str) -> bytes:
    """Watermark an image, returning JPEG bytes. Text arrives already resolved."""
    if not Image:
        raise WatermarkingDependenciesMissingError("Pillow is not installed. Watermarking is not available.")

    try:
        image = Image.open(BytesIO(source_bytes)).convert("RGBA")
        watermarked = _apply_watermark_to_image(image, resolved_watermark_text)
        buffer = BytesIO()
        watermarked.convert("RGB").save(buffer, format="JPEG", quality=WATERMARK_JPEG_QUALITY)
        return buffer.getvalue()
    except Exception as e:
        logger.error("Failed to apply watermark to image: %s", type(e).__name__)
        raise WatermarkingError("An error occurred while generating the watermarked image file.") from e


# (connect, read) for pulling a source off the file server. Without a timeout a
# hung file server pins the worker handling a public request.
FILESERVER_FETCH_TIMEOUT = (5, 30)


def _fetch_source_bytes(source_key: str) -> bytes:
    """Pull a stored file through the internal file server URL."""
    download_url = fileserver_client.generate_download_url(source_key, is_internal=True)
    response = requests.get(download_url, timeout=FILESERVER_FETCH_TIMEOUT)
    response.raise_for_status()
    return response.content


DERIVATIVE_BUILD_SLOT_POLL_INTERVAL = 0.2
PREVIEW_PDF_WATERMARKED_CACHE_CONTROL = 'private, no-cache'
PREVIEW_PDF_UNWATERMARKED_CACHE_CONTROL = 'private, max-age=60, must-revalidate'
PREVIEW_PDF_STREAM_CHUNK_SIZE = 65536
_SINGLE_BYTE_RANGE_RE = re.compile(r'^bytes=(?:\d+-\d*|-\d+)$')


def _build_pdf_preview_version_token(
    document,
    primary_version,
    is_watermarked: bool,
    resolved_watermark_text: str,
) -> str:
    """Short deterministic token appended as `?v=` to bust browser cache on version/watermark changes."""
    try:
        source_key = _previewable_pdf_source_key(document, primary_version) or ''
    except InvalidDocumentForWatermarkingError:
        source_key = ''
    updated_at = getattr(primary_version, 'updated_at', None)
    parts = '\x1f'.join([
        source_key,
        str(getattr(primary_version, 'id', '')),
        updated_at.isoformat() if updated_at else '',
        resolved_watermark_text if is_watermarked else '',
    ])
    return hashlib.sha256(parts.encode()).hexdigest()[:12]


@contextmanager
def _acquire_pdf_build_slot():
    """
    Bound concurrent in-memory PDF derivative builds across preview, download,
    and archive endpoints using short-lived Redis lease slots.
    """
    max_slots = max(0, int(getattr(settings, 'WATERMARKED_PDF_CONCURRENCY', 2)))
    if max_slots <= 0:
        yield
        return

    lease_timeout = max(1, int(getattr(settings, 'WATERMARKED_PDF_LOCK_TIMEOUT_SECONDS', 120)))
    wait_seconds = max(0.0, float(getattr(settings, 'WATERMARKED_PDF_WAIT_SECONDS', 5.0)))
    token = secrets.token_hex(16)
    acquired_key = None
    deadline = time.monotonic() + wait_seconds

    while True:
        try:
            for slot_idx in range(max_slots):
                slot_key = f"derivative_build_slot:{slot_idx}"
                if cache.add(slot_key, token, timeout=lease_timeout):
                    acquired_key = slot_key
                    break
        except Exception as e:
            # Fail-open if Redis/cache is unreachable so watermarking keeps working.
            logger.warning(
                "Could not acquire PDF build slot due to cache error (%s); proceeding fail-open.",
                type(e).__name__,
            )
            break

        if acquired_key is not None:
            break

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DerivativeBuildBusyError(
                "The server is currently busy generating watermarked PDFs. Please try again shortly."
            )
        time.sleep(min(DERIVATIVE_BUILD_SLOT_POLL_INTERVAL, remaining))

    try:
        yield
    finally:
        if acquired_key is not None:
            try:
                if cache.get(acquired_key) == token:
                    cache.delete(acquired_key)
            except Exception as e:
                logger.warning(
                    "Could not release PDF build slot %s (%s).",
                    acquired_key,
                    type(e).__name__,
                )


def _preview_pdf_budget_key(link: ShareLink, request) -> str:
    actor_key = request.session.session_key or get_client_ip(request) or 'anon'
    return f"watermarked_pdf_budget:{link.id}:{actor_key}"


def _is_preview_budget_exhausted(budget_key: str) -> bool:
    try:
        return (cache.get(budget_key) or 0) >= settings.WATERMARKED_PDF_MAX_GENERATIONS
    except Exception as e:
        logger.warning(
            "Could not read watermarked PDF budget (%s); proceeding fail-open.",
            type(e).__name__,
        )
        return False


def _consume_preview_budget(budget_key: str) -> None:
    try:
        cache.add(budget_key, 0, timeout=settings.WATERMARKED_PDF_BUDGET_WINDOW)
        count = cache.incr(budget_key)
    except ValueError:
        # Key expired between add() and incr(); re-initialize once.
        try:
            cache.add(budget_key, 0, timeout=settings.WATERMARKED_PDF_BUDGET_WINDOW)
            count = cache.incr(budget_key)
        except Exception as e:
            logger.warning(
                "Could not update watermarked PDF budget (%s); proceeding fail-open.",
                type(e).__name__,
            )
            return
    except Exception as e:
        logger.warning(
            "Could not update watermarked PDF budget (%s); proceeding fail-open.",
            type(e).__name__,
        )
        return

    if count > settings.WATERMARKED_PDF_MAX_GENERATIONS:
        raise DerivativeBudgetExceededError()


def _matches_if_none_match(request, quoted_etag: str) -> bool:
    if_none_match = request.META.get('HTTP_IF_NONE_MATCH')
    if not if_none_match:
        return False
    client_etags = parse_etags(if_none_match)
    return '*' in client_etags or any(
        tag == quoted_etag or tag == f'W/{quoted_etag}'
        for tag in client_etags
    )


def resolve_derivative(recipe: DerivativeRecipe, before_build=None) -> bytes:
    """
    Build the derivative bytes for a recipe on demand without storing PDF or
    image payloads in server-side cache.

    PDF builds share a global concurrency slot across preview, single-file
    download, and archive endpoints; lightweight JPEG image watermarking is
    excluded from the PDF concurrency cap.
    """
    if recipe.output == 'jpeg':
        if before_build is not None:
            before_build()
        try:
            source_bytes = _fetch_source_bytes(recipe.source_key)
        except (APIException, requests.RequestException) as e:
            # The exception text can carry the signed internal URL, so log only its type.
            logger.error("Failed to apply watermark to image: %s", type(e).__name__)
            raise WatermarkSourceUnavailableError("The source file could not be retrieved.") from e
        return _build_image_derivative(source_bytes, recipe.watermark_text)

    with _acquire_pdf_build_slot():
        if before_build is not None:
            before_build()
        try:
            source_bytes = _fetch_source_bytes(recipe.source_key)
        except (APIException, requests.RequestException) as e:
            # The exception text can carry the signed internal URL, so log only its type.
            logger.error("Failed to apply watermark to PDF: %s", type(e).__name__)
            raise WatermarkSourceUnavailableError("The source file could not be retrieved.") from e

        payload = _build_pdf_derivative(
            source_bytes,
            resolved_watermark_text=recipe.watermark_text,
            optimize=recipe.optimize,
        )
        if recipe.flatten:
            payload = _flatten_pdf(payload)
        return payload


def _watermarked_pdf_response(payload: bytes, etag: str, filename: str) -> HttpResponse:
    """Serve a watermarked PDF as a single 200 response with byte ranges disabled."""
    response = HttpResponse(payload, content_type='application/pdf')
    response['Content-Length'] = str(len(payload))
    response['Accept-Ranges'] = 'none'
    response['ETag'] = quote_etag(etag)
    # The body names the individual viewer, so it must never land in a shared cache.
    response['Cache-Control'] = PREVIEW_PDF_WATERMARKED_CACHE_CONTROL
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


def _stream_unwatermarked_pdf_response(
    source_pdf_key: str,
    request,
    quoted_etag: str,
    filename: str,
):
    """
    Stream the original PDF bytes from the internal file server without entering
    pypdf or buffering the whole file in Django memory.

    If-Range is validated locally against our strong ETag because the Go file
    server uses http.ServeFile (which emits Last-Modified, not ETag). Only a
    validated single byte-range header is forwarded upstream, and only
    whitelisted response headers are propagated back to the browser.
    """
    upstream_headers = {}
    range_header = (request.META.get('HTTP_RANGE') or '').strip()
    if range_header and _SINGLE_BYTE_RANGE_RE.match(range_header):
        if_range = request.META.get('HTTP_IF_RANGE')
        if not if_range or if_range.strip() == quoted_etag:
            upstream_headers['Range'] = range_header

    try:
        download_url = fileserver_client.generate_download_url(source_pdf_key, is_internal=True)
        upstream_response = requests.get(
            download_url,
            headers=upstream_headers,
            stream=True,
            timeout=FILESERVER_FETCH_TIMEOUT,
        )
    except (APIException, requests.RequestException) as e:
        logger.error("Failed to stream preview PDF from file server: %s", type(e).__name__)
        raise WatermarkSourceUnavailableError("The source file could not be retrieved.") from e

    if upstream_response.status_code == status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE:
        content_range = upstream_response.headers.get('Content-Range')
        upstream_response.close()
        response = HttpResponse(status=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE)
        if content_range:
            response['Content-Range'] = content_range
        response['Accept-Ranges'] = 'bytes'
        response['ETag'] = quoted_etag
        response['Cache-Control'] = PREVIEW_PDF_UNWATERMARKED_CACHE_CONTROL
        response['Content-Disposition'] = f'inline; filename="{filename}"'
        return response

    if upstream_response.status_code not in (status.HTTP_200_OK, status.HTTP_206_PARTIAL_CONTENT):
        upstream_response.close()
        logger.error(
            "Unexpected status %s streaming preview PDF from file server.",
            upstream_response.status_code,
        )
        raise WatermarkSourceUnavailableError("The source file could not be retrieved.")

    def _stream_chunks(resp):
        try:
            for chunk in resp.iter_content(chunk_size=PREVIEW_PDF_STREAM_CHUNK_SIZE):
                if chunk:
                    yield chunk
        finally:
            resp.close()

    # Always enforce application/pdf rather than trusting upstream Content-Type,
    # since we strip Go's sandbox CSP and serve inline on our API origin.
    response = StreamingHttpResponse(
        _stream_chunks(upstream_response),
        status=upstream_response.status_code,
        content_type='application/pdf',
    )
    if 'Content-Length' in upstream_response.headers:
        response['Content-Length'] = upstream_response.headers['Content-Length']
    if 'Content-Range' in upstream_response.headers:
        response['Content-Range'] = upstream_response.headers['Content-Range']
    response['Accept-Ranges'] = 'bytes'
    response['ETag'] = quoted_etag
    response['Cache-Control'] = PREVIEW_PDF_UNWATERMARKED_CACHE_CONTROL
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


def _resolve_share_link_item(link: ShareLink, request):
    """
    Resolve the document a public request is targeting, along with whether it
    is watermarked.

    Dataroom links carry per-item overrides, so the item setting wins over the
    link-level one. Returns ``(document, enable_watermark, error_response)``;
    ``error_response`` is non-None when the request should be rejected outright.
    """
    if link.dataroom:
        dataroom_document_id = request.query_params.get('dataroom_document_id')
        if not dataroom_document_id:
            return None, False, Response(
                {"message": "dataroom_document_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            setting = _resolve_dataroom_document_setting(link, dataroom_document_id, visible_only=True)
        except serializers.ValidationError as e:
            return None, False, Response(e.detail, status=status.HTTP_400_BAD_REQUEST)
        except ShareLinkDataroomSetting.DoesNotExist:
            return None, False, Response(
                {"message": "You do not have permission to view this document."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return setting.dataroom_document.document, setting.enable_watermark, None

    if link.document:
        return link.document, link.enable_watermark, None

    return None, False, Response(
        {"message": "Invalid link target."}, status=status.HTTP_400_BAD_REQUEST
    )


@extend_schema(tags=['sharelinks'])
class ShareLinkPreviewPdfView(APIView):
    """
    Serves the PDF the pdf.js viewer renders, built on demand and cached.

    Every client_pdf preview comes through here rather than through a signed URL
    to the original. Two reasons: the bytes carry the viewer's own watermark when
    the link asks for one, and the derivative is rebuilt compressed and
    front-loaded so the viewer can render page 1 from the first byte range
    instead of waiting for the whole file.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: None, 206: None, 304: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict, 416: None, 429: dict, 500: dict, 503: dict},
    )
    def get(self, request, slug, *args, **kwargs):
        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, auth_status = _verify_share_link_session_authorization(link, request, nda_status_code=status.HTTP_403_FORBIDDEN)
        if auth_error:
            return auth_error

        document, enable_watermark, error_response = _resolve_share_link_item(link, request)
        if error_response is not None:
            return error_response

        primary_version = document.versions.filter(is_primary=True).first()
        if not primary_version or document.status != 'ready':
            return Response(
                {"message": "Document is not yet ready for viewing."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Refuse anything the viewer is not meant to preview in the browser. Without
        # this the endpoint would become a way to read a download-only file through
        # a link whose settings deliberately withhold it.
        if get_renderer(primary_version).get_preview_mode(primary_version) != 'client_pdf':
            return Response(
                {"message": "A client-side PDF preview is not available for this document."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if enable_watermark:
            max_watermark_mb = get_max_watermark_file_size_mb()
            file_size = primary_version.file_size or getattr(document, 'file_size', 0) or 0
            if file_size > (max_watermark_mb * 1024 * 1024):
                return Response(
                    {"message": f"This file ({file_size // (1024 * 1024)}MB) exceeds the maximum allowed size ({max_watermark_mb}MB) for a watermarked preview."},
                    status=status.HTTP_403_FORBIDDEN,
                )

        try:
            source_pdf_key = _previewable_pdf_source_key(document, primary_version)
        except InvalidDocumentForWatermarkingError as e:
            return Response({"message": str(e)}, status=status.HTTP_400_BAD_REQUEST)

        filename = get_valid_filename(f"{os.path.splitext(document.name)[0]}.pdf")

        # Path A: unwatermarked share-link previews stream original bytes from
        # the file server without entering pypdf, preserving /Outlines,
        # /AcroForm, password prompts, and native byte-range support.
        if not enable_watermark:
            recipe = DerivativeRecipe(
                source_key=source_pdf_key,
                source_version=primary_version.updated_at.isoformat(),
                watermark_text='',
                optimize=False,
            )
            quoted_etag = quote_etag(recipe.cache_key)
            if _matches_if_none_match(request, quoted_etag):
                response = HttpResponse(status=status.HTTP_304_NOT_MODIFIED)
                response['ETag'] = quoted_etag
                response['Cache-Control'] = PREVIEW_PDF_UNWATERMARKED_CACHE_CONTROL
                return response

            try:
                return _stream_unwatermarked_pdf_response(
                    source_pdf_key, request, quoted_etag, filename
                )
            except WatermarkSourceUnavailableError:
                return Response(
                    {"detail": "Could not retrieve file."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        # Path B: watermarked share-link previews build on demand with zero
        # server-side PDF byte caching and Accept-Ranges: none.
        viewer_email = auth_status.get('viewer_email', '')
        recipe = DerivativeRecipe(
            source_key=source_pdf_key,
            source_version=primary_version.updated_at.isoformat(),
            watermark_text=_render_watermark_text(
                get_effective_watermark_text(link), request, viewer_email
            ),
            optimize=True,
        )
        etag = recipe.cache_key
        quoted_etag = quote_etag(etag)

        if _matches_if_none_match(request, quoted_etag):
            response = HttpResponse(status=status.HTTP_304_NOT_MODIFIED)
            response['ETag'] = quoted_etag
            response['Cache-Control'] = PREVIEW_PDF_WATERMARKED_CACHE_CONTROL
            return response

        budget_key = _preview_pdf_budget_key(link, request)
        if _is_preview_budget_exhausted(budget_key):
            logger.warning(
                f"Watermarked PDF generation budget exhausted for link {slug}"
            )
            return Response(
                {"message": "Too many preview requests. Please try again shortly."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )

        try:
            payload = resolve_derivative(
                recipe,
                before_build=lambda: _consume_preview_budget(budget_key),
            )
        except DerivativeBuildBusyError as e:
            response = Response({"message": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            response['Retry-After'] = '2'
            return response
        except DerivativeBudgetExceededError:
            logger.warning(
                f"Watermarked PDF generation budget exhausted for link {slug}"
            )
            return Response(
                {"message": "Too many preview requests. Please try again shortly."},
                status=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        except WatermarkingDependenciesMissingError as e:
            return Response({"message": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
        except InvalidDocumentForWatermarkingError as e:
            return Response({"message": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        except WatermarkSourceUnavailableError:
            return Response(
                {"detail": "Could not retrieve file."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except WatermarkingError as e:
            logger.error("A watermarking error occurred for link %s: %s", slug, type(e).__name__)
            return Response(
                {"message": "An error occurred while generating the watermarked file."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        return _watermarked_pdf_response(payload, etag, filename)


def _record_share_link_file_download(link: ShareLink, document, request) -> None:
    """Record download timestamps and dispatch automation after response preparation succeeds."""
    view_session_id = request.query_params.get('view_session_id')
    if not view_session_id:
        return

    try:
        view_session = ViewSession.objects.get(id=view_session_id, share_link=link)
        now = timezone.now()
        if not view_session.downloaded_at:
            view_session.downloaded_at = now
            view_session.save(update_fields=['downloaded_at'])

        dataroom_document_id = request.query_params.get('dataroom_document_id')
        if link.dataroom_id and dataroom_document_id:
            visit = DataroomVisit.objects.filter(
                view_session=view_session,
                dataroom_document_id=dataroom_document_id
            ).order_by('-visited_at').first()

            if not visit:
                dataroom_doc = DataroomDocument.objects.filter(
                    id=dataroom_document_id, dataroom=link.dataroom
                ).select_related('document', 'folder__parent__parent__parent__parent').first()
                item_name = ''
                item_path = '/'
                doc_type = ''
                if dataroom_doc:
                    item_name = dataroom_doc.name or (dataroom_doc.document.name if dataroom_doc.document else '')
                    item_path = dataroom_doc.folder.get_full_path() if dataroom_doc.folder else '/'
                    doc_type = dataroom_doc.document.type if dataroom_doc.document else ''
                elif document:
                    item_name = document.name
                    doc_type = document.type

                visit = DataroomVisit.objects.create(
                    view_session=view_session,
                    dataroom_document_id=dataroom_document_id,
                    item_type='document',
                    item_name=item_name,
                    item_path=item_path,
                    document_type=doc_type,
                    visited_at=now,
                    downloaded_at=now,
                )
            elif visit.downloaded_at is None:
                visit.downloaded_at = now
                visit.save(update_fields=['downloaded_at'])

        _dispatch_automation_event(
            link,
            'document_downloaded',
            {
                'view_session_id': str(view_session.id),
                'document_id': str(document.id),
                'document_name': document.name,
                'viewer_email': view_session.viewer_email,
            },
            view_session=view_session,
        )
    except ViewSession.DoesNotExist:
        logger.warning(f"Could not find view session {view_session_id} for link {link.id} to record file download.")


@extend_schema(tags=['sharelinks'])
class ShareLinkFileDownloadView(APIView):
    """
    Handles the download of a single file from a share link. If watermarking
    is enabled for the item, it generates a watermarked PDF; otherwise, it
    serves the original file.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: None, 302: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict, 500: dict, 503: dict},
    )
    def get(self, request, slug, *args, **kwargs):
        is_preview = False
        preview_token = request.query_params.get('previewToken')
        if preview_token:
            try:
                with transaction.atomic():
                    session = PreviewSession.objects.select_related('user', 'share_link__created_by').select_for_update().get(token=preview_token)
                    if not session.is_expired() and session.share_link.slug == slug:
                        if can_user_manage_share_link(session.user, session.share_link):
                            is_preview = True
                            request.session['preview_owner_email'] = session.user.email
                            request.session['preview_link_id'] = str(session.share_link.id)
                            session.delete()
            except PreviewSession.DoesNotExist:
                pass

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, _ = _verify_share_link_session_authorization(
            link, request, is_preview=is_preview, require_session=False, nda_status_code=status.HTTP_403_FORBIDDEN
        )
        if auth_error:
            return auth_error

        document = None
        allow_download = False
        enable_watermark = False

        if link.dataroom:
            dataroom_document_id = request.query_params.get('dataroom_document_id')
            if not dataroom_document_id:
                return Response({"message": "dataroom_document_id is required for dataroom downloads."}, status=status.HTTP_400_BAD_REQUEST)

            try:
                setting = _resolve_dataroom_document_setting(link, dataroom_document_id, visible_only=True)
                document = setting.dataroom_document.document
                allow_download = setting.allow_download
                enable_watermark = setting.enable_watermark
            except serializers.ValidationError as e:
                return Response(
                    {"message": e.detail.get("detail", "Invalid document selection.")},
                    status=status.HTTP_400_BAD_REQUEST
                )
            except ShareLinkDataroomSetting.DoesNotExist:
                return Response({"message": "You do not have permission to download this document through this link."}, status=status.HTTP_403_FORBIDDEN)

        elif link.document:
            document = link.document
            allow_download = link.allow_download
            enable_watermark = link.enable_watermark
        
        else:
            return Response({"message": "Invalid link target."}, status=status.HTTP_400_BAD_REQUEST)

        # Forcefully block video download if watermarking is enabled
        if document.type == 'video' and enable_watermark:
            allow_download = False

        # Watermarking is not supported for video files
        if document.type == 'video':
            enable_watermark = False

        if not allow_download:
            return Response({"message": "Download is not allowed for this item."}, status=status.HTTP_403_FORBIDDEN)

        primary_version = document.versions.filter(is_primary=True).first()

        if not primary_version:
            return Response({"message": "Document version not found."}, status=status.HTTP_404_NOT_FOUND)

        if enable_watermark:
            max_watermark_mb = get_max_watermark_file_size_mb()
            file_size = (primary_version.file_size if primary_version else 0) or getattr(document, 'file_size', 0) or 0
            if file_size > (max_watermark_mb * 1024 * 1024):
                return Response(
                    {"message": f"This file ({file_size // (1024 * 1024)}MB) exceeds the maximum allowed size ({max_watermark_mb}MB) for secure watermarked download."},
                    status=status.HTTP_403_FORBIDDEN
                )

            is_watermarkable = (
                document.type in {'image', 'pdf'} or
                (document.type == 'document' and bool(primary_version and primary_version.storage_key))
            )
            if not is_watermarkable:
                return Response(
                    {"message": "Watermarked download is not supported for this file type."},
                    status=status.HTTP_403_FORBIDDEN
                )

            effective_watermark_text = get_effective_watermark_text(link)
            authorized_links = request.session.get('authorized_share_links', {})
            auth_status = authorized_links.get(str(link.id), {})
            viewer_email = auth_status.get('viewer_email', '')
            is_inline = (
                request.query_params.get('inline', '').lower() in ('true', '1')
                or request.query_params.get('disposition', '').lower() == 'inline'
            )
            disposition_type = 'inline' if is_inline else 'attachment'
            try:
                if document.type == 'image':
                    image_buffer, content_type = _generate_watermarked_image(
                        document, primary_version, effective_watermark_text, request, viewer_email
                    )
                    response = HttpResponse(image_buffer, content_type=content_type)
                    # Ensure filename has .jpg extension since we're creating a JPEG
                    safe_filename, _ = os.path.splitext(get_valid_filename(document.name))
                    raw_ascii = safe_filename.replace(' ', '_').encode('ascii', 'ignore').decode('ascii').strip('._- ')
                    ascii_name = raw_ascii or "image"
                    utf8_name = quote(f"{safe_filename}.jpg", safe='')
                    response['Content-Disposition'] = f'{disposition_type}; filename="{ascii_name}.jpg"; filename*=UTF-8\'\'{utf8_name}'
                    _record_share_link_file_download(link, document, request)
                    return response

                # Fallback for PDF and Office documents which become PDF
                flatten_active = get_dynamic_setting('FLATTEN_WATERMARKED_DOWNLOADS')
                if flatten_active:
                    pdf_buffer = _generate_flattened_watermarked_pdf(document, primary_version, effective_watermark_text, request, viewer_email)
                else:
                    pdf_buffer = _generate_watermarked_pdf(document, primary_version, effective_watermark_text, request, viewer_email)
                response = HttpResponse(pdf_buffer, content_type='application/pdf')
                # Ensure filename has .pdf extension
                safe_filename, _ = os.path.splitext(get_valid_filename(document.name))
                raw_ascii = safe_filename.replace(' ', '_').encode('ascii', 'ignore').decode('ascii').strip('._- ')
                ascii_name = raw_ascii or "document"
                utf8_name = quote(f"{safe_filename}.pdf", safe='')
                response['Content-Disposition'] = f'{disposition_type}; filename="{ascii_name}.pdf"; filename*=UTF-8\'\'{utf8_name}'
                _record_share_link_file_download(link, document, request)
                return response
            except DerivativeBuildBusyError as e:
                response = Response({"message": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
                response['Retry-After'] = '2'
                return response
            except WatermarkingDependenciesMissingError as e:
                return Response({"message": str(e)}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            except InvalidDocumentForWatermarkingError as e:
                return Response({"message": str(e)}, status=status.HTTP_400_BAD_REQUEST)
            except WatermarkingError as e:
                logger.error("A watermarking error occurred for link %s: %s", slug, type(e).__name__)
                return Response(
                    {"message": "An error occurred while generating the watermarked file."},
                    status=status.HTTP_500_INTERNAL_SERVER_ERROR,
                )
        else:
            # Serve the original, non-watermarked file by redirecting to a secure download URL.
            if not primary_version.original_storage_key:
                return Response({"message": "Original file not found for download."}, status=status.HTTP_404_NOT_FOUND)
            
            try:
                download_url = fileserver_client.generate_download_url(
                    primary_version.original_storage_key, is_internal=False, filename=primary_version.get_filename()
                )
                _record_share_link_file_download(link, document, request)
                return HttpResponseRedirect(download_url)
            except APIException as e:
                logger.error(f"Failed to get non-watermarked download URL from file server: {e}")
                return Response({"detail": "Could not retrieve file."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)


@extend_schema(tags=['sharelinks'])
class DataroomFolderDownloadView(APIView):
    """
    Handles the download of an entire dataroom folder as a low-memory streaming ZIP archive.
    Audit records (DataroomVisit) and automation events ('document_downloaded' with status='download_started')
    are recorded upon verifying authorization and confirming downloadable content exists before streaming.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict},
    )
    def get(self, request, slug, folder_id, *args, **kwargs):
        is_preview = False
        preview_token = request.query_params.get('previewToken')
        if preview_token:
            try:
                with transaction.atomic():
                    session = PreviewSession.objects.select_related('user', 'share_link__created_by').select_for_update().get(token=preview_token)
                    if not session.is_expired() and session.share_link.slug == slug:
                        if can_user_manage_share_link(session.user, session.share_link):
                            is_preview = True
                            request.session['preview_owner_email'] = session.user.email
                            request.session['preview_link_id'] = str(session.share_link.id)
                            session.delete()
            except PreviewSession.DoesNotExist:
                pass

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, _ = _verify_share_link_session_authorization(
            link, request, is_preview=is_preview, require_session=False, nda_status_code=status.HTTP_403_FORBIDDEN
        )
        if auth_error:
            return auth_error

        if not link.dataroom:
            return Response({"message": "This link is not for a dataroom."}, status=status.HTTP_400_BAD_REQUEST)

        try:
            # Prefetch ancestor folder chain up to 4 levels to avoid N+1 DB queries in get_full_path()
            root_folder = DataroomFolder.objects.select_related('parent__parent__parent__parent').get(id=folder_id, dataroom=link.dataroom)
        except DataroomFolder.DoesNotExist:
            return Response({"message": "Folder not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)

        try:
            root_setting = link.dataroom_settings.get(dataroom_folder=root_folder)
            if not root_setting.is_visible or not _is_dataroom_folder_path_visible(link, root_folder):
                return Response({"message": "You do not have permission to view or download this folder."}, status=status.HTTP_403_FORBIDDEN)
            if not root_setting.allow_download:
                return Response({"message": "You are not allowed to download this folder."}, status=status.HTTP_403_FORBIDDEN)
        except ShareLinkDataroomSetting.DoesNotExist:
            return Response({"message": "Download permission not configured for this folder."}, status=status.HTTP_403_FORBIDDEN)

        authorized_links = request.session.get('authorized_share_links', {})
        auth_status = authorized_links.get(str(link.id), {})
        viewer_email = auth_status.get('viewer_email', '')

        zs, count = generate_dataroom_archive_stream(
            link=link,
            request=request,
            viewer_email=viewer_email,
            root_folder=root_folder,
        )
        if count == 0:
            return Response({"message": "No downloadable files available in this folder."}, status=status.HTTP_400_BAD_REQUEST)

        view_session_id = request.query_params.get('view_session_id')
        if view_session_id:
            try:
                view_session = ViewSession.objects.get(id=view_session_id, share_link=link)
                now = timezone.now()
                if not view_session.downloaded_at:
                    view_session.downloaded_at = now
                    view_session.save(update_fields=['downloaded_at'])

                visit = DataroomVisit.objects.filter(
                    view_session=view_session,
                    dataroom_folder_id=root_folder.id
                ).order_by('-visited_at').first()

                if not visit:
                    visit = DataroomVisit.objects.create(
                        view_session=view_session,
                        dataroom_folder_id=root_folder.id,
                        item_type='folder',
                        item_name=root_folder.name,
                        item_path=root_folder.get_full_path(),
                        visited_at=now,
                        downloaded_at=now,
                    )
                elif visit.downloaded_at is None:
                    visit.downloaded_at = now
                    visit.save(update_fields=['downloaded_at'])

                _dispatch_automation_event(
                    link,
                    'document_downloaded',
                    {
                        'view_session_id': str(view_session.id),
                        'viewer_email': view_session.viewer_email,
                        'dataroom_folder_id': str(root_folder.id),
                        'dataroom_folder_name': root_folder.name,
                        'status': 'download_started',
                    },
                    view_session=view_session,
                )
            except ViewSession.DoesNotExist:
                logger.warning(f"Could not find view session {view_session_id} for link {link.id} to record download.")

        safe_ascii = sanitize_zip_entry_name(root_folder.name, fallback="folder")
        raw_ascii = safe_ascii.replace(' ', '_').encode('ascii', 'ignore').decode('ascii').strip('._- ')
        ascii_name = raw_ascii or "folder"
        utf8_name = quote(f"{root_folder.name}.zip", safe='')
        response = StreamingHttpResponse(zs, content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{ascii_name}.zip"; filename*=UTF-8\'\'{utf8_name}'
        return response


@extend_schema(tags=['sharelinks'])
class DataroomDownloadAllView(APIView):
    """
    Handles the download of an entire dataroom (all visible/downloadable folders and root files)
    as a low-memory streaming ZIP archive.
    Audit records (DataroomVisit) and automation events ('document_downloaded' with status='download_started')
    are recorded upon verifying authorization and confirming downloadable content exists before streaming.
    """
    permission_classes = [permissions.AllowAny]

    @extend_schema(
        responses={200: None, 400: dict, 401: dict, 403: dict, 404: dict, 410: dict},
    )
    def get(self, request, slug, *args, **kwargs):
        is_preview = False
        preview_token = request.query_params.get('previewToken')
        if preview_token:
            try:
                with transaction.atomic():
                    session = PreviewSession.objects.select_related('user', 'share_link__created_by').select_for_update().get(token=preview_token)
                    if not session.is_expired() and session.share_link.slug == slug:
                        if can_user_manage_share_link(session.user, session.share_link):
                            is_preview = True
                            request.session['preview_owner_email'] = session.user.email
                            request.session['preview_link_id'] = str(session.share_link.id)
                            session.delete()
            except PreviewSession.DoesNotExist:
                pass

        try:
            link = _get_active_share_link(slug)
        except NotFound as e:
            return Response({"message": e.detail}, status=status.HTTP_404_NOT_FOUND)
        except LinkExpired as e:
            return Response({"message": e.detail}, status=status.HTTP_410_GONE)

        auth_error, _ = _verify_share_link_session_authorization(
            link, request, is_preview=is_preview, require_session=False, nda_status_code=status.HTTP_403_FORBIDDEN
        )
        if auth_error:
            return auth_error

        if not link.dataroom:
            return Response({"message": "This link is not for a dataroom."}, status=status.HTTP_400_BAD_REQUEST)

        if not link.allow_download:
            return Response({"message": "You are not allowed to download files from this dataroom."}, status=status.HTTP_403_FORBIDDEN)

        authorized_links = request.session.get('authorized_share_links', {})
        auth_status = authorized_links.get(str(link.id), {})
        viewer_email = auth_status.get('viewer_email', '')

        zs, count = generate_dataroom_archive_stream(
            link=link,
            request=request,
            viewer_email=viewer_email,
            root_folder=None,
        )
        if count == 0:
            return Response({"message": "No downloadable files available in this dataroom."}, status=status.HTTP_400_BAD_REQUEST)

        view_session_id = request.query_params.get('view_session_id')
        if view_session_id:
            try:
                view_session = ViewSession.objects.get(id=view_session_id, share_link=link)
                now = timezone.now()
                if not view_session.downloaded_at:
                    view_session.downloaded_at = now
                    view_session.save(update_fields=['downloaded_at'])

                visit = DataroomVisit.objects.filter(
                    view_session=view_session,
                    item_type='folder',
                    item_path='/',
                    dataroom_folder__isnull=True,
                ).order_by('-visited_at').first()

                if not visit:
                    visit = DataroomVisit.objects.create(
                        view_session=view_session,
                        item_type='folder',
                        item_name=link.dataroom.name,
                        item_path='/',
                        visited_at=now,
                        downloaded_at=now,
                    )
                elif visit.downloaded_at is None:
                    visit.downloaded_at = now
                    visit.save(update_fields=['downloaded_at'])

                _dispatch_automation_event(
                    link,
                    'document_downloaded',
                    {
                        'view_session_id': str(view_session.id),
                        'viewer_email': view_session.viewer_email,
                        'dataroom_id': str(link.dataroom.id),
                        'dataroom_name': link.dataroom.name,
                        'status': 'download_started',
                    },
                    view_session=view_session,
                )
            except ViewSession.DoesNotExist:
                logger.warning(f"Could not find view session {view_session_id} for link {link.id} to record download.")

        safe_ascii = sanitize_zip_entry_name(link.dataroom.name, fallback=f"dataroom_{link.slug}")
        raw_ascii = safe_ascii.replace(' ', '_').encode('ascii', 'ignore').decode('ascii').strip('._- ')
        ascii_name = raw_ascii or f"dataroom_{link.slug}"
        utf8_name = quote(f"{link.dataroom.name}.zip", safe='')
        response = StreamingHttpResponse(zs, content_type='application/zip')
        response['Content-Disposition'] = f'attachment; filename="{ascii_name}.zip"; filename*=UTF-8\'\'{utf8_name}'
        return response



@extend_schema(tags=['sharelinks'])
class ViewerViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Viewer.objects.all()
    serializer_class = ViewerSerializer

    def get_queryset(self):
        user = self.request.user
        if not user or not user.is_authenticated:
            return Viewer.objects.none()

        queryset = Viewer.objects.filter(organization=user.organization)
        if getattr(user, 'role', '') == 'admin':
            return queryset

        accessible_datarooms = get_dataroom_queryset_for_user(user)
        base_filter = (
            Q(view_sessions__share_link__document__isnull=False, view_sessions__share_link__created_by=user) |
            Q(view_sessions__share_link__dataroom__in=accessible_datarooms)
        )
        return queryset.filter(base_filter).distinct()


@extend_schema(tags=['sharelinks'])
class ViewSessionViewSet(
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet
):
    queryset = ViewSession.objects.all()
    serializer_class = ViewSessionSerializer

    def get_permissions(self):
        """
        Allow anonymous users to create view sessions, but restrict
        all other actions to authenticated users.
        """
        if self.action in ['create', 'record_download', 'record_visit']:
            return [permissions.AllowAny()]
        return super().get_permissions()

    # NOTE: Download recording is handled server-side directly in ShareLinkFileDownloadView and DataroomFolderDownloadView.
    # The @action decorator below is commented out to disable the endpoint while preserving the method body.
    # @action(detail=True, methods=['post'], url_path='record-download')
    def record_download(self, request, pk=None):
        """Records that a document was downloaded during this view session."""
        try:
            view_session = ViewSession.objects.get(pk=pk)
            share_link = view_session.share_link
            dataroom_document_id = request.data.get('dataroom_document_id')
            dataroom_folder_id = request.data.get('dataroom_folder_id')
            extra_payload = {
                'view_session_id': str(view_session.id),
                'viewer_email': view_session.viewer_email,
            }

            if share_link.document:
                extra_payload['document_id'] = str(share_link.document_id)
                extra_payload['document_name'] = share_link.document.name
            elif share_link.dataroom_id and (dataroom_document_id or dataroom_folder_id):
                now = timezone.now()
                if dataroom_document_id:
                    setting = share_link.dataroom_settings.filter(
                        dataroom_document_id=dataroom_document_id,
                        is_visible=True,
                    ).select_related('dataroom_document__document').first()
                    if setting:
                        extra_payload['document_id'] = str(setting.dataroom_document.document_id)
                        extra_payload['document_name'] = setting.dataroom_document.document.name

                    visit = DataroomVisit.objects.filter(
                        view_session=view_session,
                        dataroom_document_id=dataroom_document_id
                    ).order_by('-visited_at').first()

                    if not visit:
                        dataroom_doc = None
                        if setting and setting.dataroom_document:
                            dataroom_doc = setting.dataroom_document
                        else:
                            dataroom_doc = DataroomDocument.objects.filter(
                                id=dataroom_document_id, dataroom=share_link.dataroom
                            ).select_related('document', 'folder__parent__parent__parent__parent').first()
                        item_name = ''
                        item_path = '/'
                        doc_type = ''
                        if dataroom_doc:
                            item_name = dataroom_doc.name or (dataroom_doc.document.name if dataroom_doc.document else '')
                            item_path = dataroom_doc.folder.get_full_path() if dataroom_doc.folder else '/'
                            doc_type = dataroom_doc.document.type if dataroom_doc.document else ''

                        visit = DataroomVisit.objects.create(
                            view_session=view_session,
                            dataroom_document_id=dataroom_document_id,
                            item_type='document',
                            item_name=item_name,
                            item_path=item_path,
                            document_type=doc_type,
                            visited_at=now,
                            downloaded_at=now,
                        )
                    elif visit.downloaded_at is None:
                        visit.downloaded_at = now
                        visit.save(update_fields=['downloaded_at'])
                elif dataroom_folder_id:
                    from datarooms.models import DataroomFolder
                    folder = DataroomFolder.objects.filter(id=dataroom_folder_id, dataroom=share_link.dataroom).select_related('parent__parent__parent__parent').first()
                    if folder:
                        extra_payload['folder_id'] = str(folder.id)
                        extra_payload['folder_name'] = folder.name

                    visit = DataroomVisit.objects.filter(
                        view_session=view_session,
                        dataroom_folder_id=dataroom_folder_id
                    ).order_by('-visited_at').first()

                    if not visit:
                        visit = DataroomVisit.objects.create(
                            view_session=view_session,
                            dataroom_folder_id=dataroom_folder_id,
                            item_type='folder',
                            item_name=folder.name if folder else '',
                            item_path=folder.get_full_path() if folder else '/',
                            visited_at=now,
                            downloaded_at=now,
                        )
                    elif visit.downloaded_at is None:
                        visit.downloaded_at = now
                        visit.save(update_fields=['downloaded_at'])

            # Only record the first download on the view session
            if view_session.downloaded_at is None:
                view_session.downloaded_at = timezone.now()
                view_session.save(update_fields=['downloaded_at'])
            _dispatch_automation_event(
                share_link,
                'document_downloaded',
                extra_payload,
                view_session=view_session,
            )
            return Response(status=status.HTTP_200_OK)
        except ViewSession.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

    @action(detail=True, methods=['post'], url_path='record-visit')
    def record_visit(self, request, pk=None):
        """Records a visit to a specific document or folder within a dataroom view session."""
        try:
            view_session = ViewSession.objects.select_related('share_link__dataroom').get(pk=pk)
        except ViewSession.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)

        if not view_session.share_link.dataroom:
            return Response(
                {"detail": "This action is only valid for dataroom share links."},
                status=status.HTTP_400_BAD_REQUEST
            )

        serializer = RecordVisitSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        dataroom = view_session.share_link.dataroom
        doc_id = serializer.validated_data.get('dataroom_document_id')
        folder_id = serializer.validated_data.get('dataroom_folder_id')

        visit_data = {'view_session': view_session}

        if doc_id:
            try:
                # Security check: ensure the document is part of this dataroom AND visible on this link.
                # Prefetch document and up to 4 ancestor folder levels to avoid N+1 queries in get_full_path().
                dataroom_doc = DataroomDocument.objects.select_related(
                    'document', 'folder__parent__parent__parent__parent'
                ).get(id=doc_id, dataroom=dataroom)
                try:
                    _resolve_dataroom_document_setting(view_session.share_link, str(dataroom_doc.id), visible_only=True)
                except (ShareLinkDataroomSetting.DoesNotExist, serializers.ValidationError):
                    return Response({"detail": "Document not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)

                if dataroom_doc.folder and not _is_dataroom_folder_path_visible(view_session.share_link, dataroom_doc.folder):
                    return Response({"detail": "Document not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)

                visit_data['dataroom_document'] = dataroom_doc
                visit_data['item_type'] = 'document'
                visit_data['item_name'] = dataroom_doc.name or (dataroom_doc.document.name if dataroom_doc.document else '')
                visit_data['item_path'] = dataroom_doc.folder.get_full_path() if dataroom_doc.folder else '/'
                visit_data['document_type'] = dataroom_doc.document.type if dataroom_doc.document else ''
            except DataroomDocument.DoesNotExist:
                return Response({"detail": "Document not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)
        elif folder_id:
            try:
                # Security check: ensure the folder is part of this dataroom AND visible on this link.
                # Prefetch up to 4 ancestor folder levels to avoid N+1 queries in get_full_path().
                dataroom_folder = DataroomFolder.objects.select_related('parent__parent__parent__parent').get(id=folder_id, dataroom=dataroom)
                if not _is_dataroom_folder_path_visible(view_session.share_link, dataroom_folder):
                    return Response({"detail": "Folder not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)

                visit_data['dataroom_folder'] = dataroom_folder
                visit_data['item_type'] = 'folder'
                visit_data['item_name'] = dataroom_folder.name
                visit_data['item_path'] = dataroom_folder.get_full_path()
            except DataroomFolder.DoesNotExist:
                return Response({"detail": "Folder not found in this dataroom."}, status=status.HTTP_404_NOT_FOUND)

        visit = DataroomVisit.objects.create(**visit_data)
        serializer = DataroomVisitSerializer(visit)
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    def get_queryset(self):
        user = self.request.user
        if not user or not user.is_authenticated:
            return ViewSession.objects.none()

        qs = ViewSession.objects.all().select_related(
            'share_link', 'share_link__document', 'share_link__dataroom', 'viewer', 'forwarded_from'
        ).prefetch_related(
            'page_views',
            'link_clicks',
            'dataroom_visits__page_views',
            'dataroom_visits__link_clicks'
        )

        if self.action != 'list' and getattr(user, 'role', '') == 'admin' and getattr(user, 'organization_id', None):
            return qs.filter(
                Q(share_link__document__organization=user.organization) |
                Q(share_link__dataroom__organization=user.organization)
            ).distinct()

        accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(user))
        return qs.filter(share_link__in=accessible_links).distinct()

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        share_link = serializer.validated_data.get('share_link')
        if not share_link:
            raise serializers.ValidationError({'share_link': 'This field is required.'})

        if not share_link.is_active or (share_link.document and share_link.document.deleted_at is not None):
            return Response({'detail': 'This link is not available.'}, status=status.HTTP_404_NOT_FOUND)

        preview_link_id = request.session.get('preview_link_id')
        is_preview = bool(preview_link_id and str(preview_link_id) == str(share_link.id))
        preview_token = request.query_params.get('previewToken') if hasattr(request, 'query_params') else None
        if not is_preview and preview_token:
            is_preview = PreviewSession.objects.filter(
                share_link=share_link, token=preview_token
            ).exclude(expires_at__lt=timezone.now()).exists()

        auth_error, auth_status = _verify_share_link_session_authorization(
            share_link,
            request,
            is_preview=is_preview,
            require_session=False,
        )
        if auth_error:
            return auth_error

        # If all checks passed, authorize the session for page views (matching ShareLinkViewDataView)
        session_auth_status = request.session.get('authorized_share_links', {}).get(str(share_link.id), {})
        if not session_auth_status:
            authorized_links = request.session.get('authorized_share_links', {})
            # Store False for password_verified and email_verified rather than True.
            # An entry exists (truthy non-empty dict), satisfying require_session checks for
            # unprotected links. If the owner later adds a password or email gate, the session
            # will not falsely inherit bypass privileges and will be rejected until the real gate runs.
            authorized_links[str(share_link.id)] = {
                'password_verified': False,
                'email_verified': False,
                'viewer_email': '',
                'nda_accepted_version': 0,
            }
            request.session['authorized_share_links'] = authorized_links

        self._is_preview = is_preview
        self.perform_create(serializer)
        headers = self.get_success_headers(serializer.data)
        response_data = dict(serializer.data)
        for field in ('forwarded_from', 'forwarded_from_email', 'forwarded_from_viewed_at'):
            response_data.pop(field, None)
        return Response(response_data, status=status.HTTP_201_CREATED, headers=headers)

    def perform_create(self, serializer):
        ip_address = get_client_ip(self.request)
        user_agent = self.request.META.get('HTTP_USER_AGENT', '')[:255]

        share_link = serializer.validated_data.get('share_link')

        # Check for owner preview first, which takes precedence and is strictly bound to this link.
        preview_owner_email = None
        preview_link_id = self.request.session.get('preview_link_id')
        if preview_link_id and share_link and str(preview_link_id) == str(share_link.id):
            preview_owner_email = self.request.session.pop('preview_owner_email', None)
            self.request.session.pop('preview_link_id', None)

        viewer_email = ''
        email_method = ''
        if preview_owner_email:
            viewer_email = preview_owner_email
            is_owner = bool(share_link and share_link.created_by and preview_owner_email == share_link.created_by.email)
            email_method = 'owner' if is_owner else 'account'
        else:
            # Attempt to find a regular viewer's email from the session if they've been
            # authorized via an email-required link.
            if share_link:
                authorized_links = self.request.session.get('authorized_share_links', {})
                auth_status = authorized_links.get(str(share_link.id), {})
                if auth_status.get('email_verified'):
                    viewer_email = auth_status.get('viewer_email')
                    email_method = auth_status.get('email_method', '')

        # If no email is found from the above flows, check if the request is from an
        # authenticated user and record their email.
        if not viewer_email and self.request.user.is_authenticated:
            viewer_email = self.request.user.email
            is_owner = share_link and (self.request.user == share_link.created_by)
            email_method = 'owner' if is_owner else 'account'

        viewer = None
        if viewer_email and share_link:
            organization = share_link.document.organization if share_link.document else share_link.dataroom.organization
            if organization:
                viewer, _created = Viewer.objects.get_or_create(
                    organization=organization,
                    email=viewer_email.strip().lower(),
                )

        # GeoIP lookup
        location_data = {}
        if ip_address and settings.GEOIP:
            try:
                location_data = settings.GEOIP.city(ip_address)
            except AddressNotFoundError:
                pass  # Expected for local/private IPs
            except Exception as e:
                logger.error(f"GeoIP2 lookup failed: {e}")

        raw_ref = serializer.validated_data.get('ref')
        if not raw_ref and hasattr(self.request, 'query_params'):
            raw_ref = self.request.query_params.get('ref')
        forwarded_from = _resolve_forwarded_from_session(
            self.request,
            share_link,
            raw_ref,
            is_preview=getattr(self, '_is_preview', False),
        )

        instance = serializer.save(
            ip_address=ip_address,
            user_agent=user_agent,
            viewer=viewer,
            viewer_email=viewer_email,
            email_verification_method=email_method if viewer_email else '',
            forwarded_from=forwarded_from,
            country=location_data.get('country_name') or '',
            city=location_data.get('city') or '',
            latitude=location_data.get('latitude'),
            longitude=location_data.get('longitude')
        )

        if instance.share_link:
            authorized_links = self.request.session.get('authorized_share_links', {})
            link_key = str(instance.share_link_id)
            if link_key not in authorized_links:
                authorized_links[link_key] = {}
            authorized_links[link_key]['view_session_id'] = str(instance.id)
            self.request.session['authorized_share_links'] = authorized_links

            base_payload = {
                'view_session_id': str(instance.id),
                'viewer_email': instance.viewer_email,
            }
            if instance.share_link.document_id:
                _dispatch_automation_event(instance.share_link, 'document_viewed', base_payload, view_session=instance)
            if instance.share_link.dataroom_id:
                _dispatch_automation_event(instance.share_link, 'dataroom_opened', base_payload, view_session=instance)


@extend_schema(tags=['sharelinks'])
class RecordPageView(APIView):
    """
    Receives and records granular page view tracking data.
    """
    permission_classes = [permissions.AllowAny]
    serializer_class = PageViewRecordSerializer

    class RecordPageResponseSerializer(serializers.Serializer):
        message = serializers.CharField()

    @extend_schema(
        request=PageViewRecordSerializer,
        responses={200: RecordPageResponseSerializer, 400: dict, 500: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = PageViewRecordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        validated_data = serializer.validated_data
        view_session = validated_data['view_session']
        duration = validated_data['duration_seconds']
        share_link = view_session.share_link

        if not share_link.is_active or (share_link.document and share_link.document.deleted_at is not None):
            return Response({'detail': 'This link is not available.'}, status=status.HTTP_404_NOT_FOUND)

        preview_link_id = request.session.get('preview_link_id')
        is_preview = bool(preview_link_id and str(preview_link_id) == str(share_link.id))

        auth_error, _ = _verify_share_link_session_authorization(
            share_link,
            request,
            is_preview=is_preview,
            require_session=False,
            nda_status_code=status.HTTP_403_FORBIDDEN,
        )
        if auth_error:
            return auth_error

        try:
            with transaction.atomic():
                # 1. Create the PageView record
                serializer.save()

                # 2. Atomically update the parent View's total duration to prevent race conditions.
                view_session.duration_seconds = F('duration_seconds') + duration

                # 3. Update completion rate
                document = view_session.share_link.document
                update_fields = ['duration_seconds']
                if document:
                    if document.type == 'markdown':
                        max_scroll = view_session.page_views.filter(scroll_percentage__isnull=False).aggregate(Max('scroll_percentage'))['scroll_percentage__max']
                        if max_scroll is not None:
                            view_session.completion_rate = min(max_scroll / 100.0, 1.0)
                            update_fields.append('completion_rate')
                    elif document.num_pages and document.num_pages > 0:
                        viewed_pages_count = view_session.page_views.values('page_number').distinct().count()
                        completion_rate = viewed_pages_count / document.num_pages
                        view_session.completion_rate = min(completion_rate, 1.0)
                        update_fields.append('completion_rate')

                view_session.save(update_fields=update_fields)

            return Response({"message": "View recorded"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error recording page view: {e}")
            return Response({"error": "Server error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@extend_schema(tags=['sharelinks'])
class RecordLinkClickView(APIView):
    """
    Receives and records link click tracking events.
    """
    permission_classes = [permissions.AllowAny]
    serializer_class = LinkClickRecordSerializer

    class RecordLinkClickResponseSerializer(serializers.Serializer):
        message = serializers.CharField()

    @extend_schema(
        request=LinkClickRecordSerializer,
        responses={200: RecordLinkClickResponseSerializer, 400: dict, 500: dict},
    )
    def post(self, request, *args, **kwargs):
        serializer = LinkClickRecordSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

        try:
            serializer.save()
            return Response({"message": "Link click recorded"}, status=status.HTTP_200_OK)
        except Exception as e:
            logger.error(f"Error recording link click: {e}")
            return Response({"error": "Server error"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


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

        if ExternalSignatureSubmission.objects.filter(
            share_link=link,
            signer_email=signer_email,
            status=ExternalSignatureSubmission.Status.ACCEPTED,
        ).exists():
            return Response(
                {"detail": "Your signed copy has already been accepted and locked."},
                status=status.HTTP_409_CONFLICT,
            )

        serializer = ExternalSignUploadRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        file_name = serializer.validated_data['file_name']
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

        storage_key = f"{link.organization_id}/external_signatures/{link.document_id}/{generate_ulid()}/{file_name}"
        upload_url = fileserver_client.generate_upload_url(storage_key, is_internal=False)

        authorized_links = request.session.get('authorized_share_links', {})
        link_state = dict(authorized_links.get(str(link.id), {}))
        link_state['pending_ext_sign_upload'] = {
            'storage_key': storage_key,
            'signer_email': signer_email,
            'source_version_id': str(source_version.id),
            'source_version_number': source_version.version_number,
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

            with transaction.atomic():
                # Lock order: ShareLink -> ExternalSignatureSubmission (prevents race with Accept/Correction)
                locked_link = ShareLink.objects.select_for_update().select_related('document').get(pk=link.pk)
                if not locked_link.is_active or (locked_link.expires_at and locked_link.expires_at < timezone.now()):
                    return Response({"detail": "This link is no longer active."}, status=status.HTTP_410_GONE)
                locked_document = locked_link.document
                if not locked_link.enable_external_signing or not locked_document:
                    return Response(
                        {"detail": "External signing is not enabled for this link."},
                        status=status.HTTP_403_FORBIDDEN,
                    )

                existing = ExternalSignatureSubmission.objects.select_for_update().filter(
                    share_link=locked_link,
                    signer_email=signer_email,
                ).first()
                if existing and existing.status == ExternalSignatureSubmission.Status.ACCEPTED:
                    return Response(
                        {"detail": "Your signed copy has already been accepted and locked."},
                        status=status.HTTP_409_CONFLICT,
                    )

                viewer = Viewer.objects.filter(
                    organization_id=locked_link.organization_id,
                    email=signer_email,
                ).first()

                view_session = None
                view_session_id = auth_status.get('view_session_id')
                if view_session_id:
                    view_session = ViewSession.objects.filter(
                        id=view_session_id,
                        share_link=locked_link,
                    ).first()

                source_version = DocumentVersion.objects.filter(
                    id=pending.get('source_version_id'),
                    document=locked_document,
                ).first()
                source_version_number = int(
                    pending.get('source_version_number')
                    or (source_version.version_number if source_version else 1)
                )

                old_storage_key = None
                if existing:
                    old_storage_key = existing.storage_key
                    existing.source_version = source_version
                    existing.source_version_number = source_version_number
                    existing.share_link_name = locked_link.name or existing.share_link_name
                    existing.viewer = viewer
                    existing.view_session = view_session
                    existing.status = ExternalSignatureSubmission.Status.SUBMITTED
                    existing.storage_key = storage_key
                    existing.file_name = file_name
                    existing.file_size = actual_file_size
                    existing.content_type = 'application/pdf'
                    existing.sha256_hash = sha256_hash
                    existing.submitted_at = timezone.now()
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
                        source_version=source_version,
                        source_version_number=source_version_number,
                        share_link_name=locked_link.name or '',
                        viewer=viewer,
                        view_session=view_session,
                        signer_email=signer_email,
                        status=ExternalSignatureSubmission.Status.SUBMITTED,
                        storage_key=storage_key,
                        file_name=file_name,
                        file_size=actual_file_size,
                        content_type='application/pdf',
                        sha256_hash=sha256_hash,
                    )
                    response_status = status.HTTP_201_CREATED

                payload = _build_external_signature_event_payload(submission)
                submission_id = str(submission.id)
                org_id = locked_link.organization_id

                def _on_commit():
                    if old_storage_key:
                        try:
                            safe_delete_storage_file(old_storage_key, org_id)
                        except Exception as err:
                            logger.error("Failed to delete replaced signed PDF %s: %s", old_storage_key, err)
                    dispatch_automation_event_task.delay('document_signature_submitted', payload)
                    send_external_signature_submitted_email_task.delay(submission_id)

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
            .select_related('share_link__document', 'document', 'reviewed_by')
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

    @extend_schema(responses={200: ExternalSignatureSubmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict})
    def post(self, request, submission_id, *args, **kwargs):
        with transaction.atomic():
            submission = ExternalSignatureSubmission.objects.select_related(
                'share_link', 'document', 'organization', 'reviewed_by'
            ).select_for_update().filter(id=submission_id).first()
            if not submission:
                return Response(
                    {"detail": "External signature submission not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if not _can_user_manage_external_submission(request.user, submission):
                return Response(
                    {"detail": "You do not have permission to review this signed copy."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if submission.status != ExternalSignatureSubmission.Status.SUBMITTED:
                raise serializers.ValidationError(
                    {"detail": "Only submitted signatures can be accepted."}
                )

            submission.status = ExternalSignatureSubmission.Status.ACCEPTED
            submission.reviewed_by = request.user
            submission.reviewed_at = timezone.now()
            submission.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'updated_at'])

            payload = _build_external_signature_event_payload(submission)
            sub_id = str(submission.id)

            def _on_commit():
                dispatch_automation_event_task.delay('document_signature_accepted', payload)
                send_external_signature_accepted_email_task.delay(sub_id)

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
        responses={200: ExternalSignatureSubmissionSerializer, 400: dict, 401: dict, 403: dict, 404: dict},
    )
    def post(self, request, submission_id, *args, **kwargs):
        req_serializer = ExternalSignatureCorrectionSerializer(data=request.data)
        req_serializer.is_valid(raise_exception=True)
        review_note = req_serializer.validated_data['review_note']

        with transaction.atomic():
            submission = ExternalSignatureSubmission.objects.select_related(
                'share_link', 'document', 'organization', 'reviewed_by'
            ).select_for_update().filter(id=submission_id).first()
            if not submission:
                return Response(
                    {"detail": "External signature submission not found."},
                    status=status.HTTP_404_NOT_FOUND,
                )

            if not _can_user_manage_external_submission(request.user, submission):
                return Response(
                    {"detail": "You do not have permission to review this signed copy."},
                    status=status.HTTP_403_FORBIDDEN,
                )

            if submission.status != ExternalSignatureSubmission.Status.SUBMITTED:
                raise serializers.ValidationError(
                    {"detail": "Correction can only be requested for submitted signatures."}
                )

            submission.status = ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
            submission.reviewed_by = request.user
            submission.reviewed_at = timezone.now()
            submission.review_note = review_note
            submission.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'review_note', 'updated_at'])

            sub_id = str(submission.id)
            transaction.on_commit(
                lambda: send_external_signature_correction_email_task.delay(sub_id)
            )

        return Response(
            ExternalSignatureSubmissionSerializer(submission, context={'request': request}).data,
            status=status.HTTP_200_OK,
        )
