"""信息科等非临床科室不应有医生账号与患者。

回归背景
--------
演示数据里曾给「信息科」配了医生账号 doc_it（沈明辉）与患者柳青，
而信息科是医院 IT 运维部门、没有门诊，导致「信息科也能接诊开方」。
"""
import pytest

from app.demo_data import DEPT_DOCTORS, DEPT_PATIENTS, NON_CLINICAL_DEPTS


def test_non_clinical_depts_not_empty():
    """非临床科室清单要明确。"""
    assert "信息科" in NON_CLINICAL_DEPTS


def test_no_doctor_account_for_non_clinical_dept():
    """非临床科室不设医生账号。"""
    for dept, username, name, title, phone in DEPT_DOCTORS:
        assert dept not in NON_CLINICAL_DEPTS, f"{dept} 是非临床科室，不应有医生账号 {username}"


def test_no_patient_in_non_clinical_dept():
    """非临床科室不应有患者。"""
    for p in DEPT_PATIENTS:
        assert p[8] not in NON_CLINICAL_DEPTS, f"患者 {p[0]} 挂在非临床科室 {p[8]}"


def test_all_dept_doctors_have_patients():
    """每个有医生的科室都应配到患者（避免有科室空队列）。"""
    depts = {d[0] for d in DEPT_DOCTORS}
    pat_depts = {p[8] for p in DEPT_PATIENTS}
    assert depts <= pat_depts, f"这些科室没有患者：{depts - pat_depts}"


def test_create_doctor_in_non_clinical_dept_rejected(client, admin):
    """管理员也不能在信息科建医生账号。"""
    r = client.post("/api/admin/users", json={
        "username": "it_doc_x", "name": "信息科医生", "role": "doctor",
        "dept": "信息科", "password": "It@123456"}, headers=admin)
    assert r.status_code == 400, r.text
    assert "非临床科室" in r.json()["detail"]


def test_create_admin_in_non_clinical_dept_allowed(client, admin):
    """管理员角色可以挂在信息科（那是它的归属科室）。"""
    r = client.post("/api/admin/users", json={
        "username": "it_admin_x", "name": "信息科管理员", "role": "admin",
        "dept": "信息科", "password": "It@123456"}, headers=admin)
    assert r.status_code == 201, r.text
    # 清理
    uid = r.json()["user"]["id"]
    client.patch(f"/api/admin/users/{uid}", json={"active": False}, headers=admin)


def test_frontend_dept_list_excludes_it(client, admin):
    """前端科室下拉不应出现信息科。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    i = src.find("USER_DEPTS")
    seg = src[i:i + 300]
    assert "信息科" not in seg, "科室下拉仍含信息科"
    assert "内科" in seg and "耳鼻喉科" in seg
