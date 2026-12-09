import os
import secrets


class Settings:
    mongo_url = os.getenv("MONGO_URL", "mongodb://localhost:27017")
    db_name = os.getenv("DB_NAME", "migration")
    # No built-in default secret: an unset JWT_SECRET gets a random one per process,
    # which is fine for local runs and forces a real value in production.
    jwt_secret = os.getenv("JWT_SECRET") or secrets.token_hex(32)
    access_minutes = int(os.getenv("ACCESS_MINUTES", "30"))
    refresh_days = int(os.getenv("REFRESH_DAYS", "14"))
    pairing_seconds = int(os.getenv("PAIRING_SECONDS", "300"))
    pairing_max_failures = int(os.getenv("PAIRING_MAX_FAILURES", "5"))
    default_chunk_size = 8 * 1024 * 1024
    min_chunk_size = 1 * 1024 * 1024
    max_chunk_size = 64 * 1024 * 1024
    stale_days = int(os.getenv("STALE_DAYS", "730"))
    large_bytes = int(os.getenv("LARGE_BYTES", str(1024**3)))
    max_file_attempts = 3
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    agent_model = os.getenv("AGENT_MODEL", "claude-sonnet-5-5")


settings = Settings()
