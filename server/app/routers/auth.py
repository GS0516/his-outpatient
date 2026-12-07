"""认证路由：登录（含失败限速与临时锁定）、当前用户、登录页自助重置口令。"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import captcha, ratelimit, sms
from ..config import CAPTCHA_ENABLED
from ..db import get_db
from ..demo_data import DEPT_DOCTORS
from ..models import User
from ..schemas import LoginIn, ResetCodeIn, SelfResetIn
from ..security import (audit, create_token, doctor_level, get_current_user, hash_password,
                        password_problem, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.get("/captcha")
def get_captcha():
    """签发图形验证码（人机验证）。返回 captchaId 与 SVG 图片 data URI。"""
    captcha_id, svg = captcha.issue()
    return {"captchaId": captcha_id, "svg": svg}


def user_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "name": u.name, "role": u.role,
            "dept": u.dept, "title": u.title, "level": doctor_level(u),
            "phoneMasked": sms.mask_phone(u.phone)}


def client_ip(request: Request) -> str:
    """取真实来源 IP：反代场景读 X-Forwarded-For 第一跳，否则用 socket 对端。"""
    fwd = request.headers.get("x-forwarded-for", "")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return request.client.host if request.client else "-"


@router.post("/login")
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    key = ratelimit.make_key(payload.username, ip)

    remain = ratelimit.locked_seconds(key)
    if remain:
        audit(db, None, "登录被锁定拦截", "auth", payload.username, f"剩余 {remain}s", request)
        db.commit()
        raise HTTPException(
            status_code=429,
            detail=f"登录失败次数过多，请 {max(1, remain // 60)} 分钟后再试",
            headers={"Retry-After": str(remain)},
        )

    # 人机验证：验证码一次性校验，错误即拒绝（不计入口令失败次数，避免锁死正常用户）
    if CAPTCHA_ENABLED and not captcha.verify(payload.captcha_id, payload.captcha_code):
        raise HTTPException(status_code=400, detail="验证码错误或已过期，请重新输入")

    user = db.query(User).filter(func.lower(User.username) == payload.username.strip().lower()).first()
    if user is None or not verify_password(payload.password, user.password_hash):
        locked = ratelimit.register_failure(key)
        reason = "口令校验未通过" if user else "账号不存在"
        if locked:
            reason += f"；连续失败达 {ratelimit.MAX_FAILS} 次，锁定 {locked}s"
        audit(db, user, "登录失败", "auth", payload.username, reason, request)
        db.commit()
        if locked:
            raise HTTPException(
                status_code=429,
                detail=f"登录失败次数过多，请 {locked // 60} 分钟后再试",
                headers={"Retry-After": str(locked)},
            )
        raise HTTPException(status_code=401, detail="用户名或密码错误")

    if not user.active:
        raise HTTPException(status_code=403, detail="账号已停用")

    ratelimit.reset(key)
    audit(db, user, "登录系统", "auth", user.username, f"角色 {user.role}", request)
    db.commit()
    return {"token": create_token(user), "user": user_dict(user)}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return user_dict(user)


@router.get("/demo-accounts")
def demo_accounts():
    """演示用的各科室账号清单（不含口令，公开接口）。

    供登录页展示「选择科室演示账号」，避免手记账号密码。
    """
    return [{"username": u, "name": n, "dept": d, "title": t}
            for d, u, n, t, _p in DEPT_DOCTORS]


# ---------------------------------------------------------------- 自助找回口令
# 放在登录页：用户本人凭「旧口令」或「绑定手机验证码」重置，管理员不需要经手。
GENERIC_SENT = "如果该账号存在且已绑定手机号，验证码将发送至该号码，请注意查收。"


def find_active_user(db: Session, username: str) -> User | None:
    return (db.query(User)
            .filter(func.lower(User.username) == (username or "").strip().lower(),
                    User.active.is_(True))
            .first())


@router.post("/reset/code")
def reset_code(payload: ResetCodeIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if not ratelimit.hit(f"resetcode:{ip}", 5, 600):
        raise HTTPException(status_code=429, detail="验证码请求过于频繁，请稍后再试")

    target = find_active_user(db, payload.username)
    resp = {"sent": True, "message": GENERIC_SENT, "ttl": sms.TTL}
    if not target or not target.phone:      # 不区分"没这个账号"和"没绑手机"，避免枚举
        return resp

    code = sms.issue(f"user:{target.id}")
    try:
        delivered = sms.send(target.phone, code)
    except Exception:
        sms.clear(f"user:{target.id}")
        raise HTTPException(status_code=502, detail="短信服务暂不可用，请改用旧口令方式")

    audit(db, None, "申请重置验证码", "auth", target.username, sms.mask_phone(target.phone), request)
    db.commit()
    resp["hint"] = sms.mask_phone(target.phone)
    if not delivered and sms.demo_echo_allowed():
        # 演示回显：未接网关且显式开启（可设过期时间），公网实例慎用
        resp["demoCode"] = code
    return resp


@router.post("/reset")
def reset_password(payload: SelfResetIn, request: Request, db: Session = Depends(get_db)):
    ip = client_ip(request)
    if not ratelimit.hit(f"reset:{ip}", 10, 600):
        raise HTTPException(status_code=429, detail="重置尝试过于频繁，请稍后再试")

    target = find_active_user(db, payload.username)
    invalid = HTTPException(status_code=400, detail="账号不存在、已停用，或验证码不正确")
    if not target:
        raise invalid

    if not sms.verify(f"user:{target.id}", payload.sms_code):
        raise invalid
    method = "手机验证码"

    problem = password_problem(payload.password)
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    if verify_password(payload.password, target.password_hash):
        raise HTTPException(status_code=400, detail="新口令不能与旧口令相同")

    target.password_hash = hash_password(payload.password)
    ratelimit.reset(ratelimit.make_key(target.username, ip))
    audit(db, target, "自助重置口令", "auth", target.username, f"验证方式 {method}", request)
    db.commit()
    return {"ok": True, "username": target.username, "verifiedBy": method}
