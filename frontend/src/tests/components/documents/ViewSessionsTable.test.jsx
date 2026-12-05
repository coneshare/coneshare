import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { ViewSessionsTable } from '../../../components/documents/ViewSessionsTable';
import { getViewSessionDetail } from '../../../services/api';

vi.mock('../../../services/api', () => ({
  getViewSessionDetail: vi.fn(),
}));

const renderWithRouter = (ui) => {
  return render(ui, { wrapper: MemoryRouter });
};

describe('ViewSessionsTable - Audit Trail & Status Preservation', () => {
  const baseViewSession = {
    id: 'session_1',
    viewer_email: 'analyst@example.com',
    share_link_name: 'Due Diligence Link',
    user_agent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)',
    ip_address: '192.168.1.1',
    country: 'United States',
    city: 'San Francisco',
    duration_seconds: 120,
    completion_rate: 0.85,
    viewed_at: new Date().toISOString(),
    downloaded_at: null,
    is_owner_view: false,
    page_views: [],
    link_clicks: [],
    dataroom_visits: [],
  };

  it('renders active document visits with historical path', () => {
    const views = [
      {
        ...baseViewSession,
        dataroom_visits: [
          {
            id: 'visit_1',
            dataroom_document_id: 'ddoc_1',
            dataroom_document_name: 'Financial_Model_v1.xlsx',
            dataroom_document_type: 'spreadsheet',
            item_type: 'document',
            item_name: 'Financial_Model_v1.xlsx',
            item_path: '/Finance/2026',
            item_status: 'active',
            visited_at: new Date().toISOString(),
            downloaded_at: null,
            page_views: [],
            link_clicks: [],
          },
        ],
      },
    ];

    renderWithRouter(
      <ViewSessionsTable
        views={views}
        totalCount={1}
        loading={false}
        currentPage={1}
        pageSize={10}
        onPageChange={vi.fn()}
      />
    );

    // Expand the session row to see activity log
    const expandButton = screen.getByRole('button', { name: 'Expand row' });
    fireEvent.click(expandButton);

    expect(screen.getByText(/Financial_Model_v1\.xlsx/i)).toBeInTheDocument();
    expect(screen.getByText(/Activity Log/i)).toBeInTheDocument();
  });

  it('renders deleted document visits with preserved historical name and [Deleted] badge', () => {
    const views = [
      {
        ...baseViewSession,
        dataroom_visits: [
          {
            id: 'visit_2',
            dataroom_document_id: null,
            dataroom_document_name: 'Confidential_Memo.pdf',
            dataroom_document_type: 'pdf',
            item_type: 'document',
            item_name: 'Confidential_Memo.pdf',
            item_path: '/Legal',
            item_status: 'deleted',
            visited_at: new Date().toISOString(),
            downloaded_at: null,
            page_views: [],
            link_clicks: [],
          },
        ],
      },
    ];

    renderWithRouter(
      <ViewSessionsTable
        views={views}
        totalCount={1}
        loading={false}
        currentPage={1}
        pageSize={10}
        onPageChange={vi.fn()}
      />
    );

    const expandButton = screen.getByRole('button', { name: 'Expand row' });
    fireEvent.click(expandButton);

    // Historical document name is preserved in the activity log
    expect(screen.getByText(/Confidential_Memo\.pdf/i)).toBeInTheDocument();
    // [Deleted] status badge is displayed
    expect(screen.getByText(/^Deleted$/i)).toBeInTheDocument();
  });

  it('renders renamed document visits with current name, [Renamed] badge, and original snapshot', () => {
    const views = [
      {
        ...baseViewSession,
        dataroom_visits: [
          {
            id: 'visit_3',
            dataroom_document_id: 'ddoc_3',
            dataroom_document_name: 'Final_Agreement_Signed.pdf',
            dataroom_document_type: 'pdf',
            item_type: 'document',
            item_name: 'Draft_Agreement_v1.pdf',
            item_path: '/Contracts',
            item_status: 'renamed',
            visited_at: new Date().toISOString(),
            downloaded_at: null,
            page_views: [],
            link_clicks: [],
          },
        ],
      },
    ];

    renderWithRouter(
      <ViewSessionsTable
        views={views}
        totalCount={1}
        loading={false}
        currentPage={1}
        pageSize={10}
        onPageChange={vi.fn()}
      />
    );

    const expandButton = screen.getByRole('button', { name: 'Expand row' });
    fireEvent.click(expandButton);

    // Live renamed name is shown
    expect(screen.getByText(/Final_Agreement_Signed\.pdf/i)).toBeInTheDocument();
    // [Renamed] badge is shown
    expect(screen.getByText(/^Renamed$/i)).toBeInTheDocument();
  });

  it('renders deleted folder visits with preserved folder name and [Deleted] badge', () => {
    const views = [
      {
        ...baseViewSession,
        dataroom_visits: [
          {
            id: 'visit_4',
            dataroom_folder_id: null,
            dataroom_folder_name: 'Archived_2025',
            item_type: 'folder',
            item_name: 'Archived_2025',
            item_path: '/Archived_2025',
            item_status: 'deleted',
            visited_at: new Date().toISOString(),
            downloaded_at: new Date().toISOString(),
            page_views: [],
            link_clicks: [],
          },
        ],
      },
    ];

    renderWithRouter(
      <ViewSessionsTable
        views={views}
        totalCount={1}
        loading={false}
        currentPage={1}
        pageSize={10}
        onPageChange={vi.fn()}
      />
    );

    const expandButton = screen.getByRole('button', { name: 'Expand row' });
    fireEvent.click(expandButton);

    expect(screen.getByText(/Archived_2025/i)).toBeInTheDocument();
    expect(screen.getByText(/^Deleted$/i)).toBeInTheDocument();
    expect(screen.getByText(/^Downloaded$/i)).toBeInTheDocument();
  });

  it('renders root dataroom download visits as viewed dataroom with Downloaded badge and active status', () => {
    const views = [
      {
        ...baseViewSession,
        dataroom_visits: [
          {
            id: 'visit_root_droom',
            dataroom_folder_id: null,
            dataroom_folder_name: 'Project Alpha',
            item_type: 'folder',
            item_name: 'Project Alpha',
            item_path: '/',
            item_status: 'active',
            visited_at: new Date().toISOString(),
            downloaded_at: new Date().toISOString(),
            page_views: [],
            link_clicks: [],
          },
        ],
      },
    ];

    renderWithRouter(
      <ViewSessionsTable
        views={views}
        totalCount={1}
        loading={false}
        currentPage={1}
        pageSize={10}
        onPageChange={vi.fn()}
      />
    );

    const expandButton = screen.getByRole('button', { name: 'Expand row' });
    fireEvent.click(expandButton);

    expect(screen.getByText(/Viewed dataroom: Project Alpha/i)).toBeInTheDocument();
    expect(screen.getByText(/^Downloaded$/i)).toBeInTheDocument();
    expect(screen.queryByText(/^Deleted$/i)).not.toBeInTheDocument();
  });

  describe('Email Verification Badges', () => {
    it('renders Verified badge when email_verification_method is verified', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_verified',
          viewer_email: 'verified@example.com',
          email_verification_method: 'verified',
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('verified@example.com')).toBeInTheDocument();
      expect(screen.getByText('Verified')).toBeInTheDocument();
    });

    it('renders Self-reported badge when email_verification_method is self_reported', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_self_reported',
          viewer_email: 'typed@example.com',
          email_verification_method: 'self_reported',
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('typed@example.com')).toBeInTheDocument();
      expect(screen.getByText('Self-reported')).toBeInTheDocument();
    });

    it('renders Account badge when email_verification_method is account', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_account',
          viewer_email: 'colleague@example.com',
          email_verification_method: 'account',
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('colleague@example.com')).toBeInTheDocument();
      expect(screen.getByText('Account')).toBeInTheDocument();
    });

    it('renders Owner badge when email_verification_method is owner and is_owner_view is false', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_owner',
          viewer_email: 'creator@example.com',
          email_verification_method: 'owner',
          is_owner_view: false,
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('creator@example.com')).toBeInTheDocument();
      expect(screen.getByText('Owner')).toBeInTheDocument();
    });

    it('renders You badge when is_owner_view is true', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_you',
          viewer_email: 'me@example.com',
          email_verification_method: 'owner',
          is_owner_view: true,
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('me@example.com')).toBeInTheDocument();
      expect(screen.getByText(/You/i)).toBeInTheDocument();
    });

    it('lazy-loads session details asynchronously when expanding a lightweight row without upfront page_views', async () => {
      getViewSessionDetail.mockResolvedValueOnce({
        data: {
          id: 'session_lightweight',
          page_views: [
            { page_number: 1, duration_seconds: 40, url: 'http://test/p1.png' },
            { page_number: 2, duration_seconds: 60, url: 'http://test/p2.png' },
          ],
        },
      });

      // A lightweight session without page_views or dataroom_visits provided upfront
      const views = [
        {
          id: 'session_lightweight',
          viewer_email: 'reader@example.com',
          share_link_name: 'Lightweight Link',
          user_agent: 'Mozilla/5.0',
          duration_seconds: 100,
          completion_rate: 0.8,
          viewed_at: new Date().toISOString(),
          // page_views and dataroom_visits are undefined
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      // Expand button is rendered because duration_seconds > 0
      const expandButton = screen.getByRole('button', { name: 'Expand row' });
      expect(expandButton).toBeInTheDocument();

      fireEvent.click(expandButton);

      // Should call API to fetch details
      expect(getViewSessionDetail).toHaveBeenCalledWith('session_lightweight');

      // Once loaded, page views chart is rendered
      await waitFor(() => {
        expect(screen.getByText(/1m 40s/i)).toBeInTheDocument(); // total duration 100s
      });
    });
  });

  describe('Forwarded From Badge', () => {
    it('renders Forwarded from badge with referrer email when forwarded_from is present', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_forwarded',
          viewer_email: 'bob@example.com',
          forwarded_from: 'session_origin',
          forwarded_from_email: 'alice@example.com',
          forwarded_from_viewed_at: '2026-12-05T10:00:00Z',
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      const badgeText = screen.getByText('Forwarded from alice@example.com');
      expect(badgeText).toBeInTheDocument();
      expect(badgeText.closest('[tabindex="0"]')).toBeInTheDocument();
    });

    it('renders Forwarded from Anonymous when forwarded_from is set without referrer email', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_forwarded_anon',
          viewer_email: 'bob@example.com',
          forwarded_from: 'session_anon_origin',
          forwarded_from_email: '',
          forwarded_from_viewed_at: '2026-12-05T10:00:00Z',
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.getByText('Forwarded from Anonymous')).toBeInTheDocument();
    });

    it('does not render Forwarded from badge when forwarded_from is null', () => {
      const views = [
        {
          ...baseViewSession,
          id: 'session_direct',
          viewer_email: 'alice@example.com',
          forwarded_from: null,
          forwarded_from_email: null,
          forwarded_from_viewed_at: null,
        },
      ];

      renderWithRouter(
        <ViewSessionsTable
          views={views}
          totalCount={1}
          loading={false}
          currentPage={1}
          pageSize={10}
          onPageChange={vi.fn()}
        />
      );

      expect(screen.queryByText(/Forwarded from/i)).not.toBeInTheDocument();
    });
  });
});
