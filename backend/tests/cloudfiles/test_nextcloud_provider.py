import io
from contextlib import contextmanager
from unittest.mock import MagicMock, patch
import httpx
import pytest
from django.core.cache import cache

from cloudfiles.models import CloudConnection
from cloudfiles.providers.base import CloudProviderError
from cloudfiles.providers.nextcloud import NextcloudProvider

pytestmark = pytest.mark.django_db


def _make_provider(user, host="https://nextcloud.example.com"):
    connection = CloudConnection.objects.create(
        user=user,
        provider="nextcloud",
        email="alice@example.com",
        access_token="nc-access-token-value",
    )

    def _dynamic_setting(key):
        return {
            "NEXT_CLOUD_HOST": host,
            "NEXT_CLOUD_CLIENT_ID": "nc-client-id",
            "NEXT_CLOUD_CLIENT_SECRET": "nc-client-secret",
            "CLOUD_IMPORT_MAX_SIZE_MB": 1,
        }.get(key)

    return connection, _dynamic_setting


class TestNextcloudProviderValidation:
    """Behavioral tests for Nextcloud WebDAV URL validation, streaming limits, and safe XML parsing."""

    @pytest.mark.parametrize(
        "raw_file_id",
        [
            "@external.example/file.pdf",
            "@169.254.169.254/latest/meta-data/",
            "https://external.example/file.pdf",
            "//external.example/file.pdf",
            ":8443/remote.php/dav/files/alice/file.pdf",
        ],
    )
    def test_download_file_rejects_authority_override_and_external_hosts(self, user, raw_file_id):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError):
                    provider.download_file(raw_file_id)
                mock_get_client.assert_not_called()

    @pytest.mark.parametrize(
        "raw_file_id",
        [
            "/ocs/v2.php/cloud/user",
            "/remote.php/dav/files/bob/report.pdf",
            "/remote.php/dav/files/alice/../bob/report.pdf",
            "/remote.php/dav/files/alice/%2e%2e/bob/report.pdf",
            "/remote.php/dav/files/alice/%252e%252e/bob/report.pdf",
            "/remote.php/dav/files/alice/folder\\..\\bob\\report.pdf",
            "/remote.php/dav/files/alice/report.pdf\x00.txt",
            "/remote.php/dav/files/alice/report.pdf?download=1",
            "/remote.php/dav/files/alice/report.pdf#section",
        ],
    )
    def test_download_file_rejects_non_webdav_paths_and_traversal(self, user, raw_file_id):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError):
                    provider.download_file(raw_file_id)
                mock_get_client.assert_not_called()

    @pytest.mark.parametrize(
        "raw_path",
        [
            "../bob",
            "/remote.php/dav/files/bob/",
            "/remote.php/dav/files/alice/../bob",
            "/remote.php/dav/files/alice/%2e%2e/bob",
            "@external.example/remote.php/dav/files/alice/",
            "https://external.example/remote.php/dav/files/alice/",
        ],
    )
    def test_list_files_rejects_traversal_and_cross_user_paths(self, user, raw_path):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError):
                    provider.list_files(raw_path)
                mock_get_client.assert_not_called()

    @pytest.mark.parametrize(
        "folder_id,file_name",
        [
            ("/remote.php/dav/files/bob", "doc.pdf"),
            ("../bob", "doc.pdf"),
            ("@external.example/remote.php/dav/files/alice", "doc.pdf"),
            ("/remote.php/dav/files/alice/Reports", "../doc.pdf"),
            ("/remote.php/dav/files/alice/Reports", "nested/doc.pdf"),
            ("/remote.php/dav/files/alice/Reports", ".."),
        ],
    )
    def test_upload_file_rejects_traversal_and_invalid_filenames(self, user, folder_id, file_name):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError):
                    provider.upload_file(io.BytesIO(b"hello"), file_name, folder_id)
                mock_get_client.assert_not_called()

    def test_download_file_enforces_streaming_max_size_limit(self, user):
        connection, setting_fn = _make_provider(user)
        chunks_yielded = 0

        def _large_chunks(*_args, **_kwargs):
            nonlocal chunks_yielded
            for _ in range(10):
                chunks_yielded += 1
                yield b"a" * (256 * 1024)  # 256 KB per chunk -> 2.5 MB total (> 1 MB cap)

        mock_response = MagicMock()
        mock_response.headers = {"content-length": "100", "etag": '"etag-1"'}
        mock_response.raise_for_status = MagicMock()
        mock_response.iter_bytes = _large_chunks

        @contextmanager
        def _stream(*_args, **_kwargs):
            yield mock_response

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.stream.side_effect = _stream

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                with pytest.raises(CloudProviderError, match="exceed"):
                    provider.download_file("/remote.php/dav/files/alice/large.pdf")
                # Must stop reading shortly after exceeding the 1 MB threshold instead of reading all 10 chunks
                assert chunks_yielded < 10

    def test_list_files_rejects_xml_doctype_and_entity_declarations(self, user):
        connection, setting_fn = _make_provider(user)
        xml_with_doctype = (
            b'<?xml version="1.0"?>'
            b'<!DOCTYPE foo [<!ENTITY x "expanded">]>'
            b'<d:multistatus xmlns:d="DAV:"><d:response><d:href>/remote.php/dav/files/alice/&x;</d:href></d:response></d:multistatus>'
        )

        mock_response = MagicMock()
        mock_response.content = xml_with_doctype
        mock_response.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.request.return_value = mock_response

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                with pytest.raises(CloudProviderError):
                    provider.list_files("/")

    def test_valid_webdav_operations_succeed_for_root_and_subpath_hosts(self, user):
        connection, setting_fn = _make_provider(user, host="https://cloud.example.com/nextcloud")
        valid_xml = (
            b'<?xml version="1.0"?>'
            b'<d:multistatus xmlns:d="DAV:">'
            b'<d:response>'
            b'<d:href>/nextcloud/remote.php/dav/files/alice/Reports/</d:href>'
            b'<d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat>'
            b'</d:response>'
            b'<d:response>'
            b'<d:href>/nextcloud/remote.php/dav/files/alice/Reports/Q1%20Plan.pdf</d:href>'
            b'<d:propstat><d:prop><d:resourcetype/><d:getcontentlength>512</d:getcontentlength></d:prop></d:propstat>'
            b'</d:response>'
            b'</d:multistatus>'
        )

        mock_list_resp = MagicMock()
        mock_list_resp.content = valid_xml
        mock_list_resp.raise_for_status = MagicMock()

        mock_dl_resp = MagicMock()
        mock_dl_resp.headers = {"content-length": "5", "etag": '"rev-1"'}
        mock_dl_resp.raise_for_status = MagicMock()
        mock_dl_resp.iter_bytes.return_value = [b"hello"]

        @contextmanager
        def _stream(method, url, **_kwargs):
            assert method == "GET"
            assert url == "https://cloud.example.com/nextcloud/remote.php/dav/files/alice/Reports/Q1%20Plan.pdf"
            yield mock_dl_resp

        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.request.return_value = mock_list_resp
        mock_client.stream.side_effect = _stream
        mock_client.put.return_value = mock_put_resp

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                items = provider.list_files("/nextcloud/remote.php/dav/files/alice/Reports")
                assert len(items) == 1
                assert items[0]["name"] == "Q1 Plan.pdf"

                downloaded = provider.download_file("/nextcloud/remote.php/dav/files/alice/Reports/Q1%20Plan.pdf")
                assert downloaded["name"] == "Q1 Plan.pdf"
                assert downloaded["size"] == 5
                assert downloaded["content"].read() == b"hello"
                downloaded["content"].close()

                uploaded_path = provider.upload_file(
                    io.BytesIO(b"summary"),
                    "Q1 Summary.pdf",
                    "/nextcloud/remote.php/dav/files/alice/Reports",
                )
                assert uploaded_path == "/nextcloud/remote.php/dav/files/alice/Reports/Q1%20Summary.pdf"
                mock_client.put.assert_called_once()
                put_url = mock_client.put.call_args[0][0]
                assert put_url == "https://cloud.example.com/nextcloud/remote.php/dav/files/alice/Reports/Q1%20Summary.pdf"

    def test_get_user_info_bypasses_cache_for_unsaved_connection_and_refreshes_on_token_change(self, user):
        cache.clear()
        saved_conn, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            # Two unsaved connections (id=None) must never share a cache entry
            unsaved_a = CloudConnection(id=None, user=user, provider="nextcloud", access_token="token-a")
            unsaved_b = CloudConnection(id=None, user=user, provider="nextcloud", access_token="token-b")

            resp_a = MagicMock()
            resp_a.json.return_value = {"ocs": {"data": {"id": "alice", "email": "alice@example.com"}}}
            resp_b = MagicMock()
            resp_b.json.return_value = {"ocs": {"data": {"id": "bob", "email": "bob@example.com"}}}

            mock_client = MagicMock()
            mock_client.__enter__.return_value = mock_client
            mock_client.__exit__.return_value = False
            mock_client.get.side_effect = [resp_a, resp_b]

            provider_a = NextcloudProvider(unsaved_a)
            provider_b = NextcloudProvider(unsaved_b)
            with (
                patch.object(provider_a, "_get_client", return_value=mock_client),
                patch.object(provider_b, "_get_client", return_value=mock_client),
            ):
                assert provider_a.get_user_info() == {"user_id": "alice", "email": "alice@example.com"}
                assert provider_b.get_user_info() == {"user_id": "bob", "email": "bob@example.com"}

            # Saved connection refreshes user_id immediately when access_token changes on reconnect
            saved_conn.access_token = "token-old"
            saved_conn.save(update_fields=["access_token"])
            mock_client.get.side_effect = [resp_a, resp_b]
            provider = NextcloudProvider(saved_conn)
            with patch.object(provider, "_get_client", return_value=mock_client):
                assert provider.get_user_info()["user_id"] == "alice"
                # Same token hits cache (no second HTTP call)
                assert provider.get_user_info()["user_id"] == "alice"
                assert mock_client.get.call_count == 3  # 2 from unsaved + 1 from saved old token

                # Reconnect with new access token refreshes user_id
                saved_conn.access_token = "token-new"
                saved_conn.save(update_fields=["access_token"])
                assert provider.get_user_info()["user_id"] == "bob"
                assert mock_client.get.call_count == 4

    def test_list_files_excludes_self_folder_with_sub_delimiters_and_uses_trailing_slash(self, user):
        connection, setting_fn = _make_provider(user)
        xml_body = (
            b'<?xml version="1.0"?>'
            b'<d:multistatus xmlns:d="DAV:">'
            b'<d:response>'
            b'<d:href>/remote.php/dav/files/alice@example.com/Reports%20(2026)/</d:href>'
            b'<d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat>'
            b'</d:response>'
            b'<d:response>'
            b'<d:href>/remote.php/dav/files/alice@example.com/Reports%20(2026)/summary.pdf</d:href>'
            b'<d:propstat><d:prop><d:resourcetype/><d:getcontentlength>not-a-number</d:getcontentlength></d:prop></d:propstat>'
            b'</d:response>'
            b'</d:multistatus>'
        )

        mock_resp = MagicMock()
        mock_resp.content = xml_body
        mock_resp.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.request.return_value = mock_resp

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(
                    provider,
                    "get_user_info",
                    return_value={"user_id": "alice@example.com", "email": "alice@example.com"},
                ),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                items = provider.list_files("/remote.php/dav/files/alice@example.com/Reports%20(2026)")
                assert len(items) == 1
                assert items[0]["name"] == "summary.pdf"
                assert items[0]["size"] is None
                # PROPFIND URL includes trailing slash to prevent directory redirect
                propfind_url = mock_client.request.call_args[0][1]
                assert propfind_url.endswith("/")

    @pytest.mark.parametrize("folder_id", ["", "/", "   "])
    def test_upload_file_supports_empty_and_root_folder_ids(self, user, folder_id):
        connection, setting_fn = _make_provider(user)
        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.put.return_value = mock_put_resp

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                result = provider.upload_file(io.BytesIO(b"data"), "export.pdf", folder_id)
                assert result == "/remote.php/dav/files/alice/export.pdf"
                assert mock_client.put.call_args[0][0] == "https://nextcloud.example.com/remote.php/dav/files/alice/export.pdf"

    def test_client_disables_redirects_and_download_rejects_oversize_content_length_and_bare_root(self, user):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with patch("cloudfiles.providers.nextcloud.httpx.Client") as mock_client_cls:
                provider._get_client()
                assert mock_client_cls.call_args.kwargs.get("follow_redirects") is False

            # 302 redirect raises CloudProviderError
            redirect_req = httpx.Request("GET", "https://nextcloud.example.com/remote.php/dav/files/alice/doc.pdf")
            redirect_resp = httpx.Response(302, headers={"Location": "https://other.example/doc.pdf"}, request=redirect_req)

            @contextmanager
            def _redirect_stream(*_args, **_kwargs):
                yield redirect_resp

            mock_redirect_client = MagicMock()
            mock_redirect_client.__enter__.return_value = mock_redirect_client
            mock_redirect_client.__exit__.return_value = False
            mock_redirect_client.stream.side_effect = _redirect_stream

            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_redirect_client),
            ):
                with pytest.raises(CloudProviderError):
                    provider.download_file("/remote.php/dav/files/alice/doc.pdf")

            # Oversized Content-Length rejected before iterating stream chunks
            mock_oversize_resp = MagicMock()
            mock_oversize_resp.headers = {"content-length": str(2 * 1024 * 1024)}
            mock_oversize_resp.raise_for_status = MagicMock()

            @contextmanager
            def _oversize_stream(*_args, **_kwargs):
                yield mock_oversize_resp

            mock_oversize_client = MagicMock()
            mock_oversize_client.__enter__.return_value = mock_oversize_client
            mock_oversize_client.__exit__.return_value = False
            mock_oversize_client.stream.side_effect = _oversize_stream

            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_oversize_client),
            ):
                with pytest.raises(CloudProviderError, match="exceed"):
                    provider.download_file("/remote.php/dav/files/alice/huge.pdf")
                mock_oversize_resp.iter_bytes.assert_not_called()

            # Bare WebDAV root paths rejected on download_file
            for bare_root in ("/remote.php/dav/files/alice", "/remote.php/dav/files/alice/"):
                with (
                    patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                    patch.object(provider, "_get_client") as mock_get_client,
                ):
                    with pytest.raises(CloudProviderError):
                        provider.download_file(bare_root)
                    mock_get_client.assert_not_called()

    @pytest.mark.parametrize("bad_user_id", ["../bob", "alice/bob", "alice\\bob", ".", "..", ""])
    def test_invalid_user_id_and_invalid_host_rejected(self, user, bad_user_id):
        connection, setting_fn = _make_provider(user)

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": bad_user_id}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError):
                    provider.list_files("/")
                mock_get_client.assert_not_called()

        bad_host_fn = lambda k: {
            "NEXT_CLOUD_HOST": "ftp://invalid.example.com",
            "NEXT_CLOUD_CLIENT_ID": "nc-client-id",
            "NEXT_CLOUD_CLIENT_SECRET": "nc-client-secret",
        }.get(k)
        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=bad_host_fn):
            with pytest.raises(CloudProviderError):
                NextcloudProvider(connection)

    def test_encoded_installation_subpath_is_encoded_once_without_double_encoding(self, user):
        connection, setting_fn = _make_provider(user, host="https://cloud.example.com/next%20cloud")
        valid_xml = (
            b'<?xml version="1.0"?>'
            b'<d:multistatus xmlns:d="DAV:">'
            b'<d:response>'
            b'<d:href>/next%20cloud/remote.php/dav/files/alice/</d:href>'
            b'<d:propstat><d:prop><d:resourcetype><d:collection/></d:resourcetype></d:prop></d:propstat>'
            b'</d:response>'
            b'<d:response>'
            b'<d:href>/next%20cloud/remote.php/dav/files/alice/Q1%20Plan.pdf</d:href>'
            b'<d:propstat><d:prop><d:resourcetype/><d:getcontentlength>12</d:getcontentlength></d:prop></d:propstat>'
            b'</d:response>'
            b'</d:multistatus>'
        )

        mock_list_resp = MagicMock()
        mock_list_resp.content = valid_xml
        mock_list_resp.raise_for_status = MagicMock()

        mock_dl_resp = MagicMock()
        mock_dl_resp.headers = {"content-length": "5", "etag": '"rev-2"'}
        mock_dl_resp.raise_for_status = MagicMock()
        mock_dl_resp.iter_bytes.return_value = [b"hello"]

        @contextmanager
        def _stream(method, url, **_kwargs):
            assert method == "GET"
            assert url == "https://cloud.example.com/next%20cloud/remote.php/dav/files/alice/Q1%20Plan.pdf"
            yield mock_dl_resp

        mock_put_resp = MagicMock()
        mock_put_resp.raise_for_status = MagicMock()

        mock_client = MagicMock()
        mock_client.__enter__.return_value = mock_client
        mock_client.__exit__.return_value = False
        mock_client.request.return_value = mock_list_resp
        mock_client.stream.side_effect = _stream
        mock_client.put.return_value = mock_put_resp

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client", return_value=mock_client),
            ):
                items = provider.list_files("/")
                assert len(items) == 1
                assert items[0]["name"] == "Q1 Plan.pdf"
                assert mock_client.request.call_args[0][1] == (
                    "https://cloud.example.com/next%20cloud/remote.php/dav/files/alice/"
                )

                downloaded = provider.download_file("/next%20cloud/remote.php/dav/files/alice/Q1%20Plan.pdf")
                assert downloaded["name"] == "Q1 Plan.pdf"
                downloaded["content"].close()

                uploaded_path = provider.upload_file(io.BytesIO(b"data"), "Out.pdf", "/")
                assert uploaded_path == "/next%20cloud/remote.php/dav/files/alice/Out.pdf"
                assert mock_client.put.call_args[0][0] == (
                    "https://cloud.example.com/next%20cloud/remote.php/dav/files/alice/Out.pdf"
                )

    def test_upload_file_rejects_encoded_path_exceeding_max_remote_length(self, user):
        connection, setting_fn = _make_provider(user)
        # Non-ASCII filename expands 9x in UTF-8 percent-encoding (3 bytes * 3 chars)
        long_cjk_name = ("文档" * 60) + ".pdf"

        with patch("cloudfiles.providers.nextcloud.get_dynamic_setting", side_effect=setting_fn):
            provider = NextcloudProvider(connection)
            with (
                patch.object(provider, "get_user_info", return_value={"user_id": "alice", "email": "alice@example.com"}),
                patch.object(provider, "_get_client") as mock_get_client,
            ):
                with pytest.raises(CloudProviderError, match="maximum supported length"):
                    provider.upload_file(io.BytesIO(b"data"), long_cjk_name, "/")
                mock_get_client.assert_not_called()
