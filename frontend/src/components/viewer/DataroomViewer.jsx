import { useCallback, useEffect, useId, useMemo, useRef, useState, lazy, Suspense } from 'react';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import {
  HomeIcon,
  ChevronRight,
  DownloadIcon,
  FolderDown,
  Archive,
  MoreHorizontal,
  Eye,
  MessageCircle,
  AlertTriangle,
  ChevronsLeft,
  ChevronsRight,
  PanelLeft,
  Search,
  LayoutGrid,
  List as ListIcon,
  Lock,
  FileText,
  X,
} from 'lucide-react';
import { formatRelativeTime } from '../../utils/formatters';
import { mergeDataroomListing } from '../../utils/dataroomListing';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import { formatBytes } from '../../lib/formatters';
import { FileTypeIcon, getDocumentBadgeStyle } from '../documents/FileTypeIcon';
import { Button } from '../ui/Button';
import { QnAPanel } from './QnAPanel';
import { DocumentViewerHeader } from './DocumentViewerHeader';
import { DataroomBannerGallery } from './DataroomBannerGallery';
import { DataroomDefaultHeroBanner } from './DataroomDefaultHeroBanner';
import { DataroomFeaturedGrid } from './DataroomFeaturedGrid';
import { DataroomFolderGrid } from './DataroomFolderGrid';
import { DataroomDocumentCard } from './DataroomDocumentCard';
import { DataroomFileTree, DataroomFileTreeDrawer } from './DataroomFileTree';
import { ViewerToolbar } from './ViewerToolbar';
import { PreviewViewer } from '../documents/PreviewViewer';

const PdfJsViewer = lazy(() => import('../documents/PdfJsViewer').then(m => ({ default: m.PdfJsViewer })));
const VideoViewer = lazy(() => import('../documents/VideoViewer').then(m => ({ default: m.VideoViewer })));
const SpreadsheetViewer = lazy(() => import('../documents/SpreadsheetViewer').then(m => ({ default: m.SpreadsheetViewer })));
const MarkdownViewer = lazy(() => import('../documents/MarkdownViewer').then(m => ({ default: m.MarkdownViewer })));
import { printPdf, printImages } from '../../lib/print';
import {
  hasRenderablePages,
  isPreviewPending,
} from '../../utils/previewState';
import { PreviewStatePanel } from '../documents/PreviewStatePanel';
import {
  downloadDataroomFolder,
  downloadDataroomArchive,
  getPublicQnaSummary,
  getShareLinkViewData,
  recordDataroomVisit,
} from '../../services/api';
import { DATAROOM_VIEWER_PAGE_SIZE } from '../../constants/pagination';
import { useBranding } from '../../contexts/BrandingProvider';
import { LanguagePicker } from '../common/LanguagePicker';

const PREVIEW_POLL_INTERVAL_MS = 3000;

function ListItem({ item, onItemClick, onDownloadClick, onQnaClick, qnaEnabled = true, showIndex = false, index = null }) {
  const { t } = useTranslation();
  const isFolder = item.type === 'folder';
  const isVideo = item.document_type === 'video' || item.type === 'video';
  const indexLabel = index !== null ? `#${String(index).padStart(2, '0')}` : null;

  return (
    <article
      data-testid={`document-row-${item.id}`}
      className="flex flex-col sm:flex-row sm:items-center justify-between p-3.5 sm:p-4 rounded-xl bg-white hover:bg-gray-50/70 border border-gray-200/60 shadow-2xs hover:shadow-xs hover:border-gray-300 transition-all gap-3"
    >
      <div className="flex items-start sm:items-center gap-3 min-w-0 flex-1">
        {showIndex && indexLabel && (
          <span className="font-mono text-xs text-gray-400 font-bold shrink-0 mt-0.5 sm:mt-0">
            {indexLabel}
          </span>
        )}
        <div className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border ${getDocumentBadgeStyle(isFolder ? 'folder' : item.document_type)}`}>
          <FileTypeIcon
            type={isFolder ? 'folder' : item.document_type}
            className="h-5 w-5 shrink-0"
            palette="viewer"
          />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 flex-wrap">
            <button
              type="button"
              onClick={() => onItemClick(item)}
              className="truncate text-left text-sm sm:text-base font-medium text-gray-900 hover:text-primary transition-colors"
              title={item.name || item.document_name}
            >
              {item.name || item.document_name}
            </button>
            {!isFolder && item.document_type && (
              <span className="px-1.5 py-0.5 rounded bg-gray-100 font-mono text-[10px] text-gray-600 uppercase font-semibold">
                {item.document_type}
              </span>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs text-gray-500 mt-0.5 flex-wrap">
            {!isFolder && typeof item.file_size === 'number' && (
              <span>{formatBytes(item.file_size)}</span>
            )}
            {item.updated_at && (
              <>
                {!isFolder && typeof item.file_size === 'number' && <span>•</span>}
                <span>{formatRelativeTime(item.updated_at)}</span>
              </>
            )}
            {item.enable_watermark && (
              <>
                <span>•</span>
                <span className="inline-flex items-center gap-0.5 text-gray-500 dark:text-gray-400">
                  <Lock className="h-3 w-3" />
                  <span>{t('viewer.watermarked', { defaultValue: 'Watermarked' })}</span>
                </span>
              </>
            )}
          </div>
        </div>
      </div>

      <div className="flex items-center justify-end gap-1.5 sm:gap-2 shrink-0 self-end sm:self-center ml-auto">
        {qnaEnabled && onQnaClick && (
          <Button
            variant="ghost"
            size="icon"
            className="hidden sm:inline-flex h-8 w-8 text-gray-500 hover:text-gray-900"
            title={t('qna.askQuestion', { defaultValue: 'Ask question' })}
            onClick={(e) => {
              e.stopPropagation();
              onQnaClick(item);
            }}
          >
            <MessageCircle className="h-4 w-4" />
          </Button>
        )}
        {item.allow_download && onDownloadClick && (
          <Button
            variant="ghost"
            size="icon"
            className="hidden sm:inline-flex h-8 w-8 text-gray-500 hover:text-gray-900"
            title={t('viewer.download', { defaultValue: 'Download' })}
            onClick={(e) => {
              e.stopPropagation();
              onDownloadClick(item);
            }}
          >
            <DownloadIcon className="h-4 w-4" />
          </Button>
        )}
        <Button
          size="sm"
          className="h-8 px-3 text-xs font-medium gap-1.5 shrink-0 rounded-lg bg-gray-950 hover:bg-gray-800 text-white shadow-xs transition-all"
          onClick={(e) => {
            e.stopPropagation();
            onItemClick(item);
          }}
        >
          <Eye className="h-3.5 w-3.5" />
          <span>
            {isVideo
              ? t('viewer.watchVideo', { defaultValue: 'Watch Video' })
              : t('viewer.viewDocument', { defaultValue: 'View Document' })}
          </span>
        </Button>
        <DropdownMenu.Root>
          <DropdownMenu.Trigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="sm:hidden h-8 w-8 text-gray-500 hover:text-gray-900 shrink-0"
              onClick={(e) => {
                e.stopPropagation();
              }}
              aria-label={t('common.actionsFor', { name: item.name || item.document_name, defaultValue: `Actions for ${item.name || item.document_name}` })}
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content
              className="z-[9999] w-40 origin-top-right rounded-md bg-white p-1 shadow-lg ring-1 ring-black ring-opacity-5 focus:outline-none"
              sideOffset={5}
              align="end"
              onCloseAutoFocus={(e) => e.preventDefault()}
            >
              <DropdownMenu.Item
                onSelect={(e) => {
                  e.stopPropagation();
                  onItemClick(item);
                }}
                className="flex w-full cursor-pointer items-center gap-x-2 rounded-sm px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none"
              >
                <Eye className="h-4 w-4" aria-hidden="true" />
                <span>{t('viewer.view')}</span>
              </DropdownMenu.Item>
              {item.allow_download && (
                <DropdownMenu.Item
                  onSelect={(e) => {
                    e.stopPropagation();
                    onDownloadClick(item);
                  }}
                  className="flex w-full cursor-pointer items-center gap-x-2 rounded-sm px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none"
                >
                  <DownloadIcon className="h-4 w-4" aria-hidden="true" />
                  <span>{t('viewer.download')}</span>
                </DropdownMenu.Item>
              )}
              {qnaEnabled && (
                <DropdownMenu.Item
                  onSelect={(e) => {
                    e.stopPropagation();
                    onQnaClick(item);
                  }}
                  className="flex w-full cursor-pointer items-center gap-x-2 rounded-sm px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none"
                >
                  <MessageCircle className="h-4 w-4" aria-hidden="true" />
                  <span>{t('qna.title')}</span>
                </DropdownMenu.Item>
              )}
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu.Root>
      </div>
    </article>
  );
}

const DESKTOP_TREE_MEDIA_QUERY = '(min-width: 1024px)';

function getIsDesktopViewport() {
  if (typeof window === 'undefined') return true;
  if (typeof window.matchMedia === 'function') {
    return window.matchMedia(DESKTOP_TREE_MEDIA_QUERY).matches;
  }
  return window.innerWidth >= 1024;
}

export function DataroomViewer({ data, slug, viewId, publicMeta }) {
  const { t } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();
  const { brandName, brandLogoUrl, brandWebsiteUrl } = useBranding();
  const dataroomDocumentIdFromUrl = searchParams.get('dataroom_document_id');
  const parentIdFromUrl = searchParams.get('parent_id');

  const [scopeData, setScopeData] = useState(() => {
    if (data && data.link_type === 'dataroom') {
      return data;
    }
    if (data && data.dataroom_context) {
      return {
        id: data.dataroom_context.id,
        name: data.dataroom_context.name,
        updated_at: data.dataroom_context.updated_at || data.updated_at,
        created_at: data.dataroom_context.created_at || data.created_at,
        show_file_index: data.dataroom_context.show_file_index,
        branding_banner: data.dataroom_context.branding_banner,
        banner_mode: data.dataroom_context.banner_mode,
        banner_images: data.dataroom_context.banner_images || [],
        logo_mode: data.dataroom_context.logo_mode,
        brand_logo_override: data.dataroom_context.brand_logo_override,
        resolved_brand_logo_url: data.dataroom_context.resolved_brand_logo_url,
        brand_primary_color: data.dataroom_context.brand_primary_color,
        brand_secondary_color: data.dataroom_context.brand_secondary_color,
        brand_accent_color: data.dataroom_context.brand_accent_color,
        breadcrumbs: [],
        items: [],
      };
    }
    return data;
  });

  const [documentViewData, setDocumentViewData] = useState(() => {
    if (data && data.link_type === 'document') {
      return data;
    }
    return null;
  });
  const [loadedDocumentId, setLoadedDocumentId] = useState(() => {
    if (data && data.link_type === 'document') {
      return dataroomDocumentIdFromUrl || data.id || null;
    }
    return null;
  });

  const [currentDataroomVisitId, setCurrentDataroomVisitId] = useState(null);

  const selectedDocumentId = searchParams.get('dataroom_document_id') || null;
  const showDocumentViewer = Boolean(selectedDocumentId);
  const selectedDocumentIdRef = useRef(selectedDocumentId);
  selectedDocumentIdRef.current = selectedDocumentId;
  const [isDocumentLoading, setIsDocumentLoading] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [isNavigating, setIsNavigating] = useState(false);
  const [isLoadingMore, setIsLoadingMore] = useState(false);
  // null until the root listing is known, so an empty dataroom is not fetched again.
  const [rootItems, setRootItems] = useState(null);
  const [rootLoadFailed, setRootLoadFailed] = useState(false);
  const isRootLoadingRef = useRef(false);
  const [isDownloadingAll, setIsDownloadingAll] = useState(false);
  const [isPoweredByDismissed, setIsPoweredByDismissed] = useState(false);
  const [qnaContext, setQnaContext] = useState(null);
  const [currentScopeQnaThreadCount, setCurrentScopeQnaThreadCount] = useState(0);
  const [activeDocQnaState, setActiveDocQnaState] = useState({ docId: null, count: 0 });
  const activeDocQnaVersionRef = useRef(0);
  const activeDocQnaThreadCount = (
    selectedDocumentId
    && activeDocQnaState.docId !== null
    && String(activeDocQnaState.docId) === String(selectedDocumentId)
  ) ? activeDocQnaState.count : 0;
  const [isDesktopViewport, setIsDesktopViewport] = useState(getIsDesktopViewport);
  const [isMobileTreeOpen, setIsMobileTreeOpen] = useState(false);
  const [hasOpenedMobileTree, setHasOpenedMobileTree] = useState(false);
  const mobileTreeDrawerId = useId();
  const mobileTreeTriggerRef = useRef(null);
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState(() => {
    try {
      return localStorage.getItem('coneshare_dataroom_sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return undefined;
    }

    const mediaQuery = window.matchMedia(DESKTOP_TREE_MEDIA_QUERY);
    setIsDesktopViewport(mediaQuery.matches);
    const handleChange = (event) => {
      setIsDesktopViewport(event.matches);
    };

    if (typeof mediaQuery.addEventListener === 'function') {
      mediaQuery.addEventListener('change', handleChange);
      return () => mediaQuery.removeEventListener('change', handleChange);
    }
    if (typeof mediaQuery.addListener === 'function') {
      mediaQuery.addListener(handleChange);
      return () => mediaQuery.removeListener(handleChange);
    }
    return undefined;
  }, []);

  const handleOpenMobileTree = useCallback(() => {
    setHasOpenedMobileTree(true);
    setIsMobileTreeOpen(true);
  }, []);

  const handleToggleSidebarCollapse = useCallback(() => {
    setIsSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('coneshare_dataroom_sidebar_collapsed', String(next));
      } catch (err) {
        console.error('Failed to save sidebar collapsed state', err);
      }
      return next;
    });
  }, []);
  const requestRef = useRef(0);
  const docRequestRef = useRef(0);
  const activeDocIdRef = useRef(null);
  const lastRecordedVisitRef = useRef(null);
  const visitRequestRef = useRef(0);
  const initialFolderLoadedRef = useRef(false);

  // Document viewing sub-states
  const [currentPage, setCurrentPage] = useState(1);
  const [zoomLevel, setZoomLevel] = useState(1);
  const [isFitActive, setIsFitActive] = useState(false);
  const [totalPages, setTotalPages] = useState(1);

  const viewerRef = useRef(null);
  const viewerComponentRef = useRef(null);

  // Synchronize totalPages with documentViewData when it loads
  useEffect(() => {
    if (documentViewData) {
      setTotalPages(documentViewData.num_pages || (documentViewData.pages?.length || 1));
    }
  }, [documentViewData]);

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

  useEffect(() => {
    const handleFullscreenChange = () => {
      setIsFullscreen(Boolean(viewerRef.current && document.fullscreenElement === viewerRef.current));
    };
    document.addEventListener('fullscreenchange', handleFullscreenChange);
    return () => document.removeEventListener('fullscreenchange', handleFullscreenChange);
  }, []);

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

  const handleDownloadFolder = useCallback(async (folder, isHeader = false) => {
    if (!slug || !folder?.id) return;
    if (isHeader) {
      setIsDownloadingAll(true);
    }
    try {
      await downloadDataroomFolder(slug, folder.id, viewId);
      toast.success(t('viewer.downloadStarted'));
    } catch (error) {
      console.error('Failed to download folder:', error);
      toast.error(t('viewer.downloadFolderFailed'));
    } finally {
      if (isHeader) {
        setIsDownloadingAll(false);
      }
    }
  }, [slug, viewId, t]);

  const handleDownloadDocument = (doc) => {
    const params = new URLSearchParams({ dataroom_document_id: doc.id });
    if (viewId) {
      params.set('view_session_id', viewId);
    }
    const downloadUrl = `/api/v1/links/${slug}/download-file/?${params.toString()}`;
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.setAttribute('download', doc.name || doc.document_name);
    document.body.appendChild(link);
    link.click();
    link.remove();
  };

  const handleDownloadClick = (item) => {
    if (item.type === 'folder') {
      handleDownloadFolder(item);
    } else {
      handleDownloadDocument(item);
    }
  };

  const handleQnaClick = (item) => {
    setQnaContext({
      id: item.id,
      type: item.type,
      label: item.name || item.document_name,
    });
  };

  const handleCurrentScopeQnaClick = () => {
    const currentFolderId = scopeData?.current_parent_id || null;
    const nextContext = {
      id: currentFolderId,
      type: currentFolderId ? 'folder' : 'dataroom',
      label: currentFolderId
        ? breadcrumbs[breadcrumbs.length - 1]?.name || scopeData.name
        : scopeData.name,
    };
    setQnaContext((current) => (
      current
        && current.id === nextContext.id
        && current.type === nextContext.type
        ? null
        : nextContext
    ));
  };

  const [searchQuery, setSearchQuery] = useState('');
  const searchInputRef = useRef(null);
  const [viewMode, setViewMode] = useState(() => {
    try {
      return localStorage.getItem('coneshare_dataroom_view_mode') || 'list';
    } catch {
      return 'list';
    }
  });

  const handleViewModeChange = (mode) => {
    setViewMode(mode);
    try {
      localStorage.setItem('coneshare_dataroom_view_mode', mode);
    } catch {
      // ignore storage access errors
    }
  };

  const allItems = useMemo(() => (Array.isArray(scopeData.items) ? scopeData.items : []), [scopeData.items]);
  const breadcrumbs = useMemo(() => {
    return (Boolean(selectedDocumentId) && documentViewData?.dataroom_context?.breadcrumbs)
      ? documentViewData.dataroom_context.breadcrumbs
      : (Array.isArray(scopeData.breadcrumbs) ? scopeData.breadcrumbs : []);
  }, [selectedDocumentId, documentViewData?.dataroom_context?.breadcrumbs, scopeData.breadcrumbs]);
  const activePathFolderIds = useMemo(() => breadcrumbs.map((b) => String(b.id)), [breadcrumbs]);
  const currentFolderId = scopeData?.current_parent_id || null;
  const currentFolderIdRef = useRef(currentFolderId);
  currentFolderIdRef.current = currentFolderId;
  const isScopeQnaEnabled = (
    scopeData?.link_settings?.enable_qna
    ?? data?.link_settings?.enable_qna
    ?? true
  ) !== false;

  // Filter items by client-side search query
  const filteredItems = useMemo(() => {
    if (!searchQuery.trim()) return allItems;
    const q = searchQuery.trim().toLowerCase();
    return allItems.filter((item) => {
      const name = (item.name || item.document_name || '').toLowerCase();
      const docType = (item.document_type || '').toLowerCase();
      return name.includes(q) || docType.includes(q);
    });
  }, [allItems, searchQuery]);

  const featuredItems = useMemo(
    () => filteredItems.filter((item) => Boolean(item.is_starred)),
    [filteredItems]
  );
  const folderItems = useMemo(
    () => filteredItems.filter((item) => item.type === 'folder'),
    [filteredItems]
  );
  const documentItems = useMemo(
    () => filteredItems.filter((item) => item.type !== 'folder'),
    [filteredItems]
  );

  // Global ⌘K / Ctrl+K listener to focus search input
  const isMac = useMemo(() => {
    if (typeof navigator === 'undefined') return true;
    const platform =
      navigator.userAgentData?.platform ||
      navigator.platform ||
      navigator.userAgent ||
      '';
    return /Mac|iPhone|iPod|iPad/i.test(platform);
  }, []);
  const shortcutHint = isMac ? '⌘K' : 'Ctrl+K';
  const prevFileShortcutHint = isMac ? '⌥←' : 'Alt+←';
  const nextFileShortcutHint = isMac ? '⌥→' : 'Alt+→';

  useEffect(() => {
    const handleKeyDown = (e) => {
      if ((e.metaKey || e.ctrlKey) && (e.key === 'k' || e.key === 'K')) {
        if (!showDocumentViewer && !isMobileTreeOpen && searchInputRef.current) {
          e.preventDefault();
          searchInputRef.current.focus();
        }
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [showDocumentViewer, isMobileTreeOpen]);

  // Reset search filter when navigating to a different folder
  useEffect(() => {
    setSearchQuery('');
  }, [scopeData?.current_parent_id]);

  // Keep local scope state aligned with parent-provided data refreshes.
  useEffect(() => {
    initialFolderLoadedRef.current = false;
    if (data) {
      if (data.link_type === 'dataroom') {
        setScopeData(data);
      } else if (data.link_type === 'document') {
        setDocumentViewData(data);
        setLoadedDocumentId(dataroomDocumentIdFromUrl || data.id || null);
        if (data.dataroom_context) {
          setScopeData((prev) => ({
            ...prev,
            id: data.dataroom_context.id,
            name: data.dataroom_context.name,
            show_file_index: data.dataroom_context.show_file_index,
            branding_banner: data.dataroom_context.branding_banner,
            brand_primary_color: data.dataroom_context.brand_primary_color,
            brand_secondary_color: data.dataroom_context.brand_secondary_color,
            brand_accent_color: data.dataroom_context.brand_accent_color,
          }));
        }
      }
    }
  }, [data]);

  useEffect(() => {
    let isCancelled = false;
    const fetchCurrentScopeQnaThreadCount = async () => {
      if (!viewId || !isScopeQnaEnabled) {
        setCurrentScopeQnaThreadCount(0);
        return;
      }

      try {
        const response = await getPublicQnaSummary(slug, {
          viewSessionId: viewId,
          dataroomFolderId: currentFolderId,
        });
        if (!isCancelled) {
          setCurrentScopeQnaThreadCount(response.data?.thread_count || 0);
        }
      } catch (error) {
        if (!isCancelled) {
          console.error('Failed to load current scope Q&A thread count:', error);
          setCurrentScopeQnaThreadCount(0);
        }
      }
    };

    fetchCurrentScopeQnaThreadCount();
    return () => {
      isCancelled = true;
    };
  }, [slug, viewId, currentFolderId, isScopeQnaEnabled]);

  const fetchScopeData = useCallback(async (parentId, options = {}) => {
    const { append = false, offset = 0 } = options;
    const requestId = ++requestRef.current;
    if (append) {
      setIsLoadingMore(true);
    } else {
      setIsNavigating(true);
    }
    try {
      const response = await getShareLinkViewData(slug, { parentId, limit: DATAROOM_VIEWER_PAGE_SIZE, offset });
      if (requestId !== requestRef.current) return;
      if (append) {
        setScopeData((prev) => ({
          ...prev,
          items: [...(prev?.items || []), ...(response.data.items || [])],
        }));
      } else {
        setScopeData(response.data);
      }
    } catch (err) {
      if (requestId !== requestRef.current) return;
      console.error('Failed to load folder scope:', err);
      toast.error(t('viewer.loadFolderError'));
    } finally {
      if (requestId === requestRef.current) {
        if (append) {
          setIsLoadingMore(false);
        } else {
          setIsNavigating(false);
        }
      }
    }
  }, [slug, t]);

  // A document deep link starts with an empty placeholder scope, which is not a root listing.
  const isRootListing = !scopeData?.current_parent_id
    && Array.isArray(scopeData?.items)
    && (scopeData.items.length > 0 || scopeData.current_parent_id === null);

  useEffect(() => {
    if (!isRootListing) return;
    const { items, pagination } = scopeData;
    setRootLoadFailed(false);
    setRootItems((prev) => mergeDataroomListing(prev, items, Boolean(pagination?.has_more)));
  }, [isRootListing, scopeData]);

  const fetchRootItems = useCallback(async () => {
    if (isRootLoadingRef.current) return;
    isRootLoadingRef.current = true;
    setRootLoadFailed(false);
    try {
      const response = await getShareLinkViewData(slug, { parentId: null });
      const items = response.data.items || [];
      setRootItems((prev) => prev || items);
    } catch (err) {
      console.error('Failed to load root folder:', err);
      setRootLoadFailed(true);
    } finally {
      isRootLoadingRef.current = false;
    }
  }, [slug]);

  // The tree starts at the dataroom root, so deep links into a folder or document need it too.
  // On mobile/tablet (< 1024px) where the sidebar is hidden until opened, defer fetching until
  // the drawer is open so reopening after a transient error retries automatically.
  // A failed request is tried again on the next navigation or drawer reopen rather than in a loop.
  const shouldLoadTree = isDesktopViewport || isMobileTreeOpen;
  useEffect(() => {
    if (!shouldLoadTree || rootItems || isRootListing) return;
    fetchRootItems();
  }, [shouldLoadTree, rootItems, isRootListing, parentIdFromUrl, selectedDocumentId, fetchRootItems]);

  // The folder listing in the main pane, shared with the tree to avoid loading it twice.
  const scopeListing = useMemo(() => (
    scopeData?.current_parent_id
      ? {
        folderId: scopeData.current_parent_id,
        items: allItems,
        hasMore: Boolean(scopeData.pagination?.has_more),
      }
      : null
  ), [scopeData?.current_parent_id, scopeData?.pagination?.has_more, allItems]);

  useEffect(() => {
    const currentParentId = scopeData?.current_parent_id ? String(scopeData.current_parent_id) : null;
    const normalizedUrlParentId = parentIdFromUrl || null;
    if (normalizedUrlParentId === currentParentId) {
      return;
    }
    // If the URL has no parent_id on direct deep link load, let the rewrite useEffect run first
    if (dataroomDocumentIdFromUrl && !searchParams.has('parent_id')) {
      return;
    }
    fetchScopeData(normalizedUrlParentId);
  }, [fetchScopeData, parentIdFromUrl, scopeData?.current_parent_id, dataroomDocumentIdFromUrl, searchParams]);

  const handleLoadMore = useCallback(() => {
    const nextOffset = scopeData?.pagination?.next_offset;
    if (nextOffset === null || nextOffset === undefined) return;
    const normalizedUrlParentId = parentIdFromUrl || null;
    fetchScopeData(normalizedUrlParentId, { append: true, offset: nextOffset });
  }, [scopeData?.pagination?.next_offset, parentIdFromUrl, fetchScopeData]);

  // Document inline viewing logic
  // activeDocIdRef must always be cleared with documentViewData, or the guard below blocks refetches.
  const clearDocumentView = useCallback(() => {
    docRequestRef.current += 1;
    activeDocIdRef.current = null;
    setDocumentViewData(null);
    setLoadedDocumentId(null);
  }, []);

  const fetchDocumentViewData = useCallback(async (docId, { force = false, silent = false, skipProgressBar = false } = {}) => {
    if (activeDocIdRef.current === docId && !force) {
      return;
    }
    activeDocIdRef.current = docId;

    const requestId = ++docRequestRef.current;
    if (!silent) {
      setIsDocumentLoading(true);
    }
    try {
      const viewDataParams = {
        dataroomDocumentId: docId,
        viewSessionId: viewId || undefined,
      };
      const response = skipProgressBar
        ? await getShareLinkViewData(slug, viewDataParams, { skipProgressBar: true })
        : await getShareLinkViewData(slug, viewDataParams);

      if (requestId !== docRequestRef.current) return;

      setDocumentViewData(response.data);
      setLoadedDocumentId(docId);
    } catch (err) {
      if (requestId !== docRequestRef.current) return;
      console.error('Failed to load document view data:', err);
      if (activeDocIdRef.current === docId) {
        activeDocIdRef.current = null;
      }
      if (!silent) {
        setLoadedDocumentId(null);
      }
      toast.error(t('viewer.loadDocumentError'));
    } finally {
      if (requestId === docRequestRef.current && !silent) {
        setIsDocumentLoading(false);
      }
    }
  }, [slug, viewId, t]);

  useEffect(() => {
    if (selectedDocumentId) {
      if (!documentViewData || String(documentViewData.id) !== String(selectedDocumentId)) {
        fetchDocumentViewData(selectedDocumentId);
      }
    } else {
      clearDocumentView();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedDocumentId, documentViewData?.id, fetchDocumentViewData]);

  // Reset current visit ID when document changes.
  // Clearing lastRecordedVisitRef when selectedDocumentId is falsy ensures that
  // navigating away and returning to the same document correctly records the visit again.
  useEffect(() => {
    setCurrentDataroomVisitId(null);
    visitRequestRef.current += 1;
    if (!selectedDocumentId) {
      lastRecordedVisitRef.current = null;
    }
  }, [selectedDocumentId]);

  // Record visit once viewId and selectedDocumentId are both available
  useEffect(() => {
    if (!viewId || !selectedDocumentId) {
      return;
    }
    const visitKey = `${viewId}-${selectedDocumentId}`;
    if (lastRecordedVisitRef.current === visitKey) {
      return;
    }
    lastRecordedVisitRef.current = visitKey;
    const currentRequestId = ++visitRequestRef.current;
    let isCurrent = true;

    const recordVisit = async () => {
      try {
        const visitRes = await recordDataroomVisit(viewId, { dataroomDocumentId: selectedDocumentId });
        if (isCurrent && currentRequestId === visitRequestRef.current) {
          setCurrentDataroomVisitId(visitRes.data.id);
        }
      } catch (err) {
        console.error('Failed to record document visit:', err);
      }
    };

    recordVisit();
    return () => {
      isCurrent = false;
    };
  }, [viewId, selectedDocumentId]);

  // Rewrite URL on direct deep link load to include parent_id
  useEffect(() => {
    if (dataroomDocumentIdFromUrl && !searchParams.has('parent_id')) {
      const parentFolderId = data?.dataroom_context?.parent_folder_id;
      if (parentFolderId) {
        const nextParams = new URLSearchParams(searchParams);
        nextParams.set('parent_id', parentFolderId);
        setSearchParams(nextParams);
      }
    }
  }, [dataroomDocumentIdFromUrl, data, searchParams, setSearchParams, viewId]);

  // Trigger parent folder load if starting with document deep-link but folder items not loaded
  useEffect(() => {
    if (data && data.dataroom_context && !scopeData?.items?.length && !initialFolderLoadedRef.current && !parentIdFromUrl) {
      initialFolderLoadedRef.current = true;
      const parentId = searchParams.has('parent_id') ? (parentIdFromUrl || null) : data.dataroom_context.parent_folder_id;
      fetchScopeData(parentId);
    }
  }, [data, fetchScopeData, scopeData?.items?.length, parentIdFromUrl, searchParams]);

  // Reset zoom, fit & page when active document changes
  useEffect(() => {
    setCurrentPage(1);
    setZoomLevel(1);
    setIsFitActive(false);
  }, [selectedDocumentId]);

  // Synchronize documentViewData name with allItems/sidebar list updates
  useEffect(() => {
    if (selectedDocumentId && documentViewData && String(documentViewData.id) === String(selectedDocumentId)) {
      const matchingItem = allItems.find(item => item.type === 'document' && String(item.id) === String(selectedDocumentId));
      if (matchingItem && matchingItem.name !== documentViewData.name) {
        setDocumentViewData(prev => prev ? { ...prev, name: matchingItem.name } : null);
      }
    }
  }, [allItems, selectedDocumentId, documentViewData]);

  // Poll for document preview rendering status updates if pending
  useEffect(() => {
    if (!documentViewData || !isPreviewPending(documentViewData)) {
      return undefined;
    }

    const timer = window.setTimeout(() => {
      fetchDocumentViewData(selectedDocumentId, { force: true, skipProgressBar: true });
    }, PREVIEW_POLL_INTERVAL_MS);

    return () => window.clearTimeout(timer);
  }, [documentViewData, selectedDocumentId, fetchDocumentViewData]);

  const handleItemClick = useCallback(async (item, { parentId } = {}) => {
    if (item.type === 'folder') {
      if (viewId) {
        recordDataroomVisit(viewId, { dataroomFolderId: item.id }).catch((err) => {
          console.error('Failed to record folder visit:', err);
        });
      }
      const nextParams = new URLSearchParams(searchParams);
      nextParams.set('parent_id', item.id);
      nextParams.delete('dataroom_document_id');
      setSearchParams(nextParams);
    } else {
      setIsMobileTreeOpen(false);
      if (documentViewData && String(documentViewData.id) === String(item.id) && documentViewData.name !== item.name) {
        setDocumentViewData(prev => prev ? { ...prev, name: item.name } : null);
      }
      const nextParams = new URLSearchParams(searchParams);
      nextParams.set('dataroom_document_id', item.id);
      if (parentId !== undefined) {
        // The tree can open a document outside the current folder. Follow it, so that
        // the previous and next buttons use the document's own folder.
        nextParams.set('parent_id', parentId || '');
      } else if (!nextParams.has('parent_id')) {
        nextParams.set('parent_id', '');
      }
      setSearchParams(nextParams);

      if (String(selectedDocumentId) === String(item.id) && !documentViewData && !isDocumentLoading) {
        fetchDocumentViewData(item.id, { force: true });
      }
    }
  }, [
    viewId,
    searchParams,
    setSearchParams,
    documentViewData,
    selectedDocumentId,
    isDocumentLoading,
    fetchDocumentViewData,
  ]);

  const siblingDocs = useMemo(() => allItems.filter((item) => item.type === 'document'), [allItems]);
  const currentIndex = useMemo(() => {
    if (!selectedDocumentId) return -1;
    return siblingDocs.findIndex((item) => String(item.id) === String(selectedDocumentId));
  }, [siblingDocs, selectedDocumentId]);

  const hasPrevSibling = currentIndex > 0;
  const hasNextSibling = currentIndex !== -1 && currentIndex < siblingDocs.length - 1;

  const onPrevSibling = useCallback(() => {
    if (hasPrevSibling) {
      handleItemClick(siblingDocs[currentIndex - 1]);
    }
  }, [hasPrevSibling, currentIndex, siblingDocs, handleItemClick]);

  const onNextSibling = useCallback(() => {
    if (hasNextSibling) {
      handleItemClick(siblingDocs[currentIndex + 1]);
    }
  }, [hasNextSibling, currentIndex, siblingDocs, handleItemClick]);

  // Keyboard navigation event listener
  useEffect(() => {
    if (!selectedDocumentId || isMobileTreeOpen) {
      return undefined;
    }

    const handleKeyDown = (e) => {
      if (
        ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement?.tagName) ||
        document.activeElement?.isContentEditable
      ) {
        return;
      }

      // Alt+Left / Alt+Right switches to previous / next sibling file in the folder.
      // Always preventDefault at boundaries too so browsers don't trigger history Back/Forward.
      if (e.altKey && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
        if (e.key === 'ArrowLeft') {
          e.preventDefault();
          if (!e.repeat && hasPrevSibling) {
            onPrevSibling();
          }
          return;
        }
        if (e.key === 'ArrowRight') {
          e.preventDefault();
          if (!e.repeat && hasNextSibling) {
            onNextSibling();
          }
          return;
        }
      }

      // Do not hijack modified keys or roving-tabindex navigation inside the viewer toolbar.
      if (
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
  }, [selectedDocumentId, isMobileTreeOpen, currentPage, totalPages, hasPrevSibling, hasNextSibling, onPrevSibling, onNextSibling]);

  const handlePrint = () => {
    if (!documentViewData || !documentViewData.link_settings?.allow_download) return;

    const isWatermarked = Boolean(
      documentViewData.link_settings?.enable_watermark ?? scopeData?.link_settings?.enable_watermark
    );

    if (documentViewData.preview_mode === 'client_pdf') {
      if (isWatermarked && docDownloadUrl) {
        const inlineUrl = docDownloadUrl.includes('?') ? `${docDownloadUrl}&inline=true` : `${docDownloadUrl}?inline=true`;
        printPdf(inlineUrl);
      } else {
        printPdf(documentViewData.pdf_preview_url);
      }
    } else {
      if (documentViewData.type === 'pdf' && docDownloadUrl) {
        const inlineUrl = docDownloadUrl.includes('?') ? `${docDownloadUrl}&inline=true` : `${docDownloadUrl}?inline=true`;
        printPdf(inlineUrl);
      } else {
        const imageUrls = documentViewData.pages?.map((p) => p.url) || [];
        printImages(imageUrls);
      }
    }
  };

  const themeStyle = {
    '--viewer-primary': scopeData.brand_primary_color || '#111827',
    '--viewer-secondary': scopeData.brand_secondary_color || '#4b5563',
    '--viewer-accent': scopeData.brand_accent_color || '#1f2937',
  };

  const isDocActive = showDocumentViewer;
  const isQnaEnabled = (
    documentViewData?.link_settings?.enable_qna
    ?? scopeData?.link_settings?.enable_qna
    ?? true
  ) !== false;
  const isCurrentScopeQnaOpen = Boolean(
    qnaContext
      && !isDocActive
      && qnaContext.type === (currentFolderId ? 'folder' : 'dataroom')
      && qnaContext.id === currentFolderId
  );
  const isDocQnaOpen = Boolean(
    qnaContext
      && isDocActive
      && qnaContext.type === 'document'
      && qnaContext.id === selectedDocumentId
  );

  useEffect(() => {
    let isCancelled = false;
    const requestVersion = ++activeDocQnaVersionRef.current;
    const targetDocId = selectedDocumentId;
    const fetchActiveDocQnaThreadCount = async () => {
      if (!isDocActive || !targetDocId || !viewId || !isQnaEnabled) {
        setActiveDocQnaState({ docId: null, count: 0 });
        return;
      }
      try {
        const response = await getPublicQnaSummary(slug, {
          viewSessionId: viewId,
          dataroomDocumentId: targetDocId,
        });
        if (!isCancelled && requestVersion === activeDocQnaVersionRef.current) {
          setActiveDocQnaState({
            docId: targetDocId,
            count: response.data?.thread_count || 0,
          });
        }
      } catch (error) {
        if (!isCancelled && requestVersion === activeDocQnaVersionRef.current) {
          console.error('Failed to load active document Q&A thread count:', error);
          setActiveDocQnaState({ docId: targetDocId, count: 0 });
        }
      }
    };

    fetchActiveDocQnaThreadCount();
    return () => {
      isCancelled = true;
    };
  }, [slug, viewId, isDocActive, selectedDocumentId, isQnaEnabled]);

  const handleQnaToggle = () => {
    if (isDocActive) {
      if (!documentViewData) return;
      const nextContext = {
        id: selectedDocumentId,
        type: 'document',
        label: documentViewData.name,
      };
      setQnaContext((current) => (
        current && current.id === nextContext.id && current.type === nextContext.type
          ? null
          : nextContext
      ));
    } else {
      handleCurrentScopeQnaClick();
    }
  };

  const currentScopeQnaButtonLabel = isDocActive
    ? (isDocQnaOpen
        ? t('qna.closeDocumentQna')
        : t('qna.openDocumentQna')) +
      (activeDocQnaThreadCount > 0 ? `, ${t('qna.threadsCount', { count: activeDocQnaThreadCount })}` : '')
    : (isCurrentScopeQnaOpen
        ? t('qna.closeFolderQna')
        : t('qna.openFolderQna')) +
      (currentScopeQnaThreadCount > 0 ? `, ${t('qna.threadsCount', { count: currentScopeQnaThreadCount })}` : '');

  // Inline Document Viewer specific layout parameters
  const PREVIEWABLE_TYPES = ['image', 'pdf', 'document', 'video', 'spreadsheet', 'markdown'];
  const isPreviewable = documentViewData && PREVIEWABLE_TYPES.includes(documentViewData.type);
  const canDownload = Boolean(documentViewData?.link_settings?.allow_download);
  const isVideo = documentViewData && documentViewData.type === 'video';
  const isVideoReady = isVideo && documentViewData.preview_status === 'ready';
  const isSpreadsheet = documentViewData && documentViewData.preview_mode === 'spreadsheet';
  const isSpreadsheetReady = isSpreadsheet && (documentViewData.preview_status === 'ready' || Boolean(documentViewData.spreadsheet_preview_url));
  const isMarkdown = documentViewData && documentViewData.preview_mode === 'markdown';
  const isMarkdownReady = isMarkdown && (documentViewData.preview_status === 'ready' || Boolean(documentViewData.markdown_preview_url));
  const canRenderPages = hasRenderablePages(documentViewData);
  const showPreviewState = documentViewData && isPreviewable && !documentViewData.download_only && (
    isVideo
      ? !isVideoReady
      : isSpreadsheet
        ? !isSpreadsheetReady
        : isMarkdown
          ? !isMarkdownReady
          : (!canRenderPages && documentViewData.preview_mode !== 'client_pdf')
  );

  let docDownloadUrl = `/api/v1/links/${slug}/download-file/`;
  if (selectedDocumentId) {
    docDownloadUrl += `?dataroom_document_id=${selectedDocumentId}`;
  }
  if (viewId) {
    docDownloadUrl += `&view_session_id=${viewId}`;
  }

  const effectiveLogoUrl = scopeData?.resolved_brand_logo_url || publicMeta?.resolved_brand_logo_url || brandLogoUrl;
  const isWatermarked = Boolean(
    documentViewData?.link_settings?.enable_watermark ?? scopeData?.link_settings?.enable_watermark
  );
  const isNdaProtected = Boolean(
    scopeData?.link_settings?.require_nda || publicMeta?.require_nda
  );

  const isLinkDownloadAllowed = Boolean(scopeData?.link_settings?.allow_download);
  const hasDownloadableFolderItems = useMemo(() => (
    Boolean(currentFolderId) && allItems.some((item) => item.allow_download)
  ), [allItems, currentFolderId]);
  const scopeBreadcrumbs = Array.isArray(scopeData?.breadcrumbs) ? scopeData.breadcrumbs : [];
  const currentFolderName = scopeBreadcrumbs[scopeBreadcrumbs.length - 1]?.name || '';
  const isArchiveWatermarked = Boolean(
    scopeData?.link_settings?.enable_watermark || isWatermarked
  );

  const handleDownloadAll = useCallback(async () => {
    if (!slug) return;
    setIsDownloadingAll(true);
    try {
      await downloadDataroomArchive(slug, viewId);
      toast.success(t('viewer.downloadStarted'));
    } catch (error) {
      console.error('Failed to download dataroom archive:', error);
      toast.error(t('viewer.downloadArchiveFailed'));
    } finally {
      setIsDownloadingAll(false);
    }
  }, [slug, viewId, t]);

  const isDocumentViewCurrent = Boolean(
    selectedDocumentId
    && documentViewData
    && !isDocumentLoading
    && loadedDocumentId !== null
    && String(loadedDocumentId) === String(selectedDocumentId)
  );

  const handleDownloadCurrentDocument = useCallback(() => {
    if (!isDocumentViewCurrent || !documentViewData || !docDownloadUrl) return;
    const link = document.createElement('a');
    link.href = docDownloadUrl;
    link.setAttribute('download', documentViewData.name || '');
    document.body.appendChild(link);
    link.click();
    link.remove();
  }, [isDocumentViewCurrent, documentViewData, docDownloadUrl]);

  const canDownloadActiveDoc = Boolean(
    isDocActive
    && isDocumentViewCurrent
    && canDownload
    && !(documentViewData.type === 'video' && documentViewData.link_settings?.enable_watermark && documentViewData.download_only)
  );

  const hasDocumentToolbar = Boolean(
    showDocumentViewer
    && documentViewData
    && !documentViewData.download_only
    && isPreviewable
    && !showPreviewState
    && documentViewData.preview_mode !== 'video'
  );

  const downloadMenu = useMemo(() => {
    const archiveOptions = [];
    if (currentFolderId && hasDownloadableFolderItems) {
      const folderName = currentFolderName || scopeData?.name || 'folder';
      archiveOptions.push({
        id: 'current-folder',
        label: t('viewer.downloadCurrentFolder'),
        description: currentFolderName ? t('viewer.downloadZipSubtitle', { name: currentFolderName }) : undefined,
        icon: FolderDown,
        onSelect: () => handleDownloadFolder({ id: currentFolderId, name: folderName }, true),
      });
    }
    if (isLinkDownloadAllowed) {
      archiveOptions.push({
        id: 'entire-dataroom',
        label: t('viewer.downloadEntireDataroom'),
        description: scopeData?.name ? t('viewer.downloadZipSubtitle', { name: scopeData.name }) : undefined,
        icon: Archive,
        onSelect: handleDownloadAll,
      });
    }

    if (canDownloadActiveDoc) {
      if (archiveOptions.length === 0) return null;
      return {
        label: t('viewer.download'),
        variant: 'primary',
        options: [
          {
            id: 'current-file',
            label: t('viewer.downloadFile'),
            description: documentViewData?.name || undefined,
            icon: DownloadIcon,
            dividerAfter: true,
            onSelect: handleDownloadCurrentDocument,
          },
          ...archiveOptions,
        ],
        note: isArchiveWatermarked
          ? t('viewer.downloadArchiveWatermarkedNote')
          : t('viewer.downloadArchiveNote'),
      };
    }

    if (archiveOptions.length === 0) return null;
    return {
      label: t('viewer.download'),
      variant: isDocActive ? 'secondary' : 'primary',
      options: archiveOptions,
      note: isArchiveWatermarked
        ? t('viewer.downloadArchiveWatermarkedNote')
        : t('viewer.downloadArchiveNote'),
    };
  }, [
    currentFolderId,
    hasDownloadableFolderItems,
    currentFolderName,
    scopeData?.name,
    isLinkDownloadAllowed,
    isDocActive,
    canDownloadActiveDoc,
    documentViewData?.name,
    isArchiveWatermarked,
    handleDownloadFolder,
    handleDownloadAll,
    handleDownloadCurrentDocument,
    t,
  ]);

  const isDirectFileDownloadAllowed = canDownloadActiveDoc && !downloadMenu;
  const activeBreadcrumbFolderName = breadcrumbs[breadcrumbs.length - 1]?.name || '';
  const siblingPositionLabel = useMemo(() => {
    if (currentIndex < 0 || siblingDocs.length === 0 || scopeData?.pagination?.has_more) return '';
    if (activeBreadcrumbFolderName) {
      return t('viewer.filePositionInFolder', {
        current: currentIndex + 1,
        total: siblingDocs.length,
        folder: activeBreadcrumbFolderName,
      });
    }
    return t('viewer.filePosition', {
      current: currentIndex + 1,
      total: siblingDocs.length,
    });
  }, [currentIndex, siblingDocs.length, scopeData?.pagination?.has_more, activeBreadcrumbFolderName, t]);

  const hasCustomBanner = Boolean(
    (scopeData?.banner_images && scopeData.banner_images.length > 0) ||
    scopeData?.branding_banner ||
    (scopeData?.branding_banner_images && scopeData.branding_banner_images.length > 0)
  );

  return (
    <div
      className={`relative flex h-screen w-screen flex-col bg-gray-50 transition-[padding] duration-200 ${isQnaEnabled && qnaContext ? 'lg:pr-[34rem] xl:pr-[38rem]' : ''}`}
      style={themeStyle}
    >
      <DocumentViewerHeader
        documentName={scopeData.name}
        brandName={brandName}
        brandLogoUrl={effectiveLogoUrl}
        brandWebsiteUrl={brandWebsiteUrl}
        isQnaEnabled={isDocActive && isQnaEnabled}
        isQnaOpen={isDocQnaOpen}
        onToggleQna={handleQnaToggle}
        qnaButtonLabel={currentScopeQnaButtonLabel}
        qnaThreadCount={isDocActive ? activeDocQnaThreadCount : 0}
        hasViewSession={Boolean(viewId)}
        isWatermarked={isWatermarked && !hasDocumentToolbar}
        isNdaProtected={isNdaProtected}
        isDownloadAllAllowed={isDirectFileDownloadAllowed}
        onDownloadAll={isDirectFileDownloadAllowed ? handleDownloadCurrentDocument : undefined}
        downloadAllButtonLabel={isDirectFileDownloadAllowed ? t('viewer.downloadFile') : null}
        isDownloadingAll={isDownloadingAll}
        downloadMenu={downloadMenu}
      />
      {showDocumentViewer && (
        <nav
          aria-label={t('viewer.breadcrumb')}
          className="flex-shrink-0 border-b border-slate-200/80 bg-white px-3 py-2 sm:px-4 flex items-center justify-between gap-2"
        >
          <div className="flex items-center gap-2 min-w-0 flex-1">
            <button
              ref={mobileTreeTriggerRef}
              type="button"
              onClick={handleOpenMobileTree}
              aria-label={t('viewer.openFileTree')}
              aria-expanded={isMobileTreeOpen}
              aria-controls={mobileTreeDrawerId}
              title={t('viewer.openFileTree')}
              className="lg:hidden inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-gray-200/80 bg-white text-gray-600 hover:bg-gray-100 hover:text-gray-900 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <PanelLeft className="h-4 w-4" aria-hidden="true" />
            </button>
            <ol className="flex items-center space-x-1.5 overflow-x-auto whitespace-nowrap text-xs sm:text-[13px] min-w-0 flex-1" style={{ color: 'var(--viewer-secondary)' }}>
              <li>
                <button
                  type="button"
                  onClick={() => {
                    const nextParams = new URLSearchParams(searchParams);
                    nextParams.delete('parent_id');
                    nextParams.delete('dataroom_document_id');
                    setSearchParams(nextParams);
                  }}
                  className="inline-flex items-center gap-1.5 rounded-md px-1 py-0.5 hover:bg-slate-100 hover:text-slate-900 transition-colors"
                  style={{ color: 'var(--viewer-secondary)' }}
                >
                  <HomeIcon className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>{t('viewer.home')}</span>
                </button>
              </li>
              {breadcrumbs.map(crumb => (
                <li key={crumb.id} className="flex items-center">
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                  <button
                    type="button"
                    onClick={() => {
                      const nextParams = new URLSearchParams(searchParams);
                      nextParams.set('parent_id', crumb.id);
                      nextParams.delete('dataroom_document_id');
                      setSearchParams(nextParams);
                    }}
                    className="ml-1.5 rounded-md px-1 py-0.5 hover:bg-slate-100 hover:text-slate-900 transition-colors"
                    style={{ color: 'var(--viewer-secondary)' }}
                  >
                    {crumb.name}
                  </button>
                </li>
              ))}
              {documentViewData && (
                <li className="flex items-center min-w-0">
                  <ChevronRight className="h-3.5 w-3.5 shrink-0 text-slate-400" aria-hidden="true" />
                  <div
                    data-testid="breadcrumb-active-document"
                    className="ml-1.5 inline-flex items-center gap-1.5 rounded-md border border-slate-200/80 bg-slate-100/90 px-2 py-0.5 max-w-[210px] sm:max-w-[320px]"
                  >
                    <FileTypeIcon
                      type={documentViewData.type}
                      className="h-3.5 w-3.5 shrink-0"
                      palette="tree"
                      aria-hidden="true"
                    />
                    <span
                      className="font-medium truncate"
                      style={{ color: 'var(--viewer-primary)' }}
                    >
                      {documentViewData.name}
                    </span>
                  </div>
                </li>
              )}
            </ol>
          </div>

          <div className="flex items-center gap-1.5 shrink-0 ml-2">
            {siblingPositionLabel && (
              <span
                data-testid="breadcrumb-file-position"
                className="hidden md:inline-block max-w-[220px] truncate text-xs text-slate-500 tabular-nums mr-1 select-none"
                title={siblingPositionLabel}
              >
                {siblingPositionLabel}
              </span>
            )}
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onPrevSibling}
              disabled={!hasPrevSibling}
              title={`${t('viewer.previousFile')} (${prevFileShortcutHint})`}
              className="h-7 gap-1 px-2 text-xs border-slate-200/90 text-slate-700 hover:bg-slate-100"
            >
              <ChevronsLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">{t('viewer.prevFile')}</span>
              <kbd
                aria-hidden="true"
                className="hidden xl:inline-flex items-center rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] leading-none text-slate-400"
              >
                {prevFileShortcutHint}
              </kbd>
            </Button>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={onNextSibling}
              disabled={!hasNextSibling}
              title={`${t('viewer.nextFile')} (${nextFileShortcutHint})`}
              className="h-7 gap-1 px-2 text-xs border-slate-200/90 text-slate-700 hover:bg-slate-100"
            >
              <span className="sr-only sm:not-sr-only">{t('viewer.nextFileLabel')}</span>
              <kbd
                aria-hidden="true"
                className="hidden xl:inline-flex items-center rounded border border-slate-200 bg-slate-50 px-1 py-0.5 font-mono text-[10px] leading-none text-slate-400"
              >
                {nextFileShortcutHint}
              </kbd>
              <ChevronsRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Button>
          </div>
        </nav>
      )}

      {/* One tree instance serves both views, so expanded folders survive opening a document. */}
      <main className="flex-1 flex overflow-hidden relative">
        <DataroomFileTree
          slug={slug}
          viewId={viewId}
          items={rootItems || []}
          isLoading={!rootItems}
          selectedDocumentId={selectedDocumentId}
          onItemClick={handleItemClick}
          isCollapsed={isSidebarCollapsed}
          onToggleCollapse={handleToggleSidebarCollapse}
          activePathFolderIds={activePathFolderIds}
          scopeListing={scopeListing}
          isDirectoryView={!showDocumentViewer}
          autoExpandEnabled={isDesktopViewport}
          showIndex={Boolean(scopeData?.show_file_index)}
        />
        {showDocumentViewer ? (
            isDocumentLoading ? (
              <div className="flex-1 flex items-center justify-center bg-gray-50">
                <div className="text-center">
                  <div className="h-8 w-8 animate-spin rounded-full border-4 border-gray-300 border-t-primary mx-auto mb-4" />
                  <p className="text-gray-500 text-sm">Loading document...</p>
                </div>
              </div>
            ) : documentViewData ? (
              <div className="flex-1 flex flex-col relative h-full bg-slate-100/80 dark:bg-zinc-900 overflow-hidden" ref={viewerRef}>
                {documentViewData.download_only || !isPreviewable ? (
                  <div className="flex h-full items-center justify-center p-4 w-full bg-gray-50">
                    <div className="w-full max-w-xl rounded-2xl bg-white border border-gray-200/80 p-8 sm:p-10 text-center shadow-xl shadow-gray-200/50">
                      <div className="mx-auto mb-6 flex h-16 w-16 items-center justify-center rounded-2xl">
                        {documentViewData.type === 'video' && documentViewData.link_settings?.enable_watermark && documentViewData.download_only ? (
                          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-amber-50 text-amber-600 ring-8 ring-amber-50/50">
                            <AlertTriangle className="h-8 w-8" />
                          </div>
                        ) : (
                          <div className="flex h-16 w-16 items-center justify-center rounded-2xl bg-gray-100 text-gray-600 ring-8 ring-gray-100/60">
                            <DownloadIcon className="h-8 w-8" />
                          </div>
                        )}
                      </div>
                      <h1 className="text-xl sm:text-2xl font-bold tracking-tight text-gray-900 truncate" title={documentViewData.name}>
                        {documentViewData.name}
                      </h1>
                      {documentViewData.file_size ? (
                        <p className="mt-1 text-sm font-medium text-gray-500">{formatBytes(documentViewData.file_size)}</p>
                      ) : null}
                      <p className="mt-3 mb-6 text-sm text-gray-600 leading-relaxed max-w-sm mx-auto">
                        {documentViewData.type === 'video' && documentViewData.link_settings?.enable_watermark && documentViewData.download_only
                          ? t('viewer.watermarkedVideoBlockedNotice')
                          : t('viewer.previewNotAvailableNotice')}
                      </p>
                      {documentViewData.type === 'video' && documentViewData.link_settings?.enable_watermark && documentViewData.download_only ? (
                        <Button size="lg" className="w-full h-11 rounded-xl font-medium" disabled>
                          {t('viewer.downloadRestricted')}
                        </Button>
                      ) : canDownload ? (
                        <Button asChild size="lg" className="w-full h-11 rounded-xl font-medium gap-2 shadow-sm">
                          <a href={docDownloadUrl} download={documentViewData.name}>
                            <DownloadIcon className="h-4 w-4" />
                            <span>{t('viewer.download')}</span>
                          </a>
                        </Button>
                      ) : (
                        <div>
                          <Button size="lg" className="w-full h-11 rounded-xl font-medium gap-2" disabled>
                            <DownloadIcon className="h-4 w-4" />
                            <span>{t('viewer.download')}</span>
                          </Button>
                          <p className="mt-2.5 text-xs text-gray-500">
                            {t('viewer.downloadDisabledNotice')}
                          </p>
                        </div>
                      )}
                    </div>
                  </div>
                ) : showPreviewState ? (
                  <div className="flex-1 flex items-center justify-center bg-gray-50 h-full w-full">
                    <PreviewStatePanel
                      documentData={documentViewData}
                      allowDownload={canDownload}
                      downloadUrl={docDownloadUrl}
                    />
                  </div>
                ) : (
                  <div className="relative flex-1 flex flex-col h-full overflow-hidden">
                    {documentViewData.preview_mode !== 'video' && (
                      <ViewerToolbar
                        allowDownload={canDownload}
                        showDownloadAction={isFullscreen}
                        downloadUrl={docDownloadUrl}
                        downloadFileName={documentViewData.name}
                        downloadDocumentId={selectedDocumentId}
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
                        previewMode={documentViewData.preview_mode}
                        onPrint={handlePrint}
                        isWatermarked={isWatermarked}
                      />
                    )}
                    <div className="flex-1 min-h-0 overflow-hidden">
                    <Suspense
                      fallback={
                        <div className="flex-1 flex items-center justify-center p-8 bg-zinc-900 h-full w-full">
                          <div className="h-8 w-8 animate-spin rounded-full border-2 border-indigo-600 border-t-transparent" />
                        </div>
                      }
                    >
                      {documentViewData.preview_mode === 'video' ? (
                        <div className="flex-1 flex items-center justify-center p-8 bg-zinc-900 h-full w-full">
                          <VideoViewer
                            ref={viewerComponentRef}
                            videoUrl={documentViewData.video_preview_url}
                            viewId={viewId}
                            dataroomVisitId={currentDataroomVisitId}
                            allowDownload={documentViewData.link_settings?.allow_download}
                            downloadUrl={docDownloadUrl}
                            onTokenExpired={() => fetchDocumentViewData(selectedDocumentId, { force: true, silent: true })}
                          />
                        </div>
                      ) : documentViewData.preview_mode === 'spreadsheet' ? (
                        <SpreadsheetViewer
                          key={selectedDocumentId || documentViewData.id}
                          ref={viewerComponentRef}
                          spreadsheetUrl={documentViewData.spreadsheet_preview_url}
                          title={documentViewData.name}
                          viewId={viewId}
                          dataroomVisitId={currentDataroomVisitId}
                          watermarkText={
                            documentViewData.link_settings?.enable_watermark
                              ? (documentViewData.link_settings.resolved_watermark_text || documentViewData.link_settings.watermark_text || '')
                              : ''
                          }
                          allowDownload={canDownload}
                          canCopy={documentViewData.link_settings?.can_copy ?? null}
                          zoomLevel={zoomLevel}
                          onZoomChange={setZoomLevel}
                          onFitModeChange={setIsFitActive}
                          onPageChange={setCurrentPage}
                          onDocumentLoad={handleDocumentLoad}
                          documentData={documentViewData}
                        />
                      ) : documentViewData.preview_mode === 'markdown' ? (
                        <MarkdownViewer
                          ref={viewerComponentRef}
                          markdownUrl={documentViewData.markdown_preview_url}
                          title={documentViewData.name}
                          viewId={viewId}
                          dataroomVisitId={currentDataroomVisitId}
                          watermarkText={
                            documentViewData.link_settings?.enable_watermark
                              ? (documentViewData.link_settings.resolved_watermark_text || documentViewData.link_settings.watermark_text || '')
                              : ''
                          }
                          allowDownload={canDownload}
                          canCopy={documentViewData.link_settings?.can_copy ?? null}
                          zoomLevel={zoomLevel}
                          documentData={documentViewData}
                        />
                      ) : documentViewData.preview_mode === 'client_pdf' ? (
                        <PdfJsViewer
                          ref={viewerComponentRef}
                          pdfUrl={documentViewData.pdf_preview_url}
                          title={documentViewData.name}
                          viewId={viewId}
                          dataroomVisitId={currentDataroomVisitId}
                          watermarkText={
                            documentViewData.link_settings?.enable_watermark
                              ? (documentViewData.link_settings.resolved_watermark_text || documentViewData.link_settings.watermark_text || '')
                              : ''
                          }
                          allowDownload={canDownload}
                          isWatermarked={Boolean(
                            documentViewData.link_settings?.enable_watermark ?? scopeData?.link_settings?.enable_watermark
                          )}
                          zoomLevel={zoomLevel}
                          onPageChange={setCurrentPage}
                          onDocumentLoad={handleDocumentLoad}
                          documentData={documentViewData}
                        />
                      ) : (
                        <PreviewViewer
                          ref={viewerComponentRef}
                          documentData={documentViewData}
                          zoomLevel={zoomLevel}
                          onPageChange={setCurrentPage}
                          viewId={viewId}
                          dataroomVisitId={currentDataroomVisitId}
                        />
                      )}
                    </Suspense>
                    </div>
                  </div>
                )}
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
            ) : (
              <div className="flex-1 flex items-center justify-center bg-gray-50">
                <p className="text-gray-500">No document view data available.</p>
              </div>
            )
        ) : (
        <div data-testid="dataroom-directory" className="flex-1 min-w-0 overflow-y-auto bg-gray-50/60 py-6">
          <div className="max-w-[1400px] mx-auto w-full px-4 sm:px-6 space-y-6">
            {/* 1. Hero Banner Card */}
            {hasCustomBanner ? (
              <DataroomBannerGallery
                images={scopeData?.banner_images || scopeData?.branding_banner_images || []}
                bannerMode={scopeData?.banner_mode || (scopeData?.branding_banner ? 'single' : 'none')}
                singleBannerUrl={scopeData?.branding_banner}
                dataroomName={scopeData?.name || ''}
                isRootFolder={!scopeData?.current_parent_id && breadcrumbs.length === 0}
                updatedAt={scopeData?.updated_at || data?.updated_at || data?.dataroom_context?.updated_at || data?.created_at}
              />
            ) : scopeData?.banner_mode !== 'none' ? (
              <DataroomDefaultHeroBanner
                dataroomName={scopeData?.name || ''}
                description={scopeData?.description}
                updatedAt={scopeData?.updated_at || data?.updated_at || data?.dataroom_context?.updated_at || data?.created_at}
              />
            ) : null}

            {/* 2. Unified Breadcrumbs & Controls Toolbar Card */}
            <section className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-3 bg-white p-3 sm:p-4 rounded-xl shadow-2xs border border-gray-200/60">
              {/* Breadcrumb Trail (Left) */}
              <div className="flex items-center gap-1.5 flex-wrap min-w-0">
                <button
                  ref={mobileTreeTriggerRef}
                  type="button"
                  onClick={handleOpenMobileTree}
                  aria-label={t('viewer.openFileTree')}
                  aria-expanded={isMobileTreeOpen}
                  aria-controls={mobileTreeDrawerId}
                  title={t('viewer.openFileTree')}
                  className="lg:hidden inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-gray-200/80 bg-white text-gray-600 hover:bg-gray-100 hover:text-gray-900 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring mr-1"
                >
                  <PanelLeft className="h-4 w-4" aria-hidden="true" />
                </button>
                <button
                  type="button"
                  onClick={() => {
                    const nextParams = new URLSearchParams(searchParams);
                    nextParams.delete('parent_id');
                    nextParams.delete('dataroom_document_id');
                    setSearchParams(nextParams);
                  }}
                  className="inline-flex items-center gap-1.5 text-sm font-medium text-gray-600 hover:text-gray-900 transition-colors"
                >
                  <HomeIcon className="h-4 w-4" />
                  <span>{t('viewer.home')}</span>
                </button>
                {breadcrumbs.map((crumb) => (
                  <div key={crumb.id} className="flex items-center gap-1.5">
                    <ChevronRight className="h-4 w-4 text-gray-400" />
                    <button
                      type="button"
                      onClick={() => {
                        const nextParams = new URLSearchParams(searchParams);
                        nextParams.set('parent_id', crumb.id);
                        nextParams.delete('dataroom_document_id');
                        setSearchParams(nextParams);
                      }}
                      className="text-sm font-medium text-gray-700 hover:text-gray-900 transition-colors"
                    >
                      {crumb.name}
                    </button>
                  </div>
                ))}
              </div>

              {/* Controls (Right) */}
              <div className="flex items-center gap-2.5 w-full sm:w-auto shrink-0 justify-between sm:justify-end">
                {/* Search */}
                <div className="relative flex-1 sm:w-64">
                  <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-gray-400 pointer-events-none" />
                  <input
                    ref={searchInputRef}
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder={t('viewer.filterPlaceholder')}
                    aria-label={t('viewer.filterPlaceholder')}
                    aria-keyshortcuts="Control+K Meta+K"
                    className="w-full pl-8 pr-10 py-1.5 text-xs sm:text-sm bg-gray-100/70 border-0 rounded-lg placeholder:text-gray-400 focus:outline-none focus:bg-white focus:ring-1 focus:ring-gray-300 transition-all"
                  />
                  <kbd className="absolute right-2.5 top-1/2 -translate-y-1/2 px-1.5 py-0.5 text-[10px] font-mono text-gray-400 bg-gray-100 border border-gray-200 rounded hidden sm:inline-block pointer-events-none">
                    {shortcutHint}
                  </kbd>
                </div>

                {/* View Switcher Toggle */}
                <div
                  role="group"
                  aria-label={t('viewer.viewMode', { defaultValue: 'View Mode' })}
                  className="inline-flex items-center p-0.5 rounded-lg bg-gray-100 border-0 shrink-0"
                >
                  <button
                    type="button"
                    onClick={() => handleViewModeChange('grid')}
                    aria-label={t('viewer.gridView', { defaultValue: 'Grid view' })}
                    aria-pressed={viewMode === 'grid'}
                    className={`p-1.5 rounded-md transition-all cursor-pointer ${
                      viewMode === 'grid'
                        ? 'bg-white text-gray-900 shadow-2xs'
                        : 'text-gray-500 hover:text-gray-900'
                    }`}
                  >
                    <LayoutGrid className="h-4 w-4" />
                  </button>
                  <button
                    type="button"
                    onClick={() => handleViewModeChange('list')}
                    aria-label={t('viewer.listView', { defaultValue: 'List view' })}
                    aria-pressed={viewMode === 'list'}
                    className={`p-1.5 rounded-md transition-all cursor-pointer ${
                      viewMode === 'list'
                        ? 'bg-white text-gray-900 shadow-2xs'
                        : 'text-gray-500 hover:text-gray-900'
                    }`}
                  >
                    <ListIcon className="h-4 w-4" />
                  </button>
                </div>

                {/* Scope Q&A Button */}
                {isScopeQnaEnabled && (
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleCurrentScopeQnaClick}
                    className="h-8 px-2.5 text-xs gap-1.5 text-gray-800 bg-gray-100 border border-gray-200/60 shadow-2xs hover:bg-gray-200/80 shrink-0 transition-colors"
                    title={currentScopeQnaButtonLabel}
                    aria-label={currentScopeQnaButtonLabel}
                  >
                    <MessageCircle className="h-3.5 w-3.5 text-gray-700" />
                    <span className="hidden md:inline font-medium">{t('qna.title', { defaultValue: 'Q&A' })}</span>
                    {currentScopeQnaThreadCount > 0 && (
                      <span className="px-1.5 py-0.2 rounded-full bg-gray-200 text-gray-800 font-mono text-[10px] font-semibold">
                        {currentScopeQnaThreadCount}
                      </span>
                    )}
                  </Button>
                )}
              </div>
            </section>

            {/* 3. Folders Grid & Curated Documents Canvas */}
            {isNavigating ? (
              <div className="space-y-3">
                {Array.from({ length: 4 }).map((_, idx) => (
                  <div key={idx} className="h-16 rounded-xl bg-white border border-gray-200/80 p-4 animate-pulse flex items-center gap-4">
                    <div className="w-8 h-8 rounded-lg bg-gray-200" />
                    <div className="flex-1 space-y-2">
                      <div className="h-4 w-1/3 rounded bg-gray-200" />
                      <div className="h-3 w-1/4 rounded bg-gray-100" />
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <>
                {/* Empty State: Search yielded no matches across both folders and documents */}
                {allItems.length > 0 && filteredItems.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-gray-300 bg-white p-12 text-center text-sm text-gray-500">
                    {t('viewer.noMatchingFiles', { defaultValue: 'No files or folders match your filter.' })}
                  </div>
                ) : (
                  <>
                    {/* Featured Resources (Rendered only when starred items exist) */}
                    <DataroomFeaturedGrid
                      items={featuredItems}
                      onItemClick={handleItemClick}
                      onFolderClick={handleItemClick}
                      onDownloadClick={handleDownloadClick}
                      onQnaClick={handleQnaClick}
                      qnaEnabled={isQnaEnabled}
                    />

                    {/* 3-Column Folder Sections Grid (Always rendered) */}
                    <DataroomFolderGrid
                      folders={folderItems}
                      onFolderClick={handleItemClick}
                      onDownloadClick={handleDownloadClick}
                      onQnaClick={handleQnaClick}
                      qnaEnabled={isQnaEnabled}
                      showIndex={Boolean(scopeData.show_file_index)}
                      showEmpty={true}
                      emptyMessage={
                        searchQuery.trim()
                          ? t('viewer.noMatchingFolders', { defaultValue: 'No folders match your filter' })
                          : t('viewer.noFolders', { defaultValue: 'No folders in this directory' })
                      }
                    />

                    {/* Documents Section (Always rendered) */}
                    <section aria-label={t('documents.documents', { defaultValue: 'Documents' })} className="space-y-3">
                      <div className="flex items-center justify-between">
                        <span className="font-mono text-xs uppercase tracking-wider font-semibold text-gray-900">
                          {t('documents.documentsWithCount', { count: documentItems.length, defaultValue: `DOCUMENTS (${documentItems.length})` })}
                        </span>
                      </div>

                      {documentItems.length > 0 ? (
                        viewMode === 'grid' ? (
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5 pb-6">
                            {documentItems.map((doc, idx) => (
                              <DataroomDocumentCard
                                key={doc.id}
                                item={doc}
                                index={idx + 1}
                                showIndex={Boolean(scopeData.show_file_index)}
                                onItemClick={handleItemClick}
                                onDownloadClick={handleDownloadClick}
                                onQnaClick={handleQnaClick}
                                qnaEnabled={isQnaEnabled}
                              />
                            ))}
                          </div>
                        ) : (
                          <div className="flex flex-col gap-2.5 pb-6">
                            {documentItems.map((item, idx) => (
                              <ListItem
                                key={item.id}
                                item={item}
                                onItemClick={handleItemClick}
                                onDownloadClick={handleDownloadClick}
                                onQnaClick={handleQnaClick}
                                qnaEnabled={isQnaEnabled}
                                showIndex={Boolean(scopeData.show_file_index)}
                                index={idx + 1}
                              />
                            ))}
                          </div>
                        )
                      ) : (
                        <div className="rounded-xl border border-gray-200/60 bg-white dark:bg-zinc-950 p-6 flex flex-col items-center justify-center text-center shadow-2xs mb-6">
                          <div className="w-9 h-9 rounded-full bg-gray-100 dark:bg-zinc-900 flex items-center justify-center text-gray-400 mb-2">
                            <FileText className="h-4 w-4" />
                          </div>
                          <p className="text-xs font-medium text-gray-600 dark:text-gray-400">
                            {searchQuery.trim()
                              ? t('viewer.noMatchingDocuments', { defaultValue: 'No documents match your filter' })
                              : t('viewer.noDocuments', { defaultValue: 'No documents in this directory' })}
                          </p>
                        </div>
                      )}
                    </section>
                  </>
                )}

                {/* Pagination: Load more */}
                {scopeData?.pagination?.has_more && (
                  <div className="flex justify-center py-6">
                    <Button
                      variant="outline"
                      onClick={handleLoadMore}
                      disabled={isLoadingMore}
                    >
                      {isLoadingMore ? t('viewer.loading', { defaultValue: 'Loading...' }) : t('documents.loadMore', { defaultValue: 'Load more' })}
                    </Button>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
        )}
      </main>

      <DataroomFileTreeDrawer
        id={mobileTreeDrawerId}
        isOpen={isMobileTreeOpen}
        hasOpened={hasOpenedMobileTree}
        onOpenChange={setIsMobileTreeOpen}
        triggerRef={mobileTreeTriggerRef}
        slug={slug}
        viewId={viewId}
        items={rootItems || []}
        isLoading={!rootItems && !rootLoadFailed}
        loadError={rootLoadFailed && !rootItems}
        onRetryLoad={fetchRootItems}
        selectedDocumentId={selectedDocumentId}
        onItemClick={handleItemClick}
        activePathFolderIds={activePathFolderIds}
        scopeListing={scopeListing}
        isDirectoryView={!showDocumentViewer}
        showIndex={Boolean(scopeData?.show_file_index)}
      />

      <QnAPanel
        open={isQnaEnabled && Boolean(qnaContext)}
        onOpenChange={(nextOpen) => {
          if (!nextOpen) setQnaContext(null);
        }}
        slug={slug}
        viewId={viewId}
        dataroomDocumentId={qnaContext?.type === 'document' ? qnaContext.id : null}
        dataroomFolderId={qnaContext?.type === 'folder' ? qnaContext.id : null}
        contextLabel={qnaContext?.label || scopeData.name}
        onThreadCountChange={(nextCount) => {
          if (
            qnaContext
            && qnaContext.type === 'document'
            && selectedDocumentIdRef.current
            && String(qnaContext.id) === String(selectedDocumentIdRef.current)
          ) {
            activeDocQnaVersionRef.current += 1;
            setActiveDocQnaState({ docId: qnaContext.id, count: nextCount });
          } else if (
            qnaContext
            && qnaContext.type === (currentFolderIdRef.current ? 'folder' : 'dataroom')
            && qnaContext.id === currentFolderIdRef.current
          ) {
            setCurrentScopeQnaThreadCount(nextCount);
          }
        }}
      />
      {!showDocumentViewer && !isPoweredByDismissed && (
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
