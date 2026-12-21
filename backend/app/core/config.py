import os
import platform
from typing import Optional
from pydantic_settings import BaseSettings

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_DEFAULT_DATA_DIR = os.path.abspath(os.getenv("DATA_DIR", os.path.join(_BACKEND_ROOT, "data")))


class Settings(BaseSettings):
    PROJECT_NAME: str = "CrossPanel"
    VERSION: str = "1.0.6"
    API_PREFIX: str = "/api"
    SECRET_KEY: str = "crosspanel-secret-dev-key-change-in-prod"
    APP_ENV: str = "production"
    DEBUG: bool = False
    SHOW_DEMO_ACCOUNTS: Optional[bool] = None
    
    # Storage (anchored to backend/data so CLI & server always share the same DB regardless of cwd)
    DATA_DIR: str = _DEFAULT_DATA_DIR
    PROJECTS_DIR: str = os.path.abspath(os.getenv("PROJECTS_DIR", os.path.join(_DEFAULT_DATA_DIR, "projects")))
    PLAYBOOKS_DIR: str = os.path.abspath(os.getenv("PLAYBOOKS_DIR", os.path.join(_DEFAULT_DATA_DIR, "playbooks")))
    
    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{os.path.join(_DEFAULT_DATA_DIR, 'crosspanel.db')}",
    )
    
    # OS detection: 'windows', 'linux', 'mac', or 'auto'
    HOST_OS: str = (
        "windows"
        if platform.system().lower() == "windows"
        else ("mac" if platform.system().lower() == "darwin" else "linux")
    )
    TARGET_OS: str = "auto"
    
    # Security & Features
    TERMINAL_ENABLED: bool = True
    PHPMYADMIN_PORT: int = 888
    HOST: str = "0.0.0.0"
    PORT: int = 8000

    @property
    def is_dev_mode(self) -> bool:
        return bool(self.DEBUG) or (self.APP_ENV or "").strip().lower() in ("dev", "development", "local")

    @property
    def show_demo_accounts(self) -> bool:
        if self.SHOW_DEMO_ACCOUNTS is not None:
            return bool(self.SHOW_DEMO_ACCOUNTS)
        return self.is_dev_mode

    class Config:
        env_file = ("../.env", ".env")
        extra = "allow"

settings = Settings()
os.makedirs(settings.DATA_DIR, exist_ok=True)
os.makedirs(settings.PROJECTS_DIR, exist_ok=True)
os.makedirs(settings.PLAYBOOKS_DIR, exist_ok=True)
