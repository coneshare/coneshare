import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import PasswordSettingsPage from '../../pages/PasswordSettingsPage';
import { setPassword } from '../../services/api';
import { authService } from '../../services/authService';
import { useUser } from '../../contexts/UserProvider';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom');
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key) => key,
  }),
}));

vi.mock('sonner', () => ({
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock('../../components/settings/SettingsTabs', () => ({
  SettingsTabs: () => <div data-testid="settings-tabs" />,
}));

vi.mock('../../services/api', () => ({
  setPassword: vi.fn(),
}));

vi.mock('../../services/authService', () => ({
  authService: {
    logout: vi.fn(),
    clearTokens: vi.fn(),
  },
}));

vi.mock('../../contexts/UserProvider', () => ({
  useUser: vi.fn(),
}));

describe('PasswordSettingsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('clears session locally via handleLogout({ skipServerLogout: true }) without calling server logout', async () => {
    const mockHandleLogout = vi.fn().mockResolvedValue(undefined);
    useUser.mockReturnValue({ handleLogout: mockHandleLogout });
    setPassword.mockResolvedValue({ status: 204 });

    render(
      <MemoryRouter>
        <PasswordSettingsPage />
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText('settings.currentPassword'), {
      target: { value: 'OldPass123!' },
    });
    fireEvent.change(screen.getByLabelText('settings.newPassword'), {
      target: { value: 'NewPass456!' },
    });
    fireEvent.change(screen.getByLabelText('settings.confirmPassword'), {
      target: { value: 'NewPass456!' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'settings.savePassword' }));

    await waitFor(() => {
      expect(setPassword).toHaveBeenCalledWith({
        old_password: 'OldPass123!',
        new_password1: 'NewPass456!',
        new_password2: 'NewPass456!',
      });
      expect(mockHandleLogout).toHaveBeenCalledWith({ skipServerLogout: true });
      expect(authService.logout).not.toHaveBeenCalled();
    });
  });

  it('falls back to clearTokens and navigate when rendered outside UserProvider', async () => {
    useUser.mockReturnValue(null);
    setPassword.mockResolvedValue({ status: 204 });

    render(
      <MemoryRouter>
        <PasswordSettingsPage />
      </MemoryRouter>
    );

    fireEvent.change(screen.getByLabelText('settings.currentPassword'), {
      target: { value: 'OldPass123!' },
    });
    fireEvent.change(screen.getByLabelText('settings.newPassword'), {
      target: { value: 'NewPass456!' },
    });
    fireEvent.change(screen.getByLabelText('settings.confirmPassword'), {
      target: { value: 'NewPass456!' },
    });

    fireEvent.click(screen.getByRole('button', { name: 'settings.savePassword' }));

    await waitFor(() => {
      expect(authService.clearTokens).toHaveBeenCalledTimes(1);
      expect(authService.logout).not.toHaveBeenCalled();
      expect(mockNavigate).toHaveBeenCalledWith('/login');
    });
  });
});
