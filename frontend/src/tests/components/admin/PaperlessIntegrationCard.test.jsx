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
});
