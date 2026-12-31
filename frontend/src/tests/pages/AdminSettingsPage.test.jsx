import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { AdminSettingsPage } from '../../pages/AdminSettingsPage';
import * as api from '../../services/api';
import '../../i18n';

vi.mock('../../services/api', () => ({
  getAdminSettings: vi.fn(),
  updateAdminSetting: vi.fn(),
  getAdminPaperlessConnection: vi.fn(),
  getAdminPaperlessTags: vi.fn(),
}));

const SAMPLE_SETTINGS = [
  {
    key: 'ENABLE_PUBLIC_SIGNUP',
    value: false,
    value_type: 'bool',
    raw_value: 'false',
    description: 'Enable public signup with email verification.',
  },
  {
    key: 'MAX_FILES_PER_UPLOAD',
    value: 10,
    value_type: 'int',
    raw_value: '10',
    description: 'Maximum files per upload.',
  },
  {
    key: 'MAX_WATERMARK_FILE_SIZE_MB',
    value: 100,
    value_type: 'int',
    raw_value: '100',
    description: 'Max file size in MB for on-the-fly watermark generation.',
  },
  {
    key: 'ENABLE_DIRECT_EMAIL_SHARING',
    value: true,
    value_type: 'bool',
    raw_value: 'true',
    description: 'Allow authenticated users to send invitations via email.',
  },
  {
    key: 'EMAIL_ARCHIVE_BCC_ADDRESS',
    value: '',
    value_type: 'string',
    raw_value: '',
    description: 'Optional BCC archive address.',
  },
  {
    key: 'ENABLED_CLOUD_PROVIDERS',
    value: ['dropbox'],
    value_type: 'json',
    raw_value: '["dropbox"]',
    description: 'JSON list of enabled cloud providers.',
  },
  {
    key: 'DROPBOX_APP_KEY',
    value: 'dbx-key',
    value_type: 'string',
    raw_value: 'dbx-key',
    description: 'API Key for Dropbox integration.',
  },
  {
    key: 'GOOGLE_DRIVE_CLIENT_ID',
    value: '',
    value_type: 'string',
    raw_value: '',
    description: 'Client ID for Google Drive integration.',
  },
  {
    key: 'CLOUD_IMPORT_FOLDER_MAPPING',
    value: { dropbox: 'Dropbox Imports' },
    value_type: 'json',
    raw_value: '{"dropbox":"Dropbox Imports"}',
    description: 'JSON mapping of provider IDs to default folder names.',
  },
];

describe('AdminSettingsPage tabbed settings layout', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    api.getAdminSettings.mockResolvedValue({ data: SAMPLE_SETTINGS });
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
  });

  it('renders General tab with security and quota subsections and batch-saves multiple edits', async () => {
    api.updateAdminSetting
      .mockResolvedValueOnce({
        data: { key: 'ENABLE_PUBLIC_SIGNUP', value: true, value_type: 'bool', raw_value: 'true' },
      })
      .mockResolvedValueOnce({
        data: { key: 'MAX_FILES_PER_UPLOAD', value: 25, value_type: 'int', raw_value: '25' },
      });

    render(
      <MemoryRouter>
        <AdminSettingsPage />
      </MemoryRouter>
    );

    expect(await screen.findByRole('heading', { name: /security/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /uploads & quotas/i })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /preview & watermark/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/max watermark file size/i)).toHaveValue(100);
    expect(screen.queryByRole('tab', { name: /other/i })).not.toBeInTheDocument();

    const signupSwitch = screen.getByRole('switch', { name: /public signup/i });
    const filesInput = screen.getByLabelText(/max files per upload/i);

    fireEvent.click(signupSwitch);
    fireEvent.change(filesInput, { target: { value: '25' } });

    expect(screen.getByText(/2 unsaved change/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => {
      expect(api.updateAdminSetting).toHaveBeenCalledWith('ENABLE_PUBLIC_SIGNUP', true);
      expect(api.updateAdminSetting).toHaveBeenCalledWith('MAX_FILES_PER_UPLOAD', 25);
    });
  });

  it('validates email tab fields and preserves drafts across tab navigation', async () => {
    render(
      <MemoryRouter initialEntries={['/admin/settings?tab=email']}>
        <AdminSettingsPage />
      </MemoryRouter>
    );

    const bccInput = await screen.findByLabelText(/archive bcc email address/i);
    fireEvent.change(bccInput, { target: { value: 'not-an-email' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(api.updateAdminSetting).not.toHaveBeenCalled();

    // Fix value, switch to General tab and back -> draft preserved
    fireEvent.change(bccInput, { target: { value: 'archive@example.com' } });
    fireEvent.mouseDown(screen.getByRole('tab', { name: /general/i }));
    fireEvent.click(screen.getByRole('tab', { name: /general/i }));
    expect(await screen.findByLabelText(/max files per upload/i)).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByRole('tab', { name: /email distribution/i }));
    fireEvent.click(screen.getByRole('tab', { name: /email distribution/i }));
    expect(await screen.findByDisplayValue('archive@example.com')).toBeInTheDocument();
  });

  it('renders Cloud provider cards and Paperless card inside Integrations tab and syncs provider switch', async () => {
    api.updateAdminSetting.mockResolvedValue({
      data: {
        key: 'ENABLED_CLOUD_PROVIDERS',
        value: ['dropbox', 'google_drive'],
        value_type: 'json',
        raw_value: '["dropbox","google_drive"]',
      },
    });

    render(
      <MemoryRouter initialEntries={['/admin/settings?tab=integrations']}>
        <AdminSettingsPage />
      </MemoryRouter>
    );

    const googleSwitch = await screen.findByRole('switch', { name: 'Google Drive' });
    expect(googleSwitch).toHaveAttribute('aria-checked', 'false');
    expect(screen.getByRole('switch', { name: 'Dropbox' })).toHaveAttribute('aria-checked', 'true');
    expect(await screen.findByRole('heading', { name: 'Paperless-ngx' })).toBeInTheDocument();

    fireEvent.click(googleSwitch);
    const [cloudSaveBtn] = screen.getAllByRole('button', { name: /save changes/i });
    fireEvent.click(cloudSaveBtn);

    await waitFor(() => {
      expect(api.updateAdminSetting).toHaveBeenCalledWith('ENABLED_CLOUD_PROVIDERS', [
        'dropbox',
        'google_drive',
      ]);
    });

    // Switching away and back to Integrations must not re-fetch Paperless config repeatedly
    expect(api.getAdminPaperlessConnection).toHaveBeenCalledTimes(1);
    fireEvent.mouseDown(screen.getByRole('tab', { name: /general/i }));
    fireEvent.click(screen.getByRole('tab', { name: /general/i }));
    fireEvent.mouseDown(screen.getByRole('tab', { name: /integrations/i }));
    fireEvent.click(screen.getByRole('tab', { name: /integrations/i }));
    expect(api.getAdminPaperlessConnection).toHaveBeenCalledTimes(1);
  });

  it('searches across all tabs including Paperless', async () => {
    render(
      <MemoryRouter>
        <AdminSettingsPage />
      </MemoryRouter>
    );

    const searchInput = await screen.findByRole('searchbox', { name: /search settings/i });
    fireEvent.change(searchInput, { target: { value: 'bcc' } });

    expect(await screen.findByLabelText(/archive bcc email address/i)).toBeInTheDocument();
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: 'paperless' } });
    expect(await screen.findByRole('heading', { name: 'Paperless-ngx' })).toBeInTheDocument();
  });

  it('keeps the advanced cloud mapping details panel open while fixing invalid JSON', async () => {
    render(
      <MemoryRouter initialEntries={['/admin/settings?tab=integrations']}>
        <AdminSettingsPage />
      </MemoryRouter>
    );

    const summary = await screen.findByText(/advanced: default import folder mapping/i);
    const details = summary.closest('details');
    fireEvent.click(summary);

    const textarea = screen.getByLabelText(/default import folder mapping/i);
    fireEvent.change(textarea, { target: { value: '{invalid json' } });

    const [cloudSaveBtn] = screen.getAllByRole('button', { name: /save changes/i });
    fireEvent.click(cloudSaveBtn);

    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expect(details).toHaveAttribute('open');

    // Typing a correction clears the error but must NOT collapse <details>
    fireEvent.change(textarea, { target: { value: '{"dropbox":"Dropbox Imports"}' } });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(details).toHaveAttribute('open');
  });
});
