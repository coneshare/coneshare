from django.urls import path

from .admin_views import (
    AdminPaperlessConnectionView,
    AdminPaperlessTagsView,
    AdminPaperlessTestView,
)

urlpatterns = [
    path('paperless/', AdminPaperlessConnectionView.as_view(), name='admin-paperless-connection'),
    path('paperless/test/', AdminPaperlessTestView.as_view(), name='admin-paperless-test'),
    path('paperless/tags/', AdminPaperlessTagsView.as_view(), name='admin-paperless-tags'),
]
