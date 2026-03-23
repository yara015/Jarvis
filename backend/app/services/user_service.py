"""User service: CRUD and business logic for users."""

from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate


class UserService:
    """Service layer for user operations."""

    @staticmethod
    def get_by_id(db: Session, user_id: int) -> User | None:
        return db.query(User).filter(User.id == user_id).first()

    @staticmethod
    def get_by_username(db: Session, username: str) -> User | None:
        return db.query(User).filter(User.username == username).first()

    @staticmethod
    def get_by_email(db: Session, email: str) -> User | None:
        return db.query(User).filter(User.email == email).first()

    @staticmethod
    def get_many(db: Session, skip: int = 0, limit: int = 100) -> list[User]:
        return db.query(User).offset(skip).limit(limit).all()

    @staticmethod
    def authenticate(db: Session, username: str, plain_password: str) -> User | None:
        """Return user if username and password are valid, else None."""
        user = UserService.get_by_username(db, username)
        if not user or not verify_password(plain_password, user.password):
            return None
        return user

    @staticmethod
    def create(db: Session, payload: UserCreate) -> User:
        hashed = hash_password(payload.password)
        user = User(
            username=payload.username,
            email=payload.email,
            password=hashed,
            employee_id=payload.employee_id,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def update(db: Session, user_id: int, payload: UserUpdate) -> User | None:
        user = UserService.get_by_id(db, user_id)
        if not user:
            return None
        if payload.username is not None:
            user.username = payload.username
        if payload.email is not None:
            user.email = payload.email
        if payload.password is not None:
            user.password = hash_password(payload.password)
        if payload.employee_id is not None:
            user.employee_id = payload.employee_id
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def delete(db: Session, user_id: int) -> bool:
        user = UserService.get_by_id(db, user_id)
        if not user:
            return False
        db.delete(user)
        db.commit()
        return True
