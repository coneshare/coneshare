import pytest
from django.core.cache import cache

from sharelinks.derivatives import DerivativeRecipe, derivative_cache_max_bytes


def recipe(**overrides):
    fields = dict(
        source_key='docs/deck.pdf',
        source_version='2026-08-27T00:00:00',
        watermark_text='',
        optimize=True,
        flatten=False,
        output='pdf',
    )
    fields.update(overrides)
    return DerivativeRecipe(**fields)


class TestDerivativeRecipe:
    """
    The recipe is the complete description of a derivative's bytes. Its cache key
    must vary with everything that changes the output and nothing else.
    """

    def test_the_same_recipe_always_gives_the_same_key(self):
        assert recipe().cache_key == recipe().cache_key

    @pytest.mark.parametrize(
        'field,value',
        [
            ('source_key', 'docs/other.pdf'),
            ('source_version', '2026-09-01T00:00:00'),
            ('watermark_text', 'Confidential'),
            ('optimize', False),
            ('flatten', True),
            ('output', 'jpeg'),
        ],
    )
    def test_every_field_changes_the_key(self, field, value):
        assert recipe().cache_key != recipe(**{field: value}).cache_key

    def test_viewers_share_a_key_when_the_watermark_does_not_name_them(self):
        """
        The watermark text arrives already resolved, so a template with no
        viewer tokens yields identical text and one shared cache entry.
        """
        first = recipe(watermark_text='Strictly Confidential')
        second = recipe(watermark_text='Strictly Confidential')

        assert first.cache_key == second.cache_key

    def test_viewers_get_separate_keys_when_the_watermark_names_them(self):
        first = recipe(watermark_text='Seen by amy@example.com at 1.1.1.1')
        second = recipe(watermark_text='Seen by bob@example.com at 2.2.2.2')

        assert first.cache_key != second.cache_key

    def test_is_immutable(self):
        """A recipe is a value; mutating one after keying would desync the cache."""
        with pytest.raises(Exception):
            recipe().source_key = 'docs/swapped.pdf'

    def test_key_is_a_short_stable_string(self):
        key = recipe().cache_key
        assert isinstance(key, str)
        assert len(key) == 32


@pytest.mark.django_db
class TestDerivativeCacheSizing:
    """
    The cap has to follow the preview limit. An uncached derivative is rebuilt
    for every byte range pdf.js asks for, so anything previewable must be
    cacheable no matter what an admin sets.
    """

    def test_cap_follows_the_preview_limit(self, settings):
        settings.MAX_PREVIEW_FILE_SIZE_MB = 100

        assert derivative_cache_max_bytes() > 100 * 1024 * 1024

    def test_cap_tracks_an_admin_raising_the_preview_limit(self):
        from core.models import AppConfiguration

        cache.delete('app_config:MAX_PREVIEW_FILE_SIZE_MB')
        try:
            AppConfiguration.objects.update_or_create(
                key='MAX_PREVIEW_FILE_SIZE_MB', defaults={'value': '500'}
            )

            assert derivative_cache_max_bytes() > 500 * 1024 * 1024
        finally:
            cache.delete('app_config:MAX_PREVIEW_FILE_SIZE_MB')

    def test_a_previewable_file_is_always_cacheable(self, settings):
        """The invariant the derived cap exists to guarantee."""
        cache.delete('app_config:MAX_PREVIEW_FILE_SIZE_MB')
        caps = []
        for limit in (10, 100, 250):
            settings.MAX_PREVIEW_FILE_SIZE_MB = limit
            cap = derivative_cache_max_bytes()
            assert cap >= limit * 1024 * 1024
            caps.append(cap)
        assert caps[0] < caps[1] < caps[2]
