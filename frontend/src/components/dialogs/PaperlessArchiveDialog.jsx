import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AlertTriangle, Loader2, RefreshCw, ShieldCheck } from 'lucide-react';
import { toast } from 'sonner';
import * as api from '../../services/api';
import { getLocalizedErrorMessage } from '../../utils/errorTranslator';
import { Button } from '../ui/Button';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/Dialog';
import { Input } from '../ui/Input';
import { Label } from '../ui/Label';

function stripPdfExtension(name) {
  return String(name || '').replace(/\.pdf$/i, '').trim().slice(0, 128);
}

function extractIsoDate(isoString) {
  if (!isoString || typeof isoString !== 'string') return '';
  const match = isoString.match(/^(\d{4}-\d{2}-\d{2})/);
  return match ? match[1] : '';
}

export function PaperlessArchiveDialog({
  isOpen,
  onOpenChange,
  submission = null,
  document: docTarget = null,
  documentName = '',
  onArchived,
}) {
  const { t } = useTranslation();
  const sessionIdRef = useRef(0);

  const [title, setTitle] = useState('');
  const [documentDate, setDocumentDate] = useState('');
  const [correspondentId, setCorrespondentId] = useState('');
  const [documentTypeId, setDocumentTypeId] = useState('');
  const [selectedTagIds, setSelectedTagIds] = useState([]);

  const [correspondents, setCorrespondents] = useState([]);
  const [documentTypes, setDocumentTypes] = useState([]);
  const [tags, setTags] = useState([]);
  const [correspondentFilter, setCorrespondentFilter] = useState('');
  const [documentTypeFilter, setDocumentTypeFilter] = useState('');
  const [tagFilter, setTagFilter] = useState('');

  const [isLoadingOptions, setIsLoadingOptions] = useState(
    Boolean(isOpen && (submission || docTarget))
  );
  const [optionsError, setOptionsError] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);

  const isDocumentTarget = !submission && Boolean(docTarget);
  const targetId = submission?.id || docTarget?.id || null;
  const primaryVersion = isDocumentTarget && Array.isArray(docTarget?.versions)
    ? docTarget.versions.find((v) => v.is_primary) || docTarget.versions[0] || null
    : null;
  const primaryVersionId = primaryVersion?.id || null;

  const defaultsAppliedRef = useRef(false);
  const targetContextRef = useRef({ submission, docTarget, documentName, primaryVersion });
  targetContextRef.current = { submission, docTarget, documentName, primaryVersion };

  const fetchOptions = useCallback(
    async ({ refresh = false } = {}) => {
      const activeSession = sessionIdRef.current;
      setIsLoadingOptions(true);
      setOptionsError('');
      try {
        const res = await api.getPaperlessOptions(refresh ? { refresh: true } : {});
        if (sessionIdRef.current !== activeSession) return;
        const data = res?.data || {};
        const nextTags = Array.isArray(data.tags) ? data.tags : [];
        const validTagIds = new Set(nextTags.map((item) => item.id));
        setCorrespondents(Array.isArray(data.correspondents) ? data.correspondents : []);
        setDocumentTypes(Array.isArray(data.document_types) ? data.document_types : []);
        setTags(nextTags);
        if (!defaultsAppliedRef.current) {
          defaultsAppliedRef.current = true;
          const defaults = Array.isArray(data.default_tag_ids) ? data.default_tag_ids : [];
          setSelectedTagIds(defaults.filter((id) => validTagIds.has(id)));
        } else {
          setSelectedTagIds((prev) => prev.filter((id) => validTagIds.has(id)));
        }
      } catch (err) {
        if (sessionIdRef.current !== activeSession) return;
        setOptionsError(getLocalizedErrorMessage(err, 'paperless.loadOptionsFailed'));
      } finally {
        if (sessionIdRef.current === activeSession) {
          setIsLoadingOptions(false);
        }
      }
    },
    []
  );

  useEffect(() => {
    sessionIdRef.current += 1;
    setIsSubmitting(false);
    setSubmitError('');
    setOptionsError('');
    setCorrespondentFilter('');
    setDocumentTypeFilter('');
    setTagFilter('');

    const {
      submission: currentSubmission,
      docTarget: currentDocTarget,
      documentName: currentDocumentName,
      primaryVersion: currentPrimaryVersion,
    } = targetContextRef.current;

    if (!isOpen || (!currentSubmission && !currentDocTarget)) {
      return;
    }

    const activeTarget = currentSubmission || currentDocTarget;
    const prevArchive = activeTarget.paperless_archive;
    const snapshot =
      prevArchive?.status === 'failed' && prevArchive?.metadata_snapshot
        ? prevArchive.metadata_snapshot
        : null;

    const defaultTitle = stripPdfExtension(
      currentSubmission
        ? currentDocumentName || currentSubmission.file_name
        : currentDocTarget?.name || currentPrimaryVersion?.file_name
    );
    const defaultDate = extractIsoDate(
      currentSubmission
        ? currentSubmission.submitted_at
        : currentPrimaryVersion?.created_at || currentDocTarget?.updated_at || currentDocTarget?.created_at
    );

    if (snapshot) {
      defaultsAppliedRef.current = true;
      setTitle(snapshot.title ?? defaultTitle);
      setDocumentDate(snapshot.document_date || '');
      setCorrespondentId(
        snapshot.correspondent_id ? String(snapshot.correspondent_id) : ''
      );
      setDocumentTypeId(
        snapshot.document_type_id ? String(snapshot.document_type_id) : ''
      );
      setSelectedTagIds(Array.isArray(snapshot.tag_ids) ? snapshot.tag_ids : []);
      fetchOptions({ refresh: false });
    } else {
      defaultsAppliedRef.current = false;
      setTitle(defaultTitle);
      setDocumentDate(defaultDate);
      setCorrespondentId('');
      setDocumentTypeId('');
      setSelectedTagIds([]);
      fetchOptions({ refresh: false });
    }
  }, [isOpen, targetId, primaryVersionId, fetchOptions]);

  const filteredCorrespondents = useMemo(() => {
    const q = correspondentFilter.trim().toLowerCase();
    if (!q) return correspondents;
    return correspondents.filter(
      (item) => item.name.toLowerCase().includes(q) || String(item.id) === correspondentId
    );
  }, [correspondents, correspondentFilter, correspondentId]);

  const filteredDocumentTypes = useMemo(() => {
    const q = documentTypeFilter.trim().toLowerCase();
    if (!q) return documentTypes;
    return documentTypes.filter(
      (item) => item.name.toLowerCase().includes(q) || String(item.id) === documentTypeId
    );
  }, [documentTypes, documentTypeFilter, documentTypeId]);

  const filteredTags = useMemo(() => {
    const q = tagFilter.trim().toLowerCase();
    if (!q) return tags;
    return tags.filter((item) => item.name.toLowerCase().includes(q));
  }, [tags, tagFilter]);

  const handleToggleTag = (tagId) => {
    setSelectedTagIds((prev) =>
      prev.includes(tagId) ? prev.filter((id) => id !== tagId) : [...prev, tagId]
    );
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if ((!submission && !docTarget) || isSubmitting || isLoadingOptions) return;

    setSubmitError('');
    setIsSubmitting(true);
    const activeSession = sessionIdRef.current;

    const payload = {
      title: title.trim().slice(0, 128),
      document_date: documentDate.trim() ? documentDate.trim() : null,
      correspondent_id: correspondentId ? Number(correspondentId) : null,
      document_type_id: documentTypeId ? Number(documentTypeId) : null,
      tag_ids: selectedTagIds,
    };

    try {
      const res = submission
        ? await api.archiveExternalSignatureToPaperless(submission.id, payload)
        : await api.archiveDocumentToPaperless(docTarget.id, payload);
      if (sessionIdRef.current !== activeSession) return;
      toast.success(t('paperless.archiveQueuedToast'));
      onArchived?.(submission ? submission.id : docTarget.id, res?.data);
      onOpenChange(false);
    } catch (err) {
      if (sessionIdRef.current !== activeSession) return;
      setSubmitError(getLocalizedErrorMessage(err, 'paperless.archiveFailedToast'));
    } finally {
      if (sessionIdRef.current === activeSession) {
        setIsSubmitting(false);
      }
    }
  };

  return (
    <Dialog
      open={isOpen}
      onOpenChange={(open) => {
        if (!open && isSubmitting) return;
        onOpenChange(open);
      }}
    >
      <DialogContent
        className="sm:max-w-[540px] max-h-[90dvh] overflow-y-auto overscroll-contain"
        aria-describedby={undefined}
      >
        <DialogHeader>
          <DialogTitle>{t('paperless.dialogTitle')}</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="space-y-4">
          {optionsError && (
            <div
              role="alert"
              className="flex items-start justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
            >
              <div className="flex items-start gap-2">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{optionsError}</span>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-6 px-2 text-xs"
                onClick={() => fetchOptions({ refresh: true })}
                disabled={isLoadingOptions}
              >
                <RefreshCw
                  className={`mr-1 h-3 w-3 ${isLoadingOptions ? 'animate-spin' : ''}`}
                  aria-hidden="true"
                />
                {t('paperless.reloadOptions')}
              </Button>
            </div>
          )}

          <div className="space-y-1.5">
            <Label htmlFor="paperless-doc-title">{t('paperless.fieldTitle')}</Label>
            <Input
              id="paperless-doc-title"
              name="title"
              type="text"
              maxLength={128}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder={t('paperless.fieldTitlePlaceholder')}
              disabled={isSubmitting}
            />
          </div>

          <div className="space-y-1.5">
            <Label htmlFor="paperless-doc-date">{t('paperless.fieldDate')}</Label>
            <Input
              id="paperless-doc-date"
              name="document_date"
              type="date"
              value={documentDate}
              onChange={(e) => setDocumentDate(e.target.value)}
              disabled={isSubmitting}
            />
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div className="flex flex-col gap-1.5">
              <div className="flex min-h-5 items-center justify-between">
                <Label htmlFor="paperless-correspondent">{t('paperless.fieldCorrespondent')}</Label>
                {isLoadingOptions && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-muted-foreground" aria-hidden="true" />
                )}
              </div>
              {correspondents.length > 8 && (
                <Input
                  type="search"
                  value={correspondentFilter}
                  onChange={(e) => setCorrespondentFilter(e.target.value)}
                  placeholder={t('paperless.filterCorrespondentPlaceholder')}
                  aria-label={t('paperless.filterCorrespondentPlaceholder')}
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="h-8 text-xs"
                  disabled={isSubmitting}
                />
              )}
              <select
                id="paperless-correspondent"
                name="correspondent_id"
                value={correspondentId}
                onChange={(e) => setCorrespondentId(e.target.value)}
                disabled={isSubmitting || isLoadingOptions}
                className="mt-auto flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <option value="">{t('paperless.noneOption')}</option>
                {filteredCorrespondents.map((item) => (
                  <option key={item.id} value={String(item.id)}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-col gap-1.5">
              <div className="flex min-h-5 items-center justify-between">
                <Label htmlFor="paperless-doc-type">{t('paperless.fieldDocumentType')}</Label>
              </div>
              {documentTypes.length > 8 && (
                <Input
                  type="search"
                  value={documentTypeFilter}
                  onChange={(e) => setDocumentTypeFilter(e.target.value)}
                  placeholder={t('paperless.filterDocumentTypePlaceholder')}
                  aria-label={t('paperless.filterDocumentTypePlaceholder')}
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  className="h-8 text-xs"
                  disabled={isSubmitting}
                />
              )}
              <select
                id="paperless-doc-type"
                name="document_type_id"
                value={documentTypeId}
                onChange={(e) => setDocumentTypeId(e.target.value)}
                disabled={isSubmitting || isLoadingOptions}
                className="mt-auto flex h-9 w-full rounded-md border border-input bg-background px-3 py-1 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <option value="">{t('paperless.noneOption')}</option>
                {filteredDocumentTypes.map((item) => (
                  <option key={item.id} value={String(item.id)}>
                    {item.name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <fieldset className="space-y-2 rounded-md border p-3">
            <div className="flex items-center justify-between">
              <legend className="text-sm font-medium">{t('paperless.fieldTags')}</legend>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-7 px-2 text-xs"
                onClick={() => fetchOptions({ refresh: true })}
                disabled={isLoadingOptions || isSubmitting}
              >
                <RefreshCw
                  className={`mr-1 h-3 w-3 ${isLoadingOptions ? 'animate-spin' : ''}`}
                  aria-hidden="true"
                />
                {t('paperless.reloadOptions')}
              </Button>
            </div>

            {tags.length > 6 && (
              <Input
                type="search"
                value={tagFilter}
                onChange={(e) => setTagFilter(e.target.value)}
                placeholder={t('paperless.filterTagsPlaceholder')}
                aria-label={t('paperless.filterTagsPlaceholder')}
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                className="h-8 text-xs"
                disabled={isSubmitting}
              />
            )}

            {isLoadingOptions ? (
              <div className="flex items-center gap-2 py-2 text-xs text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                {t('paperless.loadingOptions')}
              </div>
            ) : tags.length === 0 ? (
              <p className="text-xs text-muted-foreground">{t('paperless.noTagsFound')}</p>
            ) : (
              <div className="flex max-h-32 flex-wrap gap-2 overflow-y-auto pt-1">
                {filteredTags.map((tag) => {
                  const checked = selectedTagIds.includes(tag.id);
                  const checkboxId = `paperless-archive-tag-${tag.id}`;
                  return (
                    <label
                      key={tag.id}
                      htmlFor={checkboxId}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 text-xs transition-colors ${
                        checked
                          ? 'border-primary bg-primary/10 font-medium text-foreground'
                          : 'border-border bg-background text-muted-foreground hover:bg-muted/50'
                      }`}
                    >
                      <input
                        id={checkboxId}
                        type="checkbox"
                        checked={checked}
                        onChange={() => handleToggleTag(tag.id)}
                        disabled={isSubmitting}
                        className="h-3.5 w-3.5 accent-primary"
                      />
                      <span>{tag.name}</span>
                    </label>
                  );
                })}
              </div>
            )}
          </fieldset>

          <div className="flex items-start gap-2 rounded-md bg-muted/50 px-3 py-2 text-xs text-muted-foreground">
            <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            <span>{t('paperless.binaryIntegrityNotice')}</span>
          </div>

          {submitError && (
            <p role="alert" className="text-xs text-destructive">
              {submitError}
            </p>
          )}

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={() => onOpenChange(false)}
              disabled={isSubmitting}
            >
              {t('common.cancel')}
            </Button>
            <Button type="submit" disabled={isSubmitting || isLoadingOptions}>
              {isSubmitting ? (
                <>
                  <Loader2 className="mr-1.5 h-4 w-4 animate-spin" aria-hidden="true" />
                  {t('paperless.sendingButton')}
                </>
              ) : (
                t('paperless.sendSubmitButton')
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
