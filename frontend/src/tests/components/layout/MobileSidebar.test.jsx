import { render, screen, fireEvent, within, cleanup, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter, Routes, Route, useNavigate } from 'react-router-dom';
import Header from '../../../components/layout/Header';
import Sidebar from '../../../components/layout/Sidebar';
import MainLayout from '../../../components/layout/MainLayout';
import { SidebarProvider } from '../../../components/layout/SidebarProvider';
import { BreadcrumbProvider } from '../../../components/layout/BreadcrumbProvider';
import * as UserProviderModule from '../../../contexts/UserProvider';
import * as BrandingProviderModule from '../../../contexts/BrandingProvider';
import * as UploadProviderModule from '../../../contexts/UploadProvider';
import i18n from '../../../i18n';

const mockUser = {
  id: 'u1',
  name: 'Alice Smith',
  email: 'alice@example.com',
  file_size_quota_mb: 1000,
  total_document_size: 104857600,
};

function renderMobileLayout({ initialRoute = '/links', handleLogout = vi.fn() } = {}) {
  vi.spyOn(UserProviderModule, 'useUser').mockReturnValue({
    user: mockUser,
    handleLogout,
    refreshUser: vi.fn(),
  });

  vi.spyOn(BrandingProviderModule, 'useBranding').mockReturnValue({
    brandName: 'Coneshare',
    brandLogoUrl: '/logo.svg',
    brandWebsiteUrl: '',
  });

  return {
    handleLogout,
    ...render(
      <MemoryRouter initialEntries={[initialRoute]}>
        <SidebarProvider>
          <BreadcrumbProvider>
            <Sidebar />
            <Header />
            <Routes>
              <Route path="/links" element={<div>Links View</div>} />
              <Route path="/documents" element={<div>Documents View</div>} />
              <Route path="/settings" element={<div>Settings View</div>} />
              <Route path="/" element={<div>Dashboard View</div>} />
            </Routes>
          </BreadcrumbProvider>
        </SidebarProvider>
      </MemoryRouter>
    ),
  };
}

function ProgrammaticNavigator({ onReady }) {
  const navigate = useNavigate();
  onReady(navigate);
  return <div>Links View</div>;
}

describe('Mobile Sidebar Navigation', () => {
  beforeEach(async () => {
    window.localStorage.clear();
    await i18n.changeLanguage('en');
  });

  afterEach(async () => {
    cleanup();
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    window.localStorage.clear();
    await i18n.changeLanguage('en');
  });

  it('opens the mobile sidebar drawer from the Header menu button and closes on link click', () => {
    renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    const menuButton = within(header).getByRole('button', { name: 'Toggle sidebar' });
    expect(menuButton).toHaveAttribute('aria-expanded', 'false');
    expect(menuButton).not.toHaveAttribute('aria-controls');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

    fireEvent.click(menuButton);

    const drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    expect(drawer).toHaveAttribute('id', 'mobile-sidebar');
    expect(menuButton).toHaveAttribute('aria-expanded', 'true');
    expect(menuButton).toHaveAttribute('aria-controls', 'mobile-sidebar');

    const docsLink = within(drawer).getByRole('link', { name: 'Documents' });
    fireEvent.click(docsLink);

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(menuButton).not.toHaveAttribute('aria-controls');
    expect(screen.getByText('Documents View')).toBeInTheDocument();
  });

  it('closes the mobile drawer and navigates home when clicking the brand logo link', () => {
    renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    fireEvent.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));

    const drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    fireEvent.click(within(drawer).getByRole('link', { name: 'Coneshare Home' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('Dashboard View')).toBeInTheDocument();
  });

  it('closes the mobile drawer when navigating or logging out via NavUser', async () => {
    const user = userEvent.setup();
    const { handleLogout } = renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    await user.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));

    let drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    await user.click(within(drawer).getByRole('button', { name: /Alice Smith/i }));
    await user.click(screen.getByRole('menuitem', { name: 'Profile' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('Settings View')).toBeInTheDocument();

    await user.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));
    drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    await user.click(within(drawer).getByRole('button', { name: /Alice Smith/i }));
    await user.click(screen.getByRole('menuitem', { name: 'Log Out' }));

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(handleLogout).toHaveBeenCalledTimes(1);
  });

  it('renders mobile drawer expanded even when desktop sidebar is collapsed', () => {
    renderMobileLayout({ initialRoute: '/links' });

    // Collapse desktop sidebar via shortcut
    fireEvent.keyDown(window, { key: ']' });

    // Open mobile drawer
    const header = screen.getByRole('banner');
    const menuButton = within(header).getByRole('button', { name: 'Toggle sidebar' });
    fireEvent.click(menuButton);

    const drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    const linksLabel = within(drawer).getByText('Links');
    expect(linksLabel).not.toHaveClass('hidden');
    expect(within(drawer).getByText('Alice Smith')).toBeInTheDocument();
  });

  it('closes the mobile drawer when viewport switches to desktop breakpoint', () => {
    let changeHandler;
    const matchMediaMock = vi.fn().mockImplementation(() => ({
      matches: false,
      addEventListener: vi.fn((event, handler) => {
        if (event === 'change') {
          changeHandler = handler;
        }
      }),
      removeEventListener: vi.fn(),
    }));
    vi.stubGlobal('matchMedia', matchMediaMock);

    renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    fireEvent.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));
    expect(screen.getByRole('dialog')).toBeInTheDocument();

    act(() => {
      changeHandler?.({ matches: true });
    });

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
  });

  it('auto-closes the mobile drawer on programmatic route changes in MainLayout', () => {
    vi.spyOn(UserProviderModule, 'UserProvider').mockImplementation(({ children }) => children);
    vi.spyOn(UserProviderModule, 'useUser').mockReturnValue({
      user: mockUser,
      handleLogout: vi.fn(),
      refreshUser: vi.fn(),
    });
    vi.spyOn(BrandingProviderModule, 'useBranding').mockReturnValue({
      brandName: 'Coneshare',
      brandLogoUrl: '/logo.svg',
      brandWebsiteUrl: '',
    });
    vi.spyOn(UploadProviderModule, 'useUpload').mockReturnValue({
      uploads: new Map(),
      clearCompleted: vi.fn(),
      removeUpload: vi.fn(),
    });

    let navigateFn;
    render(
      <MemoryRouter initialEntries={['/links']}>
        <Routes>
          <Route element={<MainLayout />}>
            <Route
              path="/links"
              element={
                <ProgrammaticNavigator
                  onReady={(fn) => {
                    navigateFn = fn;
                  }}
                />
              }
            />
            <Route path="/documents" element={<div>Documents View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>
    );

    const header = screen.getByRole('banner');
    fireEvent.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));
    expect(screen.getByRole('dialog', { name: 'Navigation menu' })).toBeInTheDocument();

    act(() => {
      navigateFn('/documents');
    });

    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(screen.getByText('Documents View')).toBeInTheDocument();
  });

  it('restores focus to the Header menu button when the drawer is dismissed', async () => {
    const user = userEvent.setup();
    renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    const menuButton = within(header).getByRole('button', { name: 'Toggle sidebar' });

    await user.click(menuButton);
    const drawer = screen.getByRole('dialog', { name: 'Navigation menu' });

    await user.click(within(drawer).getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(menuButton).toHaveFocus();
  });

  it('uses translated close button label in non-English locales', async () => {
    await i18n.changeLanguage('zh-hans');
    renderMobileLayout({ initialRoute: '/links' });

    const header = screen.getByRole('banner');
    fireEvent.click(within(header).getByRole('button', { name: '切换侧边栏' }));

    const drawer = screen.getByRole('dialog', { name: '导航菜单' });
    expect(within(drawer).getByRole('button', { name: '关闭' })).toBeInTheDocument();
  });

  it('shares What\'s New dismissal state between mobile drawer and desktop footer', () => {
    const { container } = renderMobileLayout({ initialRoute: '/links' });

    const desktopAside = container.querySelector('aside');
    expect(within(desktopAside).getByText("What's new in 2.0")).toBeInTheDocument();

    const header = screen.getByRole('banner');
    fireEvent.click(within(header).getByRole('button', { name: 'Toggle sidebar' }));

    const drawer = screen.getByRole('dialog', { name: 'Navigation menu' });
    fireEvent.click(
      within(drawer).getByRole('button', { name: 'Dismiss release announcement' })
    );

    expect(within(drawer).queryByText("What's new in 2.0")).not.toBeInTheDocument();
    expect(within(desktopAside).queryByText("What's new in 2.0")).not.toBeInTheDocument();
  });
});
