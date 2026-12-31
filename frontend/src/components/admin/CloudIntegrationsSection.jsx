import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { ChevronRight, Loader2 } from 'lucide-react';
import { Button } from '../ui/Button';
import { Label } from '../ui/Label';
import { Switch } from '../ui/Switch';
import { SettingRow } from './SettingRow';
import { CLOUD_PROVIDERS, isSettingDirty } from './adminSettingsConfig';

export function CloudIntegrationsSection({
  settingsByKey,
  drafts,
  errors,
  dirtyKeys,
  isSaving,
  onChange,
  onReset,
  onSave,
}) {
  const { t } = useTranslation();
  const hasMappingError = Boolean(errors.CLOUD_IMPORT_FOLDER_MAPPING);
  const [isMappingOpen, setIsMappingOpen] = useState(false);

  useEffect(() => {
    if (hasMappingError) {
      setIsMappingOpen(true);
    }
  }, [hasMappingError]);

  const enabledProvidersSetting = settingsByKey.ENABLED_CLOUD_PROVIDERS;
  const folderMappingSetting = settingsByKey.CLOUD_IMPORT_FOLDER_MAPPING;
  const enabledProviders = Array.isArray(drafts.ENABLED_CLOUD_PROVIDERS)
    ? drafts.ENABLED_CLOUD_PROVIDERS
    : Array.isArray(enabledProvidersSetting?.value)
    ? enabledProvidersSetting.value
    : [];

  const availableProviders = CLOUD_PROVIDERS.filter((provider) =>
    provider.keys.some((key) => Boolean(settingsByKey[key]))
  );

  if (!enabledProvidersSetting && availableProviders.length === 0 && !folderMappingSetting) {
    return null;
  }

  const handleToggleProvider = (providerId, checked) => {
    const next = checked
      ? Array.from(new Set([...enabledProviders, providerId]))
      : enabledProviders.filter((id) => id !== providerId);
    onChange('ENABLED_CLOUD_PROVIDERS', next);
  };

  const sectionDirtyCount = dirtyKeys.length;

  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSave();
      }}
      aria-labelledby="cloud-integrations-heading"
      noValidate
      className="rounded-lg border bg-card p-5 shadow-sm"
    >
      <div className="mb-4">
        <h4 id="cloud-integrations-heading" className="text-base font-semibold text-foreground">
          {t('admin.groupCloud')}
        </h4>
        <p className="mt-1 text-sm text-muted-foreground">{t('admin.groupCloudHelp')}</p>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        {availableProviders.map((provider) => {
          const isProviderEnabled = enabledProviders.includes(provider.id);
          const switchId = `cloud-provider-toggle-${provider.id}`;
          const headingId = `cloud-provider-heading-${provider.id}`;
          return (
            <section
              key={provider.id}
              aria-labelledby={headingId}
              className="flex flex-col rounded-md border bg-muted/20 p-4"
            >
              <div className="mb-3 flex items-center justify-between gap-2 border-b pb-3">
                <h5 id={headingId} className="text-sm font-semibold text-foreground">
                  {provider.name}
                </h5>
                {enabledProvidersSetting && (
                  <div className="flex items-center gap-2">
                    <Label htmlFor={switchId} className="sr-only">
                      {provider.name}
                    </Label>
                    <Switch
                      id={switchId}
                      checked={isProviderEnabled}
                      onCheckedChange={(checked) => handleToggleProvider(provider.id, Boolean(checked))}
                      disabled={isSaving}
                    />
                  </div>
                )}
              </div>

              <div className="space-y-3">
                {provider.keys.map((key) => {
                  const setting = settingsByKey[key];
                  if (!setting) return null;
                  return (
                    <SettingRow
                      key={key}
                      setting={setting}
                      value={drafts[key]}
                      error={errors[key]}
                      isDirty={isSettingDirty(setting, drafts[key])}
                      disabled={isSaving}
                      onChange={onChange}
                      compact
                    />
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>

      {folderMappingSetting && (
        <details
          open={isMappingOpen}
          className="group mt-4 rounded-md border bg-muted/10 px-4 py-3"
        >
          <summary
            onClick={(e) => {
              e.preventDefault();
              setIsMappingOpen((prev) => !prev);
            }}
            className="flex cursor-pointer list-none items-center gap-2 text-sm font-medium text-foreground [&::-webkit-details-marker]:hidden"
          >
            <ChevronRight
              className="h-4 w-4 text-muted-foreground transition-transform group-open:rotate-90"
              aria-hidden="true"
            />
            <span>{t('admin.advancedCloudMapping')}</span>
            {isSettingDirty(folderMappingSetting, drafts.CLOUD_IMPORT_FOLDER_MAPPING) && (
              <span
                className="h-1.5 w-1.5 rounded-full bg-primary"
                aria-label={t('admin.unsaved')}
              />
            )}
          </summary>
          <div className="mt-3">
            <SettingRow
              setting={folderMappingSetting}
              value={drafts.CLOUD_IMPORT_FOLDER_MAPPING}
              error={errors.CLOUD_IMPORT_FOLDER_MAPPING}
              isDirty={isSettingDirty(folderMappingSetting, drafts.CLOUD_IMPORT_FOLDER_MAPPING)}
              disabled={isSaving}
              onChange={onChange}
              compact
            />
          </div>
        </details>
      )}

      <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t pt-4">
        <div className="text-xs text-muted-foreground" role="status" aria-live="polite">
          {sectionDirtyCount > 0 ? t('admin.unsavedCount', { count: sectionDirtyCount }) : ''}
        </div>
        <div className="flex items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onReset}
            disabled={sectionDirtyCount === 0 || isSaving}
          >
            {t('admin.reset')}
          </Button>
          <Button
            type="submit"
            size="sm"
            disabled={sectionDirtyCount === 0 || isSaving}
          >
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
  );
}
