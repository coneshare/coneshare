import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  AlertTriangle,
  Archive,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  Download,
  ExternalLink,
  Info,
  Loader2,
  RefreshCw,
  RotateCcw,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import { useUser } from '../../contexts/UserProvider';
import {
  acceptExternalSignature,
  deleteExternalSignature,
  getDocumentExternalSignatures,
  getExternalSignatureDownloadUrl,
  getExternalSignaturePaperlessArchive,
  requestExternalSignatureCorrection,
} from '../../services/api';
import { formatBytes } from '../../lib/formatters';
import { isSafeUrl } from '../../lib/utils';
import { formatDate } from '../../utils/formatters';
import { ConfirmationDialog } from '../dialogs/ConfirmationDialog';
import { PaperlessArchiveDialog } from '../dialogs/PaperlessArchiveDialog';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/Dialog';
import { Label } from '../ui/Label';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '../ui/Table';
import { Textarea } from '../ui/Textarea';
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '../ui/Tooltip';

export function ExternalSignaturesSection({
  documentId,
  documentName = '',
  shareLinks = [],
  submissions: controlledSubmissions,
  loading: controlledLoading,
  loadError: controlledLoadError,
  onRefresh,
  onSubmissionsChange,
  alwaysShow = false,
}) {
  const { t } = useTranslation();
  const userContext = useUser();
  const paperlessConfigured = Boolean(userContext?.user?.paperless_configured);
  const isControlled = controlledSubmissions !== undefined;
  const [internalSubmissions, setInternalSubmissions] = useState([]);
  const [internalLoading, setInternalLoading] = useState(!isControlled);
  const [internalLoadError, setInternalLoadError] = useState(false);
  const [downloadingId, setDownloadingId] = useState(null);
  const [acceptingSub, setAcceptingSub] = useState(null);
  const [deletingSub, setDeletingSub] = useState(null);
  const [correctingSub, setCorrectingSub] = useState(null);
  const [archivingSub, setArchivingSub] = useState(null);
  const [syncingArchiveId, setSyncingArchiveId] = useState(null);
  const [correctionNote, setCorrectionNote] = useState('');
  const [correctionError, setCorrectionError] = useState('');
  const [isSubmittingCorrection, setIsSubmittingCorrection] = useState(false);
  const [copiedHashId, setCopiedHashId] = useState(null);
  const copyTimerRef = useRef(null);
  const pollCountRef = useRef(0);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const submissions = isControlled ? controlledSubmissions : internalSubmissions;
  const loading = isControlled ? Boolean(controlledLoading) : internalLoading;
  const loadError = isControlled ? Boolean(controlledLoadError) : internalLoadError;

  const updateSubmissions = useCallback(
    (updater) => {
      if (isControlled) {
        onSubmissionsChange?.(updater);
      } else {
        setInternalSubmissions(updater);
      }
    },
    [isControlled, onSubmissionsChange]
  );

  const hasExternalSigningLink = Array.isArray(shareLinks)
    && shareLinks.some((link) => Boolean(link?.enable_external_signing));

  const fetchSubmissions = useCallback(async () => {
    if (isControlled) {
      await onRefresh?.();
      return;
    }
    if (!documentId) {
      setInternalLoading(false);
      return;
    }
    setInternalLoading(true);
    setInternalLoadError(false);
    try {
      const response = await getDocumentExternalSignatures(documentId);
      setInternalSubmissions(Array.isArray(response?.data) ? response.data : []);
    } catch {
      setInternalSubmissions([]);
      setInternalLoadError(true);
    } finally {
      setInternalLoading(false);
    }
  }, [documentId, isControlled, onRefresh]);

  useEffect(() => {
    if (!isControlled) {
      fetchSubmissions();
    }
  }, [fetchSubmissions, hasExternalSigningLink, isControlled]);

  const inFlightArchiveIds = submissions
    .filter(
      (sub) =>
        sub.status === 'accepted' &&
        ['queued', 'uploading', 'processing'].includes(sub.paperless_archive?.status)
    )
    .map((sub) => `${sub.id}:${sub.paperless_archive?.status}`)
    .join(',');

  useEffect(() => {
    if (!inFlightArchiveIds) {
      pollCountRef.current = 0;
      return;
    }

    let cancelled = false;
    const poll = async () => {
      if (cancelled || pollCountRef.current >= 30) return;
      pollCountRef.current += 1;

      const entries = inFlightArchiveIds.split(',').filter(Boolean);
      for (const entry of entries) {
        const [subId, archiveStatus] = entry.split(':');
        if (!subId) continue;
        try {
          const res = await getExternalSignaturePaperlessArchive(subId, {
            sync: archiveStatus === 'processing',
          });
          if (!cancelled && res?.data) {
            updateSubmissions((prev) =>
              prev.map((item) =>
                item.id === subId ? { ...item, paperless_archive: res.data } : item
              )
            );
          }
        } catch {
          // Ignore transient polling failures
        }
      }
    };

    const timer = setInterval(poll, 4000);
    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [inFlightArchiveIds, updateSubmissions]);

  const handleRefreshArchiveStatus = async (submission) => {
    setSyncingArchiveId(submission.id);
    try {
      const res = await getExternalSignaturePaperlessArchive(submission.id, { sync: true });
      if (res?.data) {
        updateSubmissions((prev) =>
          prev.map((item) =>
            item.id === submission.id ? { ...item, paperless_archive: res.data } : item
          )
        );
      }
    } catch {
      // Handled by global api interceptor
    } finally {
      setSyncingArchiveId(null);
    }
  };

  const handlePaperlessArchived = (submissionId, archiveJob) => {
    if (!archiveJob) return;
    pollCountRef.current = 0;
    updateSubmissions((prev) =>
      prev.map((item) =>
        item.id === submissionId ? { ...item, paperless_archive: archiveJob } : item
      )
    );
  };

  const renderPaperlessControls = (sub) => {
    if (sub.status !== 'accepted') return null;
    const archive = sub.paperless_archive;
    if (!paperlessConfigured && !archive) return null;

    if (!archive) {
      return (
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => setArchivingSub(sub)}
        >
          <Archive className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
          {t('paperless.sendAction')}
        </Button>
      );
    }

    if (['queued', 'uploading', 'processing'].includes(archive.status)) {
      const statusLabel =
        archive.status === 'processing'
          ? t('paperless.statusProcessing')
          : t('paperless.statusArchiving');
      return (
        <div className="inline-flex items-center gap-1">
          <Badge variant="secondary" className="gap-1 whitespace-nowrap">
            <Loader2 className="h-3 w-3 animate-spin" aria-hidden="true" />
            {statusLabel}
          </Badge>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 w-7 p-0 text-muted-foreground hover:text-foreground"
            onClick={() => handleRefreshArchiveStatus(sub)}
            disabled={syncingArchiveId === sub.id}
            aria-label={t('paperless.refreshStatus')}
            title={t('paperless.refreshStatus')}
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${syncingArchiveId === sub.id ? 'animate-spin' : ''}`}
              aria-hidden="true"
            />
          </Button>
        </div>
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
        <div className="inline-flex items-center gap-1">
          <Tooltip>
            <TooltipTrigger asChild>
              <span tabIndex={0} className="inline-flex cursor-help items-center">
                <Badge variant="destructive" className="gap-1 whitespace-nowrap">
                  <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                  {t('paperless.statusFailed')}
                </Badge>
              </span>
            </TooltipTrigger>
            <TooltipContent className="max-w-xs">
              <p>{archive.error_message || t('paperless.archiveFailedToast')}</p>
            </TooltipContent>
          </Tooltip>
          {paperlessConfigured && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setArchivingSub(sub)}
            >
              <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
              {t('paperless.retryAction')}
            </Button>
          )}
        </div>
      );
    }

    return null;
  };

  if (!alwaysShow && !loadError && submissions.length === 0 && !hasExternalSigningLink) {
    return null;
  }

  const handleDownload = async (submission) => {
    setDownloadingId(submission.id);
    try {
      const res = await getExternalSignatureDownloadUrl(submission.id);
      const url = res?.data?.download_url;
      if (url) {
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.rel = 'noopener noreferrer';
        anchor.download = submission.file_name || '';
        document.body.appendChild(anchor);
        anchor.click();
        document.body.removeChild(anchor);
      }
    } catch {
      // Error toast is handled by the global api interceptor
    } finally {
      setDownloadingId(null);
    }
  };

  const handleCopySha256 = async (submission) => {
    if (!submission?.sha256_hash) return;
    try {
      await navigator.clipboard.writeText(submission.sha256_hash);
      setCopiedHashId(submission.id);
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
      copyTimerRef.current = setTimeout(() => {
        setCopiedHashId(null);
      }, 2000);
      toast.success(t('externalSigning.sha256Copied'));
    } catch {
      toast.error(t('externalSigning.copySha256Failed'));
    }
  };

  const handleConfirmAccept = async () => {
    if (!acceptingSub) return;
    try {
      const res = await acceptExternalSignature(acceptingSub.id, {
        expected_sha256: acceptingSub.sha256_hash,
      });
      if (res?.data) {
        updateSubmissions((prev) =>
          prev.map((item) => (item.id === acceptingSub.id ? res.data : item))
        );
      }
      toast.success(t('externalSigning.acceptSuccess'));
      setAcceptingSub(null);
    } catch (error) {
      if (error?.response?.status === 409) {
        setAcceptingSub(null);
        fetchSubmissions();
      }
      // Keep dialog open on transient errors so the user can retry or cancel; error toast is handled by api interceptor
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingSub) return;
    try {
      await deleteExternalSignature(deletingSub.id);
      updateSubmissions((prev) => prev.filter((item) => item.id !== deletingSub.id));
      toast.success(t('externalSigning.deleteSuccess'));
      setDeletingSub(null);
    } catch {
      // Keep dialog open so the user can retry or cancel; error toast is handled by api interceptor
    }
  };

  const handleOpenCorrection = (submission) => {
    setCorrectingSub(submission);
    setCorrectionNote('');
    setCorrectionError('');
  };

  const handleSubmitCorrection = async (e) => {
    e.preventDefault();
    if (!correctingSub) return;
    if (!correctionNote.trim()) {
      setCorrectionError(t('externalSigning.correctionNoteRequired'));
      return;
    }
    setCorrectionError('');
    setIsSubmittingCorrection(true);
    try {
      const res = await requestExternalSignatureCorrection(correctingSub.id, {
        review_note: correctionNote.trim(),
        expected_sha256: correctingSub.sha256_hash,
      });
      if (res?.data) {
        updateSubmissions((prev) =>
          prev.map((item) => (item.id === correctingSub.id ? res.data : item))
        );
      }
      toast.success(t('externalSigning.correctionSuccess'));
      setCorrectingSub(null);
      setCorrectionNote('');
    } catch (error) {
      if (error?.response?.status === 409) {
        setCorrectingSub(null);
        setCorrectionNote('');
        fetchSubmissions();
      }
      // Keep dialog open on transient errors so the user can retry or cancel; error toast is handled by api interceptor
    } finally {
      setIsSubmittingCorrection(false);
    }
  };

  const renderStatusBadge = (statusValue) => {
    if (statusValue === 'accepted') {
      return (
        <Badge className="bg-emerald-100 text-emerald-800 hover:bg-emerald-100 dark:bg-emerald-900/40 dark:text-emerald-200">
          <CheckCircle2 className="mr-1 h-3 w-3" aria-hidden="true" />
          {t('externalSigning.statusAccepted')}
        </Badge>
      );
    }
    if (statusValue === 'correction_requested') {
      return (
        <Badge className="bg-amber-100 text-amber-800 hover:bg-amber-100 dark:bg-amber-900/40 dark:text-amber-200">
          <AlertTriangle className="mr-1 h-3 w-3" aria-hidden="true" />
          {t('externalSigning.statusCorrectionRequested')}
        </Badge>
      );
    }
    return (
      <Badge className="bg-blue-100 text-blue-800 hover:bg-blue-100 dark:bg-blue-900/40 dark:text-blue-200">
        <Clock className="mr-1 h-3 w-3" aria-hidden="true" />
        {t('externalSigning.statusSubmitted')}
      </Badge>
    );
  };

  return (
    <div>
      <div>
        <h2 className="text-xl font-semibold">{t('externalSigning.sectionTitle')}</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          {t('externalSigning.sectionSubtitle')}
        </p>
      </div>

      {loading ? (
        <div className="mt-4 flex items-center justify-center rounded-lg border px-4 py-8">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : loadError ? (
        <div
          role="alert"
          className="mt-4 flex flex-col items-center justify-center gap-3 rounded-lg border px-4 py-8 text-center text-sm"
        >
          <p className="text-destructive">{t('externalSigning.loadError')}</p>
          <Button type="button" variant="outline" size="sm" onClick={fetchSubmissions}>
            {t('externalSigning.retryLoad')}
          </Button>
        </div>
      ) : submissions.length === 0 ? (
        <div className="mt-4 rounded-lg border px-4 py-8 text-center">
          <p className="text-muted-foreground">{t('externalSigning.emptyState')}</p>
        </div>
      ) : (
        <div className="mt-4 overflow-hidden rounded-lg border">
          <TooltipProvider>
          <Table className="min-w-[750px]">
            <TableHeader>
              <TableRow>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colSigner')}</TableHead>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colVersion')}</TableHead>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colLink')}</TableHead>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colFile')}</TableHead>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colStatus')}</TableHead>
                <TableHead className="whitespace-nowrap">{t('externalSigning.colSubmittedAt')}</TableHead>
                <TableHead className="text-right whitespace-nowrap">{t('externalSigning.colActions')}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {submissions.map((sub) => (
                <TableRow key={sub.id}>
                  <TableCell className="font-medium">{sub.signer_email}</TableCell>
                  <TableCell>
                    {sub.is_outdated_version ? (
                      <Tooltip>
                        <TooltipTrigger asChild>
                          <span
                            tabIndex={0}
                            className="inline-flex cursor-help items-center"
                            aria-label={
                              sub.status === 'accepted'
                                ? t('externalSigning.versionMismatchAcceptedTooltip', {
                                    version: sub.source_version_number,
                                  })
                                : t('externalSigning.versionMismatchPendingTooltip', {
                                    version: sub.source_version_number,
                                  })
                            }
                          >
                            {sub.status === 'accepted' ? (
                              <Badge variant="secondary" className="gap-1">
                                {t('externalSigning.versionBadge', { version: sub.source_version_number })}
                                <Info className="h-3 w-3 text-muted-foreground" aria-hidden="true" />
                              </Badge>
                            ) : (
                              <Badge className="gap-1 bg-amber-100 text-amber-800 hover:bg-amber-100 dark:bg-amber-900/40 dark:text-amber-200">
                                {t('externalSigning.versionBadge', { version: sub.source_version_number })}
                                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                              </Badge>
                            )}
                          </span>
                        </TooltipTrigger>
                        <TooltipContent>
                          <p>
                            {sub.status === 'accepted'
                              ? t('externalSigning.versionMismatchAcceptedTooltip', {
                                  version: sub.source_version_number,
                                })
                              : t('externalSigning.versionMismatchPendingTooltip', {
                                  version: sub.source_version_number,
                                })}
                          </p>
                        </TooltipContent>
                      </Tooltip>
                    ) : (
                      <Badge variant="secondary">
                        {t('externalSigning.versionBadge', { version: sub.source_version_number })}
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell className="text-muted-foreground">
                    {sub.share_link_name || (sub.share_link_id ? t('links.untitledLink') : t('externalSigning.deletedLink'))}
                  </TableCell>
                  <TableCell>
                    <div className="max-w-[200px] truncate font-medium" title={sub.file_name}>
                      {sub.file_name}
                    </div>
                    <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                      <span>{formatBytes(sub.file_size)}</span>
                      {sub.sha256_hash && (
                        <>
                          <span aria-hidden="true">·</span>
                          <span
                            className="font-mono"
                            title={`SHA-256: ${sub.sha256_hash}`}
                          >
                            SHA-256: {sub.sha256_hash.slice(0, 8)}…
                          </span>
                          <button
                            type="button"
                            onClick={() => handleCopySha256(sub)}
                            className="inline-flex items-center rounded p-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                            aria-label={t('externalSigning.copySha256')}
                            title={t('externalSigning.copySha256')}
                          >
                            {copiedHashId === sub.id ? (
                              <Check className="h-3 w-3 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
                            ) : (
                              <Copy className="h-3 w-3" aria-hidden="true" />
                            )}
                          </button>
                        </>
                      )}
                    </div>
                  </TableCell>
                  <TableCell>
                    <div className="space-y-1">
                      {renderStatusBadge(sub.status)}
                      {sub.status === 'correction_requested' && sub.review_note && (
                        <p className="max-w-[220px] truncate text-xs text-muted-foreground" title={sub.review_note}>
                          {sub.review_note}
                        </p>
                      )}
                    </div>
                  </TableCell>
                  <TableCell className="text-muted-foreground whitespace-nowrap">
                    {formatDate(sub.submitted_at)}
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center justify-end gap-1.5">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() => handleDownload(sub)}
                        disabled={downloadingId === sub.id}
                      >
                        {downloadingId === sub.id ? (
                          <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                        ) : (
                          <Download className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                        )}
                        {t('externalSigning.downloadSigned')}
                      </Button>
                      {renderPaperlessControls(sub)}
                      {sub.status === 'submitted' && (
                        <>
                          <Button
                            type="button"
                            size="sm"
                            onClick={() => setAcceptingSub(sub)}
                          >
                            <Check className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                            {t('externalSigning.acceptAction')}
                          </Button>
                          {Boolean(sub.share_link_id) && (
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => handleOpenCorrection(sub)}
                            >
                              <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                              {t('externalSigning.requestCorrectionAction')}
                            </Button>
                          )}
                        </>
                      )}
                      {sub.status !== 'accepted' && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          className="px-2 text-muted-foreground hover:text-destructive"
                          onClick={() => setDeletingSub(sub)}
                          aria-label={t('externalSigning.deleteAction')}
                          title={t('externalSigning.deleteAction')}
                        >
                          <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          </TooltipProvider>
        </div>
      )}

      <ConfirmationDialog
        isOpen={Boolean(acceptingSub)}
        onOpenChange={(open) => {
          if (!open) setAcceptingSub(null);
        }}
        onConfirm={handleConfirmAccept}
        title={t('externalSigning.acceptDialogTitle')}
        description={t('externalSigning.acceptDialogDesc', {
          email: acceptingSub?.signer_email || '',
        })}
        confirmText={t('externalSigning.acceptConfirmButton')}
        variant="default"
      />

      <ConfirmationDialog
        isOpen={Boolean(deletingSub)}
        onOpenChange={(open) => {
          if (!open) setDeletingSub(null);
        }}
        onConfirm={handleConfirmDelete}
        title={t('externalSigning.deleteDialogTitle')}
        description={t('externalSigning.deleteDialogDesc', {
          email: deletingSub?.signer_email || '',
        })}
        confirmText={t('externalSigning.deleteConfirmButton')}
        variant="destructive"
      />

      <PaperlessArchiveDialog
        isOpen={Boolean(archivingSub)}
        onOpenChange={(open) => {
          if (!open) setArchivingSub(null);
        }}
        submission={archivingSub}
        documentName={documentName}
        onArchived={handlePaperlessArchived}
      />

      <Dialog
        open={Boolean(correctingSub)}
        onOpenChange={(open) => {
          if (!open && !isSubmittingCorrection) {
            setCorrectingSub(null);
          }
        }}
      >
        <DialogContent className="sm:max-w-[460px]">
          <DialogHeader>
            <DialogTitle>{t('externalSigning.correctionDialogTitle')}</DialogTitle>
            <DialogDescription>
              {t('externalSigning.correctionDialogDesc', {
                email: correctingSub?.signer_email || '',
              })}
            </DialogDescription>
          </DialogHeader>
          <form onSubmit={handleSubmitCorrection} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="correction-note">{t('externalSigning.correctionNoteLabel')}</Label>
              <Textarea
                id="correction-note"
                rows={4}
                value={correctionNote}
                onChange={(e) => {
                  setCorrectionNote(e.target.value);
                  if (e.target.value.trim()) setCorrectionError('');
                }}
                placeholder={t('externalSigning.correctionNotePlaceholder')}
                disabled={isSubmittingCorrection}
              />
              {correctionError && (
                <p role="alert" className="text-xs text-destructive">
                  {correctionError}
                </p>
              )}
            </div>
            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setCorrectingSub(null)}
                disabled={isSubmittingCorrection}
              >
                {t('common.cancel')}
              </Button>
              <Button type="submit" disabled={isSubmittingCorrection}>
                {isSubmittingCorrection && (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden="true" />
                )}
                {t('externalSigning.correctionSubmitButton')}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
