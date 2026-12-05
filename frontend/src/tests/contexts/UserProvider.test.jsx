import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { UserProvider, useUser } from '../../contexts/UserProvider';
import * as api from '../../services/api';
import { authService } from '../../services/authService';
import { jwtDecode } from 'jwt-decode';

vi.mock('jwt-decode', () => ({
  jwtDecode: vi.fn(),
}));

vi.mock('../../services/api', () => ({
  getUser: vi.fn(),
}));

vi.mock('../../services/authService', () => ({
  authService: {
    logout: vi.fn(),
    clearTokens: vi.fn(),
  },
}));

const mockNavigate = vi.fn();
vi.mock('react-router-dom', () => ({
  useNavigate: () => mockNavigate,
}));

function TestConsumer() {
  const { user, handleLogout } = useUser();
  return (
    <div>
      <span data-testid="user-name">{user ? user.name : 'No User'}</span>
      <span data-testid="user-id">{user ? user.id : 'No ID'}</span>
      <button onClick={() => handleLogout({ skipServerLogout: true })}>
        Skip Server Logout
      </button>
    </div>
  );
}

describe('UserProvider', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
  });

  it('fetches user when only access_token is present in localStorage', async () => {
    localStorage.setItem('access_token', 'mock_access_token');
    jwtDecode.mockReturnValue({ user_id: 101 });
    api.getUser.mockResolvedValue({ data: { id: 101, name: 'Alice' } });

    render(
      <UserProvider>
        <TestConsumer />
      </UserProvider>
    );

    await waitFor(() => {
      expect(api.getUser).toHaveBeenCalledWith(101);
      expect(screen.getByTestId('user-name')).toHaveTextContent('Alice');
    });
  });

  it('fetches user when only refresh_token is present in localStorage', async () => {
    localStorage.setItem('refresh_token', 'mock_refresh_token');
    jwtDecode.mockReturnValue({ user_id: 202 });
    api.getUser.mockResolvedValue({ data: { id: 202, name: 'Bob' } });

    render(
      <UserProvider>
        <TestConsumer />
      </UserProvider>
    );

    await waitFor(() => {
      expect(jwtDecode).toHaveBeenCalledWith('mock_refresh_token');
      expect(api.getUser).toHaveBeenCalledWith(202);
      expect(screen.getByTestId('user-name')).toHaveTextContent('Bob');
    });
  });

  it('does not attempt to fetch user when neither token is present', async () => {
    render(
      <UserProvider>
        <TestConsumer />
      </UserProvider>
    );

    expect(screen.getByTestId('user-name')).toHaveTextContent('No User');
    expect(api.getUser).not.toHaveBeenCalled();
    expect(jwtDecode).not.toHaveBeenCalled();
  });

  it('clears local tokens and user without calling server logout when skipServerLogout is true', async () => {
    localStorage.setItem('access_token', 'mock_access_token');
    jwtDecode.mockReturnValue({ user_id: 101 });
    api.getUser.mockResolvedValue({ data: { id: 101, name: 'Alice' } });

    render(
      <UserProvider>
        <TestConsumer />
      </UserProvider>
    );

    await waitFor(() => {
      expect(screen.getByTestId('user-name')).toHaveTextContent('Alice');
    });

    fireEvent.click(screen.getByText('Skip Server Logout'));

    await waitFor(() => {
      expect(authService.clearTokens).toHaveBeenCalledTimes(1);
      expect(authService.logout).not.toHaveBeenCalled();
      expect(screen.getByTestId('user-name')).toHaveTextContent('No User');
      expect(mockNavigate).toHaveBeenCalledWith('/login');
    });
  });
});
