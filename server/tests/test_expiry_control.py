"""药品效期管控：开方拦截过期、审查提示临期、库存/字典标红。"""
from datetime import date, timedelta

from app.db import SessionLocal
from app.models import Drug
from app.services import expiry_status


def _set_expiry(code, expiry):
    with SessionLocal() as db:
        d = db.get(Drug, code)
        d.expiry = expiry
        db.commit()


class _FakeDrug:
    def __init__(self, expiry):
        self.expiry = expiry


def test_expiry_status_buckets():
    today = date.today()
    assert expiry_status(_FakeDrug((today + timedelta(days=365)).isoformat())) == "正常"
    assert expiry_status(_FakeDrug((today + timedelta(days=30)).isoformat())) == "临期"
    assert expiry_status(_FakeDrug((today - timedelta(days=1)).isoformat())) == "过期"
    assert expiry_status(_FakeDrug("")) == "未登记"


def test_review_flags_expired_and_near_expiry(client, doctor):
    _set_expiry("Y0001", (date.today() - timedelta(days=10)).isoformat())
    _set_expiry("Y0002", (date.today() + timedelta(days=20)).isoformat())

    r = client.post("/api/review", json={
        "patientId": "P202612101", "complaint": "x", "diagnoses": ["J06.900"],
        "items": [{"code": "Y0001", "qty": 1}, {"code": "Y0002", "qty": 1}],
    }, headers=doctor)
    assert r.status_code == 200, r.text
    titles = [i["title"] for i in r.json()["issues"]]
    assert "药品已过效期" in titles
    assert "药品临期" in titles

    # 恢复，避免影响后续用例
    _set_expiry("Y0001", "2027-09-30")
    _set_expiry("Y0002", "2027-09-30")


def test_submit_blocks_expired_drug(client, doctor):
    _set_expiry("Y0001", (date.today() - timedelta(days=1)).isoformat())

    r = client.post("/api/visits", json={
        "patientId": "P202612101", "complaint": "x", "diagnoses": ["J06.900"],
        "items": [{"code": "Y0001", "qty": 1}],
    }, headers=doctor)
    assert r.status_code == 409, r.text
    assert "过效期" in r.json()["detail"]

    # 恢复，避免影响后续用例
    _set_expiry("Y0001", "2027-09-30")


def test_stock_endpoint_exposes_expiry_status(client, doctor):
    r = client.get("/api/drugs/stock", headers=doctor)
    assert r.status_code == 200
    drugs = r.json()["drugs"]
    assert drugs and all("expiryStatus" in d and "expiry" in d for d in drugs)
