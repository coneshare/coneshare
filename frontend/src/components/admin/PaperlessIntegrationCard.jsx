import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import {
  AlertTriangle,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  PlugZap,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';
import * as api from '../../services/api';
import { getLocalizedErrorMessage } from '../../utils/errorTranslator';
import { ConfirmationDialog } from '../dialogs/ConfirmationDialog';
import { Badge } from '../ui/Badge';
import { Button } from '../ui/Button';
import { Input } from '../ui/Input';
import { Label } from '../ui/Label';
import { Skeleton } from '../ui/Skeleton';
import { Switch } from '../ui/Switch';

export function PaperlessIntegrationCard({ onConnectionChange }) {
  const { t } = useTranslation();
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [isEnabled, setIsEnabled] = useState(false);
  const [userToggledEnabled, setUserToggledEnabled] = useState(false);
  const [baseUrl, setBaseUrl] = useState('');
  const [apiToken, setApiToken] = useState('');
  const [hasToken, setHasToken] = useState(false);
  const [showToken, setShowToken] = useState(false);
  const [defaultTagIds, setDefaultTagIds] = useState([]);

  const [availableTags, setAvailableTags] = useState([]);
  const [isLoadingTags, setIsLoadingTags] = useState(false);
  const [tagFilter, setTagFilter] = useState('');
  const [tagsLoadError, setTagsLoadError] = useState('');

  const [isSaving, setIsSaving] = useState(false);
  const [isTesting, setIsTesting] = useState(false);
  const [isDisconnectOpen, setIsDisconnectOpen] = useState(false);
  const [validationError, setValidationError] = useState('');
  const [testResult, setTestResult] = useState(null);
  const testRequestIdRef = useRef(0);
  const tRef = useRef(t);
  tRef.current = t;

  const loadTags = useCallback(async () => {
    if (typeof api.getAdminPaperlessTags !== 'function') return;
    setIsLoadingTags(true);
    setTagsLoadError('');
    try {
      const res = await api.getAdminPaperlessTags();
      setAvailableTags(Array.isArray(res?.data?.tags) ? res.data.tags : []);
    } catch (err) {
      setTagsLoadError(getLocalizedErrorMessage(err, 'paperless.loadTagsFailed'));
    } finally {
      setIsLoadingTags(false);
    }
  }, []);

  const fetchConfig = useCallback(async () => {
    if (typeof api.getAdminPaperlessConnection !== 'function') {
      setIsLoading(false);
      return;
    }
    setIsLoading(true);
    setLoadError('');
    try {
      const res = await api.getAdminPaperlessConnection();
      const data = res?.data || {};
      setIsEnabled(Boolean(data.is_enabled));
      setUserToggledEnabled(false);
      setBaseUrl(data.base_url || '');
      setHasToken(Boolean(data.has_token));
      setDefaultTagIds(Array.isArray(data.default_tag_ids) ? data.default_tag_ids : []);
      if (data.last_tested_at !== null && data.last_tested_at !== undefined) {
        setTestResult({
          ok: Boolean(data.last_test_ok),
          detail: data.last_test_ok
            ? tRef.current('paperless.testSuccess')
            : data.last_test_error || tRef.current('paperless.testFailed'),
          testedAt: data.last_tested_at,
        });
      }
      if (data.base_url && data.has_token) {
        loadTags();
      }
    } catch (err) {
      setLoadError(getLocalizedErrorMessage(err, 'common.errorOccurred'));
    } finally {
      setIsLoading(false);
    }
  }, [loadTags]);

  useEffect(() => {
    fetchConfig();
  }, [fetchConfig]);

  const filteredTags = useMemo(() => {
    const q = tagFilter.trim().toLowerCase();
    if (!q) return availableTags;
    return availableTags.filter((tag) => tag.name.toLowerCase().includes(q));
  }, [availableTags, tagFilter]);

  const unavailableTagIds = useMemo(() => {
    if (isLoadingTags || tagsLoadError) return [];
    const knownIds = new Set(availableTags.map((tag) => tag.id));
    return defaultTagIds.filter((id) => !knownIds.has(id));
  }, [availableTags, defaultTagIds, isLoadingTags, tagsLoadError]);

  const handleToggleTag = (tagId) => {
    setDefaultTagIds((prev) =>
      prev.includes(tagId) ? prev.filter((id) => id !== tagId) : [...prev, tagId]
    );
  };

  const handleTestConnection = async () => {
    setValidationError('');
    const trimmedUrl = baseUrl.trim();
    if (!trimmedUrl) {
      setValidationError(t('paperless.baseUrlRequired'));
      return;
    }
    if (!apiToken.trim() && !hasToken) {
      setValidationError(t('paperless.tokenRequired'));
      return;
    }

    testRequestIdRef.current += 1;
    const requestId = testRequestIdRef.current;
    setIsTesting(true);
    setTestResult(null);
    try {
      const payload = { base_url: trimmedUrl };
      if (apiToken.trim()) {
        payload.api_token = apiToken.trim();
      }
      const res = await api.testAdminPaperlessConnection(payload);
      if (testRequestIdRef.current !== requestId) return;
      const data = res?.data || {};
      setTestResult({
        ok: Boolean(data.ok),
        detail: data.ok ? t('paperless.testSuccess') : data.detail || t('paperless.testFailed'),
        testedAt: data.tested_at,
      });
    } catch (err) {
      if (testRequestIdRef.current !== requestId) return;
      setTestResult({
        ok: false,
        detail: getLocalizedErrorMessage(err, 'paperless.testFailed'),
        testedAt: new Date().toISOString(),
      });
    } finally {
      if (testRequestIdRef.current === requestId) {
        setIsTesting(false);
      }
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (loadError) return;
    setValidationError('');
    const trimmedUrl = baseUrl.trim();
    const trimmedToken = apiToken.trim();

    if (isEnabled && !trimmedUrl) {
      setValidationError(t('paperless.baseUrlRequired'));
      return;
    }
    if (isEnabled && !trimmedToken && !hasToken) {
      setValidationError(t('paperless.tokenRequired'));
      return;
    }

    setIsSaving(true);
    testRequestIdRef.current += 1;
    setIsTesting(false);
    try {
      const payload = {
        is_enabled: isEnabled,
        base_url: trimmedUrl,
        default_tag_ids: defaultTagIds,
      };
      if (trimmedToken) {
        payload.api_token = trimmedToken;
      }
      const res = await api.updateAdminPaperlessConnection(payload);
      const data = res?.data || {};
      setIsEnabled(Boolean(data.is_enabled));
      setUserToggledEnabled(false);
      setBaseUrl(data.base_url || '');
      setHasToken(Boolean(data.has_token));
      setDefaultTagIds(Array.isArray(data.default_tag_ids) ? data.default_tag_ids : []);
      setApiToken('');
      setShowToken(false);
      if (data.last_tested_at === null) {
        setTestResult(null);
      }
      toast.success(t('paperless.saveSuccess'));
      if (data.base_url && data.has_token) {
        loadTags();
      }
      if (onConnectionChange) {
        await onConnectionChange();
      }
    } catch (err) {
      setValidationError(getLocalizedErrorMessage(err, 'paperless.saveFailed'));
    } finally {
      setIsSaving(false);
    }
  };

  const handleConfirmDisconnect = async () => {
    try {
      await api.deleteAdminPaperlessConnection();
      testRequestIdRef.current += 1;
      setIsTesting(false);
      setIsEnabled(false);
      setUserToggledEnabled(false);
      setBaseUrl('');
      setApiToken('');
      setHasToken(false);
      setDefaultTagIds([]);
      setAvailableTags([]);
      setTestResult(null);
      setValidationError('');
      setIsDisconnectOpen(false);
      toast.success(t('paperless.disconnectSuccess'));
      if (onConnectionChange) {
        await onConnectionChange();
      }
    } catch {
      // Handled by global api interceptor
    }
  };

  if (isLoading) {
    return (
      <div className="rounded-lg border bg-card p-5">
        <Skeleton className="mb-3 h-5 w-48" />
        <Skeleton className="mb-4 h-4 w-80" />
        <Skeleton className="h-10 w-full" />
      </div>
    );
  }

  if (loadError) {
    return (
      <div className="rounded-lg border bg-card p-5 shadow-sm">
        <div className="mb-3">
          <h4 id="paperless-settings-heading" className="text-base font-semibold">
            {t('paperless.adminCardTitle')}
          </h4>
          <p className="mt-1 text-sm text-muted-foreground">
            {t('paperless.adminCardSubtitle')}
          </p>
        </div>
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{loadError}</span>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={fetchConfig}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
            {t('common.retry')}
          </Button>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-lg border bg-card p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h4 id="paperless-settings-heading" className="text-base font-semibold">
            {t('paperless.adminCardTitle')}
          </h4>
          <p className="mt-1 text-sm text-muted-foreground">
            {t('paperless.adminCardSubtitle')}
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Switch
            id="paperless-enabled"
            checked={isEnabled}
            onCheckedChange={(checked) => {
              setUserToggledEnabled(true);
              setIsEnabled(checked);
              setValidationError('');
            }}
            disabled={isSaving}
            aria-label={t('paperless.enableLabel')}
          />
          <Label htmlFor="paperless-enabled" className="cursor-pointer text-sm font-medium">
            {isEnabled ? t('admin.enabled') : t('admin.disabled')}
          </Label>
        </div>
      </div>

      <form
        onSubmit={handleSubmit}
        aria-labelledby="paperless-settings-heading"
        className="space-y-4"
        noValidate
      >
        <div className="space-y-1.5">
          <Label htmlFor="paperless-base-url">{t('paperless.baseUrlLabel')}</Label>
          <Input
            id="paperless-base-url"
            name="base_url"
            type="url"
            value={baseUrl}
            onChange={(e) => {
              const nextUrl = e.target.value;
              setBaseUrl(nextUrl);
              testRequestIdRef.current += 1;
              setIsTesting(false);
              setTestResult(null);
              if (!hasToken && !userToggledEnabled && nextUrl.trim() && apiToken.trim()) {
                setIsEnabled(true);
              }
              if (validationError) setValidationError('');
            }}
            placeholder={t('paperless.baseUrlPlaceholder')}
            autoComplete="url"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-describedby="paperless-base-url-help"
            aria-invalid={Boolean(validationError && !baseUrl.trim())}
            disabled={isSaving}
          />
          <p id="paperless-base-url-help" className="text-xs text-muted-foreground">
            {t('paperless.baseUrlHelp')}
          </p>
        </div>

        <div className="space-y-1.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <Label htmlFor="paperless-api-token">{t('paperless.apiTokenLabel')}</Label>
            {hasToken && (
              <Badge variant="outline" className="text-xs font-normal text-emerald-700 dark:text-emerald-300">
                {t('paperless.tokenSavedBadge')}
              </Badge>
            )}
          </div>
          <div className="flex gap-2">
            <Input
              id="paperless-api-token"
              name="api_token"
              type={showToken ? 'text' : 'password'}
              value={apiToken}
              onChange={(e) => {
                const nextToken = e.target.value;
                setApiToken(nextToken);
                testRequestIdRef.current += 1;
                setIsTesting(false);
                setTestResult(null);
                if (!hasToken && !userToggledEnabled && baseUrl.trim() && nextToken.trim()) {
                  setIsEnabled(true);
                }
                if (validationError) setValidationError('');
              }}
              placeholder={
                hasToken
                  ? t('paperless.apiTokenSavedPlaceholder')
                  : t('paperless.apiTokenPlaceholder')
              }
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              aria-describedby="paperless-token-help"
              disabled={isSaving}
            />
            <Button
              type="button"
              variant="outline"
              size="icon"
              onClick={() => setShowToken((prev) => !prev)}
              aria-pressed={showToken}
              aria-label={showToken ? t('common.hide') : t('common.show')}
              title={showToken ? t('common.hide') : t('common.show')}
            >
              {showToken ? (
                <EyeOff className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Eye className="h-4 w-4" aria-hidden="true" />
              )}
            </Button>
          </div>
          <p id="paperless-token-help" className="text-xs text-muted-foreground">
            {t('paperless.teamServiceAccountTip')}
          </p>
        </div>

        {hasToken && baseUrl.trim() && (
          <fieldset className="space-y-2 rounded-md border bg-muted/20 p-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <legend className="text-sm font-medium">{t('paperless.defaultTagsLabel')}</legend>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={loadTags}
                disabled={isLoadingTags}
                className="h-7 px-2 text-xs"
              >
                <RefreshCw
                  className={`mr-1 h-3.5 w-3.5 ${isLoadingTags ? 'animate-spin' : ''}`}
                  aria-hidden="true"
                />
                {t('paperless.reloadTags')}
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">{t('paperless.defaultTagsHelp')}</p>

            {availableTags.length > 6 && (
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
              />
            )}

            {isLoadingTags ? (
              <div className="flex items-center gap-2 py-2 text-xs text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                {t('paperless.loadingOptions')}
              </div>
            ) : tagsLoadError ? (
              <p role="alert" className="text-xs text-destructive">
                {tagsLoadError}
              </p>
            ) : availableTags.length === 0 && unavailableTagIds.length === 0 ? (
              <p className="text-xs text-muted-foreground">{t('paperless.noTagsFound')}</p>
            ) : (
              <div className="flex max-h-36 flex-wrap gap-2 overflow-y-auto pt-1">
                {unavailableTagIds.map((tagId) => {
                  const checkboxId = `paperless-default-tag-${tagId}`;
                  return (
                    <label
                      key={tagId}
                      htmlFor={checkboxId}
                      className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-amber-300 bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/30 dark:text-amber-200"
                    >
                      <input
                        id={checkboxId}
                        type="checkbox"
                        checked
                        disabled={isSaving}
                        onChange={() => handleToggleTag(tagId)}
                        className="h-3.5 w-3.5 accent-primary"
                      />
                      <span>#{tagId}</span>
                    </label>
                  );
                })}
                {filteredTags.map((tag) => {
                  const checked = defaultTagIds.includes(tag.id);
                  const checkboxId = `paperless-default-tag-${tag.id}`;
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
                        disabled={isSaving}
                        onChange={() => handleToggleTag(tag.id)}
                        className="h-3.5 w-3.5 accent-primary"
                      />
                      <span>{tag.name}</span>
                    </label>
                  );
                })}
              </div>
            )}
          </fieldset>
        )}

        {validationError && (
          <p role="alert" className="text-xs text-destructive">
            {validationError}
          </p>
        )}

        {testResult && (
          <div
            role="status"
            aria-live="polite"
            className={`flex items-start gap-2 rounded-md border px-3 py-2 text-xs ${
              testResult.ok
                ? 'border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200'
                : 'border-destructive/30 bg-destructive/10 text-destructive'
            }`}
          >
            {testResult.ok ? (
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            ) : (
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
            )}
            <span>{testResult.detail}</span>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-2 border-t pt-3">
          <div>
            {(hasToken || baseUrl.trim()) && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="text-destructive hover:bg-destructive/10 hover:text-destructive"
                onClick={() => setIsDisconnectOpen(true)}
                disabled={isSaving || isTesting}
              >
                <Trash2 className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
                {t('paperless.disconnectButton')}
              </Button>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleTestConnection}
              disabled={isSaving || isTesting}
            >
              {isTesting ? (
                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              ) : (
                <PlugZap className="mr-1.5 h-3.5 w-3.5" aria-hidden="true" />
              )}
              {t('paperless.testConnectionButton')}
            </Button>
            <Button type="submit" size="sm" disabled={isSaving || isTesting}>
              {isSaving ? (
                <>
                  <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                  {t('common.saving')}
                </>
              ) : (
                t('common.save')
              )}
            </Button>
          </div>
        </div>
      </form>

      <ConfirmationDialog
        isOpen={isDisconnectOpen}
        onOpenChange={setIsDisconnectOpen}
        onConfirm={handleConfirmDisconnect}
        title={t('paperless.disconnectDialogTitle')}
        description={t('paperless.disconnectDialogDesc')}
        confirmText={t('paperless.disconnectConfirmButton')}
        variant="destructive"
      />
    </div>
  );
}
