"""历次就诊页签必须一次点击就出数据，不能停在「加载中」。

回归背景
--------
原实现里，页签点击时调用父组件的 loadHistory()：
    onClick={() => { setTab(k); if (k === 'history') loadHistory() }}
而 loadHistory 用的是闭包里的 sel —— 点击瞬间的 sel 可能还是上一次选中的
患者或 null；请求失败又被 .catch(() => {}) 静默吞掉。
HistoryTab 在 history 为 null 时直接 return「加载中」且不重试，
于是表现为「一直加载中，必须再点一次历次就诊才能看到」。

修复：HistoryTab 自己按 patient.id 拉取历史，不依赖父组件的时序。
"""
import pytest


def test_history_tab_self_loads():
    """前端源码断言：历史由组件自己按 patient.id 加载。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")

    comp = src.split("function HistoryTab(")[1].split("\nfunction ")[0]
    assert "api.history(patient.id)" in comp, "HistoryTab 未自行加载历史"
    assert "[patient?.id]" in comp, "加载未以患者 id 为依赖"
    # 不能再依赖父组件的 loadHistory（竞态来源）
    assert "loadHistory" not in src, "仍存在有竞态的 loadHistory 调用"
    # 失败要能看到原因，而不是永远「加载中」
    assert "加载失败" in comp, "加载失败未给出提示"
    assert "err" in comp


def test_history_api_returns_data(client, doctor):
    """接口本身正常：历史含 visits 与 prescriptions。"""
    rows = client.get("/api/patients", headers=doctor).json()
    assert rows
    p = rows[0]
    r = client.get(f"/api/patients/{p['id']}/history", headers=doctor)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "visits" in body and "prescriptions" in body
    assert isinstance(body["visits"], list)


def test_history_load_error_is_visible():
    """跨科室患者取历史会 404，前端要显示失败原因而非无限加载。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    comp = src.split("function HistoryTab(")[1].split("\nfunction ")[0]
    assert ".catch(" in comp, "加载未做错误处理"
    assert "setErr" in comp, "错误未记录到状态"
