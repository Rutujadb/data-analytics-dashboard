from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Feature flags
    enable_auth: bool = Field(default=False, description="Protect dashboard/API endpoints with JWT auth")

    # JWT
    jwt_secret: str = Field(default="change_me", description="JWT signing secret (override in .env)")
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=60 * 24)

    # Simple admin credential for v1 (optional)
    admin_username: str = Field(default="admin")
    admin_password: str = Field(default="admin")

    # Database
    database_url: str = Field(
        default="sqlite:///./employee_analytics.db",
        description="SQLAlchemy database URL. Use postgres in production.",
    )

    # Data processing
    anomaly_z_threshold: float = Field(default=2.5, ge=0.0)
    upload_max_bytes: int = Field(default=50 * 1024 * 1024, description="Max upload size (50MB per SRS)")

    # API pagination
    default_page_size: int = Field(default=50, ge=1)
    max_page_size: int = Field(default=500, ge=1)

    # CORS
    cors_origins: List[str] = Field(default_factory=lambda: ["*"])


settings = Settings()

