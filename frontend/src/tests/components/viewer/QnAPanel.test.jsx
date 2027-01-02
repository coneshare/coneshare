import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { QnAPanel } from '../../../components/viewer/QnAPanel';
import * as api from '../../../services/api';

vi.mock('../../../services/api', () => ({
  getPublicQnaThreads: vi.fn(),
  createPublicQnaThread: vi.fn(),
  createPublicQnaMessage: vi.fn(),
}));

describe('QnAPanel', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  const renderPanel = (props = {}) => render(
    <QnAPanel
      open
      onOpenChange={vi.fn()}
      slug="test-slug"
      viewId="view-123"
      contextLabel="Test Document"
      {...props}
    />
  );

  it('loads and renders existing threads', async () => {
    const onThreadCountChange = vi.fn();
    api.getPublicQnaThreads.mockResolvedValue({
      data: [
        {
          id: 'thread-1',
          subject: 'Existing question',
          status: 'open',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          messages: [
            {
              id: 'msg-1',
              body: 'Can you explain this?',
              sender_type: 'viewer',
              sender_email: 'viewer@example.com',
              created_at: new Date().toISOString(),
            },
          ],
        },
      ],
    });

    renderPanel({ onThreadCountChange });

    await waitFor(() => {
      expect(screen.getAllByText('Existing question').length).toBeGreaterThan(0);
    });
    expect(screen.getByText('Can you explain this?')).toBeInTheDocument();
    expect(api.getPublicQnaThreads).toHaveBeenCalledWith('test-slug', {
      viewSessionId: 'view-123',
      dataroomDocumentId: null,
      dataroomFolderId: null,
    });
    expect(onThreadCountChange).toHaveBeenCalledWith(1);
  });

  it('creates a thread with dataroom context', async () => {
    const user = userEvent.setup();
    api.getPublicQnaThreads.mockResolvedValue({ data: [] });
    api.createPublicQnaThread.mockResolvedValue({
      data: {
        id: 'thread-2',
        subject: 'New subject',
        status: 'open',
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        messages: [
          {
            id: 'msg-2',
            body: 'New message',
            sender_type: 'viewer',
            sender_email: 'viewer@example.com',
            created_at: new Date().toISOString(),
          },
        ],
      },
    });

    const onThreadCountChange = vi.fn();
    renderPanel({ dataroomDocumentId: 'ddoc-1', onThreadCountChange });

    await user.type(screen.getByLabelText(/question subject/i), 'New subject');
    await user.type(screen.getByLabelText(/question message/i), 'New message');
    await user.click(screen.getByRole('button', { name: /ask/i }));

    await waitFor(() => {
      expect(api.createPublicQnaThread).toHaveBeenCalledWith('test-slug', {
        viewSessionId: 'view-123',
        subject: 'New subject',
        body: 'New message',
        dataroomDocumentId: 'ddoc-1',
        dataroomFolderId: null,
      });
    });
    expect(screen.getAllByText('New subject').length).toBeGreaterThan(0);
    expect(onThreadCountChange).toHaveBeenLastCalledWith(1);
  });

  it('replies to an open thread', async () => {
    const user = userEvent.setup();
    api.getPublicQnaThreads.mockResolvedValue({
      data: [
        {
          id: 'thread-1',
          subject: 'Existing question',
          status: 'open',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          messages: [],
        },
      ],
    });
    api.createPublicQnaMessage.mockResolvedValue({
      data: {
        id: 'msg-3',
        body: 'Reply body',
        sender_type: 'viewer',
        sender_email: 'viewer@example.com',
        created_at: new Date().toISOString(),
      },
    });

    renderPanel();

    await waitFor(() => {
      expect(screen.getAllByText('Existing question').length).toBeGreaterThan(0);
    });
    await user.type(screen.getByLabelText(/reply message/i), 'Reply body');
    await user.click(screen.getByLabelText(/send reply/i));

    await waitFor(() => {
      expect(api.createPublicQnaMessage).toHaveBeenCalledWith('test-slug', 'thread-1', {
        viewSessionId: 'view-123',
        body: 'Reply body',
      });
    });
    expect(screen.getByText('Reply body')).toBeInTheDocument();
  });

  it('disables replies for closed threads', async () => {
    api.getPublicQnaThreads.mockResolvedValue({
      data: [
        {
          id: 'thread-closed',
          subject: 'Closed question',
          status: 'closed',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          messages: [],
        },
      ],
    });

    renderPanel();

    await waitFor(() => {
      expect(screen.getAllByText('Closed question').length).toBeGreaterThan(0);
    });

    expect(screen.getByText(/this thread is closed/i)).toBeInTheDocument();
    expect(screen.queryByLabelText(/send reply/i)).not.toBeInTheDocument();
  });

  it('closes from the panel close button', async () => {
    const user = userEvent.setup();
    const onOpenChange = vi.fn();
    api.getPublicQnaThreads.mockResolvedValue({ data: [] });

    renderPanel({ onOpenChange });

    await user.click(screen.getByLabelText(/close q&a/i));

    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('does not render or load threads when closed', () => {
    renderPanel({ open: false });

    expect(screen.queryByLabelText(/q&a panel/i)).not.toBeInTheDocument();
    expect(api.getPublicQnaThreads).not.toHaveBeenCalled();
  });

  it('ignores stale thread responses when switching documents before an earlier load finishes', async () => {
    let resolveDocA;
    let resolveDocB;
    const docAPromise = new Promise((resolve) => {
      resolveDocA = resolve;
    });
    const docBPromise = new Promise((resolve) => {
      resolveDocB = resolve;
    });

    api.getPublicQnaThreads
      .mockReturnValueOnce(docAPromise)
      .mockReturnValueOnce(docBPromise);

    const onThreadCountChange = vi.fn();
    const { rerender } = render(
      <QnAPanel
        open
        onOpenChange={vi.fn()}
        slug="test-slug"
        viewId="view-123"
        dataroomDocumentId="doc-a"
        contextLabel="Doc A"
        onThreadCountChange={onThreadCountChange}
      />
    );

    rerender(
      <QnAPanel
        open
        onOpenChange={vi.fn()}
        slug="test-slug"
        viewId="view-123"
        dataroomDocumentId="doc-b"
        contextLabel="Doc B"
        onThreadCountChange={onThreadCountChange}
      />
    );

    // Doc B resolves first with 0 threads
    resolveDocB({ data: [] });
    await waitFor(() => {
      expect(onThreadCountChange).toHaveBeenCalledWith(0);
    });

    // Doc A resolves late with 2 threads — must be ignored
    resolveDocA({
      data: [
        {
          id: 'thread-a-1',
          subject: 'Stale Doc A question 1',
          status: 'open',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          messages: [],
        },
        {
          id: 'thread-a-2',
          subject: 'Stale Doc A question 2',
          status: 'open',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
          messages: [],
        },
      ],
    });

    await waitFor(() => {
      expect(api.getPublicQnaThreads).toHaveBeenCalledTimes(2);
    });

    // Flush microtasks to confirm stale promise settlement did not update state or count
    await Promise.resolve();
    expect(onThreadCountChange).toHaveBeenCalledTimes(1);
    expect(onThreadCountChange).toHaveBeenLastCalledWith(0);
    expect(screen.queryByText('Stale Doc A question 1')).not.toBeInTheDocument();
  });
});
