"""配置：全部走环境变量，密钥不落盘、不进仓库（CONTRIBUTING §5）。"""

from __future__ import annotations

import os
from pathlib import Path

# 默认指向 DeepSeek 的 OpenAI 兼容端点；换服务商只改环境变量，不改代码。
DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-flash"

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env_file(path: Path = ENV_FILE) -> None:
    """把 .env 里尚未设置的变量补进环境。

    只认 `KEY=VALUE` 行，不引 python-dotenv，少一个依赖。
    已经存在的环境变量优先——方便临时 `$env:LLM_MODEL=...` 覆盖。
    """
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


class Config:
    """跑一次分类需要的四项配置。"""

    def __init__(self) -> None:
        load_env_file()
        self.api_key = os.environ.get("LLM_API_KEY", "").strip()
        self.base_url = os.environ.get("LLM_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")
        self.model = os.environ.get("LLM_MODEL", DEFAULT_MODEL).strip()
        self.timeout = float(os.environ.get("LLM_TIMEOUT", "60"))
        self.max_retries = int(os.environ.get("LLM_MAX_RETRIES", "2"))

    def require_key(self) -> str:
        if not self.api_key:
            raise RuntimeError(
                "没找到 LLM_API_KEY。把 server/.env.example 复制成 server/.env 再填，"
                "或临时设置环境变量 LLM_API_KEY。密钥不要写进代码，也不要提交。"
            )
        return self.api_key
