import { CheckCircle2, ChevronDown, ChevronUp, File, Loader2, LocateFixed, UploadCloud, X, XCircle } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Link, useInRouterContext, useNavigate } from 'react-router-dom';
import { useUpload } from '../../contexts/UploadProvider';
import { formatBytes } from '../../lib/formatters';
import { Button } from '../ui/Button';
import { Progress } from '../ui/Progress';

function CompletedUploadActions({ upload, onLocate }) {
  const { t } = useTranslation();
  const navigate = useNavigate();

  const canLocateDocuments = upload.scope === 'documents' && Boolean(upload.documentId);
  const canLocateDataroom =
    upload.scope === 'dataroom' &&
    Boolean(upload.dataroomId) &&
    Boolean(upload.itemId || upload.documentId);
  const canLocate = canLocateDocuments || canLocateDataroom;

  const handleLocateClick = () => {
    if (canLocateDocuments) {
      onLocate?.({
        id: upload.documentId,
        type: 'document',
        scope: 'documents',
        folderId: upload.folderId ?? null,
      });
      const destination = upload.folderId
        ? `/documents/folders/${upload.folderId}`
        : '/documents';
      navigate(destination);
      return;
    }

    if (canLocateDataroom) {
      onLocate?.({
        id: upload.itemId || upload.documentId,
        type: 'document',
        scope: 'dataroom',
        dataroomId: upload.dataroomId,
        folderId: upload.folderId ?? null,
      });
      const destination = upload.folderId
        ? `/datarooms/${upload.dataroomId}?folder=${encodeURIComponent(upload.folderId)}`
        : `/datarooms/${upload.dataroomId}`;
      navigate(destination);
    }
  };

  return (
    <div className="flex items-center gap-1 flex-shrink-0">
      {canLocate && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="h-7 w-7 text-muted-foreground hover:text-foreground"
          onClick={handleLocateClick}
          aria-label={t('uploads.locateInFolder')}
          title={t('uploads.locateInFolder')}
        >
          <LocateFixed className="h-4 w-4" aria-hidden="true" />
        </Button>
      )}
      <CheckCircle2 className="h-5 w-5 text-green-500" aria-hidden="true" />
    </div>
  );
}

export function UploadProgressIndicator() {
  const { t } = useTranslation();
  const { uploads, clearCompleted, requestLocateItem } = useUpload();
  const inRouter = useInRouterContext();
  const [isExpanded, setIsExpanded] = useState(true);

  const activeUploads = useMemo(() => Object.values(uploads), [uploads]);

  const { totalProgress, errorCount, inProgressCount } = useMemo(() => {
    let totalSize = 0;
    let totalUploaded = 0;
    let completedCount = 0;
    let errorCount = 0;

    activeUploads.forEach((upload) => {
      totalSize += upload.file.size;
      totalUploaded += (upload.file.size * upload.progress) / 100;
      if (upload.status === 'complete') completedCount++;
      if (upload.status === 'error') errorCount++;
    });

    const totalProgress = totalSize > 0 ? (totalUploaded / totalSize) * 100 : 0;
    const inProgressCount = activeUploads.length - completedCount - errorCount;

    return { totalProgress, completedCount, errorCount, inProgressCount };
  }, [activeUploads]);

  if (activeUploads.length === 0) {
    return null;
  }

  const isComplete = inProgressCount === 0;

  const getStatusText = () => {
    if (isComplete) {
      if (errorCount > 0) {
        return t('uploads.failedCount', { count: errorCount });
      }
      return t('uploads.allComplete');
    }
    return t('uploads.uploading', { count: activeUploads.length });
  };

  return (
    <div className="fixed bottom-4 right-4 z-50 w-full max-w-sm rounded-lg border border-gray-200 bg-white shadow-lg dark:border-gray-700 dark:bg-gray-800">
      <div className="flex items-center p-3 border-b border-gray-200 dark:border-gray-700">
        <div className="flex items-center gap-2 flex-1">
            <UploadCloud className="h-5 w-5" />
            <span className="font-semibold text-sm">{getStatusText()}</span>
        </div>
        <div className="flex items-center">
            <Button variant="ghost" size="icon" className="h-6 w-6" onClick={() => setIsExpanded(!isExpanded)} title={isExpanded ? t('uploads.collapse') : t('uploads.expand')}>
              {isExpanded ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}
            </Button>
            {isComplete && (
                <Button variant="ghost" size="icon" className="h-6 w-6" onClick={clearCompleted} title={t('uploads.close')}>
                    <X className="h-4 w-4" />
                </Button>
            )}
        </div>
      </div>

      {isExpanded && (
        <div className="p-3 max-h-60 overflow-y-auto">
          {activeUploads.map((upload) => {
            const displayName = upload.documentName || upload.file.name;
            const canOpenDocument = Boolean(
              inRouter && upload.status === 'complete' && upload.documentId
            );
            const documentHref =
              upload.scope === 'dataroom' && upload.dataroomId
                ? `/documents/${upload.documentId}?from_dataroom=${encodeURIComponent(upload.dataroomId)}&from_folder=${encodeURIComponent(upload.folderId || '')}`
                : `/documents/${upload.documentId}`;

            return (
              <div key={upload.id} className="flex items-center gap-3 mb-2.5 last:mb-0">
                <File className="h-5 w-5 flex-shrink-0 text-gray-500" aria-hidden="true" />
                <div className="flex-1 min-w-0">
                  {canOpenDocument ? (
                    <Link
                      to={documentHref}
                      className="block text-sm font-medium truncate text-foreground hover:text-primary hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-sm"
                      title={t('uploads.openDocument')}
                    >
                      {displayName}
                    </Link>
                  ) : (
                    <div className="text-sm truncate">{displayName}</div>
                  )}
                  <div className="text-xs text-gray-500">{formatBytes(upload.file.size)}</div>
                  {upload.status === 'error' && (
                    <div className="text-xs text-red-500 truncate">{upload.error}</div>
                  )}
                  {upload.status === 'uploading' && (
                    <Progress value={upload.progress} className="h-1 mt-1" />
                  )}
                </div>
                {upload.status === 'uploading' && (
                  <div className="flex-shrink-0">
                    <Loader2 className="h-5 w-5 animate-spin text-gray-500" aria-hidden="true" />
                  </div>
                )}
                {upload.status === 'complete' && (
                  inRouter ? (
                    <CompletedUploadActions upload={upload} onLocate={requestLocateItem} />
                  ) : (
                    <div className="flex-shrink-0">
                      <CheckCircle2 className="h-5 w-5 text-green-500" aria-hidden="true" />
                    </div>
                  )
                )}
                {upload.status === 'error' && (
                  <div className="flex-shrink-0">
                    <XCircle className="h-5 w-5 text-red-500" aria-hidden="true" />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}

      <div className="p-3 border-t border-gray-200 dark:border-gray-700">
        <div className="flex justify-between text-xs mb-1 font-medium">
            <span>{t('uploads.overallProgress')}</span>
            <span>{Math.round(totalProgress)}%</span>
        </div>
        <Progress value={totalProgress} className="h-2" />
      </div>
    </div>
  );
}
