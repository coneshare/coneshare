import os
from typing import Iterable, Set


def get_pages_dir_storage_key(original_storage_key: str) -> str:
    """Return the dedicated directory key for rendered page images."""
    base_path, _ = os.path.splitext(original_storage_key)
    return f"{base_path}_pages"


def collect_page_deletion_keys(page_storage_keys: Iterable[str]) -> Set[str]:
    """
    Collects deletion target storage keys for rendered pages: groups page keys
    inside dedicated `*_pages/` directories into their parent directory key so
    deletion runs in O(1) per document version, while preserving legacy flat
    `*_page_N.jpg` file keys as-is.
    """
    deletion_keys: Set[str] = set()
    for key in page_storage_keys:
        if not key:
            continue
        parent_dir = os.path.dirname(key)
        if parent_dir.endswith('_pages'):
            deletion_keys.add(parent_dir)
        else:
            deletion_keys.add(key)
    return deletion_keys
