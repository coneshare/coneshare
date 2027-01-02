import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter, useLocation } from 'react-router-dom';
import { DataroomViewer } from '../../../components/viewer/DataroomViewer';
import * as api from '../../../services/api';
import '../../../i18n';
import { DATAROOM_VIEWER_PAGE_SIZE } from '../../../constants/pagination';
import { printPdf } from '../../../lib/print';

vi.mock('../../../lib/print', () => ({
  printPdf: vi.fn(),
  printImages: vi.fn(),
}));

vi.mock('../../../services/api', () => ({
  getShareLinkViewData: vi.fn(),
  getPublicQnaSummary: vi.fn(),
  downloadDataroomFolder: vi.fn(),
  downloadDataroomArchive: vi.fn(),
  recordDataroomVisit: vi.fn(),
}));

// Mock child components that are not relevant to this test
vi.mock('../../../components/viewer/DataroomDocumentPreview', () => ({
  DataroomDocumentPreview: () => <div>Document Preview</div>,
}));

vi.mock('../../../components/documents/PdfJsViewer', () => ({
  PdfJsViewer: ({ dataroomVisitId }) => (
    <div data-testid="pdfjs-viewer" data-visit-id={dataroomVisitId || ''}>
      PdfJs Viewer
    </div>
  ),
}));

let latestQnaPanelProps = null;

vi.mock('../../../components/viewer/QnAPanel', () => ({
  QnAPanel: (props) => {
    latestQnaPanelProps = props;
    const { open, dataroomDocumentId, dataroomFolderId, contextLabel } = props;
    return (
      <div
        data-testid="qna-panel"
        data-document-id={dataroomDocumentId || ''}
        data-folder-id={dataroomFolderId || ''}
      >
        {open ? 'Q&A Open' : 'Q&A Closed'}
        <span>{dataroomDocumentId || ''}</span>
        <span>{dataroomFolderId || ''}</span>
        <span>{contextLabel}</span>
      </div>
    );
  },
}));

// Items are listed in both the sidebar tree and the main directory pane.
const directory = () => within(screen.getByTestId('dataroom-directory'));
const sidebar = () => within(screen.getByRole('complementary'));

describe('DataroomViewer', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.recordDataroomVisit.mockResolvedValue({ data: { id: 'visit_1' } });
    api.getPublicQnaSummary.mockResolvedValue({ data: { thread_count: 0 } });
  });

  const mockDataroomData = {
    id: 'dr1',
    name: 'Test Dataroom',
    breadcrumbs: [],
    items: [
      { type: 'folder', id: 'folder1', name: 'Sub Folder A', updated_at: new Date().toISOString() },
      { type: 'document', id: 'doc1', document_id: 'doc-file-1', name: 'Root Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 1024, allow_download: true },
    ],
  };

  const renderComponent = (props = {}) => {
    return render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" {...props} />
      </MemoryRouter>
    );
  };

  it('renders root items correctly', () => {
    renderComponent();

    expect(directory().getByText('Root Document')).toBeInTheDocument();
    expect(directory().getByText('Sub Folder A')).toBeInTheDocument();
    expect(directory().queryByText('Sub Folder Document')).not.toBeInTheDocument();
  });

  it('renders branding banner with updated height classes', () => {
    const bannerData = {
      ...mockDataroomData,
      link_type: 'dataroom',
      branding_banner: 'http://localhost/banner.png',
    };
    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={bannerData} slug="test-slug" />
      </MemoryRouter>
    );

    const bannerImg = screen.getByAltText('Test Dataroom banner');
    expect(bannerImg).toBeInTheDocument();
    expect(bannerImg).toHaveClass('h-40', 'w-full', 'object-cover', 'md:h-56');
  });

  it('omits banner entirely when banner_mode is none', () => {
    const bannerData = {
      ...mockDataroomData,
      link_type: 'dataroom',
      banner_mode: 'none',
      branding_banner: 'http://localhost/banner.png',
    };
    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={bannerData} slug="test-slug" />
      </MemoryRouter>
    );

    expect(screen.queryByAltText(/banner/i)).not.toBeInTheDocument();
  });

  it('renders interactive banner gallery when banner_mode is gallery', () => {
    const galleryData = {
      ...mockDataroomData,
      link_type: 'dataroom',
      banner_mode: 'gallery',
      branding_banner_images: [
        { id: 'b1', image: 'http://localhost/gal1.png', caption: 'Gallery Slide 1' },
        { id: 'b2', image: 'http://localhost/gal2.png', caption: 'Gallery Slide 2' },
      ],
    };
    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={galleryData} slug="test-slug" />
      </MemoryRouter>
    );

    expect(screen.getByRole('region', { name: 'Interactive banner gallery' })).toBeInTheDocument();
    expect(screen.getAllByText('Gallery Slide 1')[0]).toBeInTheDocument();
  });

  it('navigates into a sub-folder and displays its contents', async () => {
    api.getShareLinkViewData.mockResolvedValueOnce({
      data: {
        ...mockDataroomData,
        breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
        current_parent_id: 'folder1',
        items: [
          { type: 'document', id: 'doc2', document_id: 'doc-file-2', name: 'Sub Folder Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 2048, allow_download: true },
        ],
      },
    });
    renderComponent();

    // Initially, sub-folder document is not visible
    expect(directory().queryByText('Sub Folder Document')).not.toBeInTheDocument();

    // Click on the sub-folder
    const subFolderButton = directory().getByTitle('Sub Folder A');
    fireEvent.click(subFolderButton);

    // Now, the document inside the sub-folder should be visible
    await waitFor(() => {
      expect(directory().getByText('Sub Folder Document')).toBeInTheDocument();
    });
    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      parentId: 'folder1',
      limit: DATAROOM_VIEWER_PAGE_SIZE,
      offset: 0,
    });

    // The root document should no longer be visible
    expect(directory().queryByText('Root Document')).not.toBeInTheDocument();
  });

  it('sends only one scoped request when navigating into a folder', async () => {
    api.getShareLinkViewData.mockResolvedValue({
      data: {
        ...mockDataroomData,
        breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
        current_parent_id: 'folder1',
        items: [
          { type: 'document', id: 'doc2', document_id: 'doc-file-2', name: 'Sub Folder Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 2048, allow_download: true },
        ],
      },
    });

    renderComponent();

    fireEvent.click(directory().getByTitle('Sub Folder A'));

    await waitFor(() => {
      expect(directory().getByText('Sub Folder Document')).toBeInTheDocument();
    });

    expect(api.getShareLinkViewData).toHaveBeenCalledTimes(1);
    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      parentId: 'folder1',
      limit: DATAROOM_VIEWER_PAGE_SIZE,
      offset: 0,
    });
  });

  it('navigates back to root using the breadcrumb', async () => {
    api.getShareLinkViewData
      .mockResolvedValueOnce({
        data: {
          ...mockDataroomData,
          breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
          current_parent_id: 'folder1',
          items: [
            { type: 'document', id: 'doc2', document_id: 'doc-file-2', name: 'Sub Folder Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 2048, allow_download: true },
          ],
        },
      })
      .mockResolvedValueOnce({
        data: mockDataroomData,
      });

    renderComponent();

    // Navigate into the sub-folder
    const subFolderButton = directory().getByTitle('Sub Folder A');
    fireEvent.click(subFolderButton);
    await waitFor(() => {
      expect(directory().getByText('Sub Folder Document')).toBeInTheDocument();
    });

    // Click the "Home" breadcrumb
    fireEvent.click(directory().getByRole('button', { name: /home|root/i }));

    // Should be back at the root, seeing the root items
    await waitFor(() => {
      expect(directory().getByText('Root Document')).toBeInTheDocument();
      expect(directory().getByText('Sub Folder A')).toBeInTheDocument();
      expect(directory().queryByText('Sub Folder Document')).not.toBeInTheDocument();
    });
    expect(api.getShareLinkViewData).toHaveBeenLastCalledWith('test-slug', {
      parentId: null,
      limit: DATAROOM_VIEWER_PAGE_SIZE,
      offset: 0,
    });
  });

  it('loads next page with next_offset when clicking Load more', async () => {
    const initialData = {
      ...mockDataroomData,
      current_parent_id: null,
      pagination: {
        limit: DATAROOM_VIEWER_PAGE_SIZE,
        offset: 0,
        count: 41,
        has_more: true,
        next_offset: DATAROOM_VIEWER_PAGE_SIZE,
      },
    };
    const page2Doc = {
      type: 'document',
      id: 'doc-last',
      document_id: 'doc-last-file',
      name: 'Last Page Doc',
      document_type: 'pdf',
      updated_at: new Date().toISOString(),
      file_size: 512,
      allow_download: true,
    };
    api.getShareLinkViewData.mockResolvedValueOnce({
      data: {
        ...mockDataroomData,
        items: [page2Doc],
        pagination: {
          limit: DATAROOM_VIEWER_PAGE_SIZE,
          offset: DATAROOM_VIEWER_PAGE_SIZE,
          count: 41,
          has_more: false,
          next_offset: null,
        },
      },
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={initialData} slug="test-slug" />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /load more/i }));

    await waitFor(() => {
      expect(directory().getByText('Last Page Doc')).toBeInTheDocument();
    });

    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      parentId: null,
      limit: DATAROOM_VIEWER_PAGE_SIZE,
      offset: DATAROOM_VIEWER_PAGE_SIZE,
    });
  });

  it('includes view_session_id when downloading a dataroom document', async () => {
    const appendSpy = vi.spyOn(document.body, 'appendChild');

    renderComponent({ viewId: 'view-123' });

    fireEvent.keyDown(screen.getByLabelText(/actions for root document/i), { key: 'Enter', code: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /download/i }));

    expect(screen.queryByRole('menuitem', { name: /download/i })).not.toBeInTheDocument();

    const anchor = appendSpy.mock.calls
      .map(([node]) => node)
      .find((node) => node?.tagName === 'A');
    expect(anchor).toBeTruthy();
    expect(anchor.href).toContain('/api/v1/links/test-slug/download-file/?dataroom_document_id=doc1&view_session_id=view-123');

    appendSpy.mockRestore();
  });

  it('opens Q&A panel for a dataroom folder from row actions', async () => {
    renderComponent({ viewId: 'view-123' });

    fireEvent.keyDown(screen.getByLabelText(/actions for sub folder a/i), { key: 'Enter', code: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /q&a/i }));

    expect(screen.queryByRole('menuitem', { name: /q&a/i })).not.toBeInTheDocument();

    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Open');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('folder1');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Sub Folder A');
  });

  it('hides all Q&A entry points when Q&A is disabled for the link', async () => {
    renderComponent({
      viewId: 'view-123',
      data: { ...mockDataroomData, link_settings: { id: 'link1', enable_qna: false } },
    });

    expect(screen.queryByLabelText(/open q&a for current folder/i)).not.toBeInTheDocument();

    fireEvent.keyDown(screen.getByLabelText(/actions for sub folder a/i), { key: 'Enter', code: 'Enter' });
    await screen.findByRole('menuitem', { name: /view/i });

    expect(screen.queryByRole('menuitem', { name: /q&a/i })).not.toBeInTheDocument();
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Closed');
  });

  it('keeps Q&A entry points when the link explicitly enables Q&A', () => {
    renderComponent({
      viewId: 'view-123',
      data: { ...mockDataroomData, link_settings: { id: 'link1', enable_qna: true } },
    });

    expect(screen.getByLabelText(/open q&a for current folder/i)).toBeInTheDocument();
  });

  it('opens Q&A panel for the current dataroom root from the header action', () => {
    renderComponent({ viewId: 'view-123' });

    fireEvent.click(screen.getByLabelText(/open q&a for current folder/i));

    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Open');
    expect(screen.getByTestId('qna-panel')).toHaveAttribute('data-document-id', '');
    expect(screen.getByTestId('qna-panel')).toHaveAttribute('data-folder-id', '');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Test Dataroom');
  });

  it('displays current scope Q&A thread count in the header action', async () => {
    api.getPublicQnaSummary.mockResolvedValueOnce({
      data: { thread_count: 2, open_thread_count: 2, message_count: 4 },
    });

    renderComponent({ viewId: 'view-123' });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Open Q&A for current folder, 2 threads' })).toBeInTheDocument();
    });
    expect(api.getPublicQnaSummary).toHaveBeenCalledWith('test-slug', {
      viewSessionId: 'view-123',
      dataroomFolderId: null,
    });
  });

  it('opens Q&A panel for the current dataroom folder from the header action', () => {
    render(
      <MemoryRouter initialEntries={['/view/test-slug?parent_id=folder1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            current_parent_id: 'folder1',
            items: [],
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByLabelText(/open q&a for current folder/i));

    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Open');
    expect(screen.getByTestId('qna-panel')).toHaveAttribute('data-folder-id', 'folder1');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Sub Folder A');
  });

  it('opens Q&A panel for a dataroom document from row actions', async () => {
    renderComponent({ viewId: 'view-123' });

    fireEvent.keyDown(screen.getByLabelText(/actions for root document/i), { key: 'Enter', code: 'Enter' });
    fireEvent.click(await screen.findByRole('menuitem', { name: /q&a/i }));

    expect(screen.queryByRole('menuitem', { name: /q&a/i })).not.toBeInTheDocument();

    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Q&A Open');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('doc1');
    expect(screen.getByTestId('qna-panel')).toHaveTextContent('Root Document');
  });

  it('ignores stale document fetches to prevent race conditions', async () => {
    let resolveDoc1;
    const doc1Promise = new Promise((resolve) => {
      resolveDoc1 = resolve;
    });

    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            items: [
              { type: 'document', id: 'doc1', name: 'Stale Doc 1', document_type: 'pdf' },
              { type: 'document', id: 'doc2', name: 'Fresh Doc 2', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query.dataroomDocumentId === 'doc1') {
        return doc1Promise.then(() => ({
          data: {
            id: 'doc1',
            name: 'Stale Doc 1',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        }));
      }
      if (query.dataroomDocumentId === 'doc2') {
        return Promise.resolve({
          data: {
            id: 'doc2',
            name: 'Fresh Doc 2',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            link_type: 'document',
            id: 'doc1',
            name: 'Stale Doc 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Wait for DataroomFileTree items to render
    await waitFor(() => {
      expect(screen.getByRole('button', { name: 'Stale Doc 1' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Fresh Doc 2' })).toBeInTheDocument();
    });

    // Simulate clicking Document 1 (triggers doc1 fetch which is slow/pending)
    fireEvent.click(screen.getByRole('button', { name: 'Stale Doc 1' }));

    // Simulate clicking Document 2 (triggers doc2 fetch which resolves immediately)
    fireEvent.click(screen.getByRole('button', { name: 'Fresh Doc 2' }));

    await waitFor(() => {
      expect(screen.getAllByText('Fresh Doc 2').length).toBeGreaterThan(0);
    });

    // Resolve doc1 (the stale response)
    resolveDoc1();

    // Verify doc2 remains active and doc1 is ignored
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByText('Fresh Doc 2', { selector: 'ol li span' })).toBeInTheDocument();
    expect(screen.queryByText('Stale Doc 1', { selector: 'ol li span' })).not.toBeInTheDocument();
  });

  it('does not trigger infinite loop or hijack navigation when navigating to an empty folder', async () => {
    api.getShareLinkViewData.mockResolvedValue({
      data: {
        ...mockDataroomData,
        items: [],
      },
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            link_type: 'document',
            id: 'doc1',
            name: 'Document 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // On mount, parent folder loading triggers one request
    await waitFor(() => {
      expect(api.getShareLinkViewData).toHaveBeenCalledTimes(3);
    });

    // Verify only 3 calls were fired (no infinite loops)
    await new Promise((r) => setTimeout(r, 100));
    expect(api.getShareLinkViewData).toHaveBeenCalledTimes(3);
    expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
      parentId: 'folder1',
      limit: DATAROOM_VIEWER_PAGE_SIZE,
      offset: 0,
    });
  });

  it('calls recordDataroomVisit exactly once when switching between documents in sidebar', async () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            items: [
              { type: 'document', id: 'doc1', name: 'Document 1', document_type: 'pdf' },
              { type: 'document', id: 'doc2', name: 'Document 2', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query.dataroomDocumentId === 'doc1') {
        return Promise.resolve({
          data: {
            id: 'doc1',
            name: 'Document 1',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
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
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            link_type: 'document',
            id: 'doc1',
            name: 'Document 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Wait for sidebar items to load
    await screen.findByTitle('Document 1');
    await screen.findByTitle('Document 2');

    // Reset calls to recordDataroomVisit
    api.recordDataroomVisit.mockClear();

    // Click Document 2
    fireEvent.click(screen.getByTitle('Document 2'));

    // Wait for Document 2 view data to load and render
    await screen.findByText('Document 2');

    // Verify recordDataroomVisit was called exactly once
    expect(api.recordDataroomVisit).toHaveBeenCalledTimes(1);
    expect(api.recordDataroomVisit).toHaveBeenCalledWith('view-123', { dataroomDocumentId: 'doc2' });
  });

  it('ignores stale recordDataroomVisit responses when switching documents rapidly', async () => {
    let resolveDoc1Visit;
    const doc1VisitPromise = new Promise((resolve) => {
      resolveDoc1Visit = resolve;
    });

    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            items: [
              { type: 'document', id: 'doc1', name: 'Document 1', document_type: 'pdf' },
              { type: 'document', id: 'doc2', name: 'Document 2', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query.dataroomDocumentId === 'doc1') {
        return Promise.resolve({
          data: {
            id: 'doc1',
            name: 'Document 1',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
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
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    api.recordDataroomVisit.mockImplementation((viewId, payload) => {
      if (payload.dataroomDocumentId === 'doc1') {
        return doc1VisitPromise;
      }
      if (payload.dataroomDocumentId === 'doc2') {
        return Promise.resolve({ data: { id: 'visit_doc2' } });
      }
      return Promise.resolve({ data: { id: 'visit_default' } });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            link_type: 'document',
            id: 'doc1',
            name: 'Document 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Wait for sidebar items to load
    await screen.findByTitle('Document 1');
    await screen.findByTitle('Document 2');

    // Switch to Document 2 while doc1 visit call is still pending
    fireEvent.click(screen.getByTitle('Document 2'));

    // Wait for Document 2 view data to load and render with visit_doc2
    await waitFor(() => {
      const viewer = screen.getByTestId('pdfjs-viewer');
      expect(viewer).toHaveAttribute('data-visit-id', 'visit_doc2');
    });

    // Now resolve doc1's visit out-of-order
    resolveDoc1Visit({ data: { id: 'visit_doc1_stale' } });

    // Ensure doc1's stale response did not overwrite the visit ID on doc2
    await waitFor(() => {
      const viewer = screen.getByTestId('pdfjs-viewer');
      expect(viewer).toHaveAttribute('data-visit-id', 'visit_doc2');
    });
  });

  it('records visit when returning to the same document after navigating away to folder/root', async () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            items: [
              { type: 'document', id: 'doc1', name: 'Document 1', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query.dataroomDocumentId === 'doc1') {
        return Promise.resolve({
          data: {
            id: 'doc1',
            name: 'Document 1',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            link_type: 'document',
            id: 'doc1',
            name: 'Document 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    await screen.findByTitle('Document 1');

    await waitFor(() => {
      expect(api.recordDataroomVisit).toHaveBeenCalledTimes(1);
    });

    api.recordDataroomVisit.mockClear();

    // Navigate to home/root
    fireEvent.click(screen.getByRole('button', { name: /^(home|root)$/i }));

    // Wait until root contents are loaded
    await directory().findByText('Sub Folder A');

    // Navigate back to Document 1 (which is Root Document under mockDataroomData items list with id 'doc1')
    fireEvent.click(directory().getByTitle('Root Document'));

    await waitFor(() => {
      expect(api.recordDataroomVisit).toHaveBeenCalledTimes(1);
    });
  });

  it('expands folder and fetches contents on folder click in sidebar instead of navigating away', async () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            items: [
              { type: 'folder', id: 'nested_folder', name: 'Nested Folder' },
              { type: 'document', id: 'doc1', name: 'Document 1', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query?.parentId === 'nested_folder') {
        return Promise.resolve({
          data: {
            items: [
              { type: 'document', id: 'nested_doc', name: 'Nested Document', document_type: 'pdf' },
            ],
          },
        });
      }
      if (query.dataroomDocumentId === 'doc1') {
        return Promise.resolve({
          data: {
            id: 'doc1',
            name: 'Document 1',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            items: [],
            link_type: 'document',
            id: 'doc1',
            name: 'Document 1',
            dataroom_context: {
              id: 'dr1',
              name: 'Test Dataroom',
              parent_folder_id: 'folder1',
              breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            },
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Sibling sidebar list should show Nested Folder and Document 1
    await screen.findByTitle('Nested Folder');
    await screen.findByRole('button', { name: 'Document 1' });

    // Click Nested Folder
    fireEvent.click(screen.getByTitle('Nested Folder'));

    // Wait for the api call to nested_folder
    await waitFor(() => {
      expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', {
        parentId: 'nested_folder',
        viewSessionId: 'view-123',
      });
    });

    // Nested Document should now be displayed under Nested Folder
    await screen.findByTitle('Nested Document');

    // Make sure the main document viewer is still rendering Document 1 (and didn't navigate away)
    expect(screen.getByRole('heading', { level: 1, name: 'Document 1' })).toBeInTheDocument();
  });

  it('triggers download with view_session_id and dataroom_document_id when downloading a document from the menu', async () => {
    let createdAnchor = null;
    const originalCreateElement = document.createElement;
    const mockClick = vi.fn();
    vi.spyOn(document, 'createElement').mockImplementation((tagName) => {
      const elem = originalCreateElement.call(document, tagName);
      if (tagName === 'a') {
        elem.click = mockClick;
        createdAnchor = elem;
      }
      return elem;
    });

    render(
      <MemoryRouter>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    const moreBtn = screen.getByRole('button', { name: 'Actions for Root Document' });
    fireEvent.keyDown(moreBtn, { key: 'Enter', code: 'Enter' });

    const downloadBtn = await screen.findByText('Download');
    fireEvent.click(downloadBtn);

    expect(mockClick).toHaveBeenCalled();
    expect(createdAnchor.href).toContain('view_session_id=view-123');
    expect(createdAnchor.href).toContain('dataroom_document_id=doc1');
    vi.restoreAllMocks();
  });

  it('triggers downloadDataroomFolder with viewId when downloading a folder from the menu', async () => {
    api.downloadDataroomFolder.mockResolvedValue({
      data: new Blob(['test']),
      headers: { 'content-disposition': 'filename="Sub Folder A.zip"' },
    });

    const folderData = {
      ...mockDataroomData,
      items: [
        { type: 'folder', id: 'folder1', name: 'Sub Folder A', updated_at: new Date().toISOString(), allow_download: true },
        { type: 'document', id: 'doc1', document_id: 'doc-file-1', name: 'Root Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 1024, allow_download: true },
      ],
    };

    render(
      <MemoryRouter>
        <DataroomViewer data={folderData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    const moreBtn = screen.getByRole('button', { name: 'Actions for Sub Folder A' });
    fireEvent.keyDown(moreBtn, { key: 'Enter', code: 'Enter' });

    const downloadBtn = await screen.findByText('Download');
    fireEvent.click(downloadBtn);

    expect(api.downloadDataroomFolder).toHaveBeenCalledWith('test-slug', 'folder1', 'view-123');
  });

  it('renders top header Prev and Next File buttons when viewing a document and handles navigation', async () => {
    const multiDocData = {
      id: 'dr1',
      name: 'Test Dataroom',
      breadcrumbs: [],
      items: [
        { type: 'document', id: 'doc1', document_id: 'doc-file-1', name: 'First Document', document_type: 'pdf', updated_at: new Date().toISOString(), file_size: 1024, allow_download: true },
        { type: 'document', id: 'doc2', document_id: 'doc-file-2', name: 'Second Document (Video)', document_type: 'video', updated_at: new Date().toISOString(), file_size: 2048, allow_download: true },
      ],
    };

    api.getShareLinkViewData.mockImplementation((slug, options) => {
      if (options?.dataroomDocumentId === 'doc1') {
        return Promise.resolve({
          data: {
            id: 'doc1',
            name: 'First Document',
            type: 'pdf',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      if (options?.dataroomDocumentId === 'doc2') {
        return Promise.resolve({
          data: {
            id: 'doc2',
            name: 'Second Document (Video)',
            type: 'video',
            preview_mode: 'video',
            video_preview_url: 'http://example.com/video.mp4',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: multiDocData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
        <DataroomViewer data={multiDocData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    // Verify Prev File is disabled and Next File is enabled for first doc
    const prevBtns = await screen.findAllByRole('button', { name: /Prev File/i });
    const nextBtns = await screen.findAllByRole('button', { name: /Next File/i });

    expect(prevBtns[0]).toBeDisabled();
    expect(nextBtns[0]).toBeEnabled();

    // Click Next File to switch to video document
    fireEvent.click(nextBtns[0]);

    await waitFor(() => {
      expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', expect.objectContaining({
        dataroomDocumentId: 'doc2',
      }));
    });
  });

  const subFolderDoc = {
    type: 'document',
    id: 'doc2',
    document_id: 'doc-file-2',
    name: 'Sub Folder Document',
    document_type: 'pdf',
    updated_at: new Date().toISOString(),
    file_size: 2048,
    allow_download: true,
  };

  const mockSubFolderNavigation = () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            items: [subFolderDoc],
          },
        });
      }
      if (query?.dataroomDocumentId === 'doc2') {
        return Promise.resolve({
          data: {
            id: 'doc2',
            name: 'Sub Folder Document',
            type: 'document',
            preview_mode: 'client_pdf',
            num_pages: 14,
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });
  };

  const docFetchCount = (docId) =>
    api.getShareLinkViewData.mock.calls.filter(([, query]) => query?.dataroomDocumentId === docId).length;

  it('opens a document clicked from a subfolder list view', async () => {
    mockSubFolderNavigation();

    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    fireEvent.click(directory().getByTitle('Sub Folder A'));
    await directory().findByTitle('Sub Folder Document');

    fireEvent.click(directory().getByTitle('Sub Folder Document'));

    await waitFor(() => {
      expect(api.getShareLinkViewData).toHaveBeenCalledWith('test-slug', expect.objectContaining({
        dataroomDocumentId: 'doc2',
      }));
    });
    await waitFor(() => {
      expect(screen.queryByText('Loading document...')).not.toBeInTheDocument();
    });
    expect(screen.queryByText('No document view data available.')).not.toBeInTheDocument();
  });

  it('refetches a document re-opened after navigating back to the folder list', async () => {
    mockSubFolderNavigation();

    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    // Enter the subfolder and open the document once.
    fireEvent.click(directory().getByTitle('Sub Folder A'));
    await directory().findByTitle('Sub Folder Document');
    fireEvent.click(directory().getByTitle('Sub Folder Document'));
    await waitFor(() => {
      expect(docFetchCount('doc2')).toBe(1);
    });
    await waitFor(() => {
      expect(screen.queryByText('Loading document...')).not.toBeInTheDocument();
    });

    // Navigate back out to the home/root list, then into the subfolder again.
    fireEvent.click(screen.getByRole('button', { name: /^(home|root)$/i }));
    await directory().findByTitle('Sub Folder A');
    fireEvent.click(directory().getByTitle('Sub Folder A'));
    await directory().findByTitle('Sub Folder Document');

    // Re-open the same document.
    fireEvent.click(directory().getByTitle('Sub Folder Document'));

    await waitFor(() => {
      expect(docFetchCount('doc2')).toBe(2);
    });
    await waitFor(() => {
      expect(screen.queryByText('Loading document...')).not.toBeInTheDocument();
    });
    expect(screen.queryByText('No document view data available.')).not.toBeInTheDocument();
  });

  it('retries a document fetch when the same item is clicked after a failure', async () => {
    let shouldFail = true;
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            items: [subFolderDoc],
          },
        });
      }
      if (query?.dataroomDocumentId === 'doc2') {
        if (shouldFail) {
          shouldFail = false;
          return Promise.reject(new Error('network down'));
        }
        return Promise.resolve({
          data: {
            id: 'doc2',
            name: 'Sub Folder Document',
            type: 'document',
            preview_mode: 'client_pdf',
            num_pages: 14,
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
      </MemoryRouter>
    );

    fireEvent.click(directory().getByTitle('Sub Folder A'));
    await directory().findByTitle('Sub Folder Document');
    fireEvent.click(directory().getByTitle('Sub Folder Document'));

    await screen.findByText('No document view data available.');

    // Click the same document again from the sidebar tree.
    fireEvent.click(await sidebar().findByTitle('Sub Folder Document'));

    await waitFor(() => {
      expect(docFetchCount('doc2')).toBe(2);
    });
    await waitFor(() => {
      expect(screen.queryByText('No document view data available.')).not.toBeInTheDocument();
    });
  });

  it('toggles view mode between list and grid and persists preference in localStorage', async () => {
    localStorage.clear();
    renderComponent();

    const gridBtn = screen.getByRole('button', { name: /Grid view/i });
    const listBtn = screen.getByRole('button', { name: /List view/i });

    expect(listBtn).toHaveAttribute('aria-pressed', 'true');
    expect(gridBtn).toHaveAttribute('aria-pressed', 'false');

    // Switch to grid view
    fireEvent.click(gridBtn);
    expect(gridBtn).toHaveAttribute('aria-pressed', 'true');
    expect(localStorage.getItem('coneshare_dataroom_view_mode')).toBe('grid');

    // In grid view, document card is rendered
    expect(screen.getByTestId('document-card-doc1')).toBeInTheDocument();

    // Switch back to list view
    fireEvent.click(listBtn);
    expect(listBtn).toHaveAttribute('aria-pressed', 'true');
    expect(localStorage.getItem('coneshare_dataroom_view_mode')).toBe('list');
    expect(screen.queryByTestId('document-card-doc1')).not.toBeInTheDocument();
  });

  it('filters items in folder by search query and shows empty match state', async () => {
    renderComponent();

    const searchInput = screen.getByPlaceholderText(/Filter files in this folder/i);
    expect(directory().getByText('Root Document')).toBeInTheDocument();
    expect(directory().getByText('Sub Folder A')).toBeInTheDocument();

    // Filter by 'Folder'
    fireEvent.change(searchInput, { target: { value: 'Folder' } });
    expect(directory().getByText('Sub Folder A')).toBeInTheDocument();
    expect(directory().queryByText('Root Document')).not.toBeInTheDocument();

    // Filter by nonexistent string
    fireEvent.change(searchInput, { target: { value: 'nonexistent-query-xyz' } });
    expect(directory().queryByText('Sub Folder A')).not.toBeInTheDocument();
    expect(directory().queryByText('Root Document')).not.toBeInTheDocument();
    expect(screen.getByText(/No files or folders match your filter/i)).toBeInTheDocument();
  });

  it('focuses search input when ⌘K keyboard shortcut is pressed', () => {
    renderComponent();

    const searchInput = screen.getByPlaceholderText(/Filter files in this folder/i);
    const focusSpy = vi.spyOn(searchInput, 'focus');

    fireEvent.keyDown(window, { key: 'k', metaKey: true });
    expect(focusSpy).toHaveBeenCalledTimes(1);
  });

  it('focuses search input when Ctrl+K keyboard shortcut is pressed', () => {
    renderComponent();

    const searchInput = screen.getByPlaceholderText(/Filter files in this folder/i);
    const focusSpy = vi.spyOn(searchInput, 'focus');

    fireEvent.keyDown(window, { key: 'k', ctrlKey: true });
    expect(focusSpy).toHaveBeenCalledTimes(1);
  });

  it('renders ⌘K shortcut hint on macOS and Ctrl+K on Windows/Linux', () => {
    vi.stubGlobal('navigator', { ...navigator, platform: 'MacIntel', userAgent: 'Macintosh' });
    const { unmount } = renderComponent();
    expect(screen.getByText('⌘K')).toBeInTheDocument();
    unmount();

    vi.stubGlobal('navigator', { ...navigator, platform: 'Win32', userAgent: 'Windows NT 10.0' });
    renderComponent();
    expect(screen.getByText('Ctrl+K')).toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it('renders permanently resident Folders and Documents sections with empty tips when sections have 0 items', () => {
    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer
          data={{
            ...mockDataroomData,
            items: [{ type: 'document', id: 'doc1', name: 'Sole Document', document_type: 'pdf', updated_at: new Date().toISOString() }],
          }}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Folders section header is visible with count 0
    expect(screen.getByText(/Folders \(0\)/i)).toBeInTheDocument();
    expect(screen.getByText(/No folders in this directory/i)).toBeInTheDocument();

    // Documents section header is visible with Sole Document
    expect(screen.getByText(/DOCUMENTS \(1\)/i)).toBeInTheDocument();
    expect(directory().getByText('Sole Document')).toBeInTheDocument();
  });

  it('renders Featured resources grid when items have is_starred, and retains them in regular lists', async () => {
    const dataroomWithStarred = {
      ...mockDataroomData,
      items: [
        {
          id: 'starred-folder-1',
          name: '01 Highlight Folder',
          type: 'folder',
          is_starred: true,
          allow_download: true,
          updated_at: '2026-10-18T10:00:00Z',
        },
        {
          id: 'starred-doc-2',
          name: 'Executive Summary.pdf',
          type: 'document',
          document_type: 'pdf',
          is_starred: true,
          file_size: 1048576,
          allow_download: true,
          updated_at: '2026-10-19T10:00:00Z',
        },
        {
          id: 'regular-doc-3',
          name: 'Standard Annex.pdf',
          type: 'document',
          document_type: 'pdf',
          is_starred: false,
          file_size: 2048,
          allow_download: true,
          updated_at: '2026-10-17T10:00:00Z',
        },
      ],
    };

    render(
      <MemoryRouter>
        <DataroomViewer
          data={dataroomWithStarred}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Featured section is rendered with count 2
    expect(screen.getByText(/Featured Resources \(2\)/i)).toBeInTheDocument();

    // The starred items are also retained in regular sections (dual display)
    expect(screen.getByText(/Folders \(1\)/i)).toBeInTheDocument();
    expect(screen.getByText(/DOCUMENTS \(2\)/i)).toBeInTheDocument();

    // Star icon / badge is no longer rendered in the regular document/folder list items
    expect(screen.queryByTitle('Featured')).not.toBeInTheDocument();
  });

  it('enables Q&A in DocumentViewerHeader when document is active and Q&A is enabled', async () => {
    const dataroomDataWithQna = {
      ...mockDataroomData,
      link_settings: {
        ...mockDataroomData.link_settings,
        enable_qna: true,
      },
      items: [
        {
          id: 'doc-1',
          name: 'Active Document.pdf',
          type: 'document',
          document_type: 'pdf',
          preview_mode: 'client_pdf',
          file_size: 1048576,
        },
      ],
    };

    render(
      <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc-1']}>
        <DataroomViewer
          data={dataroomDataWithQna}
          slug="test-slug"
          viewId="view-123"
        />
      </MemoryRouter>
    );

    // Document is active, so DocumentViewerHeader has Q&A button rendered
    expect(screen.getByRole('button', { name: /Q&A/i })).toBeInTheDocument();
  });

  it('renders NDA badge in DocumentViewerHeader when publicMeta has require_nda true', () => {
    render(
      <MemoryRouter>
        <DataroomViewer
          data={mockDataroomData}
          slug="test-slug"
          viewId="view-123"
          publicMeta={{ require_nda: true }}
        />
      </MemoryRouter>
    );

    expect(screen.getByTestId('header-nda-badge')).toBeInTheDocument();
  });

  it('hides the persistent sidebar below lg in document view and opens an overlay drawer from the breadcrumb bar', async () => {
    const originalInnerWidth = window.innerWidth;
    window.innerWidth = 480;
    localStorage.setItem('coneshare_dataroom_sidebar_collapsed', 'true');

    const dataroomDocData = {
      ...mockDataroomData,
      items: [
        {
          id: 'doc-1',
          name: 'Mobile Document.pdf',
          type: 'document',
          document_type: 'pdf',
          preview_mode: 'client_pdf',
          file_size: 1048576,
        },
        {
          id: 'doc-2',
          name: 'Second Mobile.pdf',
          type: 'document',
          document_type: 'pdf',
          preview_mode: 'client_pdf',
          file_size: 1048576,
        },
      ],
    };

    try {
      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc-1']}>
          <DataroomViewer
            data={dataroomDocData}
            slug="test-slug"
            viewId="view-123"
          />
        </MemoryRouter>
      );

      // Persistent sidebar is hidden below lg in document view as well
      expect(screen.getByRole('complementary')).toHaveClass('hidden', 'lg:flex');

      const trigger = screen.getByRole('button', { name: 'Open folder tree' });
      expect(trigger).toHaveClass('lg:hidden');
      expect(trigger).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

      fireEvent.click(trigger);

      const drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
      expect(trigger).toHaveAttribute('aria-expanded', 'true');
      expect(trigger).toHaveAttribute('aria-controls', drawer.id);

      // Drawer renders full tree items even when desktop sidebar is collapsed
      const secondDocBtn = within(drawer).getByRole('button', { name: 'Second Mobile.pdf' });
      expect(secondDocBtn).toBeInTheDocument();

      // Selecting a document inside the drawer closes it automatically
      fireEvent.click(secondDocBtn);
      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });
      expect(trigger).toHaveAttribute('aria-expanded', 'false');
    } finally {
      localStorage.removeItem('coneshare_dataroom_sidebar_collapsed');
      window.innerWidth = originalInnerWidth;
    }
  });

  describe('Mobile folder tree overlay drawer', () => {
    const folder = (id, name) => ({ type: 'folder', id, name });
    const doc = (id, name) => ({ type: 'document', id, name, document_type: 'pdf', allow_download: true });
    const legal = folder('legal', 'Legal');
    const contracts = folder('contracts', 'Contracts');

    const listing = (parentId, breadcrumbs, items) => ({
      link_type: 'dataroom',
      id: 'dr1',
      name: 'Project Falcon',
      current_parent_id: parentId,
      breadcrumbs,
      items,
      pagination: { has_more: false, next_offset: null },
    });
    const listings = {
      root: listing(null, [], [legal, doc('overview', 'Overview')]),
      legal: listing('legal', [legal], [contracts, doc('charter', 'Charter')]),
      contracts: listing('contracts', [legal, contracts], [doc('lease', 'Lease')]),
    };

    beforeEach(() => {
      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.dataroomDocumentId) {
          return Promise.resolve({
            data: {
              id: query.dataroomDocumentId,
              name: 'Lease',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [legal, contracts] },
            },
          });
        }
        return Promise.resolve({ data: listings[query.parentId || 'root'] });
      });
    });

    it('opens from the directory breadcrumb bar, navigates folders, and dismisses via close, backdrop, Escape, and desktop resize', async () => {
      const originalInnerWidth = window.innerWidth;
      const originalMatchMedia = window.matchMedia;
      const matchMediaHandlers = [];
      const matchMediaMock = vi.fn().mockImplementation(() => ({
        matches: false,
        addEventListener: vi.fn((event, handler) => {
          if (event === 'change') matchMediaHandlers.push(handler);
        }),
        removeEventListener: vi.fn(),
      }));
      window.matchMedia = matchMediaMock;
      window.innerWidth = 390;

      try {
        render(
          <MemoryRouter initialEntries={['/view/test-slug']}>
            <DataroomViewer data={listings.root} slug="test-slug" viewId="view-123" />
          </MemoryRouter>
        );

        const trigger = screen.getByRole('button', { name: 'Open folder tree' });
        fireEvent.click(trigger);

        let drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
        expect(trigger).toHaveAttribute('aria-expanded', 'true');

        // Clicking a folder opens it in the main pane while keeping the drawer open for further browsing
        fireEvent.click(within(drawer).getByRole('button', { name: 'Legal' }));
        expect(await directory().findByTitle('Charter')).toBeInTheDocument();
        expect(within(drawer).getByRole('button', { name: 'Contracts' })).toBeInTheDocument();

        // Dismiss via Close button
        fireEvent.click(within(drawer).getByRole('button', { name: 'Close folder tree' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(trigger).toHaveAttribute('aria-expanded', 'false');

        // Re-open keeps expanded folder state and dismisses on backdrop click outside the sheet
        fireEvent.click(trigger);
        drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
        expect(within(drawer).getByRole('button', { name: 'Contracts' })).toBeInTheDocument();
        fireEvent.click(drawer);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

        // Dismiss on Escape (dialog cancel event)
        fireEvent.click(trigger);
        drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
        fireEvent(drawer, new Event('cancel', { cancelable: true }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

        // Dismiss immediately when viewport resizes to desktop (>= 1024px)
        fireEvent.click(trigger);
        expect(screen.getByRole('dialog', { name: 'Dataroom Contents' })).toBeInTheDocument();
        act(() => {
          matchMediaHandlers.forEach((handler) => handler({ matches: true }));
        });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      } finally {
        window.matchMedia = originalMatchMedia;
        window.innerWidth = originalInnerWidth;
      }
    });

    it('defers root and ancestor tree fetches on mobile deep links until the drawer is opened', async () => {
      const originalInnerWidth = window.innerWidth;
      window.innerWidth = 390;

      try {
        render(
          <MemoryRouter initialEntries={['/view/test-slug?parent_id=contracts']}>
            <DataroomViewer data={listings.contracts} slug="test-slug" viewId="view-123" />
          </MemoryRouter>
        );

        await act(async () => { await new Promise((resolve) => setTimeout(resolve, 30)); });
        expect(api.getShareLinkViewData).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole('button', { name: 'Open folder tree' }));
        const drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });

        expect(await within(drawer).findByRole('button', { name: 'Lease' })).toBeInTheDocument();
        expect(within(drawer).getByRole('button', { name: 'Contracts' })).toHaveAttribute('aria-current', 'page');
      } finally {
        window.innerWidth = originalInnerWidth;
      }
    });

    it('shows an error state and retries a failed root load on Retry click or when reopening the drawer', async () => {
      const originalInnerWidth = window.innerWidth;
      const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
      window.innerWidth = 390;

      const defaultRespond = api.getShareLinkViewData.getMockImplementation();
      let rootAttempt = 0;
      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (!query.parentId && !query.dataroomDocumentId) {
          rootAttempt += 1;
          if (rootAttempt <= 2) {
            return Promise.reject(new Error('network down'));
          }
          return Promise.resolve({ data: listings.root });
        }
        return defaultRespond(slug, query);
      });

      try {
        render(
          <MemoryRouter initialEntries={['/view/test-slug?parent_id=contracts']}>
            <DataroomViewer data={listings.contracts} slug="test-slug" viewId="view-123" />
          </MemoryRouter>
        );

        const trigger = screen.getByRole('button', { name: 'Open folder tree' });

        // First open fails -> shows error with Retry instead of eternal skeleton
        fireEvent.click(trigger);
        let drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
        expect(await within(drawer).findByText('Could not load folder contents.')).toBeInTheDocument();
        expect(rootAttempt).toBe(1);

        // Clicking Retry triggers a second attempt (still fails)
        fireEvent.click(within(drawer).getByRole('button', { name: 'Retry' }));
        await waitFor(() => expect(rootAttempt).toBe(2));
        expect(await within(drawer).findByText('Could not load folder contents.')).toBeInTheDocument();

        // Closing and reopening retries automatically and succeeds on the third attempt
        fireEvent.click(within(drawer).getByRole('button', { name: 'Close folder tree' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

        fireEvent.click(trigger);
        drawer = screen.getByRole('dialog', { name: 'Dataroom Contents' });
        expect(await within(drawer).findByRole('button', { name: 'Lease' })).toBeInTheDocument();
        expect(rootAttempt).toBe(3);

        // Reopening after success does not refetch the root
        fireEvent.click(within(drawer).getByRole('button', { name: 'Close folder tree' }));
        fireEvent.click(trigger);
        await act(async () => {});
        expect(rootAttempt).toBe(3);
      } finally {
        errorSpy.mockRestore();
        window.innerWidth = originalInnerWidth;
      }
    });
  });

  describe('Folder tree in the directory view', () => {
    const folder = (id, name) => ({ type: 'folder', id, name });
    const doc = (id, name) => ({ type: 'document', id, name, document_type: 'pdf', allow_download: true });
    const legal = folder('legal', 'Legal');
    const finance = folder('finance', 'Finance');
    const contracts = folder('contracts', 'Contracts');

    const listing = (parentId, breadcrumbs, items) => ({
      link_type: 'dataroom',
      id: 'dr1',
      name: 'Project Falcon',
      current_parent_id: parentId,
      breadcrumbs,
      items,
      pagination: { has_more: false, next_offset: null },
    });
    const listings = {
      root: listing(null, [], [legal, finance]),
      legal: listing('legal', [legal], [contracts, doc('charter', 'Charter')]),
      contracts: listing('contracts', [legal, contracts], [doc('lease', 'Lease')]),
      finance: listing('finance', [finance], [doc('budget', 'Budget')]),
    };

    const LocationProbe = () => <div data-testid="search">{useLocation().search}</div>;
    const renderAt = (search, data) => render(
      <MemoryRouter initialEntries={[`/view/test-slug${search}`]}>
        <DataroomViewer data={data} slug="test-slug" viewId="view-123" />
        <LocationProbe />
      </MemoryRouter>
    );
    const listingCalls = (parentId) => api.getShareLinkViewData.mock.calls
      .filter(([, query]) => !query.dataroomDocumentId && (query.parentId || null) === parentId);
    const row = (name) => sidebar().getByRole('button', { name });

    beforeEach(() => {
      localStorage.removeItem('coneshare_dataroom_sidebar_collapsed');
      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.dataroomDocumentId) {
          return Promise.resolve({
            data: {
              id: query.dataroomDocumentId,
              name: 'Lease',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [legal, contracts] },
            },
          });
        }
        return Promise.resolve({ data: listings[query.parentId || 'root'] });
      });
    });

    it('shows the root tree on landing without another request', async () => {
      renderAt('', listings.root);

      expect(row('Legal')).toHaveAttribute('aria-expanded', 'false');
      expect(row('Finance')).toBeInTheDocument();
      expect(sidebar().getByRole('heading', { level: 2, name: 'Dataroom Contents' })).toBeInTheDocument();
      await act(async () => {});
      expect(api.getShareLinkViewData).not.toHaveBeenCalled();
    });

    it('loads the root and expands the path when deep-linking into a nested folder', async () => {
      renderAt('?parent_id=contracts', listings.contracts);

      expect(await sidebar().findByRole('button', { name: 'Lease' })).toBeInTheDocument();
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'true');
      expect(row('Contracts')).toHaveAttribute('aria-current', 'page');
      expect(row('Legal')).not.toHaveAttribute('aria-current');
      expect(row('Finance')).toBeInTheDocument();
      expect(sidebar().getByRole('heading', { level: 2, name: 'Dataroom Contents' })).toBeInTheDocument();

      expect(listingCalls(null)).toHaveLength(1);
      expect(listingCalls('legal')).toHaveLength(1);
      // The main pane already has this folder.
      expect(listingCalls('contracts')).toHaveLength(0);
    });

    it('renders collapsed folder item_count badges and hides them when expanded or empty', async () => {
      const countedRoot = {
        ...listings.root,
        items: [
          { ...legal, item_count: 2 },
          { ...finance, item_count: 3 },
          { type: 'folder', id: 'empty', name: 'Empty', item_count: 0 },
        ],
      };
      renderAt('', countedRoot);

      expect(sidebar().getByTestId('folder-count-legal')).toHaveTextContent('2');
      expect(sidebar().getByTestId('folder-count-finance')).toHaveTextContent('3');
      expect(sidebar().queryByTestId('folder-count-empty')).not.toBeInTheDocument();
      // Badge is aria-hidden so button accessible name remains clean
      expect(row('Legal')).toBeInTheDocument();
      expect(within(row('Legal')).getByTestId('file-type-icon-folder')).toBeInTheDocument();

      // Expanding Legal swaps to the open-folder icon and hides its count badge while keeping Finance's badge visible
      fireEvent.click(row('Legal'));
      expect(await sidebar().findByRole('button', { name: 'Contracts' })).toBeInTheDocument();
      expect(within(row('Legal')).getByTestId('file-type-icon-folder-open')).toBeInTheDocument();
      expect(within(row('Finance')).getByTestId('file-type-icon-folder')).toBeInTheDocument();
      expect(sidebar().queryByTestId('folder-count-legal')).not.toBeInTheDocument();
      expect(sidebar().getByTestId('folder-count-finance')).toHaveTextContent('3');
    });

    it('renders hierarchical folder index prefixes when show_file_index is enabled and indents active document pill', async () => {
      const indexedRoot = { ...listings.root, show_file_index: true };
      const indexedLegal = { ...listings.legal, show_file_index: true };
      const indexedContracts = { ...listings.contracts, show_file_index: true };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.dataroomDocumentId === 'lease') {
          return Promise.resolve({
            data: {
              id: 'lease',
              name: 'Lease',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', show_file_index: true, breadcrumbs: [legal, contracts] },
            },
          });
        }
        if (query.parentId === 'legal') return Promise.resolve({ data: indexedLegal });
        if (query.parentId === 'contracts') return Promise.resolve({ data: indexedContracts });
        return Promise.resolve({ data: indexedRoot });
      });

      renderAt('', indexedRoot);

      // Root folders show 01 · and 02 · prefixes
      expect(row('Legal')).toHaveTextContent('01 ·Legal');
      expect(row('Finance')).toHaveTextContent('02 ·Finance');

      // Nested folder shows 01.1 · prefix while leaf documents stay unprefixed
      fireEvent.click(row('Legal'));
      expect(await sidebar().findByRole('button', { name: 'Contracts' })).toHaveTextContent('01.1 ·Contracts');
      expect(row('Charter')).toHaveTextContent(/^Charter$/);

      fireEvent.click(row('Contracts'));
      const leaseBtn = await sidebar().findByRole('button', { name: 'Lease' });
      expect(leaseBtn).toHaveTextContent(/^Lease$/);

      // Opening Lease applies the indented capsule active style on the button inside an indented wrapper
      fireEvent.click(leaseBtn);
      await waitFor(() => {
        expect(row('Lease')).toHaveAttribute('aria-current', 'page');
      });
      expect(row('Lease')).toHaveClass('dataroom-tree-row-active');
      expect(row('Lease').parentElement).toHaveStyle({ paddingLeft: '42px' });
      // Ancestor folders stay bold on the active path without taking the active pill
      expect(row('Legal')).toHaveClass('font-semibold', 'text-slate-900');
      expect(row('Contracts')).toHaveClass('font-semibold', 'text-slate-900');
    });

    it('groups folders before documents stably at both root and nested levels', async () => {
      const mixedRoot = listing(null, [], [
        doc('doc-a', 'Alpha.pdf'),
        legal,
        doc('doc-b', 'Beta.pdf'),
        finance,
      ]);
      const mixedLegal = listing('legal', [legal], [
        doc('charter', 'Charter'),
        contracts,
        doc('bylaws', 'Bylaws'),
      ]);

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.parentId === 'legal') return Promise.resolve({ data: mixedLegal });
        return Promise.resolve({ data: mixedRoot });
      });

      renderAt('', mixedRoot);

      const getTreeItemNames = () =>
        sidebar()
          .getAllByRole('button')
          .filter((btn) => btn.getAttribute('aria-label') !== 'Collapse Sidebar' && btn.getAttribute('aria-label') !== 'Expand Sidebar')
          .map((btn) => btn.getAttribute('title'));

      // Root level: folders first (Legal, Finance), then documents (Alpha.pdf, Beta.pdf) in original relative order
      expect(getTreeItemNames()).toEqual(['Legal', 'Finance', 'Alpha.pdf', 'Beta.pdf']);

      // Nested level inside Legal: Contracts folder before Charter and Bylaws documents
      fireEvent.click(row('Legal'));
      expect(await sidebar().findByRole('button', { name: 'Bylaws' })).toBeInTheDocument();
      expect(getTreeItemNames()).toEqual(['Legal', 'Contracts', 'Charter', 'Bylaws', 'Finance', 'Alpha.pdf', 'Beta.pdf']);
    });

    it('opens a clicked folder in the main pane and expands it with a single request', async () => {
      renderAt('', listings.root);
      fireEvent.click(row('Legal'));

      expect(await directory().findByTitle('Charter')).toBeInTheDocument();
      expect(screen.getByTestId('search')).toHaveTextContent('parent_id=legal');
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'true');
      expect(row('Legal')).toHaveAttribute('aria-current', 'page');
      expect(row('Charter')).toBeInTheDocument();
      expect(listingCalls('legal')).toHaveLength(1);
      expect(api.recordDataroomVisit).toHaveBeenCalledWith('view-123', { dataroomFolderId: 'legal' });
    });

    it('collapses and reopens the current folder without navigating', async () => {
      renderAt('?parent_id=legal', listings.legal);
      await sidebar().findByRole('button', { name: 'Charter' });

      fireEvent.click(row('Legal'));
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'false');
      expect(sidebar().queryByRole('button', { name: 'Charter' })).not.toBeInTheDocument();
      expect(directory().getByTitle('Charter')).toBeInTheDocument();

      fireEvent.click(row('Legal'));
      expect(row('Charter')).toBeInTheDocument();
      expect(screen.getByTestId('search')).toHaveTextContent('?parent_id=legal');
      expect(listingCalls('legal')).toHaveLength(0);
    });

    it('keeps expanded folders when a document is opened and closed again', async () => {
      renderAt('', listings.root);
      fireEvent.click(row('Finance'));
      await sidebar().findByRole('button', { name: 'Budget' });
      fireEvent.click(row('Legal'));
      fireEvent.click(await sidebar().findByRole('button', { name: 'Contracts' }));
      fireEvent.click(await sidebar().findByRole('button', { name: 'Lease' }));

      expect(await screen.findByTestId('pdfjs-viewer')).toBeInTheDocument();
      expect(screen.queryByTestId('dataroom-directory')).not.toBeInTheDocument();
      expect(row('Lease')).toHaveAttribute('aria-current', 'page');
      expect(row('Budget')).toBeInTheDocument();

      fireEvent.click(screen.getByRole('button', { name: /^(home|root)$/i }));
      expect(await directory().findByTitle('Finance')).toBeInTheDocument();
      expect(row('Budget')).toBeInTheDocument();
      expect(row('Lease')).toBeInTheDocument();
    });

    it('moves between files in the folder of a document opened from the tree', async () => {
      const contractsListing = listing('contracts', [legal, contracts], [doc('lease', 'Lease'), doc('msa', 'MSA')]);
      const respond = api.getShareLinkViewData.getMockImplementation();
      api.getShareLinkViewData.mockImplementation((slug, query) => (
        query.parentId === 'contracts' ? Promise.resolve({ data: contractsListing }) : respond(slug, query)
      ));
      renderAt('?parent_id=contracts', contractsListing);
      await sidebar().findByRole('button', { name: 'Lease' });
      fireEvent.click(row('Finance'));
      await directory().findByTitle('Budget');

      fireEvent.click(row('Lease'));
      expect(screen.getByTestId('search')).toHaveTextContent('parent_id=contracts&dataroom_document_id=lease');
      const nextFile = screen.getByTitle('Next file (Alt+→)');
      await waitFor(() => expect(nextFile).toBeEnabled());

      fireEvent.click(nextFile);
      expect(screen.getByTestId('search')).toHaveTextContent('parent_id=contracts&dataroom_document_id=msa');
    });

    it('uses the root as the folder of a root document opened from the tree', async () => {
      const root = listing(null, [], [legal, doc('teaser', 'Teaser'), doc('memo', 'Memo')]);
      const respond = api.getShareLinkViewData.getMockImplementation();
      api.getShareLinkViewData.mockImplementation((slug, query) => (
        query.parentId || query.dataroomDocumentId ? respond(slug, query) : Promise.resolve({ data: root })
      ));
      renderAt('?parent_id=legal', listings.legal);
      fireEvent.click(await sidebar().findByRole('button', { name: 'Teaser' }));

      expect(screen.getByTestId('search')).toHaveTextContent('?parent_id=&dataroom_document_id=teaser');
      await waitFor(() => expect(screen.getByTitle('Next file (Alt+→)')).toBeEnabled());
    });

    it('requests an empty root only once', async () => {
      api.getShareLinkViewData.mockResolvedValue({ data: listing(null, [], []) });
      renderAt('?parent_id=legal', listings.legal);

      expect(await sidebar().findByText('No other items in this folder')).toBeInTheDocument();
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
      expect(listingCalls(null)).toHaveLength(1);
    });

    it('does not retry a failed root request in a loop', async () => {
      vi.spyOn(console, 'error').mockImplementation(() => {});
      api.getShareLinkViewData.mockRejectedValue(new Error('network down'));
      renderAt('?parent_id=legal', listings.legal);

      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });
      expect(listingCalls(null)).toHaveLength(1);
      expect(directory().getByTitle('Charter')).toBeInTheDocument();
    });

    // Deep-link into Legal / Contracts and control how the tree's own request for Legal ends.
    const renderWithPendingLegal = async () => {
      vi.spyOn(console, 'error').mockImplementation(() => {});
      let failLegal;
      const respond = api.getShareLinkViewData.getMockImplementation();
      api.getShareLinkViewData.mockImplementation((slug, query) => (
        query.parentId === 'legal' && !query.limit
          ? new Promise((_, reject) => { failLegal = () => reject(new Error('network down')); })
          : respond(slug, query)
      ));
      renderAt('?parent_id=contracts', listings.contracts);
      await sidebar().findByRole('button', { name: 'Legal' });
      return () => act(async () => failLegal());
    };

    it('expands a clicked folder whose earlier automatic load failed', async () => {
      const failLegal = await renderWithPendingLegal();
      await failLegal();
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'false');

      fireEvent.click(row('Legal'));
      expect(await sidebar().findByRole('button', { name: 'Charter' })).toBeInTheDocument();
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'true');
    });

    it('ignores a late load failure once the main pane has the folder', async () => {
      const failLegal = await renderWithPendingLegal();
      fireEvent.click(row('Legal'));
      await sidebar().findByRole('button', { name: 'Charter' });

      await failLegal();
      expect(row('Legal')).toHaveAttribute('aria-expanded', 'true');
      expect(row('Charter')).toBeInTheDocument();
    });

    it('shows a refreshed first page and keeps later pages of the root', async () => {
      const page = (items) => ({
        ...listings.root,
        items,
        pagination: { has_more: true, next_offset: items.length },
      });
      renderAt('', page([legal]));
      api.getShareLinkViewData.mockResolvedValueOnce({ data: { ...listings.root, items: [finance] } });
      fireEvent.click(directory().getByRole('button', { name: /load more/i }));
      fireEvent.click(await sidebar().findByRole('button', { name: 'Finance' }));
      await directory().findByTitle('Budget');

      api.getShareLinkViewData.mockResolvedValueOnce({ data: page([folder('legal', 'Legal 2027')]) });
      fireEvent.click(directory().getByRole('button', { name: /^(home|root)$/i }));

      expect(await sidebar().findByRole('button', { name: 'Legal 2027' })).toBeInTheDocument();
      expect(row('Finance')).toBeInTheDocument();
      expect(sidebar().queryByRole('button', { name: 'Legal' })).not.toBeInTheDocument();
    });

    it('adds documents to the tree as more pages are loaded', async () => {
      const firstPage = {
        ...listings.legal,
        items: [doc('charter', 'Charter')],
        pagination: { has_more: true, next_offset: DATAROOM_VIEWER_PAGE_SIZE },
      };
      renderAt('?parent_id=legal', firstPage);
      await sidebar().findByRole('button', { name: 'Charter' });

      api.getShareLinkViewData.mockResolvedValueOnce({ data: { ...listings.legal, items: [doc('bylaws', 'Bylaws')] } });
      fireEvent.click(directory().getByRole('button', { name: /load more/i }));

      expect(await sidebar().findByRole('button', { name: 'Bylaws' })).toBeInTheDocument();
      expect(row('Charter')).toBeInTheDocument();
    });
  });

  describe('Print Security Controls (T4-03)', () => {
    it('routes printing through watermarked docDownloadUrl when watermark is enabled', async () => {
      const docViewData = {
        id: 'doc-watermark',
        name: 'Report.pdf',
        type: 'pdf',
        preview_mode: 'client_pdf',
        pdf_preview_url: 'https://example.com/raw-report.pdf',
        link_settings: {
          allow_download: true,
          enable_watermark: true,
          watermark_text: 'CONFIDENTIAL_NDA',
        },
      };

      api.getShareLinkViewData.mockResolvedValue({ data: docViewData });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc-watermark']}>
          <DataroomViewer
            data={{
              ...mockDataroomData,
              items: [
                {
                  type: 'document',
                  id: 'doc-watermark',
                  document_id: 'doc-file-wm',
                  name: 'Report.pdf',
                  document_type: 'pdf',
                  preview_mode: 'client_pdf',
                  file_size: 1024,
                },
              ],
            }}
            slug="test-slug"
            viewId="view-999"
          />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByTitle('Print document')).toBeInTheDocument();
      });

      fireEvent.click(screen.getByTitle('Print document'));
      expect(printPdf).toHaveBeenCalledWith('/api/v1/links/test-slug/download-file/?dataroom_document_id=doc-watermark&view_session_id=view-999&inline=true');
      expect(printPdf).not.toHaveBeenCalledWith('https://example.com/raw-report.pdf');
    });

    it('hides print button when allow_download is false', async () => {
      const docViewData = {
        id: 'doc-no-download',
        name: 'Restricted.pdf',
        type: 'pdf',
        preview_mode: 'client_pdf',
        pdf_preview_url: 'https://example.com/raw-restricted.pdf',
        link_settings: {
          allow_download: false,
        },
      };

      api.getShareLinkViewData.mockResolvedValue({ data: docViewData });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc-no-download']}>
          <DataroomViewer
            data={{
              ...mockDataroomData,
              items: [
                {
                  type: 'document',
                  id: 'doc-no-download',
                  document_id: 'doc-file-nd',
                  name: 'Restricted.pdf',
                  document_type: 'pdf',
                  preview_mode: 'client_pdf',
                  file_size: 1024,
                },
              ],
            }}
            slug="test-slug"
            viewId="view-999"
          />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByText('Restricted.pdf')).toBeInTheDocument();
      });

      expect(screen.queryByTitle('Print document')).not.toBeInTheDocument();
      expect(printPdf).not.toHaveBeenCalled();
    });
  });

  describe('Download All whole-dataroom feature', () => {
    const header = () => within(screen.getByRole('banner'));
    const openDownloadMenu = () => {
      const trigger = header().getByRole('button', { name: 'Download' });
      fireEvent.keyDown(trigger, { key: 'Enter', code: 'Enter' });
      return trigger;
    };

    it('renders Download dropdown button when link allows download', async () => {
      renderComponent({
        data: {
          ...mockDataroomData,
          link_settings: { allow_download: true },
        },
      });

      openDownloadMenu();
      expect(await screen.findByRole('menuitem', { name: /Download entire dataroom/i })).toBeInTheDocument();
      expect(screen.getByText('Test Dataroom · ZIP')).toBeInTheDocument();
      expect(screen.getByText('Only files permitted for download are included.')).toBeInTheDocument();
    });

    it('renders Download menu at root even if initial loaded items are all view-only (fixes Issue 11 pagination blind spot)', async () => {
      renderComponent({
        data: {
          ...mockDataroomData,
          items: [
            { id: 'doc-restricted-1', name: 'Restricted 1.pdf', allow_download: false, type: 'document' },
            { id: 'doc-restricted-2', name: 'Restricted 2.pdf', allow_download: false, type: 'document' },
          ],
          link_settings: { allow_download: true },
        },
      });

      openDownloadMenu();
      expect(await screen.findByRole('menuitem', { name: /Download entire dataroom/i })).toBeInTheDocument();
    });

    it('hides Download menu button when link allow_download is false', () => {
      renderComponent({
        data: {
          ...mockDataroomData,
          link_settings: { allow_download: false },
        },
      });

      expect(header().queryByRole('button', { name: 'Download' })).not.toBeInTheDocument();
    });

    it('does not allow Download menu based on document link_settings when in dataroom_context', () => {
      renderComponent({
        data: {
          id: 'doc1',
          name: 'Single Doc',
          link_type: 'document',
          link_settings: { allow_download: true }, // document-level permission
          dataroom_context: {
            id: 'dr1',
            name: 'Parent Dataroom',
            // Notice: scopeData initialized from dataroom_context has no link_settings
          },
        },
      });

      expect(header().queryByRole('button', { name: 'Download' })).not.toBeInTheDocument();
    });

    it('triggers whole-dataroom download with view_session_id when selecting Download entire dataroom', async () => {
      api.downloadDataroomArchive.mockResolvedValueOnce({
        data: new Blob(['archive-data']),
        headers: { 'content-disposition': 'attachment; filename="Test Dataroom.zip"' },
      });

      renderComponent({
        data: {
          ...mockDataroomData,
          link_settings: { allow_download: true },
        },
        viewId: 'view-session-123',
      });

      openDownloadMenu();
      const item = await screen.findByRole('menuitem', { name: /Download entire dataroom/i });
      fireEvent.click(item);

      expect(screen.queryByRole('menuitem', { name: /Download entire dataroom/i })).not.toBeInTheDocument();

      await waitFor(() => {
        expect(api.downloadDataroomArchive).toHaveBeenCalledWith('test-slug', 'view-session-123');
      });
    });

    it('shows both current folder and entire dataroom options inside a subfolder and triggers the chosen download', async () => {
      api.downloadDataroomFolder.mockResolvedValueOnce({
        data: new Blob(['folder-data']),
        headers: { 'content-disposition': 'attachment; filename="Contracts.zip"' },
      });
      api.downloadDataroomArchive.mockResolvedValueOnce({
        data: new Blob(['archive-data']),
        headers: { 'content-disposition': 'attachment; filename="Test Dataroom.zip"' },
      });

      renderComponent({
        data: {
          ...mockDataroomData,
          current_parent_id: 'subfolder-contracts',
          breadcrumbs: [{ id: 'subfolder-contracts', name: 'Contracts' }],
          items: [
            { id: 'doc-contract', name: 'Agreement.pdf', allow_download: true, type: 'document' },
          ],
          link_settings: { allow_download: true, enable_watermark: true },
        },
        viewId: 'view-session-123',
      });

      openDownloadMenu();

      const folderItem = await screen.findByRole('menuitem', { name: /Download current folder/i });
      expect(folderItem).toBeInTheDocument();
      expect(screen.getByText('Contracts · ZIP')).toBeInTheDocument();
      expect(screen.getByRole('menuitem', { name: /Download entire dataroom/i })).toBeInTheDocument();
      expect(screen.getByText('Test Dataroom · ZIP')).toBeInTheDocument();
      expect(screen.getByText(/Watermarked PDFs may take a moment/i)).toBeInTheDocument();

      fireEvent.click(folderItem);
      expect(screen.queryByRole('menuitem', { name: /Download current folder/i })).not.toBeInTheDocument();

      await waitFor(() => {
        expect(api.downloadDataroomFolder).toHaveBeenCalledWith('test-slug', 'subfolder-contracts', 'view-session-123');
      });

      // Entire dataroom download is also reachable directly from a subfolder
      openDownloadMenu();
      const dataroomItem = await screen.findByRole('menuitem', { name: /Download entire dataroom/i });
      fireEvent.click(dataroomItem);

      await waitFor(() => {
        expect(api.downloadDataroomArchive).toHaveBeenCalledWith('test-slug', 'view-session-123');
      });
    });

    it('omits Download current folder when inside a subfolder with no downloadable items while keeping Download entire dataroom', async () => {
      renderComponent({
        data: {
          ...mockDataroomData,
          current_parent_id: 'subfolder-123',
          breadcrumbs: [{ id: 'subfolder-123', name: 'Restricted Folder' }],
          items: [
            { id: 'doc-restricted', name: 'Confidential.pdf', allow_download: false, type: 'document' },
          ],
          link_settings: { allow_download: true },
        },
      });

      openDownloadMenu();
      expect(await screen.findByRole('menuitem', { name: /Download entire dataroom/i })).toBeInTheDocument();
      expect(screen.queryByRole('menuitem', { name: /Download current folder/i })).not.toBeInTheDocument();
    });

    it('matches the folder download label to scopeData when switching to a document whose folder fetch fails', async () => {
      const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
      const legal = { type: 'folder', id: 'legal', name: 'Legal' };
      const contracts = { type: 'folder', id: 'contracts', name: 'Contracts' };
      const lease = { type: 'document', id: 'lease', name: 'Lease', document_type: 'pdf', allow_download: true };
      const charter = { type: 'document', id: 'charter', name: 'Charter', document_type: 'pdf', allow_download: true };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query.dataroomDocumentId === 'charter') {
          return Promise.resolve({
            data: {
              id: 'charter',
              name: 'Charter',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [legal] },
            },
          });
        }
        if (query.dataroomDocumentId === 'lease') {
          return Promise.resolve({
            data: {
              id: 'lease',
              name: 'Lease',
              type: 'document',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [legal, contracts] },
            },
          });
        }
        if (query.parentId === 'contracts' && query.limit) {
          return Promise.reject(new Error('folder load failed'));
        }
        if (query.parentId === 'contracts') {
          return Promise.resolve({
            data: { ...mockDataroomData, current_parent_id: 'contracts', breadcrumbs: [legal, contracts], items: [lease] },
          });
        }
        return Promise.resolve({
          data: { ...mockDataroomData, current_parent_id: null, breadcrumbs: [], items: [legal] },
        });
      });

      try {
        render(
          <MemoryRouter initialEntries={['/view/test-slug?parent_id=legal']}>
            <DataroomViewer
              data={{
                ...mockDataroomData,
                current_parent_id: 'legal',
                breadcrumbs: [legal],
                items: [contracts, charter],
                link_settings: { allow_download: true },
              }}
              slug="test-slug"
              viewId="view-session-123"
            />
          </MemoryRouter>
        );

        // Open Charter in Legal so we are in document view
        fireEvent.click(await sidebar().findByRole('button', { name: 'Charter' }));
        expect(await screen.findByTestId('pdfjs-viewer')).toBeInTheDocument();

        // Expand Contracts in the tree and open Lease while Contracts scope fetch fails
        fireEvent.click(sidebar().getByRole('button', { name: 'Contracts' }));
        fireEvent.click(await sidebar().findByRole('button', { name: 'Lease' }));
        await waitFor(() => {
          expect(screen.getByText('Lease', { selector: 'ol li span' })).toBeInTheDocument();
        });

        // Scope listing remained Legal, so the folder download option must name and download Legal
        openDownloadMenu();
        const folderItem = await screen.findByRole('menuitem', { name: /Download current folder/i });
        expect(within(folderItem).getByText('Legal · ZIP')).toBeInTheDocument();
        expect(screen.queryByText('Contracts · ZIP')).not.toBeInTheDocument();

        fireEvent.click(folderItem);
        await waitFor(() => {
          expect(api.downloadDataroomFolder).toHaveBeenCalledWith('test-slug', 'legal', 'view-session-123');
        });
      } finally {
        errorSpy.mockRestore();
      }
    });

    it('shows error toast when whole-dataroom download fails and re-enables the trigger', async () => {
      const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
      api.downloadDataroomArchive.mockRejectedValueOnce(new Error('Network error'));

      try {
        renderComponent({
          data: {
            ...mockDataroomData,
            link_settings: { allow_download: true },
          },
          viewId: 'view-session-123',
        });

        const trigger = openDownloadMenu();
        fireEvent.click(await screen.findByRole('menuitem', { name: /Download entire dataroom/i }));

        await waitFor(() => {
          expect(api.downloadDataroomArchive).toHaveBeenCalledWith('test-slug', 'view-session-123');
        });

        await waitFor(() => {
          expect(trigger).not.toBeDisabled();
        });
      } finally {
        errorSpy.mockRestore();
      }
    });
  });

  it('renders dismissible Powered by Coneshare badge pointing to https://www.coneshare.com/', () => {
    renderComponent();

    const pill = screen.getByTestId('viewer-powered-by-pill');
    expect(pill).toBeInTheDocument();
    expect(pill).toHaveTextContent(/Powered by Coneshare/i);
    expect(screen.getByRole('link', { name: /powered by coneshare/i })).toHaveAttribute(
      'href',
      'https://www.coneshare.com/'
    );

    fireEvent.click(screen.getByRole('button', { name: /dismiss/i }));
    expect(screen.queryByTestId('viewer-powered-by-pill')).not.toBeInTheDocument();
  });

  it('does not write view_session_id into address-bar query params during folder, document, and breadcrumb navigation', async () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            items: [{ id: 'doc-in-folder', name: 'Nested.pdf', type: 'document', allow_download: true }],
          },
        });
      }
      if (query?.dataroomDocumentId === 'doc-in-folder') {
        return Promise.resolve({
          data: {
            id: 'doc-in-folder',
            name: 'Nested.pdf',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    const LocationProbe = () => {
      const location = useLocation();
      return <div data-testid="dataroom-location-search">{location.search}</div>;
    };

    render(
      <MemoryRouter initialEntries={['/view/test-slug']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
        <LocationProbe />
      </MemoryRouter>
    );

    // Click into Sub Folder A
    fireEvent.click(directory().getByText('Sub Folder A'));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('parent_id=folder1');
      expect(screen.getByTestId('dataroom-location-search').textContent).not.toContain('view_session_id');
    });

    // Click into Nested.pdf
    await waitFor(() => {
      expect(directory().getByText('Nested.pdf')).toBeInTheDocument();
    });
    fireEvent.click(directory().getByText('Nested.pdf'));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('dataroom_document_id=doc-in-folder');
      expect(screen.getByTestId('dataroom-location-search').textContent).not.toContain('view_session_id');
    });

    // Click Home breadcrumb
    fireEvent.click(screen.getByRole('button', { name: /home/i }));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).not.toContain('view_session_id');
      expect(screen.getByTestId('dataroom-location-search').textContent).not.toContain('dataroom_document_id');
    });
  });

  it('preserves ref query param across folder, document, and home navigation', async () => {
    api.getShareLinkViewData.mockImplementation((slug, query) => {
      if (query?.parentId === 'folder1') {
        return Promise.resolve({
          data: {
            ...mockDataroomData,
            current_parent_id: 'folder1',
            breadcrumbs: [{ id: 'folder1', name: 'Sub Folder A' }],
            items: [{ id: 'doc-in-folder', name: 'Nested.pdf', type: 'document', allow_download: true }],
          },
        });
      }
      if (query?.dataroomDocumentId === 'doc-in-folder') {
        return Promise.resolve({
          data: {
            id: 'doc-in-folder',
            name: 'Nested.pdf',
            type: 'document',
            preview_mode: 'client_pdf',
            link_settings: { allow_download: true },
          },
        });
      }
      return Promise.resolve({ data: mockDataroomData });
    });

    const LocationProbe = () => {
      const location = useLocation();
      return <div data-testid="dataroom-location-search">{location.search}</div>;
    };

    render(
      <MemoryRouter initialEntries={['/view/test-slug?ref=tok-a-123456']}>
        <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
        <LocationProbe />
      </MemoryRouter>
    );

    fireEvent.click(directory().getByText('Sub Folder A'));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('parent_id=folder1');
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('ref=tok-a-123456');
    });

    await waitFor(() => {
      expect(directory().getByText('Nested.pdf')).toBeInTheDocument();
    });
    fireEvent.click(directory().getByText('Nested.pdf'));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('dataroom_document_id=doc-in-folder');
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('ref=tok-a-123456');
    });

    fireEvent.click(screen.getByRole('button', { name: /home/i }));
    await waitFor(() => {
      expect(screen.getByTestId('dataroom-location-search').textContent).toContain('ref=tok-a-123456');
      expect(screen.getByTestId('dataroom-location-search').textContent).not.toContain('dataroom_document_id');
    });
  });

  it('omits skipProgressBar on initial document fetch and passes it on background preview polls', async () => {
    vi.useFakeTimers();
    try {
      const pendingDoc = {
        id: 'doc1',
        name: 'Document 1',
        type: 'document',
        preview_status: 'processing',
        render_status: 'queued',
        pages: [],
        link_settings: { allow_download: true },
      };
      const readyDoc = {
        ...pendingDoc,
        preview_status: 'ready',
        render_status: 'ready',
        preview_mode: 'client_pdf',
      };

      let docFetchCount = 0;
      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          docFetchCount += 1;
          return Promise.resolve({ data: docFetchCount === 1 ? pendingDoc : readyDoc });
        }
        return Promise.resolve({ data: mockDataroomData });
      });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
          <DataroomViewer data={mockDataroomData} slug="test-slug" viewId="view-123" />
        </MemoryRouter>
      );

      await act(async () => {
        await Promise.resolve();
        await Promise.resolve();
      });

      const initialDocCalls = api.getShareLinkViewData.mock.calls.filter(
        ([, query]) => query?.dataroomDocumentId === 'doc1'
      );
      expect(initialDocCalls).toHaveLength(1);
      expect(initialDocCalls[0]).toEqual([
        'test-slug',
        { dataroomDocumentId: 'doc1', viewSessionId: 'view-123' },
      ]);

      await act(async () => {
        vi.advanceTimersByTime(3000);
        await Promise.resolve();
        await Promise.resolve();
      });

      const allDocCalls = api.getShareLinkViewData.mock.calls.filter(
        ([, query]) => query?.dataroomDocumentId === 'doc1'
      );
      expect(allDocCalls).toHaveLength(2);
      expect(allDocCalls[1]).toEqual([
        'test-slug',
        { dataroomDocumentId: 'doc1', viewSessionId: 'view-123' },
        { skipProgressBar: true },
      ]);
    } finally {
      vi.useRealTimers();
    }
  });

  describe('Document viewer bar, shortcuts, header CTA, and single-point watermark', () => {
    const header = () => within(screen.getByRole('banner'));

    it('renders breadcrumb active document pill, file position counter, and switches sibling files via Alt+Arrow keys', async () => {
      const folderListing = {
        ...mockDataroomData,
        current_parent_id: 'folder1',
        breadcrumbs: [{ id: 'folder1', name: 'Architecture' }],
        items: [
          { type: 'document', id: 'doc1', name: 'First.pdf', document_type: 'pdf', allow_download: true },
          { type: 'document', id: 'doc2', name: 'Second.pdf', document_type: 'pdf', allow_download: true },
        ],
      };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: {
              id: 'doc1',
              name: 'First.pdf',
              type: 'pdf',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true, enable_watermark: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [{ id: 'folder1', name: 'Architecture' }] },
            },
          });
        }
        if (query?.dataroomDocumentId === 'doc2') {
          return Promise.resolve({
            data: {
              id: 'doc2',
              name: 'Second.pdf',
              type: 'pdf',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true, enable_watermark: true },
              dataroom_context: { id: 'dr1', breadcrumbs: [{ id: 'folder1', name: 'Architecture' }] },
            },
          });
        }
        return Promise.resolve({ data: folderListing });
      });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?parent_id=folder1&dataroom_document_id=doc1']}>
          <DataroomViewer data={folderListing} slug="test-slug" viewId="view-123" />
        </MemoryRouter>
      );

      // Active document pill & position counter in breadcrumb bar
      const activePill = await screen.findByTestId('breadcrumb-active-document');
      expect(activePill).toHaveTextContent('First.pdf');
      expect(within(activePill).getByTestId('file-type-icon-pdf')).toBeInTheDocument();
      expect(screen.getByTestId('breadcrumb-file-position')).toHaveTextContent('File 1 of 2 in Architecture');

      // Toolbar is rendered with Watermarked pill, while Header avoids duplicate watermarked badge
      const toolbar = screen.getByRole('toolbar', { name: 'Document controls' });
      expect(within(toolbar).getByTestId('toolbar-watermarked-badge')).toHaveTextContent('Watermarked');
      expect(within(toolbar).queryByRole('button', { name: 'Previous file' })).not.toBeInTheDocument();
      expect(within(toolbar).queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();
      expect(header().queryByTestId('header-watermarked-badge')).not.toBeInTheDocument();

      // Boundary: Alt+ArrowLeft on the first file still calls preventDefault so browser Back is not triggered
      const boundaryEvent = new KeyboardEvent('keydown', { key: 'ArrowLeft', altKey: true, bubbles: true, cancelable: true });
      window.dispatchEvent(boundaryEvent);
      expect(boundaryEvent.defaultPrevented).toBe(true);
      expect(screen.getByTestId('breadcrumb-active-document')).toHaveTextContent('First.pdf');

      // Focusing a button inside ViewerToolbar still lets Alt+ArrowRight switch to Second.pdf
      const zoomInBtn = within(toolbar).getByRole('button', { name: 'Zoom in' });
      zoomInBtn.focus();
      fireEvent.keyDown(zoomInBtn, { key: 'ArrowRight', altKey: true });
      await waitFor(() => {
        expect(screen.getByTestId('breadcrumb-active-document')).toHaveTextContent('Second.pdf');
      });
      expect(screen.getByTestId('breadcrumb-file-position')).toHaveTextContent('File 2 of 2 in Architecture');

      // Alt+ArrowLeft navigates back to First.pdf
      fireEvent.keyDown(window, { key: 'ArrowLeft', altKey: true });
      await waitFor(() => {
        expect(screen.getByTestId('breadcrumb-active-document')).toHaveTextContent('First.pdf');
      });
    });

    it('promotes Download file to header (direct CTA or first dropdown item) and shows document Q&A count', async () => {
      api.getPublicQnaSummary.mockImplementation((slug, params) => {
        if (params?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({ data: { thread_count: 3, open_thread_count: 2, message_count: 5 } });
        }
        return Promise.resolve({ data: { thread_count: 0 } });
      });
      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: {
              id: 'doc1',
              name: 'Architecture.pdf',
              type: 'pdf',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true, enable_qna: true },
            },
          });
        }
        return Promise.resolve({ data: mockDataroomData });
      });

      // 1. Archive download disabled -> Header shows direct 1-click Download file button
      const { unmount } = render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
          <DataroomViewer
            data={{ ...mockDataroomData, link_settings: { allow_download: false, enable_qna: true } }}
            slug="test-slug"
            viewId="view-123"
          />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(header().getByRole('button', { name: 'Download file' })).toBeInTheDocument();
      });

      // Active document Q&A thread count appears in Header Q&A button
      await waitFor(() => {
        expect(header().getByRole('button', { name: 'Open Q&A for this document, 3 threads' })).toBeInTheDocument();
      });
      expect(header().getByText('3')).toBeInTheDocument();
      unmount();

      // 2. Archive download enabled -> Header shows Download dropdown with Download file as first item
      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
          <DataroomViewer
            data={{
              ...mockDataroomData,
              items: [
                { type: 'document', id: 'doc1', document_id: 'doc-file-1', name: 'Architecture.pdf', document_type: 'pdf', allow_download: true },
              ],
              link_settings: { allow_download: true, enable_qna: true },
            }}
            slug="test-slug"
            viewId="view-123"
          />
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(screen.getByTestId('breadcrumb-active-document')).toHaveTextContent('Architecture.pdf');
      });
      const trigger = header().getByRole('button', { name: 'Download' });
      fireEvent.keyDown(trigger, { key: 'Enter', code: 'Enter' });

      const menuItems = await screen.findAllByRole('menuitem');
      expect(menuItems[0]).toHaveTextContent(/Download file/i);
      expect(menuItems[0]).toHaveTextContent('Architecture.pdf');
      expect(menuItems[1]).toHaveTextContent(/Download entire dataroom/i);
    });

    it('hides file position counter when folder pagination has more unloaded pages', async () => {
      const paginatedFolder = {
        ...mockDataroomData,
        current_parent_id: 'folder1',
        breadcrumbs: [{ id: 'folder1', name: 'Architecture' }],
        items: [
          { type: 'document', id: 'doc1', name: 'First.pdf', document_type: 'pdf', allow_download: true },
          { type: 'document', id: 'doc2', name: 'Second.pdf', document_type: 'pdf', allow_download: true },
        ],
        pagination: { limit: 40, offset: 0, count: 41, has_more: true, next_offset: 40 },
      };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: {
              id: 'doc1',
              name: 'First.pdf',
              type: 'pdf',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
            },
          });
        }
        return Promise.resolve({ data: paginatedFolder });
      });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?parent_id=folder1&dataroom_document_id=doc1']}>
          <DataroomViewer data={paginatedFolder} slug="test-slug" viewId="view-123" />
        </MemoryRouter>
      );

      await screen.findByTestId('breadcrumb-active-document');
      expect(screen.queryByTestId('breadcrumb-file-position')).not.toBeInTheDocument();
    });

    it('disables header current-file download for stale metadata during loading and after fetch failure, and restores toolbar download in fullscreen', async () => {
      const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
      let rejectDoc2;
      const doc2Promise = new Promise((_, reject) => {
        rejectDoc2 = reject;
      });

      const twoDocsListing = {
        ...mockDataroomData,
        link_settings: { allow_download: false, enable_qna: false },
        items: [
          { type: 'document', id: 'doc1', name: 'Allowed.pdf', document_type: 'pdf', allow_download: true },
          { type: 'document', id: 'doc2', name: 'Blocked.pdf', document_type: 'pdf', allow_download: false },
        ],
      };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: {
              id: 'doc1',
              name: 'Allowed.pdf',
              type: 'pdf',
              preview_mode: 'client_pdf',
              link_settings: { allow_download: true },
            },
          });
        }
        if (query?.dataroomDocumentId === 'doc2') {
          return doc2Promise;
        }
        return Promise.resolve({ data: twoDocsListing });
      });

      const originalRequestFullscreen = HTMLElement.prototype.requestFullscreen;
      const originalExitFullscreen = document.exitFullscreen;
      HTMLElement.prototype.requestFullscreen = function mockRequestFullscreen() {
        Object.defineProperty(document, 'fullscreenElement', {
          configurable: true,
          value: this,
        });
        document.dispatchEvent(new Event('fullscreenchange'));
        return Promise.resolve();
      };
      document.exitFullscreen = function mockExitFullscreen() {
        Object.defineProperty(document, 'fullscreenElement', {
          configurable: true,
          value: null,
        });
        document.dispatchEvent(new Event('fullscreenchange'));
        return Promise.resolve();
      };

      try {
        render(
          <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
            <DataroomViewer data={twoDocsListing} slug="test-slug" viewId="view-123" />
          </MemoryRouter>
        );

        // Once doc1 is loaded, header shows direct Download file button and toolbar hides duplicate
        await waitFor(() => {
          expect(header().getByRole('button', { name: 'Download file' })).toBeInTheDocument();
        });
        const toolbar = screen.getByRole('toolbar', { name: 'Document controls' });
        expect(within(toolbar).queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();

        // Entering fullscreen via the toolbar reveals the toolbar download button
        fireEvent.click(within(toolbar).getByRole('button', { name: 'Toggle fullscreen' }));
        expect(within(toolbar).getByRole('button', { name: 'Download file' })).toBeInTheDocument();

        // Exiting fullscreen hides the duplicate toolbar download button again
        fireEvent.click(within(toolbar).getByRole('button', { name: 'Toggle fullscreen' }));
        expect(within(toolbar).queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();

        // Switching to doc2 while doc2 is still loading must immediately hide doc1's stale Download file button
        fireEvent.click(sidebar().getByRole('button', { name: 'Blocked.pdf' }));
        expect(header().queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();

        // After doc2 fails to load, stale doc1 metadata must remain disabled for current-file download
        rejectDoc2(new Error('load failed'));
        await waitFor(() => {
          expect(screen.queryByText('Loading document...')).not.toBeInTheDocument();
        });
        expect(header().queryByRole('button', { name: 'Download file' })).not.toBeInTheDocument();
      } finally {
        HTMLElement.prototype.requestFullscreen = originalRequestFullscreen;
        document.exitFullscreen = originalExitFullscreen;
        Object.defineProperty(document, 'fullscreenElement', {
          configurable: true,
          value: null,
        });
        errorSpy.mockRestore();
      }
    });

    it('scopes document Q&A count to selectedDocumentId and prevents stale summary responses from overwriting newer panel counts', async () => {
      let resolveDocBSummary;
      const docBSummaryPromise = new Promise((resolve) => {
        resolveDocBSummary = resolve;
      });

      const twoDocsListing = {
        id: 'dr1',
        name: 'Test Dataroom',
        link_type: 'dataroom',
        breadcrumbs: [],
        link_settings: { allow_download: true, enable_qna: true },
        items: [
          { type: 'document', id: 'doc1', name: 'Doc A.pdf', document_type: 'pdf', updated_at: new Date().toISOString(), allow_download: true },
          { type: 'document', id: 'doc2', name: 'Doc B.pdf', document_type: 'pdf', updated_at: new Date().toISOString(), allow_download: true },
        ],
      };

      api.getShareLinkViewData.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({
            data: { id: 'doc1', name: 'Doc A.pdf', type: 'pdf', preview_mode: 'client_pdf', link_settings: { allow_download: true, enable_qna: true } },
          });
        }
        if (query?.dataroomDocumentId === 'doc2') {
          return Promise.resolve({
            data: { id: 'doc2', name: 'Doc B.pdf', type: 'pdf', preview_mode: 'client_pdf', link_settings: { allow_download: true, enable_qna: true } },
          });
        }
        return Promise.resolve({ data: twoDocsListing });
      });

      api.getPublicQnaSummary.mockImplementation((slug, query) => {
        if (query?.dataroomDocumentId === 'doc1') {
          return Promise.resolve({ data: { thread_count: 7 } });
        }
        if (query?.dataroomDocumentId === 'doc2') {
          return docBSummaryPromise;
        }
        return Promise.resolve({ data: { thread_count: 0 } });
      });

      render(
        <MemoryRouter initialEntries={['/view/test-slug?dataroom_document_id=doc1']}>
          <DataroomViewer data={twoDocsListing} slug="test-slug" viewId="view-123" />
        </MemoryRouter>
      );

      // Doc A loads with 7 Q&A threads
      await waitFor(() => {
        expect(header().getByRole('button', { name: /Q&A.*7 threads/i })).toBeInTheDocument();
      });

      // Switch to Doc B while Doc B's summary request is still pending:
      // Doc A's "7" must not linger on Doc B's Q&A button.
      fireEvent.click(sidebar().getByRole('button', { name: 'Doc B.pdf' }));
      await waitFor(() => {
        expect(screen.getByTestId('pdfjs-viewer')).toBeInTheDocument();
      });
      expect(header().queryByRole('button', { name: /7 threads/i })).not.toBeInTheDocument();
      const docBQnaButton = header().getByRole('button', { name: 'Open Q&A for this document' });
      expect(docBQnaButton).toBeInTheDocument();

      // Open Q&A on Doc B and report a new count (1) from the panel before the initial summary resolves
      fireEvent.click(docBQnaButton);
      await waitFor(() => {
        expect(latestQnaPanelProps?.open).toBe(true);
        expect(latestQnaPanelProps?.dataroomDocumentId).toBe('doc2');
      });
      act(() => {
        latestQnaPanelProps.onThreadCountChange(1);
      });
      expect(header().getByRole('button', { name: /1 thread/i })).toBeInTheDocument();

      // The delayed initial summary for Doc B resolves with 0 — must NOT overwrite the newer count (1)
      await act(async () => {
        resolveDocBSummary({ data: { thread_count: 0 } });
        await Promise.resolve();
      });
      expect(header().getByRole('button', { name: /1 thread/i })).toBeInTheDocument();
    });
  });
});

