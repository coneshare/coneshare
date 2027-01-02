import { useState, useCallback, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { PanelLeftClose, PanelLeftOpen, ChevronRight, ChevronDown, X } from 'lucide-react';
import { FileTypeIcon } from '../documents/FileTypeIcon';
import { getShareLinkViewData } from '../../services/api';
import { mergeDataroomListing } from '../../utils/dataroomListing';
import { toast } from 'sonner';

function SidebarItem({
  item,
  parentId = null,
  selectedDocumentId,
  onItemClick,
  isCollapsed,
  onToggleCollapse,
  level = 0,
  slug,
  viewId,
  activePathFolderIds,
  scopeListing,
  isDirectoryView,
  autoExpandEnabled = true,
}) {
  const { t } = useTranslation();
  const isFolder = item.type === 'folder';
  const isOnActivePath = isFolder && Boolean(activePathFolderIds?.includes(String(item.id)));
  const ownListing = isFolder && scopeListing && String(scopeListing.folderId) === String(item.id)
    ? scopeListing
    : null;
  const isCurrentFolder = Boolean(isDirectoryView && ownListing);
  const isActive = isFolder
    ? isCurrentFolder
    : String(item.id) === String(selectedDocumentId);
  const displayName = item.name || item.document_name;

  const [isExpanded, setIsExpanded] = useState(false);
  const [childrenItems, setChildrenItems] = useState(null);
  const [isLoading, setIsLoading] = useState(false);
  const isLoadingRef = useRef(false);
  const hasListingRef = useRef(false);
  const wasOnActivePathRef = useRef(false);

  // Reuse the listing the main pane already loaded for this folder.
  useEffect(() => {
    if (!ownListing) return;
    hasListingRef.current = true;
    setChildrenItems((prev) => mergeDataroomListing(prev, ownListing.items, ownListing.hasMore));
  }, [ownListing]);

  const hasChildren = Boolean(childrenItems || ownListing);

  const loadChildren = useCallback(async ({ notify = false } = {}) => {
    if (hasChildren || isLoadingRef.current) return;
    isLoadingRef.current = true;
    setIsLoading(true);
    try {
      const response = await getShareLinkViewData(slug, {
        parentId: item.id,
        viewSessionId: viewId || undefined,
      });
      const items = response.data.items || [];
      // The main pane may have loaded more pages of this folder in the meantime.
      setChildrenItems((prev) => prev || items);
    } catch (err) {
      console.error('Failed to load folder contents', err);
      // The main pane has supplied the contents since, so this failure no longer matters.
      if (hasListingRef.current) return;
      if (notify) {
        toast.error(t('viewer.couldNotLoadFolder'));
      }
      setIsExpanded(false);
    } finally {
      isLoadingRef.current = false;
      setIsLoading(false);
    }
  }, [hasChildren, slug, item.id, viewId, t]);

  // Expand when the folder joins the active path, but let visitors collapse it afterwards.
  useEffect(() => {
    if (!autoExpandEnabled) return;
    const isEntering = isOnActivePath && !wasOnActivePathRef.current;
    wasOnActivePathRef.current = isOnActivePath;
    if (!isEntering) return;
    setIsExpanded(true);
    loadChildren();
  }, [autoExpandEnabled, isOnActivePath, loadChildren]);

  const handleClick = () => {
    if (!isFolder) {
      onItemClick(item, { parentId });
      return;
    }

    if (isCollapsed) {
      onToggleCollapse?.();
    }

    // In the directory view a folder opens in the main pane. Its contents
    // come from that navigation, so no separate request is needed.
    if (isDirectoryView && !isCurrentFolder) {
      setIsExpanded(true);
      onItemClick(item);
      return;
    }

    const shouldExpand = isCollapsed || !isExpanded;
    setIsExpanded(shouldExpand);
    if (shouldExpand) loadChildren({ notify: true });
  };

  return (
    <div className="w-full">
      <button
        type="button"
        onClick={handleClick}
        aria-expanded={isFolder ? isExpanded && !isCollapsed : undefined}
        aria-current={isActive ? 'page' : undefined}
        className={`flex w-full items-center rounded-lg transition-all ${
          isCollapsed ? 'justify-center p-2.5' : 'gap-1.5 py-2 pr-3 text-sm font-medium'
        } ${
          isActive
            ? 'bg-[var(--viewer-row-active-bg)] text-[var(--viewer-primary)]'
            : isOnActivePath
              ? 'text-gray-900 hover:bg-gray-50'
              : 'text-gray-700 hover:bg-gray-50'
        }`}
        title={displayName}
        style={{
          paddingLeft: isCollapsed ? undefined : `${(level * 16) + 12}px`,
          ...(isActive ? { '--viewer-row-active-bg': 'color-mix(in srgb, var(--viewer-accent) 12%, white)' } : {})
        }}
      >
        <div className={`flex items-center shrink-0 ${isCollapsed ? 'w-8 justify-center' : 'gap-1'}`}>
          {isFolder && !isCollapsed && (
            <div className="mr-1 text-gray-400">
              {isLoading ? (
                <div className="h-3 w-3 animate-spin rounded-full border-2 border-gray-300 border-t-gray-500" />
              ) : isExpanded ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </div>
          )}
          {!isFolder && !isCollapsed && <div className="w-4.5 shrink-0" />}
          <FileTypeIcon
            type={isFolder ? 'folder' : item.document_type}
            className={`h-4 w-4 shrink-0 ${
              isActive ? 'text-[var(--viewer-primary)]' : 'text-gray-400'
            }`}
            palette="viewer"
          />
        </div>
        
        {!isCollapsed && (
          <>
            <span className="truncate flex-1 text-left ml-1">{displayName}</span>
            {isActive && (
              <span className="h-1.5 w-1.5 rounded-full bg-[var(--viewer-primary)] shrink-0" />
            )}
          </>
        )}
      </button>

      {isFolder && isExpanded && childrenItems && !isCollapsed && (
        <div className="flex flex-col w-full">
          {childrenItems.map(child => (
            <SidebarItem
              key={child.id}
              item={child}
              parentId={item.id}
              selectedDocumentId={selectedDocumentId}
              onItemClick={onItemClick}
              isCollapsed={isCollapsed}
              onToggleCollapse={onToggleCollapse}
              level={level + 1}
              slug={slug}
              viewId={viewId}
              activePathFolderIds={activePathFolderIds}
              scopeListing={scopeListing}
              isDirectoryView={isDirectoryView}
              autoExpandEnabled={autoExpandEnabled}
            />
          ))}
          {childrenItems.length === 0 && (
            <div 
              className="py-2 text-xs text-gray-400 text-left italic"
              style={{ paddingLeft: `${((level + 1) * 16) + 12 + 32}px` }}
            >
              {t('viewer.emptyFolder')}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function DataroomFileTreeList({
  items,
  selectedDocumentId,
  onItemClick,
  isCollapsed,
  onToggleCollapse,
  slug,
  viewId,
  activePathFolderIds,
  scopeListing,
  isDirectoryView,
  isLoading,
  loadError = false,
  onRetryLoad = null,
  autoExpandEnabled = true,
  showLoadingSkeleton = false,
}) {
  const { t } = useTranslation();

  return (
    <div className="flex-1 overflow-y-auto overscroll-contain py-2 space-y-1 select-none">
      {loadError && items.length === 0 && !isCollapsed && (
        <div className="px-4 py-8 text-center space-y-3" role="alert">
          <p className="text-xs text-gray-500">{t('viewer.couldNotLoadFolder')}</p>
          {onRetryLoad && (
            <button
              type="button"
              onClick={onRetryLoad}
              className="inline-flex items-center justify-center rounded-lg border border-gray-200 bg-white px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t('common.retry')}
            </button>
          )}
        </div>
      )}

      {showLoadingSkeleton && isLoading && !loadError && items.length === 0 && !isCollapsed && (
        <div className="space-y-2 px-3 py-1" aria-busy="true">
          <div className="h-7 rounded-lg bg-gray-100 animate-pulse" />
          <div className="h-7 w-4/5 rounded-lg bg-gray-100 animate-pulse" />
          <div className="h-7 w-3/5 rounded-lg bg-gray-100 animate-pulse" />
        </div>
      )}

      {items.map((item) => (
        <SidebarItem
          key={item.id}
          item={item}
          selectedDocumentId={selectedDocumentId}
          onItemClick={onItemClick}
          isCollapsed={isCollapsed}
          onToggleCollapse={onToggleCollapse}
          level={0}
          slug={slug}
          viewId={viewId}
          activePathFolderIds={activePathFolderIds}
          scopeListing={scopeListing}
          isDirectoryView={isDirectoryView}
          autoExpandEnabled={autoExpandEnabled}
        />
      ))}

      {items.length === 0 && !isLoading && !loadError && !isCollapsed && (
        <div className="py-8 text-center text-xs text-gray-400">
          {t('viewer.noOtherItemsInFolder')}
        </div>
      )}
    </div>
  );
}

export function DataroomFileTree({
  items,
  selectedDocumentId,
  onItemClick,
  isCollapsed,
  onToggleCollapse,
  title,
  slug,
  viewId,
  activePathFolderIds,
  scopeListing = null,
  isDirectoryView = false,
  isLoading = false,
  autoExpandEnabled = true,
}) {
  const { t } = useTranslation();
  const collapseLabel = isCollapsed ? t('viewer.expandSidebar') : t('viewer.collapseSidebar');

  return (
    <aside
      className={`group/sidebar hidden lg:flex flex-col border-r bg-white transition-all duration-300 h-full shrink-0 relative ${
        isCollapsed ? 'w-12' : 'w-64'
      }`}
    >
      <div className={`flex h-12 items-center border-b shrink-0 ${
        isCollapsed ? 'justify-center px-0' : 'justify-between px-3'
      }`}>
        {!isCollapsed && (
          <span className="truncate text-xs font-semibold uppercase tracking-wider text-gray-400 select-none">
            {title || t('viewer.folderContents')}
          </span>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          className="rounded-lg p-1.5 hover:bg-gray-100 text-gray-500 hover:text-gray-900"
          aria-label={collapseLabel}
          title={collapseLabel}
        >
          {isCollapsed ? (
            <PanelLeftOpen className="h-4.5 w-4.5" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="h-4.5 w-4.5" aria-hidden="true" />
          )}
        </button>
      </div>

      <DataroomFileTreeList
        items={items}
        selectedDocumentId={selectedDocumentId}
        onItemClick={onItemClick}
        isCollapsed={isCollapsed}
        onToggleCollapse={onToggleCollapse}
        slug={slug}
        viewId={viewId}
        activePathFolderIds={activePathFolderIds}
        scopeListing={scopeListing}
        isDirectoryView={isDirectoryView}
        isLoading={isLoading}
        autoExpandEnabled={autoExpandEnabled}
      />
    </aside>
  );
}

export function DataroomFileTreeDrawer({
  id,
  isOpen,
  hasOpened,
  onOpenChange,
  triggerRef,
  items,
  selectedDocumentId,
  onItemClick,
  title,
  slug,
  viewId,
  activePathFolderIds,
  scopeListing = null,
  isDirectoryView = false,
  isLoading = false,
  loadError = false,
  onRetryLoad = null,
}) {
  const { t } = useTranslation();
  const drawerRef = useRef(null);
  const scrollerRef = useRef(null);
  const sheetRef = useRef(null);
  const closeButtonRef = useRef(null);
  const isOpeningRef = useRef(false);
  const isClosingRef = useRef(false);
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  const updateBackdropFallback = useCallback(() => {
    const drawer = drawerRef.current;
    const scroller = scrollerRef.current;
    const sheet = sheetRef.current;
    if (!drawer || !scroller || !sheet) return;
    const sheetWidth = sheet.offsetWidth;
    if (sheetWidth <= 0) {
      drawer.style.setProperty('--drawer-backdrop', drawer.open ? '1' : '0');
      return;
    }
    const ratio = Math.max(0, Math.min(1, 1 - scroller.scrollLeft / sheetWidth));
    drawer.style.setProperty('--drawer-backdrop', String(ratio));
  }, []);

  const finishClose = useCallback(() => {
    const drawer = drawerRef.current;
    isOpeningRef.current = false;
    isClosingRef.current = false;
    if (drawer?.open) {
      if (typeof drawer.close === 'function') {
        drawer.close();
      } else {
        drawer.removeAttribute('open');
      }
    }
    onOpenChangeRef.current(false);
    if (
      triggerRef?.current &&
      document.activeElement !== triggerRef.current &&
      (!document.activeElement || document.activeElement === document.body)
    ) {
      triggerRef.current.focus();
    }
  }, [triggerRef]);

  const closeDrawer = useCallback(({ instant = false } = {}) => {
    const drawer = drawerRef.current;
    const scroller = scrollerRef.current;
    const sheet = sheetRef.current;
    if (!drawer?.open) {
      isOpeningRef.current = false;
      isClosingRef.current = false;
      onOpenChangeRef.current(false);
      return;
    }

    isOpeningRef.current = false;
    isClosingRef.current = true;

    const canAnimateClose =
      !instant &&
      typeof IntersectionObserver === 'function' &&
      scroller &&
      scroller.offsetWidth > 0 &&
      typeof scroller.scrollTo === 'function';
    const alreadyOffscreen = Boolean(sheet && sheet.offsetWidth > 0 && scroller.scrollLeft >= sheet.offsetWidth - 1);

    if (canAnimateClose && !alreadyOffscreen) {
      scroller.scrollTo({ left: scroller.offsetWidth, behavior: 'auto' });
    } else {
      finishClose();
    }
  }, [finishClose]);

  const openDrawer = useCallback(async () => {
    const drawer = drawerRef.current;
    const scroller = scrollerRef.current;
    if (!drawer || !scroller || drawer.open) return;

    isOpeningRef.current = true;
    isClosingRef.current = false;

    if (typeof drawer.showModal === 'function') {
      drawer.showModal();
    } else {
      drawer.setAttribute('open', '');
    }

    closeButtonRef.current?.focus({ preventScroll: true });

    const supportsScrollInitialTarget =
      typeof CSS !== 'undefined' &&
      typeof CSS.supports === 'function' &&
      CSS.supports('scroll-initial-target', 'nearest');

    const hasLayout = scroller.offsetWidth > 0 && typeof scroller.scrollTo === 'function';

    if (!supportsScrollInitialTarget && hasLayout) {
      scroller.scrollTo({ left: scroller.offsetWidth, behavior: 'instant' });
      await new Promise((resolve) =>
        requestAnimationFrame(() => requestAnimationFrame(resolve))
      );
      if (!drawer.open || isClosingRef.current) return;
    }

    if (hasLayout) {
      scroller.scrollTo({ left: 0, behavior: 'auto' });
      if (
        typeof CSS === 'undefined' ||
        typeof CSS.supports !== 'function' ||
        !CSS.supports('animation-timeline: scroll()')
      ) {
        updateBackdropFallback();
      }
    } else {
      isOpeningRef.current = false;
      drawer.style.setProperty('--drawer-backdrop', '1');
    }
  }, [updateBackdropFallback]);

  // Synchronize native <dialog> open/closed state with controlled `isOpen` prop.
  useEffect(() => {
    if (isOpen) {
      openDrawer();
    } else if (drawerRef.current?.open && !isClosingRef.current) {
      closeDrawer();
    }
  }, [isOpen, openDrawer, closeDrawer]);

  // Use IntersectionObserver on the sheet as source of truth for swipe and programmatic dismissal.
  useEffect(() => {
    const drawer = drawerRef.current;
    const sheet = sheetRef.current;
    if (!drawer || !sheet || typeof IntersectionObserver !== 'function') return undefined;

    const visibleThreshold = Math.min(0.01, 1 / Math.max(window.innerWidth || 1024, 1));
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry || !drawer.open) return;
        if (entry.intersectionRatio >= visibleThreshold) {
          isOpeningRef.current = false;
        }
        if (entry.intersectionRatio < visibleThreshold && (!isOpeningRef.current || isClosingRef.current)) {
          finishClose();
        } else if (entry.intersectionRatio === 1 && !isClosingRef.current) {
          onOpenChangeRef.current(true);
        }
      },
      { root: drawer, threshold: [visibleThreshold, 1] }
    );

    observer.observe(sheet);
    return () => observer.disconnect();
  }, [finishClose]);

  // Backdrop opacity fallback when scroll-driven animations are not supported.
  useEffect(() => {
    const scroller = scrollerRef.current;
    if (!scroller) return undefined;

    const supportsScrollTimeline =
      typeof CSS !== 'undefined' &&
      typeof CSS.supports === 'function' &&
      CSS.supports('animation-timeline: scroll()');

    if (supportsScrollTimeline) return undefined;

    scroller.addEventListener('scroll', updateBackdropFallback, { passive: true });
    return () => scroller.removeEventListener('scroll', updateBackdropFallback);
  }, [updateBackdropFallback]);

  // Close immediately if the viewport expands to the desktop sidebar breakpoint.
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
      return undefined;
    }

    const mediaQuery = window.matchMedia('(min-width: 1024px)');
    const handleChange = (event) => {
      if (event.matches) {
        closeDrawer({ instant: true });
      }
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
  }, [closeDrawer]);

  const handleDialogClick = (event) => {
    if (sheetRef.current && !sheetRef.current.contains(event.target)) {
      closeDrawer();
    }
  };

  const handleDialogCancel = (event) => {
    if (event.cancelable) {
      event.preventDefault();
      closeDrawer();
    } else {
      isOpeningRef.current = false;
      isClosingRef.current = false;
      onOpenChangeRef.current(false);
    }
  };

  const handleDialogClose = () => {
    isOpeningRef.current = false;
    isClosingRef.current = false;
    onOpenChangeRef.current(false);
  };

  const drawerTitle = title || t('viewer.folderContents');

  return (
    <dialog
      ref={drawerRef}
      id={id}
      className="dataroom-drawer"
      aria-label={drawerTitle}
      onClick={handleDialogClick}
      onCancel={handleDialogCancel}
      onClose={handleDialogClose}
    >
      <div ref={scrollerRef} className="dataroom-drawer-scroller">
        <nav
          ref={sheetRef}
          className="dataroom-drawer-sheet border-r border-gray-200 shadow-xl"
          aria-label={drawerTitle}
        >
          <div className="flex h-12 items-center justify-between border-b px-3 shrink-0">
            <span className="truncate text-xs font-semibold uppercase tracking-wider text-gray-400 select-none">
              {drawerTitle}
            </span>
            <button
              ref={closeButtonRef}
              type="button"
              onClick={() => closeDrawer()}
              className="rounded-lg p-1.5 hover:bg-gray-100 text-gray-500 hover:text-gray-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              aria-label={t('viewer.closeFileTree')}
              title={t('viewer.closeFileTree')}
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          {hasOpened && (
            <DataroomFileTreeList
              items={items}
              selectedDocumentId={selectedDocumentId}
              onItemClick={onItemClick}
              isCollapsed={false}
              slug={slug}
              viewId={viewId}
              activePathFolderIds={activePathFolderIds}
              scopeListing={scopeListing}
              isDirectoryView={isDirectoryView}
              isLoading={isLoading}
              loadError={loadError}
              onRetryLoad={onRetryLoad}
              autoExpandEnabled={true}
              showLoadingSkeleton={true}
            />
          )}
        </nav>
      </div>
    </dialog>
  );
}
