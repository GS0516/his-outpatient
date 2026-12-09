"""门诊医生工作站 API（第三章）。"""
from datetime import datetime
from random import randint
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..catalog import EXAM_ITEMS, ICD, INTERACTIONS, LAB_ITEMS
from ..db import get_db
from ..demo_data import NON_CLINICAL_DEPTS
from ..models import (Admission, Drug, Exam, LabOrder, Material, Patient, Prescription,
                         RxItem, Surgery, Template, Transfer, Treatment, User, Visit)
from ..schemas import (AdmissionCancelIn, AdmissionIn, ItemIn, SurgeryCancelIn,
                         SurgeryIn, TemplateIn, TransferCancelIn, TransferIn, VisitIn, VoidIn)
from ..security import (audit, doctor_level, get_current_user, require_level,
                         require_roles)
from ..services import (StockShortage, apply_stock, check_expiry, diagnosis_text, expiry_status,
                        lookup, money, price_entries, reserve_stock, review)

router = APIRouter(prefix="/api", tags=["clinic"])


# ---------------------------------------------------------------- 数据可见范围
def scoped_patients(db: Session, user: User):
    """按角色收敛患者可见范围（行级权限 / 科室隔离）。

    - doctor：**本科室**全部患者（待诊 + 已完成）+ 分派给本人的患者
    - admin ：只读全量（审计/管理需要），但无任何写权限（由 require_roles 保证）
    - 其他角色：不可见

    科室隔离口径：医生只处理本科室的门诊，其他科室的患者既不进入其队列，
    也不能被其读取历史病历、调用 AI 助手或代为开方。管理员作为运维角色
    例外，可见全量但无写权限。
    """
    q = db.query(Patient)
    if user.role == "admin":
        return q
    if user.role == "doctor":
        return q.filter(or_(Patient.dept == user.dept,
                            Patient.doctor == user.name))
    return q.filter(False)          # 其他角色：空集（当前模型只有 doctor/admin）


def accessible_patient(db: Session, user: User, pid: str, *, for_history: bool = False):
    """越权与不存在统一返回 404，避免通过状态码枚举患者编号。

    for_history=True 与普通访问同口径（科室隔离已覆盖），保留该参数是为了
    明确「读历史病历」的语义，便于后续按需收紧。
    """
    p = scoped_patients(db, user).filter(Patient.id == pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="患者不存在或不在您的接诊范围")
    return p


def new_suffix() -> str:
    """毫秒级时间戳 + 随机段，避免同一秒内重复提交撞主键。"""
    return f"{datetime.now().strftime('%Y%m%d%H%M%S%f')[:-3]}{uuid4().hex[:4]}"


# ---------------------------------------------------------------- 序列化
def patient_dict(p: Patient) -> dict:
    return {
        "id": p.id, "mrn": p.mrn, "card": p.card, "name": p.name, "sex": p.sex, "age": p.age,
        "phone": p.phone, "idMasked": p.id_masked, "idTail": p.id_tail, "ins": p.ins,
        "allergy": p.allergy or "", "status": p.status, "dept": p.dept, "doctor": p.doctor,
        "complaint": p.complaint or "", "present": p.present or "", "past": p.past or "",
        "exam": p.exam or "", "temp": p.temp, "pulse": p.pulse, "bp": p.bp,
    }


def visit_dict(v: Visit) -> dict:
    return {
        "id": v.id, "patientId": v.patient_id, "patient": v.patient_name, "date": v.date,
        "time": v.time, "dept": v.dept, "doctor": v.doctor, "complaint": v.complaint,
        "present": v.present, "past": v.past, "exam": v.exam, "note": v.note,
        "diagnosis": v.diagnosis, "diags": v.diags or [], "total": v.total, "status": v.status,
    }


def rx_dict(r: Prescription) -> dict:
    return {
        "id": r.id, "visitId": r.visit_id, "patientId": r.patient_id, "patient": r.patient_name,
        "doctor": r.doctor, "diagnosis": r.diagnosis, "total": r.total, "status": r.status,
        "voidReason": r.void_reason, "voidBy": r.void_by, "voidAt": r.void_at,
        "createdAt": r.created_at,
        "items": [{"code": i.code, "name": i.name, "spec": i.spec, "qty": i.qty,
                   "price": i.price, "amount": i.amount, "usage": i.usage} for i in r.items],
    }


def lab_dict(l: LabOrder) -> dict:
    return {"id": l.id, "patientId": l.patient_id, "visitId": l.visit_id, "items": l.items or [],
            "specimen": l.specimen, "status": l.status, "results": l.results or [], "createdAt": l.created_at}


def exam_dict(e: Exam) -> dict:
    return {"id": e.id, "patientId": e.patient_id, "visitId": e.visit_id, "item": e.item,
            "part": e.part, "status": e.status, "createdAt": e.created_at}


def template_dict(t: Template) -> dict:
    return {"id": t.id, "name": t.name, "owner": t.owner, "dept": t.dept,
            "items": t.items or [], "note": t.note}


# ---------------------------------------------------------------- 字典与患者
@router.get("/dicts")
def dicts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    def drug(d: Drug):
        return {"code": d.code, "name": d.generic + ("（" + d.trade + "）" if d.trade else ""),
                "generic": d.generic, "trade": d.trade, "spec": d.spec, "form": d.form,
                "unit": d.unit, "price": d.price, "ins": d.ins, "stock": d.stock,
                "batch": d.batch, "expiry": d.expiry, "expiryStatus": expiry_status(d),
                "allergen": d.allergen, "maxDose": d.max_dose, "doseUnit": d.dose_unit,
                "usage": d.usage, "indication": d.indication, "contra": d.contra}

    return {
        "icd": ICD,
        "drugs": [drug(d) for d in db.query(Drug).order_by(Drug.code).all()],
        "treatments": [{"code": t.code, "name": t.name, "unit": t.unit, "price": t.price, "ins": t.ins}
                       for t in db.query(Treatment).order_by(Treatment.code).all()],
        "materials": [{"code": m.code, "name": m.name, "spec": m.spec, "unit": m.unit,
                       "price": m.price, "ins": m.ins}
                      for m in db.query(Material).order_by(Material.code).all()],
        "labItems": LAB_ITEMS,
        "examItems": EXAM_ITEMS,
    }


@router.get("/patients")
def patients(status: str | None = None, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = scoped_patients(db, user)
    if status:
        q = q.filter(Patient.status == status)
    return [patient_dict(p) for p in q.order_by(Patient.id).all()]


@router.get("/patients/{pid}")
def patient(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return patient_dict(accessible_patient(db, user, pid))


@router.get("/patients/{pid}/history")
def history(pid: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    patient_row = accessible_patient(db, user, pid, for_history=True)
    pid = patient_row.id
    visits = db.query(Visit).filter(Visit.patient_id == pid).order_by(Visit.date.desc()).all()
    rxs = db.query(Prescription).filter(Prescription.patient_id == pid).all()
    labs = db.query(LabOrder).filter(LabOrder.patient_id == pid).all()
    exams = db.query(Exam).filter(Exam.patient_id == pid).all()
    return {"visits": [visit_dict(v) for v in visits], "prescriptions": [rx_dict(r) for r in rxs],
            "labs": [lab_dict(l) for l in labs], "exams": [exam_dict(e) for e in exams]}


@router.get("/patients/{pid}/trend")
def trend(pid: str, code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accessible_patient(db, user, pid, for_history=True)
    points = []
    for lab in db.query(LabOrder).filter(LabOrder.patient_id == pid).all():
        for r in lab.results or []:
            if r.get("code") == code:
                points.append({"date": (lab.created_at or "")[:10], "v": r.get("v")})
    points.sort(key=lambda x: x["date"])
    item = next((i for i in LAB_ITEMS if i["code"] == code), None)
    return {"points": points, "item": item}


# ---------------------------------------------------------------- 划价与审查（服务端）
@router.post("/review")
def review_items(payload: VisitIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    patient = accessible_patient(db, user, payload.patient_id)
    entries = list(payload.items) + list(payload.treatments) + list(payload.materials)
    for t in payload.treatments:
        t.kind = "treat"
    for m in payload.materials:
        m.kind = "material"
    lines, total, errors = price_entries(db, entries)
    issues = review(db, patient, payload.items)
    return {"lines": lines, "total": total, "errors": errors, "issues": issues}


# ---------------------------------------------------------------- 提交门诊病历
@router.post("/visits", status_code=201)
def create_visit(payload: VisitIn, request: Request,
                 user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    patient = accessible_patient(db, user, payload.patient_id)
    if not payload.complaint.strip():
        raise HTTPException(status_code=400, detail="主诉不能为空")
    if not payload.diagnoses:
        raise HTTPException(status_code=400, detail="请至少录入一条诊断")

    # 已有「待收费」处方时不允许再开：必须先作废原处方才能重开（规范第三条第 5 款）
    pending_rx = db.query(Prescription).filter(
        Prescription.patient_id == patient.id,
        Prescription.status == "待收费").count()
    if pending_rx:
        raise HTTPException(
            status_code=409,
            detail="该患者已有待收费处方，请先作废原处方后再重新开方")

    for t in payload.treatments:
        t.kind = "treat"
    for m in payload.materials:
        m.kind = "material"
    entries = list(payload.items) + list(payload.treatments) + list(payload.materials)
    if not entries:
        raise HTTPException(status_code=400, detail="处方与处置均为空，无法提交")

    lines, total, errors = price_entries(db, entries)
    if errors:
        raise HTTPException(status_code=400, detail="明细有误：" + "；".join(e["reason"] for e in errors))

    # 效期硬拦截：过期药品禁止开方（临期只提示、不拦截）
    drug_entries = [e for e in entries if (getattr(e, "kind", "drug") or "drug") == "drug"]
    expired = [x for x in check_expiry([lookup(db, "drug", getattr(e, "code", "")) for e in drug_entries])
               if x["status"] == "过期"]
    if expired:
        raise HTTPException(
            status_code=409,
            detail="存在已过效期药品，禁止开方：" + "；".join(
                f"{x['name']}（效期 {x['expiry'] or '未登记'}）" for x in expired))

    stamp = datetime.now()
    suffix = new_suffix()
    visit_id = "V" + suffix
    diag = diagnosis_text(payload.diagnoses)

    try:
        visit = Visit(
            id=visit_id, patient_id=patient.id, patient_name=patient.name,
            date=stamp.strftime("%Y-%m-%d"), time=stamp.strftime("%Y-%m-%d %H:%M"),
            dept=patient.dept, doctor=user.name, complaint=payload.complaint,
            present=payload.present, past=payload.past, exam=payload.exam, note=payload.note,
            diagnosis=diag, diags=payload.diagnoses, total=total, status="已提交",
        )
        db.add(visit)

        rx = None
        drug_lines = [l for l in lines if l["kind"] == "drug"]
        if drug_lines:
            rx = Prescription(
                id="RX" + suffix, visit_id=visit_id, patient_id=patient.id, patient_name=patient.name,
                doctor=user.name, diagnosis=diag, total=total, status="待收费",
                created_at=stamp.strftime("%Y-%m-%d %H:%M"),
            )
            db.add(rx)
            for l in drug_lines:
                db.add(RxItem(prescription_id=rx.id, code=l["code"], name=l["name"], spec=l["spec"],
                              qty=l["qty"], price=l["price"], amount=l["amount"], usage=l["usage"]))

        for code in payload.labs:
            db.add(LabOrder(id=f"LB{suffix}{code[-1]}", patient_id=patient.id, visit_id=visit_id,
                            items=[code], specimen="全血", status="待采样", results=[],
                            created_at=stamp.strftime("%Y-%m-%d %H:%M")))
        for i, e in enumerate(payload.exams):
            db.add(Exam(id=f"EX{suffix}{i}", patient_id=patient.id, visit_id=visit_id,
                        item=e.item, part=e.part, status="待检查", created_at=stamp.strftime("%Y-%m-%d %H:%M")))

        patient.status = "已完成"
        # 占用药品库存：条件更新原子扣减，避免多医生同时开方超卖
        # （药房发药属第十章，此处按开方占用、作废回退）
        try:
            reserve_stock(db, lines)
        except StockShortage as exc:
            raise HTTPException(
                status_code=409,
                detail="库存不足：" + "；".join(
                    f"{s['name']} 需 {s['need']}、仅剩 {s['stock']}" for s in exc.short))
        audit(db, user, "提交门诊病历与处方", "visit", visit_id,
              f"{diag}；明细 {len(lines)} 项，合计 {total}；检验 {len(payload.labs)}、检查 {len(payload.exams)}",
              request)
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except IntegrityError as exc:
        # 唯一索引拦截：同一患者并发提交出了第二张待收费处方
        db.rollback()
        if "uq_prescriptions_pending_per_patient" in str(exc.orig) or "prescriptions.patient_id" in str(exc.orig):
            raise HTTPException(
                status_code=409,
                detail="该患者刚刚已由另一位医生开方，请先作废原处方后再重新开方")
        raise HTTPException(status_code=500, detail=f"提交失败：{exc}")
    except Exception as exc:  # 事务回滚，避免半条记录
        db.rollback()
        raise HTTPException(status_code=500, detail=f"提交失败：{exc}")

    db.refresh(visit)
    return {"visit": visit_dict(visit), "prescription": rx_dict(rx) if rx else None,
            "labs": len(payload.labs), "exams": len(payload.exams)}


# ---------------------------------------------------------------- 作废
@router.post("/prescriptions/{rx_id}/void")
def void_prescription(rx_id: str, payload: VoidIn, request: Request,
                      user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    rx = db.get(Prescription, rx_id)
    if not rx:
        raise HTTPException(status_code=404, detail="处方不存在")
    accessible_patient(db, user, rx.patient_id)          # 非接诊范围 → 404，禁止跨科室作废
    if rx.status != "待收费":
        raise HTTPException(status_code=409, detail=f"该处方状态不允许作废：{rx.status}")

    rx.status = "已作废"
    rx.void_reason = payload.reason or "未填写原因"
    rx.void_by = user.name
    rx.void_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    db.flush()          # 先把状态落库，下面的统计才不会把本张算作「待收费」

    # 回退库存：作废等于这张处方从未占用药品
    drug_lines = [{"kind": "drug", "code": i.code, "qty": i.qty} for i in rx.items]
    apply_stock(db, drug_lines, sign=+1)

    # 处方作废后，把患者退回候诊队列，医生才能重新接诊开方（规范第三条第 5 款：
    # 一经确认不得更改，同时提供作废功能；作废即解锁）。
    patient = db.get(Patient, rx.patient_id)
    reopened = False
    if patient and patient.status == "已完成":
        # 该患者名下已无「待收费」处方时，说明当前这次已经作废干净 → 退回待诊
        pending = db.query(Prescription).filter(
            Prescription.patient_id == patient.id,
            Prescription.status == "待收费").count()
        if pending == 0:
            patient.status = "待诊"
            reopened = True

    # 同步作废本次就诊记录：处方作废后，原病历不应继续以「已提交」留在历史里，
    # 否则患者会被卡在「已完成」而无法重新接诊。
    visit = db.get(Visit, rx.visit_id) if rx.visit_id else None
    visit_voided = False
    if visit and visit.status == "已提交":
        visit.status = "已作废"
        visit_voided = True

    # 联动作废本次就诊下的检验单与检查单：它们与处方、就诊同生共死，
    # 否则作废后仍会残留「待采样/待检查」的孤儿单，KPI「待检验/检查」也不会减少。
    labs_voided = exams_voided = 0
    if rx.visit_id:
        labs_voided = db.query(LabOrder).filter(
            LabOrder.visit_id == rx.visit_id,
            LabOrder.status.in_(["待采样", "检验中"])).update(
            {"status": "已作废"}, synchronize_session=False)
        exams_voided = db.query(Exam).filter(
            Exam.visit_id == rx.visit_id,
            Exam.status == "待检查").update(
            {"status": "已作废"}, synchronize_session=False)

    # 该患者若无「已提交」的就诊记录，说明这次门诊已整体作废
    if patient and patient.status == "已完成":
        active = db.query(Visit).filter(
            Visit.patient_id == patient.id, Visit.status == "已提交").count()
        if active == 0:
            patient.status = "待诊"
            reopened = True

    audit(db, user, "作废处方", "prescription", rx.id,
          f"{rx.void_reason}；就诊{'同步作废' if visit_voided else '未动'}；"
          f"检验作废 {labs_voided}、检查作废 {exams_voided}；"
          f"患者状态{'退回待诊' if reopened else '保持已完成'}", request)
    db.commit()
    result = rx_dict(rx)
    result["patientStatus"] = patient.status if patient else ""
    result["reopened"] = reopened
    result["visitVoided"] = visit_voided
    result["labsVoided"] = labs_voided
    result["examsVoided"] = exams_voided
    return result


# ---------------------------------------------------------------- 模板
@router.get("/templates")
def templates(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [template_dict(t) for t in db.query(Template).order_by(Template.id).all()]


@router.post("/templates", status_code=201)
def create_template(payload: TemplateIn, request: Request,
                    user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    if not payload.name.strip() or not payload.items:
        raise HTTPException(status_code=400, detail="模板名称与明细不能为空")
    t = Template(id=f"TPL{randint(1000, 9999)}", name=payload.name, owner=user.name, dept=user.dept,
                 items=[i.model_dump(by_alias=True) for i in payload.items], note=payload.note,
                 created_at=datetime.now().strftime("%Y-%m-%d %H:%M"))
    db.add(t)
    audit(db, user, "保存医嘱模板", "template", t.id, payload.name, request)
    db.commit()
    return template_dict(t)


@router.delete("/templates/{tid}")
def delete_template(tid: str, request: Request,
                    user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    t = db.get(Template, tid)
    if not t:
        raise HTTPException(status_code=404, detail="模板不存在")
    if t.owner != user.name:
        raise HTTPException(status_code=403, detail="只能删除本人创建的模板")
    db.delete(t)
    audit(db, user, "删除医嘱模板", "template", tid, t.name, request)
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- 工作台
@router.get("/dashboard")
def dashboard(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    today = datetime.now().strftime("%Y-%m-%d")
    ids = [row[0] for row in scoped_patients(db, user).with_entities(Patient.id).all()]
    waiting = db.query(Patient).filter(Patient.id.in_(ids), Patient.status == "待诊").count() if ids else 0
    done = db.query(Patient).filter(Patient.id.in_(ids), Patient.status == "已完成").count() if ids else 0
    return {
        "waiting": waiting,
        "done": done,
        "visitsToday": db.query(Visit).filter(Visit.date == today, Visit.patient_id.in_(ids)).count() if ids else 0,
        "rxPending": db.query(Prescription).filter(Prescription.patient_id.in_(ids),
                                                   Prescription.status == "待收费").count() if ids else 0,
        "labsPending": db.query(LabOrder).filter(LabOrder.patient_id.in_(ids),
                                                 LabOrder.status.in_(["待采样", "检验中"])).count() if ids else 0,
        "examsPending": db.query(Exam).filter(Exam.patient_id.in_(ids),
                                              Exam.status == "待检查").count() if ids else 0,
    }


@router.get("/dashboard/detail")
def dashboard_detail(kind: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """KPI 卡片的明细列表，供「今日就诊 / 待收费处方 / 待检验检查」点击后浏览查看。

    均受科室隔离约束，只返回当前医生可见患者的相关记录。
    """
    ids = [row[0] for row in scoped_patients(db, user).with_entities(Patient.id).all()]
    if not ids:
        return []

    if kind == "visits":
        today = datetime.now().strftime("%Y-%m-%d")
        rows = (db.query(Visit).filter(Visit.date == today, Visit.patient_id.in_(ids))
                .order_by(Visit.time.desc()).all())
        return [visit_dict(v) for v in rows]

    if kind == "prescriptions":
        rows = (db.query(Prescription).filter(Prescription.patient_id.in_(ids),
                                              Prescription.status == "待收费")
                .order_by(Prescription.created_at.desc()).all())
        return [rx_dict(r) for r in rows]

    if kind == "labs":
        rows = (db.query(LabOrder).filter(LabOrder.patient_id.in_(ids),
                                          LabOrder.status.in_(["待采样", "检验中"]))
                .order_by(LabOrder.created_at.desc()).all())
        names = {p.id: p.name for p in db.query(Patient).filter(Patient.id.in_(ids)).all()}
        return [{**lab_dict(l), "patient": names.get(l.patient_id, "")} for l in rows]

    if kind == "exams":
        rows = (db.query(Exam).filter(Exam.patient_id.in_(ids),
                                      Exam.status == "待检查")
                .order_by(Exam.created_at.desc()).all())
        names = {p.id: p.name for p in db.query(Patient).filter(Patient.id.in_(ids)).all()}
        return [{**exam_dict(e), "patient": names.get(e.patient_id, "")} for e in rows]

    raise HTTPException(status_code=400, detail=f"未知的明细类型：{kind}")

# ---------------------------------------------------------------- 收入院申请
ADMISSION_STATUS = ("待入院", "已入院", "已取消")


def admission_dict(a: Admission) -> dict:
    return {
        "id": a.id, "patientId": a.patient_id, "patient": a.patient_name,
        "visitId": a.visit_id, "fromDept": a.from_dept, "toDept": a.to_dept,
        "ward": a.ward, "bed": a.bed, "reason": a.reason, "diagnosis": a.diagnosis,
        "urgent": bool(a.urgent), "status": a.status, "doctor": a.doctor,
        "createdAt": a.created_at, "cancelReason": a.cancel_reason,
        "canceledBy": a.canceled_by, "canceledAt": a.canceled_at,
    }


@router.get("/admissions")
def list_admissions(patient_id: str | None = None, limit: int = 100,
                    user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """收入院申请列表；带 patient_id 时只看该患者（受科室隔离约束）。"""
    q = db.query(Admission)
    if patient_id:
        accessible_patient(db, user, patient_id)
        q = q.filter(Admission.patient_id == patient_id)
    else:
        ids = [row[0] for row in scoped_patients(db, user).with_entities(Patient.id).all()]
        q = q.filter(Admission.patient_id.in_(ids)) if ids else q.filter(False)
    return [admission_dict(a) for a in
            q.order_by(Admission.id.desc()).limit(max(1, min(limit, 500))).all()]


@router.post("/admissions", status_code=201)
def create_admission(payload: AdmissionIn, request: Request,
                     user: User = Depends(require_level("主治医师")), db: Session = Depends(get_db)):
    """提交收入院申请。

    规范第三条第 2 款支持收入院诊疗活动、第 11 款要求传送收住院信息，
    故此处记录申请医生、时间、入院诊断与拟收入院科室，并写审计留痕。
    """
    patient = accessible_patient(db, user, payload.patient_id)
    if payload.to_dept.strip() in NON_CLINICAL_DEPTS:
        raise HTTPException(status_code=400,
                            detail=f"「{payload.to_dept.strip()}」不是收住院科室")

    # 关联本次门诊（若已提交病历），便于传送与追溯
    visit = (db.query(Visit)
             .filter(Visit.patient_id == patient.id, Visit.status == "已提交")
             .order_by(Visit.id.desc()).first())

    stamp = datetime.now()
    adm = Admission(
        id="AD" + new_suffix(), patient_id=patient.id, patient_name=patient.name,
        visit_id=visit.id if visit else "", from_dept=user.dept or patient.dept,
        to_dept=payload.to_dept.strip(), ward=payload.ward.strip(), bed=payload.bed.strip(),
        reason=payload.reason.strip(), diagnosis=payload.diagnosis.strip(),
        urgent=bool(payload.urgent), status="待入院", doctor=user.name,
        created_at=stamp.strftime("%Y-%m-%d %H:%M"),
    )
    db.add(adm)
    audit(db, user, "提交收入院申请", "admission", adm.id,
          f"{patient.name} · 拟入 {adm.to_dept}{('（' + adm.ward + '）') if adm.ward else ''}"
          f"{' · 急症' if adm.urgent else ''}；理由：{adm.reason[:60]}", request)
    db.commit()
    db.refresh(adm)
    return admission_dict(adm)


@router.post("/admissions/{aid}/cancel")
def cancel_admission(aid: str, payload: AdmissionCancelIn, request: Request,
                     user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """取消收入院申请（作废须留原因与操作人）。"""
    adm = db.get(Admission, aid)
    if not adm:
        raise HTTPException(status_code=404, detail="收入院申请不存在")
    accessible_patient(db, user, adm.patient_id)        # 跨科室 → 404
    if adm.status != "待入院":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许取消：{adm.status}")
    adm.status = "已取消"
    adm.cancel_reason = payload.reason or "未填写原因"
    adm.canceled_by = user.name
    adm.canceled_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    audit(db, user, "取消收入院申请", "admission", adm.id,
          f"{adm.patient_name} · {adm.cancel_reason}", request)
    db.commit()
    db.refresh(adm)
    return admission_dict(adm)


@router.post("/admissions/{aid}/admit")
def admit_patient(aid: str, request: Request,
                  user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """确认收入院（由医生标记已办理入院手续）。"""
    adm = db.get(Admission, aid)
    if not adm:
        raise HTTPException(status_code=404, detail="收入院申请不存在")
    accessible_patient(db, user, adm.patient_id)
    if adm.status != "待入院":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许办理入院：{adm.status}")
    adm.status = "已入院"
    audit(db, user, "办理收入院", "admission", adm.id,
          f"{adm.patient_name} · {adm.to_dept}{(' ' + adm.ward) if adm.ward else ''}"
          f"{(' ' + adm.bed) if adm.bed else ''}", request)
    db.commit()
    db.refresh(adm)
    return admission_dict(adm)

# ---------------------------------------------------------------- 手术申请
SURGERY_KINDS = ["一般手术", "择期手术", "急诊手术", "微创手术"]
ANES_KINDS = ["局麻", "全麻", "椎管内麻醉", "硬膜外麻醉", "表面麻醉"]


def surgery_dict(s: Surgery) -> dict:
    return {
        "id": s.id, "patientId": s.patient_id, "patient": s.patient_name,
        "visitId": s.visit_id, "dept": s.dept, "name": s.name, "kind": s.kind,
        "part": s.part, "preop": s.preop, "indication": s.indication, "plan": s.plan,
        "anes": s.anes, "elective": bool(s.elective), "status": s.status,
        "doctor": s.doctor, "createdAt": s.created_at,
        "cancelReason": s.cancel_reason, "canceledBy": s.canceled_by, "canceledAt": s.canceled_at,
    }


@router.get("/surgeries")
def list_surgeries(patient_id: str | None = None, limit: int = 100,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Surgery)
    if patient_id:
        accessible_patient(db, user, patient_id)
        q = q.filter(Surgery.patient_id == patient_id)
    else:
        ids = [row[0] for row in scoped_patients(db, user).with_entities(Patient.id).all()]
        q = q.filter(Surgery.patient_id.in_(ids)) if ids else q.filter(False)
    return [surgery_dict(s) for s in
            q.order_by(Surgery.id.desc()).limit(max(1, min(limit, 500))).all()]


@router.post("/surgeries", status_code=201)
def create_surgery(payload: SurgeryIn, request: Request,
                   user: User = Depends(require_level("主治医师")), db: Session = Depends(get_db)):
    """提交手术申请（规范第三条第 2 款支持手术诊疗活动、第 11 款传送手术信息）。"""
    patient = accessible_patient(db, user, payload.patient_id)
    visit = (db.query(Visit)
             .filter(Visit.patient_id == patient.id, Visit.status == "已提交")
             .order_by(Visit.id.desc()).first())

    stamp = datetime.now()
    sg = Surgery(
        id="SG" + new_suffix(), patient_id=patient.id, patient_name=patient.name,
        visit_id=visit.id if visit else "", dept=user.dept or patient.dept,
        name=payload.name.strip(), kind=payload.kind.strip(), part=payload.part.strip(),
        preop=payload.preop.strip(), indication=payload.indication.strip(),
        plan=payload.plan.strip(), anes=payload.anes.strip(),
        elective=bool(payload.elective), status="待排班", doctor=user.name,
        created_at=stamp.strftime("%Y-%m-%d %H:%M"),
    )
    db.add(sg)
    audit(db, user, "提交手术申请", "surgery", sg.id,
          f"{patient.name} · {sg.name}（{sg.part or '未填部位'}）"
          f"{' · 急诊' if not sg.elective else ''}；指征：{sg.indication[:50]}", request)
    db.commit()
    db.refresh(sg)
    return surgery_dict(sg)


@router.post("/surgeries/{sid}/cancel")
def cancel_surgery(sid: str, payload: SurgeryCancelIn, request: Request,
                   user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """取消手术申请（须留原因与操作人）。"""
    sg = db.get(Surgery, sid)
    if not sg:
        raise HTTPException(status_code=404, detail="手术申请不存在")
    accessible_patient(db, user, sg.patient_id)
    if sg.status != "待排班":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许取消：{sg.status}")
    sg.status = "已取消"
    sg.cancel_reason = payload.reason or "未填写原因"
    sg.canceled_by = user.name
    sg.canceled_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    audit(db, user, "取消手术申请", "surgery", sg.id, f"{sg.patient_name} · {sg.cancel_reason}", request)
    db.commit()
    db.refresh(sg)
    return surgery_dict(sg)


@router.post("/surgeries/{sid}/schedule")
def schedule_surgery(sid: str, request: Request,
                     user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """标记手术已排班（由医生确认已递交手术室）。"""
    sg = db.get(Surgery, sid)
    if not sg:
        raise HTTPException(status_code=404, detail="手术申请不存在")
    accessible_patient(db, user, sg.patient_id)
    if sg.status != "待排班":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许排班：{sg.status}")
    sg.status = "已安排"
    audit(db, user, "手术申请排班", "surgery", sg.id, f"{sg.patient_name} · {sg.name}", request)
    db.commit()
    db.refresh(sg)
    return surgery_dict(sg)

# ---------------------------------------------------------------- 转科申请
TRANSFER_STATUS = ("待接收", "已接收", "已取消")


def transfer_dict(t: Transfer) -> dict:
    return {
        "id": t.id, "patientId": t.patient_id, "patient": t.patient_name,
        "visitId": t.visit_id, "fromDept": t.from_dept, "toDept": t.to_dept,
        "reason": t.reason, "diagnosis": t.diagnosis, "note": t.note,
        "status": t.status, "doctor": t.doctor, "createdAt": t.created_at,
        "cancelReason": t.cancel_reason, "canceledBy": t.canceled_by, "canceledAt": t.canceled_at,
        "receivedBy": t.received_by, "receivedAt": t.received_at,
    }


@router.get("/transfers")
def list_transfers(patient_id: str | None = None, limit: int = 100,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """转科申请列表；带 patient_id 时只看该患者（受科室隔离约束）。"""
    q = db.query(Transfer)
    if patient_id:
        accessible_patient(db, user, patient_id)
        q = q.filter(Transfer.patient_id == patient_id)
    else:
        ids = [row[0] for row in scoped_patients(db, user).with_entities(Patient.id).all()]
        q = q.filter(Transfer.patient_id.in_(ids)) if ids else q.filter(False)
    return [transfer_dict(t) for t in
            q.order_by(Transfer.id.desc()).limit(max(1, min(limit, 500))).all()]


@router.post("/transfers", status_code=201)
def create_transfer(payload: TransferIn, request: Request,
                    user: User = Depends(require_level("主治医师")), db: Session = Depends(get_db)):
    """提交转科申请。

    规范第三条第 2 款支持跨科诊疗活动、第 11 款要求传送转科诊疗信息，
    故此处记录转出/转入科室、申请医生、时间与转科理由，并写审计留痕。
    转科属跨科流转的高阶操作，需主治医师及以上开立。
    """
    patient = accessible_patient(db, user, payload.patient_id)
    to_dept = payload.to_dept.strip()
    if to_dept in NON_CLINICAL_DEPTS:
        raise HTTPException(status_code=400,
                            detail=f"「{to_dept}」不是接诊科室，不能转入")
    if to_dept == (user.dept or patient.dept):
        raise HTTPException(status_code=400,
                            detail=f"患者已在 {to_dept} 就诊，无需转科")

    # 关联本次门诊（若已提交病历），便于传送与追溯
    visit = (db.query(Visit)
             .filter(Visit.patient_id == patient.id, Visit.status == "已提交")
             .order_by(Visit.id.desc()).first())

    stamp = datetime.now()
    tr = Transfer(
        id="TR" + new_suffix(), patient_id=patient.id, patient_name=patient.name,
        visit_id=visit.id if visit else "", from_dept=user.dept or patient.dept,
        to_dept=to_dept, reason=payload.reason.strip(), diagnosis=payload.diagnosis.strip(),
        note=payload.note.strip(), status="待接收", doctor=user.name,
        created_at=stamp.strftime("%Y-%m-%d %H:%M"),
    )
    db.add(tr)
    audit(db, user, "提交转科申请", "transfer", tr.id,
          f"{patient.name} · {tr.from_dept} → {tr.to_dept}；理由：{tr.reason[:60]}", request)
    db.commit()
    db.refresh(tr)
    return transfer_dict(tr)


@router.post("/transfers/{tid}/cancel")
def cancel_transfer(tid: str, payload: TransferCancelIn, request: Request,
                    user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """取消转科申请（须留原因与操作人）。"""
    tr = db.get(Transfer, tid)
    if not tr:
        raise HTTPException(status_code=404, detail="转科申请不存在")
    accessible_patient(db, user, tr.patient_id)
    if tr.status != "待接收":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许取消：{tr.status}")
    tr.status = "已取消"
    tr.cancel_reason = payload.reason or "未填写原因"
    tr.canceled_by = user.name
    tr.canceled_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    audit(db, user, "取消转科申请", "transfer", tr.id,
          f"{tr.patient_name} · {tr.cancel_reason}", request)
    db.commit()
    db.refresh(tr)
    return transfer_dict(tr)


@router.post("/transfers/{tid}/receive")
def receive_transfer(tid: str, request: Request,
                     user: User = Depends(require_roles("doctor")), db: Session = Depends(get_db)):
    """接收转科：由目标科室医生确认，并把患者转到本科室继续接诊。

    仅转入科室的医生能接收；接收后更新患者的科室归属，患者进入目标科室的
    待诊队列，原病历保留在历次就诊中。
    """
    tr = db.get(Transfer, tid)
    if not tr:
        raise HTTPException(status_code=404, detail="转科申请不存在")
    if tr.status != "待接收":
        raise HTTPException(status_code=409, detail=f"该申请状态不允许接收：{tr.status}")
    # 只有转入科室的医生才能接收（科室隔离）
    if user.dept != tr.to_dept:
        raise HTTPException(status_code=403, detail=f"仅转入科室【{tr.to_dept}】的医生可接收该转科申请")

    patient = db.get(Patient, tr.patient_id)
    if patient:
        patient.dept = tr.to_dept
        patient.doctor = user.name
        patient.status = "待诊"

    tr.status = "已接收"
    tr.received_by = user.name
    tr.received_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    audit(db, user, "接收转科", "transfer", tr.id,
          f"{tr.patient_name} · {tr.from_dept} → {tr.to_dept}，转入医生 {user.name}", request)
    db.commit()
    db.refresh(tr)
    return transfer_dict(tr)

# ---------------------------------------------------------------- 用药咨询
@router.get("/drugs/stock")
def drugs_stock(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """实时库存（只查库存，不返回整个字典）。

    选药弹窗与用药咨询都改用这个接口：字典是打开工作台时的快照，
    多人同时开方时快照会过期，导致看到的库存与实际不符。
    这里每次都实时查库，并带上服务端时间便于前端判断新鲜度。
    """
    rows = db.query(Drug.code, Drug.generic, Drug.trade, Drug.spec, Drug.form,
                    Drug.unit, Drug.price, Drug.ins, Drug.stock, Drug.allergen,
                    Drug.max_dose, Drug.dose_unit, Drug.usage, Drug.indication,
                    Drug.contra, Drug.batch, Drug.expiry).order_by(Drug.code).all()
    return {
        "serverTime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "drugs": [{
            "code": r[0],
            "name": r[1] + (f"（{r[2]}）" if r[2] else ""),
            "generic": r[1], "trade": r[2] or "", "spec": r[3], "form": r[4],
            "unit": r[5], "price": r[6], "ins": r[7], "stock": r[8],
            "allergen": r[9] or "", "maxDose": r[10], "doseUnit": r[11] or "",
            "usage": r[12] or "", "indication": r[13] or "", "contra": r[14] or "",
            "batch": r[15] or "", "expiry": r[16] or "",
            "expiryStatus": expiry_status(db.get(Drug, r[0])),
        } for r in rows],
    }


@router.get("/drugs/{code}/consult")
def drug_consult(code: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """药品咨询（规范第三条第 3 款：药品剂量、相互作用、配伍禁忌、适应症等）。

    数据取自药品字典本身：常规用法与剂量、费用、适应症、不良反应与禁忌症，
    并附与同类药的相互作用提示，供医生开方前查阅。
    """
    drug = db.get(Drug, code)
    if not drug:
        raise HTTPException(status_code=404, detail="药品不存在")

    allergies = [d for d in db.query(Drug).all() if d.allergen]
    interactions = []
    for rule in INTERACTIONS:
        if drug.generic in (rule["a"], rule["b"]):
            other = rule["b"] if rule["a"] == drug.generic else rule["a"]
            interactions.append({"with": other, "level": rule["level"], "note": rule["note"]})

    return {
        "code": drug.code, "name": drug.generic + (f"（{drug.trade}）" if drug.trade else ""),
        "spec": drug.spec, "form": drug.form, "unit": drug.unit,
        "price": drug.price, "ins": drug.ins,
        "maxDose": drug.max_dose, "doseUnit": drug.dose_unit,
        "usage": drug.usage, "indication": drug.indication, "contra": drug.contra,
        "allergen": drug.allergen, "stock": drug.stock,
        "batch": drug.batch, "expiry": drug.expiry, "expiryStatus": expiry_status(drug),
        "interactions": interactions,
        "classAlerts": [{"allergen": d.allergen, "name": d.generic}
                        for d in allergies if d.allergen == drug.allergen],
        "disclaimer": "用药咨询仅供参考，具体用药请遵临床诊疗规范与药品说明书，由执业医师决策。",
    }
