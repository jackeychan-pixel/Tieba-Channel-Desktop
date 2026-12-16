"""根目录启动入口，供源码运行及 PyInstaller 打包使用。"""
from src.app import main

if __name__ == "__main__":
    raise SystemExit(main())
