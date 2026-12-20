"""一键打包脚本：使用 PyInstaller 将贴吧吧频应用打包为独立 Windows 可执行文件。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def _is_locked(path: Path) -> bool:
    if not path.exists():
        return False
    try:
        path.unlink()
        return False
    except OSError:
        return True


def main() -> int:
    # 清理旧的测试数据目录
    for folder in (ROOT / "data",):
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)

    exe_name = "TiebaChannel"
    target_exe = ROOT / "dist" / f"{exe_name}.exe"
    if _is_locked(target_exe):
        exe_name = "TiebaChannel_v1.2"
        target_exe = ROOT / "dist" / f"{exe_name}.exe"
        if _is_locked(target_exe):
            exe_name = "TiebaChannel_latest"
            target_exe = ROOT / "dist" / f"{exe_name}.exe"
        print(f"提示：旧版正在运行中，本次将打包为 {target_exe.name}")

    icon_path = ROOT / "assets" / "app.ico"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name",
        exe_name,
        *(["--icon", str(icon_path)] if icon_path.exists() else []),
        "--add-data",
        f"{ROOT / 'web'};web",
        "--collect-all",
        "aiotieba",
        "--collect-all",
        "webview",
        "--collect-all",
        "clr_loader",
        "--hidden-import",
        "pythonnet",
        str(ROOT / "main.py"),
    ]

    print("Running:", " ".join(cmd))
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        return res.returncode

    if target_exe.exists():
        size_mb = target_exe.stat().st_size / (1024 * 1024)
        print(f"\n打包成功！可执行文件：{target_exe} ({size_mb:.1f} MB)")
        return 0

    print("未找到生成的可执行文件", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
