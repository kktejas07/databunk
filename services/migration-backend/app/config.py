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
    login_max_failures = int(os.getenv("LOGIN_MAX_FAILURES", "8"))      # wrong passwords per email and caller within the window
    login_max_failures_total = int(os.getenv("LOGIN_MAX_FAILURES_TOTAL", "100"))   # the same per email, from all unknown places together
    login_max_failures_place = int(os.getenv("LOGIN_MAX_FAILURES_PLACE", "50"))     # from one unknown place, over all emails
    login_window_seconds = int(os.getenv("LOGIN_WINDOW_SECONDS", "900"))  # keep under one day: records expire then
    max_chunk_bytes = int(os.getenv("MAX_CHUNK_BYTES", str(64 * 1024 * 1024)))  # hard cap on one uploaded chunk
    pairing_max_failures = int(os.getenv("PAIRING_MAX_FAILURES", "5"))
    default_chunk_size = 8 * 1024 * 1024
    min_chunk_size = 1 * 1024 * 1024
    max_chunk_size = 64 * 1024 * 1024
    stale_days = int(os.getenv("STALE_DAYS", "730"))
    large_bytes = int(os.getenv("LARGE_BYTES", str(1024**3)))
    max_file_attempts = 3
    anthropic_api_key = os.getenv("ANTHROPIC_API_KEY", "")
    agent_model = os.getenv("AGENT_MODEL", "claude-sonnet-5-5")
    # Cloud sign-in (OAuth). Client secrets and the encryption key belong in the server's environment, never in the repo.
    google_client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    google_client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "")
    microsoft_client_id = os.getenv("MICROSOFT_CLIENT_ID", "")
    microsoft_client_secret = os.getenv("MICROSOFT_CLIENT_SECRET", "")
    dropbox_client_id = os.getenv("DROPBOX_CLIENT_ID", "")
    dropbox_client_secret = os.getenv("DROPBOX_CLIENT_SECRET", "")
    # AWS: the account this server runs in (customers trust it in their role) and the region used to call STS.
    aws_account_id = os.getenv("AWS_ACCOUNT_ID", "")
    aws_region = os.getenv("AWS_REGION", "us-east-1")
    # Servers (SFTP/WebDAV): by default addresses on private networks are refused, so a person cannot aim this server at its own network.
    allow_private_hosts = os.getenv("ALLOW_PRIVATE_HOSTS", "").lower() in ("1", "true", "yes")
    oauth_redirect_base = os.getenv("OAUTH_REDIRECT_BASE", "").rstrip("/")   # e.g. https://databunk-api.studentalumni.ai
    app_return_url = os.getenv("APP_RETURN_URL", "")                         # where to send the person after Google or Microsoft
    cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]            # web app origins, e.g. https://app.studentalumni.ai
    app_return_urls = [o.strip() for o in os.getenv("APP_RETURN_URLS", "").split(",") if o.strip()]       # exact addresses sign-in may return to (web app address, databunk://auth)
    # "invite": only people with an invitation link can create a workspace (docker-compose.yml sets this). "open": anyone can.
    signup = os.getenv("SIGNUP", "open").strip().lower()
    token_enc_key = os.getenv("TOKEN_ENC_KEY", "")                           # Fernet key: python -c "from cryptography.fernet import Fernet as F;print(F.generate_key().decode())"


settings = Settings()
