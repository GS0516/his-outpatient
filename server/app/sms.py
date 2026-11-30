"""短信验证码：可插拔网关（HTTP Webhook），未配置网关时走演示模式。

环境变量：
    SMS_WEBHOOK   网关地址，收到 POST {"phone": "...", "code": "..."} 视为发送成功
    SMS_KEY       网关鉴权头（可选，Authorization: Bearer）
    SMS_CODE_TTL  验证码有效期秒数，默认 300
    SMS_MAX_TRIES 单个验证码最多校验次数，默认 5
    SMS_DEMO_ECHO 未配置网关时是否把验证码回显给调用方（默认关闭，公网实例慎用）
    SMS_DEMO_ECHO_UNTIL 回显的截止时间（ISO 8601），到点自动关闭，留空表示不限期

未配置 SMS_WEBHOOK 时不真的发短信：验证码写入日志，方便课程演示；
只有显式设置 SMS_DEMO_ECHO=1 时才会在接口响应里回显验证码。
"""
import logging
import os
import secrets
import threading
import time
from datetime import datetime, timezone

import httpx

log = logging.getLogger("his.sms")

WEBHOOK = (os.getenv("SMS_WEBHOOK") or "").strip()
API_KEY = (os.getenv("SMS_KEY") or "").strip()
TTL = int(os.getenv("SMS_CODE_TTL", "300"))
MAX_TRIES = int(os.getenv("SMS_MAX_TRIES", "5"))
TIMEOUT = float(os.getenv("SMS_TIMEOUT", "8"))
DEMO_MODE = not WEBHOOK
DEMO_ECHO = (os.getenv("SMS_DEMO_ECHO") or "").strip().lower() in ("1", "true", "yes", "on")
DEMO_ECHO_UNTIL = (os.getenv("SMS_DEMO_ECHO_UNTIL") or "").strip()


def demo_echo_allowed() -> bool:
    """演示回显是否生效：需同时满足 演示模式 + 开关 + 未过期。"""
    if not (DEMO_MODE and DEMO_ECHO):
        return False
    if not DEMO_ECHO_UNTIL:
        return True
    try:
        until = datetime.fromisoformat(DEMO_ECHO_UNTIL.replace("Z", "+00:00"))
    except ValueError:
        log.warning("SMS_DEMO_ECHO_UNTIL 格式无法解析，按不限期处理：%s", DEMO_ECHO_UNTIL)
        return True
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) < until

_lock = threading.Lock()
_codes: dict[str, dict] = {}


def mask_phone(phone: str) -> str:
    p = (phone or "").strip()
    if len(p) < 7:
        return "未绑定"
    return f"{p[:3]}****{p[-4:]}"


def issue(key: str) -> str:
    code = f"{secrets.randbelow(1_000_000):06d}"
    with _lock:
        _codes[key] = {"code": code, "expire": time.monotonic() + TTL, "tries": 0}
    return code


def verify(key: str, code: str) -> bool:
    """校验并消费验证码；次数用尽或过期即失效。"""
    with _lock:
        item = _codes.get(key)
        if not item:
            return False
        if item["expire"] <= time.monotonic():
            _codes.pop(key, None)
            return False
        item["tries"] += 1
        if item["tries"] > MAX_TRIES:
            _codes.pop(key, None)
            return False
        if secrets.compare_digest(item["code"], (code or "").strip()):
            _codes.pop(key, None)
            return True
        return False


def clear(key: str) -> None:
    with _lock:
        _codes.pop(key, None)


def send(phone: str, code: str) -> bool:
    """调用网关；未配置网关返回 False（演示模式，调用方负责回显）。"""
    if DEMO_MODE:
        log.warning("演示模式：给 %s 的验证码为 %s（未配置 SMS_WEBHOOK）", mask_phone(phone), code)
        return False
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    try:
        resp = httpx.post(WEBHOOK, json={"phone": phone, "code": code}, headers=headers, timeout=TIMEOUT)
        resp.raise_for_status()
        return True
    except Exception as exc:                     # 网关异常不阻断重置流程，由调用方报错
        log.warning("短信发送失败：%s", exc)
        raise
