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
  deleteExternalSignature: vi.fn(),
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
    sha256_hash: '9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08',
    submitted_at: '2026-12-24T10:00:00Z',
    review_note: '',
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders submissions with single compact version mismatch indicator, deleted-link fallback, download, and accept lock dialog', async () => {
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
    expect(screen.queryByText('Outdated')).not.toBeInTheDocument();
    expect(
      screen.getByLabelText('Signed on v1, which differs from the current version.')
    ).toBeInTheDocument();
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
      expect(api.acceptExternalSignature).toHaveBeenCalledWith('sub-1', {
        expected_sha256: sampleSubmission.sha256_hash,
      });
    });
    expect(toast.success).toHaveBeenCalledWith('Signed copy accepted.');
    expect(await screen.findByText('Accepted')).toBeInTheDocument();
    expect(
      screen.getByLabelText('Accepted on v1; the document version has since changed.')
    ).toBeInTheDocument();
  });

  it('validates non-empty correction note and submits correction request', async () => {
    const activeLinkSubmission = {
      ...sampleSubmission,
      share_link_id: 'link-1',
      share_link_name: 'Signing Link',
    };
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [activeLinkSubmission] });
    api.requestExternalSignatureCorrection.mockResolvedValue({
      data: {
        ...activeLinkSubmission,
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
        expected_sha256: sampleSubmission.sha256_hash,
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
      expect(api.acceptExternalSignature).toHaveBeenCalledWith('sub-1', {
        expected_sha256: sampleSubmission.sha256_hash,
      });
    });
    expect(screen.getByText('Accept Signed Copy?')).toBeInTheDocument();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('closes dialog and refreshes submissions on 409 revision conflict during accept', async () => {
    const replacedSubmission = {
      ...sampleSubmission,
      file_name: 'MSA_signed_replaced.pdf',
      sha256_hash: '1111111111111111111111111111111111111111111111111111111111111111',
    };
    api.getDocumentExternalSignatures
      .mockResolvedValueOnce({ data: [sampleSubmission] })
      .mockResolvedValueOnce({ data: [replacedSubmission] });
    api.acceptExternalSignature.mockRejectedValue({ response: { status: 409 } });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('MSA_signed.pdf')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^Accept$/i }));
    await userEvent.click(screen.getByRole('button', { name: /Accept & Lock/i }));

    expect(await screen.findByText('MSA_signed_replaced.pdf')).toBeInTheDocument();
    expect(screen.queryByText('Accept Signed Copy?')).not.toBeInTheDocument();
    expect(api.getDocumentExternalSignatures).toHaveBeenCalledTimes(2);
  });

  it('displays abbreviated SHA-256 hash and copies the full 64-char hash to clipboard', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    });
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [sampleSubmission] });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);

    const hashEl = await screen.findByText('SHA-256: 9f86d081…');
    expect(hashEl).toHaveAttribute('title', `SHA-256: ${sampleSubmission.sha256_hash}`);

    await userEvent.click(screen.getByRole('button', { name: /Copy full SHA-256 hash/i }));
    await waitFor(() => {
      expect(writeText).toHaveBeenCalledWith(sampleSubmission.sha256_hash);
    });
    expect(toast.success).toHaveBeenCalledWith('SHA-256 hash copied to clipboard.');
  });

  it('deletes unaccepted submissions after confirmation and hides delete on accepted rows', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({ data: [sampleSubmission] });
    api.deleteExternalSignature.mockResolvedValue({});

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', { name: /^Delete$/i }));
    expect(screen.getByText('Delete Pending Signature?')).toBeInTheDocument();

    const confirmButtons = screen.getAllByRole('button', { name: /^Delete$/i });
    await userEvent.click(confirmButtons[confirmButtons.length - 1]);

    await waitFor(() => {
      expect(api.deleteExternalSignature).toHaveBeenCalledWith('sub-1');
    });
    expect(toast.success).toHaveBeenCalledWith('Signature submission deleted.');
    expect(screen.queryByText('signer@example.com')).not.toBeInTheDocument();
  });

  it('does not render delete button for accepted submissions', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({
      data: [{ ...sampleSubmission, status: 'accepted' }],
    });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('signer@example.com')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Delete$/i })).not.toBeInTheDocument();
  });

  it('shows Untitled Link for unnamed active links and Deleted link for detached links', async () => {
    api.getDocumentExternalSignatures.mockResolvedValue({
      data: [
        { ...sampleSubmission, id: 'sub-live', share_link_id: 'link-live', share_link_name: '' },
        { ...sampleSubmission, id: 'sub-del', signer_email: 'other@example.com', share_link_id: null, share_link_name: '' },
      ],
    });

    render(<ExternalSignaturesSection documentId="doc-1" shareLinks={[]} />);
    expect(await screen.findByText('Untitled Link')).toBeInTheDocument();
    expect(screen.getByText('Deleted link')).toBeInTheDocument();
    // Request Correction is only offered for submissions with an active share_link_id
    expect(screen.getAllByRole('button', { name: /Request correction/i })).toHaveLength(1);
  });
});
