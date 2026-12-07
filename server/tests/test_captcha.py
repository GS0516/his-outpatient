"""图形验证码模块单元测试（直接测 captcha.py，不依赖生产开关）。"""
from app import captcha


def test_issue_returns_svg_data_uri():
    captcha.clear_all()
    cid, svg = captcha.issue()
    assert cid, "应返回 captchaId"
    assert svg.startswith("data:image/svg+xml;base64,"), "应返回 base64 SVG data URI"


def test_verify_correct_and_case_insensitive():
    captcha.clear_all()
    cid, _ = captcha.issue()
    # 从 store 里取答案验证（大小写不敏感）
    with captcha._lock:
        answer = captcha._store[cid][0]
    assert captcha.verify(cid, answer.lower()) is True


def test_verify_wrong_code():
    captcha.clear_all()
    cid, _ = captcha.issue()
    with captcha._lock:
        answer = captcha._store[cid][0]
    # 构造一个必然不同的错误码
    wrong = "0000" if answer != "0000" else "9999"
    assert captcha.verify(cid, wrong) is False


def test_verify_is_one_time_use():
    captcha.clear_all()
    cid, _ = captcha.issue()
    with captcha._lock:
        answer = captcha._store[cid][0]
    assert captcha.verify(cid, answer) is True
    # 第二次应失败（已销毁）
    assert captcha.verify(cid, answer) is False


def test_verify_unknown_id():
    captcha.clear_all()
    assert captcha.verify("nonexistent", "ABCD") is False
