"""作废处方的可见性：历史接口要能查到已作废处方及其作废信息。"""
import pytest


def visit_payload(patient_id):
    return {
        "patientId": patient_id,
        "complaint": "处方追溯测试",
        "present": "受凉后起病",
        "past": "既往体健",
        "exam": "双肺呼吸音粗",
        "note": "",
        "diagnoses": ["J18.900"],
        "items": [{"code": "Y0007", "qty": 1}],
        "treatments": [], "materials": [], "labs": [], "exams": [],
    }


def test_history_lists_voided_prescription(client, doctor):
    """作废后的处方必须能在历次就诊里查到，且带作废原因/人/时间。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    rx_id = r.json()["prescription"]["id"]

    v = client.post(f"/api/prescriptions/{rx_id}/void",
                    json={"reason": "追溯测试原因"}, headers=doctor)
    assert v.status_code == 200

    h = client.get(f"/api/patients/{patient['id']}/history", headers=doctor).json()
    rxs = h["prescriptions"]
    rec = next((x for x in rxs if x["id"] == rx_id), None)
    assert rec, "历史接口未返回已作废的处方"
    assert rec["status"] == "已作废"
    assert rec["voidReason"] == "追溯测试原因"
    assert rec["voidBy"], "缺少作废人"
    assert rec["voidAt"], "缺少作废时间"
    assert rec["items"], "缺少处方明细"


def test_rx_dict_exposes_void_fields(client, doctor):
    """处方序列化要带 voidBy / voidAt 字段。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    rx_id = r.json()["prescription"]["id"]
    client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "字段检查"}, headers=doctor)

    h = client.get(f"/api/patients/{patient['id']}/history", headers=doctor).json()
    rec = next(x for x in h["prescriptions"] if x["id"] == rx_id)
    for k in ("voidReason", "voidBy", "voidAt", "createdAt", "items", "total", "diagnosis"):
        assert k in rec, f"缺少字段 {k}"


def test_frontend_shows_rx_history():
    """前端：历次就诊页签要有历次处方列表，含作废原因。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    assert "历次处方（含已作废）" in src, "缺少历次处方列表"
    assert "r.voidReason" in src, "处方列表未展示作废原因"
    assert "r.voidBy" in src, "处方列表未展示作废人"
    assert "history.prescriptions" in src or "history.prescriptions ||" in src, "未读取历史里的处方数组"
