import pillow_heif
from PIL import Image
from django.apps import AppConfig
from django.conf import settings


class DocumentsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'documents'

    def ready(self):
        # Explicitly bound Pillow decompression pixel count against image bombs.
        Image.MAX_IMAGE_PIXELS = getattr(settings, 'MAX_IMAGE_PIXELS', 50_000_000)
        # Register HEIF opener so Pillow transparently supports HEIC/HEIF files
        pillow_heif.register_heif_opener()
        # Import signals to connect them
        import documents.signals
