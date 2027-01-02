import { useState, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import {
  ChevronLeft,
  ChevronRight,
  Download,
  Expand,
  Lock,
  Maximize,
  Minus,
  Plus,
  Printer,
  ChevronsLeft,
  ChevronsRight,
} from 'lucide-react';
import { Button } from '../ui/Button';

export function ViewerToolbar({
  // Page navigation
  currentPage,
  totalPages,
  onPageChange,

  // Zoom
  zoomLevel,
  isFitActive = false,
  onZoomIn,
  onZoomOut,
  onFitWidth,

  // Actions
  allowDownload,
  showDownloadAction = true,
  downloadUrl,
  downloadFileName,
  downloadDocumentId: _downloadDocumentId = null,
  viewId: _viewId,
  onFullScreen,
  onPrint,

  // Status
  isWatermarked = false,

  // Sibling controls (Optional)
  hasPrevSibling,
  hasNextSibling,
  onPrevSibling,
  onNextSibling,

  previewMode,
}) {
  const { t } = useTranslation();
  const toolbarRef = useRef(null);
  const [inputValue, setInputValue] = useState(currentPage.toString());

  // Synchronize local input state with currentPage
  useEffect(() => {
    setInputValue(currentPage.toString());
  }, [currentPage]);

  // Roving tabindex fallback when native focusgroup is unsupported.
  useEffect(() => {
    const bar = toolbarRef.current;
    if (!bar || typeof HTMLElement === 'undefined' || 'focusGroup' in HTMLElement.prototype) {
      return undefined;
    }

    const isControlVisible = (el) => {
      if (el.disabled || el.hidden) return false;
      if (typeof getComputedStyle === 'function' && getComputedStyle(el).display === 'none') {
        return false;
      }
      return true;
    };

    const getAllControls = () =>
      Array.from(bar.querySelectorAll('button'))
        .sort((a, b) => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));

    const getControls = () => getAllControls().filter(isControlVisible);

    const syncTabIndices = () => {
      const allControls = getAllControls();
      const visibleControls = allControls.filter(isControlVisible);
      allControls.forEach((el) => {
        if (!visibleControls.includes(el)) {
          el.tabIndex = -1;
        }
      });
      if (visibleControls.length === 0) return;

      const activeIndex = visibleControls.findIndex((el) => el.tabIndex === 0);
      const initialIndex = activeIndex >= 0 ? activeIndex : 0;
      visibleControls.forEach((el, idx) => {
        el.tabIndex = idx === initialIndex ? 0 : -1;
      });
    };

    syncTabIndices();

    const handleFocusIn = (event) => {
      const currentControls = getControls();
      if (!currentControls.includes(event.target)) return;
      currentControls.forEach((el) => {
        el.tabIndex = el === event.target ? 0 : -1;
      });
    };

    const handleKeyDown = (event) => {
      // Preserve native text caret movement inside the page-number input,
      // and let modified shortcuts (e.g. Alt+ArrowLeft/Right) bubble to the viewer.
      if (event.target?.tagName === 'INPUT' || event.altKey || event.ctrlKey || event.metaKey) {
        return;
      }

      const currentControls = getControls();
      const idx = currentControls.indexOf(event.target);
      if (idx === -1 || currentControls.length <= 1) return;

      const rtl = typeof getComputedStyle === 'function' && getComputedStyle(bar).direction === 'rtl';
      let nextIdx = null;
      if (event.key === 'ArrowRight') {
        nextIdx = (idx + (rtl ? -1 : 1) + currentControls.length) % currentControls.length;
      } else if (event.key === 'ArrowLeft') {
        nextIdx = (idx + (rtl ? 1 : -1) + currentControls.length) % currentControls.length;
      } else if (event.key === 'Home') {
        nextIdx = 0;
      } else if (event.key === 'End') {
        nextIdx = currentControls.length - 1;
      }

      if (nextIdx !== null) {
        event.preventDefault();
        event.stopPropagation();
        const nextControl = currentControls[nextIdx];
        currentControls.forEach((el, i) => {
          el.tabIndex = i === nextIdx ? 0 : -1;
        });
        nextControl?.focus();
      }
    };

    bar.addEventListener('focusin', handleFocusIn);
    bar.addEventListener('keydown', handleKeyDown);

    const mediaQuery =
      typeof window !== 'undefined' && typeof window.matchMedia === 'function'
        ? window.matchMedia('(min-width: 768px)')
        : null;
    if (mediaQuery) {
      if (typeof mediaQuery.addEventListener === 'function') {
        mediaQuery.addEventListener('change', syncTabIndices);
      } else if (typeof mediaQuery.addListener === 'function') {
        mediaQuery.addListener(syncTabIndices);
      }
    }

    return () => {
      bar.removeEventListener('focusin', handleFocusIn);
      bar.removeEventListener('keydown', handleKeyDown);
      if (mediaQuery) {
        if (typeof mediaQuery.removeEventListener === 'function') {
          mediaQuery.removeEventListener('change', syncTabIndices);
        } else if (typeof mediaQuery.removeListener === 'function') {
          mediaQuery.removeListener(syncTabIndices);
        }
      }
    };
  }, [currentPage, totalPages, zoomLevel, allowDownload, showDownloadAction, previewMode, hasPrevSibling, hasNextSibling]);

  const handleDownload = () => {
    if (downloadUrl) {
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.setAttribute('download', downloadFileName || '');
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
    }
  };

  const handleInputChange = (e) => {
    const val = e.target.value;
    if (/^\d*$/.test(val)) {
      setInputValue(val);
    }
  };

  const handleInputBlurOrSubmit = () => {
    const val = parseInt(inputValue, 10);
    if (!isNaN(val) && val >= 1 && val <= totalPages) {
      if (val !== currentPage) {
        onPageChange(val);
      } else {
        setInputValue(currentPage.toString());
      }
    } else {
      setInputValue(currentPage.toString());
    }
  };

  const handleKeyDown = (e) => {
    if (e.key === 'Enter') {
      handleInputBlurOrSubmit();
      e.target.blur();
    } else if (e.key === 'Escape') {
      setInputValue(currentPage.toString());
      e.target.blur();
    }
  };

  const showPageNav = previewMode !== 'spreadsheet' && previewMode !== 'markdown';
  const showSiblingNav = Boolean(onPrevSibling || onNextSibling);
  const showDownloadBtn = Boolean(allowDownload && showDownloadAction);
  const showPrintBtn = Boolean(allowDownload && onPrint && showPageNav);
  const hasActions = Boolean(showDownloadBtn || showPrintBtn || onFullScreen);
  const iconButtonClass =
    'min-h-7 min-w-7 h-7 w-7 rounded-lg text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-zinc-300 dark:hover:bg-zinc-800 dark:hover:text-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary,#111827)]';

  return (
    <div className="shrink-0 flex justify-center px-3 pt-2.5 pb-2 bg-slate-100/80 dark:bg-zinc-900/90 print:hidden">
      <div
        ref={toolbarRef}
        role="toolbar"
        aria-label={t('viewer.viewerToolbar')}
        {...{ focusgroup: 'toolbar wrap' }}
        className="viewer-toolbar-scroll flex max-w-full items-center gap-1 overflow-x-auto rounded-xl border border-slate-200/90 bg-white px-2 py-1 shadow-xs dark:border-zinc-700/80 dark:bg-zinc-900"
      >
        {/* Group 1: Page Navigation */}
        {showPageNav ? (
          <div role="group" aria-label={t('viewer.pageNavigation')} className="flex items-center gap-0.5 shrink-0">
            {onPrevSibling && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={onPrevSibling}
                disabled={!hasPrevSibling}
                aria-label={t('viewer.previousFile')}
                title={t('viewer.previousFile')}
                className={iconButtonClass}
              >
                <ChevronsLeft className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            )}

            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => onPageChange(currentPage - 1)}
              disabled={currentPage <= 1}
              aria-label={t('viewer.previousPage')}
              title={t('viewer.previousPage')}
              className={iconButtonClass}
            >
              <ChevronLeft className="h-3.5 w-3.5" aria-hidden="true" />
            </Button>

            <div className="flex items-center gap-1 px-0.5">
              <input
                type="text"
                inputMode="numeric"
                value={inputValue}
                onChange={handleInputChange}
                onBlur={handleInputBlurOrSubmit}
                onKeyDown={handleKeyDown}
                aria-label={t('viewer.pageNumber')}
                className="h-7 w-9 rounded-md border border-slate-200 bg-slate-50/80 py-0.5 text-center text-xs font-semibold tabular-nums text-slate-800 focus:border-slate-400 focus:bg-white focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--viewer-primary,#111827)] dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
              />
              <span className="text-xs font-medium tabular-nums text-slate-500 whitespace-nowrap select-none">
                / {totalPages}
              </span>
            </div>

            <Button
              type="button"
              variant="ghost"
              size="icon"
              onClick={() => onPageChange(currentPage + 1)}
              disabled={currentPage >= totalPages}
              aria-label={t('viewer.nextPage')}
              title={t('viewer.nextPage')}
              className={iconButtonClass}
            >
              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Button>

            {onNextSibling && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={onNextSibling}
                disabled={!hasNextSibling}
                aria-label={t('viewer.nextFile')}
                title={t('viewer.nextFile')}
                className={iconButtonClass}
              >
                <ChevronsRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            )}
          </div>
        ) : showSiblingNav ? (
          <div role="group" aria-label={t('viewer.pageNavigation')} className="flex items-center gap-0.5 shrink-0">
            {onPrevSibling && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={onPrevSibling}
                disabled={!hasPrevSibling}
                aria-label={t('viewer.previousFile')}
                title={t('viewer.previousFile')}
                className={iconButtonClass}
              >
                <ChevronsLeft className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            )}
            {onNextSibling && (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                onClick={onNextSibling}
                disabled={!hasNextSibling}
                aria-label={t('viewer.nextFile')}
                title={t('viewer.nextFile')}
                className={iconButtonClass}
              >
                <ChevronsRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Button>
            )}
          </div>
        ) : null}

        {(showPageNav || showSiblingNav) && (
          <span
            role="separator"
            aria-orientation="vertical"
            className="mx-1 h-4 border-l border-slate-200 dark:border-zinc-700 shrink-0"
          />
        )}

        {/* Group 2: Zoom Controls */}
        <div role="group" aria-label={t('viewer.zoomControls')} className="flex items-center gap-0.5 shrink-0">
          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onZoomOut}
            disabled={zoomLevel <= 0.35}
            aria-label={t('viewer.zoomOut')}
            title={t('viewer.zoomOut')}
            className={iconButtonClass}
          >
            <Minus className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>

          <span className="hidden min-w-[3.25rem] rounded-md bg-slate-100/80 px-1.5 py-0.5 text-center text-xs font-medium tabular-nums text-slate-700 dark:bg-zinc-800 dark:text-zinc-200 md:inline-block select-none">
            {Math.round(zoomLevel * 100)}%
          </span>

          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onZoomIn}
            disabled={zoomLevel >= 3.0}
            aria-label={t('viewer.zoomIn')}
            title={t('viewer.zoomIn')}
            className={iconButtonClass}
          >
            <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>

          <Button
            type="button"
            variant="ghost"
            size="icon"
            onClick={onFitWidth}
            aria-pressed={isFitActive}
            aria-label={t('viewer.fitToWidth')}
            title={t('viewer.fitToWidth')}
            className={`hidden md:inline-flex ${iconButtonClass} aria-pressed:bg-slate-200/80 aria-pressed:text-slate-900 dark:aria-pressed:bg-zinc-700 dark:aria-pressed:text-white`}
          >
            <Expand className="h-3.5 w-3.5" aria-hidden="true" />
          </Button>
        </div>

        {hasActions && (
          <>
            <span
              role="separator"
              aria-orientation="vertical"
              className="mx-1 h-4 border-l border-slate-200 dark:border-zinc-700 shrink-0"
            />

            {/* Group 3: Actions */}
            <div role="group" aria-label={t('viewer.documentActions')} className="flex items-center gap-0.5 shrink-0">
              {showDownloadBtn && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={handleDownload}
                  aria-label={t('viewer.downloadFile')}
                  title={t('viewer.downloadFile')}
                  className={iconButtonClass}
                >
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              )}

              {showPrintBtn && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={onPrint}
                  aria-label={t('viewer.printDocument')}
                  title={t('viewer.printDocument')}
                  className={`hidden md:inline-flex ${iconButtonClass}`}
                >
                  <Printer className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              )}

              {onFullScreen && (
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  onClick={onFullScreen}
                  aria-label={t('viewer.toggleFullscreen')}
                  title={t('viewer.toggleFullscreen')}
                  className={`hidden md:inline-flex ${iconButtonClass}`}
                >
                  <Maximize className="h-3.5 w-3.5" aria-hidden="true" />
                </Button>
              )}
            </div>
          </>
        )}

        {isWatermarked && (
          <>
            <span
              role="separator"
              aria-orientation="vertical"
              className="mx-1 hidden h-4 border-l border-slate-200 dark:border-zinc-700 sm:inline-block shrink-0"
            />
            <span
              data-testid="toolbar-watermarked-badge"
              className="hidden sm:inline-flex items-center gap-1 rounded-md bg-slate-100/80 px-2 py-1 text-[11px] font-medium text-slate-600 dark:bg-zinc-800 dark:text-zinc-300 shrink-0 select-none"
            >
              <Lock className="h-3 w-3 text-slate-500 dark:text-zinc-400" aria-hidden="true" />
              <span>{t('viewer.watermarked')}</span>
            </span>
          </>
        )}
      </div>
    </div>
  );
}
