import { render, screen, waitFor, within, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { useState, useEffect } from 'react';
import { DataroomPage } from '../../pages/DataroomPage';
import { BreadcrumbProvider } from '../../components/layout/BreadcrumbProvider';
import { SidebarProvider } from '../../components/layout/SidebarProvider';
import Header from '../../components/layout/Header';
import * as api from '../../services/api';
import '../../i18n';

vi.mock('../../services/api');

vi.mock('../../components/dialogs/AddContentDialog', () => ({
    AddContentDialog: ({ isOpen, onOpenChange, onConfirm, canSyncFolders = true }) => {
        if (!isOpen) return null;
        return (
            <div data-testid="mock-add-content-dialog" data-can-sync-folders={String(canSyncFolders)}>
                <h1>Add Content Dialog</h1>
                <button onClick={() => onConfirm({ documentIds: ['doc_new'], folderIds: [] })}>
                    Confirm
                </button>
                <button onClick={() => onOpenChange(false)}>Cancel</button>
            </div>
        );
    },
}));

let mockLocateRequest = null;
const mockRequestLocateItem = vi.fn();
const mockClearLocateRequest = vi.fn(() => {
    mockLocateRequest = null;
});
const mockUpdateUpload = vi.fn();

vi.mock('../../contexts/UploadProvider', () => ({
    useUpload: () => ({
        addUploads: vi.fn((files) => {
            const map = new Map();
            Array.from(files || []).forEach((file, idx) => map.set(file, `upload-${idx + 1}`));
            return map;
        }),
        updateUpload: mockUpdateUpload,
        locateRequest: mockLocateRequest,
        requestLocateItem: mockRequestLocateItem,
        clearLocateRequest: mockClearLocateRequest,
    }),
}));

vi.mock('../../contexts/UserProvider', () => ({
    useUser: () => ({
        user: { id: 'u1', email: 'test@example.com', max_files_per_upload: 100 },
        refreshUser: vi.fn(),
    }),
}));

let globalSearchParams = new URLSearchParams();
const listeners = new Set();

const updateGlobalSearchParams = (next) => {
    let nextParams;
    if (typeof next === 'function') {
        const temp = new URLSearchParams(globalSearchParams);
        const result = next(temp);
        nextParams = new URLSearchParams(result);
    } else {
        nextParams = new URLSearchParams(next);
    }
    globalSearchParams = nextParams;
    listeners.forEach(listener => listener(nextParams));
};

const mockedNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
    const original = await vi.importActual('react-router-dom');
    return {
        ...original,
        useNavigate: () => mockedNavigate,
        useSearchParams: () => {
            const [params, setParams] = useState(globalSearchParams);
            useEffect(() => {
                listeners.add(setParams);
                return () => {
                    listeners.delete(setParams);
                };
            }, []);
            return [params, updateGlobalSearchParams];
        },
        useParams: () => ({ dataroomId: 'dr123' }),
    };
});

describe('DataroomPage', () => {
    const mockDataroomRoot = {
        id: 'dr123',
        name: 'Test Dataroom',
        items: [
            { id: 'folder1', type: 'folder', name: 'Sub Folder', updated_at: '2023-01-01T12:00:00Z', ancestors: [] },
            { id: 'ddoc1', type: 'document', document_id: 'doc1', name: 'Root Document', updated_at: '2023-01-01T12:00:00Z' },
        ],
        folders: [
            { id: 'folder1', name: 'Sub Folder', updated_at: '2023-01-01T12:00:00Z', ancestors: [] }
        ],
        documents: [
            { id: 'ddoc1', document_id: 'doc1', name: 'Root Document', updated_at: '2023-01-01T12:00:00Z' }
        ]
    };

    const mockSubFolderContent = {
        id: 'folder1',
        name: 'Sub Folder',
        ancestors: [],
        items: [
            { id: 'ddoc2', type: 'document', document_id: 'doc2', name: 'Nested Document', updated_at: '2023-01-02T12:00:00Z', parent: 'folder1' }
        ],
        sub_folders: [],
        documents: [
            { id: 'ddoc2', document_id: 'doc2', name: 'Nested Document', updated_at: '2023-01-02T12:00:00Z' }
        ]
    };

    const mockEmptySubFolderContent = {
        id: 'folder1',
        name: 'Sub Folder',
        ancestors: [],
        items: [],
        sub_folders: [],
        documents: []
    };

    beforeEach(() => {
        vi.resetAllMocks();
        globalSearchParams = new URLSearchParams();
        listeners.clear();
        api.getDataroom.mockResolvedValue({ data: mockDataroomRoot });
        api.getDataroomFolderContents.mockResolvedValue({ data: mockSubFolderContent });
        api.createDataroomFolder.mockResolvedValue({ data: {} });
        api.updateDataroomDocument.mockResolvedValue({ data: {} });
        api.updateDataroomFolder.mockResolvedValue({ data: {} });
        api.getShareLinksForDataroom.mockResolvedValue({ data: [] });
        api.getDataroomViewSessions.mockResolvedValue({ data: { results: [], count: 0 } });
        api.getDataroomStats.mockResolvedValue({ data: { total_views: 0, unique_viewers: 0, total_downloads: 0, avg_duration_seconds: 0 } });
        api.getDataroomBannerImages.mockResolvedValue({ data: [] });
        api.updateDataroomBranding.mockImplementation(async (id, data) => ({
            data: {
                ...mockDataroomRoot,
                ...data,
                banner_mode: data.bannerMode || data.banner_mode,
                logo_mode: data.logoMode || data.logo_mode,
            }
        }));
    });

    const renderComponent = () => {
        return render(
            <MemoryRouter initialEntries={['/datarooms/dr123']}>
                <SidebarProvider>
                    <BreadcrumbProvider>
                        <Header />
                        <Routes>
                            <Route path="/datarooms/:dataroomId" element={<DataroomPage />} />
                        </Routes>
                    </BreadcrumbProvider>
                </SidebarProvider>
            </MemoryRouter>
        );
    };  

    it('should fetch and display root content initially', async () => {
        renderComponent();
        expect(api.getDataroom).toHaveBeenCalledWith('dr123');
        expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();
        expect(await screen.findByText('Sub Folder')).toBeInTheDocument();
    });

    it('searches files and folders across dataroom, shows location, and preserves folder context on click', async () => {
        const user = userEvent.setup();
        api.searchDataroomContent.mockResolvedValue({
            data: {
                items: [
                    {
                        id: 'ddoc2',
                        type: 'document',
                        document_id: 'doc2',
                        name: 'Nested Document',
                        location: 'Contracts / Sub Folder',
                        folder: 'folder1',
                        updated_at: '2023-01-02T12:00:00Z',
                    },
                ],
            },
        });
        renderComponent();
        expect(await screen.findByText('Root Document')).toBeInTheDocument();

        const searchInput = screen.getByPlaceholderText(/search by name or description/i);
        await user.type(searchInput, 'Nested');

        await waitFor(() => {
            expect(api.searchDataroomContent).toHaveBeenCalledWith('dr123', 'Nested');
        });
        expect(await screen.findByText('Nested Document')).toBeInTheDocument();
        expect(screen.getByText('Contracts / Sub Folder')).toBeInTheDocument();
        expect(screen.queryByText('Root Document')).not.toBeInTheDocument();

        // Reorder Items should be disabled while search filter is active
        expect(screen.getByRole('button', { name: /reorder items/i })).toBeDisabled();

        // Clicking nested search result should pass item.folder as from_folder
        await user.click(screen.getByText('Nested Document'));
        expect(mockedNavigate).toHaveBeenCalledWith('/documents/doc2?from_dataroom=dr123&from_folder=folder1');
    });

    it('clears prior selection on search and updates searchResults on star toggle', async () => {
        const user = userEvent.setup();
        api.searchDataroomContent.mockResolvedValue({
            data: {
                items: [
                    {
                        id: 'ddoc2',
                        type: 'document',
                        document_id: 'doc2',
                        name: 'Nested Document',
                        location: 'Sub Folder',
                        folder: 'folder1',
                        is_starred: false,
                        updated_at: '2023-01-02T12:00:00Z',
                    },
                ],
            },
        });
        renderComponent();
        expect(await screen.findByText('Root Document')).toBeInTheDocument();

        // Select an item before searching
        const docRow = screen.getByText('Root Document').closest('[data-testid^="draggable-item-"]');
        await user.click(docRow);
        expect(await screen.findByText(/1 selected/i)).toBeInTheDocument();

        // Entering search should reset selection
        const searchInput = screen.getByPlaceholderText(/search by name or description/i);
        await user.type(searchInput, 'Nested');
        expect(await screen.findByText('Nested Document')).toBeInTheDocument();
        expect(screen.queryByText(/1 selected/i)).not.toBeInTheDocument();

        // Toggling star in search results should update searchResults state and call API
        const starButton = screen.getByRole('button', { name: 'Star Nested Document' });
        await user.click(starButton);
        expect(api.updateDataroomDocument).toHaveBeenCalledWith('ddoc2', { is_starred: true });

        // Filtering by Starred while in search results should keep the newly starred item visible
        await user.click(screen.getByRole('button', { name: 'Starred', exact: true }));
        expect(screen.getByText('Nested Document')).toBeInTheDocument();
    });

    it('preserves explicit null folder on root search hit while inside a subfolder', async () => {
        const user = userEvent.setup();
        globalSearchParams = new URLSearchParams('folder=folder1');
        api.searchDataroomContent.mockResolvedValue({
            data: {
                items: [
                    {
                        id: 'ddoc1',
                        type: 'document',
                        document_id: 'doc1',
                        name: 'Root Hit',
                        folder: null,
                        updated_at: '2023-01-01T12:00:00Z',
                    },
                ],
            },
        });
        renderComponent();
        expect(await screen.findByText('Nested Document')).toBeInTheDocument();

        const searchInput = screen.getByPlaceholderText(/search by name or description/i);
        await user.type(searchInput, 'Root');

        await waitFor(() => {
            expect(api.searchDataroomContent).toHaveBeenCalledWith('dr123', 'Root');
        });
        await user.click(await screen.findByText('Root Hit'));
        expect(mockedNavigate).toHaveBeenCalledWith('/documents/doc1?from_dataroom=dr123&from_folder=');
    });

    it('ignores stale searchDataroomContent responses after newer query resolves', async () => {
        const user = userEvent.setup();
        let resolveSlow;
        const slowPromise = new Promise((resolve) => {
            resolveSlow = resolve;
        });

        api.searchDataroomContent.mockImplementation((_id, q) => {
            if (q === 'old') return slowPromise;
            return Promise.resolve({
                data: {
                    items: [
                        { id: 'ddoc_new', type: 'document', document_id: 'doc_new', name: 'New Hit', folder: null, updated_at: '2023-01-02T12:00:00Z' },
                    ],
                },
            });
        });

        renderComponent();
        expect(await screen.findByText('Root Document')).toBeInTheDocument();

        const searchInput = screen.getByPlaceholderText(/search by name or description/i);
        await user.type(searchInput, 'old');
        await waitFor(() => {
            expect(api.searchDataroomContent).toHaveBeenCalledWith('dr123', 'old');
        });

        await user.clear(searchInput);
        await user.type(searchInput, 'new');
        expect(await screen.findByText('New Hit')).toBeInTheDocument();

        resolveSlow({
            data: {
                items: [
                    { id: 'ddoc_old', type: 'document', document_id: 'doc_old', name: 'Stale Old Hit', folder: null, updated_at: '2023-01-01T12:00:00Z' },
                ],
            },
        });

        await waitFor(() => {
            expect(screen.getByText('New Hit')).toBeInTheDocument();
        });
        expect(screen.queryByText('Stale Old Hit')).not.toBeInTheDocument();
    });

    it('restores search query and results from URL ?search= when navigating back', async () => {
        globalSearchParams = new URLSearchParams('folder=folder1&search=Restored');
        api.searchDataroomContent.mockResolvedValue({
            data: {
                items: [
                    { id: 'ddoc_r', type: 'document', document_id: 'doc_r', name: 'Restored Hit.pdf', folder: 'folder1', updated_at: '2023-01-02T12:00:00Z' },
                ],
            },
        });

        renderComponent();
        expect(await screen.findByText('Restored Hit.pdf')).toBeInTheDocument();
        expect(screen.getByPlaceholderText(/search by name or description/i)).toHaveValue('Restored');
        expect(api.searchDataroomContent).toHaveBeenCalledWith('dr123', 'Restored');
    });

    describe('Error and Empty States', () => {
        it('should display not found message if dataroom fails to load', async () => {
            api.getDataroom.mockRejectedValue({ response: { status: 404 } });
            renderComponent();
            expect(await screen.findByText(/no datarooms found/i)).toBeInTheDocument();
        });

        it('should display empty state for a dataroom with no content', async () => {
            const emptyDataroom = { ...mockDataroomRoot, items: [], folders: [], documents: [] };
            api.getDataroom.mockResolvedValue({ data: emptyDataroom });
            renderComponent();
            expect(await screen.findByText('This dataroom is empty')).toBeInTheDocument();
        });
    });

    describe('Folder Navigation', () => {
        it('should navigate into a folder and see its content', async () => {
            const user = userEvent.setup();
            renderComponent();

            // Wait for initial content and click the folder
            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);

            // Verify API call for folder content and content update
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });
            await waitFor(() => {
                expect(screen.getByText('Nested Document')).toBeInTheDocument();
                expect(screen.queryByText('Root Document')).not.toBeInTheDocument();
            });
        });

        it('should navigate to the document page when a document is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();
            const docItem = await screen.findByText('Root Document');
            await user.click(docItem);
            expect(mockedNavigate).toHaveBeenCalledWith('/documents/doc1?from_dataroom=dr123&from_folder=');
        });

        it('should update breadcrumbs when navigating into a folder', async () => {
            const user = userEvent.setup();
            renderComponent();

            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);

            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            // Verify breadcrumb is updated
            const breadcrumbNav = screen.getByRole('navigation', { name: 'Breadcrumb' });
            expect(within(breadcrumbNav).getByText('Test Dataroom')).toBeInTheDocument();
            expect(within(breadcrumbNav).getByText('Sub Folder')).toBeInTheDocument();
        });

        it('should navigate back to root when breadcrumb is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();

            // Navigate into folder first
            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);
            await waitFor(() => {
                expect(screen.getByText('Nested Document')).toBeInTheDocument();
            });

            // Navigate back using breadcrumb
            const breadcrumbNav = screen.getByRole('navigation', { name: 'Breadcrumb' });
            const rootBreadcrumb = within(breadcrumbNav).getByText('Test Dataroom');
            await user.click(rootBreadcrumb);

            // Verify root API was called again and content is updated
            await waitFor(() => {
                // Initial call + call after breadcrumb click
                expect(api.getDataroom).toHaveBeenCalledTimes(3);
            });
            await waitFor(() => {
                expect(screen.getByText('Root Document')).toBeInTheDocument();
                expect(screen.queryByText('Nested Document')).not.toBeInTheDocument();
            });
        });

        it('should navigate back to parent folder when Back to parent button is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();

            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);
            await waitFor(() => {
                expect(screen.getByText('Nested Document')).toBeInTheDocument();
            });

            // Click Back to parent button
            const backButton = screen.getByRole('button', { name: /back to parent/i });
            expect(backButton).toBeInTheDocument();
            await user.click(backButton);

            await waitFor(() => {
                expect(screen.getByText('Root Document')).toBeInTheDocument();
                expect(screen.queryByText('Nested Document')).not.toBeInTheDocument();
            });
        });

        it('should display empty state when navigating into an empty folder', async () => {
            api.getDataroomFolderContents.mockResolvedValue({ data: mockEmptySubFolderContent });
            const user = userEvent.setup();
            renderComponent();

            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);

            await waitFor(() => {
                // This tests that the empty state is shown for a sub-folder.
                expect(screen.getByText(/this folder is empty/i)).toBeInTheDocument();
            });
        });
    });

    describe('Content Management', () => {
        it('should toggle dataroom document star status and call backend', async () => {
            const user = userEvent.setup();
            renderComponent();

            const starButton = await screen.findByLabelText('Star Root Document');
            await user.click(starButton);

            await waitFor(() => {
                expect(api.updateDataroomDocument).toHaveBeenCalledWith('ddoc1', { is_starred: true });
            });

            expect(await screen.findByLabelText('Unstar Root Document')).toBeInTheDocument();
        });

        it('should create a new folder and refresh the list', async () => {
            const user = userEvent.setup();

            const updatedMockDataroomRoot = {
                ...mockDataroomRoot,
                items: [
                    ...mockDataroomRoot.items,
                    { id: 'newFolder1', type: 'folder', name: 'New Test Folder', updated_at: '2023-01-03T12:00:00Z', ancestors: [] }
                ],
                folders: [
                    ...mockDataroomRoot.folders,
                    { id: 'newFolder1', name: 'New Test Folder', updated_at: '2023-01-03T12:00:00Z', ancestors: [] }
                ]
            };
            // Reset and configure mocks for this specific test's sequence
            api.getDataroom.mockReset()
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockResolvedValueOnce({ data: updatedMockDataroomRoot });

            renderComponent();

            // Check initial state
            expect(await screen.findByText('Sub Folder')).toBeInTheDocument();
            expect(screen.queryByText('New Test Folder')).not.toBeInTheDocument();

            // Open the dialog
            const addFolderButton = screen.getByTitle(/new folder|add folder/i);
            await user.click(addFolderButton);

            // Interact with the dialog
            expect(await screen.findByRole('heading', { name: /new folder|add folder/i })).toBeInTheDocument();
            await user.type(screen.getByLabelText(/folder name|name/i), 'New Test Folder');
            await user.click(screen.getByRole('button', { name: /^new folder$/i }));

            // Assert API call
            await waitFor(() => {
                expect(api.createDataroomFolder).toHaveBeenCalledWith({
                    name: 'New Test Folder',
                    dataroom: 'dr123',
                    parent: null,
                });
            });

            // Assert UI update
            await waitFor(() => {
                expect(screen.getByText('New Test Folder')).toBeInTheDocument();
            });

            // Assert refresh happened
            expect(api.getDataroom).toHaveBeenCalledTimes(2);
        });

        it('should move selected items and refresh the list', async () => {
            api.moveDataroomContent.mockResolvedValue({});
            const user = userEvent.setup();
            renderComponent();

            // Select item
            const docRow = await screen.findByText('Root Document').then(el => el.closest('[data-testid^="draggable-item-"]'));
            await user.click(docRow);
            
            // Open move dialog
            const moveButton = await screen.findByRole('button', { name: /^move$/i });
            await user.click(moveButton);
            
            const moveDialog = await screen.findByRole('dialog');
            expect(within(moveDialog).getByRole('heading', { name: /move items/i })).toBeInTheDocument();
            
            // Select "Sub Folder" as target destination (moving to current folder Root is disabled)
            const subFolderBtn = await within(moveDialog).findByText('Sub Folder');
            await user.click(subFolderBtn);

            // The dialog's confirm button is "Move"
            const confirmMoveButton = within(moveDialog).getByRole('button', { name: 'Move Here' });
            await user.click(confirmMoveButton);

            // Assert API call
            await waitFor(() => {
                expect(api.moveDataroomContent).toHaveBeenCalledWith('dr123', {
                    dataroom_document_ids: ['ddoc1'],
                    dataroom_folder_ids: [],
                    destination_folder_id: 'folder1', // Moving to Sub Folder
                });
            });
            
            // Assert refresh happened (getDataroom is called for root content)
            // It's called on load, when the move dialog opens, and on refresh.
            await waitFor(() => {
                expect(api.getDataroom).toHaveBeenCalledTimes(3);
            });
        });

        it('should remove selected items from the dataroom and refresh', async () => {
            api.removeContentFromDataroom.mockResolvedValue({});
            const user = userEvent.setup();
            renderComponent();

            // Select items
            const docRow = await screen.findByText('Root Document').then(el => el.closest('[data-testid^="draggable-item-"]'));
            await user.click(docRow);
            await user.keyboard('{Meta>}');
            const folderRow = screen.getByText('Sub Folder').closest('[data-testid^="draggable-item-"]');
            await user.click(folderRow);
            await user.keyboard('{/Meta}');
            
            // Click delete button
            const deleteButton = screen.getByRole('button', { name: /^remove$/i });
            await user.click(deleteButton);
            
            // Confirm deletion
            const confirmDialog = await screen.findByRole('dialog', { name: /remove items from dataroom/i });
            const confirmButton = within(confirmDialog).getByRole('button', { name: 'Remove' });
            await user.click(confirmButton);

            // Assert API call
            await waitFor(() => {
                expect(api.removeContentFromDataroom).toHaveBeenCalledWith('dr123', {
                    dataroom_document_ids: ['ddoc1'],
                    dataroom_folder_ids: ['folder1'],
                });
            });
            
            // Assert refresh happened
            await waitFor(() => {
                // Initial call + refresh call
                expect(api.getDataroom).toHaveBeenCalledTimes(2);
            });
        });

        it('should pass destination folder id when adding content to a subfolder', async () => {
            api.addContentToDataroom.mockResolvedValue({});
            const user = userEvent.setup();
            renderComponent();

            // Navigate into a folder
            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            // Open "Add Content" dialog
            const addContentButton = screen.getByRole('button', { name: /add content/i });
            await user.click(addContentButton);

            // In our mocked dialog, click confirm
            const dialog = await screen.findByTestId('mock-add-content-dialog');
            const confirmButton = within(dialog).getByRole('button', { name: 'Confirm' });
            await user.click(confirmButton);

            // Assert API call includes destination folder id
            await waitFor(() => {
                expect(api.addContentToDataroom).toHaveBeenCalledWith('dr123', {
                    document_ids: ['doc_new'],
                    folder_ids: [],
                    destination_folder_id: 'folder1',
                });
            });
        });

       it('should allow adding the same document to multiple locations', async () => {
            api.addContentToDataroom.mockResolvedValue({});
            const user = userEvent.setup();
            renderComponent();

            // 1. Add content to the root
            const addContentButtonRoot = await screen.findByRole('button', { name: /add content/i });
            await user.click(addContentButtonRoot);

            let dialog = await screen.findByTestId('mock-add-content-dialog');
            let confirmButton = within(dialog).getByRole('button', { name: 'Confirm' });
            await user.click(confirmButton);

            // Assert first API call to root
            await waitFor(() => {
                expect(api.addContentToDataroom).toHaveBeenCalledWith('dr123', {
                    document_ids: ['doc_new'],
                    folder_ids: [],
                    destination_folder_id: null,
                });
            });

            // 2. Navigate into a subfolder
            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            // 3. Add the same content to the subfolder
            const addContentButtonSubfolder = screen.getByRole('button', { name: /add content/i });
            await user.click(addContentButtonSubfolder);

            dialog = await screen.findByTestId('mock-add-content-dialog');
            confirmButton = within(dialog).getByRole('button', { name: 'Confirm' });
            await user.click(confirmButton);

            // Assert second API call to subfolder
            await waitFor(() => {
                expect(api.addContentToDataroom).toHaveBeenCalledWith('dr123', {
                    document_ids: ['doc_new'],
                    folder_ids: [],
                    destination_folder_id: 'folder1',
                });
            });

            // Verify two separate calls were made
            expect(api.addContentToDataroom).toHaveBeenCalledTimes(2);
        });

        it('disables folder sync opt-in inside synced folders and keeps AddContentDialog open on error', async () => {
            api.getDataroomFolderContents.mockResolvedValue({
                data: {
                    id: 'folder1',
                    name: 'Sub Folder',
                    is_synced: true,
                    has_synced_ancestor: false,
                    ancestors: [],
                    items: [
                        {
                            id: 'manual_sub',
                            type: 'folder',
                            name: 'Manual Sub',
                            is_synced: false,
                            has_synced_ancestor: true,
                            updated_at: '2023-01-01T12:00:00Z',
                            ancestors: [{ id: 'folder1', name: 'Sub Folder' }],
                        },
                    ],
                    sub_folders: [
                        {
                            id: 'manual_sub',
                            name: 'Manual Sub',
                            is_synced: false,
                            has_synced_ancestor: true,
                            updated_at: '2023-01-01T12:00:00Z',
                            ancestors: [{ id: 'folder1', name: 'Sub Folder' }],
                        },
                    ],
                    documents: [],
                },
            });
            api.addContentToDataroom.mockRejectedValue(new Error('Request failed with status code 400'));

            const user = userEvent.setup();
            renderComponent();

            // At root, folder sync opt-in is allowed
            await user.click(await screen.findByRole('button', { name: /add content/i }));
            let dialog = await screen.findByTestId('mock-add-content-dialog');
            expect(dialog).toHaveAttribute('data-can-sync-folders', 'true');
            await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));

            // Navigate into synced folder
            await user.click(await screen.findByText('Sub Folder'));
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            await user.click(screen.getByRole('button', { name: /add content/i }));
            dialog = await screen.findByTestId('mock-add-content-dialog');
            expect(dialog).toHaveAttribute('data-can-sync-folders', 'false');

            await user.click(within(dialog).getByRole('button', { name: 'Confirm' }));
            await waitFor(() => {
                expect(api.addContentToDataroom).toHaveBeenCalledTimes(1);
            });
            expect(screen.getByTestId('mock-add-content-dialog')).toBeInTheDocument();
            await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));

            // Unsynced subfolder created inside a synced ancestor tree also disallows sync opt-in
            api.getDataroomFolderContents.mockResolvedValueOnce({
                data: {
                    id: 'manual_sub',
                    name: 'Manual Sub',
                    is_synced: false,
                    has_synced_ancestor: true,
                    ancestors: [{ id: 'folder1', name: 'Sub Folder' }],
                    items: [],
                    sub_folders: [],
                    documents: [],
                },
            });
            await user.click(screen.getByText('Manual Sub'));
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('manual_sub');
            });
            await user.click(screen.getAllByRole('button', { name: /add content/i })[0]);
            dialog = await screen.findByTestId('mock-add-content-dialog');
            expect(dialog).toHaveAttribute('data-can-sync-folders', 'false');
        });

        describe('Single Item Actions via Menu', () => {
            it('should rename a document and refresh', async () => {
                api.renameDataroomDocument.mockResolvedValue({});
                const user = userEvent.setup();
                renderComponent();
        
                const docRow = await screen.findByText('Root Document').then(el => el.closest('[data-testid^="draggable-item-"]'));
                const menuTrigger = within(docRow).getByRole('button', { name: /actions for/i });
                await user.click(menuTrigger);
        
                const renameMenuItem = await screen.findByRole('menuitem', { name: /rename/i });
                await user.click(renameMenuItem);
        
                const dialog = await screen.findByRole('dialog', { name: /rename/i });
                const input = within(dialog).getByLabelText('Name');
                await user.clear(input);
                await user.type(input, 'New Document Name.pdf');
                await user.click(within(dialog).getByRole('button', { name: /save|rename/i }));
                
                await waitFor(() => {
                    expect(api.renameDataroomDocument).toHaveBeenCalledWith('ddoc1', 'New Document Name.pdf');
                });
                
                await waitFor(() => {
                    expect(api.getDataroom).toHaveBeenCalledTimes(2); // Initial + refresh
                });
            });
        
            it('should remove a folder and refresh', async () => {
                api.removeContentFromDataroom.mockResolvedValue({});
                const user = userEvent.setup();
                renderComponent();
        
                const folderRow = await screen.findByText('Sub Folder').then(el => el.closest('[data-testid^="draggable-item-"]'));
                const menuTrigger = within(folderRow).getByRole('button', { name: /actions for/i });
                await user.click(menuTrigger);
        
                const deleteMenuItem = await screen.findByRole('menuitem', { name: /remove/i });
                await user.click(deleteMenuItem);
        
                const dialog = await screen.findByRole('dialog', { name: /remove "Sub Folder"\?/i });
                await user.click(within(dialog).getByRole('button', { name: 'Remove' }));
        
                await waitFor(() => {
                    expect(api.removeContentFromDataroom).toHaveBeenCalledWith('dr123', {
                        dataroom_document_ids: [],
                        dataroom_folder_ids: ['folder1'],
                    });
                });
        
                await waitFor(() => {
                    expect(api.getDataroom).toHaveBeenCalledTimes(2);
                });
            });

            it('should unlink a synced root folder via action menu and refresh', async () => {
                api.getDataroom.mockResolvedValue({
                    data: {
                        id: 'dr123',
                        name: 'Test Dataroom',
                        created_at: new Date().toISOString(),
                        items: [
                            {
                                id: 'folder_sync',
                                type: 'folder',
                                name: 'Synced Folder',
                                is_synced: true,
                                is_sync_root: true,
                                source_folder: 'src_1',
                                source_folder_name: 'Synced Folder',
                                source_folder_deleted: false,
                                updated_at: new Date().toISOString(),
                            },
                        ],
                    },
                });
                api.unlinkDataroomFolder.mockResolvedValue({
                    data: { id: 'folder_sync', is_synced: false, is_sync_root: false, source_folder: null },
                });
                const user = userEvent.setup();
                renderComponent();

                const folderRow = await screen.findByText('Synced Folder').then(el => el.closest('[data-testid^="draggable-item-"]'));
                expect(within(folderRow).getByText('Synced')).toBeInTheDocument();
                await user.click(within(folderRow).getByRole('button', { name: /actions for/i }));

                const unlinkMenuItem = await screen.findByRole('menuitem', { name: 'Unlink' });
                await user.click(unlinkMenuItem);

                const dialog = await screen.findByRole('dialog', { name: /unlink "Synced Folder"\?/i });
                await user.click(within(dialog).getByRole('button', { name: 'Unlink' }));

                await waitFor(() => {
                    expect(api.unlinkDataroomFolder).toHaveBeenCalledWith('folder_sync');
                });
                await waitFor(() => {
                    expect(api.getDataroom).toHaveBeenCalledTimes(2);
                });
            });
        });
    });

    describe('Selection and Sorting', () => {
        it('should allow selecting and clearing selection', async () => {
            const user = userEvent.setup();
            renderComponent();
    
            await screen.findByText('Sub Folder');
            await screen.findByText('Root Document');
    
            expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
    
            const folderRow = screen.getByText('Sub Folder').closest('[data-testid^="draggable-item-"]');
            await user.click(folderRow);
            
            expect(await screen.findByText(/1 selected/i)).toBeInTheDocument();
    
            await user.keyboard('{Meta>}');
            const docRow = screen.getByText('Root Document').closest('[data-testid^="draggable-item-"]');
            await user.click(docRow);
            await user.keyboard('{/Meta}');
    
            expect(await screen.findByText(/2 selected/i)).toBeInTheDocument();
    
            const clearButton = screen.getByRole('button', { name: 'Clear Selection' });
            await user.click(clearButton);
    
            expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
        });

        it('should support additive multi-select with meta key', async () => {
            const user = userEvent.setup();
            renderComponent();

            const folderRow = await screen.findByText('Sub Folder').then(el => el.closest('[data-testid^="draggable-item-"]'));
            await user.click(folderRow);
            await user.keyboard('{Meta>}');
            const docRow = screen.getByText('Root Document').closest('[data-testid^="draggable-item-"]');
            await user.click(docRow);
            await user.keyboard('{/Meta}');

            const actionBar = await screen.findByText(/selected/);
            expect(actionBar).toHaveTextContent(/2 selected/i);
        });
    
        it('should open move dialog when move is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();
    
            const folderRow = await screen.findByText('Sub Folder').then(el => el.closest('[data-testid^="draggable-item-"]'));
            await user.click(folderRow);
    
            const moveButton = await screen.findByRole('button', { name: /^move$/i });
            await user.click(moveButton);
    
            expect(await screen.findByRole('heading', { name: /move items/i })).toBeInTheDocument();
        });
    
        it('should sort items by name', async () => {
            const user = userEvent.setup();
            const mockData = {
                ...mockDataroomRoot,
                items: [
                    { id: 'f2', name: 'B Folder', updated_at: '2023-01-01T12:00:00Z', type: 'folder', position: 2 },
                    { id: 'f1', name: 'A Folder', updated_at: '2023-01-02T12:00:00Z', type: 'folder', position: 1 },
                ],
                folders: [
                    { id: 'f2', name: 'B Folder', updated_at: '2023-01-01T12:00:00Z', type: 'folder', position: 2 },
                    { id: 'f1', name: 'A Folder', updated_at: '2023-01-02T12:00:00Z', type: 'folder', position: 1 },
                ],
                documents: [],
            };
            api.getDataroom.mockResolvedValue({ data: mockData });
            renderComponent();
    
            await screen.findByText('A Folder');
            
            let listItems = screen.getAllByTestId(/draggable-item-/);
            // Default sort is name ascending, folders first
            expect(within(listItems[0]).getByText('A Folder')).toBeInTheDocument();
            expect(within(listItems[1]).getByText('B Folder')).toBeInTheDocument();

            // Find the "Name" column header, which is a button, and click it to reverse the sort
            const nameHeaderButton = screen.getByRole('button', { name: /Name/i });
            await user.click(nameHeaderButton);
            await user.click(nameHeaderButton);

            listItems = screen.getAllByTestId(/draggable-item-/);
            expect(within(listItems[0]).getByText('B Folder')).toBeInTheDocument();
            expect(within(listItems[1]).getByText('A Folder')).toBeInTheDocument();
        });
    });

    describe('Links and Permissions Tab', () => {
        const mockLinks = [
            { id: 'link1', name: 'Test Link', slug: 'slug1', is_active: true, view_count: 5, created_at: '2023-01-01T12:00:00Z', last_viewed_at: null, recent_view_sessions: [], dataroom_settings: [] },
        ];
        const mockViewSessionsPage1 = {
            count: 12,
            next: 'http://localhost/?page=2',
            previous: null,
            results: Array(10).fill(0).map((_, i) => ({ id: `v${i}`, viewer_email: `test${i}@example.com`, viewed_at: '2023-01-02T12:00:00Z', duration_seconds: 60, share_link_name: 'Test Link' })),
        };
        const mockViewSessionsPage2 = {
            count: 12,
            next: null,
            previous: 'http://localhost/?page=1',
            results: Array(2).fill(0).map((_, i) => ({ id: `v1${i}`, viewer_email: `test1${i}@example.com`, viewed_at: '2023-01-03T12:00:00Z', duration_seconds: 30, share_link_name: 'Test Link' })),
        };

        beforeEach(() => {
            api.getShareLinksForDataroom.mockResolvedValue({ data: mockLinks });
            api.getDataroomViewSessions
                .mockResolvedValueOnce({ data: mockViewSessionsPage1 })
                .mockResolvedValueOnce({ data: mockViewSessionsPage2 });
            api.deleteShareLink.mockResolvedValue({});
        });

        it('fetches and displays links and view sessions when tab is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            const linksTable = (await screen.findByRole('columnheader', { name: /settings/i })).closest('table');
            expect(within(linksTable).getByText('Test Link')).toBeInTheDocument();

            const viewsTable = (await screen.findByRole('columnheader', { name: /visitor/i })).closest('table');
            expect(within(viewsTable).getByText('test0@example.com')).toBeInTheDocument();

            expect(api.getShareLinksForDataroom).toHaveBeenCalledWith('dr123');
            expect(api.getDataroomViewSessions).toHaveBeenCalledWith('dr123', 1);
            expect(api.getDataroomStats).toHaveBeenCalledWith('dr123');
            expect(await screen.findByText('Number of visits')).toBeInTheDocument();
            expect(await screen.findByText('Unique visitors')).toBeInTheDocument();
        });

        it('should toggle dataroom Q&A and persist it', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: { ...mockDataroomRoot, enable_qna: true },
            });
            api.updateDataroomBranding.mockResolvedValue({
                data: { ...mockDataroomRoot, enable_qna: false },
            });
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const settingsTab = await screen.findByRole('tab', { name: /settings/i });
            await user.click(settingsTab);

            const qnaSwitch = await screen.findByRole('switch', { name: /enable q&a/i });
            await user.click(qnaSwitch);

            await waitFor(() => {
                expect(api.updateDataroomBranding).toHaveBeenCalledWith('dr123', { enableQna: false });
            });
        });

        it('should restore the previous dataroom Q&A value when saving fails', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: { ...mockDataroomRoot, enable_qna: true },
            });
            api.updateDataroomBranding.mockRejectedValue(new Error('nope'));
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const settingsTab = await screen.findByRole('tab', { name: /settings/i });
            await user.click(settingsTab);

            const qnaSwitch = await screen.findByRole('switch', { name: /enable q&a/i });
            expect(qnaSwitch).toBeChecked();
            await user.click(qnaSwitch);

            await waitFor(() => {
                expect(api.updateDataroomBranding).toHaveBeenCalledWith('dr123', { enableQna: false });
            });
            await waitFor(() => {
                expect(qnaSwitch).toBeChecked();
            });
            expect(qnaSwitch).toBeEnabled();
        });

        it('should disable the link-level Q&A switch when the dataroom has Q&A off', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: { ...mockDataroomRoot, enable_qna: false },
            });
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            const createLinkButton = await screen.findByRole('button', { name: /create link/i });
            await user.click(createLinkButton);

            expect(await screen.findByText('Create New Link')).toBeInTheDocument();
            await user.click(screen.getByRole('button', { name: /advanced settings/i }));
            const qnaSwitch = screen.getByRole('switch', { name: /enable q&a/i });
            expect(qnaSwitch).toBeDisabled();
            expect(screen.getByText('Q&A is disabled for this dataroom.')).toBeInTheDocument();
        });

        it('should open the link sheet when "Create Link" is clicked', async () => {
            const user = userEvent.setup();
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            const createLinkButton = await screen.findByRole('button', { name: /create link/i });
            await user.click(createLinkButton);

            expect(await screen.findByText('Create New Link')).toBeInTheDocument();
        });

        it('should delete a link after confirmation and refresh the list', async () => {
            const user = userEvent.setup();
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            const linksTable = (await screen.findByRole('columnheader', { name: /settings/i })).closest('table');
            const row = within(linksTable).getByText('Test Link').closest('tr');
            const actionCell = within(row).getAllByRole('cell').pop();
            const dropdownTrigger = within(actionCell).getByRole('button');
            await user.click(dropdownTrigger);          

            const deleteOption = await screen.findByText('Delete');
            await user.click(deleteOption);

            const confirmDialog = await screen.findByRole('dialog', { name: /delete share link/i });
            const confirmButton = within(confirmDialog).getByRole('button', { name: 'Delete' });
            await user.click(confirmButton);

            await waitFor(() => {
                expect(api.deleteShareLink).toHaveBeenCalledWith('link1');
                expect(api.getShareLinksForDataroom).toHaveBeenCalledTimes(2);
            });
        });

        it('should open the manage permissions dialog', async () => {
            const user = userEvent.setup();
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            const linksTable = (await screen.findByRole('columnheader', { name: /settings/i })).closest('table');
            const row = within(linksTable).getByText('Test Link').closest('tr');

            const actionCell = within(row).getAllByRole('cell').pop();
            const dropdownTrigger = within(actionCell).getByRole('button');
            await user.click(dropdownTrigger);          

            const permissionsOption = await screen.findByText('Manage Permissions');
            await user.click(permissionsOption);

            expect(await screen.findByRole('dialog', { name: /manage permissions for/i })).toBeInTheDocument();
        });

        it('should paginate through view sessions', async () => {
            const user = userEvent.setup();
            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const linksTab = await screen.findByRole('tab', { name: /links|share links/i });
            await user.click(linksTab);

            expect(await screen.findByText('test0@example.com')).toBeInTheDocument();
            expect(screen.queryByText('test10@example.com')).not.toBeInTheDocument();

            const nextPageButton = screen.getByRole('button', { name: /next page/i });
            await user.click(nextPageButton);

            await waitFor(() => {
                expect(api.getDataroomViewSessions).toHaveBeenCalledWith('dr123', 2);
            });

            expect(await screen.findByText('test10@example.com')).toBeInTheDocument();
            expect(screen.queryByText('test0@example.com')).not.toBeInTheDocument();
        });
    });

    describe('Direct Uploads', () => {
        beforeEach(() => {
            api.ensureDataroomFolderPaths.mockResolvedValue({
                data: {
                    detail: "Folder structure ensured successfully.",
                    path_mappings: { 'UploadedFolder': 'UploadedFolder' }
                }
            });
            api.uploadDataroomDocument.mockResolvedValue({ data: { id: 'ddoc_new' } });
        });

        it('should show the Upload options and handle file selection and folder selection upload', async () => {
            const { container } = renderComponent();

            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            const fileInput = container.querySelector('input[type="file"][multiple]');
            const folderInput = container.querySelector('input[webkitdirectory]');

            expect(fileInput).toBeInTheDocument();
            expect(folderInput).toBeInTheDocument();

            const file = new File(['hello'], 'hello.txt', { type: 'text/plain' });
            
            const { fireEvent } = await import('@testing-library/react');
            fireEvent.change(fileInput, {
                target: { files: [file] }
            });

            await waitFor(() => {
                expect(api.uploadDataroomDocument).toHaveBeenCalledTimes(1);
            });
            expect(api.uploadDataroomDocument).toHaveBeenCalledWith(
                'dr123',
                file,
                null,
                'hello.txt',
                expect.any(Function)
            );
        });

        it('should handle folder upload with conflict-resolved path mappings', async () => {
            api.ensureDataroomFolderPaths.mockResolvedValue({
                data: {
                    detail: "Folder structure ensured successfully.",
                    path_mappings: { 'UploadedFolder': 'UploadedFolder (1)' }
                }
            });

            const { container } = renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();
            const folderInput = container.querySelector('input[webkitdirectory]');

            const file = new File(['hello'], 'hello.txt', { type: 'text/plain' });
            Object.defineProperty(file, 'webkitRelativePath', {
                value: 'UploadedFolder/Subfolder/hello.txt',
                writable: false
            });

            const { fireEvent } = await import('@testing-library/react');
            fireEvent.change(folderInput, {
                target: { files: [file] }
            });

            await waitFor(() => {
                expect(api.ensureDataroomFolderPaths).toHaveBeenCalledWith(
                    'dr123',
                    ['UploadedFolder/Subfolder'],
                    null
                );
                expect(api.uploadDataroomDocument).toHaveBeenCalledTimes(1);
            });

            expect(api.uploadDataroomDocument).toHaveBeenCalledWith(
                'dr123',
                file,
                null,
                'UploadedFolder (1)/Subfolder/hello.txt',
                expect.any(Function)
            );
        });

        it('should handle file upload defensively when currentDataroomFolder.ancestors is null', async () => {
            const user = userEvent.setup();
            
            // Mock subfolder contents with ancestors as null
            api.getDataroomFolderContents.mockResolvedValue({
                data: {
                    id: 'folder1',
                    name: 'Sub Folder',
                    ancestors: null,
                    items: [],
                    sub_folders: [],
                    documents: []
                }
            });

            const { container } = renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Navigate to Sub Folder
            const folderItem = await screen.findByText('Sub Folder');
            await user.click(folderItem);

            // Wait for navigation and mock API call
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            // Trigger file upload in the subfolder
            const fileInput = container.querySelector('input[type="file"][multiple]');
            const file = new File(['hello'], 'hello.txt', { type: 'text/plain' });

            const { fireEvent } = await import('@testing-library/react');
            fireEvent.change(fileInput, {
                target: { files: [file] }
            });

            await waitFor(() => {
                expect(api.uploadDataroomDocument).toHaveBeenCalledTimes(1);
            });

            expect(api.uploadDataroomDocument).toHaveBeenCalledWith(
                'dr123',
                file,
                'folder1',
                'Sub Folder/hello.txt',
                expect.any(Function)
            );
        });

        it('renders and saves storage quota settings', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_quota_mb: 500,
                    storage_used_bytes: 104857600, // 100 MB
                }
            });
            api.updateDataroomBranding.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_quota_mb: 1000,
                    storage_used_bytes: 104857600,
                }
            });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Switch to Settings tab
            const settingsTab = screen.getByRole('tab', { name: 'Settings' });
            await user.click(settingsTab);

            // Check Storage & Quota section
            expect(await screen.findByText('Storage & Quota')).toBeInTheDocument();
            expect(screen.getByText(/100 MB \/ 500 MB/)).toBeInTheDocument();

            // Update storage quota input
            const quotaInput = screen.getByLabelText('Storage Quota (MB)');
            expect(quotaInput).toHaveValue(500);

            await user.clear(quotaInput);
            await user.type(quotaInput, '1000');

            const storageHeading = screen.getByText('Storage & Quota');
            const storageSection = storageHeading.closest('div.pb-6');
            const saveButton = within(storageSection).getByRole('button', { name: 'Save Changes' });
            await user.click(saveButton);

            await waitFor(() => {
                expect(api.updateDataroomBranding).toHaveBeenCalledWith(
                    'dr123',
                    expect.objectContaining({ storageQuotaMb: 1000 })
                );
            });
        });

        it('disables Save button and prevents submit when storage quota input is cleared', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 2,
                    storage_quota_mb: 500,
                    storage_used_bytes: 104857600,
                }
            });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Switch to Settings tab
            const settingsTab = screen.getByRole('tab', { name: 'Settings' });
            await user.click(settingsTab);

            // Update storage quota input to empty string
            const quotaInput = screen.getByLabelText('Storage Quota (MB)');
            expect(quotaInput).toHaveValue(500);

            await user.clear(quotaInput);
            expect(quotaInput).toHaveValue(null);

            const storageHeading = screen.getByText('Storage & Quota');
            const storageSection = storageHeading.closest('div.pb-6');
            const saveButton = within(storageSection).getByRole('button', { name: 'Save Changes' });

            // Save button MUST be disabled when empty
            expect(saveButton).toBeDisabled();
        });

        it('shows legacy storage upgrade banner for v1 dataroom and handles upgrade', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 1,
                }
            });
            api.upgradeDataroomStorage.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 2,
                }
            });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Switch to Settings tab
            const settingsTab = screen.getByRole('tab', { name: 'Settings' });
            await user.click(settingsTab);

            // Check legacy storage upgrade banner is displayed
            expect(await screen.findByText('Legacy User-Scoped Storage (v1)')).toBeInTheDocument();
            const upgradeButton = screen.getByRole('button', { name: 'Upgrade to Org-Scoped Storage' });
            expect(upgradeButton).toBeInTheDocument();

            await user.click(upgradeButton);

            // Confirm in dialog
            expect(await screen.findByText('Upgrade Storage Architecture?')).toBeInTheDocument();
            const dialog = screen.getByRole('dialog');
            const confirmBtn = within(dialog).getByRole('button', { name: 'Upgrade to Org-Scoped Storage' });
            await user.click(confirmBtn);

            await waitFor(() => {
                expect(api.upgradeDataroomStorage).toHaveBeenCalledWith('dr123');
            });
        });
    });

    describe('Branding and Banners Settings', () => {
        it('renders logo mode and banner mode options and allows switching modes', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 2,
                    logo_mode: 'org',
                    banner_mode: 'single',
                }
            });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Switch to Settings tab
            const settingsTab = screen.getByRole('tab', { name: 'Settings' });
            await user.click(settingsTab);

            // Verify Logo Mode buttons are rendered (No Logo is omitted)
            expect(await screen.findByText('Logo Mode')).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'Organization Default' })).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'Custom for Dataroom' })).toBeInTheDocument();
            expect(screen.queryByRole('button', { name: 'No Logo' })).not.toBeInTheDocument();

            // Verify Banner Mode buttons are rendered
            expect(screen.getByText('Banner Mode')).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'Single Banner' })).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'Banner Gallery' })).toBeInTheDocument();
            expect(screen.getByRole('button', { name: 'No Banner' })).toBeInTheDocument();

            // Switch Banner Mode to "Banner Gallery"
            const galleryBtn = screen.getByRole('button', { name: 'Banner Gallery' });
            await user.click(galleryBtn);

            // Banner gallery manager is displayed with empty state
            expect(await screen.findByText('No banner images uploaded yet.')).toBeInTheDocument();

            // Switch Banner Mode to "No Banner"
            const noBannerBtn = screen.getByRole('button', { name: 'No Banner' });
            await user.click(noBannerBtn);

            expect(screen.getByText('Banner is disabled. Viewers will navigate directly to folder and file listings without a top banner.')).toBeInTheDocument();
        });

        it('renders banner gallery in internal document list when banner_mode is gallery', async () => {
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 2,
                    banner_mode: 'gallery',
                    banner_images: [
                        { id: 'b1', image: 'https://example.com/slide1.jpg', caption: 'Internal Gallery Slide 1', position: 0 },
                        { id: 'b2', image: 'https://example.com/slide2.jpg', caption: 'Internal Gallery Slide 2', position: 1 },
                    ]
                }
            });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Active tab defaults to "documents" (internal list)
            expect(screen.getByRole('tab', { name: 'Documents' })).toHaveAttribute('data-state', 'active');

            // Interactive banner gallery is rendered at the top of the internal page
            expect(await screen.findByRole('region', { name: 'Interactive banner gallery' })).toBeInTheDocument();
            expect(screen.getAllByText('Internal Gallery Slide 1')[0]).toBeInTheDocument();
        });

        it('removes top banner gallery after deleting the last gallery image', async () => {
            const user = userEvent.setup();
            api.getDataroom.mockResolvedValue({
                data: {
                    ...mockDataroomRoot,
                    created_by: 'u1',
                    storage_version: 2,
                    banner_mode: 'gallery',
                    banner_images: [
                        { id: 'b1', image: 'https://example.com/slide1.jpg', caption: 'Only Slide', position: 0 },
                    ]
                }
            });
            api.getDataroomBannerImages
                .mockResolvedValueOnce({
                    data: [
                        { id: 'b1', image: 'https://example.com/slide1.jpg', caption: 'Only Slide', position: 0 },
                    ]
                })
                .mockResolvedValueOnce({
                    data: []
                });
            api.deleteDataroomBannerImage.mockResolvedValueOnce({ data: {} });

            renderComponent();
            expect(await screen.findByRole('heading', { name: 'Test Dataroom' })).toBeInTheDocument();

            // Initially, the top banner is rendered
            expect(await screen.findByAltText('Only Slide')).toBeInTheDocument();

            // Switch to Settings tab
            const settingsTab = screen.getByRole('tab', { name: 'Settings' });
            await user.click(settingsTab);

            // Find and click delete button for banner image 1
            const deleteButton = await screen.findByRole('button', { name: 'Delete banner image 1' });
            await user.click(deleteButton);

            // Confirm delete in the modal
            const confirmDeleteButton = screen.getAllByRole('button', { name: 'Delete' }).find(
                (b) => b.getAttribute('type') === 'button'
            );
            await user.click(confirmDeleteButton);

            // Switch back to Documents tab
            const documentsTab = screen.getByRole('tab', { name: 'Documents' });
            await user.click(documentsTab);

            // The banner should no longer be rendered
            expect(screen.queryByAltText('Only Slide')).not.toBeInTheDocument();
        });
    });

    describe('Silent Upload Refresh, Instant Insert & Locate', () => {
        let originalScrollIntoView;

        beforeEach(() => {
            mockLocateRequest = null;
            mockRequestLocateItem.mockClear();
            mockClearLocateRequest.mockClear();
            mockUpdateUpload.mockClear();
            originalScrollIntoView = Element.prototype.scrollIntoView;
            Element.prototype.scrollIntoView = vi.fn(() => Promise.resolve());
        });

        afterEach(() => {
            mockLocateRequest = null;
            Element.prototype.scrollIntoView = originalScrollIntoView;
        });

        it('inserts completed dataroom uploads immediately without skeleton flicker and highlights them', async () => {
            let resolveFast;
            let resolveSlow;
            let resolveSilentRefresh;

            const fastItem = {
                id: 'ddoc_fast',
                document_id: 'doc_fast',
                name: 'Fast Deck.pdf',
                document_type: 'pdf',
                file_size: 2048,
                updated_at: '2026-01-02T10:00:00Z',
                folder: null,
            };
            const slowItem = {
                id: 'ddoc_slow',
                document_id: 'doc_slow',
                name: 'Slow Financials.pdf',
                document_type: 'pdf',
                file_size: 4096,
                updated_at: '2026-01-02T10:01:00Z',
                folder: null,
            };

            api.getDataroom
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockImplementationOnce(
                    () => new Promise((resolve) => { resolveSilentRefresh = resolve; })
                );

            api.uploadDataroomDocument
                .mockImplementationOnce(() => new Promise((resolve) => { resolveFast = resolve; }))
                .mockImplementationOnce(() => new Promise((resolve) => { resolveSlow = resolve; }));

            const { container } = renderComponent();
            expect(await screen.findByText('Root Document')).toBeInTheDocument();

            const fileInput = container.querySelector('input[type="file"][multiple]');
            fireEvent.change(fileInput, {
                target: {
                    files: [
                        new File(['fast'], 'Fast Deck.pdf', { type: 'application/pdf' }),
                        new File(['slow'], 'Slow Financials.pdf', { type: 'application/pdf' }),
                    ],
                },
            });

            resolveFast({ status: 202, data: fastItem });

            expect(await screen.findByText('Fast Deck.pdf')).toBeInTheDocument();
            // Existing item stayed visible with no skeleton flash
            expect(screen.getByText('Root Document')).toBeInTheDocument();
            expect(screen.queryByText('Slow Financials.pdf')).not.toBeInTheDocument();

            await waitFor(() => {
                expect(screen.getByTestId('draggable-item-ddoc_fast')).toHaveAttribute('data-highlighted', 'true');
            });
            expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
            expect(mockUpdateUpload).toHaveBeenCalledWith(
                'upload-1',
                expect.objectContaining({
                    status: 'complete',
                    itemId: 'ddoc_fast',
                    documentId: 'doc_fast',
                    documentName: 'Fast Deck.pdf',
                    scope: 'dataroom',
                    dataroomId: 'dr123',
                    folderId: null,
                })
            );

            resolveSlow({ status: 202, data: slowItem });
            expect(await screen.findByText('Slow Financials.pdf')).toBeInTheDocument();
            expect(screen.getByText('Root Document')).toBeInTheDocument();
            expect(screen.getByTestId('draggable-item-ddoc_slow')).toHaveAttribute('data-highlighted', 'true');

            resolveSilentRefresh({
                data: {
                    ...mockDataroomRoot,
                    items: [
                        ...mockDataroomRoot.items,
                        { ...fastItem, type: 'document' },
                        { ...slowItem, type: 'document' },
                    ],
                },
            });

            await waitFor(() => {
                expect(api.getDataroom).toHaveBeenCalledTimes(2);
            });
            expect(screen.getByText('Root Document')).toBeInTheDocument();
            expect(screen.getByText('Fast Deck.pdf')).toBeInTheDocument();
            expect(screen.getByText('Slow Financials.pdf')).toBeInTheDocument();
        });

        it('handles dataroom locateRequest by switching back to Documents tab, highlighting, and focusing the row', async () => {
            updateGlobalSearchParams(new URLSearchParams({ tab: 'settings' }));
            mockLocateRequest = {
                id: 'ddoc1',
                type: 'document',
                scope: 'dataroom',
                dataroomId: 'dr123',
                folderId: null,
                nonce: 'locate-nonce-1',
            };

            renderComponent();

            const locatedRow = await screen.findByTestId('draggable-item-ddoc1');
            await waitFor(() => {
                expect(locatedRow).toHaveAttribute('data-highlighted', 'true');
            });
            expect(Element.prototype.scrollIntoView).toHaveBeenCalled();
            expect(within(locatedRow).getByRole('button', { name: 'Root Document' })).toHaveFocus();
            expect(mockClearLocateRequest).toHaveBeenCalledWith('locate-nonce-1');
        });

        it('clears isLoading when a silent refresh supersedes a pending normal fetch', async () => {
            let resolveUpload;
            let resolveRootNormalFetch;
            let resolveRootSilentFetch;

            api.getDataroom
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockImplementationOnce(() => new Promise((resolve) => { resolveRootNormalFetch = resolve; }))
                .mockImplementationOnce(() => new Promise((resolve) => { resolveRootSilentFetch = resolve; }));

            api.getDataroomFolderContents.mockResolvedValueOnce({
                data: { id: 'folder1', name: 'Sub Folder', parent: null, ancestors: [], items: [] },
            });

            api.uploadDataroomDocument.mockImplementationOnce(
                () => new Promise((resolve) => { resolveUpload = resolve; })
            );

            const { container } = renderComponent();
            expect(await screen.findByText('Root Document')).toBeInTheDocument();

            // Start root upload
            const fileInput = container.querySelector('input[type="file"][multiple]');
            fireEvent.change(fileInput, {
                target: { files: [new File(['body'], 'Async.pdf', { type: 'application/pdf' })] },
            });

            // Enter subfolder, then immediately return to root while normal fetch is pending
            fireEvent.click(screen.getByRole('button', { name: 'Sub Folder' }));
            await waitFor(() => {
                expect(api.getDataroomFolderContents).toHaveBeenCalledWith('folder1');
            });

            updateGlobalSearchParams(new URLSearchParams());
            await waitFor(() => {
                expect(api.getDataroom).toHaveBeenCalledTimes(3);
            });

            // Complete root upload while normal root fetch is still pending -> silent fetch supersedes it
            resolveUpload({
                status: 202,
                data: { id: 'ddoc_async', document_id: 'doc_async', name: 'Async.pdf', folder: null },
            });
            await waitFor(() => {
                expect(api.getDataroom).toHaveBeenCalledTimes(4);
            });

            resolveRootSilentFetch({
                data: {
                    ...mockDataroomRoot,
                    items: [
                        ...mockDataroomRoot.items,
                        { id: 'ddoc_async', type: 'document', document_id: 'doc_async', name: 'Async.pdf' },
                    ],
                },
            });
            resolveRootNormalFetch({ data: mockDataroomRoot });

            expect(await screen.findByText('Async.pdf')).toBeInTheDocument();
            expect(screen.getByText('Root Document')).toBeInTheDocument();
        });

        it('preserves a locally inserted dataroom upload when an older silent refresh snapshot resolves', async () => {
            let resolveBatchA;
            let resolveBatchARefresh;
            let resolveBatchBFast;
            let resolveBatchBSlow;

            const itemA = { id: 'ddoc_a', document_id: 'doc_a', name: 'Room A.pdf', folder: null };
            const itemBFast = { id: 'ddoc_b_fast', document_id: 'doc_b_fast', name: 'Room B Fast.pdf', folder: null };
            const itemBSlow = { id: 'ddoc_b_slow', document_id: 'doc_b_slow', name: 'Room B Slow.pdf', folder: null };

            api.getDataroom
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchARefresh = resolve; }))
                .mockResolvedValueOnce({
                    data: {
                        ...mockDataroomRoot,
                        items: [
                            ...mockDataroomRoot.items,
                            { ...itemA, type: 'document' },
                            { ...itemBFast, type: 'document' },
                            { ...itemBSlow, type: 'document' },
                        ],
                    },
                });

            api.uploadDataroomDocument
                .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchA = resolve; }))
                .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchBFast = resolve; }))
                .mockImplementationOnce(() => new Promise((resolve) => { resolveBatchBSlow = resolve; }));

            const { container } = renderComponent();
            expect(await screen.findByText('Root Document')).toBeInTheDocument();

            const fileInput = container.querySelector('input[type="file"][multiple]');
            fireEvent.change(fileInput, {
                target: { files: [new File(['a'], 'Room A.pdf', { type: 'application/pdf' })] },
            });
            resolveBatchA({ status: 202, data: itemA });
            await waitFor(() => {
                expect(api.getDataroom).toHaveBeenCalledTimes(2);
            });

            fireEvent.change(fileInput, {
                target: {
                    files: [
                        new File(['b1'], 'Room B Fast.pdf', { type: 'application/pdf' }),
                        new File(['b2'], 'Room B Slow.pdf', { type: 'application/pdf' }),
                    ],
                },
            });
            resolveBatchBFast({ status: 202, data: itemBFast });
            expect(await screen.findByText('Room B Fast.pdf')).toBeInTheDocument();

            // Older refresh from batch A returns without itemBFast (plus a server marker proving it applied)
            const serverSibling = {
                id: 'ddoc_server_sibling',
                type: 'document',
                document_id: 'doc_server_sibling',
                name: 'Room Server Sibling.pdf',
            };
            resolveBatchARefresh({
                data: {
                    ...mockDataroomRoot,
                    items: [...mockDataroomRoot.items, { ...itemA, type: 'document' }, serverSibling],
                },
            });

            expect(await screen.findByText('Room Server Sibling.pdf')).toBeInTheDocument();
            expect(screen.getByText('Room A.pdf')).toBeInTheDocument();
            expect(screen.getByText('Room B Fast.pdf')).toBeInTheDocument();

            resolveBatchBSlow({ status: 202, data: itemBSlow });
            expect(await screen.findByText('Room B Slow.pdf')).toBeInTheDocument();
        });

        it('refreshes dataroom content once before discarding a missing locate target', async () => {
            const lateItem = {
                id: 'ddoc_late',
                type: 'document',
                document_id: 'doc_late',
                name: 'Late Dataroom File.pdf',
                updated_at: '2026-01-02T10:00:00Z',
            };

            api.getDataroom
                .mockResolvedValueOnce({ data: mockDataroomRoot })
                .mockResolvedValueOnce({
                    data: {
                        ...mockDataroomRoot,
                        items: [...mockDataroomRoot.items, lateItem],
                    },
                });

            mockLocateRequest = {
                id: 'ddoc_late',
                type: 'document',
                scope: 'dataroom',
                dataroomId: 'dr123',
                folderId: null,
                nonce: 'locate-missing-nonce',
            };

            renderComponent();

            const locatedRow = await screen.findByTestId('draggable-item-ddoc_late');
            await waitFor(() => {
                expect(locatedRow).toHaveAttribute('data-highlighted', 'true');
            });
            expect(api.getDataroom).toHaveBeenCalledTimes(2);
            expect(within(locatedRow).getByRole('button', { name: 'Late Dataroom File.pdf' })).toHaveFocus();
            expect(mockClearLocateRequest).toHaveBeenCalledWith('locate-missing-nonce');
        });
    });
});
