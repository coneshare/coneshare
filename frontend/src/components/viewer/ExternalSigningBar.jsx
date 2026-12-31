import { useEffect, useRef, useState } from 'react';
import axios from 'axios';
import { useTranslation } from 'react-i18next';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Download,
  FileSignature,
  Loader2,
  Upload,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  finalizeExternalSignUpload,
  requestExternalSignUpload,
} from '../../services/api';
import { getLocalizedErrorMessage } from '../../utils/errorTranslator';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';

export function ExternalSigningBar({
  slug,
  downloadUrl,
  documentName,
  externalSigning,
  isPreview = false,
  onSubmissionUpdated,
}) {
  const { t } = useTranslation();
  const fileInputRef = useRef(null);
  const downloadedVersionIdRef = useRef(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);

  useEffect(() => {
    downloadedVersionIdRef.current = null;
  }, [slug]);

  if (!externalSigning?.enabled) {
    return null;
  }

  const currentVersion = externalSigning.current_version;
  const submission = externalSigning.current_submission;
  const isAccepted = submission?.status === 'accepted';
  const isCorrectionRequested = submission?.status === 'correction_requested';
  const isSubmitted = submission?.status === 'submitted';
  const isSubmissionOutdated = Boolean(
    submission?.source_version_number &&
      currentVersion?.version_number &&
      submission.source_version_number !== currentVersion.version_number
  );

  const handleUploadClick = () => {
    if (isUploading || isAccepted) return;
    fileInputRef.current?.click();
  };

  const handleFileChange = async (event) => {
    const file = event.target.files?.[0];
    if (event.target) {
      event.target.value = '';
    }
    if (!file) return;

    if (!file.name.toLowerCase().endsWith('.pdf')) {
      toast.error(t('externalSigning.pdfOnlyError'));
      return;
    }

    if (file.size <= 0) {
      toast.error(t('externalSigning.emptyFileError'));
      return;
    }

    const maxSizeMb = externalSigning.max_upload_file_size_mb;
    if (maxSizeMb > 0 && file.size > maxSizeMb * 1024 * 1024) {
      toast.error(t('errors.fileSizeExceedsLimitMb', { limit: maxSizeMb }));
      return;
    }

    setIsUploading(true);
    setUploadProgress(0);
    try {
      const sourceVersionId = downloadedVersionIdRef.current || currentVersion?.id || null;
      const reqRes = await requestExternalSignUpload(
        slug,
        {
          file_name: file.name,
          file_size: file.size,
          source_version_id: sourceVersionId,
        },
        { skipErrorToast: true }
      );
      const { upload_url, storage_key } = reqRes.data;

      await axios.put(upload_url, file, {
        headers: { 'Content-Type': 'application/pdf' },
        onUploadProgress: (progressEvent) => {
          if (progressEvent.total) {
            const pct = Math.round((progressEvent.loaded * 100) / progressEvent.total);
            setUploadProgress(pct);
          }
        },
      });

      const finRes = await finalizeExternalSignUpload(
        slug,
        {
          storage_key,
          file_name: file.name,
        },
        { skipErrorToast: true }
      );

      toast.success(t('externalSigning.uploadSuccess'));
      onSubmissionUpdated?.(finRes.data);
    } catch (error) {
      toast.error(getLocalizedErrorMessage(error, 'externalSigning.uploadFailed'));
    } finally {
      setIsUploading(false);
      setUploadProgress(0);
    }
  };

  const downloadLabel = isAccepted
    ? isSubmissionOutdated && currentVersion?.version_number
      ? t('externalSigning.downloadLatestPdf', { version: currentVersion.version_number })
      : t('externalSigning.downloadPdf')
    : t('externalSigning.step1Download');

  const uploadLabel = isUploading
    ? t('externalSigning.uploading', { progress: uploadProgress })
    : isCorrectionRequested
      ? t('externalSigning.uploadCorrected')
      : isSubmitted
        ? t('externalSigning.uploadReplacement')
        : t('externalSigning.step2Upload');

  return (
    <div className="border-b border-gray-200 bg-white px-4 py-2.5 shadow-sm dark:border-zinc-800 dark:bg-zinc-900">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <FileSignature className="h-4 w-4 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <span className="text-sm font-semibold text-gray-900 dark:text-gray-100">
            {t('externalSigning.barTitle')}
          </span>
          {currentVersion?.version_number && (
            <Badge variant="secondary" className="text-xs">
              {t('externalSigning.versionBadge', { version: currentVersion.version_number })}
            </Badge>
          )}
          {isSubmitted && (
            <Badge className="bg-blue-100 text-blue-800 hover:bg-blue-100 dark:bg-blue-900/40 dark:text-blue-200">
              <Clock className="mr-1 h-3 w-3" aria-hidden="true" />
              {t('externalSigning.statusSubmitted')}
            </Badge>
          )}
          {isCorrectionRequested && (
            <Badge className="bg-amber-100 text-amber-800 hover:bg-amber-100 dark:bg-amber-900/40 dark:text-amber-200">
              <AlertTriangle className="mr-1 h-3 w-3" aria-hidden="true" />
              {t('externalSigning.statusCorrectionRequested')}
            </Badge>
          )}
          {isAccepted && (
            <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100 dark:bg-emerald-900/40 dark:text-emerald-200">
              <CheckCircle2 className="mr-1 h-3 w-3" aria-hidden="true" />
              {t('externalSigning.statusAccepted')}
            </Badge>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {downloadUrl && (
            <Button variant="outline" size="sm" asChild>
              <a
                href={downloadUrl}
                download={documentName || undefined}
                onClick={() => {
                  if (currentVersion?.id) {
                    downloadedVersionIdRef.current = currentVersion.id;
                  }
                }}
              >
                <Download className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                {downloadLabel}
              </a>
            </Button>
          )}
          {isPreview ? (
            <span className="text-xs text-muted-foreground">
              {t('externalSigning.previewDisabledNote')}
            </span>
          ) : (
            !isAccepted && (
              <>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  onChange={handleFileChange}
                  className="hidden"
                  data-testid="external-sign-file-input"
                />
                <Button
                  type="button"
                  size="sm"
                  onClick={handleUploadClick}
                  disabled={isUploading}
                >
                  {isUploading ? (
                    <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  ) : (
                    <Upload className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                  )}
                  {uploadLabel}
                </Button>
              </>
            )
          )}
        </div>
      </div>

      {isSubmitted && (
        <div className="mx-auto mt-2 max-w-6xl space-y-1.5">
          <div className="text-xs text-muted-foreground">
            {t('externalSigning.statusSubmittedDesc')} ({submission.file_name})
          </div>
          {isSubmissionOutdated && (
            <div
              role="alert"
              className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
            >
              {t('externalSigning.statusSubmittedOutdatedNotice', {
                signedVersion: submission.source_version_number,
                currentVersion: currentVersion.version_number,
              })}
            </div>
          )}
        </div>
      )}

      {isCorrectionRequested && (
        <div
          role="alert"
          className="mx-auto mt-2 max-w-6xl rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
        >
          <span className="font-semibold">{t('externalSigning.senderNoteLabel')} </span>
          <span>{submission.review_note}</span>
        </div>
      )}

      {isAccepted && (
        <div className="mx-auto mt-2 max-w-6xl space-y-1.5">
          <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-900 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200">
            {t('externalSigning.statusAcceptedDesc')} ({submission.file_name})
          </div>
          {isSubmissionOutdated && (
            <div
              role="status"
              className="rounded-md border border-blue-200 bg-blue-50 px-3 py-2 text-xs text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-blue-200"
            >
              {t('externalSigning.statusAcceptedOutdatedNotice', {
                signedVersion: submission.source_version_number,
                currentVersion: currentVersion.version_number,
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
