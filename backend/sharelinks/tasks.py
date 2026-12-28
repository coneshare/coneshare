import logging
import smtplib

from urllib.parse import urljoin

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext as _, override as translation_override
from celery import shared_task

from core.i18n_utils import resolve_email_language
from .models import ExternalSignatureSubmission, ViewSession
from .services import resolve_notification_recipient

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
