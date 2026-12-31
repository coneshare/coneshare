import logging
import httpx
from urllib.parse import urljoin

from django.contrib.auth import get_user_model, logout
from django.contrib.auth.signals import user_logged_in
from django.core.exceptions import ValidationError
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.conf import settings
from django.core.cache import cache
from django.db import connections
from django.db import transaction
from django.db import IntegrityError
from django.db.utils import DatabaseError
from django.utils.encoding import force_bytes
from django.utils.translation import gettext as _
from django.utils import timezone
from datetime import timedelta
from rest_framework import exceptions, mixins, permissions, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from core.models import APIKey, Organization, UserGroup
from core.authentication import generate_raw_api_key
from core.i18n_utils import resolve_email_language
from core.permissions import APIKeyTierPermission, IsAdmin, OAuth2ScopePermission
from core.services import blacklist_all_user_tokens, get_dynamic_setting
from core.serializers import (APIKeySerializer, APIKeyCreateSerializer, ChangePasswordSerializer, OrganizationSerializer,
                              SignupRequestAcceptedSerializer,
                              SignupRequestSerializer, SignupVerifyResponseSerializer,
                              SignupVerifySerializer, UserGroupSerializer, UserSerializer)
from core.tasks import send_signup_verification_email_task
from core.tokens import ConeshareRefreshToken, signup_activation_token_generator

User = get_user_model()

logger = logging.getLogger(__name__)

class IsSelf(permissions.BasePermission):
    """
    Object-level permission to only allow users to edit their own profile.
    """
    def has_object_permission(self, request, view, obj):
        # Any user can access their own profile.
        return obj == request.user


@extend_schema(tags=['core'])
class OrganizationViewSet(viewsets.ReadOnlyModelViewSet):
    """
    API endpoint that allows organizations to be viewed.
    Scoped to the requesting user's own organization.
    """
    queryset = Organization.objects.all()
    serializer_class = OrganizationSerializer
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission]

    def get_queryset(self):
        user = self.request.user
        if not user or not user.is_authenticated:
            return Organization.objects.none()
        return Organization.objects.filter(id=user.organization_id).order_by('-created_at')


@extend_schema(tags=['core'])
class UserViewSet(mixins.RetrieveModelMixin,
                  mixins.UpdateModelMixin,
                  mixins.ListModelMixin,
                  viewsets.GenericViewSet):
    """
    API endpoint that allows a user to view and edit their own profile.
    """
    queryset = User.objects.all()
    serializer_class = UserSerializer
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission, IsSelf]
    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get_queryset(self):
        """
        Users can only see/edit themselves.
        """
        return User.objects.select_related('organization__paperless_connection').filter(pk=self.request.user.pk)


@extend_schema(tags=['core'])
class UserGroupViewSet(viewsets.ModelViewSet):
    """
    API endpoint that allows user groups to be viewed or edited.
    NOTE: Currently unmounted from core.urls. Reserved for future group-based RBAC.
    """
    queryset = UserGroup.objects.all()
    serializer_class = UserGroupSerializer
    permission_classes = [IsAuthenticated, IsAdmin, APIKeyTierPermission, OAuth2ScopePermission]

    def get_queryset(self):
        user = self.request.user
        if not user or not user.is_authenticated:
            return UserGroup.objects.none()
        return UserGroup.objects.filter(organization=user.organization).order_by('name')

    def perform_create(self, serializer):
        serializer.save(organization=self.request.user.organization)


@extend_schema(tags=['core'])
class CustomTokenObtainPairView(TokenObtainPairView):
    permission_classes = [permissions.AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)

        try:
            serializer.is_valid(raise_exception=True)
        except TokenError as e:
            raise InvalidToken(e.args[0])

        user_logged_in.send(sender=serializer.user.__class__, request=request, user=serializer.user)

        return Response(serializer.validated_data, status=status.HTTP_200_OK)


# @extend_schema(tags=['core'])
# class RegisterView(APIView):
#     permission_classes = [permissions.AllowAny]

#     @extend_schema(
#         request=UserSerializer,
#         responses={201: UserSerializer, 400: dict},
#     )
#     def post(self, request):
#         serializer = UserSerializer(data=request.data)
#         if serializer.is_valid():
#             serializer.save()
#             return Response(serializer.data, status=status.HTTP_201_CREATED)
#         return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(tags=['core'])
class SignupRequestView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'signup'

    @extend_schema(
        request=SignupRequestSerializer,
        responses={202: SignupRequestAcceptedSerializer, 400: dict, 403: dict},
    )
    def post(self, request):
        if not get_dynamic_setting('ENABLE_PUBLIC_SIGNUP'):
            return Response({"detail": _("Public signup is disabled.")}, status=status.HTTP_403_FORBIDDEN)

        serializer = SignupRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data['email']

        # Always return an accepted response to avoid account enumeration.
        accepted_response = Response(
            {"detail": _("If this email is valid, a verification email has been sent.")},
            status=status.HTTP_202_ACCEPTED
        )

        accept_header = request.META.get('HTTP_ACCEPT_LANGUAGE', '')

        try:
            with transaction.atomic():
                user = User.objects.select_for_update().filter(email=email).first()
                user_lang = getattr(user, 'language', None) if user else None
                target_lang = resolve_email_language(
                    accept_header=accept_header,
                    user_lang=user_lang,
                    request_lang=getattr(request, 'LANGUAGE_CODE', None),
                    default_lang='en',
                )

                if not user:
                    organization = Organization.objects.first()
                    if not organization:
                        return Response(
                            {"detail": _("Server is not configured with a default organization.")},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR
                        )
                    user = User.objects.create_user(
                        username=email,
                        email=email,
                        password=serializer.validated_data['password'],
                        name=serializer.validated_data.get('name', ''),
                        organization=organization,
                        language=target_lang,
                        is_active=False,
                    )
                elif not user.is_active:
                    user.set_password(serializer.validated_data['password'])
                    user.name = serializer.validated_data.get('name', '')
                    user.language = target_lang
                    user.updated_at = timezone.now()
                    user.save(update_fields=['password', 'name', 'language', 'updated_at'])
                else:
                    return accepted_response

                uid = urlsafe_base64_encode(force_bytes(user.pk))
                token = signup_activation_token_generator.make_token(user)
                verify_url = f"{settings.SITE_DOMAIN.rstrip('/')}/signup/verify?uid={uid}&token={token}"

                transaction.on_commit(
                    lambda: send_signup_verification_email_task.delay(
                        email=email, verify_url=verify_url, language=target_lang
                    )
                )
        except IntegrityError:
            # Concurrent request may create the same email first.
            return accepted_response

        return accepted_response


@extend_schema(tags=['core'])
class SignupVerifyView(APIView):
    permission_classes = [permissions.AllowAny]
    throttle_scope = 'signup'

    @extend_schema(
        request=SignupVerifySerializer,
        responses={200: SignupVerifyResponseSerializer, 400: dict, 403: dict},
    )
    def post(self, request):
        if not get_dynamic_setting('ENABLE_PUBLIC_SIGNUP'):
            return Response({"detail": _("Public signup is disabled.")}, status=status.HTTP_403_FORBIDDEN)

        serializer = SignupVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        uid = serializer.validated_data['uid']
        token = serializer.validated_data['token']

        with transaction.atomic():
            try:
                user_id = force_str(urlsafe_base64_decode(uid))
                user = User.objects.select_for_update().get(pk=user_id)
            except (TypeError, ValueError, OverflowError, ValidationError, User.DoesNotExist):
                return Response({"detail": _("Invalid verification link.")}, status=status.HTTP_400_BAD_REQUEST)

            if user.is_active:
                return Response({"detail": _("Account is already verified.")}, status=status.HTTP_400_BAD_REQUEST)
            if not signup_activation_token_generator.check_token(user, token):
                return Response({"detail": _("Invalid verification link.")}, status=status.HTTP_400_BAD_REQUEST)

            user.is_active = True
            user.updated_at = timezone.now()
            user.save(update_fields=['is_active', 'updated_at'])

        refresh = ConeshareRefreshToken.for_user(user)
        return Response({
            'user': UserSerializer(user, context={'request': request}).data,
            'access': str(refresh.access_token),
            'refresh': str(refresh),
        }, status=status.HTTP_200_OK)


@extend_schema(tags=['core'])
class SetPasswordView(APIView):
    """View to set a user's password."""
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission]

    @extend_schema(
        request=ChangePasswordSerializer,
        responses={204: None, 400: dict},
    )
    def post(self, request):
        if isinstance(request.auth, APIKey):
            raise exceptions.PermissionDenied('Password changes cannot be performed using API keys.')

        serializer = ChangePasswordSerializer(data=request.data)
        if serializer.is_valid():
            user = request.user
            old_password = serializer.validated_data['old_password']

            if not user.check_password(old_password):
                return Response({"old_password": [_("Wrong password.")]}, status=status.HTTP_400_BAD_REQUEST)

            with transaction.atomic():
                user.set_password(serializer.validated_data['new_password1'])
                user.save(update_fields=['password', 'updated_at'])
                blacklist_all_user_tokens(user)
            return Response(status=status.HTTP_204_NO_CONTENT)

        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(tags=['core'])
class LogoutView(APIView):
    permission_classes = [IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission]

    class LogoutRequestSerializer(serializers.Serializer):
        refresh = serializers.CharField()

    @extend_schema(
        request=LogoutRequestSerializer,
        responses={205: None, 400: dict},
    )
    def post(self, request):
        if isinstance(request.auth, APIKey):
            raise exceptions.PermissionDenied('Session logout is not applicable to API keys.')

        try:
            refresh_token = request.data["refresh"]
            token = RefreshToken(refresh_token)
            token_user_id = token.payload.get('user_id')
            if not token_user_id or str(token_user_id) != str(request.user.id):
                return Response({'detail': _('Token does not belong to the current user.')}, status=status.HTTP_400_BAD_REQUEST)

            token.blacklist()
            logout(request)
            return Response(status=status.HTTP_205_RESET_CONTENT)
        except Exception as e:
            return Response(status=status.HTTP_400_BAD_REQUEST)


@extend_schema(tags=['core'])
class PublicSettingsView(APIView):
    permission_classes = [permissions.AllowAny]

    class PublicSettingsResponseSerializer(serializers.Serializer):
        enable_public_signup = serializers.BooleanField()
        brand_name = serializers.CharField(allow_null=True)
        brand_logo_url = serializers.CharField(allow_null=True)
        brand_website_url = serializers.CharField(allow_null=True)
        terms_url = serializers.CharField(allow_null=True, required=False)
        privacy_policy_url = serializers.CharField(allow_null=True, required=False)

    @extend_schema(responses={200: PublicSettingsResponseSerializer})
    def get(self, request):
        org = Organization.objects.first()
        brand_name = org.brand_name if org else None
        brand_logo_url = None
        brand_website_url = org.brand_website_url if org else None
        
        config = org.branding_extras or {} if org else {}
        terms_url = config.get('terms_url')
        privacy_policy_url = config.get('privacy_policy_url')

        if org and org.brand_logo and hasattr(org.brand_logo, 'url'):
            brand_logo_url = urljoin(settings.SITE_DOMAIN, org.brand_logo.url)

        return Response({
            'enable_public_signup': get_dynamic_setting('ENABLE_PUBLIC_SIGNUP'),
            'brand_name': brand_name,
            'brand_logo_url': brand_logo_url,
            'brand_website_url': brand_website_url,
            'terms_url': terms_url,
            'privacy_policy_url': privacy_policy_url,
        }, status=status.HTTP_200_OK)


NATIVE_LANGUAGE_NAMES = {
    'en': 'English',
    'zh-hans': '简体中文',
    'ru': 'Русский',
    'de': 'Deutsch',
    'fr': 'Français',
    'nl': 'Nederlands',
}


@extend_schema(tags=['core'])
class LanguagesView(APIView):
    """
    Return a list of supported UI languages with native display names (autonyms).
    Publicly accessible endpoint.
    """
    permission_classes = [permissions.AllowAny]

    class LanguageSerializer(serializers.Serializer):
        code = serializers.CharField()
        name = serializers.CharField()

    @extend_schema(responses={200: LanguageSerializer(many=True)})
    def get(self, request):
        languages = [
            {"code": code, "name": NATIVE_LANGUAGE_NAMES.get(code, str(name))}
            for code, name in settings.LANGUAGES
        ]
        return Response(languages, status=status.HTTP_200_OK)


@extend_schema(tags=['core'])
class HealthCheckView(APIView):
    """
    Checks the health of the database, Redis cache, and file server.
    Used by Docker / Kubernetes for health checks.
    """
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'health_check'

    class HealthResponseSerializer(serializers.Serializer):
        database = serializers.CharField()
        redis = serializers.CharField()
        file_server = serializers.CharField()

    @extend_schema(
        responses={200: HealthResponseSerializer, 503: HealthResponseSerializer},
    )
    def get(self, request, *args, **kwargs):
        logger.debug('enter health check .. ')
        db_ok = False
        try:
            with connections['default'].cursor() as cursor:
                cursor.execute("SELECT 1")
            db_ok = True
        except DatabaseError as exc:
            logger.warning('Database health check failed: %s', exc)
        logger.debug('db checked')

        redis_ok = False
        try:
            cache.set('__health_check__', '1', 1)
            redis_ok = cache.get('__health_check__') == '1'
        except Exception as exc:
            logger.warning('Redis health check failed: %s', exc)
        logger.debug('redis checked')

        fileserver_ok = False
        core_api_url = getattr(settings, 'CORE_API_URL', 'http://core:8080')
        try:
            health_url = urljoin(core_api_url.rstrip('/') + '/', 'health')
            res = httpx.get(health_url, timeout=0.5)
            fileserver_ok = res.status_code == 200
            if not fileserver_ok:
                logger.warning('File server health check returned status code: %s', res.status_code)
        except Exception as exc:
            logger.warning('File server health check failed: %s', exc)
        logger.debug('file server checked')

        health_status = {
            'database': 'ok' if db_ok else 'error',
            'redis': 'ok' if redis_ok else 'error',
            'file_server': 'ok' if fileserver_ok else 'error',
        }
        logger.debug('finish health check.')

        if db_ok and redis_ok and fileserver_ok:
            return Response(health_status, status=status.HTTP_200_OK)

        return Response(health_status, status=status.HTTP_503_SERVICE_UNAVAILABLE)


@extend_schema(tags=['api-keys'])
class APIKeyViewSet(mixins.CreateModelMixin,
                    mixins.ListModelMixin,
                    mixins.DestroyModelMixin,
                    viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated, APIKeyTierPermission, OAuth2ScopePermission]
    serializer_class = APIKeySerializer

    def get_queryset(self):
        return APIKey.objects.filter(user=self.request.user)

    def create(self, request, *args, **kwargs):
        serializer = APIKeyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        name = serializer.validated_data['name']
        tier = serializer.validated_data['tier']
        expires_in_days = serializer.validated_data.get('expires_in_days')

        if isinstance(request.auth, APIKey):
            tier_levels = {'read_only': 1, 'read_write': 2, 'full_access': 3}
            caller_level = tier_levels.get(request.auth.tier, 0)
            requested_level = tier_levels.get(tier, 0)
            if requested_level > caller_level:
                return Response(
                    {"detail": f"API key tier '{request.auth.tier}' cannot create a '{tier}' key."},
                    status=status.HTTP_403_FORBIDDEN
                )

        expires_at = None
        if expires_in_days:
            expires_at = timezone.now() + timedelta(days=expires_in_days)

        raw_key, prefix, hashed_key = generate_raw_api_key()

        api_key = APIKey.objects.create(
            user=request.user,
            name=name,
            prefix=prefix,
            hashed_key=hashed_key,
            tier=tier,
            expires_at=expires_at,
        )

        logger.info(
            "API Key created: user_id=%s, key_id=%s, name='%s', prefix='%s', tier='%s'",
            request.user.id, api_key.id, name, prefix, tier
        )

        res_data = APIKeySerializer(api_key).data
        res_data['raw_key'] = raw_key
        return Response(res_data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        logger.info(
            "API Key revoked: user_id=%s, key_id=%s, name='%s', prefix='%s'",
            self.request.user.id, instance.id, instance.name, instance.prefix
        )
        super().perform_destroy(instance)

