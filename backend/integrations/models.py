from django.db import models
from django.db.models import Q
from django_cryptography.fields import encrypt

from core.models import BaseModel, Organization, User


class PaperlessConnection(BaseModel):
    """
    Organization-level Paperless-ngx integration configuration.
    """
    organization = models.OneToOneField(
        Organization,
        on_delete=models.CASCADE,
        related_name='paperless_connection',
    )
    is_enabled = models.BooleanField(default=False)
    base_url = models.URLField(max_length=500, blank=True, default='')
    api_token = encrypt(models.TextField(blank=True, default=''))
    default_tag_ids = models.JSONField(default=list, blank=True)

    last_tested_at = models.DateTimeField(null=True, blank=True)
    last_test_ok = models.BooleanField(null=True, blank=True)
    last_test_error = models.TextField(blank=True, default='')

    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='paperless_connections_updated',
    )

    class Meta:
        verbose_name = 'Paperless-ngx Connection'
        verbose_name_plural = 'Paperless-ngx Connections'

    @property
    def is_configured(self) -> bool:
        return bool(
            self.is_enabled
            and (self.base_url or '').strip()
            and (self.api_token or '').strip()
        )

    def __str__(self) -> str:
        return f"PaperlessConnection({self.organization_id}, enabled={self.is_enabled})"


class PaperlessArchiveJob(BaseModel):
    """
    Tracks an asynchronous push of a Coneshare artifact (v1: accepted external
    signature submission) into Paperless-ngx.
    """
    class Status(models.TextChoices):
        QUEUED = 'queued', 'Queued'
        UPLOADING = 'uploading', 'Uploading'
        PROCESSING = 'processing', 'Processing'
        ARCHIVED = 'archived', 'Archived'
        FAILED = 'failed', 'Failed'

    ACTIVE_OR_ARCHIVED_STATUSES = (
        Status.QUEUED,
        Status.UPLOADING,
        Status.PROCESSING,
        Status.ARCHIVED,
    )

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name='paperless_archive_jobs',
    )
    submission = models.ForeignKey(
        'sharelinks.ExternalSignatureSubmission',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='paperless_archive_jobs',
    )
    document_version = models.ForeignKey(
        'documents.DocumentVersion',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='paperless_archive_jobs',
    )
    triggered_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='paperless_archive_jobs_triggered',
    )

    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.QUEUED,
        db_index=True,
    )
    source_sha256 = models.CharField(max_length=64, blank=True, default='')
    metadata_snapshot = models.JSONField(default=dict, blank=True)

    paperless_base_url = models.CharField(max_length=500)
    paperless_task_id = models.CharField(max_length=128, blank=True, default='', db_index=True)
    paperless_document_id = models.PositiveIntegerField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    error_message = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['submission', '-created_at'], name='pl_archive_sub_created_idx'),
            models.Index(fields=['document_version', '-created_at'], name='pl_archive_docver_created_idx'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(submission__isnull=False, document_version__isnull=True)
                    | Q(submission__isnull=True, document_version__isnull=False)
                ),
                name='paperless_archive_job_exactly_one_target',
            ),
            models.UniqueConstraint(
                fields=['submission'],
                condition=Q(
                    submission__isnull=False,
                    status__in=['queued', 'uploading', 'processing', 'archived'],
                ),
                name='unique_active_or_archived_paperless_job_per_submission',
            ),
            models.UniqueConstraint(
                fields=['document_version'],
                condition=Q(
                    document_version__isnull=False,
                    status__in=['queued', 'uploading', 'processing', 'archived'],
                ),
                name='unique_active_or_archived_paperless_job_per_doc_version',
            ),
        ]

    def save(self, *args, **kwargs):
        update_fields = kwargs.get('update_fields')
        if update_fields is None or 'paperless_base_url' in update_fields:
            normalized = (self.paperless_base_url or '').strip().rstrip('/')
            if not normalized or not normalized.startswith(('http://', 'https://')):
                raise ValueError("paperless_base_url must be a valid http(s) URL.")
            self.paperless_base_url = normalized
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        target = f"submission={self.submission_id}" if self.submission_id else f"doc_version={self.document_version_id}"
        return f"PaperlessArchiveJob({self.id}, {target}, status={self.status})"
