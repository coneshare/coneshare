from datetime import timedelta
import hashlib
import logging
import tempfile

from celery import shared_task
from django.db import transaction
from django.utils import timezone
import requests
from rest_framework.exceptions import APIException

from documents.fileserver import fileserver_client
from documents.models import Document, DocumentVersion
from filerequests.models import SecurityThreatEvent
from sharelinks.models import ExternalSignatureSubmission
from .client import (
    PaperlessClient,
    PaperlessError,
    PaperlessPermanentError,
    PaperlessTransientError,
    sanitize_error_message,
)
from .models import PaperlessArchiveJob, PaperlessConnection

logger = logging.getLogger('tasks')

STALE_IN_FLIGHT_MINUTES = 15
UPLOAD_RETRY_BACKOFFS = (10, 30, 60)
POLL_DELAYS = (3, 5, 10, 20, 30, 30)
PAPERLESS_SUPPORTED_DOCUMENT_TYPES = {'pdf', 'image', 'document', 'spreadsheet', 'markdown'}


def is_paperless_supported_document_version(document: Document, version: DocumentVersion) -> bool:
    """
    Returns True if the document version is a file type Paperless-ngx can consume
    (PDF, Office documents, spreadsheets, images, Markdown, or plain text).
    Rejects video and generic binary archives (e.g., .mp4, .zip).
    """
    effective_type = (getattr(version, 'type', '') or getattr(document, 'type', '') or '').strip().lower()
    if effective_type in PAPERLESS_SUPPORTED_DOCUMENT_TYPES:
        return True
    if effective_type == 'video':
        return False

    raw_ct = (getattr(version, 'content_type', '') or getattr(document, 'content_type', '') or '')
    norm_ct = raw_ct.split(';')[0].strip().lower()
    if norm_ct == 'text/plain':
        return True

    filename = (version.get_filename() if version else '') or getattr(document, 'name', '') or ''
    return filename.strip().lower().endswith('.txt')


def has_unresolved_security_threat(document: Document, version: DocumentVersion) -> bool:
    """
    Checks whether a document or specific version has any unresolved malware /
    security scan threat event (e.g., from File Request uploads).
    """
    storage_keys: set[str] = set()
    for key in (
        getattr(document, 'storage_key', None),
        getattr(document, 'original_storage_key', None),
        getattr(version, 'storage_key', None),
        getattr(version, 'original_storage_key', None),
    ):
        if key:
            storage_keys.add(key)

    if not storage_keys:
        return False

    return SecurityThreatEvent.objects.filter(
        organization_id=document.organization_id,
        storage_key__in=storage_keys,
    ).exclude(status=SecurityThreatEvent.Status.RESOLVED).exists()


def recover_stale_in_flight_jobs(
    submission_id: str | None = None,
    *,
    document_version_id: str | None = None,
) -> int:
    """
    Transitions orphaned queued/uploading jobs (without a Paperless task ID)
    older than STALE_IN_FLIGHT_MINUTES to FAILED so the partial UniqueConstraint
    unlocks for retries after a worker crash or restart.
    """
    if not submission_id and not document_version_id:
        return 0
    cutoff = timezone.now() - timedelta(minutes=STALE_IN_FLIGHT_MINUTES)
    qs = PaperlessArchiveJob.objects.filter(
        status__in=(PaperlessArchiveJob.Status.QUEUED, PaperlessArchiveJob.Status.UPLOADING),
        paperless_task_id='',
        updated_at__lt=cutoff,
    )
    if submission_id:
        qs = qs.filter(submission_id=submission_id)
    else:
        qs = qs.filter(document_version_id=document_version_id)
    return qs.update(
        status=PaperlessArchiveJob.Status.FAILED,
        error_message="Archiving task timed out before reaching Paperless-ngx. Please retry.",
        updated_at=timezone.now(),
    )


def _mark_job_failed(job_id: str, message: str, *, allowed_statuses: tuple[str, ...] | None = None) -> None:
    with transaction.atomic():
        qs = PaperlessArchiveJob.objects.select_for_update(of=('self',)).filter(id=job_id)
        if allowed_statuses:
            qs = qs.filter(status__in=allowed_statuses)
        job = qs.first()
        if not job:
            return
        job.status = PaperlessArchiveJob.Status.FAILED
        job.error_message = sanitize_error_message(message, max_length=1000)
        job.save(update_fields=['status', 'error_message', 'updated_at'])


def sync_paperless_job_status(job_id: str, *, short_timeout: bool = False) -> tuple[PaperlessArchiveJob | None, bool]:
    """
    Checks Paperless-ngx `GET /api/tasks/?task_id=...` for a PROCESSING job and updates
    its status in place. Returns `(job, should_continue_polling)`.
    """
    job = (
        PaperlessArchiveJob.objects.select_related('organization')
        .filter(id=job_id)
        .first()
    )
    if not job:
        return None, False

    if job.status != PaperlessArchiveJob.Status.PROCESSING or not job.paperless_task_id:
        return job, False

    connection = PaperlessConnection.objects.filter(organization_id=job.organization_id).first()
    if not connection or not connection.is_configured:
        return job, False

    recorded_base = (job.paperless_base_url or '').strip().rstrip('/')
    current_base = (connection.base_url or '').strip().rstrip('/')
    if recorded_base and current_base and recorded_base != current_base:
        logger.info(
            "Marking Paperless job %s failed because org connection changed from %s to %s.",
            job.id,
            recorded_base,
            current_base,
        )
        with transaction.atomic():
            locked = (
                PaperlessArchiveJob.objects.select_for_update(of=('self',))
                .filter(id=job_id)
                .first()
            )
            if locked and locked.status == PaperlessArchiveJob.Status.PROCESSING:
                locked.status = PaperlessArchiveJob.Status.FAILED
                locked.error_message = (
                    "Paperless-ngx server changed while this archive was processing. "
                    "The file may already exist on the previous server; check it before retrying."
                )
                locked.save(update_fields=['status', 'error_message', 'updated_at'])
                return locked, False
            return locked, False

    client = PaperlessClient(connection.base_url, connection.api_token)
    task_info = client.get_task_status(job.paperless_task_id, short_timeout=short_timeout)
    if not task_info:
        # Paperless-ngx creates its PaperlessTask DB row asynchronously after
        # post_document() returns a task_id, so an empty lookup right after upload
        # is expected under queue load. Wait up to STALE_IN_FLIGHT_MINUTES before
        # treating an absent task record (e.g., manually dismissed/deleted in
        # Paperless or missing view_paperlesstask permission) as FAILED so the
        # partial UniqueConstraint unlocks for retries. Genuinely slow OCR jobs
        # still return a PENDING/STARTED task_info and are unaffected.
        elapsed = timezone.now() - job.updated_at if job.updated_at else timedelta()
        if elapsed >= timedelta(minutes=STALE_IN_FLIGHT_MINUTES):
            with transaction.atomic():
                locked = (
                    PaperlessArchiveJob.objects.select_for_update(of=('self',))
                    .filter(id=job_id)
                    .first()
                )
                if locked and locked.status == PaperlessArchiveJob.Status.PROCESSING:
                    locked.status = PaperlessArchiveJob.Status.FAILED
                    locked.error_message = (
                        "Paperless-ngx task record was not found. "
                        "Please check Paperless-ngx before retrying."
                    )
                    locked.save(update_fields=['status', 'error_message', 'updated_at'])
                    return locked, False
                return locked, False
        return job, True

    remote_status = task_info.get('status', '')
    if remote_status == 'SUCCESS':
        with transaction.atomic():
            locked = (
                PaperlessArchiveJob.objects.select_for_update(of=('self',))
                .filter(id=job_id)
                .first()
            )
            if locked and locked.status == PaperlessArchiveJob.Status.PROCESSING:
                locked.status = PaperlessArchiveJob.Status.ARCHIVED
                locked.paperless_document_id = task_info.get('related_document')
                locked.archived_at = timezone.now()
                locked.error_message = ''
                locked.save(
                    update_fields=[
                        'status',
                        'paperless_document_id',
                        'archived_at',
                        'error_message',
                        'updated_at',
                    ]
                )
                return locked, False
            return locked, False

    if remote_status == 'FAILURE':
        failure_msg = task_info.get('result') or "Paperless-ngx failed to consume the document."
        with transaction.atomic():
            locked = (
                PaperlessArchiveJob.objects.select_for_update(of=('self',))
                .filter(id=job_id)
                .first()
            )
            if locked and locked.status == PaperlessArchiveJob.Status.PROCESSING:
                locked.status = PaperlessArchiveJob.Status.FAILED
                locked.error_message = sanitize_error_message(failure_msg, connection.api_token, max_length=1000)
                locked.save(update_fields=['status', 'error_message', 'updated_at'])
                return locked, False
            return locked, False

    return job, True


@shared_task(bind=True, max_retries=3, soft_time_limit=240, time_limit=300)
def archive_submission_to_paperless_task(self, job_id: str) -> None:
    """
    Streams the untouched original file binary (from an accepted ExternalSignatureSubmission
    or a ready DocumentVersion) from internal storage and uploads it to Paperless-ngx
    with user-selected metadata.
    """
    storage_key = ''
    expected_sha256 = ''
    file_name = 'document.pdf'
    content_type = 'application/pdf'
    metadata: dict = {}
    base_url = ''
    api_token = ''

    with transaction.atomic():
        job = (
            PaperlessArchiveJob.objects.select_for_update(of=('self',))
            .filter(id=job_id)
            .first()
        )
        if not job:
            logger.error("PaperlessArchiveJob %s not found.", job_id)
            return

        if job.status != PaperlessArchiveJob.Status.QUEUED:
            logger.info("PaperlessArchiveJob %s skipped; status=%s", job_id, job.status)
            return

        connection = PaperlessConnection.objects.filter(organization_id=job.organization_id).first()
        if not connection or not connection.is_configured:
            job.status = PaperlessArchiveJob.Status.FAILED
            job.error_message = "Paperless-ngx integration is disabled or not configured."
            job.save(update_fields=['status', 'error_message', 'updated_at'])
            return

        if job.submission_id:
            submission = ExternalSignatureSubmission.objects.filter(id=job.submission_id).first()
            if not submission or submission.status != ExternalSignatureSubmission.Status.ACCEPTED:
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = "Submission is no longer accepted and cannot be archived."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            storage_key = submission.storage_key
            expected_sha256 = (submission.sha256_hash or '').strip().lower()
            file_name = submission.file_name or 'signed_document.pdf'
            content_type = submission.content_type or 'application/pdf'
        elif job.document_version_id:
            version = (
                DocumentVersion.objects.select_related('document')
                .filter(id=job.document_version_id)
                .first()
            )
            doc = version.document if version else None
            if not version or not doc or doc.deleted_at is not None:
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = "Document version is no longer available and cannot be archived."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            if doc.status != 'ready':
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = f"Document status is '{doc.status}' and cannot be archived."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            if has_unresolved_security_threat(doc, version):
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = "Archiving blocked due to an unresolved security threat on this document."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            if not is_paperless_supported_document_version(doc, version):
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = "This file type is not supported for Paperless-ngx archiving."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            storage_key = (version.original_storage_key or version.storage_key or '').strip()
            if not storage_key:
                job.status = PaperlessArchiveJob.Status.FAILED
                job.error_message = "Original file storage key is missing for this document version."
                job.save(update_fields=['status', 'error_message', 'updated_at'])
                return
            expected_sha256 = ''
            file_name = version.get_filename() or doc.name or 'document.pdf'
            content_type = version.content_type or doc.content_type or 'application/octet-stream'
        else:
            job.status = PaperlessArchiveJob.Status.FAILED
            job.error_message = "Archive job has no target artifact."
            job.save(update_fields=['status', 'error_message', 'updated_at'])
            return

        metadata = dict(job.metadata_snapshot or {})
        current_base = (connection.base_url or '').strip().rstrip('/')
        recorded_base = (job.paperless_base_url or '').strip().rstrip('/')
        if recorded_base and recorded_base != current_base:
            job.status = PaperlessArchiveJob.Status.FAILED
            job.error_message = (
                "Paperless-ngx server changed after this archive was queued. "
                "Please retry with metadata for the current server."
            )
            job.save(update_fields=['status', 'error_message', 'updated_at'])
            return

        base_url = current_base
        api_token = connection.api_token

        job.status = PaperlessArchiveJob.Status.UPLOADING
        if not recorded_base:
            job.paperless_base_url = base_url
            job.save(update_fields=['status', 'paperless_base_url', 'updated_at'])
        else:
            job.save(update_fields=['status', 'updated_at'])

    try:
        try:
            download_url = fileserver_client.generate_download_url(storage_key, is_internal=True)
        except (APIException, requests.exceptions.RequestException) as exc:
            raise PaperlessTransientError(f"Failed to request download URL from storage: {exc}") from exc
        hasher = hashlib.sha256()
        total_bytes = 0

        with tempfile.SpooledTemporaryFile(max_size=10 * 1024 * 1024) as temp_file:
            try:
                with requests.get(download_url, stream=True, timeout=60) as resp:
                    resp.raise_for_status()
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        hasher.update(chunk)
                        temp_file.write(chunk)
                        total_bytes += len(chunk)
            except requests.exceptions.RequestException as exc:
                raise PaperlessTransientError(f"Failed to read original file from storage: {exc}") from exc

            if total_bytes == 0:
                raise PaperlessPermanentError("Source file is empty and cannot be archived.")

            computed_sha256 = hasher.hexdigest().lower()
            if expected_sha256 and computed_sha256 != expected_sha256:
                raise PaperlessPermanentError(
                    "Integrity verification failed: signed PDF checksum does not match stored record."
                )

            temp_file.seek(0)
            client = PaperlessClient(base_url, api_token)
            task_id = client.post_document(
                file_obj=temp_file,
                file_name=file_name,
                content_type=content_type,
                title=metadata.get('title'),
                created=metadata.get('document_date'),
                correspondent_id=metadata.get('correspondent_id'),
                document_type_id=metadata.get('document_type_id'),
                tag_ids=metadata.get('tag_ids') or [],
            )

        should_schedule_poll = False
        with transaction.atomic():
            locked = (
                PaperlessArchiveJob.objects.select_for_update(of=('self',))
                .filter(id=job_id)
                .first()
            )
            if not locked:
                return
            if locked.status != PaperlessArchiveJob.Status.UPLOADING:
                logger.warning(
                    "PaperlessArchiveJob %s changed status to %s while uploading (paperless_task_id=%s).",
                    job_id,
                    locked.status,
                    task_id,
                )
                return
            locked.status = PaperlessArchiveJob.Status.PROCESSING
            locked.paperless_task_id = task_id
            locked.error_message = ''
            locked.save(update_fields=['status', 'paperless_task_id', 'error_message', 'updated_at'])
            should_schedule_poll = True

        if should_schedule_poll:
            try:
                poll_paperless_archive_task.apply_async(
                    args=[str(job_id), 1],
                    countdown=POLL_DELAYS[0],
                )
            except Exception as poll_exc:
                logger.warning("Failed to enqueue Paperless poll task for job %s: %s", job_id, poll_exc)

    except PaperlessTransientError as exc:
        clean_err = sanitize_error_message(str(exc), api_token)
        retry_num = int(getattr(self.request, 'retries', 0))
        if retry_num < self.max_retries:
            with transaction.atomic():
                locked = (
                    PaperlessArchiveJob.objects.select_for_update(of=('self',))
                    .filter(id=job_id)
                    .first()
                )
                if locked and locked.status == PaperlessArchiveJob.Status.UPLOADING:
                    locked.status = PaperlessArchiveJob.Status.QUEUED
                    locked.error_message = clean_err
                    locked.save(update_fields=['status', 'error_message', 'updated_at'])
            countdown = UPLOAD_RETRY_BACKOFFS[min(retry_num, len(UPLOAD_RETRY_BACKOFFS) - 1)]
            raise self.retry(exc=exc, countdown=countdown)
        _mark_job_failed(job_id, clean_err, allowed_statuses=(PaperlessArchiveJob.Status.UPLOADING, PaperlessArchiveJob.Status.QUEUED))
    except PaperlessPermanentError as exc:
        _mark_job_failed(
            job_id,
            sanitize_error_message(str(exc), api_token),
            allowed_statuses=(PaperlessArchiveJob.Status.UPLOADING, PaperlessArchiveJob.Status.QUEUED),
        )
    except Exception as exc:
        logger.exception("Unexpected error archiving job %s to Paperless-ngx", job_id)
        _mark_job_failed(
            job_id,
            sanitize_error_message(f"Unexpected error while archiving to Paperless-ngx: {exc}", api_token),
            allowed_statuses=(PaperlessArchiveJob.Status.UPLOADING, PaperlessArchiveJob.Status.QUEUED),
        )


@shared_task
def poll_paperless_archive_task(job_id: str, attempt: int = 1) -> None:
    """
    Polls Paperless-ngx task status on a bounded backoff schedule to capture the
    final Paperless document ID or consumer error (e.g., duplicate document).
    """
    should_continue = False
    try:
        _, should_continue = sync_paperless_job_status(job_id, short_timeout=False)
    except PaperlessPermanentError as exc:
        logger.warning("Permanent error polling Paperless job %s: %s", job_id, exc)
        return
    except PaperlessError as exc:
        logger.info("Transient error polling Paperless job %s (attempt %s): %s", job_id, attempt, exc)
        should_continue = True
    except Exception as exc:
        logger.warning("Unexpected error polling Paperless job %s (attempt %s): %s", job_id, attempt, exc)
        should_continue = True

    if should_continue and attempt < len(POLL_DELAYS):
        next_delay = POLL_DELAYS[attempt]
        try:
            poll_paperless_archive_task.apply_async(
                args=[str(job_id), attempt + 1],
                countdown=next_delay,
            )
        except Exception as exc:
            logger.warning("Failed to schedule next Paperless poll for job %s: %s", job_id, exc)
