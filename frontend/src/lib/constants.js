export const ROOT_FOLDER_NAME = '__root__';

const appVersion = import.meta.env.VITE_APP_VERSION?.trim();
const gitSha = import.meta.env.VITE_GIT_SHA?.trim();

export const APP_DISPLAY_VERSION = appVersion
  ? (gitSha ? `${appVersion}-${gitSha.slice(0, 10)}` : appVersion)
  : (gitSha ? `dev-${gitSha.slice(0, 10)}` : null);

const SEMVER_PATTERN = /^v?(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)$/;

export function formatSidebarVersion(version, sha) {
  const trimmedVersion = version?.trim();
  const trimmedSha = sha?.trim();

  if (trimmedVersion) {
    const match = trimmedVersion.match(SEMVER_PATTERN);
    if (match) {
      return `v${match[1]}`;
    }
  }

  const raw = trimmedVersion
    ? (trimmedSha ? `${trimmedVersion}-${trimmedSha.slice(0, 10)}` : trimmedVersion)
    : (trimmedSha ? `dev-${trimmedSha.slice(0, 10)}` : null);

  return raw ? `ver-${raw}` : null;
}

export const SIDEBAR_DISPLAY_VERSION = formatSidebarVersion(appVersion, gitSha);

export const WHATS_NEW = {
  version: '2.0',
  storageKey: 'dismissed_whats_new_v2.0',
  urls: {
    en: 'https://www.coneshare.com/blog/coneshare-v2-0-0-forwarded-session-tracking-folder-sync-multi-arch-mcp',
    zh: 'https://www.coneshare.com/zh/blog/coneshare-v2-0-0-forwarded-session-tracking-folder-sync-multi-arch-mcp',
  },
};

export function getWhatsNewUrl(language) {
  return language?.toLowerCase().startsWith('zh')
    ? WHATS_NEW.urls.zh
    : WHATS_NEW.urls.en;
}

export const SUPPORTED_LANGUAGES = [
  { code: 'en', name: 'English' },
  { code: 'zh-hans', name: '简体中文' },
  { code: 'ru', name: 'Русский' },
  { code: 'de', name: 'Deutsch' },
  { code: 'fr', name: 'Français' },
  { code: 'nl', name: 'Nederlands' },
];
