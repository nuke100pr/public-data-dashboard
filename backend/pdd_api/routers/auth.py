"""Registration, login, token refresh (rotating), logout, account deletion."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pdd_core.config import get_settings
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import current_user
from ..models import User, UserSession
from ..security import create_access_token, hash_password, hash_token, new_refresh_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])
REFRESH_COOKIE = "pdd_refresh"


class Register(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    display_name: str | None = Field(None, max_length=80)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


def _issue(db: Session, user: User, response: Response) -> dict:
    s = get_settings()
    token, digest = new_refresh_token()
    db.add(UserSession(session_id=uuid.uuid4(), user_id=user.user_id, refresh_token_hash=digest,
                       expires_at=datetime.now(UTC) + timedelta(days=s.refresh_token_days)))
    response.set_cookie(REFRESH_COOKIE, token, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.refresh_token_days * 86400, path="/api/v1/auth")
    return {"access_token": create_access_token(user.user_id, user.role), "token_type": "bearer",
            "expires_in": s.access_token_minutes * 60,
            "user": {"user_id": user.user_id, "email": user.email, "display_name": user.display_name,
                     "role": user.role}}


@router.post("/register", status_code=201)
def register(body: Register, response: Response, db: Session = Depends(get_db)):
    if db.scalar(select(User).where(User.email == body.email.lower())):
        raise HTTPException(409, "An account with this e-mail already exists")
    role = "admin" if body.email.lower() in get_settings().admin_email_set else "user"
    user = User(email=body.email.lower(), password_hash=hash_password(body.password),
                display_name=body.display_name, role=role, preferences={})
    db.add(user)
    db.flush()
    return _issue(db, user, response)


@router.post("/login")
def login(body: Login, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    # Same error for unknown e-mail and wrong password (no account enumeration).
    if not user or not verify_password(body.password, user.password_hash) or not user.is_active or user.deleted_at:
        raise HTTPException(401, "Incorrect e-mail or password")
    user.last_login_at = datetime.now(UTC)
    return _issue(db, user, response)


@router.post("/refresh")
def refresh(response: Response, db: Session = Depends(get_db), pdd_refresh: str | None = Cookie(None)):
    if not pdd_refresh:
        raise HTTPException(401, "No refresh token")
    sess = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_token(pdd_refresh)))
    if not sess or sess.revoked_at or sess.expires_at < datetime.now(UTC):
        raise HTTPException(401, "Refresh token is invalid or expired")
    sess.revoked_at = datetime.now(UTC)          # rotation: each refresh token works once
    user = db.get(User, sess.user_id)
    if not user or not user.is_active:
        raise HTTPException(401, "Account is not active")
    return _issue(db, user, response)


@router.post("/logout", status_code=204)
def logout(response: Response, db: Session = Depends(get_db), pdd_refresh: str | None = Cookie(None)):
    if pdd_refresh:
        sess = db.scalar(select(UserSession).where(UserSession.refresh_token_hash == hash_token(pdd_refresh)))
        if sess:
            sess.revoked_at = datetime.now(UTC)
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@router.get("/me")
def me(user: User = Depends(current_user)):
    return {"user_id": user.user_id, "email": user.email, "display_name": user.display_name, "role": user.role,
            "preferences": user.preferences}


class Preferences(BaseModel):
    preferences: dict = Field(default_factory=dict)


@router.put("/me/preferences")
def set_preferences(body: Preferences, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if len(str(body.preferences)) > 4000:
        raise HTTPException(422, "preferences too large")
    db.get(User, user.user_id).preferences = body.preferences
    return {"preferences": body.preferences}


@router.delete("/me", status_code=204)
def delete_account(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Soft delete now; purged with dashboards after 30 days by the retention job."""
    u = db.get(User, user.user_id)
    u.deleted_at, u.is_active = datetime.now(UTC), False
    for s in db.scalars(select(UserSession).where(UserSession.user_id == u.user_id)):
        s.revoked_at = datetime.now(UTC)
