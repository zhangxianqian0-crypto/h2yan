"""Authenticated entry point. No debug HTML or unauthenticated fallback."""

import json
import os

from .main import make_app

app = make_app(
    users=json.loads(os.environ["WORKSPACE_USERS"]),
    proxy_key=os.environ["PROXY_SHARED_SECRET"],
)
