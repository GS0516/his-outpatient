"""处方作废后必须能重新开方（规范第三条第 5 款：一经确认不得更改，同时提供作废功能）。

回归背景
--------
作废后前端仍保留 locked 锁定态，且后端未把患者退回候诊队列，
导致医生作废完就再也开不了方。
"""
import pytest


def visit_payload(patient_id, **over):
    data = {
        "patientId": patient_id,
        "complaint": "咳嗽咳痰 5 天，发热 1 天",
        "present": "受凉后起病",
        "past": "高血压 10 年",
        "exam": "双肺呼吸音粗",
        "note": "多饮水",
        "diagnoses": ["J18.900"],
        "items": [{"code": "Y0007", "qty": 1}],
        "treatments": [], "materials": [], "labs": [], "exams": [],
    }
    data.update(over)
    return data


def _fresh_patient(client, admin):
    """造一位待诊患者（用完即作废，避免污染演示库）。"""
    r = client.post("/api/admin/users", json={
        "username": "voidprobe", "name": "作废测试", "role": "doctor",
        "dept": "内科", "phone": "", "password": "Void@12345"}, headers=admin)
    assert r.status_code == 201
    return r.json()["user"]


def test_void_then_reopen_full_cycle(client, doctor, admin):
    """完整链路：提交 → 作废 → 患者回到待诊 → 重新开方成功。"""
    # 用一位真实可接诊的患者：内科医生
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    # 1) 提交
    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    rx_id = r.json()["prescription"]["id"]
    assert r.json()["prescription"]["status"] == "待收费"

    # 2) 提交后患者转为已完成
    after = client.get(f"/api/patients/{patient['id']}", headers=doctor).json()
    assert after["status"] == "已完成"

    # 3) 有待收费处方时不允许直接再开 → 409
    dup = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    assert dup.status_code == 409
    assert "作废" in dup.json()["detail"]

    # 4) 作废
    v = client.post(f"/api/prescriptions/{rx_id}/void",
                    json={"reason": "需要调整用药"}, headers=doctor)
    assert v.status_code == 200, v.text
    body = v.json()
    assert body["status"] == "已作废"
    assert body["voidReason"] == "需要调整用药"

    # 5) 作废后患者退回候诊队列
    reopened = client.get(f"/api/patients/{patient['id']}", headers=doctor).json()
    assert reopened["status"] == "待诊", "作废后患者应回到待诊，医生才能重新接诊"

    # 6) 重新开方成功
    again = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    assert again.status_code == 201, again.text
    new_rx = again.json()["prescription"]["id"]
    assert new_rx != rx_id
    assert again.json()["prescription"]["status"] == "待收费"

    # 7) 旧处方不可重复作废 → 409
    v2 = client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "再作废"}, headers=doctor)
    assert v2.status_code == 409

    # 8) 清理：作废新处方，患者回到待诊
    client.post(f"/api/prescriptions/{new_rx}/void", json={"reason": "清理"}, headers=doctor)
    final = client.get(f"/api/patients/{patient['id']}", headers=doctor).json()
    assert final["status"] == "待诊"


def test_void_cascades_labs_and_exams(client, doctor):
    """作废处方应联动作废同次就诊下的检验单与检查单（不再残留孤儿单）。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    # 提交带检验 + 检查的就诊
    r = client.post("/api/visits", json=visit_payload(
        patient["id"], labs=["L01", "L05"], exams=[{"item": "胸部正位DR", "part": "胸部"}]), headers=doctor)
    assert r.status_code == 201, r.text
    rx_id = r.json()["prescription"]["id"]
    visit_id = r.json()["visit"]["id"]

    # 作废前：本次就诊的检验/检查单应是待采样/待检查
    hist = client.get(f"/api/patients/{patient['id']}/history", headers=doctor).json()
    my_labs = [l for l in hist["labs"] if l["visitId"] == visit_id]
    my_exams = [e for e in hist["exams"] if e["visitId"] == visit_id]
    assert my_labs and all(l["status"] == "待采样" for l in my_labs)
    assert my_exams and all(e["status"] == "待检查" for e in my_exams)

    # 作废处方
    v = client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "联动作废测试"}, headers=doctor)
    assert v.status_code == 200, v.text
    assert v.json()["labsVoided"] >= 2
    assert v.json()["examsVoided"] >= 1

    # 作废后：本次就诊的检验/检查单应变为「已作废」
    hist2 = client.get(f"/api/patients/{patient['id']}/history", headers=doctor).json()
    my_labs2 = [l for l in hist2["labs"] if l["visitId"] == visit_id]
    my_exams2 = [e for e in hist2["exams"] if e["visitId"] == visit_id]
    assert my_labs2 and all(l["status"] == "已作废" for l in my_labs2)
    assert my_exams2 and all(e["status"] == "已作废" for e in my_exams2)


def test_void_requires_reason(client, doctor):
    """作废必须写原因（可留空但会记默认文案，不阻断）。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    rx_id = r.json()["prescription"]["id"]
    v = client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": ""}, headers=doctor)
    assert v.status_code == 200
    assert v.json()["voidReason"] == "未填写原因"
    # 清理
    client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "重复作废"}, headers=doctor)


def test_void_audit_recorded(client, doctor, admin):
    """作废要留审计，且记录里含作废原因。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    rx_id = r.json()["prescription"]["id"]
    client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "审计测试原因"}, headers=doctor)

    logs = client.get("/api/admin/audit", params={"action": "作废处方", "limit": 5}, headers=admin).json()
    assert logs, "作废应写审计"
    assert any("审计测试原因" in (x.get("detail") or "") for x in logs)


def test_frontend_unlocks_after_void():
    """前端源码断言：作废后必须清掉锁定态，否则医生困在只读卡片。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")

    void_fn = src.split("async function voidRx()")[1].split("\n  }")[0]
    assert "setLocked(null)" in void_fn, "作废后未清除锁定态"
    # 不能再把锁定态保留着
    assert "setLocked({ ...locked, prescription:" not in void_fn, "作废后仍保留锁定态"

    # 重新选中已完成患者时：处方已作废则不锁定
    assert "rxVoided" in src, "重新选中患者时未区分处方是否已作废"
    assert "status === '已作废'" in src
