import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { ExternalSignaturesSection } from '../../../components/documents/ExternalSignaturesSection';
import * as api from '../../../services/api';
import '../../../i18n';

vi.mock('../../../services/api', () => ({
  getDocumentExternalSignatures: vi.fn(),
  getExternalSignatureDownloadUrl: vi.fn(),
  acceptExternalSignature: vi.fn(),
  requestExternalSignatureCorrection: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('ExternalSignaturesSection', () => {
  const sampleSubmission = {
    id: 'sub-1',
    share_link_id: null,
    share_link_name: '',
    document_id: 'doc-1',
    source_version_number: 1,
    is_outdated_version: true,
    signer_email: 'signer@example.com',
    status: 'submitted',
    file_name: 'MSA_signed.pdf',
    file_size: 2048,
    submitted_at: '2026-12-24T10:00:00Z',
    review_note: '',
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders submissions with outdated badge, deleted-link fallback, download, and accept lock dialog', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [sampleSubmission] });
    api.getExternalSignatureDownloadUrl.mockResolvedValue({
      data: { download_url: 'http://files/signed.pdf' },
    });
    api.acceptExternalSignature.mockResolvedValue({
      data: { ...sampleSubmission, status: 'accepted' },
    });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);

    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();
    expect(screen.getByText('v1')).toBeInTheDocument();
    expect(screen.getByText('Outdated')).toBeInTheDocument();
    expect(screen.getByText('Deleted link')).toBeInTheDocument();
    expect(screen.getByText('MSA_signed.pdf')).toBeInTheDocument();

    // Download
    await userEvent.click(screen.getByRole('button', { name: /Download/i }));
    await waitFor(() => {
      expect(api.getExternalSignatureDownloadUrl).toHaveBeenCalledWith('sub-1');
    });

    // Accept with irreversible confirmation dialog
    await userEvent.click(screen.getByRole('button', { name: /^Accept$/i }));
    expect(screen.getByText('Accept Signed Copy?')).toBeInTheDocument();
    expect(screen.getByText(/permanent and cannot be undone/i)).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Accept & Lock/i }));
    await waitFor(() => {
      expect(api.acceptExternalSignature).toHaveBeenCalledWith('sub-1');
    });
    expect(toast.success).toHaveBeenCalledWith('Signed copy accepted.');
    expect(await screen.findByText('Accepted')).toBeInTheDocument();
  });

  it('validates non-empty correction note and submits correction request', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [sampleSubmission] });
    api.requestExternalSignatureCorrection.mockResolvedValue({
      data: {
        ...sampleSubmission,
        status: 'correction_requested',
        review_note: 'Missing stamp on page 2',
      },
    });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /Request Correction/i }));
    await userEvent.click(screen.getByRole('button', { name: /Send Correction Request/i }));
    expect(screen.getByRole('alert')).toHaveTextContent(
      'Please enter a note explaining the requested correction.'
    );
    expect(api.requestExternalSignatureCorrection).not.toHaveBeenCalled();

    await userEvent.type(screen.getByLabelText(/Correction note/i), 'Missing stamp on page 2');
    await userEvent.click(screen.getByRole('button', { name: /Send Correction Request/i }));

    await waitFor(() => {
      expect(api.requestExternalSignatureCorrection).toHaveBeenCalledWith('sub-1', {
        review_note: 'Missing stamp on page 2',
      });
    });
    expect(toast.success).toHaveBeenCalledWith('Correction request sent to signer.');
    expect(await screen.findByText('Correction Requested')).toBeInTheDocument();
  });

  it('renders error state with retry button when loading submissions fails', async () => {
    api.getDocumentExternalSignatures
      .mockRejectedValueOnce(new Error('Server error'))
      .mockResolvedValueOnce({ data: [sampleSubmission] });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);

    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Failed to load external signature submissions.'
    );
    await userEvent.click(screen.getByRole('button', { name: /Retry/i }));

    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();
    expect(api.getDocumentExternalSignatures).toHaveBeenCalledTimes(2);
  });

  it('catches accept rejection cleanly and keeps confirmation dialog open', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [sampleSubmission] });
    api.acceptExternalSignature.mockRejectedValue(new Error('Server error'));

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^Accept$/i }));
    await userEvent.click(screen.getByRole('button', { name: /Accept & Lock/i }));

    await waitFor(() => {
      expect(api.acceptExternalSignature).toHaveBeenCalledWith('sub-1');
    });
    expect(screen.getByText('Accept Signed Copy?')).toBeInTheDocument();
    expect(toast.success).not.toHaveBeenCalled();
  });
});
