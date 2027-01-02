import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import '../../../i18n';
import { ViewerToolbar } from '../../../components/viewer/ViewerToolbar';

describe('ViewerToolbar', () => {
  const mockOnPageChange = vi.fn();
  const mockOnZoomIn = vi.fn();
  const mockOnZoomOut = vi.fn();
  const mockOnFitWidth = vi.fn();
  const mockOnFullScreen = vi.fn();
  const mockOnPrint = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  const renderComponent = (props = {}) => {
    return render(
      <ViewerToolbar
        currentPage={3}
        totalPages={10}
        onPageChange={mockOnPageChange}
        zoomLevel={1}
        onZoomIn={mockOnZoomIn}
        onZoomOut={mockOnZoomOut}
        onFitWidth={mockOnFitWidth}
        onFullScreen={mockOnFullScreen}
        onPrint={mockOnPrint}
        allowDownload={true}
        downloadUrl="https://example.com/file.pdf"
        downloadFileName="test.pdf"
        viewId="test-view-id"
        {...props}
      />
    );
  };

  it('renders all controls correctly', () => {
    renderComponent();
    
    // Check page navigation
    expect(screen.getByTitle('Previous page')).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveValue('3');
    expect(screen.getByText('/ 10')).toBeInTheDocument();
    expect(screen.getByTitle('Next page')).toBeInTheDocument();

    // Check zoom controls
    expect(screen.getByTitle('Zoom out')).toBeInTheDocument();
    expect(screen.getByText('100%')).toBeInTheDocument();
    expect(screen.getByTitle('Zoom in')).toBeInTheDocument();
    expect(screen.getByTitle('Fit to width')).toBeInTheDocument();

    // Check actions
    expect(screen.getByTitle('Download file')).toBeInTheDocument();
    expect(screen.getByTitle('Print document')).toBeInTheDocument();
    expect(screen.getByTitle('Toggle fullscreen')).toBeInTheDocument();
  });

  it('triggers onZoomIn and onZoomOut callbacks', async () => {
    renderComponent();
    
    await userEvent.click(screen.getByTitle('Zoom in'));
    expect(mockOnZoomIn).toHaveBeenCalledTimes(1);

    await userEvent.click(screen.getByTitle('Zoom out'));
    expect(mockOnZoomOut).toHaveBeenCalledTimes(1);
  });

  it('triggers onFitWidth callback', async () => {
    renderComponent();
    
    await userEvent.click(screen.getByTitle('Fit to width'));
    expect(mockOnFitWidth).toHaveBeenCalledTimes(1);
  });

  it('triggers onFullScreen callback', async () => {
    renderComponent();
    
    await userEvent.click(screen.getByTitle('Toggle fullscreen'));
    expect(mockOnFullScreen).toHaveBeenCalledTimes(1);
  });

  it('triggers onPrint callback', async () => {
    renderComponent();
    
    await userEvent.click(screen.getByTitle('Print document'));
    expect(mockOnPrint).toHaveBeenCalledTimes(1);
  });

  it('disables previous page button on first page', () => {
    renderComponent({ currentPage: 1 });
    expect(screen.getByTitle('Previous page')).toBeDisabled();
    expect(screen.getByTitle('Next page')).toBeEnabled();
  });

  it('disables next page button on last page', () => {
    renderComponent({ currentPage: 10 });
    expect(screen.getByTitle('Previous page')).toBeEnabled();
    expect(screen.getByTitle('Next page')).toBeDisabled();
  });

  it('handles page number input jump on enter', async () => {
    renderComponent();
    
    const input = screen.getByRole('textbox');
    await userEvent.clear(input);
    await userEvent.type(input, '5{Enter}');

    expect(mockOnPageChange).toHaveBeenCalledWith(5);
  });

  it('handles page number input jump on blur', async () => {
    renderComponent();
    
    const input = screen.getByRole('textbox');
    await userEvent.clear(input);
    await userEvent.type(input, '8');
    input.blur();

    expect(mockOnPageChange).toHaveBeenCalledWith(8);
  });

  it('resets input value if typed page number is out of range', async () => {
    renderComponent();
    
    const input = screen.getByRole('textbox');
    await userEvent.clear(input);
    await userEvent.type(input, '15{Enter}');

    expect(mockOnPageChange).not.toHaveBeenCalled();
    expect(input).toHaveValue('3');
  });

  it('resets input value if typed page number is invalid', async () => {
    renderComponent();
    
    const input = screen.getByRole('textbox');
    await userEvent.clear(input);
    await userEvent.type(input, 'invalid{Enter}');

    expect(mockOnPageChange).not.toHaveBeenCalled();
    expect(input).toHaveValue('3');
  });

  it('hides download button when allowDownload is false', () => {
    renderComponent({ allowDownload: false });
    expect(screen.queryByTitle('Download file')).not.toBeInTheDocument();
  });

  it('hides print button when allowDownload is false', () => {
    renderComponent({ allowDownload: false });
    expect(screen.queryByTitle('Print document')).not.toBeInTheDocument();
  });

  it('hides print button when previewMode is spreadsheet or markdown', () => {
    const { unmount } = renderComponent({ allowDownload: true, previewMode: 'spreadsheet' });
    expect(screen.queryByTitle('Print document')).not.toBeInTheDocument();
    unmount();

    renderComponent({ allowDownload: true, previewMode: 'markdown' });
    expect(screen.queryByTitle('Print document')).not.toBeInTheDocument();
  });

  it('allows zooming out down to 0.35 zoom level', () => {
    renderComponent({ zoomLevel: 0.45 });
    expect(screen.getByTitle('Zoom out')).not.toBeDisabled();
  });

  it('exposes accessible toolbar semantics, fit-to-width pressed state, and optional watermarked pill', () => {
    renderComponent({ isFitActive: true, isWatermarked: true, showDownloadAction: false });

    const toolbar = screen.getByRole('toolbar', { name: 'Document controls' });
    expect(toolbar).toHaveAttribute('focusgroup', 'toolbar wrap');
    expect(screen.getByRole('group', { name: 'Page navigation' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Zoom controls' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Document actions' })).toBeInTheDocument();
    expect(screen.getAllByRole('separator').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByRole('button', { name: 'Fit to width' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();
    expect(screen.getByTestId('toolbar-watermarked-badge')).toHaveTextContent('Watermarked');
  });

  it('supports keyboard-only traversal on page 1 without trapping focus in the page-number input', async () => {
    const user = userEvent.setup();
    renderComponent({ currentPage: 1 });

    const pageInput = screen.getByRole('textbox', { name: 'Page number' });
    const nextPageBtn = screen.getByRole('button', { name: 'Next page' });
    const zoomOutBtn = screen.getByRole('button', { name: 'Zoom out' });
    const fullscreenBtn = screen.getByRole('button', { name: 'Toggle fullscreen' });

    // Tab 1 lands on the page-number input; arrow keys inside it stay on the input for caret movement
    await user.tab();
    expect(pageInput).toHaveFocus();
    await user.keyboard('{ArrowRight}');
    expect(pageInput).toHaveFocus();

    // Tab 2 moves directly into the toolbar button roving group (Next page, since Previous page is disabled)
    await user.tab();
    expect(nextPageBtn).toHaveFocus();
    expect(nextPageBtn).toHaveAttribute('tabindex', '0');

    // ArrowRight / End / Home traverse all enabled toolbar buttons without ever trapping focus
    await user.keyboard('{ArrowRight}');
    expect(zoomOutBtn).toHaveFocus();

    await user.keyboard('{End}');
    expect(fullscreenBtn).toHaveFocus();

    await user.keyboard('{Home}');
    expect(nextPageBtn).toHaveFocus();
  });

  it('lets Alt+ArrowLeft/Right bubble without moving toolbar focus', () => {
    const windowKeyDownSpy = vi.fn();
    window.addEventListener('keydown', windowKeyDownSpy);
    try {
      renderComponent();

      const prevPageBtn = screen.getByRole('button', { name: 'Previous page' });
      prevPageBtn.focus();

      prevPageBtn.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'ArrowRight', altKey: true, bubbles: true, cancelable: true })
      );

      expect(prevPageBtn).toHaveFocus();
      expect(windowKeyDownSpy).toHaveBeenCalledTimes(1);
    } finally {
      window.removeEventListener('keydown', windowKeyDownSpy);
    }
  });

  it('skips display:none controls during roving-tabindex navigation and resyncs on breakpoint changes', async () => {
    const matchMediaListeners = [];
    const originalMatchMedia = window.matchMedia;
    window.matchMedia = vi.fn().mockImplementation(() => ({
      matches: false,
      addEventListener: vi.fn((event, handler) => {
        if (event === 'change') matchMediaListeners.push(handler);
      }),
      removeEventListener: vi.fn(),
    }));

    try {
      renderComponent({ showDownloadAction: false });

      const prevPageBtn = screen.getByRole('button', { name: 'Previous page' });
      const zoomInBtn = screen.getByRole('button', { name: 'Zoom in' });
      const fitBtn = screen.getByRole('button', { name: 'Fit to width' });
      const printBtn = screen.getByRole('button', { name: 'Print document' });
      const fullscreenBtn = screen.getByRole('button', { name: 'Toggle fullscreen' });

      const setMdHidden = (isHidden) => {
        [fitBtn, printBtn, fullscreenBtn].forEach((btn) => {
          btn.style.display = isHidden ? 'none' : '';
        });
        matchMediaListeners.forEach((handler) => handler({ matches: !isHidden }));
      };

      // Simulate < 768px viewport where hidden md:inline-flex buttons have display: none
      setMdHidden(true);

      prevPageBtn.focus();
      await userEvent.keyboard('{End}');
      expect(zoomInBtn).toHaveFocus();
      expect(zoomInBtn).toHaveAttribute('tabindex', '0');
      expect(fitBtn).toHaveAttribute('tabindex', '-1');
      expect(printBtn).toHaveAttribute('tabindex', '-1');
      expect(fullscreenBtn).toHaveAttribute('tabindex', '-1');

      // When breakpoint expands to md (>= 768px) and buttons become visible, End reaches fullscreen
      setMdHidden(false);
      zoomInBtn.focus();
      await userEvent.keyboard('{End}');
      expect(fullscreenBtn).toHaveFocus();
      expect(fullscreenBtn).toHaveAttribute('tabindex', '0');

      // When viewport shrinks back below md while fullscreen held tabIndex=0, resync restores a visible tab stop
      setMdHidden(true);
      expect(fullscreenBtn).toHaveAttribute('tabindex', '-1');
      expect(prevPageBtn).toHaveAttribute('tabindex', '0');
    } finally {
      window.matchMedia = originalMatchMedia;
    }
  });
});
