import ipaddress
import logging
from collections.abc import Mapping
from typing import IO, Any, Literal
from urllib.parse import quote, urlencode, urlsplit

import httpx
from rest_framework import serializers

from core.ssrf import DestinationResolutionError, validate_outbound_url

logger = logging.getLogger(__name__)

TaxonomyResource = Literal['correspondents', 'document_types', 'tags']

PAPERLESS_METADATA_TIMEOUT = httpx.Timeout(connect=5.0, read=15.0, write=15.0, pool=5.0)
PAPERLESS_SYNC_TIMEOUT = httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0)
PAPERLESS_UPLOAD_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=120.0, pool=10.0)

TRANSIENT_HTTP_STATUSES = {429, 502, 503, 504}


class PaperlessError(Exception):
    """Base exception for Paperless-ngx client errors."""


class PaperlessTransientError(PaperlessError):
    """Retryable transient error (timeouts, connection resets, 429/502/503/504)."""


class PaperlessPermanentError(PaperlessError):
    """Non-retryable error (4xx auth/validation, redirects, SSRF, integrity failure)."""


def sanitize_error_message(message: str, token: str | None = None, max_length: int = 500) -> str:
    text = (message or '').strip()
    if token and token.strip():
        text = text.replace(token.strip(), '[REDACTED]')
    if len(text) > max_length:
        text = text[:max_length - 3] + '...'
    return text


def _is_ip_literal(hostname: str) -> bool:
    clean = hostname.strip('[]')
    try:
        ipaddress.ip_address(clean)
        return True
    except ValueError:
        return False


def validate_paperless_base_url(url: str) -> str:
    """
    Validates a browser-reachable Paperless-ngx base URL.
    Delegates protocol, credentials, port, DNS, and loopback/metadata checks
    to core.ssrf.validate_outbound_url, and additionally rejects query strings,
    fragments, and single-label container aliases.
    """
    normalized = (url or '').strip().rstrip('/')
    if not normalized:
        raise serializers.ValidationError("Base URL is required.")

    try:
        parts = urlsplit(normalized)
    except ValueError:
        raise serializers.ValidationError("Base URL is not a valid URL.") from None

    if parts.query or parts.fragment:
        raise serializers.ValidationError("Base URL must not contain query parameters or fragments.")

    hostname = (parts.hostname or '').strip().lower()
    if hostname and not _is_ip_literal(hostname) and '.' not in hostname:
        raise serializers.ValidationError(
            "Base URL must use a browser-reachable domain or IP address (single-label container hostnames are not allowed)."
        )

    return validate_outbound_url(normalized)


class PaperlessClient:
    """
    Thin, SSRF-hardened REST client for Paperless-ngx.
    """

    def __init__(self, base_url: str, api_token: str) -> None:
        self.raw_base_url = (base_url or '').strip().rstrip('/')
        self.api_token = (api_token or '').strip()
        if not self.api_token:
            raise PaperlessPermanentError("Paperless-ngx API token is not configured.")

    def _validated_base_url(self) -> str:
        try:
            return validate_paperless_base_url(self.raw_base_url)
        except serializers.ValidationError as exc:
            detail = exc.detail
            if isinstance(detail, list) and detail:
                msg = str(detail[0])
            else:
                msg = str(detail)
            clean_msg = sanitize_error_message(msg, self.api_token)
            if isinstance(exc, DestinationResolutionError):
                raise PaperlessTransientError(clean_msg) from exc
            raise PaperlessPermanentError(clean_msg) from exc

    def _headers(self) -> dict[str, str]:
        return {
            'Authorization': f'Token {self.api_token}',
            'Accept': 'application/json',
        }

    def _handle_http_error(self, response: httpx.Response, *, context: str) -> None:
        code = response.status_code
        if 300 <= code < 400:
            raise PaperlessPermanentError(
                "Paperless-ngx returned a redirect. Please configure the exact final HTTPS URL without redirects."
            )
        if code == 401:
            raise PaperlessPermanentError("Paperless-ngx authentication failed: invalid API token.")
        if code == 403:
            raise PaperlessPermanentError("Paperless-ngx API token does not have permission for this operation.")
        if code == 404:
            raise PaperlessPermanentError(
                f"Paperless-ngx API endpoint not found during {context}. Verify the Base URL."
            )
        if code == 413:
            raise PaperlessPermanentError("Paperless-ngx rejected the PDF because it exceeds the server upload size limit.")
        if code in TRANSIENT_HTTP_STATUSES:
            raise PaperlessTransientError(f"Paperless-ngx temporarily unavailable (HTTP {code}).")
        if 400 <= code < 500:
            detail = ''
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = str(body.get('detail') or body)
                else:
                    detail = str(body)
            except Exception:
                detail = response.text[:300]
            raise PaperlessPermanentError(
                sanitize_error_message(f"Paperless-ngx rejected the request (HTTP {code}): {detail}", self.api_token)
            )
        raise PaperlessTransientError(f"Paperless-ngx server error (HTTP {code}).")

    def _request(
        self,
        method: str,
        path: str,
        *,
        timeout: httpx.Timeout,
        context: str,
        params: dict[str, Any] | None = None,
        data: Mapping[str, Any] | None = None,
        files: list[tuple[str, tuple[str, IO[bytes], str]]] | None = None,
    ) -> httpx.Response:
        base_url = self._validated_base_url()
        url = f"{base_url}{path}"
        try:
            with httpx.Client(follow_redirects=False, timeout=timeout) as client:
                response = client.request(
                    method,
                    url,
                    headers=self._headers(),
                    params=params,
                    data=data,
                    files=files,
                )
        except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError) as exc:
            raise PaperlessTransientError(
                sanitize_error_message(f"Unable to reach Paperless-ngx: {exc}", self.api_token)
            ) from exc
        except httpx.HTTPError as exc:
            raise PaperlessPermanentError(
                sanitize_error_message(f"Paperless-ngx HTTP error: {exc}", self.api_token)
            ) from exc

        if response.status_code >= 300:
            self._handle_http_error(response, context=context)

        return response

    def test_connection(self) -> dict[str, Any]:
        """Verifies connectivity, authentication, and Paperless API structure."""
        response = self._request(
            'GET',
            '/api/tags/',
            params={'page_size': 1},
            timeout=PAPERLESS_METADATA_TIMEOUT,
            context='connection test',
        )
        try:
            payload = response.json()
        except Exception as exc:
            raise PaperlessPermanentError(
                "Target URL did not return a valid Paperless-ngx JSON response."
            ) from exc

        if not isinstance(payload, dict) or 'results' not in payload:
            raise PaperlessPermanentError(
                "Target URL does not appear to be a Paperless-ngx API endpoint."
            )
        return {'ok': True, 'tag_count': int(payload.get('count', 0))}

    def list_taxonomy(
        self,
        resource: TaxonomyResource,
        *,
        query: str = '',
        max_items: int = 500,
    ) -> list[dict[str, Any]]:
        """
        Lists correspondents, document_types, or tags from Paperless-ngx.
        Always constructs explicit `?page=<n>` URLs against the validated base_url
        instead of following server-supplied `next` links.
        """
        if resource not in ('correspondents', 'document_types', 'tags'):
            raise PaperlessPermanentError(f"Unsupported Paperless resource: {resource}")

        items: list[dict[str, Any]] = []
        page = 1
        page_size = 100
        max_pages = max(1, (max_items + page_size - 1) // page_size)

        while page <= max_pages and len(items) < max_items:
            params: dict[str, Any] = {
                'page': page,
                'page_size': page_size,
                'ordering': 'name',
            }
            cleaned_query = (query or '').strip()
            if cleaned_query:
                params['name__icontains'] = cleaned_query

            response = self._request(
                'GET',
                f'/api/{resource}/',
                params=params,
                timeout=PAPERLESS_METADATA_TIMEOUT,
                context=f'listing {resource}',
            )
            try:
                payload = response.json()
            except Exception as exc:
                raise PaperlessPermanentError(f"Invalid JSON returned while listing {resource}.") from exc

            results = payload.get('results') if isinstance(payload, dict) else None
            if not isinstance(results, list):
                raise PaperlessPermanentError(f"Unexpected Paperless-ngx response format for {resource}.")

            for entry in results:
                if not isinstance(entry, dict):
                    continue
                entry_id = entry.get('id')
                entry_name = entry.get('name')
                if isinstance(entry_id, int) and isinstance(entry_name, str):
                    item: dict[str, Any] = {'id': entry_id, 'name': entry_name}
                    if resource == 'tags' and isinstance(entry.get('color'), str):
                        item['color'] = entry['color']
                    items.append(item)
                    if len(items) >= max_items:
                        break

            if not payload.get('next') or len(results) < page_size:
                break
            page += 1

        return items

    def post_document(
        self,
        *,
        file_obj: IO[bytes],
        file_name: str,
        content_type: str = 'application/pdf',
        title: str | None = None,
        created: str | None = None,
        correspondent_id: int | None = None,
        document_type_id: int | None = None,
        tag_ids: list[int] | None = None,
    ) -> str:
        """
        Uploads an untouched original file binary to Paperless-ngx and returns the Paperless task UUID.
        """
        data: dict[str, str | list[str]] = {}
        if title and title.strip():
            data['title'] = title.strip()[:128]
        if created and created.strip():
            data['created'] = created.strip()
        if correspondent_id is not None:
            data['correspondent'] = str(correspondent_id)
        if document_type_id is not None:
            data['document_type'] = str(document_type_id)
        if tag_ids:
            data['tags'] = [str(tid) for tid in tag_ids]

        safe_name = (file_name or 'document.pdf').replace('\r', '').replace('\n', '')
        safe_content_type = (content_type or 'application/octet-stream').split(';')[0].strip() or 'application/octet-stream'
        files = [('document', (safe_name, file_obj, safe_content_type))]

        response = self._request(
            'POST',
            '/api/documents/post_document/',
            data=data,
            files=files,
            timeout=PAPERLESS_UPLOAD_TIMEOUT,
            context='document upload',
        )

        task_id = ''
        try:
            parsed = response.json()
            if isinstance(parsed, str):
                task_id = parsed.strip()
            elif isinstance(parsed, dict) and parsed.get('task_id'):
                task_id = str(parsed['task_id']).strip()
        except Exception:
            task_id = response.text.strip().strip('"').strip("'")

        if not task_id:
            raise PaperlessPermanentError("Paperless-ngx did not return a task ID after upload.")
        return task_id

    def get_task_status(
        self,
        task_id: str,
        *,
        short_timeout: bool = False,
    ) -> dict[str, Any] | None:
        """
        Polls Paperless-ngx `GET /api/tasks/?task_id=<uuid>`.
        Returns normalized `{status, related_document, result}` or None if not yet indexed.
        """
        cleaned_task_id = (task_id or '').strip()
        if not cleaned_task_id:
            return None

        qs = urlencode({'task_id': cleaned_task_id})
        response = self._request(
            'GET',
            f'/api/tasks/?{qs}',
            timeout=PAPERLESS_SYNC_TIMEOUT if short_timeout else PAPERLESS_METADATA_TIMEOUT,
            context='task status lookup',
        )
        try:
            payload = response.json()
        except Exception as exc:
            raise PaperlessPermanentError("Paperless-ngx returned invalid JSON for task status.") from exc

        records: list[Any]
        if isinstance(payload, list):
            records = payload
        elif isinstance(payload, dict) and isinstance(payload.get('results'), list):
            records = payload['results']
        else:
            return None

        if not records:
            return None

        # Find exact matching task_id record if multiple exist
        match = None
        for rec in records:
            if isinstance(rec, dict) and str(rec.get('task_id') or '').strip() == cleaned_task_id:
                match = rec
                break
        if match is None and isinstance(records[0], dict):
            match = records[0]
        if not isinstance(match, dict):
            return None

        # Support both Paperless-ngx v2.x (`related_document`) and v3.x API v10
        # (`result_data.document_id` / `related_document_ids`).
        doc_candidates: list[Any] = []
        if match.get('related_document') is not None:
            doc_candidates.append(match.get('related_document'))
        result_data = match.get('result_data')
        if isinstance(result_data, dict) and result_data.get('document_id') is not None:
            doc_candidates.append(result_data.get('document_id'))
        related_ids = match.get('related_document_ids')
        if isinstance(related_ids, list) and related_ids:
            doc_candidates.append(related_ids[0])

        related_doc_id: int | None = None
        for candidate in doc_candidates:
            if candidate is None or isinstance(candidate, bool):
                continue
            raw_str = str(candidate).strip()
            if not raw_str:
                continue
            try:
                parsed_id = int(raw_str)
                if parsed_id > 0:
                    related_doc_id = parsed_id
                    break
            except (TypeError, ValueError):
                continue

        raw_status = str(match.get('status') or '').strip().upper()
        if raw_status == 'FAILED':
            raw_status = 'FAILURE'

        result_text = ''
        for text_candidate in (
            match.get('result'),
            match.get('result_message'),
            match.get('error'),
            result_data.get('error') if isinstance(result_data, dict) else None,
            result_data.get('message') if isinstance(result_data, dict) else None,
            result_data.get('detail') if isinstance(result_data, dict) else None,
        ):
            if text_candidate is not None and str(text_candidate).strip():
                result_text = str(text_candidate)
                break

        return {
            'status': raw_status,
            'related_document': related_doc_id,
            'result': sanitize_error_message(result_text, self.api_token, max_length=1000),
        }
