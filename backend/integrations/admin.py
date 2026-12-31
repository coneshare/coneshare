from django.contrib import admin

from .models import PaperlessArchiveJob, PaperlessConnection


@admin.register(PaperlessConnection)
class PaperlessConnectionAdmin(admin.ModelAdmin):
    list_display = ('organization', 'is_enabled', 'base_url', 'last_test_ok', 'last_tested_at', 'updated_at')
    list_filter = ('is_enabled', 'last_test_ok')
    search_fields = ('organization__name', 'base_url')
    exclude = ('api_token',)
    readonly_fields = ('last_tested_at', 'last_test_ok', 'last_test_error', 'created_at', 'updated_at')


@admin.register(PaperlessArchiveJob)
class PaperlessArchiveJobAdmin(admin.ModelAdmin):
    list_display = (
        'id',
        'organization',
        'submission',
        'document_version',
        'status',
        'paperless_document_id',
        'archived_at',
        'created_at',
    )
    list_filter = ('status',)
    search_fields = (
        'id',
        'paperless_task_id',
        'submission__signer_email',
        'submission__file_name',
        'document_version__document__name',
    )
    readonly_fields = ('created_at', 'updated_at')
