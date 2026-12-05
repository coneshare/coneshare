import logging
from datetime import timedelta

from django.db.models import Count, IntegerField, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema

from core.pagination import StandardResultsSetPagination
from sharelinks.models import PageView, QnAThread, ShareLink, ViewSession
from sharelinks.serializers import ViewSessionSerializer
from sharelinks.services import (
    get_accessible_share_links_q,
    get_pages_map_for_sessions,
)
from .serializers import (
    DashboardRecentLinkSerializer,
    DashboardRecentViewSessionSerializer,
)


logger = logging.getLogger(__name__)


@extend_schema(tags=['analytics'])
class DashboardSummaryView(APIView):
    """
    Provides a summary of recent activity for the main dashboard.
    """

    class DashboardSummaryResponseSerializer(serializers.Serializer):
        recent_views = DashboardRecentViewSessionSerializer(many=True)
        recent_links = DashboardRecentLinkSerializer(many=True)

    @extend_schema(responses={200: DashboardSummaryResponseSerializer})
    def get(self, request, *args, **kwargs):
        accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(request.user))

        # 1. Get the 10 most recent view sessions
        recent_views = ViewSession.objects.filter(
            share_link__in=accessible_links
        ).select_related(
            'share_link', 'share_link__document', 'share_link__dataroom', 'viewer', 'forwarded_from'
        ).order_by('-viewed_at')[:10]
        recent_views_serializer = DashboardRecentViewSessionSerializer(
            recent_views, many=True, context={'request': request}
        )

        # 2. Get the 10 most recently active share links
        # A link is active if it has been viewed. We find the last view time for each link.
        latest_view_subquery = ViewSession.objects.filter(
            share_link=OuterRef('pk')
        ).order_by('-viewed_at').values('viewed_at')[:1]

        qna_total_subquery = QnAThread.objects.filter(
            share_link=OuterRef('pk')
        ).order_by().values('share_link').annotate(
            cnt=Count('id')
        ).values('cnt')[:1]

        qna_unresolved_subquery = QnAThread.objects.filter(
            share_link=OuterRef('pk'),
            status=QnAThread.STATUS_OPEN
        ).order_by().values('share_link').annotate(
            cnt=Count('id')
        ).values('cnt')[:1]

        compact_view_qs = ViewSession.objects.select_related(
            'viewer', 'share_link', 'share_link__document', 'share_link__dataroom', 'forwarded_from'
        ).order_by('-viewed_at')

        # TODO: Refactor unbounded prefetching for view_sessions if link history grows large.
        # Currently, Prefetch loads all historical sessions per link into memory where
        # DashboardRecentLinkSerializer slices [:10]. Consider either:
        # 1) Deferring session loading to frontend on-demand (via /api/v1/analytics/view-sessions/?share_link_id=...), or
        # 2) Bounded lateral join / windowed subquery to enforce top-10 per link at the database level.
        recent_links = ShareLink.objects.filter(
            get_accessible_share_links_q(request.user)
        ).select_related(
            'document', 'dataroom', 'created_by'
        ).annotate(
            last_viewed_at=Subquery(latest_view_subquery),
            annotated_view_count=Count('view_sessions'),
            qna_total_threads=Coalesce(Subquery(qna_total_subquery, output_field=IntegerField()), 0),
            qna_unresolved_threads=Coalesce(Subquery(qna_unresolved_subquery, output_field=IntegerField()), 0),
        ).filter(
            last_viewed_at__isnull=False
        ).prefetch_related(
            'dataroom_settings',
            Prefetch('view_sessions', queryset=compact_view_qs)
        ).order_by('-last_viewed_at')[:10]
        recent_links_serializer = DashboardRecentLinkSerializer(
            recent_links, many=True, context={'request': request}
        )

        return Response({
            'recent_views': recent_views_serializer.data,
            'recent_links': recent_links_serializer.data,
        })


@extend_schema(tags=['analytics'])
class DailyVisitsView(APIView):
    """
    Provides aggregated daily view counts for the last 30 days.
    """

    class DailyVisitsItemSerializer(serializers.Serializer):
        date = serializers.CharField()
        visits = serializers.IntegerField()

    @extend_schema(responses={200: DailyVisitsItemSerializer(many=True)})
    def get(self, request, *args, **kwargs):
        organization = request.user.organization
        thirty_days_ago = timezone.now().date() - timedelta(days=30)
        accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(request.user))

        # Aggregate view counts by date
        daily_counts = ViewSession.objects.filter(
            share_link__in=accessible_links,
            viewed_at__date__gte=thirty_days_ago
        ).values('viewed_at__date').annotate(
            count=Count('id')
        ).order_by('viewed_at__date')

        # Format for charting library
        # Create a dictionary of all dates in the last 30 days initialized to 0
        date_range = [thirty_days_ago + timedelta(days=i) for i in range(31)]
        results_map = {item['viewed_at__date']: item['count'] for item in daily_counts}

        chart_data = [
            {
                'date': day.strftime('%Y-%m-%d'),
                'visits': results_map.get(day, 0)
            }
            for day in date_range
        ]

        return Response(chart_data)


@extend_schema(tags=['analytics'])
class AllLinksView(generics.ListAPIView):
    """
    Provides a paginated list of all share links for the organization,
    ordered by the most recently active.
    """
    serializer_class = DashboardRecentLinkSerializer
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        latest_view_subquery = ViewSession.objects.filter(
            share_link=OuterRef('pk')
        ).order_by('-viewed_at').values('viewed_at')[:1]

        qna_total_subquery = QnAThread.objects.filter(
            share_link=OuterRef('pk')
        ).order_by().values('share_link').annotate(
            cnt=Count('id')
        ).values('cnt')[:1]

        qna_unresolved_subquery = QnAThread.objects.filter(
            share_link=OuterRef('pk'),
            status=QnAThread.STATUS_OPEN
        ).order_by().values('share_link').annotate(
            cnt=Count('id')
        ).values('cnt')[:1]

        compact_view_qs = ViewSession.objects.select_related(
            'viewer', 'share_link', 'share_link__document', 'share_link__dataroom', 'forwarded_from'
        ).order_by('-viewed_at')

        return ShareLink.objects.filter(
            get_accessible_share_links_q(self.request.user)
        ).select_related(
            'document', 'dataroom', 'created_by'
        ).annotate(
            last_viewed_at=Subquery(latest_view_subquery),
            annotated_view_count=Count('view_sessions'),
            qna_total_threads=Coalesce(Subquery(qna_total_subquery, output_field=IntegerField()), 0),
            qna_unresolved_threads=Coalesce(Subquery(qna_unresolved_subquery, output_field=IntegerField()), 0),
        ).filter(
            last_viewed_at__isnull=False
        ).prefetch_related(
            'dataroom_settings',
            Prefetch('view_sessions', queryset=compact_view_qs)
        ).order_by('-last_viewed_at')


# Optimized prefetch configuration for endpoints using ViewSessionSerializer
# (AllViewSessionsView and ViewSessionDetailView) to prevent N+1 query cascades:
#
# 1. Prefetch('page_views', queryset=PageView.objects.select_related('dataroom_visit')):
#    Top-level page views are serialized by ViewSessionSerializer. For dataroom sessions,
#    individual page views reference a DataroomVisit (dataroom_visit_id). When resolving thumbnail
#    URLs, PageViewSerializer.get_url() accesses `obj.dataroom_visit.dataroom_document_id`.
#    Without select_related('dataroom_visit'), accessing that foreign key issues an uncached
#    SQL query per page view (N+1 query per page view on the session).
#
# 2. 'link_clicks':
#    Bulk loads direct session-level link click interactions into memory for LinkClickSerializer.
#
# 3. 'dataroom_visits__page_views' & 'dataroom_visits__link_clicks':
#    Bulk loads nested page views and link clicks under each DataroomVisit (used by DataroomVisitSerializer).
#    The nested prefetch also binds each child page view's parent visit instance in memory.
VIEW_SESSION_PREFETCH_OPS = (
    Prefetch('page_views', queryset=PageView.objects.select_related('dataroom_visit')),
    'link_clicks',
    'dataroom_visits__page_views',
    'dataroom_visits__link_clicks',
)


@extend_schema(tags=['analytics'])
class AllViewSessionsView(generics.ListAPIView):
    """
    Provides a paginated list of view sessions, filterable by document_id,
    share_link_id, dataroom_id, or viewer_email.
    """
    serializer_class = ViewSessionSerializer
    pagination_class = StandardResultsSetPagination

    def get_queryset(self):
        accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(self.request.user))
        qs = ViewSession.objects.filter(
            share_link__in=accessible_links
        ).select_related(
            'share_link', 'share_link__document', 'share_link__dataroom', 'forwarded_from'
        ).prefetch_related(*VIEW_SESSION_PREFETCH_OPS)

        document_id = self.request.query_params.get('document_id') or self.request.query_params.get('document')
        if document_id:
            qs = qs.filter(share_link__document_id=document_id)

        share_link_id = self.request.query_params.get('share_link_id') or self.request.query_params.get('share_link')
        if share_link_id:
            qs = qs.filter(share_link_id=share_link_id)

        dataroom_id = self.request.query_params.get('dataroom_id') or self.request.query_params.get('dataroom')
        if dataroom_id:
            qs = qs.filter(share_link__dataroom_id=dataroom_id)

        viewer_email = self.request.query_params.get('viewer_email') or self.request.query_params.get('email')
        if viewer_email:
            qs = qs.filter(viewer_email__icontains=viewer_email)

        return qs.order_by('-viewed_at')

    def list(self, request, *args, **kwargs):
        queryset = self.filter_queryset(self.get_queryset())

        page = self.paginate_queryset(queryset)
        sessions_to_serialize = page if page is not None else queryset

        context = self.get_serializer_context()
        context['pages_map'] = get_pages_map_for_sessions(sessions_to_serialize)

        if page is not None:
            serializer = self.get_serializer(page, many=True, context=context)
            return self.get_paginated_response(serializer.data)

        serializer = self.get_serializer(queryset, many=True, context=context)
        return Response(serializer.data)


@extend_schema(tags=['analytics'])
class ViewSessionDetailView(generics.RetrieveAPIView):
    """
    Retrieve detailed metadata, page-by-page view durations, dataroom visits,
    and link clicks for a single view session.
    """
    serializer_class = ViewSessionSerializer
    lookup_field = 'pk'

    def get_queryset(self):
        user = self.request.user
        if not user or not user.is_authenticated:
            return ViewSession.objects.none()

        if getattr(user, 'role', '') == 'admin' and getattr(user, 'organization_id', None):
            return ViewSession.objects.filter(
                Q(share_link__document__organization=user.organization) |
                Q(share_link__dataroom__organization=user.organization)
            ).select_related(
                'share_link', 'share_link__document', 'share_link__dataroom', 'forwarded_from'
            ).prefetch_related(*VIEW_SESSION_PREFETCH_OPS)

        accessible_links = ShareLink.objects.filter(get_accessible_share_links_q(user))
        return ViewSession.objects.filter(
            share_link__in=accessible_links
        ).select_related(
            'share_link', 'share_link__document', 'share_link__dataroom', 'forwarded_from'
        ).prefetch_related(*VIEW_SESSION_PREFETCH_OPS)

    def retrieve(self, request, *args, **kwargs):
        instance = self.get_object()
        context = self.get_serializer_context()
        context['pages_map'] = get_pages_map_for_sessions([instance])
        serializer = self.get_serializer(instance, context=context)
        return Response(serializer.data)

