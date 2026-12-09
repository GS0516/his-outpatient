"""ORM 模型：门诊医生工作站（第三章）相关实体。"""
from datetime import datetime

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Index, Integer, JSON, String, Text, text
from sqlalchemy.orm import relationship

from .db import Base


def now():
    return datetime.now()


class User(Base):
    __tablename__ = "users"
    id = Column(String(32), primary_key=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    name = Column(String(64), nullable=False)
    role = Column(String(16), nullable=False)          # doctor / admin
    dept = Column(String(64), default="")
    title = Column(String(64), default="")
    level = Column(String(16), default="")                 # 权限等级；留空表示按职称推导
    phone = Column(String(20), default="")             # 绑定手机号，用于口令重置验证
    password_hash = Column(String(255), nullable=False)
    active = Column(Boolean, default=True)


class Patient(Base):
    __tablename__ = "patients"
    id = Column(String(32), primary_key=True)
    mrn = Column(String(32), index=True)
    card = Column(String(32), index=True)
    name = Column(String(64), nullable=False)
    sex = Column(String(8), default="")
    age = Column(Integer, default=0)
    phone = Column(String(32), default="")
    id_masked = Column(String(32), default="")          # 110101....1234（只存脱敏值）
    id_tail = Column(String(4), default="")
    ins = Column(String(32), default="自费")
    allergy = Column(String(64), default="")
    status = Column(String(16), default="待诊", index=True)
    dept = Column(String(64), default="")
    doctor = Column(String(64), default="")
    complaint = Column(Text, default="")
    present = Column(Text, default="")
    past = Column(Text, default="")
    exam = Column(Text, default="")
    temp = Column(Float, nullable=True)
    pulse = Column(Integer, nullable=True)
    bp = Column(String(32), default="")


class Drug(Base):
    __tablename__ = "drugs"
    code = Column(String(16), primary_key=True)
    generic = Column(String(64), nullable=False, index=True)
    trade = Column(String(64), default="")
    spec = Column(String(64), nullable=False)
    form = Column(String(32), default="")
    unit = Column(String(16), default="盒")
    price = Column(Float, nullable=False)
    cost = Column(Float, default=0)
    ins = Column(String(8), default="自费")             # 甲/乙/自费
    stock = Column(Integer, default=0)
    low = Column(Integer, default=0)
    batch = Column(String(32), default="")
    expiry = Column(String(16), default="")
    allergen = Column(String(32), default="")
    max_dose = Column(Float, default=0)
    dose_unit = Column(String(16), default="")
    usage = Column(String(128), default="")
    indication = Column(Text, default="")
    contra = Column(Text, default="")


class Treatment(Base):
    __tablename__ = "treatments"
    code = Column(String(16), primary_key=True)
    name = Column(String(64), nullable=False)
    unit = Column(String(16), default="次")
    price = Column(Float, nullable=False)
    ins = Column(String(8), default="甲")


class Material(Base):
    __tablename__ = "materials"
    code = Column(String(16), primary_key=True)
    name = Column(String(64), nullable=False)
    spec = Column(String(64), default="")
    unit = Column(String(16), default="个")
    price = Column(Float, nullable=False)
    ins = Column(String(8), default="甲")


class Visit(Base):
    __tablename__ = "visits"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), ForeignKey("patients.id"), index=True)
    patient_name = Column(String(64), default="")
    date = Column(String(16), index=True)
    time = Column(String(32))
    dept = Column(String(64), default="")
    doctor = Column(String(64), default="")
    complaint = Column(Text, default="")
    present = Column(Text, default="")
    past = Column(Text, default="")
    exam = Column(Text, default="")
    note = Column(Text, default="")
    diagnosis = Column(Text, default="")
    diags = Column(JSON, default=list)
    total = Column(Float, default=0)
    status = Column(String(16), default="已提交")


class Prescription(Base):
    __tablename__ = "prescriptions"
    id = Column(String(32), primary_key=True)
    visit_id = Column(String(32), ForeignKey("visits.id"), index=True)
    patient_id = Column(String(32), index=True)
    patient_name = Column(String(64), default="")
    doctor = Column(String(64), default="")
    diagnosis = Column(Text, default="")
    total = Column(Float, default=0)
    status = Column(String(16), default="待收费")       # 待收费 / 已作废
    void_reason = Column(Text, default="")
    void_by = Column(String(64), default="")
    void_at = Column(String(32), default="")
    created_at = Column(String(32), default="")
    items = relationship("RxItem", backref="prescription", cascade="all, delete-orphan", lazy="selectin")

    # 同一患者同时只能存在一张「待收费」处方。
    # 用部分唯一索引（partial index）由数据库强制：并发提交时第二个事务
    # 会因唯一约束失败而被拒绝，杜绝出现两张并存的有效处方。
    __table_args__ = (
        Index("uq_prescriptions_pending_per_patient", "patient_id",
              unique=True, sqlite_where=text("status = '待收费'")),
    )


class RxItem(Base):
    __tablename__ = "rx_items"
    id = Column(Integer, primary_key=True, autoincrement=True)
    prescription_id = Column(String(32), ForeignKey("prescriptions.id"), index=True)
    code = Column(String(16))
    name = Column(String(64))
    spec = Column(String(64), default="")
    qty = Column(Integer, default=1)
    price = Column(Float, default=0)
    amount = Column(Float, default=0)
    usage = Column(String(128), default="")


class LabOrder(Base):
    __tablename__ = "lab_orders"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), index=True)
    visit_id = Column(String(32), index=True)
    items = Column(JSON, default=list)
    specimen = Column(String(16), default="全血")
    status = Column(String(16), default="待采样")
    results = Column(JSON, default=list)
    created_at = Column(String(32), default="")


class Exam(Base):
    __tablename__ = "exams"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), index=True)
    visit_id = Column(String(32), index=True)
    item = Column(String(64))
    part = Column(String(64))
    status = Column(String(16), default="待检查")
    report = Column(Text, default="")
    conclusion = Column(Text, default="")
    created_at = Column(String(32), default="")


class Surgery(Base):
    """手术申请（规范第三条第 2 款：支持……手术等诊疗活动；第 11 款：传送手术信息）。"""
    __tablename__ = "surgeries"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), ForeignKey("patients.id"), index=True)
    patient_name = Column(String(64), default="")
    visit_id = Column(String(32), ForeignKey("visits.id"), index=True)
    dept = Column(String(64), default="")              # 申请科室
    name = Column(String(64), default="")             # 拟施手术名称
    kind = Column(String(32), default="")             # 手术类别：一般/择期/急诊/微创
    part = Column(String(64), default="")             # 手术部位
    preop = Column(Text, default="")                  # 术前诊断
    indication = Column(Text, default="")              # 手术指征
    plan = Column(Text, default="")                   # 拟施手术方式
    anes = Column(String(32), default="")             # 拟麻醉方式
    elective = Column(Boolean, default=True)          # 是否择期
    status = Column(String(16), default="待排班")      # 待排班 / 已安排 / 已取消
    doctor = Column(String(64), default="")           # 申请医生
    created_at = Column(String(32), default="")
    cancel_reason = Column(Text, default="")
    canceled_by = Column(String(64), default="")
    canceled_at = Column(String(32), default="")


class Admission(Base):
    """收入院申请（规范第三条第 2 款：支持……收入院等诊疗活动；
    第 11 款：传送……收住院等诊疗信息）。"""
    __tablename__ = "admissions"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), ForeignKey("patients.id"), index=True)
    patient_name = Column(String(64), default="")
    visit_id = Column(String(32), ForeignKey("visits.id"), index=True)
    from_dept = Column(String(64), default="")            # 申请科室
    to_dept = Column(String(64), default="")              # 拟收入院科室
    ward = Column(String(64), default="")                 # 拟收入院病区
    bed = Column(String(32), default="")                  # 床号
    reason = Column(Text, default="")                     # 收入院理由（病情摘要）
    diagnosis = Column(Text, default="")                  # 入院诊断
    urgent = Column(Boolean, default=False)              # 是否有急症
    status = Column(String(16), default="待入院")          # 待入院 / 已入院 / 已取消
    doctor = Column(String(64), default="")               # 申请医生
    created_at = Column(String(32), default="")
    cancel_reason = Column(Text, default="")
    canceled_by = Column(String(64), default="")
    canceled_at = Column(String(32), default="")


class Transfer(Base):
    """转科申请（规范第三条第 2 款支持跨科诊疗活动、第 11 款传送转科诊疗信息）。

    由接诊医生发起：把患者从当前科室转到另一临床科室继续诊疗，
    记录转出/转入科室、转科理由与病情摘要，目标科室医生接诊确认后完成流转。
    """
    __tablename__ = "transfers"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), ForeignKey("patients.id"), index=True)
    patient_name = Column(String(64), default="")
    visit_id = Column(String(32), ForeignKey("visits.id"), index=True)
    from_dept = Column(String(64), default="")              # 转出科室
    to_dept = Column(String(64), default="")                # 转入科室
    reason = Column(Text, default="")                       # 转科理由（病情摘要）
    diagnosis = Column(Text, default="")                    # 当前诊断
    note = Column(Text, default="")                         # 补充说明
    status = Column(String(16), default="待接收")            # 待接收 / 已接收 / 已取消
    doctor = Column(String(64), default="")                 # 申请医生
    created_at = Column(String(32), default="")
    cancel_reason = Column(Text, default="")
    canceled_by = Column(String(64), default="")
    canceled_at = Column(String(32), default="")
    received_by = Column(String(64), default="")            # 接收医生
    received_at = Column(String(32), default="")


class Department(Base):
    """科室（核心实体 6：名称、位置、简介）。"""
    __tablename__ = "departments"
    id = Column(String(32), primary_key=True)
    name = Column(String(64), nullable=False, unique=True, index=True)
    location = Column(String(128), default="")             # 位置（楼栋/楼层）
    intro = Column(Text, default="")                       # 简介
    active = Column(Boolean, default=True)                 # 是否启用


class Schedule(Base):
    """排班号源（核心实体 7）：某医生某天的号源总量、剩余量、时段——即挂号的「库存」。

    剩余量随挂号扣减；号源总量与剩余量之差即已挂号数。
    """
    __tablename__ = "schedules"
    id = Column(String(32), primary_key=True)
    doctor_id = Column(String(32), ForeignKey("users.id"), index=True)
    doctor = Column(String(64), default="")                # 医生姓名（冗余，便于展示）
    dept = Column(String(64), default="", index=True)      # 所属科室
    date = Column(String(16), index=True)                  # 排班日期 YYYY-MM-DD
    period = Column(String(16), default="上午")             # 时段：上午/下午/夜间
    total = Column(Integer, default=0)                     # 号源总量
    remaining = Column(Integer, default=0)                 # 剩余号源（挂号的库存）
    fee = Column(Float, default=0)                         # 挂号费
    status = Column(String(16), default="可挂号")           # 可挂号 / 已停诊
    created_at = Column(String(32), default="")


class RegOrder(Base):
    """挂号单（核心实体 3）：患者、医生、时间、状态、号源关联。"""
    __tablename__ = "reg_orders"
    id = Column(String(32), primary_key=True)
    patient_id = Column(String(32), ForeignKey("patients.id"), index=True)
    patient_name = Column(String(64), default="")
    schedule_id = Column(String(32), ForeignKey("schedules.id"), index=True)
    dept = Column(String(64), default="")
    doctor = Column(String(64), default="")
    date = Column(String(16), index=True)                  # 就诊日期
    period = Column(String(16), default="上午")
    seq = Column(Integer, default=0)                       # 当日序号
    fee = Column(Float, default=0)                         # 挂号费
    pay_status = Column(String(16), default="未收费")        # 未收费 / 已收费 / 已退费
    status = Column(String(16), default="待诊")             # 待诊 / 已就诊 / 已退号
    created_at = Column(String(32), default="")


class Charge(Base):
    """收费单（核心实体 10）：处方关联、总金额、支付方式、收费员、时间。"""
    __tablename__ = "charges"
    id = Column(String(32), primary_key=True)
    prescription_id = Column(String(32), ForeignKey("prescriptions.id"), index=True)
    patient_id = Column(String(32), index=True)
    patient_name = Column(String(64), default="")
    total = Column(Float, default=0)                       # 总金额（两位小数）
    pay_method = Column(String(32), default="")            # 现金 / 微信 / 支付宝 / 医保卡 / 银行卡
    cashier = Column(String(64), default="")               # 收费员
    cashier_id = Column(String(32), default="")
    status = Column(String(16), default="已收费")           # 已收费 / 已退费
    created_at = Column(String(32), default="")


class Template(Base):
    __tablename__ = "templates"
    id = Column(String(32), primary_key=True)
    name = Column(String(64), nullable=False)
    owner = Column(String(64), default="")
    dept = Column(String(64), default="")
    items = Column(JSON, default=list)
    note = Column(Text, default="")
    created_at = Column(String(32), default="")


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(32), default="")
    username = Column(String(64), default="", index=True)
    name = Column(String(64), default="")
    role = Column(String(16), default="", index=True)
    action = Column(String(64), default="", index=True)
    object_type = Column(String(32), default="")
    object_id = Column(String(64), default="")
    detail = Column(Text, default="")
    ip = Column(String(64), default="")
    created_at = Column(DateTime, default=now, index=True)
