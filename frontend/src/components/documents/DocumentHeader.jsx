import { useState, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import { formatDate } from '../../utils/formatters';
import {
  AlertTriangle,
  Archive,
  ExternalLink,
  Eye,
  Loader2,
  Pencil,
  RefreshCw,
  RotateCcw,
  Upload,
} from 'lucide-react';
import { isSafeUrl } from '../../lib/utils';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/DropdownMenu';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '../ui/Tooltip';
import { ChevronDownIcon } from '../icons/ChevronDownIcon';
import { PlusIcon } from '../icons/PlusIcon';

const PAPERLESS_SUPPORTED_TYPES = new Set([
  'pdf',
  'image',
  'document',
  'spreadsheet',
  'markdown',
]);

function isPaperlessSupportedDocument(doc) {
  if (!doc) return false;
  const docType = String(doc.type || '').trim().toLowerCase();
  if (docType) {
    if (PAPERLESS_SUPPORTED_TYPES.has(docType)) return true;
    if (docType === 'video') return false;
  }
  const contentType = String(doc.content_type || '').split(';')[0].trim().toLowerCase();
  if (contentType === 'text/plain') return true;
  const primaryVersion = Array.isArray(doc.versions)
    ? doc.versions.find((v) => v.is_primary) || doc.versions[0] || null
    : null;
  const fileName = String(primaryVersion?.file_name || doc.name || '').trim().toLowerCase();
  if (fileName.endsWith('.txt')) return true;
  if (!docType && fileName.endsWith('.pdf')) return true;
  return false;
}

export function DocumentHeader({
  document,
  onCreateLink,
  onPreview,
  onUploadNewVersion,
  onImportVersionFromCloud,
  onRefreshFromCloud,
  onDownload,
  onVersionHistory,
  onDelete,
  onRenameDocument,
  onUpdateDescription,
  onSendToPaperless,
  onRefreshPaperlessStatus,
  isSyncingPaperless = false,
  paperlessConfigured = false,
  isProcessing,
  cloudProviders = [],
  canManage = true,
}) {
  const { t } = useTranslation();
  const [isEditing, setIsEditing] = useState(false);
  const [editedName, setEditedName] = useState(document.name);
  const [isEditingDescription, setIsEditingDescription] = useState(false);
  const [editedDescription, setEditedDescription] = useState(document.description || '');
  const canArchiveToPaperless =
    canManage && paperlessConfigured && isPaperlessSupportedDocument(document);

  useEffect(() => {
    setEditedName(document.name);
  }, [document.name]);

  useEffect(() => {
    setEditedDescription(document.description || '');
  }, [document.description]);

  const handleStartEdit = () => {
    if (!canManage || isProcessing) return;
    setEditedName(document.name);
    setIsEditing(true);
  };

  const handleSave = () => {
    setIsEditing(false);
    const trimmed = editedName.trim();
    if (!trimmed) {
      setEditedName(document.name);
      return;
    }
    if (trimmed !== document.name) {
      onRenameDocument(trimmed);
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') {
      handleSave();
    } else if (e.key === 'Escape') {
      setIsEditing(false);
      setEditedName(document.name);
    }
  };

  const handleStartEditDescription = () => {
    if (!canManage || isProcessing) return;
    setEditedDescription(document.description || '');
    setIsEditingDescription(true);
  };

  const handleSaveDescription = () => {
    setIsEditingDescription(false);
    const trimmed = editedDescription.trim();
    if (trimmed !== (document.description || '')) {
      if (onUpdateDescription) {
        onUpdateDescription(trimmed);
      }
    }
  };

  const handleDescriptionKeyDown = (e) => {
    if (e.key === 'Enter') {
      handleSaveDescription();
    } else if (e.key === 'Escape') {
      setIsEditingDescription(false);
      setEditedDescription(document.description || '');
    }
  };

  return (
    <TooltipProvider>
      <div className="border-b border-gray-200 pb-5 sm:flex sm:items-center sm:justify-between">
        <div className="flex-1 min-w-0 mr-4">
          {isEditing && canManage ? (
            <input
              type="text"
              className="text-2xl font-bold leading-6 text-gray-900 border-b border-gray-900 focus:outline-none bg-transparent w-full focus:border-b-2 py-0"
              value={editedName}
              onChange={(e) => setEditedName(e.target.value)}
              onBlur={handleSave}
              onKeyDown={handleKeyDown}
              autoFocus
            />
          ) : (
            <div className="flex items-center gap-2 group max-w-full">
              <h1 
                className={`text-2xl font-bold leading-6 text-gray-900 truncate rounded px-1 -mx-1 ${canManage ? 'cursor-pointer hover:bg-gray-100/50' : ''}`}
                onClick={canManage ? handleStartEdit : undefined}
                title={canManage ? "Click to rename" : undefined}
              >
                {document.name}
              </h1>
              {canManage && (
                <button
                  onClick={handleStartEdit}
                  disabled={isProcessing}
                  className="opacity-0 group-hover:opacity-100 transition-opacity p-1 text-gray-400 hover:text-gray-600 focus:opacity-100 disabled:pointer-events-none"
                  title="Rename Document"
                  aria-label="Rename Document"
                >
                  <Pencil className="h-4 w-4" />
                </button>
              )}
            </div>
          )}
          {isEditingDescription && canManage ? (
            <div className="mt-1">
              <input
                type="text"
                className="text-sm text-gray-700 dark:text-gray-200 border-b border-gray-900 dark:border-gray-100 focus:outline-none bg-transparent w-full max-w-2xl focus:border-b-2 py-0.5"
                placeholder={t('documents.addDescription')}
                value={editedDescription}
                onChange={(e) => setEditedDescription(e.target.value)}
                onBlur={handleSaveDescription}
                onKeyDown={handleDescriptionKeyDown}
                autoFocus
              />
            </div>
          ) : (
            (document.description || canManage) && (
              <div className="mt-1 flex items-center gap-1.5 group max-w-2xl">
                <p
                  className={`text-sm rounded px-1 -mx-1 break-words ${document.description ? 'text-gray-500 dark:text-gray-400' : 'italic text-gray-400 dark:text-gray-500'} ${canManage ? 'cursor-pointer hover:bg-gray-100/50 dark:hover:bg-gray-800/50 hover:text-gray-700 dark:hover:text-gray-300' : ''}`}
                  onClick={canManage ? handleStartEditDescription : undefined}
                  title={canManage ? t('documents.clickToEditDescription') : undefined}
                >
                  {document.description || (canManage ? t('documents.addDescription') : '')}
                </p>
                {canManage && (
                  <button
                    onClick={handleStartEditDescription}
                    disabled={isProcessing}
                    className="opacity-0 group-hover:opacity-100 transition-opacity p-0.5 text-gray-400 hover:text-gray-600 focus:opacity-100 disabled:pointer-events-none shrink-0"
                    title={t('documents.editDescription')}
                    aria-label={t('documents.editDescription')}
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            )
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            {!canManage && (
              <Badge variant="outline" className="border-indigo-500/30 bg-indigo-50 text-indigo-700 dark:bg-indigo-950/40 dark:text-indigo-300">
                {document.created_by_user ? `Owner: ${document.created_by_user.name || document.created_by_user.email}` : t('datarooms.collaboratorRole')}
              </Badge>
            )}
            {document.updated_at && (
              <span className="text-xs text-gray-500 mr-1">
                {t('documents.lastUpdated', { date: formatDate(document.updated_at, 'PP p') })}
              </span>
            )}
            {document.uploader_info && (
              <Badge variant="secondary">
                {t('documents.uploadedBy', { name: document.uploader_info.name, email: document.uploader_info.email })}
              </Badge>
            )}
            {document.cloud_import && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>
                    <Badge className="bg-sky-50 text-sky-700 border-sky-200 dark:bg-sky-900/20 dark:text-sky-400 dark:border-sky-850 cursor-help">
                      ☁️ Imported from {document.cloud_import.provider_display}
                    </Badge>
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  <div className="space-y-1.5 p-1 text-xs">
                    <div className="font-semibold border-b border-gray-700/50 pb-1 mb-1">
                      Cloud Import Details
                    </div>
                    <div>
                      <span className="text-gray-400">Provider:</span> {document.cloud_import.provider_display}
                    </div>
                    <div>
                      <span className="text-gray-400">Source Path:</span> <code className="bg-gray-800 dark:bg-gray-750 px-1 rounded break-all">{document.cloud_import.file_id || 'N/A'}</code>
                    </div>
                    {document.cloud_import.etag_or_rev && (
                      <div>
                        <span className="text-gray-400">Revision:</span> <code className="bg-gray-800 dark:bg-gray-750 px-1 rounded break-all">{document.cloud_import.etag_or_rev}</code>
                      </div>
                    )}
                  </div>
                </TooltipContent>
              </Tooltip>
            )}
            {canManage && document.paperless_archive && (() => {
              const archive = document.paperless_archive;
              if (['queued', 'uploading', 'processing'].includes(archive.status)) {
                const statusLabel =
                  archive.status === 'processing'
                    ? t('paperless.statusProcessing')
                    : t('paperless.statusArchiving');
                return (
                  <span className="inline-flex items-center gap-1">
                    <Badge variant="secondary" className="gap-1">
                      <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
                      {statusLabel}
                    </Badge>
                    {onRefreshPaperlessStatus && (
                      <button
                        type="button"
                        onClick={onRefreshPaperlessStatus}
                        disabled={isSyncingPaperless}
                        className="inline-flex items-center rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground disabled:opacity-50"
                        aria-label={t('paperless.refreshStatus')}
                        title={t('paperless.refreshStatus')}
                      >
                        <RefreshCw
                          className={`h-3.5 w-3.5 ${isSyncingPaperless ? 'animate-spin' : ''}`}
                          aria-hidden="true"
                        />
                      </button>
                    )}
                  </span>
                );
              }
              if (archive.status === 'archived') {
                const safeDocUrl =
                  archive.paperless_document_url && isSafeUrl(archive.paperless_document_url)
                    ? archive.paperless_document_url
                    : null;
                const badgeLabel = archive.paperless_document_id
                  ? t('paperless.statusArchivedWithId', { id: archive.paperless_document_id })
                  : t('paperless.statusArchived');
                if (safeDocUrl) {
                  return (
                    <a
                      href={safeDocUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center rounded-full focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
                      title={t('paperless.openInPaperless')}
                    >
                      <Badge className="gap-1 bg-emerald-100 text-emerald-800 hover:bg-emerald-200 dark:bg-emerald-900/40 dark:text-emerald-200 dark:hover:bg-emerald-900/60">
                        <Archive className="h-3 w-3" aria-hidden="true" />
                        {badgeLabel}
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                      </Badge>
                    </a>
                  );
                }
                return (
                  <Badge className="gap-1 bg-emerald-100 text-emerald-800 hover:bg-emerald-100 dark:bg-emerald-900/40 dark:text-emerald-200">
                    <Archive className="h-3 w-3" aria-hidden="true" />
                    {badgeLabel}
                  </Badge>
                );
              }
              if (archive.status === 'failed') {
                return (
                  <span className="inline-flex items-center gap-1.5">
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <span tabIndex={0} className="inline-flex cursor-help items-center">
                          <Badge variant="destructive" className="gap-1">
                            <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                            {t('paperless.statusFailed')}
                          </Badge>
                        </span>
                      </TooltipTrigger>
                      <TooltipContent className="max-w-xs">
                        <p>{archive.error_message || t('paperless.archiveFailedToast')}</p>
                      </TooltipContent>
                    </Tooltip>
                    {canArchiveToPaperless && onSendToPaperless && (
                      <button
                        type="button"
                        onClick={onSendToPaperless}
                        className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-xs font-medium text-muted-foreground hover:bg-muted hover:text-foreground"
                      >
                        <RotateCcw className="h-3 w-3" aria-hidden="true" />
                        {t('paperless.retryAction')}
                      </button>
                    )}
                  </span>
                );
              }
              return null;
            })()}
          </div>
        </div>
        <div className="mt-3 flex sm:ml-4 sm:mt-0">
          <Tooltip>
            <TooltipTrigger asChild>
              <span>
                <Button
                  variant="outline"
                  size="icon"
                  className="mr-2"
                  onClick={onPreview}
                  disabled={document.download_only || isProcessing}
                  style={document.download_only ? { pointerEvents: 'none' } : {}}
                >
                  <Eye className="h-5 w-5" />
                  <span className="sr-only">{t('viewer.preview')}</span>
                </Button>
              </span>
            </TooltipTrigger>
            <TooltipContent>
              {document.download_only ? (
                <p>{t('documents.previewNotAvailable')}</p>
              ) : (
                <p>{t('viewer.preview')}</p>
              )}
            </TooltipContent>
          </Tooltip>

          {canManage && document.cloud_import && (
            <Tooltip>
              <TooltipTrigger asChild>
                <span>
                  <Button
                    variant="outline"
                    size="icon"
                    className="mr-2"
                    onClick={onRefreshFromCloud}
                    disabled={isProcessing}
                  >
                    <RefreshCw className={`h-5 w-5 ${isProcessing ? 'animate-spin' : ''}`} />
                    <span className="sr-only">{t('documents.refreshFromCloud', { provider: document.cloud_import.provider_display })}</span>
                  </Button>
                </span>
              </TooltipTrigger>
              <TooltipContent>
                <p>{t('documents.refreshFromCloud', { provider: document.cloud_import.provider_display })}</p>
              </TooltipContent>
            </Tooltip>
          )}

          {canManage && (
            <DropdownMenu>
              <Tooltip>
                <TooltipTrigger asChild>
                  <span>
                    <DropdownMenuTrigger asChild disabled={isProcessing}>
                      <Button
                        variant="outline"
                        size="icon"
                        className="mr-2"
                        disabled={isProcessing}
                      >
                        <Upload className="h-5 w-5" />
                        <span className="sr-only">{t('documents.uploadNewVersion')}</span>
                      </Button>
                    </DropdownMenuTrigger>
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  <p>{t('documents.uploadNewVersion')}</p>
                </TooltipContent>
              </Tooltip>
              <DropdownMenuContent>
                <DropdownMenuItem onSelect={onUploadNewVersion}>
                  {t('documents.uploadFromComputer')}
                </DropdownMenuItem>
                {cloudProviders.length > 0 && <div className="my-1 h-px bg-gray-100 dark:bg-gray-800" />}
                {cloudProviders.map((provider) => (
                  <DropdownMenuItem key={provider.name} onSelect={() => onImportVersionFromCloud(provider)}>
                    {t('documents.importFrom', { provider: provider.display_name })} {provider.is_connected ? '' : t('documents.connect')}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          )}

          {canManage && (
            <Button className="mr-2" onClick={onCreateLink} disabled={isProcessing}>
              <PlusIcon className="-ml-1 mr-2 h-5 w-5" />
              {t('documents.getLink')}
            </Button>
          )}

          <DropdownMenu>
            <DropdownMenuTrigger asChild disabled={isProcessing}>
              <Button variant="outline" size="icon" disabled={isProcessing}>
                <ChevronDownIcon className="h-5 w-5" />
                <span className="sr-only">{t('common.actions')}</span>
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={onDownload}>{t('documents.download')}</DropdownMenuItem>
              <DropdownMenuItem onSelect={onVersionHistory}>{t('documents.versions')}</DropdownMenuItem>
              {canArchiveToPaperless &&
                onSendToPaperless &&
                !['queued', 'uploading', 'processing', 'archived'].includes(
                  document.paperless_archive?.status
                ) && (
                  <DropdownMenuItem onSelect={onSendToPaperless}>
                    {document.paperless_archive?.status === 'failed'
                      ? t('paperless.retryAction')
                      : t('paperless.sendAction')}
                  </DropdownMenuItem>
                )}
              {canManage && (
                <DropdownMenuItem
                  onSelect={onDelete}
                  className="text-red-600 hover:!text-red-600 hover:!bg-red-50 focus:!text-red-600 focus:!bg-red-50"
                >
                  {t('common.delete')}
                </DropdownMenuItem>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </TooltipProvider>
  );
}
