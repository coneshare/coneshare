import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LinkSheet } from '../../../components/links/LinkSheet';
import * as api from '../../../services/api';
import '../../../i18n';

const ResizeObserverMock = vi.fn(function () {
  return {
    observe: vi.fn(),
    unobserve: vi.fn(),
    disconnect: vi.fn(),
  };
});
vi.stubGlobal('ResizeObserver', ResizeObserverMock);

vi.mock('../../../services/api', () => ({
  createShareLink: vi.fn(),
  updateShareLink: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('LinkSheet external signing', () => {
  const mockOnSuccess = vi.fn();
  const mockOnOpenChange = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('hides external signing toggle for non-PDF documents and datarooms even in advanced settings', async () => {
    const { rerender } = render(
      <LinkSheet
        isOpen
        onOpenChange={mockOnOpenChange}
        document={{ id: 'doc-img', type: 'image' }}
        onSuccess={mockOnSuccess}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: /Advanced settings/i }));
    expect(screen.queryByLabelText(/External signing/i)).not.toBeInTheDocument();

    rerender(
      <LinkSheet
        isOpen
        onOpenChange={mockOnOpenChange}
        dataroom={{ id: 'room-1' }}
        onSuccess={mockOnSuccess}
      />
    );
    expect(screen.queryByLabelText(/External signing/i)).not.toBeInTheDocument();
  });

  it('places external signing inside collapsed advanced settings and locks fields when enabled on PDF', async () => {
    api.createShareLink.mockResolvedValue({});
    render(
      <LinkSheet
        isOpen
        onOpenChange={mockOnOpenChange}
        document={{ id: 'doc-pdf', type: 'pdf' }}
        onSuccess={mockOnSuccess}
      />
    );

    expect(screen.queryByLabelText(/External signing/i)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /Advanced settings/i }));

    const extSignToggle = screen.getByLabelText(/External signing/i);
    await userEvent.click(extSignToggle);

    expect(extSignToggle).toBeChecked();
    expect(screen.getByLabelText(/Require email to view/i)).toBeChecked();
    expect(screen.getByLabelText(/Require email to view/i)).toBeDisabled();
    expect(screen.getByLabelText(/Verify email/i)).toBeChecked();
    expect(screen.getByLabelText(/Verify email/i)).toBeDisabled();
    expect(screen.getByLabelText(/Allow download/i)).toBeChecked();
    expect(screen.getByLabelText(/Allow download/i)).toBeDisabled();
    expect(screen.getByLabelText(/Enable watermark/i)).not.toBeChecked();
    expect(screen.getByLabelText(/Enable watermark/i)).toBeDisabled();

    await userEvent.type(screen.getByLabelText(/Name/i), 'QES Contract');
    await userEvent.click(screen.getByText('Save Changes'));

    expect(api.createShareLink).toHaveBeenCalledWith(
      expect.objectContaining({
        document: 'doc-pdf',
        name: 'QES Contract',
        enable_external_signing: true,
        requires_email: true,
        requires_email_verification: true,
        allow_download: true,
        enable_watermark: false,
        watermark_text: '',
      })
    );
  });

  it('transitions an existing watermarked review link to external signing on edit', async () => {
    api.updateShareLink.mockResolvedValue({});
    render(
      <LinkSheet
        isOpen
        onOpenChange={mockOnOpenChange}
        document={{ id: 'doc-pdf', type: 'pdf' }}
        currentLink={{
          id: 'link-1',
          name: 'Review Link',
          enable_watermark: true,
          watermark_text: 'CONFIDENTIAL',
          allow_download: false,
          requires_email: false,
          requires_email_verification: false,
          enable_external_signing: false,
        }}
        onSuccess={mockOnSuccess}
      />
    );

    expect(screen.getByLabelText(/Enable watermark/i)).toBeChecked();
    await userEvent.click(screen.getByRole('button', { name: /Advanced settings/i }));
    await userEvent.click(screen.getByLabelText(/External signing/i));

    expect(screen.getByLabelText(/Enable watermark/i)).not.toBeChecked();
    await userEvent.click(screen.getByText('Save Changes'));

    expect(api.updateShareLink).toHaveBeenCalledWith(
      'link-1',
      expect.objectContaining({
        enable_external_signing: true,
        enable_watermark: false,
        allow_download: true,
        requires_email: true,
        requires_email_verification: true,
      })
    );
  });

  it('auto-expands advanced settings when editing an external signing link', () => {
    render(
      <LinkSheet
        isOpen
        onOpenChange={mockOnOpenChange}
        document={{ id: 'doc-pdf', type: 'pdf' }}
        currentLink={{
          id: 'link-2',
          name: 'Signing Link',
          enable_external_signing: true,
          requires_email: true,
          requires_email_verification: true,
          allow_download: true,
          enable_watermark: false,
        }}
        onSuccess={mockOnSuccess}
      />
    );

    expect(screen.getByRole('button', { name: /Advanced settings/i })).toHaveAttribute(
      'aria-expanded',
      'true'
    );
    expect(screen.getByLabelText(/External signing/i)).toBeChecked();
  });
});
