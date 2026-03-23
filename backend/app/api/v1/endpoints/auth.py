"""Auth API endpoints: register and sign-in."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.core.security import create_access_token
from app.schemas.auth import SignInRequest, Token
from app.schemas.user import UserCreate, UserResponse
from app.services.user_service import UserService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/register", response_model=UserResponse)
def register(
    payload: UserCreate,
    db: Session = Depends(get_db_session),
) -> UserResponse:
    if UserService.get_by_email(db, payload.email):
        logger.warning("register_failed | email already registered: %s", payload.email)
        raise HTTPException(status_code=400, detail="Email already registered")
    if UserService.get_by_username(db, payload.username):
        logger.warning("register_failed | username already registered: %s", payload.username)
        raise HTTPException(status_code=400, detail="Username already registered")
    user = UserService.create(db, payload)
    logger.info("register_ok | user_id=%s username=%s", user.id, user.username)
    return user


@router.post("/signin", response_model=Token)
def signin(
    payload: SignInRequest,
    db: Session = Depends(get_db_session),
) -> Token:
    user = UserService.authenticate(db, payload.username, payload.password)
    if not user:
        logger.warning("signin_failed | invalid credentials for username: %s", payload.username)
        raise HTTPException(
            status_code=401,
            detail="Invalid username or password",
        )
    access_token = create_access_token(subject=user.id)
    logger.info("signin_ok | user_id=%s username=%s", user.id, user.username)
    return Token(access_token=access_token, token_type="bearer")
