globalThis.DOMMatrix = class DOMMatrix {};

import { render, screen, waitFor, fireEvent, act, within } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter, Routes, Route, useLocation, useNavigate } from 'react-router-dom';
import i18n from '../../i18n';
import { ShareLinkViewerPage } from '../../pages/ShareLinkViewerPage';
import * as api from '../../services/api';
import { printPdf } from '../../lib/print';

vi.mock('../../services/api');
vi.mock('../../lib/print', () => ({
  printPdf: vi.fn(),
  printImages: vi.fn(),
}));

// Mock child components to isolate the page component
vi.mock('../../components/viewer/PasswordForm', () => ({
  PasswordForm: ({ onSuccess, publicMeta }) => (
    <div>
      <span>Password Form</span>
      <span>{publicMeta?.owner_name || ''}</span>
      <button onClick={onSuccess}>Submit Password</button>
    </div>
  ),
}));

vi.mock('../../components/viewer/EmailForm', () => ({
  EmailForm: ({ onSuccess, publicMeta }) => (
    <div>
      <span>Email Form</span>
      <span>{publicMeta?.owner_name || ''}</span>
      <button onClick={onSuccess}>Submit Email</button>
    </div>
  ),
}));

vi.mock('../../components/viewer/NDAForm', () => ({
  NDAForm: ({ onSuccess, publicMeta }) => (
    <div>
      <span>NDA Form</span>
      <span>{publicMeta?.owner_name || ''}</span>
      <button onClick={() => onSuccess('mock-session-id')}>Submit NDA</button>
    </div>
  ),
}));

vi.mock('../../components/documents/PreviewViewer', () => ({
  PreviewViewer: () => <div>Preview Viewer</div>,
}));

vi.mock('../../components/documents/PreviewStatePanel', () => ({
  PreviewStatePanel: () => <div>This may take a moment for large documents.</div>,
}));

vi.mock('../../components/documents/PdfJsViewer', () => ({
  PdfJsViewer: () => <div>PdfJs Viewer</div>,
}));

vi.mock('../../components/viewer/ViewerToolbar', () => ({
  ViewerToolbar: ({ allowDownload, onPrint, previewMode }) => (
    <div>
      <div>Viewer Toolbar</div>
      {allowDownload && onPrint && previewMode !== 'spreadsheet' && previewMode !== 'markdown' && (
        <button data-testid="toolbar-print-btn" onClick={onPrint}>
          Print Document
        </button>
      )}
    </div>
  ),
}));

vi.mock('../../components/viewer/QnAPanel', () => ({
  QnAPanel: ({ open, dataroomDocumentId, contextLabel }) => (
    <div data-testid="qna-panel">
      {open ? 'Q&A Open' : 'Q&A Closed'}
      <span>{dataroomDocumentId || 'document-context'}</span>
      <span data-testid="qna-context-label">{contextLabel}</span>
    </div>
  ),
}));

describe('ShareLinkViewerPage', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.useRealTimers();
    window.sessionStorage.clear();
    api.getPublicQnaSummary.mockResolvedValue({ data: { thread_count: 0 } });
  });

  afterEach(async () => {
    vi.useRealTimers();
    await i18n.changeLanguage('en');
  });

  const mockDocumentData = {
    id: 'doc_123',
    name: 'Test Document',
    type: 'pdf',
    num_pages: 3,
    pages: [{ page_number: 1, url: '/page1.png' }],
    link_settings: { id: 'link_abc', allow_download: true },
  };

  const mockViewData = {
    id: 'view_123',
  };
  const mockPublicMeta = {
    owner_name: 'Alice Owner',
  };

  const renderComponent = (route) => {
    return render(
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path="/view/:slug" element={<ShareLinkViewerPage />} />
        </Routes>
      </MemoryRouter>
    );
  };

  it('shows loading state initially', () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockReturnValue(new Promise(() => {})); // Never resolves
    renderComponent('/view/test-slug');
    // Find skeletons by checking for the animation class
    const skeletons = document.querySelectorAll('.animate-pulse');
    expect(skeletons.length).toBeGreaterThan(0);
  });

  it('shows DataroomLoadingProgress when publicMeta is a dataroom during loading', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({
      data: { target_type: 'dataroom', target_name: 'Confidential M&A', owner_name: 'Alice Owner' },
    });
    api.getShareLinkViewData.mockReturnValue(new Promise(() => {})); // Never resolves
    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('Confidential M&A')).toBeInTheDocument();
      expect(screen.getByRole('status')).toBeInTheDocument();
    });
  });

  it('shows error message on API failure', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockRejectedValue({
      response: { data: { message: 'This link is expired.' } },
    });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText(/error/i)).toBeInTheDocument();
    });
    expect(screen.getByText('This link is expired.')).toBeInTheDocument();
  });

  it('localizes error messages using getLocalizedErrorMessage', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockRejectedValue({
      response: { data: { message: 'This link has expired.' } },
    });

    await i18n.changeLanguage('zh-hans');
    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('此链接已到期。')).toBeInTheDocument();
    });
  });

  it('renders PasswordForm when protectionType is password', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockRejectedValue({
      response: { status: 401, data: { protectionType: 'password' } },
    });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('Password Form')).toBeInTheDocument();
    });
    expect(screen.getByText('Alice Owner')).toBeInTheDocument();
  });

  it('renders EmailForm when protectionType is email', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockRejectedValue({
      response: { status: 401, data: { protectionType: 'email' } },
    });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('Email Form')).toBeInTheDocument();
    });
    expect(screen.getByText('Alice Owner')).toBeInTheDocument();
  });

  it('fetches data again after successful password submission', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    // Initial load fails with password protection
    api.getShareLinkViewData.mockRejectedValueOnce({
      response: { status: 401, data: { protectionType: 'password' } },
    });

    // Second load (after password) succeeds
    api.getShareLinkViewData.mockResolvedValueOnce({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('Password Form')).toBeInTheDocument();
    });

    // Simulate successful password submission
    const submitButton = screen.getByRole('button', { name: /submit password/i });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(screen.getByText('Preview Viewer')).toBeInTheDocument();
    });

    expect(api.getShareLinkViewData).toHaveBeenCalledTimes(2);
  });

  it('fetches data successfully and renders the viewer', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByText('Preview Viewer')).toBeInTheDocument();
    });
    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      previewToken: null,
      accessToken: null,
      dataroomDocumentId: null,
      parentId: null,
    });
    expect(api.createViewSession).toHaveBeenCalledWith({ share_link: 'link_abc' });
  });

  it('keeps polling after a background preview poll fails', async () => {
    vi.useFakeTimers();
    const pendingDocumentData = {
      ...mockDocumentData,
      pages: [],
      preview_status: 'processing',
      render_status: 'queued',
      download_url: '/download/test.pdf',
    };

    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData
      .mockResolvedValueOnce({ data: pendingDocumentData })
      .mockRejectedValueOnce({ response: { status: 502, data: { message: 'Bad Gateway' } } })
      .mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug');

    // Flush initial mock promises and lazy component
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });

    expect(screen.getByText('This may take a moment for large documents.')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    // Flush the second fetch promise
    await act(async () => {
      await Promise.resolve();
    });
    expect(api.getShareLinkViewData).toHaveBeenCalledTimes(2);

    expect(screen.queryByText(/error/i)).not.toBeInTheDocument();
    expect(screen.queryByText('Bad Gateway')).not.toBeInTheDocument();
    expect(screen.getByText('This may take a moment for large documents.')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    // Flush the third fetch promise
    await act(async () => {
      await Promise.resolve();
    });
    expect(api.getShareLinkViewData).toHaveBeenCalledTimes(3);
    expect(api.getShareLinkViewData).toHaveBeenNthCalledWith(1, 'test-slug', {
      previewToken: null,
      accessToken: null,
      dataroomDocumentId: null,
      parentId: null,
    });
    expect(api.getShareLinkViewData).toHaveBeenNthCalledWith(
      2,
      'test-slug',
      {
        previewToken: null,
        accessToken: null,
        dataroomDocumentId: null,
        parentId: null,
      },
      { skipProgressBar: true }
    );
    expect(api.getShareLinkViewData).toHaveBeenNthCalledWith(
      3,
      'test-slug',
      {
        previewToken: null,
        accessToken: null,
        dataroomDocumentId: null,
        parentId: null,
      },
      { skipProgressBar: true }
    );
    expect(api.getPublicQnaSummary).toHaveBeenCalledTimes(1);
  });

  it('passes accessToken from URL to API call', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug?accessToken=my-secret-token');

    await waitFor(() => {
      expect(screen.getByText('Preview Viewer')).toBeInTheDocument();
    });

    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      previewToken: null,
      accessToken: 'my-secret-token',
      dataroomDocumentId: null,
      parentId: null,
    });
  });

  it('passes parent_id from URL to API call for dataroom scope', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({
      data: { link_type: 'dataroom', id: 'dr1', name: 'Room', items: [], breadcrumbs: [], link_settings: { id: 'link_abc' } },
    });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug?parent_id=folder-123');

    await waitFor(() => {
      expect(api.getShareLinkViewData).toHaveBeenCalled();
    });

    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      previewToken: null,
      accessToken: null,
      dataroomDocumentId: null,
      parentId: 'folder-123',
    });
  });

  it('opens Q&A panel for a document share link after view session exists', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByLabelText(/open q&a/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByLabelText(/open q&a/i));

    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Open');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('document-context');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Test Document');
  });

  it('hides the Q&A button when Q&A is disabled for the link', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({
      data: {
        ...mockDocumentData,
        link_settings: { ...mockDocumentData.link_settings, enable_qna: false },
      },
    });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByRole('heading', { name: 'Test Document' })).toBeInTheDocument();
    });

    expect(screen.queryByLabelText(/open q&a/i)).not.toBeInTheDocument();
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Closed');
  });

  it('displays document Q&A thread count on the Q&A button', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });
    api.getPublicQnaSummary.mockResolvedValue({ data: { thread_count: 2, open_thread_count: 2, message_count: 3 } });

    renderComponent('/view/test-slug');

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Open Q&A, 2 threads' })).toBeInTheDocument();
    });
    expect(api.getPublicQnaSummary).toHaveBeenCalledWith('test-slug', {
      viewSessionId: 'view_123',
      dataroomDocumentId: null,
    });
  });

  it('passes dataroom document id into Q&A panel for dataroom document view', async () => {
    api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
    api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
    api.createViewSession.mockResolvedValue({ data: mockViewData });

    renderComponent('/view/test-slug?dataroom_document_id=ddoc-123&view_session_id=view-123');

    await waitFor(() => {
      expect(screen.getByLabelText(/open q&a/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByLabelText(/open q&a/i));
 
     expect(screen.getByTestId('qna-panel')).toHaveTextContent('ddoc-123');
   });
 
   it('renders, copies link, and dismisses the Owner Preview banner when previewToken is present', async () => {
     // Mock navigator.clipboard
     const mockWriteText = vi.fn().mockResolvedValue(undefined);
     Object.defineProperty(navigator, 'clipboard', {
       value: { writeText: mockWriteText },
       writable: true,
       configurable: true,
     });
 
     api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
     api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
     api.createViewSession.mockResolvedValue({ data: mockViewData });
 
     renderComponent('/view/test-slug?previewToken=test-preview-token');
 
     await waitFor(() => {
       expect(screen.getByText(/Owner Preview Mode:/)).toBeInTheDocument();
     });
 
     const copyButton = screen.getByRole('button', { name: /copy the clean link/i });
     expect(copyButton).toBeInTheDocument();
 
     fireEvent.click(copyButton);
     expect(mockWriteText).toHaveBeenCalled();
     await waitFor(() => {
       expect(screen.getByRole('button', { name: /copied!/i })).toBeInTheDocument();
     });
 
     const dismissButton = screen.getByTitle('Dismiss banner');
     expect(dismissButton).toBeInTheDocument();
 
     fireEvent.click(dismissButton);
 
     expect(screen.queryByText(/Owner Preview Mode:/)).not.toBeInTheDocument();
    });

    it('renders localized preview banner in Chinese when language is switched', async () => {
      const mockWriteText = vi.fn().mockResolvedValue(undefined);
      Object.assign(navigator, {
        clipboard: {
          writeText: mockWriteText,
        },
      });

      await i18n.changeLanguage('zh-hans');
      api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
      api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
      api.createViewSession.mockResolvedValue({ data: mockViewData });

      renderComponent('/view/test-slug?previewToken=test-preview-token');

      await waitFor(() => {
        expect(screen.getByText(/所有者预览模式：/)).toBeInTheDocument();
      });

      const copyButton = screen.getByRole('button', { name: /复制原始链接/i });
      expect(copyButton).toBeInTheDocument();

      fireEvent.click(copyButton);
      expect(mockWriteText).toHaveBeenCalled();
      await waitFor(() => {
        expect(screen.getByRole('button', { name: /已复制！/i })).toBeInTheDocument();
      });

      const dismissButton = screen.getByTitle('关闭横幅');
      expect(dismissButton).toBeInTheDocument();

      fireEvent.click(dismissButton);
      expect(screen.queryByText(/所有者预览模式：/)).not.toBeInTheDocument();

      await i18n.changeLanguage('en');
    });

    it('does not trigger duplicate view-data or record-visit calls when clicking a document in sidebar', async () => {
      api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
      
      const dataroomData = {
        link_type: 'dataroom',
        id: 'dr1',
        name: 'Room',
        items: [
          { type: 'document', id: 'doc1', name: 'Document 1', document_type: 'pdf' },
          { type: 'document', id: 'doc2', name: 'Document 2', document_type: 'pdf' },
        ],
        breadcrumbs: [],
        link_settings: { id: 'link_abc' },
      };
      
      api.getShareLinkViewData.mockResolvedValueOnce({ data: dataroomData });
      api.createViewSession.mockResolvedValue({ data: mockViewData });
      api.recordDataroomVisit.mockResolvedValue({ data: { id: 'visit_1' } });

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: {
              id: 'doc1',
              name: 'Document 1',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', parent_folder_id: 'folder1' },
            },
          });
        }
        if (query.dataroomDocumentId === 'doc2') {
          return Promise.resolve({
            data: {
              id: 'doc2',
              name: 'Document 2',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', parent_folder_id: 'folder1' },
            },
          });
        }
        return Promise.resolve({ data: dataroomData });
      });

      renderComponent('/view/test-slug');

      const sidebar = within(await screen.findByRole('complementary', {}, { timeout: 3000 }));
      await sidebar.findByTitle('Document 1');
      await sidebar.findByTitle('Document 2');

      api.getShareLinkViewData.mockClear();
      api.recordDataroomVisit.mockClear();

      fireEvent.click(sidebar.getByTitle('Document 1'));
      await screen.findByText('PdfJs Viewer');
      await waitFor(() => {
        expect(api.recordDataroomVisit).toHaveBeenCalledTimes(1);
        expect(api.getShareLinkViewData).toHaveBeenCalledTimes(1);
      });

      fireEvent.click(sidebar.getByTitle('Document 2'));
      await waitFor(() => {
        expect(api.recordDataroomVisit).toHaveBeenCalledTimes(2);
        expect(api.getShareLinkViewData).toHaveBeenCalledTimes(2);
      });
    });

    it('does not trigger duplicate view-data calls when deep-linking to a dataroom document and view session is created asynchronously', async () => {
      api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
      
      const docData = {
        id: 'doc1',
        name: 'Document 1',
        type: 'document',
        link_type: 'document',
        preview_mode: 'client_pdf',
        link_settings: { id: 'link_abc', allow_download: true },
        dataroom_context: { id: 'dr1', name: 'Room', parent_folder_id: 'folder1' },
      };
      
      api.getShareLinkViewData.mockResolvedValue({ data: docData });
      api.createViewSession.mockResolvedValue({ data: { id: 'view-123' } });
      api.recordDataroomVisit.mockResolvedValue({ data: { id: 'visit_1' } });

      renderComponent('/view/test-slug?dataroom_document_id=doc1');

      await screen.findByText('PdfJs Viewer');

      // Wait for DataroomViewer's mount effects to flush before checking call counts,
      // since findByText resolves as soon as PdfJsViewer commits to the DOM.
      await waitFor(() => {
        expect(api.recordDataroomVisit).toHaveBeenCalledTimes(1);
      });
      expect(api.recordDataroomVisit).toHaveBeenCalledWith('view-123', {
        dataroomDocumentId: 'doc1',
      });
      const docCalls = api.getShareLinkViewData.mock.calls.filter(call => call[1]?.dataroomDocumentId === 'doc1');
      expect(docCalls.length).toBe(1);
    });

    it('renders NDAForm when protectionType is nda', async () => {
      api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
      api.getShareLinkViewData.mockRejectedValue({
        response: { status: 401, data: { protectionType: 'nda' } },
      });

      renderComponent('/view/test-slug');

      await waitFor(() => {
        expect(screen.getByText('NDA Form')).toBeInTheDocument();
      });
      expect(screen.getByText('Alice Owner')).toBeInTheDocument();
    });

    it('fetches data again after successful NDA submission', async () => {
      api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
      // Initial load fails with NDA protection
      api.getShareLinkViewData.mockRejectedValueOnce({
        response: { status: 401, data: { protectionType: 'nda' } },
      });

      // Second load (after NDA) succeeds
      api.getShareLinkViewData.mockResolvedValueOnce({ data: mockDocumentData });
      api.createViewSession.mockResolvedValue({ data: mockViewData });

      renderComponent('/view/test-slug');

      await waitFor(() => {
        expect(screen.getByText('NDA Form')).toBeInTheDocument();
      });

      // Simulate successful NDA acceptance
      const submitButton = screen.getByRole('button', { name: /submit nda/i });
      fireEvent.click(submitButton);

      await waitFor(() => {
        expect(screen.getByText('Preview Viewer')).toBeInTheDocument();
      });

      expect(api.getShareLinkViewData).toHaveBeenCalledTimes(2);
    });

    it('renders friendly link expired UI when view data returns 410 Gone', async () => {
      api.getShareLinkPublicMeta.mockRejectedValue({
        response: { status: 410, data: { message: 'This link has expired.' } },
      });
      api.getShareLinkViewData.mockRejectedValue({
        response: { status: 410, data: { message: 'This link has expired.' } },
      });

      renderComponent('/view/test-slug');

      await waitFor(() => {
        expect(screen.getByText('Link Expired')).toBeInTheDocument();
      });

      expect(
        screen.getByText('This share link has expired and is no longer accessible.')
      ).toBeInTheDocument();
      expect(
        screen.getByText('Please contact the document owner to request a new link.')
      ).toBeInTheDocument();
      // Ensure owner name is not leaked
      expect(screen.queryByText('Alice Owner')).not.toBeInTheDocument();
    });

    it('renders localized link expired UI when language is zh-hans', async () => {
      await i18n.changeLanguage('zh-hans');
      api.getShareLinkPublicMeta.mockRejectedValue({
        response: { status: 410, data: { message: 'This link has expired.' } },
      });
      api.getShareLinkViewData.mockRejectedValue({
        response: { status: 410, data: { message: 'This link has expired.' } },
      });

      renderComponent('/view/test-slug');

      await waitFor(() => {
        expect(screen.getByText('此链接已过期')).toBeInTheDocument();
      });

      expect(
        screen.getByText('该分享链接已超过有效期，无法继续访问。')
      ).toBeInTheDocument();
      expect(
        screen.getByText('如需查看该内容，请联系文档所有者获取最新链接。')
      ).toBeInTheDocument();
    });

    it('normalizes string error response and renders error screen without throwing', async () => {
      api.getShareLinkPublicMeta.mockRejectedValue(new Error('Network error'));
      api.getShareLinkViewData.mockRejectedValue({
        response: {
          status: 502,
          data: 'Bad Gateway',
        },
      });

      renderComponent('/view/test-slug');

      await waitFor(() => {
        expect(screen.getByText('Bad Gateway')).toBeInTheDocument();
      });
      expect(screen.getByText('Link Error')).toBeInTheDocument();
    });

    describe('Print Security Controls (T4-03)', () => {
      beforeEach(() => {
        vi.clearAllMocks();
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.createViewSession.mockResolvedValue({ data: mockViewData });
      });

      it('prints raw pdf_preview_url when allow_download is true and no watermark is configured', async () => {
        api.getShareLinkViewData.mockResolvedValue({
          data: {
            id: 'doc-1',
            name: 'test.pdf',
            type: 'pdf',
            preview_mode: 'client_pdf',
            pdf_preview_url: 'https://example.com/raw.pdf',
            link_settings: {
              allow_download: true,
              enable_watermark: false,
            },
          },
        });

        renderComponent('/view/test-slug');

        await waitFor(() => {
          expect(screen.getByTestId('toolbar-print-btn')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByTestId('toolbar-print-btn'));
        expect(printPdf).toHaveBeenCalledWith('https://example.com/raw.pdf');
      });

      it('routes printing through watermarked downloadUrl when watermark is enabled', async () => {
        api.getShareLinkViewData.mockResolvedValue({
          data: {
            id: 'doc-1',
            name: 'test.pdf',
            type: 'pdf',
            preview_mode: 'client_pdf',
            pdf_preview_url: 'https://example.com/raw.pdf',
            link_settings: {
              allow_download: true,
              enable_watermark: true,
              watermark_text: 'CONFIDENTIAL',
            },
          },
        });

        renderComponent('/view/test-slug');

        await waitFor(() => {
          expect(screen.getByTestId('toolbar-print-btn')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByTestId('toolbar-print-btn'));
        expect(printPdf).toHaveBeenCalledWith('/api/v1/links/test-slug/download-file/?inline=true');
        expect(printPdf).not.toHaveBeenCalledWith('https://example.com/raw.pdf');
      });

      it('routes printing through watermarked downloadUrl even if watermark_text is empty when enable_watermark is true', async () => {
        api.getShareLinkViewData.mockResolvedValue({
          data: {
            id: 'doc-1',
            name: 'test.pdf',
            type: 'pdf',
            preview_mode: 'client_pdf',
            pdf_preview_url: 'https://example.com/raw.pdf',
            link_settings: {
              allow_download: true,
              enable_watermark: true,
              watermark_text: '',
              resolved_watermark_text: '',
            },
          },
        });

        renderComponent('/view/test-slug');

        await waitFor(() => {
          expect(screen.getByTestId('toolbar-print-btn')).toBeInTheDocument();
        });

        fireEvent.click(screen.getByTestId('toolbar-print-btn'));
        expect(printPdf).toHaveBeenCalledWith('/api/v1/links/test-slug/download-file/?inline=true');
        expect(printPdf).not.toHaveBeenCalledWith('https://example.com/raw.pdf');
      });

      it('does not display print button or allow printing when allow_download is false', async () => {
        api.getShareLinkViewData.mockResolvedValue({
          data: {
            id: 'doc-1',
            name: 'test.pdf',
            type: 'pdf',
            preview_mode: 'client_pdf',
            pdf_preview_url: 'https://example.com/raw.pdf',
            link_settings: {
              allow_download: false,
            },
          },
        });

        renderComponent('/view/test-slug');

        await waitFor(() => {
          expect(screen.getByText('Viewer Toolbar')).toBeInTheDocument();
        });

        expect(screen.queryByTestId('toolbar-print-btn')).not.toBeInTheDocument();
        expect(printPdf).not.toHaveBeenCalled();

        const pill = screen.getByTestId('viewer-powered-by-pill');
        expect(pill).toBeInTheDocument();
        expect(pill).toHaveTextContent(/Powered by Coneshare/i);
        expect(pill).not.toHaveTextContent(/Secured/i);
        expect(screen.getByRole('link', { name: /powered by coneshare/i })).toHaveAttribute(
          'href',
          'https://www.coneshare.com/'
        );

        fireEvent.click(screen.getByRole('button', { name: /dismiss/i }));
        expect(screen.queryByTestId('viewer-powered-by-pill')).not.toBeInTheDocument();
      });

      it('renders EmailForm when view-data returns 403 with protectionType email for a stale access token', async () => {
        api.getShareLinkViewData.mockRejectedValue({
          response: {
            status: 403,
            data: {
              message: 'This email address is not authorized to access this link.',
              protectionType: 'email',
            },
          },
        });

        renderComponent('/view/test-slug?accessToken=stale-token');

        await waitFor(() => {
          expect(screen.getByText('Email Form')).toBeInTheDocument();
        });
      });

      it('ignores URL view_session_id, strips it from address bar, and stores new session in sessionStorage', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
        api.createViewSession.mockResolvedValue({ data: { id: 'fresh-session-1' } });

        const LocationProbe = () => {
          const location = useLocation();
          return <div data-testid="location-search">{location.search}</div>;
        };

        render(
          <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=ddoc-123&view_session_id=other-session-999']}>
            <Routes>
              <Route
                path="/view/:slug"
                element={
                  <>
                    <ShareLinkViewerPage />
                    <LocationProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        );

        await waitFor(() => {
          expect(api.createViewSession).toHaveBeenCalledWith({ share_link: 'link_abc' });
        });

        await waitFor(() => {
          expect(screen.getByTestId('location-search')).toHaveTextContent('?dataroom_document_id=ddoc-123');
          expect(screen.getByTestId('location-search').textContent).not.toContain('view_session_id');
        });
        expect(window.sessionStorage.getItem('coneshare_view_session_test-slug')).toBe('fresh-session-1');
      });

      it('restores viewId from sessionStorage on same-tab refresh without creating a duplicate session', async () => {
        window.sessionStorage.setItem('coneshare_view_session_test-slug', 'stored-session-42');
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });

        renderComponent('/view/test-slug');

        await waitFor(() => {
          expect(api.getPublicQnaSummary).toHaveBeenCalledWith('test-slug', {
            viewSessionId: 'stored-session-42',
            dataroomDocumentId: null,
          });
        });
        expect(api.createViewSession).not.toHaveBeenCalled();
      });

      it('writes returned referral_token to address bar and sessionStorage on first visit', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
        api.createViewSession.mockResolvedValue({
          data: { id: 'session-a', referral_token: 'tok-a-123456' },
        });

        const LocationProbe = () => {
          const location = useLocation();
          return <div data-testid="location-search">{location.search}</div>;
        };

        render(
          <MemoryRouter initialEntries={['/view/test-slug']}>
            <Routes>
              <Route
                path="/view/:slug"
                element={
                  <>
                    <ShareLinkViewerPage />
                    <LocationProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        );

        await waitFor(() => {
          expect(api.createViewSession).toHaveBeenCalledWith({ share_link: 'link_abc' });
          expect(screen.getByTestId('location-search')).toHaveTextContent('?ref=tok-a-123456');
        });
        expect(window.sessionStorage.getItem('coneshare_referral_token_test-slug')).toBe('tok-a-123456');
      });

      it('forwards incoming ref to createViewSession and replaces address bar ref with new session token', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
        api.createViewSession.mockResolvedValue({
          data: { id: 'session-b', referral_token: 'tok-b-654321' },
        });

        const LocationProbe = () => {
          const location = useLocation();
          return <div data-testid="location-search">{location.search}</div>;
        };

        render(
          <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=ddoc-123&ref=tok-a-123456']}>
            <Routes>
              <Route
                path="/view/:slug"
                element={
                  <>
                    <ShareLinkViewerPage />
                    <LocationProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        );

        await waitFor(() => {
          expect(api.createViewSession).toHaveBeenCalledWith({
            share_link: 'link_abc',
            ref: 'tok-a-123456',
          });
        });

        await waitFor(() => {
          const search = screen.getByTestId('location-search').textContent;
          expect(search).toContain('dataroom_document_id=ddoc-123');
          expect(search).toContain('ref=tok-b-654321');
          expect(search).not.toContain('tok-a-123456');
        });
        expect(window.sessionStorage.getItem('coneshare_referral_token_test-slug')).toBe('tok-b-654321');
      });

      it('does not forward ref or update address bar ref in preview mode', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });
        api.createViewSession.mockResolvedValue({
          data: { id: 'preview-session', referral_token: 'tok-preview1' },
        });

        const LocationProbe = () => {
          const location = useLocation();
          return <div data-testid="location-search">{location.search}</div>;
        };

        render(
          <MemoryRouter initialEntries={['/view/test-slug?previewToken=prev-1&ref=tok-a-123456']}>
            <Routes>
              <Route
                path="/view/:slug"
                element={
                  <>
                    <ShareLinkViewerPage />
                    <LocationProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        );

        await waitFor(() => {
          expect(api.createViewSession).toHaveBeenCalledWith({ share_link: 'link_abc' });
        });
        expect(screen.getByTestId('location-search').textContent).not.toContain('tok-preview1');
        expect(window.sessionStorage.getItem('coneshare_referral_token_test-slug')).toBeNull();
      });

      it('preserves query params updated while createViewSession is in flight when syncing ref', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({ data: mockDocumentData });

        let resolveSession;
        api.createViewSession.mockReturnValue(
          new Promise((resolve) => {
            resolveSession = resolve;
          })
        );

        const LocationAndNavProbe = () => {
          const location = useLocation();
          const navigate = useNavigate();
          return (
            <>
              <div data-testid="location-search">{location.search}</div>
              <button
                type="button"
                onClick={() => navigate('/view/test-slug?parent_id=folder-1')}
              >
                Open Folder
              </button>
            </>
          );
        };

        render(
          <MemoryRouter initialEntries={['/view/test-slug']}>
            <Routes>
              <Route
                path="/view/:slug"
                element={
                  <>
                    <ShareLinkViewerPage />
                    <LocationAndNavProbe />
                  </>
                }
              />
            </Routes>
          </MemoryRouter>
        );

        await waitFor(() => {
          expect(api.createViewSession).toHaveBeenCalledWith({ share_link: 'link_abc' });
        });

        // User navigates into a folder before createViewSession resolves
        fireEvent.click(screen.getByRole('button', { name: 'Open Folder' }));
        await waitFor(() => {
          expect(screen.getByTestId('location-search')).toHaveTextContent('?parent_id=folder-1');
        });

        // Now createViewSession resolves and syncs referral_token into URL
        await act(async () => {
          resolveSession({ data: { id: 'session-fresh', referral_token: 'tok-fresh-1' } });
        });

        await waitFor(() => {
          const search = screen.getByTestId('location-search').textContent;
          expect(search).toContain('parent_id=folder-1');
          expect(search).toContain('ref=tok-fresh-1');
        });
      });

      it('renders ExternalSigningBar with version-bound downloadUrl for download-only PDFs', async () => {
        api.getShareLinkPublicMeta.mockResolvedValue({ data: mockPublicMeta });
        api.getShareLinkViewData.mockResolvedValue({
          data: {
            ...mockDocumentData,
            link_type: 'document',
            type: 'pdf',
            download_only: true,
            preview_mode: 'none',
            link_settings: {
              ...mockDocumentData.link_settings,
              allow_download: true,
              enable_external_signing: true,
            },
            external_signing: {
              enabled: true,
              max_upload_file_size_mb: 100,
              current_version: { id: 'ver-1', version_number: 1 },
              current_submission: null,
            },
          },
        });

        renderComponent('/view/test-slug');

        expect(await screen.findByText('External Signing')).toBeInTheDocument();
        expect(screen.getByTestId('external-sign-file-input')).toBeInTheDocument();
        expect(screen.getByRole('link', { name: /1. Download Original PDF/i })).toHaveAttribute(
          'href',
          '/api/v1/links/test-slug/download-file/?version_id=ver-1'
        );
      });
    });
  });

