import hashlib
import logging
import secrets
import tempfile
from datetime import timedelta
from urllib.parse import quote, unquote, urlencode, urljoin, urlparse, urlunsplit

import httpx
from defusedxml import DefusedXmlException
from defusedxml import ElementTree as ET
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

from core.services import get_dynamic_setting
from .base import BaseCloudProvider, CloudProviderError

logger = logging.getLogger(__name__)

NEXTCLOUD_HTTP_TIMEOUT = httpx.Timeout(connect=10.0, read=60.0, write=60.0, pool=10.0)
MAX_REMOTE_PATH_LENGTH = 1024


class NextcloudProvider(BaseCloudProvider):
    """Nextcloud integration."""
    PROVIDER_NAME = 'nextcloud'

    def __init__(self, connection=None):
        super().__init__(connection)
        self.host = get_dynamic_setting('NEXT_CLOUD_HOST')
        self.client_id = get_dynamic_setting('NEXT_CLOUD_CLIENT_ID')
        self.client_secret = get_dynamic_setting('NEXT_CLOUD_CLIENT_SECRET')
        if not all([self.host, self.client_id, self.client_secret]):
            raise CloudProviderError("Nextcloud API credentials are not configured in settings.py.")
        self._get_parsed_host()

    def _get_parsed_host(self):
        parsed = urlparse(str(self.host).strip())
        if (
            parsed.scheme not in ('http', 'https')
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise CloudProviderError("Invalid Nextcloud host configuration.")
        decoded_host_path = unquote(parsed.path)
        if self._has_control_or_unsafe_chars(decoded_host_path) or '\\' in decoded_host_path:
            raise CloudProviderError("Invalid Nextcloud host configuration.")
        for seg in decoded_host_path.strip('/').split('/'):
            if seg in ('.', '..'):
                raise CloudProviderError("Invalid Nextcloud host configuration.")
        return parsed

    @staticmethod
    def _has_control_or_unsafe_chars(value: str) -> bool:
        return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)

    def _validate_user_id(self, user_id) -> str:
        if not isinstance(user_id, str) or not user_id.strip():
            raise CloudProviderError("Could not determine Nextcloud user ID.")
        if (
            self._has_control_or_unsafe_chars(user_id)
            or '/' in user_id
            or '\\' in user_id
            or user_id in ('.', '..')
        ):
            raise CloudProviderError("Invalid Nextcloud user ID.")
        return user_id

    def _validate_file_name(self, file_name: str) -> str:
        if not isinstance(file_name, str) or not file_name.strip():
            raise CloudProviderError("Invalid Nextcloud file name.")
        if (
            self._has_control_or_unsafe_chars(file_name)
            or '/' in file_name
            or '\\' in file_name
            or file_name in ('.', '..')
        ):
            raise CloudProviderError("Invalid Nextcloud file name.")
        return file_name

    def _resolve_safe_webdav_url(
        self,
        user_id: str,
        raw_path: str,
        *,
        allow_relative: bool,
        allow_root: bool,
        extra_file_name: str | None = None,
    ) -> tuple[str, str]:
        """
        Validates a WebDAV path strictly against the authenticated Nextcloud user's
        file root and rebuilds a same-origin URL bound to `self.host`.
        Returns `(url, encoded_path)`.
        """
        parsed_host = self._get_parsed_host()
        validated_user_id = self._validate_user_id(user_id)

        if not isinstance(raw_path, str) or not raw_path:
            raise CloudProviderError("Invalid Nextcloud WebDAV path.")

        if (
            self._has_control_or_unsafe_chars(raw_path)
            or '\\' in raw_path
            or '?' in raw_path
            or '#' in raw_path
            or '://' in raw_path
            or raw_path.startswith('//')
            or raw_path.startswith('@')
        ):
            raise CloudProviderError("Invalid Nextcloud WebDAV path.")

        if not raw_path.startswith('/'):
            if not allow_relative or '@' in raw_path or ':' in raw_path:
                raise CloudProviderError("Invalid Nextcloud WebDAV path.")

        # Reject single- and multi-encoded traversal segments or control/backslash characters.
        decoded_layer = raw_path
        stabilized = False
        for _ in range(3):
            next_layer = unquote(decoded_layer)
            if self._has_control_or_unsafe_chars(next_layer) or '\\' in next_layer:
                raise CloudProviderError("Invalid Nextcloud WebDAV path.")
            for seg in next_layer.split('/'):
                if seg in ('.', '..'):
                    raise CloudProviderError("Invalid Nextcloud WebDAV path.")
            if next_layer == decoded_layer:
                stabilized = True
                break
            decoded_layer = next_layer
        if not stabilized and unquote(decoded_layer) != decoded_layer:
            raise CloudProviderError("Invalid Nextcloud WebDAV path.")

        host_segments = [unquote(seg) for seg in parsed_host.path.strip('/').split('/') if seg]
        base_segments = host_segments + ['remote.php', 'dav', 'files', validated_user_id]

        decoded_once = unquote(raw_path)
        path_segments = [seg for seg in decoded_once.split('/') if seg]

        if raw_path == '/' and allow_relative and allow_root:
            target_segments = list(base_segments)
        elif raw_path.startswith('/'):
            if path_segments[:len(base_segments)] != base_segments:
                raise CloudProviderError("Nextcloud path is outside the user's WebDAV root.")
            if not allow_root and len(path_segments) <= len(base_segments):
                raise CloudProviderError("Nextcloud file path must reference a file inside the user's WebDAV root.")
            target_segments = path_segments
        else:
            target_segments = base_segments + path_segments

        if extra_file_name is not None:
            validated_file_name = self._validate_file_name(extra_file_name)
            target_segments = target_segments + [validated_file_name]

        encoded_path = '/' + '/'.join(quote(seg, safe='') for seg in target_segments)
        final_url = urlunsplit((parsed_host.scheme, parsed_host.netloc, encoded_path, '', ''))

        final_parsed = urlparse(final_url)
        if final_parsed.scheme != parsed_host.scheme or final_parsed.netloc != parsed_host.netloc:
            raise CloudProviderError("Resolved Nextcloud URL does not match configured host.")

        return final_url, encoded_path

    def _get_redirect_uri(self):
        return urljoin(settings.SITE_DOMAIN, "auth/nextcloud/callback")

    def get_authorization_url(self):
        state = secrets.token_urlsafe(16)
        redirect_uri = self._get_redirect_uri()

        params = {
            'client_id': self.client_id,
            'response_type': 'code',
            'redirect_uri': redirect_uri,
            'state': state,
        }
        auth_url = f"{self.host.rstrip('/')}/apps/oauth2/authorize?{urlencode(params)}"
        return auth_url, state

    def handle_callback(self, code):
        redirect_uri = self._get_redirect_uri()
        token_url = f"{self.host.rstrip('/')}/apps/oauth2/api/v1/token"

        data = {
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': redirect_uri,
        }

        try:
            with httpx.Client(follow_redirects=False, timeout=15.0) as client:
                response = client.post(
                    token_url,
                    data=data,
                    auth=(self.client_id, self.client_secret)
                )
                response.raise_for_status()
                token_data = response.json()

                expires_in = token_data.get('expires_in')
                expires_at = timezone.now() + timedelta(seconds=expires_in) if expires_in else None

                return {
                    'access_token': token_data['access_token'],
                    'refresh_token': token_data.get('refresh_token'),
                    'expires_at': expires_at,
                }
        except httpx.HTTPStatusError as e:
            logger.error(f"Nextcloud token exchange failed: {e.response.status_code} - {e.response.text}")
            raise CloudProviderError("Failed to get token from Nextcloud.")
        except Exception as e:
            raise CloudProviderError(f"Nextcloud OAuth callback error: {e}")

    def _refresh_token(self):
        """Manually refreshes the Nextcloud access token."""
        if not self.connection or not self.connection.refresh_token:
            raise CloudProviderError("Cannot refresh token without a refresh token.")

        token_url = f"{self.host.rstrip('/')}/apps/oauth2/api/v1/token"
        data = {
            'grant_type': 'refresh_token',
            'refresh_token': self.connection.refresh_token,
        }
        try:
            with httpx.Client(follow_redirects=False, timeout=15.0) as client:
                response = client.post(
                    token_url,
                    data=data,
                    auth=(self.client_id, self.client_secret)
                )
                response.raise_for_status()
                token_data = response.json()

                self.connection.access_token = token_data['access_token']
                if 'expires_in' in token_data:
                    self.connection.expires_at = timezone.now() + timedelta(seconds=token_data['expires_in'])

                self.connection.save(update_fields=['access_token', 'expires_at'])
                logger.info(f"Refreshed Nextcloud token for connection {self.connection.id}")

        except httpx.HTTPError as e:
            logger.error(f"Nextcloud token refresh failed: {e}")
            raise CloudProviderError("Failed to refresh Nextcloud token.")

    def _get_client(self):
        if not self.connection:
            raise CloudProviderError("No connection provided for Nextcloud client.")

        if self.connection.refresh_token and self.connection.expires_at:
            # Refresh if token expires in the next 5 minutes
            if self.connection.expires_at < timezone.now() + timedelta(minutes=5):
                self._refresh_token()

        headers = {
            'Authorization': f'Bearer {self.connection.access_token}',
            'OCS-APIRequest': 'true',
        }
        return httpx.Client(
            headers=headers,
            follow_redirects=False,
            timeout=NEXTCLOUD_HTTP_TIMEOUT,
        )

    def get_user_info(self):
        if not self.connection:
            raise CloudProviderError("Connection is required to retrieve user info.")

        cache_key = None
        if self.connection.id and self.connection.access_token:
            token_fp = hashlib.sha256(self.connection.access_token.encode('utf-8')).hexdigest()[:12]
            cache_key = f"nextcloud_user_info_{self.connection.id}_{token_fp}"
            cached_info = cache.get(cache_key)
            if cached_info:
                return cached_info

        user_info_url = f"{self.host.rstrip('/')}/ocs/v2.php/cloud/user?format=json"
        with self._get_client() as client:
            try:
                response = client.get(user_info_url)
                response.raise_for_status()
                data = response.json()
                user_data = data.get('ocs', {}).get('data', {})
                user_info = {
                    'email': user_data.get('email'),
                    'user_id': user_data.get('id'),
                }
                # Cache user info for 1 hour scoped to saved connection + token fingerprint
                if cache_key:
                    cache.set(cache_key, user_info, timeout=3600)
                return user_info
            except httpx.HTTPError as e:
                logger.error(f"Nextcloud get_user_info failed: {e}")
                raise CloudProviderError(f"Nextcloud get_user_info failed: {e}")

    def list_files(self, path='/'):
        # For Nextcloud, we need the user_id to build and confine the WebDAV URL.
        user_info = self.get_user_info()
        user_id = user_info.get('user_id')
        webdav_url, encoded_path = self._resolve_safe_webdav_url(
            user_id,
            path,
            allow_relative=True,
            allow_root=True,
        )
        propfind_url = webdav_url.rstrip('/') + '/'
        base_href_decoded = unquote(encoded_path).rstrip('/')

        with self._get_client() as client:
            try:
                # PROPFIND is a WebDAV method to get properties of resources.
                response = client.request('PROPFIND', propfind_url, headers={'Depth': '1'})
                response.raise_for_status()

                root = ET.fromstring(response.content)
                items = []
                ns = {'d': 'DAV:'}

                for resp in root.findall('d:response', ns):
                    href_el = resp.find('d:href', ns)
                    propstat = resp.find('d:propstat', ns)
                    if href_el is None or not href_el.text or propstat is None:
                        continue
                    prop = propstat.find('d:prop', ns)
                    if prop is None:
                        continue

                    href = href_el.text
                    # Skip the folder itself (compare decoded paths so sub-delimiter encoding matches)
                    if unquote(href).rstrip('/') == base_href_decoded:
                        continue

                    name = unquote(href.strip('/').split('/')[-1])
                    resourcetype = prop.find('d:resourcetype', ns)
                    is_folder = (
                        resourcetype is not None
                        and resourcetype.find('d:collection', ns) is not None
                    )
                    size_el = prop.find('d:getcontentlength', ns)
                    size = None
                    if size_el is not None and size_el.text:
                        try:
                            size = int(size_el.text)
                        except (TypeError, ValueError):
                            size = None

                    items.append({
                        'id': href,  # Use full path as ID
                        'name': name,
                        'type': 'folder' if is_folder else 'file',
                        'path': href,
                        'size': size if not is_folder else None,
                    })
                return items
            except (httpx.HTTPError, ET.ParseError, DefusedXmlException) as e:
                logger.error(f"Nextcloud list_files failed: {e}")
                raise CloudProviderError(f"Nextcloud list_files failed: {e}")

    def download_file(self, file_id):
        # file_id must be a full WebDAV path confined to the authenticated user's files root.
        user_info = self.get_user_info()
        user_id = user_info.get('user_id')
        download_url, encoded_path = self._resolve_safe_webdav_url(
            user_id,
            file_id,
            allow_relative=False,
            allow_root=False,
        )

        max_size_mb = get_dynamic_setting('CLOUD_IMPORT_MAX_SIZE_MB')
        max_size_bytes = int(max_size_mb) * 1024 * 1024 if max_size_mb and int(max_size_mb) > 0 else None

        with self._get_client() as client:
            try:
                with client.stream('GET', download_url) as response:
                    response.raise_for_status()
                    file_name = unquote(encoded_path.strip('/').split('/')[-1])
                    etag_or_rev = response.headers.get('etag', '').strip('"')

                    declared_size = 0
                    raw_content_length = response.headers.get('content-length')
                    if raw_content_length:
                        try:
                            declared_size = int(raw_content_length)
                        except (TypeError, ValueError):
                            declared_size = 0

                    if max_size_bytes and declared_size > max_size_bytes:
                        raise CloudProviderError(
                            f"File size exceeds the {max_size_mb}MB limit for imports."
                        )

                    # Use a spooled temporary file to avoid loading large files into memory.
                    # It spills to disk if the file is larger than 5MB.
                    content = tempfile.SpooledTemporaryFile(max_size=5 * 1024 * 1024)
                    total_bytes = 0
                    try:
                        for chunk in response.iter_bytes(chunk_size=65536):
                            total_bytes += len(chunk)
                            if max_size_bytes and total_bytes > max_size_bytes:
                                raise CloudProviderError(
                                    f"File size exceeds the {max_size_mb}MB limit for imports."
                                )
                            content.write(chunk)
                    except Exception:
                        content.close()
                        raise

                    content.seek(0)

                    return {
                        'name': file_name,
                        'size': total_bytes,
                        'content': content,
                        'etag_or_rev': etag_or_rev,
                    }
            except httpx.HTTPError as e:
                logger.error(f"Nextcloud download failed: {e}")
                raise CloudProviderError(f"Nextcloud download failed: {e}")

    def revoke_token(self):
        if not self.connection or not self.connection.access_token:
            return
        token_url = f"{self.host.rstrip('/')}/apps/oauth2/api/v1/token/revoke"
        data = {
            'token': self.connection.refresh_token or self.connection.access_token,
            'token_type_hint': 'refresh_token' if self.connection.refresh_token else 'access_token'
        }
        try:
            with httpx.Client(follow_redirects=False, timeout=5.0) as client:
                response = client.post(
                    token_url,
                    data=data,
                    auth=(self.client_id, self.client_secret)
                )
                if response.status_code < 400:
                    logger.info(f"Successfully revoked Nextcloud token for connection {self.connection.id}")
                else:
                    logger.warning(f"Nextcloud token revocation returned status: {response.status_code}")
        except Exception as e:
            logger.warning(f"Failed to revoke Nextcloud token: {e}")

    def upload_file(self, file_obj, file_name, folder_id) -> str:
        user_info = self.get_user_info()
        user_id = user_info.get('user_id')
        raw_folder = (folder_id.strip() or '/') if isinstance(folder_id, str) else ''
        upload_url, encoded_path = self._resolve_safe_webdav_url(
            user_id,
            raw_folder,
            allow_relative=True,
            allow_root=True,
            extra_file_name=file_name,
        )
        if len(encoded_path) > MAX_REMOTE_PATH_LENGTH:
            raise CloudProviderError("Resolved Nextcloud upload path exceeds the maximum supported length.")

        with self._get_client() as client:
            try:
                file_obj.seek(0)
                response = client.put(upload_url, content=file_obj)
                response.raise_for_status()
                return encoded_path
            except httpx.HTTPError as e:
                logger.error(f"Nextcloud upload failed: {e}")
                raise CloudProviderError(f"Nextcloud upload failed: {e}")
