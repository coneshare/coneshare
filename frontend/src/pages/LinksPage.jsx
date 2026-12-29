import { useEffect, useState, useCallback, useRef } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import * as DropdownMenu from '@radix-ui/react-dropdown-menu';
import {
  Link2,
  Folder,
  FileText,
  Search,
  Trash2,
  MoreVertical,
  Lock,
  Shield,
  Eye,
  Mail,
  CheckCircle2,
  XCircle,
  Copy,
  Pencil,
  BarChart2,
  Calendar,
} from 'lucide-react';
import { toast } from 'sonner';

import { FileTypeIcon } from '../components/documents/FileTypeIcon';
import { LinkSheet } from '../components/links/LinkSheet';
import { ConfirmationDialog } from '../components/dialogs/ConfirmationDialog';
import { SendLinkEmailDialog } from '../components/dialogs/SendLinkEmailDialog';
import { getEmailSendDisabledReason } from '../utils/emailSharing';
import { useUser } from '../contexts/UserProvider';
import { Button } from '../components/ui/Button';
import { Input } from '../components/ui/Input';
import { Badge } from '../components/ui/Badge';
import { Skeleton } from '../components/ui/Skeleton';
import { TooltipProvider } from '../components/ui/Tooltip';
import { Select } from '../components/ui/Select';
import { Pagination } from '../components/ui/Pagination';
import { formatDate, formatRelativeTime } from '../utils/formatters';
import { getLocalizedErrorMessage } from '../utils/errorTranslator';
import {
  getPersonalManagedLinks,
  updateShareLink,
  deleteShareLink,
} from '../services/api';

const VALID_STATUS_FILTERS = new Set(['all', 'active', 'revoked', 'expired']);
const VALID_TYPE_FILTERS = new Set(['all', 'document', 'dataroom']);
const VALID_EXPIRATION_FILTERS = new Set(['all', 'expiring_soon', 'has_expiration', 'no_expiration']);

const getLinkDisplayName = (link) => link?.name || link?.slug || '';

export function LinksPage() {
  const { t } = useTranslation();
  const userContext = useUser();
  const user = userContext?.user;
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();

  const initialStatus = VALID_STATUS_FILTERS.has(searchParams.get('status'))
    ? searchParams.get('status')
    : 'all';
  const initialType = VALID_TYPE_FILTERS.has(searchParams.get('target_type'))
    ? searchParams.get('target_type')
    : 'all';
  const initialExpiration = VALID_EXPIRATION_FILTERS.has(searchParams.get('expiration'))
    ? searchParams.get('expiration')
    : 'all';

  const [links, setLinks] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [searchQuery, setSearchQuery] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [targetTypeFilter, setTargetTypeFilter] = useState(initialType);
  const [statusFilter, setStatusFilter] = useState(initialStatus);
  const [expirationFilter, setExpirationFilter] = useState(initialExpiration);
  const [sortField, setSortField] = useState('created');
  const [sortDirection, setSortDirection] = useState('desc');
  const [currentPage, setCurrentPage] = useState(1);
  const [totalCount, setTotalCount] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const pageSize = 10;

  const [kpiMetrics, setKpiMetrics] = useState({
    totalLinks: 0,
    activeLinks: 0,
    dataroomLinks: 0,
    documentLinks: 0,
  });

  const statusLabels = {
    active: t('links.statusActive'),
    revoked: t('links.statusInactive'),
    expired: t('links.statusExpired'),
  };

  // Request tracking to prevent race conditions
  const fetchRequestIdRef = useRef(0);
  const [refreshTick, setRefreshTick] = useState(0);
  const triggerRefresh = useCallback(() => {
    setRefreshTick((prev) => prev + 1);
  }, []);

  // Edit sheet state
  const [editingLink, setEditingLink] = useState(null);
  const [isEditSheetOpen, setIsEditSheetOpen] = useState(false);
  const [sendEmailLink, setSendEmailLink] = useState(null);

  // Toggle active state
  const [togglingLinkId, setTogglingLinkId] = useState(null);

  // Deletion modal state
  const [linkToDelete, setLinkToDelete] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);

  const handleSort = (field) => {
    if (sortField === field) {
      setSortDirection((prev) => (prev === 'asc' ? 'desc' : 'asc'));
    } else {
      setSortField(field);
      setSortDirection('desc');
    }
    setCurrentPage(1);
  };

  // Debounce search query
  useEffect(() => {
    const handler = setTimeout(() => {
      setDebouncedSearch(searchQuery);
      setCurrentPage(1);
    }, 300);
    return () => clearTimeout(handler);
  }, [searchQuery]);

  const fetchLinks = useCallback(async () => {
    setIsLoading(true);
    const requestId = ++fetchRequestIdRef.current;
    try {
      const params = {
        page: currentPage,
        sort: sortField,
        direction: sortDirection,
      };

      if (debouncedSearch) {
        params.search = debouncedSearch;
      }
      if (targetTypeFilter !== 'all') {
        params.target_type = targetTypeFilter;
      }
      if (statusFilter !== 'all') {
        params.status = statusFilter;
      }
      if (expirationFilter !== 'all') {
        params.expiration = expirationFilter;
      }

      const response = await getPersonalManagedLinks(params);
      if (requestId !== fetchRequestIdRef.current) return;

      const data = response.data;
      setLinks(data.results || []);
      setTotalCount(data.count || 0);
      setTotalPages(data.total_pages || 1);

      if (data.metrics) {
        setKpiMetrics({
          totalLinks: data.metrics.total_links ?? 0,
          activeLinks: data.metrics.active_links ?? 0,
          dataroomLinks: data.metrics.dataroom_links ?? 0,
          documentLinks: data.metrics.document_links ?? 0,
        });
      }
    } catch (error) {
      if (requestId !== fetchRequestIdRef.current) return;
      console.error('Failed to fetch personal share links:', error);
      if (error?.response?.status === 404 && currentPage > 1) {
        setCurrentPage((prev) => Math.max(1, prev - 1));
      } else {
        toast.error(getLocalizedErrorMessage(error, 'links.fetchLinksError'));
      }
    } finally {
      if (requestId === fetchRequestIdRef.current) {
        setIsLoading(false);
      }
    }
  }, [
    currentPage,
    debouncedSearch,
    targetTypeFilter,
    statusFilter,
    expirationFilter,
    sortField,
    sortDirection,
  ]);

  useEffect(() => {
    fetchLinks();
  }, [fetchLinks, refreshTick]);

  const handleCopyLink = async (link) => {
    const shareUrl = `${window.location.origin}/view/${link.slug}`;
    try {
      await navigator.clipboard.writeText(shareUrl);
      toast.success(t('links.copiedToClipboard'));
    } catch {
      toast.error(t('links.copyFailed'));
    }
  };

  const handleOpenAnalytics = (link) => {
    if (link.target_type === 'document' && link.target_id) {
      navigate(`/documents/${link.target_id}/links/${link.id}`);
    } else {
      navigate(`/links/${link.id}/analytics`);
    }
  };

  const handleEditLink = (link) => {
    setEditingLink(link);
    setIsEditSheetOpen(true);
  };

  const handleToggleActive = async (link) => {
    if (!link.can_edit || togglingLinkId === link.id) return;
    setTogglingLinkId(link.id);
    const nextActive = !link.is_active;
    try {
      await updateShareLink(link.id, { is_active: nextActive });
      toast.success(
        t('links.statusToggleSuccess', {
          name: getLinkDisplayName(link),
          status: nextActive ? t('links.activeStatus') : t('links.inactiveStatus'),
        })
      );
      triggerRefresh();
    } catch (error) {
      console.error('Failed to toggle link status:', error);
      toast.error(getLocalizedErrorMessage(error, 'links.statusUpdateFailed'));
    } finally {
      setTogglingLinkId(null);
    }
  };

  const handleDeleteLink = async () => {
    if (!linkToDelete) return;
    setIsDeleting(true);
    try {
      await deleteShareLink(linkToDelete.id);
      toast.success(
        t('links.deleteSuccess', { name: getLinkDisplayName(linkToDelete) })
      );
      setLinkToDelete(null);
      if (links.length === 1 && currentPage > 1) {
        setCurrentPage((prev) => prev - 1);
      } else {
        triggerRefresh();
      }
    } catch (error) {
      console.error('Failed to delete link:', error);
      toast.error(getLocalizedErrorMessage(error, 'links.deleteFailed'));
    } finally {
      setIsDeleting(false);
    }
  };

  const isEditingDataroom = editingLink?.target_type === 'dataroom';
  const editingDocument = editingLink && !isEditingDataroom
    ? {
        id: editingLink.target_id,
        type: editingLink.document_type,
        download_only: Boolean(editingLink.document_download_only),
      }
    : null;
  const editingDataroom = editingLink && isEditingDataroom
    ? { id: editingLink.target_id, enable_qna: editingLink.dataroom_enable_qna }
    : null;

  return (
    <TooltipProvider>
      <div className="container mx-auto px-4 py-6 sm:px-6 lg:px-8 max-w-7xl">
        {/* Page Header */}
        <div className="mb-6">
          <h1 className="text-2xl font-bold tracking-tight text-foreground">
            {t('links.myLinksTitle')}
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">
            {t('links.myLinksSubtitle')}
          </p>
        </div>

        {/* KPI Cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
          <div className="rounded-xl border bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
              <span>{t('links.kpiTotalLinks')}</span>
              <Link2 className="h-4 w-4 text-muted-foreground/70" />
            </div>
            <div className="mt-2 text-2xl font-bold text-foreground">
              {kpiMetrics.totalLinks}
            </div>
          </div>

          <div className="rounded-xl border bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
              <span>{t('links.kpiActiveLinks')}</span>
              <CheckCircle2 className="h-4 w-4 text-emerald-500" />
            </div>
            <div className="mt-2 text-2xl font-bold text-foreground">
              {kpiMetrics.activeLinks}
            </div>
          </div>

          <div className="rounded-xl border bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
              <span>{t('links.kpiDocumentLinks')}</span>
              <FileText className="h-4 w-4 text-blue-500" />
            </div>
            <div className="mt-2 text-2xl font-bold text-foreground">
              {kpiMetrics.documentLinks}
            </div>
          </div>

          <div className="rounded-xl border bg-card p-4 shadow-xs">
            <div className="flex items-center justify-between text-xs font-medium text-muted-foreground">
              <span>{t('links.kpiDataroomLinks')}</span>
              <Folder className="h-4 w-4 text-indigo-500" />
            </div>
            <div className="mt-2 text-2xl font-bold text-foreground">
              {kpiMetrics.dataroomLinks}
            </div>
          </div>
        </div>

        {/* Search & Filter Toolbar */}
        <div className="flex flex-col md:flex-row gap-3 mb-4">
          <div className="relative flex-1">
            <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground pointer-events-none" />
            <Input
              type="text"
              placeholder={t('links.searchPlaceholder')}
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="pl-9 text-sm"
            />
          </div>

          <div className="flex flex-wrap sm:flex-nowrap gap-2">
            {/* Target Type Filter */}
            <Select
              value={targetTypeFilter}
              aria-label={t('links.filterAllTypes')}
              onChange={(e) => {
                setTargetTypeFilter(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full sm:w-36 text-sm"
            >
              <option value="all">{t('links.filterAllTypes')}</option>
              <option value="document">{t('links.filterDocuments')}</option>
              <option value="dataroom">{t('links.filterDatarooms')}</option>
            </Select>

            {/* Status Filter */}
            <Select
              value={statusFilter}
              aria-label={t('links.filterAllStatuses')}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full sm:w-36 text-sm"
            >
              <option value="all">{t('links.filterAllStatuses')}</option>
              <option value="active">{t('links.statusActive')}</option>
              <option value="revoked">{t('links.statusInactive')}</option>
              <option value="expired">{t('links.statusExpired')}</option>
            </Select>

            {/* Expiration Filter */}
            <Select
              value={expirationFilter}
              aria-label={t('links.filterAllExpirations')}
              onChange={(e) => {
                setExpirationFilter(e.target.value);
                setCurrentPage(1);
              }}
              className="w-full sm:w-44 text-sm"
            >
              <option value="all">{t('links.filterAllExpirations')}</option>
              <option value="expiring_soon">{t('links.filterExpiringSoon')}</option>
              <option value="has_expiration">{t('links.filterHasExpiration')}</option>
              <option value="no_expiration">{t('links.filterNoExpiration')}</option>
            </Select>
          </div>
        </div>

        {/* Links Table */}
        <div className="rounded-xl border bg-card shadow-xs overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full table-fixed min-w-[760px] text-left text-sm">
              <thead className="border-b bg-muted/40 text-xs font-semibold uppercase text-muted-foreground select-none">
                <tr>
                  <th className="w-[34%] px-4 py-3">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-semibold uppercase hover:text-foreground transition-colors focus-visible:outline focus-visible:outline-2"
                      onClick={() => handleSort('name')}
                    >
                      {t('links.columnLink')}
                    </button>
                  </th>
                  <th className="w-[11%] px-4 py-3">{t('links.columnSecurity')}</th>
                  <th className="w-[10%] px-4 py-3 text-center">
                    <button
                      type="button"
                      className="inline-flex items-center justify-center gap-1 font-semibold uppercase hover:text-foreground transition-colors focus-visible:outline focus-visible:outline-2"
                      onClick={() => handleSort('view_count')}
                    >
                      {t('links.columnViews')}
                    </button>
                  </th>
                  <th className="w-[11%] px-4 py-3">{t('common.status')}</th>
                  <th className="w-[12%] px-4 py-3">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-semibold uppercase hover:text-foreground transition-colors focus-visible:outline focus-visible:outline-2"
                      onClick={() => handleSort('expires_at')}
                    >
                      {t('links.columnExpires')}
                    </button>
                  </th>
                  <th className="w-[12%] px-4 py-3">
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 font-semibold uppercase hover:text-foreground transition-colors focus-visible:outline focus-visible:outline-2"
                      onClick={() => handleSort('created')}
                    >
                      {t('links.columnCreated')}
                    </button>
                  </th>
                  <th className="w-[10%] px-4 py-3 text-right">{t('common.actions')}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {isLoading ? (
                  Array.from({ length: 5 }).map((_, i) => (
                    <tr key={i} className="animate-pulse">
                      <td className="px-4 py-4"><Skeleton className="h-4 w-48" /></td>
                      <td className="px-4 py-4"><Skeleton className="h-4 w-20" /></td>
                      <td className="px-4 py-4 text-center"><Skeleton className="h-4 w-10 mx-auto" /></td>
                      <td className="px-4 py-4"><Skeleton className="h-4 w-16" /></td>
                      <td className="px-4 py-4"><Skeleton className="h-4 w-24" /></td>
                      <td className="px-4 py-4"><Skeleton className="h-4 w-24" /></td>
                      <td className="px-4 py-4 text-right"><Skeleton className="h-8 w-8 ml-auto" /></td>
                    </tr>
                  ))
                ) : links.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-12 text-center text-muted-foreground">
                      <Link2 className="h-8 w-8 mx-auto mb-2 text-muted-foreground/60" />
                      <p className="font-medium">{t('links.noLinksFound')}</p>
                      <p className="text-xs mt-1 text-muted-foreground">
                        {t('links.noLinksFoundDesc')}
                      </p>
                    </td>
                  </tr>
                ) : (
                  links.map((link) => {
                    const isRoom = link.target_type === 'dataroom';
                    const targetHref = isRoom
                      ? `/datarooms/${link.target_id}`
                      : `/documents/${link.target_id}`;

                    return (
                      <tr
                        key={link.id}
                        className="hover:bg-muted/30 transition-colors"
                      >
                        {/* Link & Target info */}
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3">
                            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-muted text-foreground">
                              <FileTypeIcon
                                type={isRoom ? 'folder' : (link.document_type || link.target_name)}
                                className="h-4 w-4 shrink-0"
                              />
                            </div>
                            <div className="min-w-0 flex-1">
                              <button
                                type="button"
                                onClick={() => handleOpenAnalytics(link)}
                                className="font-medium text-foreground hover:text-primary hover:underline truncate max-w-full block text-left"
                                title={getLinkDisplayName(link)}
                              >
                                {getLinkDisplayName(link)}
                              </button>
                              <Link
                                to={targetHref}
                                className="text-xs text-muted-foreground hover:text-foreground hover:underline mt-0.5 truncate max-w-full block"
                                title={link.target_name}
                              >
                                {link.target_name || (isRoom ? t('links.dataroom') : t('links.document'))}
                              </Link>
                            </div>
                          </div>
                        </td>

                        {/* Security Gates */}
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-1.5 text-muted-foreground">
                            {link.has_password && (
                              <span title={t('links.passwordProtected')}>
                                <Lock className="h-3.5 w-3.5 text-amber-600" />
                              </span>
                            )}
                            {link.require_nda && (
                              <span title={t('links.requireNda')}>
                                <Shield className="h-3.5 w-3.5 text-indigo-600" />
                              </span>
                            )}
                            {link.enable_watermark && (
                              <span title={t('links.watermarkEnabled')}>
                                <Eye className="h-3.5 w-3.5 text-blue-600" />
                              </span>
                            )}
                            {link.requires_email && (
                              <span title={t('links.requiresEmail')}>
                                <Mail className="h-3.5 w-3.5 text-purple-600" />
                              </span>
                            )}
                            {!link.has_password && !link.require_nda && !link.enable_watermark && !link.requires_email && (
                              <span className="text-xs text-muted-foreground/60">—</span>
                            )}
                          </div>
                        </td>

                        {/* Views & Last Viewed */}
                        <td className="px-4 py-3 text-center">
                          <button
                            type="button"
                            onClick={() => handleOpenAnalytics(link)}
                            className="inline-flex flex-col items-center hover:text-primary transition-colors"
                            title={t('links.viewAnalytics')}
                          >
                            <span className="font-semibold text-foreground text-xs">
                              {link.view_count || 0}
                            </span>
                            {link.last_viewed_at && (
                              <span className="text-[10px] text-muted-foreground">
                                {formatRelativeTime(link.last_viewed_at)}
                              </span>
                            )}
                          </button>
                        </td>

                        {/* Status */}
                        <td className="px-4 py-3">
                          <Badge
                            variant={
                              link.status === 'active'
                                ? 'success'
                                : link.status === 'revoked'
                                ? 'destructive'
                                : 'warning'
                            }
                            className="capitalize text-[11px]"
                          >
                            {statusLabels[link.status] || link.status}
                          </Badge>
                        </td>

                        {/* Expiration Date */}
                        <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">
                          {link.expires_at ? (
                            <span className="inline-flex items-center gap-1">
                              <Calendar className="h-3 w-3 shrink-0" />
                              <span>{formatDate(link.expires_at)}</span>
                            </span>
                          ) : (
                            <span className="text-muted-foreground/60">{t('links.neverExpires')}</span>
                          )}
                        </td>

                        {/* Created Date */}
                        <td className="px-4 py-3 text-xs text-muted-foreground whitespace-nowrap">
                          {formatDate(link.created_at)}
                        </td>

                        {/* Row Actions */}
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center gap-1">
                            <Button
                              variant="ghost"
                              size="icon"
                              className="h-8 w-8 text-muted-foreground hover:text-foreground"
                              aria-label={t('common.copyLink')}
                              title={t('common.copyLink')}
                              onClick={() => handleCopyLink(link)}
                            >
                              <Copy className="h-4 w-4" />
                            </Button>

                            <DropdownMenu.Root>
                              <DropdownMenu.Trigger asChild>
                                <Button
                                  variant="ghost"
                                  size="icon"
                                  className="h-8 w-8 text-muted-foreground hover:text-foreground"
                                  aria-label={t('common.actions')}
                                >
                                  <MoreVertical className="h-4 w-4" />
                                  <span className="sr-only">{t('common.actions')}</span>
                                </Button>
                              </DropdownMenu.Trigger>
                              <DropdownMenu.Portal>
                                <DropdownMenu.Content
                                  align="end"
                                  className="w-48 rounded-md border bg-popover p-1 text-popover-foreground shadow-md z-50 text-xs"
                                >
                                  <DropdownMenu.Item
                                    onClick={() => handleCopyLink(link)}
                                    className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm hover:bg-accent hover:text-accent-foreground outline-none"
                                  >
                                    <Copy className="h-3.5 w-3.5" />
                                    <span>{t('common.copyLink')}</span>
                                  </DropdownMenu.Item>

                                  <DropdownMenu.Item
                                    onClick={() => handleOpenAnalytics(link)}
                                    className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm hover:bg-accent hover:text-accent-foreground outline-none"
                                  >
                                    <BarChart2 className="h-3.5 w-3.5" />
                                    <span>{t('links.viewAnalytics')}</span>
                                  </DropdownMenu.Item>

                                  {link.can_edit && (
                                    <>
                                      {(() => {
                                        const sendDisabledReason = getEmailSendDisabledReason(link, user, t);
                                        return (
                                          <DropdownMenu.Item
                                            disabled={Boolean(sendDisabledReason)}
                                            title={sendDisabledReason || undefined}
                                            onSelect={() => {
                                              if (!sendDisabledReason) setSendEmailLink(link);
                                            }}
                                            className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm hover:bg-accent hover:text-accent-foreground focus:bg-accent focus:text-accent-foreground outline-none data-[disabled]:opacity-50 data-[disabled]:cursor-not-allowed"
                                          >
                                            <Mail className="h-3.5 w-3.5" />
                                            <span>{t('sendEmail.actionLabel')}</span>
                                          </DropdownMenu.Item>
                                        );
                                      })()}

                                      <DropdownMenu.Item
                                        onClick={() => handleEditLink(link)}
                                        className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm hover:bg-accent hover:text-accent-foreground outline-none"
                                      >
                                        <Pencil className="h-3.5 w-3.5" />
                                        <span>{t('links.editSettings')}</span>
                                      </DropdownMenu.Item>

                                      <DropdownMenu.Item
                                        onClick={() => handleToggleActive(link)}
                                        disabled={togglingLinkId === link.id}
                                        className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm hover:bg-accent hover:text-accent-foreground outline-none"
                                      >
                                        {link.is_active ? (
                                          <>
                                            <XCircle className="h-3.5 w-3.5 text-red-500" />
                                            <span>{t('links.deactivateLink')}</span>
                                          </>
                                        ) : (
                                          <>
                                            <CheckCircle2 className="h-3.5 w-3.5 text-green-500" />
                                            <span>{t('links.activateLink')}</span>
                                          </>
                                        )}
                                      </DropdownMenu.Item>

                                      <DropdownMenu.Separator className="my-1 h-px bg-border" />

                                      <DropdownMenu.Item
                                        onClick={() => setLinkToDelete(link)}
                                        className="flex items-center gap-2 px-2 py-1.5 cursor-pointer rounded-sm text-destructive hover:bg-destructive/10 outline-none"
                                      >
                                        <Trash2 className="h-3.5 w-3.5" />
                                        <span>{t('common.deleteLink')}</span>
                                      </DropdownMenu.Item>
                                    </>
                                  )}
                                </DropdownMenu.Content>
                              </DropdownMenu.Portal>
                            </DropdownMenu.Root>
                          </div>
                        </td>
                      </tr>
                    );
                  })
                )}
              </tbody>
            </table>
          </div>

          {/* Table Pagination */}
          {!isLoading && totalPages > 1 && (
            <div className="p-4 border-t bg-muted/10 flex flex-col sm:flex-row items-center justify-between gap-3">
              <span className="text-xs text-muted-foreground whitespace-nowrap">
                {t('links.paginationShowing', {
                  start: (currentPage - 1) * pageSize + 1,
                  end: Math.min(currentPage * pageSize, totalCount),
                  total: totalCount,
                })}
              </span>
              <Pagination
                currentPage={currentPage}
                totalPages={totalPages}
                onPageChange={setCurrentPage}
              />
            </div>
          )}
        </div>

        {/* Edit Link Sheet */}
        <LinkSheet
          isOpen={isEditSheetOpen}
          onOpenChange={(open) => {
            setIsEditSheetOpen(open);
            if (!open) {
              setEditingLink(null);
            }
          }}
          document={editingDocument}
          dataroom={editingDataroom}
          currentLink={editingLink}
          onSuccess={triggerRefresh}
        />

        {/* Delete Confirmation Dialog */}
        <ConfirmationDialog
          isOpen={!!linkToDelete}
          onOpenChange={() => setLinkToDelete(null)}
          title={t('links.deleteConfirmTitle')}
          description={t('links.deleteConfirmDesc', {
            name: getLinkDisplayName(linkToDelete),
          })}
          onConfirm={handleDeleteLink}
          confirmText={t('common.delete')}
          isLoading={isDeleting}
        />

        {/* Send via Email Dialog */}
        <SendLinkEmailDialog
          isOpen={Boolean(sendEmailLink)}
          onOpenChange={(open) => {
            if (!open) setSendEmailLink(null);
          }}
          targetType="shareLink"
          target={sendEmailLink}
        />
      </div>
    </TooltipProvider>
  );
}

export default LinksPage;
