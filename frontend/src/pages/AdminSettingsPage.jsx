import { useCallback, useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import { Loader2, Search } from 'lucide-react';
import { AdminNav } from '../components/admin/AdminNav';
import { CloudIntegrationsSection } from '../components/admin/CloudIntegrationsSection';
import { PaperlessIntegrationCard } from '../components/admin/PaperlessIntegrationCard';
import { SettingRow } from '../components/admin/SettingRow';
import {
  CLOUD_KEYS,
  EMAIL_KEYS,
  EMAIL_SETTING_KEYS,
  GENERAL_SUBSECTIONS,
  TAB_BY_SETTING_KEY,
  getSettingDescription,
  getSettingLabel,
  humanizeKey,
  isSettingDirty,
  toDraftValue,
  validateAndParseDraft,
} from '../components/admin/adminSettingsConfig';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { Skeleton } from '../components/ui/Skeleton';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '../components/ui/Tabs';
import { useUser } from '../contexts/UserProvider';
import * as api from '../services/api';

const VALID_TABS = new Set(['general', 'email', 'integrations', 'other']);

function SettingsSkeleton() {
  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <Skeleton className="h-9 w-28" />
        <Skeleton className="h-9 w-28" />
        <Skeleton className="h-9 w-28" />
      </div>
      <div className="rounded-lg border bg-card p-5">
        <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
          <div className="space-y-4">
            <Skeleton className="h-5 w-36" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
          <div className="space-y-4">
            <Skeleton className="h-5 w-36" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
            <Skeleton className="h-12 w-full" />
          </div>
        </div>
      </div>
    </div>
  );
}

function SaveActionBar({ dirtyCount, isSaving, onReset, t }) {
  return (
    <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t pt-4">
      <div className="text-xs text-muted-foreground" role="status" aria-live="polite">
        {dirtyCount > 0 ? t('admin.unsavedCount', { count: dirtyCount }) : ''}
      </div>
      <div className="flex items-center gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={onReset}
          disabled={dirtyCount === 0 || isSaving}
        >
          {t('admin.reset')}
        </Button>
        <Button type="submit" size="sm" disabled={dirtyCount === 0 || isSaving}>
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
  );
}

export function AdminSettingsPage() {
  const { t, i18n } = useTranslation();
  const [searchParams, setSearchParams] = useSearchParams();
  const userContext = useUser();
  const refreshUser = userContext?.refreshUser;

  const [settings, setSettings] = useState([]);
  const [drafts, setDrafts] = useState({});
  const [errors, setErrors] = useState({});
  const [isLoading, setIsLoading] = useState(true);
  const [savingScope, setSavingScope] = useState(null);
  const [searchQuery, setSearchQuery] = useState('');

  const tabParam = searchParams.get('tab');
  const [hasVisitedIntegrations, setHasVisitedIntegrations] = useState(
    tabParam === 'integrations'
  );

  useEffect(() => {
    if (tabParam === 'integrations') {
      setHasVisitedIntegrations(true);
    }
  }, [tabParam]);

  useEffect(() => {
    let active = true;
    const fetchSettings = async () => {
      try {
        const response = await api.getAdminSettings();
        if (!active) return;
        const list = Array.isArray(response?.data) ? response.data : [];
        setSettings(list);
        const initialDrafts = {};
        list.forEach((item) => {
          initialDrafts[item.key] = toDraftValue(item);
        });
        setDrafts(initialDrafts);
      } catch {
        // Error toast is handled by the global interceptor
      } finally {
        if (active) setIsLoading(false);
      }
    };
    fetchSettings();
    return () => {
      active = false;
    };
  }, []);

  const settingsByKey = useMemo(() => {
    const map = {};
    settings.forEach((item) => {
      map[item.key] = item;
    });
    return map;
  }, [settings]);

  const otherSettings = useMemo(
    () => settings.filter((item) => !TAB_BY_SETTING_KEY[item.key]),
    [settings]
  );

  const generalKeys = useMemo(
    () => GENERAL_SUBSECTIONS.flatMap((section) => section.keys).filter((k) => Boolean(settingsByKey[k])),
    [settingsByKey]
  );
  const emailKeys = useMemo(
    () => EMAIL_KEYS.filter((k) => Boolean(settingsByKey[k])),
    [settingsByKey]
  );
  const cloudKeys = useMemo(
    () => CLOUD_KEYS.filter((k) => Boolean(settingsByKey[k])),
    [settingsByKey]
  );
  const otherKeys = useMemo(() => otherSettings.map((item) => item.key), [otherSettings]);

  const getDirtyKeys = useCallback(
    (keys) =>
      keys.filter((key) => {
        const setting = settingsByKey[key];
        return setting ? isSettingDirty(setting, drafts[key]) : false;
      }),
    [settingsByKey, drafts]
  );

  const generalDirtyKeys = useMemo(() => getDirtyKeys(generalKeys), [getDirtyKeys, generalKeys]);
  const emailDirtyKeys = useMemo(() => getDirtyKeys(emailKeys), [getDirtyKeys, emailKeys]);
  const cloudDirtyKeys = useMemo(() => getDirtyKeys(cloudKeys), [getDirtyKeys, cloudKeys]);
  const otherDirtyKeys = useMemo(() => getDirtyKeys(otherKeys), [getDirtyKeys, otherKeys]);

  const handleTabChange = (nextTab) => {
    if (nextTab === 'integrations') {
      setHasVisitedIntegrations(true);
    }
    const nextParams = new URLSearchParams(searchParams);
    if (nextTab === 'general') {
      nextParams.delete('tab');
    } else {
      nextParams.set('tab', nextTab);
    }
    setSearchParams(nextParams, { replace: true });
  };

  const handleFieldChange = useCallback((key, nextValue) => {
    setDrafts((prev) => ({ ...prev, [key]: nextValue }));
    setErrors((prev) => {
      if (!prev[key]) return prev;
      const next = { ...prev };
      delete next[key];
      return next;
    });
  }, []);

  const handleResetKeys = useCallback(
    (keys) => {
      setDrafts((prev) => {
        const next = { ...prev };
        keys.forEach((key) => {
          const setting = settingsByKey[key];
          if (setting) next[key] = toDraftValue(setting);
        });
        return next;
      });
      setErrors((prev) => {
        const next = { ...prev };
        keys.forEach((key) => {
          delete next[key];
        });
        return next;
      });
    },
    [settingsByKey]
  );

  const handleSaveKeys = useCallback(
    async (scope, keys) => {
      const dirtyKeys = getDirtyKeys(keys);
      if (dirtyKeys.length === 0) return;

      const parsedPayloads = [];
      const nextErrors = {};
      for (const key of dirtyKeys) {
        const setting = settingsByKey[key];
        if (!setting) continue;
        const result = validateAndParseDraft(setting, drafts[key], t);
        if (!result.ok) {
          nextErrors[key] = result.error;
        } else {
          parsedPayloads.push({ setting, value: result.value });
        }
      }

      if (Object.keys(nextErrors).length > 0) {
        setErrors((prev) => ({ ...prev, ...nextErrors }));
        const firstInvalidKey = Object.keys(nextErrors)[0];
        const invalidEl = document.getElementById(`admin-setting-${firstInvalidKey.toLowerCase()}`);
        invalidEl?.focus();
        return;
      }

      setSavingScope(scope);
      try {
        const settled = await Promise.allSettled(
          parsedPayloads.map(async ({ setting, value }) => {
            const response = await api.updateAdminSetting(setting.key, value);
            return { key: setting.key, data: response.data };
          })
        );

        const updatedByKey = {};
        let emailUpdated = false;
        settled.forEach((entry) => {
          if (entry.status === 'fulfilled') {
            updatedByKey[entry.value.key] = entry.value.data;
            if (EMAIL_SETTING_KEYS.has(entry.value.key)) {
              emailUpdated = true;
            }
          }
        });

        const savedKeys = Object.keys(updatedByKey);
        if (savedKeys.length > 0) {
          setSettings((prev) =>
            prev.map((item) => {
              const updated = updatedByKey[item.key];
              if (!updated) return item;
              return {
                ...item,
                value: updated.value,
                raw_value: updated.raw_value ?? item.raw_value,
                value_type: updated.value_type ?? item.value_type,
              };
            })
          );
          setDrafts((prev) => {
            const next = { ...prev };
            savedKeys.forEach((key) => {
              const existing = settingsByKey[key];
              const updated = updatedByKey[key];
              if (existing) {
                next[key] = toDraftValue({ ...existing, value: updated.value });
              }
            });
            return next;
          });
          setErrors((prev) => {
            const next = { ...prev };
            savedKeys.forEach((key) => delete next[key]);
            return next;
          });

          if (emailUpdated && refreshUser) {
            await refreshUser();
          }

          if (savedKeys.length === 1) {
            toast.success(
              t('admin.savedSetting', { name: getSettingLabel(t, i18n, savedKeys[0]) })
            );
          } else {
            toast.success(t('admin.savedSettingsCount', { count: savedKeys.length }));
          }
        }
      } finally {
        setSavingScope(null);
      }
    },
    [drafts, getDirtyKeys, i18n, refreshUser, settingsByKey, t]
  );

  const trimmedQuery = searchQuery.trim().toLowerCase();
  const isSearching = trimmedQuery.length > 0;

  const filteredSettings = useMemo(() => {
    if (!isSearching) return [];
    return settings.filter((setting) => {
      const label = getSettingLabel(t, i18n, setting.key).toLowerCase();
      const desc = getSettingDescription(t, i18n, setting).toLowerCase();
      return (
        setting.key.toLowerCase().includes(trimmedQuery) ||
        humanizeKey(setting.key).toLowerCase().includes(trimmedQuery) ||
        label.includes(trimmedQuery) ||
        desc.includes(trimmedQuery)
      );
    });
  }, [i18n, isSearching, settings, t, trimmedQuery]);

  const showPaperlessInSearch = useMemo(() => {
    if (!isSearching) return false;
    return (
      'paperless'.includes(trimmedQuery) ||
      'paperless-ngx'.includes(trimmedQuery) ||
      'archive'.includes(trimmedQuery) ||
      'archiving'.includes(trimmedQuery) ||
      t('paperless.adminGroupTitle').toLowerCase().includes(trimmedQuery) ||
      t('paperless.adminCardTitle').toLowerCase().includes(trimmedQuery)
    );
  }, [isSearching, t, trimmedQuery]);

  const searchSettingKeys = useMemo(
    () => filteredSettings.map((item) => item.key),
    [filteredSettings]
  );
  const searchDirtyKeys = useMemo(
    () => getDirtyKeys(searchSettingKeys),
    [getDirtyKeys, searchSettingKeys]
  );

  const leftGeneralSubsections = GENERAL_SUBSECTIONS.filter(
    (section) => section.column === 'left' && section.keys.some((key) => Boolean(settingsByKey[key]))
  );
  const rightGeneralSubsections = GENERAL_SUBSECTIONS.filter(
    (section) => section.column === 'right' && section.keys.some((key) => Boolean(settingsByKey[key]))
  );

  const renderSubsection = (section) => {
    const sectionSettings = section.keys.map((key) => settingsByKey[key]).filter(Boolean);
    if (sectionSettings.length === 0) return null;
    return (
      <div key={section.key} className="space-y-2">
        <div className="border-b pb-2">
          <h3 className="text-sm font-semibold text-foreground">{t(section.titleKey)}</h3>
          <p className="text-xs text-muted-foreground">{t(section.helpKey)}</p>
        </div>
        <div className="divide-y">
          {sectionSettings.map((setting) => (
            <SettingRow
              key={setting.key}
              setting={setting}
              value={drafts[setting.key]}
              error={errors[setting.key]}
              isDirty={isSettingDirty(setting, drafts[setting.key])}
              disabled={savingScope === 'general'}
              onChange={handleFieldChange}
            />
          ))}
        </div>
      </div>
    );
  };

  const resolvedTab =
    tabParam && VALID_TABS.has(tabParam) && (tabParam !== 'other' || otherSettings.length > 0)
      ? tabParam
      : 'general';

  return (
    <div className="container mx-auto py-6">
      <AdminNav />
      <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h2 className="text-2xl font-bold">{t('admin.appSettings')}</h2>
          <p className="mt-1 text-sm text-muted-foreground">{t('admin.appSettingsSubtitle')}</p>
        </div>
        <div role="search" className="relative w-full sm:w-72">
          <Search
            className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground"
            aria-hidden="true"
          />
          <Input
            type="search"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder={t('admin.searchSettings')}
            aria-label={t('admin.searchSettings')}
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            className="pl-9"
          />
        </div>
      </div>

      {isLoading ? (
        <SettingsSkeleton />
      ) : isSearching ? (
        filteredSettings.length === 0 && !showPaperlessInSearch ? (
          <div className="rounded-lg border bg-card p-8 text-center text-sm text-muted-foreground">
            {t('admin.noSettingsMatch')}
          </div>
        ) : (
          <div className="space-y-6">
            {filteredSettings.length > 0 && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSaveKeys('search', searchSettingKeys);
                }}
                aria-label={t('admin.searchSettings')}
                noValidate
                className="rounded-lg border bg-card p-5 shadow-sm"
              >
                <div className="divide-y">
                  {filteredSettings.map((setting) => (
                    <SettingRow
                      key={setting.key}
                      setting={setting}
                      value={drafts[setting.key]}
                      error={errors[setting.key]}
                      isDirty={isSettingDirty(setting, drafts[setting.key])}
                      disabled={savingScope === 'search'}
                      onChange={handleFieldChange}
                    />
                  ))}
                </div>
                <SaveActionBar
                  dirtyCount={searchDirtyKeys.length}
                  isSaving={savingScope === 'search'}
                  onReset={() => handleResetKeys(searchSettingKeys)}
                  t={t}
                />
              </form>
            )}
            {showPaperlessInSearch && (
              <PaperlessIntegrationCard onConnectionChange={refreshUser} />
            )}
          </div>
        )
      ) : (
        <Tabs value={resolvedTab} onValueChange={handleTabChange} className="space-y-4">
          <TabsList className="h-auto flex-wrap justify-start gap-1">
            <TabsTrigger value="general" className="gap-1.5">
              <span>{t('admin.tabGeneral')}</span>
              {generalDirtyKeys.length > 0 && (
                <span className="h-1.5 w-1.5 rounded-full bg-primary" aria-label={t('admin.unsaved')} />
              )}
            </TabsTrigger>
            <TabsTrigger value="email" className="gap-1.5">
              <span>{t('admin.groupEmail')}</span>
              {emailDirtyKeys.length > 0 && (
                <span className="h-1.5 w-1.5 rounded-full bg-primary" aria-label={t('admin.unsaved')} />
              )}
            </TabsTrigger>
            <TabsTrigger value="integrations" className="gap-1.5">
              <span>{t('admin.tabIntegrations')}</span>
              {cloudDirtyKeys.length > 0 && (
                <span className="h-1.5 w-1.5 rounded-full bg-primary" aria-label={t('admin.unsaved')} />
              )}
            </TabsTrigger>
            {otherSettings.length > 0 && (
              <TabsTrigger value="other" className="gap-1.5">
                <span>{t('admin.groupOther')}</span>
                {otherDirtyKeys.length > 0 && (
                  <span className="h-1.5 w-1.5 rounded-full bg-primary" aria-label={t('admin.unsaved')} />
                )}
              </TabsTrigger>
            )}
          </TabsList>

          <TabsContent value="general">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSaveKeys('general', generalKeys);
              }}
              aria-label={t('admin.tabGeneral')}
              noValidate
              className="rounded-lg border bg-card p-5 shadow-sm"
            >
              <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
                <div className="space-y-6">
                  {leftGeneralSubsections.map(renderSubsection)}
                </div>
                <div className="space-y-6">
                  {rightGeneralSubsections.map(renderSubsection)}
                </div>
              </div>
              <SaveActionBar
                dirtyCount={generalDirtyKeys.length}
                isSaving={savingScope === 'general'}
                onReset={() => handleResetKeys(generalKeys)}
                t={t}
              />
            </form>
          </TabsContent>

          <TabsContent value="email">
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleSaveKeys('email', emailKeys);
              }}
              aria-labelledby="email-settings-heading"
              noValidate
              className="rounded-lg border bg-card p-5 shadow-sm"
            >
              <div className="mb-4 border-b pb-3">
                <h3 id="email-settings-heading" className="text-base font-semibold text-foreground">
                  {t('admin.groupEmail')}
                </h3>
                <p className="mt-1 text-sm text-muted-foreground">{t('admin.groupEmailHelp')}</p>
              </div>
              <div className="divide-y">
                {emailKeys.map((key) => {
                  const setting = settingsByKey[key];
                  if (!setting) return null;
                  return (
                    <SettingRow
                      key={key}
                      setting={setting}
                      value={drafts[key]}
                      error={errors[key]}
                      isDirty={isSettingDirty(setting, drafts[key])}
                      disabled={savingScope === 'email'}
                      onChange={handleFieldChange}
                    />
                  );
                })}
              </div>
              <SaveActionBar
                dirtyCount={emailDirtyKeys.length}
                isSaving={savingScope === 'email'}
                onReset={() => handleResetKeys(emailKeys)}
                t={t}
              />
            </form>
          </TabsContent>

          <TabsContent
            value="integrations"
            forceMount={hasVisitedIntegrations || undefined}
            className="space-y-6 data-[state=inactive]:hidden"
          >
            {hasVisitedIntegrations && (
              <>
                <CloudIntegrationsSection
                  settingsByKey={settingsByKey}
                  drafts={drafts}
                  errors={errors}
                  dirtyKeys={cloudDirtyKeys}
                  isSaving={savingScope === 'integrations'}
                  onChange={handleFieldChange}
                  onReset={() => handleResetKeys(cloudKeys)}
                  onSave={() => handleSaveKeys('integrations', cloudKeys)}
                />
                <PaperlessIntegrationCard onConnectionChange={refreshUser} />
              </>
            )}
          </TabsContent>

          {otherSettings.length > 0 && (
            <TabsContent value="other">
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  handleSaveKeys('other', otherKeys);
                }}
                aria-labelledby="other-settings-heading"
                noValidate
                className="rounded-lg border bg-card p-5 shadow-sm"
              >
                <div className="mb-4 border-b pb-3">
                  <h3 id="other-settings-heading" className="text-base font-semibold text-foreground">
                    {t('admin.groupOther')}
                  </h3>
                  <p className="mt-1 text-sm text-muted-foreground">{t('admin.groupOtherHelp')}</p>
                </div>
                <div className="divide-y">
                  {otherSettings.map((setting) => (
                    <SettingRow
                      key={setting.key}
                      setting={setting}
                      value={drafts[setting.key]}
                      error={errors[setting.key]}
                      isDirty={isSettingDirty(setting, drafts[setting.key])}
                      disabled={savingScope === 'other'}
                      onChange={handleFieldChange}
                    />
                  ))}
                </div>
                <SaveActionBar
                  dirtyCount={otherDirtyKeys.length}
                  isSaving={savingScope === 'other'}
                  onReset={() => handleResetKeys(otherKeys)}
                  t={t}
                />
              </form>
            </TabsContent>
          )}
        </Tabs>
      )}
    </div>
  );
}
