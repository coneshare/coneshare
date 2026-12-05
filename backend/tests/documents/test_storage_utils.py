import pytest

from documents.storage_utils import collect_page_deletion_keys, get_pages_dir_storage_key


class TestGetPagesDirStorageKey:
    @pytest.mark.parametrize(
        "original_key, expected",
        [
            ("org_1/a1/b2/c3d4e5f678901234567890123456.pdf", "org_1/a1/b2/c3d4e5f678901234567890123456_pages"),
            ("org_1/a1/b2c3d4e5f678901234567890123456.docx", "org_1/a1/b2c3d4e5f678901234567890123456_pages"),
            ("org_1/a1/b2/report.v1.pdf", "org_1/a1/b2/report.v1_pages"),
            ("org_1/a1/b2/uuid_without_ext", "org_1/a1/b2/uuid_without_ext_pages"),
        ],
    )
    def test_derives_pages_directory_key(self, original_key, expected):
        assert get_pages_dir_storage_key(original_key) == expected


class TestCollectPageDeletionKeys:
    def test_collapses_same_pages_directory_into_single_key(self):
        keys = [
            "org_1/a1/b2/doc_pages/page_1.jpg",
            "org_1/a1/b2/doc_pages/page_2.jpg",
            "org_1/a1/b2/doc_pages/page_3.jpg",
        ]
        assert collect_page_deletion_keys(keys) == {"org_1/a1/b2/doc_pages"}

    def test_handles_multiple_distinct_pages_directories(self):
        keys = [
            "org_1/a1/b2/v1_pages/page_1.jpg",
            "org_1/a1/b2/v1_pages/page_2.jpg",
            "org_1/c3/d4/v2_pages/page_1.jpg",
            "org_1/c3/d4/v2_pages/page_2.jpg",
        ]
        assert collect_page_deletion_keys(keys) == {
            "org_1/a1/b2/v1_pages",
            "org_1/c3/d4/v2_pages",
        }

    def test_preserves_legacy_flat_and_top_level_keys(self):
        keys = [
            "org_1/a1/legacy_page_1.jpg",
            "org_1/a1/legacy_page_2.jpg",
            "standalone_page_1.jpg",
        ]
        assert collect_page_deletion_keys(keys) == {
            "org_1/a1/legacy_page_1.jpg",
            "org_1/a1/legacy_page_2.jpg",
            "standalone_page_1.jpg",
        }

    def test_ignores_empty_strings_and_accepts_generators(self):
        assert collect_page_deletion_keys([]) == set()
        assert collect_page_deletion_keys(["", ""]) == set()

        gen = (k for k in ["", "org_1/a1/b2/doc_pages/page_1.jpg", ""])
        assert collect_page_deletion_keys(gen) == {"org_1/a1/b2/doc_pages"}

    def test_does_not_collapse_when_only_filename_contains_pages_suffix(self):
        keys = [
            "org_1/a1/b2/my_pages.jpg",
            "org_1/a1/b2/not_pages_dir/page_1.jpg",
        ]
        assert collect_page_deletion_keys(keys) == {
            "org_1/a1/b2/my_pages.jpg",
            "org_1/a1/b2/not_pages_dir/page_1.jpg",
        }
