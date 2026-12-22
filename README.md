# 拾光机

拾光机是一个基于大模型的多模态日记视频创作平台。用户编写日记、插入照片或音视频后，可将记录转换为动画短片或本地幻灯片成片。

## 核心功能

- 日记编辑、图文及音视频素材管理、日历记录。
- AI 编剧生成可编辑分镜、人物与场景设定，支持图生视频。
- 本地幻灯片合成、字幕、配乐及成片拼接。
- 异步出片队列、分段重出、失败重试、任务进度查看及作品管理。

## 技术栈

- 前端：HTML、CSS、JavaScript（原生 ES Module）
- 后端：Python、FastAPI、SQLite
- AI：阿里云百炼、DeepSeek、Qwen-VL、通义万相
- 媒体处理：Pillow、FFmpeg

## 本地运行

Windows 用户可双击项目根目录的 `一键启动.bat`，也可以手动启动。

```powershell
cd shiguangji-app/backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe server.py
```

首次配置时，编辑本机 `.env` 并填写所需的模型 API Key。访问口令留空时会自动生成并保存到本机配置中。启动后打开 <http://127.0.0.1:8000>。

已存在 `.env` 的本地环境可以直接沿用自己的配置。

## 项目文档

- [部署说明](部署说明.md)
- [项目交接说明](README_交接说明.md)
- [JTBD 需求分析](拾光机_JTBD需求分析.md)

运行产生的日记数据库、上传媒体、生成作品、本机配置和密钥均由 Git 忽略。
