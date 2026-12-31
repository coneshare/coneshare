import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { PaperlessArchiveDialog } from '../../../components/dialogs/PaperlessArchiveDialog';
import * as api from '../../../services/api';

vi.mock('../../../services/api', () => ({
  getPaperlessOptions: vi.fn(),
  archiveExternalSignatureToPaperless: vi.fn(),
  archiveDocumentToPaperless: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('PaperlessArchiveDialog', () => {
  const baseSubmission = {
    id: 'sub_1',
    file_name: 'Signed_Contract.pdf',
    submitted_at: '2026-12-30T09:00:00Z',
    status: 'accepted',
    paperless_archive: null,
  };

  beforeEach(() => {
    vi.clearAllMocks();
    api.getPaperlessOptions.mockResolvedValue({
      data: {
        correspondents: [
          { id: 10, name: 'Acme Corp' },
          { id: 11, name: 'Beta LLC' },
        ],
        document_types: [
          { id: 2, name: 'Contract' },
          { id: 3, name: 'Agreement' },
        ],
        tags: [
          { id: 3, name: 'Signed' },
          { id: 7, name: 'Coneshare' },
        ],
        default_tag_ids: [3, 7],
        base_url: 'https://paperless.example.com',
      },
    });
  });

  it('loads Paperless options, pre-fills defaults, and submits all 5 metadata fields', async () => {
    const onOpenChange = vi.fn();
    const onArchived = vi.fn();
    api.archiveExternalSignatureToPaperless.mockResolvedValue({
      data: { id: 'job_1', status: 'queued' },
    });

    render(
      <PaperlessArchiveDialog
        isOpen
        onOpenChange={onOpenChange}
        submission={baseSubmission}
        documentName="IT Services Agreement.pdf"
        onArchived={onArchived}
      />
    );

    const titleInput = await screen.findByLabelText(/^title$/i);
    expect(titleInput).toHaveValue('IT Services Agreement');
    expect(screen.getByLabelText(/document date/i)).toHaveValue('2026-12-30');

    const signedCheckbox = await screen.findByLabelText('Signed');
    expect(signedCheckbox).toBeChecked();
    expect(screen.getByLabelText('Coneshare')).toBeChecked();

    fireEvent.change(screen.getByLabelText(/correspondent/i), { target: { value: '10' } });
    fireEvent.change(screen.getByLabelText(/document type/i), { target: { value: '2' } });
    fireEvent.click(screen.getByRole('button', { name: /send to paperless-ngx/i }));

    await waitFor(() => {
      expect(api.archiveExternalSignatureToPaperless).toHaveBeenCalledWith('sub_1', {
        title: 'IT Services Agreement',
        document_date: '2026-12-30',
        correspondent_id: 10,
        document_type_id: 2,
        tag_ids: [3, 7],
      });
    });

    expect(onArchived).toHaveBeenCalledWith('sub_1', { id: 'job_1', status: 'queued' });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('restores prior metadata snapshot when retrying a failed archive job', async () => {
    const failedSub = {
      ...baseSubmission,
      paperless_archive: {
        id: 'job_old',
        status: 'failed',
        error_message: 'Temporary error',
        metadata_snapshot: {
          title: 'Custom Retry Title',
          document_date: '2026-12-15',
          correspondent_id: 11,
          document_type_id: 3,
          tag_ids: [7],
        },
      },
    };

    render(
      <PaperlessArchiveDialog
        isOpen
        onOpenChange={vi.fn()}
        submission={failedSub}
        documentName="IT Services Agreement.pdf"
      />
    );

    expect(await screen.findByLabelText(/^title$/i)).toHaveValue('Custom Retry Title');
    expect(screen.getByLabelText(/document date/i)).toHaveValue('2026-12-15');
    expect(await screen.findByLabelText('Coneshare')).toBeChecked();
    expect(screen.getByLabelText('Signed')).not.toBeChecked();
  });

  it('archives a managed document primary version using archiveDocumentToPaperless', async () => {
    const onOpenChange = vi.fn();
    const onArchived = vi.fn();
    api.archiveDocumentToPaperless.mockResolvedValue({
      data: { id: 'doc_job_1', status: 'queued' },
    });

    const docTarget = {
      id: 'doc_99',
      name: 'Countersigned Agreement.pdf',
      updated_at: '2026-12-30T11:00:00Z',
      versions: [
        { id: 'ver_2', version_number: 2, is_primary: true, created_at: '2026-12-30T11:00:00Z' },
      ],
      paperless_archive: null,
    };

    render(
      <PaperlessArchiveDialog
        isOpen
        onOpenChange={onOpenChange}
        document={docTarget}
        onArchived={onArchived}
      />
    );

    expect(await screen.findByLabelText(/^title$/i)).toHaveValue('Countersigned Agreement');
    expect(screen.getByLabelText(/document date/i)).toHaveValue('2026-12-30');
    await screen.findByLabelText('Signed');

    fireEvent.click(screen.getByRole('button', { name: /send to paperless-ngx/i }));

    await waitFor(() => {
      expect(api.archiveDocumentToPaperless).toHaveBeenCalledWith('doc_99', {
        title: 'Countersigned Agreement',
        document_date: '2026-12-30',
        correspondent_id: null,
        document_type_id: null,
        tag_ids: [3, 7],
      });
    });

    expect(onArchived).toHaveBeenCalledWith('doc_99', { id: 'doc_job_1', status: 'queued' });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('disables submit until initial default tags finish loading and still allows explicit empty tags afterward', async () => {
    let resolveOptions;
    api.getPaperlessOptions.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveOptions = resolve;
        })
    );
    api.archiveExternalSignatureToPaperless.mockResolvedValue({
      data: { id: 'job_2', status: 'queued' },
    });

    render(
      <PaperlessArchiveDialog
        isOpen
        onOpenChange={vi.fn()}
        submission={baseSubmission}
        documentName="IT Services Agreement.pdf"
      />
    );

    const submitBtn = await screen.findByRole('button', { name: /send to paperless-ngx/i });
    expect(submitBtn).toBeDisabled();

    resolveOptions({
      data: {
        correspondents: [],
        document_types: [],
        tags: [{ id: 3, name: 'Signed' }],
        default_tag_ids: [3],
      },
    });

    const signedCheckbox = await screen.findByLabelText('Signed');
    expect(signedCheckbox).toBeChecked();
    await waitFor(() => {
      expect(submitBtn).not.toBeDisabled();
    });

    // Explicitly unchecking all tags after initialization is preserved
    fireEvent.click(signedCheckbox);
    expect(signedCheckbox).not.toBeChecked();

    fireEvent.click(submitBtn);
    await waitFor(() => {
      expect(api.archiveExternalSignatureToPaperless).toHaveBeenCalledWith('sub_1', {
        title: 'IT Services Agreement',
        document_date: '2026-12-30',
        correspondent_id: null,
        document_type_id: null,
        tag_ids: [],
      });
    });
  });

  it('drops deleted/unavailable tag IDs, applies defaults after reload recovery, and preserves edits across doc refreshes', async () => {
    api.getPaperlessOptions
      .mockRejectedValueOnce(new Error('Upstream timeout'))
      .mockResolvedValueOnce({
        data: {
          correspondents: [],
          document_types: [],
          tags: [{ id: 7, name: 'Coneshare' }],
          default_tag_ids: [99, 7],
        },
      });
    api.archiveDocumentToPaperless.mockResolvedValue({
      data: { id: 'doc_job_2', status: 'queued' },
    });

    const docTarget = {
      id: 'doc_99',
      name: 'Countersigned Agreement.pdf',
      updated_at: '2026-12-30T11:00:00Z',
      versions: [{ id: 'ver_2', version_number: 2, is_primary: true, created_at: '2026-12-30T11:00:00Z' }],
      paperless_archive: null,
    };

    const { rerender } = render(
      <PaperlessArchiveDialog isOpen onOpenChange={vi.fn()} document={docTarget} />
    );

    // Wait for initial load failure alert, then edit title
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    const titleInput = screen.getByLabelText(/^title$/i);
    fireEvent.change(titleInput, { target: { value: 'Edited Before Refresh' } });

    // Rerender with a new document object reference (e.g., background status refresh) -> edits stay intact
    rerender(
      <PaperlessArchiveDialog
        isOpen
        onOpenChange={vi.fn()}
        document={{ ...docTarget, paperless_archive: { id: 'old', status: 'failed' } }}
      />
    );
    expect(screen.getByLabelText(/^title$/i)).toHaveValue('Edited Before Refresh');

    // Click Reload inside error banner -> loads options, applies default tag 7, and drops unavailable tag 99
    const reloadButtons = screen.getAllByRole('button', { name: /reload/i });
    fireEvent.click(reloadButtons[0]);

    const coneshareCheckbox = await screen.findByLabelText('Coneshare');
    expect(coneshareCheckbox).toBeChecked();

    fireEvent.click(screen.getByRole('button', { name: /send to paperless-ngx/i }));
    await waitFor(() => {
      expect(api.archiveDocumentToPaperless).toHaveBeenCalledWith('doc_99', {
        title: 'Edited Before Refresh',
        document_date: '2026-12-30',
        correspondent_id: null,
        document_type_id: null,
        tag_ids: [7],
      });
    });
  });
});
