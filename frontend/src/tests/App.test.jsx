import { render, screen } from '@testing-library/react';
import { describe, it, expect, vi } from 'vitest';
import { MemoryRouter } from 'react-router';
import App from '../App';

const toasterSpy = vi.fn();

vi.mock('sonner', () => ({
  Toaster: (props) => {
    toasterSpy(props);
    return <div data-testid="global-toaster" data-position={props.position} />;
  },
  toast: {
    success: vi.fn(),
    error: vi.fn(),
  },
}));

vi.mock('../services/authService', () => ({
  authService: {
    getPublicSettings: vi.fn().mockResolvedValue({}),
  },
}));

describe('App', () => {
  it('renders a single global Toaster positioned at top-center', () => {
    render(
      <MemoryRouter initialEntries={['/login']}>
        <App />
      </MemoryRouter>
    );

    const toaster = screen.getByTestId('global-toaster');
    expect(toaster).toHaveAttribute('data-position', 'top-center');
    expect(toasterSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        richColors: true,
        position: 'top-center',
      })
    );
  });
});
