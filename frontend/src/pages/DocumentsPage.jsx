import { useState, useRef, useEffect, useCallback, useMemo } from 'react';
import { useParams, useNavigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useUrlSearch } from '../hooks/useUrlSearch';
import { useSortedList } from '../hooks/useSortedList';
import { useItemSelection } from '../hooks/useItemSelection';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import { Star, Cloud, Search, FolderSync, RefreshCw } from 'lucide-react';
import { DocumentsList } from "../components/documents/DocumentsList";
import { useBreadcrumb } from '../components/layout/BreadcrumbProvider';
import { Button } from '../components/ui/Button';
import { Separator } from '../components/ui/Separator';
import { SearchBox } from '../components/SearchBox';
import { toast } from 'sonner';
import { ChevronDownIcon } from '../components/icons/ChevronDownIcon';
import { DocumentPlusIcon } from '../components/icons/DocumentPlusIcon';
import { FolderPlusIcon } from '../components/icons/FolderPlusIcon';
import { uploadDocument, getDocuments, searchFolders, getFolderContents, getRootFolderContents, createFolder, ensureFolderPaths, deleteMultipleDocuments, deleteMultipleFolders, updateDocument, updateFolder, moveItems, getCloudProviders, getCloudConnections, getDropboxConnectUrl, getGoogleDriveConnectUrl, getNextcloudConnectUrl, getDocumentDownloadUrl, copyDocument } from '../services/api';
import { useUser } from '../contexts/UserProvider';
import { useUpload } from '../contexts/UploadProvider';
import { ROOT_FOLDER_NAME } from '../lib/constants';
import { scrollIntoViewAsync } from '../lib/scroll';
import { SelectionActionBar } from '../components/documents/SelectionActionBar';
import { ConfirmationDialog } from '../components/dialogs/ConfirmationDialog';
import { AddFolderDialog } from '../components/dialogs/AddFolderDialog';
import { MoveItemsDialog } from '../components/dialogs/MoveItemsDialog';
import { CloudImportDialog } from '../components/dialogs/CloudImportDialog';
import { AddToDataroomsDialog } from '../components/dialogs/AddToDataroomsDialog';
import { SyncFolderToDataroomsDialog } from '../components/dialogs/SyncFolderToDataroomsDialog';
import { FileRequestSheet } from '../components/filerequests/FileRequestSheet';
import { TooltipProvider } from '../components/ui/Tooltip';

const ALLOWED_SORT_KEYS = ['name', 'owner', 'updated_at', 'file_size', 'view_count'];
const UPLOAD_HIGHLIGHT_DURATION_MS = 4500;

function getFolderSearchLocation(folderItem) {
  if (folderItem?.location) return folderItem.location;
  if (Array.isArray(folderItem?.ancestors) && folderItem.ancestors.length > 0) {
    return folderItem.ancestors.map((a) => a.name).filter(Boolean).join(' / ');
  }
  return '';
}

function getDocumentSearchLocation(docItem) {
  if (docItem?.location) return docItem.location;
  const folder = docItem?.folder;
  if (folder && typeof folder === 'object' && folder.name && folder.name !== '__root__') {
    const ancestorNames = Array.isArray(folder.ancestors)
      ? folder.ancestors.map((a) => a.name).filter(Boolean)
      : [];
    return [...ancestorNames, folder.name].join(' / ');
  }
  return '';
}

function DocumentsPage() {
  const { t } = useTranslation();
  const { folderId } = useParams();
  const { setBreadcrumbData } = useBreadcrumb();
  const {
    addUploads,
    updateUpload,
    locateRequest,
    requestLocateItem,
    clearLocateRequest,
  } = useUpload();
  const [documents, setDocuments] = useState([]);
  const [folders, setFolders] = useState([]);
  const [loadedScope, setLoadedScope] = useState({
    folderId: undefined,
    search: undefined,
    loaded: false,
  });
  const [highlightedKeys, setHighlightedKeys] = useState(() => new Set());
  const [pendingScrollTarget, setPendingScrollTarget] = useState(null);
  const [cloudProviders, setCloudProviders] = useState([]);
  const [cloudConnections, setCloudConnections] = useState([]);
  const [isCloudImportOpen, setIsCloudImportOpen] = useState(false);
  const [activeCloudImport, setActiveCloudImport] = useState(null);
  const [currentFolder, setCurrentFolder] = useState(null);
  const [loading, setLoading] = useState(true);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [isBulkDeleteConfirmOpen, setIsBulkDeleteConfirmOpen] = useState(false);
  const [isAddFolderOpen, setIsAddFolderOpen] = useState(false);
  const [isMoveItemsOpen, setIsMoveItemsOpen] = useState(false);
  const [isFileRequestSheetOpen, setIsFileRequestSheetOpen] = useState(false);
  const [selectedFolderForRequest, setSelectedFolderForRequest] = useState(null);
  const [syncTarget, setSyncTarget] = useState(null);
  const [addToDataroomsTarget, setAddToDataroomsTarget] = useState(null);
  const [showStarredOnly, setShowStarredOnly] = useState(false);

  const folderToSync = useMemo(() => {
    if (!syncTarget) return null;
    if (currentFolder && currentFolder.id === syncTarget.id) {
      return currentFolder;
    }
    return folders.find((f) => f.id === syncTarget.id) || syncTarget;
  }, [syncTarget, folders, currentFolder]);

  const resolvedAddToDataroomsItems = useMemo(() => {
    if (!addToDataroomsTarget) return { folders: [], documents: [] };
    const liveFolderMap = new Map(folders.map((f) => [f.id, f]));
    const liveDocumentMap = new Map(documents.map((d) => [d.id, d]));
    return {
      folders: addToDataroomsTarget.folders.map((f) => liveFolderMap.get(f.id) || f),
      documents: addToDataroomsTarget.documents.map((d) => liveDocumentMap.get(d.id) || d),
    };
  }, [addToDataroomsTarget, folders, documents]);

  const directSyncedDataroomCount = useMemo(() => {
    const refs = currentFolder?.synced_datarooms;
    if (!Array.isArray(refs) || refs.length === 0) return 0;
    const uniqueRoomIds = new Set(refs.map((ref) => ref.dataroom_id).filter(Boolean));
    return uniqueRoomIds.size || refs.length;
  }, [currentFolder]);
  const {
    searchInput: searchQuery,
    setSearchInput: setSearchQuery,
    activeSearch: effectiveSearch,
    isPending: isSearchPending,
    clearSearch,
  } = useUrlSearch('search', 300);
  const { user, refreshUser } = useUser();
  const navigate = useNavigate();
  const fileInputRef = useRef(null);
  const folderInputRef = useRef(null);
  const currentFolderRef = useRef(null);
  currentFolderRef.current = currentFolder;

  const isSearchActive = Boolean(effectiveSearch);

  const combinedItems = useMemo(() => {
    let combined = [
      ...folders.map((f) => ({
        ...f,
        type: "folder",
        location: isSearchActive ? getFolderSearchLocation(f) : f.location,
      })),
      // Preserve original file type for icon rendering while normalizing row type.
      ...documents.map((d) => ({
        ...d,
        type: "document",
        document_type: d.type,
        view_count: d.share_link_view_count ?? 0,
        location: isSearchActive ? getDocumentSearchLocation(d) : d.location,
      })),
    ];

    if (showStarredOnly) {
      combined = combined.filter((item) => item.is_starred);
    }
    return combined;
  }, [folders, documents, showStarredOnly, isSearchActive]);

  const { sortedItems: allItems, sortConfig, handleSort } = useSortedList(
    combinedItems,
    { key: 'name', direction: 'ascending' },
    {
      groupByType: true,
      storageKey: 'coneshare_documents_sort',
      allowedKeys: ALLOWED_SORT_KEYS,
    }
  );
  const { selection, setSelection, setLastSelectedItem, handleItemSelect, handleClearSelection } = useItemSelection(allItems);

  const handleShare = (document) => {
    navigate(`/documents/${document.id}?action=share`);
  };

  const handleDownload = async (document) => {
    const toastId = toast.loading(t('documents.preparingDownloadItem', { name: document.name }));
    try {
      const response = await getDocumentDownloadUrl(document.id);
      window.open(response.data.download_url, '_blank');
      toast.success(t('documents.downloadStarted'), { id: toastId });
    } catch (error) {
      toast.dismiss(toastId);
      // API interceptor will show an error toast.
    }
  };

  const handleRequestFiles = (folder) => {
    setSelectedFolderForRequest(folder);
    setIsFileRequestSheetOpen(true);
  };

  const handleFileRequestSuccess = (newRequest) => {
    if (newRequest?.id) {
      navigate(`/file-requests/${newRequest.id}`);
    }
  };

  const fetchSeqRef = useRef(0);
  const activeFolderIdRef = useRef(folderId);
  activeFolderIdRef.current = folderId;
  const effectiveSearchRef = useRef(effectiveSearch);
  effectiveSearchRef.current = effectiveSearch;
  const showStarredOnlyRef = useRef(showStarredOnly);
  showStarredOnlyRef.current = showStarredOnly;
  const fetchDataRef = useRef(null);
  const highlightTimersRef = useRef(new Map());
  const scrollRequestIdRef = useRef(0);
  const scrollTargetNonceRef = useRef(0);
  const pendingInsertedDocsRef = useRef(new Map());
  const refreshedLocateNoncesRef = useRef(new Set());
  const isMountedRef = useRef(true);

  const clearAllHighlights = useCallback(() => {
    highlightTimersRef.current.forEach((timerId) => window.clearTimeout(timerId));
    highlightTimersRef.current.clear();
    setHighlightedKeys(new Set());
  }, []);

  const highlightItemKeys = useCallback((keys) => {
    if (!Array.isArray(keys) || keys.length === 0) return;

    setHighlightedKeys((prev) => {
      const next = new Set(prev);
      keys.forEach((key) => next.add(key));
      return next;
    });

    keys.forEach((key) => {
      const existingTimer = highlightTimersRef.current.get(key);
      if (existingTimer) {
        window.clearTimeout(existingTimer);
      }
      const timerId = window.setTimeout(() => {
        highlightTimersRef.current.delete(key);
        setHighlightedKeys((prev) => {
          if (!prev.has(key)) return prev;
          const next = new Set(prev);
          next.delete(key);
          return next;
        });
      }, UPLOAD_HIGHLIGHT_DURATION_MS);
      highlightTimersRef.current.set(key, timerId);
    });
  }, []);

  const scheduleScrollAndHighlight = useCallback(({ id, type = 'document', focus = false }) => {
    if (!id) return;
    const nonce = ++scrollTargetNonceRef.current;
    setPendingScrollTarget({
      id: String(id),
      type,
      focus,
      nonce,
    });
  }, []);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      fetchSeqRef.current += 1;
      scrollRequestIdRef.current += 1;
      highlightTimersRef.current.forEach((timerId) => window.clearTimeout(timerId));
      highlightTimersRef.current.clear();
    };
  }, []);

  const fetchData = useCallback(async ({ silent = false } = {}) => {
    if (!isMountedRef.current) return null;
    const seq = ++fetchSeqRef.current;
    const targetFolderId = folderId;
    const trimmedQuery = effectiveSearch;
    if (silent) {
      setIsRefreshing(true);
    } else {
      setLoading(true);
      // Reset state before fetching; preserve currentFolder when searching inside the active subfolder
      if (!targetFolderId || !trimmedQuery) {
        setCurrentFolder(null);
      } else if (!currentFolderRef.current || String(currentFolderRef.current.id) !== String(targetFolderId)) {
        setCurrentFolder(null);
      }
      setDocuments([]);
      setFolders([]);
    }

    try {
      if (trimmedQuery) {
        const params = { search: trimmedQuery };
        if (targetFolderId) {
          params.folder = targetFolderId;
        }
        const needFolderInfo = Boolean(
          targetFolderId &&
          (!currentFolderRef.current || String(currentFolderRef.current.id) !== String(targetFolderId))
        );
        const [response, foldersResponse, folderInfoResponse] = await Promise.all([
          getDocuments(params),
          typeof searchFolders === 'function'
            ? Promise.resolve(searchFolders(params)).catch(() => null)
            : Promise.resolve(null),
          needFolderInfo
            ? Promise.resolve(getFolderContents(targetFolderId)).catch(() => null)
            : Promise.resolve(null),
        ]);

        if (!isMountedRef.current || seq !== fetchSeqRef.current || targetFolderId !== activeFolderIdRef.current) {
          return null; // Discard stale response
        }

        const docs = Array.isArray(response?.data) ? response.data : (response?.data?.results || []);
        const matchedFolders = Array.isArray(foldersResponse?.data)
          ? foldersResponse.data
          : (foldersResponse?.data?.results || []);
        setFolders(matchedFolders);
        setDocuments(docs);
        setLoadedScope({
          folderId: targetFolderId || null,
          search: trimmedQuery || '',
          loaded: true,
        });
        if (!targetFolderId) {
          setBreadcrumbData(null);
        } else if (folderInfoResponse?.data?.current_folder) {
          setCurrentFolder(folderInfoResponse.data.current_folder);
          setBreadcrumbData(folderInfoResponse.data.current_folder);
        } else if (currentFolderRef.current && String(currentFolderRef.current.id) === String(targetFolderId)) {
          setBreadcrumbData(currentFolderRef.current);
        }
        return { folders: matchedFolders, documents: docs };
      } else {
        const response = targetFolderId
          ? await getFolderContents(targetFolderId)
          : await getRootFolderContents();

        if (!isMountedRef.current || seq !== fetchSeqRef.current || targetFolderId !== activeFolderIdRef.current) {
          return null; // Discard stale response
        }

        const { current_folder, sub_folders, documents: fetchedDocuments } = response.data;
        const normalizedFolderId = targetFolderId || null;
        const serverDocIds = new Set(fetchedDocuments.map((d) => String(d.id)));
        const mergedDocuments = [...fetchedDocuments];

        pendingInsertedDocsRef.current.forEach((entry, docId) => {
          if (entry.folderId !== normalizedFolderId) return;
          if (serverDocIds.has(docId)) {
            pendingInsertedDocsRef.current.delete(docId);
          } else if (seq <= entry.insertedAtSeq) {
            mergedDocuments.push(entry.doc);
          } else {
            pendingInsertedDocsRef.current.delete(docId);
          }
        });

        setCurrentFolder(current_folder);
        setFolders(sub_folders);
        setDocuments(mergedDocuments);
        setBreadcrumbData(current_folder);
        setLoadedScope({
          folderId: normalizedFolderId,
          search: '',
          loaded: true,
        });
        return { folders: sub_folders, documents: mergedDocuments };
      }
    } catch (error) {
      if (!isMountedRef.current || seq !== fetchSeqRef.current || targetFolderId !== activeFolderIdRef.current) {
        return null;
      }
      console.error("Failed to fetch data:", error);
      // Mark scope settled so pending locate requests can perform their bounded retry or clear.
      setLoadedScope({
        folderId: targetFolderId || null,
        search: trimmedQuery || '',
        loaded: true,
      });
      // The API interceptor will show a toast for errors.
      return null;
    } finally {
      if (isMountedRef.current && seq === fetchSeqRef.current && targetFolderId === activeFolderIdRef.current) {
        setLoading(false);
        setIsRefreshing(false);
      }
    }
  }, [folderId, effectiveSearch, setBreadcrumbData]);

  fetchDataRef.current = fetchData;

  const handleCopy = useCallback(async (item) => {
    const toastId = toast.loading(t('documents.copyingItem', { name: item.name }));
    try {
      await copyDocument(item.id);
      toast.success(t('documents.copySuccess', { name: item.name }), { id: toastId });
      fetchData({ silent: true }); // Refresh list without flicker
      refreshUser(); // Refresh user quota
    } catch (error) {
      // API interceptor will show an error toast.
      toast.dismiss(toastId);
    }
  }, [fetchData, refreshUser, t]);

  useEffect(() => {
    setSelection({ documents: [], folders: [] });
    setLastSelectedItem(null);
    fetchData();

    return () => {
      setBreadcrumbData(null);
    };
  }, [fetchData, setBreadcrumbData, setSelection, setLastSelectedItem]);

  useEffect(() => {
    setSyncTarget(null);
    clearAllHighlights();
    pendingInsertedDocsRef.current.clear();
  }, [folderId, clearAllHighlights]);

  // Execute pending scroll-and-highlight once the target row is rendered in the DOM
  useEffect(() => {
    if (!pendingScrollTarget || loading) return;

    const targetKey = `${pendingScrollTarget.type}:${pendingScrollTarget.id}`;
    const rowEl = Array.from(document.querySelectorAll('[data-item-key]')).find(
      (el) => el.getAttribute('data-item-key') === targetKey
    );
    if (!rowEl) return;

    const targetSnapshot = pendingScrollTarget;
    setPendingScrollTarget((prev) => (prev?.nonce === targetSnapshot.nonce ? null : prev));

    const scrollId = ++scrollRequestIdRef.current;
    (async () => {
      await scrollIntoViewAsync(rowEl, { block: 'center' });
      if (scrollId !== scrollRequestIdRef.current) return;

      highlightItemKeys([targetKey]);
      if (targetSnapshot.focus) {
        const nameButton = rowEl.querySelector('[data-item-name-button="true"]');
        nameButton?.focus({ preventScroll: true });
      }
    })();
  }, [pendingScrollTarget, allItems, loading, highlightItemKeys]);

  // Handle cross-component locate requests from UploadProgressIndicator or filter toast
  useEffect(() => {
    if (!locateRequest) return;
    if (locateRequest.scope && locateRequest.scope !== 'documents') return;

    const targetFolderId = locateRequest.folderId || null;
    const currentPageFolderId = folderId || null;
    if (targetFolderId !== currentPageFolderId) return;

    if (effectiveSearch) {
      clearSearch();
      return;
    }

    const isScopeLoaded =
      !loading &&
      !isRefreshing &&
      loadedScope.loaded &&
      loadedScope.folderId === currentPageFolderId &&
      loadedScope.search === '';
    if (!isScopeLoaded) return;

    const targetCollection = locateRequest.type === 'folder' ? folders : documents;
    const targetItem = targetCollection.find(
      (item) => String(item.id) === String(locateRequest.id)
    );

    if (!targetItem) {
      if (!refreshedLocateNoncesRef.current.has(locateRequest.nonce)) {
        refreshedLocateNoncesRef.current.add(locateRequest.nonce);
        fetchDataRef.current?.({ silent: true });
        return;
      }
      refreshedLocateNoncesRef.current.delete(locateRequest.nonce);
      clearLocateRequest(locateRequest.nonce);
      return;
    }

    if (showStarredOnly && !targetItem.is_starred) {
      setShowStarredOnly(false);
      return;
    }

    refreshedLocateNoncesRef.current.delete(locateRequest.nonce);
    scheduleScrollAndHighlight({
      id: locateRequest.id,
      type: locateRequest.type,
      focus: true,
    });
    clearLocateRequest(locateRequest.nonce);
  }, [
    locateRequest,
    folderId,
    effectiveSearch,
    clearSearch,
    loading,
    isRefreshing,
    loadedScope,
    folders,
    documents,
    showStarredOnly,
    scheduleScrollAndHighlight,
    clearLocateRequest,
  ]);

  useEffect(() => {
    const fetchProviders = async () => {
      try {
        const [providersRes, connectionsRes] = await Promise.all([
          getCloudProviders(),
          getCloudConnections(),
        ]);
        setCloudProviders(providersRes.data);
        setCloudConnections(connectionsRes.data);
      } catch (error) {
        console.error("Failed to fetch cloud providers or connections:", error);
        // Toast will be shown by interceptor
      }
    };
    fetchProviders();
  }, []);

  const handleCloudProviderClick = async (provider) => {
    if (provider.is_connected) {
      const connection = cloudConnections.find(c => c.provider === provider.name);
      if (connection) {
        setActiveCloudImport({ provider, connection });
        setIsCloudImportOpen(true);
      } else {
        toast.error(`Could not find connection details for ${provider.display_name}. Please try again or reconnect.`);
      }
    } else {
      try {
        let response;
        if (provider.name === 'dropbox') {
          response = await getDropboxConnectUrl();
        } else if (provider.name === 'google_drive') {
          response = await getGoogleDriveConnectUrl();
        } else if (provider.name === 'nextcloud') {
          response = await getNextcloudConnectUrl();
        } else {
          toast.error(`Connecting to ${provider.display_name} is not supported yet.`);
          return;
        }
        // Redirect user to provider for authorization
        window.location.href = response.data.authorization_url;
      } catch (error) {
        console.error(`Failed to get ${provider.display_name} connect URL:`, error);
        // Toast is shown by interceptor
      }
    }
  };


  const handleToggleStar = useCallback(async (id, type) => {
    const isFolder = type === 'folder';
    const items = isFolder ? folders : documents;
    const setItems = isFolder ? setFolders : setDocuments;
    const updateApiCall = isFolder ? updateFolder : updateDocument;

    const originalItem = items.find(item => item.id === id);
    if (!originalItem) {
      console.error("Item to star/unstar not found in state.");
      return;
    }

    const newIsStarred = !originalItem.is_starred;

    // Optimistic UI update
    setItems(prevItems =>
      prevItems.map(item =>
        item.id === id ? { ...item, is_starred: newIsStarred } : item
      )
    );

    // API call
    try {
      await updateApiCall(id, { is_starred: newIsStarred });
    } catch (error) {
      // Revert on failure
      setItems(prevItems =>
        prevItems.map(item =>
          item.id === id ? originalItem : item
        )
      );
      toast.error(`Failed to update star for "${originalItem.name}".`);
    }
  }, [documents, folders]);  


  const handleBulkDelete = async () => {
    const { documents: docIds, folders: folderIds } = selection;
    const results = await Promise.all([
      deleteMultipleDocuments(docIds),
      deleteMultipleFolders(folderIds),
    ]);

    let failedCount = 0;
    results.forEach(settlementArray => {
      const failuresInBatch = settlementArray.filter(r => r.status === 'rejected').length;
      failedCount += failuresInBatch;
    });    

    if (failedCount > 0) {
      toast.error(t('documents.deleteBulkFailed', { count: failedCount }));
    } else {
      toast.success(t('documents.deleteBulkSuccess'));
    }

    setIsBulkDeleteConfirmOpen(false);
    setSelection({ documents: [], folders: [] }); // Clear selection
    fetchData({ silent: true }); // Refresh data without flicker
    refreshUser(); // Refresh user quota
  };

  const handleMoveItems = async (destinationFolderId) => {
    const { documents: docIds, folders: folderIds } = selection;
    try {
      await moveItems({
        documentIds: docIds,
        folderIds,
        destinationFolderId,
      });
      toast.success(t('documents.moveSuccess'));
      fetchData({ silent: true }); // Refresh data without flicker
    } catch (error) {
      console.error("Failed to move items:", error);
      // The API interceptor will show a toast.
    } finally {
      setIsMoveItemsOpen(false);
    }
  };

  const handleFolderSelect = () => {
    folderInputRef.current.click();
  };

  const handleAddFolder = () => {
    setIsAddFolderOpen(true);
  };

  const handleCreateFolder = async (name) => {
    try {
      const response = await createFolder(name, folderId || null);
      toast.success(t('documents.folderCreatedSuccess', { name }));
      await fetchData({ silent: true });
      if (response?.data?.id && !effectiveSearchRef.current && !showStarredOnlyRef.current) {
        scheduleScrollAndHighlight({ id: response.data.id, type: 'folder', focus: false });
      }
    } catch (error) {
      console.error("Failed to create folder:", error);
      // The API interceptor will show a toast.
    } finally {
      setIsAddFolderOpen(false);
    }
  };

  const handleFileSelect = () => {
    fileInputRef.current.click();
  };

  const handleFileUploads = async (files) => {
    if (!files || files.length === 0) return;

    if (!user) {
      toast.error("User information is still loading. Please wait a moment and try again.");
      return;
    }

    if (user.max_files_per_upload > 0 && files.length > user.max_files_per_upload) {
      toast.error(`Uploads are limited to ${user.max_files_per_upload} files at a time.`);
      return;
    }

    const uploadTargetFolderId = folderId || null;

    // Add files to global state tracker
    const fileIdMap = addUploads(files, {
      scope: 'documents',
      folderId: uploadTargetFolderId,
    });

    // Determine base path if inside a folder
    let basePath = '';
    if (currentFolder) {
      basePath = [
        ...currentFolder.ancestors.map((a) => a.name),
        currentFolder.name,
      ].join('/');
    }

    // 1. Determine unique folder paths from files that have them.
    const paths = new Set();
    Array.from(files).forEach((file) => {
      const relativePath = file.webkitRelativePath;
      if (relativePath) {
        const folderPath = relativePath.substring(0, relativePath.lastIndexOf('/'));
        if (folderPath) {
          const normalizedPath = folderPath.replace(/^\/+|\/+$/g, '');
          if (normalizedPath) paths.add(normalizedPath);
        }
      }
    });

    // 2. If there are paths, ensure the folder structures exist first.
    let pathMappings = {};
    if (paths.size > 0) {
      try {
        const response = await ensureFolderPaths(Array.from(paths), basePath || null);
        pathMappings = response.data.path_mappings || {};
      } catch (error) {
        console.error("Failed to create folder structure:", error);
        // Mark all uploads as failed
        fileIdMap.forEach(id => updateUpload(id, { status: 'error', error: 'Folder creation failed' }));
        return;
      }
    }

    const mappedTopLevelDirs = new Set();
    paths.forEach((folderPath) => {
      const topDir = folderPath.split('/')[0];
      if (topDir) {
        mappedTopLevelDirs.add(pathMappings[topDir] || topDir);
      }
    });

    let successfulUploads = 0;
    const uploadedDocIds = new Set();
    let firstUploadedTarget = null;
    let hasScheduledBatchScroll = false;

    // 3. Proceed with concurrent file uploads and insert each completed document immediately.
    const uploadPromises = Array.from(files).map((file) => {
      const id = fileIdMap.get(file);

      let relativePath = file.webkitRelativePath || null;
      const normalizedRelPath = relativePath ? relativePath.replace(/^\/+/, '') : '';
      const fileHasSubfolder = normalizedRelPath.includes('/');

      if (relativePath && Object.keys(pathMappings).length > 0) {
        const pathParts = relativePath.split('/');
        const topLevelDir = pathParts[0];
        const newTopLevelDir = pathMappings[topLevelDir];
        if (newTopLevelDir && newTopLevelDir !== topLevelDir) {
          pathParts[0] = newTopLevelDir;
          relativePath = pathParts.join('/');
        }
      }

      if (relativePath && basePath) {
        relativePath = `${basePath}/${relativePath}`;
      }
      const finalPath = relativePath || (basePath ? `${basePath}/${file.name}` : file.name);

      const onProgress = (progress) => {
        updateUpload(id, { progress });
      };

      return uploadDocument(file, finalPath, onProgress)
        .then((response) => {
          const createdDoc =
            response?.data && typeof response.data === 'object' && response.data.id
              ? response.data
              : null;
          const docFolder = createdDoc?.folder;
          const locateFolderId =
            docFolder && typeof docFolder === 'object'
              ? (docFolder.name === ROOT_FOLDER_NAME ? null : docFolder.id)
              : uploadTargetFolderId;

          updateUpload(id, {
            status: 'complete',
            progress: 100,
            documentId: createdDoc?.id || null,
            documentName: createdDoc?.name || file.name,
            scope: 'documents',
            folderId: locateFolderId,
          });
          successfulUploads++;

          if (createdDoc) {
            uploadedDocIds.add(createdDoc.id);
            if (!firstUploadedTarget) {
              firstUploadedTarget = {
                id: createdDoc.id,
                type: 'document',
                folderId: locateFolderId,
              };
            }
          }

          const isDirectCurrentFolderUpload =
            isMountedRef.current &&
            !fileHasSubfolder &&
            createdDoc &&
            (activeFolderIdRef.current || null) === uploadTargetFolderId &&
            !effectiveSearchRef.current;

          if (isDirectCurrentFolderUpload) {
            pendingInsertedDocsRef.current.set(String(createdDoc.id), {
              doc: createdDoc,
              folderId: uploadTargetFolderId,
              insertedAtSeq: fetchSeqRef.current,
            });
            setDocuments((prev) =>
              prev.some((d) => d.id === createdDoc.id)
                ? prev.map((d) => (d.id === createdDoc.id ? createdDoc : d))
                : [...prev, createdDoc]
            );

            if (!showStarredOnlyRef.current) {
              if (!hasScheduledBatchScroll) {
                hasScheduledBatchScroll = true;
                scheduleScrollAndHighlight({
                  id: createdDoc.id,
                  type: 'document',
                  focus: false,
                });
              } else {
                highlightItemKeys([`document:${createdDoc.id}`]);
              }
            }
          }

          return { id, status: 'fulfilled', value: response };
        })
        .catch((error) => {
          const errorMessage = error?.response?.data?.detail || error?.message || 'Upload failed';
          updateUpload(id, { status: 'error', error: errorMessage });
          console.error(`File upload failed for id ${id}:`, error);
          return { id, status: 'rejected', reason: error };
        });
    });

    await Promise.all(uploadPromises);

    if (successfulUploads > 0) {
      refreshUser(); // Refresh user quota

      if (isMountedRef.current && (activeFolderIdRef.current || null) === uploadTargetFolderId) {
        const synced = await fetchDataRef.current?.({ silent: true });
        if (!isMountedRef.current) return;

        let firstNewFolder = null;
        if (mappedTopLevelDirs.size > 0 && !effectiveSearchRef.current && Array.isArray(synced?.folders)) {
          const matchedNewFolders = synced.folders.filter((f) => mappedTopLevelDirs.has(f.name));
          if (matchedNewFolders.length > 0) {
            firstNewFolder = matchedNewFolders[0];
            if (!showStarredOnlyRef.current) {
              if (!hasScheduledBatchScroll) {
                hasScheduledBatchScroll = true;
                scheduleScrollAndHighlight({
                  id: firstNewFolder.id,
                  type: 'folder',
                  focus: false,
                });
                if (matchedNewFolders.length > 1) {
                  highlightItemKeys(matchedNewFolders.slice(1).map((f) => `folder:${f.id}`));
                }
              } else {
                highlightItemKeys(matchedNewFolders.map((f) => `folder:${f.id}`));
              }
            }
          }
        }

        const isHiddenByStarred = showStarredOnlyRef.current;
        const isHiddenBySearch = Boolean(
          effectiveSearchRef.current &&
          uploadedDocIds.size > 0 &&
          Array.isArray(synced?.documents) &&
          !synced.documents.some((d) => uploadedDocIds.has(d.id))
        );

        if (isHiddenByStarred || isHiddenBySearch) {
          const revealTarget = firstNewFolder
            ? { id: firstNewFolder.id, type: 'folder', folderId: uploadTargetFolderId }
            : firstUploadedTarget;
          toast.success(
            t('uploads.uploadedHiddenByFilter', { count: successfulUploads }),
            {
              action: {
                label: t('uploads.viewInFolder'),
                onClick: () => {
                  if (revealTarget) {
                    requestLocateItem(revealTarget);
                    const dest = revealTarget.folderId
                      ? `/documents/folders/${revealTarget.folderId}`
                      : '/documents';
                    navigate(dest);
                  } else {
                    setShowStarredOnly(false);
                    clearSearch();
                  }
                },
              },
            }
          );
        }
      }
    }
  };

  const onFileChange = async (e) => {
    // The files must be handled before the input is reset.
    await handleFileUploads(e.target.files);
    // Reset the input value to allow re-uploading the same file(s).
    e.target.value = null;
  };

  const onFolderChange = async (e) => {
    // The files must be handled before the input is reset.
    await handleFileUploads(e.target.files);
    // Reset the input value to allow re-uploading the same folder.
    e.target.value = null;
  };


  return (
    <TooltipProvider>
      <div className="sticky top-0 mb-4 rounded-lg bg-white p-4 dark:bg-gray-900 sm:mx-4 sm:pt-8">
        <FileRequestSheet
          isOpen={isFileRequestSheetOpen}
        onOpenChange={setIsFileRequestSheetOpen}
        folder={selectedFolderForRequest}
        onSuccess={handleFileRequestSuccess}
      />
      <ConfirmationDialog
        isOpen={isBulkDeleteConfirmOpen}
        onOpenChange={setIsBulkDeleteConfirmOpen}
        title={t('documents.deleteBulkConfirmTitle')}
        description={t('documents.deleteBulkConfirmMessage')}
        onConfirm={handleBulkDelete}
        confirmText={t('common.delete')}
      />
      <MoveItemsDialog
        isOpen={isMoveItemsOpen}
        onOpenChange={setIsMoveItemsOpen}
        onConfirm={handleMoveItems}
        sourceFolderId={folderId || null}
        selectedFolderIds={selection.folders}
        selectedCount={selection.documents.length + selection.folders.length}
      />
      <CloudImportDialog
        isOpen={isCloudImportOpen}
        onOpenChange={setIsCloudImportOpen}
        provider={activeCloudImport?.provider}
        connection={activeCloudImport?.connection}
        onImportSuccess={() => {
          fetchData({ silent: true });
          refreshUser();
        }}
      />
      <AddFolderDialog
        isOpen={isAddFolderOpen}
        onOpenChange={setIsAddFolderOpen}
        onConfirm={handleCreateFolder}
      />
      <SyncFolderToDataroomsDialog
        isOpen={Boolean(syncTarget)}
        onOpenChange={(open) => !open && setSyncTarget(null)}
        folder={folderToSync}
        onSuccess={() => {
          fetchDataRef.current?.({ silent: true });
          refreshUser();
        }}
      />
      <AddToDataroomsDialog
        isOpen={Boolean(addToDataroomsTarget)}
        onOpenChange={(open) => !open && setAddToDataroomsTarget(null)}
        items={resolvedAddToDataroomsItems}
        onSuccess={({ allSucceeded }) => {
          fetchDataRef.current?.({ silent: true });
          if (allSucceeded && addToDataroomsTarget?.source === 'bulk') {
            handleClearSelection();
          }
        }}
      />
      <section className="mb-4 flex items-center justify-end space-x-2 sm:space-x-0">
        <div className="relative flex items-center gap-x-2">
          <Button
            variant="outline"
            size="icon"
            className="h-10 w-10"
            onClick={handleAddFolder}
            title={t('documents.createFolder')}
          >
            <FolderPlusIcon className="h-5 w-5" />
          </Button>
          <input
            type="file"
            multiple
            ref={fileInputRef}
            onChange={onFileChange}
            className="hidden"
          />
          <input
            type="file"
            ref={folderInputRef}
            onChange={onFolderChange}
            className="hidden"
            webkitdirectory=""
          />
          <DropdownMenu.Root>
            <DropdownMenu.Trigger asChild>
              <Button
                className="group flex items-center justify-center gap-x-1 whitespace-nowrap px-3 text-left sm:gap-x-2"
                title={t('documents.upload')}
              >
                <span className="text-xs sm:text-base">{t('documents.upload')}</span>
                <ChevronDownIcon
                  className="h-4 w-4 shrink-0"
                  aria-hidden="true"
                />
              </Button>
            </DropdownMenu.Trigger>
            <DropdownMenu.Content
              className="z-50 w-48 origin-top-right rounded-md bg-white py-1 shadow-lg ring-1 ring-black ring-opacity-5 focus:outline-none dark:bg-gray-800"
              sideOffset={8}
            >
              <DropdownMenu.Item
                onSelect={handleFileSelect}
                className="flex w-full cursor-pointer items-center gap-x-2 px-4 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none dark:text-gray-200 hover:dark:bg-gray-700 focus:dark:bg-gray-700"
              >
                <DocumentPlusIcon className="h-5 w-5" aria-hidden="true" />
                <span>{t('documents.files')}</span>
              </DropdownMenu.Item>
              <DropdownMenu.Item
                onSelect={handleFolderSelect}
                className="flex w-full cursor-pointer items-center gap-x-2 px-4 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none dark:text-gray-200 hover:dark:bg-gray-700 focus:dark:bg-gray-700"
              >
                <FolderPlusIcon className="h-5 w-5" aria-hidden="true" />
                <span>{t('documents.folder')}</span>
              </DropdownMenu.Item>
              {cloudProviders.length > 0 && <DropdownMenu.Separator className="my-1 h-px bg-gray-200 dark:bg-gray-700" />}
              {cloudProviders.map((provider) => (
                <DropdownMenu.Item
                  key={provider.name}
                  onSelect={() => handleCloudProviderClick(provider)}
                  className="flex w-full cursor-pointer items-center gap-x-2 px-4 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 focus:bg-gray-100 focus:outline-none dark:text-gray-200 hover:dark:bg-gray-700 focus:dark:bg-gray-700"
                >
                  <Cloud className="h-5 w-5" aria-hidden="true" />
                  <span>{provider.display_name}</span>
                </DropdownMenu.Item>
              ))}
            </DropdownMenu.Content>
          </DropdownMenu.Root>
        </div>
      </section>

      <div className="mb-4 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          {selection.documents.length > 0 || selection.folders.length > 0 ? (
            <SelectionActionBar
              selectedDocumentsCount={selection.documents.length}
              selectedFoldersCount={selection.folders.length}
              onClearSelection={handleClearSelection}
              addToDataroomsDisabled={loading || isRefreshing}
              onAddToDatarooms={() => {
                if (loading || isRefreshing) return;
                const selectedFolderSet = new Set(selection.folders);
                const selectedDocumentSet = new Set(selection.documents);
                const selectedFolders = folders.filter((f) => selectedFolderSet.has(f.id));
                const selectedDocuments = documents.filter((d) => selectedDocumentSet.has(d.id));
                if (selectedFolders.length === 0 && selectedDocuments.length === 0) return;
                setAddToDataroomsTarget({
                  folders: selectedFolders,
                  documents: selectedDocuments,
                  source: 'bulk',
                });
              }}
              onDelete={() => setIsBulkDeleteConfirmOpen(true)}
              onMove={() => setIsMoveItemsOpen(true)}
            />
          ) : (
            <div className="flex min-h-[48px] items-center">
              <Button
                variant={showStarredOnly ? "secondary" : "ghost"}
                size="sm"
                onClick={() => setShowStarredOnly(prev => !prev)}
              >
                <Star className="mr-2 h-4 w-4" />
                {t('documents.starred')}
              </Button>
            </div>
          )}
        </div>

        <div className="relative w-full sm:max-w-xs">
          <SearchBox
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onClear={clearSearch}
            loading={loading || isSearchPending}
            inputClassName="h-10"
            placeholder={t('documents.searchPlaceholder')}
          />
        </div>
      </div>

      {currentFolder && directSyncedDataroomCount > 0 && (
        <div
          role="status"
          className="mb-4 flex flex-col gap-2 rounded-lg border border-blue-200 bg-blue-50/80 px-3.5 py-2.5 text-xs text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-100 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5 sm:items-center min-w-0">
            <FolderSync className="h-4 w-4 shrink-0 text-blue-600 dark:text-blue-400 mt-0.5 sm:mt-0" aria-hidden="true" />
            <p className="leading-relaxed">
              {t('documents.syncedBannerDirect', { count: directSyncedDataroomCount })}
            </p>
          </div>
          <div className="flex shrink-0 items-center justify-end">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setSyncTarget(currentFolder)}
              className="h-7 gap-1.5 border-blue-200 bg-white text-xs text-blue-700 hover:bg-blue-100/70 hover:text-blue-800 dark:border-blue-800 dark:bg-blue-950/60 dark:text-blue-200 dark:hover:bg-blue-900/60"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t('documents.syncNow')}</span>
            </Button>
          </div>
        </div>
      )}

      <DocumentsList
        allItems={allItems}
        loading={loading}
        emptyState={
          effectiveSearch ? (
            <div className="flex flex-col items-center justify-center py-16 text-center">
              <Search className="h-10 w-10 text-muted-foreground mb-3" />
              <p className="text-base font-medium text-foreground">
                {t('documents.noSearchResults', { query: effectiveSearch })}
              </p>
              <p className="text-sm text-muted-foreground mt-1">
                {t('documents.noSearchResultsDescription')}
              </p>
            </div>
          ) : null
        }
        onDataRefresh={() => {
          fetchData({ silent: true });
          refreshUser();
        }}
        onFilesDrop={handleFileUploads}
        selectedDocuments={selection.documents}
        selectedFolders={selection.folders}
        highlightedItemKeys={highlightedKeys}
        onItemSelect={handleItemSelect}
        onClearSelection={handleClearSelection}
        onSort={handleSort}
        sortConfig={sortConfig}
        onToggleStar={handleToggleStar}
        onDownload={handleDownload}
        onCopy={handleCopy}
        onShare={handleShare}
        onRequestFiles={handleRequestFiles}
        onAddToDatarooms={(item) =>
          setAddToDataroomsTarget({
            folders: item.type === 'folder' ? [item] : [],
            documents: item.type === 'document' ? [item] : [],
            source: 'row',
          })
        }
        onSyncDatarooms={(folder) => setSyncTarget(folder)}
        viewsTooltip={t('documents.viewsTooltip')}
      />
      </div>
    </TooltipProvider>
  );
}

export default DocumentsPage;
