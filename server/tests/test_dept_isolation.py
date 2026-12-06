"""各科室演示账号与患者，以及科室隔离的端到端验证。"""
import pytest

from app.demo_data import DEPT_DOCTORS, DEPT_PATIENTS

DEPT_LIST = [d[0] for d in DEPT_DOCTORS]


def login(client, username, password="Doctor@123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, f"{username} 登录失败：{r.text}"
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_every_dept_has_a_doctor_account(client):
    """每个科室都有一位可登录的医生账号。"""
    for dept, username, name, title, phone in DEPT_DOCTORS:
        h = login(client, username)
        me = client.get("/api/auth/me", headers=h).json()
        assert me["dept"] == dept, f"{username} 科室应为 {dept}"
        assert me["role"] == "doctor"
        assert me["name"] == name
        assert me["phoneMasked"] if "phoneMasked" in me else True


def test_each_dept_has_patients(client):
    """每个科室都分到了自己的患者。"""
    for dept, _u, _n, _t, _p in DEPT_DOCTORS:
        h = login(client, next(u for d, u, *_ in DEPT_DOCTORS if d == dept))
        rows = client.get("/api/patients", headers=h).json()
        assert rows, f"{dept} 没有患者"
        assert all(p["dept"] == dept for p in rows), f"{dept} 医生看到了其他科室患者"


def test_doctor_cannot_see_other_dept_patients(client):
    """儿科医生看不到内科/外科患者。"""
    peds = login(client, "doc_peds")
    rows = client.get("/api/patients", headers=peds).json()
    depts = {p["dept"] for p in rows}
    assert depts == {"儿科"}, f"儿科医生看到了 {depts}"

    # 别人的患者：详情 / 历史 / 趋势 / 开方 / 划价 全部 404
    for pid in ("P202611001", "P202611007"):
        assert client.get(f"/api/patients/{pid}", headers=peds).status_code == 404
        assert client.get(f"/api/patients/{pid}/history", headers=peds).status_code == 404
        payload = {"patientId": pid, "complaint": "x", "diagnoses": ["J06.900"],
                   "items": [{"code": "Y0001", "qty": 1}]}
        assert client.post("/api/visits", json=payload, headers=peds).status_code == 404
        assert client.post("/api/review", json=payload, headers=peds).status_code == 404


def test_ai_assistant_respects_dept_scope(client):
    """AI 助手也不能跨科室读患者资料。"""
    surg = login(client, "doc_surg")
    ok = client.post("/api/assistant",
                     json={"patientId": "P202611007", "question": "用药风险"},
                     headers=surg)
    assert ok.status_code == 200
    cross = client.post("/api/assistant",
                        json={"patientId": "P202611001", "question": "用药风险"},
                        headers=surg)
    assert cross.status_code == 404


def test_admin_sees_all_but_cannot_prescribe(client):
    admin = login(client, "admin", "Admin@123")
    rows = client.get("/api/patients", headers=admin).json()
    assert len({p["dept"] for p in rows}) >= 5, "管理员应看到多个科室"
    payload = {"patientId": "P202611001", "complaint": "x", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0001", "qty": 1}]}
    assert client.post("/api/visits", json=payload, headers=admin).status_code == 403


def test_dashboard_counts_match_dept_scope(client):
    """KPI 计数与该科室的队列长度一致。"""
    for dept, username, *_ in DEPT_DOCTORS[:5]:
        h = login(client, username)
        dash = client.get("/api/dashboard", headers=h).json()
        waiting = client.get("/api/patients", params={"status": "待诊"}, headers=h).json()
        done = client.get("/api/patients", params={"status": "已完成"}, headers=h).json()
        assert dash["waiting"] == len(waiting), f"{dept} 待诊数不一致"
        assert dash["done"] == len(done), f"{dept} 已完成数不一致"


def test_seed_is_idempotent(client):
    """重复执行 seed 不会产生重复账号或患者。"""
    from app.db import SessionLocal
    from app.seed import seed, seed_dept_doctors, seed_dept_patients
    from app.models import Patient, User

    with SessionLocal() as db:
        before_u = db.query(User).count()
        before_p = db.query(Patient).count()
        seed_dept_doctors(db)
        seed_dept_patients(db)
        db.commit()
        assert db.query(User).count() == before_u
        assert db.query(Patient).count() == before_p


def test_patient_demo_data_shape():
    """演示患者数据本身要合法：科室齐全、状态合法、字段完整。"""
    assert len(DEPT_PATIENTS) >= 25
    ids = [p[0] for p in DEPT_PATIENTS]
    assert len(ids) == len(set(ids)), "患者编号有重复"
    for p in DEPT_PATIENTS:
        assert p[8] in DEPT_LIST, f"{p[0]} 科室 {p[8]} 不在科室列表内"
        assert p[7] in ("待诊", "已完成"), f"{p[0]} 状态非法"
        assert p[11] and p[12], f"{p[0]} 缺主诉或现病史"
        assert 0 < p[3] <= 120, f"{p[0]} 年龄非法"
