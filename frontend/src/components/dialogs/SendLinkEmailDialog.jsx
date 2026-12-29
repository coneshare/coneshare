import { useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import {
  AlertCircle,
  Eye,
  Info,
  Loader2,
  Mail,
  Pencil,
  Send,
  ShieldAlert,
  X,
} from 'lucide-react';

import i18n from '../../i18n';
import { useBranding } from '../../contexts/BrandingProvider';
import { useUser } from '../../contexts/UserProvider';
import * as api from '../../services/api';
import { emailMatchesAllowlist } from '../../utils/emailSharing';
import { getLocalizedErrorMessage } from '../../utils/errorTranslator';
import { Button } from '../ui/Button';
import { Checkbox } from '../ui/Checkbox';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '../ui/Dialog';
import { Input } from '../ui/Input';
import { Label } from '../ui/Label';
import { Textarea } from '../ui/Textarea';

const DEFAULT_LANGUAGES = [
  { code: 'en', name: 'English' },
  { code: 'zh-hans', name: '简体中文' },
  { code: 'ru', name: 'Русский' },
  { code: 'de', name: 'Deutsch' },
  { code: 'fr', name: 'Français' },
  { code: 'nl', name: 'Nederlands' },
];

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const MAX_SUBJECT_LENGTH = 200;
const MAX_MESSAGE_LENGTH = 2000;

let cachedLanguagesPromise = null;

function loadLanguagesOnce() {
  if (!cachedLanguagesPromise) {
    if (typeof api.getSupportedLanguages !== 'function') {
      return Promise.resolve(DEFAULT_LANGUAGES);
    }
    cachedLanguagesPromise = api.getSupportedLanguages()
      .then((res) => (Array.isArray(res?.data) && res.data.length > 0 ? res.data : DEFAULT_LANGUAGES))
      .catch(() => DEFAULT_LANGUAGES);
  }
  return cachedLanguagesPromise;
}

function normalizeLangCode(raw) {
  const code = (raw || 'en').toLowerCase();
  if (code === 'zh' || code.startsWith('zh-')) return 'zh-hans';
  const supported = new Set(DEFAULT_LANGUAGES.map((l) => l.code));
  if (supported.has(code)) return code;
  const base = code.split('-')[0];
  return supported.has(base) ? base : 'en';
}

function formatMaxFileSize(bytes) {
  if (!bytes || bytes <= 0) return null;
  if (bytes >= 1024 * 1024) {
    const mb = bytes / (1024 * 1024);
    return `${Number.isInteger(mb) ? mb : mb.toFixed(1)} MB`;
  }
  if (bytes >= 1024) {
    const kb = bytes / 1024;
    return `${Number.isInteger(kb) ? kb : kb.toFixed(1)} KB`;
  }
  return `${bytes} B`;
}

function getLinkKind(targetType, target) {
  if (targetType === 'fileRequest') return 'file_request';
  if (target?.enable_external_signing) return 'external_signing';
  if (target?.dataroom || target?.target_type === 'dataroom') return 'dataroom_share';
  return 'document_share';
}

function resolveTargetDisplayName(targetType, target, explicitName) {
  if (explicitName) return explicitName;
  if (targetType === 'fileRequest') {
    return target?.name || target?.folder_name || target?.slug || '';
  }
  return (
    target?.target_name ||
    target?.document_name ||
    target?.dataroom_name ||
    target?.name ||
    target?.slug ||
    ''
  );
}

function buildDefaultSubject(kind, senderDisplayName, targetName, fixedT) {
  let rawSubject;
  if (kind === 'file_request') {
    rawSubject = fixedT('sendEmail.defaultSubjectFileRequest', {
      sender: senderDisplayName,
      name: targetName,
    });
  } else if (kind === 'external_signing') {
    rawSubject = fixedT('sendEmail.defaultSubjectExternalSigning', {
      name: targetName,
    });
  } else if (kind === 'dataroom_share') {
    rawSubject = fixedT('sendEmail.defaultSubjectDataroom', {
      sender: senderDisplayName,
      name: targetName,
    });
  } else {
    rawSubject = fixedT('sendEmail.defaultSubjectDocument', {
      sender: senderDisplayName,
      name: targetName,
    });
  }
  return String(rawSubject || '').slice(0, MAX_SUBJECT_LENGTH);
}

export function SendLinkEmailDialog({
  isOpen,
  onOpenChange,
  targetType = 'shareLink',
  target,
  targetName,
}) {
  const { t } = useTranslation();
  const userContext = useUser();
  const user = userContext?.user;
  const branding = useBranding();

  const [activeTab, setActiveTab] = useState('compose');
  const [languages, setLanguages] = useState(DEFAULT_LANGUAGES);
  const [emailLanguage, setEmailLanguage] = useState(() =>
    normalizeLangCode(user?.language || i18n.language)
  );
  const [recipients, setRecipients] = useState([]);
  const [recipientInput, setRecipientInput] = useState('');
  const [recipientError, setRecipientError] = useState('');
  const [subject, setSubject] = useState('');
  const [isSubjectManuallyEdited, setIsSubjectManuallyEdited] = useState(false);
  const [message, setMessage] = useState('');
  const [sendCopyToSender, setSendCopyToSender] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState('');
  const sessionIdRef = useRef(0);

  const maxRecipients = user?.max_email_invitation_recipients || 20;
  const senderDisplayName = (user?.name || '').trim() || user?.email || '';
  const linkKind = getLinkKind(targetType, target);
  const resolvedTargetName = resolveTargetDisplayName(targetType, target, targetName);
  const targetUrl = useMemo(() => {
    if (!target?.slug) return '';
    const origin = typeof window !== 'undefined' ? window.location.origin : '';
    const pathPrefix = targetType === 'fileRequest' ? 'upload' : 'view';
    return `${origin}/${pathPrefix}/${target.slug}`;
  }, [target?.slug, targetType]);

  const isAllowlist =
    targetType === 'shareLink' &&
    target?.audience_mode === 'allowlist' &&
    Array.isArray(target?.audience_emails);

  const allowlistPatterns = useMemo(
    () => (isAllowlist ? target.audience_emails : []),
    [isAllowlist, target?.audience_emails]
  );

  const concreteAllowlistEmails = useMemo(
    () =>
      allowlistPatterns
        .filter((entry) => typeof entry === 'string' && !entry.includes('*') && !entry.trim().startsWith('@'))
        .map((entry) => entry.trim().toLowerCase()),
    [allowlistPatterns]
  );

  const disallowedRecipients = useMemo(() => {
    if (!isAllowlist) return [];
    return recipients.filter((email) => !emailMatchesAllowlist(email, allowlistPatterns));
  }, [isAllowlist, recipients, allowlistPatterns]);

  const previewT = useMemo(() => i18n.getFixedT(emailLanguage), [emailLanguage]);

  useEffect(() => {
    if (!isOpen) return undefined;
    let active = true;
    loadLanguagesOnce().then((list) => {
      if (active) setLanguages(list);
    });
    return () => {
      active = false;
    };
  }, [isOpen]);

  const targetId = target?.id;

  useEffect(() => {
    sessionIdRef.current += 1;
    setIsSubmitting(false);
    if (!isOpen || !targetId) return;
    const initialLang = normalizeLangCode(user?.language || i18n.language);
    const fixedT = i18n.getFixedT(initialLang);
    setActiveTab('compose');
    setEmailLanguage(initialLang);
    setRecipients([]);
    setRecipientInput('');
    setRecipientError('');
    setSubject(buildDefaultSubject(linkKind, senderDisplayName, resolvedTargetName, fixedT));
    setIsSubjectManuallyEdited(false);
    setMessage('');
    setSendCopyToSender(false);
    setSubmitError('');
  }, [isOpen, targetId, targetType, linkKind, senderDisplayName, resolvedTargetName, user?.language]);

  const handleLanguageChange = (nextLang) => {
    setEmailLanguage(nextLang);
    if (!isSubjectManuallyEdited) {
      const fixedT = i18n.getFixedT(nextLang);
      setSubject(buildDefaultSubject(linkKind, senderDisplayName, resolvedTargetName, fixedT));
    }
  };

  const addEmailsFromRaw = (rawText) => {
    const tokens = rawText
      .split(/[\s,;]+/)
      .map((item) => item.trim().toLowerCase())
      .filter(Boolean);

    if (tokens.length === 0) return true;

    const invalid = [];
    const next = [...recipients];
    const seen = new Set(recipients);

    for (const token of tokens) {
      if (!EMAIL_RE.test(token)) {
        invalid.push(token);
        continue;
      }
      if (!seen.has(token)) {
        seen.add(token);
        next.push(token);
      }
    }

    if (invalid.length > 0) {
      setRecipientError(t('sendEmail.invalidEmails', { emails: invalid.join(', ') }));
      setRecipients(next.slice(0, maxRecipients));
      return false;
    }

    if (next.length > maxRecipients) {
      setRecipientError(t('sendEmail.maxRecipientsExceeded', { max: maxRecipients }));
      setRecipients(next.slice(0, maxRecipients));
      setRecipientInput('');
      return false;
    }

    setRecipientError('');
    setRecipients(next);
    setRecipientInput('');
    return true;
  };

  const handleRecipientKeyDown = (e) => {
    if (e.key === 'Enter' || e.key === ',' || e.key === ';') {
      e.preventDefault();
      if (recipientInput.trim()) {
        addEmailsFromRaw(recipientInput);
      }
    } else if (e.key === 'Backspace' && !recipientInput && recipients.length > 0) {
      setRecipients((prev) => prev.slice(0, -1));
      setRecipientError('');
    }
  };

  const handleRecipientPaste = (e) => {
    const text = e.clipboardData?.getData('text') || '';
    if (/[\s,;]/.test(text)) {
      e.preventDefault();
      addEmailsFromRaw(text);
    }
  };

  const handleRemoveRecipient = (emailToRemove) => {
    setRecipients((prev) => prev.filter((e) => e !== emailToRemove));
    setRecipientError('');
  };

  const handleAddAllowlistEmail = (email) => {
    if (recipients.includes(email)) return;
    if (recipients.length >= maxRecipients) {
      setRecipientError(t('sendEmail.maxRecipientsExceeded', { max: maxRecipients }));
      return;
    }
    setRecipients((prev) => [...prev, email]);
    setRecipientError('');
  };

  const handleAddAllAllowlist = () => {
    const merged = [...recipients];
    const seen = new Set(recipients);
    let omittedCount = 0;
    for (const email of concreteAllowlistEmails) {
      if (seen.has(email)) continue;
      if (merged.length < maxRecipients) {
        seen.add(email);
        merged.push(email);
      } else {
        omittedCount += 1;
      }
    }
    setRecipients(merged);
    if (omittedCount > 0) {
      setRecipientError(t('sendEmail.maxRecipientsExceeded', { max: maxRecipients }));
    } else {
      setRecipientError('');
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitError('');

    let finalRecipients = [...recipients];
    if (recipientInput.trim()) {
      const tokens = recipientInput
        .split(/[\s,;]+/)
        .map((item) => item.trim().toLowerCase())
        .filter(Boolean);
      const invalid = tokens.filter((token) => !EMAIL_RE.test(token));
      if (invalid.length > 0) {
        setRecipientError(t('sendEmail.invalidEmails', { emails: invalid.join(', ') }));
        setActiveTab('compose');
        return;
      }
      const seen = new Set(finalRecipients);
      for (const token of tokens) {
        if (!seen.has(token)) {
          seen.add(token);
          finalRecipients.push(token);
        }
      }
      setRecipients(finalRecipients);
      setRecipientInput('');
    }

    if (finalRecipients.length === 0) {
      setRecipientError(t('sendEmail.atLeastOneRecipient'));
      setActiveTab('compose');
      return;
    }

    if (finalRecipients.length > maxRecipients) {
      setRecipientError(t('sendEmail.maxRecipientsExceeded', { max: maxRecipients }));
      setActiveTab('compose');
      return;
    }

    if (isAllowlist) {
      const notAllowed = finalRecipients.filter((email) => !emailMatchesAllowlist(email, allowlistPatterns));
      if (notAllowed.length > 0) {
        setRecipientError(t('sendEmail.disallowedRecipientsError', { emails: notAllowed.join(', ') }));
        setActiveTab('compose');
        return;
      }
    }

    const payload = {
      recipients: finalRecipients,
      subject: subject.trim(),
      message: message.trim(),
      language: emailLanguage,
      send_copy_to_sender: sendCopyToSender,
    };

    const requestSessionId = sessionIdRef.current;
    setIsSubmitting(true);
    try {
      if (targetType === 'fileRequest') {
        await api.sendFileRequestEmail(target.id, payload, { skipErrorToast: true });
      } else {
        await api.sendShareLinkEmail(target.id, payload, { skipErrorToast: true });
      }
      toast.success(t('sendEmail.queuedSuccess', { count: finalRecipients.length }));
      if (sessionIdRef.current === requestSessionId) {
        onOpenChange(false);
      }
    } catch (error) {
      if (sessionIdRef.current === requestSessionId) {
        setSubmitError(getLocalizedErrorMessage(error, 'sendEmail.sendFailed'));
      }
    } finally {
      if (sessionIdRef.current === requestSessionId) {
        setIsSubmitting(false);
      }
    }
  };

  if (!target) return null;

  const hasPassword = Boolean(target.has_password || target.requires_password);
  const expiresAtDisplay = target.expires_at ? new Date(target.expires_at).toLocaleString() : null;
  const allowedFileTypesDisplay =
    targetType === 'fileRequest' && Array.isArray(target.allowed_file_types) && target.allowed_file_types.length > 0
      ? target.allowed_file_types.join(', ')
      : null;
  const maxFileSizeDisplay =
    targetType === 'fileRequest' ? formatMaxFileSize(target.max_file_size) : null;

  const hasAccessDetails = Boolean(
    expiresAtDisplay ||
      hasPassword ||
      target.requires_email_verification ||
      target.require_nda ||
      linkKind === 'external_signing' ||
      allowedFileTypesDisplay ||
      maxFileSizeDisplay
  );

  const canSubmit =
    !isSubmitting &&
    (recipients.length > 0 || recipientInput.trim().length > 0) &&
    disallowedRecipients.length === 0;

  return (
    <Dialog open={isOpen} onOpenChange={onOpenChange}>
      <DialogContent aria-describedby={undefined} className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <Mail className="h-5 w-5" />
            <span>{t('sendEmail.dialogTitle')}</span>
          </DialogTitle>
        </DialogHeader>

        {/* Compose / Preview Tab Switcher */}
        <div className="flex border-b border-border">
          <button
            type="button"
            onClick={() => setActiveTab('compose')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
              activeTab === 'compose'
                ? 'border-foreground text-foreground'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            <Pencil className="h-3.5 w-3.5" />
            <span>{t('sendEmail.tabCompose')}</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('preview')}
            className={`inline-flex items-center gap-1.5 border-b-2 px-4 py-2 text-sm font-medium transition-colors ${
              activeTab === 'preview'
                ? 'border-foreground text-foreground'
                : 'border-transparent text-muted-foreground hover:text-foreground'
            }`}
          >
            <Eye className="h-3.5 w-3.5" />
            <span>{t('sendEmail.tabPreview')}</span>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          {activeTab === 'compose' ? (
            <>
              {/* Allowlist Helper */}
              {isAllowlist && (
                <div className="rounded-md border border-blue-200 bg-blue-50/70 p-3 text-xs text-blue-900 dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-blue-200">
                  <div className="flex items-start gap-2">
                    <Info className="mt-0.5 h-4 w-4 shrink-0" />
                    <div className="space-y-2">
                      <p>{t('sendEmail.allowlistNotice')}</p>
                      {concreteAllowlistEmails.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            className="h-6 px-2 text-xs"
                            onClick={handleAddAllAllowlist}
                          >
                            {t('sendEmail.addAllAllowlist')}
                          </Button>
                          {concreteAllowlistEmails.map((email) => (
                            <button
                              key={email}
                              type="button"
                              onClick={() => handleAddAllowlistEmail(email)}
                              disabled={recipients.includes(email)}
                              className="rounded-full border border-blue-300 bg-white px-2 py-0.5 text-xs text-blue-800 hover:bg-blue-100 disabled:opacity-50 dark:border-blue-800 dark:bg-blue-950 dark:text-blue-200"
                            >
                              + {email}
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {/* Recipients */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <Label htmlFor="send-email-recipients">{t('sendEmail.recipientsLabel')}</Label>
                  <span className="text-xs text-muted-foreground">
                    {recipients.length} / {maxRecipients}
                  </span>
                </div>
                <div className="flex min-h-[42px] flex-wrap items-center gap-1.5 rounded-md border border-input bg-background px-2.5 py-1.5 text-sm focus-within:ring-2 focus-within:ring-ring">
                  {recipients.map((email) => {
                    const isDisallowed = isAllowlist && !emailMatchesAllowlist(email, allowlistPatterns);
                    return (
                      <span
                        key={email}
                        className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                          isDisallowed
                            ? 'bg-red-100 text-red-800 dark:bg-red-900/40 dark:text-red-200'
                            : 'bg-secondary text-secondary-foreground'
                        }`}
                      >
                        <span>{email}</span>
                        <button
                          type="button"
                          onClick={() => handleRemoveRecipient(email)}
                          aria-label={t('sendEmail.removeRecipient', { email })}
                          className="rounded-full p-0.5 hover:bg-black/10"
                        >
                          <X className="h-3 w-3" />
                        </button>
                      </span>
                    );
                  })}
                  <input
                    id="send-email-recipients"
                    type="text"
                    value={recipientInput}
                    onChange={(e) => {
                      setRecipientInput(e.target.value);
                      if (recipientError) setRecipientError('');
                    }}
                    onKeyDown={handleRecipientKeyDown}
                    onPaste={handleRecipientPaste}
                    onBlur={() => {
                      if (recipientInput.trim()) addEmailsFromRaw(recipientInput);
                    }}
                    placeholder={
                      recipients.length === 0 ? t('sendEmail.recipientsPlaceholder') : ''
                    }
                    className="min-w-[180px] flex-1 bg-transparent py-0.5 text-sm outline-none placeholder:text-muted-foreground"
                  />
                </div>
                <p className="text-xs text-muted-foreground">{t('sendEmail.individualDeliveryHint')}</p>
                {disallowedRecipients.length > 0 && (
                  <p className="flex items-center gap-1 text-xs text-red-600 dark:text-red-400">
                    <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                    <span>
                      {t('sendEmail.disallowedRecipientsError', {
                        emails: disallowedRecipients.join(', '),
                      })}
                    </span>
                  </p>
                )}
                {recipientError && (
                  <p className="text-xs text-red-600 dark:text-red-400">{recipientError}</p>
                )}
              </div>

              {/* Language & Subject */}
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <div className="space-y-1.5">
                  <Label htmlFor="send-email-language">{t('sendEmail.languageLabel')}</Label>
                  <select
                    id="send-email-language"
                    value={emailLanguage}
                    onChange={(e) => handleLanguageChange(e.target.value)}
                    className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm ring-offset-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {languages.map((lang) => (
                      <option key={lang.code} value={lang.code}>
                        {lang.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5 sm:col-span-2">
                  <Label htmlFor="send-email-subject">{t('sendEmail.subjectLabel')}</Label>
                  <Input
                    id="send-email-subject"
                    value={subject}
                    maxLength={MAX_SUBJECT_LENGTH}
                    onChange={(e) => {
                      setSubject(e.target.value);
                      setIsSubjectManuallyEdited(true);
                    }}
                    placeholder={t('sendEmail.subjectPlaceholder')}
                  />
                </div>
              </div>

              {/* Personal Message */}
              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <Label htmlFor="send-email-message">{t('sendEmail.messageLabel')}</Label>
                  <span className="text-xs text-muted-foreground">
                    {message.length} / {MAX_MESSAGE_LENGTH}
                  </span>
                </div>
                <Textarea
                  id="send-email-message"
                  rows={4}
                  maxLength={MAX_MESSAGE_LENGTH}
                  value={message}
                  onChange={(e) => setMessage(e.target.value)}
                  placeholder={t('sendEmail.messagePlaceholder')}
                />
              </div>

              {/* Read-only access details notice */}
              {hasAccessDetails && (
                <div className="rounded-md border bg-muted/40 p-3 text-xs text-muted-foreground">
                  <p className="mb-1.5 font-medium text-foreground">
                    {t('sendEmail.includedDetailsTitle')}
                  </p>
                  <ul className="list-disc space-y-1 pl-4">
                    {expiresAtDisplay && (
                      <li>{t('sendEmail.expiresDetail', { date: expiresAtDisplay })}</li>
                    )}
                    {hasPassword && <li>{t('sendEmail.passwordExcludedNote')}</li>}
                    {target.requires_email_verification && (
                      <li>{t('sendEmail.emailVerificationNote')}</li>
                    )}
                    {target.require_nda && <li>{t('sendEmail.ndaNote')}</li>}
                    {linkKind === 'external_signing' && (
                      <li>{t('sendEmail.externalSigningNote')}</li>
                    )}
                    {allowedFileTypesDisplay && (
                      <li>{t('sendEmail.allowedTypesDetail', { types: allowedFileTypesDisplay })}</li>
                    )}
                    {maxFileSizeDisplay && (
                      <li>{t('sendEmail.maxSizeDetail', { size: maxFileSizeDisplay })}</li>
                    )}
                  </ul>
                </div>
              )}

              {/* Copy to sender */}
              {user?.email && (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="send-copy-to-sender"
                    checked={sendCopyToSender}
                    onCheckedChange={(checked) => setSendCopyToSender(Boolean(checked))}
                  />
                  <Label htmlFor="send-copy-to-sender" className="cursor-pointer text-sm font-normal">
                    {t('sendEmail.sendCopyToMe', { email: user.email })}
                  </Label>
                </div>
              )}
            </>
          ) : (
            /* Approximate Preview Tab */
            <div className="space-y-3">
              <div className="flex items-center gap-2 rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
                <Info className="h-4 w-4 shrink-0" />
                <span>{t('sendEmail.approximatePreviewNotice')}</span>
              </div>

              <div className="rounded-lg border bg-card p-5 text-sm shadow-sm">
                <div className="mb-4 space-y-1 border-b pb-3 text-xs text-muted-foreground">
                  <div>
                    <span className="font-medium text-foreground">{t('sendEmail.previewReplyTo')}:</span>{' '}
                    {user?.email || '—'}
                  </div>
                  <div>
                    <span className="font-medium text-foreground">{t('sendEmail.previewSubject')}:</span>{' '}
                    {subject.trim() ||
                      buildDefaultSubject(linkKind, senderDisplayName, resolvedTargetName, previewT)}
                  </div>
                </div>

                <div className="space-y-3">
                  {branding.brandLogoUrl && branding.brandLogoUrl !== '/logo.svg' && (
                    <div className="pb-1">
                      <img
                        src={branding.brandLogoUrl}
                        alt={branding.brandName || 'Coneshare'}
                        className="max-h-9 max-w-[180px] object-contain"
                      />
                    </div>
                  )}

                  <p>{previewT('sendEmail.previewGreeting')}</p>

                  <p>
                    {linkKind === 'file_request'
                      ? previewT('sendEmail.previewIntroFileRequest', {
                          sender: senderDisplayName,
                          name: resolvedTargetName,
                        })
                      : linkKind === 'external_signing'
                      ? previewT('sendEmail.previewIntroExternalSigning', {
                          sender: senderDisplayName,
                          name: resolvedTargetName,
                        })
                      : linkKind === 'dataroom_share'
                      ? previewT('sendEmail.previewIntroDataroom', {
                          sender: senderDisplayName,
                          name: resolvedTargetName,
                        })
                      : previewT('sendEmail.previewIntroDocument', {
                          sender: senderDisplayName,
                          name: resolvedTargetName,
                        })}
                  </p>

                  {message.trim() && (
                    <div className="whitespace-pre-wrap rounded border-l-2 border-foreground/40 bg-muted/50 px-3 py-2 text-muted-foreground">
                      {message.trim()}
                    </div>
                  )}

                  <div className="py-1">
                    <span className="inline-block rounded-md bg-gray-900 px-4 py-2 text-xs font-medium text-white dark:bg-gray-100 dark:text-gray-900">
                      {linkKind === 'file_request'
                        ? previewT('sendEmail.previewCtaUpload')
                        : linkKind === 'external_signing'
                        ? previewT('sendEmail.previewCtaSign')
                        : linkKind === 'dataroom_share'
                        ? previewT('sendEmail.previewCtaDataroom')
                        : previewT('sendEmail.previewCtaDocument')}
                    </span>
                  </div>

                  {targetUrl && (
                    <p className="break-all text-xs text-blue-600 dark:text-blue-400">{targetUrl}</p>
                  )}

                  {hasAccessDetails && (
                    <div className="border-t pt-3 text-xs text-muted-foreground">
                      <ul className="list-disc space-y-1 pl-4">
                        {expiresAtDisplay && (
                          <li>{previewT('sendEmail.expiresDetail', { date: expiresAtDisplay })}</li>
                        )}
                        {hasPassword && <li>{previewT('sendEmail.passwordExcludedNote')}</li>}
                        {target.requires_email_verification && (
                          <li>{previewT('sendEmail.emailVerificationNote')}</li>
                        )}
                        {target.require_nda && <li>{previewT('sendEmail.ndaNote')}</li>}
                        {linkKind === 'external_signing' && (
                          <li>{previewT('sendEmail.externalSigningNote')}</li>
                        )}
                        {allowedFileTypesDisplay && (
                          <li>
                            {previewT('sendEmail.allowedTypesDetail', {
                              types: allowedFileTypesDisplay,
                            })}
                          </li>
                        )}
                        {maxFileSizeDisplay && (
                          <li>
                            {previewT('sendEmail.maxSizeDetail', { size: maxFileSizeDisplay })}
                          </li>
                        )}
                      </ul>
                    </div>
                  )}

                  <p className="pt-2 text-xs text-muted-foreground">
                    {previewT('sendEmail.previewFooter', {
                      brandName: branding.brandName || 'Coneshare',
                    })}
                  </p>
                </div>
              </div>
            </div>
          )}

          {submitError && (
            <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 dark:border-red-900/50 dark:bg-red-950/30 dark:text-red-300">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{submitError}</span>
            </div>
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
            <Button type="submit" disabled={!canSubmit}>
              {isSubmitting ? (
                <>
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  {t('sendEmail.sending')}
                </>
              ) : (
                <>
                  <Send className="mr-2 h-4 w-4" />
                  {t('sendEmail.sendButton')}
                </>
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
