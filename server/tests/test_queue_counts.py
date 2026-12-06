"""候诊队列页签计数：两个数字都必须来自全量统计，不能从当前页签的数据里数。

背景：队列只加载当前页签的患者（api.patients(status)），
若页签计数从这份数据里过滤，切到「已完成」时「待诊」就会显示 0。
计数应取 /api/dashboard 的 waiting / done（与服务端口径一致）。
"""
import re
from pathlib import Path

WORKSTATION = Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx"


def _src() -> str:
    return WORKSTATION.read_text(encoding="utf-8")


def test_tab_counts_come_from_dashboard():
    src = _src()
    assert "const waitingCount = kpi?.waiting" in src, "待诊计数未取 dashboard"
    assert "const doneCount = kpi?.done" in src, "已完成计数未取 dashboard"


def test_no_counting_from_current_page_only():
    """页签里的数字不能直接过滤当前页签的 patients 数组。

    允许 `kpi?.waiting ?? patients.filter(...)` 这种兜底写法，
    但页签渲染处不能直接用 patients.filter 的结果。
    """
    src = _src()
    tab_line = [ln for ln in src.splitlines()
                if 'className="cnt"' in ln and "waitingCount" in ln]
    assert tab_line, "找不到候诊队列页签的计数渲染"
    for ln in tab_line:
        assert "patients.filter" not in ln, f"页签计数仍从当前页签数据里数：{ln.strip()}"
        assert "waitingCount" in ln and "doneCount" in ln, f"页签计数未使用全局计数：{ln.strip()}"


def test_both_tabs_show_counts():
    """两个页签都要显示自己的计数（原来「已完成」页签的角标是空的）。"""
    src = _src()
    assert "{queueTab === '待诊' ? waitingCount : doneCount}" in src
    assert "queueTab === '待诊' ? waitingCount : ''" not in src, "已完成页签角标仍为空"


def test_dashboard_and_queue_share_scope():
    """服务端两处必须用同一个 scoped_patients，否则数字对不上。"""
    clinic = (Path(__file__).resolve().parents[1] / "app" / "routers" / "clinic.py").read_text(encoding="utf-8")

    dashboard = re.search(r"def dashboard\(.*?(?=\n@router|\Z)", clinic, re.S)
    assert dashboard, "找不到 dashboard 路由"
    assert "scoped_patients(db, user)" in dashboard.group(0), "dashboard 未复用 scoped_patients 口径"

    patients = re.search(r"def patients\(.*?(?=\n@router|\Z)", clinic, re.S)
    assert patients and "scoped_patients(db, user)" in patients.group(0), \
        "队列未复用 scoped_patients 口径"


def test_dashboard_counts_match_queue_lengths(client, doctor):
    """接口真实数据：dashboard 的 waiting/done 与各自队列长度一致。"""
    H = {"Authorization": f"Bearer {client.post('/api/auth/login', json={'username': 'doctor', 'password': 'Doctor@123'}).json()['token']}"}
    dash = client.get("/api/dashboard", headers=H).json()
    waiting = client.get("/api/patients", params={"status": "待诊"}, headers=H).json()
    done = client.get("/api/patients", params={"status": "已完成"}, headers=H).json()
    assert dash["waiting"] == len(waiting)
    assert dash["done"] == len(done)
