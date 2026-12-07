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
    "transfers": {
        "visit_id": "VARCHAR(32) DEFAULT ''",
        "from_dept": "VARCHAR(64) DEFAULT ''",
        "to_dept": "VARCHAR(64) DEFAULT ''",
        "reason": "TEXT DEFAULT ''",
        "diagnosis": "TEXT DEFAULT ''",
        "note": "TEXT DEFAULT ''",
        "doctor": "VARCHAR(64) DEFAULT ''",
        "cancel_reason": "TEXT DEFAULT ''",
        "canceled_by": "VARCHAR(64) DEFAULT ''",
        "canceled_at": "VARCHAR(32) DEFAULT ''",
        "received_by": "VARCHAR(64) DEFAULT ''",
        "received_at": "VARCHAR(32) DEFAULT ''",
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

    _ensure_pending_rx_unique_index(tables)


# 同一患者只能有一张「待收费」处方（并发防护，由数据库强制）
_PENDING_RX_INDEX = "CREATE UNIQUE INDEX IF NOT EXISTS uq_prescriptions_pending_per_patient " \
                   "ON prescriptions (patient_id) WHERE status = '待收费'"


def _ensure_pending_rx_unique_index(tables: set[str]) -> None:
    if "prescriptions" not in tables:
        return
    with engine.begin() as conn:
        # 先清理违规数据：同一患者多张待收费处方时，保留最早的一张，其余作废
        dupes = conn.execute(text("""
            SELECT patient_id, COUNT(*) FROM prescriptions
            WHERE status = '待收费' GROUP BY patient_id HAVING COUNT(*) > 1
        """)).fetchall()
        for patient_id, cnt in dupes:
            keep = conn.execute(text(
                "SELECT id FROM prescriptions WHERE patient_id=:pid AND status='待收费' "
                "ORDER BY id LIMIT 1"), {"pid": patient_id}).fetchone()[0]
            conn.execute(text(
                "UPDATE prescriptions SET status='已作废', void_reason='迁移清理：同患者存在多张待收费处方', "
                "void_by='system', void_at=CURRENT_TIMESTAMP "
                "WHERE patient_id=:pid AND status='待收费' AND id != :keep"),
                {"pid": patient_id, "keep": keep})
            log.warning("迁移：患者 %s 存在 %s 张待收费处方，保留 %s 并作废其余", patient_id, cnt, keep)
        try:
            conn.execute(text(_PENDING_RX_INDEX))
            log.info("迁移：已确保「同一患者仅一张待收费处方」唯一索引")
        except Exception as exc:                       # 存量数据仍冲突时记录并跳过
            log.warning("迁移：创建待收费处方唯一索引失败：%s", exc)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
