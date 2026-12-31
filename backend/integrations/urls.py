from django.urls import path

from .views import (
    DocumentPaperlessArchiveView,
    ExternalSignaturePaperlessArchiveView,
    PaperlessOptionsView,
)

urlpatterns = [
    path('integrations/paperless/options/', PaperlessOptionsView.as_view(), name='paperless-options'),
    path(
        'external-signatures/<str:submission_id>/archive/paperless/',
        ExternalSignaturePaperlessArchiveView.as_view(),
        name='external-signature-archive-paperless',
    ),
    path(
        'documents/<str:document_id>/archive/paperless/',
        DocumentPaperlessArchiveView.as_view(),
        name='document-archive-paperless',
    ),
]
