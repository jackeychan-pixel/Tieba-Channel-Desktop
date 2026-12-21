# Tieba Channel Desktop（百度贴吧吧频电脑客户端）

一款基于百度贴吧客户端协议（`aiotieba` + BLCP 实时长连接）与 `pywebview` 开发的 Windows 电脑端百度贴吧「吧频」桌面应用，支持打包为独立的单文件可执行程序（`.exe`）。

## 直接下载（一键使用，无需安装 Python）

前往 [Releases 页面](https://github.com/jackeychan-pixel/Tieba-Channel-Desktop/releases/latest) 或直接点击下方链接下载 Windows 独立可执行文件，下载后双击即可运行：

- **[下载 TiebaChannel.exe (v1.2.1)](https://github.com/jackeychan-pixel/Tieba-Channel-Desktop/releases/download/v1.2.1/TiebaChannel.exe)**（Windows 10 / 11，独立单文件，不含任何个人数据）

## 功能特性

- **多种登录方式**
  - **百度账号一键登录（推荐）**：内置百度官方登录窗口，支持百度/贴吧 App 扫码、账号密码或手机验证码登录，登录成功后自动提取 `BDUSS` / `STOKEN` 并关闭窗口。
  - **手动输入 Cookie**：支持在浏览器模式下手动粘贴 `BDUSS` / `STOKEN` 登录。
- **贴吧与吧频导航**
  - 自动加载当前账号关注的贴吧列表（带等级显示与实时筛选），吧频列表栏支持默认收起与一键折叠，释放更大聊天视野。
  - 支持输入任意贴吧名直达查看该吧的全部吧频（含 **🔥 吧频热度** 排序）、收藏常用贴吧以及记录最近访问的吧频。
- **实时吧频聊天体验**
  - 基于 BLCP 长连接实时接收推送，配合可配置的增量轮询兜底。
  - 完整区分 `YYYY-MM-DD HH:MM:SS` 年月日时间与日期分隔线。
  - **置顶公告横幅 + 多条公告列表**：主聊天区常驻置顶公告横幅，右侧详情抽屉完整展示全部公告。
  - **支持向上无限翻页与切回自动补洞**：进入频道时自动补齐离线期间超过 60 条的断层消息，不漏消息，并本地持久化最高 10,000 条记录。
  - 支持发送文字消息、`@` 吧友、**引用回复气泡展示（点击定位原消息）**，以及**发送图片**（醒目「发图片」按钮选图、`Ctrl+V` 粘贴截图、拖拽图片发送）。
  - 接入百度贴吧手机端同款高清表情图（`image_emoticon` 系列 + 大便表情），并支持**图片右键下载与收藏到表情包**、在「⭐ 表情收藏」面板中一键快捷发送。
  - 支持撤回消息识别、贴吧转发帖子卡片解析（显示吧名、标题、摘要、封面图及浏览器直达原帖链接）、`has_reaction` 表情回应提示、图片灯箱放大预览与贴吧图床防盗链代理。
- **特定成员与时间段历史检索**
  - 支持点击消息右侧 **「只看TA」** 或顶部 **🔍 筛选栏**，按成员下拉列表、昵称/UID、发言关键词及 **指定时间段跳转/区间过滤** 快速检索历史消息。
- **吧频管理员、机器人与吧务管理**
  - 展示当前吧频的**管理员 / 贴吧吧务团队**（点击可一键筛选该管理员历史发言）。
  - 管理员专属操作：支持**撤回二次确认防手误**、**批量撤回特定成员消息**，明确区分 **🔇 频道内禁言（仅吧频，1小时~30天）** 与 **🚫 贴吧封禁（全吧发帖回帖，1/3/10天及 10天循环自动续封）**，并支持查看频道禁言列表、一键解禁与管理循环封禁任务。
- **现代桌面体验**
  - 原生 Windows Edge WebView2 窗口，支持深色 / 浅色双主题切换，也可使用 `--web` 参数在浏览器中运行。

## 隐私与安全说明

- 本项目**不包含任何第三方后端服务器**，所有网络请求均直接与百度贴吧官方服务器通信。
- 用户的登录凭证（`BDUSS` / `STOKEN`）和本地聊天历史仅保存在本机用户目录（Windows 下为 `%APPDATA%\TiebaChannel\`），不会上传至任何其他位置。

## 快速开始（从源码运行）

### 环境要求

- Windows 10 / 11（内置 Edge WebView2 运行时）
- Python 3.11+（推荐 Python 3.12）

### 安装与运行

```powershell
# 1. 克隆仓库
git clone https://github.com/jackeychan-pixel/Tieba-Channel-Desktop.git
cd Tieba-Channel-Desktop

# 2. 创建虚拟环境并安装依赖
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. 启动桌面客户端
.\.venv\Scripts\python.exe main.py

# 如需以浏览器模式运行：
.\.venv\Scripts\python.exe main.py --web
```

## 打包为独立 Windows 可执行文件（`.exe`）

```powershell
.\.venv\Scripts\python.exe build.py
```

打包完成后会在 `dist/` 目录生成独立的单文件可执行程序 `TiebaChannel.exe`，双击即可运行，无需安装 Python 环境。

## 目录结构

```text
├── main.py              # 根目录启动入口
├── build.py             # PyInstaller 一键打包脚本
├── requirements.txt     # Python 依赖清单
├── src/
│   ├── app.py           # 桌面窗口入口与内置百度账号登录管理
│   ├── config.py        # 本地配置持久化
│   ├── server.py        # aiohttp 本地 HTTP / WebSocket 服务与图片代理
│   └── tieba_service.py # 百度贴吧吧频核心 API、消息解析与历史存储
└── web/
    ├── index.html       # 桌面端主页面
    ├── styles.css       # 深色 / 浅色双主题样式
    ├── app.js           # 前端状态管理、实时通信与交互逻辑
    └── poop.svg         # 贴吧风格大便表情图标
```

## 免责声明

本项目仅供学习与个人桌面端便捷浏览使用，请遵守百度贴吧社区规范，切勿用于高频刷屏或违规自动化操作。
