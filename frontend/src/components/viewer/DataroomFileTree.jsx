import { useState, useCallback, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { PanelLeftClose, PanelLeftOpen, ChevronRight, ChevronDown } from 'lucide-react';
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
        toast.error(t('viewer.couldNotLoadFolder', { defaultValue: 'Could not load folder contents.' }));
      }
      setIsExpanded(false);
    } finally {
      isLoadingRef.current = false;
      setIsLoading(false);
    }
  }, [hasChildren, slug, item.id, viewId, t]);

  // Expand when the folder joins the active path, but let visitors collapse it afterwards.
  useEffect(() => {
    const isEntering = isOnActivePath && !wasOnActivePathRef.current;
    wasOnActivePathRef.current = isOnActivePath;
    if (!isEntering) return;
    setIsExpanded(true);
    loadChildren();
  }, [isOnActivePath, loadChildren]);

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
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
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
}) {
  const { t } = useTranslation();
  return (
    <aside
      className={`group/sidebar flex-col border-r bg-white transition-all duration-300 h-full shrink-0 relative ${
        isCollapsed ? 'w-12' : 'w-64'
      } ${isDirectoryView ? 'hidden lg:flex' : 'flex'}`}
    >
      <div className={`flex h-12 items-center border-b shrink-0 ${
        isCollapsed ? 'justify-center px-0' : 'justify-between px-3'
      }`}>
        {!isCollapsed && (
          <span className="truncate text-xs font-semibold uppercase tracking-wider text-gray-400 select-none">
            {title || t('viewer.folderContents', { defaultValue: 'Folder Contents' })}
          </span>
        )}
        <button
          type="button"
          onClick={onToggleCollapse}
          className="rounded-lg p-1.5 hover:bg-gray-100 text-gray-500 hover:text-gray-900"
          title={isCollapsed ? t('viewer.expandSidebar', { defaultValue: 'Expand Sidebar' }) : t('viewer.collapseSidebar', { defaultValue: 'Collapse Sidebar' })}
        >
          {isCollapsed ? (
            <PanelLeftOpen className="h-4.5 w-4.5" />
          ) : (
            <PanelLeftClose className="h-4.5 w-4.5" />
          )}
        </button>
      </div>

      {/* Sibling navigation items list */}
      <div className="flex-1 overflow-y-auto py-2 space-y-1 select-none">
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
          />
        ))}
        
        {items.length === 0 && !isLoading && !isCollapsed && (
          <div className="py-8 text-center text-xs text-gray-400">
            {t('viewer.noOtherItemsInFolder', { defaultValue: 'No other items in this folder' })}
          </div>
        )}
      </div>
    </aside>
  );
}
