"""账号发放：管理员建号、停用、重置口令，以及越权与口令强度校验。"""
import pytest


def new_payload(**over):
    data = {"username": "zhangsan", "name": "张三", "role": "doctor",
            "dept": "内科", "title": "主治医师", "password": "Test@1234"}
    data.update(over)
    return data


def test_users_admin_only(client, doctor):
    assert client.get("/api/admin/users", headers=doctor).status_code == 403
    assert client.post("/api/admin/users", json=new_payload(), headers=doctor).status_code == 403


def test_users_list_contains_seed_accounts(client, admin):
    rows = client.get("/api/admin/users", headers=admin).json()
    names = {r["username"] for r in rows}
    assert {"doctor", "admin"} <= names
    assert all("password" not in r and "password_hash" not in r for r in rows)


def test_create_user_and_login(client, admin):
    r = client.post("/api/admin/users", json=new_payload(username="li_si", name="李四"), headers=admin)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["user"]["username"] == "li_si"
    assert body["user"]["active"] is True
    assert len(body["password"]) >= 8

    login = client.post("/api/auth/login", json={"username": "li_si", "password": body["password"]})
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "doctor"


def test_username_normalized_and_case_insensitive_login(client, admin):
    r = client.post("/api/admin/users",
                    json=new_payload(username="WangWu", name="王五", password="Case@1234"), headers=admin)
    assert r.status_code == 201
    assert r.json()["user"]["username"] == "wangwu"
    # 大小写不同的输入也能登录
    assert client.post("/api/auth/login",
                       json={"username": "WANGWU", "password": "Case@1234"}).status_code == 200


def test_create_user_weak_password_rejected(client, admin):
    r = client.post("/api/admin/users",
                    json=new_payload(username="weak1", password="abc"), headers=admin)
    assert r.status_code == 400
    assert "至少" in r.json()["detail"]

    r = client.post("/api/admin/users",
                    json=new_payload(username="weak2", password="abcdefgh"), headers=admin)
    assert r.status_code == 400
    assert "数字" in r.json()["detail"]


def test_duplicate_username_conflict(client, admin):
    assert client.post("/api/admin/users", json=new_payload(username="dup_user"), headers=admin).status_code == 201
    assert client.post("/api/admin/users", json=new_payload(username="dup_user"), headers=admin).status_code == 409
    assert client.post("/api/admin/users", json=new_payload(username="DUP_USER"), headers=admin).status_code == 409


def test_generated_password_when_blank(client, admin):
    r = client.post("/api/admin/users",
                    json=new_payload(username="auto_pw", password=""), headers=admin)
    assert r.status_code == 201
    pw = r.json()["password"]
    assert len(pw) >= 12 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw)
    assert client.post("/api/auth/login", json={"username": "auto_pw", "password": pw}).status_code == 200


def test_new_admin_can_access_audit(client, admin):
    r = client.post("/api/admin/users",
                    json=new_payload(username="admin2", name="管理员二", role="admin",
                                     dept="信息科", password="Admin2@123"), headers=admin)
    assert r.status_code == 201
    token = client.post("/api/auth/login",
                        json={"username": "admin2", "password": "Admin2@123"}).json()["token"]
    assert client.get("/api/admin/audit", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_deactivate_and_reactivate(client, admin):
    r = client.post("/api/admin/users", json=new_payload(username="temp_doc"), headers=admin)
    uid, pw = r.json()["user"]["id"], r.json()["password"]

    assert client.patch(f"/api/admin/users/{uid}", json={"active": False}, headers=admin).status_code == 200
    assert client.post("/api/auth/login", json={"username": "temp_doc", "password": pw}).status_code == 403

    assert client.patch(f"/api/admin/users/{uid}", json={"active": True}, headers=admin).status_code == 200
    assert client.post("/api/auth/login", json={"username": "temp_doc", "password": pw}).status_code == 200


def test_cannot_deactivate_self(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    r = client.patch(f"/api/admin/users/{me['id']}", json={"active": False}, headers=admin)
    assert r.status_code == 400
    assert "当前登录" in r.json()["detail"]


def test_reset_password(client, admin):
    r = client.post("/api/admin/users", json=new_payload(username="reset_me"), headers=admin)
    uid, old = r.json()["user"]["id"], r.json()["password"]

    r2 = client.post(f"/api/admin/users/{uid}/reset-password", json={"password": ""}, headers=admin)
    assert r2.status_code == 200
    new = r2.json()["password"]
    assert new != old
    assert client.post("/api/auth/login", json={"username": "reset_me", "password": old}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "reset_me", "password": new}).status_code == 200

    weak = client.post(f"/api/admin/users/{uid}/reset-password", json={"password": "short"}, headers=admin)
    assert weak.status_code == 400


def test_patch_unknown_user_404(client, admin):
    assert client.patch("/api/admin/users/U999", json={"active": False}, headers=admin).status_code == 404
    assert client.post("/api/admin/users/U999/reset-password", json={}, headers=admin).status_code == 404


def test_account_operations_are_audited(client, admin):
    rows = client.get("/api/admin/audit", params={"limit": 200}, headers=admin).json()
    actions = {r["action"] for r in rows}
    assert "创建账号" in actions
    assert "重置账号口令" in actions
    # 审计不记口令
    assert all("Test@1234" not in (r.get("detail") or "") for r in rows)
