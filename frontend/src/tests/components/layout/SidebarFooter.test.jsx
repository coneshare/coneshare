import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import SidebarFooter from '../../../components/layout/SidebarFooter';
import * as UserProviderModule from '../../../contexts/UserProvider';
import * as SidebarProviderModule from '../../../components/layout/SidebarProvider';
import {
  WHATS_NEW,
  formatSidebarVersion,
  getWhatsNewUrl,
} from '../../../lib/constants';
import i18n from '../../../i18n';

const mockUser = {
  id: 'u1',
  name: 'Alice Smith',
  email: 'alice@example.com',
  file_size_quota_mb: 1000,
  total_document_size: 104857600, // 100 MB
};

function renderSidebarFooter({ user = mockUser, isCollapsed = false, displayVersion } = {}) {
  vi.spyOn(UserProviderModule, 'useUser').mockReturnValue({
    user,
    handleLogout: vi.fn(),
    refreshUser: vi.fn(),
  });

  vi.spyOn(SidebarProviderModule, 'useSidebar').mockReturnValue({
    isCollapsed,
  });

  return render(
    <MemoryRouter>
      <SidebarFooter displayVersion={displayVersion} />
    </MemoryRouter>
  );
}

describe('SidebarFooter', () => {
  beforeEach(async () => {
    window.localStorage.clear();
    await i18n.changeLanguage('en');
  });

  afterEach(async () => {
    cleanup();
    vi.restoreAllMocks();
    window.localStorage.clear();
    await i18n.changeLanguage('en');
  });

  it('renders skeleton placeholders and hides What\'s New card when user is not loaded', () => {
    const { container } = renderSidebarFooter({ user: null, isCollapsed: false });

    const skeletons = container.querySelectorAll('.animate-pulse');
    expect(skeletons.length).toBeGreaterThanOrEqual(3);
    expect(screen.queryByText("What's new in 2.0")).not.toBeInTheDocument();
  });

  it('renders user details and quota when user is loaded and removes API Docs link', () => {
    const { container } = renderSidebarFooter();

    expect(screen.getByText('Alice Smith')).toBeInTheDocument();
    expect(screen.getByText('alice@example.com')).toBeInTheDocument();
    expect(screen.getByText(/100 MB/)).toBeInTheDocument();
    expect(screen.queryByText(/API Docs/i)).not.toBeInTheDocument();
    expect(container.querySelector('a[href="/api/schema/swagger/"]')).toBeNull();
  });

  it('renders What\'s New card with English link when expanded and not dismissed', () => {
    renderSidebarFooter();

    const cardLink = screen.getByRole('link', { name: /What's new in 2\.0/i });
    expect(cardLink).toBeInTheDocument();
    expect(screen.getByText("See what's new and improved")).toBeInTheDocument();
    expect(cardLink).toHaveAttribute('href', WHATS_NEW.urls.en);
    expect(cardLink).toHaveAttribute('target', '_blank');
    expect(cardLink).toHaveAttribute('rel', 'noopener noreferrer');
  });

  it('uses Chinese copy and blog URL for zh-hans and English URL for other locales', async () => {
    await i18n.changeLanguage('zh-hans');
    const { unmount } = renderSidebarFooter();

    const zhLink = screen.getByRole('link', { name: /Coneshare 2\.0 更新亮点/ });
    expect(zhLink).toHaveAttribute('href', WHATS_NEW.urls.zh);
    expect(screen.getByText('查看本次版本更新内容')).toBeInTheDocument();
    unmount();

    await i18n.changeLanguage('de');
    renderSidebarFooter();

    const deLink = screen.getByRole('link', { name: /Neuigkeiten in 2\.0/ });
    expect(deLink).toHaveAttribute('href', WHATS_NEW.urls.en);
  });

  it('hides What\'s New card when sidebar is collapsed', () => {
    renderSidebarFooter({ isCollapsed: true });

    expect(screen.queryByText("What's new in 2.0")).not.toBeInTheDocument();
  });

  it('dismisses What\'s New card via close button and persists in localStorage', () => {
    const { unmount } = renderSidebarFooter();

    const dismissButton = screen.getByRole('button', {
      name: 'Dismiss release announcement',
    });
    fireEvent.click(dismissButton);

    expect(screen.queryByText("What's new in 2.0")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(WHATS_NEW.storageKey)).toBe('1');
    unmount();

    // Remains hidden on re-render
    renderSidebarFooter();
    expect(screen.queryByText("What's new in 2.0")).not.toBeInTheDocument();
  });

  it('dismisses What\'s New card and persists in localStorage when clicking the card link', () => {
    renderSidebarFooter();

    const cardLink = screen.getByRole('link', { name: /What's new in 2\.0/i });
    fireEvent.click(cardLink);

    expect(screen.queryByText("What's new in 2.0")).not.toBeInTheDocument();
    expect(window.localStorage.getItem(WHATS_NEW.storageKey)).toBe('1');
  });

  it('renders clickable version link pointing to release notes and hides it when collapsed', () => {
    const { unmount } = renderSidebarFooter({ displayVersion: 'v2.0.0' });

    const versionLink = screen.getByRole('link', { name: 'v2.0.0' });
    expect(versionLink).toHaveAttribute('href', WHATS_NEW.urls.en);
    expect(versionLink).toHaveAttribute('target', '_blank');
    expect(versionLink).toHaveAttribute('rel', 'noopener noreferrer');
    unmount();

    const { container } = renderSidebarFooter({
      isCollapsed: true,
      displayVersion: 'v2.0.0',
    });
    const versionContainer = container.querySelector('a[href="' + WHATS_NEW.urls.en + '"]')?.parentElement;
    expect(versionContainer).toHaveClass('hidden');
  });
});

describe('Sidebar version & What\'s New helpers', () => {
  it('formats formal semver builds cleanly and preserves ver- prefix for rolling/dev', () => {
    expect(formatSidebarVersion('2.0.0', 'abcdef1234567890')).toBe('v2.0.0');
    expect(formatSidebarVersion('v2.0.0', 'abcdef1234567890')).toBe('v2.0.0');
    expect(formatSidebarVersion('2.1.0-rc.1', 'abcdef1234567890')).toBe('v2.1.0-rc.1');
    expect(formatSidebarVersion('rolling', 'abcdef1234567890')).toBe('ver-rolling-abcdef1234');
    expect(formatSidebarVersion('dev', 'unknown')).toBe('ver-dev-unknown');
    expect(formatSidebarVersion('', '')).toBeNull();
  });

  it('resolves language-specific What\'s New URLs', () => {
    expect(getWhatsNewUrl('zh-hans')).toBe(WHATS_NEW.urls.zh);
    expect(getWhatsNewUrl('zh')).toBe(WHATS_NEW.urls.zh);
    expect(getWhatsNewUrl('en')).toBe(WHATS_NEW.urls.en);
    expect(getWhatsNewUrl('de')).toBe(WHATS_NEW.urls.en);
    expect(getWhatsNewUrl(undefined)).toBe(WHATS_NEW.urls.en);
  });
});
