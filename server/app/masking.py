"""身份证号脱敏（展示层统一入口）。

规范
----
身份证共 18 位，展示时只保留「前 6 位 + 4 位点 + 后 4 位」：

    11010119900307**** → 110101....1234

中间 8 位（出生年月日与顺序码）用 4 个点遮蔽，点位数与被遮蔽位数一致，
视觉上不暗示原长度。数据库只存脱敏值与后四位，不存完整证件号。
"""
import re

ID_MASK_DOTS = "...."
ID_PREFIX_LEN = 6
ID_TAIL_LEN = 4

# 演示数据的身份证地区码前缀（后四位各不相同）
ID_PREFIX = "110101"

# 仅清理空白与「已遮蔽的星号」，末位校验码 X 必须保留
_ID_CLEAN = re.compile(r"\s+|\*+")


def mask_id(full_id: str) -> str:
    """把完整身份证号转成脱敏展示串：110101....1234。

    输入不合法或长度不足时，返回保守的遮蔽结果，不泄露原文。
    """
    if not full_id:
        return ""
    cleaned = _ID_CLEAN.sub("", str(full_id))
    if len(cleaned) < ID_PREFIX_LEN + ID_TAIL_LEN:
        # 长度不足：整体遮蔽，只保留末四位
        tail = cleaned[-ID_TAIL_LEN:] if len(cleaned) >= ID_TAIL_LEN else ""
        return (ID_MASK_DOTS * 3) + tail
    prefix = cleaned[:ID_PREFIX_LEN]
    tail = cleaned[-ID_TAIL_LEN:]
    return f"{prefix}{ID_MASK_DOTS}{tail}"


def id_tail(full_id: str) -> str:
    """取身份证后四位（用于同患者匹配与展示）。"""
    cleaned = _ID_CLEAN.sub("", str(full_id or ""))
    return cleaned[-ID_TAIL_LEN:] if len(cleaned) >= ID_TAIL_LEN else ""


def is_masked(value: str) -> bool:
    """判断是否已是脱敏串（含点号或星号遮蔽）。"""
    return bool(value) and bool(re.search(r"[.*xX]{2,}", str(value)))
