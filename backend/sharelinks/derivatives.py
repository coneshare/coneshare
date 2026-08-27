"""
Derivatives of a stored document, generated on demand rather than stored.

Originals are the only permanent bytes. Anything a viewer is served that is not
the original (watermarked, optimized for the browser viewer, flattened) is
described by a DerivativeRecipe, built once and cached against that recipe.
"""
import hashlib
from dataclasses import dataclass, fields

from django.conf import settings

from core.services import get_dynamic_setting


@dataclass(frozen=True)
class DerivativeRecipe:
    """
    A complete description of a derivative's bytes.

    Complete is the load-bearing word: the cache key is derived from these
    fields alone, so any input that changes what the generator produces has to
    be one of them or viewers will be served another recipe's output.

    watermark_text arrives already resolved, with {{email}} and {{ip-address}}
    substituted. That is why the viewer needs no field of their own: a template
    naming the viewer yields different text, and so a different key. A template
    that does not yields the same text for everyone, who then share one entry.
    """

    source_key: str
    source_version: str
    watermark_text: str = ''
    optimize: bool = False
    flatten: bool = False
    output: str = 'pdf'

    @property
    def is_watermarked(self) -> bool:
        return bool(self.watermark_text)

    @property
    def cache_key(self) -> str:
        parts = '\x1f'.join(str(getattr(self, f.name)) for f in fields(self))
        return hashlib.md5(parts.encode()).hexdigest()


def derivative_cache_max_bytes() -> int:
    """
    The largest derivative worth holding in the cache.

    Tied to the preview limit rather than set independently: a derivative above
    this size is not cached, and an uncached derivative is rebuilt for every
    byte range the viewer requests. Any file the product will preview therefore
    has to be cacheable, whatever an admin sets the preview limit to.

    The headroom covers a watermark growing a file that was already compressed.
    """
    preview_limit_mb = get_dynamic_setting('MAX_PREVIEW_FILE_SIZE_MB')
    return int(preview_limit_mb * settings.DERIVATIVE_CACHE_HEADROOM * 1024 * 1024)
