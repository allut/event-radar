"""TOTP step-up: a write that needs a fresh authenticator code on top of the
admin session, so a stolen admin cookie alone can't make it."""

from fastapi import HTTPException, Request, status

from app.auth.admin_lockout import (
    check_admin_lockout,
    clear_admin_auth_failure,
    record_admin_auth_failure,
)
from app.auth.totp import check_totp_code, record_totp_step
from app.auth.utils import require_configured_secret
from app.config import settings
from app.constants.auth import ERROR_ADMIN_STEP_UP_REJECTED
from app.constants.security import FEATURE_ADMIN_TOTP, SETTING_NAME_ADMIN_TOTP_SECRET
from app.rate_limit import client_key


def require_admin_step_up(request: Request, code: str | None) -> None:
    """Accept `code` and burn it, or raise 403. Call it last, once nothing else
    can refuse the write: it shares the sign-in replay state, so a code passes
    once. A wrong code counts towards the sign-in lockout.

    403 rather than 401, which the console reads as an expired session."""
    if not require_configured_secret(
        settings.ADMIN_TOTP_SECRET,
        feature=FEATURE_ADMIN_TOTP,
        setting_name=SETTING_NAME_ADMIN_TOTP_SECRET,
        app_env=settings.APP_ENV,
        allow_insecure_dev=settings.ALLOW_INSECURE_DEV,
    ):
        return
    key = client_key(request)
    now = check_admin_lockout(key)
    step = check_totp_code(settings.ADMIN_TOTP_SECRET, code or "")
    if step is None:
        if code:
            record_admin_auth_failure(key, now, username=None)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=ERROR_ADMIN_STEP_UP_REJECTED,
        )
    # No await since the check, so two requests can't both pass on one code.
    record_totp_step(step)
    clear_admin_auth_failure(key)
