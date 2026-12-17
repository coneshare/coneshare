"""
Derivatives of a stored document, generated on demand rather than stored.

Originals are the only permanent bytes. Anything a viewer is served that is not
the original (watermarked, optimized for the browser viewer, flattened) is
described by a DerivativeRecipe, which provides a deterministic recipe digest
and ETag without storing derivative bytes in server-side cache.
"""
import hashlib
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class DerivativeRecipe:
    """
    A complete description of a derivative's bytes.

    Complete is the load-bearing word: the digest (cache_key) is derived from
    these fields alone, so any input that changes what the generator produces
    must be one of them so ETags accurately reflect the output bytes.

    watermark_text arrives already resolved, with {{email}} and {{ip-address}}
    substituted. That is why the viewer needs no field of their own: a template
    naming the viewer yields different text, and so a different digest/ETag.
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
        return hashlib.sha256(parts.encode()).hexdigest()
