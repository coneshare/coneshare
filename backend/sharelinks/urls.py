from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import external_signing_views, views

router = DefaultRouter()
router.register(r'share-link-templates', views.ShareLinkTemplateViewSet)
router.register(r'share-links', views.ShareLinkViewSet)
router.register(r'qna-threads', views.QnAThreadViewSet, basename='qna-thread')
router.register(r'viewers', views.ViewerViewSet)
router.register(r'view-sessions', views.ViewSessionViewSet, basename='viewsession')

urlpatterns = [
    path('links/<slug:slug>/public-meta/', views.ShareLinkPublicMetaView.as_view(), name='share-link-public-meta'),
    path('links/<slug:slug>/verify-password/', views.ShareLinkVerifyPasswordView.as_view(), name='share-link-verify-password'),
    path('links/<slug:slug>/accept-nda/', views.ShareLinkAcceptNDAView.as_view(), name='share-link-accept-nda'),
    path('links/<slug:slug>/request-access/', views.ShareLinkRequestAccessView.as_view(), name='share-link-request-access'),
    path('links/<slug:slug>/verify-access-token/confirm/', views.ShareLinkConfirmAccessView.as_view(), name='share-link-confirm-access'),
    path('links/<slug:slug>/view-data/', views.ShareLinkViewDataView.as_view(), name='share-link-view-data'),
    path('links/<slug:slug>/qna-summary/', views.ShareLinkQnASummaryView.as_view(), name='share-link-qna-summary'),
    path('links/<slug:slug>/qna-threads/', views.ShareLinkQnAThreadListCreateView.as_view(), name='share-link-qna-threads'),
    path('links/<slug:slug>/qna-threads/<str:thread_id>/messages/', views.ShareLinkQnAMessageListCreateView.as_view(), name='share-link-qna-messages'),
    path('links/<slug:slug>/page/<int:page_number>/', views.ShareLinkPageView.as_view(), name='sharelink-page'),
    path('links/<slug:slug>/render-page/<int:page_number>/', views.WatermarkedPageRenderView.as_view(), name='watermarked-page-render'),
    path('links/<slug:slug>/preview-pdf/', views.ShareLinkPreviewPdfView.as_view(), name='sharelink-preview-pdf'),
    path('links/<slug:slug>/download-file/', views.ShareLinkFileDownloadView.as_view(), name='sharelink-file-download'),
    path('links/<slug:slug>/download-folder/<str:folder_id>/', views.DataroomFolderDownloadView.as_view(), name='dataroom-folder-download'),
    path('links/<slug:slug>/download-dataroom/', views.DataroomDownloadAllView.as_view(), name='dataroom-download-all'),
    path('links/<slug:slug>/external-sign/upload-request/', external_signing_views.ExternalSignUploadRequestView.as_view(), name='sharelink-external-sign-upload-request'),
    path('links/<slug:slug>/external-sign/upload-finalize/', external_signing_views.ExternalSignUploadFinalizeView.as_view(), name='sharelink-external-sign-upload-finalize'),
    path('documents/<str:document_id>/external-signatures/', external_signing_views.DocumentExternalSignatureListView.as_view(), name='document-external-signatures'),
    path('external-signatures/<str:submission_id>/download/', external_signing_views.ExternalSignatureDownloadView.as_view(), name='external-signature-download'),
    path('external-signatures/<str:submission_id>/accept/', external_signing_views.ExternalSignatureAcceptView.as_view(), name='external-signature-accept'),
    path('external-signatures/<str:submission_id>/request-correction/', external_signing_views.ExternalSignatureRequestCorrectionView.as_view(), name='external-signature-request-correction'),
    path('external-signatures/<str:submission_id>/', external_signing_views.ExternalSignatureDeleteView.as_view(), name='external-signature-delete'),
    path('page-views/record/', views.RecordPageView.as_view(), name='record-page-view'),
    path('link-clicks/record/', views.RecordLinkClickView.as_view(), name='record-link-click'),

    path('', include(router.urls)),
]
