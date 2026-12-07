"""认证与令牌。"""
import pytest

from app import captcha
from app.routers import auth as auth_router


def test_login_ok(client):
    r = client.post("/api/auth/login", json={"username": "doctor", "password": "Doctor@123"})
    assert r.status_code == 200
    body = r.json()
    assert body["token"].count(".") == 2
    assert body["user"]["role"] == "doctor"

    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.status_code == 200
    assert me.json()["username"] == "doctor"


def test_login_wrong_password(client):
    r = client.post("/api/auth/login", json={"username": "doctor", "password": "wrong"})
    assert r.status_code == 401


def test_me_requires_token(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer forged.token"}).status_code == 401


def test_token_tamper_rejected(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "Admin@123"})
    token = r.json()["token"]
    head, payload, sig = token.split(".")
    forged = f"{head}.{payload}.{sig[:-4]}0000"
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_login_requires_captcha_when_enabled(client, monkeypatch):
    """人机验证完整闭环：开启开关 → 无验证码被拒 → 正确验证码可登录。"""
    monkeypatch.setattr(auth_router, "CAPTCHA_ENABLED", True)
    captcha.clear_all()

    # 1) 不带验证码 → 400 拒绝
    r = client.post("/api/auth/login", json={"username": "doctor", "password": "Doctor@123"})
    assert r.status_code == 400
    assert "验证码" in r.json()["detail"]

    # 2) 获取验证码，从内存读答案
    cid, svg = captcha.issue()
    assert svg.startswith("data:image/svg+xml;base64,")
    with captcha._lock:
        answer = captcha._store[cid][0]

    # 3) 正确验证码 → 200
    r = client.post("/api/auth/login", json={
        "username": "doctor", "password": "Doctor@123",
        "captchaId": cid, "captchaCode": answer})
    assert r.status_code == 200, r.text

    # 4) 同一验证码复用 → 400（一次性）
    r2 = client.post("/api/auth/login", json={
        "username": "doctor", "password": "Doctor@123",
        "captchaId": cid, "captchaCode": answer})
    assert r2.status_code == 400

    monkeypatch.undo()
    captcha.clear_all()
