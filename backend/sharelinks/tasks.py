import logging
import smtplib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from urllib.parse import urljoin

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _, override as translation_override
from celery import shared_task

from core.email_utils import (
    build_invitation_from_header,
    get_archive_bcc_address,
    get_organization_branding_context,
    is_transient_smtp_error,
    send_multialternative_email,
)
from core.i18n_utils import resolve_email_language
from core.models import User
from core.tasks import send_invitation_archive_copy_email_task
from .audience import email_matches
from .models import ExternalSignatureSubmission, ShareLink, ViewSession
from .services import is_pdf_document_version, resolve_notification_recipient

logger = logging.getLogger('tasks')

TRANSIENT_EMAIL_EXCEPTIONS = (smtplib.SMTPException, OSError)


def _matches_expected_timestamp(actual_dt, expected_iso: str | None) -> bool:
    if not expected_iso:
        return True
    if actual_dt is None:
        return False
    expected_dt = parse_datetime(expected_iso)
    if expected_dt is None:
        return False
    return actual_dt == expected_dt


@shared_task
def send_view_notification_email_task(view_session_id: str):
    """
    Sends an email notification to the share link owner (or fallback dataroom owner)
    about a new view session.
    """
    try:
        view_session = ViewSession.objects.select_related(
            'share_link__created_by',
            'share_link__document',
            'share_link__dataroom__created_by',
        ).get(id=view_session_id)
    except ViewSession.DoesNotExist:
        logger.warning(f"ViewSession with id {view_session_id} not found for email notification.")
        return

    share_link = view_session.share_link

    # Re-check if notifications are still enabled to prevent race conditions.
    if not share_link.receive_email_notification:
        logger.info(f"Email notification for ShareLink {share_link.id} is disabled. Aborting send.")
        return

    owner = resolve_notification_recipient(share_link)
    
    if not owner or not owner.email:
        logger.info(f"Share link {share_link.id} has no valid active recipient email for notification.")
        return

    if share_link.document:
        target_name = share_link.document.name
    elif share_link.dataroom:
        target_name = share_link.dataroom.name
    else:
        logger.error(f"Invalid share link: {share_link}")
        return

    owner_lang = getattr(owner, 'language', 'en') or 'en'

    with translation_override(owner_lang):
        viewer_email = view_session.viewer_email or _("Anonymous")
        location = (
            f"{view_session.city}, {view_session.country}"
            if view_session.city and view_session.country
            else _("Unknown Location")
        )
        context = {
            'owner_name': owner.name or '',
            'target_name': target_name,
            'viewer_email': viewer_email,
            'viewed_at': view_session.viewed_at,
            'ip_address': view_session.ip_address,
            'location': location,
        }
        subject = _("Your shared item '%(target_name)s' was viewed") % {'target_name': target_name}
        text_content = render_to_string('sharelinks/view_notification_email.txt', context)
        html_content = render_to_string('sharelinks/view_notification_email.html', context)

    try:
        send_mail(
            subject=subject,
            message=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[owner.email],
            fail_silently=False,
            html_message=html_content
        )
        logger.info(f"Sent view notification email to {owner.email} for ViewSession {view_session_id}.")
    except Exception as e:
        logger.error(f"Failed to send view notification email for ViewSession {view_session_id}: {e}")


@shared_task(
    autoretry_for=TRANSIENT_EMAIL_EXCEPTIONS,
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def send_external_signature_submitted_email_task(
    submission_id: str,
    expected_submitted_at: str | None = None,
):
    """
    Notifies the share link owner (or document owner fallback) when a recipient
    uploads a signed PDF for external signing.
    """
    try:
        submission = ExternalSignatureSubmission.objects.select_related(
            'share_link__created_by',
            'share_link__dataroom__created_by',
            'document__created_by',
        ).get(id=submission_id)
    except ExternalSignatureSubmission.DoesNotExist:
        logger.warning("ExternalSignatureSubmission %s not found for submitted email.", submission_id)
        return

    if (
        submission.status != ExternalSignatureSubmission.Status.SUBMITTED
        or not _matches_expected_timestamp(submission.submitted_at, expected_submitted_at)
    ):
        logger.info("Skipping stale submitted email for ExternalSignatureSubmission %s.", submission_id)
        return

    owner = (
        resolve_notification_recipient(submission.share_link)
        if submission.share_link
        else submission.document.created_by
    )
    if not owner or not owner.is_active or not owner.email:
        logger.info("No active recipient email for ExternalSignatureSubmission %s.", submission_id)
        return

    owner_lang = getattr(owner, 'language', 'en') or 'en'
    doc_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"documents/{submission.document_id}?tab=signatures")

    with translation_override(owner_lang):
        context = {
            'owner_name': owner.name or '',
            'document_name': submission.document.name,
            'source_version_number': submission.source_version_number,
            'signer_email': submission.signer_email,
            'file_name': submission.file_name,
            'document_url': doc_url,
        }
        subject = _("Signed PDF submitted for '%(document_name)s' (v%(version)s)") % {
            'document_name': submission.document.name,
            'version': submission.source_version_number,
        }
        text_content = render_to_string('sharelinks/external_signature_submitted_email.txt', context)
        html_content = render_to_string('sharelinks/external_signature_submitted_email.html', context)

    try:
        send_mail(
            subject=subject,
            message=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[owner.email],
            fail_silently=False,
            html_message=html_content,
        )
    except TRANSIENT_EMAIL_EXCEPTIONS as e:
        logger.warning("Transient error sending external signature submitted email for %s: %s", submission_id, e)
        raise
    except Exception as e:
        logger.error("Failed to send external signature submitted email for %s: %s", submission_id, e)


@shared_task(
    autoretry_for=TRANSIENT_EMAIL_EXCEPTIONS,
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def send_external_signature_accepted_email_task(
    submission_id: str,
    expected_reviewed_at: str | None = None,
):
    """
    Notifies the signer that their submitted signed PDF has been accepted.
    """
    try:
        submission = ExternalSignatureSubmission.objects.select_related(
            'share_link__created_by',
            'document__created_by',
            'organization',
        ).get(id=submission_id)
    except ExternalSignatureSubmission.DoesNotExist:
        logger.warning("ExternalSignatureSubmission %s not found for accepted email.", submission_id)
        return

    if (
        submission.status != ExternalSignatureSubmission.Status.ACCEPTED
        or not _matches_expected_timestamp(submission.reviewed_at, expected_reviewed_at)
    ):
        logger.info("Skipping stale accepted email for ExternalSignatureSubmission %s.", submission_id)
        return

    if not submission.signer_email:
        return

    owner = (
        submission.share_link.created_by if submission.share_link else None
    ) or submission.document.created_by
    target_lang = resolve_email_language(user_lang=getattr(owner, 'language', None))

    with translation_override(target_lang):
        context = {
            'document_name': submission.document.name,
            'source_version_number': submission.source_version_number,
            'file_name': submission.file_name,
            'signer_email': submission.signer_email,
        }
        subject = _("Your signed copy of '%(document_name)s' has been accepted") % {
            'document_name': submission.document.name,
        }
        text_content = render_to_string('sharelinks/external_signature_accepted_email.txt', context)
        html_content = render_to_string('sharelinks/external_signature_accepted_email.html', context)

    try:
        send_mail(
            subject=subject,
            message=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[submission.signer_email],
            fail_silently=False,
            html_message=html_content,
        )
    except TRANSIENT_EMAIL_EXCEPTIONS as e:
        logger.warning("Transient error sending external signature accepted email for %s: %s", submission_id, e)
        raise
    except Exception as e:
        logger.error("Failed to send external signature accepted email for %s: %s", submission_id, e)


@shared_task(
    autoretry_for=TRANSIENT_EMAIL_EXCEPTIONS,
    retry_backoff=True,
    retry_backoff_max=300,
    max_retries=3,
)
def send_external_signature_correction_email_task(
    submission_id: str,
    expected_reviewed_at: str | None = None,
):
    """
    Notifies the signer that a correction has been requested on their signed PDF
    and provides the share link URL to re-upload.
    """
    try:
        submission = ExternalSignatureSubmission.objects.select_related(
            'share_link__created_by',
            'document__created_by',
        ).get(id=submission_id)
    except ExternalSignatureSubmission.DoesNotExist:
        logger.warning("ExternalSignatureSubmission %s not found for correction email.", submission_id)
        return

    if (
        submission.status != ExternalSignatureSubmission.Status.CORRECTION_REQUESTED
        or not _matches_expected_timestamp(submission.reviewed_at, expected_reviewed_at)
    ):
        logger.info("Skipping stale correction email for ExternalSignatureSubmission %s.", submission_id)
        return

    if not submission.signer_email:
        return

    share_url = (
        urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"view/{submission.share_link.slug}")
        if submission.share_link
        else ''
    )

    owner = (
        submission.share_link.created_by if submission.share_link else None
    ) or submission.document.created_by
    target_lang = resolve_email_language(user_lang=getattr(owner, 'language', None))

    with translation_override(target_lang):
        context = {
            'document_name': submission.document.name,
            'source_version_number': submission.source_version_number,
            'review_note': submission.review_note,
            'share_url': share_url,
        }
        subject = _("Correction requested for your signed copy of '%(document_name)s'") % {
            'document_name': submission.document.name,
        }
        text_content = render_to_string('sharelinks/external_signature_correction_email.txt', context)
        html_content = render_to_string('sharelinks/external_signature_correction_email.html', context)

    try:
        send_mail(
            subject=subject,
            message=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[submission.signer_email],
            fail_silently=False,
            html_message=html_content,
        )
    except TRANSIENT_EMAIL_EXCEPTIONS as e:
        logger.warning("Transient error sending external signature correction email for %s: %s", submission_id, e)
        raise
    except Exception as e:
        logger.error("Failed to send external signature correction email for %s: %s", submission_id, e)


def _format_expiry_display(expires_at) -> str | None:
    if not expires_at:
        return None
    tz_name = getattr(settings, 'DISPLAY_TIME_ZONE', 'UTC') or 'UTC'
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz = ZoneInfo('UTC')
    local_dt = expires_at.astimezone(tz)
    return local_dt.strftime('%Y-%m-%d %H:%M %Z')


def _get_share_link_mail_type(share_link: ShareLink) -> str:
    if share_link.enable_external_signing:
        return 'external_signing'
    if share_link.dataroom_id:
        return 'dataroom_share'
    return 'document_share'


def _get_share_link_target_name(share_link: ShareLink) -> str:
    if share_link.document:
        return share_link.document.name
    if share_link.dataroom:
        return share_link.dataroom.name
    return share_link.name or share_link.slug


def _is_share_link_valid_for_invitation(share_link: ShareLink, recipient_email: str | None = None) -> tuple[bool, str]:
    if not share_link.is_active:
        return False, 'inactive'
    if share_link.expires_at and share_link.expires_at <= timezone.now():
        return False, 'expired'
    if share_link.document_id:
        if not share_link.document or share_link.document.deleted_at is not None:
            return False, 'document_deleted'
        if share_link.enable_external_signing:
            primary_version = share_link.document.versions.filter(is_primary=True).first()
            if not is_pdf_document_version(primary_version, share_link.document):
                return False, 'external_signing_ineligible'
    elif share_link.dataroom_id:
        if not share_link.dataroom:
            return False, 'dataroom_missing'
    else:
        return False, 'missing_target'

    if recipient_email and share_link.audience_mode == ShareLink.AUDIENCE_ALLOWLIST:
        if not email_matches(recipient_email, share_link.audience_emails):
            return False, 'not_in_allowlist'

    return True, ''


def _default_share_link_subject(share_link: ShareLink, sender_display_name: str, target_name: str) -> str:
    mail_type = _get_share_link_mail_type(share_link)
    if mail_type == 'external_signing':
        return _("Signature requested: '%(name)s'") % {'name': target_name}
    if mail_type == 'dataroom_share':
        return _("%(sender)s shared dataroom '%(name)s' with you") % {
            'sender': sender_display_name,
            'name': target_name,
        }
    return _("%(sender)s shared '%(name)s' with you") % {
        'sender': sender_display_name,
        'name': target_name,
    }


@shared_task
def dispatch_share_link_invitation_emails_task(
    share_link_id: str,
    sender_id: str,
    recipients: list[str],
    subject: str = '',
    message: str = '',
    language: str = 'en',
    send_copy_to_sender: bool = False,
):
    """
    Coordinator task that fans out individual per-recipient delivery tasks and
    an optional single sender summary copy task for retry isolation.
    """
    sender = User.objects.filter(id=sender_id, is_active=True).only('id', 'email').first()
    if not sender or not sender.email:
        logger.info("Skipping share link invitation dispatch for %s: sender %s inactive or missing.", share_link_id, sender_id)
        return

    for recipient_email in recipients:
        send_share_link_invitation_email_task.delay(
            share_link_id=share_link_id,
            sender_id=sender_id,
            recipient_email=recipient_email,
            subject=subject,
            message=message,
            language=language,
        )

    if send_copy_to_sender:
        sender_email_lower = sender.email.strip().lower()
        only_self = len(recipients) == 1 and recipients[0].strip().lower() == sender_email_lower
        if not only_self:
            send_share_link_invitation_copy_email_task.delay(
                share_link_id=share_link_id,
                sender_id=sender_id,
                recipients=recipients,
                subject=subject,
                message=message,
                language=language,
            )


@shared_task(bind=True, max_retries=3)
def send_share_link_invitation_email_task(
    self,
    share_link_id: str,
    sender_id: str,
    recipient_email: str,
    subject: str = '',
    message: str = '',
    language: str = 'en',
):
    """
    Sends a single Share Link invitation email to one recipient with send-time
    re-validation, optional admin Archive BCC, and transient-only SMTP retries.
    """
    share_link = ShareLink.objects.select_related(
        'document__organization',
        'dataroom__organization',
    ).filter(id=share_link_id).first()
    if not share_link:
        logger.info("Skipping share link invitation email: ShareLink %s no longer exists.", share_link_id)
        return

    sender = User.objects.select_related('organization').filter(id=sender_id, is_active=True).first()
    if not sender or not sender.email:
        logger.info("Skipping share link invitation email for %s: sender %s inactive.", share_link_id, sender_id)
        return

    is_valid, reason = _is_share_link_valid_for_invitation(share_link, recipient_email=recipient_email)
    if not is_valid:
        logger.info(
            "Skipping share link invitation email for ShareLink %s to %s: state changed (%s).",
            share_link_id,
            recipient_email,
            reason,
        )
        return

    target_lang = resolve_email_language(user_lang=language or getattr(sender, 'language', None))
    mail_type = _get_share_link_mail_type(share_link)
    target_name = _get_share_link_target_name(share_link)
    sender_display_name = (sender.name or '').strip() or sender.email
    share_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"view/{share_link.slug}")
    branding = get_organization_branding_context(share_link.organization or sender.organization)

    with translation_override(target_lang):
        resolved_subject = (subject or '').strip() or _default_share_link_subject(
            share_link, sender_display_name, target_name
        )
        context = {
            **branding,
            'mail_type': mail_type,
            'sender_display_name': sender_display_name,
            'target_name': target_name,
            'personal_message': message,
            'share_url': share_url,
            'expires_at_display': _format_expiry_display(share_link.expires_at),
            'requires_password': bool(share_link.password),
            'requires_email_verification': bool(share_link.requires_email_verification),
            'require_nda': bool(share_link.require_nda),
        }
        text_content = render_to_string('sharelinks/share_link_invitation_email.txt', context)
        html_content = render_to_string('sharelinks/share_link_invitation_email.html', context)

    from_header = build_invitation_from_header(sender_display_name, branding['brand_name'])
    headers = {
        'X-Coneshare-Mail-Type': mail_type,
        'X-Coneshare-Sender': sender.email,
    }

    # Send to the intended recipient in a single-recipient SMTP envelope so
    # partial refusal (e.g. 450 greylisting) is never masked by archive acceptance.
    try:
        send_multialternative_email(
            subject=resolved_subject,
            text_body=text_content,
            html_body=html_content,
            from_email=from_header,
            to=[recipient_email],
            bcc=None,
            reply_to=[sender.email],
            headers=headers,
        )
    except Exception as exc:
        if is_transient_smtp_error(exc) and self.request.retries < self.max_retries:
            countdown = min(300, 15 * (2 ** self.request.retries))
            logger.warning(
                "Transient error sending share link invitation email for %s to %s (retry %s/%s): %s",
                share_link_id,
                recipient_email,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.error(
            "Permanent or exhausted failure sending share link invitation email for %s to %s: %s",
            share_link_id,
            recipient_email,
            exc,
        )
        return

    archive_bcc = get_archive_bcc_address()
    if archive_bcc and archive_bcc.lower() != recipient_email.strip().lower():
        try:
            send_invitation_archive_copy_email_task.delay(
                archive_address=archive_bcc,
                subject=resolved_subject,
                text_body=text_content,
                html_body=html_content,
                from_email=from_header,
                original_recipient=recipient_email,
                reply_to=[sender.email],
                headers=headers,
            )
        except Exception as exc:
            logger.error(
                "Failed to enqueue archive copy for ShareLink %s to %s: %s",
                share_link_id,
                archive_bcc,
                exc,
            )


@shared_task(bind=True, max_retries=3)
def send_share_link_invitation_copy_email_task(
    self,
    share_link_id: str,
    sender_id: str,
    recipients: list[str],
    subject: str = '',
    message: str = '',
    language: str = 'en',
):
    """
    Sends a single summary copy of an outgoing Share Link invitation to the sender.
    Never attaches the admin Archive BCC.
    """
    share_link = ShareLink.objects.select_related(
        'document__organization',
        'dataroom__organization',
    ).filter(id=share_link_id).first()
    if not share_link:
        return

    sender = User.objects.select_related('organization').filter(id=sender_id, is_active=True).first()
    if not sender or not sender.email:
        return

    is_valid, reason = _is_share_link_valid_for_invitation(share_link)
    if not is_valid:
        logger.info("Skipping share link invitation sender copy for %s: state changed (%s).", share_link_id, reason)
        return

    target_lang = resolve_email_language(user_lang=language or getattr(sender, 'language', None))
    target_name = _get_share_link_target_name(share_link)
    sender_display_name = (sender.name or '').strip() or sender.email
    share_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"view/{share_link.slug}")
    branding = get_organization_branding_context(share_link.organization or sender.organization)

    with translation_override(target_lang):
        base_subject = (subject or '').strip() or _default_share_link_subject(
            share_link, sender_display_name, target_name
        )
        copy_subject = _("[Copy] %(subject)s") % {'subject': base_subject}
        context = {
            **branding,
            'target_name': target_name,
            'share_url': share_url,
            'expires_at_display': _format_expiry_display(share_link.expires_at),
            'recipients': recipients,
            'personal_message': message,
        }
        text_content = render_to_string('sharelinks/share_link_invitation_copy_email.txt', context)
        html_content = render_to_string('sharelinks/share_link_invitation_copy_email.html', context)

    from_header = build_invitation_from_header(None, branding['brand_name'])

    try:
        send_multialternative_email(
            subject=copy_subject,
            text_body=text_content,
            html_body=html_content,
            from_email=from_header,
            to=[sender.email],
            bcc=None,
            reply_to=None,
            headers=None,
        )
    except Exception as exc:
        if is_transient_smtp_error(exc) and self.request.retries < self.max_retries:
            countdown = min(300, 15 * (2 ** self.request.retries))
            logger.warning(
                "Transient error sending share link invitation copy to %s (retry %s/%s): %s",
                sender.email,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.error("Failed sending share link invitation copy to %s: %s", sender.email, exc)
