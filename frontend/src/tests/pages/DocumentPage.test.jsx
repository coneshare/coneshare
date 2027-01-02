import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, Routes, Route, Link, useLocation } from 'react-router-dom';
import * as api from '../../services/api';
import i18n from '../../i18n';
import { toast } from 'sonner';

vi.mock('../../services/api');
vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
    loading: vi.fn(),
    dismiss: vi.fn(),
  },
}));
import { BreadcrumbProvider, useBreadcrumb } from '../../components/layout/BreadcrumbProvider';
import { Breadcrumbs } from '../../components/documents/Breadcrumbs';
import { DocumentPage } from '../../pages/DocumentPage';

// Mock child components to isolate the page
vi.mock('../../components/documents/DocumentHeader', () => ({
  DocumentHeader: ({ onUploadNewVersion, onDownload, onDelete, onRenameDocument, onUpdateDescription }) => (
    <div>
      <span>Document Header</span>
      <button onClick={onUploadNewVersion}>Upload New Version</button>
      <button onClick={onDownload}>Download</button>
      <button onClick={onDelete}>Delete</button>
      <button onClick={() => onRenameDocument('New Document Name')}>Rename</button>
      <button onClick={() => onUpdateDescription('Updated Description')}>Update Description</button>
    </div>
  ),
}));
// We don't mock VisitorsTable so we can test its integration with the page
vi.mock('../../components/documents/Stats', () => ({
  Stats: () => <div>Stats</div>,
}));
vi.mock('../../components/links/LinkSheet', () => ({
  LinkSheet: () => <div>Link Sheet</div>,
}));
vi.mock('../../components/documents/DocumentPreviewModal', () => ({
  DocumentPreviewModal: () => <div>Preview Modal</div>,
}));
vi.mock('../../components/qna/OwnerQnAManager', () => ({
  OwnerQnAManager: () => <div>Owner Q&A Manager</div>,
}));

let mockCurrentUser = { id: 'u1', role: 'user' };

vi.mock('../../contexts/UserProvider', () => ({
  useUser: () => ({
    user: mockCurrentUser,
    refreshUser: vi.fn(),
  }),
}));

describe('DocumentPage', () => {
  beforeEach(async () => {
    vi.resetAllMocks();
    await i18n.changeLanguage('en');
    mockCurrentUser = { id: 'u1', role: 'user' };
    api.getCloudProviders.mockResolvedValue({ data: [] });
    api.getCloudConnections.mockResolvedValue({ data: [] });
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [] });
    api.getOwnerQnaThreads.mockResolvedValue({ data: [] });
  });

  const mockDocument = { id: 'doc123', name: 'Test Doc', created_by: 'u1', share_links: [] };
  const mockStats = { total_views: 15 };
  const mockViewsPage1 = {
    count: 15,
    next: 'http://localhost/api/v1/documents/doc123/view-sessions/?page=2',
    previous: null,
    results: Array.from({ length: 10 }, (_, i) => ({
      id: `view_${i}`,
      viewer_email: `viewer${i + 1}@test.com`,
    })),
  };
  const mockViewsPage2 = {
    count: 15,
    next: null,
    previous: 'http://localhost/api/v1/documents/doc123/view-sessions/?page=1',
    results: Array.from({ length: 5 }, (_, i) => ({
      id: `view_${i + 10}`,
      viewer_email: `viewer${i + 11}@test.com`,
    })),
  };

  const renderComponent = (initialEntries = ['/documents/doc123']) => {
    return render(
      <MemoryRouter initialEntries={initialEntries}>
        <BreadcrumbProvider>
          <Routes>
            <Route path="/documents/:documentId" element={<DocumentPage />} />
            <Route path="/documents" element={<div>Documents Page</div>} />
          </Routes>
        </BreadcrumbProvider>
      </MemoryRouter>
    );
  };

  it('scrolls to Q&A section when URL hash is #qna after document loads', async () => {
    const scrollIntoViewMock = vi.fn();
    window.HTMLElement.prototype.scrollIntoView = scrollIntoViewMock;

    api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
    api.getDocumentStats.mockResolvedValue({ data: mockStats });
    api.getDocumentViews.mockResolvedValue({ data: { count: 0, next: null, previous: null, results: [] } });

    renderComponent(['/documents/doc123#qna']);

    await waitFor(() => {
      expect(screen.getByText('Owner Q&A Manager')).toBeInTheDocument();
    });

    await waitFor(() => {
      expect(scrollIntoViewMock).toHaveBeenCalledWith({ behavior: 'smooth', block: 'start' });
    });
  });

  it('handles pagination for view sessions table', async () => {
    api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
    api.getDocumentStats.mockResolvedValue({ data: mockStats });
    api.getDocumentViews.mockResolvedValueOnce({ data: mockViewsPage1 }); // First call

    renderComponent();

    // Wait for page 1 to load
    await waitFor(() => {
      expect(screen.getByText('viewer1@test.com')).toBeInTheDocument();
      expect(screen.getByText('viewer10@test.com')).toBeInTheDocument();
    });
    expect(screen.queryByText('viewer11@test.com')).not.toBeInTheDocument();

    // Mock for second page call
    api.getDocumentViews.mockResolvedValueOnce({ data: mockViewsPage2 });

    // Click next page button
    const nextButton = screen.getByRole('button', { name: /next page/i });
    fireEvent.click(nextButton);

    // Wait for page 2 to load
    await waitFor(() => {
      expect(api.getDocumentViews).toHaveBeenCalledWith('doc123', 2);
      expect(screen.getByText('viewer11@test.com')).toBeInTheDocument();
      expect(screen.getByText('viewer15@test.com')).toBeInTheDocument();
    });
    expect(screen.queryByText('viewer1@test.com')).not.toBeInTheDocument();

    // Check pagination text and state
    expect(screen.getByRole('button', { name: /next page/i })).toBeDisabled();
  });

  describe('Upload New Version', () => {
    beforeEach(() => {
      // Setup mocks for each test in this suite
      api.getDocumentDetails.mockResolvedValue({ data: { ...mockDocument, name: 'Test Doc.pdf' } });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: mockViewsPage1 });
      api.uploadNewVersion.mockResolvedValue({ data: { message: 'success' } });
    });

    it('clicking upload button triggers file input', async () => {
      const { container } = renderComponent();
      await screen.findByText('Document Header');

      const fileInput = container.querySelector('input[type="file"]');
      const clickSpy = vi.spyOn(fileInput, 'click').mockImplementation(() => {});

      const uploadButton = screen.getByRole('button', { name: /upload new version/i });
      fireEvent.click(uploadButton);

      expect(clickSpy).toHaveBeenCalled();
      clickSpy.mockRestore();
    });

    it('uploads a new version with a matching file type', async () => {
      const { container } = renderComponent();
      await screen.findByText('Document Header');

      const fileInput = container.querySelector('input[type="file"]');
      const mockPdfFile = new File(['new content'], 'new-version.pdf', { type: 'application/pdf' });

      fireEvent.change(fileInput, { target: { files: [mockPdfFile] } });

      await waitFor(() => {
        expect(api.uploadNewVersion).toHaveBeenCalledWith('doc123', mockPdfFile);
        expect(api.getDocumentExternalSignatures).toHaveBeenCalledTimes(2);
      });
      expect(screen.queryByText('File Type Mismatch')).not.toBeInTheDocument();
    });

    it('shows confirmation dialog for mismatched file type', async () => {
      const { container } = renderComponent();
      await screen.findByText('Document Header');

      const fileInput = container.querySelector('input[type="file"]');
      const mockDocxFile = new File(['new content'], 'new-version.docx', { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });

      fireEvent.change(fileInput, { target: { files: [mockDocxFile] } });

      await waitFor(() => {
        expect(screen.getByText('File Type Mismatch')).toBeInTheDocument();
      });
      expect(api.uploadNewVersion).not.toHaveBeenCalled();
    });

    it('proceeds with upload after confirming mismatched file type', async () => {
      const { container } = renderComponent();
      await screen.findByText('Document Header');

      const fileInput = container.querySelector('input[type="file"]');
      const mockDocxFile = new File(['new content'], 'new-version.docx', { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });
      fireEvent.change(fileInput, { target: { files: [mockDocxFile] } });

      await waitFor(() => expect(screen.getByText('File Type Mismatch')).toBeInTheDocument());

      const uploadButton = screen.getByRole('button', { name: /upload/i });
      fireEvent.click(uploadButton);

      await waitFor(() => {
        expect(api.uploadNewVersion).toHaveBeenCalledWith('doc123', mockDocxFile);
      });
    });

    it('cancels upload when dismissing mismatched file type dialog', async () => {
      const { container } = renderComponent();
      await screen.findByText('Document Header');

      const fileInput = container.querySelector('input[type="file"]');
      const mockDocxFile = new File(['new content'], 'new-version.docx', { type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' });
      fireEvent.change(fileInput, { target: { files: [mockDocxFile] } });

      await waitFor(() => expect(screen.getByText('File Type Mismatch')).toBeInTheDocument());

      const cancelButton = screen.getByRole('button', { name: /cancel/i });
      fireEvent.click(cancelButton);

      await waitFor(() => {
        expect(screen.queryByText('File Type Mismatch')).not.toBeInTheDocument();
      });

      // Using a short timeout to ensure no async operations are pending
      await new Promise(resolve => setTimeout(resolve, 50));

      expect(api.uploadNewVersion).not.toHaveBeenCalled();
    });
  });

  describe('LinksTable integration', () => {
    it('renders links table with actions for a document with share links', async () => {
      const mockDocumentWithLinks = {
        id: 'doc123',
        name: 'Test Doc with Links',
        created_by: 'u1',
        share_links: [
          {
            id: 'link1',
            name: 'Test Link 1',
            slug: 'test-slug-1',
            is_active: true,
            view_count: 0,
            created_at: new Date().toISOString(),
            last_viewed_at: null,
            recent_view_sessions: [],
          },
        ],
      };

      api.getDocumentDetails.mockResolvedValue({ data: mockDocumentWithLinks });
      api.getDocumentStats.mockResolvedValue({ data: { total_views: 0 } });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });

      renderComponent();

      await waitFor(() => {
        expect(screen.getByText('Test Link 1')).toBeInTheDocument();
      });

      // The action button is a dropdown menu trigger with an sr-only label "Open actions menu".
      const actionButton = screen.getByRole('button', { name: /actions/i });
      expect(actionButton).toBeInTheDocument();

      await userEvent.click(actionButton);

      await waitFor(() => {
        expect(screen.getByRole('menuitem', { name: /edit/i })).toBeInTheDocument();
        expect(screen.getByRole('menuitem', { name: /delete/i })).toBeInTheDocument();
        expect(screen.getByRole('menuitem', { name: /preview/i })).toBeInTheDocument();
      });
    });
  });

  describe('Download and Delete', () => {
    beforeEach(() => {
      api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
    });

    it('handles document download', async () => {
      api.getDocumentDownloadUrl.mockResolvedValue({ data: { download_url: 'http://example.com/download' } });
      const windowOpenSpy = vi.spyOn(window, 'open').mockImplementation(() => {});

      renderComponent();
      const downloadButton = await screen.findByRole('button', { name: /download/i });
      fireEvent.click(downloadButton);

      await waitFor(() => {
        expect(api.getDocumentDownloadUrl).toHaveBeenCalledWith('doc123');
        expect(windowOpenSpy).toHaveBeenCalledWith('http://example.com/download', '_blank');
      });

      windowOpenSpy.mockRestore();
    });

    it('handles document deletion with confirmation', async () => {
      api.deleteDocument.mockResolvedValue({});

      renderComponent();
      const deleteButton = await screen.findByRole('button', { name: /delete/i });
      fireEvent.click(deleteButton);

      // Check for confirmation dialog
      const dialog = await screen.findByRole('dialog', { name: /move document to trash/i });
      expect(within(dialog).getByText(/are you sure you want to move/i)).toBeInTheDocument();
      
      const confirmDeleteButton = within(dialog).getByRole('button', { name: /move to trash/i });
      fireEvent.click(confirmDeleteButton);

      await waitFor(() => {
        expect(api.deleteDocument).toHaveBeenCalledWith('doc123');
      });

      // Check for navigation
      expect(await screen.findByText('Documents Page')).toBeInTheDocument();
    });

    it('handles document renaming with localized toast', async () => {
      await i18n.changeLanguage('zh-hans');
      api.renameDocument.mockResolvedValue({ data: { id: 'doc123', name: 'New Document Name' } });

      renderComponent();
      const renameButton = await screen.findByRole('button', { name: /rename/i });
      fireEvent.click(renameButton);

      await waitFor(() => {
        expect(api.renameDocument).toHaveBeenCalledWith('doc123', 'New Document Name');
        expect(toast.success).toHaveBeenCalledWith('文档重命名成功。');
      });
    });

    it('handles document description update with localized toast', async () => {
      await i18n.changeLanguage('zh-hans');
      api.updateDocumentDescription.mockResolvedValue({ data: { id: 'doc123', description: 'Updated Description' } });

      renderComponent();
      const updateDescButton = await screen.findByRole('button', { name: /update description/i });
      fireEvent.click(updateDescButton);

      await waitFor(() => {
        expect(api.updateDocumentDescription).toHaveBeenCalledWith('doc123', 'Updated Description');
        expect(toast.success).toHaveBeenCalledWith('文档描述更新成功。');
      });
    });

    it('renders collaborator access notice banner when user is not the document owner or admin', async () => {
      mockCurrentUser = { id: 'collab_user', role: 'user' };
      const otherDoc = {
        id: 'doc123',
        name: 'Shared Dataroom Doc.pdf',
        created_by: 'owner_999',
        created_by_user: { id: 'owner_999', name: 'Alice Owner' },
        share_links: [],
      };
      api.getDocumentDetails.mockResolvedValue({ data: otherDoc });
      api.getDocumentStats.mockResolvedValue({ data: { total_views: 0 } });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });

      renderComponent();

      expect(await screen.findByText('Dataroom Shared Document')).toBeInTheDocument();
      expect(screen.getByText(/You have view-only collaborator access to this document via a shared Dataroom/i)).toBeInTheDocument();
      // Should not render Owner Q&A Manager
      expect(screen.queryByText('Owner Q&A Manager')).not.toBeInTheDocument();
      // Should not fetch view sessions, external signatures, or Q&A for unauthorized collaborator
      expect(api.getDocumentViews).not.toHaveBeenCalled();
      expect(api.getDocumentExternalSignatures).not.toHaveBeenCalled();
      expect(api.getOwnerQnaThreads).not.toHaveBeenCalled();
    });
  });

  describe('DocumentPage Tabs and External Signatures Tab', () => {
    it('shows Overview and Q&A tabs by default and hides External Signatures tab when unused', async () => {
      api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
      api.getDocumentExternalSignatures.mockResolvedValue({ data: [] });

      renderComponent();

      expect(await screen.findByRole('tab', { name: 'Overview' })).toHaveAttribute('aria-selected', 'true');
      expect(screen.getByRole('tab', { name: 'Q&A' })).toBeInTheDocument();
      expect(screen.queryByRole('tab', { name: /External Signatures/i })).not.toBeInTheDocument();
      expect(screen.queryByText('Owner Q&A Manager')).not.toBeInTheDocument();

      await userEvent.click(screen.getByRole('tab', { name: 'Q&A' }));
      expect(await screen.findByText('Owner Q&A Manager')).toBeInTheDocument();
      // Switching tabs via ?tab= must not re-fetch document details/stats or flash skeleton
      expect(api.getDocumentDetails).toHaveBeenCalledTimes(1);
      expect(api.getDocumentStats).toHaveBeenCalledTimes(1);
    });

    it('shows External Signatures tab with pending count badge and supports ?tab=signatures deep link', async () => {
      const signingDoc = {
        ...mockDocument,
        type: 'pdf',
        share_links: [
          {
            id: 'link-sign-1',
            name: 'Contract Signing Link',
            slug: 'sign-slug',
            is_active: true,
            enable_external_signing: true,
            view_count: 1,
            created_at: new Date().toISOString(),
            recent_view_sessions: [],
          },
        ],
      };
      api.getDocumentDetails.mockResolvedValue({ data: signingDoc });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
      api.getDocumentExternalSignatures.mockResolvedValue({
        data: [
          {
            id: 'sub-1',
            share_link_id: 'link-sign-1',
            share_link_name: 'Contract Signing Link',
            document_id: 'doc123',
            source_version_number: 1,
            is_outdated_version: false,
            signer_email: 'signer@example.com',
            status: 'submitted',
            file_name: 'signed.pdf',
            file_size: 1024,
            submitted_at: '2026-12-27T10:00:00Z',
            review_note: '',
          },
        ],
      });

      renderComponent(['/documents/doc123?tab=signatures']);

      const sigTab = await screen.findByRole('tab', { name: /External Signatures/i });
      expect(sigTab).toHaveAttribute('aria-selected', 'true');
      expect(await within(sigTab).findByText('1')).toBeInTheDocument();
      expect(await screen.findByText('signer@example.com')).toBeInTheDocument();
      expect(screen.getByText('signed.pdf')).toBeInTheDocument();
    });

    it('shows open Q&A count badge on Q&A tab when open threads exist', async () => {
      api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
      api.getOwnerQnaThreads.mockResolvedValue({
        data: [
          { id: 't1', status: 'open', subject: 'Question 1' },
          { id: 't2', status: 'open', subject: 'Question 2' },
        ],
      });

      renderComponent();

      const qnaTab = await screen.findByRole('tab', { name: /Q&A/i });
      await waitFor(() => {
        expect(within(qnaTab).getByText('2')).toBeInTheDocument();
      });
    });

    it('keeps External Signatures tab visible when loading signatures fails so the owner can retry', async () => {
      api.getDocumentDetails.mockResolvedValue({ data: mockDocument });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
      api.getDocumentExternalSignatures
        .mockRejectedValueOnce(new Error('Network failure'))
        .mockResolvedValueOnce({ data: [] });

      renderComponent(['/documents/doc123']);

      const sigTab = await screen.findByRole('tab', { name: /External Signatures/i });
      await userEvent.click(sigTab);

      expect(await screen.findByRole('alert')).toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: /Retry/i }));

      await waitFor(() => {
        expect(api.getDocumentExternalSignatures).toHaveBeenCalledTimes(2);
      });
    });

    it('ignores late signature responses from a previous document after navigating to another document', async () => {
      let resolveDocASignatures;
      const docA = { id: 'docA', name: 'Document A.pdf', created_by: 'u1', share_links: [{ id: 'lA', enable_external_signing: true }] };
      const docB = { id: 'docB', name: 'Document B.pdf', created_by: 'u1', share_links: [{ id: 'lB', enable_external_signing: true }] };

      api.getDocumentDetails.mockImplementation((id) =>
        Promise.resolve({ data: id === 'docA' ? docA : docB })
      );
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { results: [], count: 0 } });
      api.getDocumentExternalSignatures.mockImplementation((id) => {
        if (id === 'docA') {
          return new Promise((resolve) => {
            resolveDocASignatures = resolve;
          });
        }
        return Promise.resolve({
          data: [
            {
              id: 'sub-b',
              share_link_id: 'lB',
              share_link_name: 'Link B',
              document_id: 'docB',
              source_version_number: 1,
              is_outdated_version: false,
              signer_email: 'bob@example.com',
              status: 'submitted',
              file_name: 'docB_signed.pdf',
              file_size: 1024,
              submitted_at: '2026-12-27T10:00:00Z',
              review_note: '',
            },
          ],
        });
      });

      const { Link } = await import('react-router-dom');
      render(
        <MemoryRouter initialEntries={['/documents/docA?tab=signatures']}>
          <BreadcrumbProvider>
            <Link to="/documents/docB?tab=signatures">Go to Doc B</Link>
            <Routes>
              <Route path="/documents/:documentId" element={<DocumentPage />} />
            </Routes>
          </BreadcrumbProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(api.getDocumentExternalSignatures).toHaveBeenCalledWith('docA');
      });

      // Navigate in-place to docB on the same mounted DocumentPage before docA's signatures settle
      await userEvent.click(screen.getByRole('link', { name: 'Go to Doc B' }));

      expect(await screen.findByText('bob@example.com')).toBeInTheDocument();

      // Now resolve stale docA signatures -> must NOT overwrite docB's list
      resolveDocASignatures({
        data: [
          {
            id: 'sub-a',
            share_link_id: 'lA',
            share_link_name: 'Link A',
            document_id: 'docA',
            source_version_number: 1,
            is_outdated_version: false,
            signer_email: 'alice@example.com',
            status: 'submitted',
            file_name: 'docA_signed.pdf',
            file_size: 1024,
            submitted_at: '2026-12-27T10:00:00Z',
            review_note: '',
          },
        ],
      });

      await waitFor(() => {
        expect(screen.getByText('bob@example.com')).toBeInTheDocument();
      });
      expect(screen.queryByText('alice@example.com')).not.toBeInTheDocument();
    });
  });

  describe('Dataroom vault breadcrumb fallback', () => {
    it('resolves dataroom breadcrumbs automatically when opening a vault document without from_dataroom query param', async () => {
      function BreadcrumbConsumer() {
        const { breadcrumbData } = useBreadcrumb();
        return breadcrumbData ? <Breadcrumbs currentFolder={breadcrumbData} /> : null;
      }

      api.getDocumentDetails.mockResolvedValue({
        data: {
          ...mockDocument,
          name: 'Signed Contract.pdf',
          folder: {
            id: 'vault_folder_1',
            name: '01M14CAAJHD3GA48NYYQVD5SH0',
            ancestors: [{ id: 'vault_root', name: '__datarooms__' }],
          },
        },
      });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { count: 0, results: [] } });
      api.getDataroom.mockResolvedValue({
        data: { id: '01M14CAAJHD3GA48NYYQVD5SH0', name: 'Series A Room' },
      });

      render(
        <MemoryRouter initialEntries={['/documents/doc123']}>
          <BreadcrumbProvider>
            <BreadcrumbConsumer />
            <Routes>
              <Route path="/documents/:documentId" element={<DocumentPage />} />
            </Routes>
          </BreadcrumbProvider>
        </MemoryRouter>
      );

      expect(await screen.findByRole('link', { name: 'Series A Room' })).toHaveAttribute(
        'href',
        '/datarooms/01M14CAAJHD3GA48NYYQVD5SH0'
      );
      expect(screen.getByRole('link', { name: 'Datarooms' })).toHaveAttribute('href', '/datarooms');
      expect(screen.getByText('Signed Contract.pdf')).toBeInTheDocument();
      expect(screen.queryByText('__datarooms__')).not.toBeInTheDocument();
      expect(screen.queryByText('01M14CAAJHD3GA48NYYQVD5SH0')).not.toBeInTheDocument();
    });

    it('does not overwrite the new page breadcrumb when a stale vault dataroom lookup resolves after unmount', async () => {
      let resolveDocADataroom;

      function BreadcrumbConsumer() {
        const { breadcrumbData } = useBreadcrumb();
        return breadcrumbData ? <Breadcrumbs currentFolder={breadcrumbData} /> : null;
      }

      function PathnameKeyedPage() {
        const location = useLocation();
        return (
          <div key={location.pathname}>
            <Routes>
              <Route path="/documents/:documentId" element={<DocumentPage />} />
            </Routes>
          </div>
        );
      }

      api.getDocumentDetails.mockImplementation((id) => {
        if (id === 'docA') {
          return Promise.resolve({
            data: {
              ...mockDocument,
              id: 'docA',
              name: 'Vault Doc A.pdf',
              folder: {
                id: 'vault_a',
                name: 'dr_a',
                ancestors: [{ id: 'vault_root', name: '__datarooms__' }],
              },
            },
          });
        }
        return Promise.resolve({
          data: {
            ...mockDocument,
            id: 'docB',
            name: 'Normal Doc B.pdf',
            folder: { id: 'f_b', name: 'Contracts', ancestors: [] },
          },
        });
      });
      api.getDocumentStats.mockResolvedValue({ data: mockStats });
      api.getDocumentViews.mockResolvedValue({ data: { count: 0, results: [] } });
      api.getDataroom.mockImplementation(
        () => new Promise((resolve) => { resolveDocADataroom = resolve; })
      );

      render(
        <MemoryRouter initialEntries={['/documents/docA']}>
          <BreadcrumbProvider>
            <BreadcrumbConsumer />
            <Link to="/documents/docB">Open Doc B</Link>
            <PathnameKeyedPage />
          </BreadcrumbProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(api.getDataroom).toHaveBeenCalledWith('dr_a');
      });

      // Navigate to docB, remounting DocumentPage while keeping BreadcrumbProvider mounted
      await userEvent.click(screen.getByRole('link', { name: 'Open Doc B' }));

      expect(await screen.findByText('Normal Doc B.pdf')).toBeInTheDocument();

      // Now resolve docA's stale dataroom lookup; it must not overwrite docB's breadcrumb
      resolveDocADataroom({ data: { id: 'dr_a', name: 'Stale Room A' } });

      await waitFor(() => {
        expect(screen.getByText('Normal Doc B.pdf')).toBeInTheDocument();
      });
      expect(screen.queryByText('Stale Room A')).not.toBeInTheDocument();
      expect(screen.queryByText('Vault Doc A.pdf')).not.toBeInTheDocument();
    });
  });
});
