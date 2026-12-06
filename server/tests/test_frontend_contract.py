"""前端 draft 与后端契约的字段映射（回归：诊断字段曾被静默丢弃导致 400）。

前端 draft 用 `diags`，后端 VisitIn 用 `diagnoses`（camelCase alias）。
Pydantic 对多余字段是 `extra="ignore"`，所以拼错名字不会报错，
只会让诊断悄悄变成空列表 → 后端返回 400「请至少录入一条诊断」。
"""
import re
from pathlib import Path

WORKSTATION = Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx"


def _source() -> str:
    return WORKSTATION.read_text(encoding="utf-8")


def test_workstation_exists():
    assert WORKSTATION.is_file(), f"找不到前端工作台源码：{WORKSTATION}"


def test_diagnostics_never_sent_as_diags():
    """提交与划价都必须经过 toVisitPayload，不能直接展开 draft。"""
    src = _source()
    assert "toVisitPayload" in src, "缺少 toVisitPayload 转换函数"

    # 直接把 draft 展开进请求体的写法会再次丢掉 diagnoses
    assert "api.createVisit({ patientId: sel.id, ...draft })" not in src
    assert "api.review({ patientId: sel.id, ...draft })" not in src

    assert "api.createVisit(toVisitPayload(sel.id, draft))" in src
    assert "api.review(toVisitPayload(sel.id, draft))" in src


def test_to_visit_payload_maps_diags_to_diagnoses():
    src = _source()
    m = re.search(r"const toVisitPayload = .*?\n\}", src, re.S)
    assert m, "找不到 toVisitPayload 定义"
    body = m.group(0)
    assert "diagnoses: diags" in body, "toVisitPayload 未把 diags 映射为 diagnoses"


def test_payload_roundtrip_keeps_diagnosis():
    """同构模拟前端 payload 转换：诊断必须出现在 diagnoses 里。"""
    draft = {
        "complaint": "咳嗽 3 天", "present": "", "past": "", "exam": "", "note": "",
        "diags": ["J18.900"],
        "items": [{"code": "Y0002", "qty": 2}], "treatments": [], "materials": [],
        "labs": [], "exams": [],
    }
    patient_id = "P202611001"

    diags, rest = draft["diags"], {k: v for k, v in draft.items() if k != "diags"}
    payload = {"patientId": patient_id, "diagnoses": diags, **rest}

    assert payload["diagnoses"] == ["J18.900"]
    assert "diags" not in payload
    assert payload["patientId"] == patient_id
    assert payload["items"][0]["code"] == "Y0002"


def test_backend_rejects_missing_diagnosis_still():
    """后端契约本身没变：缺诊断必须 400——这正是该 bug 的表现。"""
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        tok = c.post("/api/auth/login",
                     json={"username": "doctor", "password": "Doctor@123"}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        r = c.post("/api/visits", json={"patientId": "P202611001", "complaint": "x",
                                       "items": [{"code": "Y0002", "qty": 1}]}, headers=h)
        assert r.status_code == 400
        assert "诊断" in r.json()["detail"]

        ok = c.post("/api/visits", json={"patientId": "P202611001", "complaint": "x",
                                          "diagnoses": ["J18.900"],
                                          "items": [{"code": "Y0002", "qty": 1}]}, headers=h)
        assert ok.status_code == 201
