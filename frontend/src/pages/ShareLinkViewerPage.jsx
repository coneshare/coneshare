import { useEffect, useState, useRef, useCallback, lazy, Suspense } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { FileDown, MessageCircle, Info, X, AlertTriangle, AlertCircle, Clock } from 'lucide-react';
import { PasswordForm } from '../components/viewer/PasswordForm';
import { EmailForm } from '../components/viewer/EmailForm';
import { NDAForm } from '../components/viewer/NDAForm';
import { GateLayout } from '../components/viewer/GateLayout';
import { ViewerToolbar } from '../components/viewer/ViewerToolbar';
import { DocumentViewerHeader } from '../components/viewer/DocumentViewerHeader';
import { ExternalSigningBar } from '../components/viewer/ExternalSigningBar';
import { QnAPanel } from '../components/viewer/QnAPanel';
import { DataroomLoadingProgress } from '../components/viewer/DataroomLoadingProgress';
import { ViewerErrorBoundary } from '../components/viewer/ViewerErrorBoundary';

const DataroomViewer = lazy(() => import('../components/viewer/DataroomViewer').then(m => ({ default: m.DataroomViewer })));
const PreviewViewer = lazy(() => import('../components/documents/PreviewViewer').then(m => ({ default: m.PreviewViewer })));
const PdfJsViewer = lazy(() => import('../components/documents/PdfJsViewer').then(m => ({ default: m.PdfJsViewer })));
const VideoViewer = lazy(() => import('../components/documents/VideoViewer').then(m => ({ default: m.VideoViewer })));
const SpreadsheetViewer = lazy(() => import('../components/documents/SpreadsheetViewer').then(m => ({ default: m.SpreadsheetViewer })));
const MarkdownViewer = lazy(() => import('../components/documents/MarkdownViewer').then(m => ({ default: m.MarkdownViewer })));
const PreviewStatePanel = lazy(() => import('../components/documents/PreviewStatePanel').then(m => ({ default: m.PreviewStatePanel })));
import { printPdf, printImages } from '../lib/print';
import { Skeleton } from '../components/ui/Skeleton';
import {
  hasRenderablePages,
  isPreviewFailed,
  isPreviewPending,
} from '../utils/previewState';
import {
  createViewSession,
  getPublicQnaSummary,
  getShareLinkPublicMeta,
  getShareLinkViewData,
} from '../services/api';
import { Button } from '../components/ui/Button';
import { formatBytes } from '../lib/formatters';
import { useBranding } from '../contexts/BrandingProvider';
import { LanguagePicker } from '../components/common/LanguagePicker';
import { useTranslation } from 'react-i18next';
import { getLocalizedErrorMessage } from '../utils/errorTranslator';

const PREVIEW_POLL_INTERVAL_MS = 3000;

function PreviewBanner({ onClose }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  const handleCopy = () => {
    const cleanUrl = window.location.origin + window.location.pathname;
    if (!navigator.clipboard) {
      console.error('Clipboard API not available');
      return;
    }
    navigator.clipboard.writeText(cleanUrl)
      .then(() => {
        setCopied(true);
      })
      .catch((err) => {
        console.error('Failed to copy link:', err);
      });
  };

  return (
    <div className="fixed top-4 left-1/2 z-50 w-full max-w-xl -translate-x-1/2 px-4 animate-fadeIn">
      <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/95 p-3 shadow-lg backdrop-blur-sm dark:border-amber-900/50 dark:bg-amber-950/90">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />
        <div className="flex-1 text-xs leading-relaxed text-amber-800 dark:text-amber-300">
          <span className="font-semibold">{t('viewer.ownerPreviewMode')}</span> {t('viewer.ownerPreviewDesc')}{' '}
          <button
            onClick={handleCopy}
            className="font-semibold underline hover:text-amber-950 dark:hover:text-white"
          >
            {copied ? t('viewer.copied') : t('viewer.copyCleanLink')}
          </button>{' '}
          {t('viewer.openIncognito')}
        </div>
        <button
          onClick={onClose}
          className="rounded-md p-0.5 text-amber-800/60 hover:bg-amber-100 hover:text-amber-800 dark:text-amber-300/60 dark:hover:bg-amber-900/50 dark:hover:text-amber-300"
          title={t('viewer.dismissBanner')}
        >
          <X className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

const getViewSessionStorageKey = (linkSlug) => `coneshare_view_session_${linkSlug}`;

const readStoredViewSessionId = (linkSlug) => {
  if (!linkSlug || typeof window === 'undefined') return null;
  try {
    return window.sessionStorage.getItem(getViewSessionStorageKey(linkSlug));
  } catch {
    return null;
  }
};

const writeStoredViewSessionId = (linkSlug, sessionId) => {
  if (!linkSlug || !sessionId || typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(getViewSessionStorageKey(linkSlug), String(sessionId));
  } catch {
    // Ignore storage errors in restricted environments
  }
};

const clearStoredViewSessionId = (linkSlug) => {
  if (!linkSlug || typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem(getViewSessionStorageKey(linkSlug));
  } catch {
    // Ignore storage errors in restricted environments
  }
};

const getReferralTokenStorageKey = (linkSlug) => `coneshare_referral_token_${linkSlug}`;

const readStoredReferralToken = (linkSlug) => {
  if (!linkSlug || typeof window === 'undefined') return null;
  try {
    return window.sessionStorage.getItem(getReferralTokenStorageKey(linkSlug));
  } catch {
    return null;
  }
};

const writeStoredReferralToken = (linkSlug, referralToken) => {
  if (!linkSlug || !referralToken || typeof window === 'undefined') return;
  try {
    window.sessionStorage.setItem(getReferralTokenStorageKey(linkSlug), String(referralToken));
  } catch {
    // Ignore storage errors in restricted environments
  }
};

const clearStoredReferralToken = (linkSlug) => {
  if (!linkSlug || typeof window === 'undefined') return;
  try {
    window.sessionStorage.removeItem(getReferralTokenStorageKey(linkSlug));
  } catch {
    // Ignore storage errors in restricted environments
  }
};

export function ShareLinkViewerPage() {
  const { t } = useTranslation();
  const { slug } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const previewToken = searchParams.get('previewToken');
  const accessToken = searchParams.get('accessToken');
  const refFromUrl = searchParams.get('ref');
  const dataroomDocumentIdFromUrl = searchParams.get('dataroom_document_id');
  const parentIdFromUrl = searchParams.get('parent_id');
  const { brandName, brandLogoUrl, brandWebsiteUrl } = useBranding();

  const [showPreviewBanner, setShowPreviewBanner] = useState(true);
  const [isPoweredByDismissed, setIsPoweredByDismissed] = useState(false);
  const [viewData, setViewData] = useState(null);
  const [publicMeta, setPublicMeta] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState(null);
  const [protectionType, setProtectionType] = useState(null);
  const [refetchTrigger, setRefetchTrigger] = useState(0);
  const [viewId, setViewId] = useState(null);
  const [isQnaOpen, setIsQnaOpen] = useState(false);
  const [qnaThreadCount, setQnaThreadCount] = useState(0);
  const viewerRef = useRef(null);
  const hasLoadedViewDataRef = useRef(false);
  const viewIdRef = useRef(null);
  const viewDataRef = useRef(null);
  const viewerComponentRef = useRef(null);
  const refFromUrlRef = useRef(refFromUrl);
  refFromUrlRef.current = refFromUrl;
  const searchParamsRef = useRef(searchParams);
  searchParamsRef.current = searchParams;
  const setSearchParamsRef = useRef(setSearchParams);
  setSearchParamsRef.current = setSearchParams;

  const syncReferralTokenInUrl = useCallback((referralToken) => {
    if (!referralToken || previewToken) return;
    const currentParams = searchParamsRef.current;
    if (currentParams.get('ref') === referralToken) {
      return;
    }
    const nextParams = new URLSearchParams(currentParams);
    nextParams.set('ref', referralToken);
    setSearchParamsRef.current(nextParams, { replace: true });
  }, [previewToken]);

  // Document-specific state must be declared at the top level, before any conditional returns.
  const [currentPage, setCurrentPage] = useState(1);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [isFitActive, setIsFitActive] = useState(false);
  const [totalPages, setTotalPages] = useState(1);

  // Synchronize totalPages with viewData when it loads
  useEffect(() => {
    if (viewData) {
      setTotalPages(viewData.num_pages || (viewData.pages?.length || 1));
    }
  }, [viewData]);

  const handleDocumentLoad = useCallback(({ numPages }) => {
    setTotalPages(numPages);
  }, []);

  const handleFullScreen = () => {
    if (viewerRef.current) {
      if (document.fullscreenElement) {
        document.exitFullscreen();
      } else {
        viewerRef.current.requestFullscreen();
      }
    }
  };

  const handleZoomIn = () => setZoomLevel((prev) => Math.min(prev + 0.1, 3));
  const handleZoomOut = () => setZoomLevel((prev) => Math.max(prev - 0.1, 0.35));
  const handleFitWidth = () => {
    if (viewerComponentRef.current?.fitToWidth) {
      viewerComponentRef.current.fitToWidth();
    } else {
      setZoomLevel(1);
      setIsFitActive(false);
    }
  };
  const handlePageChange = (pageNumber) => {
    viewerComponentRef.current?.goToPage(pageNumber);
  };

  useEffect(() => {
    viewIdRef.current = viewId;
  }, [viewId]);

  useEffect(() => {
    viewDataRef.current = viewData;
  }, [viewData]);

  // Only reset layout & session state when switching between different share link slugs.
  // We intentionally exclude dataroomDocumentIdFromUrl here to prevent unmounting the
  // DataroomViewer and resetting the sidebar tree when navigating documents inside a dataroom.
  useEffect(() => {
    hasLoadedViewDataRef.current = false;
    setViewData(null);
    setViewId(null);
    viewIdRef.current = null;
    setCurrentPage(1);
    setZoomLevel(1);
    setIsFitActive(false);
  }, [slug]);

  // Reset zoom, fit & page when active dataroom document changes
  useEffect(() => {
    setCurrentPage(1);
    setZoomLevel(1);
    setIsFitActive(false);
  }, [dataroomDocumentIdFromUrl]);

  useEffect(() => {
    let isCancelled = false;

    const fetchPublicMeta = async () => {
      try {
        const response = await getShareLinkPublicMeta(slug);
        if (!isCancelled) {
          setPublicMeta(response.data);
        }
      } catch {
        if (!isCancelled) {
          setPublicMeta(null);
        }
      }
    };

    fetchPublicMeta();
    return () => {
      isCancelled = true;
    };
  }, [slug]);

  useEffect(() => {
    if (viewData) {
      document.title = `${viewData.name} - ${brandName}`;
    } else if (publicMeta) {
      document.title = `${publicMeta.target_name} - ${brandName}`;
    }
  }, [viewData, publicMeta, brandName]);

  // Strip legacy session/visit query params from the address bar without adopting them.
  useEffect(() => {
    if (!searchParams.has('view_session_id') && !searchParams.has('dataroom_visit_id')) {
      return;
    }
    const nextParams = new URLSearchParams(searchParams);
    nextParams.delete('view_session_id');
    nextParams.delete('dataroom_visit_id');
    setSearchParams(nextParams, { replace: true });
  }, [searchParams, setSearchParams]);

  useEffect(() => {
    let isCancelled = false;
    let retryTimer = null;
    const fetchData = async () => {
      setIsLoading(!hasLoadedViewDataRef.current);
      setError(null);
      setProtectionType(null);

      // If we are already viewing a dataroom (either on the root scope or after deep-linking
      // into a document), skip parent-level refetching. This delegates document fetching
      // to DataroomViewer's own scoped fetcher and avoids breaking the SPA layout context.
      const isAlreadyDataroom = viewDataRef.current && (
        viewDataRef.current.link_type === 'dataroom' ||
        Boolean(viewDataRef.current.dataroom_context)
      );
      if (isAlreadyDataroom) {
        setIsLoading(false);
        return;
      }

      try {
        const isBackgroundPreviewPoll = Boolean(
          viewDataRef.current &&
          viewDataRef.current.link_type !== 'dataroom' &&
          isPreviewPending(viewDataRef.current)
        );
        const viewDataParams = {
          previewToken,
          accessToken,
          dataroomDocumentId: dataroomDocumentIdFromUrl,
          parentId: dataroomDocumentIdFromUrl ? null : parentIdFromUrl,
        };
        const response = isBackgroundPreviewPoll
          ? await getShareLinkViewData(slug, viewDataParams, { skipProgressBar: true })
          : await getShareLinkViewData(slug, viewDataParams);
        if (!isCancelled) {
          setViewData(response.data);
          if (!viewIdRef.current) {
            const storedSessionId = !previewToken ? readStoredViewSessionId(slug) : null;
            if (storedSessionId) {
              setViewId(storedSessionId);
              viewIdRef.current = storedSessionId;
              const storedRefToken = readStoredReferralToken(slug);
              if (storedRefToken) {
                syncReferralTokenInUrl(storedRefToken);
              }
            } else if (response.data?.link_settings?.id) {
              try {
                const createPayload = { share_link: response.data.link_settings.id };
                const incomingRef = !previewToken ? refFromUrlRef.current : null;
                if (incomingRef) {
                  createPayload.ref = incomingRef;
                }
                const viewResponse = await createViewSession(createPayload);
                if (!isCancelled) {
                  setViewId(viewResponse.data.id);
                  viewIdRef.current = viewResponse.data.id;
                  if (!previewToken) {
                    writeStoredViewSessionId(slug, viewResponse.data.id);
                    if (viewResponse.data?.referral_token) {
                      writeStoredReferralToken(slug, viewResponse.data.referral_token);
                      syncReferralTokenInUrl(viewResponse.data.referral_token);
                    }
                  }
                }
              } catch (viewError) {
                console.error('Failed to create view session:', viewError);
              }
            }
          }
        }
      } catch (err) {
        if (!isCancelled) {
          const previousViewData = viewDataRef.current;
          const isBackgroundPreviewPoll =
            previousViewData &&
            previousViewData.link_type !== 'dataroom' &&
            isPreviewPending(previousViewData);

          if (isBackgroundPreviewPoll) {
            retryTimer = window.setTimeout(() => {
              setRefetchTrigger((current) => current + 1);
            }, PREVIEW_POLL_INTERVAL_MS);
            return;
          }

          const rawData = err.response?.data;
          const errorData =
            rawData && typeof rawData === 'object'
              ? { ...rawData }
              : {
                  message:
                    typeof rawData === 'string' && rawData.trim()
                      ? rawData.trim()
                      : 'Failed to load document. The link may be invalid or expired.',
                };

          if (err.response?.status) {
            errorData.status = err.response.status;
          }
          setError(errorData);

          if (
            (err.response?.status === 401 || err.response?.status === 403) &&
            errorData?.protectionType
          ) {
            setProtectionType(errorData.protectionType);
          }
        }
      } finally {
        if (!isCancelled) {
          hasLoadedViewDataRef.current = true;
          setIsLoading(false);
        }
      }
    };

    fetchData();
    return () => {
      isCancelled = true;
      window.clearTimeout(retryTimer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    slug,
    previewToken,
    accessToken,
    dataroomDocumentIdFromUrl,
    // Intentionally excluded:
    // `parentIdFromUrl` changes are handled by DataroomViewer scoped fetches
    // so we avoid full-page reload/flicker during folder navigation.
    refetchTrigger,
  ]);

  useEffect(() => {
    if (!viewData || viewData.link_type === 'dataroom' || !isPreviewPending(viewData)) {
      return undefined;
    }

    const timer = window.setTimeout(() => {
      setRefetchTrigger((current) => current + 1);
    }, PREVIEW_POLL_INTERVAL_MS);

    return () => window.clearTimeout(timer);
  }, [viewData]);

  const shouldFetchDocumentQna = Boolean(
    viewData &&
    viewData.link_type !== 'dataroom' &&
    viewData.link_settings?.enable_qna !== false
  );

  useEffect(() => {
    let isCancelled = false;
    const fetchQnaThreadCount = async () => {
      if (!viewId || !shouldFetchDocumentQna) {
        setQnaThreadCount(0);
        return;
      }

      try {
        const response = await getPublicQnaSummary(slug, {
          viewSessionId: viewId,
          dataroomDocumentId: dataroomDocumentIdFromUrl || null,
        });
        if (!isCancelled) {
          setQnaThreadCount(response.data?.thread_count || 0);
        }
      } catch (error) {
        if (!isCancelled) {
          console.error('Failed to load Q&A thread count:', error);
          setQnaThreadCount(0);
        }
      }
    };

    fetchQnaThreadCount();
    return () => {
      isCancelled = true;
    };
  }, [slug, viewId, shouldFetchDocumentQna, dataroomDocumentIdFromUrl]);

  // Keyboard navigation shortcuts
  useEffect(() => {
    const handleKeyDown = (e) => {
      // Don't trigger shortcuts if user is typing in an input/textarea or using modified/toolbar keys
      if (
        ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) ||
        document.activeElement?.isContentEditable ||
        e.altKey ||
        e.metaKey ||
        e.ctrlKey ||
        document.activeElement?.closest?.('[role="toolbar"]')
      ) {
        return;
      }

      // Allow ArrowDown / ArrowUp to scroll naturally without hijacking.
      // ArrowLeft / ArrowRight are used for slide/page navigation or video seeking.
      if (e.key === 'ArrowRight') {
        if (typeof viewerComponentRef.current?.seekBy === 'function') {
          e.preventDefault();
          viewerComponentRef.current.seekBy(5);
        } else if (typeof viewerComponentRef.current?.goToPage === 'function') {
          const nextPage = Math.min(currentPage + 1, totalPages);
          if (nextPage !== currentPage) {
            e.preventDefault();
            viewerComponentRef.current.goToPage(nextPage);
          }
        }
      } else if (e.key === 'ArrowLeft') {
        if (typeof viewerComponentRef.current?.seekBy === 'function') {
          e.preventDefault();
          viewerComponentRef.current.seekBy(-5);
        } else if (typeof viewerComponentRef.current?.goToPage === 'function') {
          const prevPage = Math.max(currentPage - 1, 1);
          if (prevPage !== currentPage) {
            e.preventDefault();
            viewerComponentRef.current.goToPage(prevPage);
          }
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [currentPage, totalPages]);

  const handlePrint = () => {
    if (!viewData || !viewData.link_settings?.allow_download) return;

    const isWatermarked = Boolean(viewData.link_settings?.enable_watermark);

    if (viewData.preview_mode === 'client_pdf') {
      if (isWatermarked && downloadUrl) {
        const inlineUrl = downloadUrl.includes('?') ? `${downloadUrl}&inline=true` : `${downloadUrl}?inline=true`;
        printPdf(inlineUrl);
      } else {
        printPdf(viewData.pdf_preview_url);
      }
    } else {
      if (viewData.type === 'pdf' && downloadUrl) {
        const inlineUrl = downloadUrl.includes('?') ? `${downloadUrl}&inline=true` : `${downloadUrl}?inline=true`;
        printPdf(inlineUrl);
      } else {
        const imageUrls = viewData.pages?.map((p) => p.url) || [];
        printImages(imageUrls);
      }
    }
  };

  const isDataroomTarget =
    publicMeta?.target_type === 'dataroom' ||
    Boolean(dataroomDocumentIdFromUrl) ||
    Boolean(parentIdFromUrl);

  if (isLoading) {
    if (isDataroomTarget) {
      return <DataroomLoadingProgress publicMeta={publicMeta} />;
    }
    return (
      <div className="h-screen w-screen bg-gray-50 p-8">
        <div className="mx-auto max-w-4xl space-y-4">
          <Skeleton className="h-12 w-1/2" />
          <Skeleton className="h-96 w-full" />
        </div>
      </div>
    );
  }

  if (protectionType === 'password') {
    return (
      <PasswordForm
        slug={slug}
        onSuccess={() => setRefetchTrigger((c) => c + 1)}
        publicMeta={publicMeta}
      />
    );
  }

  if (protectionType === 'email') {
    return (
      <EmailForm
        slug={slug}
        onSuccess={() => {
          clearStoredViewSessionId(slug);
          clearStoredReferralToken(slug);
          setViewId(null);
          viewIdRef.current = null;
          setRefetchTrigger((c) => c + 1);
        }}
        publicMeta={publicMeta}
        requiresConfirmation={error?.requiresConfirmation}
        emailToConfirm={error?.emailToConfirm}
        token={accessToken}
        refToken={!previewToken ? refFromUrl : null}
      />
    );
  }

  if (protectionType === 'nda') {
    return (
      <NDAForm
        slug={slug}
        onSuccess={(sessionId, referralToken) => {
          if (sessionId) {
            setViewId(sessionId);
            viewIdRef.current = sessionId;
            if (!previewToken) {
              writeStoredViewSessionId(slug, sessionId);
              if (referralToken) {
                writeStoredReferralToken(slug, referralToken);
                syncReferralTokenInUrl(referralToken);
              }
            }
          }
          setRefetchTrigger((c) => c + 1);
        }}
        publicMeta={publicMeta}
        refToken={!previewToken ? refFromUrl : null}
      />
    );
  }

  if (error) {
    const isExpired = error?.status === 410;

    if (isExpired) {
      return (
        <GateLayout publicMeta={publicMeta} showAccessOwnerCard={false} maxWidth="max-w-md">
          <div className="text-center py-6 space-y-3">
            <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-amber-50 dark:bg-amber-950/40 text-amber-600 dark:text-amber-400">
              <Clock className="h-6 w-6" />
            </div>
            <h1 className="text-lg font-bold text-gray-900 dark:text-white">
              {t('viewer.linkExpiredTitle')}
            </h1>
            <p className="text-xs text-gray-500 dark:text-zinc-400 leading-relaxed max-w-xs mx-auto">
              {t('viewer.linkExpiredDescription')}
            </p>
            <p className="text-xs text-gray-400 dark:text-zinc-500">
              {t('viewer.linkExpiredHint')}
            </p>
          </div>
        </GateLayout>
      );
    }

    return (
      <GateLayout publicMeta={publicMeta} showAccessOwnerCard={false} maxWidth="max-w-md">
        <div className="text-center py-6 space-y-3">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-red-50 dark:bg-red-950/40 text-red-600 dark:text-red-400">
            <AlertCircle className="h-6 w-6" />
          </div>
          <h1 className="text-lg font-bold text-gray-900 dark:text-white">
            {t('viewer.linkErrorTitle')}
          </h1>
          <p className="text-xs text-gray-500 dark:text-zinc-400 leading-relaxed max-w-xs mx-auto">
            {getLocalizedErrorMessage(error)}
          </p>
        </div>
      </GateLayout>
    );
  }

  const isDataroom =
    publicMeta?.target_type === 'dataroom' ||
    viewData?.link_type === 'dataroom' ||
    Boolean(viewData?.dataroom_context);

  if (isDataroom && viewData) {
    return (
      <ViewerErrorBoundary>
        <Suspense
          fallback={
            <DataroomLoadingProgress
              publicMeta={publicMeta}
              targetName={viewData?.name || publicMeta?.target_name}
            />
          }
        >
          {previewToken && showPreviewBanner && (
            <PreviewBanner onClose={() => setShowPreviewBanner(false)} />
          )}
          <DataroomViewer data={viewData} slug={slug} viewId={viewId} publicMeta={publicMeta} />
        </Suspense>
      </ViewerErrorBoundary>
    );
  }

  // Document-specific state and handlers
  const PREVIEWABLE_TYPES = ['image', 'pdf', 'document', 'video', 'spreadsheet', 'markdown'];
  const isPreviewable = viewData && PREVIEWABLE_TYPES.includes(viewData.type);
  const canDownload = Boolean(viewData?.link_settings?.allow_download);
  const isQnaEnabled = viewData?.link_settings?.enable_qna !== false;
  const isVideo = viewData && viewData.type === 'video';
  const isVideoReady = isVideo && viewData.preview_status === 'ready';
  const isSpreadsheet = viewData && viewData.preview_mode === 'spreadsheet';
  const isSpreadsheetReady = isSpreadsheet && (viewData.preview_status === 'ready' || Boolean(viewData.spreadsheet_preview_url));
  const isMarkdown = viewData && viewData.preview_mode === 'markdown';
  const isMarkdownReady = isMarkdown && (viewData.preview_status === 'ready' || Boolean(viewData.markdown_preview_url));
  const canRenderPages = hasRenderablePages(viewData);
  const showPreviewState = viewData && isPreviewable && !viewData.download_only && (
    isVideo
      ? !isVideoReady
      : isSpreadsheet
        ? !isSpreadsheetReady
        : isMarkdown
          ? !isMarkdownReady
          : (!canRenderPages && viewData.preview_mode !== 'client_pdf')
  );
  const qnaButtonLabel = (isQnaOpen
    ? t('qna.closeQna', { defaultValue: 'Close Q&A' })
    : t('qna.openQna', { defaultValue: 'Open Q&A' })) +
    (qnaThreadCount > 0 ? `, ${t('qna.threadsCount', { count: qnaThreadCount, defaultValue: `${qnaThreadCount} threads` })}` : '');

  let downloadUrl = `/api/v1/links/${slug}/download-file/`;
  if (dataroomDocumentIdFromUrl) {
    downloadUrl += `?dataroom_document_id=${dataroomDocumentIdFromUrl}`;
  } else if (
    viewData?.link_type === 'document' &&
    viewData?.external_signing?.enabled &&
    viewData?.external_signing?.current_version?.id
  ) {
    downloadUrl += `?version_id=${encodeURIComponent(viewData.external_signing.current_version.id)}`;
  }

  const externalSigningBar =
    viewData?.link_type === 'document' && viewData?.external_signing?.enabled ? (
      <ExternalSigningBar
        slug={slug}
        downloadUrl={downloadUrl}
        documentName={viewData.name}
        externalSigning={viewData.external_signing}
        isPreview={Boolean(previewToken)}
        onSubmissionUpdated={(updatedSubmission) => {
          setViewData((prev) =>
            prev
              ? {
                  ...prev,
                  external_signing: {
                    ...prev.external_signing,
                    current_submission: updatedSubmission,
                  },
                }
              : prev
          );
        }}
      />
    ) : null;

  const effectiveLogoUrl = viewData?.resolved_brand_logo_url || viewData?.dataroom_context?.resolved_brand_logo_url || publicMeta?.resolved_brand_logo_url || brandLogoUrl;

  if (viewData && (viewData.download_only || !isPreviewable)) {
    const isWatermarkedVideoBlocked = viewData.type === 'video' && 
      viewData.link_settings?.enable_watermark && 
      viewData.download_only;

    return (
      <div className="relative flex flex-col h-screen w-screen overflow-hidden bg-gray-50">
        {previewToken && showPreviewBanner && (
          <PreviewBanner onClose={() => setShowPreviewBanner(false)} />
        )}
        <DocumentViewerHeader
          documentName={viewData.name}
          brandName={brandName}
          brandLogoUrl={effectiveLogoUrl}
          brandWebsiteUrl={brandWebsiteUrl}
          isQnaEnabled={false}
          hasViewSession={Boolean(viewId)}
        />
        {externalSigningBar}
        <div className="flex-1 flex items-center justify-center p-4 overflow-y-auto">
          <div className="w-full max-w-xl rounded-2xl bg-white border border-gray-200/80 p-8 sm:p-10 text-center shadow-xl shadow-gray-200/50">
            <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl">
              {isWatermarkedVideoBlocked ? (
                <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-amber-50 text-amber-600 ring-8 ring-amber-50/50">
                  <AlertTriangle className="h-8 w-8" />
                </div>
              ) : (
                <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-gray-100 text-gray-600 ring-8 ring-gray-100/60">
                  <FileDown className="h-8 w-8" />
                </div>
              )}
            </div>
            <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-gray-900 truncate" title={viewData.name}>
              {viewData.name}
            </h1>
            {viewData.file_size ? (
              <p className="mt-1 text-sm font-medium text-gray-500">{formatBytes(viewData.file_size)}</p>
            ) : null}
            <p className="mt-3 mb-6 text-sm text-gray-600 leading-relaxed max-w-sm mx-auto">
              {isWatermarkedVideoBlocked
                ? t('viewer.watermarkedVideoBlockedNotice')
                : t('viewer.previewNotAvailableNotice')}
            </p>
            {isWatermarkedVideoBlocked ? (
              <Button size="lg" className="w-full h-11 rounded-xl font-medium" disabled>
                {t('viewer.downloadRestricted')}
              </Button>
            ) : canDownload ? (
              <Button asChild size="lg" className="w-full h-11 rounded-xl font-medium gap-2 shadow-sm">
                <a href={downloadUrl} download={viewData.name}>
                  <FileDown className="h-4 w-4" />
                  <span>{t('viewer.download')}</span>
                </a>
              </Button>
            ) : (
              <div>
                <Button size="lg" className="w-full h-11 rounded-xl font-medium gap-2" disabled>
                  <FileDown className="h-4 w-4" />
                  <span>{t('viewer.download')}</span>
                </Button>
                <p className="mt-2.5 text-xs text-gray-500">
                  {t('viewer.downloadDisabledNotice')}
                </p>
              </div>
            )}
          </div>
        </div>
        {!isPoweredByDismissed && (
          <div
            data-testid="viewer-powered-by-pill"
            className="pointer-events-auto absolute bottom-2 right-2 sm:bottom-3 sm:right-3 z-20 flex items-center gap-1 rounded-full border border-gray-200/80 bg-white/80 px-2.5 py-1 text-[11px] leading-none text-gray-600 shadow-sm backdrop-blur-md transition-colors hover:bg-white/95 dark:border-zinc-700/80 dark:bg-zinc-900/80 dark:text-zinc-300 dark:hover:bg-zinc-900/95 print:hidden select-none"
          >
            <a
              href="https://www.coneshare.com/"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-full hover:text-gray-900 dark:hover:text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t('viewer.poweredBy', { defaultValue: 'Powered by' })}{' '}
              <span className="font-semibold text-gray-900 dark:text-zinc-100">Coneshare</span>
            </a>
            <button
              type="button"
              onClick={() => setIsPoweredByDismissed(true)}
              aria-label={t('common.dismiss', { defaultValue: 'Dismiss' })}
              title={t('common.dismiss', { defaultValue: 'Dismiss' })}
              className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-gray-400 hover:bg-gray-200/70 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X className="h-2.5 w-2.5" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    );
  }

  if (showPreviewState) {
    const isQnaVisible = isQnaEnabled && isPreviewFailed(viewData);

    return (
      <div className={`relative flex flex-col h-screen w-screen overflow-hidden bg-gray-50 transition-[padding] duration-200 ${isQnaOpen ? 'lg:pr-[34rem] xl:pr-[38rem]' : ''}`}>
        {previewToken && showPreviewBanner && (
          <PreviewBanner onClose={() => setShowPreviewBanner(false)} />
        )}
        <DocumentViewerHeader
          documentName={viewData.name}
          brandName={brandName}
          brandLogoUrl={brandLogoUrl}
          brandWebsiteUrl={brandWebsiteUrl}
          isQnaEnabled={isQnaVisible}
          isQnaOpen={isQnaOpen}
          onToggleQna={() => setIsQnaOpen((current) => !current)}
          qnaButtonLabel={qnaButtonLabel}
          qnaThreadCount={qnaThreadCount}
          hasViewSession={Boolean(viewId)}
        />
        {externalSigningBar}
        <div className="flex-1 flex items-center justify-center p-4 overflow-hidden">
          <ViewerErrorBoundary>
            <Suspense
              fallback={
                <div className="flex h-full w-full items-center justify-center p-8">
                  <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                </div>
              }
            >
              <PreviewStatePanel
                documentData={viewData}
                allowDownload={canDownload}
                downloadUrl={downloadUrl}
              />
            </Suspense>
          </ViewerErrorBoundary>
        </div>
        <QnAPanel
          open={isQnaVisible && isQnaOpen}
          onOpenChange={setIsQnaOpen}
          slug={slug}
          viewId={viewId}
          dataroomDocumentId={dataroomDocumentIdFromUrl || null}
          contextLabel={viewData.name}
          onThreadCountChange={setQnaThreadCount}
        />
        {!isPoweredByDismissed && (
          <div
            data-testid="viewer-powered-by-pill"
            className="pointer-events-auto absolute bottom-2 right-2 sm:bottom-3 sm:right-3 z-20 flex items-center gap-1 rounded-full border border-gray-200/80 bg-white/80 px-2.5 py-1 text-[11px] leading-none text-gray-600 shadow-sm backdrop-blur-md transition-colors hover:bg-white/95 dark:border-zinc-700/80 dark:bg-zinc-900/80 dark:text-zinc-300 dark:hover:bg-zinc-900/95 print:hidden select-none"
          >
            <a
              href="https://www.coneshare.com/"
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-full hover:text-gray-900 dark:hover:text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t('viewer.poweredBy', { defaultValue: 'Powered by' })}{' '}
              <span className="font-semibold text-gray-900 dark:text-zinc-100">Coneshare</span>
            </a>
            <button
              type="button"
              onClick={() => setIsPoweredByDismissed(true)}
              aria-label={t('common.dismiss', { defaultValue: 'Dismiss' })}
              title={t('common.dismiss', { defaultValue: 'Dismiss' })}
              className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-gray-400 hover:bg-gray-200/70 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <X className="h-2.5 w-2.5" aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    );
  }

  const isVideoMode = viewData?.preview_mode === 'video';

  return (
    <div
      ref={viewerRef}
      className={`relative flex flex-col h-screen w-screen overflow-hidden transition-colors duration-300 ${isVideoMode ? 'bg-zinc-900' : 'bg-gray-50'} transition-[padding] duration-200 ${isQnaOpen ? 'lg:pr-[34rem] xl:pr-[38rem]' : ''}`}
    >
      {previewToken && showPreviewBanner && (
        <PreviewBanner onClose={() => setShowPreviewBanner(false)} />
      )}
      <DocumentViewerHeader
        documentName={viewData?.name}
        brandName={brandName}
        brandLogoUrl={effectiveLogoUrl}
        brandWebsiteUrl={brandWebsiteUrl}
        isQnaEnabled={isQnaEnabled}
        isQnaOpen={isQnaOpen}
        onToggleQna={() => setIsQnaOpen((current) => !current)}
        qnaButtonLabel={qnaButtonLabel}
        qnaThreadCount={qnaThreadCount}
        hasViewSession={Boolean(viewId)}
      />
      {externalSigningBar}
      {viewData && (
        <div className="relative flex flex-col flex-1 min-h-0 w-full overflow-hidden">
          {viewData.preview_mode !== 'video' && (
            <ViewerToolbar
              allowDownload={Boolean(viewData.link_settings?.allow_download)}
              downloadUrl={downloadUrl}
              downloadFileName={viewData.name}
              downloadDocumentId={dataroomDocumentIdFromUrl || null}
              onFullScreen={handleFullScreen}
              onZoomIn={handleZoomIn}
              onZoomOut={handleZoomOut}
              zoomLevel={zoomLevel}
              isFitActive={isFitActive}
              onFitWidth={handleFitWidth}
              onPageChange={handlePageChange}
              currentPage={currentPage}
              totalPages={totalPages}
              viewId={viewId}
              previewMode={viewData.preview_mode}
              onPrint={handlePrint}
              isWatermarked={Boolean(viewData.link_settings?.enable_watermark)}
            />
          )}
          <div className="flex-1 min-h-0 w-full overflow-hidden">
          <ViewerErrorBoundary>
            <Suspense
              fallback={
                <div className="flex h-full w-full items-center justify-center p-8">
                  <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                </div>
              }
            >
              {viewData.preview_mode === 'video' ? (
                <div className="flex h-full w-full items-center justify-center p-8">
                  <VideoViewer
                    ref={viewerComponentRef}
                    videoUrl={viewData.video_preview_url}
                    viewId={viewId}
                    allowDownload={viewData.link_settings?.allow_download}
                    downloadUrl={downloadUrl}
                    onTokenExpired={() => setRefetchTrigger((c) => c + 1)}
                  />
                </div>
              ) : viewData.preview_mode === 'spreadsheet' ? (
                <SpreadsheetViewer
                  key={dataroomDocumentIdFromUrl || viewData?.id || 'spreadsheet'}
                  ref={viewerComponentRef}
                  spreadsheetUrl={viewData.spreadsheet_preview_url}
                  title={viewData.name}
                  viewId={viewId}
                  watermarkText={
                    viewData.link_settings?.enable_watermark
                      ? (viewData.link_settings.resolved_watermark_text || viewData.link_settings.watermark_text || '')
                      : ''
                  }
                  allowDownload={viewData.link_settings?.allow_download ?? true}
                  canCopy={viewData.link_settings?.can_copy ?? null}
                  zoomLevel={zoomLevel}
                  onZoomChange={setZoomLevel}
                  onFitModeChange={setIsFitActive}
                  onPageChange={setCurrentPage}
                  onDocumentLoad={handleDocumentLoad}
                  documentData={viewData}
                />
              ) : viewData.preview_mode === 'markdown' ? (
                <MarkdownViewer
                  ref={viewerComponentRef}
                  markdownUrl={viewData.markdown_preview_url}
                  title={viewData.name}
                  viewId={viewId}
                  watermarkText={
                    viewData.link_settings?.enable_watermark
                      ? (viewData.link_settings.resolved_watermark_text || viewData.link_settings.watermark_text || '')
                      : ''
                  }
                  allowDownload={viewData.link_settings?.allow_download ?? true}
                  canCopy={viewData.link_settings?.can_copy ?? null}
                  zoomLevel={zoomLevel}
                  documentData={viewData}
                />
              ) : viewData.preview_mode === 'client_pdf' ? (
                <PdfJsViewer
                  ref={viewerComponentRef}
                  pdfUrl={viewData.pdf_preview_url}
                  viewId={viewId}
                  watermarkText={
                    viewData.link_settings?.enable_watermark
                      ? (viewData.link_settings.resolved_watermark_text || viewData.link_settings.watermark_text || '')
                      : ''
                  }
                  allowDownload={Boolean(viewData.link_settings?.allow_download)}
                  isWatermarked={Boolean(viewData.link_settings?.enable_watermark)}
                  zoomLevel={zoomLevel}
                  onPageChange={setCurrentPage}
                  onDocumentLoad={handleDocumentLoad}
                  documentData={viewData}
                />
              ) : (
                <PreviewViewer
                  ref={viewerComponentRef}
                  documentData={viewData}
                  zoomLevel={zoomLevel}
                  onPageChange={setCurrentPage}
                  viewId={viewId}
                />
              )}
            </Suspense>
          </ViewerErrorBoundary>
          </div>
          <QnAPanel
            open={isQnaEnabled && isQnaOpen}
            onOpenChange={setIsQnaOpen}
            slug={slug}
            viewId={viewId}
            dataroomDocumentId={dataroomDocumentIdFromUrl || null}
            contextLabel={viewData.name}
            onThreadCountChange={setQnaThreadCount}
          />
          {!isPoweredByDismissed && (
            <div
              data-testid="viewer-powered-by-pill"
              className="pointer-events-auto absolute bottom-2 right-2 sm:bottom-3 sm:right-3 z-20 flex items-center gap-1 rounded-full border border-gray-200/80 bg-white/80 px-2.5 py-1 text-[11px] leading-none text-gray-600 shadow-sm backdrop-blur-md transition-colors hover:bg-white/95 dark:border-zinc-700/80 dark:bg-zinc-900/80 dark:text-zinc-300 dark:hover:bg-zinc-900/95 print:hidden select-none"
            >
              <a
                href="https://www.coneshare.com/"
                target="_blank"
                rel="noopener noreferrer"
                className="rounded-full hover:text-gray-900 dark:hover:text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {t('viewer.poweredBy', { defaultValue: 'Powered by' })}{' '}
                <span className="font-semibold text-gray-900 dark:text-zinc-100">Coneshare</span>
              </a>
              <button
                type="button"
                onClick={() => setIsPoweredByDismissed(true)}
                aria-label={t('common.dismiss', { defaultValue: 'Dismiss' })}
                title={t('common.dismiss', { defaultValue: 'Dismiss' })}
                className="ml-0.5 inline-flex h-4 w-4 items-center justify-center rounded-full text-gray-400 hover:bg-gray-200/70 hover:text-gray-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-200 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <X className="h-2.5 w-2.5" aria-hidden="true" />
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
