"""Standalone Mac preview with separate accounts, cookies, files, database and build."""

import hashlib
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
import webbrowser

from workspace import DATA, FRONT, ROOT, listening

HOME = DATA / "internal-preview"
UI = HOME / "ui"
BUNDLE = UI / ".next/standalone"
URL = "http://127.0.0.1:3012"
PORTS = (8012, 3012)
ACCOUNTS = {"reader_a": "研究员 A", "reader_b": "研究员 B"}


def accounts():
    users = {}
    for name, label in ACCOUNTS.items():
        path = HOME / (name + ".invite")
        if not path.exists():
            with path.open("x") as f:
                f.write(secrets.token_urlsafe(24))
        path.chmod(0o600)
        users[name] = {
            "name": label,
            "digest": hashlib.sha256(path.read_bytes()).hexdigest(),
        }
    return users


def build(env):
    UI.mkdir(exist_ok=True)
    for name in ("app", "components", "lib", "public", "tests"):
        shutil.copytree(FRONT / name, UI / name, dirs_exist_ok=True)
    for item in FRONT.iterdir():
        if item.is_file() and item.suffix in (".json", ".ts", ".mts", ".mjs"):
            shutil.copy2(item, UI / item.name)
    if not (UI / "node_modules/.bin/next").exists():
        subprocess.run(["npm", "ci"], env=env, cwd=UI, check=True)
    subprocess.run(["npm", "run", "build"], env=env, cwd=UI, check=True)


def open_page(user):
    if not all(listening(p) for p in PORTS):
        raise SystemExit("请先启动工作台。")
    subprocess.run(
        ["/usr/bin/pbcopy"], input=(HOME / (user + ".invite")).read_bytes(), check=True
    )
    print(
        ACCOUNTS[user] + " 的邀请码已复制。请在登录框按 ⌘V，核对使用范围后勾选并登录。"
    )
    webbrowser.open(URL + "/login", new=2)


def main():
    os.umask(0o077)
    HOME.mkdir(exist_ok=True)
    HOME.chmod(0o700)
    arg = sys.argv[1] if len(sys.argv) > 1 else ""
    if arg in ACCOUNTS:
        open_page(arg)
        return
    if any(listening(p) for p in PORTS):
        raise SystemExit("工作台端口已在使用，请勿重复启动。")
    env = {
        k: os.environ[k]
        for k in ["HOME", "PATH", "LANG", "TMPDIR", "USER"]
        if k in os.environ
    }
    env.update(
        NEXT_TELEMETRY_DISABLED="1",
        NEXT_PUBLIC_INTERNAL_TEXT="1",
        ANONYMIZED_TELEMETRY="False",
    )
    if arg == "--build" or not (BUNDLE / "server.js").is_file():
        build(env)
    for name in ("public", ".next/static"):
        shutil.copytree(UI / name, BUNDLE / name, dirs_exist_ok=True)
    users = accounts()
    children = []

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    env["PROXY_SHARED_SECRET"] = secrets.token_urlsafe(48)
    try:
        for port, cmd, cwd, config in [
            (
                8012,
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.internal:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "8012",
                    "--no-access-log",
                    "--no-proxy-headers",
                ],
                ROOT / "backend",
                {
                    "WORKSPACE_USERS": json.dumps(users),
                    "REPORT_DIR": str(HOME),
                    "AIHUBMIX_API_KEY": "",
                    "MODEL_API_KEY": "",
                },
            ),
            (
                3012,
                ["node", "server.js"],
                BUNDLE,
                {
                    "WORKSPACE_ORIGIN": URL,
                    "WORKSPACE_API": "http://127.0.0.1:8012",
                    "HOSTNAME": "127.0.0.1",
                    "PORT": "3012",
                },
            ),
        ]:
            proc = subprocess.Popen(cmd, cwd=cwd, env={**env, **config})
            children.append(proc)
            for _ in range(250):
                if proc.poll() is not None:
                    raise SystemExit("工作台启动失败")
                if listening(port):
                    break
                time.sleep(0.1)
            else:
                raise SystemExit("工作台启动超时")
        print("工作台已就绪", URL, flush=True)
        if arg == "--open":
            open_page("reader_a")
        while all(proc.poll() is None for proc in children):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == "__main__":
    main()
