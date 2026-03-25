from collections.abc import Generator
from typing import Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .core.config import settings


class Base(DeclarativeBase):
    pass


def _create_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite"):
        # Needed for local SQLite usage with FastAPI thread model
        return create_engine(database_url, connect_args={"check_same_thread": False})
    return create_engine(database_url)


engine = _create_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

