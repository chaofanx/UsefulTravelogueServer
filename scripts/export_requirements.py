"""从 uv.lock 导出 requirements.txt 并自动提交（供宝塔部署使用）。

用法（在 server/ 目录下执行）：
    python scripts/export_requirements.py          # 导出并提交（有变化时）
    python scripts/export_requirements.py --push   # 导出、提交并推送到远端
"""

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REQ_FILE = "requirements.txt"


def run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="导出 requirements.txt 并提交到 git")
    parser.add_argument("--push", action="store_true", help="提交后自动 git push")
    args = parser.parse_args()

    if not shutil.which("uv"):
        print("错误：未找到 uv 命令，请先安装 uv", file=sys.stderr)
        return 1

    export = run([
        "uv", "export",
        "--format", "requirements-txt",
        "--no-dev",
        "--no-emit-project",
        "--no-hashes",
        "--locked",
        "-o", REQ_FILE,
    ])
    if export.returncode != 0:
        print(f"uv export 失败：\n{export.stderr}", file=sys.stderr)
        return export.returncode
    print("已导出 requirements.txt")

    status = run(["git", "status", "--porcelain", "--", REQ_FILE])
    if status.returncode != 0:
        print(f"git status 失败：\n{status.stderr}", file=sys.stderr)
        return status.returncode
    if not status.stdout.strip():
        print("requirements.txt 无变化，跳过提交")
        return 0

    run(["git", "add", REQ_FILE])
    commit = run(["git", "commit", "-m", "chore(deps): 同步 uv.lock 导出 requirements.txt"])
    if commit.returncode != 0:
        print(f"git commit 失败：\n{commit.stderr}", file=sys.stderr)
        return commit.returncode
    print(commit.stdout.strip())

    if args.push:
        push = run(["git", "push"])
        if push.returncode != 0:
            print(f"git push 失败：\n{push.stderr}", file=sys.stderr)
            return push.returncode
        print("已推送到远端")

    return 0


if __name__ == "__main__":
    sys.exit(main())
