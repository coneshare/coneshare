from datetime import datetime, timedelta, timezone as dt_timezone
import smtplib
from unittest.mock import patch

import pytest
from celery.exceptions import Retry
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.settings import api_settings
from rest_framework.test import APIClient
from rest_framework.throttling import ScopedRateThrottle

from core.email_utils import (
    check_and_reserve_daily_email_quota,
    rollback_daily_email_quota,
)
from core.models import AppConfiguration, Organization, User
from datarooms.models import Dataroom, DataroomCollaborator
from documents.models import Document, DocumentVersion
from sharelinks.models import ShareLink
from sharelinks.tasks import (
    dispatch_share_link_invitation_emails_task,
    send_share_link_invitation_email_task,
)
from sharelinks.views import ShareLinkViewSet


@pytest.fixture(autouse=True)
def clear_cache_and_outbox(settings):
    cache.clear()
    mail.outbox = []
    settings.CELERY_TASK_ALWAYS_EAGER = True
    settings.CELERY_TASK_EAGER_PROPAGATES = True
    settings.SITE_DOMAIN = 'https://share.example.com'
    settings.DEFAULT_FROM_EMAIL = 'noreply@example.com'
    yield
    cache.clear()
    mail.outbox = []


def _auth_client(user):
    client = APIClient()
    client.force_authenticate(user=user)
    return client


@pytest.mark.django_db
class TestSendShareLinkEmail:
    def test_send_document_link_individual_emails_and_headers(self, user, organization, share_link):
        user.name = 'Alice, "VP" Sales\r\nInjected'
        user.save(update_fields=['name'])
        organization.brand_name = 'Acme Corp'
        organization.save(update_fields=['brand_name'])

        client = _auth_client(user)
        response = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {
                'recipients': ['Bob@Example.com', 'carol@example.com', 'bob@example.com'],
                'subject': 'Q4 Proposal Review',
                'message': 'Please review.\n<script>alert(1)</script>',
                'language': 'en',
                'send_copy_to_sender': True,
            },
            format='json',
        )

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.data == {'queued_recipients': 2, 'send_copy_to_sender': True}

        # 2 individual recipient emails + 1 sender summary copy
        assert len(mail.outbox) == 3

        recipient_msgs = mail.outbox[:2]
        assert [m.to for m in recipient_msgs] == [['bob@example.com'], ['carol@example.com']]
        for msg in recipient_msgs:
            assert msg.subject == 'Q4 Proposal Review'
            assert msg.reply_to == [user.email]
            assert '\r' not in msg.from_email and '\n' not in msg.from_email
            assert 'noreply@example.com' in msg.from_email
            assert msg.extra_headers['X-Coneshare-Mail-Type'] == 'document_share'
            assert msg.extra_headers['X-Coneshare-Sender'] == user.email
            assert f'https://share.example.com/view/{share_link.slug}' in msg.body
            assert len(msg.alternatives) == 1
            html_body, mimetype = msg.alternatives[0]
            assert mimetype == 'text/html'
            assert '<script>' not in html_body
            assert '&lt;script&gt;alert(1)&lt;/script&gt;' in html_body

        copy_msg = mail.outbox[2]
        assert copy_msg.to == [user.email]
        assert copy_msg.bcc == []
        assert '[Copy]' in copy_msg.subject
        assert 'bob@example.com' in copy_msg.body
        assert 'carol@example.com' in copy_msg.body

    def test_send_dataroom_and_external_signing_link_types(self, user, organization, document):
        dataroom = Dataroom.objects.create(name='Series A Room', organization=organization, created_by=user)
        dr_link = ShareLink.objects.create(dataroom=dataroom, created_by=user, name='Investor Link')
        sign_link = ShareLink.objects.create(
            document=document,
            created_by=user,
            name='Contract Signing',
            requires_email=True,
            requires_email_verification=True,
            allow_download=True,
            enable_external_signing=True,
            require_nda=True,
        )

        client = _auth_client(user)
        resp_dr = client.post(
            f'/api/v1/share-links/{dr_link.id}/send-email/',
            {'recipients': ['investor@example.com']},
            format='json',
        )
        assert resp_dr.status_code == status.HTTP_202_ACCEPTED
        assert mail.outbox[-1].extra_headers['X-Coneshare-Mail-Type'] == 'dataroom_share'
        assert 'Series A Room' in mail.outbox[-1].subject

        mail.outbox.clear()
        resp_sign = client.post(
            f'/api/v1/share-links/{sign_link.id}/send-email/',
            {'recipients': ['signer@example.com']},
            format='json',
        )
        assert resp_sign.status_code == status.HTTP_202_ACCEPTED
        msg = mail.outbox[-1]
        assert msg.extra_headers['X-Coneshare-Mail-Type'] == 'external_signing'
        assert 'download the original PDF' in msg.body
        # Neutral verification / NDA wording (no pre-authorization implication)
        assert 'may be asked to verify your email' in msg.body
        assert 'may be asked to review and accept an NDA' in msg.body

    def test_password_never_leaked_in_email(self, user, share_link_with_password):
        client = _auth_client(user)
        response = client.post(
            f'/api/v1/share-links/{share_link_with_password.id}/send-email/',
            {'recipients': ['guest@example.com']},
            format='json',
        )
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        html_body = msg.alternatives[0][0]
        assert 'password123' not in msg.subject
        assert 'password123' not in msg.body
        assert 'password123' not in html_body
        assert 'password-protected' in msg.body

    def test_sender_copy_skipped_when_recipient_is_only_sender(self, user, share_link):
        client = _auth_client(user)
        response = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {
                'recipients': [user.email],
                'send_copy_to_sender': True,
            },
            format='json',
        )
        assert response.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 1
        assert mail.outbox[0].to == [user.email]
        assert '[Copy]' not in mail.outbox[0].subject

    def test_dataroom_collaborator_without_edit_permission_gets_403(self, user, user2, admin_user, organization):
        dataroom = Dataroom.objects.create(name='Deal Room', organization=organization, created_by=user)
        DataroomCollaborator.objects.create(dataroom=dataroom, user=user2, invited_by=user)
        owner_link = ShareLink.objects.create(dataroom=dataroom, created_by=user, name='Owner Link')

        # Collaborator can view owner_link via get_queryset() with can_edit=False, and cannot send it
        list_resp = _auth_client(user2).get(f'/api/v1/share-links/?dataroom_id={dataroom.id}')
        assert list_resp.status_code == status.HTTP_200_OK
        listed = list_resp.data['results'] if isinstance(list_resp.data, dict) else list_resp.data
        assert listed[0]['can_edit'] is False

        resp_collab = _auth_client(user2).post(
            f'/api/v1/share-links/{owner_link.id}/send-email/',
            {'recipients': ['ext@example.com']},
            format='json',
        )
        assert resp_collab.status_code == status.HTTP_403_FORBIDDEN
        assert len(mail.outbox) == 0

        # Org admin can send
        resp_admin = _auth_client(admin_user).post(
            f'/api/v1/share-links/{owner_link.id}/send-email/',
            {'recipients': ['ext@example.com']},
            format='json',
        )
        assert resp_admin.status_code == status.HTTP_202_ACCEPTED

        # Cross-org user gets 404
        other_org = Organization.objects.create(name='Other Org')
        other_user = User.objects.create_user(
            username='other@other.com',
            email='other@other.com',
            password='password',
            organization=other_org,
        )
        resp_other = _auth_client(other_user).post(
            f'/api/v1/share-links/{owner_link.id}/send-email/',
            {'recipients': ['ext@example.com']},
            format='json',
        )
        assert resp_other.status_code == status.HTTP_404_NOT_FOUND

    def test_allowlist_enforced_without_mutating_link(self, user, share_link):
        share_link.audience_mode = ShareLink.AUDIENCE_ALLOWLIST
        share_link.audience_emails = ['alice@partner.com', '*@allowed.org']
        share_link.save(update_fields=['audience_mode', 'audience_emails'])

        client = _auth_client(user)
        bad_resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['alice@partner.com', 'intruder@evil.com']},
            format='json',
        )
        assert bad_resp.status_code == status.HTTP_400_BAD_REQUEST
        assert bad_resp.data['code'] == 'recipients_not_in_allowlist'
        assert bad_resp.data['disallowed_recipients'] == ['intruder@evil.com']
        share_link.refresh_from_db()
        assert share_link.audience_emails == ['alice@partner.com', '*@allowed.org']
        assert len(mail.outbox) == 0

        ok_resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['alice@partner.com', 'member@allowed.org']},
            format='json',
        )
        assert ok_resp.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 2

    def test_inactive_expired_deleted_and_ineligible_links_rejected(self, user, share_link, document):
        client = _auth_client(user)

        # Inactive
        share_link.is_active = False
        share_link.save(update_fields=['is_active'])
        resp = client.post(f'/api/v1/share-links/{share_link.id}/send-email/', {'recipients': ['a@example.com']}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data['code'] == 'link_inactive'

        # Expired
        share_link.is_active = True
        share_link.expires_at = timezone.now() - timedelta(minutes=5)
        share_link.save(update_fields=['is_active', 'expires_at'])
        resp = client.post(f'/api/v1/share-links/{share_link.id}/send-email/', {'recipients': ['a@example.com']}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data['code'] == 'link_expired'

        # Non-PDF external signing link
        share_link.expires_at = None
        share_link.enable_external_signing = True
        share_link.save(update_fields=['expires_at', 'enable_external_signing'])
        primary_ver = document.versions.filter(is_primary=True).first()
        primary_ver.type = 'docx'
        primary_ver.save(update_fields=['type'])
        resp = client.post(f'/api/v1/share-links/{share_link.id}/send-email/', {'recipients': ['a@example.com']}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data['code'] == 'external_signing_ineligible'

        # Soft-deleted document
        document.deleted_at = timezone.now()
        document.save(update_fields=['deleted_at'])
        resp = client.post(f'/api/v1/share-links/{share_link.id}/send-email/', {'recipients': ['a@example.com']}, format='json')
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data['code'] == 'document_deleted'

    def test_link_deactivated_between_enqueue_and_send_aborts_delivery(self, user, share_link):
        share_link.is_active = False
        share_link.save(update_fields=['is_active'])

        send_share_link_invitation_email_task(
            share_link_id=str(share_link.id),
            sender_id=str(user.id),
            recipient_email='late@example.com',
        )
        assert len(mail.outbox) == 0

    def test_retry_policy_retries_transient_and_drops_permanent_smtp_errors(self, user, share_link):
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=smtplib.SMTPServerDisconnected('dropped')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                with pytest.raises(Retry):
                    send_share_link_invitation_email_task(
                        share_link_id=str(share_link.id),
                        sender_id=str(user.id),
                        recipient_email='transient@example.com',
                    )
                assert mock_retry.called

        # 4xx temporary SMTPDataError should retry
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=smtplib.SMTPDataError(451, b'Try again later')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                with pytest.raises(Retry):
                    send_share_link_invitation_email_task(
                        share_link_id=str(share_link.id),
                        sender_id=str(user.id),
                        recipient_email='temp4xx@example.com',
                    )
                assert mock_retry.called

        # Permanent 550 SMTPRecipientsRefused must NOT retry
        refused_err = smtplib.SMTPRecipientsRefused({'bad@example.com': (550, b'User unknown')})
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=refused_err):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                send_share_link_invitation_email_task(
                    share_link_id=str(share_link.id),
                    sender_id=str(user.id),
                    recipient_email='bad@example.com',
                )
                assert not mock_retry.called

        # 4xx temporary SMTPConnectError should retry
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=smtplib.SMTPConnectError(421, b'Service not available')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                with pytest.raises(Retry):
                    send_share_link_invitation_email_task(
                        share_link_id=str(share_link.id),
                        sender_id=str(user.id),
                        recipient_email='conn421@example.com',
                    )
                assert mock_retry.called

        # Permanent 554 SMTPConnectError must NOT retry
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=smtplib.SMTPConnectError(554, b'Connection refused permanently')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                send_share_link_invitation_email_task(
                    share_link_id=str(share_link.id),
                    sender_id=str(user.id),
                    recipient_email='conn554@example.com',
                )
                assert not mock_retry.called

        # Permanent SMTPAuthenticationError must NOT retry
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=smtplib.SMTPAuthenticationError(535, b'Auth failed')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                send_share_link_invitation_email_task(
                    share_link_id=str(share_link.id),
                    sender_id=str(user.id),
                    recipient_email='autherr@example.com',
                )
                assert not mock_retry.called

    def test_broker_outage_returns_503_and_rolls_back_daily_quota(self, user, share_link):
        AppConfiguration.objects.update_or_create(
            key='EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA',
            defaults={'value': '2', 'description': ''},
        )
        cache.delete('app_config:EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA')

        client = _auth_client(user)
        with patch('sharelinks.views.dispatch_share_link_invitation_emails_task.delay', side_effect=RuntimeError('Broker down')):
            resp = client.post(
                f'/api/v1/share-links/{share_link.id}/send-email/',
                {'recipients': ['a@example.com', 'b@example.com']},
                format='json',
            )
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert resp.data['code'] == 'email_queue_unavailable'

        # Quota was rolled back so a subsequent valid send of 2 recipients succeeds
        ok_resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com', 'b@example.com']},
            format='json',
        )
        assert ok_resp.status_code == status.HTTP_202_ACCEPTED

        # Next recipient exceeds daily quota of 2
        exceeded_resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['c@example.com']},
            format='json',
        )
        assert exceeded_resp.status_code == status.HTTP_429_TOO_MANY_REQUESTS
        assert exceeded_resp.data['code'] == 'daily_email_quota_exceeded'

    def test_broker_and_cache_rollback_failure_still_returns_503(self, user, share_link):
        AppConfiguration.objects.update_or_create(
            key='EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA',
            defaults={'value': '10', 'description': ''},
        )
        cache.delete('app_config:EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA')

        client = _auth_client(user)
        with patch('sharelinks.views.dispatch_share_link_invitation_emails_task.delay', side_effect=ConnectionError('Redis down')):
            with patch('core.email_utils.cache.decr', side_effect=ConnectionError('Redis still down')):
                resp = client.post(
                    f'/api/v1/share-links/{share_link.id}/send-email/',
                    {'recipients': ['a@example.com']},
                    format='json',
                )
        assert resp.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert resp.data['code'] == 'email_queue_unavailable'

    def test_daily_quota_rollback_targets_original_day_across_utc_midnight(self, user):
        AppConfiguration.objects.update_or_create(
            key='EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA',
            defaults={'value': '100', 'description': ''},
        )
        cache.delete('app_config:EMAIL_INVITATION_DAILY_RECIPIENT_QUOTA')

        before_midnight = datetime(2026, 12, 29, 23, 59, 59, tzinfo=dt_timezone.utc)
        after_midnight = datetime(2026, 12, 30, 0, 0, 1, tzinfo=dt_timezone.utc)

        with patch('core.email_utils.timezone.now', return_value=before_midnight):
            allowed1, used1, quota1, key1 = check_and_reserve_daily_email_quota(str(user.id), 20)
        assert (allowed1, used1, quota1) == (True, 20, 100)
        assert key1 is not None and '2026-12-29' in key1

        with patch('core.email_utils.timezone.now', return_value=after_midnight):
            allowed2, used2, quota2, key2 = check_and_reserve_daily_email_quota(str(user.id), 100)
            assert (allowed2, used2, quota2) == (True, 100, 100)
            assert key2 is not None and '2026-12-30' in key2

            # Rolling back the earlier reservation restores 2026-12-29 without affecting 2026-12-30
            rollback_daily_email_quota(key1, 20)
            assert cache.get(key1) == 0
            assert cache.get(key2) == 100

            allowed3, used3, quota3, key3 = check_and_reserve_daily_email_quota(str(user.id), 1)
            assert (allowed3, used3, quota3, key3) == (False, 100, 100, None)

    def test_guardrails_cap_header_injection_and_throttle(self, user, share_link, monkeypatch):
        client = _auth_client(user)

        # Header injection in subject
        resp_inj = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com'], 'subject': 'Hello\r\nBcc: evil@example.com'},
            format='json',
        )
        assert resp_inj.status_code == status.HTTP_400_BAD_REQUEST

        # Unsupported language
        resp_lang = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com'], 'language': 'xx-invalid'},
            format='json',
        )
        assert resp_lang.status_code == status.HTTP_400_BAD_REQUEST

        # Recipient cap exceeded
        too_many = [f'user{i}@example.com' for i in range(21)]
        resp_cap = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': too_many},
            format='json',
        )
        assert resp_cap.status_code == status.HTTP_400_BAD_REQUEST

        # Deterministic scoped throttle 429 test
        cache.clear()
        monkeypatch.setattr(ShareLinkViewSet, 'throttle_classes', [ScopedRateThrottle])
        monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, 'send_invitation_email', '2/hour')
        for idx in range(2):
            r = client.post(
                f'/api/v1/share-links/{share_link.id}/send-email/',
                {'recipients': [f'ok{idx}@example.com']},
                format='json',
            )
            assert r.status_code == status.HTTP_202_ACCEPTED
        r3 = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['ok3@example.com']},
            format='json',
        )
        assert r3.status_code == status.HTTP_429_TOO_MANY_REQUESTS

    def test_feature_disabled_and_smtp_unconfigured(self, user, share_link, settings):
        client = _auth_client(user)

        # Disabled via dynamic setting
        AppConfiguration.objects.update_or_create(
            key='ENABLE_DIRECT_EMAIL_SHARING',
            defaults={'value': 'false', 'description': ''},
        )
        cache.delete('app_config:ENABLE_DIRECT_EMAIL_SHARING')
        resp_disabled = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp_disabled.status_code == status.HTTP_403_FORBIDDEN
        assert resp_disabled.data['code'] == 'direct_email_sharing_disabled'

        # Re-enable feature, test SMTP unconfigured (empty EMAIL_HOST)
        AppConfiguration.objects.update_or_create(
            key='ENABLE_DIRECT_EMAIL_SHARING',
            defaults={'value': 'true', 'description': ''},
        )
        cache.delete('app_config:ENABLE_DIRECT_EMAIL_SHARING')
        settings.EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
        settings.EMAIL_HOST = ''
        resp_no_host = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp_no_host.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert resp_no_host.data['code'] == 'email_not_configured'

        # Empty DEFAULT_FROM_EMAIL
        settings.EMAIL_HOST = 'smtp.example.com'
        settings.DEFAULT_FROM_EMAIL = ''
        resp_no_from = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp_no_from.status_code == status.HTTP_503_SERVICE_UNAVAILABLE
        assert resp_no_from.data['code'] == 'email_not_configured'

    def test_zh_hans_locale_renders_chinese_subject_and_body(self, user, share_link):
        client = _auth_client(user)
        resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {
                'recipients': ['zh@example.com'],
                'language': 'zh-hans',
            },
            format='json',
        )
        assert resp.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 1
        msg = mail.outbox[0]
        assert '与您分享了' in msg.subject
        assert '您好' in msg.body

    def test_plain_text_body_is_not_html_escaped_while_html_is_escaped(self, user, document, share_link):
        document.name = 'Q&A "Final" Deck.pdf'
        document.save(update_fields=['name'])

        client = _auth_client(user)
        resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {
                'recipients': ['reader@example.com'],
                'message': 'Please check R&D "notes" & it\'s ready.',
                'send_copy_to_sender': True,
            },
            format='json',
        )
        assert resp.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 2

        for msg in mail.outbox:
            assert 'Q&A "Final" Deck.pdf' in msg.body
            assert 'R&D "notes" & it\'s ready.' in msg.body
            assert '&amp;' not in msg.body
            assert '&quot;' not in msg.body
            assert '&#x27;' not in msg.body

            html_body = msg.alternatives[0][0]
            assert 'Q&amp;A &quot;Final&quot; Deck.pdf' in html_body
            assert 'R&amp;D &quot;notes&quot; &amp;' in html_body
