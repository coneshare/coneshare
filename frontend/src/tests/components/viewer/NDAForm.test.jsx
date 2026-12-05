import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { NDAForm } from '../../../components/viewer/NDAForm';
import * as api from '../../../services/api';
import { toast } from 'sonner';
import '../../../i18n';

vi.mock('../../../services/api', () => ({
  acceptShareLinkNda: vi.fn(),
}));

vi.mock('../../../contexts/BrandingProvider', () => ({
  useBranding: () => ({
    brandName: 'Coneshare',
    brandLogoUrl: '/logo.svg',
    brandWebsiteUrl: 'https://www.coneshare.com',
    termsUrl: 'https://www.coneshare.com/terms',
    privacyPolicyUrl: 'https://www.coneshare.com/privacy',
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('NDAForm', () => {
  const defaultProps = {
    slug: 'test-slug',
    onSuccess: vi.fn(),
    publicMeta: {
      owner_name: 'Alice Owner',
      owner_avatar_url: '/avatar.png',
      target_name: 'Confidential Plan.pdf',
      target_type: 'document',
      nda_text: 'This is the confidential NDA text.',
    },
  };

  beforeEach(() => {
    vi.resetAllMocks();
    // Clear URL search params
    window.history.replaceState({}, '', '/');
  });

  it('renders initial state correctly', () => {
    render(<NDAForm {...defaultProps} />);

    expect(screen.getAllByText('Coneshare')[0]).toBeInTheDocument();
    expect(screen.getByText('Alice Owner')).toBeInTheDocument();
    expect(screen.getByText('Confidential Plan.pdf')).toBeInTheDocument();
    expect(screen.getByText('This is the confidential NDA text.')).toBeInTheDocument();

    const checkbox = screen.getByRole('checkbox');
    expect(checkbox).not.toBeChecked();

    const submitButton = screen.getByRole('button', { name: /accept & view/i });
    expect(submitButton).toBeDisabled();
  });

  it('enables and disables submit button based on checkbox', () => {
    render(<NDAForm {...defaultProps} />);

    const checkbox = screen.getByRole('checkbox');
    const submitButton = screen.getByRole('button', { name: /accept & view/i });

    // Tick checkbox
    fireEvent.click(checkbox);
    expect(checkbox).toBeChecked();
    expect(submitButton).toBeEnabled();

    // Untick checkbox
    fireEvent.click(checkbox);
    expect(checkbox).not.toBeChecked();
    expect(submitButton).toBeDisabled();
  });

  it('submits form without forwarding URL view_session_id to acceptShareLinkNda API', async () => {
    // Even if a legacy view_session_id is present in query params, it must not be sent
    window.history.replaceState({}, '', '?view_session_id=existing-session-123');

    api.acceptShareLinkNda.mockResolvedValue({
      data: { view_session_id: 'new-session-456' },
    });

    render(<NDAForm {...defaultProps} />);

    const checkbox = screen.getByRole('checkbox');
    fireEvent.click(checkbox);

    const submitButton = screen.getByRole('button', { name: /accept & view/i });
    fireEvent.click(submitButton);

    expect(submitButton).toBeDisabled();
    expect(screen.getByText('Processing...')).toBeInTheDocument();

    await waitFor(() => {
      expect(api.acceptShareLinkNda).toHaveBeenCalledWith('test-slug', {});
      expect(toast.success).toHaveBeenCalledWith('NDA accepted successfully.');
      expect(defaultProps.onSuccess).toHaveBeenCalledWith('new-session-456');
    });
  });

  it('forwards refToken to acceptShareLinkNda and passes returned referral_token to onSuccess', async () => {
    api.acceptShareLinkNda.mockResolvedValue({
      data: { view_session_id: 'new-session-789', referral_token: 'tok-b-789012' },
    });

    render(<NDAForm {...defaultProps} refToken="tok-a-123456" />);

    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /accept & view/i }));

    await waitFor(() => {
      expect(api.acceptShareLinkNda).toHaveBeenCalledWith('test-slug', { ref: 'tok-a-123456' });
      expect(defaultProps.onSuccess).toHaveBeenCalledWith('new-session-789', 'tok-b-789012');
    });
  });

  it('shows error toast on API failure and resets loading state', async () => {
    api.acceptShareLinkNda.mockRejectedValue({
      response: { data: { message: 'Invalid token or session expired.' } },
    });

    render(<NDAForm {...defaultProps} />);

    const checkbox = screen.getByRole('checkbox');
    fireEvent.click(checkbox);

    const submitButton = screen.getByRole('button', { name: /accept & view/i });
    fireEvent.click(submitButton);

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Invalid token or session expired.');
      expect(submitButton).toBeEnabled();
      expect(screen.queryByText('Processing...')).not.toBeInTheDocument();
    });
  });

  it('adapts submit button label dynamically for datarooms', () => {
    const dataroomProps = {
      ...defaultProps,
      publicMeta: {
        ...defaultProps.publicMeta,
        target_type: 'dataroom',
      },
    };

    render(<NDAForm {...dataroomProps} />);

    const checkbox = screen.getByRole('checkbox');
    fireEvent.click(checkbox);

    expect(screen.getByRole('button', { name: /accept & view/i })).toBeInTheDocument();
  });

  it('applies text wrap classes to scroll container', () => {
    render(<NDAForm {...defaultProps} />);

    const scrollBox = screen.getByText('This is the confidential NDA text.');
    expect(scrollBox.className).toContain('break-words');
    expect(scrollBox.className).toContain('overflow-x-hidden');
  });

  it('renders agreement title with v-prefix for nda_version', () => {
    const versionProps = {
      ...defaultProps,
      publicMeta: {
        ...defaultProps.publicMeta,
        nda_version: 3,
      },
    };

    render(<NDAForm {...versionProps} />);
    expect(screen.getByText('Confidentiality Agreement (v3)')).toBeInTheDocument();
  });

  it('handles empty or missing nda_text safely by disabling checkbox and submit CTA', () => {
    const emptyNdaProps = {
      ...defaultProps,
      publicMeta: {
        ...defaultProps.publicMeta,
        nda_text: '',
      },
    };

    render(<NDAForm {...emptyNdaProps} />);

    // Should display notice that terms are unavailable
    expect(screen.getByText('No Non-Disclosure Agreement terms are currently available.')).toBeInTheDocument();

    const checkbox = screen.getByRole('checkbox');
    expect(checkbox).toBeDisabled();

    const submitButton = screen.getByRole('button', { name: /accept & view/i });
    expect(submitButton).toBeDisabled();

    // Clicking submit button does not call acceptShareLinkNda
    fireEvent.click(submitButton);
    expect(api.acceptShareLinkNda).not.toHaveBeenCalled();
  });

  it('renders decline link with text "Decline and leave" pointing to brandWebsiteUrl', () => {
    render(<NDAForm {...defaultProps} />);

    const declineLink = screen.getByRole('link', { name: /decline and leave/i });
    expect(declineLink).toBeInTheDocument();
    expect(declineLink).toHaveAttribute('href', 'https://www.coneshare.com');
  });
});
