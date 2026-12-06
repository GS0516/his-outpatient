"""身份证脱敏：格式、存量归一、以及接口不泄露完整证件号。"""
import re

from app.masking import ID_PREFIX, ID_MASK_DOTS, ID_TAIL_LEN, id_tail, is_masked, mask_id


def test_mask_id_format():
    """脱敏结果必须是「前 6 位 + .... + 后 4 位」。"""
    out = mask_id("110101199003071234")
    assert out == "110101....1234", out
    assert len(out) == 14
    assert out.count(".") == 4


def test_mask_id_keeps_prefix_and_tail():
    full = "110101199003071234"
    out = mask_id(full)
    assert out[:6] == full[:6]
    assert out[-4:] == full[-4:]
    assert full[6:14] not in out, "中间 8 位必须被遮蔽"


def test_mask_id_handles_various_inputs():
    assert mask_id("") == ""
    assert mask_id("11010119900307123X") == "110101....123X"
    assert mask_id("110101 19900307 1234") == "110101....1234"
    # 已是脱敏串再处理，结果稳定
    assert mask_id("110101....1234") == "110101....1234"
    # 长度不足：整体遮蔽，只留末四位
    short = mask_id("12345")
    assert short.endswith("345")
    assert "1" not in short.replace("345", "")


def test_id_tail():
    assert id_tail("110101199003071234") == "1234"
    assert id_tail("110101....1234") == "1234"
    assert id_tail("") == ""


def test_is_masked():
    assert is_masked("110101....1234")
    assert is_masked("430102********1234")
    assert not is_masked("110101199003071234")


def test_patient_ids_are_masked_in_database(client, doctor):
    """库里的身份证必须已是脱敏格式，且不含完整号码。"""
    rows = client.get("/api/patients", headers=doctor).json()
    assert rows
    for p in rows:
        masked = p["idMasked"]
        assert masked, f"{p['id']} 没有身份证脱敏值"
        assert re.match(r"^\d{6}\.{4}\w{4}$", masked), f"{p['id']} 脱敏格式不对：{masked}"
        assert "*" not in masked, f"{p['id']} 仍是旧星号格式"
        assert len(p["idTail"]) == 4


def test_api_never_returns_full_id(client, doctor):
    """接口不得返回完整身份证号或出生日期段。"""
    raw = client.get("/api/patients", headers=doctor).text
    assert "1101011990" not in raw, "接口泄露了完整身份证号"
    for p in client.get("/api/patients", headers=doctor).json():
        assert "idFull" not in p and "idNumber" not in p and "idCard" not in p
        assert set(p.keys()) >= {"idMasked", "idTail"}


def test_admin_list_also_masked(client, admin):
    rows = client.get("/api/admin/users", headers=admin)
    assert rows.status_code == 200
    # 管理员看到的患者同样脱敏
    pats = client.get("/api/patients", headers=admin).json()
    for p in pats:
        assert re.match(r"^\d{6}\.{4}\w{4}$", p["idMasked"]), p["idMasked"]


def test_normalize_masks_rewrites_legacy_format(client):
    """存量星号格式应被归一成点号格式。"""
    from app.db import SessionLocal
    from app.models import Patient
    from app.seed import normalize_id_masks

    with SessionLocal() as db:
        p = db.query(Patient).first()
        old = p.id_masked
        p.id_masked = "430102********" + p.id_tail
        db.commit()

        fixed = normalize_id_masks(db)
        db.refresh(p)
        assert fixed >= 1
        assert p.id_masked == mask_id(ID_PREFIX + p.id_tail)
        assert p.id_masked.endswith(p.id_tail)
        assert old is not None
