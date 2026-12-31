import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { PaperlessIntegrationCard } from '../../../components/admin/PaperlessIntegrationCard';
import * as api from '../../../services/api';

vi.mock('../../../services/api', () => ({
  getAdminPaperlessConnection: vi.fn(),
  updateAdminPaperlessConnection: vi.fn(),
  deleteAdminPaperlessConnection: vi.fn(),
  testAdminPaperlessConnection: vi.fn(),
  getAdminPaperlessTags: vi.fn(),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

describe('PaperlessIntegrationCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    api.getAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: false,
        base_url: '',
        has_token: false,
        default_tag_ids: [],
        last_tested_at: null,
        last_test_ok: null,
        last_test_error: '',
      },
    });
    api.getAdminPaperlessTags.mockResolvedValue({
      data: {
        tags: [
          { id: 3, name: 'Signed' },
          { id: 7, name: 'Coneshare' },
        ],
      },
    });
  });

  it('auto-enables when filling URL and token from unconnected state and saves without manual toggle', async () => {
    const onConnectionChange = vi.fn().mockResolvedValue(undefined);
    api.updateAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [],
      },
    });

    render(<PaperlessIntegrationCard onConnectionChange={onConnectionChange} />);

    const urlInput = await screen.findByLabelText(/paperless-ngx base url/i);
    const toggle = screen.getByRole('switch');
    expect(toggle).toHaveAttribute('aria-checked', 'false');

    fireEvent.change(urlInput, { target: { value: 'https://paperless.example.com' } });
    fireEvent.change(screen.getByLabelText(/api token/i), { target: { value: 'secret-token-abc' } });

    expect(toggle).toHaveAttribute('aria-checked', 'true');

    fireEvent.click(screen.getByRole('button', { name: /save/i }));

    await waitFor(() => {
      expect(api.updateAdminPaperlessConnection).toHaveBeenCalledWith({
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        api_token: 'secret-token-abc',
        default_tag_ids: [],
      });
    });
    expect(onConnectionChange).toHaveBeenCalled();
  });

  it('respects explicit toggle off after filling URL and token', async () => {
    api.updateAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: false,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [],
      },
    });

    render(<PaperlessIntegrationCard />);

    const urlInput = await screen.findByLabelText(/paperless-ngx base url/i);
    fireEvent.change(urlInput, { target: { value: 'https://paperless.example.com' } });
    fireEvent.change(screen.getByLabelText(/api token/i), { target: { value: 'secret-token-abc' } });

    const toggle = screen.getByRole('switch');
    expect(toggle).toHaveAttribute('aria-checked', 'true');

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-checked', 'false');

    // Editing URL again should not re-enable after user explicitly turned it off
    fireEvent.change(urlInput, { target: { value: 'https://paperless2.example.com' } });
    expect(toggle).toHaveAttribute('aria-checked', 'false');

    fireEvent.click(screen.getByRole('button', { name: /save/i }));
    await waitFor(() => {
      expect(api.updateAdminPaperlessConnection).toHaveBeenCalledWith({
        is_enabled: false,
        base_url: 'https://paperless2.example.com',
        api_token: 'secret-token-abc',
        default_tag_ids: [],
      });
    });
  });

  it('loads saved config, preserves blank token, and allows selecting default tags', async () => {
    api.getAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [3],
        last_tested_at: null,
        last_test_ok: null,
        last_test_error: '',
      },
    });
    api.updateAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [3, 7],
      },
    });

    render(<PaperlessIntegrationCard />);

    expect(await screen.findByText(/token saved/i)).toBeInTheDocument();
    const coneshareTag = await screen.findByLabelText('Coneshare');
    fireEvent.click(coneshareTag);

    fireEvent.click(screen.getByRole('button', { name: /save/i }));

    await waitFor(() => {
      expect(api.updateAdminPaperlessConnection).toHaveBeenCalledWith({
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        default_tag_ids: [3, 7],
      });
    });
  });

  it('runs Test Connection and displays result banner', async () => {
    api.testAdminPaperlessConnection.mockResolvedValue({
      data: { ok: true, detail: 'Connected to Paperless-ngx successfully.', tested_at: '2026-12-30T10:00:00Z' },
    });

    render(<PaperlessIntegrationCard />);

    const urlInput = await screen.findByLabelText(/paperless-ngx base url/i);
    fireEvent.change(urlInput, { target: { value: 'https://paperless.example.com' } });
    fireEvent.change(screen.getByLabelText(/api token/i), { target: { value: 'tok-1' } });

    fireEvent.click(screen.getByRole('button', { name: /test connection/i }));

    expect(await screen.findByText(/connected to paperless-ngx successfully/i)).toBeInTheDocument();
  });

  it('clears stale test banner when saving changed credentials returns null last_tested_at', async () => {
    api.getAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless-old.example.com',
        has_token: true,
        default_tag_ids: [],
        last_tested_at: '2026-12-30T10:00:00Z',
        last_test_ok: true,
        last_test_error: '',
      },
    });
    api.updateAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless-new.example.com',
        has_token: true,
        default_tag_ids: [],
        last_tested_at: null,
        last_test_ok: null,
        last_test_error: '',
      },
    });

    render(<PaperlessIntegrationCard />);

    expect(await screen.findByText(/connected to paperless-ngx/i)).toBeInTheDocument();

    const urlInput = screen.getByLabelText(/paperless-ngx base url/i);
    fireEvent.change(urlInput, { target: { value: 'https://paperless-new.example.com' } });
    fireEvent.click(screen.getByRole('button', { name: /save/i }));

    await waitFor(() => {
      expect(screen.queryByText(/connected to paperless-ngx/i)).not.toBeInTheDocument();
    });
  });

  it('uses localized common.show/common.hide labels for the token visibility toggle', async () => {
    render(<PaperlessIntegrationCard />);

    const showBtn = await screen.findByRole('button', { name: 'Show' });
    expect(showBtn).toHaveAttribute('title', 'Show');

    fireEvent.click(showBtn);
    const hideBtn = screen.getByRole('button', { name: 'Hide' });
    expect(hideBtn).toHaveAttribute('title', 'Hide');
  });

  it('clears test result on credential edits and discards stale in-flight test responses', async () => {
    let resolveTest;
    api.testAdminPaperlessConnection.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveTest = resolve;
        })
    );

    render(<PaperlessIntegrationCard />);

    const urlInput = await screen.findByLabelText(/paperless-ngx base url/i);
    const tokenInput = screen.getByLabelText(/api token/i);
    fireEvent.change(urlInput, { target: { value: 'https://paperless-a.example.com' } });
    fireEvent.change(tokenInput, { target: { value: 'tok-a' } });

    fireEvent.click(screen.getByRole('button', { name: /test connection/i }));

    // Edit URL while test is still in flight
    fireEvent.change(urlInput, { target: { value: 'https://paperless-b.example.com' } });

    // Stale response resolves after URL changed -> must be discarded
    resolveTest({
      data: { ok: true, detail: 'Connected to Paperless-ngx successfully.', tested_at: '2026-12-30T10:00:00Z' },
    });

    await waitFor(() => {
      expect(screen.getByRole('button', { name: /test connection/i })).not.toBeDisabled();
    });
    expect(screen.queryByText(/connected to paperless-ngx/i)).not.toBeInTheDocument();

    // Now complete a test for current credentials, then edit token -> banner clears immediately
    api.testAdminPaperlessConnection.mockResolvedValueOnce({
      data: { ok: true, detail: 'Connected to Paperless-ngx successfully.', tested_at: '2026-12-30T10:01:00Z' },
    });
    fireEvent.click(screen.getByRole('button', { name: /test connection/i }));
    expect(await screen.findByText(/connected to paperless-ngx successfully/i)).toBeInTheDocument();

    fireEvent.change(tokenInput, { target: { value: 'tok-b' } });
    expect(screen.queryByText(/connected to paperless-ngx/i)).not.toBeInTheDocument();
  });

  it('blocks saving when initial GET fails and allows retrying until config loads', async () => {
    api.getAdminPaperlessConnection
      .mockRejectedValueOnce(new Error('Network down'))
      .mockResolvedValueOnce({
        data: {
          is_enabled: true,
          base_url: 'https://paperless.example.com',
          has_token: true,
          default_tag_ids: [3],
          last_tested_at: null,
          last_test_ok: null,
          last_test_error: '',
        },
      });

    render(<PaperlessIntegrationCard />);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /save/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /retry/i }));
    expect(await screen.findByDisplayValue('https://paperless.example.com')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /save/i })).toBeInTheDocument();
  });

  it('renders unavailable saved default tags as removable entries and disables tag checkboxes while saving', async () => {
    let resolveSave;
    api.getAdminPaperlessConnection.mockResolvedValue({
      data: {
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [99, 7],
        last_tested_at: null,
        last_test_ok: null,
        last_test_error: '',
      },
    });
    api.getAdminPaperlessTags.mockResolvedValue({
      data: { tags: [{ id: 7, name: 'Coneshare' }] },
    });
    api.updateAdminPaperlessConnection.mockImplementation(
      () =>
        new Promise((resolve) => {
          resolveSave = resolve;
        })
    );

    render(<PaperlessIntegrationCard />);

    const missingTagCheckbox = await screen.findByLabelText('#99');
    expect(missingTagCheckbox).toBeChecked();
    fireEvent.click(missingTagCheckbox);
    expect(screen.queryByLabelText('#99')).not.toBeInTheDocument();

    const coneshareCheckbox = screen.getByLabelText('Coneshare');
    fireEvent.click(screen.getByRole('button', { name: /save/i }));

    await waitFor(() => {
      expect(coneshareCheckbox).toBeDisabled();
    });

    resolveSave({
      data: {
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        has_token: true,
        default_tag_ids: [7],
      },
    });
    await waitFor(() => {
      expect(api.updateAdminPaperlessConnection).toHaveBeenCalledWith({
        is_enabled: true,
        base_url: 'https://paperless.example.com',
        default_tag_ids: [7],
      });
    });
  });
});
