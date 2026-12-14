from fastapi import APIRouter, Depends, HTTPException, Header, Request, Security, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials, APIKeyHeader
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from datetime import datetime

from app.db.database import get_db
from app.models.user import User, ApiToken, AuthSession
from app.services.auth_service import AuthService
from app.services.totp_service import (
    build_otpauth_uri,
    format_secret_human,
    generate_qr_svg_data_uri,
    generate_totp_secret,
    verify_totp_code,
)

router = APIRouter(prefix="/auth", tags=["Authentication & Security"])

class LoginRequest(BaseModel):
    username: str
    password: str
    otp_code: Optional[str] = None

class VerifyLogin2FARequest(BaseModel):
    temp_token: str
    code: str

class Verify2FARequest(BaseModel):
    code: str

class Disable2FARequest(BaseModel):
    password: Optional[str] = None
    code: Optional[str] = None

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str
    confirm_password: Optional[str] = None

class UpdateProfileRequest(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None
    avatar: Optional[str] = None

class CreateTokenRequest(BaseModel):
    name: str

class Toggle2FARequest(BaseModel):
    enabled: bool
    code: Optional[str] = None


bearer_scheme = HTTPBearer(auto_error=False, description="JWT Bearer Token from /api/auth/login")
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False, description="CrossPanel API Token")


async def _authenticate_api_token(raw_token: str, db: AsyncSession) -> Optional[User]:
    """Authenticate an active, non-revoked, non-expired CrossPanel API token."""
    candidate = (raw_token or "").strip()
    if not candidate:
        return None
    res = await db.execute(
        select(ApiToken).where(ApiToken.token == candidate, ApiToken.is_revoked == False)
    )
    api_token = res.scalar_one_or_none()
    if not api_token:
        return None
    if api_token.expires_at and api_token.expires_at <= datetime.utcnow():
        return None
    user = await db.get(User, api_token.user_id)
    if user and user.status == "active":
        api_token.last_used_at = datetime.utcnow()
        await db.commit()
        return user
    return None


async def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
    x_api_key: Optional[str] = Security(api_key_scheme),
    db: AsyncSession = Depends(get_db)
) -> User:
    """Strictly authenticate the user via JWT Bearer token or active API token."""
    if credentials and credentials.credentials:
        token = credentials.credentials.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        payload = AuthService.decode_jwt_token(token)
        if payload and "sub" in payload and payload.get("purpose") != "2fa_login":
            try:
                user_id = int(payload["sub"])
            except (TypeError, ValueError):
                user_id = None
            if user_id is not None:
                user = await db.get(User, user_id)
                if user and user.status == "active":
                    return user
        # Also allow CrossPanel API tokens (e.g. cp_live_...) sent via Authorization: Bearer
        api_user = await _authenticate_api_token(token, db)
        if api_user:
            return api_user

    if x_api_key:
        api_user = await _authenticate_api_token(x_api_key, db)
        if api_user:
            return api_user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Please sign in.",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_admin(user: User = Depends(get_current_user)) -> User:
    """Require Superadmin or Administrator role."""
    if (user.role or "").lower() not in ("superadmin", "administrator", "admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required for this action.",
        )
    return user


async def require_staff(user: User = Depends(get_current_user)) -> User:
    """Block SubAccount users from host-level infrastructure routers."""
    if (user.role or "").lower() == "subaccount":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This resource is restricted to panel staff accounts.",
        )
    return user


async def require_sub_account(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Restrict routes exclusively to active SubAccount users."""
    if (user.role or "").lower() != "subaccount":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This endpoint is exclusively for Sub-Account users.",
        )
    from app.models.settings import SubAccount

    sub_q = await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    sub = sub_q.scalar_one_or_none()
    if not sub:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Sub-account profile not found for this user.",
        )
    if not sub.enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This sub-account is currently suspended.",
        )
    return user


async def _finalize_login_session(user: User, request: Request, db: AsyncSession) -> Dict[str, Any]:
    # Auto-sync SubAccount role if email belongs to a sub_accounts record
    from app.models.settings import SubAccount
    sub_res = await db.execute(select(SubAccount).where(SubAccount.email == user.email.lower()))
    if sub_res.scalar_one_or_none() and (user.role or "").lower() not in ("superadmin", "administrator"):
        user.role = "SubAccount"

    user.last_login = datetime.utcnow()
    token = AuthService.create_jwt_token(user)

    client_ip = request.client.host if request.client else "127.0.0.1"
    user_agent = request.headers.get("user-agent", "Browser")[:250]
    decoded = AuthService.decode_jwt_token(token) or {}
    session_record = AuthSession(
        user_id=user.id,
        token_jti=decoded.get("jti", ""),
        ip_address=client_ip,
        user_agent=user_agent,
        last_active=datetime.utcnow(),
        is_active=True
    )
    db.add(session_record)
    await db.commit()

    return {
        "success": True,
        "requires_2fa": False,
        "access_token": token,
        "token_type": "bearer",
        "user": user.to_dict()
    }


@router.post("/login")
async def login(req: LoginRequest, request: Request, db: AsyncSession = Depends(get_db)):
    # Find user by username or email
    stmt = select(User).where((User.username == req.username) | (User.email == req.username))
    result = await db.execute(stmt)
    user = result.scalars().first()

    if not user or not AuthService.verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid username or password")

    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled. Contact system administrator.")

    # Enforce 2FA when enabled and configured with a TOTP secret
    if user.two_factor_enabled and user.two_factor_secret:
        if not req.otp_code:
            temp_token = AuthService.create_2fa_temp_token(user)
            return {
                "success": True,
                "requires_2fa": True,
                "temp_token": temp_token,
                "username": user.username,
                "display_name": user.display_name or user.username,
                "message": "Enter the 6-digit code from your authenticator app.",
            }
        if not verify_totp_code(user.two_factor_secret, req.otp_code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid 2FA verification code. Please check your authenticator app and try again.",
            )

    return await _finalize_login_session(user, request, db)


@router.post("/login/verify-2fa")
async def verify_login_2fa(req: VerifyLogin2FARequest, request: Request, db: AsyncSession = Depends(get_db)):
    payload = AuthService.decode_jwt_token((req.temp_token or "").strip())
    if not payload or payload.get("purpose") != "2fa_login" or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="2FA verification session expired. Please sign in with your password again.",
        )

    try:
        user_id = int(payload["sub"])
    except (TypeError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA token.")

    user = await db.get(User, user_id)
    if not user or user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is not active.")

    if not user.two_factor_secret or not verify_totp_code(user.two_factor_secret, req.code):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid 6-digit authenticator code. Please try again.",
        )

    return await _finalize_login_session(user, request, db)


@router.get("/me")
async def get_me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    # Count tokens
    tokens_res = await db.execute(select(ApiToken).where(ApiToken.user_id == user.id, ApiToken.is_revoked == False))
    active_tokens = len(tokens_res.scalars().all())

    # Get recent sessions
    sess_res = await db.execute(select(AuthSession).where(AuthSession.user_id == user.id).order_by(AuthSession.last_active.desc()).limit(5))
    sessions = [s.to_dict() for s in sess_res.scalars().all()]

    return {
        "user": user.to_dict(),
        "active_tokens_count": active_tokens,
        "sessions": sessions
    }


@router.post("/change-password")
async def change_password(
    req: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if not req.current_password or not req.new_password:
        raise HTTPException(status_code=400, detail="Current password and new password are required.")

    if req.confirm_password and req.new_password != req.confirm_password:
        raise HTTPException(status_code=400, detail="New passwords do not match.")

    if req.current_password == req.new_password:
        raise HTTPException(status_code=400, detail="New password must be different from current password.")

    if not AuthService.verify_password(req.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password verification failed.")

    user.password_hash = AuthService.hash_password(req.new_password)
    user.updated_at = datetime.utcnow()
    await db.commit()

    return {
        "success": True,
        "message": "Password changed successfully."
    }


@router.put("/profile")
async def update_profile(
    req: UpdateProfileRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if req.display_name is not None:
        user.display_name = req.display_name
    if req.email is not None and str(req.email) != user.email:
        # A sub-account is found by its email, so changing it would switch to someone else's resources.
        if (user.role or "").lower() == "subaccount":
            raise HTTPException(status_code=403, detail="Ask your administrator to change your email address.")
        # Check uniqueness
        existing = await db.execute(select(User).where(User.email == str(req.email), User.id != user.id))
        if existing.scalars().first():
            raise HTTPException(status_code=400, detail="Email is already in use by another account.")
        user.email = str(req.email)
    if req.avatar is not None:
        user.avatar = req.avatar

    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)

    return {
        "success": True,
        "message": "Profile updated successfully.",
        "user": user.to_dict()
    }


@router.get("/tokens")
async def list_tokens(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(ApiToken).where(ApiToken.user_id == user.id, ApiToken.is_revoked == False).order_by(ApiToken.created_at.desc()))
    return [t.to_dict() for t in result.scalars().all()]


@router.post("/tokens")
async def create_token(
    req: CreateTokenRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    raw_token = AuthService.generate_api_key("cp_live_")
    token_model = ApiToken(
        user_id=user.id,
        name=req.name.strip() or "Default API Token",
        token=raw_token,
        prefix="cp_live_",
        created_at=datetime.utcnow()
    )
    db.add(token_model)
    await db.commit()
    await db.refresh(token_model)

    return {
        "success": True,
        "message": "API Token created. Copy this token now as it will not be displayed again.",
        "token": raw_token,
        "id": token_model.id,
        "name": token_model.name
    }


@router.delete("/tokens/{token_id}")
async def revoke_token(
    token_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    token = await db.get(ApiToken, token_id)
    if not token or token.user_id != user.id:
        raise HTTPException(status_code=404, detail="Token not found")

    token.is_revoked = True
    await db.commit()

    return {"success": True, "message": "API token revoked successfully."}


@router.post("/2fa/setup")
async def setup_2fa(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Generate a new RFC 6238 TOTP secret and offline QR code for the signed-in account."""
    secret = generate_totp_secret()
    user.two_factor_secret = secret
    user.updated_at = datetime.utcnow()
    await db.commit()

    account_label = user.email or user.username
    otpauth_url = build_otpauth_uri(secret, account_label, issuer="CrossPanel")
    qr_svg_data_uri = generate_qr_svg_data_uri(otpauth_url)

    return {
        "success": True,
        "secret": secret,
        "secret_formatted": format_secret_human(secret),
        "otpauth_url": otpauth_url,
        "qr_svg_data_uri": qr_svg_data_uri,
        "issuer": "CrossPanel",
        "account": account_label,
        "two_factor_enabled": bool(user.two_factor_enabled),
    }


@router.post("/2fa/verify")
async def verify_2fa_enrollment(
    req: Verify2FARequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Verify the 6-digit authenticator code and activate 2FA on the signed-in account."""
    if not user.two_factor_secret:
        raise HTTPException(status_code=400, detail="2FA setup has not been initiated. Generate a QR code first.")
    if not verify_totp_code(user.two_factor_secret, req.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit code. Check your authenticator app clock and try again.")

    user.two_factor_enabled = True
    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)

    return {
        "success": True,
        "two_factor_enabled": True,
        "user": user.to_dict(),
        "message": "Two-factor authentication is now enabled. You will be asked for a 6-digit code at login.",
    }


@router.post("/2fa/disable")
async def disable_2fa(
    req: Disable2FARequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Disable 2FA after verifying either a valid 6-digit TOTP code or the account password."""
    verified = False
    if req.code and user.two_factor_secret and verify_totp_code(user.two_factor_secret, req.code):
        verified = True
    elif req.password and AuthService.verify_password(req.password, user.password_hash):
        verified = True
    elif not user.two_factor_secret:
        verified = True

    if not verified:
        raise HTTPException(
            status_code=400,
            detail="Please confirm with your current password or a valid 6-digit authenticator code to disable 2FA.",
        )

    user.two_factor_enabled = False
    user.two_factor_secret = None
    user.updated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(user)

    return {
        "success": True,
        "two_factor_enabled": False,
        "user": user.to_dict(),
        "message": "Two-factor authentication has been disabled.",
    }


@router.post("/2fa/toggle")
async def toggle_2fa(
    req: Toggle2FARequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    if not req.enabled:
        user.two_factor_enabled = False
        user.two_factor_secret = None
        await db.commit()
        return {
            "success": True,
            "two_factor_enabled": False,
            "message": "Two-factor authentication has been disabled."
        }

    if not user.two_factor_secret or not req.code:
        raise HTTPException(
            status_code=400,
            detail="Scan the QR code via /api/auth/2fa/setup and verify a 6-digit authenticator code to enable 2FA.",
        )
    if not verify_totp_code(user.two_factor_secret, req.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit authenticator code.")

    user.two_factor_enabled = True
    await db.commit()
    return {
        "success": True,
        "two_factor_enabled": True,
        "message": "Two-factor authentication has been enabled."
    }


@router.get("/sessions")
async def list_sessions(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(AuthSession).where(AuthSession.user_id == user.id).order_by(AuthSession.last_active.desc()).limit(10))
    return [s.to_dict() for s in result.scalars().all()]
