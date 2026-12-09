"""请求模型（camelCase 与前端一致）。

所有进入业务层的数值都在这里收敛边界：数量、天数、文本长度、口令长度。
越界一律 422，不进入划价与落库逻辑。
"""
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="ignore")


class LoginIn(ApiModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    captcha_id: str = Field(default="", max_length=64)
    captcha_code: str = Field(default="", max_length=8)


class ItemIn(ApiModel):
    kind: str = Field(default="drug", max_length=16)     # drug / treat / material
    code: str = Field(min_length=1, max_length=16)
    qty: int = Field(default=1, ge=1, le=999)            # 上限 999，防金额溢出
    usage: str | None = Field(default=None, max_length=128)
    freq: str | None = Field(default=None, max_length=8)
    dose_per: float | None = Field(default=None, ge=0, le=100000)
    days: int = Field(default=3, ge=1, le=90)


class ExamIn(ApiModel):
    item: str = Field(min_length=1, max_length=64)
    part: str = Field(default="—", max_length=64)


class VisitIn(ApiModel):
    patient_id: str = Field(min_length=1, max_length=32)
    complaint: str = Field(default="", max_length=2000)
    present: str = Field(default="", max_length=4000)
    past: str = Field(default="", max_length=4000)
    exam: str = Field(default="", max_length=4000)
    note: str = Field(default="", max_length=2000)
    diagnoses: list[str] = Field(default_factory=list, max_length=20)
    items: list[ItemIn] = Field(default_factory=list, max_length=50)
    treatments: list[ItemIn] = Field(default_factory=list, max_length=50)
    materials: list[ItemIn] = Field(default_factory=list, max_length=50)
    labs: list[str] = Field(default_factory=list, max_length=30)
    exams: list[ExamIn] = Field(default_factory=list, max_length=30)


class VoidIn(ApiModel):
    reason: str = Field(default="", max_length=200)


class TemplateIn(ApiModel):
    name: str = Field(min_length=1, max_length=64)
    items: list[ItemIn] = Field(default_factory=list, max_length=50)
    note: str = Field(default="", max_length=200)


class TriageIn(ApiModel):
    symptoms: str = Field(default="", max_length=1000)


class AssistantIn(ApiModel):
    patient_id: str | None = Field(default=None, max_length=32)
    question: str = Field(default="", max_length=500)


class UserIn(ApiModel):
    """管理员建号：口令留空则自动生成并一次性返回。"""
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9_.-]+$")
    name: str = Field(min_length=1, max_length=32)
    role: str = Field(default="doctor", pattern=r"^(doctor|admin)$")
    dept: str = Field(default="内科", max_length=32)
    title: str = Field(default="", max_length=32)
    phone: str = Field(default="", max_length=20)
    password: str = Field(default="", max_length=128)


class UserPatchIn(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=32)
    role: str | None = Field(default=None, pattern=r"^(doctor|admin)$")
    dept: str | None = Field(default=None, max_length=32)
    title: str | None = Field(default=None, max_length=32)
    phone: str | None = Field(default=None, max_length=20)
    active: bool | None = None


class PasswordResetIn(ApiModel):
    """管理员重置口令：直接给新口令（留空则生成）。"""
    password: str = Field(default="", max_length=128)


class ResetCodeIn(ApiModel):
    username: str = Field(min_length=1, max_length=64)


class SelfResetIn(ApiModel):
    """登录页自助重置：只认绑定手机收到的验证码。"""
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)
    sms_code: str = Field(min_length=1, max_length=8)


class AdmissionIn(ApiModel):
    """收入院申请（规范第三条第 2、11 款）。"""
    patient_id: str = Field(min_length=1, max_length=32)
    to_dept: str = Field(min_length=1, max_length=64)     # 拟收入院科室
    ward: str = Field(default="", max_length=64)
    bed: str = Field(default="", max_length=32)
    reason: str = Field(min_length=1, max_length=2000)     # 收入院理由（必填）
    diagnosis: str = Field(default="", max_length=500)      # 入院诊断
    urgent: bool = False


class AdmissionCancelIn(ApiModel):
    reason: str = Field(default="", max_length=500)


class SurgeryIn(ApiModel):
    """手术申请（规范第三条第 2、11 款）。"""
    patient_id: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=64)        # 拟施手术名称
    kind: str = Field(default="一般手术", max_length=32)  # 手术类别
    part: str = Field(default="", max_length=64)           # 手术部位
    preop: str = Field(default="", max_length=500)         # 术前诊断
    indication: str = Field(min_length=1, max_length=1000) # 手术指征（必填）
    plan: str = Field(default="", max_length=1000)         # 拟施手术方式
    anes: str = Field(default="", max_length=32)          # 拟麻醉方式
    elective: bool = True                                 # 是否择期


class SurgeryCancelIn(ApiModel):
    reason: str = Field(default="", max_length=500)


class TransferIn(ApiModel):
    """转科申请（规范第三条第 2、11 款）。"""
    patient_id: str = Field(min_length=1, max_length=32)
    to_dept: str = Field(min_length=1, max_length=64)      # 转入科室
    reason: str = Field(min_length=1, max_length=2000)     # 转科理由（必填）
    diagnosis: str = Field(default="", max_length=500)     # 当前诊断
    note: str = Field(default="", max_length=1000)         # 补充说明


class TransferCancelIn(ApiModel):
    reason: str = Field(default="", max_length=500)


class DrugConsultIn(ApiModel):
    """用药咨询（规范第三条第 3 款：药品剂量、相互作用、配伍禁忌、适应症等）。"""
    code: str = Field(min_length=1, max_length=16)


# ---------------------------------------------------------------- 挂号 / 号源 / 收费
class DepartmentIn(ApiModel):
    name: str = Field(min_length=1, max_length=64)
    location: str = Field(default="", max_length=128)
    intro: str = Field(default="", max_length=2000)


class ScheduleIn(ApiModel):
    doctor_id: str = Field(min_length=1, max_length=32)
    date: str = Field(min_length=1, max_length=16)          # YYYY-MM-DD
    period: str = Field(default="上午", max_length=16)
    total: int = Field(default=20, ge=1, le=500)            # 号源总量
    fee: float = Field(default=0, ge=0, le=100000)          # 挂号费
    status: str = Field(default="可挂号", max_length=16)


class RegOrderIn(ApiModel):
    schedule_id: str = Field(min_length=1, max_length=32)
    patient_id: str = Field(min_length=1, max_length=32)


class ChargeIn(ApiModel):
    prescription_id: str = Field(min_length=1, max_length=32)
    pay_method: str = Field(min_length=1, max_length=32)


class RefundIn(ApiModel):
    reason: str = Field(default="", max_length=200)
