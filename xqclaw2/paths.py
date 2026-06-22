from __future__ import annotations

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = PROJECT_ROOT / ".xueqiu"
STATE_FILE = STATE_DIR / "storage_state.json"
DATA_DIR = STATE_DIR / "data"
DB_FILE = DATA_DIR / "xqclaw2.sqlite3"
CONFIG_FILE = STATE_DIR / "config.toml"
PROJECT_ENV_FILE = PROJECT_ROOT / ".env"
STATE_ENV_FILE = STATE_DIR / ".env"
SUMMARY_DIR = STATE_DIR / "summaries"
XUEQIU_HOME = "https://xueqiu.com/"
