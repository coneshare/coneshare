import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Eye, EyeOff } from 'lucide-react';
import { Button } from '../ui/Button';
import { Input } from '../ui/Input';
import { Label } from '../ui/Label';
import { Switch } from '../ui/Switch';
import { Textarea } from '../ui/Textarea';
import {
  CLOUD_PROVIDERS,
  getSettingDescription,
  getSettingLabel,
  getSettingUnit,
  isSecretKey,
} from './adminSettingsConfig';

export function SettingRow({
  setting,
  value,
  error,
  isDirty,
  disabled,
  onChange,
  compact = false,
}) {
  const { t, i18n } = useTranslation();
  const [showSecret, setShowSecret] = useState(false);

  const isCloudProvidersList = setting.key === 'ENABLED_CLOUD_PROVIDERS';
  const isBoolean = setting.value_type === 'bool';
  const isInteger = setting.value_type === 'int';
  const isJson = setting.value_type === 'json';
  const isEmail = setting.key === 'EMAIL_ARCHIVE_BCC_ADDRESS';
  const isUrl = setting.key === 'NEXT_CLOUD_HOST';
  const isSecret = !isJson && setting.value_type === 'string' && isSecretKey(setting.key);

  const inputId = `admin-setting-${setting.key.toLowerCase()}`;
  const helpId = `${inputId}-help`;
  const errorId = `${inputId}-error`;
  const label = getSettingLabel(t, i18n, setting.key);
  const description = getSettingDescription(t, i18n, setting);
  const unit = getSettingUnit(t, setting.key);

  const describedBy = [description ? helpId : null, error ? errorId : null]
    .filter(Boolean)
    .join(' ') || undefined;

  if (isCloudProvidersList) {
    const selected = Array.isArray(value) ? value : [];
    const toggleProvider = (providerId) => {
      const next = selected.includes(providerId)
        ? selected.filter((id) => id !== providerId)
        : [...selected, providerId];
      onChange(setting.key, next);
    };
    return (
      <div className="space-y-2 py-3 first:pt-0 last:pb-0">
        <div className="flex items-center gap-2">
          <span title={setting.key} className="text-sm font-medium text-foreground">
            {label}
          </span>
          {isDirty && (
            <span
              className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary"
              aria-label={t('admin.unsaved')}
            />
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {CLOUD_PROVIDERS.map((provider) => {
            const checked = selected.includes(provider.id);
            const checkboxId = `${inputId}-${provider.id}`;
            return (
              <label
                key={provider.id}
                htmlFor={checkboxId}
                className={`inline-flex cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-xs transition-colors ${
                  checked
                    ? 'border-primary bg-primary/10 font-medium text-foreground'
                    : 'border-border bg-background text-muted-foreground hover:bg-muted/50'
                }`}
              >
                <input
                  id={checkboxId}
                  type="checkbox"
                  checked={checked}
                  disabled={disabled}
                  onChange={() => toggleProvider(provider.id)}
                  className="h-3.5 w-3.5 accent-primary"
                />
                <span>{provider.name}</span>
              </label>
            );
          })}
        </div>
        {description && (
          <p id={helpId} className="text-xs leading-relaxed text-muted-foreground">
            {description}
          </p>
        )}
      </div>
    );
  }

  if (isBoolean) {
    return (
      <div className="flex items-start justify-between gap-4 py-3 first:pt-0 last:pb-0">
        <div className="min-w-0 space-y-0.5">
          <div className="flex items-center gap-2">
            <Label
              htmlFor={inputId}
              title={setting.key}
              className="cursor-pointer text-sm font-medium text-foreground"
            >
              {label}
            </Label>
            {isDirty && (
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary"
                aria-label={t('admin.unsaved')}
              />
            )}
          </div>
          {description && (
            <p id={helpId} className="text-xs leading-relaxed text-muted-foreground">
              {description}
            </p>
          )}
          {error && (
            <p id={errorId} role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </div>
        <Switch
          id={inputId}
          name={setting.key}
          checked={Boolean(value)}
          onCheckedChange={(checked) => onChange(setting.key, Boolean(checked))}
          disabled={disabled}
          aria-describedby={describedBy}
          className="mt-0.5 shrink-0"
        />
      </div>
    );
  }

  if (isInteger) {
    return (
      <div className="flex flex-col gap-2 py-3 first:pt-0 last:pb-0 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
        <div className="min-w-0 space-y-0.5">
          <div className="flex items-center gap-2">
            <Label
              htmlFor={inputId}
              title={setting.key}
              className="text-sm font-medium text-foreground"
            >
              {label}
            </Label>
            {isDirty && (
              <span
                className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary"
                aria-label={t('admin.unsaved')}
              />
            )}
          </div>
          {description && (
            <p id={helpId} className="text-xs leading-relaxed text-muted-foreground">
              {description}
            </p>
          )}
          {error && (
            <p id={errorId} role="alert" className="text-xs text-destructive">
              {error}
            </p>
          )}
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Input
            id={inputId}
            name={setting.key}
            type="number"
            inputMode="numeric"
            value={value ?? ''}
            disabled={disabled}
            aria-describedby={describedBy}
            aria-invalid={Boolean(error)}
            onChange={(e) => onChange(setting.key, e.target.value)}
            className="h-9 w-28 text-right font-mono text-sm"
          />
          {unit && (
            <span className="min-w-[2.5rem] text-xs text-muted-foreground">{unit}</span>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className={compact ? 'space-y-1.5' : 'space-y-1.5 py-3 first:pt-0 last:pb-0'}>
      <div className="flex items-center gap-2">
        <Label
          htmlFor={inputId}
          title={setting.key}
          className="text-sm font-medium text-foreground"
        >
          {label}
        </Label>
        {isDirty && (
          <span
            className="h-1.5 w-1.5 shrink-0 rounded-full bg-primary"
            aria-label={t('admin.unsaved')}
          />
        )}
      </div>

      {isJson ? (
        <Textarea
          id={inputId}
          name={setting.key}
          value={value ?? ''}
          onChange={(e) => onChange(setting.key, e.target.value)}
          rows={5}
          disabled={disabled}
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-describedby={describedBy}
          aria-invalid={Boolean(error)}
          className="font-mono text-xs"
        />
      ) : isSecret ? (
        <div className="flex gap-2">
          <Input
            id={inputId}
            name={setting.key}
            type={showSecret ? 'text' : 'password'}
            value={value ?? ''}
            disabled={disabled}
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-describedby={describedBy}
            aria-invalid={Boolean(error)}
            onChange={(e) => onChange(setting.key, e.target.value)}
            className="h-9 font-mono text-sm"
          />
          <Button
            type="button"
            variant="outline"
            size="icon"
            className="h-9 w-9 shrink-0"
            onClick={() => setShowSecret((prev) => !prev)}
            disabled={disabled}
            aria-pressed={showSecret}
            aria-label={showSecret ? t('common.hide') : t('common.show')}
            title={showSecret ? t('common.hide') : t('common.show')}
          >
            {showSecret ? (
              <EyeOff className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Eye className="h-4 w-4" aria-hidden="true" />
            )}
          </Button>
        </div>
      ) : (
        <Input
          id={inputId}
          name={setting.key}
          type={isEmail ? 'email' : isUrl ? 'url' : 'text'}
          value={value ?? ''}
          disabled={disabled}
          autoComplete={isEmail ? 'email' : isUrl ? 'url' : 'off'}
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          placeholder={isEmail ? t('admin.archiveBccPlaceholder') : undefined}
          aria-describedby={describedBy}
          aria-invalid={Boolean(error)}
          onChange={(e) => onChange(setting.key, e.target.value)}
          className="h-9 font-mono text-sm"
        />
      )}

      {description && (
        <p id={helpId} className="text-xs leading-relaxed text-muted-foreground">
          {description}
        </p>
      )}

      {isEmail && (
        <p className="rounded-md border border-amber-200 bg-amber-50/70 px-3 py-2 text-xs text-amber-900 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200">
          {t('admin.archiveBccSecurityNotice')}
        </p>
      )}

      {error && (
        <p id={errorId} role="alert" className="text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}
