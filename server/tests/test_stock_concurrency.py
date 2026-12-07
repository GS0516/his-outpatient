"""并发下库存一致性与实时库存接口。

背景
----
原先「先 check_stock 查询余量、再 apply_stock 扣减」是两步，中间有窗口期：
两个医生同时提交都能通过校验，最终库存被扣成负数（超卖）。
且前端各处的库存来自不同时间的快照，多人同时使用时彼此看到不一致的数值。
"""
import pytest


def test_stock_endpoint_returns_live_values(client, doctor):
    """实时库存接口应返回当前值与服务端时间。"""
    r = client.get("/api/drugs/stock", headers=doctor)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["serverTime"], "缺少服务端时间"
    assert len(body["drugs"]) >= 15
    item = next(x for x in body["drugs"] if x["code"] == "Y0007")
    assert "stock" in item and isinstance(item["stock"], int)
    assert item["usage"] and item["indication"] is not None


def test_stock_endpoint_requires_auth(client):
    assert client.get("/api/drugs/stock").status_code == 401


def test_stock_reflects_new_submission(client, doctor):
    """提交处方后，实时库存接口的数值应立即变化。"""
    from app.db import SessionLocal
    from app.models import Drug

    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    def stock_of(code):
        return next(x["stock"] for x in client.get("/api/drugs/stock", headers=doctor).json()["drugs"]
                    if x["code"] == code)

    before = stock_of("Y0013")
    r = client.post("/api/visits", json={
        "patientId": patient["id"], "complaint": "并发测试",
        "diagnoses": ["J06.900"], "items": [{"code": "Y0013", "qty": 3}]}, headers=doctor)
    assert r.status_code == 201, r.text
    assert stock_of("Y0013") == before - 3

    # 作废后回补
    client.post(f"/api/prescriptions/{r.json()['prescription']['id']}/void",
                json={"reason": "并发测试清理"}, headers=doctor)
    assert stock_of("Y0013") == before


def test_concurrent_submissions_do_not_oversell(client, doctor):
    """并发提交同一药品：总扣减不得超过库存，不能扣成负数。

    用两个不同患者各提交一份，先把库存压到临界，再同时提交超出量的单子，
    验证只有一份能成功。
    """
    import threading
    from app.db import SessionLocal
    from app.models import Drug

    rows = client.get("/api/patients", headers=doctor).json()
    waiting = [p for p in rows if p["status"] == "待诊"]
    if len(waiting) < 2:
        pytest.skip("演示库中待诊患者不足")

    with SessionLocal() as db:
        drug = db.get(Drug, "Y0016")
        original = drug.stock
        drug.stock = 5          # 造一个临界库存：两人各要 4 件，总需 8 > 5
        db.commit()

    results = []
    lock = threading.Lock()

    def submit(patient_id):
        r = client.post("/api/visits", json={
            "patientId": patient_id, "complaint": "并发",
            "diagnoses": ["J06.900"], "items": [{"code": "Y0016", "qty": 4}]}, headers=doctor)
        with lock:
            results.append(r.status_code)

    try:
        threads = [threading.Thread(target=submit, args=(p["id"],)) for p in waiting[:2]]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert 201 in results, f"应至少有一份提交成功：{results}"
        with SessionLocal() as db:
            final = db.get(Drug, "Y0016").stock
        # 5 件库存，最多被扣 4 件（一份成功），绝不为负
        assert final >= 0, f"库存被扣成负数：{final}"
        assert final == 1, f"预期剩 1 件（5-4），实际 {final}"
    finally:
        with SessionLocal() as db:
            db.get(Drug, "Y0016").stock = original
            db.commit()


def test_stock_never_negative(client, doctor):
    """库存不足的提交被拒，且库存不变、不为负。"""
    from app.db import SessionLocal
    from app.models import Drug

    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    with SessionLocal() as db:
        drug = db.get(Drug, "Y0014")
        original = drug.stock
        drug.stock = 3
        db.commit()
    try:
        r = client.post("/api/visits", json={
            "patientId": patient["id"], "complaint": "不足",
            "diagnoses": ["J06.900"], "items": [{"code": "Y0014", "qty": 10}]}, headers=doctor)
        assert r.status_code == 409, r.text
        assert "库存不足" in r.json()["detail"]
        with SessionLocal() as db:
            assert db.get(Drug, "Y0014").stock == 3, "库存不足时不应扣减"
    finally:
        with SessionLocal() as db:
            db.get(Drug, "Y0014").stock = original
            db.commit()


def test_apply_stock_helper_exists():
    """回补路径仍可用（作废时把库存还回去）。"""
    from app.db import SessionLocal
    from app.models import Drug
    from app.services import apply_stock

    with SessionLocal() as db:
        drug = db.get(Drug, "Y0019")
        before = drug.stock
        apply_stock(db, [{"kind": "drug", "code": "Y0019", "qty": 2}], sign=-1)
        db.commit()
        assert db.get(Drug, "Y0019").stock == before - 2
        apply_stock(db, [{"kind": "drug", "code": "Y0019", "qty": 2}], sign=+1)
        db.commit()
        assert db.get(Drug, "Y0019").stock == before
