import { useState, useCallback, useEffect, useId, useMemo, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { PanelLeftClose, PanelLeftOpen, ChevronRight, ChevronDown, X } from 'lucide-react';
import { FileTypeIcon } from '../documents/FileTypeIcon';
import { getShareLinkViewData } from '../../services/api';
import { mergeDataroomListing } from '../../utils/dataroomListing';
import { toast } from 'sonner';

function groupFoldersFirst(items) {
  if (!Array.isArray(items) || items.length <= 1) return items || [];
  const folders = [];
  const others = [];
  for (const item of items) {
    if (item.type === 'folder') {
      folders.push(item);
    } else {
      others.push(item);
    }
  }
  return [...folders, ...others];
}

function buildFolderIndexMap(items, parentPrefix = '') {
  const indexMap = new Map();
  let folderOrdinal = 0;
  for (const item of items) {
    if (item.type === 'folder') {
      folderOrdinal += 1;
      const label = parentPrefix
        ? `${parentPrefix}.${folderOrdinal}`
        : String(folderOrdinal).padStart(2, '0');
      indexMap.set(String(item.id), label);
    }
  }
  return indexMap;
}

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
  showIndex = false,
  indexLabel = null,
  hasSiblingFolders = false,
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

  const badgeCount = typeof item.item_count === 'number'
    ? item.item_count
    : (childrenItems ? childrenItems.length : null);

  const orderedChildren = useMemo(
    () => (childrenItems ? groupFoldersFirst(childrenItems) : null),
    [childrenItems]
  );

  const childFolderIndexMap = useMemo(() => (
    showIndex && orderedChildren
      ? buildFolderIndexMap(orderedChildren, indexLabel || '')
      : null
  ), [showIndex, orderedChildren, indexLabel]);

  const childHasFolders = useMemo(
    () => Boolean(orderedChildren?.some((child) => child.type === 'folder')),
    [orderedChildren]
  );

  // Indent the row wrapper rather than the button itself so the active pill
  // starts at the node's own hierarchy level instead of spanning edge-to-edge.
  const rowIndentPx = isCollapsed
    ? 0
    : isFolder
      ? level * 14
      : hasSiblingFolders
        ? (level * 14) + 20
        : level > 0
          ? (level * 14) + 14
          : 0;

  return (
    <li className="w-full">
      <div
        className="w-full"
        style={rowIndentPx > 0 ? { paddingLeft: `${rowIndentPx}px` } : undefined}
      >
        <button
          type="button"
          onClick={handleClick}
          aria-expanded={isFolder ? isExpanded && !isCollapsed : undefined}
          aria-current={isActive ? 'page' : undefined}
          aria-label={isCollapsed ? displayName : undefined}
          className={`flex w-full min-h-8 items-center rounded-lg transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary)] ${
            isCollapsed ? 'justify-center p-2' : 'gap-1.5 px-2 py-1.5 text-[13px] leading-5'
          } ${
            isActive
              ? 'dataroom-tree-row-active font-semibold text-[var(--viewer-primary)]'
              : isOnActivePath
                ? 'font-semibold text-slate-900 hover:bg-slate-100/80'
                : 'font-normal text-slate-600 hover:bg-slate-100/80 hover:text-slate-900'
          }`}
          title={displayName}
        >
          {isFolder && !isCollapsed && (
            <span className="flex h-3.5 w-3.5 shrink-0 items-center justify-center text-slate-400">
              {isLoading ? (
                <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-slate-500" aria-hidden="true" />
              ) : isExpanded ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </span>
          )}
          <FileTypeIcon
            type={isFolder ? 'folder' : item.document_type}
            className="h-4 w-4 shrink-0"
            palette="tree"
            isOpen={isFolder && isExpanded && !isCollapsed}
            aria-hidden="true"
          />

          {!isCollapsed && (
            <>
              {isFolder && showIndex && indexLabel && (
                <span
                  aria-hidden="true"
                  className={`shrink-0 tabular-nums ${
                    isActive
                      ? 'text-[var(--viewer-primary)]/80'
                      : isOnActivePath
                        ? 'text-slate-700'
                        : 'text-slate-400'
                  }`}
                >
                  {indexLabel} ·
                </span>
              )}
              <span className="truncate flex-1 text-left">{displayName}</span>
              {isActive ? (
                <span
                  aria-hidden="true"
                  className="ml-1 h-1.5 w-1.5 rounded-full bg-[var(--viewer-primary)] shrink-0"
                />
              ) : isFolder && !isExpanded && badgeCount > 0 ? (
                <span
                  aria-hidden="true"
                  data-testid={`folder-count-${item.id}`}
                  className="ml-1 shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium leading-none tabular-nums text-slate-500"
                >
                  {badgeCount}
                </span>
              ) : null}
            </>
          )}
        </button>
      </div>

      {isFolder && isExpanded && orderedChildren && !isCollapsed && (
        <ul role="list" className="mt-0.5 flex flex-col space-y-0.5 w-full">
          {orderedChildren.map((child) => (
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
              showIndex={showIndex}
              indexLabel={childFolderIndexMap?.get(String(child.id)) || null}
              hasSiblingFolders={childHasFolders}
            />
          ))}
          {orderedChildren.length === 0 && (
            <li
              className="py-1.5 text-xs text-slate-400 text-left italic"
              style={{ paddingLeft: `${((level + 1) * 14) + 22}px` }}
            >
              {t('viewer.emptyFolder')}
            </li>
          )}
        </ul>
      )}
    </li>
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
  showIndex = false,
}) {
  const { t } = useTranslation();

  const orderedItems = useMemo(() => groupFoldersFirst(items), [items]);

  const rootFolderIndexMap = useMemo(
    () => (showIndex ? buildFolderIndexMap(orderedItems) : null),
    [showIndex, orderedItems]
  );

  const hasRootFolders = useMemo(
    () => orderedItems.some((item) => item.type === 'folder'),
    [orderedItems]
  );

  return (
    <div
      className={`flex-1 overflow-y-auto overscroll-contain select-none ${
        isCollapsed ? 'px-1.5 py-2' : 'px-2.5 py-2.5'
      }`}
    >
      {loadError && items.length === 0 && !isCollapsed && (
        <div className="px-4 py-8 text-center space-y-3" role="alert">
          <p className="text-xs text-slate-500">{t('viewer.couldNotLoadFolder')}</p>
          {onRetryLoad && (
            <button
              type="button"
              onClick={onRetryLoad}
              className="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary)]"
            >
              {t('common.retry')}
            </button>
          )}
        </div>
      )}

      {showLoadingSkeleton && isLoading && !loadError && items.length === 0 && !isCollapsed && (
        <div className="space-y-2 px-1 py-1" aria-busy="true">
          <div className="h-7 rounded-lg bg-slate-100 animate-pulse" />
          <div className="h-7 w-4/5 rounded-lg bg-slate-100 animate-pulse" />
          <div className="h-7 w-3/5 rounded-lg bg-slate-100 animate-pulse" />
        </div>
      )}

      {orderedItems.length > 0 && (
        <ul role="list" className={isCollapsed ? 'space-y-1' : 'space-y-0.5'}>
          {orderedItems.map((item) => (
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
              showIndex={showIndex}
              indexLabel={rootFolderIndexMap?.get(String(item.id)) || null}
              hasSiblingFolders={hasRootFolders}
            />
          ))}
        </ul>
      )}

      {items.length === 0 && !isLoading && !loadError && !isCollapsed && (
        <div className="py-8 text-center text-xs text-slate-400">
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
  showIndex = false,
}) {
  const { t } = useTranslation();
  const headingId = useId();
  const headerTitle = title || t('viewer.dataroomContents');
  const collapseLabel = isCollapsed ? t('viewer.expandSidebar') : t('viewer.collapseSidebar');

  return (
    <aside
      aria-labelledby={!isCollapsed ? headingId : undefined}
      aria-label={isCollapsed ? headerTitle : undefined}
      className={`group/sidebar hidden lg:flex flex-col border-r border-slate-200/80 bg-white transition-all duration-300 h-full shrink-0 relative ${
        isCollapsed ? 'w-12' : 'w-64'
      }`}
    >
      <div
        className={`flex h-12 items-center border-b border-slate-200/80 bg-slate-50/80 shrink-0 ${
          isCollapsed ? 'justify-center px-0' : 'justify-between px-3.5'
        }`}
      >
        {!isCollapsed && (
          <h2
            id={headingId}
            className="truncate text-[11px] font-semibold uppercase tracking-[0.06em] text-slate-500 select-none"
          >
            {headerTitle}
          </h2>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          className="inline-flex min-h-7 min-w-7 items-center justify-center rounded-md p-1.5 text-slate-500 hover:bg-slate-200/60 hover:text-slate-900 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary)]"
          aria-label={collapseLabel}
          title={collapseLabel}
        >
          {isCollapsed ? (
            <PanelLeftOpen className="h-4 w-4" aria-hidden="true" />
          ) : (
            <PanelLeftClose className="h-4 w-4" aria-hidden="true" />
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
        showIndex={showIndex}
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
  showIndex = false,
}) {
  const { t } = useTranslation();
  const drawerHeadingId = useId();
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

  const drawerTitle = title || t('viewer.dataroomContents');

  return (
    <dialog
      ref={drawerRef}
      id={id}
      className="dataroom-drawer"
      aria-labelledby={drawerHeadingId}
      onClick={handleDialogClick}
      onCancel={handleDialogCancel}
      onClose={handleDialogClose}
    >
      <div ref={scrollerRef} className="dataroom-drawer-scroller">
        <nav
          ref={sheetRef}
          className="dataroom-drawer-sheet border-r border-slate-200 shadow-xl"
          aria-labelledby={drawerHeadingId}
        >
          <div className="flex h-12 items-center justify-between border-b border-slate-200/80 bg-slate-50/80 px-3.5 shrink-0">
            <h2
              id={drawerHeadingId}
              className="truncate text-[11px] font-semibold uppercase tracking-[0.06em] text-slate-500 select-none"
            >
              {drawerTitle}
            </h2>
            <button
              ref={closeButtonRef}
              type="button"
              onClick={() => closeDrawer()}
              className="inline-flex min-h-7 min-w-7 items-center justify-center rounded-md p-1.5 text-slate-500 hover:bg-slate-200/60 hover:text-slate-900 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary)]"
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
              showIndex={showIndex}
            />
          )}
        </nav>
      </div>
    </dialog>
  );
}
