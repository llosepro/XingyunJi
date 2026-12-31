# 星云纪 · XingyunJi

星云纪是一个 Windows 本地中文 AI 助手。浏览器负责聊天界面，FastAPI 调度本机 Ollama 模型、知识库和搜索工具，MySQL 保存任务、消息和偏好。

## 可以试试

| 输入 | 处理方式 |
| --- | --- |
| 帮我算一下 (12+3)×4 | 调用计算器 |
| 用知识库讲讲 C 和 C++ 的区别 | 检索本地文档并结合模型回答 |
| 联网查一下最近的科技新闻 | 检索网页，展示来源、日期和正文读取情况 |

日常问答使用 Qwen2.5 3B，复杂问题和部分不确定回答会切换到 DeepSeek-R1 7B。也可在页面手动选择深度思考。模型输出可能有误，实时信息请核对原始来源。

## 在 Windows 上运行

准备 Python 3.12、Ollama、MySQL 8 和 MySQL 命令行客户端。以下命令在项目根目录的 PowerShell 中执行。

### 1. 安装依赖

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 2. 准备本地模型

先启动 Ollama 桌面应用，或在另一个终端运行 `ollama serve`。保持服务运行，再执行下列命令。

```powershell
ollama pull qwen2.5:3b
ollama pull deepseek-r1:7b
ollama pull nomic-embed-text
ollama list
```

### 3. 配置数据库和知识库

首次安装请先启动 MySQL。双击 **初始化数据库.bat**，按提示在本机输入 MySQL 管理密码。脚本会创建 `xingyunji` 数据库、设置同名应用账号的密码并写入本机 `db_config.json`。如果已有同名账号，请先检查 `db_init.ps1`，避免改动其他应用的凭据。

```powershell
.\.venv\Scripts\python.exe rag.py index
```

仓库附带 13 篇计算机基础知识文档。修改 `knowledge/` 后重新生成索引，私人资料和生成的索引请留在本机。

### 4. 启动和关闭

双击 **AI助手启动.bat**，打开 [本机聊天页](http://127.0.0.1:8888/)。双击 **关闭AI助手.bat** 可停止本项目管理的后端。独立启动的 Ollama 会保留。启动日志位于 `.xingyun/startup.log`。

仓库不附带 Ollama 程序、模型或 Python 环境。若使用系统安装的 Ollama，请在每次启动助手前确认其服务已运行。也可以单独运行 `.\.venv\Scripts\python.exe fastapi_server.py` 并在终端按 Ctrl+C 停止。

## 网络与隐私

- 公开版默认监听本机回环地址。当前没有多用户身份验证，同一服务的使用者共享历史和全局偏好。请勿直接暴露到公网。
- 联网检索会向外部搜索渠道发送查询词，并可能访问结果网页。优先使用 DDGS 和 Bing RSS。可在启动前设置环境变量 `BOCHA_API_KEY` 启用博查备用渠道，可能消耗额度。设置 `XINGYUN_BOCHA=0` 可禁用该渠道。
- 联网自检使用固定公开查询词。网络受限时可能只获得摘要或无法核实。可在本机运行以下命令检查免费渠道。
- `chat.py` 等早期独立示例不参与主应用启动。其中云端模式会将消息发送到第三方服务，命令行示例从 `LONGCAT_API_KEY` 读取凭据。

```powershell
.\.venv\Scripts\python.exe search_channels.py
```

## 开发与测试

| 文件 | 职责 |
| --- | --- |
| `chat.html`、`chat.css`、`chat.app.js` | 聊天界面、流式显示和设置面板 |
| `fastapi_server.py`、`proxy_server.py` | HTTP 接口、模型调用与共享配置 |
| `intent_router.py`、`agent.py`、`assistant_tools.py` | 意图判断与工具调度 |
| `search_agent.py`、`search_channels.py`、`page_reader.py` | 搜索、正文提取与引用检查 |
| `db.py`、`memory.py`、`emotion.py`、`reply_logic.py` | 历史记录、偏好、情绪与回复规则 |
| `rag.py`、`knowledge/` | 知识库索引与检索 |
| `launcher.py`、`proxy_watchdog.bat` | 启停、健康检查与故障重试 |

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -q
```

## 开源许可

星云纪采用 [MIT 许可证](LICENSE)。Copyright © 2027 llosepro.
