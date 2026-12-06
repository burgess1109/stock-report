"""預設路徑與常數。"""

from __future__ import annotations

import os
from pathlib import Path
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo("Asia/Taipei")

DEFAULT_CACHE_DIR = Path(".cache")
DEFAULT_REPORT_DIR = Path("reports")

# 證交所請求間隔下限（秒）；FinMind 只做禮貌性間隔
TWSE_MIN_INTERVAL = 3.0
FINMIND_MIN_INTERVAL = 0.5

HTTP_TIMEOUT = 20.0
RETRY_WAITS = (5.0, 15.0)


ENV_FILE = Path(".env")


def read_env_file(path: Path = ENV_FILE) -> dict[str, str]:
    """讀取簡單的 KEY=VALUE 檔；忽略空行與 # 註解，去掉值兩側的引號。檔案不存在時回傳空字典。"""
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError):
        return {}
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key] = value
    return values


def finmind_token(env_file: Path = ENV_FILE) -> str | None:
    """環境變數 FINMIND_TOKEN 優先，其次為執行目錄下 .env 的設定；都沒有或為空時回傳 None。"""
    token = os.environ.get("FINMIND_TOKEN", "").strip()
    if not token:
        token = read_env_file(env_file).get("FINMIND_TOKEN", "").strip()
    return token or None
