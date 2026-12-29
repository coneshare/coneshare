/**
 * Linear-time, non-backtracking glob matcher for `*` wildcards (case-insensitive).
 * Splits on `*` and matches literal segments sequentially via `indexOf`, avoiding
 * RegExp catastrophic backtracking (ReDoS) on repeated or separated `*`.
 */
function matchGlobCaseInsensitive(text, pattern) {
  const s = text.toLowerCase();
  const parts = pattern.toLowerCase().split('*');
  if (parts.length === 1) return s === parts[0];

  const first = parts[0];
  const last = parts[parts.length - 1];
  if (!s.startsWith(first) || !s.endsWith(last)) return false;

  let pos = first.length;
  const endLimit = s.length - last.length;
  if (pos > endLimit) return false;

  for (let i = 1; i < parts.length - 1; i += 1) {
    if (!parts[i]) continue;
    const found = s.indexOf(parts[i], pos);
    if (found === -1 || found + parts[i].length > endLimit) return false;
    pos = found + parts[i].length;
  }

  return true;
}

export function emailMatchesAllowlist(email, patterns) {
  const candidate = (email || '').trim().toLowerCase();
  if (!candidate || !Array.isArray(patterns) || patterns.length === 0) return false;
  return patterns.some((raw) => {
    if (typeof raw !== 'string') return false;
    let normalized = raw.trim().toLowerCase();
    if (!normalized) return false;
    if (normalized.startsWith('@')) {
      normalized = `*${normalized}`;
    }
    return matchGlobCaseInsensitive(candidate, normalized);
  });
}

export function getEmailSendDisabledReason(target, user, t) {
  if (user?.direct_email_sharing_enabled === false) {
    return t('sendEmail.disabledByAdmin');
  }
  if (user?.email_configured === false) {
    return t('sendEmail.smtpNotConfigured');
  }
  if (!target?.is_active) {
    return t('sendEmail.inactiveTarget');
  }
  if (target?.expires_at && new Date(target.expires_at) <= new Date()) {
    return t('sendEmail.expiredTarget');
  }
  return null;
}
