import pytest
import requests
from unittest.mock import patch, MagicMock
from django.test import override_settings
from rest_framework.exceptions import APIException
from importlib import reload

# The FileServerClient is instantiated at the module level as a singleton.
# We need to import the module itself so we can reload it in tests to
# re-initialize the client with our overridden settings.
from documents import fileserver


@pytest.fixture(autouse=True)
def reload_fileserver_client_with_settings():
    """
    Each test may have different settings. This fixture ensures the fileserver
    module is reloaded for each test, re-instantiating the singleton client
    with the correct settings for that specific test case.
    """
    reload(fileserver)


class TestFileServerClient:

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_generate_upload_url_internal(self, mock_post):
        """
        Tests that an internal upload URL is correctly formed using CORE_API_URL.
        """
        mock_response = MagicMock()
        mock_response.json.return_value = {'url': '/files/upload/some-token'}
        mock_post.return_value = mock_response

        client = fileserver.FileServerClient()
        result_url = client.generate_upload_url('org/key.pdf', is_internal=True)

        expected_url = 'http://core-api.test/internal/v1/generate-upload-url'
        expected_data = {'storage_key': 'org/key.pdf'}
        mock_post.assert_called_once_with(
            expected_url, json=expected_data, headers=client.headers, timeout=5
        )
        assert result_url == "http://core-api.test/files/upload/some-token"

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_generate_upload_url_external(self, mock_post):
        """
        Tests that an external upload URL is correctly formed using SITE_DOMAIN.
        """
        mock_response = MagicMock()
        mock_response.json.return_value = {'url': '/files/upload/some-token'}
        mock_post.return_value = mock_response

        client = fileserver.FileServerClient()
        result_url = client.generate_upload_url('org/key.pdf', is_internal=False)

        assert result_url == "http://coneshare.test/files/upload/some-token"

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_generate_upload_url_passes_max_size_bytes(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {'url': '/files/upload/bounded-token'}
        mock_post.return_value = mock_response

        client = fileserver.FileServerClient()
        result_url = client.generate_upload_url('org/key.pdf', is_internal=False, max_size_bytes=4096)

        mock_post.assert_called_once_with(
            'http://core-api.test/internal/v1/generate-upload-url',
            json={'storage_key': 'org/key.pdf', 'max_size_bytes': 4096},
            headers=client.headers,
            timeout=5,
        )
        assert result_url == "http://coneshare.test/files/upload/bounded-token"

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_generate_download_url_external(self, mock_post):
        """
        Tests that an external download URL is correctly formed using SITE_DOMAIN.
        """
        mock_response = MagicMock()
        mock_response.json.return_value = {'url': '/files/download/some-token'}
        mock_post.return_value = mock_response

        client = fileserver.FileServerClient()
        result_url = client.generate_download_url('org/key.pdf', is_internal=False)

        expected_url = 'http://core-api.test/internal/v1/generate-download-url'
        mock_post.assert_called_once_with(
            expected_url, json={'storage_key': 'org/key.pdf'}, headers=client.headers, timeout=5
        )
        assert result_url == "http://coneshare.test/files/download/some-token"

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_delete_file(self, mock_post):
        """
        Tests that the delete_file method calls the correct endpoint.
        """
        client = fileserver.FileServerClient()
        client.delete_file('org/to-delete.pdf')

        expected_url = 'http://core-api.test/internal/v1/delete-file'
        mock_post.assert_called_once_with(
            expected_url, json={'storage_key': 'org/to-delete.pdf'}, headers=client.headers, timeout=5
        )

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_copy_file_default(self, mock_post):
        """
        Tests that the copy_file method defaults to a 10s timeout when no size is provided.
        """
        client = fileserver.FileServerClient()
        client.copy_file('org/source.pdf', 'org/dest.pdf')

        expected_url = 'http://core-api.test/internal/v1/copy-file'
        expected_data = {
            'source_storage_key': 'org/source.pdf',
            'destination_storage_key': 'org/dest.pdf'
        }
        mock_post.assert_called_once_with(
            expected_url, json=expected_data, headers=client.headers, timeout=10
        )

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_copy_file_large(self, mock_post):
        """
        Tests that the copy_file method uses a scaled timeout for large files.
        """
        client = fileserver.FileServerClient()
        # 1GB file size
        client.copy_file('org/source.pdf', 'org/dest.pdf', file_size=1 * 1024 * 1024 * 1024)

        expected_url = 'http://core-api.test/internal/v1/copy-file'
        expected_data = {
            'source_storage_key': 'org/source.pdf',
            'destination_storage_key': 'org/dest.pdf'
        }
        mock_post.assert_called_once_with(
            expected_url, json=expected_data, headers=client.headers, timeout=112
        )

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_copy_file_cap(self, mock_post):
        """
        Tests that the copy_file method caps the timeout at 120s.
        """
        client = fileserver.FileServerClient()
        # 2GB file size (would be 204s, capped at 120s)
        client.copy_file('org/source.pdf', 'org/dest.pdf', file_size=2 * 1024 * 1024 * 1024)

        expected_url = 'http://core-api.test/internal/v1/copy-file'
        expected_data = {
            'source_storage_key': 'org/source.pdf',
            'destination_storage_key': 'org/dest.pdf'
        }
        mock_post.assert_called_once_with(
            expected_url, json=expected_data, headers=client.headers, timeout=120
        )

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_request_exception_raises_api_exception(self, mock_post):
        """
        Tests that a network error is caught and re-raised as a DRF APIException.
        """
        mock_post.side_effect = requests.exceptions.RequestException("Connection failed")

        client = fileserver.FileServerClient()
        with pytest.raises(APIException) as excinfo:
            client.generate_upload_url('org/key.pdf')

        assert "File server is unavailable" in str(excinfo.value)

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.put')
    @patch('documents.fileserver.requests.post')
    def test_upload_file_success(self, mock_post, mock_put):
        """
        Tests that upload_file gets an upload URL and PUTs file data.
        """
        mock_post_resp = MagicMock()
        mock_post_resp.json.return_value = {'url': '/files/upload/test-upload-token'}
        mock_post.return_value = mock_post_resp

        mock_put_resp = MagicMock()
        mock_put_resp.status_code = 200
        mock_put.return_value = mock_put_resp

        client = fileserver.FileServerClient()
        test_data = b"image-binary-content"
        resp = client.upload_file('org/preview.jpg', test_data, content_type='image/jpeg')

        assert resp == mock_put_resp
        mock_put.assert_called_once_with(
            "http://core-api.test/files/upload/test-upload-token",
            data=test_data,
            headers={'Content-Type': 'image/jpeg'},
            timeout=(10, 60),
        )

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.put')
    @patch('documents.fileserver.requests.post')
    def test_upload_file_failure(self, mock_post, mock_put):
        """
        Tests that upload_file raises APIException on PUT error.
        """
        mock_post_resp = MagicMock()
        mock_post_resp.json.return_value = {'url': '/files/upload/test-upload-token'}
        mock_post.return_value = mock_post_resp

        mock_put.side_effect = requests.exceptions.RequestException("Upload failed")

        client = fileserver.FileServerClient()
        with pytest.raises(APIException) as excinfo:
            client.upload_file('org/preview.jpg', b"data")

        assert "File upload failed" in str(excinfo.value)

    @override_settings(
        CORE_API_URL="http://core-api.test",
        INTERNAL_API_TOKEN="test-token",
        SITE_DOMAIN="http://coneshare.test"
    )
    @patch('documents.fileserver.requests.post')
    def test_get_file_info(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {'exists': True, 'size': 1024}
        mock_post.return_value = mock_response

        client = fileserver.FileServerClient()
        info = client.get_file_info('org/test.pdf')

        expected_url = 'http://core-api.test/internal/v1/file-info'
        expected_data = {'storage_key': 'org/test.pdf'}
        mock_post.assert_called_once_with(
            expected_url, json=expected_data, headers=client.headers, timeout=5
        )
        assert info == {'exists': True, 'size': 1024}


# Test initialization failures
def test_client_init_raises_runtime_error_if_settings_missing():
    """
    Tests that FileServerClient raises RuntimeError if settings are not configured.
    """
    with override_settings(CORE_API_URL=None, INTERNAL_API_TOKEN=None):
        with pytest.raises(RuntimeError):
            reload(fileserver)

    with override_settings(CORE_API_URL="http://core-api.test", INTERNAL_API_TOKEN=None):
        with pytest.raises(RuntimeError):
            reload(fileserver)
