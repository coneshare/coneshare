import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

from sharelinks.models import ShareLinkDataroomSetting
from .models import DataroomDocument, DataroomFolder
from .services import collect_dataroom_folder_ancestor_ids


logger = logging.getLogger(__name__)


def _create_settings_from_parent_folder(dataroom, parent_folder, **target_kwargs):
    """
    Create ShareLinkDataroomSetting rows for a newly added dataroom item across
    all share links on the dataroom, aggregating fail-closed restrictions across
    the entire ancestor folder chain (is_visible=False, allow_download=False,
    enable_watermark=True).
    """
    share_links = list(dataroom.share_links.all())
    if not share_links:
        return

    parent_settings = {}
    ancestor_settings_by_link: dict = {}
    if parent_folder is not None:
        ancestor_ids = collect_dataroom_folder_ancestor_ids(dataroom, parent_folder)
        if ancestor_ids:
            for s in ShareLinkDataroomSetting.objects.filter(
                dataroom_folder_id__in=ancestor_ids,
                share_link__dataroom=dataroom,
            ):
                ancestor_settings_by_link.setdefault(s.share_link_id, []).append(s)
                if s.dataroom_folder_id == parent_folder.id:
                    parent_settings[s.share_link_id] = s

    target_doc = target_kwargs.get('dataroom_document')
    is_download_only_doc = bool(
        target_doc is not None
        and target_doc.document is not None
        and target_doc.document.is_download_only
    )

    for link in share_links:
        parent_setting = parent_settings.get(link.id)
        if parent_setting is not None:
            is_visible = parent_setting.is_visible
            allow_download = link.allow_download if is_download_only_doc else parent_setting.allow_download
            enable_watermark = parent_setting.enable_watermark
        else:
            is_visible = True
            allow_download = link.allow_download
            enable_watermark = link.enable_watermark

        for ancestor_setting in ancestor_settings_by_link.get(link.id, ()):
            if not ancestor_setting.is_visible:
                is_visible = False
            if not is_download_only_doc and not ancestor_setting.allow_download:
                allow_download = False
            if ancestor_setting.enable_watermark:
                enable_watermark = True

        defaults = {
            'is_visible': is_visible,
            'allow_download': allow_download,
            'enable_watermark': enable_watermark,
        }
        ShareLinkDataroomSetting.objects.get_or_create(
            share_link=link,
            defaults=defaults,
            **target_kwargs,
        )


@receiver(post_save, sender=DataroomDocument)
def create_settings_for_new_dataroom_document(sender, instance, created, **kwargs):
    """
    When a new document is added to a dataroom, create settings for it
    on all existing share links for that dataroom.
    """
    if created:
        _create_settings_from_parent_folder(
            instance.dataroom,
            instance.folder,
            dataroom_document=instance,
        )


@receiver(post_save, sender=DataroomFolder)
def create_settings_for_new_dataroom_folder(sender, instance, created, **kwargs):
    """
    When a new folder is added to a dataroom, create settings for it
    on all existing share links for that dataroom.
    """
    if created:
        _create_settings_from_parent_folder(
            instance.dataroom,
            instance.parent,
            dataroom_folder=instance,
        )
