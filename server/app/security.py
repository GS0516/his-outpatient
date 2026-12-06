"""认证、授权与审计。"""
import os
import re
import secrets
import string
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, User

SECRET = os.getenv("JWT_SECRET", "dev-only-secret-please-replace-with-32bytes-min")
ALGORITHM = "HS256"
SESSION_HOURS = int(os.getenv("SESSION_HOURS", "8"))

MIN_PASSWORD_LEN = 8
MAX_PASSWORD_LEN = 128

bearer = HTTPBearer(auto_error=False)


def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def password_problem(raw: str) -> str | None:
    """口令强度校验；合规返回 None。管理员建号与重置口令共用。"""
    if not raw or len(raw) < MIN_PASSWORD_LEN:
        return f"口令至少 {MIN_PASSWORD_LEN} 位"
    if len(raw) > MAX_PASSWORD_LEN:
        return f"口令不能超过 {MAX_PASSWORD_LEN} 位"
    if not re.search(r"[A-Za-z]", raw):
        return "口令需包含字母"
    if not re.search(r"\d", raw):
        return "口令需包含数字"
    return None


def random_password(length: int = 12) -> str:
    """生成一个必定满足强度要求的初始口令。"""
    alphabet = string.ascii_letters + string.digits
    while True:
        candidate = "".join(secrets.choice(alphabet) for _ in range(length))
        if password_problem(candidate) is None:
            return candidate


def create_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "username": user.username,
        "name": user.name,
        "role": user.role,
        "dept": user.dept,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=SESSION_HOURS)).timestamp()),
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status_code=401, detail="未登录或登录已过期")
    try:
        payload = jwt.decode(creds.credentials, SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="令牌无效或已过期")
    user = db.get(User, payload.get("sub"))
    if not user or not user.active:
        raise HTTPException(status_code=401, detail="账号不存在或已停用")
    return user


# 医生权限等级（规范第三条第 10 款：提供医生权限管理，如部门、等级、功能等）
# 等级越高，可执行的高阶操作越多。手术/收入院属高阶操作，需主治医师及以上。
DOCTOR_LEVELS = ["住院医师", "主治医师", "副主任医师", "主任医师"]
LEVEL_RANK = {name: i for i, name in enumerate(DOCTOR_LEVELS)}
DEFAULT_LEVEL = "住院医师"
LEVEL_MIN_ROLE = {
    "手术申请": "主治医师",
    "收入院申请": "主治医师",
}
SURGERY_ROLES = ("doctor", "admin")


def require_roles(*roles: str):
    def dependency(user: User = Depends(get_current_user)) -> User:
        if roles and user.role not in roles:
            raise HTTPException(status_code=403, detail=f"当前角色【{user.role}】无权执行该操作")
        return user

    return dependency


def doctor_level(user: User) -> str:
    """取医生权限等级。

    等级与职称对应：主任医师 > 副主任医师 > 主治医师 > 住院医师。
    users.level 为管理员显式设置时优先采用（可在账号管理中调整）；
    留空时按职称推导，保证按职称建的账号天然有对应权限。
    管理员按主任医师计（其权限高于任何临床医生）。
    """
    if user.role == "admin":
        return "主任医师"
    lv = (user.level or "").strip()
    if lv in LEVEL_RANK:
        return lv
    title = (user.title or "").strip()
    for name in DOCTOR_LEVELS:
        if name in title:
            return name
    return DEFAULT_LEVEL


def level_at_least(user: User, required: str) -> bool:
    return LEVEL_RANK.get(doctor_level(user), 0) >= LEVEL_RANK.get(required, 0)


def require_level(minimum: str, roles: tuple[str, ...] = ("doctor",)):
    """等级 + 角色双重门槛。

    仅靠等级不够：管理员按主任医师计会被放行，但它是只读角色；
    仅靠角色不够：住院医师也能开手术申请。
    因此高阶操作要求「角色是医生」且「等级达标」。
    """
    def dependency(user: User = Depends(get_current_user)) -> User:
        if roles and user.role not in roles:
            raise HTTPException(status_code=403,
                                detail=f"当前角色【{user.role}】无权执行该操作")
        if not level_at_least(user, minimum):
            raise HTTPException(
                status_code=403,
                detail=f"当前等级【{doctor_level(user)}】无权执行该操作，需 {minimum} 及以上")
        return user

    return dependency


def audit(db: Session, user: User | None, action: str, obj_type: str = "", obj_id: str = "",
          detail: str = "", request: Request | None = None) -> None:
    ip = ""
    if request is not None and request.client is not None:
        ip = request.client.host
    db.add(AuditLog(
        user_id=user.id if user else "anonymous",
        username=user.username if user else "anonymous",
        name=user.name if user else "匿名",
        role=user.role if user else "anonymous",
        action=action,
        object_type=obj_type,
        object_id=str(obj_id or ""),
        detail=detail,
        ip=ip or "127.0.0.1",
    ))
