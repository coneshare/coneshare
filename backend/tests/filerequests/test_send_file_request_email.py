from datetime import timedelta

import pytest
from django.core import mail
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from documents.models import Folder
from filerequests.models import FileRequest
from filerequests.tasks import send_file_request_invitation_email_task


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
class TestSendFileRequestEmail:
    def test_owner_can_send_file_request_email_with_details_and_copy(self, user, organization):
        folder = Folder.objects.create(name='Onboarding', organization=organization, created_by=user)
        file_request = FileRequest.objects.create(
            folder=folder,
            created_by=user,
            name='Company Registration Docs',
            allowed_file_types=['.pdf', '.docx'],
            max_file_size=10 * 1024 * 1024,
            expires_at=timezone.now() + timedelta(days=7),
        )

        client = _auth_client(user)
        response = client.post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {
                'recipients': ['vendor1@example.com', 'vendor2@example.com'],
                'message': 'Please upload your registration docs.',
                'language': 'en',
                'send_copy_to_sender': True,
            },
            format='json',
        )

        assert response.status_code == status.HTTP_202_ACCEPTED
        assert response.data == {'queued_recipients': 2, 'send_copy_to_sender': True}
        assert len(mail.outbox) == 3

        msg = mail.outbox[0]
        assert msg.to == ['vendor1@example.com']
        assert msg.reply_to == [user.email]
        assert msg.extra_headers['X-Coneshare-Mail-Type'] == 'file_request'
        assert msg.extra_headers['X-Coneshare-Sender'] == user.email
        assert f'https://share.example.com/upload/{file_request.slug}' in msg.body
        assert '.pdf, .docx' in msg.body
        assert '10 MB' in msg.body

        copy_msg = mail.outbox[2]
        assert copy_msg.to == [user.email]
        assert '[Copy]' in copy_msg.subject
        assert 'vendor1@example.com' in copy_msg.body
        assert 'vendor2@example.com' in copy_msg.body

    def test_non_owner_cannot_send_file_request_email(self, user, user2, organization):
        folder = Folder.objects.create(name='Private', organization=organization, created_by=user)
        file_request = FileRequest.objects.create(folder=folder, created_by=user, name='Private Request')

        resp = _auth_client(user2).post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {'recipients': ['ext@example.com']},
            format='json',
        )
        assert resp.status_code == status.HTTP_404_NOT_FOUND
        assert len(mail.outbox) == 0

    def test_inactive_expired_deleted_folder_and_send_time_revalidation(self, user, organization):
        folder = Folder.objects.create(name='Intake', organization=organization, created_by=user)
        file_request = FileRequest.objects.create(folder=folder, created_by=user, name='Docs')
        client = _auth_client(user)

        file_request.is_active = False
        file_request.save(update_fields=['is_active'])
        resp = client.post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp.data['code'] == 'file_request_inactive'

        # Send-time revalidation aborts delivery if deactivated while queued
        send_file_request_invitation_email_task(
            file_request_id=str(file_request.id),
            sender_id=str(user.id),
            recipient_email='queued@example.com',
        )
        assert len(mail.outbox) == 0

        # Expired
        file_request.is_active = True
        file_request.expires_at = timezone.now() - timedelta(minutes=1)
        file_request.save(update_fields=['is_active', 'expires_at'])
        resp_exp = client.post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp_exp.status_code == status.HTTP_400_BAD_REQUEST
        assert resp_exp.data['code'] == 'file_request_expired'

        # Soft-deleted folder
        file_request.expires_at = None
        file_request.save(update_fields=['expires_at'])
        folder.deleted_at = timezone.now()
        folder.save(update_fields=['deleted_at'])
        resp_del = client.post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {'recipients': ['a@example.com']},
            format='json',
        )
        assert resp_del.status_code == status.HTTP_400_BAD_REQUEST
        assert resp_del.data['code'] == 'folder_deleted'

    @pytest.mark.parametrize(
        'lang,expected_phrases',
        [
            ('de', ['Upload-Link:', 'Upload-Details:', 'Link läuft ab am:', 'Dies ist eine Kopie']),
            ('fr', ['Lien de téléversement :', 'Détails du téléversement :', 'Le lien expire le :', 'Ceci est une copie']),
            ('ru', ['Ссылка для загрузки:', 'Сведения о загрузке:', 'Срок действия ссылки:', 'Это копия']),
            ('nl', ['Uploadlink:', 'Uploadgegevens:', 'Link verloopt op:', 'Dit is een kopie']),
        ],
    )
    def test_non_english_locales_translate_file_request_body_and_copy(
        self, user, organization, lang, expected_phrases
    ):
        folder = Folder.objects.create(name='Docs', organization=organization, created_by=user)
        file_request = FileRequest.objects.create(
            folder=folder,
            created_by=user,
            name='Contract Pack',
            allowed_file_types=['.pdf'],
            expires_at=timezone.now() + timedelta(days=3),
        )
        resp = _auth_client(user).post(
            f'/api/v1/file-requests/{file_request.id}/send-email/',
            {
                'recipients': ['client@example.com'],
                'language': lang,
                'send_copy_to_sender': True,
            },
            format='json',
        )
        assert resp.status_code == status.HTTP_202_ACCEPTED
        assert len(mail.outbox) == 2
        invite_body = mail.outbox[0].body
        copy_body = mail.outbox[1].body
        for phrase in expected_phrases[:3]:
            assert phrase in invite_body
        assert expected_phrases[3] in copy_body
