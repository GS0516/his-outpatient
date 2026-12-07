"""选药弹窗必须展示实时库存，而不是打开工作台时的字典快照。

背景
----
字典 /api/dicts 的返回是打开工作台那一刻的快照，开方/作废后库存变了，
但选药弹窗仍显示旧数字 —— 看起来"库存从来不减"。
"""
import pytest


def test_dicts_returns_current_stock(client, doctor):
    """字典接口返回的必须是库里当前库存。"""
    from app.db import SessionLocal
    from app.models import Drug

    with SessionLocal() as db:
        real = db.get(Drug, "Y0007").stock
    drugs = client.get("/api/dicts", headers=doctor).json()["drugs"]
    item = next(d for d in drugs if d["code"] == "Y0007")
    assert item["stock"] == real


def test_stock_changes_after_submit_then_refetch(client, doctor):
    """提交后重新拉字典，库存应已减少。"""
    from app.db import SessionLocal
    from app.models import Drug

    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    with SessionLocal() as db:
        before = db.get(Drug, "Y0011").stock

    r = client.post("/api/visits", json={
        "patientId": patient["id"], "complaint": "快照测试", "diagnoses": ["J06.900"],
        "items": [{"code": "Y0011", "qty": 4}]}, headers=doctor)
    assert r.status_code == 201, r.text

    # 重新拉字典（等价于重新打开选药弹窗）
    drugs = client.get("/api/dicts", headers=doctor).json()["drugs"]
    item = next(d for d in drugs if d["code"] == "Y0011")
    assert item["stock"] == before - 4, "重新拉取字典应拿到扣减后的库存"

    client.post(f"/api/prescriptions/{r.json()['prescription']['id']}/void",
                json={"reason": "快照测试回退"}, headers=doctor)


def test_frontend_picker_refetches_stock():
    """前端源码断言：选药弹窗要用实时库存接口，不是字典快照。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")

    picker = src.split("function DrugPicker(")[1].split("\nfunction ")[0]
    assert "api.drugStock()" in picker, "选药弹窗未使用实时库存接口"
    assert "setStockMap" in picker
    assert "剩余可开" in picker, "未显示剩余可开数量"
    assert "usedMap" in picker, "未结合本单已开数量计算剩余"
    # 弹窗开着时要定时刷新，多人开方也能看到最新库存
    assert "setInterval" in picker, "弹窗未定时刷新库存"

    # 用药咨询同样要实时
    consult = src.split("function ConsultModal(")[1].split("\nfunction ")[0]
    assert "api.drugStock()" in consult, "用药咨询未使用实时库存接口"
    assert "库存实时更新" in consult, "用药咨询未标注库存更新时间"

    # 父组件要用实时库存做拦截
    assert "onStock={setLiveStock}" in src, "父组件未接收实时库存"
    assert "库存不足" in src, "选药时未做库存不足拦截"
