import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, models
from django.db.models import F, Q
from django.utils import timezone

from core.fields import ULIDField
from core.models import BaseModel, Organization, User
from django_cryptography.fields import encrypt
from automations.services import ensure_default_email_automation

logger = logging.getLogger(__name__)


class ShareLinkTemplate(BaseModel):
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='share_link_templates')
    name = models.CharField(max_length=255)
    is_default = models.BooleanField(default=False)
    expires_in_days = models.IntegerField(null=True, blank=True)
    requires_password = models.BooleanField(default=False)
    requires_email = models.BooleanField(default=False)
    requires_email_verification = models.BooleanField(default=False)
    allow_download = models.BooleanField(default=True)
    enable_watermark = models.BooleanField(default=False)
    watermark_text = models.CharField(max_length=255, blank=True)
    receive_email_notification = models.BooleanField(default=False)

    def __str__(self):
        return self.name


class ShareLink(BaseModel):
    AUDIENCE_ANYONE = 'anyone'
    AUDIENCE_ALLOWLIST = 'allowlist'
    AUDIENCE_CHOICES = [
        (AUDIENCE_ANYONE, 'Anyone with the link'),
        (AUDIENCE_ALLOWLIST, 'Specific emails or domains'),
    ]

    document = models.ForeignKey('documents.Document', on_delete=models.CASCADE, null=True, blank=True, related_name='share_links')
    dataroom = models.ForeignKey('datarooms.Dataroom', on_delete=models.CASCADE, null=True, blank=True, related_name='share_links')
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='share_links_created')
    name = models.CharField(max_length=255, blank=True)
    slug = models.CharField(max_length=50, unique=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    password = encrypt(models.CharField(max_length=255, null=True, blank=True))
    requires_email = models.BooleanField(default=False)
    requires_email_verification = models.BooleanField(default=False)
    audience_mode = models.CharField(
        max_length=20,
        choices=AUDIENCE_CHOICES,
        default=AUDIENCE_ANYONE,
    )
    audience_emails = models.JSONField(default=list, blank=True)
    allow_download = models.BooleanField(default=True)
    enable_qna = models.BooleanField(default=True)
    enable_watermark = models.BooleanField(default=False)
    watermark_text = models.CharField(max_length=255, blank=True)
    receive_email_notification = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    require_nda = models.BooleanField(default=False)
    nda_text = models.TextField(blank=True, default='')
    nda_version = models.IntegerField(default=1)
    enable_external_signing = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(document__isnull=False, dataroom__isnull=True) |
                    Q(document__isnull=True, dataroom__isnull=False)
                ),
                name='sharelink_exactly_one_target'
            )
        ]

    def __str__(self):
        return f"{self.name}-{str(self.id)}"

    @property
    def organization(self):
        if self.dataroom_id:
            return self.dataroom.organization
        if self.document_id:
            return self.document.organization
        return None

    @property
    def organization_id(self):
        if self.dataroom_id:
            return self.dataroom.organization_id
        if self.document_id:
            return self.document.organization_id
        return None

    @property
    def qna_enabled(self) -> bool:
        """
        Effective Q&A availability for this link.

        A dataroom acts as the master switch: turning Q&A off there disables it
        for every link into that room. Individual links can only be more
        restrictive, never more permissive.
        """
        if not self.enable_qna:
            return False
        if self.dataroom_id:
            return self.dataroom.enable_qna
        return True

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = secrets.token_urlsafe(16)
        if self.pk:
            update_fields = kwargs.get('update_fields')
            if update_fields is None or 'nda_text' in update_fields:
                old_data = ShareLink.objects.filter(pk=self.pk).values_list('nda_text', 'nda_version').first()
                if old_data and old_data[0] != self.nda_text:
                    self.nda_version = old_data[1] + 1
                    # Ensure nda_version is persisted during partial updates (e.g. PATCH)
                    # if nda_text is being explicitly saved via update_fields.
                    if update_fields is not None:
                        fields = set(update_fields)
                        fields.add('nda_version')
                        kwargs['update_fields'] = list(fields)
        super().save(*args, **kwargs)
        if self.receive_email_notification:
            ensure_default_email_automation(self.created_by, self.created_by.organization)


class EmailVerificationToken(models.Model):
    """
    A temporary, single-use token to verify a viewer's email address
    for a share link.
    """
    id = ULIDField(primary_key=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    token = models.CharField(max_length=64, unique=True, db_index=True)
    share_link = models.ForeignKey('ShareLink', on_delete=models.CASCADE, related_name='email_verification_tokens')
    email = models.EmailField()
    expires_at = models.DateTimeField()

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        if not self.token:
            self.token = secrets.token_urlsafe(32)
        if not self.expires_at:
            # Set expiry for 15 minutes from now.
            self.expires_at = timezone.now() + timedelta(minutes=15)
        super().save(*args, **kwargs)

    def is_expired(self):
        return self.expires_at < timezone.now()


class PreviewSession(BaseModel):
    """
    A temporary, single-use session for a user to preview a share link,
    bypassing its security settings.
    """
    token = models.CharField(max_length=64, unique=True, db_index=True)
    share_link = models.ForeignKey('ShareLink', on_delete=models.CASCADE, related_name='preview_sessions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    expires_at = models.DateTimeField()

    def is_expired(self):
        return self.expires_at < timezone.now()


class ShareLinkDataroomSetting(BaseModel):
    share_link = models.ForeignKey('ShareLink', on_delete=models.CASCADE, related_name='dataroom_settings')
    dataroom_document = models.ForeignKey('datarooms.DataroomDocument', on_delete=models.CASCADE, null=True, blank=True)
    dataroom_folder = models.ForeignKey('datarooms.DataroomFolder', on_delete=models.CASCADE, null=True, blank=True)
    is_visible = models.BooleanField(default=True)
    allow_download = models.BooleanField(default=True)
    enable_watermark = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(dataroom_document__isnull=False, dataroom_folder__isnull=True) |
                    Q(dataroom_document__isnull=True, dataroom_folder__isnull=False)
                ),
                name='sharelinkdataroomsetting_exactly_one_target'
            ),
            models.UniqueConstraint(
                fields=['share_link', 'dataroom_document'],
                condition=Q(dataroom_document__isnull=False),
                name='unique_sharelink_dataroom_document'
            ),
            models.UniqueConstraint(
                fields=['share_link', 'dataroom_folder'],
                condition=Q(dataroom_folder__isnull=False),
                name='unique_sharelink_dataroom_folder'
            ),
        ]

    def save(self, *args, **kwargs):
        # Application-level guard against duplicate setting rows
        if self._state.adding or kwargs.get('force_insert'):
            qs = ShareLinkDataroomSetting.objects.filter(share_link_id=self.share_link_id)
            if self.dataroom_document_id and qs.filter(dataroom_document_id=self.dataroom_document_id).exists():
                raise IntegrityError("Duplicate setting for share link and dataroom document.")
            if self.dataroom_folder_id and qs.filter(dataroom_folder_id=self.dataroom_folder_id).exists():
                raise IntegrityError("Duplicate setting for share link and dataroom folder.")
        super().save(*args, **kwargs)

    def __str__(self):
        target = self.dataroom_document or self.dataroom_folder
        return f"dataroom-setting for {target}, perms: {self.is_visible}, {self.allow_download}, {self.enable_watermark}"


class DataroomVisit(models.Model):
    id = ULIDField(primary_key=True, editable=False)
    view_session = models.ForeignKey('ViewSession', on_delete=models.CASCADE, related_name='dataroom_visits')
    dataroom_document = models.ForeignKey('datarooms.DataroomDocument', on_delete=models.SET_NULL, null=True, blank=True)
    dataroom_folder = models.ForeignKey('datarooms.DataroomFolder', on_delete=models.SET_NULL, null=True, blank=True)

    # Point-in-time snapshot fields for audit trail preservation
    item_type = models.CharField(
        max_length=20,
        choices=[('document', 'Document'), ('folder', 'Folder')],
        default='document',
        blank=True
    )
    item_name = models.CharField(max_length=255, blank=True, default='')
    item_path = models.CharField(
        max_length=1024,
        blank=True,
        default='',
        help_text="Virtual folder path at time of visit, e.g. /Financials/2026"
    )
    document_type = models.CharField(max_length=50, blank=True, default='')

    visited_at = models.DateTimeField(default=timezone.now)
    downloaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['visited_at']
        constraints = [
            models.CheckConstraint(
                # This constraint allows a visit to point to a document OR a folder,
                # but not both. It also allows both to be NULL, which is what happens
                # when the target item is deleted and on_delete=SET_NULL is triggered.
                condition=~Q(dataroom_document__isnull=False, dataroom_folder__isnull=False),
                name='dataroomvisit_not_both_targets'
            )
        ]

    def save(self, *args, **kwargs):
        if not self.item_name:
            if self.dataroom_document_id:
                try:
                    ddoc = self.dataroom_document
                    if ddoc:
                        self.item_type = 'document'
                        self.item_name = ddoc.name or (ddoc.document.name if ddoc.document else '')
                        if not self.item_path:
                            self.item_path = ddoc.folder.get_full_path() if ddoc.folder else '/'
                        if not self.document_type and ddoc.document:
                            self.document_type = ddoc.document.type
                except Exception as e:
                    logger.warning(
                        "DataroomVisit.save: failed to populate snapshot for document_id=%s: %s",
                        self.dataroom_document_id, e
                    )
            elif self.dataroom_folder_id:
                try:
                    folder = self.dataroom_folder
                    if folder:
                        self.item_type = 'folder'
                        self.item_name = folder.name
                        if not self.item_path:
                            self.item_path = folder.get_full_path()
                except Exception as e:
                    logger.warning(
                        "DataroomVisit.save: failed to populate snapshot for folder_id=%s: %s",
                        self.dataroom_folder_id, e
                    )
        super().save(*args, **kwargs)


class ViewerQuerySet(models.QuerySet):
    def get_or_create(self, defaults=None, **kwargs):
        if 'email' in kwargs and isinstance(kwargs['email'], str):
            kwargs['email'] = kwargs['email'].strip().lower()
        return super().get_or_create(defaults=defaults, **kwargs)

    def get(self, *args, **kwargs):
        if 'email' in kwargs and isinstance(kwargs['email'], str):
            kwargs['email'] = kwargs['email'].strip().lower()
        return super().get(*args, **kwargs)

    def filter(self, *args, **kwargs):
        if 'email' in kwargs and isinstance(kwargs['email'], str):
            kwargs['email'] = kwargs['email'].strip().lower()
        return super().filter(*args, **kwargs)


class ViewerManager(models.Manager.from_queryset(ViewerQuerySet)):
    pass


class Viewer(models.Model):
    id = ULIDField(primary_key=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='viewers')
    email = models.EmailField()

    objects = ViewerManager()

    class Meta:
        unique_together = ('organization', 'email')

    def save(self, *args, **kwargs):
        if self.email:
            self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email


def generate_referral_token() -> str:
    return secrets.token_urlsafe(9)


class ViewSession(models.Model):
    id = ULIDField(primary_key=True, editable=False)
    share_link = models.ForeignKey('ShareLink', on_delete=models.CASCADE, related_name='view_sessions')
    viewer = models.ForeignKey(Viewer, on_delete=models.SET_NULL, null=True, blank=True, related_name='view_sessions')
    viewer_email = models.EmailField(blank=True, default='')
    # How viewer_email was obtained ('' = no email, or a session created before this field).
    # db_default lets an older image keep inserting rows after a rollback.
    email_verification_method = models.CharField(
        max_length=20, blank=True, default='', db_default='',
        choices=[('verified', 'Verified'), ('self_reported', 'Self-reported'),
                 ('owner', 'Owner'), ('account', 'Account')],
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    country = models.CharField(max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    duration_seconds = models.IntegerField(default=0)
    completion_rate = models.FloatField(default=0.0)
    downloaded_at = models.DateTimeField(null=True, blank=True)
    viewed_at = models.DateTimeField(default=timezone.now)
    forwarded_from = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='forwarded_sessions',
    )
    # Nullable unique token so existing rows and rolled-back images can insert NULL cleanly.
    referral_token = models.CharField(
        max_length=16,
        null=True,
        blank=True,
        unique=True,
    )

    def save(self, *args, **kwargs):
        if self.viewer_email:
            self.viewer_email = self.viewer_email.strip().lower()
        if self._state.adding and not self.referral_token:
            self.referral_token = generate_referral_token()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"ViewSession {self.id} on {self.share_link}"

    class Meta:
        ordering = ['-viewed_at']
        indexes = [
            models.Index(fields=['share_link', '-viewed_at'], name='viewsession_link_viewed_idx'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(forwarded_from__isnull=True) | ~Q(forwarded_from=F('id')),
                name='viewsession_no_self_forward',
            ),
        ]


class QnAThread(BaseModel):
    STATUS_OPEN = "open"
    STATUS_CLOSED = "closed"
    STATUS_CHOICES = (
        (STATUS_OPEN, "Open"),
        (STATUS_CLOSED, "Closed"),
    )

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="qna_threads")
    share_link = models.ForeignKey("ShareLink", on_delete=models.CASCADE, related_name="qna_threads")
    dataroom = models.ForeignKey("datarooms.Dataroom", on_delete=models.CASCADE, null=True, blank=True, related_name="qna_threads")
    document = models.ForeignKey("documents.Document", on_delete=models.CASCADE, null=True, blank=True, related_name="qna_threads")
    dataroom_document = models.ForeignKey("datarooms.DataroomDocument", on_delete=models.CASCADE, null=True, blank=True, related_name="qna_threads")
    dataroom_folder = models.ForeignKey("datarooms.DataroomFolder", on_delete=models.CASCADE, null=True, blank=True, related_name="qna_threads")
    subject = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN)
    created_by_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_threads_created")
    created_by_viewer = models.ForeignKey("Viewer", on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_threads_created")
    created_by_view_session = models.ForeignKey("ViewSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_threads_created")

    class Meta:
        ordering = ["-updated_at", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    (
                        Q(document__isnull=False)
                        & Q(dataroom__isnull=True)
                        & Q(dataroom_document__isnull=True)
                        & Q(dataroom_folder__isnull=True)
                    )
                    | (
                        Q(document__isnull=True)
                        & Q(dataroom__isnull=False)
                        & Q(dataroom_document__isnull=True)
                        & Q(dataroom_folder__isnull=True)
                    )
                    | (
                        Q(document__isnull=True)
                        & Q(dataroom__isnull=False)
                        & Q(dataroom_document__isnull=False)
                        & Q(dataroom_folder__isnull=True)
                    )
                    | (
                        Q(document__isnull=True)
                        & Q(dataroom__isnull=False)
                        & Q(dataroom_document__isnull=True)
                        & Q(dataroom_folder__isnull=False)
                    )
                ),
                name="qna_thread_exactly_one_context",
            ),
            models.CheckConstraint(
                # Creator principals use SET_NULL so Q&A history can survive
                # user/session deletion. Enforce at most one live principal.
                condition=~(
                    Q(created_by_user__isnull=False)
                    & Q(created_by_view_session__isnull=False)
                ),
                name="qna_thread_at_most_one_creator_type",
            ),
        ]

    def __str__(self):
        return f"{self.subject[:80]} ({self.status})"


class QnAMessage(BaseModel):
    thread = models.ForeignKey(QnAThread, on_delete=models.CASCADE, related_name="messages")
    body = models.TextField()
    sent_by_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_messages_sent")
    sent_by_viewer = models.ForeignKey("Viewer", on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_messages_sent")
    sent_by_view_session = models.ForeignKey("ViewSession", on_delete=models.SET_NULL, null=True, blank=True, related_name="qna_messages_sent")

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                # Sender principals use SET_NULL so message history can survive
                # user/session deletion. Enforce at most one live principal.
                condition=~(
                    Q(sent_by_user__isnull=False)
                    & Q(sent_by_view_session__isnull=False)
                ),
                name="qna_message_at_most_one_sender_type",
            ),
        ]

    def __str__(self):
        return f"Message on {self.thread_id}"


class PageView(models.Model):
    """
    Records a granular page view event within a single viewing session (ViewSession).
    """
    id = ULIDField(primary_key=True, editable=False)
    view_session = models.ForeignKey('ViewSession', on_delete=models.CASCADE, related_name='page_views')
    dataroom_visit = models.ForeignKey('DataroomVisit', on_delete=models.SET_NULL, null=True, blank=True, related_name='page_views')
    page_number = models.PositiveIntegerField()
    duration_seconds = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)
    media_type = models.CharField(max_length=20, default='document')

    # Video engagement metrics
    video_start_time = models.FloatField(null=True, blank=True)
    video_end_time = models.FloatField(null=True, blank=True)
    video_volume = models.IntegerField(null=True, blank=True)
    is_fullscreen = models.BooleanField(null=True, blank=True)
    playback_speed = models.FloatField(null=True, blank=True)

    # Markdown / Reading engagement metrics
    scroll_percentage = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"PageView {self.id} for ViewSession {self.view_session.id}, Page {self.page_number}"


class LinkClick(models.Model):
    id = ULIDField(primary_key=True, editable=False)
    view_session = models.ForeignKey('ViewSession', on_delete=models.CASCADE, related_name='link_clicks')
    dataroom_visit = models.ForeignKey('DataroomVisit', on_delete=models.SET_NULL, null=True, blank=True, related_name='link_clicks')
    url = models.TextField()
    page_number = models.PositiveIntegerField()
    clicked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['clicked_at']

    def __str__(self):
        return f"LinkClick on {self.url} (Session: {self.view_session_id}, Page: {self.page_number})"


class NDAAcceptance(models.Model):
    id = ULIDField(primary_key=True, editable=False)
    share_link = models.ForeignKey('ShareLink', on_delete=models.CASCADE, related_name='nda_acceptances')
    nda_version = models.IntegerField()
    view_session = models.ForeignKey('ViewSession', on_delete=models.SET_NULL, null=True, blank=True, related_name='nda_acceptances')
    viewer = models.ForeignKey('Viewer', on_delete=models.SET_NULL, null=True, blank=True, related_name='nda_acceptances')
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)

    class Meta:
        constraints = [
            # Enforce strict XOR: NDA acceptance must be scoped to either
            # a transient view_session (for anonymous viewers) or a persistent
            # viewer record (for email-verified viewers), but never both.
            # Setting both is prohibited to avoid database redundancy (as ViewSession
            # already links to Viewer) and to eliminate ambiguity between transient (session-scoped)
            # and persistent (identity-scoped) acceptances.
            models.CheckConstraint(
                condition=(
                    Q(view_session__isnull=False, viewer__isnull=True) |
                    Q(view_session__isnull=True, viewer__isnull=False)
                ),
                name='ndaacceptance_session_or_viewer'
            )
        ]

    def __str__(self):
        return f"NDAAcceptance {self.id} for ShareLink {self.share_link_id} (v{self.nda_version})"


class ExternalSignatureSubmission(BaseModel):
    class Status(models.TextChoices):
        SUBMITTED = 'submitted', 'Submitted'
        CORRECTION_REQUESTED = 'correction_requested', 'Correction Requested'
        ACCEPTED = 'accepted', 'Accepted'

    organization = models.ForeignKey(
        Organization, on_delete=models.CASCADE, related_name='external_signature_submissions'
    )
    share_link = models.ForeignKey(
        'ShareLink', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    document = models.ForeignKey(
        'documents.Document', on_delete=models.CASCADE,
        related_name='external_signature_submissions'
    )
    source_version = models.ForeignKey(
        'documents.DocumentVersion', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    source_version_number = models.PositiveIntegerField(default=1)

    share_link_name = models.CharField(max_length=255, blank=True, default='')

    viewer = models.ForeignKey(
        'Viewer', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    view_session = models.ForeignKey(
        'ViewSession', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signature_submissions'
    )
    signer_email = models.EmailField()

    status = models.CharField(
        max_length=32, choices=Status.choices, default=Status.SUBMITTED, db_index=True
    )

    storage_key = models.CharField(max_length=1024, unique=True)
    file_name = models.CharField(max_length=255)
    file_size = models.BigIntegerField()
    content_type = models.CharField(max_length=255, default='application/pdf')
    sha256_hash = models.CharField(max_length=64, blank=True, default='')

    submitted_at = models.DateTimeField(default=timezone.now)
    reviewed_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='external_signatures_reviewed'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.TextField(blank=True, default='')

    class Meta:
        ordering = ['-submitted_at']
        indexes = [
            models.Index(fields=['document', '-submitted_at'], name='extsig_doc_submitted_idx'),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['share_link', 'signer_email'],
                condition=Q(share_link__isnull=False),
                name='unique_extsig_per_link_signer',
            ),
        ]

    def save(self, *args, **kwargs):
        if self.signer_email:
            self.signer_email = self.signer_email.strip().lower()
        if self.share_link and not self.share_link_name:
            self.share_link_name = self.share_link.name or ''
        super().save(*args, **kwargs)

    def __str__(self):
        return f"ExternalSignatureSubmission {self.id} by {self.signer_email} ({self.status})"
