# 星云纪 · XingyunJi v1.2.1

星云纪是一个 Windows 本地中文 AI 助手。浏览器负责聊天界面，FastAPI 调度本机 Ollama 模型、知识库和搜索工具，MySQL 保存任务、消息和偏好。

## 可以试试

| 输入 | 处理方式 |
| --- | --- |
| 帮我算一下 (12+3)×4 | 调用计算器 |
| 用知识库讲讲 C 和 C++ 的区别 | 检索本地文档并结合模型回答 |
| 联网查一下最近的科技新闻 | 检索网页，展示来源、日期和正文读取情况 |

日常问答使用 Qwen2.5 3B，复杂问题和部分不确定回答会切换到 DeepSeek-R1 7B。也可在页面手动选择深度思考。模型输出可能有误，实时信息请核对原始来源。

## 更新目录

### v1.2.1（2027-01-02）

- **完善｜访问控制**　默认仅监听本机，拒绝跨站请求。局域网模式需要显式配置登录口令，模型管理仍限本机使用。
- **完善｜密钥管理**　搜索和旧版云端示例优先读取环境变量，也支持本机私有配置。分享源码时请排除整个 `.xingyun` 目录。
- **优化｜知识库检索**　先检查问题与文档的关键词交集，再结合向量相似度排序，减少无关资料进入回答的情况。
- **优化｜长期记忆**　先去除“我们一起”等常用表达，再关联经历，减少闲聊时误召回。
- **完善｜分步计算**　修复首步只有一个数字时无法继续运算的问题，支持负数和小数。
- **优化｜数据库查询**　后台整理记忆只读取最近 12 条消息的角色和正文，打开会话时仍可查看完整历史。
- **完善｜健康检查**　可分别查看数据库、Ollama、三个模型和知识库索引状态。
- **优化｜启动与安装**　启动脚本按所在目录或 `XINGYUN_HOME` 定位项目。数据库初始化优先从 PATH 查找客户端，再检查系统程序目录。

### v1.2.0（2027-01-02）

- **新增｜分步任务**　可按顺序完成 2 至 5 步任务。试试“每次一步，先算 12+3，再乘 4，最后减 7”。回复“继续”进入下一步。模型中断后可在原对话回复“重试这一步”，沿用已完成的结果。恢复依赖最近 6 轮对话，换话题后不会接续旧任务。
- **新增｜模型管理**　在运行星云纪的电脑上查看本机资源和已安装模型，选择日常与深度模型，调整上下文长度和空闲释放时间。可先填入推荐配置，确认后保存。
- **新增｜模型评测**　在已激活的项目环境运行 `python evaluate_models.py both`，用固定题目比较两个模型的正确率和耗时。也可用 `fast` 或 `deep` 单独测试。
- **完善｜长期记忆**　在学习进度、兴趣和当前项目之外，支持保存多条共同经历、标记重要经历、按编号删除和自动清理过期记录。
- **优化｜记忆召回**　根据问题关键词、已保存资料、重要程度和记录时间，最多选取 3 条相关经历，按时间顺序提供给模型。
- **完善｜语气偏好**　启用 MySQL 后，默认跨任务统计“简洁点”“展开讲讲”等明确反馈。最近 30 天内连续 3 次同类反馈会形成语气习惯，手动设置优先。

### 此前的对话更新

- **多轮理解**。用“第二个”“继续”“？”追问时，云云会结合最近的对话判断你在指什么。说“换个话题”可以切断上一段上下文。
- **回答复核**。试试问“17 乘以 8 等于多少”，再问“你确定吗？”。支持的算式会从原题重新计算。一般问题会结合原要求及相关本地资料复核，自动模式下必要时交给 DeepSeek R1。模型复核仍可能出错。
- **长期记忆**。启用 MySQL 后，学习进度、兴趣、当前项目各保留一条最新资料。同一服务的所有任务和使用者共享这些资料。已有 `assistant_defaults` 表的安装无需重建数据库，更新代码后重启后端即可。

| 对云云说 | 效果 |
| --- | --- |
| 记住，我在学 C++ | 首次保存学习进度 |
| 我现在C++学到递归了 | 更新已保存的同一课程进度 |
| 按我的进度出一道练习题 | 生成时参考学习进度 |
| 记住，我喜欢摄影 | 保存兴趣 |
| 记住，项目：星云纪 | 保存当前项目 |
| 查看长期记忆 | 列出已保存资料 |
| 修改学习进度为 Python | 替换原有学习进度 |
| 删除我的兴趣记忆 | 只删除兴趣 |
| 记住经历：我们一起调试了递归 | 普通经历保留 90 天 |
| 记住重要经历：星云纪第一次成功启动 | 长期保留，直到手动删除 |
| 查看共同经历 | 查看保存日期、内容和编号 |
| 删除经历 #1234abcd | 用实际编号删除一条经历 |
| 查看习惯 | 查看跨任务语气习惯 |
| 关闭习惯学习 | 清除统计并停止跨任务学习，可用“开启习惯学习”恢复 |
| 清空长期记忆 | 清除三类资料、经历和习惯统计，保留聊天记录、手动偏好和学习开关 |
| 长期记忆帮助 | 查看常用命令 |

经历需要明确要求保存。过期记录立即停止参与召回，在下一次成功保存对话时从长期记忆中删除。经历和语气习惯也由同一服务的所有使用者共享。

保存和查看记忆的消息也会进入聊天记录。请勿输入密码、密钥等敏感信息。说“不要用长期记忆”可以让本轮跳过长期资料，当前任务已有的聊天上下文仍然可用。

## 安装前先选一种用法

| 用法 | 要准备什么 | 可以暂时跳过什么 |
| --- | --- | --- |
| 先试聊 | Windows、Python 3.12、项目依赖、Ollama、`qwen2.5:3b`、浏览器 | 跳过数据库、建索引和深度模型。仅试日常问答，刷新后记录可能丢失 |
| 日常使用（推荐） | 试聊环境加 MySQL 8、`deepseek-r1:7b`、`nomic-embed-text` | 不用申请搜索 API 密钥 |
| 使用自己的知识库 | 日常环境加 UTF-8 文档，放到 `knowledge/` 后建索引 | 不需要单独安装向量数据库 |

**只想先看到聊天页？** 完成第 1、2 步，再到第 3 步只下载日常模型，直接跳到第 6 步。自动模式仍可能把复杂问题转给深度模型，没装该模型时这类请求可能失败。

## Windows 安装步骤

### 1. 准备软件和源码

| 项目 | 安装与检查 |
| --- | --- |
| 操作系统和浏览器 | 一键脚本面向 Windows，建议使用 64 位 Windows 10/11 和新版 Edge 或 Chrome。启动器使用 Windows 的 `msvcrt`，不能原样搬到 Linux 或 macOS |
| [Python for Windows](https://www.python.org/downloads/windows/) | 推荐 3.12 64 位，安装时保留 pip 和 Python 启动器。用 `py -3.12 --version` 确认 |
| [Ollama for Windows](https://ollama.com/download/windows) | 安装并打开桌面应用。重新打开 PowerShell，执行 `ollama --version` |
| [MySQL Community Server](https://dev.mysql.com/downloads/mysql/) | 需要保存任务、偏好和记忆时安装 MySQL 8 服务端及命令行客户端 `mysql.exe`。初始化脚本需要本机 root 密码，仅安装 Workbench 不够 |
| 硬件与磁盘 | 项目没有指定显卡型号。资源有限时先试一个小模型，再根据回答速度、内存、显存和磁盘余量决定是否增加模型。下载后用 `ollama list` 看模型大小，生成回答时用 `ollama ps` 看加载情况 |

浏览器直接加载 HTML、CSS 和 JavaScript，无需安装 Node.js、npm 或 Docker。仓库不包含 Python 虚拟环境、模型权重、数据库密码或个人聊天记录。

在 GitHub 选择 **Code → Download ZIP**，解压后打开含 `requirements.txt` 和 `launcher.py` 的目录，在地址栏输入 `powershell` 并回车。已安装 Git 的用户也可以直接执行下面两行，二选一即可。

```powershell
git clone https://github.com/llosepro/XingyunJi.git
cd XingyunJi
```

### 2. 创建独立 Python 环境

以下命令都在项目根目录执行。直接调用虚拟环境里的 Python，无需激活脚本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
```

最后一条应显示 `No broken requirements found.`。如果系统找不到 `py`，先用 `python --version` 确认为 3.12，再用 `python -m venv .venv` 替换第一行。项目可以放在任意盘符，保留根目录下的 `.venv` 名称即可。

### 3. 下载并检查模型

先打开 Ollama 桌面应用，或在另一个终端运行 `ollama serve`。服务已经运行时无需重复执行。先下载日常模型并做一次独立测试。

```powershell
ollama pull qwen2.5:3b
ollama run qwen2.5:3b "请用一句中文打招呼"
```

能看到模型回复后，再按需下载深度推理和知识库向量模型。

```powershell
ollama pull deepseek-r1:7b
ollama pull nomic-embed-text
ollama list
```

启动器会核对本机模型清单。缺少日常模型会中止启动，缺少另外两个模型会显示警告。模型清单只说明文件已安装，能否流畅运行还要实际试问。

### 4. 开启历史记录与记忆（可选）

1. 确认本机 MySQL 服务已经启动，默认端口为 `3306`。
2. 新安装时双击 **初始化数据库.bat**，在本机窗口输入 MySQL root 密码。脚本创建 `xingyunji` 数据库和专用账号，保存连接参数到 `db_config.json`，然后建表。
3. 回到项目根目录验证连接。输出 `True` 表示可以连接。

```powershell
.\.venv\Scripts\python.exe -c "import db; print(db.ping())"
```

> **已有数据库时先看这里。** 初始化脚本会重设本机同名应用账号的密码。已有可用配置时不要重复初始化，也不要把 root 密码写入项目。使用现成的 MySQL 实例时，可自行创建 UTF-8 无 BOM 的 `db_config.json`，将下列示例中的占位值换成本机参数。请事先建好数据库，并给专用账号授予该库的建表、更新表结构和读写权限。

```json
{
  "host": "127.0.0.1",
  "port": 3306,
  "user": "xingyunji",
  "password": "替换为专用账号的密码",
  "database": "xingyunji",
  "charset": "utf8mb4"
}
```

### 5. 建立本地知识库（可选）

仓库附带 13 篇计算机基础文档。可增删或替换 `knowledge/` 直属目录下的 UTF-8 文件，支持 `.md`、`.txt`、`.json`、`.csv`、`.py`。不递归读取子目录。PDF、Word 等文件需先自行转为支持的文本格式。

```powershell
.\.venv\Scripts\python.exe rag.py index
```

看到“索引完成”并生成 `knowledge_index.json` 后即可使用。普通文档修改后重复运行该命令即可。向量服务不可用时仍可尝试关键词检索。索引包含原文片段，请勿公开个人索引。

### 6. 启动、验证与关闭

1. 保持 Ollama 运行，双击项目中的 **AI助手启动.bat**。启动器会复用已运行的服务。若服务未启动，它会寻找项目内的 `app/ollama.exe`，GitHub 源码不附带该程序。
2. 访问 [本机聊天页](http://127.0.0.1:8888/)。先问“你好”，再按已安装的组件测试下面的功能。
3. 双击 **关闭AI助手.bat** 等待当前回复结束。独立运行的 Ollama 会保留。开发时也可直接执行 `.\.venv\Scripts\python.exe fastapi_server.py`，这种方式在原终端按 Ctrl+C 停止。

| 要验证的功能 | 操作与预期结果 |
| --- | --- |
| 后端 | 打开 [健康检查](http://127.0.0.1:8888/api/health)，看到 `ok` 为 `true` 和 `service` 为 `xingyunji`。该接口只验证后端 |
| 组件状态 | 打开 [详细健康检查](http://127.0.0.1:8888/api/health?details=true)。`ready` 表示所有检查项是否通过。模型检查只核对安装清单，不执行推理。未安装可选组件时可查看 `checks` 判断具体缺项 |
| 深度思考 | 手动选择深度思考并提问，确认有回答且模型标识符合配置 |
| 历史记录 | 发一条消息，刷新页面后重新打开该任务，确认消息还在 |
| 知识库 | 选择知识库模式，问“C 和 C++ 的区别是什么”，查看工具调用提示 |

## 哪些组件可以替换

| 组件 | 修改位置 | 更换时需要注意 |
| --- | --- | --- |
| 日常模型 | 聊天页的“模型管理” → “日常问答” | 先用 Ollama 下载模型。该模型也参与意图判断和记忆整理 |
| 深度模型 | 聊天页的“模型管理” → “深度思考” | 需支持 Ollama 聊天接口。替换后测试手动深度模式与自动重答 |
| 知识库向量模型 | [rag.py](rag.py) 的 `EMBED_MODEL` | 需兼容当前使用的 `/api/embeddings`，更换后必须重建全部向量。该文件的 `MODEL` 只用于独立命令行问答 |
| 知识库内容 | [knowledge/](knowledge/) | 可以换成自己的资料，无需重新训练模型。上传前检查 `git status`，避免将私人文档提交到公开仓库 |
| 名称、语气、句尾 | 页面右上角的“记忆与偏好” | 全局偏好由 MySQL 保存，同一服务的用户共享。任务内的摘要和备注单独设置 |
| MySQL 主机、端口或账号 | 本机 `db_config.json` | 可更换 MySQL 实例。切换实例不会自动迁移旧数据。改用 SQLite 或 PostgreSQL 还需适配 [db.py](db.py)、表结构和初始化流程 |
| 搜索渠道 | [search_channels.py](search_channels.py) 和 [proxy_server.py](proxy_server.py) | 免费渠道可直接使用。博查密钥可选，新增渠道需适配标题、链接、摘要等返回字段 |
| 项目位置 | 项目根目录或 `XINGYUN_HOME` | 可以换盘符。建议给启动和关闭脚本创建桌面快捷方式。跨电脑迁移要重建虚拟环境，另行迁移模型与数据库 |
| Ollama 或服务端口 | [launcher.py](launcher.py)、[proxy_server.py](proxy_server.py)、[rag.py](rag.py) | 默认 Ollama 端口为 `11434`，网页端口为 `8888`。改网页端口还要同步 FastAPI 跨域白名单、前端备用地址与局域网脚本。其他推理后端需适配模型列表、生成、流式聊天和向量接口 |

### 示例 A：给内存较小的电脑换模型

可先试 [Qwen2.5 1.5B](https://ollama.com/library/qwen2.5:1.5b) 和 [DeepSeek-R1 1.5B](https://ollama.com/library/deepseek-r1:1.5b)。这是可选示例，较小的模型可能影响分类、推理与回答质量。

```powershell
ollama pull qwen2.5:1.5b
ollama pull deepseek-r1:1.5b
ollama list
```

在本机打开 [聊天页](http://127.0.0.1:8888)，点击“模型管理”并刷新状态。分别选择刚下载的两个模型，点击“保存设置”。配置写入本机的 `.xingyun/models.json`，下一轮对话生效，同一服务的所有任务共用。

### 示例 B：更换向量模型

先停止助手，下载新的向量模型并修改 `rag.py` 的 `EMBED_MODEL`。程序会按文件名和正文复用旧向量，即使新旧模型向量长度相同，也应先备份旧索引，再全量重建。

```powershell
if (Test-Path .\knowledge_index.json) {
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    Rename-Item -LiteralPath .\knowledge_index.json -NewName "knowledge_index.$stamp.bak"
}
.\.venv\Scripts\python.exe rag.py index
```

如果重建失败，先恢复原来的模型配置，再把备份恢复为 `knowledge_index.json`。仅更换日常或深度模型时无需重建索引。

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| 双击后提示找不到 Python | 确认已解压源码，并存在 `.venv\Scripts\python.exe`。换电脑后回到第 2 步重新安装 |
| 找不到 `app/ollama.exe` 或无法读取模型列表 | 先启动系统安装的 Ollama，执行 `ollama list`。检查 [模型列表接口](http://127.0.0.1:11434/api/tags) 是否可用 |
| 找不到 `mysql.exe` | 确认安装了 MySQL 命令行客户端，将其 `bin` 目录加入 PATH，重开终端执行 `mysql --version` |
| 页面提示数据库不可用 | 检查 MySQL 服务和本机配置，执行第 4 步的连接测试。避免反复初始化 |
| 网页打不开或端口被占用 | 查看 `.xingyun/startup.log` 和健康检查结果。若已有手动启动的后端，在原终端停止后再使用一键脚本 |

## 网络与隐私

- 使用启动脚本后，从 [本机聊天页](http://127.0.0.1:8888/) 进入，避免直接双击 HTML 文件。只在本机使用时无需额外配置。
- 仅在可信的私有网络中使用局域网模式。启动前设置 `PROXY_HOST=0.0.0.0` 和至少 16 个字符的环境变量 `XINGYUN_LAN_PASSWORD`，从其他设备访问时使用用户名 `xingyun` 和该口令。请使用独立口令。默认 HTTP 不加密，跨设备传输敏感内容请使用加密隧道。不要直接暴露到公网。
- 登录后共用同一套会话、记忆与偏好，局域网口令不提供多用户数据隔离。清除上述两个环境变量并重启即可恢复仅本机使用。
- 可选的 `.xingyun/credentials.json` 是本机明文 JSON，按需设置 `BOCHA_API_KEY`、`CLI_BOCHA_API_KEY`、`LONGCAT_API_KEY`。独立搜索脚本优先读取专用的 CLI 密钥。请勿上传该文件、数据库配置或旧备份。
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
| `dialog_context.py`、`answer_review.py`、`long_memory.py` | 多轮衔接、回答复核与长期资料管理 |
| `rag.py`、`knowledge/` | 知识库索引与检索 |
| `launcher.py`、`proxy_watchdog.bat` | 启停、健康检查与故障重试 |
| `local_settings.py`、`service_checks.py` | 私有配置、访问控制和依赖检查 |
| `task_planner.py`、`model_manager.py`、`evaluate_models.py` | 分步规划、模型管理和固定题评测 |

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -q
```

## 开源许可

星云纪采用 [MIT 许可证](LICENSE)。Copyright © 2027 llosepro.
