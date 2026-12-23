"""Interactive local setup. Never accept a secret on the command line."""

import os
import re
import sys
import tempfile
from getpass import getpass
from pathlib import Path


def main():
    if not sys.stdin.isatty():
        raise SystemExit("请在本机终端中运行。")
    hub = sys.argv[1:] == ["--aihubmix"]
    if not hub and sys.argv[1:]:
        raise SystemExit("未知平台。")
    variable = "AIHUBMIX_API_KEY" if hub else "MODEL_API_KEY"
    label = "AIHubMix" if hub else "阿里云百炼华北 2（北京）"
    target = Path(__file__).resolve().parents[1] / "backend" / ".env"
    if target.is_symlink():
        raise SystemExit("本机配置路径异常。")
    original = target if target.exists() else target.with_name(".env.example")
    lines = original.read_text().splitlines()
    configured = any(
        x.startswith(variable + "=") and x.split("=", 1)[1].strip() for x in lines
    )
    if (
        configured
        and input(f"{label} 已经配过密钥，输入“更换”确认覆盖，回车取消：") != "更换"
    ):
        return
    print(f"请使用 {label} 的 API Key。仅写入本机，不发送请求。")
    value = getpass("在此粘贴密钥并回车（输入不可见，直接回车取消）：").strip()
    if not value:
        return
    pattern = r"[A-Za-z0-9_.-]{16,256}" if hub else r"sk-[a-zA-Z0-9_-]{16,256}"
    if not re.fullmatch(pattern, value):
        raise SystemExit("格式不符合预期，未修改配置。")
    lines = [x for x in lines if not x.startswith(variable + "=")]
    with tempfile.NamedTemporaryFile(
        "w", dir=target.parent, prefix=".env.", delete=False
    ) as f:
        f.write("\n".join(lines + [variable + "=" + value]) + "\n")
    os.replace(f.name, target)
    print(f"已保存 {label} 密钥。请刷新页面后使用。")


if __name__ == "__main__":
    main()
