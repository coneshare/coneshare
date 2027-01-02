import { useEffect, useState, useCallback, useRef } from 'react';
import { useParams, useNavigate, useSearchParams, useLocation } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { useUser } from '../contexts/UserProvider';
import { toast } from 'sonner';
import { useBreadcrumb } from '../components/layout/BreadcrumbProvider';
import { Loader2, AlertTriangle, Shield } from 'lucide-react';
import { renameDocument, updateDocumentDescription, getDocumentDetails, getDocumentStatus, getDocumentViews, getDocumentStats, getDocumentExternalSignatures, getDocumentPaperlessArchive, getOwnerQnaThreads, deleteShareLink, uploadNewVersion, getDocumentDownloadUrl, deleteDocument, getDataroom, getDataroomFolderContents, getCloudProviders, getCloudConnections, getDropboxConnectUrl, getGoogleDriveConnectUrl, getNextcloudConnectUrl, refreshCloudDocument, importCloudVersion } from '../services/api';
import { getLocalizedErrorMessage } from '../utils/errorTranslator';
import { DocumentHeader } from '../components/documents/DocumentHeader';
import { LinksTable } from '../components/documents/LinksTable';
import { ExternalSignaturesSection } from '../components/documents/ExternalSignaturesSection';
import { ViewSessionsTable } from '../components/documents/ViewSessionsTable';
import { Stats } from '../components/documents/Stats';
import { Badge } from '../components/ui/Badge';
import { Skeleton } from '../components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/Tabs';
import { LinkSheet } from '../components/links/LinkSheet';
import { DocumentPreviewModal } from '../components/documents/DocumentPreviewModal';
import { ConfirmationDialog } from '../components/dialogs/ConfirmationDialog';
import { OwnerQnAManager } from '../components/qna/OwnerQnAManager';
import { CloudImportDialog } from '../components/dialogs/CloudImportDialog';
import { PaperlessArchiveDialog } from '../components/dialogs/PaperlessArchiveDialog';

function getVaultDataroomIdFromFolder(folder) {
  if (!folder || typeof folder !== 'object') return null;
  const chain = [
    ...(Array.isArray(folder.ancestors) ? folder.ancestors : []),
    ...(folder.name ? [folder] : []),
  ];
  if (chain[0]?.name === '__datarooms__' && chain[1]?.name) {
    return chain[1].name;
  }
  return null;
}

export function DocumentPage() {
  const { t } = useTranslation();
  const { documentId } = useParams();
  const [searchParams, setSearchParams] = useSearchParams();
  const location = useLocation();
  const { setBreadcrumbData } = useBreadcrumb();
  const userContext = useUser();
  const user = userContext?.user;
  const refreshUser = userContext?.refreshUser;
  const navigate = useNavigate();
  const qnaSectionRef = useRef(null);
  const [document, setDocument] = useState(null);
  const [stats, setStats] = useState(null);
  const [viewsData, setViewsData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [viewsLoading, setViewsLoading] = useState(true);
  const [externalSignatures, setExternalSignatures] = useState([]);
  const [externalSignaturesLoading, setExternalSignaturesLoading] = useState(false);
  const [externalSignaturesError, setExternalSignaturesError] = useState(false);
  const [openQnaCount, setOpenQnaCount] = useState(0);
  const [isLinkSheetOpen, setIsLinkSheetOpen] = useState(false);
  const [editingLink, setEditingLink] = useState(null);
  const [isPreviewOpen, setIsPreviewOpen] = useState(false);
  const [currentPage, setCurrentPage] = useState(1);
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false);
  const [linkToDelete, setLinkToDelete] = useState(null);
  const [isDeleteDocDialogOpen, setIsDeleteDocDialogOpen] = useState(false);
  const fileInputRef = useRef(null);
  const externalSignaturesRequestIdRef = useRef(0);
  const [isVersionMismatchDialogOpen, setIsVersionMismatchDialogOpen] = useState(false);
  const [newVersionFile, setNewVersionFile] = useState(null);
  const [cloudProviders, setCloudProviders] = useState([]);
  const [cloudConnections, setCloudConnections] = useState([]);
  const [isCloudImportOpen, setIsCloudImportOpen] = useState(false);
  const [activeCloudImport, setActiveCloudImport] = useState(null);
  const [isPaperlessDialogOpen, setIsPaperlessDialogOpen] = useState(false);
  const [isSyncingPaperless, setIsSyncingPaperless] = useState(false);
  const paperlessPollCountRef = useRef(0);
  const paperlessConfigured = Boolean(user?.paperless_configured);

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
      }
    };
    fetchProviders();
  }, []);

  useEffect(() => {
    const action = searchParams.get('action');
    if (action === 'share') {
      setIsLinkSheetOpen(true);
      // Clean up the URL so the modal doesn't re-open on refresh
      const newSearchParams = new URLSearchParams(searchParams);
      newSearchParams.delete('action');
      setSearchParams(newSearchParams, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const fromDataroomId = searchParams.get('from_dataroom');
  const fromFolderId = searchParams.get('from_folder');
  const isMountedRef = useRef(true);
  const documentFetchSeqRef = useRef(0);

  useEffect(() => {
    isMountedRef.current = true;
    return () => {
      isMountedRef.current = false;
      documentFetchSeqRef.current += 1;
    };
  }, []);

  const fetchDocumentAndStats = useCallback(async (options = {}) => {
    const { showSkeleton = true } = options;
    const requestSeq = ++documentFetchSeqRef.current;
    const isStale = () => !isMountedRef.current || requestSeq !== documentFetchSeqRef.current;
    try {
      if (showSkeleton) {
        setLoading(true);
      }

      let dataroomContextData = null;
      if (fromDataroomId) {
        try {
          const contextPromises = [getDataroom(fromDataroomId)];
          if (fromFolderId) {
            contextPromises.push(getDataroomFolderContents(fromFolderId));
          }
          const [drResponse, drFolderResponseResult] = await Promise.all(contextPromises);
          if (isStale()) return;
          dataroomContextData = {
            dataroom: drResponse.data,
            folder: drFolderResponseResult ? drFolderResponseResult.data : null,
          };
        } catch (contextError) {
          if (isStale()) return;
          console.error("Failed to fetch dataroom context:", contextError);
          // Continue without context if it fails
        }
      }      

      const [docResponse, statsResponse] = await Promise.all([
        getDocumentDetails(documentId),
        getDocumentStats(documentId),
      ]);
      if (isStale()) return;

      if (!dataroomContextData) {
        const vaultDataroomId = getVaultDataroomIdFromFolder(docResponse.data.folder);
        if (vaultDataroomId) {
          try {
            const drResponse = await getDataroom(vaultDataroomId);
            if (isStale()) return;
            dataroomContextData = {
              dataroom: drResponse.data,
              folder: null,
            };
          } catch (contextError) {
            if (isStale()) return;
            console.error("Failed to fetch dataroom vault context:", contextError);
          }
        }
      }

      if (isStale()) return;
      setDocument(docResponse.data);
      setStats(statsResponse.data);
      setBreadcrumbData({
        folder: docResponse.data.folder,
        documentName: docResponse.data.name,
        dataroomContext: dataroomContextData,
      });
    } catch (err) {
      if (isStale()) return;
      // API errors are handled by the global interceptor in api.js
      console.error(err);
    } finally {
      if (!isStale()) {
        setLoading(false);
      }
    }
  }, [documentId, fromDataroomId, fromFolderId, setBreadcrumbData]);

  const isOwner = document?.created_by === user?.id || document?.created_by_user?.id === user?.id;
  const isOrgAdmin = user?.role === 'admin';
  const isCurrentDocument = Boolean(document && String(document.id) === String(documentId));
  const canManage = Boolean(isCurrentDocument && (isOwner || isOrgAdmin));

  const fetchViews = useCallback(async () => {
    if (!canManage) return;
    try {
      setViewsLoading(true);
      const response = await getDocumentViews(documentId, currentPage);
      setViewsData(response.data);
    } catch (err) {
      console.error(err);
    } finally {
      setViewsLoading(false);
    }
  }, [documentId, currentPage, canManage]);

  useEffect(() => {
    fetchDocumentAndStats();
    return () => {
      documentFetchSeqRef.current += 1;
      setBreadcrumbData(null);
    };
  }, [fetchDocumentAndStats, setBreadcrumbData]);

  useEffect(() => {
    externalSignaturesRequestIdRef.current += 1;
    setExternalSignatures([]);
    setExternalSignaturesError(false);
    setExternalSignaturesLoading(false);
  }, [documentId]);

  const fetchExternalSignatures = useCallback(async () => {
    if (!canManage || !documentId) return;
    const requestId = externalSignaturesRequestIdRef.current + 1;
    externalSignaturesRequestIdRef.current = requestId;
    setExternalSignaturesLoading(true);
    setExternalSignaturesError(false);
    try {
      const response = await getDocumentExternalSignatures(documentId);
      if (requestId !== externalSignaturesRequestIdRef.current) return;
      setExternalSignatures(Array.isArray(response?.data) ? response.data : []);
    } catch {
      if (requestId !== externalSignaturesRequestIdRef.current) return;
      setExternalSignatures([]);
      setExternalSignaturesError(true);
    } finally {
      if (requestId === externalSignaturesRequestIdRef.current) {
        setExternalSignaturesLoading(false);
      }
    }
  }, [canManage, documentId]);

  const fetchOpenQnaCount = useCallback(async () => {
    if (!canManage || !documentId) return;
    try {
      const response = await getOwnerQnaThreads({ documentId, status: 'open' });
      setOpenQnaCount(Array.isArray(response?.data) ? response.data.length : 0);
    } catch {
      // Keep previous count silently if background count fetch fails
    }
  }, [canManage, documentId]);

  useEffect(() => {
    if (canManage) {
      fetchViews();
    }
  }, [canManage, fetchViews]);

  const primaryVersionId =
    document?.versions?.find((v) => v.is_primary)?.id ||
    document?.versions?.[0]?.id ||
    null;

  useEffect(() => {
    if (canManage) {
      fetchExternalSignatures();
      fetchOpenQnaCount();
    }
  }, [canManage, primaryVersionId, fetchExternalSignatures, fetchOpenQnaCount]);

  useEffect(() => {
    if (!document) return;
    const isProcessingStatus = document.status === 'processing' || document.status === 'uploading';
    if (!isProcessingStatus) return;

    let isCancelled = false;
    let timerId = null;

    const poll = async () => {
      try {
        const response = await getDocumentStatus(documentId);
        if (isCancelled) return;

        const statusData = response.data;
        setDocument(prev => {
          if (!prev) return null;
          return {
            ...prev,
            status: statusData.status,
            status_message: statusData.status_message
          };
        });

        const stillProcessing = statusData.status === 'processing' || statusData.status === 'uploading';
        if (stillProcessing) {
          timerId = setTimeout(poll, 3000);
        } else {
          // When processing finally finishes, do a full reload of document details and stats
          fetchDocumentAndStats({ showSkeleton: false });
        }
      } catch (err) {
        console.error("Polling document status failed:", err);
        if (!isCancelled) {
          timerId = setTimeout(poll, 3000);
        }
      }
    };

    timerId = setTimeout(poll, 3000);

    return () => {
      isCancelled = true;
      clearTimeout(timerId);
    };
  }, [document?.status, documentId, fetchDocumentAndStats]);

  useEffect(() => {
    if (!loading && location.hash === '#qna') {
      const scrollTimer = setTimeout(() => {
        if (qnaSectionRef.current) {
          qnaSectionRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }, 100);
      return () => clearTimeout(scrollTimer);
    }
  }, [loading, location.hash]);

  const handleCreateLink = () => {
    setEditingLink(null);
    setIsLinkSheetOpen(true);
  };

  const handleEditLink = (link) => {
    setEditingLink(link);
    setIsLinkSheetOpen(true);
  };

  const handleDeleteLink = (link) => {
    setLinkToDelete(link);
    setIsDeleteDialogOpen(true);
  };

  const handleLinkUpdate = useCallback((updatedLink) => {
    if (updatedLink) {
      // Granular update for status toggle
      setDocument(prevDoc => {
        if (!prevDoc) return null;
        const newLinks = prevDoc.share_links.map(link =>
          link.id === updatedLink.id ? updatedLink : link
        );
        return { ...prevDoc, share_links: newLinks };
      });
    } else {
      // Full refresh for create/edit from LinkSheet
      fetchDocumentAndStats({ showSkeleton: false });
      fetchViews();
      fetchExternalSignatures();
    }
  }, [fetchDocumentAndStats, fetchViews, fetchExternalSignatures]);  

  const handleConfirmDelete = async () => {
    if (!linkToDelete) return;

    try {
      await deleteShareLink(linkToDelete.id);
      toast.success(t('links.deleteSuccess', { name: linkToDelete.name || t('links.untitledLink') }));
      setIsDeleteDialogOpen(false);
      setLinkToDelete(null);
      // Refresh data
      fetchDocumentAndStats({ showSkeleton: false });
      fetchViews();
    } catch (error) {
      // Error toast is handled by the API interceptor
    }
  };

  const handlePreview = () => {
    setIsPreviewOpen(true);
  };

  const handleDownload = async () => {
    const toastId = toast.loading(t('documents.preparingDownload'));
    try {
      const response = await getDocumentDownloadUrl(documentId);
      window.open(response.data.download_url, '_blank');
      toast.success(t('documents.downloadStarted'), { id: toastId });
    } catch (error) {
      // The API interceptor will show a more specific error message.
      toast.dismiss(toastId);
    }
  };

  const handleRenameDocument = async (newName) => {
    try {
      await renameDocument(documentId, newName);
      setDocument(prev => ({ ...prev, name: newName }));
      setBreadcrumbData(prev => prev ? { ...prev, documentName: newName } : null);
      toast.success(t('documents.documentRenamedSuccess'));
    } catch (error) {
      console.error("Failed to rename document:", error);
      toast.error(getLocalizedErrorMessage(error, "Failed to rename document."));
    }
  };

  const handleUpdateDescription = async (newDescription) => {
    try {
      await updateDocumentDescription(documentId, newDescription);
      setDocument(prev => ({ ...prev, description: newDescription }));
      toast.success(t('documents.documentDescriptionUpdatedSuccess'));
    } catch (error) {
      console.error("Failed to update document description:", error);
      toast.error(getLocalizedErrorMessage(error, t('documents.failedToUpdateDescription')));
    }
  };

  const handleDelete = () => {
    setIsDeleteDocDialogOpen(true);
  };

  const handleConfirmDeleteDoc = async () => {
    if (!document) return;
    try {
      await deleteDocument(documentId);
      toast.success(`Document "${document.name}" deleted.`);
      setIsDeleteDocDialogOpen(false);
      refreshUser(); // Refresh user quota
      navigate('/documents');
    } catch (error) {
      // The API interceptor will show a more specific error message.
    }
  };

  const performUpload = async (file) => {
    if (!file) return;

    const toastId = toast.loading(`Uploading new version: ${file.name}...`);
    try {
      const response = await uploadNewVersion(documentId, file);
      toast.success('New version uploaded successfully. Processing has started.', { id: toastId });
      refreshUser(); // Refresh user quota
      setDocument(prev => {
        if (!prev) return null;
        return {
          ...prev,
          status: response.data.status,
          status_message: response.data.status_message
        };
      });
      fetchViews();
      fetchExternalSignatures();
    } catch (error) {
      // The API interceptor will show a generic error toast.
      // We can dismiss the loading toast here.
      toast.dismiss(toastId);
    }
  };

  const handleFileSelected = (event) => {
    const file = event.target.files[0];
    if (!file) return;

    // Reset file input so user can select the same file again
    event.target.value = null;

    const getExtension = (filename) => {
      const lastDotIndex = filename.lastIndexOf('.');
      // No extension if '.' is not found, is the first character, or is the last character.
      if (lastDotIndex < 1 || lastDotIndex === filename.length - 1) {
        return '';
      }
      return filename.substring(lastDotIndex + 1).toLowerCase();
    };
    const currentExtension = getExtension(document.name);
    const newExtension = getExtension(file.name);

    if (currentExtension !== newExtension) {
      setNewVersionFile(file);
      setIsVersionMismatchDialogOpen(true);
    } else {
      performUpload(file);
    }
  };  

  const handleConfirmUpload = () => {
    performUpload(newVersionFile);
    setIsVersionMismatchDialogOpen(false);
    setNewVersionFile(null);
  };

  const handleUploadNewVersionClick = () => {
    fileInputRef.current?.click();
  };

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
        window.location.href = response.data.authorization_url;
      } catch (error) {
        console.error(`Failed to get ${provider.display_name} connect URL:`, error);
      }
    }
  };

  const handleImportCloudVersion = async (connectionId, { fileId, fileName, fileSize }) => {
    const toastId = toast.loading(`Importing new version: ${fileName}...`);
    try {
      const response = await importCloudVersion(documentId, { connectionId, fileId, fileName, fileSize });
      toast.success('New cloud version import started successfully. Processing has begun.', { id: toastId });
      refreshUser(); // Refresh user quota
      setDocument(prev => {
        if (!prev) return null;
        return {
          ...prev,
          status: response.data.status,
          status_message: response.data.status_message
        };
      });
    } catch (error) {
      toast.dismiss(toastId);
      throw error;
    }
  };

  const handleRefreshFromCloud = async () => {
    const toastId = toast.loading('Syncing latest version from cloud...');
    try {
      const response = await refreshCloudDocument(documentId);
      toast.success('Sync started. The document is being updated in the background.', { id: toastId });
      refreshUser(); // Refresh user quota
      setDocument(prev => {
        if (!prev) return null;
        return {
          ...prev,
          status: response.data.status,
          status_message: response.data.status_message
        };
      });
    } catch (error) {
      toast.dismiss(toastId);
    }
  };

  const docPaperlessStatus = document?.paperless_archive?.status;
  const docPaperlessJobId = document?.paperless_archive?.id;

  useEffect(() => {
    paperlessPollCountRef.current = 0;
  }, [documentId, docPaperlessJobId]);

  useEffect(() => {
    if (!documentId || !['queued', 'uploading', 'processing'].includes(docPaperlessStatus)) {
      paperlessPollCountRef.current = 0;
      return;
    }

    let cancelled = false;
    const poll = async () => {
      if (cancelled || paperlessPollCountRef.current >= 30) return;
      paperlessPollCountRef.current += 1;
      try {
        const res = await getDocumentPaperlessArchive(documentId, {
          sync: docPaperlessStatus === 'processing',
        });
        if (!cancelled && res?.data) {
          setDocument((prev) => (prev ? { ...prev, paperless_archive: res.data } : prev));
        }
      } catch {
        // Ignore transient polling failures
      }
    };

    const timer = setInterval(poll, 4000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [documentId, docPaperlessStatus]);

  const handleRefreshDocumentPaperlessStatus = async () => {
    if (!documentId) return;
    setIsSyncingPaperless(true);
    try {
      const res = await getDocumentPaperlessArchive(documentId, { sync: true });
      if (res?.data) {
        setDocument((prev) => (prev ? { ...prev, paperless_archive: res.data } : prev));
      }
    } catch {
      // Handled by global api interceptor
    } finally {
      setIsSyncingPaperless(false);
    }
  };

  const handleDocumentPaperlessArchived = (_docId, archiveJob) => {
    if (!archiveJob) return;
    paperlessPollCountRef.current = 0;
    setDocument((prev) => (prev ? { ...prev, paperless_archive: archiveJob } : prev));
  };

  if (loading) {
    return (
      <div className="space-y-6 p-6">
        <Skeleton className="h-8 w-1/4" />
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-3">
          <div className="lg:col-span-2 space-y-8">
            <Skeleton className="h-48 w-full" />
            <Skeleton className="h-48 w-full" />
          </div>
          <div>
            <Skeleton className="h-24 w-full" />
          </div>
        </div>
      </div>
    );
  }

  if (!document) {
    return (
      <div className="flex h-full items-center justify-center">
        <p>Document not found.</p>
      </div>
    );
  }

  const isProcessing = document.status === 'processing' || document.status === 'uploading';
  const isError = document.status === 'error';

  const requestedTab = searchParams.get('tab');
  const hasExternalSigningLink = Boolean(
    Array.isArray(document?.share_links) &&
      document.share_links.some((link) => Boolean(link?.enable_external_signing))
  );
  const showSignaturesTab =
    hasExternalSigningLink ||
    externalSignatures.length > 0 ||
    externalSignaturesError ||
    requestedTab === 'signatures';
  const pendingSignaturesCount = externalSignatures.filter(
    (sub) => sub.status === 'submitted'
  ).length;
  const activeTab =
    requestedTab === 'qna'
      ? 'qna'
      : requestedTab === 'signatures' && showSignaturesTab
        ? 'signatures'
        : !requestedTab && location.hash === '#qna'
          ? 'qna'
          : 'overview';

  const handleTabChange = (nextTab) => {
    const nextParams = new URLSearchParams(searchParams);
    if (nextTab === 'overview') {
      nextParams.delete('tab');
    } else {
      nextParams.set('tab', nextTab);
    }
    const nextSearch = nextParams.toString();
    navigate(
      {
        pathname: location.pathname,
        search: nextSearch ? `?${nextSearch}` : '',
        hash: '',
      },
      { replace: true }
    );
  };

  return (
    <div className="container mx-auto p-4 sm:p-6">
      {(isProcessing || isError) && (
        <div className={`mb-6 rounded-md p-4 ${isError ? 'bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400' : 'bg-blue-50 text-blue-700 dark:bg-blue-900/20 dark:text-blue-400'}`}>
          <div className="flex">
            <div className="flex-shrink-0">
              {isProcessing ? (
                <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
              ) : (
                <AlertTriangle className="h-5 w-5" aria-hidden="true" />
              )}
            </div>
            <div className="ml-3">
              <p className="text-sm font-medium">
                {document.status_message || (isProcessing ? 'Your document is being processed. This may take a few moments.' : 'An error occurred while processing this document.')}
              </p>
            </div>
          </div>
        </div>
      )}
      <input
        type="file"
        ref={fileInputRef}
        onChange={handleFileSelected}
        style={{ display: 'none' }}
      />
      <DocumentHeader
        document={document}
        onCreateLink={handleCreateLink}
        onPreview={handlePreview}
        onUploadNewVersion={handleUploadNewVersionClick}
        onImportVersionFromCloud={handleCloudProviderClick}
        onRefreshFromCloud={handleRefreshFromCloud}
        onDownload={handleDownload}
        onVersionHistory={() => navigate(`/documents/${documentId}/versions`)}
        onDelete={handleDelete}
        onRenameDocument={handleRenameDocument}
        onUpdateDescription={handleUpdateDescription}
        onSendToPaperless={() => setIsPaperlessDialogOpen(true)}
        onRefreshPaperlessStatus={handleRefreshDocumentPaperlessStatus}
        isSyncingPaperless={isSyncingPaperless}
        paperlessConfigured={paperlessConfigured}
        isProcessing={isProcessing}
        cloudProviders={cloudProviders}
        canManage={canManage}
      />
      <div className="mt-8 space-y-8">
        <Stats stats={stats} />
        {canManage ? (
          <Tabs value={activeTab} onValueChange={handleTabChange}>
            <TabsList>
              <TabsTrigger value="overview">{t('documents.tabOverview')}</TabsTrigger>
              <TabsTrigger value="qna" className="gap-1.5">
                <span>{t('documents.tabQna')}</span>
                {openQnaCount > 0 && (
                  <Badge className="bg-blue-100 px-1.5 py-0 text-[11px] font-medium text-blue-800 hover:bg-blue-100 dark:bg-blue-900/40 dark:text-blue-200">
                    {openQnaCount}
                  </Badge>
                )}
              </TabsTrigger>
              {showSignaturesTab && (
                <TabsTrigger value="signatures" className="gap-1.5">
                  <span>{t('externalSigning.sectionTitle')}</span>
                  {pendingSignaturesCount > 0 ? (
                    <Badge className="bg-blue-100 px-1.5 py-0 text-[11px] font-medium text-blue-800 hover:bg-blue-100 dark:bg-blue-900/40 dark:text-blue-200">
                      {pendingSignaturesCount}
                    </Badge>
                  ) : externalSignatures.length > 0 ? (
                    <Badge variant="secondary" className="px-1.5 py-0 text-[11px] font-normal">
                      {externalSignatures.length}
                    </Badge>
                  ) : null}
                </TabsTrigger>
              )}
            </TabsList>
            <TabsContent value="overview" className="mt-6 space-y-8">
              <LinksTable
                links={document.share_links}
                onEditLink={handleEditLink}
                onDeleteLink={handleDeleteLink}
                onLinkUpdate={handleLinkUpdate}
                contextType="document"
              />
              <ViewSessionsTable
                views={viewsData?.results || []}
                totalCount={viewsData?.count || 0}
                loading={viewsLoading}
                currentPage={currentPage}
                onPageChange={setCurrentPage}
                pageSize={10}
              />
            </TabsContent>
            <TabsContent value="qna" className="mt-6">
              <div id="qna" ref={qnaSectionRef} tabIndex={-1} className="outline-none scroll-mt-6">
                <OwnerQnAManager
                  documentId={documentId}
                  shareLinks={document.share_links || []}
                  onOpenCountChange={setOpenQnaCount}
                />
              </div>
            </TabsContent>
            {showSignaturesTab && (
              <TabsContent value="signatures" className="mt-6">
                <ExternalSignaturesSection
                  documentId={documentId}
                  documentName={document?.name || ''}
                  shareLinks={document.share_links || []}
                  submissions={externalSignatures}
                  loading={externalSignaturesLoading}
                  loadError={externalSignaturesError}
                  onRefresh={fetchExternalSignatures}
                  onSubmissionsChange={setExternalSignatures}
                  alwaysShow
                />
              </TabsContent>
            )}
          </Tabs>
        ) : (
          <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-6 dark:border-blue-900/50 dark:bg-blue-950/20">
            <div className="flex items-start gap-4">
              <div className="rounded-full bg-blue-100 p-2.5 text-blue-600 dark:bg-blue-900/50 dark:text-blue-400">
                <Shield className="h-5 w-5" />
              </div>
              <div className="space-y-1">
                <h3 className="text-sm font-semibold text-blue-900 dark:text-blue-200">
                  {t('documents.collaboratorAccessNoticeTitle', { defaultValue: 'Dataroom Shared Document' })}
                </h3>
                <p className="text-sm text-blue-700 dark:text-blue-300">
                  {t('documents.collaboratorAccessNoticeDesc', {
                    defaultValue: 'You have view-only collaborator access to this document via a shared Dataroom. Direct share links, visitor tracking logs, and link security settings are managed exclusively by the document owner or organization administrators.',
                  })}
                </p>
              </div>
            </div>
          </div>
        )}
      </div>
      <LinkSheet
        isOpen={isLinkSheetOpen}
        onOpenChange={setIsLinkSheetOpen}
        document={document}
        currentLink={editingLink}
        onSuccess={handleLinkUpdate}
      />
      <DocumentPreviewModal
        isOpen={isPreviewOpen}
        onOpenChange={setIsPreviewOpen}
        documentId={documentId}
        versionId={null}
      />
      <ConfirmationDialog
        isOpen={isDeleteDialogOpen}
        onOpenChange={setIsDeleteDialogOpen}
        onConfirm={handleConfirmDelete}
        title={t('links.deleteLinkTitle')}
        description={t('links.deleteLinkConfirm', {
          name: linkToDelete?.name || t('links.untitledLink'),
        })}
        confirmText={t('common.delete')}
      />
      <ConfirmationDialog
        isOpen={isDeleteDocDialogOpen}
        onOpenChange={setIsDeleteDocDialogOpen}
        onConfirm={handleConfirmDeleteDoc}
        title="Move Document to Trash"
        description={`Are you sure you want to move "${document?.name}" to trash? You can restore it anytime from Trash.`}
        confirmText="Move to Trash"
      />
      <ConfirmationDialog
        isOpen={isVersionMismatchDialogOpen}
        onOpenChange={setIsVersionMismatchDialogOpen}
        onConfirm={handleConfirmUpload}
        title="File Type Mismatch"
        description={`The file you selected has a different type than the original document. Are you sure you want to replace it with "${newVersionFile?.name}"?`}
        confirmText="Upload"
      />
      <CloudImportDialog
        isOpen={isCloudImportOpen}
        onOpenChange={setIsCloudImportOpen}
        provider={activeCloudImport?.provider}
        connection={activeCloudImport?.connection}
        onImportSuccess={() => {}}
        onImport={handleImportCloudVersion}
      />
      <PaperlessArchiveDialog
        isOpen={isPaperlessDialogOpen}
        onOpenChange={setIsPaperlessDialogOpen}
        document={document}
        onArchived={handleDocumentPaperlessArchived}
      />
    </div>
  );
}
