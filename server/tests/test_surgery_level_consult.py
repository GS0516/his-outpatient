"""补齐第三章剩余缺口：手术申请（第 2、11 款）、医生等级（第 10 款）、
用药咨询（第 3 款）。

第三章原文：
  第 2 款  「支持医生处理……手术、收入院等诊疗活动。」
  第 3 款  「提供处方的自动监测和咨询功能：药品剂量、药品相互作用、
             配伍禁忌、适应症等。」
  第 10 款 「提供医生权限管理，如部门、等级、功能等。」
  第 11 款 「自动向有关部门传送……手术、收住院等诊疗信息……」
"""
import pytest


def surgery_payload(patient_id, **over):
    data = {"patientId": patient_id, "name": "腹腔镜胆囊切除术", "kind": "一般手术",
            "part": "胆囊", "preop": "慢性胆囊炎伴急性发作",
            "indication": "反复右上腹痛伴胆囊结石，具备手术指征",
            "plan": "腹腔镜下全切", "anes": "全麻", "elective": True}
    data.update(over)
    return data


def _patient(client, doctor):
    rows = client.get("/api/patients", headers=doctor).json()
    return next((p for p in rows if p["status"] == "待诊"), None)


# ---------------------------------------------------------------- 手术
def test_create_surgery(client, doctor):
    """手术申请：记录名称、部位、指征、申请医生与时间。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["id"].startswith("SG")
    assert b["patient"] == p["name"]
    assert b["name"] == "腹腔镜胆囊切除术"
    assert b["status"] == "待排班"
    assert b["doctor"] and b["createdAt"]
    assert b["indication"]


def test_surgery_requires_indication(client, doctor):
    """手术指征必填。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/surgeries", json=surgery_payload(p["id"], indication=""), headers=doctor)
    assert r.status_code == 422


def test_surgery_cancel_and_schedule(client, doctor):
    """排班与取消的状态流转。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
    sid = r.json()["id"]

    s = client.post(f"/api/surgeries/{sid}/schedule", headers=doctor)
    assert s.status_code == 200 and s.json()["status"] == "已安排"
    assert client.post(f"/api/surgeries/{sid}/cancel", json={"reason": "x"}, headers=doctor).status_code == 409

    r2 = client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
    sid2 = r2.json()["id"]
    c = client.post(f"/api/surgeries/{sid2}/cancel", json={"reason": "患者拒绝手术"}, headers=doctor)
    assert c.status_code == 200
    assert c.json()["status"] == "已取消"
    assert c.json()["cancelReason"] == "患者拒绝手术"


def test_surgery_admin_cannot(client, admin):
    """管理员只读，不能开手术申请。"""
    rows = client.get("/api/patients", headers=admin).json()
    r = client.post("/api/surgeries", json=surgery_payload(rows[0]["id"]), headers=admin)
    assert r.status_code == 403


def test_surgery_audited(client, doctor, admin):
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
    logs = client.get("/api/admin/audit", params={"action": "提交手术申请", "limit": 5}, headers=admin).json()
    assert logs, "手术申请应写审计"


# ---------------------------------------------------------------- 医生等级
def test_level_in_me(client, doctor):
    """/api/auth/me 应返回医生等级（第 10 款：权限管理含等级）。"""
    me = client.get("/api/auth/me", headers=doctor).json()
    assert "level" in me, "未返回医生等级"
    assert me["level"] in ("住院医师", "主治医师", "副主任医师", "主任医师")


def test_level_gate_blocks_junior(client, doctor, admin):
    """住院医师不得开手术/收入院申请（403 并说明所需等级）。"""
    from app.db import SessionLocal
    from app.models import User

    me = client.get("/api/auth/me", headers=doctor).json()
    with SessionLocal() as db:
        u = db.get(User, me["id"])
        old = u.level
        u.level = "住院医师"
        db.commit()
    try:
        p = _patient(client, doctor)
        if not p:
            pytest.skip("演示库中暂无待诊患者")
        r = client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
        assert r.status_code == 403, r.text
        assert "主治医师" in r.json()["detail"]

        a = client.post("/api/admissions", headers=doctor, json={
            "patientId": p["id"], "toDept": "内科", "reason": "需要进一步治疗"})
        assert a.status_code == 403
    finally:
        with SessionLocal() as db:
            u = db.get(User, me["id"])
            u.level = old
            db.commit()


def test_level_gate_allows_senior(client, doctor):
    """主治医师及以上可以开手术申请。"""
    from app.db import SessionLocal
    from app.models import User

    me = client.get("/api/auth/me", headers=doctor).json()
    with SessionLocal() as db:
        u = db.get(User, me["id"])
        old = u.level
        u.level = "主治医师"
        db.commit()
    try:
        p = _patient(client, doctor)
        if not p:
            pytest.skip("演示库中暂无待诊患者")
        r = client.post("/api/surgeries", json=surgery_payload(p["id"]), headers=doctor)
        assert r.status_code == 201, r.text
    finally:
        with SessionLocal() as db:
            u = db.get(User, me["id"])
            u.level = old
            db.commit()


# ---------------------------------------------------------------- 用药咨询
def test_drug_consult(client, doctor):
    """用药咨询应返回剂量、适应症、禁忌与相互作用。"""
    r = client.get("/api/drugs/Y0002/consult", headers=doctor)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["code"] == "Y0002"
    assert b["usage"], "缺常规用法与剂量"
    assert b["indication"], "缺功能与适应症"
    assert b["contra"], "缺不良反应/禁忌"
    assert "interactions" in b
    assert "仅供参考" in b["disclaimer"]


def test_drug_consult_404(client, doctor):
    assert client.get("/api/drugs/NOPE/consult", headers=doctor).status_code == 404


# ---------------------------------------------------------------- 前端
def test_frontend_has_surgery_and_consult():
    """前端：手术页签、用药咨询入口、等级显示。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    assert "'surgery', '手术'" in src, "缺手术页签"
    assert "SurgeryTab" in src, "缺手术组件"
    assert "printSurgery" in src, "缺手术申请单打印"
    assert "用药咨询" in src, "缺用药咨询入口"
    assert "ConsultModal" in src, "缺用药咨询组件"
    assert "user.level" in src, "侧栏未显示医生等级"
