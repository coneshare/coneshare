import React from 'react';
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import axios from 'axios';
import '../../../i18n';
import { SpreadsheetViewer } from '../../../components/documents/SpreadsheetViewer';
import * as api from '../../../services/api';

vi.mock('axios', () => {
  const mockInstance = {
    interceptors: {
      request: { use: vi.fn() },
      response: { use: vi.fn() },
    },
    get: vi.fn(),
    post: vi.fn(),
  };
  return {
    default: {
      ...mockInstance,
      create: vi.fn(() => mockInstance),
    },
    ...mockInstance,
    create: vi.fn(() => mockInstance),
  };
});
vi.mock('../../../services/api');

describe('SpreadsheetViewer', () => {
  const mockSpreadsheetData = {
    sheets: [
      {
        id: 0,
        name: 'Financials',
        row_count: 2,
        col_count: 2,
        columns: [
          { name: 'A', width: 100 },
          { name: 'B', width: 120 },
        ],
        cells: {
          '0:0': { v: 'Item', s: { b: true } },
          '0:1': { v: 'Amount', s: { b: true } },
          '1:0': { v: 'Revenue', s: {} },
          '1:1': { v: '$1,000,000', s: {} },
        },
        merges: [],
        is_truncated: false,
      },
      {
        id: 1,
        name: 'Headcount',
        row_count: 1,
        col_count: 2,
        columns: [
          { name: 'A', width: 100 },
          { name: 'B', width: 100 },
        ],
        cells: {
          '0:0': { v: 'Department', s: {} },
          '0:1': { v: 'Count', s: {} },
        },
        merges: [],
        is_truncated: false,
      },
    ],
  };

  const spreadsheetUrl = 'https://storage.example.com/test_spreadsheet.json';

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders loading state while fetching spreadsheet JSON', () => {
    axios.get.mockReturnValue(new Promise(() => {})); // Never resolves

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    expect(screen.getByText(/Loading spreadsheet/i)).toBeInTheDocument();
  });

  it('renders error state when API request fails', async () => {
    axios.get.mockRejectedValue(new Error('Network error'));

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText(/Network error/i)).toBeInTheDocument();
    });
  });

  it('exposes goToPage via ref and switches active sheet', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });
    const ref = React.createRef();

    render(<SpreadsheetViewer ref={ref} spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
    });

    expect(typeof ref.current.goToPage).toBe('function');

    act(() => {
      ref.current.goToPage(2); // Go to Sheet 2 ("Headcount")
    });

    await waitFor(() => {
      expect(screen.getByText('Headcount').closest('button')).toHaveClass('bg-background');
    });
  });

  it('calls onPageChange and onDocumentLoad when navigating sheets', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });
    const onPageChange = vi.fn();
    const onDocumentLoad = vi.fn();
    const ref = React.createRef();

    render(
      <SpreadsheetViewer
        ref={ref}
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        onPageChange={onPageChange}
        onDocumentLoad={onDocumentLoad}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
    });

    expect(onDocumentLoad).toHaveBeenCalledWith({ numPages: mockSpreadsheetData.sheets.length });

    act(() => {
      ref.current.goToPage(2);
    });

    expect(onPageChange).toHaveBeenCalledWith(2);

    const sheet1Btn = screen.getByText('Financials').closest('button');
    fireEvent.click(sheet1Btn);

    expect(onPageChange).toHaveBeenCalledWith(1);
  });

  it('renders sheets, headers, and cells on successful load', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
      expect(screen.getByText('Headcount')).toBeInTheDocument();
    });

    // Verify column headers
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();

    // Verify cell values
    expect(screen.getByText('Item')).toBeInTheDocument();
    expect(screen.getByText('Amount')).toBeInTheDocument();
    expect(screen.getByText('Revenue')).toBeInTheDocument();
    expect(screen.getByText('$1,000,000')).toBeInTheDocument();

    // Default active cell indicator is A1
    expect(screen.getByText('A1')).toBeInTheDocument();
  });

  it('updates active cell coordinate on cell click', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('Amount')).toBeInTheDocument();
    });

    // Click on Amount cell (which is B1)
    fireEvent.click(screen.getByText('Amount'));

    expect(screen.getByText('B1')).toBeInTheDocument();
  });

  it('switches sheets when clicking sheet tabs', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
    });

    // Initially on Sheet 1 (Financials)
    expect(screen.getByText('Revenue')).toBeInTheDocument();
    expect(screen.queryByText('Department')).not.toBeInTheDocument();

    // Switch to Sheet 2 (Headcount)
    fireEvent.click(screen.getByText('Headcount'));

    await waitFor(() => {
      expect(screen.getByText('Department')).toBeInTheDocument();
      expect(screen.getByText('Count')).toBeInTheDocument();
      expect(screen.queryByText('Revenue')).not.toBeInTheDocument();
    });
  });

  it('renders watermark overlay outside the scroll container so it stays fixed upon scrolling', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    const { rerender } = render(
      <SpreadsheetViewer
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        watermarkText="CONFIDENTIAL - USER@EXAMPLE.COM"
      />
    );

    await waitFor(() => {
      expect(screen.getByTestId('spreadsheet-watermark')).toBeInTheDocument();
    });

    const watermark = screen.getByTestId('spreadsheet-watermark');
    const scrollContainer = screen.getByTestId('spreadsheet-scroll-container');
    const watermarkedArea = screen.getByTestId('spreadsheet-watermarked-area');
    const inspectorBar = screen.getByTestId('spreadsheet-inspector-bar');
    expect(scrollContainer).toBeInTheDocument();

    // Watermark must NOT be inside the scroll container (otherwise it scrolls away),
    // and MUST cover both the inspector bar and the grid viewport.
    expect(scrollContainer.contains(watermark)).toBe(false);
    expect(watermarkedArea.contains(watermark)).toBe(true);
    expect(watermarkedArea.contains(inspectorBar)).toBe(true);
    expect(watermarkedArea.contains(scrollContainer)).toBe(true);

    // Rerender without watermark
    rerender(
      <SpreadsheetViewer
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        watermarkText=""
      />
    );

    expect(screen.queryByTestId('spreadsheet-watermark')).not.toBeInTheDocument();
  });

  it('prevents clipboard copy and context menu when allowDownload is false or watermarking is enabled', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    const { container } = render(
      <SpreadsheetViewer
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        watermarkText="CONFIDENTIAL"
        allowDownload={false}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
    });

    // Top-level container should have select-none class and not select-text
    expect(container.firstChild).toHaveClass('select-none');
    expect(container.firstChild).not.toHaveClass('select-text');

    // Trigger copy event
    const copyEvent = new Event('copy', { bubbles: true, cancelable: true });
    container.firstChild.dispatchEvent(copyEvent);
    expect(copyEvent.defaultPrevented).toBe(true);

    // Trigger contextmenu event
    const contextMenuEvent = new Event('contextmenu', { bubbles: true, cancelable: true });
    container.firstChild.dispatchEvent(contextMenuEvent);
    expect(contextMenuEvent.defaultPrevented).toBe(true);
  });

  it('honors explicit canCopy prop over default watermark and download flags', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    // 1. canCopy={false} enforces protection even when allowDownload is true and no watermark
    const { container, rerender } = render(
      <SpreadsheetViewer
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        watermarkText=""
        allowDownload={true}
        canCopy={false}
      />
    );

    await waitFor(() => {
      expect(screen.getByText('Financials')).toBeInTheDocument();
    });

    expect(container.firstChild).toHaveClass('select-none');
    const blockedCopy = new Event('copy', { bubbles: true, cancelable: true });
    container.firstChild.dispatchEvent(blockedCopy);
    expect(blockedCopy.defaultPrevented).toBe(true);

    // 2. canCopy={true} permits copying even when watermarkText is present
    rerender(
      <SpreadsheetViewer
        spreadsheetUrl={spreadsheetUrl}
        title="Quarterly Report"
        watermarkText="CONFIDENTIAL"
        allowDownload={false}
        canCopy={true}
      />
    );

    expect(container.firstChild).toHaveClass('select-text');
    expect(container.firstChild).not.toHaveClass('select-none');
    const allowedCopy = new Event('copy', { bubbles: true, cancelable: true });
    container.firstChild.dispatchEvent(allowedCopy);
    expect(allowedCopy.defaultPrevented).toBe(false);

    const allowedContextMenu = new Event('contextmenu', { bubbles: true, cancelable: true });
    container.firstChild.dispatchEvent(allowedContextMenu);
    expect(allowedContextMenu.defaultPrevented).toBe(false);
  });

  it('renders truncation notice when sheet is marked as truncated', async () => {
    const truncatedData = {
      sheets: [
        {
          id: 0,
          name: 'BigData',
          row_count: 2000,
          col_count: 1,
          columns: [{ name: 'A', width: 100 }],
          cells: { '0:0': { v: 'Row 1' } },
          is_truncated: true,
        },
      ],
    };
    axios.get.mockResolvedValue({ data: truncatedData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Big Data" />);

    await waitFor(() => {
      expect(screen.getByText(/Showing first 2,000 rows/i)).toBeInTheDocument();
    });
  });

  it('renders column headers in a unified sticky header row alongside the corner cell without overlapping row cells', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('A')).toBeInTheDocument();
      expect(screen.getByText('Item')).toBeInTheDocument();
    });

    const colHeaderA = screen.getByText('A');
    const cellItem = screen.getByText('Item');
    const rowHeader1 = screen.getByText('1');

    // 1. Column headers and corner cell must share a horizontal header row container (display: flex)
    // so column headers are positioned alongside the corner cell at Y=0, not pushed below it into row 1.
    const headerRow = colHeaderA.closest('[data-testid="spreadsheet-header-row"]');
    expect(headerRow).toBeInTheDocument();
    expect(headerRow).toHaveClass('flex');

    // 2. The corner cell must be inside the header row
    const cornerCell = headerRow.querySelector('[data-testid="spreadsheet-corner-cell"]');
    expect(cornerCell).toBeInTheDocument();

    // 3. Grid body containing row headers and cell matrix must be in a separate container below the header row
    const gridBody = cellItem.closest('[data-testid="spreadsheet-grid-body"]');
    expect(gridBody).toBeInTheDocument();
    expect(gridBody).toContainElement(rowHeader1);
    expect(gridBody).toContainElement(cellItem);
  });

  it('displays search occurrences in real time and supports navigation between matches', async () => {
    axios.get.mockResolvedValue({ data: mockSpreadsheetData });

    render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Quarterly Report" />);

    await waitFor(() => {
      expect(screen.getByText('Item')).toBeInTheDocument();
    });

    const searchInput = screen.getByPlaceholderText(/Search/i);

    // 1. Search for 'e' which matches 'Item' and 'Revenue' (2 occurrences)
    fireEvent.change(searchInput, { target: { value: 'e' } });

    const searchCount = await screen.findByTestId('search-count');
    expect(searchCount).toHaveTextContent('1/2');

    // 2. Click next match button
    const nextBtn = screen.getByRole('button', { name: /Next match/i });
    fireEvent.click(nextBtn);
    expect(screen.getByTestId('search-count')).toHaveTextContent('2/2');

    // 3. Click next match button again (should wrap back to 1)
    fireEvent.click(nextBtn);
    expect(screen.getByTestId('search-count')).toHaveTextContent('1/2');

    // 4. Click previous match button (wraps to 2)
    const prevBtn = screen.getByRole('button', { name: /Previous match/i });
    fireEvent.click(prevBtn);
    expect(screen.getByTestId('search-count')).toHaveTextContent('2/2');

    // 5. Search for non-existent keyword -> shows 0/0
    fireEvent.change(searchInput, { target: { value: 'nonexistent_keyword' } });
    expect(screen.getByTestId('search-count')).toHaveTextContent('0/0');

    // 6. Click clear button -> resets search
    const clearBtn = screen.getByRole('button', { name: /Clear search/i });
    fireEvent.click(clearBtn);
    expect(searchInput).toHaveValue('');
    expect(screen.queryByTestId('search-count')).not.toBeInTheDocument();
  });

  describe('Telemetry & Audit Tracking (T4-05)', () => {
    beforeEach(() => {
      vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'setTimeout', 'clearTimeout'] });
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it('records duration and sheet page_number via recordPageView on sheet tab switch and unmount', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      const { unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
          dataroomVisitId="visit_abc"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('Financials')).toBeInTheDocument();

      // Advance time by 5 seconds on Sheet 1 (Financials -> page_number: 1)
      act(() => {
        vi.advanceTimersByTime(5000);
      });

      // Switch to Sheet 2 (Headcount -> page_number: 2)
      act(() => {
        fireEvent.click(screen.getByText('Headcount'));
      });

      // Switching sheet tabs should flush duration for sheet 1
      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          dataroom_visit: 'visit_abc',
          page_number: 1,
          duration_seconds: 5,
          media_type: 'spreadsheet',
        }),
        false
      );

      // Advance time by 7 seconds on Sheet 2
      act(() => {
        vi.advanceTimersByTime(7000);
      });

      // Unmounting should flush duration for sheet 2
      unmount();

      expect(api.recordPageView).toHaveBeenCalledTimes(2);
      expect(api.recordPageView).toHaveBeenLastCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          dataroom_visit: 'visit_abc',
          page_number: 2,
          duration_seconds: 7,
          media_type: 'spreadsheet',
        }),
        false
      );
    });

    it('flushes periodic heartbeat every 30 seconds of active viewing', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('Financials')).toBeInTheDocument();

      // Advance by 30 seconds
      act(() => {
        vi.advanceTimersByTime(30000);
      });

      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          page_number: 1,
          duration_seconds: 30,
          media_type: 'spreadsheet',
        }),
        false
      );
    });

    it('does not dispatch recordPageView when viewId is omitted', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      const { unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      act(() => {
        vi.advanceTimersByTime(5000);
        fireEvent.click(screen.getByText('Headcount'));
      });

      unmount();

      expect(api.recordPageView).not.toHaveBeenCalled();
    });

    it('does not flush orphaned page view when dataroomVisitId transitions from null to resolved ID', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      const { rerender, unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
          dataroomVisitId={null}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('Financials')).toBeInTheDocument();

      // 2 seconds elapse before visit ID resolves
      act(() => {
        vi.advanceTimersByTime(2000);
      });

      // Update prop to resolved visit ID
      rerender(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
          dataroomVisitId="visit_resolved_123"
        />
      );

      // Must NOT prematurely dispatch an orphaned PageView without dataroom_visit
      expect(api.recordPageView).not.toHaveBeenCalled();

      // Advance by another 3 seconds
      act(() => {
        vi.advanceTimersByTime(3000);
      });

      unmount();

      // Exactly 1 call with cumulative duration 5 seconds and resolved dataroom_visit
      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          dataroom_visit: 'visit_resolved_123',
          page_number: 1,
          duration_seconds: 5,
          media_type: 'spreadsheet',
        }),
        false
      );
    });

    it('does not accumulate duration or record page view during loading or error states', async () => {
      // 1. Unresolved loading state
      axios.get.mockReturnValue(new Promise(() => {}));

      const { unmount: unmountLoading } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
        />
      );

      act(() => {
        vi.advanceTimersByTime(10000);
      });

      unmountLoading();
      expect(api.recordPageView).not.toHaveBeenCalled();

      // 2. Failed fetch error state
      axios.get.mockRejectedValue(new Error('Fetch failed'));

      const { unmount: unmountError } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      act(() => {
        vi.advanceTimersByTime(10000);
      });

      unmountError();
      expect(api.recordPageView).not.toHaveBeenCalled();
    });

    it('resets inactivity timer on grid container scroll event', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      const { unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('Financials')).toBeInTheDocument();

      // Advance by 50 seconds
      act(() => {
        vi.advanceTimersByTime(50000);
      });

      // Scroll inside the grid container
      const scrollContainer = screen.getByTestId('spreadsheet-scroll-container');
      act(() => {
        fireEvent.scroll(scrollContainer);
      });

      // Advance by another 20 seconds (70 seconds total, but user active at t=50s)
      act(() => {
        vi.advanceTimersByTime(20000);
      });

      unmount();

      // Periodic flushes occurred at 30s, 60s, and remaining 10s upon unmount (70s total active viewing)
      expect(api.recordPageView).toHaveBeenCalledTimes(3);
      expect(api.recordPageView).toHaveBeenLastCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          page_number: 1,
          duration_seconds: 10,
          media_type: 'spreadsheet',
        }),
        false
      );
    });

    it('does not send telemetry when workbook has empty sheets array', async () => {
      axios.get.mockResolvedValue({ data: { sheets: [] } });

      const { unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Empty Report"
          viewId="session_xyz"
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Advance by 35 seconds
      act(() => {
        vi.advanceTimersByTime(35000);
      });

      unmount();
      expect(api.recordPageView).not.toHaveBeenCalled();
    });

    it('does not reset accumulated active viewing time when documentData prop updates', async () => {
      axios.get.mockResolvedValue({ data: mockSpreadsheetData });

      const { rerender, unmount } = render(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
          documentData={{ spreadsheet_preview_url: spreadsheetUrl, id: 'doc-1' }}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('Financials')).toBeInTheDocument();

      // Accumulate 15 seconds
      act(() => {
        vi.advanceTimersByTime(15000);
      });

      // Parent updates documentData (e.g. background sync or re-render)
      rerender(
        <SpreadsheetViewer
          spreadsheetUrl={spreadsheetUrl}
          title="Quarterly Report"
          viewId="session_xyz"
          documentData={{ spreadsheet_preview_url: spreadsheetUrl, id: 'doc-1', updated_at: 'now' }}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Accumulate another 15 seconds (total 30 seconds triggers periodic flush)
      act(() => {
        vi.advanceTimersByTime(15000);
      });

      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        expect.objectContaining({
          view_session: 'session_xyz',
          page_number: 1,
          duration_seconds: 30,
          media_type: 'spreadsheet',
        }),
        false
      );

      unmount();
    });
  });

  describe('Fit-to-View / Fit-to-Width (Issue #484)', () => {
    const wideSpreadsheetData = {
      sheets: [
        {
          id: 0,
          name: 'WideSheet',
          row_count: 5,
          col_count: 15,
          columns: Array.from({ length: 15 }, (_, i) => ({
            name: String.fromCharCode(65 + i),
            width: 100,
          })),
          cells: {
            '0:0': { v: 'Header A' },
            '0:14': { v: 'Header O' },
          },
          merges: [],
          is_truncated: false,
        },
      ],
    };

    it('exposes fitToWidth and getFitScale on imperative ref and calculates responsive fit scale', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-wide/spreadsheet-preview/';
      axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

      const viewerRef = React.createRef();
      const onZoomChange = vi.fn();

      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Wide Spreadsheet"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('WideSheet')).toBeInTheDocument();

      // Ensure ref exposes fit methods
      expect(viewerRef.current).toBeDefined();
      expect(typeof viewerRef.current.fitToWidth).toBe('function');
      expect(typeof viewerRef.current.getFitScale).toBe('function');

      // Unscaled grid width = 54 (row header) + 15 * 100 = 1554px.
      // Default test viewportWidth = 800px.
      // Expected fit scale is ~ (800 - 8) / 1554 ≈ 0.51, which should be below the legacy 0.75 clamp.
      const calculatedScale = viewerRef.current.getFitScale();
      expect(calculatedScale).toBeLessThan(0.75);
      expect(calculatedScale).toBeGreaterThanOrEqual(0.35);

      // Trigger fitToWidth
      act(() => {
        viewerRef.current.fitToWidth();
      });

      expect(onZoomChange).toHaveBeenCalledWith(calculatedScale);

      // Second call to fitToWidth should toggle back to actual size (1.0)
      act(() => {
        viewerRef.current.fitToWidth();
      });
      expect(onZoomChange).toHaveBeenCalledWith(1);
    });

    it('exits fit mode when zoomLevel is adjusted manually by the parent', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-manual/spreadsheet-preview/';
      axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

      const viewerRef = React.createRef();
      const onZoomChange = vi.fn();

      const { rerender } = render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Wide Spreadsheet"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Enter fit mode
      act(() => {
        viewerRef.current.fitToWidth(true);
      });
      expect(viewerRef.current.isFitMode()).toBe(true);

      // Parent simulates user clicking zoom in (+) toolbar button
      rerender(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Wide Spreadsheet"
          zoomLevel={1.1}
          onZoomChange={onZoomChange}
        />
      );

      expect(viewerRef.current.isFitMode()).toBe(false);
    });

    it('preserves scale at 1.0 for small sheets that already fit within viewport', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-small/spreadsheet-preview/';
      const smallData = {
        sheets: [
          {
            id: 0,
            name: 'SmallSheet',
            row_count: 3,
            col_count: 3,
            columns: [
              { name: 'A', width: 80 },
              { name: 'B', width: 80 },
              { name: 'C', width: 80 },
            ],
            cells: { '0:0': { v: '1' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: smallData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Small Sheet"
          zoomLevel={1}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('SmallSheet')).toBeInTheDocument();
      // Total unscaled width = 54 + 240 = 294px < 800px. Unscaled height = 28 + 84 = 112px < 600px.
      // Fits at 1.0 without stretching or blowing up.
      expect(viewerRef.current.getFitScale()).toBe(1.0);
    });

    it('prioritizes width-constrained scaling for tall sheets to avoid unreadable compression', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-tall/spreadsheet-preview/';
      const tallData = {
        sheets: [
          {
            id: 0,
            name: 'TallSheet',
            row_count: 500, // 500 rows * 28px = 14,000px height
            col_count: 4,
            columns: [
              { name: 'A', width: 100 },
              { name: 'B', width: 100 },
              { name: 'C', width: 100 },
              { name: 'D', width: 100 },
            ],
            cells: { '0:0': { v: 'Top' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: tallData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Tall Sheet"
          zoomLevel={1}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      expect(screen.getByText('TallSheet')).toBeInTheDocument();
      // Unscaled width = 54 + 400 = 454px <= 800px.
      // Unscaled height is 14,028px. Height scale would be ~0.04, which is < 0.6.
      // Should prioritize width fit (1.0) so text remains readable and scrolls vertically.
      expect(viewerRef.current.getFitScale()).toBe(1.0);
    });

    it('measures viewport dimensions and attaches ResizeObserver once data loads', async () => {
      let observeTarget = null;
      const observeSpy = vi.fn((node) => {
        observeTarget = node;
      });
      const originalRO = globalThis.ResizeObserver;
      globalThis.ResizeObserver = vi.fn(function () {
        return {
          observe: observeSpy,
          unobserve: vi.fn(),
          disconnect: vi.fn(),
        };
      });

      try {
        const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-ro/spreadsheet-preview/';
        axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

        render(
          <SpreadsheetViewer
            spreadsheetUrl={spreadsheetUrl}
            title="RO Test"
            zoomLevel={1}
          />
        );

        await act(async () => {
          await Promise.resolve();
        });

        const container = screen.getByTestId('spreadsheet-scroll-container');
        expect(observeSpy).toHaveBeenCalled();
        expect(observeTarget).toBe(container);
      } finally {
        globalThis.ResizeObserver = originalRO;
      }
    });

    it('computes fit scale against used cell range rather than trailing empty columns', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-used-range/spreadsheet-preview/';
      const sheetWithTrailingEmptyCols = {
        sheets: [
          {
            id: 0,
            name: 'SparseSheet',
            row_count: 5,
            col_count: 20,
            columns: Array.from({ length: 20 }, (_, i) => ({
              name: String.fromCharCode(65 + i),
              width: 100,
            })),
            cells: {
              '0:0': { v: 'A1' },
              '1:2': { v: 'C2' },
            },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: sheetWithTrailingEmptyCols });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Sparse Sheet"
          zoomLevel={1}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Used range is columns A..C (3 columns = 300px + 54 = 354px).
      // Viewport width = 800px.
      // Since 354px <= 800px, it fits at 1.0.
      expect(viewerRef.current.getFitScale()).toBe(1.0);
    });

    it('uses Math.floor to ensure fitScale does not cause pixel overflow', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-floor/spreadsheet-preview/';
      axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Floor Test"
          zoomLevel={1}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // 792 / 1554 = 0.50965... Math.floor gives 0.50, whereas Math.round gave 0.51
      const scale = viewerRef.current.getFitScale();
      expect(scale).toBe(0.5);
    });

    it('does not invoke onZoomChange duplicate times when entering fit mode', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-no-dup/spreadsheet-preview/';
      axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

      const viewerRef = React.createRef();
      const onZoomChange = vi.fn();

      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="No Duplicate"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      onZoomChange.mockClear();

      act(() => {
        viewerRef.current.fitToWidth(true);
      });

      // Should be called exactly once for the fit transition, not duplicated by the effect
      expect(onZoomChange).toHaveBeenCalledTimes(1);
    });

    it('maintains a readable minimum row height of at least 18px even at 0.35 scale', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-min-h/spreadsheet-preview/';
      axios.get.mockResolvedValueOnce({ data: wideSpreadsheetData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Min Height"
          zoomLevel={0.35}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      const headerRow = screen.getByTestId('spreadsheet-header-row');
      // At scale 0.35, 28 * 0.35 = 9.8px, but min height must be at least 18px to prevent text clipping
      expect(parseInt(headerRow.style.height, 10)).toBeGreaterThanOrEqual(18);
    });

    it('recomputes fit scale when switching sheets while in fit mode', async () => {
      const spreadsheetUrl = 'https://example.com/api/v1/documents/doc-multi-fit/spreadsheet-preview/';
      const multiSheetData = {
        sheets: [
          {
            id: 0,
            name: 'SmallSheet',
            row_count: 2,
            col_count: 2,
            columns: [{ name: 'A', width: 80 }, { name: 'B', width: 80 }],
            cells: { '0:0': { v: 'S1' } },
            merges: [],
            is_truncated: false,
          },
          {
            id: 1,
            name: 'WideSheet',
            row_count: 5,
            col_count: 15,
            columns: Array.from({ length: 15 }, (_, i) => ({
              name: String.fromCharCode(65 + i),
              width: 100,
            })),
            cells: { '0:0': { v: 'W1' }, '0:14': { v: 'W15' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: multiSheetData });

      const viewerRef = React.createRef();
      const onZoomChange = vi.fn();

      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Multi Sheet Fit"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Engage fit mode on SmallSheet (fits at 1.0)
      act(() => {
        viewerRef.current.fitToWidth(true);
      });
      expect(viewerRef.current.isFitMode()).toBe(true);

      onZoomChange.mockClear();

      // Switch to WideSheet
      const wideTab = screen.getByText('WideSheet');
      act(() => {
        fireEvent.click(wideTab);
      });

      // Should automatically re-evaluate fit scale for WideSheet (~0.50)
      expect(onZoomChange).toHaveBeenCalledWith(0.5);
    });

    it('reports false to onFitModeChange when unmounting', async () => {
      const onFitModeChange = vi.fn();
      const viewerRef = React.createRef();
      const { unmount } = render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Unmount Test"
          zoomLevel={1}
          onFitModeChange={onFitModeChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Enter fit mode
      act(() => {
        viewerRef.current.fitToWidth(true);
      });
      expect(onFitModeChange).toHaveBeenCalledWith(true);

      onFitModeChange.mockClear();

      // Unmount viewer
      unmount();
      expect(onFitModeChange).toHaveBeenCalledWith(false);
    });

    it('adjusts fit scale downward to prevent horizontal overflow from row header minimum and rounding', async () => {
      // 15 columns of width 100 = 1500px unscaled cols width
      // Plus ROW_HEADER_WIDTH 54 = 1554px unscaled total
      const columns = Array.from({ length: 15 }, (_, i) => ({ name: String.fromCharCode(65 + i), width: 100 }));
      const cells = {};
      columns.forEach((_, i) => {
        cells[`0:${i}`] = { v: `Val${i}` };
      });
      const overflowData = {
        sheets: [
          {
            id: 0,
            name: 'ExactFitSheet',
            row_count: 10,
            col_count: 15,
            columns,
            cells,
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: overflowData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Overflow Test"
          zoomLevel={1}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Compute scale for viewport width 785 (availWidth = 777)
      // Unscaled grid width = 54 + 1500 = 1554
      // Continuous scale: 777 / 1554 = 0.50
      // At scale 0.50: rowHeaderWidth is Math.max(38, Math.round(54 * 0.50)) = 38
      // rendered columns: 15 * 50 = 750
      // rendered total: 38 + 750 = 788 > 777 (would overflow by 11px!)
      // Adjuster steps down to 0.49: 38 + 15 * 49 = 773 <= 777.
      const scale = viewerRef.current.getFitScale(undefined, 785, 600);
      expect(scale).toBe(0.49);
    });

    it('recalculates fit scale when spreadsheetUrl changes to a replacement workbook while in fit mode', async () => {
      const wideData = {
        sheets: [
          {
            id: 0,
            name: 'WideDoc',
            row_count: 10,
            col_count: 20,
            columns: Array.from({ length: 20 }, (_, i) => ({ name: `Col${i}`, width: 100 })),
            cells: { '0:19': { v: 'End' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      const smallData = {
        sheets: [
          {
            id: 0,
            name: 'SmallDoc',
            row_count: 5,
            col_count: 3,
            columns: [
              { name: 'A', width: 100 },
              { name: 'B', width: 100 },
              { name: 'C', width: 100 },
            ],
            cells: { '0:2': { v: 'Small' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };

      axios.get.mockResolvedValueOnce({ data: wideData });

      const onZoomChange = vi.fn();
      const viewerRef = React.createRef();
      const { rerender } = render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl="https://example.com/docA.json"
          title="Doc A"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Turn on fit mode on Doc A (fits at ~0.38)
      act(() => {
        viewerRef.current.fitToWidth(true);
      });
      expect(viewerRef.current.isFitMode()).toBe(true);

      onZoomChange.mockClear();
      axios.get.mockResolvedValueOnce({ data: smallData });

      // Rerender with replacement doc B URL while staying in fit mode
      rerender(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl="https://example.com/docB.json"
          title="Doc B"
          zoomLevel={1}
          onZoomChange={onZoomChange}
        />
      );

      await act(async () => {
        await Promise.resolve();
      });

      // Should automatically recalculate and apply scale 1.0 for SmallDoc
      expect(onZoomChange).toHaveBeenCalledWith(1.0);
    });
  });

  describe('Long Cell & Header Inspection and Scrolling', () => {
    const longTextSpreadsheetData = {
      sheets: [
        {
          id: 0,
          name: 'LongContentSheet',
          row_count: 50,
          col_count: 10,
          columns: [
            { name: 'Very Long Column Header Title That Exceeds Narrow Column Width', width: 90 },
            { name: 'B', width: 90 },
            ...Array.from({ length: 8 }, (_, i) => ({
              name: String.fromCharCode(67 + i),
              width: 90,
            })),
          ],
          cells: {
            '0:0': {
              v: 'Extremely long cell content that exceeds 90px column width and contains detailed notes about annual consolidated revenue projections across multiple business units.',
              s: { b: true },
            },
            '0:1': { v: 'Short B1', s: {} },
            '1:0': { v: 'Line 1 details\nLine 2 breakdown\nLine 3 final summary', s: {} },
            '1:1': { v: '', s: {} },
          },
          merges: [],
          is_truncated: false,
        },
        {
          id: 1,
          name: 'SecondSheet',
          row_count: 2,
          col_count: 2,
          columns: [
            { name: 'A', width: 90 },
            { name: 'B', width: 90 },
          ],
          cells: {
            '0:0': { v: 'Sheet 2 Cell', s: {} },
          },
          merges: [],
          is_truncated: false,
        },
      ],
    };

    it('renders clean ellipsis truncation in cells and reveals full scrollable text on cell selection and expansion', async () => {
      axios.get.mockResolvedValueOnce({ data: longTextSpreadsheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Long Content Report" />);

      const cellA1 = await screen.findByTestId('spreadsheet-cell-0-0');
      const cellSpan = within(cellA1).getByText(/Extremely long cell content/);
      expect(cellSpan).toHaveClass('overflow-hidden', 'text-ellipsis', 'whitespace-nowrap');

      // Before selecting a cell, inspector displays a neutral hint without duplicating cell text
      const getInspector = () => screen.getByTestId('spreadsheet-cell-inspector');
      expect(getInspector()).toHaveClass('overflow-auto');
      expect(screen.queryByTestId('spreadsheet-inspector-content')).not.toBeInTheDocument();

      // Clicking cell A1 populates the scrollable inspector bar with the complete text
      fireEvent.click(cellA1);
      const inspectorContent = screen.getByTestId('spreadsheet-inspector-content');
      expect(inspectorContent).toHaveTextContent(
        'Extremely long cell content that exceeds 90px column width and contains detailed notes about annual consolidated revenue projections across multiple business units.'
      );
      expect(getInspector()).toHaveClass('max-h-14');

      // Clicking the expand toggle expands the inspector scroll region
      const toggleBtn = screen.getByTestId('spreadsheet-inspector-toggle');
      expect(toggleBtn).toHaveAttribute('aria-expanded', 'false');
      fireEvent.click(toggleBtn);
      expect(toggleBtn).toHaveAttribute('aria-expanded', 'true');
      expect(getInspector()).toHaveClass('max-h-48');

      // Double-clicking a multiline cell selects and opens it in expanded mode, resetting scroll position
      fireEvent.click(toggleBtn); // collapse first
      expect(getInspector()).toHaveClass('max-h-14');
      getInspector().scrollTop = 45;
      expect(getInspector().scrollTop).toBe(45);

      const multilineCell = screen.getByTestId('spreadsheet-cell-1-0');
      fireEvent.doubleClick(multilineCell);
      expect(screen.getByTestId('spreadsheet-inspector-content')).toHaveTextContent(
        /Line 1 details\s+Line 2 breakdown\s+Line 3 final summary/
      );
      expect(getInspector()).toHaveClass('max-h-48');
      expect(getInspector().scrollTop).toBe(0);

      // Selecting an empty cell shows the empty indicator without an expand button and resets expanded state
      const emptyCell = screen.getByTestId('spreadsheet-cell-2-0');
      fireEvent.click(emptyCell);
      expect(screen.queryByTestId('spreadsheet-inspector-content')).not.toBeInTheDocument();
      expect(screen.queryByTestId('spreadsheet-inspector-toggle')).not.toBeInTheDocument();
      expect(getInspector()).toHaveTextContent('(Empty)');
      expect(getInspector()).toHaveClass('max-h-14');

      // Selecting a short cell afterward stays collapsed rather than stuck expanded
      const shortCell = screen.getByTestId('spreadsheet-cell-0-1');
      fireEvent.click(shortCell);
      expect(screen.getByTestId('spreadsheet-inspector-content')).toHaveTextContent('Short B1');
      expect(getInspector()).toHaveClass('max-h-14');

      // Keyboard access on cells: tabIndex + focus-visible ring + Enter/Space toggles expanded inspection
      expect(shortCell).toHaveAttribute('tabindex', '0');
      expect(shortCell).toHaveClass('focus-visible:ring-2');
      fireEvent.keyDown(shortCell, { key: 'Enter' });
      expect(getInspector()).toHaveClass('max-h-48');
      fireEvent.keyDown(shortCell, { key: ' ' });
      expect(getInspector()).toHaveClass('max-h-14');

      // Sheet tab strip retains a scrollable overflow without hiding the scrollbar
      const sheetTabs = screen.getByTestId('spreadsheet-sheet-tabs');
      expect(sheetTabs).toHaveClass('overflow-x-auto');
      expect(sheetTabs).not.toHaveClass('scrollbar-none');
      expect(sheetTabs).not.toHaveClass('spreadsheet-header-scroll');

      // Switching sheets resets the inspector back to the hint state
      fireEvent.click(screen.getByText('SecondSheet'));
      expect(screen.queryByTestId('spreadsheet-inspector-content')).not.toBeInTheDocument();
      expect(getInspector()).toHaveTextContent(/Select a cell or header/i);
    });

    it('supports scrolling and inspecting long column headers without interfering with table scrolling', async () => {
      axios.get.mockResolvedValueOnce({ data: longTextSpreadsheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Long Header Report" />);

      const headerScroll = await screen.findByTestId('spreadsheet-col-header-scroll-0');
      const shortHeaderScroll = screen.getByTestId('spreadsheet-col-header-scroll-1');
      const tableScrollContainer = screen.getByTestId('spreadsheet-scroll-container');

      // Header scroll container allows horizontal overflow scrolling, blocks vertical scroll trapping,
      // and exposes a visible keyboard focus ring
      expect(headerScroll).toHaveClass(
        'overflow-x-auto',
        'overflow-y-hidden',
        'spreadsheet-header-scroll',
        'whitespace-nowrap',
        'focus-visible:ring-2'
      );

      const headerCell = screen.getByTestId('spreadsheet-col-header-0');
      expect(headerCell).toHaveClass('select-none');

      // Mock horizontal overflow geometry on the long header vs non-overflowing short header
      Object.defineProperty(headerScroll, 'clientWidth', { value: 90, configurable: true });
      Object.defineProperty(headerScroll, 'scrollWidth', { value: 360, configurable: true });
      Object.defineProperty(shortHeaderScroll, 'clientWidth', { value: 90, configurable: true });
      Object.defineProperty(shortHeaderScroll, 'scrollWidth', { value: 30, configurable: true });

      // 1. Direct horizontal scroll & Shift+Wheel scroll works on overflowing header
      fireEvent.scroll(headerScroll, { target: { scrollLeft: 75 } });
      expect(headerScroll.scrollLeft).toBe(75);

      const shiftWheelEvent = new WheelEvent('wheel', {
        bubbles: true,
        cancelable: true,
        deltaY: 45,
        shiftKey: true,
      });
      const notPreventedShift = headerScroll.dispatchEvent(shiftWheelEvent);
      expect(notPreventedShift).toBe(false);
      expect(headerScroll.scrollLeft).toBe(120);

      // Keyboard ArrowRight / ArrowLeft scrolls overflowing header without bubbling to window sheet navigation,
      // while non-overflowing headers leave arrow-key events unchanged
      const windowKeyDownSpy = vi.fn();
      window.addEventListener('keydown', windowKeyDownSpy);
      try {
        fireEvent.keyDown(headerScroll, { key: 'ArrowRight' });
        expect(headerScroll.scrollLeft).toBe(160);
        fireEvent.keyDown(headerScroll, { key: 'ArrowLeft' });
        expect(headerScroll.scrollLeft).toBe(120);
        expect(windowKeyDownSpy).not.toHaveBeenCalled();

        fireEvent.keyDown(shortHeaderScroll, { key: 'ArrowRight' });
        fireEvent.keyDown(shortHeaderScroll, { key: 'ArrowLeft' });
        expect(windowKeyDownSpy).toHaveBeenCalledTimes(2);
      } finally {
        window.removeEventListener('keydown', windowKeyDownSpy);
      }

      // 2. Normal vertical wheel on overflowing header must NOT be prevented or hijack scrollLeft
      const prevLeft = headerScroll.scrollLeft;
      const verticalWheelEvent = new WheelEvent('wheel', {
        bubbles: true,
        cancelable: true,
        deltaY: 120,
        shiftKey: false,
      });
      const notPreventedVertical = headerScroll.dispatchEvent(verticalWheelEvent);
      expect(notPreventedVertical).toBe(true);
      expect(headerScroll.scrollLeft).toBe(prevLeft);

      // 3. Normal Shift+Wheel on a short header without overflow must NOT be prevented
      const shortHeaderWheel = new WheelEvent('wheel', {
        bubbles: true,
        cancelable: true,
        deltaY: 60,
        shiftKey: true,
      });
      expect(shortHeaderScroll.dispatchEvent(shortHeaderWheel)).toBe(true);

      // 4. Normal horizontal and vertical scrolling on the table scroll container works seamlessly
      fireEvent.scroll(tableScrollContainer, { target: { scrollTop: 280, scrollLeft: 180 } });
      expect(tableScrollContainer.scrollTop).toBe(280);
      expect(tableScrollContainer.scrollLeft).toBe(180);

      // 5. Clicking and keyboard-activating the column header displays/expands its full text in the inspector bar
      fireEvent.click(headerCell);
      expect(screen.getByTestId('spreadsheet-inspector-content')).toHaveTextContent(
        'Very Long Column Header Title That Exceeds Narrow Column Width'
      );
      const inspector = screen.getByTestId('spreadsheet-cell-inspector');
      expect(inspector).toHaveClass('max-h-14');
      fireEvent.keyDown(headerScroll, { key: 'Enter' });
      expect(inspector).toHaveClass('max-h-48');
      fireEvent.keyDown(headerScroll, { key: ' ' });
      expect(inspector).toHaveClass('max-h-14');
    });

    it('falls back to Col N coordinate instead of A1 when selecting a header with an empty name', async () => {
      const unnamedHeaderData = {
        sheets: [
          {
            id: 0,
            name: 'UnnamedHeaders',
            row_count: 1,
            col_count: 2,
            columns: [
              { name: '', width: 90 },
              { name: 'B', width: 90 },
            ],
            cells: { '0:0': { v: 'Val' } },
            merges: [],
            is_truncated: false,
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: unnamedHeaderData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Unnamed Header Report" />);

      const unnamedHeader = await screen.findByTestId('spreadsheet-col-header-0');
      fireEvent.click(unnamedHeader);
      expect(screen.getByTestId('spreadsheet-active-cell')).toHaveTextContent('Col 1');
    });
  });

  describe('Column Width Resizing & Reset', () => {
    const resizableSpreadsheetData = {
      active_sheet_index: 0,
      sheets: [
        {
          id: 'sheet-0',
          name: 'SheetOne',
          row_count: 3,
          col_count: 3,
          is_truncated: false,
          columns: [
            { name: 'A', width: 90 },
            { name: 'B', width: 90 },
            { name: 'C', width: 90 },
          ],
          cells: {
            '0:0': { v: 'Short A1' },
            '0:1': { v: '终端部署数据防泄漏（DLP）软件，对敏感数据外发通道进行控制' },
            '1:1': { v: '第二行短文本' },
            '0:2': { v: 'X'.repeat(120) },
          },
          merges: [],
        },
        {
          id: 'sheet-1',
          name: 'SheetTwo',
          row_count: 2,
          col_count: 2,
          is_truncated: false,
          columns: [
            { name: 'A', width: 100 },
            { name: 'B', width: 100 },
          ],
          cells: {
            '0:0': { v: 'Second sheet A1' },
          },
          merges: [],
        },
      ],
    };

    const dispatchPointer = (target, type, init = {}) => {
      fireEvent(
        target,
        new MouseEvent(type, {
          bubbles: true,
          cancelable: true,
          button: 0,
          ...init,
        })
      );
    };

    it('supports drag resizing with min/max clamping without triggering header selection', async () => {
      axios.get.mockResolvedValueOnce({ data: resizableSpreadsheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Resizable Report" />);

      const handle0 = await screen.findByTestId('spreadsheet-col-resize-handle-0');
      const header0 = screen.getByTestId('spreadsheet-col-header-0');
      const header1 = screen.getByTestId('spreadsheet-col-header-1');
      const cell00 = screen.getByTestId('spreadsheet-cell-0-0');

      expect(header0).toHaveStyle({ width: '90px' });
      expect(cell00).toHaveStyle({ width: '90px' });
      expect(header1).toHaveStyle({ left: '90px' });

      // Drag +120px right -> 90 + 120 = 210px
      dispatchPointer(handle0, 'pointerdown', { clientX: 100 });
      expect(document.body.style.cursor).toBe('col-resize');

      dispatchPointer(window, 'pointermove', { clientX: 220 });
      expect(header0).toHaveStyle({ width: '210px' });
      expect(cell00).toHaveStyle({ width: '210px' });
      expect(header1).toHaveStyle({ left: '210px' });

      dispatchPointer(window, 'pointerup', { clientX: 220 });
      expect(document.body.style.cursor).toBe('');

      // Clicking the handle must not select the column header or open inspector content
      fireEvent.click(handle0);
      expect(screen.queryByTestId('spreadsheet-inspector-content')).not.toBeInTheDocument();

      // Drag far left -> clamps at MIN_COL_WIDTH (48px)
      dispatchPointer(handle0, 'pointerdown', { clientX: 300 });
      dispatchPointer(window, 'pointermove', { clientX: 0 });
      dispatchPointer(window, 'pointerup', { clientX: 0 });
      expect(header0).toHaveStyle({ width: '48px' });
      expect(header1).toHaveStyle({ left: '48px' });

      // Drag far right -> clamps at MAX_COL_WIDTH (800px)
      dispatchPointer(handle0, 'pointerdown', { clientX: 100 });
      dispatchPointer(window, 'pointermove', { clientX: 2000 });
      dispatchPointer(window, 'pointerup', { clientX: 2000 });
      expect(header0).toHaveStyle({ width: '800px' });
      expect(header1).toHaveStyle({ left: '800px' });
    });

    it('scales drag deltas proportionally under zoomLevel', async () => {
      axios.get.mockResolvedValueOnce({ data: resizableSpreadsheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Zoomed Report" zoomLevel={2} />);

      const handle0 = await screen.findByTestId('spreadsheet-col-resize-handle-0');
      const header0 = screen.getByTestId('spreadsheet-col-header-0');

      // Base width 90px * scale 2 = 180px
      expect(header0).toHaveStyle({ width: '180px' });

      // Drag +100px on screen at 2x zoom => +50px logical => 140px * 2 = 280px rendered
      dispatchPointer(handle0, 'pointerdown', { clientX: 100 });
      dispatchPointer(window, 'pointermove', { clientX: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 200 });

      expect(header0).toHaveStyle({ width: '280px' });
    });

    it('auto-fits column width on double-click for CJK and very long content without selecting header', async () => {
      axios.get.mockResolvedValueOnce({ data: resizableSpreadsheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="AutoFit Report" />);

      const handle1 = await screen.findByTestId('spreadsheet-col-resize-handle-1');
      const header1 = screen.getByTestId('spreadsheet-col-header-1');
      const handle2 = screen.getByTestId('spreadsheet-col-resize-handle-2');
      const header2 = screen.getByTestId('spreadsheet-col-header-2');

      expect(header1).toHaveStyle({ width: '90px' });

      fireEvent.doubleClick(handle1);
      const fittedBWidth = parseInt(header1.style.width, 10);
      expect(fittedBWidth).toBeGreaterThan(250);
      expect(fittedBWidth).toBeLessThanOrEqual(560);
      expect(screen.queryByTestId('spreadsheet-inspector-content')).not.toBeInTheDocument();

      // Very long text in column C clamps at MAX_AUTO_FIT_WIDTH (560px)
      fireEvent.doubleClick(handle2);
      expect(header2).toHaveStyle({ width: '560px' });
    });

    it('shows per-sheet reset button, preserves widths across sheets, and resets on workbook change', async () => {
      axios.get.mockResolvedValueOnce({ data: resizableSpreadsheetData });

      const { rerender } = render(
        <SpreadsheetViewer spreadsheetUrl="/api/sheet-1.json" title="Lifecycle Report" />
      );

      const handle0 = await screen.findByTestId('spreadsheet-col-resize-handle-0');
      expect(screen.queryByTestId('spreadsheet-reset-col-widths')).not.toBeInTheDocument();

      // Resize col 0 on SheetOne -> reset button appears
      dispatchPointer(handle0, 'pointerdown', { clientX: 100 });
      dispatchPointer(window, 'pointermove', { clientX: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 200 });

      expect(screen.getByTestId('spreadsheet-col-header-0')).toHaveStyle({ width: '190px' });
      expect(screen.getByTestId('spreadsheet-reset-col-widths')).toBeInTheDocument();

      // Switch to SheetTwo -> SheetTwo has no overrides, reset button is hidden
      fireEvent.click(screen.getByText('SheetTwo'));
      expect(screen.queryByTestId('spreadsheet-reset-col-widths')).not.toBeInTheDocument();
      expect(screen.getByTestId('spreadsheet-col-header-0')).toHaveStyle({ width: '100px' });

      // Switch back to SheetOne -> custom width and reset button are preserved
      fireEvent.click(screen.getByText('SheetOne'));
      expect(screen.getByTestId('spreadsheet-col-header-0')).toHaveStyle({ width: '190px' });
      const resetBtn = screen.getByTestId('spreadsheet-reset-col-widths');

      // Clicking reset restores original width and hides the button
      fireEvent.click(resetBtn);
      expect(screen.getByTestId('spreadsheet-col-header-0')).toHaveStyle({ width: '90px' });
      expect(screen.queryByTestId('spreadsheet-reset-col-widths')).not.toBeInTheDocument();

      // Resize again, then load a new workbook -> custom widths are cleared
      dispatchPointer(screen.getByTestId('spreadsheet-col-resize-handle-0'), 'pointerdown', { clientX: 100 });
      dispatchPointer(window, 'pointermove', { clientX: 200 });
      dispatchPointer(window, 'pointerup', { clientX: 200 });
      expect(screen.getByTestId('spreadsheet-reset-col-widths')).toBeInTheDocument();

      axios.get.mockResolvedValueOnce({ data: resizableSpreadsheetData });
      rerender(<SpreadsheetViewer spreadsheetUrl="/api/sheet-2.json" title="Lifecycle Report 2" />);

      await screen.findByTestId('spreadsheet-col-resize-handle-0');
      expect(screen.getByTestId('spreadsheet-col-header-0')).toHaveStyle({ width: '90px' });
      expect(screen.queryByTestId('spreadsheet-reset-col-widths')).not.toBeInTheDocument();
    });
  });

  describe('Viewport Filler Grid & Merged Cells', () => {
    it('fills remaining viewport with blank columns and rows without causing horizontal overflow or affecting fit scale', async () => {
      const compactSheetData = {
        active_sheet_index: 0,
        sheets: [
          {
            id: 'sheet-0',
            name: 'CompactSheet',
            row_count: 2,
            col_count: 2,
            is_truncated: false,
            columns: [
              { name: 'A', width: 100 },
              { name: 'B', width: 120 },
            ],
            cells: {
              '0:0': { v: 'Item' },
              '0:1': { v: 'Value' },
              '1:0': { v: 'Alpha' },
              '1:1': { v: '42' },
            },
            merges: [],
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: compactSheetData });

      const viewerRef = React.createRef();
      render(
        <SpreadsheetViewer
          ref={viewerRef}
          spreadsheetUrl={spreadsheetUrl}
          title="Compact Report"
        />
      );

      // Default test viewport is 800x600: rowHeader(54) + A(100) + B(120) = 274px -> remaining 526px => 6 blank cols (C..H)
      await screen.findByTestId('spreadsheet-col-header-0');
      expect(screen.getByTestId('spreadsheet-col-header-2')).toHaveTextContent('C');
      expect(screen.getByTestId('spreadsheet-col-header-3')).toHaveTextContent('D');
      expect(screen.getByTestId('spreadsheet-col-header-4')).toHaveTextContent('E');

      // Header row width matches viewport width (800px) rather than overflowing beyond viewport
      expect(screen.getByTestId('spreadsheet-header-row')).toHaveStyle({ width: '800px' });

      // Filler rows extend beyond row 2 to fill the 600px viewport
      const fillerCell = screen.getByTestId('spreadsheet-cell-5-3');
      expect(fillerCell).toBeInTheDocument();

      // Clicking a blank filler cell selects its coordinate (D6) and displays empty state in inspector
      fireEvent.click(fillerCell);
      expect(screen.getByTestId('spreadsheet-active-cell')).toHaveTextContent('D6');
      expect(screen.getByTestId('spreadsheet-cell-inspector')).toHaveTextContent('(Empty)');

      // Fit scale remains 1.0 (computed strictly from real used range, unaffected by blank filler columns)
      expect(viewerRef.current.getFitScale(undefined, 800, 600)).toBe(1.0);
    });

    it('renders vertical and horizontal merged cells, hides covered cells, selects range coordinates, and respects merges in auto-fit', async () => {
      const mergedSheetData = {
        active_sheet_index: 0,
        sheets: [
          {
            id: 'sheet-0',
            name: 'MergedSheet',
            row_count: 6,
            col_count: 3,
            is_truncated: false,
            columns: [
              { name: 'A', width: 100 },
              { name: 'B', width: 90 },
              { name: 'C', width: 90 },
            ],
            cells: {
              '0:0': { v: '合作方系统要求', s: { al: 'center' } },
              '0:1': { v: 'Very Wide Banner Title Spanning Two Columns' },
              '1:1': { v: 'Short B2' },
              '2:1': { v: 'Row 3 B' },
            },
            merges: [
              { start_row: 0, start_col: 0, end_row: 3, end_col: 0 }, // A1:A4
              { start_row: 0, start_col: 1, end_row: 0, end_col: 2 }, // B1:C1
            ],
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: mergedSheetData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Merged Report" />);

      // Vertical merge A1:A4 spans 4 rows (4 * 28 = 112px) and hides covered cells A2..A4
      const mergedA = await screen.findByTestId('spreadsheet-cell-0-0');
      expect(mergedA).toHaveAttribute('data-merged', 'true');
      expect(mergedA).toHaveAttribute('data-rowspan', '4');
      expect(mergedA).toHaveAttribute('data-colspan', '1');
      expect(mergedA).toHaveStyle({ width: '100px', height: '112px' });
      expect(screen.queryByTestId('spreadsheet-cell-1-0')).not.toBeInTheDocument();
      expect(screen.queryByTestId('spreadsheet-cell-2-0')).not.toBeInTheDocument();
      expect(screen.queryByTestId('spreadsheet-cell-3-0')).not.toBeInTheDocument();

      // Horizontal merge B1:C1 spans 2 columns (90 + 90 = 180px) and hides C1
      const mergedBC = screen.getByTestId('spreadsheet-cell-0-1');
      expect(mergedBC).toHaveAttribute('data-merged', 'true');
      expect(mergedBC).toHaveAttribute('data-colspan', '2');
      expect(mergedBC).toHaveStyle({ width: '180px', height: '28px' });
      expect(screen.queryByTestId('spreadsheet-cell-0-2')).not.toBeInTheDocument();

      // Clicking merged cell A1:A4 displays range coordinate and anchor content in inspector
      fireEvent.click(mergedA);
      expect(screen.getByTestId('spreadsheet-active-cell')).toHaveTextContent('A1:A4');
      expect(screen.getByTestId('spreadsheet-inspector-content')).toHaveTextContent('合作方系统要求');

      // Double-click auto-fit on column B skips horizontally merged banner B1:C1 (fits to 'Short B2', not banner)
      fireEvent.doubleClick(screen.getByTestId('spreadsheet-col-resize-handle-1'));
      const fittedBWidth = parseInt(screen.getByTestId('spreadsheet-col-header-1').style.width, 10);
      expect(fittedBWidth).toBeLessThan(140);

      // Double-click auto-fit on column A measures vertically merged A1:A4 ('合作方系统要求' -> ~115px)
      fireEvent.doubleClick(screen.getByTestId('spreadsheet-col-resize-handle-0'));
      const fittedAWidth = parseInt(screen.getByTestId('spreadsheet-col-header-0').style.width, 10);
      expect(fittedAWidth).toBeGreaterThanOrEqual(105);
    });

    it('keeps tall merged cells rendered when scrolled past their anchor row', async () => {
      const tallMergeData = {
        active_sheet_index: 0,
        sheets: [
          {
            id: 'sheet-0',
            name: 'TallMergeSheet',
            row_count: 60,
            col_count: 3,
            is_truncated: false,
            columns: [
              { name: 'A', width: 100 },
              { name: 'B', width: 120 },
              { name: 'C', width: 120 },
            ],
            cells: {
              '0:0': { v: 'Tall Merged Category' },
              '20:1': { v: 'Row 21 Item' },
            },
            merges: [
              { start_row: 0, start_col: 0, end_row: 24, end_col: 0 }, // A1:A25
            ],
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: tallMergeData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Tall Merge Report" />);

      const scrollContainer = await screen.findByTestId('spreadsheet-scroll-container');
      expect(screen.getByTestId('spreadsheet-cell-0-0')).toHaveAttribute('data-merged', 'true');

      // Scroll down past row 10 (top = 420px => row 15, anchor row 0 is outside overscan startRow=10)
      fireEvent.scroll(scrollContainer, { target: { scrollTop: 420, scrollLeft: 0 } });

      // Merged cell A1:A25 still intersects visible window and remains rendered
      const stillVisibleMerge = screen.getByTestId('spreadsheet-cell-0-0');
      expect(stillVisibleMerge).toBeInTheDocument();
      expect(stillVisibleMerge).toHaveTextContent('Tall Merged Category');
      expect(stillVisibleMerge).toHaveStyle({ height: `${25 * 28}px` });
    });

    it('keeps oversized merged cell content visible and stable across repeated search navigation', async () => {
      const oversizedMergeData = {
        active_sheet_index: 0,
        sheets: [
          {
            id: 'sheet-0',
            name: 'WideMergeSheet',
            row_count: 5,
            col_count: 12,
            is_truncated: false,
            columns: Array.from({ length: 12 }, (_, i) => ({
              name: String.fromCharCode(65 + i),
              width: 90,
            })),
            cells: {
              '0:0': { v: 'Wide Banner Match' },
              '0:11': { v: 'Far Right' },
            },
            merges: [
              { start_row: 0, start_col: 0, end_row: 0, end_col: 9 }, // A1:J1 (900px > 746px avail width)
            ],
          },
        ],
      };
      axios.get.mockResolvedValueOnce({ data: oversizedMergeData });

      render(<SpreadsheetViewer spreadsheetUrl={spreadsheetUrl} title="Oversized Merge Report" />);

      const scrollContainer = await screen.findByTestId('spreadsheet-scroll-container');
      const searchInput = screen.getByPlaceholderText(/search/i);

      fireEvent.change(searchInput, { target: { value: 'Wide Banner Match' } });
      expect(scrollContainer.scrollLeft).toBe(0);

      // Repeated navigation to the same sole match must not oscillate scrollLeft
      fireEvent.keyDown(searchInput, { key: 'Enter' });
      expect(scrollContainer.scrollLeft).toBe(0);
      fireEvent.keyDown(searchInput, { key: 'Enter' });
      expect(scrollContainer.scrollLeft).toBe(0);

      // If previously scrolled right, navigating back to the oversized merge aligns its left content edge
      scrollContainer.scrollLeft = 300;
      fireEvent.keyDown(searchInput, { key: 'Enter' });
      expect(scrollContainer.scrollLeft).toBe(0);
    });
  });
});
