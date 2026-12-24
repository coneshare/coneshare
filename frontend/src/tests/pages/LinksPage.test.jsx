import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { LinksPage } from '../../pages/LinksPage';
import * as api from '../../services/api';
import { toast } from 'sonner';
import '../../i18n';

vi.mock('../../services/api', () => ({
  getPersonalManagedLinks: vi.fn(),
  updateShareLink: vi.fn(),
  deleteShareLink: vi.fn(),
}));

vi.mock('../../components/links/LinkSheet', () => ({
  LinkSheet: ({ isOpen, currentLink, document: doc }) =>
    isOpen ? (
      <div data-testid="link-sheet" data-download-only={String(Boolean(doc?.download_only))}>
        Editing {currentLink?.name}
      </div>
    ) : null,
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

const mockLinks = [
  {
    id: 'link-1',
    name: 'Investor Pitch',
    slug: 'pitch-2026',
    target_type: 'document',
    target_id: 'doc-1',
    target_name: 'Pitch Deck.pdf',
    document_type: 'pdf',
    document_download_only: true,
    created_at: '2026-08-01T10:00:00Z',
    updated_at: '2026-08-02T10:00:00Z',
    expires_at: '2026-12-31T00:00:00Z',
    is_active: true,
    is_expired: false,
    status: 'active',
    has_password: true,
    requires_email: true,
    allow_download: true,
    enable_qna: true,
    enable_watermark: true,
    require_nda: false,
    view_count: 12,
    last_viewed_at: '2026-08-03T11:00:00Z',
    can_edit: true,
  },
  {
    id: 'link-2',
    name: 'Read-Only Collab Room',
    slug: 'collab-room',
    target_type: 'dataroom',
    target_id: 'room-1',
    target_name: 'Series A Room',
    dataroom_enable_qna: true,
    created_at: '2026-07-20T10:00:00Z',
    updated_at: '2026-07-21T10:00:00Z',
    expires_at: null,
    is_active: false,
    is_expired: false,
    status: 'revoked',
    has_password: false,
    requires_email: false,
    allow_download: true,
    enable_qna: false,
    enable_watermark: false,
    require_nda: true,
    view_count: 0,
    last_viewed_at: null,
    can_edit: false,
  },
];

const mockResponse = {
  data: {
    count: 2,
    total_pages: 1,
    results: mockLinks,
    metrics: {
      total_links: 2,
      active_links: 1,
      document_links: 1,
      dataroom_links: 1,
    },
  },
};

function renderPage(initialPath = '/links') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <Routes>
        <Route path="/links" element={<LinksPage />} />
        <Route path="/documents/:documentId/links/:linkId" element={<div>Doc Analytics</div>} />
        <Route path="/links/:linkId/analytics" element={<div>Room Analytics</div>} />
      </Routes>
    </MemoryRouter>
  );
}

describe('LinksPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getPersonalManagedLinks.mockResolvedValue(mockResponse);
    api.updateShareLink.mockResolvedValue({ data: {} });
    api.deleteShareLink.mockResolvedValue({});
  });

  it('renders KPI cards and personal links including inactive and zero-view links', async () => {
    renderPage();

    expect(await screen.findByText('My Share Links')).toBeInTheDocument();
    const table = screen.getByRole('table');
    expect(within(table).getByText('Investor Pitch')).toBeInTheDocument();
    expect(within(table).getByText('Pitch Deck.pdf')).toBeInTheDocument();
    expect(within(table).getByText('Read-Only Collab Room')).toBeInTheDocument();
    expect(within(table).getByText('Series A Room')).toBeInTheDocument();
    expect(within(table).getByText('Active')).toBeInTheDocument();
    expect(within(table).getByText('Inactive')).toBeInTheDocument();
  });

  it('passes target_type, status, and expiration filters to the API', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Investor Pitch');

    await user.selectOptions(screen.getByLabelText('All Types'), 'document');
    await waitFor(() => {
      expect(api.getPersonalManagedLinks).toHaveBeenLastCalledWith(
        expect.objectContaining({ target_type: 'document', page: 1 })
      );
    });

    await user.selectOptions(screen.getByLabelText('All Statuses'), 'revoked');
    await waitFor(() => {
      expect(api.getPersonalManagedLinks).toHaveBeenLastCalledWith(
        expect.objectContaining({ status: 'revoked', page: 1 })
      );
    });

    await user.selectOptions(screen.getByLabelText('All Expirations'), 'expiring_soon');
    await waitFor(() => {
      expect(api.getPersonalManagedLinks).toHaveBeenLastCalledWith(
        expect.objectContaining({ expiration: 'expiring_soon', page: 1 })
      );
    });
  });

  it('opens LinkSheet for editable links and hides mutation actions for read-only links', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Investor Pitch');

    // Editable link shows Edit Settings, Deactivate Link, Delete Link
    const actionButtons = screen.getAllByRole('button', { name: 'Actions' });
    await user.click(actionButtons[0]);
    expect(screen.getByText('Edit Settings')).toBeInTheDocument();
    expect(screen.getByText('Deactivate Link')).toBeInTheDocument();
    expect(screen.getByText('Delete link')).toBeInTheDocument();

    await user.click(screen.getByText('Edit Settings'));
    const sheet = screen.getByTestId('link-sheet');
    expect(sheet).toHaveTextContent('Editing Investor Pitch');
    expect(sheet).toHaveAttribute('data-download-only', 'true');
  });

  it('hides mutation actions for read-only collaborator links', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Read-Only Collab Room');
    const actionButtons = screen.getAllByRole('button', { name: 'Actions' });
    await user.click(actionButtons[1]);
    expect(screen.queryByText('Edit Settings')).not.toBeInTheDocument();
    expect(screen.queryByText('Activate Link')).not.toBeInTheDocument();
    expect(screen.queryByText('Delete link')).not.toBeInTheDocument();
    expect(screen.getByText('View Analytics')).toBeInTheDocument();
  });

  it('toggles link activation and deletes link after confirmation', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Investor Pitch');

    // Deactivate
    const actionButtons = screen.getAllByRole('button', { name: 'Actions' });
    await user.click(actionButtons[0]);
    await user.click(screen.getByText('Deactivate Link'));

    await waitFor(() => {
      expect(api.updateShareLink).toHaveBeenCalledWith('link-1', { is_active: false });
      expect(toast.success).toHaveBeenCalled();
    });

    // Wait for refreshed rows and re-query action button before deleting
    await screen.findByText('Investor Pitch');
    const refreshedActionButtons = await screen.findAllByRole('button', { name: 'Actions' });
    await user.click(refreshedActionButtons[0]);
    await user.click(screen.getByText('Delete link'));
    await user.click(screen.getByRole('button', { name: 'Delete' }));

    await waitFor(() => {
      expect(api.deleteShareLink).toHaveBeenCalledWith('link-1');
    });
  });

  it('navigates to analytics for document and dataroom links', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Investor Pitch');
    await user.click(screen.getByText('Investor Pitch'));
    expect(await screen.findByText('Doc Analytics')).toBeInTheDocument();
  });

  it('navigates to /links/:linkId/analytics for dataroom links', async () => {
    const user = userEvent.setup();
    renderPage();

    await screen.findByText('Read-Only Collab Room');
    await user.click(screen.getByText('Read-Only Collab Room'));
    expect(await screen.findByText('Room Analytics')).toBeInTheDocument();
  });
});
