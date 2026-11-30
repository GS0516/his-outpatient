"""账号发放与自助重置：管理员建号/编辑/停用/重置，登录页旧口令或短信找回。"""
import pytest


def new_payload(**over):
    data = {"username": "zhangsan", "name": "张三", "role": "doctor",
            "dept": "内科", "title": "主治医师", "phone": "", "password": "Test@1234"}
    data.update(over)
    return data


def make_user(client, admin, **over):
    r = client.post("/api/admin/users", json=new_payload(**over), headers=admin)
    assert r.status_code == 201, r.text
    return r.json()["user"], r.json()["password"]


# ---------------------------------------------------------------- 权限
def test_users_admin_only(client, doctor):
    assert client.get("/api/admin/users", headers=doctor).status_code == 403
    assert client.post("/api/admin/users", json=new_payload(), headers=doctor).status_code == 403
    assert client.patch("/api/admin/users/U001", json={"name": "x"}, headers=doctor).status_code == 403
    assert client.post("/api/admin/users/U001/reset-password", json={}, headers=doctor).status_code == 403


def test_users_list_contains_seed_accounts(client, admin):
    rows = client.get("/api/admin/users", headers=admin).json()
    names = {r["username"] for r in rows}
    assert {"doctor", "admin"} <= names
    assert all("password" not in r and "password_hash" not in r for r in rows)
    assert all("phoneMasked" in r for r in rows)


# ---------------------------------------------------------------- 建号
def test_create_user_and_login(client, admin):
    user, pw = make_user(client, admin, username="li_si", name="李四")
    assert user["username"] == "li_si" and user["active"] is True
    assert len(pw) >= 8
    login = client.post("/api/auth/login", json={"username": "li_si", "password": pw})
    assert login.status_code == 200
    assert login.json()["user"]["role"] == "doctor"


def test_username_normalized_and_case_insensitive_login(client, admin):
    user, _ = make_user(client, admin, username="WangWu", name="王五", password="Case@1234")
    assert user["username"] == "wangwu"
    assert client.post("/api/auth/login",
                       json={"username": "WANGWU", "password": "Case@1234"}).status_code == 200


def test_create_user_weak_password_rejected(client, admin):
    r = client.post("/api/admin/users", json=new_payload(username="weak1", password="abc"), headers=admin)
    assert r.status_code == 400 and "至少" in r.json()["detail"]
    r2 = client.post("/api/admin/users", json=new_payload(username="weak2", password="abcdefgh"), headers=admin)
    assert r2.status_code == 400 and "数字" in r2.json()["detail"]


def test_duplicate_username_conflict(client, admin):
    make_user(client, admin, username="dup_user")
    assert client.post("/api/admin/users", json=new_payload(username="dup_user"), headers=admin).status_code == 409
    assert client.post("/api/admin/users", json=new_payload(username="DUP_USER"), headers=admin).status_code == 409


def test_generated_password_when_blank(client, admin):
    r = client.post("/api/admin/users", json=new_payload(username="auto_pw", password=""), headers=admin)
    pw = r.json()["password"]
    assert len(pw) >= 12 and any(c.isdigit() for c in pw) and any(c.isalpha() for c in pw)
    assert client.post("/api/auth/login", json={"username": "auto_pw", "password": pw}).status_code == 200


def test_new_admin_can_access_audit(client, admin):
    make_user(client, admin, username="admin2", name="管理员二", role="admin",
              dept="信息科", password="Admin2@123")
    token = client.post("/api/auth/login",
                        json={"username": "admin2", "password": "Admin2@123"}).json()["token"]
    assert client.get("/api/admin/audit", headers={"Authorization": f"Bearer {token}"}).status_code == 200


# ---------------------------------------------------------------- 编辑
def test_edit_user_fields(client, admin):
    user, _ = make_user(client, admin, username="edit_me")
    uid = user["id"]
    p = client.patch(f"/api/admin/users/{uid}", headers=admin,
                     json={"name": "改名后", "dept": "外科", "title": "主任医师", "phone": "13900002222"})
    assert p.status_code == 200
    body = p.json()
    assert body["name"] == "改名后" and body["dept"] == "外科"
    assert body["phone"] == "13900002222"
    assert body["phoneMasked"].startswith("139") and body["phoneMasked"].endswith("2222")

    assert client.patch(f"/api/admin/users/{uid}", json={"phone": "123"}, headers=admin).status_code == 400
    assert client.patch(f"/api/admin/users/{uid}", json={"phone": ""}, headers=admin).json()["phone"] == ""


def test_role_change_guards(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.patch(f"/api/admin/users/{me['id']}", json={"role": "doctor"}, headers=admin).status_code == 400

    user, _ = make_user(client, admin, username="promote_me")
    up = client.patch(f"/api/admin/users/{user['id']}", json={"role": "admin"}, headers=admin)
    assert up.status_code == 200 and up.json()["role"] == "admin"


def test_patch_unknown_user_404(client, admin):
    assert client.patch("/api/admin/users/U999", json={"active": False}, headers=admin).status_code == 404
    assert client.post("/api/admin/users/U999/reset-password", json={}, headers=admin).status_code == 404


# ---------------------------------------------------------------- 启用/停用
def test_deactivate_and_reactivate(client, admin):
    user, pw = make_user(client, admin, username="temp_doc")
    uid = user["id"]
    assert client.patch(f"/api/admin/users/{uid}", json={"active": False}, headers=admin).status_code == 200
    assert client.post("/api/auth/login", json={"username": "temp_doc", "password": pw}).status_code == 403
    assert client.patch(f"/api/admin/users/{uid}", json={"active": True}, headers=admin).status_code == 200
    assert client.post("/api/auth/login", json={"username": "temp_doc", "password": pw}).status_code == 200


def test_cannot_deactivate_self(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    r = client.patch(f"/api/admin/users/{me['id']}", json={"active": False}, headers=admin)
    assert r.status_code == 400 and "当前登录" in r.json()["detail"]


# ---------------------------------------------------------------- 管理员重置（无需验证）
def test_admin_reset_password(client, admin):
    user, old = make_user(client, admin, username="reset_me")
    uid = user["id"]

    r2 = client.post(f"/api/admin/users/{uid}/reset-password", json={"password": ""}, headers=admin)
    assert r2.status_code == 200, r2.text
    new = r2.json()["password"]
    assert new != old
    assert client.post("/api/auth/login", json={"username": "reset_me", "password": old}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "reset_me", "password": new}).status_code == 200

    weak = client.post(f"/api/admin/users/{uid}/reset-password", json={"password": "short"}, headers=admin)
    assert weak.status_code == 400


# ---------------------------------------------------------------- 登录页自助重置
def test_self_reset_with_old_password(client, admin):
    user, old = make_user(client, admin, username="selfreset", phone="13800001111")
    r = client.post("/api/auth/reset", json={"username": "selfreset", "oldPassword": old,
                                             "password": "Newpass123"})
    assert r.status_code == 200, r.text
    assert r.json()["verifiedBy"] == "旧口令"
    assert client.post("/api/auth/login", json={"username": "selfreset", "password": old}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "selfreset", "password": "Newpass123"}).status_code == 200

    # 新口令不能与旧口令相同
    same = client.post("/api/auth/reset", json={"username": "selfreset", "oldPassword": "Newpass123",
                                                "password": "Newpass123"})
    assert same.status_code == 400


def test_self_reset_rejects_bad_proof(client, admin):
    user, old = make_user(client, admin, username="badproof")
    wrong = client.post("/api/auth/reset", json={"username": "badproof",
                                                 "oldPassword": "nope-1234", "password": "Abcd1234"})
    assert wrong.status_code == 400
    none = client.post("/api/auth/reset", json={"username": "badproof", "password": "Abcd1234"})
    assert none.status_code == 400 and "验证" in none.json()["detail"]
    # 弱口令同样被拦
    weak = client.post("/api/auth/reset", json={"username": "badproof",
                                                "oldPassword": old, "password": "abc"})
    assert weak.status_code == 400


def test_self_reset_with_sms_code(client, admin, monkeypatch):
    from app import sms
    monkeypatch.setattr(sms, "DEMO_ECHO", True)

    user, old = make_user(client, admin, username="sms_doc", phone="13800001111")
    resp = client.post("/api/auth/reset/code", json={"username": "sms_doc"})
    assert resp.status_code == 200
    code = resp.json().get("demoCode")
    assert code and len(code) == 6 and code.isdigit()

    wrong = "000000" if code != "000000" else "111111"
    assert client.post("/api/auth/reset", json={"username": "sms_doc", "smsCode": wrong,
                                                "password": "Sms@12345"}).status_code == 400

    ok = client.post("/api/auth/reset", json={"username": "sms_doc", "smsCode": code,
                                              "password": "Sms@12345"})
    assert ok.status_code == 200 and ok.json()["verifiedBy"] == "手机验证码"
    assert client.post("/api/auth/login", json={"username": "sms_doc", "password": "Sms@12345"}).status_code == 200

    # 验证码一次性
    again = client.post("/api/auth/reset", json={"username": "sms_doc", "smsCode": code,
                                                 "password": "Sms@54321"})
    assert again.status_code == 400


def test_reset_code_does_not_leak_accounts(client, admin):
    """未注册账号 / 未绑定手机号，返回同样的通用提示，且不回显验证码。"""
    from app import sms
    assert sms.DEMO_ECHO is False          # 默认关闭回显

    r1 = client.post("/api/auth/reset/code", json={"username": "no_such_user_xyz"})
    assert r1.status_code == 200
    assert "demoCode" not in r1.json()

    make_user(client, admin, username="nophone")
    r2 = client.post("/api/auth/reset/code", json={"username": "nophone"})
    assert r2.status_code == 200
    assert "demoCode" not in r2.json()
    assert r1.json()["message"] == r2.json()["message"]


def test_self_reset_unknown_user_generic_error(client):
    r = client.post("/api/auth/reset", json={"username": "ghost_user", "oldPassword": "x1234567",
                                             "password": "Abcd1234"})
    assert r.status_code == 400
    assert "账号不存在" in r.json()["detail"]


# ---------------------------------------------------------------- 审计
def test_account_operations_are_audited(client, admin):
    rows = client.get("/api/admin/audit", params={"limit": 300}, headers=admin).json()
    actions = {r["action"] for r in rows}
    assert {"创建账号", "修改账号", "重置账号口令"} <= actions
    assert "自助重置口令" in actions
    # 审计不记口令
    assert all("Test@1234" not in (r.get("detail") or "") for r in rows)
    assert all("Newpass123" not in (r.get("detail") or "") for r in rows)
