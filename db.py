"""
星云纪本地助手 —— MySQL 持久化层

- 配置读取同目录 db_config.json（由 db_init.ps1 生成，专用账号仅授权 xingyunji 库）。
- 连接按需创建、用完即关（本机短连接；FastAPI 同步路由在线程池中调用）。
- 仅做数据访问，不含 HTTP 逻辑；配置缺失/数据库未初始化时抛出明确异常，
  由上层 API 转成友好提示，不影响聊天主链路（Ollama/RAG）启动。

时间字段统一用毫秒时间戳（与前端 Date.now() 一致）。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

import long_memory
import pymysql
from pymysql.cursors import DictCursor

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(BASE_DIR, "db_config.json")

DB_NAME = "xingyunji"


# 生成毫秒时间戳，与浏览器 Date.now 使用同一单位。
def now_ms() -> int:
    return int(time.time() * 1000)


# 读取本机配置并检查连接必需字段，避免在源码中写入数据库密码。
def load_config() -> Dict[str, Any]:
    if not os.path.exists(CFG_PATH):
        raise RuntimeError(
            "数据库尚未初始化：缺少 db_config.json。"
            "请先双击运行项目中的「初始化数据库.bat」。"
        )
    with open(CFG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if not cfg.get("user") or not cfg.get("password"):
        raise RuntimeError("db_config.json 缺少 user/password，请重新运行初始化脚本。")
    cfg.setdefault("host", "127.0.0.1")
    cfg.setdefault("port", 3306)
    cfg.setdefault("database", DB_NAME)
    cfg.setdefault("charset", "utf8mb4")
    return cfg


# 创建独立连接，字典游标让查询结果能按字段名读取。
def get_conn(*, probe=False):
    """新建一个自动提交的字典游标连接；调用方负责 close()。"""
    cfg = load_config()
    return pymysql.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        user=cfg["user"],
        password=cfg["password"],
        database=cfg["database"],
        charset=cfg["charset"],
        cursorclass=DictCursor,
        autocommit=True,
        connect_timeout=2 if probe else 5,
        read_timeout=2 if probe else None,
        write_timeout=2 if probe else None,
    )


# 用一次简单 SQL 检查连接是否可用，不写入业务表。
def ping() -> bool:
    conn = get_conn(probe=True)
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok")
            return (cur.fetchone() or {}).get("ok") == 1
    finally:
        conn.close()


# conversations 保存每个任务的资料，messages 用 conv_id 把多条消息关联到该任务。
_SCHEMA_STATEMENTS = [
    """
    CREATE TABLE IF NOT EXISTS assistant_defaults (
        pref_key VARCHAR(20) PRIMARY KEY,
        pref_value VARCHAR(128) NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS conversations (
        id           VARCHAR(40)  NOT NULL PRIMARY KEY,
        title        VARCHAR(120) NOT NULL DEFAULT '新工作任务',
        persona_note MEDIUMTEXT   NULL,
        summary      MEDIUMTEXT   NULL,
        created_at   BIGINT       NOT NULL,
        updated_at   BIGINT       NOT NULL,
        INDEX idx_conv_updated (updated_at)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
    """,
    """
    CREATE TABLE IF NOT EXISTS messages (
        id         BIGINT AUTO_INCREMENT PRIMARY KEY,
        conv_id    VARCHAR(40) NOT NULL,
        role       ENUM('user','assistant') NOT NULL,
        content    MEDIUMTEXT  NOT NULL,
        thinking   MEDIUMTEXT  NULL,
        model      VARCHAR(64) NULL,
        created_at BIGINT      NOT NULL,
        INDEX idx_msg_conv (conv_id, id),
        CONSTRAINT fk_msg_conv FOREIGN KEY (conv_id)
            REFERENCES conversations(id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci
    """,
]


# 逐条执行建表语句，已有表可重复检查。
def init_schema() -> None:
    """创建表（幂等）。数据库本身由初始化脚本创建并授权。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            for stmt in _SCHEMA_STATEMENTS:
                cur.execute(stmt)
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 会话
# --------------------------------------------------------------------------- #
# 按更新时间列出任务信息，不加载每条聊天正文。
def list_conversations() -> List[Dict[str, Any]]:
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, persona_note, summary, created_at, updated_at
                FROM conversations
                ORDER BY updated_at DESC
                """
            )
            return list(cur.fetchall())
    finally:
        conn.close()


# 根据会话编号读取一条任务记录，不存在时返回空值。
def get_conversation(conv_id: str) -> Optional[Dict[str, Any]]:
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, persona_note, summary, created_at, updated_at
                FROM conversations WHERE id = %s
                """,
                (conv_id,),
            )
            return cur.fetchone()
    finally:
        conn.close()


# 保存新会话，兼容迁移时传入的原始创建时间。
def create_conversation(
    conv_id: str,
    title: str = "新工作任务",
    created_at: Optional[int] = None,
    updated_at: Optional[int] = None,
    summary: Optional[str] = None,
    persona_note: Optional[str] = None,
    ignore_duplicate: bool = True,
) -> None:
    ts = now_ms()
    created_at = created_at or ts
    updated_at = updated_at or ts
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            # 迁移可能重复执行：已存在则不覆盖（IGNORE），正常新建也适用。
            action = "INSERT IGNORE" if ignore_duplicate else "INSERT"
            cur.execute(
                f"""
                {action} INTO conversations
                    (id, title, persona_note, summary, created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (conv_id, title, persona_note, summary, created_at, updated_at),
            )
    finally:
        conn.close()


_UPDATABLE_FIELDS = {"title", "summary", "persona_note", "updated_at"}


# 通过字段白名单生成更新语句，可通过时间戳防止旧结果覆盖新修改。
def update_conversation(conv_id: str, *, expected_updated_at=None, **fields: Any) -> bool:
    """按白名单更新会话字段；未显式传 updated_at 时自动刷新时间。"""
    sets: List[str] = []
    values: List[Any] = []
    for key, value in fields.items():
        if key not in _UPDATABLE_FIELDS:
            continue
        sets.append(f"{key} = %s")
        values.append(value)

    if not sets:
        return False

    if "updated_at" not in fields:
        sets.append("updated_at = %s")
        values.append(now_ms())

    values.append(conv_id)
    guard = ""
    if expected_updated_at is not None:
        guard = " AND updated_at = %s"
        values.append(expected_updated_at)
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            rows = cur.execute(
                f"UPDATE conversations SET {', '.join(sets)} WHERE id = %s{guard}",
                tuple(values),
            )
            return rows > 0
    finally:
        conn.close()


# 只更新会话时间，让最近交流过的任务排在前面。
def touch_conversation(conv_id: str, ts: Optional[int] = None) -> None:
    update_conversation(conv_id, updated_at=ts or now_ms())


# 删除会话本身，依靠外键级联删除消息。
def delete_conversation(conv_id: str) -> int:
    """删除会话；messages 通过外键 ON DELETE CASCADE 一并删除。返回受影响会话行数。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            return cur.execute("DELETE FROM conversations WHERE id = %s", (conv_id,))
    finally:
        conn.close()


# 只删当前会话的消息，保留会话及其风格设置。
def clear_messages(conv_id: str) -> int:
    """只清空某个会话的消息（保留会话与其 persona_note 专属性格）。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            return cur.execute("DELETE FROM messages WHERE conv_id = %s", (conv_id,))
    finally:
        conn.close()


# --------------------------------------------------------------------------- #
# 消息
# --------------------------------------------------------------------------- #
def recent_for_reflection(conv_id: str):
    """只读最近 12 条消息的角色和正文，保持原有的 6 轮上下文范围。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT role, content FROM messages WHERE conv_id=%s "
                        "ORDER BY id DESC LIMIT 12", (conv_id,))
            return list(reversed(cur.fetchall()))
    finally:
        conn.close()


# 按消息编号从小到大读取，使浏览器能还原对话顺序。
def list_messages(conv_id: str) -> List[Dict[str, Any]]:
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, role, content, thinking, model, created_at
                FROM messages
                WHERE conv_id = %s
                ORDER BY id ASC
                """,
                (conv_id,),
            )
            return list(cur.fetchall())
    finally:
        conn.close()


def recent_user_messages(conv_id: str):
    """记忆工具仅查当前任务最近 40 条用户消息，按从旧到新返回。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT LEFT(content, 1500) AS content FROM messages "
                "WHERE conv_id = %s AND role = 'user' ORDER BY id DESC LIMIT 40",
                (conv_id,),
            )
            return [row["content"] for row in reversed(cur.fetchall())]
    finally:
        conn.close()


# 迁移时检查已保存的消息是否与旧记录前缀匹配，只追加缺失部分。
def import_legacy(cid, title, created, updated, summary, note, history):
    """锁定同一会话，重试时仅补齐与旧数据完全匹配的前缀之后的消息。"""
    entries = []
    for turn in history:
        if not isinstance(turn, dict):
            raise ValueError("旧记录格式错误")
        for key, role in (("user", "user"), ("ai", "assistant")):
            content = (turn.get(key) or "").strip()
            if content:
                entries.append((role, content))
    conn = get_conn()
    try:
        # 一条旧会话作为一个事务导入，发生冲突或写入失败时可整体撤回。
        conn.begin()
        with conn.cursor() as cur:
            cur.execute("INSERT INTO conversations "
                        "(id,title,created_at,updated_at,summary,persona_note) "
                        "VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE id=id",
                        (cid, title, created, updated, summary, note))
            cur.execute("SELECT role,content FROM messages WHERE conv_id=%s "
                        "ORDER BY id FOR UPDATE", (cid,))
            prior = [(m["role"], m["content"]) for m in cur.fetchall()]
            common = min(len(prior), len(entries))
            if prior[:common] != entries[:common]:
                raise ValueError("旧会话与数据库内容冲突，已保留两边原始记录")
            rows = [(cid, role, text, created + i)
                    for i, (role, text) in enumerate(entries) if i >= len(prior)]
            if rows:
                cur.executemany("INSERT INTO messages (conv_id,role,content,created_at) "
                                "VALUES (%s,%s,%s,%s)", rows)
        conn.commit()
        return len(rows)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# 在同一事务中保存提问、回答、模型信息和相关任务字段。
def read_personality(conv_id):
    """从同一个连接读取全局设置和本任务反馈。只读短句，避免加载代码和长文。"""
    conn = get_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT pref_key,pref_value FROM assistant_defaults")
            profile = {row["pref_key"]: json.loads(row["pref_value"]) for row in cur.fetchall()
                       if row["pref_key"] in ("name", "ending", "each", "tone", *long_memory.LABELS)
                       or long_memory.record_key(row["pref_key"])}
            cur.execute(
                "SELECT CASE WHEN CHAR_LENGTH(content) <= 40 THEN content ELSE '' END AS feedback "
                "FROM messages WHERE conv_id=%s AND role='user' ORDER BY id DESC LIMIT 40", (conv_id,))
            feedback = [{"user": row["feedback"]} for row in reversed(cur.fetchall())]
            return profile, feedback
    finally:
        conn.close()


def save_turn(cid, question, answer, thinking, model, title, note, *, defaults=None):
    """一次提交两条消息及相关任务信息，避免半轮对话进入历史。"""
    conn = get_conn()
    try:
        conn.begin()
        with conn.cursor() as cur:
            ts = now_ms()
            cur.execute("INSERT INTO conversations (id,title,created_at,updated_at) "
                        "VALUES (%s,%s,%s,%s) ON DUPLICATE KEY UPDATE "
                        "title=IF(title='' OR title='新工作任务',%s,title), updated_at=%s",
                        (cid, title, ts, ts, title, ts))
            cur.execute("INSERT INTO messages (conv_id,role,content,thinking,model,created_at) "
                        "VALUES (%s,'user',%s,NULL,NULL,%s),(%s,'assistant',%s,%s,%s,%s)",
                        (cid, question, ts, cid, answer, thinking, model, ts))
            if note is not None:
                cur.execute("UPDATE conversations SET persona_note=%s WHERE id=%s", (note, cid))
            # 只写本轮请求的变更，与聊天内容一起提交或回滚。
            _write_defaults(cur, defaults)
        # 两条消息和任务信息都写入后再提交，避免只保留问题而丢失回答。
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _write_defaults(cur, defaults):
    for key, value in sorted((defaults or {}).items()):
        if long_memory.record_key(key):
            if value is not None and not long_memory.valid_record(key, value):
                raise ValueError("无效经历或习惯")
        elif key not in ("name", "ending", "each", "tone", *long_memory.LABELS):
            raise ValueError("不支持的偏好字段")
        if key in long_memory.LABELS and value is not None and not long_memory.valid(value):
            raise ValueError("无效长期记忆")
        if value is None:
            cur.execute("DELETE FROM assistant_defaults WHERE pref_key=%s", (key,))
        else:
            encoded = json.dumps(value, ensure_ascii=False)
            cur.execute("INSERT INTO assistant_defaults (pref_key,pref_value) VALUES (%s,%s) "
                        "ON DUPLICATE KEY UPDATE pref_value=%s", (key, encoded, encoded))


def change_defaults(defaults):
    """偏好面板独立保存，不向对话插入设置命令。"""
    conn = get_conn()
    try:
        conn.begin()
        with conn.cursor() as cur:
            _write_defaults(cur, defaults)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
