import { useState } from "react";
import { cn } from "../../lib/utils";
import { ArrowRight, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Progress } from "../ui/Progress";
import { Skeleton } from "../ui/Skeleton";
import NavUser from "./NavUser";
import { useSidebar } from "./SidebarProvider";
import { formatBytes } from "../../lib/formatters";
import { useUser } from "../../contexts/UserProvider";
import {
  APP_DISPLAY_VERSION,
  SIDEBAR_DISPLAY_VERSION,
  WHATS_NEW,
  getWhatsNewUrl,
} from "../../lib/constants";

function readWhatsNewDismissed() {
  try {
    return window.localStorage.getItem(WHATS_NEW.storageKey) === "1";
  } catch {
    return false;
  }
}

function SidebarFooter({ displayVersion = SIDEBAR_DISPLAY_VERSION, isMobile = false } = {}) {
  const { t, i18n } = useTranslation();
  const {
    isCollapsed,
    isWhatsNewDismissed: sharedWhatsNewDismissed,
    dismissWhatsNew: sharedDismissWhatsNew,
  } = useSidebar();
  const { user } = useUser();
  const [localWhatsNewDismissed, setLocalWhatsNewDismissed] = useState(readWhatsNewDismissed);
  const collapsed = isMobile ? false : isCollapsed;
  const isWhatsNewDismissed = sharedWhatsNewDismissed ?? localWhatsNewDismissed;

  const handleDismissWhatsNew = () => {
    if (sharedDismissWhatsNew) {
      sharedDismissWhatsNew();
      return;
    }
    try {
      window.localStorage.setItem(WHATS_NEW.storageKey, "1");
    } catch {
      // Ignore storage errors in restricted browsing contexts
    }
    setLocalWhatsNewDismissed(true);
  };

  const releaseNoteUrl = getWhatsNewUrl(i18n.language);
  const versionTitle =
    APP_DISPLAY_VERSION && displayVersion !== `ver-${APP_DISPLAY_VERSION}`
      ? `${t('nav.viewReleaseNotes')} (${APP_DISPLAY_VERSION})`
      : t('nav.viewReleaseNotes');

  const quotaMB = user?.file_size_quota_mb || 0;
  const usageBytes = user?.total_document_size || 0;
  const quotaBytes = quotaMB * 1024 * 1024;
  const usagePercentage = quotaMB > 0 ? (usageBytes / quotaBytes) * 100 : 0;

  return (
    <div className="mt-auto flex flex-col gap-4 p-2">
      {user && !collapsed && !isWhatsNewDismissed && (
        <div className="relative rounded-lg border border-gray-200 bg-white/80 transition-colors hover:border-gray-300 hover:bg-white dark:border-gray-700/80 dark:bg-gray-800/60 dark:hover:border-gray-600 dark:hover:bg-gray-800">
          <a
            href={releaseNoteUrl}
            target="_blank"
            rel="noopener noreferrer"
            onClick={handleDismissWhatsNew}
            className="group block rounded-lg px-3 py-2.5 pr-8"
          >
            <div className="text-xs font-medium text-gray-900 dark:text-gray-100">
              {t('nav.whatsNewTitle', { version: WHATS_NEW.version })}
            </div>
            <div className="mt-0.5 flex items-center gap-1 text-xs text-gray-500 transition-colors group-hover:text-gray-700 dark:text-gray-400 dark:group-hover:text-gray-200">
              <span>{t('nav.whatsNewSubtitle')}</span>
              <ArrowRight
                className="h-3 w-3 shrink-0 transition-transform group-hover:translate-x-0.5"
                aria-hidden="true"
              />
            </div>
          </a>
          <button
            type="button"
            onClick={handleDismissWhatsNew}
            aria-label={t('nav.whatsNewDismiss')}
            className="absolute right-1.5 top-1.5 rounded p-1 text-gray-400 transition-colors hover:bg-gray-100 hover:text-gray-600 dark:text-gray-500 dark:hover:bg-gray-700 dark:hover:text-gray-300"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </div>
      )}
      {user ? (
        <div className={cn("px-2 text-xs", collapsed && "hidden")}>
          <div className="mb-2 flex justify-between font-medium text-muted-foreground">
            <span>{t('nav.usedQuota', { size: formatBytes(usageBytes) })}</span>
            {quotaMB > 0 ? (
              <span>{formatBytes(quotaBytes, 0)}</span>
            ) : (
              <span>{t('nav.unlimited')}</span>
            )}
          </div>
          <Progress value={usagePercentage} className="h-2" />
        </div>
      ) : (
        <div className={cn("px-2 text-xs space-y-2", collapsed && "hidden")}>
          <div className="flex justify-between items-center">
            <Skeleton className="h-3.5 w-24" />
            <Skeleton className="h-3.5 w-12" />
          </div>
          <Skeleton className="h-2 w-full rounded-full" />
        </div>
      )}
      {displayVersion && (
        <div className={cn("px-2 text-xs", collapsed && "hidden")}>
          <a
            href={releaseNoteUrl}
            target="_blank"
            rel="noopener noreferrer"
            title={versionTitle}
            className="inline-block text-gray-500 transition-colors hover:text-gray-900 hover:underline dark:text-gray-400 dark:hover:text-gray-100"
          >
            {displayVersion}
          </a>
        </div>
      )}
      <NavUser isMobile={isMobile} />
    </div>
  );
}
export default SidebarFooter;
