from __future__ import annotations

import datetime as dt

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from .api.routes import router as api_router
from .core.config import settings
from .core.security import hash_password
from .db import Base, engine
from .models import User


app = FastAPI(title="Employee Data Analytics Dashboard", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(api_router)


@app.on_event("startup")
def on_startup() -> None:
    # Create tables (simple approach for local dev / MVP).
    Base.metadata.create_all(bind=engine)

    if settings.enable_auth:
        with engine.connect() as conn:
            count = conn.execute(text("SELECT COUNT(*) AS c FROM users")).scalar_one()
        if count == 0:
            # Seed a default admin user.
            # Credentials are configured via .env (ADMIN_USERNAME / ADMIN_PASSWORD).
            admin = User(
                username=settings.admin_username,
                password_hash=hash_password(settings.admin_password),
            )
            # Use ORM session-less insert.
            with engine.begin() as conn:
                conn.execute(
                    User.__table__.insert().values(username=admin.username, password_hash=admin.password_hash)
                )


@app.get("/")
def root() -> dict[str, str]:
    return {"status": "ok", "service": "employee-data-analytics-dashboard", "version": "1.0"}

