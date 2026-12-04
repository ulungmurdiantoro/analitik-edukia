"""Konfigurasi Superset untuk gudang analitik Edukia. Rahasia dibaca dari env (.env, lihat .env.example)."""

import os
from urllib.parse import quote_plus

SECRET_KEY = os.environ["SUPERSET_SECRET_KEY"]

# Metadata Superset (pengguna, chart, dashboard) di database `superset` pada server Postgres yang sama dengan gudang.
SQLALCHEMY_DATABASE_URI = (
    f"postgresql+psycopg2://superset:{quote_plus(os.environ['SUPERSET_DB_PASSWORD'])}@gudang-db:5432/superset"
)

REDIS_URL = "redis://redis:6379"
CACHE_CONFIG = {
    "CACHE_TYPE": "RedisCache",
    "CACHE_DEFAULT_TIMEOUT": 3600,
    "CACHE_KEY_PREFIX": "superset_",
    "CACHE_REDIS_URL": f"{REDIS_URL}/0",
}
# Gudang diperbarui sekali sehari, jadi hasil query boleh di-cache lama.
DATA_CACHE_CONFIG = {**CACHE_CONFIG, "CACHE_KEY_PREFIX": "superset_data_", "CACHE_DEFAULT_TIMEOUT": 6 * 3600}
FILTER_STATE_CACHE_CONFIG = {**CACHE_CONFIG, "CACHE_KEY_PREFIX": "superset_filter_", "CACHE_DEFAULT_TIMEOUT": 7 * 86400}
EXPLORE_FORM_DATA_CACHE_CONFIG = {**CACHE_CONFIG, "CACHE_KEY_PREFIX": "superset_explore_", "CACHE_DEFAULT_TIMEOUT": 7 * 86400}
RATELIMIT_STORAGE_URI = f"{REDIS_URL}/2"

# Hanya database yang aman (tidak SQLite di disk server Superset).
PREVENT_UNSAFE_DB_CONNECTIONS = True
ROW_LIMIT = 50000
SQL_MAX_ROW = 100000

FEATURE_FLAGS = {
    "DASHBOARD_RBAC": True,          # akses dashboard per peran (mis. Integritas hanya untuk admin)
}

# Di belakang reverse proxy HTTPS: set SUPERSET_HTTPS=1 supaya cookie sesi hanya lewat HTTPS.
if os.environ.get("SUPERSET_HTTPS") == "1":
    SESSION_COOKIE_SECURE = True
    ENABLE_PROXY_FIX = True
