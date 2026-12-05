# Immediate Access Token Invalidation on Password Change

> **Status:** Implemented  
> **GitHub Issue:** [#528](https://github.com/coneshare/coneshare/issues/528)  
> **Scope:** Backend (`backend/core/`, `backend/backend/settings.py`) + Frontend post-password-change cleanup (`frontend/src/services/authService.js`, `frontend/src/contexts/UserProvider.jsx`, `frontend/src/pages/PasswordSettingsPage.jsx`)  
> **Database Migration:** None required (Option B)

---

## 1. Context & Root Cause

Both self-service password changes (`SetPasswordView.post` in `backend/core/views.py:269-295`) and admin password resets (`AdminResetPasswordSerializer.save` in `backend/core/serializers.py:301-309`) call `blacklist_all_user_tokens(user)` (`backend/core/services.py:11-29`).

`blacklist_all_user_tokens(user)` currently revokes:
- All SimpleJWT **refresh tokens** (`OutstandingToken` → `BlacklistedToken`).
- All **OAuth 2.1** access tokens, refresh tokens, and grants.

However, ConeShare authenticates interactive SPA requests via `djangorestframework-simplejwt==5.5.1` (`rest_framework_simplejwt.authentication.JWTAuthentication` in `backend/backend/settings.py:283` and `backend/core/oauth_views.py:195`) with `ACCESS_TOKEN_LIFETIME = timedelta(minutes=30)` (`backend/backend/settings.py:313-319`).

SimpleJWT's `token_blacklist` app only tracks refresh tokens—stateless **access tokens are never checked against the blacklist**. On each request, `JWTAuthentication.get_user()` verifies signature, `exp`, and `user.is_active`, but does not check whether the user's password has changed since the token was issued. Consequently, any concurrent browser session retains valid API access for up to **30 minutes** until its access token naturally expires and the subsequent refresh request fails.

Notably, the admin reset confirmation dialog already states: `"All existing active sessions for this user will be revoked immediately."` (`frontend/src/components/admin/ResetPasswordDialog.jsx:123`, `frontend/src/tests/i18n.test.jsx:53`). Closing this 30-minute window aligns runtime behavior with that product expectation.

### Secondary Gaps Addressed Together
1. **OAuth 2.1 consent endpoint (`backend/core/oauth_views.py:195`):** `OAuthConsentView` explicitly sets `authentication_classes = [JWTAuthentication]`. Without updating this view alongside `DEFAULT_AUTHENTICATION_CLASSES`, a pre-change JWT access token could authorize new OAuth 2.1 grants during the 30-minute window when `CONESHARE_OAUTH_ENABLED=true`.
2. **Transaction atomicity in `SetPasswordView.post` (`backend/core/views.py:289-292`):** Unlike `AdminResetPasswordSerializer.save()`, `SetPasswordView.post` currently saves the updated password and calls `blacklist_all_user_tokens(user)` outside `transaction.atomic()`.
3. **Frontend post-password-change logout flow (`frontend/src/pages/PasswordSettingsPage.jsx:38`):** After `setPassword()` returns `204`, the page calls `await authService.logout()`, which sends `POST /api/v1/logout/` using the current browser's access token. Once access tokens are invalidated immediately on password change, that `/logout/` call will return `401`, triggering `api.js`'s refresh interceptor (`POST /api/v1/token/refresh/` → `401`) and a hard `window.location.href = '/login'` reload that wipes the success toast and makes two unnecessary failing requests.

---

## 2. Design Options Comparison

SimpleJWT's `JWTAuthentication.get_user()` **already executes `User.objects.get(pk=user_id)` on every authenticated request** to load `request.user` and check `is_active`. Validating an additional claim against the loaded `user` adds **zero extra database queries**.

### Option A — SimpleJWT Built-in `SIMPLE_JWT['CHECK_REVOKE_TOKEN'] = True`
- **Mechanism:** Uses SimpleJWT 5.5.1's built-in `hash_password` claim (`get_md5_hash_password(user.password)`) in `Token.for_user` and `JWTAuthentication.get_user`.
- **Pros:** Minimal code change; built into upstream SimpleJWT.
- **Cons:**
  1. Uses unsalted MD5 of `user.password` (`hashlib.md5`) and non-constant-time `!=`.
  2. `TokenRefreshSerializer.validate()` in SimpleJWT 5.5.1 does **not** verify or re-populate `hash_password`. Pre-deploy refresh tokens (or unblacklisted refresh tokens after a Django admin / CLI password change) return `200 OK` with a new access token still missing or mismatching `hash_password`, leaving `frontend/src/services/api.js` in a `401 -> 200 refresh -> 401 retry (skipped because _retry=true)` dead end without redirecting to `/login`.

### Option B — Custom `SessionBoundJWTAuthentication` + `ConeshareRefreshToken` using `user.get_session_auth_hash()` (Recommended)
- **Mechanism:** Uses Django's built-in `AbstractBaseUser.get_session_auth_hash()` (salted HMAC-SHA256 of `user.password` keyed with `settings.SECRET_KEY`) and constant-time `hmac.compare_digest()`. Embeds a `sah` claim on `ConeshareRefreshToken.for_user(user)` (automatically copied to `access_token` via `RefreshToken.access_token`) and validates it in **both** `SessionBoundJWTAuthentication.get_user()` and `SessionBoundTokenRefreshSerializer.validate()`.
- **Pros:**
  - **Zero database migrations** and **zero extra database queries**.
  - Automatically invalidates both access and refresh tokens across **every** password-change path (`SetPasswordView`, `AdminResetPasswordSerializer`, Django admin, `manage.py changepassword`, shell `user.set_password()`).
  - Returns clean `401 Unauthorized` on both access and refresh endpoints so `api.js` clears `localStorage` and redirects cleanly to `/login` (no retry loop on pre-deploy tokens).
  - Avoids MD5 in JWT claims and uses constant-time comparison.
- **Cons:**
  - Only triggers on password changes (not standalone "Sign out all devices" without changing the password; if needed later, `User.token_version` can be layered on orthogonally).
  - Pre-deploy active sessions will be prompted to sign in once after rollout (cleanly redirected to `/login`).

### Option C — `User.token_version` (`PositiveIntegerField(default=0)`)
- **Mechanism:** Increment `user.token_version` atomically inside `blacklist_all_user_tokens(user)`, embed a `tv` claim on issued tokens, and verify `token.get('tv') == user.token_version` in custom JWT authentication and refresh serializers.
- **Pros:** Supports revoking all active access tokens on non-password lifecycle events (e.g., future "Sign out all devices" button) without timestamp rounding edge cases.
- **Cons:** Requires a schema migration (maintainer-managed) and a `pre_save` hook to catch password changes performed outside `SetPasswordView` / `AdminResetPasswordSerializer` (e.g., Django admin or CLI).

---

## 3. Detailed Implementation Plan (Option B)

### 3.1 Token Subclass (`backend/core/tokens.py`)
- Define `SESSION_AUTH_HASH_CLAIM = 'sah'` and helper `get_user_session_auth_hash(user) -> str` returning `user.get_session_auth_hash()`.
- Define `ConeshareRefreshToken(RefreshToken)` overriding `for_user(cls, user)`:
  - Calls `token = super().for_user(user)`.
  - Sets `token[SESSION_AUTH_HASH_CLAIM] = get_user_session_auth_hash(user)`.
  - Returns `token`.
- Because `RefreshToken.access_token` copies all payload claims not in `no_copy_claims`, `ConeshareRefreshToken.for_user(user).access_token` automatically carries `sah`.

### 3.2 Custom JWT Authentication & OpenAPI Extension (`backend/core/authentication.py`)
- Add `SessionBoundJWTAuthentication(JWTAuthentication)` overriding `get_user(self, validated_token)`:
  1. Calls `user = super().get_user(validated_token)`.
  2. Reads `token_hash = validated_token.get(SESSION_AUTH_HASH_CLAIM)` and `expected_hash = get_user_session_auth_hash(user)`.
  3. If `not isinstance(token_hash, str)` or `not hmac.compare_digest(token_hash, expected_hash)`, raises:
     ```python
     raise exceptions.AuthenticationFailed(
         _("Session is no longer valid. Please log in again."),
         code="password_changed",
     )
     ```
  4. Returns `user`.
- Add `SessionBoundJWTScheme(OpenApiAuthenticationExtension)` targeting `'core.authentication.SessionBoundJWTAuthentication'` (`name = 'jwtAuth'`, `type = 'http'`, `scheme = 'bearer'`, `bearerFormat = 'JWT'`) so `drf_spectacular` generates OpenAPI schemas with zero warnings.

### 3.3 Token Obtain & Refresh Serializers (`backend/core/serializers.py`)
- Add `SessionBoundTokenObtainPairSerializer(TokenObtainPairSerializer)` with `token_class = ConeshareRefreshToken`.
- Add `SessionBoundTokenRefreshSerializer(TokenRefreshSerializer)` with `token_class = ConeshareRefreshToken` overriding `validate(self, attrs)`:
  1. Instantiates `refresh = self.token_class(attrs["refresh"])`.
  2. Resolves `user` from `refresh.payload.get(api_settings.USER_ID_CLAIM)` (handling missing user with `AuthenticationFailed`).
  3. Validates `api_settings.USER_AUTHENTICATION_RULE(user)`.
  4. Checks `token_hash = refresh.payload.get(SESSION_AUTH_HASH_CLAIM)` against `get_user_session_auth_hash(user)` using `hmac.compare_digest`. Raises `AuthenticationFailed(_("Session is no longer valid. Please log in again."), code="password_changed")` on missing or mismatched `sah`.
  5. Directly mints the access token and performs refresh token blacklisting, rotation (`set_jti`, `set_exp`, `set_iat`, `outstand`), and response payload assembly inline (avoiding a redundant token decode and duplicate `User`/`BlacklistedToken` queries from calling `super().validate(attrs)`). Maintainers should keep this inline logic in sync with upstream `TokenRefreshSerializer.validate()` when upgrading `djangorestframework-simplejwt`.

### 3.4 Settings & View Wiring
- **`backend/backend/settings.py`:**
  - Replace `'rest_framework_simplejwt.authentication.JWTAuthentication'` in `REST_FRAMEWORK['DEFAULT_AUTHENTICATION_CLASSES']` (line 283) with `'core.authentication.SessionBoundJWTAuthentication'`.
  - Add to `SIMPLE_JWT` (lines 313-319):
    - `'TOKEN_OBTAIN_SERIALIZER': 'core.serializers.SessionBoundTokenObtainPairSerializer'`
    - `'TOKEN_REFRESH_SERIALIZER': 'core.serializers.SessionBoundTokenRefreshSerializer'`
- **`backend/core/views.py`:**
  - In `SignupVerifyView.post` (line 260), replace `RefreshToken.for_user(user)` with `ConeshareRefreshToken.for_user(user)`.
  - In `SetPasswordView.post` (lines 289-292), wrap `user.set_password(...)`, `user.save(update_fields=['password', 'updated_at'])`, and `blacklist_all_user_tokens(user)` inside `with transaction.atomic():`.
- **`backend/core/oauth_views.py`:**
  - Replace `JWTAuthentication` with `SessionBoundJWTAuthentication` on `OAuthConsentView` (line 195).

### 3.5 Frontend Post-Password-Change Cleanup
- **`frontend/src/services/authService.js`:**
  - Add `clearTokens()` removing `access_token` and `refresh_token` from `localStorage`, and reuse it inside `logout()`.
- **`frontend/src/contexts/UserProvider.jsx`:**
  - Update `handleLogout(options = {})` to accept `{ skipServerLogout = false }`: when `skipServerLogout` is true, call `authService.clearTokens()` instead of `await authService.logout()`, then `setUser(null)` and `navigate("/login")`.
- **`frontend/src/pages/PasswordSettingsPage.jsx`:**
  - After `await setPassword(...)` succeeds and `toast.success(...)` fires, call `handleLogout({ skipServerLogout: true })` (or `authService.clearTokens()` + `navigate('/login')` if `UserProvider` is not used) so local tokens and user state are cleared cleanly without sending a redundant `POST /api/v1/logout/` that would trigger `401` → `/token/refresh/` `401` → hard reload.
- No new UI strings are introduced, so no locale catalog updates are required.

---

## 4. Scope Boundaries & Rollout Notes

- **Rollout / Release Notes (One-Time Re-Login):** Active sessions minted before deployment lack the `sah` claim. On their next API request, `SessionBoundJWTAuthentication` returns `401`; `frontend/src/services/api.js` then calls `POST /api/v1/token/refresh/`, which also returns `401` (due to missing `sah`), cleanly clearing `localStorage` and redirecting the user to `/login` once. Call this out in release notes so operators expect the one-time sign-in prompt after upgrading.
- **Password Hash Upgrades:** Django automatically rewrites a user's stored password hash on login when `PASSWORD_HASHERS` or PBKDF2 iteration counts change (for example, on a Django major upgrade). The device performing the login receives a token stamped with the upgraded `sah`, while other already-logged-in devices for that user will get `401` and need to sign in once (matching Django's built-in `SessionMiddleware` behavior).
- **`SECRET_KEY` Rotation:** `sah` is derived from `settings.SECRET_KEY` (and SimpleJWT's default `SIGNING_KEY` also uses `settings.SECRET_KEY` without `SECRET_KEY_FALLBACKS`), so rotating `SECRET_KEY` invalidates active JWT sessions. Note this dependency if `SIMPLE_JWT['SIGNING_KEY']` is ever decoupled from `SECRET_KEY`.
- **API Keys (`cs_live_...`):** Intentionally unaffected by password changes, as API keys have an independent lifecycle managed in API Keys settings.
- **OAuth 2.1 Tokens:** Already deleted immediately by `blacklist_all_user_tokens(user)`. Updating `OAuthConsentView` ensures pre-change JWTs cannot mint new OAuth grants either.
- **Single-Session Logout:** Out of scope for this change; `LogoutView` continues to blacklist the submitted refresh token. If immediate per-session access token revocation or "Sign out all devices" is desired later, a Redis JTI denylist or `User.token_version` can be added independently.
- **HTTP 401 Contract:** `APIKeyAuthentication` precedes `SessionBoundJWTAuthentication` in `DEFAULT_AUTHENTICATION_CLASSES` and returns `'Bearer realm="api"'` from `authenticate_header()`, guaranteeing DRF preserves HTTP `401 Unauthorized` (required by `api.js`'s interceptor). `OAuthConsentView` inherits `JWTAuthentication.authenticate_header()` (`'Bearer realm="api"'`), likewise returning `401`.

---

## 5. Test Plan & Verification

### Existing Test Helper Update
- Update `_jwt_client(user)` in `backend/tests/core/test_oauth.py:32-36` to mint tokens with `ConeshareRefreshToken.for_user(user)`.

### New Backend Tests (pytest)
1. **`backend/tests/core/test_views.py` (`TestTokenRevocationOnLifecycleEvents`):**
   - Concurrent sessions (Session A & Session B login via `POST /api/v1/token/`); Session A changes password via `POST /api/v1/users/set-password/`; Session B's previously issued access token immediately returns `401` on a protected endpoint (e.g., `GET /api/v1/users/{id}/`), and Session B's refresh token returns `401` on `POST /api/v1/token/refresh/`.
   - Re-authenticating with the new password returns a fresh access/refresh pair that succeeds with `200` on protected endpoints and refreshes cleanly.
   - Tokens missing the `sah` claim (pre-rollout format) are rejected with `401` on both protected endpoints and `/api/v1/token/refresh/`.
   - Direct model password update (`user.set_password(...); user.save()`, simulating Django admin or `manage.py changepassword`) immediately invalidates existing access and refresh tokens with `401`.
2. **`backend/tests/core/test_admin_views.py`:**
   - Admin password reset (`POST /api/v1/admin/users/{id}/reset-password/`) immediately rejects the target user's previously issued access token with `401`.
3. **`backend/tests/core/test_oauth.py`:**
   - After password change, a previously issued JWT access token is rejected with `401` on `OAuthConsentView` (`/api/v1/oauth/consent/`).
4. **`backend/tests/core/test_auth.py`:**
   - `SignupVerifyView` issues tokens containing `sah` that authenticate protected endpoints and refresh cleanly.

### New / Updated Frontend Tests (Vitest)
- Add/update `PasswordSettingsPage` test (and ensure its path is listed in `frontend/vitest.whitelist.json`):
  - Verify successful password update clears local tokens and navigates to `/login` without issuing `POST /api/v1/logout/`.

### Verification Commands
```bash
# Backend targeted pytest suite
COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend pytest -q tests/core/test_views.py tests/core/test_auth.py tests/core/test_admin_views.py tests/core/test_oauth.py

# Verify OpenAPI schema generates with zero authentication extension warnings
COMPOSE_PROJECT_NAME=coneshare docker-compose exec backend python manage.py spectacular --validate --fail-on-warn --file /tmp/schema.yml

# Frontend targeted Vitest suite
COMPOSE_PROJECT_NAME=coneshare docker-compose exec frontend npx vitest run src/tests/pages/PasswordSettingsPage.test.jsx

# Static type check (optional)
make lint.type TARGET="core/tokens.py core/authentication.py core/services.py"
```

---

## 6. Implementation Checklist

- [x] Add `SESSION_AUTH_HASH_CLAIM`, `get_user_session_auth_hash`, and `ConeshareRefreshToken` in `backend/core/tokens.py`.
- [x] Add `SessionBoundJWTAuthentication` and `SessionBoundJWTScheme` in `backend/core/authentication.py`.
- [x] Add `SessionBoundTokenObtainPairSerializer` and `SessionBoundTokenRefreshSerializer` in `backend/core/serializers.py`.
- [x] Update `DEFAULT_AUTHENTICATION_CLASSES` and `SIMPLE_JWT` serializer settings in `backend/backend/settings.py`.
- [x] Update `SignupVerifyView.post` and wrap `SetPasswordView.post` in `transaction.atomic()` in `backend/core/views.py`.
- [x] Update `OAuthConsentView.authentication_classes` in `backend/core/oauth_views.py`.
- [x] Add `authService.clearTokens()`, `UserProvider` `skipServerLogout` support, and update `PasswordSettingsPage.jsx`.
- [x] Update `_jwt_client` in `backend/tests/core/test_oauth.py` and add backend + frontend regression tests.
- [x] Run targeted pytest, Vitest, and OpenAPI schema validation.
