import logging
import requests
import tempfile
from urllib.parse import urljoin
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from celery import shared_task
from django.conf import settings
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext as _, override as translation_override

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
from documents.fileserver import fileserver_client
from cloudfiles.providers import get_cloud_provider
from .models import FileRequest, UploadExportJob, SecurityThreatEvent

logger = logging.getLogger('tasks')


def _evaluate_organization_export_policies(job) -> bool:
    """
    Evaluates whether the export is permitted under the organization's policies.
    For now, returns True (all connected providers allowed).
    """
    return True


@shared_task
def export_upload_to_cloud_task(job_id):
    """
    Asynchronously exports an uploaded file request to a connected cloud provider.
    """
    try:
        with transaction.atomic():
            job = UploadExportJob.objects.select_for_update().select_related(
                'uploaded_file__document',
                'uploaded_file__file_request__folder',
                'connection'
            ).get(id=job_id)

            if job.status not in (UploadExportJob.Status.QUEUED, UploadExportJob.Status.FAILED):
                logger.info(f"Export job {job_id} already processed or in progress. Status: {job.status}")
                return

            uploaded_file = job.uploaded_file
            doc = uploaded_file.document

            # 1. Security Check (Malware Scan Guard)
            # If the document is still processing/uploading, or in error status
            if doc.status != 'ready':
                job.status = UploadExportJob.Status.BLOCKED_SCAN
                job.error_message = f"Document status is '{doc.status}'. Security check not satisfied."
                job.save(update_fields=['status', 'error_message'])
                return

            # Check for active unresolved SecurityThreatEvents for this document's storage key(s)
            doc_storage_keys = set()
            if getattr(doc, 'storage_key', None):
                doc_storage_keys.add(doc.storage_key)
            if getattr(doc, 'original_storage_key', None):
                doc_storage_keys.add(doc.original_storage_key)
            for key in doc.versions.values_list('storage_key', flat=True):
                if key:
                    doc_storage_keys.add(key)
            for key in doc.versions.values_list('original_storage_key', flat=True):
                if key:
                    doc_storage_keys.add(key)

            unresolved_threats = False
            if doc_storage_keys:
                unresolved_threats = SecurityThreatEvent.objects.filter(
                    file_request=uploaded_file.file_request,
                    storage_key__in=doc_storage_keys,
                ).exclude(status=SecurityThreatEvent.Status.RESOLVED).exists()

            if unresolved_threats:
                job.status = UploadExportJob.Status.BLOCKED_SCAN
                job.error_message = "Export blocked due to an unresolved security threat event on this file."
                job.save(update_fields=['status', 'error_message'])
                return

            # 2. Policy Check
            if not _evaluate_organization_export_policies(job):
                job.status = UploadExportJob.Status.BLOCKED_POLICY
                job.error_message = "Export blocked by organizational policies."
                job.save(update_fields=['status', 'error_message'])
                return

            job.status = UploadExportJob.Status.EXPORTING
            job.save(update_fields=['status'])

        # Outside transaction: Perform HTTP download and upload.
        # Get primary version to fetch storage key
        primary_version = doc.versions.filter(is_primary=True).first()
        storage_key = primary_version.original_storage_key if primary_version else getattr(doc, 'storage_key', None)
        if not storage_key:
            raise ValueError("No storage key found for document version.")

        download_url = fileserver_client.generate_download_url(storage_key, is_internal=True)
        
        # Download the file to a spooled temporary file
        with tempfile.SpooledTemporaryFile(max_size=10 * 1024 * 1024) as temp_file: # 10MB threshold
            with requests.get(download_url, stream=True, timeout=30) as r:
                r.raise_for_status()
                for chunk in r.iter_content(chunk_size=8192):
                    temp_file.write(chunk)
            temp_file.seek(0)

            # Get cloud provider and upload
            provider = get_cloud_provider(job.connection.provider, connection=job.connection)
            remote_file_id = provider.upload_file(
                file_obj=temp_file,
                file_name=doc.name,
                folder_id=job.destination_folder_id
            )

        # Save success state
        job.status = UploadExportJob.Status.EXPORTED
        job.provider_file_id = remote_file_id
        job.error_message = ''
        job.save(update_fields=['status', 'provider_file_id', 'error_message', 'updated_at'])

    except UploadExportJob.DoesNotExist:
        logger.error(f"UploadExportJob {job_id} not found.")
    except Exception as e:
        logger.exception(f"Error during export job {job_id}: {e}")
        try:
            job = UploadExportJob.objects.get(id=job_id)
            job.status = UploadExportJob.Status.FAILED
            job.error_message = str(e)
            job.save(update_fields=['status', 'error_message', 'updated_at'])
        except Exception as inner_e:
            logger.exception(f"Failed to record failure for job {job_id}: {inner_e}")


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


def _format_max_file_size(max_bytes: int | None) -> str | None:
    if not max_bytes or max_bytes <= 0:
        return None
    if max_bytes >= 1024 * 1024:
        mb = max_bytes / (1024 * 1024)
        return f"{mb:.0f} MB" if mb.is_integer() else f"{mb:.1f} MB"
    if max_bytes >= 1024:
        kb = max_bytes / 1024
        return f"{kb:.0f} KB" if kb.is_integer() else f"{kb:.1f} KB"
    return f"{max_bytes} B"


def _is_file_request_valid_for_invitation(file_request: FileRequest) -> tuple[bool, str]:
    if not file_request.is_active:
        return False, 'inactive'
    if file_request.expires_at and file_request.expires_at <= timezone.now():
        return False, 'expired'
    if not file_request.folder or file_request.folder.deleted_at is not None:
        return False, 'folder_deleted'
    return True, ''


@shared_task
def dispatch_file_request_invitation_emails_task(
    file_request_id: str,
    sender_id: str,
    recipients: list[str],
    subject: str = '',
    message: str = '',
    language: str = 'en',
    send_copy_to_sender: bool = False,
):
    """
    Coordinator task that fans out individual per-recipient FileRequest invitation
    delivery tasks plus an optional single sender summary copy task.
    """
    sender = User.objects.filter(id=sender_id, is_active=True).only('id', 'email').first()
    if not sender or not sender.email:
        logger.info("Skipping file request invitation dispatch for %s: sender %s inactive.", file_request_id, sender_id)
        return

    for recipient_email in recipients:
        send_file_request_invitation_email_task.delay(
            file_request_id=file_request_id,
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
            send_file_request_invitation_copy_email_task.delay(
                file_request_id=file_request_id,
                sender_id=sender_id,
                recipients=recipients,
                subject=subject,
                message=message,
                language=language,
            )


@shared_task(bind=True, max_retries=3)
def send_file_request_invitation_email_task(
    self,
    file_request_id: str,
    sender_id: str,
    recipient_email: str,
    subject: str = '',
    message: str = '',
    language: str = 'en',
):
    """
    Sends a single File Request invitation email to one recipient with send-time
    re-validation, optional admin Archive BCC, and transient-only SMTP retries.
    """
    file_request = FileRequest.objects.select_related(
        'folder__organization',
        'created_by__organization',
    ).filter(id=file_request_id).first()
    if not file_request:
        logger.info("Skipping file request invitation email: FileRequest %s no longer exists.", file_request_id)
        return

    sender = User.objects.select_related('organization').filter(id=sender_id, is_active=True).first()
    if not sender or not sender.email:
        logger.info("Skipping file request invitation email for %s: sender %s inactive.", file_request_id, sender_id)
        return

    is_valid, reason = _is_file_request_valid_for_invitation(file_request)
    if not is_valid:
        logger.info(
            "Skipping file request invitation email for %s to %s: state changed (%s).",
            file_request_id,
            recipient_email,
            reason,
        )
        return

    target_lang = resolve_email_language(user_lang=language or getattr(sender, 'language', None))
    request_name = (file_request.name or '').strip() or file_request.folder.name
    sender_display_name = (sender.name or '').strip() or sender.email
    upload_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"upload/{file_request.slug}")
    org = getattr(file_request.folder, 'organization', None) or sender.organization
    branding = get_organization_branding_context(org)

    allowed_types = file_request.allowed_file_types or []
    allowed_types_display = ', '.join(str(ext) for ext in allowed_types if ext) or None

    with translation_override(target_lang):
        resolved_subject = (subject or '').strip() or _("%(sender)s requested files: '%(name)s'") % {
            'sender': sender_display_name,
            'name': request_name,
        }
        context = {
            **branding,
            'sender_display_name': sender_display_name,
            'request_name': request_name,
            'personal_message': message,
            'upload_url': upload_url,
            'expires_at_display': _format_expiry_display(file_request.expires_at),
            'allowed_file_types_display': allowed_types_display,
            'max_file_size_display': _format_max_file_size(file_request.max_file_size),
        }
        text_content = render_to_string('filerequests/file_request_invitation_email.txt', context)
        html_content = render_to_string('filerequests/file_request_invitation_email.html', context)

    from_header = build_invitation_from_header(sender_display_name, branding['brand_name'])
    headers = {
        'X-Coneshare-Mail-Type': 'file_request',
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
                "Transient error sending file request invitation email for %s to %s (retry %s/%s): %s",
                file_request_id,
                recipient_email,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.error(
            "Permanent or exhausted failure sending file request invitation email for %s to %s: %s",
            file_request_id,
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
                "Failed to enqueue archive copy for FileRequest %s to %s: %s",
                file_request_id,
                archive_bcc,
                exc,
            )


@shared_task(bind=True, max_retries=3)
def send_file_request_invitation_copy_email_task(
    self,
    file_request_id: str,
    sender_id: str,
    recipients: list[str],
    subject: str = '',
    message: str = '',
    language: str = 'en',
):
    """
    Sends a single summary copy of an outgoing File Request invitation to the sender.
    Never attaches the admin Archive BCC.
    """
    file_request = FileRequest.objects.select_related(
        'folder__organization',
        'created_by__organization',
    ).filter(id=file_request_id).first()
    if not file_request:
        return

    sender = User.objects.select_related('organization').filter(id=sender_id, is_active=True).first()
    if not sender or not sender.email:
        return

    is_valid, reason = _is_file_request_valid_for_invitation(file_request)
    if not is_valid:
        logger.info("Skipping file request invitation sender copy for %s: state changed (%s).", file_request_id, reason)
        return

    target_lang = resolve_email_language(user_lang=language or getattr(sender, 'language', None))
    request_name = (file_request.name or '').strip() or file_request.folder.name
    sender_display_name = (sender.name or '').strip() or sender.email
    upload_url = urljoin(settings.SITE_DOMAIN.rstrip('/') + '/', f"upload/{file_request.slug}")
    org = getattr(file_request.folder, 'organization', None) or sender.organization
    branding = get_organization_branding_context(org)

    with translation_override(target_lang):
        base_subject = (subject or '').strip() or _("%(sender)s requested files: '%(name)s'") % {
            'sender': sender_display_name,
            'name': request_name,
        }
        copy_subject = _("[Copy] %(subject)s") % {'subject': base_subject}
        context = {
            **branding,
            'request_name': request_name,
            'upload_url': upload_url,
            'expires_at_display': _format_expiry_display(file_request.expires_at),
            'recipients': recipients,
            'personal_message': message,
        }
        text_content = render_to_string('filerequests/file_request_invitation_copy_email.txt', context)
        html_content = render_to_string('filerequests/file_request_invitation_copy_email.html', context)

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
                "Transient error sending file request invitation copy to %s (retry %s/%s): %s",
                sender.email,
                self.request.retries + 1,
                self.max_retries,
                exc,
            )
            raise self.retry(exc=exc, countdown=countdown)
        logger.error("Failed sending file request invitation copy to %s: %s", sender.email, exc)
