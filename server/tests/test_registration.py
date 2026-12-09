"""挂号 / 排班号源 / 收费单（新增核心实体）。"""
import io


def test_departments_seeded_and_readable(client, doctor, admin):
    r = client.get("/api/departments", headers=doctor)
    assert r.status_code == 200
    depts = r.json()
    assert depts and any(d["name"] == "内科" for d in depts)
    # 医生不可建科室
    assert client.post("/api/departments", json={"name": "测试科"}, headers=doctor).status_code == 403


def test_department_create_requires_admin_and_unique(client, admin):
    r = client.post("/api/departments", json={"name": "急诊科", "location": "门诊楼1层"}, headers=admin)
    assert r.status_code == 201, r.text
    # 重名 409
    assert client.post("/api/departments", json={"name": "急诊科"}, headers=admin).status_code == 409


def test_schedules_seeded_and_created(client, doctor, admin):
    r = client.get("/api/schedules", headers=doctor)
    assert r.status_code == 200
    assert len(r.json()) > 0
    # 医生不可排班
    assert client.post("/api/schedules", json={
        "doctorId": "U001", "date": "2026-12-20", "period": "上午", "total": 20, "fee": 10
    }, headers=doctor).status_code == 403
    # admin 排班成功
    r = client.post("/api/schedules", json={
        "doctorId": "U001", "date": "2026-12-20", "period": "上午", "total": 5, "fee": 10
    }, headers=admin)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["total"] == 5 and body["remaining"] == 5 and body["doctor"] == "陈志远"


def test_registration_deducts_schedule_stock(client, admin):
    # admin 建一张 2 个号的号源
    s = client.post("/api/schedules", json={
        "doctorId": "U001", "date": "2026-12-21", "period": "下午", "total": 2, "fee": 10
    }, headers=admin).json()
    sid = s["id"]
    # 挂号两次，扣减库存
    r1 = client.post("/api/registrations", json={"scheduleId": sid, "patientId": "P202611001"}, headers=admin)
    assert r1.status_code == 201, r1.text
    r2 = client.post("/api/registrations", json={"scheduleId": sid, "patientId": "P202611002"}, headers=admin)
    assert r2.status_code == 201, r2.text
    # 第三次约满
    r3 = client.post("/api/registrations", json={"scheduleId": sid, "patientId": "P202611003"}, headers=admin)
    assert r3.status_code == 409 and "约满" in r3.json()["detail"]

    # 号源剩余为 0
    scheds = client.get("/api/schedules", headers=admin).json()
    got = next(x for x in scheds if x["id"] == sid)
    assert got["remaining"] == 0


def test_registration_refund_returns_stock(client, admin):
    s = client.post("/api/schedules", json={
        "doctorId": "U001", "date": "2026-12-22", "period": "上午", "total": 3, "fee": 10
    }, headers=admin).json()
    rid = client.post("/api/registrations",
                      json={"scheduleId": s["id"], "patientId": "P202611001"}, headers=admin).json()["id"]
    # 退号
    r = client.post(f"/api/registrations/{rid}/refund", json={"reason": "患者取消"}, headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "已退号"
    # 重复退号 409
    assert client.post(f"/api/registrations/{rid}/refund", json={}, headers=admin).status_code == 409
    # 号源退回
    scheds = client.get("/api/schedules", headers=admin).json()
    got = next(x for x in scheds if x["id"] == s["id"])
    assert got["remaining"] == 3


def test_charge_and_refund(client, admin, doctor):
    # 清场：作废该患者名下所有待收费处方，避免与其它用例的残留处方撞 409
    h = client.get("/api/patients/P202612101/history", headers=doctor)
    if h.status_code == 200:
        for rx in h.json().get("prescriptions", []):
            if rx.get("status") == "待收费":
                client.post(f"/api/prescriptions/{rx['id']}/void",
                            json={"reason": "收费测试清场"}, headers=doctor)

    # 医生建一单待收费处方（通过 /api/visits，用本科室患者 P202612101）
    visit = client.post("/api/visits", json={
        "patientId": "P202612101",
        "complaint": "咳嗽",
        "diagnoses": ["J20.900"],
        "items": [{"code": "Y0007", "qty": 1}],
    }, headers=doctor)
    assert visit.status_code == 201, visit.text
    rx = visit.json()["prescription"]
    assert rx["status"] == "待收费"

    # 收费
    c = client.post("/api/charges", json={"prescriptionId": rx["id"], "payMethod": "微信"}, headers=doctor)
    assert c.status_code == 201, c.text
    body = c.json()
    assert body["payMethod"] == "微信" and body["total"] > 0 and body["cashier"] == "陈志远"

    # 重复收费 409（处方已收费）
    assert client.post("/api/charges", json={"prescriptionId": rx["id"], "payMethod": "现金"}, headers=doctor).status_code == 409

    # 退费（admin）→ 处方回到待收费
    r = client.post(f"/api/charges/{body['id']}/refund", json={"reason": "退费"}, headers=admin)
    assert r.status_code == 200
    assert r.json()["status"] == "已退费"
