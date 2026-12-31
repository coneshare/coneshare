import logging

from django.core.cache import cache
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.permissions import APIKeyTierPermission, IsAdmin, OAuth2ScopePermission
from .client import PaperlessClient, PaperlessError, sanitize_error_message, validate_paperless_base_url
from .models import PaperlessConnection
from .serializers import PaperlessConnectionSerializer, PaperlessConnectionTestSerializer

logger = logging.getLogger(__name__)


def bump_paperless_options_cache_version(organization_id: str) -> None:
    key = f"paperless:options:ver:{organization_id}"
    try:
        current = cache.get(key) or 0
        cache.set(key, int(current) + 1, timeout=None)
    except Exception as exc:
        logger.warning("Failed to bump Paperless options cache version for org %s: %s", organization_id, exc)


@extend_schema(tags=['admin-integrations'])
class AdminPaperlessConnectionView(APIView):
    """
    Organization admin endpoint for configuring Paperless-ngx archiving integration.
    """
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission, IsAdmin]

    def get(self, request, *args, **kwargs):
        conn = PaperlessConnection.objects.filter(organization=request.user.organization).first()
        return Response(PaperlessConnectionSerializer().to_representation(conn), status=status.HTTP_200_OK)

    def put(self, request, *args, **kwargs):
        org = request.user.organization
        existing = PaperlessConnection.objects.filter(organization=org).first()
        serializer = PaperlessConnectionSerializer(
            data=request.data,
            context={'connection': existing},
        )
        serializer.is_valid(raise_exception=True)
        validated = serializer.validated_data

        if existing is None:
            conn = PaperlessConnection(organization=org)
        else:
            conn = existing

        prev_base_url = (existing.base_url or '').strip().rstrip('/') if existing else ''
        prev_token = (existing.api_token or '').strip() if existing else ''
        new_base_url = validated['base_url']
        new_token = validated.get('api_token') or ''
        token_updated = bool(new_token)
        credentials_changed = (
            existing is None
            or new_base_url != prev_base_url
            or (token_updated and new_token != prev_token)
        )

        conn.is_enabled = validated['is_enabled']
        conn.base_url = new_base_url
        if not new_base_url:
            conn.api_token = ''
        elif token_updated:
            conn.api_token = new_token
        if credentials_changed:
            conn.last_tested_at = None
            conn.last_test_ok = None
            conn.last_test_error = ''
        conn.default_tag_ids = validated.get('default_tag_ids', [])
        conn.updated_by = request.user
        conn.save()

        bump_paperless_options_cache_version(str(org.id))
        logger.info(
            "Paperless-ngx connection updated: admin_user_id=%s organization_id=%s "
            "is_enabled=%s base_url=%s token_updated=%s default_tag_ids=%s",
            request.user.id,
            org.id,
            conn.is_enabled,
            conn.base_url,
            token_updated,
            conn.default_tag_ids,
        )
        return Response(PaperlessConnectionSerializer(conn).data, status=status.HTTP_200_OK)

    def delete(self, request, *args, **kwargs):
        org = request.user.organization
        deleted_count, _ = PaperlessConnection.objects.filter(organization=org).delete()
        bump_paperless_options_cache_version(str(org.id))
        logger.info(
            "Paperless-ngx connection removed: admin_user_id=%s organization_id=%s deleted=%s",
            request.user.id,
            org.id,
            bool(deleted_count),
        )
        return Response(PaperlessConnectionSerializer().to_representation(None), status=status.HTTP_200_OK)


@extend_schema(tags=['admin-integrations'])
class AdminPaperlessTestView(APIView):
    """
    Tests connectivity and token authentication against a Paperless-ngx instance.
    Refuses to reuse a stored API token when testing a different Base URL.
    """
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission, IsAdmin]

    def post(self, request, *args, **kwargs):
        org = request.user.organization
        existing = PaperlessConnection.objects.filter(organization=org).first()

        serializer = PaperlessConnectionTestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        req_base_url = (serializer.validated_data.get('base_url') or '').strip()
        req_token = (serializer.validated_data.get('api_token') or '').strip()

        stored_base_url = (existing.base_url or '').strip().rstrip('/') if existing else ''
        stored_token = (existing.api_token or '').strip() if existing else ''

        target_raw_url = req_base_url or stored_base_url
        if not target_raw_url:
            return Response(
                {'ok': False, 'detail': 'Base URL is required to test the Paperless-ngx connection.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        validated_url = validate_paperless_base_url(target_raw_url)
        testing_saved_url = bool(existing and stored_base_url and validated_url == stored_base_url)

        if req_token:
            effective_token = req_token
        elif testing_saved_url and stored_token:
            effective_token = stored_token
        elif not testing_saved_url and stored_token:
            return Response(
                {
                    'ok': False,
                    'detail': 'Provide an API token explicitly when testing a different Base URL.',
                    'code': 'paperless_token_required_for_new_url',
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        else:
            return Response(
                {'ok': False, 'detail': 'API token is required to test the Paperless-ngx connection.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        try:
            client = PaperlessClient(validated_url, effective_token)
            result = client.test_connection()
            ok = True
            detail = 'Connected to Paperless-ngx successfully.'
            tag_count = result.get('tag_count', 0)
        except PaperlessError as exc:
            ok = False
            detail = sanitize_error_message(str(exc), effective_token)
            tag_count = None

        if existing and testing_saved_url and not req_token:
            existing.last_tested_at = now
            existing.last_test_ok = ok
            existing.last_test_error = '' if ok else detail
            existing.save(update_fields=['last_tested_at', 'last_test_ok', 'last_test_error', 'updated_at'])

        payload = {
            'ok': ok,
            'detail': detail,
            'tested_at': now.isoformat(),
        }
        if tag_count is not None:
            payload['tag_count'] = tag_count

        return Response(payload, status=status.HTTP_200_OK)


@extend_schema(tags=['admin-integrations'])
class AdminPaperlessTagsView(APIView):
    """
    Fetches Paperless-ngx tags for the Admin Settings Default Tags picker,
    allowing admins to pick default tags once URL + token are saved even
    before toggling `is_enabled=True`.
    """
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission, IsAdmin]

    def get(self, request, *args, **kwargs):
        conn = PaperlessConnection.objects.filter(organization=request.user.organization).first()
        if not conn or not (conn.base_url or '').strip() or not (conn.api_token or '').strip():
            return Response(
                {'detail': 'Paperless-ngx URL and API token must be saved first.', 'code': 'paperless_not_configured'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            client = PaperlessClient(conn.base_url, conn.api_token)
            tags = client.list_taxonomy('tags')
        except PaperlessError as exc:
            return Response(
                {
                    'detail': sanitize_error_message(str(exc), conn.api_token),
                    'code': 'paperless_upstream_error',
                },
                status=status.HTTP_502_BAD_GATEWAY,
            )
        return Response({'tags': tags}, status=status.HTTP_200_OK)
