"""挂号 / 排班号源 / 收费单 API（核心实体：科室、排班号源、挂号单、收费单）。

职责划分：
- 科室目录、排班号源：admin 维护（写），医生可读；
- 挂号：医生或患者侧发起，扣减号源「库存」，同一号源并发挂号由数据库行级约束保护；
- 收费单：对「待收费」处方生成收费单，并记录收费员、支付方式、时间。
"""
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Charge, Department, Patient, Prescription, RegOrder, Schedule, User
from ..schemas import ChargeIn, DepartmentIn, RegOrderIn, RefundIn, ScheduleIn
from ..security import audit, get_current_user, require_roles

router = APIRouter(prefix="/api", tags=["registration"])


def new_id(prefix: str) -> str:
    return f"{prefix}{datetime.now().strftime('%Y%m%d%H%M%S%f')[:-3]}{uuid4().hex[:4]}"


# ---------------------------------------------------------------- 科室目录
def dept_dict(d: Department) -> dict:
    return {"id": d.id, "name": d.name, "location": d.location or "",
            "intro": d.intro or "", "active": bool(d.active)}


@router.get("/departments")
def list_departments(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [dept_dict(d) for d in db.query(Department).order_by(Department.id).all()]


@router.post("/departments", status_code=201)
def create_department(payload: DepartmentIn, request: Request,
                      user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    name = payload.name.strip()
    if db.query(Department).filter(Department.name == name).first():
        raise HTTPException(status_code=409, detail=f"科室已存在：{name}")
    dept = Department(id=new_id("D"), name=name, location=payload.location.strip(),
                      intro=payload.intro.strip(), active=True)
    db.add(dept)
    audit(db, user, "创建科室", "department", dept.id, name, request)
    db.commit()
    db.refresh(dept)
    return dept_dict(dept)


# ---------------------------------------------------------------- 排班号源
def sched_dict(s: Schedule) -> dict:
    return {"id": s.id, "doctorId": s.doctor_id, "doctor": s.doctor, "dept": s.dept,
            "date": s.date, "period": s.period, "total": s.total, "remaining": s.remaining,
            "fee": s.fee, "status": s.status, "createdAt": s.created_at}


@router.get("/schedules")
def list_schedules(date: str | None = None, dept: str | None = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Schedule)
    if date:
        q = q.filter(Schedule.date == date)
    if dept:
        q = q.filter(Schedule.dept == dept)
    return [sched_dict(s) for s in q.order_by(Schedule.date, Schedule.period).all()]


@router.post("/schedules", status_code=201)
def create_schedule(payload: ScheduleIn, request: Request,
                    user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    doctor = db.get(User, payload.doctor_id)
    if not doctor or doctor.role != "doctor":
        raise HTTPException(status_code=404, detail="医生不存在或非医生账号")
    try:
        datetime.strptime(payload.date, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="日期格式应为 YYYY-MM-DD")
    sched = Schedule(
        id=new_id("S"), doctor_id=doctor.id, doctor=doctor.name, dept=doctor.dept,
        date=payload.date, period=payload.period, total=payload.total,
        remaining=payload.total, fee=payload.fee, status=payload.status,
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    db.add(sched)
    audit(db, user, "新增排班号源", "schedule", sched.id,
          f"{doctor.name} · {payload.date} {payload.period} · {payload.total} 号", request)
    db.commit()
    db.refresh(sched)
    return sched_dict(sched)


# ---------------------------------------------------------------- 挂号单
def reg_dict(r: RegOrder) -> dict:
    return {"id": r.id, "patientId": r.patient_id, "patient": r.patient_name,
            "scheduleId": r.schedule_id, "dept": r.dept, "doctor": r.doctor,
            "date": r.date, "period": r.period, "seq": r.seq, "fee": r.fee,
            "payStatus": r.pay_status, "status": r.status, "createdAt": r.created_at}


@router.get("/registrations")
def list_registrations(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [reg_dict(r) for r in db.query(RegOrder).order_by(RegOrder.created_at.desc()).all()]


@router.post("/registrations", status_code=201)
def create_registration(payload: RegOrderIn, request: Request,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """挂号：扣减号源「库存」（remaining），并生成挂号单。

    号源扣减用原子 UPDATE ... WHERE remaining > 0 保证并发安全：
    同一号源被抢完时，后到的请求因更新行数为 0 而被拒绝，不会超发。
    """
    sched = db.get(Schedule, payload.schedule_id)
    if not sched:
        raise HTTPException(status_code=404, detail="号源不存在")
    if sched.status != "可挂号":
        raise HTTPException(status_code=409, detail="该号源已停诊，无法挂号")

    patient = db.get(Patient, payload.patient_id)
    if not patient:
        raise HTTPException(status_code=404, detail="患者不存在")

    # 原子扣减：WHERE remaining > 0 挡住并发超发
    updated = db.query(Schedule).filter(
        Schedule.id == sched.id, Schedule.remaining > 0
    ).update({Schedule.remaining: Schedule.remaining - 1}, synchronize_session=False)
    if updated == 0:
        raise HTTPException(status_code=409, detail="该号源已约满")

    # 当日序号 = 已发号数 + 1（= 总量 - 当前剩余）
    seq = sched.total - (sched.remaining - 1)
    order = RegOrder(
        id=new_id("R"), patient_id=patient.id, patient_name=patient.name,
        schedule_id=sched.id, dept=sched.dept, doctor=sched.doctor,
        date=sched.date, period=sched.period, seq=seq, fee=sched.fee,
        pay_status="未收费", status="待诊",
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    db.add(order)
    audit(db, user, "挂号", "reg_order", order.id,
          f"{patient.name} · {sched.doctor} · {sched.date} {sched.period} 第{seq}号", request)
    db.commit()
    db.refresh(order)
    return reg_dict(order)


@router.post("/registrations/{rid}/refund", status_code=200)
def refund_registration(rid: str, payload: RefundIn, request: Request,
                        user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """退号：退回号源库存，挂号单置「已退号」。仅限未就诊的挂号单。"""
    order = db.get(RegOrder, rid)
    if not order:
        raise HTTPException(status_code=404, detail="挂号单不存在")
    if order.status == "已退号":
        raise HTTPException(status_code=409, detail="该挂号单已退号")
    if order.status == "已就诊":
        raise HTTPException(status_code=409, detail="已就诊的挂号单不能退号")
    order.status = "已退号"
    order.pay_status = "已退费"
    # 退回一个号源
    sched = db.get(Schedule, order.schedule_id)
    if sched:
        sched.remaining += 1
    audit(db, user, "退号", "reg_order", order.id,
          f"{order.patient_name} · {payload.reason or '无理由'}", request)
    db.commit()
    db.refresh(order)
    return reg_dict(order)


# ---------------------------------------------------------------- 收费单
def charge_dict(c: Charge) -> dict:
    return {"id": c.id, "prescriptionId": c.prescription_id, "patientId": c.patient_id,
            "patient": c.patient_name, "total": c.total, "payMethod": c.pay_method,
            "cashier": c.cashier, "status": c.status, "createdAt": c.created_at}


@router.get("/charges")
def list_charges(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return [charge_dict(c) for c in db.query(Charge).order_by(Charge.created_at.desc()).all()]


@router.post("/charges", status_code=201)
def create_charge(payload: ChargeIn, request: Request,
                  user: User = Depends(require_roles("doctor", "admin")), db: Session = Depends(get_db)):
    """收费：对「待收费」处方生成收费单，收费后处方锁定为已收费状态。

    金额由处方 total 决定（服务端已按字典价核算），不信任前端金额。
    """
    rx = db.get(Prescription, payload.prescription_id)
    if not rx:
        raise HTTPException(status_code=404, detail="处方不存在")
    if rx.status != "待收费":
        raise HTTPException(status_code=409, detail=f"处方当前状态为「{rx.status}」，无法收费")
    charge = Charge(
        id=new_id("C"), prescription_id=rx.id, patient_id=rx.patient_id,
        patient_name=rx.patient_name, total=rx.total, pay_method=payload.pay_method,
        cashier=user.name, cashier_id=user.id, status="已收费",
        created_at=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    )
    db.add(charge)
    rx.status = "已收费"
    audit(db, user, "处方收费", "charge", charge.id,
          f"{rx.patient_name} · {payload.pay_method} · ¥{rx.total:.2f}", request)
    db.commit()
    db.refresh(charge)
    return charge_dict(charge)


@router.post("/charges/{cid}/refund", status_code=200)
def refund_charge(cid: str, payload: RefundIn, request: Request,
                  user: User = Depends(require_roles("admin")), db: Session = Depends(get_db)):
    """退费（仅 admin）：收费单置「已退费」，关联处方回到「待收费」。"""
    charge = db.get(Charge, cid)
    if not charge:
        raise HTTPException(status_code=404, detail="收费单不存在")
    if charge.status == "已退费":
        raise HTTPException(status_code=409, detail="该收费单已退费")
    charge.status = "已退费"
    rx = db.get(Prescription, charge.prescription_id)
    if rx and rx.status == "已收费":
        rx.status = "待收费"
    audit(db, user, "处方退费", "charge", charge.id,
          f"{charge.patient_name} · {payload.reason or '无理由'}", request)
    db.commit()
    db.refresh(charge)
    return charge_dict(charge)
