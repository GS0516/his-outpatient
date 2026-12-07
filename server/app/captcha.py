"""图形验证码（人机验证）：进程内实现，零第三方依赖。

生成 4 位字符的 SVG 验证码（含随机颜色、旋转、干扰线），返回 base64 的 data URI，
前端直接以 <img> 展示。验证码 5 分钟过期、一次性使用（校验后即删）。

单实例部署够用；多副本请换 Redis 存储，接口保持不变。
"""
import base64
import random
import secrets
import threading
import time

# 排除易混淆字符：0/O、1/I/L
_CHARS = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_LEN = 4
_TTL = 300  # 秒

_lock = threading.Lock()
_store: dict[str, tuple[str, float]] = {}  # captcha_id -> (answer, expires_at)


def _prune() -> None:
    now = time.monotonic()
    for k in [k for k, (_, exp) in _store.items() if exp <= now]:
        _store.pop(k, None)


def issue() -> tuple[str, str]:
    """生成验证码，返回 (captcha_id, svg_data_uri)。"""
    _prune()
    answer = "".join(secrets.choice(_CHARS) for _ in range(_LEN))
    captcha_id = secrets.token_hex(16)
    with _lock:
        _store[captcha_id] = (answer, time.monotonic() + _TTL)
    return captcha_id, _render_svg(answer)


def verify(captcha_id: str, code: str) -> bool:
    """校验并销毁验证码（一次性）。"""
    _prune()
    key = (captcha_id or "").strip()
    with _lock:
        entry = _store.pop(key, None)
    if entry is None:
        return False
    answer, _exp = entry
    return (code or "").strip().upper() == answer


def _render_svg(answer: str) -> str:
    """绘制带干扰的 SVG 验证码图片，返回 data URI 字符串。"""
    w, h = 120, 44
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
             f'viewBox="0 0 {w} {h}">']
    parts.append(f'<rect width="{w}" height="{h}" rx="8" fill="#f2f7fc"/>')

    # 干扰线
    for _ in range(6):
        x1, y1 = random.randint(0, w), random.randint(0, h)
        x2, y2 = random.randint(0, w), random.randint(0, h)
        color = _rand_color(160, 200)
        parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="{color}" stroke-width="1"/>')

    # 噪点
    for _ in range(24):
        cx, cy = random.randint(0, w), random.randint(0, h)
        color = _rand_color(140, 190)
        parts.append(f'<circle cx="{cx}" cy="{cy}" r="1" fill="{color}"/>')

    # 字符
    cw = w / _LEN
    for i, ch in enumerate(answer):
        x = cw * i + cw / 2
        y = h / 2 + random.randint(-3, 3)
        angle = random.randint(-22, 22)
        color = _rand_color(20, 90)
        parts.append(
            f'<text x="{x:.0f}" y="{y:.0f}" font-size="26" font-family="Arial, sans-serif" '
            f'font-weight="700" fill="{color}" text-anchor="middle" '
            f'transform="rotate({angle} {x:.0f} {y:.0f})">{ch}</text>')

    parts.append("</svg>")
    svg = "".join(parts)
    b64 = base64.b64encode(svg.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def _rand_color(lo: int, hi: int) -> str:
    r = random.randint(lo, hi)
    g = random.randint(lo, hi)
    b = random.randint(lo, hi)
    return f"#{r:02x}{g:02x}{b:02x}"


def clear_all() -> None:  # 测试用
    with _lock:
        _store.clear()
