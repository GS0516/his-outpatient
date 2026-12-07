"""同一患者并发开方：数据库级唯一约束防护（两张并存的有效处方）。

背景
----
原先靠「先查该患者有无待收费处方，再插入」来防重复开方，
两个请求并发时都可能在插入前查到"没有"，于是开出两张并存的有效处方。
现由 prescriptions 表的部分唯一索引
（同一 patient_id 只允许一条 status='待收费'）在数据库层强制。
"""
import threading

import pytest


def test_unique_index_exists(client):
    """部分唯一索引应存在于库中（应用启动时由 migrate 建好）。"""
    from sqlalchemy import inspect, text
    from app.db import engine

    insp = inspect(engine)
    assert "prescriptions" in insp.get_table_names(), "表未创建"
    idx = [i for i in insp.get_indexes("prescriptions")
            if i["name"] == "uq_prescriptions_pending_per_patient"]
    assert idx, "缺少「同一患者仅一张待收费处方」唯一索引"
    assert idx[0].get("unique"), "该索引必须是唯一索引"


def test_second_pending_rx_rejected(client, doctor):
    """已有待收费处方时再提交 → 409。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    payload = {"patientId": patient["id"], "complaint": "第一次", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0007", "qty": 1}]}
    first = client.post("/api/visits", json=payload, headers=doctor)
    assert first.status_code == 201, first.text

    second = client.post("/api/visits", json=payload, headers=doctor)
    assert second.status_code == 409
    assert "作废" in second.json()["detail"]

    # 清理
    client.post(f"/api/prescriptions/{first.json()['prescription']['id']}/void",
                json={"reason": "测试清理"}, headers=doctor)


def test_concurrent_same_patient_only_one_succeeds(client, doctor):
    """同一患者并发提交：只能有一份成功，另一份被拒（不得开出两张有效处方）。"""
    from app.db import SessionLocal
    from app.models import Prescription

    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    payload = {"patientId": patient["id"], "complaint": "并发", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0007", "qty": 1}]}
    results = []
    lock = threading.Lock()

    def submit():
        r = client.post("/api/visits", json=payload, headers=doctor)
        with lock:
            results.append(r.status_code)

    threads = [threading.Thread(target=submit) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(201) == 1, f"应恰好一份成功，实际 {results}"
    assert all(c in (201, 409) for c in results), f"非预期状态码：{results}"

    # 库里该患者只能有一条待收费处方
    with SessionLocal() as db:
        pending = db.query(Prescription).filter(
            Prescription.patient_id == patient["id"],
            Prescription.status == "待收费").count()
    assert pending == 1, f"应只有 1 张待收费处方，实际 {pending}"

    # 清理
    with SessionLocal() as db:
        for rx in db.query(Prescription).filter(
                Prescription.patient_id == patient["id"],
                Prescription.status == "待收费").all():
            client.post(f"/api/prescriptions/{rx.id}/void",
                        json={"reason": "并发测试清理"}, headers=doctor)


def test_void_allows_reopen(client, doctor):
    """作废后可以重新开方（唯一索引不阻止新开）。"""
    rows = client.get("/api/patients", headers=doctor).json()
    patient = next((p for p in rows if p["status"] == "待诊"), None)
    if not patient:
        pytest.skip("演示库中暂无待诊患者")

    payload = {"patientId": patient["id"], "complaint": "重开", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0007", "qty": 1}]}
    first = client.post("/api/visits", json=payload, headers=doctor)
    assert first.status_code == 201
    rx_id = first.json()["prescription"]["id"]

    v = client.post(f"/api/prescriptions/{rx_id}/void", json={"reason": "重开测试"}, headers=doctor)
    assert v.status_code == 200

    again = client.post("/api/visits", json=payload, headers=doctor)
    assert again.status_code == 201, again.text
    client.post(f"/api/prescriptions/{again.json()['prescription']['id']}/void",
                json={"reason": "清理"}, headers=doctor)


def test_concurrent_different_patients_both_ok(client, doctor):
    """不同患者并发提交应互不影响（索引按 patient_id 生效）。"""
    from app.db import SessionLocal
    from app.models import Prescription

    rows = client.get("/api/patients", headers=doctor).json()
    waiting = [p for p in rows if p["status"] == "待诊"]
    if len(waiting) < 2:
        pytest.skip("待诊患者不足")

    results = []
    lock = threading.Lock()

    def submit(pid):
        r = client.post("/api/visits", json={
            "patientId": pid, "complaint": "并发", "diagnoses": ["J06.900"],
            "items": [{"code": "Y0007", "qty": 1}]}, headers=doctor)
        with lock:
            results.append(r.status_code)

    threads = [threading.Thread(target=submit, args=(p["id"],)) for p in waiting[:2]]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results.count(201) == 2, f"两个不同患者应都成功，实际 {results}"

    with SessionLocal() as db:
        for p in waiting[:2]:
            n = db.query(Prescription).filter(
                Prescription.patient_id == p["id"],
                Prescription.status == "待收费").count()
            assert n == 1
            for rx in db.query(Prescription).filter(
                    Prescription.patient_id == p["id"],
                    Prescription.status == "待收费").all():
                client.post(f"/api/prescriptions/{rx.id}/void",
                            json={"reason": "清理"}, headers=doctor)
