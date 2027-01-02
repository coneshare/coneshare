import { render, screen, fireEvent, waitFor, within, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter, Routes, Route, useNavigate } from 'react-router-dom';
import { Toaster } from 'sonner';
import * as BreadcrumbProvider from '../../components/layout/BreadcrumbProvider';
import { UploadProvider, useUpload } from '../../contexts/UploadProvider';
import { UploadProgressIndicator } from '../../components/documents/UploadProgressIndicator';
import { useUser } from '../../contexts/UserProvider';
import DocumentsPage from '../../pages/DocumentsPage';
import * as api from '../../services/api';
import '../../i18n';

// Mock the api service
vi.mock('../../services/api');

// Mock the UserProvider context
vi.mock('../../contexts/UserProvider', () => ({
  useUser: vi.fn(),
}));

// Mock child components that are not relevant to the test
vi.mock('../../components/documents/Pagination', () => ({
  Pagination: () => <div>Pagination Mock</div>,
}));

describe('DocumentsPage', () => {
  let consoleErrorSpy;
  let mockSetBreadcrumbData;

  beforeEach(() => {
    // Reset mocks before each test
    vi.resetAllMocks();

    // Default successful mock for initial data fetch
    api.getRootFolderContents.mockResolvedValue({
      data: { current_folder: null, sub_folders: [], documents: [] },
    });
    api.getFolderContents.mockResolvedValue({
      data: {
        current_folder: { id: 'folder123', name: 'Test Folder', ancestors: [] },
        sub_folders: [],
        documents: [],
      },
    });
    api.getCloudProviders.mockResolvedValue({ data: [] });
    api.getCloudConnections.mockResolvedValue({ data: [] });
    api.getDocuments.mockResolvedValue({ data: [] });

    // Spy on console.error
    consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    // Mock the useBreadcrumb hook
    mockSetBreadcrumbData = vi.fn();
    vi.spyOn(BreadcrumbProvider, 'useBreadcrumb').mockReturnValue({
      setBreadcrumbData: mockSetBreadcrumbData,
    });

    // Mock useUser to return a default user object
    useUser.mockReturnValue({
      user: {
        id: 'user123',
        name: 'Test User',
        email: 'test@example.com',
        max_files_per_upload: 100, // Default generous limit
      },
      refreshUser: vi.fn(),
    });
  });

  afterEach(() => {
    // Restore console.error
    consoleErrorSpy.mockRestore();
  });

  const renderComponent = (route = '/documents') => {
    return render(
      <MemoryRouter initialEntries={[route]}>
        <Toaster richColors position="top-center" />
        <UploadProvider>
          <Routes>
            <Route path="/documents" element={<DocumentsPage />} />
            <Route path="/documents/folders/:folderId" element={<DocumentsPage />} />
          </Routes>
        </UploadProvider>
      </MemoryRouter>
    );
  };  

  const createFile = (name, type = 'text/plain') => {
    return new File(['content'], name, { type });
  };

  const findFileInput = () => {
    // The input is hidden and not easily accessible via roles. We find it relative to the upload button.
    const uploadButton = screen.getByTitle('Upload');
    return uploadButton.parentElement.querySelector(
      'input[type="file"][multiple]'
    );
  };

  const findFolderInput = () => {
    const uploadButton = screen.getByTitle('Upload');
    return uploadButton.parentElement.querySelector(
      'input[type="file"][webkitdirectory]'
    );
  };

  it('should render the page and fetch initial data for root', async () => {
    renderComponent('/documents');

    await waitFor(() => {
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(1);
      expect(api.getFolderContents).not.toHaveBeenCalled();
      // Verify it sets the breadcrumb context to null for the root folder
      expect(mockSetBreadcrumbData).toHaveBeenCalledWith(null);
    });
  });  

  describe('Folder Navigation', () => {
    it('should fetch folder-specific content when a folderId is in the URL', async () => {
      const folderId = 'folder123';
      const mockCurrentFolder = { id: 'folder123', name: 'Test Folder', ancestors: [] };

      // Override default mock for this specific test case
      api.getFolderContents.mockResolvedValue({
        data: {
          current_folder: mockCurrentFolder,
          sub_folders: [],
          documents: [],
        },
      });

      renderComponent(`/documents/folders/${folderId}`);

      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledWith(folderId);
        // Verify it passes the correct folder data to the breadcrumb context
        expect(mockSetBreadcrumbData).toHaveBeenCalledWith(mockCurrentFolder);
      });
    });

    it('should discard stale folder contents responses when previous fetch resolves out of order', async () => {
      let resolveFolderA;
      const folderAPromise = new Promise((resolve) => {
        resolveFolderA = resolve;
      });

      api.getFolderContents.mockImplementation((id) => {
        if (id === 'folder-A') return folderAPromise;
        if (id === 'folder-B') {
          return Promise.resolve({
            data: {
              current_folder: { id: 'folder-B', name: 'Folder B', ancestors: [] },
              sub_folders: [],
              documents: [{ id: 'doc-b', name: 'Doc B.pdf', type: 'pdf' }],
            },
          });
        }
        return Promise.resolve({ data: { current_folder: null, sub_folders: [], documents: [] } });
      });

      let navigateFn;
      function TestNav() {
        const navigate = useNavigate();
        navigateFn = navigate;
        return null;
      }

      render(
        <MemoryRouter initialEntries={['/documents/folders/folder-A']}>
          <UploadProvider>
            <TestNav />
            <Routes>
              <Route path="/documents/folders/:folderId" element={<DocumentsPage />} />
            </Routes>
          </UploadProvider>
        </MemoryRouter>
      );

      // Now navigate to Folder B
      act(() => {
        navigateFn('/documents/folders/folder-B');
      });

      await waitFor(() => {
        expect(screen.getByText('Doc B.pdf')).toBeInTheDocument();
      });

      // Now resolve the stale Folder A response
      resolveFolderA({
        data: {
          current_folder: { id: 'folder-A', name: 'Folder A', ancestors: [] },
          sub_folders: [],
          documents: [{ id: 'doc-a', name: 'Doc A.pdf', type: 'pdf' }],
        },
      });

      // Folder B content should still remain visible; Doc A should NOT overwrite it
      await new Promise((r) => setTimeout(r, 50));
      expect(screen.getByText('Doc B.pdf')).toBeInTheDocument();
      expect(screen.queryByText('Doc A.pdf')).not.toBeInTheDocument();
    });
  });  

  describe('File Upload Scenarios', () => {
    it('should call uploadDocument for each file and refetch data when all uploads succeed', async () => {
      renderComponent();

      const file1 = createFile('file1.txt');
      const file2 = createFile('file2.txt');

      api.uploadDocument.mockResolvedValue({ status: 202 });

      const fileInput = findFileInput();

      // Simulate user selecting files
      fireEvent.change(fileInput, {
        target: { files: [file1, file2] },
      });

      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });
      expect(api.uploadDocument).toHaveBeenCalledWith(file1, 'file1.txt', expect.any(Function));
      expect(api.uploadDocument).toHaveBeenCalledWith(file2, 'file2.txt', expect.any(Function));

      // getRootFolderContents called once initially, then again after successful upload
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });

      expect(consoleErrorSpy).not.toHaveBeenCalled();
    });

    it('should refetch data and log an error if at least one file upload succeeds', async () => {
      renderComponent();

      const successFile = createFile('success.txt');
      const failFile = createFile('fail.txt');

      api.uploadDocument
        .mockResolvedValueOnce({ status: 202 }) // for successFile
        .mockRejectedValueOnce(new Error('Upload failed')); // for failFile

      const fileInput = findFileInput();

      fireEvent.change(fileInput, {
        target: { files: [successFile, failFile] },
      });

      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });

      // Should refetch because one succeeded
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });

      // Should log an error for the failed upload
      await waitFor(() => {
        expect(consoleErrorSpy).toHaveBeenCalledWith(
          expect.stringContaining('File upload failed for id'),
          expect.any(Error)
        );
      });      
    });

    it('should NOT refetch data but log an error if all files fail to upload', async () => {
      renderComponent();

      const file1 = createFile('fail1.txt');
      const file2 = createFile('fail2.txt');

      api.uploadDocument.mockRejectedValue(new Error('Upload failed'));

      const fileInput = findFileInput();

      fireEvent.change(fileInput, {
        target: { files: [file1, file2] },
      });

      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });

      // Only called on initial render
      // Use a small timeout to ensure no other calls are made
      await new Promise((res) => setTimeout(res, 50));
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(1);

      await waitFor(() => {
        expect(consoleErrorSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
      });
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        expect.stringContaining('File upload failed for id'),
        expect.any(Error)
      );      
    });

    it('should upload a single file to the current subfolder', async () => {
      const parentFolderId = 'folder123';
      const mockCurrentFolder = {
        id: parentFolderId,
        name: 'Subfolder',
        ancestors: [{ id: 'parent', name: 'Parent' }],
      };
      api.getFolderContents.mockResolvedValue({
        data: { current_folder: mockCurrentFolder, sub_folders: [], documents: [] },
      });

      renderComponent(`/documents/folders/${parentFolderId}`);
      await waitFor(() => expect(api.getFolderContents).toHaveBeenCalledWith(parentFolderId));

      const file = createFile('test-file.txt');
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: { files: [file] },
      });

      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(1);
      });
      // The constructed path should be ancestors + current_folder + filename
      expect(api.uploadDocument).toHaveBeenCalledWith(file, 'Parent/Subfolder/test-file.txt', expect.any(Function));

      // Verify data for the current folder is refetched
      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledTimes(2);
      });
    });
  });

  describe('Folder Upload Scenarios', () => {
    const createFolderFile = (path, name) => {
      const file = new File(['content'], name, { type: 'text/plain' });
      // Mock webkitRelativePath for testing
      Object.defineProperty(file, 'webkitRelativePath', {
        value: path,
      });
      return file;
    };

    it('should call ensureFolderPaths once then uploadDocument for each file', async () => {
      renderComponent();

      const file1 = createFolderFile('folderA/file1.txt', 'file1.txt');
      const file2 = createFolderFile('folderA/file2.txt', 'file2.txt');

      // Mock API calls
      api.ensureFolderPaths.mockResolvedValue({ data: { path_mappings: { folderA: 'folderA' } } });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const folderInput = findFolderInput();

      fireEvent.change(folderInput, {
        target: { files: [file1, file2] },
      });

      // Verify folder path is created first
      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledTimes(1);
      });
      expect(api.ensureFolderPaths).toHaveBeenCalledWith(['folderA'], null);

      // Verify documents are uploaded next
      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });
      expect(api.uploadDocument).toHaveBeenCalledWith(file1, 'folderA/file1.txt', expect.any(Function));
      expect(api.uploadDocument).toHaveBeenCalledWith(file2, 'folderA/file2.txt', expect.any(Function));

      // Verify data is refetched on success
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });
    });

    it('should correctly normalize and create unique folder paths from webkitdirectory', async () => {
      renderComponent();

      const file1 = createFolderFile('/folderA/sub1/file1.txt', 'file1.txt'); // Leading slash
      const file2 = createFolderFile('folderB/file2.txt', 'file2.txt');
      const file3 = createFolderFile('folderA/sub1/file3.txt', 'file3.txt'); // Duplicate path

      api.ensureFolderPaths.mockResolvedValue({ data: { path_mappings: {} } });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const folderInput = findFolderInput();

      fireEvent.change(folderInput, {
        target: { files: [file1, file2, file3] },
      });

      // Verify folder paths are created (and normalized)
      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledTimes(1);
      });
      expect(api.ensureFolderPaths).toHaveBeenCalledWith(
        expect.arrayContaining(['folderA/sub1', 'folderB']),
        null
      );
      expect(api.ensureFolderPaths.mock.calls[0][0].length).toBe(2);

      // Verify documents are uploaded with original (non-normalized) paths
      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(3);
      });
      expect(api.uploadDocument).toHaveBeenCalledWith(file1, '/folderA/sub1/file1.txt', expect.any(Function));

      // Verify data is refetched
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });
    });

    it('should stop and log error if folder creation fails', async () => {
      renderComponent();

      const file1 = createFolderFile('folderC/file1.txt', 'file1.txt');
      api.ensureFolderPaths.mockRejectedValue(new Error('Folder creation failed'));

      const folderInput = findFolderInput();

      fireEvent.change(folderInput, {
        target: { files: [file1] },
      });

      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledWith(['folderC'], null);
      });

      // Ensure uploadDocument is NOT called
      expect(api.uploadDocument).not.toHaveBeenCalled();

      // Ensure data is NOT refetched
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(1);

      // Ensure error is logged
      expect(consoleErrorSpy).toHaveBeenCalledWith(
        'Failed to create folder structure:',
        expect.any(Error)
      );
    });

    it('should use path mappings from ensureFolderPaths for upload', async () => {
      renderComponent();

      const file1 = createFolderFile('folderA/file1.txt', 'file1.txt');

      // Mock API calls
      api.ensureFolderPaths.mockResolvedValue({
        data: { path_mappings: { 'folderA': 'folderA (2)' } },
      });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const folderInput = findFolderInput();

      fireEvent.change(folderInput, {
        target: { files: [file1] },
      });

      // Verify folder path is created
      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledWith(['folderA'], null);
      });

      // Verify document is uploaded with the RENAMED path
      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledWith(file1, 'folderA (2)/file1.txt', expect.any(Function));
      });
    });

    it('should handle folder upload inside a subfolder', async () => {
      const parentFolderId = 'parent123';
      const mockCurrentFolder = {
        id: parentFolderId,
        name: 'Parent',
        ancestors: [{ id: 'grandparent', name: 'Grandparent' }],
      };
      api.getFolderContents.mockResolvedValue({
        data: { current_folder: mockCurrentFolder, sub_folders: [], documents: [] },
      });

      renderComponent(`/documents/folders/${parentFolderId}`);
      await waitFor(() => expect(api.getFolderContents).toHaveBeenCalledWith(parentFolderId));

      const file1 = createFolderFile('new-folder/file1.txt', 'file1.txt');
      api.ensureFolderPaths.mockResolvedValue({
        data: { path_mappings: { 'new-folder': 'new-folder (2)' } },
      });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const folderInput = findFolderInput();
      fireEvent.change(folderInput, {
        target: { files: [file1] },
      });

      // Verify ensureFolderPaths is called with parent_path
      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledWith(
          ['new-folder'],
          'Grandparent/Parent'
        );
      });

      // Verify document is uploaded with full path including base path and renamed folder
      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledWith(
          file1,
          'Grandparent/Parent/new-folder (2)/file1.txt',
          expect.any(Function)
        );
      });

      // Verify data for the current folder is refetched
      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledTimes(2);
      });
    });

    it('should allow uploading the same folder twice in a row', async () => {
      renderComponent();

      const file1 = createFolderFile('folderA/file1.txt', 'file1.txt');
      const files = [file1];

      api.ensureFolderPaths.mockResolvedValue({ data: { path_mappings: { folderA: 'folderA' } } });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const folderInput = findFolderInput();

      // First upload
      fireEvent.change(folderInput, { target: { files } });

      await waitFor(() => {
        expect(api.ensureFolderPaths).toHaveBeenCalledTimes(1);
        expect(api.uploadDocument).toHaveBeenCalledTimes(1);
      });

      // Second upload of the same folder
      fireEvent.change(folderInput, { target: { files } });

      await waitFor(() => {
        // The counts should now be double, proving the event fired again
        expect(api.ensureFolderPaths).toHaveBeenCalledTimes(2);
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });
    });
  });

  describe('Upload Limits', () => {
    beforeEach(() => {
      // Set a strict limit for these tests
      useUser.mockReturnValue({
        user: { max_files_per_upload: 2 },
        refreshUser: vi.fn(),
      });
    });

    it('should block multi-file upload if it exceeds the limit', async () => {
      renderComponent();

      const file1 = createFile('file1.txt');
      const file2 = createFile('file2.txt');
      const file3 = createFile('file3.txt');

      const fileInput = findFileInput();

      // Simulate user selecting too many files
      fireEvent.change(fileInput, {
        target: { files: [file1, file2, file3] },
      });

      // Verify that no upload API calls were made
      await waitFor(() => {
        expect(api.uploadDocument).not.toHaveBeenCalled();
      });

      // Verify an error toast is shown
      expect(await screen.findByText('Uploads are limited to 2 files at a time.')).toBeInTheDocument();
    });

    it('should block folder upload if it exceeds the limit', async () => {
      const createFolderFile = (path, name) => {
        const file = new File(['content'], name, { type: 'text/plain' });
        Object.defineProperty(file, 'webkitRelativePath', { value: path });
        return file;
      };

      renderComponent();

      const file1 = createFolderFile('folderA/file1.txt', 'file1.txt');
      const file2 = createFolderFile('folderA/file2.txt', 'file2.txt');
      const file3 = createFolderFile('folderA/file3.txt', 'file3.txt');

      const folderInput = findFolderInput();
      fireEvent.change(folderInput, {
        target: { files: [file1, file2, file3] },
      });

      // Verify no folder or file creation calls were made
      await waitFor(() => {
        expect(api.ensureFolderPaths).not.toHaveBeenCalled();
        expect(api.uploadDocument).not.toHaveBeenCalled();
      });

      // Verify an error toast is shown
      expect(await screen.findByText('Uploads are limited to 2 files at a time.')).toBeInTheDocument();
    });

    it('should allow upload if the number of files is within the limit', async () => {
      renderComponent();

      const file1 = createFile('file1.txt');
      const file2 = createFile('file2.txt');
      api.uploadDocument.mockResolvedValue({ status: 202 });

      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: { files: [file1, file2] },
      });

      // Verify that upload API calls were made
      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledTimes(2);
      });

      // Verify no error toast was shown for the limit
      expect(screen.queryByText('Uploads are limited to 2 files at a time.')).not.toBeInTheDocument();
    });

    it('should block upload if user data is not yet loaded', async () => {
      useUser.mockReturnValue({ user: null, refreshUser: vi.fn() });
      renderComponent();

      const file1 = createFile('file1.txt');
      const fileInput = findFileInput();

      fireEvent.change(fileInput, {
        target: { files: [file1] },
      });

      // Verify that no upload API calls were made
      await waitFor(() => {
        expect(api.uploadDocument).not.toHaveBeenCalled();
      });

      // Verify an error toast is shown about user data loading
      expect(await screen.findByText('User information is still loading. Please wait a moment and try again.')).toBeInTheDocument();
    });

  });

  describe('Single Item Actions', () => {
    const mockFolders = [{ id: 'folder1', name: 'Folder One', type: 'folder' }];
    const mockDocuments = [{ id: 'doc1', name: 'Document One', type: 'document' }];

    beforeEach(() => {
        api.getRootFolderContents.mockResolvedValue({
            data: {
                current_folder: null,
                sub_folders: mockFolders,
                documents: mockDocuments,
            },
        });
        api.renameFolder.mockResolvedValue({});
        api.deleteDocument.mockResolvedValue({});
    });

    it('should rename a folder via the item menu and refresh', async () => {
        const user = userEvent.setup();
        renderComponent();
        
        const folderRow = await screen.findByText('Folder One').then(el => el.closest('[data-testid^="draggable-item-"]'));
        const menuTrigger = within(folderRow).getByRole('button', { name: /actions for/i });
        await user.click(menuTrigger);

        const renameMenuItem = await screen.findByRole('menuitem', { name: /rename/i });
        await user.click(renameMenuItem);

        const dialog = await screen.findByRole('dialog', { name: /rename/i });
        const input = within(dialog).getByLabelText('Name');
        await user.clear(input);
        await user.type(input, 'Renamed Folder');
        await user.click(within(dialog).getByRole('button', { name: /save|rename/i }));

        await waitFor(() => {
            expect(api.renameFolder).toHaveBeenCalledWith('folder1', 'Renamed Folder');
        });

        await waitFor(() => {
            expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
        });
    });

    it('should delete a document via the item menu and refresh', async () => {
        const user = userEvent.setup();
        renderComponent();
        
        const docRow = await screen.findByText('Document One').then(el => el.closest('[data-testid^="draggable-item-"]'));
        const menuTrigger = within(docRow).getByRole('button', { name: /actions for/i });
        await user.click(menuTrigger);

        const deleteMenuItem = await screen.findByRole('menuitem', { name: /delete/i });
        await user.click(deleteMenuItem);

        const dialog = await screen.findByRole('dialog', { name: /move "Document One" to trash\?/i });
        await user.click(within(dialog).getByRole('button', { name: 'Move to Trash' }));

        await waitFor(() => {
            expect(api.deleteDocument).toHaveBeenCalledWith('doc1');
        });

        await waitFor(() => {
            expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
        });
    });
  });

  describe('Selection and Bulk Actions', () => {
    const mockFolders = [
        { id: 'folder1', name: 'Folder One' },
        { id: 'folder2', name: 'Folder Two' },
    ];
    const mockDocuments = [
        { id: 'doc1', name: 'Document One' },
        { id: 'doc2', name: 'Document Two' },
    ];

    beforeEach(() => {
        api.getRootFolderContents.mockResolvedValue({
            data: {
                current_folder: null,
                sub_folders: mockFolders,
                documents: mockDocuments,
            },
        });
        api.deleteMultipleDocuments.mockResolvedValue([]);
        api.deleteMultipleFolders.mockResolvedValue([]);
    });

    it('should show selection bar on item select and hide on clear', async () => {
        const user = userEvent.setup();
        renderComponent();
        
        expect(await screen.findByText('Folder One')).toBeInTheDocument();
        expect(await screen.findByText('Document One')).toBeInTheDocument();

        expect(screen.queryByText(/selected/)).not.toBeInTheDocument();

        await user.click(screen.getByText('Folder One').closest('[data-testid^="draggable-item-"]'));

        const actionBar = await screen.findByRole('button', { name: 'Clear Selection' }).then(btn => btn.closest('div'));
        expect(actionBar).toHaveTextContent(/1 selected/i);

        await user.keyboard('{Meta>}');
        await user.click(screen.getByText('Document One').closest('[data-testid^="draggable-item-"]'));
        await user.keyboard('{/Meta}');
        expect(actionBar).toHaveTextContent(/2 selected/i);      
    });

    it('should highlight selected items', async () => {
        const user = userEvent.setup();
        renderComponent();

        const folderCard = await screen.findByText('Folder One');
        const itemRow = folderCard.closest('[data-testid^="draggable-item-"]');
        
        expect(itemRow).not.toHaveClass('bg-blue-100');

        await user.click(itemRow);
        
        expect(itemRow).toHaveClass('bg-blue-100');
    });

    it('should select a range of items with shift-click', async () => {
        const user = userEvent.setup();
        renderComponent();

        await screen.findByText('Folder One');

        const folderOneRow = screen.getByText('Folder One').closest('[data-testid^="draggable-item-"]');
        const documentOneRow = screen.getByText('Document One').closest('[data-testid^="draggable-item-"]');

        await user.click(folderOneRow);

        await user.keyboard('{Shift>}');
        await user.click(documentOneRow);
        await user.keyboard('{/Shift}');

        // This selects Folder One, Folder Two, and Document One (2 folders, 1 document)
        const actionBar = screen.getByRole('button', { name: 'Clear Selection' }).closest('div');
        expect(actionBar).toHaveTextContent(/3 selected/i);

        expect(folderOneRow).toHaveClass('bg-blue-100');
    });

    it('should handle bulk delete action', async () => {
        const user = userEvent.setup();
        renderComponent();
        await screen.findByText('Folder One');

        await user.click(screen.getByText('Folder Two').closest('[data-testid^="draggable-item-"]'));
        await user.keyboard('{Meta>}');
        await user.click(screen.getByText('Document Two').closest('[data-testid^="draggable-item-"]'));
        await user.keyboard('{/Meta}');

        const bulkDeleteButton = screen.getByRole('button', { name: /delete/i });
        await user.click(bulkDeleteButton);

        expect(await screen.findByText('Delete Selected Items?')).toBeInTheDocument();
        
        const confirmButton = screen.getByRole('button', { name: 'Delete' });
        await user.click(confirmButton);

        await waitFor(() => {
            expect(api.deleteMultipleFolders).toHaveBeenCalledWith(['folder2']);
            expect(api.deleteMultipleDocuments).toHaveBeenCalledWith(['doc2']);
        });

        await waitFor(() => {
            // 1. fetch and display the initial list
            // 2. refresh the data after deletion
            expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
        });
    });
  });

  describe('Move Items', () => {
    const mockFolders = [
        { id: 'folder1', name: 'Folder One' }, // To be moved
        { id: 'folder2', name: 'Folder Two' }, // Destination
    ];
    const mockDocuments = [
        { id: 'doc1', name: 'Document One' }, // To be moved
    ];

    beforeEach(() => {
        // Mock data for the main DocumentsPage list
        api.getRootFolderContents.mockResolvedValue({
            data: {
                current_folder: null,
                sub_folders: mockFolders,
                documents: mockDocuments,
            },
        });
        // Mock data for the MoveItemsDialog's initial fetch (root)
        // We need to do this because the dialog re-fetches folder content
        api.getFolderContents.mockResolvedValue({
            data: {
                current_folder: null,
                sub_folders: mockFolders,
            },
        });
        api.moveItems.mockResolvedValue({ status: 200, data: {} });
    });

    it('should open move dialog, allow moving items, and refresh list on success', async () => {
        const user = userEvent.setup();
        renderComponent();
        
        await screen.findByText('Folder One');

        // Select 'Folder One' and 'Document One' to move
        await user.click(screen.getByText('Folder One').closest('[data-testid^="draggable-item-"]'));
        await user.keyboard('{Meta>}');
        await user.click(screen.getByText('Document One').closest('[data-testid^="draggable-item-"]'));
        await user.keyboard('{/Meta}');

        // Click the "Move" button in the action bar
        const moveButton = screen.getByRole('button', { name: /move/i });
        await user.click(moveButton);

        // Verify the dialog opens
        const dialogTitle = await screen.findByRole('heading', { name: /move items/i });
        const dialog = dialogTitle.closest('div[role="dialog"]');

        // In the dialog, the folder being moved ('Folder One') should be disabled
        const folderOneInDialog = await within(dialog).findByText('Folder One');
        expect(folderOneInDialog.closest('button')).toBeDisabled();

        // The destination folder ('Folder Two') should be enabled
        const folderTwoInDialog = within(dialog).getByText('Folder Two');
        expect(folderTwoInDialog.closest('button')).not.toBeDisabled();

        // Simulate navigating into 'Folder Two'
        api.getFolderContents.mockResolvedValue({
            data: {
                current_folder: { id: 'folder2', name: 'Folder Two', ancestors: [] },
                sub_folders: [], // No subfolders inside destination
            },
        });
        await user.click(folderTwoInDialog);

        // Wait for breadcrumb to show we are inside "Folder Two"
        await within(dialog).findByText('Folder Two', { selector: 'span.font-semibold' });

        // Confirm the move
        const moveHereButton = within(dialog).getByRole('button', { name: /^move$/i });
        await user.click(moveHereButton);

        // Verify the API was called correctly
        await waitFor(() => {
            expect(api.moveItems).toHaveBeenCalledWith({
                documentIds: ['doc1'],
                folderIds: ['folder1'],
                destinationFolderId: 'folder2',
            });
        });

        // Verify the dialog is closed and the main list is refreshed
        expect(screen.queryByRole('heading', { name: /move items/i })).not.toBeInTheDocument();
        await waitFor(() => {
            // Initial call + dialog open call + refresh call after move
            expect(api.getRootFolderContents).toHaveBeenCalledTimes(3);
        });
    });
  });

  // describe('Drag and Drop Scenarios', () => {
  //   // Helper to create a file with a mocked path property, mimicking react-dropzone
  //   const createDroppedFile = (path, name) => {
  //     const file = new File(['content'], name, { type: 'text/plain' });
  //     // react-dropzone adds a `path` property.
  //     Object.defineProperty(file, 'path', {
  //       value: path,
  //     });
  //     return file;
  //   };

  //   // Mock what a drop event's dataTransfer object looks like for react-dropzone
  //   const createDropEvent = (files) => {
  //     return {
  //       dataTransfer: {
  //         files: files,
  //       },
  //     };
  //   };

  //   it('should handle a single dropped file', async () => {
  //     api.getRootFolderContents.mockResolvedValue({
  //       data: { current_folder: null, sub_folders: [], documents: [] },
  //     });
  //     renderComponent();
  //     await waitFor(() => {
  //       expect(screen.getByText('No documents yet')).toBeInTheDocument();
  //     });

  //     const droppedFile = createDroppedFile('dropped-file.txt', 'dropped-file.txt');
  //     api.uploadDocument.mockResolvedValue({ status: 202 });

  //     const dropzone = screen.getByText('No documents yet').closest('.space-y-4.relative');
  //     // react-dropzone processes the event and provides `acceptedFiles` to onDrop
  //     // We simulate this by mocking the event that react-dropzone processes
  //     fireEvent.drop(dropzone, createDropEvent([droppedFile]));

  //     await waitFor(() => {
  //       expect(api.createFolderFromPath).not.toHaveBeenCalled();
  //       expect(api.uploadDocument).toHaveBeenCalledTimes(1);
  //     });

  //     const uploadedFile = api.uploadDocument.mock.calls[0][0];
  //     const uploadedPath = api.uploadDocument.mock.calls[0][1];
  //     expect(uploadedFile.name).toBe('dropped-file.txt');
  //     // For root files, the path is just the filename. The backend handles this.
  //     expect(uploadedPath).toBe('dropped-file.txt');

  //     await waitFor(() => {
  //       expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
  //     });
  //   });

  //   it('should correctly normalize and create unique folder paths from dropped items', async () => {
  //     api.getRootFolderContents.mockResolvedValue({
  //       data: { current_folder: null, sub_folders: [], documents: [] },
  //     });
  //     renderComponent();
  //     await waitFor(() => {
  //       expect(screen.getByText('No documents yet')).toBeInTheDocument();
  //     });

  //     const file1 = createDroppedFile('/folder1/file1.txt', 'file1.txt'); // Leading slash
  //     const file2 = createDroppedFile('folder2/sub/file2.txt', 'file2.txt');
  //     const file3 = createDroppedFile('folder1/file3.txt', 'file3.txt'); // Duplicate path

  //     api.createFolderFromPath.mockResolvedValue({ status: 201 });
  //     api.uploadDocument.mockResolvedValue({ status: 202 });

  //     const dropzone = screen.getByText('No documents yet').closest('.space-y-4.relative');
  //     fireEvent.drop(dropzone, createDropEvent([file1, file2, file3]));

  //     // Check folder creation calls (normalized)
  //     await waitFor(() => {
  //       expect(api.createFolderFromPath).toHaveBeenCalledTimes(2);
  //     });
  //     expect(api.createFolderFromPath).toHaveBeenCalledWith('folder1');
  //     expect(api.createFolderFromPath).toHaveBeenCalledWith('folder2/sub');

  //     // Check file upload calls (original paths)
  //     await waitFor(() => {
  //       expect(api.uploadDocument).toHaveBeenCalledTimes(3);
  //     });
  //     expect(api.uploadDocument).toHaveBeenCalledWith(file1, '/folder1/file1.txt');
  //     expect(api.uploadDocument).toHaveBeenCalledWith(file2, 'folder2/sub/file2.txt');
  //     expect(api.uploadDocument).toHaveBeenCalledWith(file3, 'folder1/file3.txt');


  //     // Check data refetch
  //     await waitFor(() => {
  //       expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
  //     });
  //   });
  // });

  describe('Star/Unstar Action', () => {
    const mockFolder = { id: 'folder1', name: 'My Folder', is_starred: false };
    const mockDocument = { id: 'doc1', name: 'My Document', is_starred: false };

    beforeEach(() => {
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [mockFolder],
          documents: [mockDocument],
        },
      });
      api.updateFolder.mockResolvedValue({ data: {} });
      api.updateDocument.mockResolvedValue({ data: {} });
    });

    it('optimistically stars a folder and calls the API', async () => {
      const user = userEvent.setup();
      renderComponent();

      const folderCard = await screen.findByText('My Folder');
      const card = folderCard.closest('[data-testid^="draggable-item-"]');
      const starButton = within(card).getByRole('button', { name: 'Star My Folder' });
      
      await user.click(starButton);

      await waitFor(() => {
        expect(within(card).getByRole('button', { name: 'Unstar My Folder' })).toBeInTheDocument();
      });

      expect(api.updateFolder).toHaveBeenCalledWith('folder1', { is_starred: true });
    });

    it('optimistically unstars a document and calls the API', async () => {
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [],
          documents: [{ id: 'doc1', name: 'My Document', is_starred: true }],
        },
      });
      const user = userEvent.setup();
      renderComponent();

      const docCard = await screen.findByText('My Document');
      const card = docCard.closest('[data-testid^="draggable-item-"]');
      const unstarButton = within(card).getByRole('button', { name: 'Unstar My Document' });

      await user.click(unstarButton);

      await waitFor(() => {
        expect(within(card).getByRole('button', { name: 'Star My Document' })).toBeInTheDocument();
      });

      expect(api.updateDocument).toHaveBeenCalledWith('doc1', { is_starred: false });
    });

    it('reverts the UI and shows a toast if the API call fails', async () => {
      api.updateDocument.mockRejectedValue(new Error('API Error'));
      const user = userEvent.setup();
      renderComponent();

      const docCard = await screen.findByText('My Document');
      const card = docCard.closest('[data-testid^="draggable-item-"]');
      const starButton = within(card).getByRole('button', { name: 'Star My Document' });

      await user.click(starButton);

      // The API call is made, and since it rejects synchronously, the UI may not have time
      // to render the intermediate optimistic state before reverting.
      // We verify the API call was made and then check the final reverted state.
      expect(api.updateDocument).toHaveBeenCalledWith('doc1', { is_starred: true });

      // Revert on failure
      await waitFor(() => {
        expect(within(card).getByRole('button', { name: 'Star My Document' })).toBeInTheDocument();
      });

      await waitFor(() => {
        expect(screen.getByText(/Failed to update star for "My Document"./)).toBeInTheDocument();
      });
    });
  });

  describe('Starred Filter', () => {
    const mockFolders = [
      { id: 'folder1', name: 'Starred Folder', is_starred: true },
      { id: 'folder2', name: 'Normal Folder', is_starred: false },
    ];
    const mockDocuments = [
      { id: 'doc1', name: 'Starred Document', is_starred: true },
      { id: 'doc2', name: 'Normal Document', is_starred: false },
    ];

    beforeEach(() => {
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: mockFolders,
          documents: mockDocuments,
        },
      });
    });

    it('should show all items by default', async () => {
      renderComponent();
      await waitFor(() => {
        expect(screen.getByText('Starred Folder')).toBeInTheDocument();
        expect(screen.getByText('Normal Folder')).toBeInTheDocument();
        expect(screen.getByText('Starred Document')).toBeInTheDocument();
        expect(screen.getByText('Normal Document')).toBeInTheDocument();
      });
    });

    it('should filter to show only starred items when "Starred" button is clicked', async () => {
      const user = userEvent.setup();
      renderComponent();
      
      await waitFor(() => {
        expect(screen.getByText('Starred Folder')).toBeInTheDocument();
      });

      const starredButton = screen.getByRole('button', { name: 'Starred', exact: true });
      await user.click(starredButton);

      await waitFor(() => {
        expect(screen.getByText('Starred Folder')).toBeInTheDocument();
        expect(screen.getByText('Starred Document')).toBeInTheDocument();
        expect(screen.queryByText('Normal Folder')).not.toBeInTheDocument();
        expect(screen.queryByText('Normal Document')).not.toBeInTheDocument();
      });
    });

    it('should toggle back to show all items when "Starred" button is clicked again', async () => {
      const user = userEvent.setup();
      renderComponent();
      
      await waitFor(() => {
        expect(screen.getByText('Starred Folder')).toBeInTheDocument();
      });

      const starredButton = screen.getByRole('button', { name: 'Starred', exact: true });

      // Click once to filter
      await user.click(starredButton);
      await waitFor(() => {
        expect(screen.queryByText('Normal Folder')).not.toBeInTheDocument();
      });

      // Click again to un-filter
      await user.click(starredButton);
      await waitFor(() => {
        expect(screen.getByText('Starred Folder')).toBeInTheDocument();
        expect(screen.getByText('Normal Folder')).toBeInTheDocument();
        expect(screen.getByText('Starred Document')).toBeInTheDocument();
        expect(screen.getByText('Normal Document')).toBeInTheDocument();
      });
    });
  });

  describe('Sorting', () => {
    it('should sort folders by "last modified" date', async () => {
      const user = userEvent.setup();
      const mockFolders = [
        { id: 'f1', name: 'Old Folder', updated_at: '2023-01-01T12:00:00Z', type: 'folder' },
        { id: 'f2', name: 'New Folder', updated_at: '2023-01-02T12:00:00Z', type: 'folder' },
      ];
      api.getRootFolderContents.mockResolvedValue({
        data: { current_folder: null, sub_folders: mockFolders, documents: [] },
      });
      renderComponent();

      await screen.findByText('Old Folder');

      // Open sort menu and select "Last modified"
      await user.click(screen.getByRole('button', { name: /Last Modified/i }));

      // Default sort is ascending, so "Old Folder" should be first.
      let listItems = screen.getAllByText(/Folder/);
      expect(listItems[0]).toHaveTextContent('Old Folder');
      expect(listItems[1]).toHaveTextContent('New Folder');

      // Click again to sort descending
      await user.click(screen.getByRole('button', { name: /Last Modified/i }));

      // Now "New Folder" should be first
      listItems = screen.getAllByText(/Folder/);
      expect(listItems[0]).toHaveTextContent('New Folder');
      expect(listItems[1]).toHaveTextContent('Old Folder');
    });

    it('should sort documents by file size', async () => {
      const user = userEvent.setup();
      const mockDocuments = [
        { id: 'd1', name: 'Small Doc', file_size: 100, updated_at: '2023-01-01T12:00:00Z' },
        { id: 'd2', name: 'Large Doc', file_size: 1000, updated_at: '2023-01-02T12:00:00Z' },
      ];
      api.getRootFolderContents.mockResolvedValue({
        data: { current_folder: null, sub_folders: [], documents: mockDocuments },
      });
      renderComponent();

      await screen.findByText('Small Doc');

      // Open sort menu and select "Size"
      await user.click(screen.getByRole('button', { name: /Size/i }));

      // Default sort is ascending, so "Small Doc" should be first.
      let listItems = screen.getAllByText(/Doc/);
      expect(listItems[0]).toHaveTextContent('Small Doc');
      expect(listItems[1]).toHaveTextContent('Large Doc');

      // Click again to sort descending
      await user.click(screen.getByRole('button', { name: /Size/i }));

      // Now "Large Doc" should be first
      listItems = screen.getAllByText(/Doc/);
      expect(listItems[0]).toHaveTextContent('Large Doc');
      expect(listItems[1]).toHaveTextContent('Small Doc');
    });
  });

  describe('Document Search', () => {
    it('searches documents with debounced input and renders matching results', async () => {
      const user = userEvent.setup();
      const mockInitialDocs = [
        { id: 'd1', name: 'Document A', updated_at: '2023-01-01T12:00:00Z' },
      ];
      const mockSearchResults = [
        {
          id: 'd2',
          name: 'Financial Report',
          updated_at: '2023-01-02T12:00:00Z',
          folder: {
            id: 'f_sub',
            name: 'Q4 Audits',
            ancestors: [{ id: 'f_root_child', name: 'Finance' }],
          },
        },
      ];

      api.getRootFolderContents.mockResolvedValue({
        data: { current_folder: null, sub_folders: [], documents: mockInitialDocs },
      });
      api.getDocuments.mockResolvedValue({
        data: mockSearchResults,
      });
      api.searchFolders.mockResolvedValue({
        data: [
          {
            id: 'f_match',
            name: 'Financial Models',
            updated_at: '2023-01-02T12:00:00Z',
            ancestors: [{ id: 'f_root_child', name: 'Finance' }],
          },
        ],
      });

      renderComponent();
      await screen.findByText('Document A');

      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'Financial');

      await waitFor(() => {
        expect(api.getDocuments).toHaveBeenCalledWith({ search: 'Financial' });
        expect(api.searchFolders).toHaveBeenCalledWith({ search: 'Financial' });
      });

      expect(await screen.findByText('Financial Report')).toBeInTheDocument();
      expect(screen.getByText('Financial Models')).toBeInTheDocument();
      expect(screen.getByText('Finance / Q4 Audits')).toBeInTheDocument();
      expect(screen.getByText('Finance')).toBeInTheDocument();
      expect(screen.queryByText('Document A')).not.toBeInTheDocument();
    });

    it('displays empty search state when query yields 0 results', async () => {
      const user = userEvent.setup();
      api.getRootFolderContents.mockResolvedValue({
        data: { current_folder: null, sub_folders: [], documents: [] },
      });
      api.getDocuments.mockResolvedValue({
        data: [],
      });

      renderComponent();
      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'nonexistent_file');

      await waitFor(() => {
        expect(api.getDocuments).toHaveBeenCalledWith({ search: 'nonexistent_file' });
      });

      expect(await screen.findByText(/no documents found matching "nonexistent_file"/i)).toBeInTheDocument();
    });

    it('clearing search query restores folder view', async () => {
      const user = userEvent.setup();
      const mockInitialDocs = [
        { id: 'd1', name: 'Original Document', updated_at: '2023-01-01T12:00:00Z' },
      ];
      api.getRootFolderContents.mockResolvedValue({
        data: { current_folder: null, sub_folders: [], documents: mockInitialDocs },
      });
      api.getDocuments.mockResolvedValue({
        data: [{ id: 'd2', name: 'Found Document', updated_at: '2023-01-02T12:00:00Z' }],
      });

      renderComponent();
      await screen.findByText('Original Document');

      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'Found');
      expect(await screen.findByText('Found Document')).toBeInTheDocument();

      const clearButton = screen.getByRole('button', { name: /clear search/i });
      await user.click(clearButton);

      await waitFor(() => {
        expect(screen.getByPlaceholderText(/search by name or description/i)).toHaveValue('');
      });
      expect(await screen.findByText('Original Document')).toBeInTheDocument();
    });

    it('preserves currentFolder during subfolder search and avoids stale search on folder navigation', async () => {
      const user = userEvent.setup();
      const subfolder = {
        id: 'folder_123',
        name: 'Legal Docs',
        ancestors: [{ id: 'root_child', name: 'Operations' }],
      };
      api.getFolderContents.mockImplementation(async (id) => {
        if (id === 'folder_123') {
          return {
            data: {
              current_folder: subfolder,
              sub_folders: [],
              documents: [{ id: 'd_sub', name: 'Subfolder File.pdf', updated_at: '2023-01-01T12:00:00Z' }],
            },
          };
        }
        return {
          data: {
            current_folder: { id: 'f_clicked', name: 'Matched Subfolder', ancestors: [subfolder] },
            sub_folders: [],
            documents: [{ id: 'd_inner', name: 'Inner File.pdf', updated_at: '2023-01-02T12:00:00Z' }],
          },
        };
      });
      api.getDocuments.mockResolvedValue({ data: [] });
      api.searchFolders.mockResolvedValue({
        data: [
          {
            id: 'f_clicked',
            name: 'Matched Subfolder',
            updated_at: '2023-01-02T12:00:00Z',
            ancestors: [subfolder],
          },
        ],
      });
      api.uploadDocument.mockResolvedValue({ status: 202 });

      renderComponent('/documents/folders/folder_123');
      await screen.findByText('Subfolder File.pdf');

      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'Matched');

      expect(await screen.findByText('Matched Subfolder')).toBeInTheDocument();

      // Uploading while search is active inside a subfolder should still use currentFolder's path
      const fileInput = document.querySelector('input[type="file"]:not([webkitdirectory])');
      const testFile = new File(['hello'], 'new_contract.pdf', { type: 'application/pdf' });
      fireEvent.change(fileInput, { target: { files: [testFile] } });

      await waitFor(() => {
        expect(api.uploadDocument).toHaveBeenCalledWith(
          testFile,
          'Operations/Legal Docs/new_contract.pdf',
          expect.any(Function)
        );
      });

      // Clicking a matched folder in search results should navigate without firing a redundant search in the new folder
      api.getDocuments.mockClear();
      api.searchFolders.mockClear();
      await user.click(screen.getByText('Matched Subfolder'));

      expect(await screen.findByText('Inner File.pdf')).toBeInTheDocument();
      expect(api.getDocuments).not.toHaveBeenCalled();
      expect(api.searchFolders).not.toHaveBeenCalled();
    });

    it('debounces search input by 300ms without firing intermediate requests', async () => {
      vi.useFakeTimers();
      try {
        api.getRootFolderContents.mockResolvedValue({
          data: { current_folder: null, sub_folders: [], documents: [] },
        });
        api.getDocuments.mockResolvedValue({ data: [] });
        api.searchFolders.mockResolvedValue({ data: [] });

        renderComponent();
        await act(async () => {
          await vi.advanceTimersByTimeAsync(0);
        });

        const searchInput = screen.getByPlaceholderText(/search by name or description/i);
        fireEvent.change(searchInput, { target: { value: 'Bud' } });
        await act(async () => {
          await vi.advanceTimersByTimeAsync(150);
        });
        expect(api.getDocuments).not.toHaveBeenCalled();

        fireEvent.change(searchInput, { target: { value: 'Budget' } });
        await act(async () => {
          await vi.advanceTimersByTimeAsync(250);
        });
        expect(api.getDocuments).not.toHaveBeenCalled();

        await act(async () => {
          await vi.advanceTimersByTimeAsync(60);
        });
        expect(api.getDocuments).toHaveBeenCalledTimes(1);
        expect(api.getDocuments).toHaveBeenCalledWith({ search: 'Budget' });
      } finally {
        vi.useRealTimers();
      }
    });

    it('upload completion during active search refreshes search results instead of folder listing', async () => {
      const user = userEvent.setup();
      let resolveUpload;
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [],
          documents: [{ id: 'd1', name: 'Root Initial.pdf', updated_at: '2023-01-01T12:00:00Z' }],
        },
      });
      api.getDocuments.mockResolvedValue({
        data: [{ id: 'd2', name: 'Budget Search Result.pdf', updated_at: '2023-01-02T12:00:00Z' }],
      });
      api.searchFolders.mockResolvedValue({ data: [] });
      api.uploadDocument.mockImplementation(
        () => new Promise((resolve) => { resolveUpload = resolve; })
      );

      renderComponent();
      expect(await screen.findByText('Root Initial.pdf')).toBeInTheDocument();

      // Start upload while NOT searching
      const fileInput = document.querySelector('input[type="file"]:not([webkitdirectory])');
      const testFile = new File(['hello'], 'new_upload.pdf', { type: 'application/pdf' });
      fireEvent.change(fileInput, { target: { files: [testFile] } });

      // While upload is in flight, type a search query
      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'Budget');
      expect(await screen.findByText('Budget Search Result.pdf')).toBeInTheDocument();

      api.getRootFolderContents.mockClear();
      api.getDocuments.mockClear();

      // Now finish the upload: refresh must re-run search, not getRootFolderContents
      resolveUpload({ status: 202 });
      await waitFor(() => {
        expect(api.getDocuments).toHaveBeenCalledWith({ search: 'Budget' });
      });
      expect(api.getRootFolderContents).not.toHaveBeenCalled();
      expect(screen.getByText('Budget Search Result.pdf')).toBeInTheDocument();
    });

    it('restores search query and results when returning via ?search= URL param', async () => {
      api.getDocuments.mockResolvedValue({
        data: [{ id: 'd_back', name: 'Restored Budget.pdf', updated_at: '2023-01-02T12:00:00Z' }],
      });
      api.searchFolders.mockResolvedValue({ data: [] });

      renderComponent('/documents?search=Budget');

      expect(screen.getByPlaceholderText(/search by name or description/i)).toHaveValue('Budget');
      expect(await screen.findByText('Restored Budget.pdf')).toBeInTheDocument();
      expect(api.getDocuments).toHaveBeenCalledWith({ search: 'Budget' });
      expect(api.searchFolders).toHaveBeenCalledWith({ search: 'Budget' });
    });

    it('opens SyncFolderToDataroomsDialog from synced folder menu and refreshes on sync', async () => {
      const user = userEvent.setup();
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [
            {
              id: 'f_sync',
              name: 'Deal Room Docs',
              updated_at: '2026-11-24T10:00:00Z',
              synced_datarooms: [
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: '2026-11-24T10:00:00Z',
                },
              ],
            },
          ],
          documents: [],
        },
      });
      api.syncFolderToDatarooms.mockResolvedValue({
        data: { synced_count: 1, failed_count: 0, results: [] },
      });

      renderComponent();

      const folderRow = await screen.findByText('Deal Room Docs').then(el => el.closest('[data-testid^="draggable-item-"]'));
      await user.click(within(folderRow).getByRole('button', { name: /actions for/i }));

      const syncItem = await screen.findByRole('menuitem', { name: /sync to datarooms/i });
      await user.click(syncItem);

      const dialog = await screen.findByRole('dialog');
      expect(within(dialog).getByText('Series A Room')).toBeInTheDocument();
      await user.click(within(dialog).getByRole('button', { name: 'Sync Now' }));

      await waitFor(() => {
        expect(api.syncFolderToDatarooms).toHaveBeenCalledWith('f_sync', {
          dataroom_folder_ids: ['df_1'],
        });
      });
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });
    });

    it('preserves inline partial-failure alert across list refresh in SyncFolderToDataroomsDialog', async () => {
      const user = userEvent.setup();
      let resolveRefresh;
      const refreshPromise = new Promise((resolve) => {
        resolveRefresh = resolve;
      });

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: {
            current_folder: null,
            sub_folders: [
              {
                id: 'f_sync',
                name: 'Deal Room Docs',
                updated_at: '2026-11-24T10:00:00Z',
                synced_datarooms: [
                  {
                    dataroom_id: 'dr_1',
                    dataroom_name: 'Series A Room',
                    dataroom_folder_id: 'df_1',
                    dataroom_folder_path: '/Deal Room Docs',
                    last_synced_at: null,
                  },
                  {
                    dataroom_id: 'dr_2',
                    dataroom_name: 'Series B Room',
                    dataroom_folder_id: 'df_2',
                    dataroom_folder_path: '/Deal Room Docs',
                    last_synced_at: null,
                  },
                ],
              },
            ],
            documents: [],
          },
        })
        .mockReturnValueOnce(refreshPromise);

      api.syncFolderToDatarooms.mockResolvedValue({
        data: {
          synced_count: 1,
          failed_count: 1,
          results: [
            { dataroom_name: 'Series A Room', dataroom_folder_id: 'df_1', status: 'ok' },
            {
              dataroom_name: 'Series B Room',
              dataroom_folder_id: 'df_2',
              status: 'error',
              detail: 'Dataroom storage quota exceeded.',
            },
          ],
        },
      });

      renderComponent();

      const folderRow = await screen.findByText('Deal Room Docs').then((el) => el.closest('[data-testid^="draggable-item-"]'));
      await user.click(within(folderRow).getByRole('button', { name: /actions for/i }));
      await user.click(await screen.findByRole('menuitem', { name: /sync to datarooms/i }));

      const dialog = await screen.findByRole('dialog');
      await user.click(within(dialog).getByRole('button', { name: 'Sync Now' }));

      // Mid-flight while refresh fetchData() has cleared folders state: dialog & alert stay visible
      const alertBeforeResolve = await within(dialog).findByRole('alert');
      expect(alertBeforeResolve).toHaveTextContent('Series B Room');
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);

      // Resolve refresh with updated last_synced_at: alert remains intact and timestamps update in place
      resolveRefresh({
        data: {
          current_folder: null,
          sub_folders: [
            {
              id: 'f_sync',
              name: 'Deal Room Docs',
              updated_at: '2026-11-24T10:00:00Z',
              synced_datarooms: [
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: new Date().toISOString(),
                },
                {
                  dataroom_id: 'dr_2',
                  dataroom_name: 'Series B Room',
                  dataroom_folder_id: 'df_2',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: null,
                },
              ],
            },
          ],
          documents: [],
        },
      });

      await waitFor(() => {
        expect(within(dialog).getAllByText('Never synced')).toHaveLength(1);
      });
      expect(within(dialog).getByRole('alert')).toHaveTextContent('Series B Room');
    });

    it('renders synced banner on synced folder, opens dialog, and refreshes currentFolder on partial failure', async () => {
      const user = userEvent.setup();
      api.getFolderContents
        .mockResolvedValueOnce({
          data: {
            current_folder: {
              id: 'f_sync',
              name: 'Deal Room Docs',
              ancestors: [],
              synced_datarooms: [
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: null,
                },
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1b',
                  dataroom_folder_path: '/Alt/Deal Room Docs',
                  last_synced_at: null,
                },
                {
                  dataroom_id: 'dr_2',
                  dataroom_name: 'Series B Room',
                  dataroom_folder_id: 'df_2',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: null,
                },
              ],
              synced_ancestor: null,
            },
            sub_folders: [],
            documents: [],
          },
        })
        .mockResolvedValueOnce({
          data: {
            current_folder: {
              id: 'f_sync',
              name: 'Deal Room Docs',
              ancestors: [],
              synced_datarooms: [
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: new Date().toISOString(),
                },
                {
                  dataroom_id: 'dr_1',
                  dataroom_name: 'Series A Room',
                  dataroom_folder_id: 'df_1b',
                  dataroom_folder_path: '/Alt/Deal Room Docs',
                  last_synced_at: new Date().toISOString(),
                },
                {
                  dataroom_id: 'dr_2',
                  dataroom_name: 'Series B Room',
                  dataroom_folder_id: 'df_2',
                  dataroom_folder_path: '/Deal Room Docs',
                  last_synced_at: null,
                },
              ],
              synced_ancestor: null,
            },
            sub_folders: [],
            documents: [],
          },
        });

      api.syncFolderToDatarooms.mockResolvedValue({
        data: {
          synced_count: 2,
          failed_count: 1,
          results: [
            { dataroom_name: 'Series A Room', dataroom_folder_id: 'df_1', status: 'synced' },
            { dataroom_name: 'Series A Room', dataroom_folder_id: 'df_1b', status: 'synced' },
            {
              dataroom_name: 'Series B Room',
              dataroom_folder_id: 'df_2',
              status: 'error',
              detail: 'Syncing this folder would exceed the Dataroom storage limit of 25 MB.',
            },
          ],
        },
      });

      renderComponent('/documents/folders/f_sync');

      const banner = await screen.findByRole('status');
      expect(banner).toHaveTextContent(
        'Synced with 2 datarooms. New or updated files stay local until you click Sync.'
      );

      await user.click(within(banner).getByRole('button', { name: 'Sync Now' }));

      const dialog = await screen.findByRole('dialog');
      expect(within(dialog).getAllByText('Never synced')).toHaveLength(3);
      await user.click(within(dialog).getByRole('button', { name: 'Sync Now' }));

      await waitFor(() => {
        expect(within(dialog).getByRole('alert')).toHaveTextContent('Series B Room');
      });
      await waitFor(() => {
        expect(within(dialog).getAllByText('Never synced')).toHaveLength(1);
      });
    });

    it('does not render synced awareness banner at root or inside unrelated folders', async () => {
      renderComponent('/documents');
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalled();
      });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();

      api.getFolderContents.mockResolvedValueOnce({
        data: {
          current_folder: {
            id: 'f_plain',
            name: 'Plain Folder',
            ancestors: [],
            synced_datarooms: [],
          },
          sub_folders: [],
          documents: [],
        },
      });
      renderComponent('/documents/folders/f_plain');
      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledWith('f_plain');
      });
      expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });

    it('adds folders and documents from SelectionActionBar and clears selection only on bulk success', async () => {
      const user = userEvent.setup();
      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [
            { id: 'f_add', name: 'Financials', updated_at: '2026-11-24T10:00:00Z', synced_datarooms: [] },
          ],
          documents: [
            { id: 'doc_add', name: 'Deck.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
          ],
        },
      });
      api.getDatarooms.mockResolvedValue({
        data: [
          { id: 'dr_1', name: 'Investor Room' },
          { id: 'dr_2', name: 'Advisor Room' },
        ],
      });
      api.addContentToDataroom.mockResolvedValue({ data: { detail: 'Content added successfully.' } });

      renderComponent('/documents');

      const folderRow = (await screen.findByText('Financials')).closest('[data-testid^="draggable-item-"]');
      const docRow = screen.getByText('Deck.pdf').closest('[data-testid^="draggable-item-"]');

      await user.click(folderRow);
      await user.keyboard('{Meta>}');
      await user.click(docRow);
      await user.keyboard('{/Meta}');

      const addButton = await screen.findByRole('button', { name: 'Add to Datarooms' });
      await user.click(addButton);

      const dialog = await screen.findByRole('dialog');
      expect(within(dialog).getByText('Add 2 items to Datarooms')).toBeInTheDocument();
      expect(
        within(dialog).getByText('Sync applies to selected folders only. Selected documents stay live-linked.')
      ).toBeInTheDocument();

      await user.click(await within(dialog).findByRole('checkbox', { name: /Investor Room/ }));
      await user.click(within(dialog).getByRole('checkbox', { name: 'Keep selected folders synced with Documents' }));
      await user.click(within(dialog).getByRole('button', { name: 'Add to Datarooms' }));

      await waitFor(() => {
        expect(api.addContentToDataroom).toHaveBeenCalledWith(
          'dr_1',
          { folder_ids: ['f_add'], document_ids: ['doc_add'], sync_folders: true },
          { skipErrorToast: true }
        );
      });

      // Bulk success clears selection (SelectionActionBar disappears) and refreshes list without closing error
      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });
      await waitFor(() => {
        expect(screen.queryByText('2 selected')).not.toBeInTheDocument();
      });
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
    });

    it('preserves bulk selection when adding via row menu and preserves dialog state across partial-failure refresh', async () => {
      const user = userEvent.setup();
      let resolveRefresh;
      const refreshPromise = new Promise((resolve) => {
        resolveRefresh = resolve;
      });

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: {
            current_folder: null,
            sub_folders: [
              { id: 'f_other', name: 'Other Folder', updated_at: '2026-11-24T10:00:00Z', synced_datarooms: [] },
            ],
            documents: [
              { id: 'doc_row', name: 'Pitch.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
            ],
          },
        })
        .mockResolvedValueOnce({
          data: {
            current_folder: null,
            sub_folders: [
              { id: 'f_other', name: 'Other Folder', updated_at: '2026-11-24T10:00:00Z', synced_datarooms: [] },
            ],
            documents: [
              { id: 'doc_row', name: 'Pitch.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
            ],
          },
        })
        .mockReturnValueOnce(refreshPromise);

      api.getDatarooms.mockResolvedValue({
        data: [
          { id: 'dr_1', name: 'Series A Room' },
          { id: 'dr_2', name: 'Series B Room' },
        ],
      });
      // First row call succeeds; second call simulates partial failure across 2 datarooms
      api.addContentToDataroom
        .mockResolvedValueOnce({ data: { detail: 'ok' } })
        .mockResolvedValueOnce({ data: { detail: 'ok' } })
        .mockRejectedValueOnce({
          response: { status: 400, data: { detail: 'Adding these items would exceed the Dataroom storage limit.' } },
        });

      renderComponent('/documents');

      // Select Pitch.pdf first, then trigger row menu on Other Folder -> Add to Datarooms
      const docRow = (await screen.findByText('Pitch.pdf')).closest('[data-testid^="draggable-item-"]');
      await user.click(docRow);
      expect(await screen.findByText('1 selected')).toBeInTheDocument();

      const folderRow = screen.getByText('Other Folder').closest('[data-testid^="draggable-item-"]');
      await user.click(within(folderRow).getByRole('button', { name: /actions for/i }));
      await user.click(await screen.findByRole('menuitem', { name: 'Add to Datarooms' }));

      let dialog = await screen.findByRole('dialog');
      await user.click(await within(dialog).findByRole('checkbox', { name: /Series A Room/ }));
      await user.click(within(dialog).getByRole('button', { name: 'Add to Datarooms' }));

      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });
      // Row-level add MUST NOT wipe unrelated bulk selection
      expect(screen.getByText('1 selected')).toBeInTheDocument();

      // Now open row menu on Other Folder again and trigger partial failure across 2 datarooms
      const refreshedFolderRow = (await screen.findByText('Other Folder')).closest('[data-testid^="draggable-item-"]');
      await user.click(within(refreshedFolderRow).getByRole('button', { name: /actions for/i }));
      await user.click(await screen.findByRole('menuitem', { name: 'Add to Datarooms' }));

      dialog = await screen.findByRole('dialog');
      await user.click(await within(dialog).findByRole('checkbox', { name: /Series A Room/ }));
      await user.click(within(dialog).getByRole('checkbox', { name: /Series B Room/ }));
      await user.click(within(dialog).getByRole('checkbox', { name: 'Keep selected folders synced with Documents' }));
      await user.click(within(dialog).getByRole('button', { name: 'Add to Datarooms' }));

      // Mid-flight while refresh clears folders state: dialog, Added badge, and alert stay intact
      expect(await within(dialog).findByRole('alert')).toHaveTextContent('Series B Room:');
      expect(within(dialog).getByText('Added')).toBeInTheDocument();

      resolveRefresh({
        data: {
          current_folder: null,
          sub_folders: [
            {
              id: 'f_other',
              name: 'Other Folder',
              updated_at: '2026-11-24T10:00:00Z',
              synced_datarooms: [{ dataroom_id: 'dr_1', dataroom_folder_path: '/Other Folder' }],
            },
          ],
          documents: [
            { id: 'doc_row', name: 'Pitch.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
          ],
        },
      });

      // After refresh resolves: synced hint enriches in place while Added & alert persist
      await waitFor(() => {
        expect(within(dialog).getByText('Already synced at /Other Folder')).toBeInTheDocument();
      });
      expect(within(dialog).getByText('Added')).toBeInTheDocument();
      expect(within(dialog).getByRole('alert')).toHaveTextContent('Series B Room:');
    });

    it('disables SelectionActionBar Add to Datarooms while list refresh is pending after row-level add', async () => {
      const user = userEvent.setup();
      let resolveRefresh;
      const refreshPromise = new Promise((resolve) => {
        resolveRefresh = resolve;
      });

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: {
            current_folder: null,
            sub_folders: [
              { id: 'f_row', name: 'Row Folder', updated_at: '2026-11-24T10:00:00Z', synced_datarooms: [] },
            ],
            documents: [
              { id: 'doc_sel', name: 'Selected.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
            ],
          },
        })
        .mockReturnValueOnce(refreshPromise);

      api.getDatarooms.mockResolvedValue({
        data: [{ id: 'dr_1', name: 'Series A Room' }],
      });
      api.addContentToDataroom.mockResolvedValue({ data: { detail: 'ok' } });

      renderComponent('/documents');

      // Select Selected.pdf, then trigger a row-level add on Row Folder
      const docRow = (await screen.findByText('Selected.pdf')).closest('[data-testid^="draggable-item-"]');
      await user.click(docRow);
      expect(await screen.findByText('1 selected')).toBeInTheDocument();

      const folderRow = screen.getByText('Row Folder').closest('[data-testid^="draggable-item-"]');
      await user.click(within(folderRow).getByRole('button', { name: /actions for/i }));
      await user.click(await screen.findByRole('menuitem', { name: 'Add to Datarooms' }));

      const rowDialog = await screen.findByRole('dialog');
      await user.click(await within(rowDialog).findByRole('checkbox', { name: /Series A Room/ }));
      await user.click(within(rowDialog).getByRole('button', { name: 'Add to Datarooms' }));

      // Row dialog closes and background fetchData() is still pending
      await waitFor(() => {
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
      });

      const bulkAddBtn = screen.getByRole('button', { name: 'Add to Datarooms' });
      expect(bulkAddBtn).toBeDisabled();
      await user.click(bulkAddBtn);
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

      // Finish refresh; bulk Add to Datarooms becomes enabled and opens with Selected.pdf
      resolveRefresh({
        data: {
          current_folder: null,
          sub_folders: [
            { id: 'f_row', name: 'Row Folder', updated_at: '2026-11-24T10:00:00Z', synced_datarooms: [] },
          ],
          documents: [
            { id: 'doc_sel', name: 'Selected.pdf', type: 'pdf', file_size: 1024, updated_at: '2026-11-24T10:00:00Z' },
          ],
        },
      });

      await waitFor(() => {
        expect(screen.getByRole('button', { name: 'Add to Datarooms' })).toBeEnabled();
      });
      await user.click(screen.getByRole('button', { name: 'Add to Datarooms' }));

      const bulkDialog = await screen.findByRole('dialog');
      expect(within(bulkDialog).getByText('Add "Selected.pdf" to Datarooms')).toBeInTheDocument();
    });
  });

  describe('Silent Upload Refresh, Instant Insert & Locate', () => {
    let originalScrollIntoView;

    beforeEach(() => {
      originalScrollIntoView = Element.prototype.scrollIntoView;
      Element.prototype.scrollIntoView = vi.fn(() => Promise.resolve());
    });

    afterEach(() => {
      Element.prototype.scrollIntoView = originalScrollIntoView;
    });

    it('inserts completed files immediately without clearing existing rows and highlights them after scroll', async () => {
      let resolveFast;
      let resolveSlow;
      let resolveSilentRefresh;

      const existingDoc = {
        id: 'doc_existing',
        name: 'Alpha Existing.pdf',
        type: 'pdf',
        file_size: 1024,
        updated_at: '2026-01-01T10:00:00Z',
      };
      const fastDoc = {
        id: 'doc_fast',
        name: 'Zebra Fast.pdf',
        type: 'pdf',
        file_size: 2048,
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };
      const slowDoc = {
        id: 'doc_slow',
        name: 'Middle Slow.pdf',
        type: 'pdf',
        file_size: 3072,
        updated_at: '2026-01-02T10:01:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [existingDoc] },
        })
        .mockImplementationOnce(
          () => new Promise((resolve) => { resolveSilentRefresh = resolve; })
        );

      api.uploadDocument
        .mockImplementationOnce(() => new Promise((resolve) => { resolveFast = resolve; }))
        .mockImplementationOnce(() => new Promise((resolve) => { resolveSlow = resolve; }));

      renderComponent('/documents');
      expect(await screen.findByText('Alpha Existing.pdf')).toBeInTheDocument();

      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: {
          files: [
            createFile('Zebra Fast.pdf', 'application/pdf'),
            createFile('Middle Slow.pdf', 'application/pdf'),
          ],
        },
      });

      // Resolve first file while second is still uploading
      resolveFast({ status: 202, data: fastDoc });

      expect(await screen.findByText('Zebra Fast.pdf')).toBeInTheDocument();
      // Existing document remained mounted the whole time (no skeleton flash)
      expect(screen.getByText('Alpha Existing.pdf')).toBeInTheDocument();
      expect(screen.queryByText('Middle Slow.pdf')).not.toBeInTheDocument();

      await waitFor(() => {
        expect(screen.getByTestId('draggable-item-doc_fast')).toHaveAttribute('data-highlighted', 'true');
      });
      expect(Element.prototype.scrollIntoView).toHaveBeenCalled();

      // Finish second file -> silent refresh begins without clearing existing rows
      resolveSlow({ status: 202, data: slowDoc });

      expect(await screen.findByText('Middle Slow.pdf')).toBeInTheDocument();
      expect(screen.getByText('Alpha Existing.pdf')).toBeInTheDocument();
      expect(screen.getByTestId('draggable-item-doc_slow')).toHaveAttribute('data-highlighted', 'true');

      // Complete background silent refresh
      resolveSilentRefresh({
        data: { current_folder: null, sub_folders: [], documents: [existingDoc, fastDoc, slowDoc] },
      });

      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });
      expect(screen.getByText('Alpha Existing.pdf')).toBeInTheDocument();
      expect(screen.getByText('Zebra Fast.pdf')).toBeInTheDocument();
      expect(screen.getByText('Middle Slow.pdf')).toBeInTheDocument();
    });

    it('locates an uploaded document across folders from UploadProgressIndicator and focuses its row', async () => {
      const user = userEvent.setup();
      const uploadedDoc = {
        id: 'doc_target',
        name: 'Target Contract.pdf',
        type: 'pdf',
        file_size: 2048,
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };
      const otherFolder = {
        id: 'folder_other',
        name: 'Other Folder',
        updated_at: '2026-01-01T10:00:00Z',
        ancestors: [],
      };

      let hasUploaded = false;
      api.getRootFolderContents.mockImplementation(() =>
        Promise.resolve({
          data: {
            current_folder: null,
            sub_folders: [otherFolder],
            documents: hasUploaded ? [uploadedDoc] : [],
          },
        })
      );
      api.getFolderContents.mockResolvedValue({
        data: {
          current_folder: otherFolder,
          sub_folders: [],
          documents: [],
        },
      });
      api.uploadDocument.mockImplementation(() => {
        hasUploaded = true;
        return Promise.resolve({ status: 202, data: uploadedDoc });
      });

      render(
        <MemoryRouter initialEntries={['/documents']}>
          <Toaster richColors position="top-center" />
          <UploadProvider>
            <Routes>
              <Route path="/documents" element={<DocumentsPage />} />
              <Route path="/documents/folders/:folderId" element={<DocumentsPage />} />
            </Routes>
            <UploadProgressIndicator />
          </UploadProvider>
        </MemoryRouter>
      );

      expect(await screen.findByText('Other Folder')).toBeInTheDocument();

      // Upload Target Contract.pdf at root
      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: { files: [createFile('Target Contract.pdf', 'application/pdf')] },
      });

      expect(await screen.findByTestId('draggable-item-doc_target')).toBeInTheDocument();

      // Navigate into Other Folder
      await user.click(screen.getByRole('button', { name: 'Other Folder' }));
      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledWith('folder_other');
      });
      expect(screen.queryByTestId('draggable-item-doc_target')).not.toBeInTheDocument();

      Element.prototype.scrollIntoView.mockClear();

      // Click "Show in folder" from the floating upload card
      await user.click(screen.getByRole('button', { name: 'Show in folder' }));

      const locatedRow = await screen.findByTestId('draggable-item-doc_target');
      await waitFor(() => {
        expect(locatedRow).toHaveAttribute('data-highlighted', 'true');
      });
      expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
      expect(within(locatedRow).getByRole('button', { name: 'Target Contract.pdf' })).toHaveFocus();
    });

    it('shows a reveal toast when uploading while the Starred filter hides the newly uploaded file', async () => {
      const user = userEvent.setup();
      const starredDoc = {
        id: 'doc_star',
        name: 'Starred.pdf',
        type: 'pdf',
        is_starred: true,
        updated_at: '2026-01-01T10:00:00Z',
      };
      const newDoc = {
        id: 'doc_unstarred',
        name: 'Fresh Upload.pdf',
        type: 'pdf',
        is_starred: false,
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };

      let hasUploaded = false;
      api.getRootFolderContents.mockImplementation(() =>
        Promise.resolve({
          data: {
            current_folder: null,
            sub_folders: [],
            documents: hasUploaded ? [starredDoc, newDoc] : [starredDoc],
          },
        })
      );
      api.uploadDocument.mockImplementation(() => {
        hasUploaded = true;
        return Promise.resolve({ status: 202, data: newDoc });
      });

      renderComponent('/documents');
      expect(await screen.findByText('Starred.pdf')).toBeInTheDocument();

      // Enable Starred-only filter
      await user.click(screen.getByRole('button', { name: 'Starred' }));

      // Upload a new (unstarred) document
      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: { files: [createFile('Fresh Upload.pdf', 'application/pdf')] },
      });

      expect(await screen.findByText('Uploaded 1 file (hidden by current filter)')).toBeInTheDocument();
      expect(screen.queryByTestId('draggable-item-doc_unstarred')).not.toBeInTheDocument();

      // Clicking "Show" clears the filter and highlights the newly uploaded document
      fireEvent.click(screen.getByRole('button', { name: 'Show' }));

      const revealedRow = await screen.findByTestId('draggable-item-doc_unstarred');
      await waitFor(() => {
        expect(revealedRow).toHaveAttribute('data-highlighted', 'true');
      });
    });

    it('clears loading state when a silent upload refresh supersedes a pending normal search fetch', async () => {
      const user = userEvent.setup();
      let resolveUpload;
      let resolveNormalSearch;
      let resolveSilentSearch;

      api.getRootFolderContents.mockResolvedValue({
        data: {
          current_folder: null,
          sub_folders: [],
          documents: [{ id: 'd_init', name: 'Initial.pdf', type: 'pdf', updated_at: '2026-01-01T10:00:00Z' }],
        },
      });
      api.searchFolders.mockResolvedValue({ data: [] });
      api.getDocuments
        .mockImplementationOnce(() => new Promise((resolve) => { resolveNormalSearch = resolve; }))
        .mockImplementationOnce(() => new Promise((resolve) => { resolveSilentSearch = resolve; }));
      api.uploadDocument.mockImplementation(
        () => new Promise((resolve) => { resolveUpload = resolve; })
      );

      renderComponent('/documents');
      expect(await screen.findByText('Initial.pdf')).toBeInTheDocument();

      // Start an upload before triggering a normal search fetch
      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: { files: [createFile('Match.pdf', 'application/pdf')] },
      });

      // Trigger normal search (sets loading=true) while upload is still in flight
      const searchInput = screen.getByPlaceholderText(/search by name or description/i);
      await user.type(searchInput, 'Match');
      await waitFor(() => {
        expect(api.getDocuments).toHaveBeenCalledTimes(1);
      });

      // Upload finishes while normal search is still pending -> starts silent search that supersedes normal search
      resolveUpload({
        status: 202,
        data: { id: 'd_match', name: 'Match.pdf', type: 'pdf', updated_at: '2026-01-02T10:00:00Z' },
      });

      await waitFor(() => {
        expect(api.getDocuments).toHaveBeenCalledTimes(2);
      });

      // Settle silent search first, then the stale normal search
      resolveSilentSearch({
        data: [{ id: 'd_match', name: 'Match.pdf', type: 'pdf', updated_at: '2026-01-02T10:00:00Z' }],
      });
      resolveNormalSearch({ data: [] });

      // Loading must clear instead of sticking on skeletons
      expect(await screen.findByText('Match.pdf')).toBeInTheDocument();
    });

    it('preserves a locally inserted upload when an older silent refresh snapshot resolves', async () => {
      let resolveBatchAFast;
      let resolveBatchARefresh;
      let resolveBatchBFast;
      let resolveBatchBSlow;

      const existingDoc = {
        id: 'doc_base',
        name: 'Base.pdf',
        type: 'pdf',
        updated_at: '2026-01-01T10:00:00Z',
      };
      const docA = {
        id: 'doc_a',
        name: 'Batch A.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };
      const docBFast = {
        id: 'doc_b_fast',
        name: 'Batch B Fast.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T10:01:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };
      const docBSlow = {
        id: 'doc_b_slow',
        name: 'Batch B Slow.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T10:02:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [existingDoc] },
        })
        .mockImplementationOnce(
          () => new Promise((resolve) => { resolveBatchARefresh = resolve; })
        )
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [existingDoc, docA, docBFast, docBSlow] },
        });

      api.uploadDocument
        .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchAFast = resolve; }))
        .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchBFast = resolve; }))
        .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchBSlow = resolve; }));

      renderComponent('/documents');
      expect(await screen.findByText('Base.pdf')).toBeInTheDocument();

      const fileInput = findFileInput();
      // Start batch A (1 file) and finish it so its silent refresh starts
      fireEvent.change(fileInput, { target: { files: [createFile('Batch A.pdf', 'application/pdf')] } });
      resolveBatchAFast({ status: 202, data: docA });
      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      });

      // Start batch B (2 files) and finish the fast file before batch A's refresh settles
      fireEvent.change(fileInput, {
        target: {
          files: [
            createFile('Batch B Fast.pdf', 'application/pdf'),
            createFile('Batch B Slow.pdf', 'application/pdf'),
          ],
        },
      });
      resolveBatchBFast({ status: 202, data: docBFast });
      expect(await screen.findByText('Batch B Fast.pdf')).toBeInTheDocument();

      // Now settle batch A's older snapshot (which predates docBFast, but adds a server sibling marker)
      const serverSibling = {
        id: 'doc_server_sibling',
        name: 'Server Sibling.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T09:59:00Z',
      };
      resolveBatchARefresh({
        data: { current_folder: null, sub_folders: [], documents: [existingDoc, docA, serverSibling] },
      });

      // Wait until the older snapshot has actually been applied to the DOM, then assert docBFast survived
      expect(await screen.findByText('Server Sibling.pdf')).toBeInTheDocument();
      expect(screen.getByText('Batch A.pdf')).toBeInTheDocument();
      expect(screen.getByText('Batch B Fast.pdf')).toBeInTheDocument();

      resolveBatchBSlow({ status: 202, data: docBSlow });
      expect(await screen.findByText('Batch B Slow.pdf')).toBeInTheDocument();
    });

    it('refreshes the folder once before discarding a locate request whose target is missing from a stale snapshot', async () => {
      const user = userEvent.setup();
      const lateDoc = {
        id: 'doc_late',
        name: 'Late Arrival.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };

      api.getRootFolderContents
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [] },
        })
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [lateDoc] },
        });

      function TriggerLocateButton() {
        const { requestLocateItem } = useUpload();
        return (
          <button
            type="button"
            onClick={() => requestLocateItem({ id: 'doc_late', type: 'document', scope: 'documents', folderId: null })}
          >
            Trigger Locate
          </button>
        );
      }

      render(
        <MemoryRouter initialEntries={['/documents']}>
          <Toaster richColors position="top-center" />
          <UploadProvider>
            <TriggerLocateButton />
            <Routes>
              <Route path="/documents" element={<DocumentsPage />} />
            </Routes>
          </UploadProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(1);
      });

      await user.click(screen.getByRole('button', { name: 'Trigger Locate' }));

      const locatedRow = await screen.findByTestId('draggable-item-doc_late');
      await waitFor(() => {
        expect(locatedRow).toHaveAttribute('data-highlighted', 'true');
      });
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
      expect(within(locatedRow).getByRole('button', { name: 'Late Arrival.pdf' })).toHaveFocus();
    });

    it('still allows a bounded locate retry after an initial folder fetch failure', async () => {
      const user = userEvent.setup();
      const recoveredDoc = {
        id: 'doc_recovered',
        name: 'Recovered.pdf',
        type: 'pdf',
        updated_at: '2026-01-02T10:00:00Z',
        folder: { id: 'root_id', name: '__root__' },
      };

      api.getRootFolderContents
        .mockRejectedValueOnce(new Error('Temporary outage'))
        .mockResolvedValueOnce({
          data: { current_folder: null, sub_folders: [], documents: [recoveredDoc] },
        });

      function TriggerLocateButton() {
        const { requestLocateItem } = useUpload();
        return (
          <button
            type="button"
            onClick={() => requestLocateItem({ id: 'doc_recovered', type: 'document', scope: 'documents', folderId: null })}
          >
            Retry Locate
          </button>
        );
      }

      render(
        <MemoryRouter initialEntries={['/documents']}>
          <Toaster richColors position="top-center" />
          <UploadProvider>
            <TriggerLocateButton />
            <Routes>
              <Route path="/documents" element={<DocumentsPage />} />
            </Routes>
          </UploadProvider>
        </MemoryRouter>
      );

      await waitFor(() => {
        expect(api.getRootFolderContents).toHaveBeenCalledTimes(1);
      });

      await user.click(screen.getByRole('button', { name: 'Retry Locate' }));

      const locatedRow = await screen.findByTestId('draggable-item-doc_recovered');
      await waitFor(() => {
        expect(locatedRow).toHaveAttribute('data-highlighted', 'true');
      });
      expect(api.getRootFolderContents).toHaveBeenCalledTimes(2);
    });

    it('does not refetch folder or overwrite breadcrumbs when remaining upload completes after unmount', async () => {
      let resolveSecondUpload;
      const mockRefreshUser = vi.fn();
      useUser.mockReturnValue({
        user: {
          id: 'user123',
          name: 'Test User',
          email: 'test@example.com',
          max_files_per_upload: 100,
        },
        refreshUser: mockRefreshUser,
      });

      api.getFolderContents.mockResolvedValue({
        data: {
          current_folder: { id: 'folder_a', name: 'Folder A', ancestors: [] },
          sub_folders: [],
          documents: [],
        },
      });
      api.uploadDocument
        .mockResolvedValueOnce({
          status: 202,
          data: { id: 'doc_1', name: 'First.pdf', type: 'pdf', folder: { id: 'folder_a', name: 'Folder A' } },
        })
        .mockImplementationOnce(() => new Promise((resolve) => { resolveSecondUpload = resolve; }));

      const { unmount } = renderComponent('/documents/folders/folder_a');
      await waitFor(() => {
        expect(api.getFolderContents).toHaveBeenCalledWith('folder_a');
      });

      const fileInput = findFileInput();
      fireEvent.change(fileInput, {
        target: {
          files: [
            createFile('First.pdf', 'application/pdf'),
            createFile('Second.pdf', 'application/pdf'),
          ],
        },
      });

      expect(await screen.findByText('First.pdf')).toBeInTheDocument();

      api.getFolderContents.mockClear();
      mockSetBreadcrumbData.mockClear();

      // User navigates away (e.g. opens First.pdf from UploadProgressIndicator), unmounting DocumentsPage
      unmount();
      mockSetBreadcrumbData.mockClear();

      // Second upload finishes after unmount: quota refreshes, but folder is NOT refetched and breadcrumbs are NOT touched
      await act(async () => {
        resolveSecondUpload({
          status: 202,
          data: { id: 'doc_2', name: 'Second.pdf', type: 'pdf', folder: { id: 'folder_a', name: 'Folder A' } },
        });
        await Promise.resolve();
      });

      await waitFor(() => {
        expect(mockRefreshUser).toHaveBeenCalledTimes(1);
      });
      expect(api.getFolderContents).not.toHaveBeenCalled();
      expect(mockSetBreadcrumbData).not.toHaveBeenCalled();
    });
  });
});
