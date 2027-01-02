import { MessageCircle, Lock, ShieldCheck, Download, ChevronDown } from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { Button } from '../ui/Button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/DropdownMenu';
import { LanguagePicker } from '../common/LanguagePicker';

export function DocumentViewerHeader({
  documentName,
  brandName,
  brandLogoUrl,
  brandWebsiteUrl,
  isQnaEnabled = false,
  isQnaOpen = false,
  onToggleQna,
  qnaButtonLabel = 'Q&A',
  qnaText = null,
  qnaThreadCount = 0,
  hasViewSession = false,
  isWatermarked = false,
  isNdaProtected = false,
  isDownloadAllAllowed = false,
  isDownloadingAll = false,
  onDownloadAll,
  downloadAllButtonLabel = null,
  downloadMenu = null,
}) {
  const { t } = useTranslation();
  const resolvedQnaText = qnaText ?? t('qna.title', { defaultValue: 'Q&A' });
  const resolvedDownloadLabel = downloadAllButtonLabel ?? t('viewer.downloadAll');
  const hasDownloadMenu = Boolean(downloadMenu && Array.isArray(downloadMenu.options) && downloadMenu.options.length > 0);
  const isSecondaryDownloadMenu = downloadMenu?.variant === 'secondary';

  return (
    <header className="flex h-14 flex-shrink-0 items-center justify-between border-b border-gray-200/80 bg-white px-3 sm:px-6 shadow-xs z-20">
      {/* Left: Brand Logo */}
      <div className="flex items-center gap-3 min-w-0">
        <a
          href={brandWebsiteUrl || "/"}
          target={brandWebsiteUrl ? "_blank" : undefined}
          rel={brandWebsiteUrl ? "noopener noreferrer" : undefined}
          className="flex items-center gap-2 rounded-md font-semibold hover:opacity-80 transition-opacity"
          style={{ color: 'var(--viewer-primary, #111827)' }}
        >
          {brandLogoUrl && (
            <img src={brandLogoUrl} alt={`${brandName} logo`} className="h-6 w-6 object-contain" />
          )}
          <span className="truncate max-w-[120px] sm:max-w-[200px] text-sm sm:text-base">{brandName}</span>
        </a>
      </div>

      {/* Center: Document Title & Security Capsule */}
      {documentName && (
        <div className="mx-2 sm:mx-4 flex-1 min-w-0 max-w-xs sm:max-w-md md:max-w-lg lg:max-w-xl flex items-center justify-center gap-2">
          <h1
            className="truncate text-xs sm:text-sm font-medium"
            style={{ color: 'var(--viewer-primary, #374151)' }}
            title={documentName}
          >
            {documentName}
          </h1>
          {isWatermarked && (
            <span
              data-testid="header-watermarked-badge"
              className="hidden lg:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-gray-100 dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-gray-200/60 dark:border-zinc-700/60 text-[11px] font-medium shrink-0"
              title={t('viewer.watermarked')}
            >
              <Lock className="h-3 w-3 text-gray-500 dark:text-gray-400" aria-hidden="true" />
              <span>{t('viewer.watermarked')}</span>
            </span>
          )}
          {isNdaProtected && (
            <span
              data-testid="header-nda-badge"
              className="hidden lg:inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-gray-100 dark:bg-zinc-800 text-gray-600 dark:text-gray-300 border border-gray-200/60 dark:border-zinc-700/60 text-[11px] font-medium shrink-0"
              title={t('viewer.ndaActive')}
            >
              <ShieldCheck className="h-3 w-3 text-gray-500 dark:text-gray-400" aria-hidden="true" />
              <span>{t('viewer.ndaActive')}</span>
            </span>
          )}
        </div>
      )}

      {/* Right: Download, Q&A Toggle, and LanguagePicker */}
      <div className="flex shrink-0 items-center gap-2 sm:gap-3">
        {hasDownloadMenu ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button
                type="button"
                variant={isSecondaryDownloadMenu ? 'outline' : 'default'}
                size="sm"
                className={
                  isSecondaryDownloadMenu
                    ? 'h-8 px-2.5 sm:px-3 text-xs font-medium gap-1.5 shrink-0 rounded-lg border-gray-200 bg-white text-gray-700 hover:bg-gray-100 data-[state=open]:bg-gray-100 data-[state=open]:text-gray-900 transition-colors'
                    : 'h-8 px-2.5 sm:px-3 text-xs font-medium gap-1.5 shrink-0 rounded-lg bg-gray-950 hover:bg-gray-800 data-[state=open]:bg-gray-800 text-white shadow-xs transition-all'
                }
                disabled={isDownloadingAll}
                aria-label={downloadMenu.label}
                title={downloadMenu.label}
              >
                <Download className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                <span className="hidden sm:inline">{downloadMenu.label}</span>
                <ChevronDown className="h-3 w-3 opacity-75 shrink-0" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-72 p-1.5">
              {downloadMenu.options.map((option) => {
                const OptionIcon = option.icon || Download;
                return (
                  <div key={option.id}>
                    <DropdownMenuItem
                      onSelect={option.onSelect}
                      className="flex items-start gap-2.5 rounded-md px-2.5 py-2 cursor-pointer"
                    >
                      <OptionIcon className="mt-0.5 h-4 w-4 shrink-0 text-gray-500" aria-hidden="true" />
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-medium text-gray-900 leading-tight">
                          {option.label}
                        </div>
                        {option.description && (
                          <div className="mt-0.5 text-xs text-gray-500 truncate" title={option.description}>
                            {option.description}
                          </div>
                        )}
                      </div>
                    </DropdownMenuItem>
                    {option.dividerAfter && (
                      <hr aria-hidden="true" className="my-1 border-gray-100" />
                    )}
                  </div>
                );
              })}
              {downloadMenu.note && (
                <>
                  <hr aria-hidden="true" className="my-1.5 border-gray-100" />
                  <p className="px-2.5 py-1 text-[11px] leading-relaxed text-gray-500">
                    {downloadMenu.note}
                  </p>
                </>
              )}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : isDownloadAllAllowed ? (
          <Button
            type="button"
            size="sm"
            className="h-8 px-3 text-xs font-medium gap-1.5 shrink-0 rounded-lg bg-gray-950 hover:bg-gray-800 text-white shadow-xs transition-all"
            onClick={onDownloadAll}
            disabled={isDownloadingAll}
            aria-label={resolvedDownloadLabel}
            title={resolvedDownloadLabel}
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            <span className="hidden sm:inline">{resolvedDownloadLabel}</span>
          </Button>
        ) : null}

        {isQnaEnabled && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            aria-pressed={isQnaOpen}
            className={`h-8 rounded-full px-2.5 text-xs transition-colors border-gray-200 ${
              isQnaOpen ? 'bg-gray-100 text-gray-900 font-medium' : 'text-gray-700 hover:bg-gray-100'
            }`}
            onClick={onToggleQna}
            disabled={!hasViewSession}
            aria-label={qnaButtonLabel}
            title={qnaButtonLabel}
          >
            <MessageCircle className="h-3.5 w-3.5" />
            <span className="ml-1.5 hidden font-semibold sm:inline">{resolvedQnaText}</span>
            {qnaThreadCount > 0 && (
              <span
                className="ml-1.5 inline-flex min-w-4 items-center justify-center rounded-full bg-primary px-1 text-[10px] font-semibold text-primary-foreground"
                aria-hidden="true"
              >
                {qnaThreadCount}
              </span>
            )}
          </Button>
        )}

        <div className="flex items-center">
          <LanguagePicker />
        </div>
      </div>
    </header>
  );
}
