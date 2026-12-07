"""转科申请（规范第三条第 2、11 款）。

第三章原文：
  第 2 款  「支持医生处理门诊记录、检查、检验、诊断、处方、治疗处置、
             卫生材料、手术、收入院等诊疗活动。」
  第 11 款「自动向有关部门传送……手术、收住院等诊疗信息……」

转科是跨科室的流转：接诊医生发起申请 → 传送至转入科室 → 转入科室医生
接收后患者进入其待诊队列。与收入院、手术同属高阶操作，需主治医师及以上。
"""
import pytest


def transfer_payload(patient_id, **over):
    data = {"patientId": patient_id, "toDept": "外科", "reason": "腹痛待查，需转外科进一步诊治",
            "diagnosis": "急性阑尾炎待排", "note": "已行腹部超声，请外科会诊"}
    data.update(over)
    return data


def _patient(client, doctor):
    rows = client.get("/api/patients", headers=doctor).json()
    return next((p for p in rows if p["status"] == "待诊"), None)


def _doctor_token(client, username):
    r = client.post("/api/auth/login", json={"username": username, "password": "Doctor@123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ---------------------------------------------------------------- 转科
def test_create_transfer(client, doctor):
    """提交转科申请：记录转出/转入科室、申请医生、时间与理由。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/transfers", json=transfer_payload(p["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"].startswith("TR")
    assert body["patient"] == p["name"]
    assert body["toDept"] == "外科"
    assert body["fromDept"], "未记录转出科室"
    assert body["status"] == "待接收"
    assert body["doctor"], "未记录申请医生"
    assert body["createdAt"], "未记录申请时间"
    assert body["reason"]


def test_transfer_requires_reason(client, doctor):
    """转科理由必填。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/transfers", json=transfer_payload(p["id"], reason=""), headers=doctor)
    assert r.status_code == 422


def test_transfer_rejects_same_dept(client, doctor):
    """不能转到当前科室（无需转科）。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/transfers", json=transfer_payload(p["id"], toDept=p["dept"]), headers=doctor)
    assert r.status_code == 400
    assert "无需转科" in r.json()["detail"]


def test_transfer_rejects_non_clinical_dept(client, doctor):
    """不能把病人转到信息科这种非临床科室。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/transfers", json=transfer_payload(p["id"], toDept="信息科"), headers=doctor)
    assert r.status_code == 400
    assert "不是接诊科室" in r.json()["detail"]


def test_transfer_requires_doctor_role(client, admin):
    """管理员不能开转科申请（只读角色）。"""
    rows = client.get("/api/patients", headers=admin).json()
    r = client.post("/api/transfers", json=transfer_payload(rows[0]["id"]), headers=admin)
    assert r.status_code == 403


def test_transfer_receive_updates_patient_dept(client, doctor):
    """目标科室医生接收后，患者科室归属更新并回到待诊队列。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    # 用内科医生发起，转到外科
    r = client.post("/api/transfers", json=transfer_payload(p["id"], toDept="外科"), headers=doctor)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]

    # 内科医生（非转入科室）不能接收
    wrong = client.post(f"/api/transfers/{tid}/receive", headers=doctor)
    assert wrong.status_code == 403

    # 转入科室（外科）医生接收
    surg = _doctor_token(client, "doc_surg")
    ok = client.post(f"/api/transfers/{tid}/receive", headers=surg)
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["status"] == "已接收"
    assert body["receivedBy"]

    # 患者已转入外科并回到待诊队列
    rows = client.get("/api/patients", headers=surg).json()
    moved = next((x for x in rows if x["id"] == p["id"]), None)
    assert moved is not None, "接收后患者应出现在转入科室医生视野"
    assert moved["dept"] == "外科"
    assert moved["status"] == "待诊"


def test_transfer_cancel(client, doctor):
    """取消转科申请的状态流转。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/transfers", json=transfer_payload(p["id"]), headers=doctor)
    tid = r.json()["id"]
    c = client.post(f"/api/transfers/{tid}/cancel", json={"reason": "病情好转"}, headers=doctor)
    assert c.status_code == 200
    body = c.json()
    assert body["status"] == "已取消"
    assert body["cancelReason"] == "病情好转"
    assert body["canceledBy"]

    # 已取消不能再接收
    assert client.post(f"/api/transfers/{tid}/receive", headers=doctor).status_code == 409


def test_transfer_list_is_scoped(client, doctor):
    """转科列表受科室隔离约束。"""
    rows = client.get("/api/transfers", headers=doctor).json()
    ids = {p["id"] for p in client.get("/api/patients", headers=doctor).json()}
    for t in rows:
        assert t["patientId"] in ids


def test_transfer_audited(client, doctor, admin):
    """提交转科要写审计。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    client.post("/api/transfers", json=transfer_payload(p["id"]), headers=doctor)
    logs = client.get("/api/admin/audit", params={"action": "提交转科申请", "limit": 5},
                      headers=admin).json()
    assert logs, "转科申请应写审计"
