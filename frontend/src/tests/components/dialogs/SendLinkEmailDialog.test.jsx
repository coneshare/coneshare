import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SendLinkEmailDialog } from '../../../components/dialogs/SendLinkEmailDialog';
import {
  emailMatchesAllowlist,
  getEmailSendDisabledReason,
} from '../../../utils/emailSharing';

const mockSendShareLinkEmail = vi.fn();
const mockSendFileRequestEmail = vi.fn();
const mockGetSupportedLanguages = vi.fn();

vi.mock('../../../services/api', () => ({
  sendShareLinkEmail: (...args) => mockSendShareLinkEmail(...args),
  sendFileRequestEmail: (...args) => mockSendFileRequestEmail(...args),
  getSupportedLanguages: (...args) => mockGetSupportedLanguages(...args),
}));

const mockUser = {
  id: 'usr-1',
  email: 'alice@company.com',
  name: 'Alice',
  language: 'en',
  email_configured: true,
  direct_email_sharing_enabled: true,
  max_email_invitation_recipients: 3,
};

vi.mock('../../../contexts/UserProvider', () => ({
  useUser: () => ({ user: mockUser, refreshUser: vi.fn() }),
}));

vi.mock('../../../contexts/BrandingProvider', () => ({
  useBranding: () => ({
    brandName: 'Acme Corp',
    brandLogoUrl: '/logo.svg',
    brandWebsiteUrl: 'https://acme.example.com',
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('SendLinkEmailDialog', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetSupportedLanguages.mockResolvedValue({
      data: [
        { code: 'en', name: 'English' },
        { code: 'zh-hans', name: '简体中文' },
        { code: 'de', name: 'Deutsch' },
      ],
    });
    mockSendShareLinkEmail.mockResolvedValue({
      data: { queued_recipients: 1, send_copy_to_sender: false },
    });
    mockSendFileRequestEmail.mockResolvedValue({
      data: { queued_recipients: 1, send_copy_to_sender: false },
    });
  });

  const baseShareLink = {
    id: 'lnk-1',
    slug: 'abc123',
    name: 'Board Deck Link',
    document_name: 'Board Deck.pdf',
    is_active: true,
    expires_at: null,
    has_password: true,
    requires_email_verification: true,
    require_nda: true,
    audience_mode: 'anyone',
    audience_emails: [],
  };

  it('parses multiple recipients, deduplicates, enforces cap, and submits payload', async () => {
    const onOpenChange = vi.fn();
    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={onOpenChange}
        targetType="shareLink"
        target={baseShareLink}
      />
    );

    const input = screen.getByLabelText('Recipients');
    fireEvent.change(input, { target: { value: 'Bob@Example.com, carol@example.com, bob@example.com' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(screen.getByText('bob@example.com')).toBeInTheDocument();
    expect(screen.getByText('carol@example.com')).toBeInTheDocument();
    expect(screen.getByText('2 / 3')).toBeInTheDocument();

    // Exceed max recipients (cap=3)
    fireEvent.change(input, { target: { value: 'dave@example.com, eve@example.com' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(screen.getByText(/at most 3 recipients/i)).toBeInTheDocument();

    // Enter personal message and submit
    fireEvent.change(screen.getByLabelText(/Personal message/i), {
      target: { value: 'Please review before Friday.' },
    });

    fireEvent.click(screen.getByRole('button', { name: /Send Email/i }));

    await waitFor(() => {
      expect(mockSendShareLinkEmail).toHaveBeenCalledWith(
        'lnk-1',
        expect.objectContaining({
          recipients: ['bob@example.com', 'carol@example.com', 'dave@example.com'],
          message: 'Please review before Friday.',
          language: 'en',
          send_copy_to_sender: false,
        }),
        { skipErrorToast: true }
      );
    });
    expect(onOpenChange).toHaveBeenCalledWith(false);
  });

  it('supports allowlist quick-pick and blocks disallowed recipients', async () => {
    const allowlistLink = {
      ...baseShareLink,
      audience_mode: 'allowlist',
      audience_emails: ['allowed@partner.com', '*@trusted.org'],
    };

    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={allowlistLink}
      />
    );

    // Quick-pick concrete allowlist email
    fireEvent.click(screen.getByRole('button', { name: '+ allowed@partner.com' }));
    expect(screen.getByText('allowed@partner.com')).toBeInTheDocument();

    // Enter disallowed email
    const input = screen.getByLabelText('Recipients');
    fireEvent.change(input, { target: { value: 'intruder@evil.com' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    expect(screen.getByText(/Not in link allowlist: intruder@evil.com/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Send Email/i })).toBeDisabled();

    // Remove disallowed email -> submit becomes enabled
    fireEvent.click(screen.getByLabelText('Remove intruder@evil.com'));
    expect(screen.getByRole('button', { name: /Send Email/i })).not.toBeDisabled();
  });

  it('updates default subject when switching language unless manually edited and renders approximate preview', () => {
    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={baseShareLink}
      />
    );

    const subjectInput = screen.getByLabelText('Subject');
    expect(subjectInput.value).toContain("Alice shared 'Board Deck.pdf' with you");

    // Switch to Chinese -> default subject updates automatically
    fireEvent.change(screen.getByLabelText('Email language'), { target: { value: 'zh-hans' } });
    expect(subjectInput.value).toContain('Alice 与您分享了“Board Deck.pdf”');

    // Manually edit subject -> switching language preserves custom subject
    fireEvent.change(subjectInput, { target: { value: 'Custom Subject Line' } });
    fireEvent.change(screen.getByLabelText('Email language'), { target: { value: 'de' } });
    expect(subjectInput.value).toBe('Custom Subject Line');

    // Switch to Preview tab
    fireEvent.click(screen.getByRole('button', { name: /Preview/i }));
    expect(screen.getByText(/Approximate preview/i)).toBeInTheDocument();
    expect(screen.getByText('Custom Subject Line')).toBeInTheDocument();
    expect(screen.getByText(/Acme Corp/)).toBeInTheDocument();
    expect(screen.getByText(/\/view\/abc123/)).toBeInTheDocument();
  });

  it('submits FileRequest email invitations via sendFileRequestEmail', async () => {
    const fileRequest = {
      id: 'fr-1',
      slug: 'upload-slug-1',
      name: 'KYB Documents',
      is_active: true,
      expires_at: null,
      allowed_file_types: ['.pdf'],
      max_file_size: 5 * 1024 * 1024,
    };

    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="fileRequest"
        target={fileRequest}
      />
    );

    const input = screen.getByLabelText('Recipients');
    fireEvent.change(input, { target: { value: 'vendor@example.com' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    fireEvent.click(screen.getByRole('button', { name: /Send Email/i }));

    await waitFor(() => {
      expect(mockSendFileRequestEmail).toHaveBeenCalledWith(
        'fr-1',
        expect.objectContaining({
          recipients: ['vendor@example.com'],
        }),
        { skipErrorToast: true }
      );
    });
  });

  it('computes disabled reasons for admin toggle, unconfigured SMTP, inactive, and expired targets', () => {
    const t = (key) => key;
    const activeTarget = { is_active: true, expires_at: null };

    expect(
      getEmailSendDisabledReason(activeTarget, { direct_email_sharing_enabled: false, email_configured: true }, t)
    ).toBe('sendEmail.disabledByAdmin');
    expect(
      getEmailSendDisabledReason(activeTarget, { direct_email_sharing_enabled: true, email_configured: false }, t)
    ).toBe('sendEmail.smtpNotConfigured');
    expect(
      getEmailSendDisabledReason({ is_active: false, expires_at: null }, { email_configured: true }, t)
    ).toBe('sendEmail.inactiveTarget');
    expect(
      getEmailSendDisabledReason({ is_active: true, expires_at: '2020-01-01T00:00:00Z' }, { email_configured: true }, t)
    ).toBe('sendEmail.expiredTarget');
    expect(
      getEmailSendDisabledReason(activeTarget, { direct_email_sharing_enabled: true, email_configured: true }, t)
    ).toBeNull();
  });

  it('recognizes managed dataroom links (target_type/target_name) and caps default subject to 200 chars', () => {
    const managedDataroomLink = {
      id: 'lnk-dr',
      slug: 'dr123',
      name: 'Investors Alias',
      target_type: 'dataroom',
      target_name: 'Series A Room',
      is_active: true,
      expires_at: null,
    };

    const { rerender } = render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={managedDataroomLink}
      />
    );

    const subjectInput = screen.getByLabelText('Subject');
    expect(subjectInput.value).toBe("Alice shared dataroom 'Series A Room' with you");
    fireEvent.click(screen.getByRole('button', { name: /Preview/i }));
    expect(screen.getByText('Open Dataroom')).toBeInTheDocument();

    // Very long target name truncates default subject to <= 200 chars
    const longLink = {
      ...managedDataroomLink,
      id: 'lnk-long',
      target_name: 'A'.repeat(220),
    };
    rerender(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={longLink}
      />
    );
    expect(screen.getByLabelText('Subject').value.length).toBeLessThanOrEqual(200);
  });

  it('warns when Add All allowlist omits recipients due to existing items and switches from Preview on validation error', async () => {
    const allowlistLink = {
      ...baseShareLink,
      audience_mode: 'allowlist',
      audience_emails: ['a@partner.com', 'b@partner.com', '*@trusted.org'],
    };

    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={allowlistLink}
      />
    );

    // Pre-add 2 wildcard recipients (cap = 3)
    const input = screen.getByLabelText('Recipients');
    fireEvent.change(input, { target: { value: 'x@trusted.org, y@trusted.org' } });
    fireEvent.keyDown(input, { key: 'Enter' });

    // Add all concrete allowlist emails (2 entries) -> only 1 fits, 1 omitted -> warning must show
    fireEvent.click(screen.getByRole('button', { name: /Add all allowlisted emails/i }));
    expect(screen.getByText(/at most 3 recipients/i)).toBeInTheDocument();

    // Enter invalid text, switch to Preview, click Send -> switches back to Compose showing error
    fireEvent.change(input, { target: { value: 'not-an-email' } });
    fireEvent.click(screen.getByRole('button', { name: /Preview/i }));
    expect(screen.getByText(/Approximate preview/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Send Email/i }));
    expect(screen.getByText(/Invalid email address\(es\): not-an-email/i)).toBeInTheDocument();
  });

  it('surfaces field-only backend errors and matches repeated wildcard patterns without ReDoS', async () => {
    mockSendShareLinkEmail.mockRejectedValueOnce({
      response: { data: { subject: ['Subject is too long.'] } },
    });

    render(
      <SendLinkEmailDialog
        isOpen
        onOpenChange={vi.fn()}
        targetType="shareLink"
        target={baseShareLink}
      />
    );

    const input = screen.getByLabelText('Recipients');
    fireEvent.change(input, { target: { value: 'bob@example.com' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.click(screen.getByRole('button', { name: /Send Email/i }));

    await waitFor(() => {
      expect(screen.getByText(/Subject is too long\./i)).toBeInTheDocument();
    });

    // Non-backtracking glob handles repeated/separated wildcards instantaneously
    expect(emailMatchesAllowlist('alice.smith@example.com', ['************@partner.com'])).toBe(false);
    expect(emailMatchesAllowlist('alice.smith@partner.com', ['*.*@partner.com'])).toBe(true);
    expect(emailMatchesAllowlist('bob@partner.com', ['@partner.com'])).toBe(true);
    expect(emailMatchesAllowlist('alice@eu.lpfirm.com', ['*@*.lpfirm.com'])).toBe(true);
    expect(emailMatchesAllowlist('alice+tag@company.co.uk', ['alice+*@company.co.uk'])).toBe(true);
    expect(emailMatchesAllowlist('abc', ['ab*bc'])).toBe(false);
  });
});
