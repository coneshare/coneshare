import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Clock,
  Download,
  FileSignature,
  Loader2,
  RotateCcw,
} from 'lucide-react';
import { toast } from 'sonner';
import {
  acceptExternalSignature,
  getDocumentExternalSignatures,
  getExternalSignatureDownloadUrl,
  requestExternalSignatureCorrection,
} from '../../services/api';
import { formatBytes } from '../../lib/formatters';
import { formatDate } from '../../utils/formatters';
import { ConfirmationDialog } from '../dialogs/ConfirmationDialog';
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
import { Textarea } from '../ui/Textarea';

export function ExternalSignaturesSection({ documentId, shareLinks = [] }) {
  const { t } = useTranslation();
  const [submissions, setSubmissions] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [downloadingId, setDownloadingId] = useState(null);
  const [acceptingSub, setAcceptingSub] = useState(null);
  const [correctingSub, setCorrectingSub] = useState(null);
  const [correctionNote, setCorrectionNote] = useState('');
  const [correctionError, setCorrectionError] = useState('');
  const [isSubmittingCorrection, setIsSubmittingCorrection] = useState(false);

  const hasExternalSigningLink = Array.isArray(shareLinks)
    && shareLinks.some((link) => Boolean(link?.enable_external_signing));

  const fetchSubmissions = useCallback(async () => {
    if (!documentId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    setLoadError(false);
    try {
      const response = await getDocumentExternalSignatures(documentId);
      setSubmissions(Array.isArray(response?.data) ? response.data : []);
    } catch {
      setSubmissions([]);
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  }, [documentId]);

  useEffect(() => {
    fetchSubmissions();
  }, [fetchSubmissions, hasExternalSigningLink]);

  if (!loading && !loadError && submissions.length === 0 && !hasExternalSigningLink) {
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

  const handleConfirmAccept = async () => {
    if (!acceptingSub) return;
    try {
      const res = await acceptExternalSignature(acceptingSub.id);
      if (res?.data) {
        setSubmissions((prev) =>
          prev.map((item) => (item.id === acceptingSub.id ? res.data : item))
        );
      }
      toast.success(t('externalSigning.acceptSuccess'));
      setAcceptingSub(null);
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
      });
      if (res?.data) {
        setSubmissions((prev) =>
          prev.map((item) => (item.id === correctingSub.id ? res.data : item))
        );
      }
      toast.success(t('externalSigning.correctionSuccess'));
      setCorrectingSub(null);
      setCorrectionNote('');
    } catch {
      // Keep dialog open so the user can retry or cancel; error toast is handled by api interceptor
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
    <section className="rounded-lg border bg-card text-card-foreground shadow-sm">
      <div className="border-b px-6 py-4">
        <div className="flex items-center gap-2">
          <FileSignature className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <h2 className="text-lg font-semibold">{t('externalSigning.sectionTitle')}</h2>
        </div>
        <p className="mt-1 text-sm text-muted-foreground">
          {t('externalSigning.sectionSubtitle')}
        </p>
      </div>

      {loading ? (
        <div className="flex items-center justify-center p-8">
          <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />
        </div>
      ) : loadError ? (
        <div role="alert" className="flex flex-col items-center justify-center gap-3 p-6 text-center text-sm">
          <p className="text-destructive">{t('externalSigning.loadError')}</p>
          <Button type="button" variant="outline" size="sm" onClick={fetchSubmissions}>
            {t('externalSigning.retryLoad')}
          </Button>
        </div>
      ) : submissions.length === 0 ? (
        <div className="p-6 text-center text-sm text-muted-foreground">
          {t('externalSigning.emptyState')}
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-muted/40 text-xs uppercase text-muted-foreground">
              <tr>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colSigner')}</th>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colVersion')}</th>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colLink')}</th>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colFile')}</th>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colStatus')}</th>
                <th className="px-4 py-3 font-medium">{t('externalSigning.colSubmittedAt')}</th>
                <th className="px-4 py-3 text-right font-medium">{t('externalSigning.colActions')}</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {submissions.map((sub) => (
                <tr key={sub.id} className="hover:bg-muted/20">
                  <td className="px-4 py-3 font-medium">{sub.signer_email}</td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-1.5">
                      <Badge variant="secondary">
                        {t('externalSigning.versionBadge', { version: sub.source_version_number })}
                      </Badge>
                      {sub.is_outdated_version && (
                        <Badge className="bg-amber-100 text-amber-800 hover:bg-amber-100 dark:bg-amber-900/40 dark:text-amber-200">
                          {t('externalSigning.outdatedBadge')}
                        </Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-muted-foreground">
                    {sub.share_link_name || t('externalSigning.deletedLink')}
                  </td>
                  <td className="px-4 py-3">
                    <div className="max-w-[200px] truncate font-medium" title={sub.file_name}>
                      {sub.file_name}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      {formatBytes(sub.file_size)}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <div className="space-y-1">
                      {renderStatusBadge(sub.status)}
                      {sub.status === 'correction_requested' && sub.review_note && (
                        <p className="max-w-[220px] truncate text-xs text-muted-foreground" title={sub.review_note}>
                          {sub.review_note}
                        </p>
                      )}
                    </div>
                  </td>
                  <td className="px-4 py-3 text-muted-foreground whitespace-nowrap">
                    {formatDate(sub.submitted_at)}
                  </td>
                  <td className="px-4 py-3">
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
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => handleOpenCorrection(sub)}
                          >
                            <RotateCcw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                            {t('externalSigning.requestCorrectionAction')}
                          </Button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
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
    </section>
  );
}
