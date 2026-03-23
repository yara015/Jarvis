"""Auth schemas for login and JWT response."""

from pydantic import BaseModel


class SignInRequest(BaseModel):
    username: str
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
