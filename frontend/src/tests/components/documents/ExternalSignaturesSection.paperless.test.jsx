import { render, screen } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { ExternalSignaturesSection } from '../../../components/documents/ExternalSignaturesSection';
import { useUser } from '../../../contexts/UserProvider';

vi.mock('../../../contexts/UserProvider', () => ({
  useUser: vi.fn(),
}));

vi.mock('../../../services/api', () => ({
  acceptExternalSignature: vi.fn(),
  deleteExternalSignature: vi.fn(),
  getDocumentExternalSignatures: vi.fn(),
  getExternalSignatureDownloadUrl: vi.fn(),
  getExternalSignaturePaperlessArchive: vi.fn(),
  requestExternalSignatureCorrection: vi.fn(),
  getPaperlessOptions: vi.fn(),
  archiveExternalSignatureToPaperless: vi.fn(),
}));

describe('ExternalSignaturesSection Paperless-ngx integration', () => {
  const acceptedSub = {
    id: 'sub_1',
    signer_email: 'signer@example.com',
    source_version_number: 1,
    is_outdated_version: false,
    share_link_id: 'link_1',
    share_link_name: 'Sign Link',
    file_name: 'Contract_Signed.pdf',
    file_size: 2048,
    sha256_hash: 'abcdef1234567890',
    status: 'accepted',
    submitted_at: '2026-12-30T09:00:00Z',
    paperless_archive: null,
  };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('hides Paperless-ngx button when organization has not configured Paperless', () => {
    useUser.mockReturnValue({ user: { id: 'u1', paperless_configured: false } });

    render(
      <ExternalSignaturesSection
        documentId="doc_1"
        documentName="Contract.pdf"
        submissions={[acceptedSub]}
        alwaysShow
      />
    );

    expect(screen.queryByRole('button', { name: /send to paperless-ngx/i })).not.toBeInTheDocument();
  });

  it('shows Send to Paperless-ngx button for accepted submissions when configured', () => {
    useUser.mockReturnValue({ user: { id: 'u1', paperless_configured: true } });

    render(
      <ExternalSignaturesSection
        documentId="doc_1"
        documentName="Contract.pdf"
        submissions={[acceptedSub]}
        alwaysShow
      />
    );

    expect(screen.getByRole('button', { name: /send to paperless-ngx/i })).toBeInTheDocument();
  });

  it('renders safe external link for archived job and blocks unsafe URL schemes', () => {
    useUser.mockReturnValue({ user: { id: 'u1', paperless_configured: true } });

    const safeArchived = {
      ...acceptedSub,
      id: 'sub_safe',
      paperless_archive: {
        id: 'job_1',
        status: 'archived',
        paperless_document_id: 42,
        paperless_document_url: 'https://paperless.example.com/documents/42/details',
      },
    };
    const unsafeArchived = {
      ...acceptedSub,
      id: 'sub_unsafe',
      signer_email: 'xss@example.com',
      paperless_archive: {
        id: 'job_2',
        status: 'archived',
        paperless_document_id: 99,
        paperless_document_url: 'javascript:alert(1)',
      },
    };

    render(
      <ExternalSignaturesSection
        documentId="doc_1"
        documentName="Contract.pdf"
        submissions={[safeArchived, unsafeArchived]}
        alwaysShow
      />
    );

    const safeLink = screen.getByRole('link', { name: /archived #42/i });
    expect(safeLink).toHaveAttribute('href', 'https://paperless.example.com/documents/42/details');
    expect(screen.getByText(/archived #99/i)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /archived #99/i })).not.toBeInTheDocument();
  });

  it('shows Retry button when archive failed', () => {
    useUser.mockReturnValue({ user: { id: 'u1', paperless_configured: true } });

    const failedSub = {
      ...acceptedSub,
      paperless_archive: {
        id: 'job_fail',
        status: 'failed',
        error_message: 'Duplicate document detected',
      },
    };

    render(
      <ExternalSignaturesSection
        documentId="doc_1"
        documentName="Contract.pdf"
        submissions={[failedSub]}
        alwaysShow
      />
    );

    expect(screen.getByText(/archive failed/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /retry archive/i })).toBeInTheDocument();
  });
});
