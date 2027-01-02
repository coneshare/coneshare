import { useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import { getDataroom, updateDataroomLinkSettings } from '../../services/api';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '../ui/Dialog';
import { Button } from '../ui/Button';
import { Checkbox } from '../ui/Checkbox';
import { ChevronDown, ChevronRight, ChevronsDownUp, ChevronsUpDown, Loader2, Search, X } from 'lucide-react';
import { FileTypeIcon } from '../documents/FileTypeIcon';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '../ui/Tooltip';

const PERMISSION_GRID_CLASS = 'grid grid-cols-[minmax(0,1fr)_5.5rem_5.5rem_5.5rem] items-center';

function groupFoldersFirst(nodes) {
  if (!Array.isArray(nodes) || nodes.length <= 1) return nodes || [];
  const folders = [];
  const others = [];
  for (const node of nodes) {
    if (node.type === 'folder') {
      folders.push(node);
    } else {
      others.push(node);
    }
  }
  return [...folders, ...others];
}

// --- Tree Building Utility ---
const buildTree = (items) => {
  const allItems = (items || []).map((item) => ({
    ...item,
    children: item.type === 'folder' ? [] : undefined,
  }));

  const itemMap = new Map(allItems.map((item) => [item.id, item]));
  const tree = [];

  for (const item of allItems) {
    const parentId = item.type === 'folder' ? item.parent : item.folder;
    if (parentId && itemMap.has(parentId)) {
      itemMap.get(parentId).children.push(item);
    } else {
      tree.push(item);
    }
  }

  const sortRecursively = (nodes) =>
    groupFoldersFirst(nodes).map((node) => (
      node.type === 'folder'
        ? { ...node, children: sortRecursively(node.children) }
        : node
    ));

  return sortRecursively(tree);
};

function filterTree(nodes, query) {
  if (!query) return nodes;
  const lowered = query.toLowerCase();
  const result = [];
  for (const node of nodes) {
    const selfMatches = (node.name || '').toLowerCase().includes(lowered);
    if (node.type === 'folder') {
      if (selfMatches) {
        result.push(node);
      } else {
        const filteredChildren = filterTree(node.children || [], query);
        if (filteredChildren.length > 0) {
          result.push({ ...node, children: filteredChildren });
        }
      }
    } else if (selfMatches) {
      result.push(node);
    }
  }
  return result;
}

function collectSubtreeIds(node, result = []) {
  result.push(node.id);
  if (node.type === 'folder' && Array.isArray(node.children)) {
    for (const child of node.children) {
      collectSubtreeIds(child, result);
    }
  }
  return result;
}

function getAggregateCheckState(ids, key, settings) {
  let checkedCount = 0;
  let totalCount = 0;
  for (const id of ids) {
    const row = settings[id];
    if (!row) continue;
    totalCount += 1;
    if (row[key]) checkedCount += 1;
  }
  if (totalCount === 0 || checkedCount === 0) return false;
  if (checkedCount === totalCount) return true;
  return 'indeterminate';
}

// --- Recursive Row Component ---
function PermissionRow({
  item,
  level,
  settings,
  onSettingChange,
  onBulkSettingChange,
  expandedFolders,
  toggleFolder,
  fullFolderById,
  isSaving = false,
  isFiltering = false,
  isAncestorHidden = false,
}) {
  const { t } = useTranslation();
  const setting = settings[item.id];
  const isFolder = item.type === 'folder';
  const canonicalFolder = isFolder ? (fullFolderById?.get(item.id) || item) : null;
  const hasCanonicalChildren = Boolean(
    canonicalFolder && Array.isArray(canonicalFolder.children) && canonicalFolder.children.length > 0
  );
  const hasVisibleChildren = isFolder && Array.isArray(item.children) && item.children.length > 0;
  const isExpanded = hasVisibleChildren && (isFiltering || Boolean(expandedFolders[item.id]));

  if (!setting) {
    return null;
  }

  const isEffectivelyHidden = isAncestorHidden || !setting.is_visible;
  const showHiddenByParent = isAncestorHidden && Boolean(setting.is_visible);

  const visibleState = hasCanonicalChildren
    ? getAggregateCheckState(collectSubtreeIds(canonicalFolder), 'is_visible', settings)
    : Boolean(setting.is_visible);
  const downloadState = hasCanonicalChildren
    ? getAggregateCheckState(collectSubtreeIds(canonicalFolder), 'allow_download', settings)
    : Boolean(setting.allow_download);

  const handleCheckboxChange = (key, checked) => {
    onSettingChange(item.id, key, Boolean(checked));
  };

  const handleBulkChange = (key, checked) => {
    if (isFolder && canonicalFolder) {
      onBulkSettingChange(canonicalFolder, key, Boolean(checked));
    }
  };

  return (
    <>
      <div
        className={`${PERMISSION_GRID_CLASS} px-3 py-2 text-sm border-b border-slate-100/80 last:border-b-0 hover:bg-slate-50/90 transition-colors`}
      >
        <div
          className={`flex items-center gap-1.5 flex-1 min-w-0 pr-2 transition-opacity ${
            isEffectivelyHidden ? 'opacity-50' : ''
          }`}
          style={{ paddingLeft: `${level * 20}px` }}
        >
          {hasVisibleChildren && !isFiltering ? (
            <button
              type="button"
              onClick={() => toggleFolder(item.id)}
              aria-expanded={isExpanded}
              aria-label={isExpanded ? t('datarooms.collapseFolder', { name: item.name }) : t('datarooms.expandFolder', { name: item.name })}
              className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded text-slate-400 hover:bg-slate-200/70 hover:text-slate-700 transition-colors focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-slate-900"
            >
              {isExpanded ? (
                <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
              )}
            </button>
          ) : hasVisibleChildren && isFiltering ? (
            <span
              aria-hidden="true"
              className="inline-flex h-5 w-5 shrink-0 items-center justify-center text-slate-300"
            >
              <ChevronDown className="h-3.5 w-3.5" />
            </span>
          ) : (
            <span aria-hidden="true" className="h-5 w-5 shrink-0" />
          )}

          <FileTypeIcon
            type={isFolder ? 'folder' : item.document_type || 'document'}
            className="h-4 w-4 shrink-0"
            palette="tree"
            isOpen={hasVisibleChildren && isExpanded}
            isSynced={isFolder && Boolean(item.is_sync_root)}
            aria-hidden="true"
          />

          <span
            className={`truncate ${isFolder ? 'font-medium text-slate-800' : 'text-slate-700'}`}
            title={item.name}
          >
            {item.name}
          </span>

          {isFolder && !hasCanonicalChildren && (
            <span
              data-testid={`empty-folder-badge-${item.id}`}
              className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-medium leading-none text-slate-400 select-none"
            >
              {t('datarooms.emptyFolderBadge')}
            </span>
          )}

          {showHiddenByParent && (
            <span
              data-testid={`hidden-by-parent-${item.id}`}
              className="shrink-0 rounded border border-amber-200/70 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium leading-none text-amber-700 select-none"
            >
              {t('datarooms.hiddenByParent')}
            </span>
          )}
        </div>

        <div className="flex justify-center">
          {isFolder ? (
            <Checkbox
              aria-label={t('datarooms.visibleForItem', { name: item.name })}
              checked={visibleState}
              onCheckedChange={(checked) => handleBulkChange('is_visible', checked)}
              disabled={isSaving}
            />
          ) : (
            <Checkbox
              id={`visible-${item.id}`}
              aria-label={t('datarooms.visibleForItem', { name: item.name })}
              checked={Boolean(setting.is_visible)}
              onCheckedChange={(c) => handleCheckboxChange('is_visible', c)}
              disabled={isSaving}
            />
          )}
        </div>

        <div className={`flex justify-center transition-opacity ${isEffectivelyHidden ? 'opacity-45' : ''}`}>
          {isFolder ? (
            <Checkbox
              aria-label={t('datarooms.downloadForItem', { name: item.name })}
              checked={downloadState}
              onCheckedChange={(checked) => handleBulkChange('allow_download', checked)}
              disabled={isSaving}
            />
          ) : (
            <Checkbox
              id={`download-${item.id}`}
              aria-label={t('datarooms.downloadForItem', { name: item.name })}
              checked={Boolean(setting.allow_download)}
              onCheckedChange={(c) => handleCheckboxChange('allow_download', c)}
              disabled={isSaving}
            />
          )}
        </div>

        <div className={`flex justify-center transition-opacity ${isEffectivelyHidden ? 'opacity-45' : ''}`}>
          {isFolder ? (
            <Tooltip>
              <TooltipTrigger asChild>
                <span
                  tabIndex={0}
                  aria-label={t('datarooms.watermarkFolderHelp')}
                  className="inline-flex h-5 w-5 items-center justify-center rounded text-xs text-slate-300 select-none focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-slate-900"
                >
                  —
                </span>
              </TooltipTrigger>
              <TooltipContent>
                <p>{t('datarooms.watermarkFolderHelp')}</p>
              </TooltipContent>
            </Tooltip>
          ) : (
            <Checkbox
              id={`watermark-${item.id}`}
              aria-label={t('datarooms.watermarkForItem', { name: item.name })}
              checked={Boolean(setting.enable_watermark)}
              onCheckedChange={(c) => handleCheckboxChange('enable_watermark', c)}
              disabled={isSaving}
            />
          )}
        </div>
      </div>

      {hasVisibleChildren && isExpanded && (
        <div className="relative">
          <span
            aria-hidden="true"
            className="pointer-events-none absolute top-0 bottom-1.5 border-l border-slate-200/90"
            style={{ left: `${22 + (level * 20)}px` }}
          />
          {item.children.map((child) => (
            <PermissionRow
              key={child.id}
              item={child}
              level={level + 1}
              settings={settings}
              onSettingChange={onSettingChange}
              onBulkSettingChange={onBulkSettingChange}
              expandedFolders={expandedFolders}
              toggleFolder={toggleFolder}
              fullFolderById={fullFolderById}
              isSaving={isSaving}
              isFiltering={isFiltering}
              isAncestorHidden={isEffectivelyHidden}
            />
          ))}
        </div>
      )}
    </>
  );
}

// --- Main Dialog Component ---
export function ManagePermissionsDialog({ isOpen, onOpenChange, link, onSuccess }) {
  const { t } = useTranslation();
  const tRef = useRef(t);
  tRef.current = t;
  const [dataroomTree, setDataroomTree] = useState([]);
  const [flatItems, setFlatItems] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isSaving, setIsSaving] = useState(false);
  const [settings, setSettings] = useState({});
  const [originalSettings, setOriginalSettings] = useState({});
  const [expandedFolders, setExpandedFolders] = useState({});
  const [searchQuery, setSearchQuery] = useState('');

  useEffect(() => {
    if (!isOpen) {
      setIsSaving(false);
      setSearchQuery('');
    }
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen || !link) {
      return undefined;
    }

    let isCancelled = false;
    const fetchContentAndBuildTree = async () => {
      setIsLoading(true);
      try {
        // The getDataroom endpoint returns a mixed `items` list for full content.
        const response = await getDataroom(link.dataroom, { content: 'full' });
        if (isCancelled) return;
        const items = response.data.items || [
          ...(response.data.folders || []).map((f) => ({ ...f, type: 'folder' })),
          ...(response.data.documents || []).map((d) => ({ ...d, type: 'document', name: d.name || d.document_name })),
        ];
        const tree = buildTree(items);
        setFlatItems(items);
        setDataroomTree(tree);

        const settingsMap = link.dataroom_settings.reduce((acc, setting) => {
          const key = setting.dataroom_document || setting.dataroom_folder;
          acc[key] = setting;
          return acc;
        }, {});
        setSettings(settingsMap);
        setOriginalSettings(JSON.parse(JSON.stringify(settingsMap))); // Deep copy

        // Expand non-empty folders by default
        const expandableFolderIds = {};
        const markExpandable = (nodes) => {
          for (const node of nodes) {
            if (node.type === 'folder' && node.children.length > 0) {
              expandableFolderIds[node.id] = true;
              markExpandable(node.children);
            }
          }
        };
        markExpandable(tree);
        setExpandedFolders(expandableFolderIds);
      } catch {
        if (!isCancelled) {
          toast.error(tRef.current('datarooms.loadContentError'));
        }
      } finally {
        if (!isCancelled) {
          setIsLoading(false);
        }
      }
    };

    fetchContentAndBuildTree();
    return () => {
      isCancelled = true;
    };
  }, [isOpen, link]);

  const expandableFolderIds = useMemo(() => {
    const ids = [];
    const walk = (nodes) => {
      for (const node of nodes) {
        if (node.type === 'folder' && node.children.length > 0) {
          ids.push(node.id);
          walk(node.children);
        }
      }
    };
    walk(dataroomTree);
    return ids;
  }, [dataroomTree]);

  const areAllExpanded = useMemo(
    () => expandableFolderIds.length > 0 && expandableFolderIds.every((id) => Boolean(expandedFolders[id])),
    [expandableFolderIds, expandedFolders]
  );

  const handleToggleExpandAll = useCallback(() => {
    const nextExpanded = !areAllExpanded;
    const nextMap = {};
    for (const id of expandableFolderIds) {
      nextMap[id] = nextExpanded;
    }
    setExpandedFolders(nextMap);
  }, [areAllExpanded, expandableFolderIds]);

  const toggleFolder = useCallback((folderId) => {
    setExpandedFolders((prev) => ({ ...prev, [folderId]: !prev[folderId] }));
  }, []);

  const handleSettingChange = (itemKey, key, value) => {
    setSettings((prev) => ({
      ...prev,
      [itemKey]: {
        ...prev[itemKey],
        [key]: value,
      },
    }));
  };

  const handleBulkSettingChange = useCallback((startFolder, key, value) => {
    setSettings((prev) => {
      const nextSettings = { ...prev };
      const applyRecursively = (folder) => {
        if (nextSettings[folder.id]) {
          nextSettings[folder.id] = { ...nextSettings[folder.id], [key]: value };
        }
        for (const child of folder.children) {
          if (child.type === 'folder') {
            applyRecursively(child);
          } else if (nextSettings[child.id]) {
            nextSettings[child.id] = { ...nextSettings[child.id], [key]: value };
          }
        }
      };
      applyRecursively(startFolder);
      return nextSettings;
    });
  }, []);

  const allItemIds = useMemo(
    () => flatItems.map((item) => item.id).filter((id) => Boolean(settings[id])),
    [flatItems, settings]
  );

  const documentItemIds = useMemo(
    () => flatItems.filter((item) => item.type !== 'folder').map((item) => item.id).filter((id) => Boolean(settings[id])),
    [flatItems, settings]
  );

  const allVisibleState = useMemo(
    () => getAggregateCheckState(allItemIds, 'is_visible', settings),
    [allItemIds, settings]
  );
  const allDownloadState = useMemo(
    () => getAggregateCheckState(allItemIds, 'allow_download', settings),
    [allItemIds, settings]
  );
  const allWatermarkState = useMemo(
    () => getAggregateCheckState(documentItemIds, 'enable_watermark', settings),
    [documentItemIds, settings]
  );

  const handleToggleColumn = useCallback((ids, key, checked) => {
    const nextValue = Boolean(checked);
    setSettings((prev) => {
      const next = { ...prev };
      for (const id of ids) {
        if (next[id]) {
          next[id] = { ...next[id], [key]: nextValue };
        }
      }
      return next;
    });
  }, []);

  const fullFolderById = useMemo(() => {
    const map = new Map();
    const walk = (nodes) => {
      for (const node of nodes) {
        if (node.type === 'folder') {
          map.set(node.id, node);
          walk(node.children || []);
        }
      }
    };
    walk(dataroomTree);
    return map;
  }, [dataroomTree]);

  const trimmedQuery = searchQuery.trim();
  const isFiltering = Boolean(trimmedQuery);
  const visibleTree = useMemo(
    () => filterTree(dataroomTree, trimmedQuery),
    [dataroomTree, trimmedQuery]
  );

  const changedCount = useMemo(() => (
    Object.keys(settings).filter(
      (key) => JSON.stringify(settings[key]) !== JSON.stringify(originalSettings[key])
    ).length
  ), [settings, originalSettings]);

  const handleSave = async () => {
    const changes = Object.keys(settings)
      .filter((key) => JSON.stringify(settings[key]) !== JSON.stringify(originalSettings[key]))
      .map((key) => {
        const { id, is_visible, allow_download, enable_watermark } = settings[key];
        return { id, is_visible, allow_download, enable_watermark };
      });

    if (changes.length === 0) {
      onOpenChange(false);
      return;
    }

    setIsSaving(true);
    try {
      await updateDataroomLinkSettings(link.id, changes);
      toast.success(t('datarooms.permissionsUpdated'));
      onSuccess();
      onOpenChange(false);
    } catch {
      // Error toast handled by interceptor
    } finally {
      setIsSaving(false);
    }
  };

  const hasContent = !isLoading && dataroomTree.length > 0;

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!isSaving) {
          onOpenChange(open);
        }
      }}
    >
      <DialogContent className="sm:max-w-4xl">
        <TooltipProvider>
          <DialogHeader>
            <DialogTitle>
              {t('datarooms.managePermissionsTitle', { name: link?.name || t('links.untitledLink') })}
            </DialogTitle>
            <DialogDescription>
              {t('datarooms.managePermissionsDescription')}
            </DialogDescription>
          </DialogHeader>

          <div className="space-y-3 py-2">
            {hasContent && (
              <div className="flex items-center justify-between gap-2">
                <div className="relative flex-1 max-w-xs">
                  <Search
                    className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                    aria-hidden="true"
                  />
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    placeholder={t('datarooms.filterPermissionsPlaceholder')}
                    aria-label={t('datarooms.filterPermissionsPlaceholder')}
                    className="h-8 w-full rounded-lg border border-slate-200 bg-white pl-8 pr-8 text-xs text-slate-800 placeholder:text-slate-400 focus:border-slate-400 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-slate-900"
                  />
                  {searchQuery && (
                    <button
                      type="button"
                      onClick={() => setSearchQuery('')}
                      aria-label={t('common.clearSearch')}
                      className="absolute right-1 top-1/2 -translate-y-1/2 inline-flex min-h-6 min-w-6 items-center justify-center rounded text-slate-400 hover:text-slate-700 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-slate-900"
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  )}
                </div>

                {expandableFolderIds.length > 0 && !isFiltering && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={handleToggleExpandAll}
                    className="h-8 gap-1.5 px-2.5 text-xs text-slate-600 hover:text-slate-900"
                  >
                    {areAllExpanded ? (
                      <>
                        <ChevronsDownUp className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{t('datarooms.collapseAll')}</span>
                      </>
                    ) : (
                      <>
                        <ChevronsUpDown className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{t('datarooms.expandAll')}</span>
                      </>
                    )}
                  </Button>
                )}
              </div>
            )}

            <div className="max-h-[52vh] overflow-y-auto rounded-lg border border-slate-200 bg-white">
              <div
                className={`${PERMISSION_GRID_CLASS} sticky top-0 z-10 border-b border-slate-200 bg-slate-50/95 px-3 py-2 text-xs font-medium text-slate-600 backdrop-blur-xs`}
              >
                <span>{t('datarooms.contentColumn')}</span>
                <div className="flex items-center justify-center gap-1.5">
                  {hasContent && !isFiltering && (
                    <Checkbox
                      aria-label={t('datarooms.toggleAllVisible')}
                      checked={allVisibleState}
                      onCheckedChange={(checked) => handleToggleColumn(allItemIds, 'is_visible', checked)}
                      disabled={isSaving}
                    />
                  )}
                  <span>{t('datarooms.visibleColumn')}</span>
                </div>
                <div className="flex items-center justify-center gap-1.5">
                  {hasContent && !isFiltering && (
                    <Checkbox
                      aria-label={t('datarooms.toggleAllDownload')}
                      checked={allDownloadState}
                      onCheckedChange={(checked) => handleToggleColumn(allItemIds, 'allow_download', checked)}
                      disabled={isSaving}
                    />
                  )}
                  <span>{t('datarooms.downloadColumn')}</span>
                </div>
                <div className="flex items-center justify-center gap-1.5">
                  {hasContent && !isFiltering && documentItemIds.length > 0 && (
                    <Checkbox
                      aria-label={t('datarooms.toggleAllWatermark')}
                      checked={allWatermarkState}
                      onCheckedChange={(checked) => handleToggleColumn(documentItemIds, 'enable_watermark', checked)}
                      disabled={isSaving}
                    />
                  )}
                  <span>{t('datarooms.watermarkColumn')}</span>
                </div>
              </div>

              {isLoading ? (
                <div className="flex items-center justify-center p-10">
                  <Loader2 className="h-6 w-6 animate-spin text-slate-400" />
                </div>
              ) : dataroomTree.length === 0 ? (
                <p className="p-8 text-center text-sm text-muted-foreground">
                  {t('datarooms.dataroomEmpty')}
                </p>
              ) : visibleTree.length === 0 ? (
                <p className="p-8 text-center text-sm text-muted-foreground">
                  {t('datarooms.noMatchingPermissionItems')}
                </p>
              ) : (
                <div className="py-1">
                  {visibleTree.map((item) => (
                    <PermissionRow
                      key={item.id}
                      item={item}
                      level={0}
                      settings={settings}
                      onSettingChange={handleSettingChange}
                      onBulkSettingChange={handleBulkSettingChange}
                      expandedFolders={expandedFolders}
                      toggleFolder={toggleFolder}
                      fullFolderById={fullFolderById}
                      isSaving={isSaving}
                      isFiltering={Boolean(trimmedQuery)}
                      isAncestorHidden={false}
                    />
                  ))}
                </div>
              )}
            </div>
          </div>

          <DialogFooter className="items-center sm:justify-between">
            <span className="text-xs text-slate-500">
              {changedCount > 0 ? t('datarooms.pendingChanges', { count: changedCount }) : ''}
            </span>
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  if (!isSaving) {
                    onOpenChange(false);
                  }
                }}
                disabled={isSaving}
              >
                {t('common.cancel')}
              </Button>
              <Button type="button" onClick={handleSave} disabled={isLoading || isSaving}>
                {isSaving ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                    {t('common.saving')}
                  </>
                ) : (
                  t('common.save')
                )}
              </Button>
            </div>
          </DialogFooter>
        </TooltipProvider>
      </DialogContent>
    </Dialog>
  );
}
