"""Run both production processes on loopback. Never pass credentials in argv."""

import hashlib
import json
import os
import secrets
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
FRONT = ROOT / "frontend"
URL = "http://127.0.0.1:3011"


def credentials(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    users = {}
    for user, name in [
        ("lin", "林研究员"),
        ("chen", "陈研究员"),
        ("admin", "资料管理账号"),
        ("super", "团队管理账号"),
    ]:
        f = directory / (user + ".invite")
        if not f.exists():
            with f.open("x") as stream:
                stream.write(secrets.token_urlsafe(24))
        f.chmod(0o600)
        users[user] = {
            "name": name,
            "initial_role": user if user in ("admin", "super") else "researcher",
            "outline_provider": "aihubmix",
            "digest": hashlib.sha256(f.read_bytes()).hexdigest(),
        }
    return users


def listening(port):
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def main():
    os.umask(0o077)
    directory = DATA / "workspace"
    users = credentials(directory)
    if len(sys.argv) > 1 and sys.argv[1] in users:
        subprocess.run(
            ["pbcopy"],
            input=(directory / (sys.argv[1] + ".invite")).read_bytes(),
            check=True,
        )
        print("已复制个人邀请码。请在工作台粘贴，勿转发。")
        return
    if any(listening(p) for p in (3011, 8011)):
        raise SystemExit("工作台端口已在使用，请先关闭对应终端再启动。")
    env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1"}
    if not (FRONT / "node_modules/.bin/next").exists():
        subprocess.run(["npm", "ci"], cwd=FRONT, env=env, check=True)
    bundle = FRONT / ".next/standalone"
    if not (bundle / "server.js").exists():
        subprocess.run(["npm", "run", "build"], cwd=FRONT, env=env, check=True)
    for source in ("public", ".next/static"):
        shutil.copytree(FRONT / source, bundle / source, dirs_exist_ok=True)
    backup = directory / "pre-3-1-hub.db"
    if (DATA / "reports.db").exists() and not backup.exists():
        with (
            sqlite3.connect(DATA / "reports.db") as src,
            sqlite3.connect(backup) as dst,
        ):
            src.backup(dst)
    shared = secrets.token_urlsafe(48)
    children = []

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        for port, cmd, cwd, config in [
            (
                8011,
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.web:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8011",
                    "--no-access-log",
                ],
                ROOT / "backend",
                {
                    "WORKSPACE_USERS": json.dumps(users),
                    "REPORT_DIR": str(DATA),
                    "MODEL_RETRIES": "0",
                },
            ),
            (
                3011,
                ["node", "server.js"],
                bundle,
                {
                    "WORKSPACE_ORIGIN": URL,
                    "WORKSPACE_API": "http://127.0.0.1:8011",
                    "PORT": "3011",
                    "HOSTNAME": "127.0.0.1",
                },
            ),
        ]:
            child = subprocess.Popen(
                cmd, cwd=cwd, env={**env, **config, "PROXY_SHARED_SECRET": shared}
            )
            children.append(child)
            for _ in range(200):
                if child.poll() is not None:
                    raise SystemExit("工作台启动失败。")
                if listening(port):
                    break
                time.sleep(0.1)
            else:
                raise SystemExit("工作台启动超时。")
        print("工作台已启动", URL, "，请保留此窗口。按 Control+C 停止。", flush=True)
        if "--open" in sys.argv:
            webbrowser.open(URL)
        while all(p.poll() is None for p in children):
            time.sleep(0.4)
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == "__main__":
    main()
