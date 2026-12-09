"""安全加固回归：数量边界、科室级越权、登录锁定、安全响应头、审计参数、上传上限。"""
import io
from pathlib import Path

import pytest

from app import ratelimit

# 静态前端产物路径（server/tests/../.. = 项目根）
_WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist" / "index.html"
requires_dist = pytest.mark.skipif(
    not _WEB_DIST.exists(),
    reason="web/dist 未构建（无前端产物），缓存头测试需要真实 index.html",
)


def review_payload(qty, patient="P202612101"):
    return {"patientId": patient, "complaint": "x", "diagnoses": ["J06.900"],
            "items": [{"code": "Y0001", "qty": qty}]}


def test_qty_bounds_rejected(client, doctor):
    for qty in (0, -1, 1000, 10 ** 20):
        r = client.post("/api/review", json=review_payload(qty), headers=doctor)
        assert r.status_code == 422, f"qty={qty} 应被拒，实际 {r.status_code} {r.text}"
    ok = client.post("/api/review", json=review_payload(999), headers=doctor)
    assert ok.status_code == 200
    assert ok.json()["total"] == round(18.5 * 999, 2)


def test_visit_qty_overflow_blocked(client, doctor):
    payload = {"patientId": "P202612101", "complaint": "x", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0001", "qty": 10 ** 30}]}
    assert client.post("/api/visits", json=payload, headers=doctor).status_code == 422


def test_patient_scope_by_dept(client, doctor, admin):
    """科室隔离：医生只看本科室患者（待诊 + 已完成），其他科室一律 404。"""
    # doctor 是内科医生 → 只见内科患者
    rows = client.get("/api/patients", headers=doctor).json()
    assert rows, "医生应能看到本科室患者"
    assert all(p["dept"] == "内科" for p in rows), "出现了非本科室患者"

    # 本科室可见（待诊 + 已完成）
    assert client.get("/api/patients/P202612101", headers=doctor).status_code == 200

    # 其他科室 → 404（详情 / 历史 / 趋势）
    for pid in ("P202611002", "P202611003", "P202611007"):
        assert client.get(f"/api/patients/{pid}", headers=doctor).status_code == 404
        assert client.get(f"/api/patients/{pid}/history", headers=doctor).status_code == 404
        assert client.get(f"/api/patients/{pid}/trend", params={"code": "L01"},
                          headers=doctor).status_code == 404

    # 医生不能在别人科室患者上开方
    payload = {"patientId": "P202611003", "complaint": "x", "diagnoses": ["J06.900"],
               "items": [{"code": "Y0001", "qty": 1}]}
    assert client.post("/api/visits", json=payload, headers=doctor).status_code == 404
    assert client.post("/api/review", json=payload, headers=doctor).status_code == 404

    # 管理员只读全量
    assert len(client.get("/api/patients", headers=admin).json()) >= 5


def test_login_lockout_after_failures(client):
    ratelimit.clear_all()
    user = "lockprobe"
    codes = []
    for i in range(6):
        r = client.post("/api/auth/login", json={"username": user, "password": f"bad{i}"})
        codes.append(r.status_code)
    assert codes[:ratelimit.MAX_FAILS - 1] == [401] * (ratelimit.MAX_FAILS - 1)
    assert codes[ratelimit.MAX_FAILS - 1] == 429
    assert codes[-1] == 429
    assert "Retry-After" in r.headers
    ratelimit.clear_all()


def test_lockout_does_not_block_other_accounts(client, doctor):
    # 上一条测试锁定的是 lockprobe 自己，正常账号不受影响
    assert client.get("/api/auth/me", headers=doctor).status_code == 200


def test_security_headers(client):
    h = client.get("/api/health").headers
    assert h["X-Frame-Options"] == "DENY"
    assert h["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["Referrer-Policy"] == "no-referrer"


@requires_dist
def test_entry_html_not_cached(client):
    """入口页必须完全禁止缓存。

    背景：曾因发版时删错 bundle，浏览器缓存了「引用一个不存在 CSS」的
    index.html，导致用户长期看到无样式的页面。no-store 让浏览器每次
    都重新下载入口页，从根上避免复用坏引用。
    """
    h = client.get("/").headers
    cc = h.get("Cache-Control", "")
    assert "no-store" in cc, f"入口页应禁止缓存，实际：{cc}"
    assert "no-cache" in cc


@requires_dist
def test_hashed_assets_cached_long(client):
    """带内容哈希的静态资源可以长缓存。"""
    idx = client.get("/").text
    import re
    m = re.search(r'/assets/[^"\']+\.css', idx)
    assert m, "index.html 未引用 CSS"
    h = client.get(m.group(0)).headers
    assert "immutable" in h.get("Cache-Control", "")


def test_audit_bad_date_is_400(client, admin):
    assert client.get("/api/admin/audit", params={"date": "notadate"}, headers=admin).status_code == 400


def test_import_size_limit(client, admin):
    big = "通用名,商品名,规格,剂型,单价,医保类别,库存数量\n" + "药,商,1片,片剂,1,甲,1\n" * 120000
    files = {"file": ("big.csv", io.BytesIO(big.encode("utf-8")), "text/csv")}
    assert client.post("/api/admin/drugs/import", files=files, headers=admin).status_code == 413


def test_docs_enabled_in_dev(client):
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200


def test_visit_id_unique_under_burst(client, doctor):
    """同一秒内连续提交不能撞主键（原实现 14 位秒级 + 两位随机，冲突即 500）。

    同一患者已有待收费处方时，后续提交会被 409 拦下（规范要求先作废才能重开），
    这里先清掉该患者名下所有待收费处方，再做「提交 → 作废 → 再提交」的压测。
    """
    pid = "P202612101"

    # 清场：作废该患者名下所有待收费处方
    h = client.get(f"/api/patients/{pid}/history", headers=doctor)
    if h.status_code == 200:
        for rx in h.json().get("prescriptions", []):
            if rx.get("status") == "待收费":
                client.post(f"/api/prescriptions/{rx['id']}/void",
                            json={"reason": "压测清场"}, headers=doctor)

    ids = set()
    for _ in range(5):
        r = client.post("/api/visits", json={
            "patientId": pid, "complaint": "压测主诉", "diagnoses": ["J06.900"],
            "items": [{"code": "Y0007", "qty": 1}]}, headers=doctor)
        assert r.status_code == 201, r.text
        ids.add(r.json()["visit"]["id"])
        rx_id = r.json()["prescription"]["id"]
        v = client.post(f"/api/prescriptions/{rx_id}/void",
                        json={"reason": "压测清理"}, headers=doctor)
        assert v.status_code == 200, v.text
    assert len(ids) == 5
