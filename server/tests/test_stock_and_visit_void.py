"""库存占用与作废回退，以及作废时就诊记录同步作废。

背景
----
1. 药品库存此前只被读取展示，从不扣减 —— 可以无限超卖；
2. 处方作废后，对应的就诊记录仍是「已提交」，患者卡在「已完成」无法重新接诊。
"""
import pytest


def visit_payload(patient_id, items=None, **over):
    data = {
        "patientId": patient_id,
        "complaint": "咳嗽咳痰 3 天",
        "present": "受凉后起病",
        "past": "既往体健",
        "exam": "双肺呼吸音粗",
        "note": "多饮水",
        "diagnoses": ["J18.900"],
        "items": items if items is not None else [{"code": "Y0007", "qty": 2}],
        "treatments": [], "materials": [], "labs": [], "exams": [],
    }
    data.update(over)
    return data


def _stock(client, code):
    d = next(x for x in client.get("/api/dicts", headers={"Authorization": "Bearer x"}).json()["drugs"]
             if x["code"] == code) if False else None
    return d


def test_submit_deducts_stock(client, doctor):
    """提交处方后库存应减少对应数量。"""
    from app.db import SessionLocal
    from app.models import Drug

    with SessionLocal() as db:
        before = db.get(Drug, "Y0007").stock

    pid = "P202612101"
    r = client.post("/api/visits", json=visit_payload(pid), headers=doctor)
    assert r.status_code == 201, r.text

    with SessionLocal() as db:
        after = db.get(Drug, "Y0007").stock
    assert after == before - 2, f"库存应从 {before} 减到 {before-2}，实际 {after}"

    # 清理：作废回退
    rx = r.json()["prescription"]["id"]
    client.post(f"/api/prescriptions/{rx}/void", json={"reason": "清理"}, headers=doctor)
    with SessionLocal() as db:
        assert db.get(Drug, "Y0007").stock == before


def test_void_restores_stock(client, doctor):
    """作废处方后库存应回退。"""
    from app.db import SessionLocal
    from app.models import Drug

    with SessionLocal() as db:
        before = db.get(Drug, "Y0009").stock

    r = client.post("/api/visits", json=visit_payload("P202612101",
                  items=[{"code": "Y0009", "qty": 3}]), headers=doctor)
    if r.status_code == 409:
        pytest.skip("该患者有待收费处方，先作废再测")
    assert r.status_code == 201, r.text
    rx = r.json()["prescription"]["id"]

    with SessionLocal() as db:
        assert db.get(Drug, "Y0009").stock == before - 3

    v = client.post(f"/api/prescriptions/{rx}/void", json={"reason": "库存回退测试"}, headers=doctor)
    assert v.status_code == 200
    with SessionLocal() as db:
        assert db.get(Drug, "Y0009").stock == before, "作废后库存应回退"


def test_insufficient_stock_rejected(client, doctor):
    """库存不足时拒绝开方（409），不产生负库存。"""
    from app.db import SessionLocal
    from app.models import Drug

    with SessionLocal() as db:
        drug = db.get(Drug, "Y0013")
        original = drug.stock
        drug.stock = 1          # 造一个只够 1 盒的库存
        db.commit()

    r = client.post("/api/visits", json=visit_payload("P202612101",
                  items=[{"code": "Y0013", "qty": 5}]), headers=doctor)
    assert r.status_code == 409, r.text
    assert "库存不足" in r.json()["detail"]

    with SessionLocal() as db:
        assert db.get(Drug, "Y0013").stock == 1, "库存不足时不应扣减"
        db.get(Drug, "Y0013").stock = original
        db.commit()


def test_void_also_voids_visit_and_reopens_patient(client, doctor):
    """作废处方要同步作废就诊记录，患者才能回到待诊。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    r = client.post("/api/visits", json=visit_payload(patient["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    visit_id = r.json()["visit"]["id"]
    rx = r.json()["prescription"]["id"]

    assert client.get(f"/api/patients/{patient['id']}", headers=doctor).json()["status"] == "已完成"

    v = client.post(f"/api/prescriptions/{rx}/void", json={"reason": "整体作废"}, headers=doctor)
    assert v.status_code == 200
    body = v.json()
    assert body["visitVoided"] is True, "就诊记录应同步作废"

    # 患者回到待诊
    assert client.get(f"/api/patients/{patient['id']}", headers=doctor).json()["status"] == "待诊"

    # 历史里该次就诊显示为已作废
    h = client.get(f"/api/patients/{patient['id']}/history", headers=doctor).json()
    rec = next((x for x in h["visits"] if x["id"] == visit_id), None)
    assert rec and rec["status"] == "已作废"


def test_frontend_handles_voided_visit():
    """前端：历史列表要区分已作废；锁定判断要跳过已作废的就诊。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    assert "v.status === '已作废'" in src, "历史列表未区分已作废状态"
    assert "h.visits.find((v) => v.status !== '已作废')" in src, "锁定时应取最近一条未作废的就诊"
