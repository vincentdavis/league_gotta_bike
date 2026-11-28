"""Authentication router for mobile API.

Provides endpoints for login, token refresh, logout, and user profile.
"""

import logfire
from allauth.account.adapter import get_adapter as get_account_adapter
from allauth.core import context as allauth_context
from allauth.mfa.base.forms import AuthenticateForm
from allauth.mfa.models import Authenticator
from allauth.mfa.utils import is_mfa_enabled
from ninja import Router
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.http import HttpRequest

from ..schemas import (
    LoginSchema,
    TokenResponseSchema,
    RefreshTokenSchema,
    UserProfileSchema,
    ErrorSchema,
)
from ..jwt_utils import generate_tokens, verify_refresh_token, generate_access_token
from ..auth import JWTAuth

User = get_user_model()

router = Router(tags=["Authentication"])


# Authenticator types that can be checked with a typed code. WebAuthn (passkeys,
# security keys) needs a browser ceremony and cannot be used here.
CODE_AUTHENTICATOR_TYPES = [Authenticator.Type.TOTP, Authenticator.Type.RECOVERY_CODES]


def _authenticate_password(request: HttpRequest, username: str, password: str):
    """Check the password through allauth so the web login's rate limits apply.

    allauth's ``login_failed`` limit (10 failures a minute per IP, 5 per 5
    minutes per username by default) is shared with the web login form, so the
    mobile API is not a way around it.

    Returns the user, or None for bad credentials. Raises ValidationError when
    the rate limit is hit.
    """
    with allauth_context.request_context(request):
        return get_account_adapter(request).authenticate(request, username=username, password=password)


def _verify_mfa_code(request: HttpRequest, user, code: str) -> bool:
    """Validate a TOTP or recovery code with allauth's own MFA form.

    The form rate limits wrong codes per user, rejects a TOTP code that was
    already used, and marks a recovery code as spent. Raises ValidationError
    when the rate limit is hit; returns False for a wrong code.
    """
    with allauth_context.request_context(request):
        form = AuthenticateForm(data={"code": code}, user=user)
        if form.is_valid():
            # Record the use without allauth's session bookkeeping: the mobile
            # API is stateless and should not start a session.
            form.authenticator.record_usage()
            return True
        errors = form.errors.as_data().get("code", [])
        if any(e.code == "too_many_login_attempts" for e in errors):
            raise ValidationError("Too many attempts", code="too_many_login_attempts")
        return False


@router.post("/login", response={200: TokenResponseSchema, 401: ErrorSchema, 429: ErrorSchema})
def login(request: HttpRequest, credentials: LoginSchema):
    """Authenticate user and return JWT tokens.

    Users with two-factor authentication must also send ``mfa_code``: a code
    from their authenticator app or one of their recovery codes. Without it the
    endpoint answers 401 with ``error: "mfa_required"`` so the app can ask for
    the code and send the same request again with it.

    Failed logins are rate limited the same way as the web login, and answer 429
    when the limit is hit.

    Args:
        request: HTTP request
        credentials: Username, password and, for MFA users, the MFA code

    Returns:
        JWT access and refresh tokens if successful, error otherwise
    """
    too_many = (
        429,
        {"error": "Too many attempts", "detail": "Too many failed login attempts. Try again later."},
    )

    try:
        user = _authenticate_password(request, credentials.username, credentials.password)
    except ValidationError:
        logfire.warn("Login rate limited", username=credentials.username)
        return too_many

    if user is None:
        logfire.warn(
            "Login failed - invalid credentials",
            username=credentials.username
        )
        return 401, {"error": "Invalid credentials", "detail": "Username or password is incorrect"}

    if not user.is_active:
        logfire.warn(
            "Login failed - inactive account",
            user_id=user.id,
            username=credentials.username
        )
        return 401, {"error": "Account inactive", "detail": "Your account has been deactivated"}

    # Check if email is verified (required by django-allauth settings)
    if not user.emailaddress_set.filter(verified=True).exists():
        logfire.warn(
            "Login failed - email not verified",
            user_id=user.id,
            username=credentials.username
        )
        return 401, {
            "error": "Email not verified",
            "detail": "Please verify your email address before logging in"
        }

    if is_mfa_enabled(user):
        if not is_mfa_enabled(user, types=CODE_AUTHENTICATOR_TYPES):
            logfire.warn("Login failed - MFA method not usable from the app", user_id=user.id)
            return 401, {
                "error": "mfa_unsupported",
                "detail": "Your account uses a security key or passkey, which the app cannot use. "
                "Add an authenticator app or recovery codes on the website.",
            }

        code = (credentials.mfa_code or "").strip()
        if not code:
            logfire.info("Login needs MFA code", user_id=user.id)
            return 401, {
                "error": "mfa_required",
                "detail": "Enter the code from your authenticator app, or a recovery code.",
            }

        try:
            code_ok = _verify_mfa_code(request, user, code)
        except ValidationError:
            logfire.warn("Login rate limited - MFA code", user_id=user.id)
            return too_many

        if not code_ok:
            logfire.warn("Login failed - invalid MFA code", user_id=user.id)
            return 401, {"error": "Invalid MFA code", "detail": "The code is incorrect or was already used."}

    tokens = generate_tokens(user)
    logfire.info(
        "User logged in successfully",
        user_id=user.id,
        username=user.username
    )

    return 200, {
        "access": tokens['access'],
        "refresh": tokens['refresh'],
        "token_type": "bearer"
    }


@router.post("/refresh", response={200: TokenResponseSchema, 401: ErrorSchema})
def refresh_token(request: HttpRequest, data: RefreshTokenSchema):
    """Refresh access token using refresh token.

    Args:
        request: HTTP request
        data: Refresh token

    Returns:
        New access and refresh tokens if successful, error otherwise
    """
    payload = verify_refresh_token(data.refresh)

    if not payload:
        logfire.warn("Token refresh failed - invalid refresh token")
        return 401, {"error": "Invalid refresh token"}

    user_id = payload.get('user_id')
    try:
        user = User.objects.get(id=user_id, is_active=True)
    except User.DoesNotExist:
        logfire.warn("Token refresh failed - user not found", user_id=user_id)
        return 401, {"error": "User not found or inactive"}

    # Generate new tokens
    tokens = generate_tokens(user)
    logfire.info("Tokens refreshed successfully", user_id=user.id)

    return 200, {
        "access": tokens['access'],
        "refresh": tokens['refresh'],
        "token_type": "bearer"
    }


@router.post("/logout", auth=JWTAuth(), response={200: dict, 401: ErrorSchema})
def logout(request: HttpRequest):
    """Logout user (invalidate token on client side).

    Note: For JWT tokens, logout is primarily client-side (delete token).
    In production, consider implementing a token blacklist for added security.

    Args:
        request: HTTP request with authenticated user

    Returns:
        Success message
    """
    logfire.info(
        "User logged out",
        user_id=request.user.id,
        username=request.user.username
    )
    return 200, {"message": "Logged out successfully"}


@router.get("/me", auth=JWTAuth(), response={200: UserProfileSchema, 401: ErrorSchema})
def get_current_user(request: HttpRequest):
    """Get current authenticated user profile.

    Args:
        request: HTTP request with authenticated user

    Returns:
        User profile data
    """
    user = request.user

    return 200, {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "first_name": user.first_name,
        "last_name": user.last_name,
        "phone_number": str(user.phone_number) if user.phone_number else None,
    }
