import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import axios from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { toast } from 'sonner';
import { ExternalSigningBar } from '../../../components/viewer/ExternalSigningBar';
import * as api from '../../../services/api';
import '../../../i18n';

vi.mock('axios', () => ({
  default: {
    put: vi.fn(),
  },
}));

vi.mock('../../../services/api', () => ({
  requestExternalSignUpload: vi.fn(),
  finalizeExternalSignUpload: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('ExternalSigningBar', () => {
  const mockOnSubmissionUpdated = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders download step, version badge, and runs 3-step PDF upload', async () => {
    api.requestExternalSignUpload.mockResolvedValue({
      data: { upload_url: 'http://files/up/1', storage_key: 'org1/external_signatures/doc1/u1/signed.pdf' },
    });
    axios.put.mockResolvedValue({});
    const finalizedSubmission = {
      id: 'sub-1',
      status: 'submitted',
      file_name: 'signed.pdf',
      file_size: 120,
      source_version_number: 1,
    };
    api.finalizeExternalSignUpload.mockResolvedValue({ data: finalizedSubmission });

    render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(screen.getByText('External Signing')).toBeInTheDocument();
    expect(screen.getByText('v1')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /1. Download Original PDF/i })).toHaveAttribute(
      'href',
      'http://files/orig.pdf'
    );

    const fileInput = screen.getByTestId('external-sign-file-input');
    const pdfFile = new File(['%PDF-1.7 signed'], 'signed.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });

    await waitFor(() => {
      expect(api.requestExternalSignUpload).toHaveBeenCalledWith(
        'test-slug',
        {
          file_name: 'signed.pdf',
          file_size: pdfFile.size,
          source_version_id: 'ver-1',
        },
        { skipErrorToast: true }
      );
    });
    expect(axios.put).toHaveBeenCalledWith(
      'http://files/up/1',
      pdfFile,
      expect.objectContaining({
        headers: { 'Content-Type': 'application/pdf' },
      })
    );
    expect(api.finalizeExternalSignUpload).toHaveBeenCalledWith(
      'test-slug',
      {
        storage_key: 'org1/external_signatures/doc1/u1/signed.pdf',
        file_name: 'signed.pdf',
      },
      { skipErrorToast: true }
    );
    expect(mockOnSubmissionUpdated).toHaveBeenCalledWith(finalizedSubmission);
    expect(toast.success).toHaveBeenCalledWith('Signed PDF uploaded successfully.');
  });

  it('rejects non-PDF files client-side before calling upload-request', () => {
    render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    const fileInput = screen.getByTestId('external-sign-file-input');
    const txtFile = new File(['hello'], 'notes.txt', { type: 'text/plain' });
    fireEvent.change(fileInput, { target: { files: [txtFile] } });

    expect(toast.error).toHaveBeenCalledWith('Please select a PDF file (.pdf).');
    expect(api.requestExternalSignUpload).not.toHaveBeenCalled();
  });

  it('shows correction note when correction_requested and locks upload when accepted', () => {
    const { rerender } = render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: {
            id: 'sub-1',
            status: 'correction_requested',
            file_name: 'signed.pdf',
            review_note: 'Please sign page 4.',
          },
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(screen.getByText('Correction Requested')).toBeInTheDocument();
    expect(screen.getByText('Please sign page 4.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Upload Corrected PDF/i })).toBeInTheDocument();

    rerender(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: {
            id: 'sub-1',
            status: 'accepted',
            file_name: 'signed.pdf',
          },
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(screen.getByText('Accepted')).toBeInTheDocument();
    expect(screen.queryByTestId('external-sign-file-input')).not.toBeInTheDocument();
  });

  it('toasts when axios.put returns an HTTP error response from the file server', async () => {
    api.requestExternalSignUpload.mockResolvedValue({
      data: { upload_url: 'http://files/up/expired', storage_key: 'org1/external_signatures/doc1/u1/signed.pdf' },
    });
    axios.put.mockRejectedValue({
      response: { status: 413, data: { detail: 'File size exceeds the maximum allowed limit of 100MB.' } },
    });

    render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    const fileInput = screen.getByTestId('external-sign-file-input');
    const pdfFile = new File(['%PDF-1.7 big'], 'big.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [pdfFile] } });

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith(
        'File size exceeds the maximum allowed limit of 100 MB.'
      );
    });
    expect(api.finalizeExternalSignUpload).not.toHaveBeenCalled();
  });

  it('hides upload controls and shows preview note in owner preview mode', () => {
    render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        isPreview
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(screen.getByText('Upload is disabled in owner preview mode.')).toBeInTheDocument();
    expect(screen.queryByTestId('external-sign-file-input')).not.toBeInTheDocument();
  });

  it('rejects empty and oversized PDF files client-side before upload-request', () => {
    render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/orig.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          max_upload_file_size_mb: 1,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    const fileInput = screen.getByTestId('external-sign-file-input');

    const emptyPdf = new File([], 'empty.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [emptyPdf] } });
    expect(toast.error).toHaveBeenCalledWith('The selected PDF file is empty.');
    expect(api.requestExternalSignUpload).not.toHaveBeenCalled();

    const bigPdf = new File([new Uint8Array(2 * 1024 * 1024)], 'big.pdf', { type: 'application/pdf' });
    fireEvent.change(fileInput, { target: { files: [bigPdf] } });
    expect(toast.error).toHaveBeenCalledWith('File size exceeds the maximum allowed limit of 1 MB.');
    expect(api.requestExternalSignUpload).not.toHaveBeenCalled();
  });

  it('warns signer when document version has advanced beyond their accepted or submitted copy', () => {
    const { rerender } = render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/v2.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-2', version_number: 2 },
          current_submission: {
            id: 'sub-1',
            status: 'accepted',
            file_name: 'signed_v1.pdf',
            source_version_number: 1,
          },
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(
      screen.getByRole('link', { name: 'Download Latest PDF (v2)' })
    ).toHaveAttribute('href', 'http://files/v2.pdf');
    expect(screen.queryByRole('link', { name: /1\. Download Original PDF/i })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        'Your accepted signature was submitted for v1. The document has since been updated to v2 (for example, a countersigned final copy or a revised version). You can download v2 above; if a new signature is required, the sender will share a new signing link.'
      )
    ).toBeInTheDocument();
    expect(screen.getByRole('status')).toBeInTheDocument();

    rerender(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/v2.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-2', version_number: 2 },
          current_submission: {
            id: 'sub-1',
            status: 'submitted',
            file_name: 'signed_v1.pdf',
            source_version_number: 1,
          },
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(
      screen.getByText(
        'Your submitted copy was signed for v1, while this document has been updated to v2. Download v2 and upload a replacement if needed.'
      )
    ).toBeInTheDocument();

    rerender(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/v2.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          current_version: { id: 'ver-2', version_number: 2 },
          current_submission: {
            id: 'sub-1',
            status: 'accepted',
            file_name: 'signed_v2.pdf',
            source_version_number: 2,
          },
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    expect(screen.getByRole('link', { name: 'Download PDF' })).toHaveAttribute('href', 'http://files/v2.pdf');
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
  });

  it('preserves the downloaded source_version_id even if current_version updates before upload', async () => {
    api.requestExternalSignUpload.mockResolvedValue({
      data: { upload_url: 'http://files/up', storage_key: 'org/external_signatures/aa/bb/k.pdf' },
    });
    axios.put.mockResolvedValue({ status: 200 });
    api.finalizeExternalSignUpload.mockResolvedValue({
      data: {
        id: 'sub-1',
        status: 'submitted',
        file_name: 'signed_v1.pdf',
        source_version_number: 1,
      },
    });

    const { rerender } = render(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/v1.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          max_upload_file_size_mb: 25,
          current_version: { id: 'ver-1', version_number: 1 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    // Step 1: Signer clicks Download while document is on v1
    const downloadLink = screen.getByRole('link', { name: /Download original PDF/i });
    downloadLink.addEventListener('click', (e) => e.preventDefault());
    fireEvent.click(downloadLink);

    // Background preview poll updates current_version to v2 while signer signs v1 offline
    rerender(
      <ExternalSigningBar
        slug="test-slug"
        downloadUrl="http://files/v2.pdf"
        documentName="Contract.pdf"
        externalSigning={{
          enabled: true,
          max_upload_file_size_mb: 25,
          current_version: { id: 'ver-2', version_number: 2 },
          current_submission: null,
        }}
        onSubmissionUpdated={mockOnSubmissionUpdated}
      />
    );

    // Step 2: Signer uploads signed v1 -> must send ver-1, not ver-2
    const file = new File(['%PDF-1.7 signed'], 'signed_v1.pdf', { type: 'application/pdf' });
    const input = screen.getByTestId('external-sign-file-input');
    fireEvent.change(input, { target: { files: [file] } });

    await waitFor(() => {
      expect(api.requestExternalSignUpload).toHaveBeenCalledWith(
        'test-slug',
        {
          file_name: 'signed_v1.pdf',
          file_size: file.size,
          source_version_id: 'ver-1',
        },
        { skipErrorToast: true }
      );
    });
  });
});
