from email.utils import formataddr, parseaddr
import logging
import smtplib
from urllib.parse import urljoin

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from core.services import get_dynamic_setting

logger = logging.getLogger(__name__)

DAILY_EMAIL_QUOTA_TTL_SECONDS = 172800  # 48 hours


def is_email_delivery_configured() -> bool:
    """
    Returns True if Django email delivery is configured and ready to send.
    Treats empty DEFAULT_FROM_EMAIL as unconfigured.
    For SMTP backend, also requires non-empty EMAIL_HOST.
    Non-SMTP backends (console, locmem, filebased) are treated as configured.
    """
    default_from = (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip()
    if not default_from:
        return False

    backend = (getattr(settings, 'EMAIL_BACKEND', '') or '').strip()
    if backend == 'django.core.mail.backends.smtp.EmailBackend':
        email_host = (getattr(settings, 'EMAIL_HOST', '') or '').strip()
        if not email_host:
            return False

    return True


def is_transient_smtp_error(exc: Exception) -> bool:
    """
    Determines whether an email delivery exception is transient and safe to retry.
    Permanent failures (e.g. 5xx SMTP errors, SMTPAuthenticationError, 550 recipient
    refused) return False to avoid hammering relays with bounce-bound mail.

    Note: In Python 3, smtplib.SMTPException is a subclass of OSError, so SMTP
    subclasses must be inspected before falling back to generic OSError checks.
    """
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return True
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return False
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        refused = getattr(exc, 'recipients', None) or {}
        if not refused:
            return False
        return all(
            isinstance(err, (tuple, list)) and len(err) >= 1 and 400 <= int(err[0]) < 500
            for err in refused.values()
        )
    if isinstance(exc, smtplib.SMTPResponseException):
        code = getattr(exc, 'smtp_code', 0) or 0
        return 400 <= int(code) < 500
    if isinstance(exc, smtplib.SMTPException):
        return False
    return isinstance(exc, OSError)


def sanitize_header_text(value: str | None) -> str:
    """
    Strips CR/LF and collapses whitespace to prevent email header injection.
    """
    if not value:
        return ''
    cleaned = str(value).replace('\r', ' ').replace('\n', ' ')
    return ' '.join(cleaned.split()).strip()


def build_invitation_from_header(sender_name: str | None, brand_name: str | None = None) -> str:
    """
    Builds an RFC 5322-safe From header aligned with DEFAULT_FROM_EMAIL for SPF/DKIM.
    """
    raw_from = (getattr(settings, 'DEFAULT_FROM_EMAIL', '') or '').strip()
    _, from_addr = parseaddr(raw_from)
    if not from_addr:
        from_addr = raw_from

    safe_sender = sanitize_header_text(sender_name)
    safe_brand = sanitize_header_text(brand_name) or 'Coneshare'

    if safe_sender:
        display_name = f"{safe_sender} via {safe_brand}"
    else:
        display_name = safe_brand

    return formataddr((display_name, from_addr))


def get_archive_bcc_address() -> str:
    """
    Returns the normalized admin-configured archive BCC email address, or '' if disabled.
    """
    raw = get_dynamic_setting('EMAIL_ARCHIVE_BCC_ADDRESS')
    normalized = (str(raw) if raw is not None else '').strip().lower()
    if not normalized:
        return ''
    if any(ch in normalized for ch in ('\r', '\n', ',', ';')):
        return ''
    try:
        validate_email(normalized)
    except DjangoValidationError:
        return ''
    return normalized


def _daily_email_quota_cache_key(user_id: str) -> str:
    today = timezone.now().date().isoformat()
    return f"email_inv_quota:{user_id}:{today}"


def check_and_reserve_daily_email_quota(user_id: str, count: int) -> tuple[bool, int, int, str | None]:
    """
    Atomically checks and reserves `count` recipients against the user's daily quota.
    Returns (allowed, used_after_or_current, quota, reservation_key). `reservation_key`
    is None when no counter was incremented (unlimited quota or rejected).

    Note: Quota is intentionally reserved fail-closed at enqueue time (and rolled
    back only on broker enqueue failure). If an async worker later skips delivery
    because the link or sender was deactivated in flight, the reservation remains
    consumed; optional sender summary copies are not counted against this quota.
    """
    quota = int(get_dynamic_setting('EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA') or 0)
    if quota <= 0:
        return True, 0, 0, None

    key = _daily_email_quota_cache_key(user_id)
    cache.add(key, 0, timeout=DAILY_EMAIL_QUOTA_TTL_SECONDS)
    try:
        new_total = cache.incr(key, count)
    except ValueError:
        current = int(cache.get(key) or 0)
        if current + count > quota:
            return False, current, quota, None
        cache.set(key, current + count, timeout=DAILY_EMAIL_QUOTA_TTL_SECONDS)
        return True, current + count, quota, key

    if new_total > quota:
        try:
            cache.decr(key, count)
        except ValueError:
            pass
        return False, max(0, new_total - count), quota, None

    return True, new_total, quota, key


def rollback_daily_email_quota(reservation_key: str | None, count: int) -> None:
    """
    Rolls back the exact cache key reserved by `check_and_reserve_daily_email_quota`
    if task enqueueing fails. Never raises so callers can reliably return 503 even
    when the shared Redis cache/broker is unavailable.
    """
    if not reservation_key or count <= 0:
        return
    try:
        remaining = cache.decr(reservation_key, count)
        if remaining < 0:
            cache.set(reservation_key, 0, timeout=DAILY_EMAIL_QUOTA_TTL_SECONDS)
    except ValueError:
        pass
    except Exception as exc:
        logger.warning("Failed to roll back daily email quota key %s: %s", reservation_key, exc)


def get_organization_branding_context(organization) -> dict:
    """
    Returns safe branding fields for email templates.
    """
    if not organization:
        return {
            'brand_name': 'Coneshare',
            'brand_logo_url': None,
            'brand_website_url': None,
        }

    brand_logo_url = None
    if organization.brand_logo and hasattr(organization.brand_logo, 'url'):
        brand_logo_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', organization.brand_logo.url.lstrip('/'))

    return {
        'brand_name': (organization.brand_name or '').strip() or organization.name or 'Coneshare',
        'brand_logo_url': brand_logo_url,
        'brand_website_url': organization.brand_website_url or None,
    }


class _EnvelopeOverrideEmail(EmailMultiAlternatives):
    """
    EmailMultiAlternatives subclass whose SMTP envelope recipients (`recipients()`)
    are decoupled from the MIME To/Cc headers. Used to deliver a separate archive
    copy to `EMAIL_ARCHIVE_BCC_ADDRESS` while preserving the original `To:` header
    for mail-client Sent folders and Sieve rules.
    """

    def __init__(self, *args, envelope_to: list[str], **kwargs):
        self._envelope_to = list(envelope_to)
        super().__init__(*args, **kwargs)

    def recipients(self) -> list[str]:
        return list(self._envelope_to)


def send_multialternative_email(
    *,
    subject: str,
    text_body: str,
    html_body: str,
    from_email: str,
    to: list[str],
    bcc: list[str] | None = None,
    reply_to: list[str] | None = None,
    headers: dict[str, str] | None = None,
) -> None:
    """
    Sends a multipart text + HTML email with full support for BCC, Reply-To, and custom headers.
    """
    msg = EmailMultiAlternatives(
        subject=sanitize_header_text(subject),
        body=text_body,
        from_email=from_email,
        to=to,
        bcc=bcc or None,
        reply_to=reply_to or None,
        headers=headers or None,
    )
    msg.attach_alternative(html_body, 'text/html')
    msg.send(fail_silently=False)


def send_archive_copy_email(
    *,
    archive_address: str,
    subject: str,
    text_body: str,
    html_body: str,
    from_email: str,
    original_recipient: str,
    reply_to: list[str] | None = None,
    headers: dict[str, str] | None = None,
) -> None:
    """
    Delivers an exact archive copy solely to `archive_address` in the SMTP envelope
    while preserving `original_recipient` in the MIME `To:` header.
    """
    msg = _EnvelopeOverrideEmail(
        subject=sanitize_header_text(subject),
        body=text_body,
        from_email=from_email,
        to=[original_recipient],
        reply_to=reply_to or None,
        headers=headers or None,
        envelope_to=[archive_address],
    )
    msg.attach_alternative(html_body, 'text/html')
    msg.send(fail_silently=False)


class SendInvitationEmailSerializer(serializers.Serializer):
    """
    Shared serializer for ShareLink and FileRequest direct email invitations.
    """
    recipients = serializers.ListField(
        child=serializers.CharField(max_length=320),
        allow_empty=False,
    )
    subject = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=200,
        default='',
    )
    message = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=2000,
        default='',
    )
    language = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=20,
        default='',
    )
    send_copy_to_sender = serializers.BooleanField(
        required=False,
        default=False,
    )

    def validate_recipients(self, values):
        max_recipients = int(get_dynamic_setting('MAX_EMAIL_INVITATION_RECIPIENTS') or 20)
        normalized: list[str] = []
        seen: set[str] = set()
        invalid: list[str] = []

        for raw in values:
            candidate = (raw or '').strip().lower()
            if not candidate:
                continue
            if any(ch in candidate for ch in ('\r', '\n', ',', ';')):
                invalid.append(raw)
                continue
            try:
                validate_email(candidate)
            except DjangoValidationError:
                invalid.append(raw)
                continue
            if candidate not in seen:
                seen.add(candidate)
                normalized.append(candidate)

        if invalid:
            raise serializers.ValidationError(
                _("Invalid email address(es): %(emails)s") % {'emails': ', '.join(invalid)}
            )
        if not normalized:
            raise serializers.ValidationError(_("At least one valid recipient email is required."))
        if len(normalized) > max_recipients:
            raise serializers.ValidationError(
                _("You can send to at most %(max)d recipients at a time.") % {'max': max_recipients}
            )
        return normalized

    def validate_subject(self, value):
        if value and ('\r' in value or '\n' in value):
            raise serializers.ValidationError(_("Subject cannot contain newline characters."))
        return (value or '').strip()

    def validate_message(self, value):
        return (value or '').strip()

    def validate_language(self, value):
        cleaned = (value or '').strip().lower()
        if not cleaned:
            return ''
        supported = {code.lower() for code, _name in settings.LANGUAGES}
        if cleaned not in supported:
            raise serializers.ValidationError(_("Unsupported email language."))
        return cleaned
