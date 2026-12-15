import os
import platform
from typing import Optional
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "CrossPanel"
    VERSION: str = "1.0.3"
    API_PREFIX: str = "/api"
    SECRET_KEY: str = "crosspanel-secret-dev-key-change-in-prod"
    APP_ENV: str = "production"
    DEBUG: bool = False
    SHOW_DEMO_ACCOUNTS: Optional[bool] = None
    
    # Storage
    DATA_DIR: str = os.path.abspath("./data")
    PROJECTS_DIR: str = os.path.abspath("./data/projects")
    PLAYBOOKS_DIR: str = os.path.abspath("./data/playbooks")
    
    # Database
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        f"sqlite+aiosqlite:///{os.path.abspath('./data/crosspanel.db')}"
        if os.path.exists(os.path.abspath("./data"))
        else "sqlite+aiosqlite:///./crosspanel.db"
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
