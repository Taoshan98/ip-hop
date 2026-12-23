from collections import defaultdict
import re
import time
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status, Response, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from app.db.base import SessionLocal
from app.models import User
from app.schemas import auth as schemas
from app.core import security

router = APIRouter()

# Keep this for Swagger UI support, but make it optional
oauth2_scheme_header = OAuth2PasswordBearer(tokenUrl="api/v1/auth/token", auto_error=False)

# Simple in-memory per-IP login rate limiter (sliding 60s window)
LOGIN_MAX_ATTEMPTS = 10
LOGIN_WINDOW_SECONDS = 60
_failed_login_attempts: dict[str, list[float]] = defaultdict(list)


def reset_login_rate_limits() -> None:
    """Clear recorded failed login attempts (used by tests)."""
    _failed_login_attempts.clear()


def _get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _prune_attempts(client_ip: str, now: float) -> list[float]:
    cutoff = now - LOGIN_WINDOW_SECONDS
    recent = [ts for ts in _failed_login_attempts.get(client_ip, []) if ts > cutoff]
    if recent:
        _failed_login_attempts[client_ip] = recent
    else:
        _failed_login_attempts.pop(client_ip, None)
    return recent


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def get_token(request: Request, token_header: Optional[str] = Depends(oauth2_scheme_header)):
    # 1. Try Cookie
    token = request.cookies.get("access_token")
    if token:
        return token
    # 2. Try Header
    if token_header:
        return token_header
    # 3. Fail
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(token: str = Depends(get_token), db: Session = Depends(get_db)) -> User:
    """Validate JWT signature/expiration and resolve the authenticated user."""
    payload = security.decode_access_token(token)
    if not payload or not payload.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    username: str = payload["sub"]
    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


# Enforce real JWT validation for any legacy consumer importing oauth2_scheme
oauth2_scheme = get_current_user


def validate_password(password: str) -> bool:
    """
    Validates password complexity:
    - At least 8 characters
    - At least 1 uppercase
    - At least 1 special char
    - At least 2 numbers
    """
    if len(password) < 8: return False
    if not re.search(r"[A-Z]", password): return False
    if not re.search(r"[!@#$%^&*(),.?\":{}|<>]", password): return False
    if len(re.findall(r"\d", password)) < 2: return False
    return True


@router.post("/token", response_model=schemas.Token)
def login_for_access_token(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    client_ip = _get_client_ip(request)
    now = time.monotonic()
    recent = _prune_attempts(client_ip, now)
    if len(recent) >= LOGIN_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Try again later.",
        )

    user = db.query(User).filter(User.username == form_data.username).first()
    if not user or not security.verify_password(form_data.password, user.password_hash):
        _failed_login_attempts[client_ip].append(now)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    _failed_login_attempts.pop(client_ip, None)
    access_token = security.create_access_token(subject=user.username)

    # Set HttpOnly Cookie matching JWT expiry
    response.set_cookie(
        key="access_token",
        value=access_token,
        httponly=True,
        max_age=security.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        secure=security.COOKIE_SECURE,
    )

    return {"access_token": access_token, "token_type": "bearer"}


@router.post("/setup", response_model=schemas.User)
def setup_admin(setup_data: schemas.SetupRequest, db: Session = Depends(get_db)):
    """
    Creates the first admin user. Fails if any user already exists.
    """
    if db.query(User).count() > 0:
        raise HTTPException(status_code=400, detail="Setup already completed.")

    if not validate_password(setup_data.password):
        raise HTTPException(status_code=400, detail="Password does not meet complexity requirements.")

    hashed_password = security.get_password_hash(setup_data.password)
    new_user = User(
        username=setup_data.username,
        password_hash=hashed_password,
        role="admin"
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie("access_token")
    return {"message": "Logged out"}


@router.get("/me", response_model=schemas.User)
def read_users_me(current_user: User = Depends(get_current_user)):
    return current_user
