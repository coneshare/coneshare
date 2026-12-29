import logging

from celery import shared_task
from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils import translation
from django.utils.translation import gettext as _

from core.email_utils import is_transient_smtp_error, send_archive_copy_email

logger = logging.getLogger('tasks')


@shared_task
def send_signup_verification_email_task(email: str, verify_url: str, language: str = 'en'):
    with translation.override(language):
        context = {
            'verify_url': verify_url,
            'site_domain': settings.SITE_DOMAIN,
        }
        text_content = render_to_string('core/signup_verification_email.txt', context)
        html_content = render_to_string('core/signup_verification_email.html', context)

        send_mail(
            subject=_('Verify your Coneshare account'),
            message=text_content,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[email],
            html_message=html_content,
        )


@shared_task(bind=True, max_retries=3)
def send_invitation_archive_copy_email_task(
    self,
    *,
    archive_address: str,
    subject: str,
    text_body: str,
    html_body: str,
    from_email: str,
    original_recipient: str,
    reply_to: list[str] | None = None,
    headers: dict[str, str] | None = None,
):
    """
    Delivers an isolated archive copy of an already-accepted invitation email to
    the admin-configured archive address. Isolated in its own task so archive
    delivery failures never trigger retries of the recipient's message.
    """
    try:
        send_archive_copy_email(
            archive_address=archive_address,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            from_email=from_email,
            original_recipient=original_recipient,
            reply_to=reply_to,
            headers=headers,
        )
    except Exception as exc:
        if is_transient_smtp_error(exc) and self.request.retries < self.max_retries:
            countdown = min(300, 15 * (2 ** self.request.retries))
            logger.warning(
                "Transient error sending archive copy to %s for %s (retry %s/%s): %s",
                archive_address,
                original_recipient,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.error(
            "Permanent or exhausted failure sending archive copy to %s for %s: %s",
            archive_address,
            original_recipient,
            exc,
        )
