"""业务规则：服务端划价、合理用药审查、诊断文本。金额只认数据库字典价。"""
from datetime import date

from sqlalchemy.orm import Session

from .catalog import ICD, INTERACTIONS
from .models import Drug, Material, Treatment


def money(n) -> float:
    return round(float(n or 0) + 1e-9, 2)


# ---------------------------------------------------------------- 效期管控
EXPIRE_WARN_DAYS = 90          # 效期不足 90 天视为「临期」，前端标黄提醒
EXPIRED_DAYS = 0               # 已过期（<= 今天）


def _parse_expiry(expiry: str) -> date | None:
    """把字符串效期解析为 date；无法解析返回 None（视为未登记效期）。"""
    if not expiry:
        return None
    try:
        return date.fromisoformat(expiry)
    except ValueError:
        return None


def expiry_status(drug) -> str:
    """返回药品效期状态：正常 / 临期 / 过期 / 未登记。"""
    d = _parse_expiry(drug.expiry)
    if d is None:
        return "未登记"
    today = date.today()
    if d < today:
        return "过期"
    if (d - today).days < EXPIRE_WARN_DAYS:
        return "临期"
    return "正常"


def expiry_days_left(drug) -> int | None:
    """剩余有效天数；未登记效期返回 None。"""
    d = _parse_expiry(drug.expiry)
    if d is None:
        return None
    return (d - date.today()).days


def check_expiry(drugs: list[Drug]) -> list[dict]:
    """校验药品效期，返回过期/临期明细 [{code, name, expiry, status, daysLeft}]。

    - 过期：禁止开方（提交时硬拦截，返回 409）。
    - 临期：允许开方，但审查阶段给出 warn 提示。
    """
    out: list[dict] = []
    for d in drugs:
        if d is None:
            continue
        st = expiry_status(d)
        if st in ("过期", "临期"):
            out.append({
                "code": d.code, "name": d.generic, "expiry": d.expiry or "",
                "status": st, "daysLeft": expiry_days_left(d),
            })
    return out


def lookup(db: Session, kind: str, code: str):
    if kind == "drug":
        return db.get(Drug, code)
    if kind == "treat":
        return db.get(Treatment, code)
    if kind == "material":
        return db.get(Material, code)
    return None


MAX_QTY = 999          # 单行数量上限：避免 qty 取值把合计推到浮点溢出
MAX_LINES = 150        # 单张处方明细行上限


def check_stock(db: Session, lines: list[dict]) -> list[dict]:
    """校验药品库存是否够用（提交处方时调用）。

    返回不足明细 [{code, name, need, stock}]，空列表表示全部满足。
    库存是药房的账（第十章），这里只做开方前的余量校验，避免开出超卖处方。
    """
    short: list[dict] = []
    for l in lines:
        if l.get("kind") != "drug":
            continue
        drug = db.get(Drug, l.get("code"))
        if drug is None:
            continue
        need = int(l.get("qty") or 0)
        if need > (drug.stock or 0):
            short.append({"code": drug.code, "name": drug.generic, "need": need, "stock": drug.stock or 0})
    return short


def apply_stock(db: Session, lines: list[dict], sign: int = -1, *,
               lock: bool = False) -> list[dict]:
    """扣减（sign=-1）或回补（sign=+1）药品库存。

    只在「待收费」阶段占用——药房实际发药属于第十章，本系统按开方占用、
    作废回退，保证同张处方不会重复扣减。

    lock=True 时使用条件更新 `UPDATE ... WHERE stock >= qty` 原子扣减：
    由数据库保证「判定余量」与「扣减」是一步，多个医生同时开方时
    只有一条能成功，其余收到影响行数为 0 而被判定为库存不足。
    （SQLite 不支持 SELECT ... FOR UPDATE，故用条件更新替代行锁。）
    """
    short: list[dict] = []
    for l in lines:
        if l.get("kind") != "drug":
            continue
        code = l.get("code")
        qty = int(l.get("qty") or 0)
        if not lock:
            drug = db.get(Drug, code)
            if drug is None:
                continue
            drug.stock = max(0, (drug.stock or 0) + qty * sign)
            continue

        if sign < 0:
            # 原子条件扣减：库存不足时影响 0 行
            res = db.query(Drug).filter(Drug.code == code, Drug.stock >= qty).update(
                {Drug.stock: Drug.stock - qty}, synchronize_session=False)
            if not res:
                drug = db.get(Drug, code)
                short.append({"code": code,
                              "name": (drug.generic if drug else code),
                              "need": qty, "stock": (drug.stock if drug else 0)})
        else:
            db.query(Drug).filter(Drug.code == code).update(
                {Drug.stock: Drug.stock + qty}, synchronize_session=False)
    return short


class StockShortage(Exception):
    """库存不足：携带不足明细。"""

    def __init__(self, short: list[dict]):
        self.short = short
        super().__init__("库存不足")


def reserve_stock(db: Session, lines: list[dict]) -> None:
    """占用库存（提交处方时调用）：加行锁 + 校验 + 扣减，一步完成。

    不足时抛 StockShortage，调用方转成 409。
    """
    short = apply_stock(db, lines, sign=-1, lock=True)
    if short:
        raise StockShortage(short)



def price_entries(db: Session, entries) -> tuple[list[dict], float, list[dict]]:
    """entries: [{kind, code, qty, usage}]；返回 (明细行, 合计, 错误)。忽略任何前端传入的价格。

    数量在这里再做一次硬校验（schema 已有 Field 约束，但 price_entries 也会被
    内部调用）：非整数、越界、超大值一律进 errors，不参与合计。
    """
    lines, errors, total = [], [], 0.0
    entries = list(entries or [])
    if len(entries) > MAX_LINES:
        errors.append({"index": -1, "code": "", "reason": f"明细行数超过上限 {MAX_LINES}"})
        return lines, total, errors
    for i, e in enumerate(entries):
        kind = getattr(e, "kind", None) or (e.get("kind") if isinstance(e, dict) else "drug") or "drug"
        code = getattr(e, "code", None) or (e.get("code") if isinstance(e, dict) else None)
        raw_qty = getattr(e, "qty", 1) if not isinstance(e, dict) else e.get("qty", 1)
        try:
            qty = int(raw_qty)
        except (TypeError, ValueError, OverflowError):
            errors.append({"index": i, "code": code, "reason": "数量必须为整数"})
            continue
        usage = getattr(e, "usage", "") if not isinstance(e, dict) else e.get("usage", "")
        obj = lookup(db, kind, code)
        if obj is None:
            errors.append({"index": i, "code": code, "reason": f"项目不存在：{code}"})
            continue
        if qty <= 0 or qty > MAX_QTY:
            errors.append({"index": i, "code": code,
                           "reason": f"数量必须为 1–{MAX_QTY} 的整数（当前 {qty}）"})
            continue
        unit_price = float(obj.price)
        amount = money(unit_price * qty)
        total = money(total + amount)
        lines.append({
            "kind": kind,
            "code": obj.code,
            "name": getattr(obj, "name", None) or getattr(obj, "generic", ""),
            "spec": getattr(obj, "spec", "") or getattr(obj, "unit", ""),
            "unit": getattr(obj, "unit", ""),
            "qty": qty,
            "price": unit_price,
            "amount": amount,
            "ins": getattr(obj, "ins", "自费"),
            "usage": usage or getattr(obj, "usage", ""),
        })
    return lines, total, errors


def diagnosis_text(diags: list[str]) -> str:
    name_map = {i["code"]: i["name"] for i in ICD}
    return "、".join(f"{name_map.get(c, c)}（{c}）" for c in diags or [])


def review(db: Session, patient, items) -> list[dict]:
    """五维审查：过敏、相互作用、剂量、禁忌、重复用药，外加效期管控。"""
    issues: list[dict] = []
    seen: dict[str, str] = {}
    drugs = [db.get(Drug, getattr(i, "code", None) or (i.get("code") if isinstance(i, dict) else None)) for i in items or []]
    drugs = [d for d in drugs if d]

    for d in drugs:
        dname = getattr(d, "name", None) or d.generic
        # 效期管控：过期禁止、临期提醒
        est = expiry_status(d)
        if est == "过期":
            issues.append({"level": "danger", "title": "药品已过效期",
                           "text": f"{dname} 效期 {d.expiry or '未登记'} 已过，禁止开方。"})
        elif est == "临期":
            issues.append({"level": "warn", "title": "药品临期",
                           "text": f"{dname} 效期 {d.expiry} 不足 {EXPIRE_WARN_DAYS} 天，请谨慎开方。"})

        if patient and patient.allergy and d.allergen and patient.allergy == d.allergen:
            issues.append({"level": "danger", "title": "药物过敏",
                           "text": f"患者过敏史【{patient.allergy}】，{dname} 属同类药物，禁用。"})
        diagnosis = getattr(patient, "diagnosis", "") if patient else ""
        if d.contra and patient:
            first = (getattr(patient, "complaint", "") or "")
            if d.contra in (first + (diagnosis or "")):
                issues.append({"level": "danger", "title": "禁忌症", "text": f"{dname} 说明书禁忌：{d.contra}"})
        if patient and patient.age and patient.age < 18 and d.generic == "左氧氟沙星":
            issues.append({"level": "danger", "title": "年龄禁忌", "text": f"左氧氟沙星 18 岁以下禁用，患者 {patient.age} 岁。"})
        if d.generic in seen:
            issues.append({"level": "warn", "title": "重复用药",
                           "text": f"存在成分相同的药物：{dname} 与 {seen[d.generic]}（通用名 {d.generic}）"})
        else:
            seen[d.generic] = dname

        dose_per = 0
        freq = 1
        for i in items or []:
            code = getattr(i, "code", None) or (i.get("code") if isinstance(i, dict) else None)
            if code == d.code:
                dose_per = float(getattr(i, "dose_per", 0) or (i.get("dosePer", 0) if isinstance(i, dict) else 0) or 0)
                freq = {"qd": 1, "bid": 2, "tid": 3, "q8h": 3, "q12h": 2, "st": 1, "prn": 1}.get(
                    (getattr(i, "freq", "") or (i.get("freq") if isinstance(i, dict) else "")), 1)
                break
        if d.max_dose and dose_per and dose_per * freq > d.max_dose * 1.0001:
            issues.append({"level": "warn", "title": "剂量超量",
                           "text": f"{dname} 日剂量 {money(dose_per * freq)}{d.dose_unit}，超过上限 {d.max_dose}{d.dose_unit}。"})

    for i in range(len(drugs)):
        for j in range(i + 1, len(drugs)):
            a, b = drugs[i], drugs[j]
            for rule in INTERACTIONS:
                if {a.generic, b.generic} == {rule["a"], rule["b"]}:
                    issues.append({
                        "level": "danger" if rule["level"] in ("禁忌", "严重") else "warn",
                        "title": f"相互作用 · {rule['level']}",
                        "text": f"{(getattr(a,'name',None) or a.generic)} × {(getattr(b,'name',None) or b.generic)}：{rule['note']}",
                    })
    return issues

