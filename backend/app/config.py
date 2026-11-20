"""Settings read from the .env file at the repository root.

One typed object (``settings``) is imported everywhere, so no module reads
environment variables by itself.
"""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=REPO_ROOT / ".env", extra="ignore")

    mysql_host: str = "127.0.0.1"
    mysql_port: int = 3307
    mysql_database: str = "vehicle_rental"
    mysql_user: str = "rental"
    mysql_password: str = "rentalpass"
    mysql_root_password: str = "rootpass"
    mysql_test_database: str = "vehicle_rental_test"

    mongo_host: str = "127.0.0.1"
    mongo_port: int = 27018
    mongo_database: str = "vehicle_rental_logs"
    mongo_test_database: str = "vehicle_rental_logs_test"
    mongo_timeout_ms: int = 1500

    jwt_secret: str = "change-me-local-dev-secret-please-make-it-long"
    jwt_expire_minutes: int = 60

    api_port: int = 8000
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    scheduler_enabled: bool = True
    models_dir: str = "../models"
    log_level: str = "INFO"

    @property
    def models_path(self) -> Path:
        # models_dir is relative to the backend folder (where the app runs)
        p = Path(self.models_dir)
        return p if p.is_absolute() else (BACKEND_DIR / p).resolve()

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
