"""Loopback-only internal text workspace. No fallback to the original local database."""

import json
import os
from pathlib import Path

from .main import make_app

directory = Path(os.environ["REPORT_DIR"]).resolve()
if directory.name != "internal-preview" or directory.parent.name != "data":
    raise RuntimeError("独立工作台需要独立数据目录")
app = make_app(
    directory / "internal.db",
    users=json.loads(os.environ["WORKSPACE_USERS"]),
    proxy_key=os.environ["PROXY_SHARED_SECRET"],
    internal_text=True,
)
