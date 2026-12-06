"""收入院申请（规范第三条第 2、11 款）+ 跨科建议正名。

第三章原文：
  第 2 款  「支持医生处理门诊记录、检查、检验、诊断、处方、治疗处置、
             卫生材料、手术、收入院等诊疗活动。」
  第 11 款「自动向有关部门传送……手术、收住院等诊疗信息……」
"""
import pytest


def visit_payload(patient_id):
    return {
        "patientId": patient_id, "complaint": "反复咳嗽发热", "present": "受凉后起病",
        "past": "既往体健", "exam": "双肺呼吸音粗", "note": "",
        "diagnoses": ["J18.900"], "items": [{"code": "Y0007", "qty": 1}],
        "treatments": [], "materials": [], "labs": [], "exams": [],
    }


def admission_payload(patient_id, **over):
    data = {"patientId": patient_id, "toDept": "内科", "ward": "内科一病区",
            "bed": "12-3", "reason": "患者高热不退，血象升高，需进一步抗感染治疗",
            "diagnosis": "急性支气管炎", "urgent": False}
    data.update(over)
    return data


def _patient(client, doctor):
    rows = client.get("/api/patients", headers=doctor).json()
    return next((p for p in rows if p["status"] == "待诊"), None)


# ---------------------------------------------------------------- 收入院
def test_create_admission(client, doctor):
    """提交收入院申请：记录申请医生、时间、入院诊断与拟入科室。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/admissions", json=admission_payload(p["id"]), headers=doctor)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["id"].startswith("AD")
    assert body["patient"] == p["name"]
    assert body["toDept"] == "内科"
    assert body["status"] == "待入院"
    assert body["doctor"], "未记录申请医生"
    assert body["createdAt"], "未记录申请时间"
    assert body["reason"]


def test_admission_requires_reason(client, doctor):
    """收入院理由必填。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/admissions", json=admission_payload(p["id"], reason=""), headers=doctor)
    assert r.status_code == 422


def test_admission_requires_doctor_role(client, admin):
    """管理员不能开收入院申请（只读角色）。"""
    rows = client.get("/api/patients", headers=admin).json()
    r = client.post("/api/admissions", json=admission_payload(rows[0]["id"]), headers=admin)
    assert r.status_code == 403


def test_admission_rejects_non_clinical_dept(client, doctor):
    """不能把病人送进信息科这种非临床科室。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/admissions", json=admission_payload(p["id"], toDept="信息科"), headers=doctor)
    assert r.status_code == 400
    assert "不是收住院科室" in r.json()["detail"]


def test_admission_cancel_and_admit(client, doctor):
    """取消与办理入院的状态流转。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    r = client.post("/api/admissions", json=admission_payload(p["id"]), headers=doctor)
    aid = r.json()["id"]

    # 办理入院
    ok = client.post(f"/api/admissions/{aid}/admit", headers=doctor)
    assert ok.status_code == 200 and ok.json()["status"] == "已入院"
    # 已入院不能再取消
    assert client.post(f"/api/admissions/{aid}/cancel", json={"reason": "x"}, headers=doctor).status_code == 409

    # 另一张走取消
    r2 = client.post("/api/admissions", json=admission_payload(p["id"]), headers=doctor)
    aid2 = r2.json()["id"]
    c = client.post(f"/api/admissions/{aid2}/cancel", json={"reason": "病情好转"}, headers=doctor)
    assert c.status_code == 200
    body = c.json()
    assert body["status"] == "已取消"
    assert body["cancelReason"] == "病情好转"
    assert body["canceledBy"]


def test_admission_list_is_scoped(client, doctor, admin):
    """列表受科室隔离约束：医生只见本科室患者的申请。"""
    rows = client.get("/api/admissions", headers=doctor).json()
    for a in rows:
        assert a["patientId"] in {p["id"] for p in client.get("/api/patients", headers=doctor).json()}


def test_admission_audited(client, doctor, admin):
    """提交收入院要写审计。"""
    p = _patient(client, doctor)
    if not p:
        pytest.skip("演示库中暂无待诊患者")
    client.post("/api/admissions", json=admission_payload(p["id"]), headers=doctor)
    logs = client.get("/api/admin/audit", params={"action": "提交收入院申请", "limit": 5},
                      headers=admin).json()
    assert logs, "收入院申请应写审计"


# ---------------------------------------------------------------- 跨科建议正名
def test_frontend_guide_renamed():
    """「智能导引」正名为「跨科建议」，定位为转科/会诊/住院判断。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    assert "跨科建议" in src, "未正名为「跨科建议」"
    assert "智能导引" not in src, "旧名残留"
    assert "转科" in src and "会诊" in src, "未说明转科/会诊用途"
    assert "住院证" in src, "缺少住院证打印"
    assert "收入院申请" in src, "缺少收入院申请入口"


def test_ai_prompt_refocuses_on_cross_dept():
    """后端 prompt 口径改为跨科评估，不再是分诊台。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[1] / "app" / "routers" / "ai.py").read_text(encoding="utf-8")
    assert "跨科评估助手" in src, "prompt 未改为跨科评估"
    assert "分诊台的助手" not in src, "prompt 仍是分诊台口径"
    assert "收入院" in src, "prompt 未涵盖收入院判断"


def test_triage_endpoint_still_works(client, doctor):
    """接口行为不变：科室白名单 + 紧急程度三档。"""
    r = client.post("/api/triage", json={"symptoms": "胸闷心悸出冷汗1小时"}, headers=doctor)
    assert r.status_code == 200
    b = r.json()
    assert b["urgency"] in ("普通", "尽快", "急诊")
    assert b["dept"] in ("内科", "外科", "儿科", "妇产科", "骨科", "心血管内科", "神经内科",
                         "消化内科", "呼吸内科", "皮肤科", "眼科", "耳鼻喉科", "全科门诊")
