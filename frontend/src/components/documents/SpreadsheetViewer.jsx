import React, { useState, useEffect, useRef, useMemo, useCallback, forwardRef, useImperativeHandle } from 'react';
import { useTranslation } from 'react-i18next';
import { Search, AlertTriangle, FileSpreadsheet, Loader2, ChevronUp, ChevronDown, X, RotateCcw } from 'lucide-react';
import axios from 'axios';
import { recordPageView } from '../../services/api';

/**
 * Generates an SVG watermark pattern matching PdfJsViewer / PreviewViewer style.
 */
function buildWatermarkSvg(text) {
  const safe = (text || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
  return `<svg xmlns="http://www.w3.org/2000/svg" width="340" height="180" viewBox="0 0 340 180">
    <text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle"
      transform="rotate(-25 170 90)" fill="#000000" font-family="system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif"
      font-size="14" font-weight="500" letter-spacing="0.5">${safe}</text>
  </svg>`;
}

const DEFAULT_ROW_HEIGHT = 28;
const DEFAULT_COL_WIDTH = 90;
const MIN_COL_WIDTH = 48;
const MAX_COL_WIDTH = 800;
const MAX_AUTO_FIT_WIDTH = 560;
const AUTO_FIT_PADDING = 24;
const HEADER_ROW_HEIGHT = 28;
const ROW_HEADER_WIDTH = 54;
const OVERSCAN_ROWS = 5;
const OVERSCAN_COLS = 3;
const BASE_CELL_FONT = "13px system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif";

let cachedMeasureCtx = null;
let measureCtxInitialized = false;

function getMeasureContext() {
  if (measureCtxInitialized) return cachedMeasureCtx;
  measureCtxInitialized = true;
  if (typeof document === 'undefined') return null;
  if (typeof navigator !== 'undefined' && /jsdom/i.test(navigator.userAgent)) {
    return null;
  }
  try {
    const canvas = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    if (ctx && typeof ctx.measureText === 'function') {
      ctx.font = BASE_CELL_FONT;
      cachedMeasureCtx = ctx;
    }
  } catch {
    cachedMeasureCtx = null;
  }
  return cachedMeasureCtx;
}

function estimateTextWidthFallback(line) {
  let width = 0;
  for (const ch of line) {
    const code = ch.codePointAt(0) || 0;
    if (
      (code >= 0x2e80 && code <= 0x9fff) ||
      (code >= 0xac00 && code <= 0xd7af) ||
      (code >= 0xf900 && code <= 0xfaff) ||
      (code >= 0xff00 && code <= 0xff60) ||
      (code >= 0xffe0 && code <= 0xffe6) ||
      (code >= 0x3000 && code <= 0x303f)
    ) {
      width += 13;
    } else if (code >= 0x1f000) {
      width += 15;
    } else {
      width += 7.8;
    }
  }
  return width;
}

function measureLineWidth(line) {
  if (!line) return 0;
  const ctx = getMeasureContext();
  if (ctx) {
    return ctx.measureText(line).width;
  }
  return estimateTextWidthFallback(line);
}

function getColumnLetter(index) {
  let n = index + 1;
  let result = '';
  while (n > 0) {
    const rem = (n - 1) % 26;
    result = String.fromCharCode(65 + rem) + result;
    n = Math.floor((n - 1) / 26);
  }
  return result;
}

export const SpreadsheetViewer = forwardRef(({
  spreadsheetUrl,
  title = 'Spreadsheet',
  viewId,
  dataroomVisitId,
  watermarkText = '',
  allowDownload = true,
  canCopy = null,
  zoomLevel = 1,
  documentData = null,
  onPageChange,
  onDocumentLoad,
  onZoomChange,
  onFitModeChange,
}, ref) => {
  const { t } = useTranslation();
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeSheetIndex, setActiveSheetIndex] = useState(0);
  const [selectedTarget, setSelectedTarget] = useState(null);
  const [isInspectorExpanded, setIsInspectorExpanded] = useState(false);
  const selectedCell = selectedTarget?.coord || null;
  const [searchQuery, setSearchQuery] = useState('');
  const [currentMatchIndex, setCurrentMatchIndex] = useState(0);
  const [scrollState, setScrollState] = useState({ top: 0, left: 0, viewportWidth: 800, viewportHeight: 600 });
  const [scrollContainer, setScrollContainer] = useState(null);
  const [headerRowEl, setHeaderRowEl] = useState(null);
  const [isFitMode, setIsFitMode] = useState(false);
  const [fitScale, setFitScale] = useState(1);
  const [customColWidths, setCustomColWidths] = useState({});
  const [resizingColIndex, setResizingColIndex] = useState(null);
  const resizeCleanupRef = useRef(null);

  useEffect(() => {
    return () => {
      resizeCleanupRef.current?.();
    };
  }, []);

  useEffect(() => {
    if (typeof onFitModeChange === 'function') {
      onFitModeChange(isFitMode);
    }
    return () => {
      if (typeof onFitModeChange === 'function') {
        onFitModeChange(false);
      }
    };
  }, [isFitMode, onFitModeChange]);

  const containerRef = useRef(null);
  const rootRef = useRef(null);
  const lastFitContextRef = useRef({ width: 0, height: 0, sheetIndex: null, sheetRef: null });

  const containerCallbackRef = useCallback((node) => {
    containerRef.current = node;
    setScrollContainer(node);
  }, []);
  const pendingInternalZoomRef = useRef(null);
  const timeOnSheetRef = useRef(0);
  const activeSheetRef = useRef(activeSheetIndex);
  activeSheetRef.current = activeSheetIndex;
  const dataroomVisitIdRef = useRef(dataroomVisitId);
  dataroomVisitIdRef.current = dataroomVisitId;
  const loadingRef = useRef(loading);
  loadingRef.current = loading;
  const errorRef = useRef(error);
  errorRef.current = error;
  const dataRef = useRef(data);
  dataRef.current = data;
  const intervalRef = useRef(null);
  const isInactiveRef = useRef(false);
  const inactivityTimerRef = useRef(null);

  // Resolved URL to fetch
  const urlToFetch = spreadsheetUrl || documentData?.spreadsheet_preview_url;

  useEffect(() => {
    if (!urlToFetch) {
      if (documentData && documentData.preview_mode !== 'spreadsheet') {
        setError(t('errors.unsupportedFormat', 'Document is not a spreadsheet.'));
      }
      return;
    }

    let isMounted = true;
    setLoading(true);
    setError(null);
    setSelectedTarget(null);
    setIsInspectorExpanded(false);
    setCustomColWidths({});
    resizeCleanupRef.current?.();
    lastFitContextRef.current = { width: 0, height: 0, sheetIndex: null, sheetRef: null };

    axios.get(urlToFetch)
      .then((res) => {
        if (isMounted) {
          setData(res.data);
          setActiveSheetIndex(res.data.active_sheet_index || 0);
          lastFitContextRef.current = { width: 0, height: 0, sheetIndex: null, sheetRef: null };
          setLoading(false);
          if (typeof onDocumentLoad === 'function' && res.data?.sheets?.length) {
            onDocumentLoad({ numPages: res.data.sheets.length });
          }
        }
      })
      .catch((err) => {
        if (isMounted) {
          setError(err.message || 'Failed to load spreadsheet preview.');
          setLoading(false);
        }
      });

    return () => {
      isMounted = false;
    };
  }, [urlToFetch, t, documentData]);

  // Track container viewport dimensions
  useEffect(() => {
    if (!scrollContainer) return;

    const updateSize = () => {
      setScrollState((prev) => ({
        ...prev,
        viewportWidth: scrollContainer.clientWidth || 800,
        viewportHeight: scrollContainer.clientHeight || 600,
      }));
    };

    updateSize();
    if (typeof ResizeObserver !== 'undefined') {
      const ro = new ResizeObserver(updateSize);
      ro.observe(scrollContainer);
      return () => ro.disconnect();
    }
  }, [scrollContainer]);

  const INACTIVITY_TIMEOUT = 60000;
  const handleActivity = useCallback(() => {
    isInactiveRef.current = false;
    clearTimeout(inactivityTimerRef.current);
    inactivityTimerRef.current = setTimeout(() => {
      isInactiveRef.current = true;
    }, INACTIVITY_TIMEOUT);
  }, []);

  const onScroll = useCallback((e) => {
    handleActivity();
    const target = e.currentTarget;
    setScrollState((prev) => ({
      ...prev,
      top: target.scrollTop,
      left: target.scrollLeft,
    }));
  }, [handleActivity]);

  const activeSheet = useMemo(() => {
    if (!data || !data.sheets || !data.sheets[activeSheetIndex]) return null;
    return data.sheets[activeSheetIndex];
  }, [data, activeSheetIndex]);

  // Compute fit scale based on active sheet content vs viewport dimensions
  const computeFitScale = useCallback((sheet = activeSheet, vpWidth = scrollState.viewportWidth, vpHeight = scrollState.viewportHeight) => {
    if (!sheet) return 1.0;
    const cols = sheet.columns || [];

    // Derive max populated row and column index from cells and merges
    let maxUsedCol = -1;
    let maxUsedRow = -1;

    if (sheet.cells) {
      for (const [key, cellData] of Object.entries(sheet.cells)) {
        if (cellData && cellData.v !== undefined && cellData.v !== null && String(cellData.v).trim() !== '') {
          const [rStr, cStr] = key.split(':');
          const r = parseInt(rStr, 10);
          const c = parseInt(cStr, 10);
          if (!isNaN(r) && r > maxUsedRow) maxUsedRow = r;
          if (!isNaN(c) && c > maxUsedCol) maxUsedCol = c;
        }
      }
    }

    if (sheet.merges && Array.isArray(sheet.merges)) {
      for (const m of sheet.merges) {
        if (m.end_row !== undefined && m.end_row > maxUsedRow) maxUsedRow = m.end_row;
        if (m.end_col !== undefined && m.end_col > maxUsedCol) maxUsedCol = m.end_col;
      }
    }

    // Fall back to declared dimensions if no cell content is detected
    const effectiveColCount = maxUsedCol >= 0 ? maxUsedCol + 1 : (cols.length || 1);
    const effectiveRowCount = maxUsedRow >= 0 ? maxUsedRow + 1 : (sheet.row_count || 1);

    let unscaledColsWidth = 0;
    for (let i = 0; i < effectiveColCount; i++) {
      unscaledColsWidth += (cols[i]?.width || DEFAULT_COL_WIDTH);
    }
    const unscaledGridWidth = ROW_HEADER_WIDTH + unscaledColsWidth;
    const unscaledGridHeight = HEADER_ROW_HEIGHT + (effectiveRowCount * DEFAULT_ROW_HEIGHT);

    // Padding safety margin (8px buffer inside scroll container)
    const availWidth = Math.max(100, vpWidth - 8);
    const availHeight = Math.max(100, vpHeight - 8);

    // Helpers to compute rendered dimensions mirroring discrete rendering constraints
    // (Math.max(38, ...) for row header, Math.max(18, ...) for row height, and per-column rounding).
    const getRenderedWidth = (s) => {
      const rhWidth = Math.max(38, Math.round(ROW_HEADER_WIDTH * s));
      let colsW = 0;
      for (let i = 0; i < effectiveColCount; i++) {
        colsW += Math.round((cols[i]?.width || DEFAULT_COL_WIDTH) * s);
      }
      return rhWidth + colsW;
    };

    const getRenderedHeight = (s) => {
      const hrHeight = Math.max(18, Math.round(HEADER_ROW_HEIGHT * s));
      const rHeight = Math.max(18, Math.round(DEFAULT_ROW_HEIGHT * s));
      return hrHeight + (effectiveRowCount * rHeight);
    };

    const scaleX = unscaledGridWidth > availWidth 
      ? availWidth / unscaledGridWidth 
      : 1.0;
    const scaleY = unscaledGridHeight > availHeight 
      ? availHeight / unscaledGridHeight 
      : 1.0;

    let targetScale = 1.0;
    if (unscaledGridWidth <= availWidth && unscaledGridHeight <= availHeight) {
      // Entire used range fits at 1.0, do not upscale excessively
      targetScale = 1.0;
    } else if (scaleY >= 0.6 && scaleY < scaleX && getRenderedHeight(scaleY) <= availHeight) {
      // Both dimensions fit comfortably without unreadable compression
      targetScale = scaleY;
    } else {
      // Scale to fit width, letting rows scroll vertically
      targetScale = scaleX;
    }

    // Use Math.floor to strictly avoid fractional pixel overflow and scrollbars
    let finalScale = Math.max(0.35, Math.floor(targetScale * 100) / 100);

    // Verify against actual rendered width; step down by 0.01 if discrete row header
    // floor (>= 38px) or per-column rounding causes rendered width to exceed available width
    while (finalScale > 0.35 && getRenderedWidth(finalScale) > availWidth) {
      finalScale = Math.round((finalScale - 0.01) * 100) / 100;
    }

    return Math.max(0.35, finalScale);
  }, [activeSheet, scrollState.viewportWidth, scrollState.viewportHeight]);

  // Toggle fit mode or toggle back to 100% actual size
  const handleToggleFit = useCallback((forceState) => {
    const shouldFit = typeof forceState === 'boolean' 
      ? forceState 
      : !isFitMode;

    if (shouldFit) {
      const calculated = computeFitScale();
      setIsFitMode(true);
      setFitScale(calculated);
      lastFitContextRef.current = {
        width: scrollState.viewportWidth,
        height: scrollState.viewportHeight,
        sheetIndex: activeSheetIndex,
        sheetRef: activeSheet,
      };
      pendingInternalZoomRef.current = calculated;
      if (typeof onZoomChange === 'function') {
        onZoomChange(calculated);
      }
      if (Math.abs((zoomLevel || 1) - calculated) < 0.01) {
        pendingInternalZoomRef.current = null;
      }
    } else {
      setIsFitMode(false);
      setFitScale(1);
      pendingInternalZoomRef.current = 1;
      if (typeof onZoomChange === 'function') {
        onZoomChange(1);
      }
      if (Math.abs((zoomLevel || 1) - 1) < 0.01) {
        pendingInternalZoomRef.current = null;
      }
    }
  }, [isFitMode, computeFitScale, onZoomChange, scrollState.viewportWidth, scrollState.viewportHeight, activeSheetIndex, activeSheet, zoomLevel]);

  // When external zoomLevel prop changes, exit fit mode if changed manually
  useEffect(() => {
    if (pendingInternalZoomRef.current !== null) {
      if (Math.abs(zoomLevel - pendingInternalZoomRef.current) < 0.01) {
        pendingInternalZoomRef.current = null;
        return;
      }
    }
    setIsFitMode(false);
  }, [zoomLevel]);

  // Responsive re-evaluation when viewport resizes or sheet switches during fit mode
  useEffect(() => {
    if (!isFitMode || !activeSheet) return;
    const last = lastFitContextRef.current;
    if (
      last.width === scrollState.viewportWidth &&
      last.height === scrollState.viewportHeight &&
      last.sheetIndex === activeSheetIndex &&
      last.sheetRef === activeSheet
    ) {
      return;
    }

    lastFitContextRef.current = {
      width: scrollState.viewportWidth,
      height: scrollState.viewportHeight,
      sheetIndex: activeSheetIndex,
      sheetRef: activeSheet,
    };

    const newScale = computeFitScale(activeSheet, scrollState.viewportWidth, scrollState.viewportHeight);
    setFitScale(newScale);
    pendingInternalZoomRef.current = newScale;
    if (typeof onZoomChange === 'function') {
      onZoomChange(newScale);
    }
  }, [isFitMode, activeSheet, activeSheetIndex, scrollState.viewportWidth, scrollState.viewportHeight, computeFitScale, onZoomChange]);

  // Scaled dimensions based on active mode (fitMode vs manual zoomLevel)
  const effectiveScale = isFitMode ? fitScale : (zoomLevel || 1);
  const scale = Math.max(0.35, Math.min(effectiveScale, 3.0));
  const rowHeight = Math.max(18, Math.round(DEFAULT_ROW_HEIGHT * scale));
  const rowHeaderWidth = Math.max(38, Math.round(ROW_HEADER_WIDTH * scale));
  const headerRowHeight = Math.max(18, Math.round(HEADER_ROW_HEIGHT * scale));

  // Column width calculations & cumulative offsets (padded with blank columns to fill viewport)
  const { columns, colOffsets, totalColsWidth } = useMemo(() => {
    if (!activeSheet) return { columns: [], colOffsets: [0], totalColsWidth: 0 };
    const dataColumns = activeSheet.columns || [];
    const sheetOverrides = customColWidths[activeSheetIndex];

    let contentColCount = dataColumns.length;
    if (sheetOverrides) {
      for (const k of Object.keys(sheetOverrides)) {
        const idx = parseInt(k, 10);
        if (!Number.isNaN(idx) && idx + 1 > contentColCount) {
          contentColCount = idx + 1;
        }
      }
    }

    let dataColsWidth = 0;
    for (let i = 0; i < contentColCount; i++) {
      const baseWidth = sheetOverrides?.[i] ?? dataColumns[i]?.width ?? DEFAULT_COL_WIDTH;
      dataColsWidth += Math.round(baseWidth * scale);
    }

    const availColsWidth = Math.max(0, scrollState.viewportWidth - rowHeaderWidth);
    const wrapperColsWidth = Math.max(availColsWidth, dataColsWidth);
    const blankColScaledWidth = Math.max(1, Math.round(DEFAULT_COL_WIDTH * scale));
    const extraCols =
      wrapperColsWidth > dataColsWidth
        ? Math.ceil((wrapperColsWidth - dataColsWidth) / blankColScaledWidth)
        : 0;
    const displayColCount = contentColCount + extraCols;

    const cols = [];
    const offsets = [0];
    let running = 0;
    for (let i = 0; i < displayColCount; i++) {
      const col =
        i < dataColumns.length
          ? dataColumns[i]
          : { name: getColumnLetter(i), width: DEFAULT_COL_WIDTH, isFiller: true };
      cols.push(col);
      const baseWidth = sheetOverrides?.[i] ?? col.width ?? DEFAULT_COL_WIDTH;
      const w = Math.round(baseWidth * scale);
      running += w;
      offsets.push(running);
    }

    return { columns: cols, colOffsets: offsets, totalColsWidth: wrapperColsWidth };
  }, [activeSheet, scale, customColWidths, activeSheetIndex, scrollState.viewportWidth, rowHeaderWidth]);

  const hasCustomColWidths = Boolean(
    customColWidths[activeSheetIndex] && Object.keys(customColWidths[activeSheetIndex]).length > 0
  );

  const dataRowCount = activeSheet?.row_count || 0;
  const dataGridHeight = dataRowCount * rowHeight;
  const availGridHeight = Math.max(0, scrollState.viewportHeight - headerRowHeight);
  const wrapperGridHeight = Math.max(availGridHeight, dataGridHeight);
  const extraRows =
    wrapperGridHeight > dataGridHeight
      ? Math.ceil((wrapperGridHeight - dataGridHeight) / rowHeight)
      : 0;
  const rowCount = dataRowCount + extraRows;
  const colCount = columns.length;
  const totalGridHeight = wrapperGridHeight;

  // Normalized merged cell ranges and O(1) lookup maps
  const { validMerges, mergeAnchorMap, coveredCellMap } = useMemo(() => {
    const merges = [];
    const anchorMap = new Map();
    const coveredMap = new Map();

    if (!activeSheet || !Array.isArray(activeSheet.merges) || rowCount <= 0 || colCount <= 0) {
      return { validMerges: merges, mergeAnchorMap: anchorMap, coveredCellMap: coveredMap };
    }

    for (const raw of activeSheet.merges) {
      if (!raw) continue;
      const startRowIdx = Number(raw.start_row);
      const startColIdx = Number(raw.start_col);
      const rawEndRow = Number(raw.end_row);
      const rawEndCol = Number(raw.end_col);

      if (
        !Number.isInteger(startRowIdx) ||
        !Number.isInteger(startColIdx) ||
        !Number.isInteger(rawEndRow) ||
        !Number.isInteger(rawEndCol) ||
        startRowIdx < 0 ||
        startColIdx < 0 ||
        rawEndRow < startRowIdx ||
        rawEndCol < startColIdx ||
        startRowIdx >= rowCount ||
        startColIdx >= colCount
      ) {
        continue;
      }

      const endRowIdx = Math.min(rawEndRow, rowCount - 1);
      const endColIdx = Math.min(rawEndCol, colCount - 1);
      if (startRowIdx === endRowIdx && startColIdx === endColIdx) {
        continue;
      }

      let hasOverlap = false;
      for (let r = startRowIdx; r <= endRowIdx && !hasOverlap; r++) {
        for (let c = startColIdx; c <= endColIdx; c++) {
          const k = `${r}:${c}`;
          if (anchorMap.has(k) || coveredMap.has(k)) {
            hasOverlap = true;
            break;
          }
        }
      }
      if (hasOverlap) continue;

      const normalized = {
        start_row: startRowIdx,
        start_col: startColIdx,
        end_row: endRowIdx,
        end_col: endColIdx,
      };
      merges.push(normalized);
      anchorMap.set(`${startRowIdx}:${startColIdx}`, normalized);
      for (let r = startRowIdx; r <= endRowIdx; r++) {
        for (let c = startColIdx; c <= endColIdx; c++) {
          if (r === startRowIdx && c === startColIdx) continue;
          coveredMap.set(`${r}:${c}`, normalized);
        }
      }
    }

    return { validMerges: merges, mergeAnchorMap: anchorMap, coveredCellMap: coveredMap };
  }, [activeSheet, rowCount, colCount]);

  // 2D Virtual Windowing: Calculate visible row & col ranges
  const { startRow, endRow, startCol, endCol } = useMemo(() => {
    const startR = Math.max(0, Math.floor(scrollState.top / rowHeight) - OVERSCAN_ROWS);
    const endR = Math.min(rowCount, Math.ceil((scrollState.top + scrollState.viewportHeight) / rowHeight) + OVERSCAN_ROWS);

    // Binary search for visible startCol and endCol
    let startC = 0;
    let endC = colCount;

    for (let i = 0; i < colCount; i++) {
      if (colOffsets[i + 1] >= scrollState.left) {
        startC = Math.max(0, i - OVERSCAN_COLS);
        break;
      }
    }

    const rightBound = scrollState.left + scrollState.viewportWidth;
    for (let i = startC; i < colCount; i++) {
      if (colOffsets[i] > rightBound) {
        endC = Math.min(colCount, i + OVERSCAN_COLS);
        break;
      }
    }

    return { startRow: startR, endRow: endR, startCol: startC, endCol: endC };
  }, [scrollState, rowHeight, rowCount, colCount, colOffsets]);

  // Copy protection & watermark gating
  const isProtected = canCopy !== null ? !canCopy : (Boolean(watermarkText) || !allowDownload);
  const handleCopy = useCallback((e) => {
    if (isProtected) {
      e.preventDefault();
    }
  }, [isProtected]);

  const handleContextMenu = useCallback((e) => {
    if (isProtected) {
      e.preventDefault();
    }
  }, [isProtected]);

  // Telemetry & duration tracking (matches MarkdownViewer & PdfJsViewer)
  const sendTrackingData = useCallback((sheetIndex, duration, useBeacon = false) => {
    if (!viewId || duration < 1) return;
    const payload = {
      view_session: viewId,
      page_number: sheetIndex + 1,
      duration_seconds: Math.round(duration),
      media_type: 'spreadsheet',
    };
    if (dataroomVisitIdRef.current) {
      payload.dataroom_visit = dataroomVisitIdRef.current;
    }
    recordPageView(payload, useBeacon);
  }, [viewId]);

  // Inactivity detection (60 seconds)
  useEffect(() => {
    if (!viewId) return;

    const events = ['mousemove', 'keydown', 'mousedown'];
    events.forEach((event) => window.addEventListener(event, handleActivity));
    window.addEventListener('scroll', handleActivity, { capture: true, passive: true });
    handleActivity();

    return () => {
      events.forEach((event) => window.removeEventListener(event, handleActivity));
      window.removeEventListener('scroll', handleActivity, { capture: true });
      clearTimeout(inactivityTimerRef.current);
    };
  }, [viewId, handleActivity]);

  // Active time tracking loop (only when active and tab visible)
  useEffect(() => {
    if (!viewId) return;

    const tick = () => {
      const isReady = !loadingRef.current && !errorRef.current && Boolean(dataRef.current?.sheets?.length);
      if (!isInactiveRef.current && !document.hidden && isReady) {
        timeOnSheetRef.current += 1;
        if (timeOnSheetRef.current >= 30) {
          sendTrackingData(activeSheetRef.current, timeOnSheetRef.current);
          timeOnSheetRef.current = 0;
        }
      }
    };

    intervalRef.current = setInterval(tick, 1000);

    return () => {
      clearInterval(intervalRef.current);
      const isReady = !loadingRef.current && !errorRef.current && Boolean(dataRef.current?.sheets?.length);
      if (isReady && timeOnSheetRef.current >= 1) {
        sendTrackingData(activeSheetRef.current, timeOnSheetRef.current);
        timeOnSheetRef.current = 0;
      }
    };
  }, [viewId, sendTrackingData]);

  // Send final telemetry on window unload
  useEffect(() => {
    const handleBeforeUnload = () => {
      const isReady = !loadingRef.current && !errorRef.current && Boolean(dataRef.current?.sheets?.length);
      if (isReady && timeOnSheetRef.current >= 1) {
        sendTrackingData(activeSheetRef.current, timeOnSheetRef.current, true);
        timeOnSheetRef.current = 0;
      }
    };

    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => {
      window.removeEventListener('beforeunload', handleBeforeUnload);
    };
  }, [sendTrackingData]);

  // Sheet tab switching with duration flush
  const handleSheetChange = useCallback((newIndex) => {
    if (newIndex === activeSheetIndex) return;
    const isReady = !loadingRef.current && !errorRef.current && Boolean(dataRef.current?.sheets?.length);
    if (isReady && timeOnSheetRef.current >= 1) {
      sendTrackingData(activeSheetIndex, timeOnSheetRef.current);
      timeOnSheetRef.current = 0;
    }
    resizeCleanupRef.current?.();
    setActiveSheetIndex(newIndex);
    setSelectedTarget(null);
    setIsInspectorExpanded(false);
    if (typeof onPageChange === 'function') {
      onPageChange(newIndex + 1);
    }
  }, [activeSheetIndex, onPageChange, sendTrackingData]);

  useImperativeHandle(ref, () => ({
    goToPage: (sheetNumber) => {
      const targetIndex = sheetNumber - 1;
      if (data?.sheets && targetIndex >= 0 && targetIndex < data.sheets.length) {
        handleSheetChange(targetIndex);
      }
    },
    container: rootRef.current,
    fitToWidth: (force) => {
      handleToggleFit(force);
    },
    getFitScale: (sheet, vpWidth, vpHeight) => {
      return computeFitScale(sheet, vpWidth, vpHeight);
    },
    isFitMode: () => isFitMode,
  }), [data, handleSheetChange, handleToggleFit, computeFitScale, isFitMode]);

  // Real-time search matches calculation across active sheet
  const searchMatches = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();
    if (!query || !activeSheet || !activeSheet.cells) return [];
    const matches = [];
    for (const [key, cellData] of Object.entries(activeSheet.cells)) {
      if (coveredCellMap.has(key)) continue;
      if (cellData && cellData.v !== undefined && cellData.v !== null) {
        if (String(cellData.v).toLowerCase().includes(query)) {
          const [rStr, cStr] = key.split(':');
          matches.push({ r: parseInt(rStr, 10), c: parseInt(cStr, 10), key });
        }
      }
    }
    matches.sort((a, b) => a.r - b.r || a.c - b.c);
    return matches;
  }, [searchQuery, activeSheet, coveredCellMap]);

  const scrollToMatch = useCallback((matchIndex) => {
    if (!searchMatches || searchMatches.length === 0) return;
    const match = searchMatches[matchIndex];
    if (!match) return;

    const { r, c } = match;
    const merge = mergeAnchorMap.get(`${r}:${c}`);
    const colLetter = columns[c]?.name || '';
    if (merge) {
      const startColName = colLetter || getColumnLetter(merge.start_col);
      const endColName = columns[merge.end_col]?.name || getColumnLetter(merge.end_col);
      setSelectedTarget({
        type: 'cell',
        coord: `${startColName}${merge.start_row + 1}:${endColName}${merge.end_row + 1}`,
        row: r,
        col: c,
      });
    } else if (colLetter) {
      setSelectedTarget({ type: 'cell', coord: `${colLetter}${r + 1}`, row: r, col: c });
    }

    const container = containerRef.current;
    if (!container) return;

    const targetTop = r * rowHeight;
    const cellH = merge ? (merge.end_row - merge.start_row + 1) * rowHeight : rowHeight;
    const targetLeft = colOffsets[c] || 0;
    const endColEdge = merge ? merge.end_col + 1 : c + 1;
    const cellW = (colOffsets[endColEdge] || targetLeft + DEFAULT_COL_WIDTH) - targetLeft;

    const viewH = container.clientHeight || 600;
    const viewW = container.clientWidth || 800;
    const scrollT = container.scrollTop;
    const scrollL = container.scrollLeft;

    const availH = Math.max(0, viewH - headerRowHeight);
    if (cellH > availH) {
      if (scrollT !== targetTop) {
        container.scrollTop = targetTop;
      }
    } else if (targetTop < scrollT) {
      container.scrollTop = targetTop;
    } else if (targetTop + cellH > scrollT + availH) {
      container.scrollTop = targetTop + cellH - availH + 40;
    }

    const availW = Math.max(0, viewW - rowHeaderWidth);
    if (cellW > availW) {
      const cellData = activeSheet?.cells?.[`${r}:${c}`];
      const align = cellData?.s?.al || (cellData?.t === 'n' ? 'right' : 'left');
      const alignedLeft =
        align === 'right'
          ? targetLeft + cellW - availW
          : align === 'center'
          ? targetLeft + Math.round((cellW - availW) / 2)
          : targetLeft;
      if (scrollL !== alignedLeft) {
        container.scrollLeft = alignedLeft;
      }
    } else if (targetLeft < scrollL) {
      container.scrollLeft = targetLeft;
    } else if (targetLeft + cellW > scrollL + availW) {
      container.scrollLeft = targetLeft + cellW - availW + 40;
    }
  }, [searchMatches, mergeAnchorMap, columns, rowHeight, colOffsets, headerRowHeight, rowHeaderWidth, activeSheet]);

  const handleNextMatch = useCallback(() => {
    if (searchMatches.length === 0) return;
    const nextIdx = (currentMatchIndex + 1) % searchMatches.length;
    setCurrentMatchIndex(nextIdx);
    scrollToMatch(nextIdx);
  }, [currentMatchIndex, searchMatches.length, scrollToMatch]);

  const handlePrevMatch = useCallback(() => {
    if (searchMatches.length === 0) return;
    const prevIdx = (currentMatchIndex - 1 + searchMatches.length) % searchMatches.length;
    setCurrentMatchIndex(prevIdx);
    scrollToMatch(prevIdx);
  }, [currentMatchIndex, searchMatches.length, scrollToMatch]);

  const handleSearchKeyDown = useCallback((e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      if (e.shiftKey) {
        handlePrevMatch();
      } else {
        handleNextMatch();
      }
    } else if (e.key === 'Escape') {
      setSearchQuery('');
      setCurrentMatchIndex(0);
    }
  }, [handleNextMatch, handlePrevMatch]);

  useEffect(() => {
    if (searchMatches.length > 0) {
      scrollToMatch(0);
    }
  }, [searchQuery]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setCurrentMatchIndex(0);
  }, [activeSheetIndex]);

  useEffect(() => {
    if (!headerRowEl) return;

    const onHeaderWheel = (e) => {
      const scrollTarget = e.target?.closest?.('[data-header-scroll="true"]');
      if (!scrollTarget) return;
      if (scrollTarget.scrollWidth <= scrollTarget.clientWidth) return;

      // Shift+wheel scrolls overflowing header horizontally without blocking normal vertical table scroll
      if (e.shiftKey && e.deltaY !== 0) {
        const canScrollRight = scrollTarget.scrollLeft + scrollTarget.clientWidth < scrollTarget.scrollWidth;
        const canScrollLeft = scrollTarget.scrollLeft > 0;
        if ((e.deltaY > 0 && canScrollRight) || (e.deltaY < 0 && canScrollLeft)) {
          scrollTarget.scrollLeft += e.deltaY;
          e.preventDefault();
          e.stopPropagation();
        }
      }
    };

    headerRowEl.addEventListener('wheel', onHeaderWheel, { passive: false });
    return () => {
      headerRowEl.removeEventListener('wheel', onHeaderWheel);
    };
  }, [headerRowEl]);

  const handleColumnResizeStart = useCallback((e, colIndex) => {
    if (e.pointerType !== 'touch' && typeof e.button === 'number' && e.button !== 0) {
      return;
    }
    e.preventDefault();
    e.stopPropagation();

    resizeCleanupRef.current?.();

    const startX = e.clientX;
    const sheetIdx = activeSheetIndex;
    const currentScale = scale;
    const startWidth =
      customColWidths[sheetIdx]?.[colIndex] ?? columns[colIndex]?.width ?? DEFAULT_COL_WIDTH;

    setResizingColIndex(colIndex);

    const prevCursor = document.body.style.cursor;
    const prevUserSelect = document.body.style.userSelect;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';

    const onPointerMove = (moveEvent) => {
      const deltaUnscaled = (moveEvent.clientX - startX) / currentScale;
      const nextWidth = Math.max(
        MIN_COL_WIDTH,
        Math.min(MAX_COL_WIDTH, Math.round(startWidth + deltaUnscaled))
      );
      setCustomColWidths((prev) => ({
        ...prev,
        [sheetIdx]: {
          ...(prev[sheetIdx] || {}),
          [colIndex]: nextWidth,
        },
      }));
    };

    const cleanup = () => {
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', cleanup);
      window.removeEventListener('pointercancel', cleanup);
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevUserSelect;
      setResizingColIndex(null);
      if (resizeCleanupRef.current === cleanup) {
        resizeCleanupRef.current = null;
      }
    };

    resizeCleanupRef.current = cleanup;
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', cleanup);
    window.addEventListener('pointercancel', cleanup);
  }, [activeSheetIndex, scale, customColWidths, columns]);

  const handleAutoFitColumn = useCallback((colIndex) => {
    if (!activeSheet) return;
    const headerLabel = columns[colIndex]?.name || '';
    let maxTextWidth = measureLineWidth(String(headerLabel));

    const sheetCells = activeSheet.cells || {};
    const colSuffix = `:${colIndex}`;
    for (const [key, cellData] of Object.entries(sheetCells)) {
      if (!key.endsWith(colSuffix)) continue;
      const sepIdx = key.indexOf(':');
      if (sepIdx < 0 || parseInt(key.slice(sepIdx + 1), 10) !== colIndex) continue;
      if (coveredCellMap.has(key)) continue;
      const merge = mergeAnchorMap.get(key);
      if (merge && merge.end_col > merge.start_col) continue;
      if (!cellData || cellData.v === undefined || cellData.v === null) continue;
      const text = String(cellData.v);
      if (!text) continue;
      const lines = text.split(/\r?\n/);
      for (const line of lines) {
        const lineW = measureLineWidth(line);
        if (lineW > maxTextWidth) {
          maxTextWidth = lineW;
        }
      }
    }

    const fittedWidth = Math.max(
      MIN_COL_WIDTH,
      Math.min(MAX_AUTO_FIT_WIDTH, Math.ceil(maxTextWidth + AUTO_FIT_PADDING))
    );

    setCustomColWidths((prev) => ({
      ...prev,
      [activeSheetIndex]: {
        ...(prev[activeSheetIndex] || {}),
        [colIndex]: fittedWidth,
      },
    }));
  }, [activeSheet, columns, activeSheetIndex, coveredCellMap, mergeAnchorMap]);

  const handleResetColumnWidths = useCallback(() => {
    setCustomColWidths((prev) => {
      if (!prev[activeSheetIndex]) return prev;
      const next = { ...prev };
      delete next[activeSheetIndex];
      return next;
    });
  }, [activeSheetIndex]);

  const handleHeaderKeyDown = useCallback((e, colIndex, colLabel, headerCoord) => {
    if (e.altKey || e.ctrlKey || e.metaKey) {
      return;
    }
    const target = e.currentTarget;
    if (e.key === 'ArrowRight') {
      if (target.scrollWidth > target.clientWidth) {
        e.preventDefault();
        e.stopPropagation();
        target.scrollLeft += 40;
      }
    } else if (e.key === 'ArrowLeft') {
      if (target.scrollWidth > target.clientWidth) {
        e.preventDefault();
        e.stopPropagation();
        target.scrollLeft = Math.max(0, target.scrollLeft - 40);
      }
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setSelectedTarget({ type: 'header', coord: headerCoord, col: colIndex, label: colLabel });
      if (!colLabel) {
        setIsInspectorExpanded(false);
      } else {
        setIsInspectorExpanded((prev) =>
          selectedTarget?.type === 'header' && selectedTarget?.col === colIndex ? !prev : true
        );
      }
    }
  }, [selectedTarget]);

  const handleCellKeyDown = useCallback((e, rIdx, cIdx, cellCoord, hasValue) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      setSelectedTarget({ type: 'cell', coord: cellCoord, row: rIdx, col: cIdx });
      if (!hasValue) {
        setIsInspectorExpanded(false);
      } else {
        setIsInspectorExpanded((prev) =>
          selectedTarget?.type === 'cell' &&
          selectedTarget?.row === rIdx &&
          selectedTarget?.col === cIdx
            ? !prev
            : true
        );
      }
    }
  }, [selectedTarget]);

  const inspectorContent = useMemo(() => {
    if (!selectedTarget || !activeSheet) return null;
    if (selectedTarget.type === 'header') {
      return selectedTarget.label ?? '';
    }
    const cellData = activeSheet.cells?.[`${selectedTarget.row}:${selectedTarget.col}`];
    return cellData?.v ?? '';
  }, [selectedTarget, activeSheet]);

  const hasInspectorText =
    inspectorContent !== null &&
    inspectorContent !== undefined &&
    String(inspectorContent) !== '';

  if (loading) {
    return (
      <div className="flex flex-col items-center justify-center h-full w-full bg-muted/20 min-h-[400px]">
        <Loader2 className="h-8 w-8 animate-spin text-primary mb-2" />
        <p className="text-sm text-muted-foreground">{t('viewer.loadingSpreadsheet', 'Loading spreadsheet...')}</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="flex flex-col items-center justify-center h-full w-full p-6 text-center bg-muted/10 min-h-[400px]">
        <FileSpreadsheet className="h-12 w-12 text-muted-foreground mb-3 opacity-40" />
        <h3 className="text-base font-semibold text-foreground mb-1">
          {t('viewer.previewFailed', 'Unable to preview spreadsheet')}
        </h3>
        <p className="text-sm text-muted-foreground max-w-md">{error || 'No spreadsheet data available.'}</p>
      </div>
    );
  }

  const sheets = data.sheets || [];
  const cells = activeSheet?.cells || {};

  return (
    <div
      ref={rootRef}
      aria-label={title || 'Spreadsheet'}
      className={`relative flex flex-col h-full w-full bg-background overflow-hidden border border-border ${
        isProtected ? 'select-none' : 'select-text'
      }`}
      onCopy={handleCopy}
      onContextMenu={handleContextMenu}
    >
      {/* Top Controls Bar: Active Cell Coordinate + Search Input */}
      <div className="flex flex-wrap items-center justify-between px-3 py-1.5 border-b bg-muted/40 text-xs text-muted-foreground gap-2 sm:gap-3 shrink-0">
        <div className="flex items-center space-x-2 min-w-0">
          <span
            data-testid="spreadsheet-active-cell"
            className="font-semibold px-2 py-0.5 rounded bg-background border border-border text-foreground min-w-14 max-w-[160px] truncate text-center"
          >
            {selectedCell || (activeSheet?.row_count > 0 ? 'A1' : '-')}
          </span>
          {hasCustomColWidths && (
            <button
              type="button"
              data-testid="spreadsheet-reset-col-widths"
              onClick={handleResetColumnWidths}
              title={t('viewer.resetColumnWidths', 'Reset column widths')}
              className="inline-flex items-center gap-1 px-2 py-0.5 rounded border border-border bg-background text-muted-foreground hover:text-foreground hover:bg-muted transition-colors shrink-0"
            >
              <RotateCcw className="h-3 w-3" />
              <span>{t('viewer.resetColumnWidths', 'Reset column widths')}</span>
            </button>
          )}
          {activeSheet?.is_truncated && (
            <div className="flex items-center text-amber-600 dark:text-amber-400 bg-amber-50 dark:bg-amber-950/40 px-2 py-0.5 rounded border border-amber-200 dark:border-amber-900 text-[11px]">
              <AlertTriangle className="h-3 w-3 mr-1 shrink-0" />
              <span>{t('viewer.truncatedSpreadsheetNotice', 'Showing first 2,000 rows. Download full file for complete data.')}</span>
            </div>
          )}
        </div>

        {/* In-sheet Keyword Search with Real-time Occurrences */}
        <div className="relative flex items-center">
          <div className="relative flex items-center">
            <Search className="absolute left-2 h-3.5 w-3.5 text-muted-foreground pointer-events-none" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => {
                setSearchQuery(e.target.value);
                setCurrentMatchIndex(0);
              }}
              onKeyDown={handleSearchKeyDown}
              placeholder={t('common.search', 'Search in sheet...')}
              className={`h-7 pl-7 text-xs rounded border bg-background text-foreground focus:outline-none focus:ring-1 transition-all ${
                searchQuery.trim()
                  ? searchMatches.length > 0
                    ? 'w-52 sm:w-64 pr-24 border-primary/40 focus:ring-primary'
                    : 'w-52 sm:w-64 pr-14 border-destructive/60 text-destructive focus:ring-destructive'
                  : 'w-36 sm:w-48 pr-2 border-border focus:ring-primary'
              }`}
            />

            {/* Real-time Occurrence Display & Match Navigation */}
            {searchQuery.trim() && (
              <div className="absolute right-1.5 flex items-center gap-0.5 text-[11px] select-none">
                {searchMatches.length > 0 ? (
                  <>
                    <span
                      data-testid="search-count"
                      className="font-mono text-muted-foreground px-1"
                    >
                      {currentMatchIndex + 1}/{searchMatches.length}
                    </span>
                    <button
                      type="button"
                      aria-label="Previous match"
                      title={t('viewer.prevMatch', 'Previous match (Shift+Enter)')}
                      onClick={handlePrevMatch}
                      className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                    >
                      <ChevronUp className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      aria-label="Next match"
                      title={t('viewer.nextMatch', 'Next match (Enter)')}
                      onClick={handleNextMatch}
                      className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                    >
                      <ChevronDown className="h-3.5 w-3.5" />
                    </button>
                  </>
                ) : (
                  <span
                    data-testid="search-count"
                    className="font-mono text-destructive px-1"
                  >
                    0/0
                  </span>
                )}
                <button
                  type="button"
                  aria-label="Clear search"
                  title={t('common.clear', 'Clear')}
                  onClick={() => {
                    setSearchQuery('');
                    setCurrentMatchIndex(0);
                  }}
                  className="p-0.5 rounded hover:bg-muted text-muted-foreground hover:text-foreground transition-colors"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Protected Content Area: Inspector Bar + Scrollable Grid covered by fixed Watermark Overlay */}
      <div
        data-testid="spreadsheet-watermarked-area"
        className="relative flex-1 min-h-0 flex flex-col overflow-hidden"
      >
        {/* Formula / Cell & Header Content Inspector Bar */}
        {activeSheet && (
          <div
            data-testid="spreadsheet-inspector-bar"
            className="flex items-start gap-2 px-3 py-1 border-b bg-background text-xs shrink-0"
          >
            <span
              aria-hidden="true"
              className="font-mono italic font-semibold text-muted-foreground select-none pt-0.5 shrink-0"
            >
              fx
            </span>
            <div
              key={selectedTarget ? `${selectedTarget.type}:${selectedTarget.coord}` : 'none'}
              data-testid="spreadsheet-cell-inspector"
              className={`min-w-0 flex-1 overflow-auto py-0.5 text-foreground transition-all ${
                isInspectorExpanded ? 'max-h-48' : 'max-h-14'
              }`}
            >
              {selectedTarget === null ? (
                <span className="text-muted-foreground/80 italic">
                  {t('viewer.inspectCellHint')}
                </span>
              ) : hasInspectorText ? (
                <div
                  data-testid="spreadsheet-inspector-content"
                  className="whitespace-pre-wrap break-words leading-relaxed"
                >
                  {String(inspectorContent)}
                </div>
              ) : (
                <span className="text-muted-foreground/70 italic">
                  {t('viewer.emptyCell')}
                </span>
              )}
            </div>
            {hasInspectorText && (
              <button
                type="button"
                data-testid="spreadsheet-inspector-toggle"
                aria-expanded={isInspectorExpanded}
                aria-label={isInspectorExpanded ? t('viewer.collapseCellContent') : t('viewer.expandCellContent')}
                title={isInspectorExpanded ? t('viewer.collapseCellContent') : t('viewer.expandCellContent')}
                onClick={() => setIsInspectorExpanded((prev) => !prev)}
                className="p-1 rounded hover:bg-muted text-muted-foreground hover:text-foreground transition-colors shrink-0"
              >
                {isInspectorExpanded ? (
                  <ChevronUp className="h-3.5 w-3.5" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5" />
                )}
              </button>
            )}
          </div>
        )}

        {/* Main Virtualized Grid Viewport */}
        <div
          ref={containerCallbackRef}
          onScroll={onScroll}
          data-testid="spreadsheet-scroll-container"
          className="flex-1 min-h-0 w-full overflow-auto bg-background"
          style={{ fontSize: `${Math.max(10, Math.round(13 * scale))}px` }}
        >
        {/* Sizing dummy wrapper establishing scroll extents */}
        <div
          style={{
            width: `${rowHeaderWidth + totalColsWidth}px`,
            height: `${headerRowHeight + totalGridHeight}px`,
            position: 'relative',
          }}
        >
          {/* 1. Unified Sticky Header Row (Corner Cell + Column Headers A, B, C...) */}
          <div
            ref={setHeaderRowEl}
            data-testid="spreadsheet-header-row"
            className="sticky top-0 z-30 flex bg-muted/80 border-b border-border"
            style={{
              width: `${rowHeaderWidth + totalColsWidth}px`,
              height: `${headerRowHeight}px`,
            }}
          >
            {/* 1.1 Sticky Top-Left Corner Cell */}
            <div
              data-testid="spreadsheet-corner-cell"
              className="sticky left-0 z-40 bg-muted border-r border-border font-semibold text-center flex items-center justify-center text-muted-foreground flex-shrink-0"
              style={{ width: `${rowHeaderWidth}px`, height: `${headerRowHeight}px` }}
            />

            {/* 1.2 Virtualized Column Headers (A, B, C...) */}
            <div
              className="relative flex-1 overflow-hidden"
              style={{
                width: `${totalColsWidth}px`,
                height: `${headerRowHeight}px`,
              }}
            >
              {columns.slice(startCol, endCol).map((col, idx) => {
                const colIndex = startCol + idx;
                const leftPos = colOffsets[colIndex];
                const w = colOffsets[colIndex + 1] - leftPos;
                const colLabel = col.name || '';
                const headerCoord = colLabel || `Col ${colIndex + 1}`;
                const isHeaderSelected =
                  selectedTarget?.type === 'header' && selectedTarget.col === colIndex;
                return (
                  <div
                    key={`${colIndex}-${colLabel}`}
                    data-testid={`spreadsheet-col-header-${colIndex}`}
                    title={colLabel}
                    onClick={() => {
                      setSelectedTarget({ type: 'header', coord: headerCoord, col: colIndex, label: colLabel });
                      if (!colLabel) {
                        setIsInspectorExpanded(false);
                      }
                    }}
                    onDoubleClick={() => {
                      setSelectedTarget({ type: 'header', coord: headerCoord, col: colIndex, label: colLabel });
                      setIsInspectorExpanded(Boolean(colLabel));
                    }}
                    className={`absolute top-0 flex items-center border-r border-border font-medium text-muted-foreground bg-muted/80 select-none cursor-pointer transition-colors overflow-hidden ${
                      isHeaderSelected ? 'ring-2 ring-primary ring-inset bg-primary/10 text-foreground' : 'hover:bg-muted'
                    }`}
                    style={{
                      left: `${leftPos}px`,
                      width: `${w}px`,
                      height: `${headerRowHeight}px`,
                    }}
                  >
                    <div
                      data-testid={`spreadsheet-col-header-scroll-${colIndex}`}
                      data-header-scroll="true"
                      tabIndex={0}
                      onKeyDown={(e) => handleHeaderKeyDown(e, colIndex, colLabel, headerCoord)}
                      className="w-full h-full flex items-center overflow-x-auto overflow-y-hidden spreadsheet-header-scroll whitespace-nowrap px-1.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-inset"
                      style={{ overscrollBehaviorX: 'auto' }}
                    >
                      <span className="inline-block min-w-full text-center">
                        {colLabel}
                      </span>
                    </div>
                    <div
                      role="separator"
                      aria-orientation="vertical"
                      aria-label={t('viewer.resizeColumnTooltip', 'Drag to resize column, double-click to auto-fit')}
                      title={t('viewer.resizeColumnTooltip', 'Drag to resize column, double-click to auto-fit')}
                      data-testid={`spreadsheet-col-resize-handle-${colIndex}`}
                      onPointerDown={(e) => handleColumnResizeStart(e, colIndex)}
                      onClick={(e) => e.stopPropagation()}
                      onDoubleClick={(e) => {
                        e.stopPropagation();
                        handleAutoFitColumn(colIndex);
                      }}
                      className={`absolute right-0 top-0 bottom-0 w-1.5 cursor-col-resize touch-none z-10 transition-colors ${
                        resizingColIndex === colIndex ? 'bg-primary' : 'hover:bg-primary/60'
                      }`}
                    />
                  </div>
                );
              })}
            </div>
          </div>

          {/* 2. Grid Body: Sticky Row Headers (1, 2, 3...) + 2D Virtual Cells Matrix */}
          <div
            data-testid="spreadsheet-grid-body"
            className="flex relative"
            style={{
              width: `${rowHeaderWidth + totalColsWidth}px`,
              height: `${totalGridHeight}px`,
            }}
          >
            {/* 2.1 Sticky Row Headers (1, 2, 3...) */}
            <div
              className="sticky left-0 z-20 flex-shrink-0 bg-muted/80 border-r border-border overflow-hidden"
              style={{
                width: `${rowHeaderWidth}px`,
                height: `${totalGridHeight}px`,
              }}
            >
              {Array.from({ length: endRow - startRow }).map((_, idx) => {
                const rowNum = startRow + idx + 1;
                const topPos = (rowNum - 1) * rowHeight;
                return (
                  <div
                    key={rowNum}
                    className="absolute left-0 flex items-center justify-center border-b border-border font-mono text-muted-foreground bg-muted/80 select-none"
                    style={{
                      top: `${topPos}px`,
                      height: `${rowHeight}px`,
                      width: `${rowHeaderWidth}px`,
                    }}
                  >
                    {rowNum}
                  </div>
                );
              })}
            </div>

            {/* 2.2 Visible 2D Virtual Cells Matrix */}
            <div
              className="relative z-10 overflow-hidden"
              style={{
                width: `${totalColsWidth}px`,
                height: `${totalGridHeight}px`,
              }}
            >
            {(() => {
              const currentMatchKey = searchMatches[currentMatchIndex]?.key;
              const trimmedQuery = searchQuery.trim().toLowerCase();

              const renderGridCell = ({ rIdx, cIdx, top, left, width, height, merge = null }) => {
                const cellKey = `${rIdx}:${cIdx}`;
                const cellData = cells[cellKey];
                const cellVal = cellData ? cellData.v : '';
                const cellStyle = cellData?.s || {};

                const colLetter = columns[cIdx]?.name || '';
                const cellCoord = merge
                  ? `${colLetter || getColumnLetter(merge.start_col)}${merge.start_row + 1}:${
                      columns[merge.end_col]?.name || getColumnLetter(merge.end_col)
                    }${merge.end_row + 1}`
                  : `${colLetter}${rIdx + 1}`;

                const isSelected =
                  selectedTarget?.type === 'cell' &&
                  selectedTarget.row === rIdx &&
                  selectedTarget.col === cIdx;

                const isCurrentMatch = currentMatchKey === cellKey;
                const isMatch =
                  isCurrentMatch ||
                  Boolean(trimmedQuery && cellVal && String(cellVal).toLowerCase().includes(trimmedQuery));

                const hasCellVal = cellVal !== '' && cellVal !== null && cellVal !== undefined;
                const isMultiRowMerge = Boolean(merge && merge.end_row > merge.start_row);

                return (
                  <div
                    key={cellKey}
                    data-testid={`spreadsheet-cell-${rIdx}-${cIdx}`}
                    data-merged={merge ? 'true' : undefined}
                    data-rowspan={merge ? merge.end_row - merge.start_row + 1 : undefined}
                    data-colspan={merge ? merge.end_col - merge.start_col + 1 : undefined}
                    tabIndex={0}
                    onClick={() => {
                      setSelectedTarget({ type: 'cell', coord: cellCoord, row: rIdx, col: cIdx });
                      if (!hasCellVal) {
                        setIsInspectorExpanded(false);
                      }
                    }}
                    onDoubleClick={() => {
                      setSelectedTarget({ type: 'cell', coord: cellCoord, row: rIdx, col: cIdx });
                      setIsInspectorExpanded(hasCellVal);
                    }}
                    onKeyDown={(e) => handleCellKeyDown(e, rIdx, cIdx, cellCoord, hasCellVal)}
                    title={cellVal ? String(cellVal) : ''}
                    className={`absolute px-1.5 flex items-center border-b border-r border-border overflow-hidden cursor-cell transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-inset ${
                      isSelected
                        ? 'ring-2 ring-primary ring-inset z-20 bg-primary/5'
                        : isCurrentMatch
                        ? 'ring-2 ring-amber-500 ring-inset z-20 bg-amber-300 dark:bg-amber-600/70 text-amber-950 dark:text-amber-50 font-semibold shadow-xs'
                        : isMatch
                        ? 'bg-amber-100 dark:bg-amber-900/40 text-amber-900 dark:text-amber-100 font-medium'
                        : merge
                        ? 'z-10 bg-background hover:bg-muted/30'
                        : 'hover:bg-muted/30'
                    }`}
                    style={{
                      top: `${top}px`,
                      left: `${left}px`,
                      width: `${width}px`,
                      height: `${height}px`,
                      fontWeight: cellStyle.b ? 'bold' : 'normal',
                      fontStyle: cellStyle.i ? 'italic' : 'normal',
                      textAlign: cellStyle.al || (cellData?.t === 'n' ? 'right' : 'left'),
                      justifyContent:
                        cellStyle.al === 'center'
                          ? 'center'
                          : cellStyle.al === 'right' || cellData?.t === 'n'
                          ? 'flex-end'
                          : 'flex-start',
                      color: cellStyle.c || undefined,
                      backgroundColor: cellStyle.bg || undefined,
                    }}
                  >
                    <span
                      className={
                        isMultiRowMerge
                          ? 'block w-full max-h-full overflow-hidden whitespace-pre-wrap break-words leading-snug'
                          : 'block w-full overflow-hidden text-ellipsis whitespace-nowrap'
                      }
                    >
                      {cellVal}
                    </span>
                  </div>
                );
              };

              const visibleRegularCells = Array.from({ length: endRow - startRow }).map((_, rIdxRel) => {
                const rIdx = startRow + rIdxRel;
                const cellTop = rIdx * rowHeight;

                return Array.from({ length: endCol - startCol }).map((__, cIdxRel) => {
                  const cIdx = startCol + cIdxRel;
                  const cellKey = `${rIdx}:${cIdx}`;
                  if (coveredCellMap.has(cellKey) || mergeAnchorMap.has(cellKey)) {
                    return null;
                  }
                  const cellLeft = colOffsets[cIdx];
                  const cellWidth = colOffsets[cIdx + 1] - cellLeft;
                  return renderGridCell({
                    rIdx,
                    cIdx,
                    top: cellTop,
                    left: cellLeft,
                    width: cellWidth,
                    height: rowHeight,
                  });
                });
              });

              const visibleMergedCells = validMerges
                .filter(
                  (m) =>
                    m.end_row >= startRow &&
                    m.start_row < endRow &&
                    m.end_col >= startCol &&
                    m.start_col < endCol
                )
                .map((m) => {
                  const mergeTop = m.start_row * rowHeight;
                  const mergeLeft = colOffsets[m.start_col];
                  const mergeWidth = colOffsets[m.end_col + 1] - mergeLeft;
                  const mergeHeight = (m.end_row - m.start_row + 1) * rowHeight;
                  return renderGridCell({
                    rIdx: m.start_row,
                    cIdx: m.start_col,
                    top: mergeTop,
                    left: mergeLeft,
                    width: mergeWidth,
                    height: mergeHeight,
                    merge: m,
                  });
                });

              return (
                <>
                  {visibleRegularCells}
                  {visibleMergedCells}
                </>
              );
            })()}
          </div>
        </div>
      </div>
    </div>

      {/* Repeating Watermark Overlay - stays pinned over inspector & viewport upon scrolling */}
      {watermarkText && (
        <div
          data-testid="spreadsheet-watermark"
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 overflow-hidden select-none z-40"
          style={{
            backgroundImage: `url("data:image/svg+xml,${encodeURIComponent(buildWatermarkSvg(watermarkText))}")`,
            backgroundSize: '340px 180px',
            backgroundRepeat: 'repeat',
            opacity: 0.18,
          }}
        />
      )}
    </div>

      {/* Bottom Sheet Switcher Tabs */}
      {sheets.length > 0 && (
        <div
          data-testid="spreadsheet-sheet-tabs"
          className="flex items-center px-2 border-t bg-muted/60 overflow-x-auto h-9 gap-1 shrink-0"
        >
          {sheets.map((sheet, sIdx) => {
            const isActive = sIdx === activeSheetIndex;
            return (
              <button
                key={sheet.id || sIdx}
                type="button"
                onClick={() => handleSheetChange(sIdx)}
                className={`flex items-center px-3 py-1 text-xs rounded-t border border-b-0 transition-colors whitespace-nowrap ${
                  isActive
                    ? 'bg-background text-primary font-semibold border-border border-t-2 border-t-primary'
                    : 'text-muted-foreground hover:bg-background/50 border-transparent'
                }`}
              >
                <span>{sheet.name}</span>
                {sheet.row_count > 0 && (
                  <span className="ml-1.5 text-[10px] opacity-60">({sheet.row_count})</span>
                )}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
});

SpreadsheetViewer.displayName = 'SpreadsheetViewer';
