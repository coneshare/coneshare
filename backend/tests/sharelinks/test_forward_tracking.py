"""Tests for ViewSession forward tracking (forwarded_from and referral_token)."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from sharelinks.models import EmailVerificationToken, PreviewSession, ShareLink, ViewSession

pytestmark = pytest.mark.django_db


def test_view_session_generates_unique_referral_token_and_rejects_self_forward_constraint(share_link):
    session_a = ViewSession.objects.create(share_link=share_link)
    session_b = ViewSession.objects.create(share_link=share_link)

    assert session_a.referral_token
    assert session_b.referral_token
    assert len(session_a.referral_token) == 12
    assert len(session_b.referral_token) == 12
    assert session_a.referral_token != session_b.referral_token

    with pytest.raises(IntegrityError):
        with transaction.atomic():
            ViewSession.objects.filter(pk=session_a.pk).update(forwarded_from=session_a)


def test_create_view_session_with_valid_ref_records_forwarded_from_and_supports_multi_hop(share_link):
    client_a = APIClient()
    resp_a = client_a.post('/api/v1/view-sessions/', {'share_link': str(share_link.id)}, format='json')
    assert resp_a.status_code == status.HTTP_201_CREATED
    data_a = resp_a.json()
    token_a = data_a['referral_token']
    assert token_a
    assert 'forwarded_from' not in data_a
    assert 'forwarded_from_email' not in data_a
    assert 'forwarded_from_viewed_at' not in data_a

    session_a = ViewSession.objects.get(id=data_a['id'])
    assert session_a.forwarded_from_id is None

    # Visitor B opens with Visitor A's ref token
    client_b = APIClient()
    resp_b = client_b.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': token_a},
        format='json',
    )
    assert resp_b.status_code == status.HTTP_201_CREATED
    data_b = resp_b.json()
    token_b = data_b['referral_token']
    assert token_b and token_b != token_a
    assert 'forwarded_from' not in data_b
    assert 'forwarded_from_email' not in data_b
    assert 'forwarded_from_viewed_at' not in data_b

    session_b = ViewSession.objects.get(id=data_b['id'])
    assert session_b.forwarded_from_id == session_a.id

    # Visitor C opens with Visitor B's ref token (multi-hop A -> B -> C)
    client_c = APIClient()
    resp_c = client_c.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': token_b},
        format='json',
    )
    assert resp_c.status_code == status.HTTP_201_CREATED
    session_c = ViewSession.objects.get(id=resp_c.json()['id'])
    assert session_c.forwarded_from_id == session_b.id


def test_create_view_session_ignores_self_ref_from_same_browser_session(public_client, share_link):
    resp_first = public_client.post('/api/v1/view-sessions/', {'share_link': str(share_link.id)}, format='json')
    assert resp_first.status_code == status.HTTP_201_CREATED
    token_first = resp_first.json()['referral_token']

    resp_second = public_client.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': token_first},
        format='json',
    )
    assert resp_second.status_code == status.HTTP_201_CREATED
    session_second = ViewSession.objects.get(id=resp_second.json()['id'])
    assert session_second.forwarded_from_id is None


def test_create_view_session_ignores_cross_link_and_unknown_ref(user, document, share_link):
    other_link = ShareLink.objects.create(document=document, created_by=user, name='Other Link')
    other_session = ViewSession.objects.create(share_link=other_link)

    client_cross = APIClient()
    resp_cross = client_cross.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': other_session.referral_token},
        format='json',
    )
    assert resp_cross.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_cross.json()['id']).forwarded_from_id is None

    client_unknown = APIClient()
    resp_unknown = client_unknown.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': 'nonexistent1'},
        format='json',
    )
    assert resp_unknown.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_unknown.json()['id']).forwarded_from_id is None

    client_oversized = APIClient()
    resp_oversized = client_oversized.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': 'x' * 64},
        format='json',
    )
    assert resp_oversized.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_oversized.json()['id']).forwarded_from_id is None


def test_create_view_session_preview_does_not_record_forwarded_from(public_client, user, share_link):
    source_session = ViewSession.objects.create(share_link=share_link, viewer_email='alice@example.com')
    preview = PreviewSession.objects.create(
        user=user,
        share_link=share_link,
        token='owner-preview-token',
        expires_at=timezone.now() + timedelta(minutes=5),
    )

    resp = public_client.post(
        f'/api/v1/view-sessions/?previewToken={preview.token}',
        {'share_link': str(share_link.id), 'ref': source_session.referral_token},
        format='json',
    )
    assert resp.status_code == status.HTTP_201_CREATED
    created = ViewSession.objects.get(id=resp.json()['id'])
    assert created.forwarded_from_id is None


def test_nda_accept_records_forwarded_from_and_returns_referral_token(user, document):
    link = ShareLink.objects.create(
        document=document,
        created_by=user,
        require_nda=True,
        nda_text='Please sign',
        nda_version=1,
    )

    client_a = APIClient()
    resp_a = client_a.post(f'/api/v1/links/{link.slug}/accept-nda/', {}, format='json')
    assert resp_a.status_code == status.HTTP_200_OK
    data_a = resp_a.json()
    session_a_id = data_a['view_session_id']
    token_a = data_a['referral_token']
    assert token_a

    client_b = APIClient()
    resp_b = client_b.post(f'/api/v1/links/{link.slug}/accept-nda/', {'ref': token_a}, format='json')
    assert resp_b.status_code == status.HTTP_200_OK
    data_b = resp_b.json()
    session_b_id = data_b['view_session_id']
    token_b = data_b['referral_token']
    assert token_b and token_b != token_a

    session_b = ViewSession.objects.get(id=session_b_id)
    assert str(session_b.forwarded_from_id) == str(session_a_id)


@patch('sharelinks.views.send_mail')
def test_email_verification_preserves_pending_ref_through_confirm_and_session_creation(
    mock_send_mail, user, document
):
    link = ShareLink.objects.create(
        document=document,
        created_by=user,
        requires_email=True,
        requires_email_verification=True,
    )
    source_session = ViewSession.objects.create(share_link=link, viewer_email='alice@example.com')

    client_b = APIClient()
    resp_req = client_b.post(
        f'/api/v1/links/{link.slug}/request-access/',
        {'email': 'bob@example.com', 'ref': source_session.referral_token},
        format='json',
    )
    assert resp_req.status_code == status.HTTP_200_OK
    assert mock_send_mail.called

    token_obj = EmailVerificationToken.objects.get(share_link=link, email='bob@example.com')

    # Magic link landing (without ref in URL) stages pending email verification in session
    resp_view = client_b.get(f'/api/v1/links/{link.slug}/view-data/?accessToken={token_obj.token}')
    assert resp_view.status_code == status.HTTP_401_UNAUTHORIZED

    resp_confirm = client_b.post(
        f'/api/v1/links/{link.slug}/verify-access-token/confirm/',
        {'token': token_obj.token},
        format='json',
    )
    assert resp_confirm.status_code == status.HTTP_200_OK

    # Session creation without ref in body consumes pending_ref from session
    resp_session = client_b.post('/api/v1/view-sessions/', {'share_link': str(link.id)}, format='json')
    assert resp_session.status_code == status.HTTP_201_CREATED
    created = ViewSession.objects.get(id=resp_session.json()['id'])
    assert created.forwarded_from_id == source_session.id
    assert created.viewer_email == 'bob@example.com'


def test_forwarded_from_is_read_only_on_patch_and_exposed_in_analytics_endpoints(
    api_client, user, document, share_link
):
    source_session = ViewSession.objects.create(share_link=share_link, viewer_email='alice@example.com')
    forwarded_session = ViewSession.objects.create(
        share_link=share_link,
        viewer_email='bob@example.com',
        forwarded_from=source_session,
    )
    other_session = ViewSession.objects.create(share_link=share_link, viewer_email='carol@example.com')

    # PATCH must not mutate forwarded_from or referral_token
    original_token = forwarded_session.referral_token
    api_client.patch(
        f'/api/v1/view-sessions/{forwarded_session.id}/',
        {'forwarded_from': str(other_session.id), 'referral_token': 'tampered1234'},
        format='json',
    )
    forwarded_session.refresh_from_db()
    assert forwarded_session.forwarded_from_id == source_session.id
    assert forwarded_session.referral_token == original_token

    # 1. Document view sessions endpoint
    resp_doc = api_client.get(f'/api/v1/documents/{document.id}/view-sessions/')
    assert resp_doc.status_code == status.HTTP_200_OK
    doc_results = resp_doc.json()['results']
    doc_by_id = {row['id']: row for row in doc_results}
    assert doc_by_id[str(forwarded_session.id)]['forwarded_from'] == str(source_session.id)
    assert doc_by_id[str(forwarded_session.id)]['forwarded_from_email'] == 'alice@example.com'
    assert doc_by_id[str(forwarded_session.id)]['forwarded_from_viewed_at'] is not None
    assert doc_by_id[str(source_session.id)]['forwarded_from'] is None
    assert doc_by_id[str(source_session.id)]['forwarded_from_email'] is None
    assert doc_by_id[str(source_session.id)]['forwarded_from_viewed_at'] is None

    # 2. ShareLink view sessions endpoint
    resp_link = api_client.get(f'/api/v1/share-links/{share_link.id}/view-sessions/')
    assert resp_link.status_code == status.HTTP_200_OK
    link_by_id = {row['id']: row for row in resp_link.json()['results']}
    assert link_by_id[str(forwarded_session.id)]['forwarded_from'] == str(source_session.id)
    assert link_by_id[str(forwarded_session.id)]['forwarded_from_email'] == 'alice@example.com'

    # 3. Global analytics view sessions endpoint
    resp_all = api_client.get('/api/v1/analytics/view-sessions/')
    assert resp_all.status_code == status.HTTP_200_OK
    all_by_id = {row['id']: row for row in resp_all.json()['results']}
    assert all_by_id[str(forwarded_session.id)]['forwarded_from'] == str(source_session.id)
    assert all_by_id[str(forwarded_session.id)]['forwarded_from_email'] == 'alice@example.com'

    # 4. Dashboard summary endpoint
    resp_dash = api_client.get('/api/v1/analytics/dashboard/')
    assert resp_dash.status_code == status.HTTP_200_OK
    dash_by_id = {row['id']: row for row in resp_dash.json()['recent_views']}
    assert dash_by_id[str(forwarded_session.id)]['forwarded_from'] == str(source_session.id)
    assert dash_by_id[str(forwarded_session.id)]['forwarded_from_email'] == 'alice@example.com'


def test_ref_length_boundary_16_accepted_17_ignored(user, document):
    link = ShareLink.objects.create(document=document, created_by=user, name='Boundary Link')
    source = ViewSession.objects.create(share_link=link, referral_token='a' * 16)

    client_16 = APIClient()
    resp_16 = client_16.post(
        '/api/v1/view-sessions/',
        {'share_link': str(link.id), 'ref': 'a' * 16},
        format='json',
    )
    assert resp_16.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_16.json()['id']).forwarded_from_id == source.id

    client_17 = APIClient()
    resp_17 = client_17.post(
        '/api/v1/view-sessions/',
        {'share_link': str(link.id), 'ref': 'a' * 17},
        format='json',
    )
    assert resp_17.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_17.json()['id']).forwarded_from_id is None

    nda_link = ShareLink.objects.create(
        document=document,
        created_by=user,
        name='Boundary NDA Link',
        require_nda=True,
        nda_text='Terms',
        nda_version=1,
    )
    client_nda = APIClient()
    resp_nda = client_nda.post(
        f'/api/v1/links/{nda_link.slug}/accept-nda/',
        {'ref': 'b' * 17},
        format='json',
    )
    assert resp_nda.status_code == status.HTTP_200_OK
    assert ViewSession.objects.get(id=resp_nda.json()['view_session_id']).forwarded_from_id is None


def test_owner_list_endpoints_avoid_n_plus_1_for_forwarded_from(api_client, user, document, share_link):
    source_0 = ViewSession.objects.create(share_link=share_link, viewer_email='origin0@example.com')
    child_0 = ViewSession.objects.create(
        share_link=share_link,
        viewer_email='fwd0@example.com',
        forwarded_from=source_0,
    )

    list_endpoints = [
        f'/api/v1/documents/{document.id}/view-sessions/',
        f'/api/v1/share-links/{share_link.id}/view-sessions/',
        '/api/v1/analytics/view-sessions/',
        '/api/v1/analytics/dashboard/',
    ]

    baseline_counts = {}
    for url in list_endpoints:
        with CaptureQueriesContext(connection) as ctx:
            resp = api_client.get(url)
            assert resp.status_code == status.HTTP_200_OK
        baseline_counts[url] = len(ctx)

    # Add 4 more forwarded sessions pointing to distinct sources
    pairs = [(source_0, child_0)]
    for idx in range(1, 5):
        src = ViewSession.objects.create(share_link=share_link, viewer_email=f'origin{idx}@example.com')
        child = ViewSession.objects.create(
            share_link=share_link,
            viewer_email=f'fwd{idx}@example.com',
            forwarded_from=src,
        )
        pairs.append((src, child))

    for url in list_endpoints:
        with CaptureQueriesContext(connection) as ctx:
            resp = api_client.get(url)
            assert resp.status_code == status.HTTP_200_OK
        assert len(ctx) == baseline_counts[url], f'Query count grew on {url}: {baseline_counts[url]} -> {len(ctx)}'

    # For /api/v1/documents/, compare the exact same 10 sessions with forwarded_from=None
    # vs linked to 5 distinct sources so pre-existing child-relation queries cancel out.
    child_ids = [child.id for _, child in pairs]
    ViewSession.objects.filter(id__in=child_ids).update(forwarded_from=None)
    with CaptureQueriesContext(connection) as ctx_unlinked:
        resp_unlinked = api_client.get('/api/v1/documents/')
        assert resp_unlinked.status_code == status.HTTP_200_OK

    for src, child in pairs:
        ViewSession.objects.filter(id=child.id).update(forwarded_from=src)
    with CaptureQueriesContext(connection) as ctx_linked:
        resp_linked = api_client.get('/api/v1/documents/')
        assert resp_linked.status_code == status.HTTP_200_OK

    assert len(ctx_linked) == len(ctx_unlinked), (
        f'forwarded_from added extra queries on /api/v1/documents/: {len(ctx_unlinked)} -> {len(ctx_linked)}'
    )


@patch('sharelinks.views.send_mail')
def test_preview_request_preserves_pending_ref_for_later_real_session(mock_send_mail, user, document):
    link = ShareLink.objects.create(
        document=document,
        created_by=user,
        requires_email=True,
        requires_email_verification=True,
    )
    source_session = ViewSession.objects.create(share_link=link, viewer_email='alice@example.com')

    client = APIClient()
    resp_req = client.post(
        f'/api/v1/links/{link.slug}/request-access/',
        {'email': 'bob@example.com', 'ref': source_session.referral_token},
        format='json',
    )
    assert resp_req.status_code == status.HTTP_200_OK
    token_obj = EmailVerificationToken.objects.get(share_link=link, email='bob@example.com')

    # Confirm email to stage pending_share_link_refs[link.id]
    client.get(f'/api/v1/links/{link.slug}/view-data/?accessToken={token_obj.token}')
    resp_confirm = client.post(
        f'/api/v1/links/{link.slug}/verify-access-token/confirm/',
        {'token': token_obj.token},
        format='json',
    )
    assert resp_confirm.status_code == status.HTTP_200_OK

    # A preview session request must NOT consume the pending referral
    preview = PreviewSession.objects.create(
        user=user,
        share_link=link,
        token='preview-preserves-ref',
        expires_at=timezone.now() + timedelta(minutes=5),
    )
    resp_preview = client.post(
        f'/api/v1/view-sessions/?previewToken={preview.token}',
        {'share_link': str(link.id)},
        format='json',
    )
    assert resp_preview.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_preview.json()['id']).forwarded_from_id is None

    # Subsequent real session creation still consumes the preserved pending referral
    resp_real = client.post('/api/v1/view-sessions/', {'share_link': str(link.id)}, format='json')
    assert resp_real.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_real.json()['id']).forwarded_from_id == source_session.id


@patch('sharelinks.views.send_mail')
def test_non_string_ref_payloads_are_ignored_without_error(mock_send_mail, user, document):
    nda_link = ShareLink.objects.create(
        document=document,
        created_by=user,
        require_nda=True,
        nda_text='NDA terms',
        nda_version=1,
    )
    for bad_ref in (1, ['abc'], {'token': 'abc'}, True):
        client = APIClient()
        resp = client.post(
            f'/api/v1/links/{nda_link.slug}/accept-nda/',
            {'ref': bad_ref},
            format='json',
        )
        assert resp.status_code == status.HTTP_200_OK
        assert ViewSession.objects.get(id=resp.json()['view_session_id']).forwarded_from_id is None

    email_link = ShareLink.objects.create(
        document=document,
        created_by=user,
        requires_email=True,
        requires_email_verification=True,
    )
    for idx, bad_ref in enumerate((1, ['abc'])):
        client = APIClient()
        resp = client.post(
            f'/api/v1/links/{email_link.slug}/request-access/',
            {'email': f'user{idx}@example.com', 'ref': bad_ref},
            format='json',
        )
        assert resp.status_code == status.HTTP_200_OK


def test_owner_opening_own_ref_in_fresh_tab_does_not_self_forward(api_client, user, document, share_link):
    # Owner opens link and creates first session
    resp_view_1 = api_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
    assert resp_view_1.status_code == status.HTTP_200_OK

    resp_s1 = api_client.post('/api/v1/view-sessions/', {'share_link': str(share_link.id)}, format='json')
    assert resp_s1.status_code == status.HTTP_201_CREATED
    token_1 = resp_s1.json()['referral_token']

    # Owner opens their own referral URL in a fresh tab of the same browser:
    # view-data runs first, then createViewSession runs with ref=token_1.
    resp_view_2 = api_client.get(f'/api/v1/links/{share_link.slug}/view-data/')
    assert resp_view_2.status_code == status.HTTP_200_OK

    resp_s2 = api_client.post(
        '/api/v1/view-sessions/',
        {'share_link': str(share_link.id), 'ref': token_1},
        format='json',
    )
    assert resp_s2.status_code == status.HTTP_201_CREATED
    assert ViewSession.objects.get(id=resp_s2.json()['id']).forwarded_from_id is None


@patch('sharelinks.views.send_mail')
def test_concurrent_email_verifications_preserve_distinct_refs_per_token(mock_send_mail, user, document):
    link = ShareLink.objects.create(
        document=document,
        created_by=user,
        requires_email=True,
        requires_email_verification=True,
    )
    source_x = ViewSession.objects.create(share_link=link, viewer_email='x@example.com')
    source_y = ViewSession.objects.create(share_link=link, viewer_email='y@example.com')

    shared_browser = APIClient()
    # Tab 1: Bob requests access with ref=source_x
    resp_bob_req = shared_browser.post(
        f'/api/v1/links/{link.slug}/request-access/',
        {'email': 'bob@example.com', 'ref': source_x.referral_token},
        format='json',
    )
    assert resp_bob_req.status_code == status.HTTP_200_OK
    bob_token = EmailVerificationToken.objects.get(share_link=link, email='bob@example.com').token

    # Tab 2: Carol requests access with ref=source_y in the same browser
    resp_carol_req = shared_browser.post(
        f'/api/v1/links/{link.slug}/request-access/',
        {'email': 'carol@example.com', 'ref': source_y.referral_token},
        format='json',
    )
    assert resp_carol_req.status_code == status.HTTP_200_OK

    # Bob confirms his token and creates a session; must resolve to source_x, not source_y
    shared_browser.get(f'/api/v1/links/{link.slug}/view-data/?accessToken={bob_token}')
    resp_bob_confirm = shared_browser.post(
        f'/api/v1/links/{link.slug}/verify-access-token/confirm/',
        {'token': bob_token},
        format='json',
    )
    assert resp_bob_confirm.status_code == status.HTTP_200_OK

    resp_bob_session = shared_browser.post('/api/v1/view-sessions/', {'share_link': str(link.id)}, format='json')
    assert resp_bob_session.status_code == status.HTTP_201_CREATED
    bob_session = ViewSession.objects.get(id=resp_bob_session.json()['id'])
    assert bob_session.forwarded_from_id == source_x.id
