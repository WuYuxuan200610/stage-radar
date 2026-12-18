"""从 .env 读取密钥/配置（不进入 git）。"""
import os
from pathlib import Path

_ENV = {}


def _load() -> None:
    if _ENV:
        return
    env = Path(__file__).resolve().parent.parent / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            _ENV[k.strip()] = v.strip().strip('"').strip("'")


def get(key: str, default=None):
    _load()
    return os.environ.get(key, _ENV.get(key, default))
