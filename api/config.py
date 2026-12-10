import os


class Settings:
    DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./kitchen_vision.db")
    API_KEY = os.getenv("API_KEY", "dev-key")
    ALLOW_DEV_API_KEY = os.getenv("ALLOW_DEV_API_KEY", "true").lower() in ("1", "true", "yes")
    JWT_SECRET = os.getenv("JWT_SECRET", "dev-secret")
    TOKEN_TTL_SECONDS = int(os.getenv("TOKEN_TTL_SECONDS", "900"))
    EVIDENCE_URL_TTL_SECONDS = int(os.getenv("EVIDENCE_URL_TTL_SECONDS", "300"))
    EVIDENCE_DIR = os.getenv("EVIDENCE_DIR", "data/snapshots")
    LOGIN_RATE_LIMIT_PER_MIN = int(os.getenv("LOGIN_RATE_LIMIT_PER_MIN", "30"))
    COUNT_BUCKET_MINUTES = int(os.getenv("COUNT_BUCKET_MINUTES", "15"))
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ORIGINS", "").split(",")
        if origin.strip()
    ]


settings = Settings()
