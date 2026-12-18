import { render, screen, act, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach, beforeAll } from 'vitest';
import { PdfJsViewer } from '../../../components/documents/PdfJsViewer';
import { usePdfDocument } from '../../../hooks/usePdfDocument';
import * as api from '../../../services/api';

// Mock hook
vi.mock('../../../hooks/usePdfDocument', () => ({
  usePdfDocument: vi.fn(),
}));

// Mock PdfPage component
vi.mock('../../../components/documents/PdfPage', () => ({
  PdfPage: ({ pageNumber }) => (
    <div data-testid="pdf-page" data-page={pageNumber}>
      Page {pageNumber}
    </div>
  ),
}));

// Mock API service
vi.mock('../../../services/api');

// Mock IntersectionObserver
const mockIntersectionObserver = vi.fn();
let intersectionCallback;

beforeAll(() => {
  vi.stubGlobal(
    'IntersectionObserver',
    vi.fn(function (callback) {
      intersectionCallback = callback;
      return {
        observe: mockIntersectionObserver,
        unobserve: vi.fn(),
        disconnect: vi.fn(),
      };
    })
  );
});

describe('PdfJsViewer', () => {
  const mockOnPageChange = vi.fn();
  const viewId = 'view_123';
  const pdfUrl = 'https://example.com/test.pdf';

  beforeEach(() => {
    vi.useFakeTimers();
    vi.clearAllMocks();
    mockIntersectionObserver.mockClear();
    intersectionCallback = undefined;

    // Default mock implementation
    usePdfDocument.mockReturnValue({
      pdfDoc: { numPages: 3 },
      numPages: 3,
      pageDimensions: [
        { width: 612, height: 792 },
        { width: 612, height: 792 },
        { width: 612, height: 792 },
      ],
      loading: false,
      error: null,
    });
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  const renderComponent = (props = {}) => {
    const defaultProps = {
      pdfUrl,
      title: 'Test PDF',
      viewId: null,
      zoomLevel: 1,
      onPageChange: mockOnPageChange,
    };
    return render(<PdfJsViewer {...defaultProps} {...props} />);
  };

  const getPageElement = (pageNumber) => {
    const pageDiv = screen.getByText(`Page ${pageNumber}`);
    return pageDiv.parentElement;
  };

  const triggerIntersection = (pageNumber, isIntersecting = true, intersectionRatio = 0.8) => {
    if (!intersectionCallback) {
      throw new Error('IntersectionObserver callback not captured');
    }
    const target = getPageElement(pageNumber);
    act(() => {
      intersectionCallback([{ target, isIntersecting, intersectionRatio }]);
    });
  };

  it('should render loading state when hook is loading', () => {
    usePdfDocument.mockReturnValue({
      pdfDoc: null,
      numPages: 0,
      pageDimensions: [],
      loading: true,
      error: null,
    });

    const { container } = renderComponent();
    expect(container.textContent).not.toContain('Page 1');
    expect(screen.queryAllByTestId('pdf-page')).toHaveLength(0);
  });

  it('should render error state when hook has error', () => {
    usePdfDocument.mockReturnValue({
      pdfDoc: null,
      numPages: 0,
      pageDimensions: [],
      loading: false,
      error: new Error('Failed to load PDF file'),
    });

    renderComponent();
    expect(screen.getByText('Failed to load preview')).toBeInTheDocument();
    expect(screen.getByText('Failed to load PDF file')).toBeInTheDocument();
  });

  it('should hide fallback download link on error when allowDownload is false or watermark is enabled', () => {
    usePdfDocument.mockReturnValue({
      pdfDoc: null,
      numPages: 0,
      pageDimensions: [],
      loading: false,
      error: new Error('Failed to load PDF file'),
    });

    const { unmount } = renderComponent({ allowDownload: false });
    expect(screen.queryByRole('link', { name: /Download the PDF/i })).not.toBeInTheDocument();
    unmount();

    const { unmount: unmount2 } = renderComponent({ allowDownload: true, watermarkText: 'CONFIDENTIAL' });
    expect(screen.queryByRole('link', { name: /Download the PDF/i })).not.toBeInTheDocument();
    unmount2();

    renderComponent({ allowDownload: true, isWatermarked: true, watermarkText: '' });
    expect(screen.queryByRole('link', { name: /Download the PDF/i })).not.toBeInTheDocument();
  });

  it('should render fallback download link on error only when allowDownload is true and no watermark', () => {
    usePdfDocument.mockReturnValue({
      pdfDoc: null,
      numPages: 0,
      pageDimensions: [],
      loading: false,
      error: new Error('Failed to load PDF file'),
    });

    renderComponent({ allowDownload: true, watermarkText: '' });
    expect(screen.getByRole('link', { name: /Download the PDF/i })).toBeInTheDocument();
  });

  it('should render all pages correctly', () => {
    renderComponent();
    expect(screen.getAllByTestId('pdf-page')).toHaveLength(3);
    expect(screen.getByText('Page 1')).toBeInTheDocument();
    expect(screen.getByText('Page 2')).toBeInTheDocument();
    expect(screen.getByText('Page 3')).toBeInTheDocument();
  });

  it('should not render a duplicate CSS watermark overlay when watermarkText is provided', () => {
    const { container } = renderComponent({ watermarkText: 'CONFIDENTIAL - viewer@example.com', isWatermarked: true });
    expect(container.querySelector('[aria-hidden="true"]')).toBeNull();
  });

  it('should call onPageChange when a new page becomes visible', () => {
    renderComponent();
    triggerIntersection(2);
    expect(mockOnPageChange).toHaveBeenCalledWith(2);
  });

  it('should track active viewing time per page when viewId is provided', () => {
    const { unmount } = renderComponent({ viewId });

    act(() => {
      vi.advanceTimersByTime(5000); // 5 seconds on page 1
    });

    unmount();

    expect(api.recordPageView).toHaveBeenCalledTimes(1);
    expect(api.recordPageView).toHaveBeenCalledWith(
      { view_session: viewId, page_number: 1, duration_seconds: 5 },
      false
    );
  });

  describe('flushing on tab hide and unload', () => {
    const setTabHidden = (hidden) => {
      Object.defineProperty(document, 'hidden', { value: hidden, configurable: true });
      document.dispatchEvent(new Event('visibilitychange'));
    };

    afterEach(() => {
      delete document.hidden;
    });

    it('should flush once when the tab is hidden and not count hidden time', () => {
      const { unmount } = renderComponent({ viewId });

      act(() => {
        vi.advanceTimersByTime(4000);
      });
      act(() => {
        setTabHidden(true);
      });

      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        { view_session: viewId, page_number: 1, duration_seconds: 4 },
        true
      );

      act(() => {
        vi.advanceTimersByTime(6000); // hidden, must not count
      });
      act(() => {
        setTabHidden(false);
      });
      act(() => {
        vi.advanceTimersByTime(3000);
      });

      unmount();

      expect(api.recordPageView).toHaveBeenCalledTimes(2);
      expect(api.recordPageView).toHaveBeenLastCalledWith(
        { view_session: viewId, page_number: 1, duration_seconds: 3 },
        false
      );
    });

    it('should not send the same seconds again on unmount after beforeunload', () => {
      const { unmount } = renderComponent({ viewId });

      act(() => {
        vi.advanceTimersByTime(5000);
      });
      act(() => {
        window.dispatchEvent(new Event('beforeunload'));
      });

      unmount();

      expect(api.recordPageView).toHaveBeenCalledTimes(1);
      expect(api.recordPageView).toHaveBeenCalledWith(
        { view_session: viewId, page_number: 1, duration_seconds: 5 },
        true
      );
    });
  });

  it('should pause tracking on user inactivity and resume on activity', () => {
    const { unmount } = renderComponent({ viewId });
    const INACTIVITY_TIMEOUT = 60000;

    // 10 seconds active
    act(() => {
      vi.advanceTimersByTime(10000);
    });

    // Inactivity fires
    act(() => {
      vi.advanceTimersByTime(INACTIVITY_TIMEOUT);
    });

    // 5 more seconds inactive
    act(() => {
      vi.advanceTimersByTime(5000);
    });

    // Activity triggered
    fireEvent.mouseMove(document.body);

    // 5 more seconds active
    act(() => {
      vi.advanceTimersByTime(5000);
    });

    unmount();

    // Total active: 60s (before inactivity) + 5s (after activity) = 65s
    expect(api.recordPageView).toHaveBeenCalledWith(
      expect.objectContaining({ duration_seconds: 65 }),
      false
    );
  });

  it('should resume tracking on inner scroll, wheel, or touch events', () => {
    const { container, unmount } = renderComponent({ viewId });
    const INACTIVITY_TIMEOUT = 60000;

    // Advance into inactivity
    act(() => {
      vi.advanceTimersByTime(INACTIVITY_TIMEOUT + 5000);
    });

    // Inner scroll container activity via wheel event
    const scrollContainer = container.querySelector('.overflow-y-auto');
    expect(scrollContainer).toBeTruthy();

    act(() => {
      fireEvent.wheel(scrollContainer);
    });

    // 10 more seconds active
    act(() => {
      vi.advanceTimersByTime(10000);
    });

    unmount();

    // Total active: 60s + 10s = 70s
    expect(api.recordPageView).toHaveBeenCalledWith(
      expect.objectContaining({ duration_seconds: 70 }),
      false
    );
  });

  it('does not reset inactivity when viewer rerenders while reader is idle', () => {
    const { rerender, unmount } = renderComponent({ viewId });
    const INACTIVITY_TIMEOUT = 60000;

    // Reader becomes inactive after 65 seconds
    act(() => {
      vi.advanceTimersByTime(INACTIVITY_TIMEOUT + 5000);
    });

    // Rerender with changed zoom (which rebinds scrollContainer)
    rerender(<PdfJsViewer pdfUrl={pdfUrl} title="Test PDF" onPageChange={mockOnPageChange} viewId={viewId} zoomLevel={1.5} />);

    // Advance another 10 seconds without any user interaction
    act(() => {
      vi.advanceTimersByTime(10000);
    });

    unmount();

    // Active time should strictly remain 60s
    expect(api.recordPageView).toHaveBeenCalledWith(
      expect.objectContaining({ duration_seconds: 60 }),
      false
    );
  });

  it('should send tracking data when page changes', () => {
    renderComponent({ viewId });

    act(() => {
      vi.advanceTimersByTime(8000); // 8 seconds page 1
    });

    triggerIntersection(2);

    expect(api.recordPageView).toHaveBeenCalledTimes(1);
    expect(api.recordPageView).toHaveBeenCalledWith(
      { view_session: viewId, page_number: 1, duration_seconds: 8 },
      false
    );
    expect(mockOnPageChange).toHaveBeenCalledWith(2);

    act(() => {
      vi.advanceTimersByTime(4000); // 4 seconds page 2
    });

    triggerIntersection(2, false, 0);
    triggerIntersection(3);

    expect(api.recordPageView).toHaveBeenCalledTimes(2);
    expect(api.recordPageView).toHaveBeenCalledWith(
      { view_session: viewId, page_number: 2, duration_seconds: 4 },
      false
    );
    expect(mockOnPageChange).toHaveBeenCalledWith(3);
  });

  it('should render absolute-positioned hyperlink overlays when page_links metadata in documentData is present', () => {
    const documentDataWithLinks = {
      pages: [
        {
          page_number: 1,
          url: '/page1.png',
          page_links: {
            links: [
              {
                url: 'https://example.com/overlay-link',
                bbox: { left: 10, top: 20, width: 30, height: 40 },
              },
              {
                url: 'javascript:alert(1)',
                bbox: { left: 15, top: 25, width: 30, height: 40 },
              },
              {
                url: 'https://example.com/missing-bbox',
                bbox: null,
              }
            ],
          },
        },
      ],
    };

    renderComponent({ documentData: documentDataWithLinks, viewId });

    const linkElement = screen.getByRole('link');
    expect(linkElement).toBeInTheDocument();
    expect(linkElement).toHaveAttribute('href', 'https://example.com/overlay-link');
    expect(linkElement).toHaveAttribute('target', '_blank');
    expect(linkElement).toHaveAttribute('rel', 'noopener noreferrer');
    expect(linkElement).toHaveStyle({
      left: '10%',
      top: '20%',
      width: '30%',
      height: '40%',
    });

    const allLinks = screen.getAllByRole('link');
    expect(allLinks).toHaveLength(1);

    // Simulate clicking the link
    fireEvent.click(linkElement);
    expect(api.recordLinkClick).toHaveBeenCalledTimes(1);
    expect(api.recordLinkClick).toHaveBeenCalledWith({
      view_session: viewId,
      page_number: 1,
      url: 'https://example.com/overlay-link',
    });
  });
});
