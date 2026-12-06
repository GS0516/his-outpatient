"""AI 助手合并为一个弹窗，双模式：问病历 / 智能导引。

背景
----
原先侧栏有「智能分诊助手」与「AI 病历助手」两个并列入口，同一个模型、
同一套防护，只是一个问法不同，界面上显得重复。
合并为一个「AI 助手」，内部用模式切换；后端两个接口保留
（/api/triage 有白名单收敛价值，/api/assistant 带患者上下文）。
"""
import pytest


def test_single_ai_entry_in_sidebar():
    """侧栏只保留一个 AI 入口。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    navs = [ln for ln in src.splitlines() if 'className="nav-item"' in ln and 'AI' in ln]
    assert len(navs) == 1, f"侧栏 AI 入口应只有 1 个，实际 {len(navs)}"
    assert "AI 助手" in navs[0], "入口名称应为「AI 助手」"


def test_old_triage_modal_removed():
    """旧的独立分诊弹窗组件与入口已删除。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    assert "function TriageModal" not in src, "旧的 TriageModal 仍在"
    assert "type: 'triage'" not in src, "仍有独立分诊入口"
    assert "智能分诊助手" not in src, "旧文案残留"


def test_two_modes_in_one_modal():
    """一个弹窗内提供两个模式。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    comp = src.split("function AssistantModal(")[1].split("\nfunction ")[0]
    assert "const [mode, setMode] = useState" in comp, "缺少模式状态"
    assert "问病历" in comp and "跨科建议" in comp, "缺少两个模式标签"
    assert "api.triage(text)" in comp, "智能导引未调用 /api/triage"
    assert "api.assistant(question, sel?.id)" in comp, "问病历未带患者上下文"
    assert "fx-tabs" in comp and "fx-tab" in comp, "缺少模式切换 UI"


def test_guide_keeps_whitelist_notice():
    """导引模式要说明结果经白名单校验，且仍给出责任边界提示。"""
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "web" / "src" / "pages" / "Workstation.jsx").read_text(encoding="utf-8")
    comp = src.split("function AssistantModal(")[1].split("\nfunction ")[0]
    assert "白名单" in comp, "导引模式未说明白名单约束"
    assert "仅供参考" in comp or "仅供医生判断" in comp, "导引结果缺少责任边界提示"


def test_triage_api_still_whitelisted(client, doctor):
    """后端 /api/triage 的白名单约束仍在（模型不能自由发挥科室）。"""
    r = client.post("/api/triage", json={"symptoms": "胸闷心悸出冷汗1小时"}, headers=doctor)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dept"] in ("内科", "外科", "儿科", "妇产科", "骨科", "心血管内科", "神经内科",
                            "消化内科", "呼吸内科", "皮肤科", "眼科", "耳鼻喉科", "全科门诊")
    assert body["urgency"] in ("普通", "尽快", "急诊")
    assert "仅供参考" in body["disclaimer"]


def test_assistant_api_still_works(client, doctor):
    """后端 /api/assistant 仍可用（不接模型时降级为提示）。"""
    r = client.post("/api/assistant", json={"patientId": "P202612101", "question": "用药风险"},
                    headers=doctor)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] in ("llm", "fallback")
    assert "仅供参考" in body["disclaimer"]
