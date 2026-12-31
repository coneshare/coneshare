export const EMAIL_SETTING_KEYS = new Set([
  'ENABLE_DIRECT_EMAIL_SHARING',
  'MAX_EMAIL_INVITATION_RECIPIENTS',
  'EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA',
  'EMAIL_ARCHIVE_BCC_ADDRESS',
]);

export const SINGLE_EMAIL_RE = /^[^\s@,;]+@[^\s@,;]+\.[^\s@,;]{2,}$/;

export const GENERAL_SUBSECTIONS = [
  {
    key: 'security',
    column: 'left',
    titleKey: 'admin.groupSecurity',
    helpKey: 'admin.groupSecurityHelp',
    keys: ['ENABLE_PUBLIC_SIGNUP', 'FLATTEN_WATERMARKED_DOWNLOADS'],
  },
  {
    key: 'uploads',
    column: 'left',
    titleKey: 'admin.subgroupUploads',
    helpKey: 'admin.subgroupUploadsHelp',
    keys: ['FILE_SIZE_QUOTA_MB', 'MAX_FILES_PER_UPLOAD', 'CLOUD_IMPORT_MAX_SIZE_MB'],
  },
  {
    key: 'preview',
    column: 'right',
    titleKey: 'admin.subgroupPreview',
    helpKey: 'admin.subgroupPreviewHelp',
    keys: [
      'MAX_PREVIEW_FILE_SIZE_MB',
      'MAX_VIDEO_PREVIEW_SIZE_MB',
      'MAX_WATERMARK_FILE_SIZE_MB',
      'MAX_PREVIEW_PAGES',
    ],
  },
];

export const EMAIL_KEYS = [
  'ENABLE_DIRECT_EMAIL_SHARING',
  'MAX_EMAIL_INVITATION_RECIPIENTS',
  'EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA',
  'EMAIL_ARCHIVE_BCC_ADDRESS',
];

export const CLOUD_PROVIDERS = [
  {
    id: 'dropbox',
    name: 'Dropbox',
    keys: ['DROPBOX_APP_KEY', 'DROPBOX_APP_SECRET'],
  },
  {
    id: 'google_drive',
    name: 'Google Drive',
    keys: ['GOOGLE_DRIVE_CLIENT_ID', 'GOOGLE_DRIVE_CLIENT_SECRET'],
  },
  {
    id: 'nextcloud',
    name: 'Nextcloud',
    keys: ['NEXT_CLOUD_HOST', 'NEXT_CLOUD_CLIENT_ID', 'NEXT_CLOUD_CLIENT_SECRET'],
  },
];

export const CLOUD_KEYS = [
  'ENABLED_CLOUD_PROVIDERS',
  'CLOUD_IMPORT_FOLDER_MAPPING',
  ...CLOUD_PROVIDERS.flatMap((provider) => provider.keys),
];

export const TAB_BY_SETTING_KEY = {
  ...Object.fromEntries(
    GENERAL_SUBSECTIONS.flatMap((section) => section.keys.map((key) => [key, 'general']))
  ),
  ...Object.fromEntries(EMAIL_KEYS.map((key) => [key, 'email'])),
  ...Object.fromEntries(CLOUD_KEYS.map((key) => [key, 'integrations'])),
};

export const SETTING_UNIT_CONFIG = {
  MAX_PREVIEW_FILE_SIZE_MB: { literal: 'MB' },
  MAX_VIDEO_PREVIEW_SIZE_MB: { literal: 'MB' },
  MAX_WATERMARK_FILE_SIZE_MB: { literal: 'MB' },
  FILE_SIZE_QUOTA_MB: { literal: 'MB' },
  CLOUD_IMPORT_MAX_SIZE_MB: { literal: 'MB' },
  MAX_PREVIEW_PAGES: { i18nKey: 'admin.unitPages' },
  MAX_FILES_PER_UPLOAD: { i18nKey: 'admin.unitFiles' },
  MAX_EMAIL_INVITATION_RECIPIENTS: { i18nKey: 'admin.unitRecipients' },
  EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA: { i18nKey: 'admin.unitPerDay' },
};

export const SETTING_MIN_VALUES = {
  MAX_EMAIL_INVITATION_RECIPIENTS: 1,
};

export const humanizeKey = (key) =>
  key
    .toLowerCase()
    .split('_')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');

export const isSecretKey = (key) => key.includes('SECRET') || key.includes('KEY');

export const getSettingLabel = (t, i18n, key) => {
  const labelKey = `admin.settingLabels.${key}`;
  return i18n.exists(labelKey) ? t(labelKey) : humanizeKey(key);
};

export const getSettingDescription = (t, i18n, setting) => {
  const descKey = `admin.settingDescriptions.${setting.key}`;
  return i18n.exists(descKey) ? t(descKey) : setting.description || '';
};

export const getSettingUnit = (t, key) => {
  const config = SETTING_UNIT_CONFIG[key];
  if (!config) return '';
  return config.literal || t(config.i18nKey);
};

export const toDraftValue = (setting) => {
  if (setting.key === 'ENABLED_CLOUD_PROVIDERS') {
    return Array.isArray(setting.value) ? [...setting.value] : [];
  }
  if (setting.value_type === 'json') {
    return JSON.stringify(setting.value, null, 2);
  }
  if (setting.value_type === 'bool') {
    return Boolean(setting.value);
  }
  if (setting.value_type === 'int') {
    return setting.value === null || setting.value === undefined ? '' : String(setting.value);
  }
  return setting.value === null || setting.value === undefined ? '' : String(setting.value);
};

export const isSettingDirty = (setting, draftValue) => {
  if (draftValue === undefined) return false;
  if (setting.key === 'ENABLED_CLOUD_PROVIDERS') {
    const baseline = Array.isArray(setting.value) ? setting.value : [];
    const current = Array.isArray(draftValue) ? draftValue : [];
    return JSON.stringify(baseline) !== JSON.stringify(current);
  }
  if (setting.value_type === 'json') {
    return draftValue !== JSON.stringify(setting.value, null, 2);
  }
  if (setting.value_type === 'bool') {
    return Boolean(draftValue) !== Boolean(setting.value);
  }
  return String(draftValue) !== String(setting.value ?? '');
};

export const validateAndParseDraft = (setting, draftValue, t) => {
  if (setting.key === 'ENABLED_CLOUD_PROVIDERS') {
    return { ok: true, value: Array.isArray(draftValue) ? draftValue : [] };
  }
  if (setting.value_type === 'bool') {
    return { ok: true, value: Boolean(draftValue) };
  }
  if (setting.value_type === 'int') {
    const raw = String(draftValue ?? '').trim();
    if (raw === '' || !/^-?\d+$/.test(raw)) {
      return { ok: false, error: t('admin.invalidInteger') };
    }
    const num = Number(raw);
    const min = SETTING_MIN_VALUES[setting.key] ?? 0;
    if (!Number.isSafeInteger(num) || num < min) {
      return { ok: false, error: t('admin.invalidMinInteger', { min }) };
    }
    return { ok: true, value: num };
  }
  if (setting.value_type === 'json') {
    try {
      return { ok: true, value: JSON.parse(String(draftValue ?? '')) };
    } catch {
      return { ok: false, error: t('admin.invalidJson') };
    }
  }
  if (setting.key === 'EMAIL_ARCHIVE_BCC_ADDRESS') {
    const trimmed = String(draftValue ?? '').trim();
    if (trimmed && !SINGLE_EMAIL_RE.test(trimmed)) {
      return { ok: false, error: t('admin.invalidEmailAddress') };
    }
    return { ok: true, value: trimmed };
  }
  return { ok: true, value: String(draftValue ?? '') };
};
