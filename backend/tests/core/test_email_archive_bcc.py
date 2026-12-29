import logging
import smtplib
from unittest.mock import patch

import pytest
from celery.exceptions import Retry
from django.core import mail
from django.core.cache import cache
from rest_framework import status
from rest_framework.test import APIClient

from core.models import AppConfiguration
from documents.models import Folder
from filerequests.models import FileRequest
from sharelinks.tasks import send_share_link_invitation_email_task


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
class TestEmailArchiveBccAndUserCapabilities:
    def test_admin_can_configure_archive_bcc_and_validation_enforced(self, admin_user, user, caplog):
        admin_client = _auth_client(admin_user)
        user_client = _auth_client(user)

        # Non-admin rejected
        resp_forbidden = user_client.put(
            '/api/v1/admin/settings/EMAIL_ARCHIVE_BCC_ADDRESS/',
            {'value': 'archive@company.com'},
            format='json',
        )
        assert resp_forbidden.status_code == status.HTTP_403_FORBIDDEN

        # Invalid email rejected
        for bad_val in ['not-an-email', 'a@b.com,c@d.com', 'archive@company.com\r\nBcc: x@y.com']:
            resp_bad = admin_client.put(
                '/api/v1/admin/settings/EMAIL_ARCHIVE_BCC_ADDRESS/',
                {'value': bad_val},
                format='json',
            )
            assert resp_bad.status_code == status.HTTP_400_BAD_REQUEST

        # Valid email accepted and audit-logged
        with caplog.at_level(logging.INFO, logger='core.admin_views'):
            resp_ok = admin_client.put(
                '/api/v1/admin/settings/EMAIL_ARCHIVE_BCC_ADDRESS/',
                {'value': '  Archive@Company.com  '},
                format='json',
            )
        assert resp_ok.status_code == status.HTTP_200_OK
        assert resp_ok.data['value'] == 'archive@company.com'
        assert any('EMAIL_ARCHIVE_BCC_ADDRESS' in rec.message for rec in caplog.records)

        # Empty string disables it cleanly
        resp_clear = admin_client.put(
            '/api/v1/admin/settings/EMAIL_ARCHIVE_BCC_ADDRESS/',
            {'value': ''},
            format='json',
        )
        assert resp_clear.status_code == status.HTTP_200_OK
        assert resp_clear.data['value'] == ''

    def test_archive_bcc_applied_only_to_outgoing_invitations(
        self, admin_user, user, organization, share_link, share_link_requires_email_verification
    ):
        AppConfiguration.objects.update_or_create(
            key='EMAIL_ARCHIVE_BCC_ADDRESS',
            defaults={'value': 'archive@company.com', 'description': ''},
        )
        cache.delete('app_config:EMAIL_ARCHIVE_BCC_ADDRESS')

        client = _auth_client(user)

        # 1. ShareLink invitation to external recipient + archive address itself + sender copy
        resp = client.post(
            f'/api/v1/share-links/{share_link.id}/send-email/',
            {
                'recipients': ['client@external.com', 'archive@company.com'],
                'send_copy_to_sender': True,
            },
            format='json',
        )
        assert resp.status_code == status.HTTP_202_ACCEPTED
        # Outbox:
        # 0: recipient email to client@external.com (single-recipient envelope, no BCC)
        # 1: separate archive copy delivered to archive@company.com with To: client@external.com
        # 2: recipient email to archive@company.com (no duplicate archive copy)
        # 3: sender summary copy to user.email (never archived)
        assert len(mail.outbox) == 4

        client_msg, archive_copy_msg, archive_recipient_msg, sender_copy_msg = mail.outbox
        assert client_msg.to == ['client@external.com']
        assert client_msg.bcc == []
        assert client_msg.recipients() == ['client@external.com']

        assert archive_copy_msg.to == ['client@external.com']
        assert archive_copy_msg.recipients() == ['archive@company.com']
        assert archive_copy_msg.extra_headers['X-Coneshare-Mail-Type'] == 'document_share'
        assert archive_copy_msg.extra_headers['X-Coneshare-Sender'] == user.email

        assert archive_recipient_msg.to == ['archive@company.com']
        assert archive_recipient_msg.recipients() == ['archive@company.com']

        assert sender_copy_msg.to == [user.email]
        assert sender_copy_msg.bcc == []
        assert sender_copy_msg.recipients() == [user.email]

        # 2. FileRequest invitation also delivers separate archive copy (even when archive_bcc == sender.email)
        mail.outbox.clear()
        AppConfiguration.objects.update_or_create(
            key='EMAIL_ARCHIVE_BCC_ADDRESS',
            defaults={'value': user.email, 'description': ''},
        )
        cache.delete('app_config:EMAIL_ARCHIVE_BCC_ADDRESS')

        folder = Folder.objects.create(name='Docs', organization=organization, created_by=user)
        fr = FileRequest.objects.create(folder=folder, created_by=user, name='KYB Docs')
        resp_fr = client.post(
            f'/api/v1/file-requests/{fr.id}/send-email/',
            {'recipients': ['partner@external.com']},
            format='json',
        )
        assert resp_fr.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 2
        fr_recipient_msg, fr_archive_msg = mail.outbox
        assert fr_recipient_msg.recipients() == ['partner@external.com']
        assert fr_archive_msg.to == ['partner@external.com']
        assert fr_archive_msg.recipients() == [user.email]

        # 3. Auth/verification emails must NEVER receive archive copy
        mail.outbox.clear()
        anon_client = APIClient()
        resp_verify = anon_client.post(
            f'/api/v1/links/{share_link_requires_email_verification.slug}/request-access/',
            {'email': 'viewer@external.com'},
            format='json',
        )
        assert resp_verify.status_code == status.HTTP_200_OK
        assert len(mail.outbox) == 1
        assert mail.outbox[0].bcc == []
        assert mail.outbox[0].recipients() == ['viewer@external.com']

    def test_recipient_refusal_retries_without_archiving_and_archive_failure_never_retries_recipient(
        self, user, share_link
    ):
        AppConfiguration.objects.update_or_create(
            key='EMAIL_ARCHIVE_BCC_ADDRESS',
            defaults={'value': 'archive@company.com', 'description': ''},
        )
        cache.delete('app_config:EMAIL_ARCHIVE_BCC_ADDRESS')

        # 1. Transient 450 refusal on recipient retries and does NOT enqueue/send an archive copy
        greylist_err = smtplib.SMTPRecipientsRefused({'client@external.com': (450, b'Greylisted')})
        with patch('sharelinks.tasks.send_multialternative_email', side_effect=greylist_err):
            with patch('sharelinks.tasks.send_invitation_archive_copy_email_task.delay') as mock_archive_delay:
                with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                    with pytest.raises(Retry):
                        send_share_link_invitation_email_task(
                            share_link_id=str(share_link.id),
                            sender_id=str(user.id),
                            recipient_email='client@external.com',
                        )
                    assert mock_retry.called
                    assert not mock_archive_delay.called

        # 2. Archive delivery/enqueue failure after recipient success must NEVER retry the recipient message
        mail.outbox.clear()
        with patch('sharelinks.tasks.send_invitation_archive_copy_email_task.delay', side_effect=RuntimeError('Archive broker down')):
            with patch.object(send_share_link_invitation_email_task, 'retry', side_effect=Retry()) as mock_retry:
                send_share_link_invitation_email_task(
                    share_link_id=str(share_link.id),
                    sender_id=str(user.id),
                    recipient_email='client@external.com',
                )
                assert not mock_retry.called
        assert len(mail.outbox) == 1
        assert mail.outbox[0].recipients() == ['client@external.com']

    def test_user_profile_exposes_email_capabilities(self, user, settings):
        client = _auth_client(user)
        resp = client.get(f'/api/v1/users/{user.id}/')
        assert resp.status_code == status.HTTP_200_OK
        assert resp.data['email_configured'] is True
        assert resp.data['direct_email_sharing_enabled'] is True
        assert resp.data['max_email_invitation_recipients'] == 20

        settings.EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
        settings.EMAIL_HOST = ''
        resp_unconf = client.get(f'/api/v1/users/{user.id}/')
        assert resp_unconf.status_code == status.HTTP_200_OK
        assert resp_unconf.data['email_configured'] is False
