from django.contrib.auth.tokens import PasswordResetTokenGenerator
from rest_framework_simplejwt.tokens import RefreshToken


SESSION_AUTH_HASH_CLAIM = 'sah'


def get_user_session_auth_hash(user) -> str:
    """Return Django's HMAC-SHA256 session auth hash derived from the user's password."""
    return user.get_session_auth_hash()


class ConeshareRefreshToken(RefreshToken):
    """Refresh token bound to the user's current password hash via the `sah` claim."""

    @classmethod
    def for_user(cls, user):
        token = super().for_user(user)
        token[SESSION_AUTH_HASH_CLAIM] = get_user_session_auth_hash(user)
        return token


class SignupActivationTokenGenerator(PasswordResetTokenGenerator):
    """Token generator for signup activation links.

    Includes is_active in the hash payload so the token becomes invalid
    immediately after account activation.
    """

    def _make_hash_value(self, user, timestamp):
        base = super()._make_hash_value(user, timestamp)
        return f"{base}{user.is_active}"


signup_activation_token_generator = SignupActivationTokenGenerator()
