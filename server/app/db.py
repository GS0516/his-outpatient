"""数据库连接与会话（SQLite，可通过 DATABASE_URL 切换到 PostgreSQL）。"""
import logging
import os
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB = BASE_DIR / "data" / "his.db"
DEFAULT_DB.parent.mkdir(parents=True, exist_ok=True)

DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{DEFAULT_DB}")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)

log = logging.getLogger("his.db")


class Base(DeclarativeBase):
    pass


# 轻量迁移：只做 add column，避免为了加字段重建库。
# 新增列时在这里登记，启动时自动补齐；表不存在时（首次建库）直接跳过。
COLUMN_MIGRATIONS: dict[str, dict[str, str]] = {
    "users": {
        "phone": "VARCHAR(20) DEFAULT ''",
        "level": "VARCHAR(16) DEFAULT ''",     # 留空表示按职称推导
    },
    "admissions": {
        "visit_id": "VARCHAR(32) DEFAULT ''",
        "from_dept": "VARCHAR(64) DEFAULT ''",
        "to_dept": "VARCHAR(64) DEFAULT ''",
        "ward": "VARCHAR(64) DEFAULT ''",
        "bed": "VARCHAR(32) DEFAULT ''",
        "reason": "TEXT DEFAULT ''",
        "diagnosis": "TEXT DEFAULT ''",
        "urgent": "BOOLEAN DEFAULT 0",
        "doctor": "VARCHAR(64) DEFAULT ''",
        "cancel_reason": "TEXT DEFAULT ''",
        "canceled_by": "VARCHAR(64) DEFAULT ''",
        "canceled_at": "VARCHAR(32) DEFAULT ''",
    },
    "surgeries": {
        "visit_id": "VARCHAR(32) DEFAULT ''",
        "kind": "VARCHAR(32) DEFAULT ''",
        "part": "VARCHAR(64) DEFAULT ''",
        "preop": "TEXT DEFAULT ''",
        "indication": "TEXT DEFAULT ''",
        "plan": "TEXT DEFAULT ''",
        "anes": "VARCHAR(32) DEFAULT ''",
        "elective": "BOOLEAN DEFAULT 1",
        "doctor": "VARCHAR(64) DEFAULT ''",
        "cancel_reason": "TEXT DEFAULT ''",
        "canceled_by": "VARCHAR(64) DEFAULT ''",
        "canceled_at": "VARCHAR(32) DEFAULT ''",
    },
}


def migrate() -> None:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    for table, columns in COLUMN_MIGRATIONS.items():
        if table not in tables:
            continue
        existing = {c["name"] for c in insp.get_columns(table)}
        missing = {name: ddl for name, ddl in columns.items() if name not in existing}
        if not missing:
            continue
        with engine.begin() as conn:
            for name, ddl in missing.items():
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
                log.warning("迁移：%s 表补充字段 %s", table, name)

    # 存量账号的权限等级按职称回填（留空表示按职称推导）
    if "users" in tables and "level" in {c["name"] for c in insp.get_columns("users")}:
        with engine.begin() as conn:
            rows = conn.execute(text(
                "SELECT id, title, level FROM users WHERE COALESCE(level,'') = ''")).fetchall()
            for uid, title, _lv in rows:
                level = ""
                for name in ("主任医师", "副主任医师", "主治医师", "住院医师"):
                    if name in (title or ""):
                        level = name
                        break
                if level:
                    conn.execute(text("UPDATE users SET level=:lv WHERE id=:id"),
                                {"lv": level, "id": uid})
            if rows:
                log.warning("迁移：按职称回填 %d 个账号的权限等级", len(rows))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
