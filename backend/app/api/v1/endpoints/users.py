"""User API endpoints."""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_db_session
from app.schemas.user import UserCreate, UserResponse, UserUpdate
from app.services.user_service import UserService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("", response_model=UserResponse)
def create_user(
    payload: UserCreate,
    db: Session = Depends(get_db_session),
) -> UserResponse:
    if UserService.get_by_username(db, payload.username):
        raise HTTPException(status_code=400, detail="Username already registered")
    if UserService.get_by_email(db, payload.email):
        raise HTTPException(status_code=400, detail="Email already registered")
    user = UserService.create(db, payload)
    logger.info("user_created | user_id=%s username=%s", user.id, user.username)
    return user


@router.get("", response_model=list[UserResponse])
def list_users(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db_session),
) -> list[UserResponse]:
    return UserService.get_many(db, skip=skip, limit=limit)


@router.get("/{user_id}", response_model=UserResponse)
def get_user(
    user_id: int,
    db: Session = Depends(get_db_session),
) -> UserResponse:
    user = UserService.get_by_id(db, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    return user


@router.patch("/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    payload: UserUpdate,
    db: Session = Depends(get_db_session),
) -> UserResponse:
    existing = UserService.get_by_id(db, user_id)
    if not existing:
        raise HTTPException(status_code=404, detail="User not found")
    if payload.username is not None:
        other = UserService.get_by_username(db, payload.username)
        if other and other.id != user_id:
            raise HTTPException(status_code=400, detail="Username already taken")
    if payload.email is not None:
        other = UserService.get_by_email(db, payload.email)
        if other and other.id != user_id:
            raise HTTPException(status_code=400, detail="Email already taken")
    user = UserService.update(db, user_id, payload)
    logger.info("user_updated | user_id=%s", user_id)
    return user


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    db: Session = Depends(get_db_session),
) -> None:
    if not UserService.delete(db, user_id):
        raise HTTPException(status_code=404, detail="User not found")
    logger.info("user_deleted | user_id=%s", user_id)
