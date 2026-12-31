from typing import Any

from rest_framework import serializers

from .client import validate_paperless_base_url
from .models import PaperlessArchiveJob, PaperlessConnection


class PaperlessConnectionSerializer(serializers.Serializer):
    is_enabled = serializers.BooleanField(required=False)
    base_url = serializers.CharField(max_length=500, required=False, allow_blank=True)
    api_token = serializers.CharField(max_length=1024, required=False, allow_blank=True, write_only=True)
    has_token = serializers.BooleanField(read_only=True)
    default_tag_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        max_length=20,
    )
    last_tested_at = serializers.DateTimeField(read_only=True, allow_null=True)
    last_test_ok = serializers.BooleanField(read_only=True, allow_null=True)
    last_test_error = serializers.CharField(read_only=True)

    def validate_default_tag_ids(self, value: list[int]) -> list[int]:
        deduped: list[int] = []
        seen: set[int] = set()
        for tid in value:
            if tid not in seen:
                seen.add(tid)
                deduped.append(tid)
        return deduped

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        existing: PaperlessConnection | None = self.context.get('connection')
        # Omitted fields keep stored values on update and creation defaults when no connection exists.
        if 'is_enabled' not in attrs:
            attrs['is_enabled'] = bool(existing.is_enabled) if existing else False
        if 'base_url' not in attrs:
            attrs['base_url'] = (existing.base_url or '') if existing else ''
        if 'default_tag_ids' not in attrs:
            attrs['default_tag_ids'] = list(existing.default_tag_ids or []) if existing else []

        is_enabled = attrs['is_enabled']
        raw_base_url = attrs['base_url'] or ''
        raw_token = attrs.get('api_token', '')
        cleaned_token = raw_token.strip() if isinstance(raw_token, str) else ''
        has_existing_token = bool(existing and (existing.api_token or '').strip())

        if raw_base_url.strip():
            attrs['base_url'] = validate_paperless_base_url(raw_base_url)
        else:
            attrs['base_url'] = ''

        existing_base_url = (existing.base_url or '').strip().rstrip('/') if existing else ''
        base_url_changed = bool(existing and existing_base_url and attrs['base_url'] != existing_base_url)
        if base_url_changed and attrs['base_url'] and has_existing_token and not cleaned_token:
            raise serializers.ValidationError({
                'api_token': 'API token must be re-entered when changing the Base URL.',
            })

        if is_enabled:
            if not attrs['base_url']:
                raise serializers.ValidationError({'base_url': 'Base URL is required when Paperless-ngx is enabled.'})
            if not cleaned_token and not has_existing_token:
                raise serializers.ValidationError({'api_token': 'API token is required when Paperless-ngx is enabled.'})

        attrs['api_token'] = cleaned_token
        return attrs

    def to_representation(self, instance: PaperlessConnection | None) -> dict[str, Any]:
        if instance is None:
            return {
                'is_enabled': False,
                'base_url': '',
                'has_token': False,
                'default_tag_ids': [],
                'last_tested_at': None,
                'last_test_ok': None,
                'last_test_error': '',
            }
        return {
            'is_enabled': bool(instance.is_enabled),
            'base_url': instance.base_url or '',
            'has_token': bool((instance.api_token or '').strip()),
            'default_tag_ids': list(instance.default_tag_ids or []),
            'last_tested_at': instance.last_tested_at.isoformat() if instance.last_tested_at else None,
            'last_test_ok': instance.last_test_ok,
            'last_test_error': instance.last_test_error or '',
        }


class PaperlessConnectionTestSerializer(serializers.Serializer):
    base_url = serializers.CharField(max_length=500, required=False, allow_blank=True)
    api_token = serializers.CharField(max_length=1024, required=False, allow_blank=True)


class PaperlessArchiveRequestSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=128, required=False, allow_blank=True, trim_whitespace=True)
    document_date = serializers.DateField(required=False, allow_null=True, input_formats=['%Y-%m-%d'])
    correspondent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    document_type_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    tag_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
        max_length=50,
    )

    def validate_tag_ids(self, value: list[int]) -> list[int]:
        deduped: list[int] = []
        seen: set[int] = set()
        for tid in value:
            if tid not in seen:
                seen.add(tid)
                deduped.append(tid)
        return deduped


class PaperlessArchiveJobSerializer(serializers.ModelSerializer):
    paperless_document_url = serializers.SerializerMethodField()

    class Meta:
        model = PaperlessArchiveJob
        fields = [
            'id',
            'status',
            'paperless_task_id',
            'paperless_document_id',
            'paperless_document_url',
            'error_message',
            'metadata_snapshot',
            'archived_at',
            'created_at',
            'updated_at',
        ]
        read_only_fields = fields

    def get_paperless_document_url(self, obj: PaperlessArchiveJob) -> str | None:
        if not obj.paperless_document_id or not obj.paperless_base_url:
            return None
        return f"{obj.paperless_base_url}/documents/{obj.paperless_document_id}/details"
