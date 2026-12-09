"""系统管理 API：审计日志查询、药品 CSV 批量导入（服务端逐行校验）。"""
import csv
import io
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import sms
from ..db import get_db
from ..demo_data import NON_CLINICAL_DEPTS
from ..models import AuditLog, Drug, User
from ..schemas import PasswordResetIn, UserIn, UserPatchIn
from ..security import audit, hash_password, password_problem, random_password, require_roles

router = APIRouter(prefix="/api/admin", tags=["admin"])

MAX_UPLOAD_BYTES = 2 * 1024 * 1024          # CSV 上限 2MB，避免一次性读入超大文件
MAX_IMPORT_LINES = 5000


@router.get("/audit")
def audit_logs(action: str | None = None, username: str | None = None, date: str | None = None,
               limit: int = 200,
               user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action == action)
    if username:
        q = q.filter(AuditLog.username == username)
    if date:
        try:
            day = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD")
        q = q.filter(AuditLog.created_at >= day)
    rows = q.order_by(AuditLog.id.desc()).limit(max(1, min(limit, 500))).all()
    return [{
        "id": r.id, "time": r.created_at.strftime("%Y-%m-%d %H:%M:%S"), "username": r.username,
        "name": r.name, "role": r.role, "action": r.action, "objectType": r.object_type,
        "objectId": r.object_id, "detail": r.detail, "ip": r.ip,
    } for r in rows]


@router.post("/drugs/import")
async def import_drugs(request: Request, file: UploadFile = File(...), encoding: str = "utf-8",
                       user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    raw = await file.read()
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=f"文件超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB 上限")
    try:
        text = raw.decode(encoding)
    except (LookupError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail=f"文件编码无法按 {encoding} 解析，请改用 utf-8 或 gbk")

    lines = [l for l in text.replace("\r", "").split("\n") if l.strip()]
    if not lines:
        raise HTTPException(status_code=400, detail="文件为空")
    if len(lines) > MAX_IMPORT_LINES:
        raise HTTPException(status_code=413, detail=f"单次导入行数超过上限 {MAX_IMPORT_LINES}")
    has_header = any(k in lines[0] for k in ("通用名", "药品名称", "generic"))
    start = 1 if has_header else 0

    # 兼容旧模板：前 7 列为必填；第 8、9 列为可选的批次与效期。
    # 未提供时批次默认按导入日期生成，效期留空（不再伪造固定值）。
    ok, failed, duplicates = 0, [], []
    seen: set[tuple[str, str]] = set()
    for idx in range(start, len(lines)):
        cols = [c.strip() for c in next(csv.reader([lines[idx]]))]
        line_no = idx + 1
        if len(cols) < 7:
            failed.append({"line": line_no, "raw": lines[idx], "reason": "列数不足（需 7 列）"})
            continue
        generic, trade, spec, form, price_s, ins, stock_s = cols[:7]
        batch = cols[7] if len(cols) > 7 else ""
        expiry = cols[8] if len(cols) > 8 else ""
        if not generic or not spec or not form or not price_s or not ins:
            failed.append({"line": line_no, "raw": lines[idx], "reason": "必填项缺失（通用名/规格/剂型/单价/医保类别）"})
            continue
        try:
            price = float(price_s)
            if price <= 0:
                raise ValueError
        except ValueError:
            failed.append({"line": line_no, "raw": lines[idx], "reason": f"单价非法：{price_s}"})
            continue
        try:
            stock = int(float(stock_s or 0))
            if stock < 0:
                raise ValueError
        except ValueError:
            failed.append({"line": line_no, "raw": lines[idx], "reason": f"库存数量非法：{stock_s}"})
            continue
        if ins not in ("甲", "乙", "自费"):
            failed.append({"line": line_no, "raw": lines[idx], "reason": f"医保类别只能是 甲/乙/自费：{ins}"})
            continue
        if expiry:
            try:
                datetime.strptime(expiry, "%Y-%m-%d")
            except ValueError:
                failed.append({"line": line_no, "raw": lines[idx], "reason": f"效期格式应为 YYYY-MM-DD：{expiry}"})
                continue
        if (generic, spec) in seen or db.query(Drug).filter(Drug.generic == generic, Drug.spec == spec).first():
            duplicates.append({"line": line_no, "name": generic, "reason": "同通用名同规格已存在"})
            continue
        seen.add((generic, spec))
        code = f"Y9{ok + 1:03d}"
        while db.get(Drug, code):
            code = f"Y9{ok + 1:03d}{len(duplicates) + len(failed)}"
        db.add(Drug(code=code, generic=generic, trade=trade, spec=spec, form=form, unit="盒",
                    price=price, cost=round(price * 0.72, 2), ins=ins, stock=stock, low=max(10, stock // 5),
                    batch=batch or ("IMP" + datetime.now().strftime("%Y%m%d")), expiry=expiry,
                    usage="遵医嘱", indication="批量导入，待维护", contra="待维护"))
        ok += 1

    audit(db, user, "药品批量导入", "drug", file.filename or "csv",
          f"成功 {ok} 条，失败 {len(failed)} 条，重复 {len(duplicates)} 条", request)
    db.commit()
    return {"success": ok, "failed": failed, "duplicates": duplicates}


# ---------------------------------------------------------------- 账号发放
PHONE_RE = re.compile(r"^1[3-9]\d{9}$")


def user_row(u: User) -> dict:
    return {"id": u.id, "username": u.username, "name": u.name, "role": u.role,
            "dept": u.dept, "title": u.title, "phone": u.phone or "",
            "phoneMasked": sms.mask_phone(u.phone), "active": bool(u.active)}


def check_phone(phone: str) -> str:
    phone = (phone or "").strip()
    if phone and not PHONE_RE.match(phone):
        raise HTTPException(status_code=400, detail="手机号格式不正确")
    return phone


def active_admins_except(db: Session, uid: str) -> int:
    return db.query(User).filter(User.role == "admin", User.active.is_(True),
                                 User.id != uid).count()


def next_user_id(db: Session) -> str:
    nums = [int(u.id[1:]) for u in db.query(User).all() if u.id.startswith("U") and u.id[1:].isdigit()]
    return f"U{(max(nums) + 1 if nums else 1):03d}"


@router.get("/users")
def list_users(user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    return [user_row(u) for u in db.query(User).order_by(User.id).all()]


@router.post("/users", status_code=201)
def create_user(payload: UserIn, request: Request,
                user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    username = payload.username.strip().lower()
    if db.query(User).filter(func.lower(User.username) == username).first():
        raise HTTPException(status_code=409, detail=f"账号已存在：{username}")

    raw_password = payload.password or random_password()
    problem = password_problem(raw_password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)

    dept = payload.dept.strip()
    if payload.role == "doctor" and dept in NON_CLINICAL_DEPTS:
        raise HTTPException(status_code=400,
                            detail=f"「{dept}」是非临床科室，不设医生账号")

    new_user = User(
        id=next_user_id(db), username=username, name=payload.name.strip(), role=payload.role,
        dept=dept, title=payload.title.strip(), phone=check_phone(payload.phone),
        password_hash=hash_password(raw_password), active=True,
    )
    db.add(new_user)
    audit(db, user, "创建账号", "user", new_user.id,
          f"{username} · 角色 {payload.role} · 科室 {new_user.dept}", request)
    db.commit()
    db.refresh(new_user)
    # 口令只在这里返回一次，不落库、不入审计
    return {"user": user_row(new_user), "password": raw_password}


@router.patch("/users/{uid}")
def update_user(uid: str, payload: UserPatchIn, request: Request,
                user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    target = db.get(User, uid)
    if not target:
        raise HTTPException(status_code=404, detail="账号不存在")

    changes = payload.model_dump(exclude_none=True)
    if "phone" in changes:
        changes["phone"] = check_phone(changes["phone"])

    if changes.get("active") is False:
        if target.id == user.id:
            raise HTTPException(status_code=400, detail="不能停用当前登录的账号")
        if target.role == "admin" and active_admins_except(db, target.id) == 0:
            raise HTTPException(status_code=400, detail="至少需要保留一个启用状态的管理员")

    if changes.get("role") == "doctor" and target.role == "admin":
        if target.id == user.id:
            raise HTTPException(status_code=400, detail="不能降级当前登录的管理员账号")
        if active_admins_except(db, target.id) == 0:
            raise HTTPException(status_code=400, detail="至少需要保留一个启用的管理员")

    for key, value in changes.items():
        setattr(target, key, value.strip() if isinstance(value, str) else value)

    detail = "、".join(f"{k}={v}" for k, v in changes.items() if k != "phone")
    audit(db, user, "修改账号", "user", target.id, f"{target.username} · {detail or '无变化'}", request)
    db.commit()
    db.refresh(target)
    return user_row(target)


@router.post("/users/{uid}/reset-password")
def reset_password(uid: str, payload: PasswordResetIn, request: Request,
                   user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    target = db.get(User, uid)
    if not target:
        raise HTTPException(status_code=404, detail="账号不存在")

    raw_password = payload.password or random_password()
    problem = password_problem(raw_password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)

    target.password_hash = hash_password(raw_password)
    audit(db, user, "重置账号口令", "user", target.id, target.username, request)
    db.commit()
    return {"username": target.username, "password": raw_password}
