import { renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mockGetDocument = vi.fn();

vi.mock('pdfjs-dist', () => ({
  GlobalWorkerOptions: { workerSrc: '' },
  getDocument: (...args) => mockGetDocument(...args),
}));

vi.mock('../../pdf-worker-polyfill.js?worker&url', () => ({
  default: '/mock-pdf-worker.js',
}));

import { usePdfDocument } from '../../hooks/usePdfDocument';

describe('usePdfDocument', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('passes wasmUrl, cMapUrl, and standardFontDataUrl to pdfjsLib.getDocument', async () => {
    const mockPage = {
      getViewport: vi.fn(() => ({ width: 612, height: 792 })),
    };
    const mockDoc = {
      numPages: 1,
      getPage: vi.fn().mockResolvedValue(mockPage),
      destroy: vi.fn(),
    };
    mockGetDocument.mockReturnValue({
      promise: Promise.resolve(mockDoc),
      destroy: vi.fn(),
    });

    const { result } = renderHook(() => usePdfDocument('/api/v1/links/test/preview-pdf/'));

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(mockGetDocument).toHaveBeenCalledTimes(1);
    const callArg = mockGetDocument.mock.calls[0][0];
    expect(callArg.url).toBe('/api/v1/links/test/preview-pdf/');
    expect(callArg.withCredentials).toBe(true);
    expect(callArg.wasmUrl).toMatch(/\/pdfjs\/wasm\/$/);
    expect(callArg.cMapUrl).toMatch(/\/pdfjs\/cmaps\/$/);
    expect(callArg.cMapPacked).toBe(true);
    expect(callArg.standardFontDataUrl).toMatch(/\/pdfjs\/standard_fonts\/$/);
    expect(result.current.numPages).toBe(1);
    expect(result.current.pageDimensions).toEqual([{ width: 612, height: 792 }]);
  });
});
