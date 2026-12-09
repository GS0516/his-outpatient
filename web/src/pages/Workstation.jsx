import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import Modal from '../components/Modal'

const FREQ = [
  { v: 'qd', label: '每日一次', n: 1 }, { v: 'bid', label: '每日两次', n: 2 },
  { v: 'tid', label: '每日三次', n: 3 }, { v: 'q8h', label: '每8小时', n: 3 },
  { v: 'q12h', label: '每12小时', n: 2 }, { v: 'st', label: '立即一次', n: 1 },
  { v: 'prn', label: '必要时', n: 1 },
]
const emptyDraft = (p) => ({
  complaint: p?.complaint || '', present: p?.present || '', past: p?.past || '', exam: p?.exam || '',
  note: '', diags: [], items: [], treatments: [], materials: [], labs: [], exams: [],
})

/* 前端 draft 用 diags，后端契约用 diagnoses；提交与划价都要过这道转换，
   否则诊断字段会被 Pydantic 静默忽略，后端按"缺诊断"返回 400。 */
const toVisitPayload = (patientId, draft) => {
  const { diags, ...rest } = draft
  return { patientId, diagnoses: diags, ...rest }
}

/* 结果来源的对外说法：不向医生暴露内部实现细节 */
const SOURCE_LABEL = { llm: 'AI 智能增强', 'local-rule': '内置规则', fallback: '系统降级' }
const SPARKS = [
  'M2 15 L9 11 L16 13 L23 7 L30 9 L37 4 L44 6 L52 2',
  'M2 13 L9 14 L16 10 L23 11 L30 7 L37 8 L44 5 L52 3',
  'M2 14 L9 9 L16 12 L23 8 L30 11 L37 6 L44 8 L52 4',
  'M2 16 L9 12 L16 14 L23 9 L30 12 L37 7 L44 9 L52 5',
  'M2 12 L9 14 L16 9 L23 12 L30 6 L37 9 L44 4 L52 7',
]

export default function Workstation({ user, onLogout }) {
  const isDoctor = user.role === 'doctor'
  const [dicts, setDicts] = useState(null)
  const [patients, setPatients] = useState([])
  const [sel, setSel] = useState(null)
  const [queueTab, setQueueTab] = useState('待诊')
  const [tab, setTab] = useState('emr')
  const [draft, setDraft] = useState(emptyDraft(null))
  const [review, setReview] = useState({ total: 0, issues: [], lines: [] })
  const [locked, setLocked] = useState(null)
  const [history, setHistory] = useState(null)
  const [templates, setTemplates] = useState([])
  const [modal, setModal] = useState(null)
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState('')
  const [kpi, setKpi] = useState(null)
  const [liveStock, setLiveStock] = useState({})
  const [clock, setClock] = useState(() => new Date())
  const searchRef = useRef('')

  const notify = (text, tone = 'ok') => {
    setToast({ text, tone })
    setTimeout(() => setToast(''), 2600)
  }

  useEffect(() => {
    const t = setInterval(() => setClock(new Date()), 1000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    Promise.all([api.dicts(), api.templates()])
      .then(([d, t]) => { setDicts(d); setTemplates(t) })
      .catch((e) => notify(e.message, 'danger'))
    loadPatients('待诊')
  }, [])

  const loadPatients = (status) => {
    api.patients(status || undefined)
      .then((rows) => {
        setPatients(rows)
        setSel((cur) => rows.find((p) => p.id === cur?.id) || rows[0] || null)
      })
      .catch((e) => notify(e.message, 'danger'))
    api.dashboard().then(setKpi).catch(() => {})
  }

  const openKpiDetail = (label, kind) => {
    setModal({ type: 'kpiDetail', title: label, kind, rows: null, loading: true })
    const fetches = kind === 'labs'
      ? Promise.all([api.dashboardDetail('labs'), api.dashboardDetail('exams')])
      : api.dashboardDetail(kind).then((rows) => [rows])
    fetches
      .then((parts) => {
        const rows = kind === 'labs'
          ? [...parts[0].map((r) => ({ ...r, _t: 'lab' })), ...parts[1].map((r) => ({ ...r, _t: 'exam' }))]
          : parts[0]
        setModal({ type: 'kpiDetail', title: label, kind, rows, loading: false })
      })
      .catch((e) => {
        setModal({ type: 'kpiDetail', title: label, kind, rows: [], loading: false, err: e.message })
      })
  }

  useEffect(() => {
    loadPatients(queueTab)
    setLocked(null)
    setHistory(null)
    setTab('emr')
  }, [queueTab])

  useEffect(() => {
    if (!sel) return
    setDraft(emptyDraft(sel))
    setLocked(null)
    setHistory(null)
    if (sel.status === '已完成') {
      api.history(sel.id).then((h) => {
        setHistory(h)
        const last = h.visits.find((v) => v.status !== '已作废') || h.visits[0]
        if (last) {
          const rx = h.prescriptions.find((r) => r.visitId === last.id) || null
          // 处方已作废 → 不锁定，允许医生重新开方；仅「待收费」的处方才锁定
          const rxVoided = rx && rx.status === '已作废'
          if (!rxVoided) {
            setLocked({ visit: last, prescription: rx, labs: h.labs.filter((l) => l.visitId === last.id), exams: h.exams.filter((e) => e.visitId === last.id) })
          } else {
            setLocked(null)
          }
          setDraft({
            complaint: last.complaint || '', present: last.present || '', past: last.past || '',
            exam: last.exam || '', note: last.note || '', diags: last.diags || [],
            items: rxVoided ? [] : (rx?.items || []).map((i) => ({ code: i.code, qty: i.qty, usage: i.usage, days: 3, freq: 'bid' })),
            treatments: [], materials: [], labs: [], exams: [],
          })
          setReview(rxVoided ? { total: 0, issues: [], lines: [] } : (r) => ({ ...r, total: last.total }))
        }
      }).catch(() => {})
    }
  }, [sel?.id])

  /* 服务端划价与审查（防抖） */
  useEffect(() => {
    if (!sel || !dicts || locked) return
    const handle = setTimeout(() => {
      api.review(toVisitPayload(sel.id, draft))
        .then((r) => setReview({ total: r.total, issues: r.issues, lines: r.lines }))
        .catch(() => {})
    }, 220)
    return () => clearTimeout(handle)
  }, [draft, sel?.id, dicts, locked])

  const drugByCode = useMemo(() => {
    const map = {}
    ;(dicts?.drugs || []).forEach((d) => { map[d.code] = d })
    return map
  }, [dicts])

  const patch = (p) => setDraft((d) => ({ ...d, ...p }))

  /* ---------------------------------------------------------------- 提交 */
  async function submitVisit() {
    if (!draft.complaint.trim()) { setTab('emr'); return notify('请填写主诉', 'warn') }
    if (!draft.diags.length) { setTab('emr'); return notify('请至少录入一条诊断', 'warn') }
    if (!draft.items.length && !draft.treatments.length && !draft.materials.length) { setTab('rx'); return notify('处方与处置均为空', 'warn') }
    const danger = review.issues.filter((i) => i.level === 'danger')
    setModal({
      type: 'confirm',
      title: '提交门诊病历',
      text: `确认提交门诊病历与处方？提交后锁定，不可修改，只能作废重开。${danger.length ? `（存在 ${danger.length} 条严重用药警告）` : ''}`,
      onOk: doSubmit,
    })
  }

  async function doSubmit() {
    setBusy(true)
    try {
      const res = await api.createVisit(toVisitPayload(sel.id, draft))
      setLocked({ visit: res.visit, prescription: res.prescription, labs: [], exams: [] })
      notify(`提交成功：${res.visit.id}，金额 ¥${res.visit.total.toFixed(2)}`)
      loadPatients(queueTab)
      api.history(sel.id).then(setHistory).catch(() => {})
    } catch (e) {
      setModal({ type: 'info', title: `提交失败 · ${e.status || ''}`, text: e.message })
    } finally {
      setBusy(false)
    }
  }

  async function voidRx() {
    const rx = locked?.prescription
    if (!rx) return
    setModal({
      type: 'void', title: `作废处方 · ${rx.id}`,
      onOk: async (reason) => {
        try {
          const res = await api.voidRx(rx.id, reason)
          setModal(null)
          // 作废即解锁：清除锁定态并回到可编辑界面，医生可重新开方
          setLocked(null)
          setDraft(emptyDraft(sel))
          setReview({ total: 0, issues: [], lines: [] })
          setTab('emr')
          notify('处方已作废，可重新开立')
          api.history(sel.id).then(setHistory).catch(() => {})
          loadPatients(queueTab)
        } catch (e) {
          notify(e.message, 'danger')
        }
      },
    })
  }

  /* ---------------------------------------------------------------- 模板 */
  function applyTemplate(t) {
    const items = t.items.map((i) => {
      const d = drugByCode[i.code] || {}
      return { code: i.code, qty: i.qty || 1, days: i.days || 3, freq: i.freq || 'bid', dosePer: i.dosePer ?? (d.maxDose ? d.maxDose / 2 : 1), usage: i.usage || d.usage || '' }
    })
    patch({ items: [...draft.items, ...items] })
    setModal(null)
    notify(`已套用模板：${t.name}`)
  }

  function saveTemplate(name) {
    api.saveTemplate({ name, items: draft.items.map((i) => ({ code: i.code, qty: i.qty, usage: i.usage, freq: i.freq, dosePer: i.dosePer, days: i.days })), note: draft.note })
      .then((t) => { setTemplates((x) => [...x, t]); setModal(null); notify('模板已保存') })
      .catch((e) => notify(e.message, 'danger'))
  }

  /* ---------------------------------------------------------------- 打印 */
  function printDoc(kind) {
    const p = sel
    const diag = draft.diags.map((c) => (dicts?.icd.find((i) => i.code === c)?.name || c) + `（${c}）`).join('、') || p.diagnosis || '—'
    let body = ''
    if (kind === 'rx') {
      body = `<h2>门 诊 处 方 笺</h2><p>姓名：${p.name}　性别：${p.sex}　年龄：${p.age}　就诊卡：${p.card}　医保：${p.ins}</p>
        <p>诊断：${diag}</p><table><thead><tr><th>药品</th><th>规格</th><th>数量</th><th>单价</th><th>金额</th><th>用法</th></tr></thead><tbody>
        ${draft.items.map((i) => { const d = drugByCode[i.code] || {}; return `<tr><td>${d.name || i.code}</td><td>${d.spec || ''}</td><td>${i.qty}</td><td>${(d.price || 0).toFixed(2)}</td><td>${((d.price || 0) * i.qty).toFixed(2)}</td><td>${i.usage || ''}</td></tr>` }).join('') || '<tr><td colspan="6">无药品</td></tr>'}
        </tbody></table><p style="text-align:right">合计：¥${review.total.toFixed(2)}</p>
        <div class="sign"><span>医师签名：${user.name}</span><span>${new Date().toLocaleString()}</span></div>`
    } else if (kind === 'record') {
      body = `<h2>门 诊 病 历</h2><p>姓名：${p.name}　性别：${p.sex}　年龄：${p.age}　病案号：${p.mrn}</p>
        <p><b>主诉：</b>${draft.complaint}</p><p><b>现病史：</b>${draft.present || '—'}</p>
        <p><b>既往史：</b>${draft.past || '—'}</p><p><b>体格检查：</b>${draft.exam || '—'}</p>
        <p><b>诊断：</b>${diag}</p><p><b>处理：</b>${draft.note || '—'}</p>
        <div class="sign"><span>医师签名：${user.name}</span><span>${new Date().toLocaleString()}</span></div>`
    } else {
      body = `<h2>检 验 / 检 查 申 请 单</h2><p>姓名：${p.name}　性别：${p.sex}　年龄：${p.age}</p><p>诊断：${diag}</p>
        <table><thead><tr><th>类别</th><th>项目</th><th>检体/部位</th></tr></thead><tbody>
        ${draft.labs.map((c) => { const l = dicts.labItems.find((x) => x.code === c) || {}; return `<tr><td>检验</td><td>${l.name || c}</td><td>${l.specimen || ''}</td></tr>` }).join('')}
        ${draft.exams.map((e) => `<tr><td>检查</td><td>${e.item}</td><td>${e.part}</td></tr>`).join('') || ''}
        </tbody></table><div class="sign"><span>申请医师：${user.name}</span><span>${new Date().toLocaleString()}</span></div>`
    }
    const w = window.open('', '_blank', 'width=820,height=900')
    if (!w) return notify('浏览器拦截了打印窗口', 'warn')
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>打印</title>
      <style>body{font-family:"Microsoft YaHei",sans-serif;padding:28px;font-size:13px;line-height:1.8;color:#111}
      h2{text-align:center;letter-spacing:.2em;font-size:18px}table{width:100%;border-collapse:collapse;font-size:12px}
      td,th{border:1px solid #bbb;padding:6px 8px;text-align:left}.sign{display:flex;justify-content:flex-end;gap:50px;margin-top:32px}</style>
      </head><body>${body}</body></html>`)
    w.document.close()
    setTimeout(() => w.print(), 300)
  }

  /* 打印手术申请单 */
  function printSurgery(s) {
    const body = `<h2>手 术 申 请 单</h2>
      <p style="text-align:center;font-size:12px;color:#555;margin-top:-6px">门诊医生工作站 · 手术申请（申请号 ${s.id}）</p>
      <table><tbody>
        <tr><th style="width:110px">姓名</th><td>${s.patient}</td><th style="width:110px">申请科室</th><td>${s.dept || '—'}</td></tr>
        <tr><th>拟施手术</th><td>${s.name}</td><th>手术部位</th><td>${s.part || '—'}</td></tr>
        <tr><th>手术类别</th><td>${s.kind}${s.elective ? '' : '（急诊）'}</td><th>拟麻醉方式</th><td>${s.anes || '—'}</td></tr>
        <tr><th>术前诊断</th><td colspan="3">${s.preop || '—'}</td></tr>
        <tr><th>手术指征</th><td colspan="3" style="min-height:60px;vertical-align:top">${s.indication}</td></tr>
        ${s.plan ? `<tr><th>拟施手术方式</th><td colspan="3">${s.plan}</td></tr>` : ''}
      </tbody></table>
      <div class="sign"><span>申请医师：${s.doctor}</span><span>申请时间：${s.createdAt}</span></div>
      <p style="margin-top:26px;font-size:11px;color:#666">本申请单由门诊医生工作站生成并传送至手术室，手术安排以手术室通知为准。</p>`
    const w = window.open('', '_blank', 'width=820,height=900')
    if (!w) return notify('浏览器拦截了打印窗口', 'warn')
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>手术申请单</title>
      <style>body{font-family:"Microsoft YaHei",sans-serif;padding:28px;font-size:13px;line-height:1.8;color:#111}
      h2{text-align:center;letter-spacing:.2em;font-size:18px}table{width:100%;border-collapse:collapse;font-size:12px;margin-top:14px}
      td,th{border:1px solid #bbb;padding:6px 8px;text-align:left}.sign{display:flex;justify-content:flex-end;gap:50px;margin-top:32px}</style>
      </head><body>${body}</body></html>`)
    w.document.close()
    setTimeout(() => w.print(), 300)
  }

  /* 打印住院证（收入院申请） */
  function printAdmission(a) {
    const body = `<h2>住 院 证</h2>
      <p style="text-align:center;font-size:12px;color:#555;margin-top:-6px">门诊医生工作站 · 收入院申请（申请号 ${a.id}）</p>
      <table><tbody>
        <tr><th style="width:110px">姓名</th><td>${a.patient}</td><th style="width:110px">申请科室</th><td>${a.fromDept || '—'}</td></tr>
        <tr><th>拟收入院科室</th><td>${a.toDept}${a.urgent ? '（急症）' : ''}</td><th>病区 / 床号</th><td>${a.ward || '—'} ${a.bed || ''}</td></tr>
        <tr><th>入院诊断</th><td colspan="3">${a.diagnosis || '—'}</td></tr>
        <tr><th>收入院理由</th><td colspan="3" style="min-height:70px;vertical-align:top">${a.reason}</td></tr>
      </tbody></table>
      <div class="sign"><span>申请医师：${a.doctor}</span><span>申请时间：${a.createdAt}</span></div>
      <p style="margin-top:26px;font-size:11px;color:#666">本证明由门诊医生工作站生成并传送至住院科，办理住院手续后生效。</p>`
    const w = window.open('', '_blank', 'width=820,height=900')
    if (!w) return notify('浏览器拦截了打印窗口', 'warn')
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>住院证</title>
      <style>body{font-family:"Microsoft YaHei",sans-serif;padding:28px;font-size:13px;line-height:1.8;color:#111}
      h2{text-align:center;letter-spacing:.2em;font-size:18px}table{width:100%;border-collapse:collapse;font-size:12px;margin-top:14px}
      td,th{border:1px solid #bbb;padding:6px 8px;text-align:left}.sign{display:flex;justify-content:flex-end;gap:50px;margin-top:32px}</style>
      </head><body>${body}</body></html>`)
    w.document.close()
    setTimeout(() => w.print(), 300)
  }

  /* 打印转科申请单 */
  function printTransfer(t) {
    const body = `<h2>转 科 申 请 单</h2>
      <p style="text-align:center;font-size:12px;color:#555;margin-top:-6px">门诊医生工作站 · 转科申请（申请号 ${t.id}）</p>
      <table><tbody>
        <tr><th style="width:110px">姓名</th><td>${t.patient}</td><th style="width:110px">转出科室</th><td>${t.fromDept || '—'}</td></tr>
        <tr><th>转入科室</th><td>${t.toDept}</td><th>申请医生</th><td>${t.doctor}</td></tr>
        <tr><th>当前诊断</th><td colspan="3">${t.diagnosis || '—'}</td></tr>
        <tr><th>转科理由</th><td colspan="3" style="min-height:70px;vertical-align:top">${t.reason}</td></tr>
        ${t.note ? `<tr><th>补充说明</th><td colspan="3">${t.note}</td></tr>` : ''}
      </tbody></table>
      <div class="sign"><span>申请医师：${t.doctor}</span><span>申请时间：${t.createdAt}</span></div>
      <p style="margin-top:26px;font-size:11px;color:#666">本申请单由门诊医生工作站生成并传送至转入科室，接收医生确认后患者转入本科室继续诊疗。</p>`
    const w = window.open('', '_blank', 'width=820,height=900')
    if (!w) return notify('浏览器拦截了打印窗口', 'warn')
    w.document.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>转科申请单</title>
      <style>body{font-family:"Microsoft YaHei",sans-serif;padding:28px;font-size:13px;line-height:1.8;color:#111}
      h2{text-align:center;letter-spacing:.2em;font-size:18px}table{width:100%;border-collapse:collapse;font-size:12px;margin-top:14px}
      td,th{border:1px solid #bbb;padding:6px 8px;text-align:left}.sign{display:flex;justify-content:flex-end;gap:50px;margin-top:32px}</style>
      </head><body>${body}</body></html>`)
    w.document.close()
    setTimeout(() => w.print(), 300)
  }

  if (!dicts) return <div className="boot">正在加载字典…</div>

  const waitingCount = kpi?.waiting ?? patients.filter((p) => p.status === '待诊').length
  const doneCount = kpi?.done ?? patients.filter((p) => p.status === '已完成').length
  const lockedView = !!locked

  return (
    <div className="shell">
      {/* ---------------- 侧栏 ---------------- */}
      <aside className="side">
        <div className="side-hd">
          <span className="mark">＋</span>
          <span>门诊工作站<small>OUTPATIENT · HIS</small></span>
        </div>
        <nav className="side-nav">
          <button className="nav-item on"><span>▤</span><span className="label">门诊医生工作站</span></button>
          <button className="nav-item" onClick={() => { location.hash = '#/reg' }}><span>▦</span><span className="label">挂号 / 收费</span></button>
          <button className="nav-item" onClick={() => setModal({ type: 'assistant' })}><span>✧</span><span className="label">AI 助手</span></button>
          {!isDoctor && <button className="nav-item" onClick={() => setModal({ type: 'users' })}><span>◉</span><span className="label">账号发放</span></button>}
          {!isDoctor && <button className="nav-item" onClick={() => openAudit()}><span>▦</span><span className="label">审计日志</span></button>}
          {!isDoctor && <button className="nav-item" onClick={() => setModal({ type: 'import' })}><span>⇪</span><span className="label">药品批量导入</span></button>}
        </nav>
        <div className="side-ft">
          <div className="user-chip">
            <span className="av">{user.name.slice(0, 1)}</span>
            <span className="meta" style={{ minWidth: 0 }}>
              <span className="nm" style={{ display: 'block' }}>{user.name}</span>
              <span className="rl">{user.role === 'doctor' ? '医生' : '管理员'} · {user.dept} · {user.level || '—'}</span>
            </span>
            <button className="btn btn-xs btn-ghost" style={{ marginLeft: 'auto' }} onClick={onLogout}>退出</button>
          </div>
        </div>
      </aside>

      {/* ---------------- 主区 ---------------- */}
      <div className="main">
        <header className="top">
          <div className="crumb">工作台 / <b>门诊医生工作站</b></div>
          <div className="top-right">
            <span className="tag tag-brand">门诊</span>
            <span className="tag" style={{ fontFamily: 'var(--mono)' }}>v3.1.0</span>
            <span className="clock">{clock.toLocaleString('zh-CN', { hour12: false })}</span>
          </div>
        </header>

        <main className="view">
          <div className="page-hd">
            <div>
              <h1>门诊医生工作站</h1>
              <p>处理门诊记录、诊断、处方、治疗处置、卫生材料、检查、检验、手术与收入院申请；处方自动监测并提示合理用药，确认后不可更改。</p>
            </div>
            <div className="flex gap8">
              <button className="btn btn-sm" onClick={() => loadPatients(queueTab)}>刷新队列</button>
              <button className="btn btn-sm" onClick={() => setModal({ type: 'assistant' })}>AI 助手</button>
            </div>
          </div>

          <div className="kpis">
            {[
              ['待诊', kpi?.waiting, '人', '#0f9d92', null],
              ['已完成', kpi?.done, '人', '#2563eb', null],
              ['今日就诊', kpi?.visitsToday, '次', '#7c3aed', 'visits'],
              ['待收费处方', kpi?.rxPending, '张', '#c2740a', 'prescriptions'],
              ['待检验/检查', (kpi ? (kpi.labsPending || 0) + (kpi.examsPending || 0) : null), '项', '#0e7490', 'labs'],
            ].map(([label, value, unit, color, kind], i) => (
              <div className={'kpi' + (kind ? ' kpi--link' : '')} key={label}
                onClick={() => kind && openKpiDetail(label, kind)}>
                <div className="l">{label}</div>
                <div className="v" style={{ color }}>{value ?? '—'}<small>{unit}</small></div>
                <svg className="kpi__spark" width="54" height="18" viewBox="0 0 54 18" aria-hidden>
                  <path d={SPARKS[i]} />
                </svg>
              </div>
            ))}
          </div>

          {!isDoctor && (
            <div className="alert alert-info">当前账号为管理员，仅可查阅门诊病历与处方，<b>不能开方</b>。</div>
          )}

          <div className="split">
            {/* 队列 */}
            <div className="card">
              <div className="card-hd">
                <h3>候诊队列</h3>
                <span className="tag tag-brand">{queueTab === '待诊' ? waitingCount : doneCount}</span>
              </div>
              <div className="tabs" style={{ padding: '0 8px' }}>
                {['待诊', '已完成'].map((k) => (
                  <button key={k} className={'tab' + (queueTab === k ? ' on' : '')} onClick={() => { setQueueTab(k); searchRef.current = '' }}>
                    {k}<span className="cnt">{k === '待诊' ? waitingCount : doneCount}</span>
                  </button>
                ))}
              </div>
              <div className="queue">
                {patients.length === 0 && (
                  <div className="empty tall">
                    <b>该队列暂无患者</b>
                    <ul>
                      <li>切换到「已完成」查看本次门诊记录</li>
                      <li>或点右上角「刷新队列」获取最新分诊</li>
                    </ul>
                  </div>
                )}
                {patients.map((p) => (
                  <button key={p.id} className={'q-item' + (sel?.id === p.id ? ' on' : '')} onClick={() => setSel(p)}>
                    <span className="av">{p.name.slice(0, 1)}</span>
                    <span style={{ minWidth: 0, flex: 1 }}>
                      <span className="nm" style={{ display: 'block' }}>{p.name} <span className="tiny muted">{p.sex} {p.age}岁</span></span>
                      <span className="sub">{(p.complaint || '').slice(0, 18)}…</span>
                    </span>
                    {p.allergy ? <span className="tag tag-danger">过敏</span> : <span className="tag">{p.dept}</span>}
                  </button>
                ))}
              </div>
            </div>

            {/* 工作区 */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {!sel && (
                <div className="card">
                  <div className="empty tall">
                    <b>请从左侧队列选择患者</b>
                    <ul>
                      <li>选中后自动带出基本信息、过敏史与生命体征</li>
                      <li>病历、诊断、处方在同一张工作表里完成</li>
                      <li>提交前会做六维用药审查与金额核算</li>
                    </ul>
                  </div>
                </div>
              )}

              {sel && (
                <>
                  <div className="card pt-card">
                    <div className="pt-top">
                      <div className="pt-av">{sel.name.slice(0, 1)}</div>
                      <div style={{ minWidth: 0 }}>
                        <div className="pt-name">
                          {sel.name}
                          <span className="tag">{sel.sex} · {sel.age}岁</span>
                          {sel.allergy && <span className="tag tag-danger">过敏：{sel.allergy}</span>}
                          <span className={'tag ' + (sel.status === '待诊' ? 'tag-warn' : 'tag-ok')}>{sel.status}</span>
                        </div>
                        <div className="pt-sub">{sel.card} · 病案号 {sel.mrn} · {sel.ins} · 身份证 {sel.idMasked}</div>
                      </div>
                    </div>
                    <div className="pt-info">
                      <div><div className="k">就诊科室</div>{sel.dept || '—'}</div>
                      <div><div className="k">接诊医生</div>{sel.doctor || '—'}</div>
                      <div><div className="k">体温 / 脉搏</div>{sel.temp ?? '—'} ℃ / {sel.pulse ?? '—'} 次</div>
                      <div><div className="k">血压</div>{sel.bp || '—'} mmHg</div>
                    </div>
                  </div>

                  {lockedView ? (
                    <LockedCard
                      locked={locked} patient={sel} onPrint={printDoc} onVoid={voidRx}
                      isDoctor={isDoctor}
                    />
                  ) : (
                    <div className="card">
                      <div className="tabs">
                        {[['emr', '门诊病历', draft.diags.length], ['rx', '处方', draft.items.length],
                          ['treat', '处置/材料', draft.treatments.length + draft.materials.length],
                          ['apply', '检查检验', draft.labs.length + draft.exams.length],
                          ['surgery', '手术', ''],
                          ['admit', '收入院', ''],
                          ['transfer', '转科', ''],
                          ['history', '历次就诊', '']].map(([k, label, cnt]) => (
                            <button key={k} className={'tab' + (tab === k ? ' on' : '')} onClick={() => setTab(k)}>
                              {label}{cnt !== '' && <span className="cnt">{cnt}</span>}
                            </button>
                        ))}
                      </div>
                      <div className="card-bd">
                        {tab === 'emr' && <EmrTab draft={draft} patch={patch} dicts={dicts} />}
                        {tab === 'rx' && (
                          <RxTab draft={draft} patch={patch} dicts={dicts} review={review} drugByCode={drugByCode}
                            openDrug={() => setModal({ type: 'drug' })}
                            openTemplates={() => setModal({ type: 'template' })}
                            saveTemplate={() => setModal({ type: 'saveTemplate' })}
                            openConsult={() => setModal({ type: 'consult' })} />
                        )}
                        {tab === 'treat' && (
                          <TreatTab draft={draft} patch={patch} dicts={dicts}
                            openTreat={() => setModal({ type: 'treat' })}
                            openMaterial={() => setModal({ type: 'material' })} />
                        )}
                        {tab === 'apply' && <ApplyTab draft={draft} patch={patch} dicts={dicts} />}
                        {tab === 'surgery' && (
                          <SurgeryTab sel={sel} notify={notify} isDoctor={isDoctor}
                            onPrint={printSurgery} />
                        )}
                        {tab === 'admit' && (
                          <AdmissionTab sel={sel} notify={notify} isDoctor={isDoctor}
                            onPrint={printAdmission} />
                        )}
                        {tab === 'transfer' && (
                          <TransferTab sel={sel} notify={notify} isDoctor={isDoctor} user={user}
                            onPrint={printTransfer} />
                        )}
                        {tab === 'history' && <HistoryTab history={history} dicts={dicts} patient={sel} />}
                      </div>
                    </div>
                  )}

                  {!lockedView && (
                    <div className="card" style={{ padding: '14px 16px' }}>
                      <div className="between" style={{ gap: 12, flexWrap: 'wrap' }}>
                        <div>
                          <div className="tiny muted">本次费用（服务端按字典单价核算）</div>
                          <div className="money">¥{review.total.toFixed(2)}</div>
                          <div className="tiny muted">药品 {draft.items.length} · 处置 {draft.treatments.length} · 材料 {draft.materials.length} · 检验 {draft.labs.length} · 检查 {draft.exams.length}</div>
                        </div>
                        <div className="flex gap8" style={{ flexWrap: 'wrap' }}>
                          <button className="btn btn-sm" onClick={() => printDoc('record')}>打印病历</button>
                          <button className="btn btn-sm" onClick={() => printDoc('rx')}>打印处方</button>
                          <button className="btn btn-sm" onClick={() => printDoc('apply')}>打印申请单</button>
                          {isDoctor && <button className="btn btn-primary btn-sm" disabled={busy} onClick={submitVisit}>{busy ? '提交中…' : '提交并锁定'}</button>}
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </div>
        </main>
      </div>

      {/* ---------------- 弹层 ---------------- */}
      {modal?.type === 'drug' && (
        <Modal title="选择药品（药品字典）" width={640} onClose={() => setModal(null)}>
          <DrugPicker dicts={dicts} draft={draft} sel={sel} onStock={setLiveStock} onPick={(d) => {
            const live = liveStock[d.code]
            const base = live !== undefined ? live : (d.stock || 0)
            const used = draft.items.filter((i) => i.code === d.code).reduce((s, i) => s + (i.qty || 0), 0)
            const remain = base - used
            if (remain <= 0) {
              notify(`${d.name} 库存不足（库存 ${base}，本单已占 ${used}），请先作废原处方或调整用量`, 'warn')
              return
            }
            patch({ items: [...draft.items, { code: d.code, qty: 1, days: 3, freq: 'bid', dosePer: d.maxDose ? Number((d.maxDose / 2).toFixed(2)) : 1, usage: d.usage }] })
            setModal(null)
          }} />
        </Modal>
      )}
      {modal?.type === 'treat' && (
        <Modal title="选择治疗处置" width={560} onClose={() => setModal(null)}>
          {dicts.treatments.map((t) => (
            <button key={t.code} className="pick" onClick={() => { patch({ treatments: [...draft.treatments, { code: t.code, qty: 1 }] }); setModal(null) }}>
              <span style={{ flex: 1 }}><span className="nm">{t.name}</span><span className="sub" style={{ display: 'block' }}>¥{t.price.toFixed(2)} / {t.unit} · 医保{t.ins}</span></span>
            </button>
          ))}
        </Modal>
      )}
      {modal?.type === 'material' && (
        <Modal title="选择卫生材料" width={560} onClose={() => setModal(null)}>
          {dicts.materials.map((m) => (
            <button key={m.code} className="pick" onClick={() => { patch({ materials: [...draft.materials, { code: m.code, qty: 1 }] }); setModal(null) }}>
              <span style={{ flex: 1 }}><span className="nm">{m.name}</span><span className="sub" style={{ display: 'block' }}>{m.spec} · ¥{m.price.toFixed(2)} / {m.unit}</span></span>
            </button>
          ))}
        </Modal>
      )}
      {modal?.type === 'template' && (
        <Modal title="套用医嘱模板" width={560} onClose={() => setModal(null)}>
          {templates.length === 0 && <div className="empty">暂无模板</div>}
          {templates.map((t) => (
            <button key={t.id} className="pick" onClick={() => applyTemplate(t)}>
              <span style={{ flex: 1 }}><span className="nm">{t.name}</span><span className="sub" style={{ display: 'block' }}>{t.dept} · {t.items.length} 项 · {t.note}</span></span>
            </button>
          ))}
        </Modal>
      )}
      {modal?.type === 'saveTemplate' && <SaveTemplateModal onClose={() => setModal(null)} onSave={saveTemplate} />}
      {modal?.type === 'void' && <VoidModal modal={modal} onClose={() => setModal(null)} />}
      {modal?.type === 'confirm' && (
        <Modal title={modal.title} width={440} onClose={() => setModal(null)}
          footer={<><button className="btn" onClick={() => setModal(null)}>取消</button><button className="btn btn-primary" onClick={() => { setModal(null); modal.onOk() }}>确定</button></>}>
          <div style={{ fontSize: 13, lineHeight: 1.8, color: 'var(--ink-2)' }}>{modal.text}</div>
        </Modal>
      )}
      {modal?.type === 'info' && (
        <Modal title={modal.title} width={460} onClose={() => setModal(null)}
          footer={<button className="btn btn-primary" onClick={() => setModal(null)}>知道了</button>}>
          <div className="alert alert-danger">{modal.text}</div>
        </Modal>
      )}
      {modal?.type === 'audit' && <AuditModal onClose={() => setModal(null)} />}
      {modal?.type === 'users' && <UsersModal onClose={() => setModal(null)} notify={notify} me={user} />}
      {modal?.type === 'import' && <ImportModal onClose={() => setModal(null)} notify={notify} />}
      {modal?.type === 'assistant' && <AssistantModal onClose={() => setModal(null)} notify={notify} sel={sel} />}
      {modal?.type === 'consult' && <ConsultModal dicts={dicts} onClose={() => setModal(null)} />}
      {modal?.type === 'kpiDetail' && (
        <KpiDetailModal modal={modal} onClose={() => setModal(null)} onPick={setSel} />
      )}

      {toast && (
        <div style={{ position: 'fixed', right: 18, top: 18, zIndex: 120, background: '#fff', border: '1px solid var(--line-2)', boxShadow: 'var(--shadow)', borderRadius: 10, padding: '10px 14px', fontSize: 13 }}
          className={'alert-' + (toast.tone || 'ok')}>
          {toast.text}
        </div>
      )}
    </div>
  )

  function openAudit() {
    api.audit().then((rows) => setModal({ type: 'audit', rows })).catch((e) => notify(e.message, 'danger'))
  }
}

/* ================================================================== 子组件 */

function KpiDetailModal({ modal, onClose, onPick }) {
  const { title, kind, rows, loading, err } = modal

  const statusTag = (s) => {
    const tone = s.includes('待') || s.includes('检验中') ? 'tag-warn' : 'tag'
    return <span className={'tag ' + tone}>{s}</span>
  }

  const renderBody = () => {
    if (loading) return <div className="empty">加载中…</div>
    if (err) return <div className="alert alert-danger">{err}</div>
    if (!rows || rows.length === 0) return <div className="empty"><b>暂无记录</b></div>

    if (kind === 'visits') {
      return (
        <table className="tbl">
          <thead><tr><th>患者</th><th>时间</th><th>诊断</th><th>金额</th><th>状态</th></tr></thead>
          <tbody>
            {rows.map((v) => (
              <tr key={v.id}>
                <td><button className="lnk" onClick={() => { onPick?.({ id: v.patientId }); onClose() }}>{v.patient}</button></td>
                <td>{v.time || ''}</td>
                <td>{v.diagnosis || '—'}</td>
                <td>¥{(v.total ?? 0).toFixed(2)}</td>
                <td>{statusTag(v.status)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )
    }

    if (kind === 'prescriptions') {
      return (
        <table className="tbl">
          <thead><tr><th>患者</th><th>诊断</th><th>药品数</th><th>金额</th><th>开单医生</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td><button className="lnk" onClick={() => { onPick?.({ id: r.patientId }); onClose() }}>{r.patient}</button></td>
                <td>{r.diagnosis || '—'}</td>
                <td>{(r.items || []).length} 种</td>
                <td>¥{(r.total ?? 0).toFixed(2)}</td>
                <td>{r.doctor || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )
    }

    // labs / exams（待检验/检查，合并展示）
    return (
      <table className="tbl">
        <thead><tr><th>患者</th><th>类型</th><th>项目</th><th>状态</th></tr></thead>
        <tbody>
          {rows.map((r) => {
            const isLab = r._t === 'lab'
            const itemText = isLab
              ? (r.items || []).map((x) => x.name || x.code || x).join('、') || '—'
              : `${r.item || ''}${r.part ? '（' + r.part + '）' : ''}`
            return (
              <tr key={r.id}>
                <td><button className="lnk" onClick={() => { onPick?.({ id: r.patientId }); onClose() }}>{r.patient || '—'}</button></td>
                <td>{isLab ? '检验' : '检查'}</td>
                <td>{itemText}</td>
                <td>{statusTag(r.status)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    )
  }

  return (
    <Modal title={title} width={720} onClose={onClose}>
      {renderBody()}
    </Modal>
  )
}

function EmrTab({ draft, patch, dicts }) {
  return (
    <div>
      <div className="field">
        <label>主诉 <span style={{ color: 'var(--danger)' }}>*</span></label>
        <textarea className="textarea" style={{ minHeight: 46 }} value={draft.complaint} onChange={(e) => patch({ complaint: e.target.value })} placeholder="主诉" />
      </div>
      <div className="field">
        <label>现病史</label>
        <textarea className="textarea" value={draft.present} onChange={(e) => patch({ present: e.target.value })} placeholder="起病时间、症状演变、伴随症状、诊疗经过…" />
      </div>
      <div className="field">
        <label>既往史 / 过敏史</label>
        <textarea className="textarea" value={draft.past} onChange={(e) => patch({ past: e.target.value })} placeholder="既往史、过敏史、手术史、家族史…" />
      </div>
      <div className="field">
        <label>体格检查</label>
        <input className="input" value={draft.exam} onChange={(e) => patch({ exam: e.target.value })} placeholder="咽部、双肺呼吸音、心律、腹部…" />
      </div>

      <div className="between" style={{ margin: '4px 0 8px' }}>
        <label style={{ fontSize: 12, color: 'var(--ink-2)', fontWeight: 500 }}>诊断（ICD-10）<span style={{ color: 'var(--danger)' }}> *</span></label>
        <div className="flex gap8">
          <select className="select" style={{ width: 280 }} value="" onChange={(e) => {
            const code = e.target.value
            if (!code) return
            if (draft.diags.includes(code)) return
            patch({ diags: [...draft.diags, code] })
          }}>
            <option value="">— 选择诊断 —</option>
            {dicts.icd.map((i) => <option key={i.code} value={i.code}>{i.code} {i.name}</option>)}
          </select>
        </div>
      </div>
      <div className="flex gap6" style={{ flexWrap: 'wrap', marginBottom: 10 }}>
        {draft.diags.length === 0 && <span className="tiny muted">尚未下达诊断（提交前至少一条）</span>}
        {draft.diags.map((c) => (
          <span key={c} className="tag tag-brand">
            {dicts.icd.find((i) => i.code === c)?.name || c}（{c}）
            <button style={{ color: 'inherit', marginLeft: 4 }} onClick={() => patch({ diags: draft.diags.filter((x) => x !== c) })}>×</button>
          </span>
        ))}
      </div>
      <div className="field" style={{ marginTop: 10 }}>
        <label>医嘱备注</label>
        <input className="input" value={draft.note} onChange={(e) => patch({ note: e.target.value })} placeholder="注意事项（所有医嘱均支持备注）" />
      </div>
    </div>
  )
}

function RxTab({ draft, patch, dicts, review, drugByCode, openDrug, openTemplates, saveTemplate, openConsult }) {
  const setItem = (idx, key, value) => {
    const items = draft.items.slice()
    items[idx] = { ...items[idx], [key]: value }
    patch({ items })
  }
  return (
    <div>
      <div className="between" style={{ marginBottom: 10, flexWrap: 'wrap', gap: 8 }}>
        <span className="small muted">处方明细 · {draft.items.length} 项</span>
        <div className="flex gap6">
          <button className="btn btn-sm btn-primary" onClick={openDrug}>添加药品</button>
          <button className="btn btn-sm" onClick={openConsult}>用药咨询</button>
          <button className="btn btn-sm" onClick={openTemplates}>套用模板</button>
          <button className="btn btn-sm" onClick={saveTemplate}>存为模板</button>
        </div>
      </div>

      {draft.items.length === 0 ? <div className="empty">尚未开具药品</div> : (
        <div style={{ overflow: 'auto' }}>
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>药品 / 规格</th><th style={{ width: 94 }}>单次剂量</th><th style={{ width: 118 }}>频次</th><th style={{ width: 66 }}>天数</th><th style={{ width: 66 }}>数量</th><th style={{ width: 84 }}>金额</th><th /></tr></thead>
            <tbody>
              {draft.items.map((it, idx) => {
                const d = drugByCode[it.code] || {}
                return (
                  <tr key={it.code + idx}>
                    <td><div className="cell-main">{d.name}</div><div className="cell-sub">{d.spec} · ¥{(d.price || 0).toFixed(2)} · 库存 {d.stock}</div></td>
                    <td>
                      <input className="input" style={{ height: 30 }} value={it.dosePer ?? ''} onChange={(e) => setItem(idx, 'dosePer', Number(e.target.value) || 0)} />
                      <div className="tiny muted">{d.doseUnit}</div>
                    </td>
                    <td>
                      <select className="select" style={{ height: 30 }} value={it.freq} onChange={(e) => setItem(idx, 'freq', e.target.value)}>
                        {FREQ.map((f) => <option key={f.v} value={f.v}>{f.label}</option>)}
                      </select>
                    </td>
                    <td><input className="input" style={{ height: 30 }} value={it.days} onChange={(e) => setItem(idx, 'days', Number(e.target.value) || 0)} /></td>
                    <td><input className="input" style={{ height: 30 }} value={it.qty} onChange={(e) => setItem(idx, 'qty', Number(e.target.value) || 0)} /></td>
                    <td className="num">¥{((d.price || 0) * it.qty).toFixed(2)}</td>
                    <td style={{ textAlign: 'right' }}>
                      <button className="btn btn-xs btn-ghost" onClick={() => patch({ items: draft.items.filter((_, i) => i !== idx) })}>删</button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table></div>
        </div>
      )}

      <div style={{ marginTop: 12 }}>
        <div className="small muted" style={{ marginBottom: 7 }}>合理用药审查</div>
        {review.issues.length === 0
          ? <div className="alert alert-ok">审查通过：过敏史、相互作用、剂量、重复用药均未发现异常。</div>
          : review.issues.map((i, k) => <div key={k} className={'alert alert-' + (i.level === 'danger' ? 'danger' : 'warn')}><b>{i.title}</b>　{i.text}</div>)}
        <div className="tiny muted">依据：过敏类别 / 两两相互作用 / 日剂量上限 / 同通用名重复用药。</div>
      </div>
    </div>
  )
}

function TreatTab({ draft, patch, dicts, openTreat, openMaterial }) {
  const rows = (list, dict, key, kind) => (
    <div className="table-wrap"><table className="tbl" style={{ marginBottom: 12 }}>
      <tbody>
        {list.length === 0 && <tr><td className="muted small">未添加</td></tr>}
        {list.map((it, idx) => {
          const d = dict.find((x) => x.code === it.code) || {}
          return (
            <tr key={kind + idx}>
              <td><div className="cell-main">{d.name}</div><div className="cell-sub">{d.spec || d.unit} · 医保{d.ins}</div></td>
              <td className="num" style={{ width: 80 }}>¥{(d.price || 0).toFixed(2)}</td>
              <td style={{ width: 90 }}>
                <input className="input" style={{ height: 30 }} value={it.qty} onChange={(e) => {
                  const arr = draft[kind].slice(); arr[idx] = { ...it, qty: Number(e.target.value) || 1 }
                  patch({ [kind]: arr })
                }} />
              </td>
              <td className="num" style={{ width: 90 }}>¥{((d.price || 0) * it.qty).toFixed(2)}</td>
              <td style={{ width: 50, textAlign: 'right' }}>
                <button className="btn btn-xs btn-ghost" onClick={() => patch({ [kind]: draft[kind].filter((_, i) => i !== idx) })}>删</button>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table></div>
  )
  return (
    <div>
      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">治疗处置</span>
        <button className="btn btn-sm" onClick={openTreat}>添加处置</button>
      </div>
      {rows(draft.treatments, dicts.treatments, 'treatments', 'treatments')}
      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">卫生材料</span>
        <button className="btn btn-sm" onClick={openMaterial}>添加材料</button>
      </div>
      {rows(draft.materials, dicts.materials, 'materials', 'materials')}
      <div className="tiny muted">提交后处置与材料随病历传送至收费与执行科室。</div>
    </div>
  )
}

function ApplyTab({ draft, patch, dicts }) {
  const [item, setItem] = useState(dicts.examItems[0])
  const [part, setPart] = useState('')
  return (
    <div>
      <div className="small muted" style={{ marginBottom: 8 }}>检验申请（检体：全血）</div>
      <div className="flex gap6" style={{ flexWrap: 'wrap', marginBottom: 16 }}>
        {dicts.labItems.map((l) => {
          const on = draft.labs.includes(l.code)
          return (
            <button key={l.code} className={'btn btn-xs' + (on ? ' btn-primary' : '')} onClick={() => {
              patch({ labs: on ? draft.labs.filter((c) => c !== l.code) : [...draft.labs, l.code] })
            }}>{l.name}{on ? ' ✓' : ''}</button>
          )
        })}
      </div>

      <div className="small muted" style={{ marginBottom: 8 }}>检查申请（需注明检查部位）</div>
      <div className="flex gap6" style={{ flexWrap: 'wrap', marginBottom: 10 }}>
        <select className="select" style={{ width: 220 }} value={item} onChange={(e) => setItem(e.target.value)}>
          {dicts.examItems.map((x) => <option key={x} value={x}>{x}</option>)}
        </select>
        <input className="input" style={{ width: 170 }} placeholder="检查部位" value={part} onChange={(e) => setPart(e.target.value)} />
        <button className="btn btn-sm" onClick={() => {
          if (!part.trim()) return
          patch({ exams: [...draft.exams, { item, part: part.trim() }] }); setPart('')
        }}>添加检查</button>
      </div>
      {draft.exams.map((e, i) => (
        <div key={i} className="between" style={{ border: '1px solid var(--line)', borderRadius: 8, padding: '7px 10px', marginBottom: 6 }}>
          <span className="small"><b>{e.item}</b> · 部位 {e.part}</span>
          <button className="btn btn-xs btn-ghost" onClick={() => patch({ exams: draft.exams.filter((_, k) => k !== i) })}>移除</button>
        </div>
      ))}
      <div className="tiny muted" style={{ marginTop: 8 }}>提交后申请单自动传送至检验科 / 影像科队列（第三章条款 11）。</div>
    </div>
  )
}

function HistoryTab({ history, dicts, patient }) {
  const [code, setCode] = useState('L01')
  const [trend, setTrend] = useState(null)
  // 自己按当前患者拉历史：父组件的 history 可能来自上一次请求（竞态），
  // 这里以 patient.id 为准，切换患者即重新加载。
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(false)
  const [err, setErr] = useState('')

  useEffect(() => {
    if (!patient) return undefined
    let alive = true
    setLoading(true)
    setErr('')
    api.history(patient.id)
      .then((h) => { if (alive) setData(h) })
      .catch((e) => { if (alive) { setData(null); setErr(e.message) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [patient?.id])

  useEffect(() => {
    if (!data || !patient) return
    api.trend(patient.id, code).then(setTrend).catch(() => {})
  }, [code, data, patient?.id])

  if (!patient) return <div className="empty">请先选择患者</div>
  const h = data || history
  if (!h) {
    return (
      <div className="empty">
        {err ? `加载失败：${err}` : (loading ? '加载中…' : '暂无历史数据')}
      </div>
    )
  }
  const visits = h.visits || []
  const rxs = (h.prescriptions || []).slice().sort(
    (a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')))
  return (
    <div>
      <div className="small muted" style={{ marginBottom: 8 }}>历次就诊</div>
      {visits.length === 0 ? <div className="empty">暂无历史就诊</div> : (
        <div className="table-wrap"><table className="tbl" style={{ marginBottom: 16 }}>
          <thead><tr><th>日期</th><th>科室</th><th>诊断</th><th>费用</th><th>状态</th></tr></thead>
          <tbody>
            {visits.map((v) => (
              <tr key={v.id} style={v.status === '已作废' ? { opacity: .6 } : undefined}>
                <td className="num">{v.date}</td><td>{v.dept}</td>
                <td>{v.diagnosis}</td><td className="num">¥{v.total.toFixed(2)}</td>
                <td><span className={'tag ' + (v.status === '已作废' ? 'tag-danger' : 'tag-ok')}>{v.status}</span></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}

      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">历次处方（含已作废）</span>
        <span className="tiny muted">共 {rxs.length} 张</span>
      </div>
      {rxs.length === 0 ? <div className="empty">该患者暂无处方</div> : (
        <div className="table-wrap"><table className="tbl" style={{ marginBottom: 16 }}>
          <thead>
            <tr><th>开方时间</th><th>处方号</th><th>诊断</th><th>药品</th><th>金额</th><th>状态</th><th>作废信息</th></tr>
          </thead>
          <tbody>
            {rxs.map((r) => {
              const voided = r.status === '已作废'
              return (
                <tr key={r.id} style={voided ? { opacity: .62 } : undefined}>
                  <td className="num tiny">{r.createdAt || '—'}</td>
                  <td className="mono tiny">{r.id}</td>
                  <td className="small">{r.diagnosis || '—'}</td>
                  <td className="small">
                    {(r.items || []).length
                      ? r.items.map((i) => `${i.name}×${i.qty}`).join('、')
                      : '—'}
                  </td>
                  <td className="num">¥{(r.total || 0).toFixed(2)}</td>
                  <td><span className={'tag ' + (voided ? 'tag-danger' : 'tag-warn')}>{r.status}</span></td>
                  <td className="tiny muted">
                    {voided ? (
                      <>
                        <div>原因：{r.voidReason || '—'}</div>
                        <div>作废：{r.voidBy || '—'}　{r.voidAt || ''}</div>
                      </>
                    ) : '—'}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table></div>
      )}

      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">检验结果比较</span>
        <select className="select" style={{ width: 220 }} value={code} onChange={(e) => setCode(e.target.value)}>
          {dicts.labItems.map((l) => <option key={l.code} value={l.code}>{l.name}（{l.short}）</option>)}
        </select>
      </div>
      {!trend || trend.points.length === 0 ? <div className="muted small">该患者暂无此项目结果</div> : (
        <div>
          {trend.points.map((p, i) => {
            const over = p.v > trend.item.hi, low = p.v < trend.item.lo
            return (
              <div key={i} className="flex gap8" style={{ marginBottom: 6 }}>
                <span className="mono tiny muted" style={{ width: 84 }}>{p.date}</span>
                <span className={'bar ' + (over ? 'danger' : low ? 'warn' : '')} style={{ flex: 1 }}>
                  <i style={{ width: Math.max(10, Math.min(100, (p.v / (trend.item.hi * 1.6)) * 100)) + '%' }} />
                </span>
                <span className="mono small" style={{ width: 84, textAlign: 'right' }}>{p.v} {trend.item.unit}</span>
              </div>
            )
          })}
          <div className="tiny muted">参考范围 {trend.item.lo} - {trend.item.hi} {trend.item.unit}（{trend.points.length} 次记录）</div>
        </div>
      )}
    </div>
  )
}

function LockedCard({ locked, patient, onPrint, onVoid, isDoctor }) {
  const { visit, prescription, labs = [], exams = [] } = locked
  return (
    <div className="card">
      <div className="card-hd">
        <h3>本次就诊记录（已锁定）</h3>
        <span className="tag tag-ok">确认后不可更改</span>
      </div>
      <div className="card-bd">
        <div className="alert alert-ok">
          病历与处方已提交并锁定，已传送至<b>门诊收费</b>、<b>门诊药房</b>
          {labs.length ? '、检验科' : ''}{exams.length ? '、影像科' : ''}。
        </div>
        <div className="pt-info" style={{ gridTemplateColumns: 'repeat(3, 1fr)', marginTop: 10 }}>
          <div><div className="k">就诊号</div><span className="mono">{visit.id}</span></div>
          <div><div className="k">诊断</div>{visit.diagnosis}</div>
          <div><div className="k">费用合计</div><span className="mono">¥{visit.total.toFixed(2)}</span></div>
          <div><div className="k">处方号</div>{prescription ? <span className="mono">{prescription.id}</span> : '无药品处方'}</div>
          <div><div className="k">处方状态</div>{prescription ? <span className={'tag ' + (prescription.status === '待收费' ? 'tag-warn' : 'tag-danger')}>{prescription.status}</span> : '—'}</div>
          <div><div className="k">检验 / 检查</div>{labs.length} 份 / {exams.length} 份</div>
        </div>
        <div className="flex gap8" style={{ marginTop: 14, flexWrap: 'wrap' }}>
          <button className="btn btn-sm" onClick={() => onPrint('rx')}>打印处方</button>
          <button className="btn btn-sm" onClick={() => onPrint('record')}>打印病历</button>
          {isDoctor && prescription?.status === '待收费' && (
            <button className="btn btn-sm btn-danger" onClick={onVoid}>作废处方</button>
          )}
        </div>
        {prescription?.voidReason && <div className="alert alert-warn" style={{ marginTop: 10 }}>作废原因：{prescription.voidReason}</div>}
      </div>
    </div>
  )
}

function DrugPicker({ dicts, onPick, draft, sel, onStock }) {
  const [q, setQ] = useState('')
  // 库存必须实时取：字典是打开工作台时的快照，多医生同时开方时快照会过期，
  // 导致两人看到不同的库存。改用 /api/drugs/stock 每次实时查库。
  const [stockMap, setStockMap] = useState(null)
  const [stockAt, setStockAt] = useState('')
  useEffect(() => {
    let alive = true
    const load = () => api.drugStock().then((d) => {
      if (!alive) return
      const map = {}
      ;(d.drugs || []).forEach((x) => { map[x.code] = { stock: x.stock, expiry: x.expiry, expiryStatus: x.expiryStatus } })
      setStockMap(map)
      setStockAt(d.serverTime || '')
      onStock && onStock(Object.fromEntries(Object.entries(map).map(([k, v]) => [k, v.stock])))
    }).catch(() => {})
    load()
    // 弹窗开着时定期刷新，多人开方时也能看到最新库存
    const timer = setInterval(load, 5000)
    return () => { alive = false; clearInterval(timer) }
  }, [onStock])

  const usedMap = useMemo(() => {
    const m = {}
    ;(draft?.items || []).forEach((i) => { m[i.code] = (m[i.code] || 0) + (i.qty || 0) })
    return m
  }, [draft])

  const rows = dicts.drugs.filter((d) => !q || (d.name + d.generic + d.code + (d.trade || '')).toLowerCase().includes(q.toLowerCase()))
  const liveOf = (d) => {
    const info = stockMap && stockMap[d.code]
    return info ? info.stock : d.stock
  }
  const expiryOf = (d) => {
    const info = stockMap && stockMap[d.code]
    return info ? { expiry: info.expiry, status: info.expiryStatus } : { expiry: d.expiry, status: d.expiryStatus }
  }

  return (
    <div>
      <input className="input" placeholder="输入药品名 / 别名 / 编码…" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
      <div className="flex gap8" style={{ marginTop: 6, alignItems: 'center', flexWrap: 'wrap' }}>
        {sel && <span className="tiny muted">
          当前患者 {sel.name}　本单已开：{Object.keys(usedMap).length} 种
        </span>}
        <span className="tiny muted">
          库存实时更新{stockAt ? ` · ${stockAt.slice(11)}` : ''}
        </span>
        <span className="tiny muted">临期标黄 · 过期标红</span>
      </div>
      <div className="pick-list" style={{ marginTop: 10 }}>
        {rows.map((d) => {
          const stock = liveOf(d)
          const used = usedMap[d.code] || 0
          const remain = stock - used
          const short = remain <= 0
          const ex = expiryOf(d)
          const expired = ex.status === '过期'
          const near = ex.status === '临期'
          return (
            <button key={d.code} className="pick" onClick={() => onPick(d)}>
              <span style={{ flex: 1, minWidth: 0 }}>
                <span className="nm">{d.name} <span className="tag">{d.form}</span>{d.ins === '甲' && <span className="tag tag-ok">甲类</span>}</span>
                <span className="sub" style={{ display: 'block' }}>
                  {d.spec} · ¥{d.price.toFixed(2)} ·
                  <span className={short ? 'stock-out' : remain <= 5 ? 'stock-low' : 'stock-ok'}>
                    库存 {stock}{used ? `（本单已占 ${used}）` : ''}，剩余可开 {Math.max(0, remain)}
                  </span>
                  {ex.expiry && (
                    <span className={'expiry-chip ' + (expired ? 'expiry-expired' : near ? 'expiry-near' : '')}>
                      效期 {ex.expiry}{expired ? ' · 已过期' : near ? ' · 临期' : ''}
                    </span>
                  )}
                </span>
              </span>
            </button>
          )
        })}
        {rows.length === 0 && <div className="empty">无匹配药品</div>}
      </div>
    </div>
  )
}

function SaveTemplateModal({ onClose, onSave }) {
  const [name, setName] = useState('')
  return (
    <Modal title="保存为医嘱模板" width={460} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button>
        <button className="btn btn-primary" onClick={() => name.trim() && onSave(name.trim())}>保存</button></>}>
      <div className="field"><label>模板名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} autoFocus /></div>
    </Modal>
  )
}

function VoidModal({ modal, onClose }) {
  const [reason, setReason] = useState('')
  return (
    <Modal title={modal.title} width={460} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button>
        <button className="btn btn-danger" onClick={() => reason.trim() && modal.onOk(reason.trim())}>确认作废</button></>}>
      <div className="field"><label>作废原因</label>
        <textarea className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="如：患者要求换药 / 诊断调整" />
      </div>
    </Modal>
  )
}

function AuditModal({ onClose }) {
  const [rows, setRows] = useState([])
  const [who, setWho] = useState('')
  useEffect(() => { api.audit({ username: who }).then(setRows).catch(() => {}) }, [who])
  return (
    <Modal title="操作审计日志" width={880} onClose={onClose} footer={<button className="btn" onClick={onClose}>关闭</button>}>
      <div className="flex gap8" style={{ marginBottom: 10 }}>
        <select className="select" style={{ width: 160 }} value={who} onChange={(e) => setWho(e.target.value)}>
          <option value="">全部用户</option><option value="doctor">doctor</option><option value="admin">admin</option>
        </select>
        <span className="tiny muted">共 {rows.length} 条，按时间倒序</span>
      </div>
      <div style={{ maxHeight: 420, overflow: 'auto' }}>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>详情</th><th>IP</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id}>
                <td className="mono tiny">{r.time}</td>
                <td><div className="cell-main">{r.name}</div><div className="cell-sub">{r.username} · {r.role}</div></td>
                <td><span className={'tag ' + (/越权|失败/.test(r.action) ? 'tag-danger' : 'tag-brand')}>{r.action}</span></td>
                <td className="mono tiny">{r.objectId || '—'}<div className="cell-sub">{r.objectType}</div></td>
                <td className="small">{r.detail}</td>
                <td className="mono tiny">{r.ip}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      </div>
    </Modal>
  )
}

function ImportModal({ onClose, notify }) {
  const [file, setFile] = useState(null)
  const [encoding, setEncoding] = useState('utf-8')
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)

  async function run() {
    if (!file) return
    setBusy(true)
    try {
      const res = await api.importCsv(file, encoding)
      setResult(res)
      notify(`导入完成：成功 ${res.success} 条，失败 ${res.failed.length} 条`)
    } catch (e) {
      notify(e.message, 'danger')
    } finally { setBusy(false) }
  }

  return (
    <Modal title="药品批量导入（CSV）" width={720} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>关闭</button><button className="btn btn-primary" disabled={!file || busy} onClick={run}>{busy ? '导入中…' : '开始导入'}</button></>}>
      <div className="alert alert-info">列顺序：通用名,商品名,规格,剂型,单价,医保类别(甲/乙/自费),库存数量。错误行不影响合法行，同通用名同规格自动跳过。</div>
      <div className="flex gap8" style={{ margin: '10px 0' }}>
        <select className="select" style={{ width: 120 }} value={encoding} onChange={(e) => setEncoding(e.target.value)}>
          <option value="utf-8">UTF-8</option><option value="gbk">GBK</option>
        </select>
        <input type="file" accept=".csv,text/csv" onChange={(e) => setFile(e.target.files[0] || null)} />
      </div>
      {result && (
        <div>
          <div className="kpis" style={{ marginTop: 8 }}>
            <div className="kpi"><div className="l">成功入库</div><div className="v" style={{ color: 'var(--ok)' }}>{result.success}</div></div>
            <div className="kpi"><div className="l">失败行</div><div className="v" style={{ color: 'var(--danger)' }}>{result.failed.length}</div></div>
            <div className="kpi"><div className="l">重复跳过</div><div className="v" style={{ color: 'var(--warn)' }}>{result.duplicates.length}</div></div>
          </div>
          {result.failed.length > 0 && (
            <div className="table-wrap"><table className="tbl">
              <thead><tr><th>行号</th><th>原始内容</th><th>失败原因</th></tr></thead>
              <tbody>{result.failed.map((f) => <tr key={f.line}><td className="mono">{f.line}</td><td className="tiny">{f.raw}</td><td style={{ color: 'var(--danger)' }}>{f.reason}</td></tr>)}</tbody>
            </table></div>
          )}
        </div>
      )}
    </Modal>
  )
}

const ASSIST_QUICK = [
  '当前用药有什么相互作用风险？',
  '结合过敏史，哪些药不能用？',
  '建议补充哪些检查？',
  '复诊时重点问什么？',
]

function AssistantModal({ onClose, notify, sel }) {
  const [mode, setMode] = useState('case')          // case=问病历  guide=跨科建议
  const [text, setText] = useState('')
  const [log, setLog] = useState([])
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const [guide, setGuide] = useState(null)
  const listRef = useRef(null)

  useEffect(() => {
    api.aiStatus().then(setStatus).catch(() => setStatus({ enabled: false }))
  }, [])

  useEffect(() => {
    if (listRef.current) listRef.current.scrollTop = listRef.current.scrollHeight
  }, [log, busy])

  async function ask(input) {
    const question = String(input ?? text).trim()
    if (!question) return notify('请先输入问题', 'warn')
    setText('')
    setBusy(true)
    setLog((l) => [...l, { role: 'q', text: question }])
    try {
      const r = await api.assistant(question, sel?.id)
      setLog((l) => [...l, { role: 'a', text: r.answer, source: r.source, model: r.model }])
    } catch (e) {
      setLog((l) => [...l, { role: 'a', text: e.message, source: 'error' }])
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function guideRun() {
    if (!text.trim()) return notify('请先描述症状', 'warn')
    setBusy(true)
    try {
      setGuide(await api.triage(text))
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="AI 助手（大模型 · 只读辅助）" width={700} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>关闭</button>
        {mode === 'case'
          ? <button className="btn btn-primary" disabled={busy} onClick={() => ask()}>{busy ? '思考中…' : '发送'}</button>
          : <button className="btn btn-primary" disabled={busy} onClick={guideRun}>{busy ? '分析中…' : '开始导引'}</button>}</>}>
      <div className="alert alert-warn">
        <b>边界：</b>AI 只读患者资料、只做提示，不下诊断结论、不开处方、不给剂量医嘱；所有结论需医生判断。
      </div>

      <div className="fx-tabs">
        <button className={'fx-tab' + (mode === 'case' ? ' on' : '')} onClick={() => { setMode('case'); setGuide(null) }}>
          问病历<span>结合当前患者提问</span>
        </button>
        <button className={'fx-tab' + (mode === 'guide' ? ' on' : '')} onClick={() => { setMode('guide'); setLog([]) }}>
          跨科建议<span>评估转科/会诊/住院</span>
        </button>
      </div>

      <div className="flex gap8" style={{ alignItems: 'center', marginBottom: 8 }}>
        <span className={'tag ' + (status && status.enabled ? 'tag-ok' : 'tag-warn')}>
          {status === null ? '检测中…' : status.enabled ? `已接入 · ${status.model}` : '未开启智能增强 · 当前为内置规则'}
        </span>
        <span className="tiny muted">
          {mode === 'case'
            ? (sel ? `上下文：${sel.name}（${sel.sex} ${sel.age} 岁，${sel.dept}）` : '未选择患者：仅按通用医学常识回答')
            : '供医生判断是否需要转科、会诊或收入院；科室与紧急程度须经白名单校验'}
        </span>
      </div>

      {mode === 'case' ? (
        <>
          <div ref={listRef} style={{ maxHeight: 300, overflowY: 'auto', border: '1px solid var(--line-2)', borderRadius: 10, padding: 10, background: '#fbfdff' }}>
            {log.length === 0 && <div className="tiny muted">问点什么，例如「结合过敏史，哪些药不能用？」</div>}
            {log.map((m, i) => (
              <div key={i} style={{ marginBottom: 10 }}>
                <div className="tiny muted">{m.role === 'q' ? '医生提问' : `AI 回答 · ${SOURCE_LABEL[m.source] || 'AI 智能增强'}`}</div>
                <div className="small ink2" style={{ whiteSpace: 'pre-wrap', lineHeight: 1.8 }}>{m.text}</div>
              </div>
            ))}
            {busy && <div className="tiny muted">正在请求大模型…</div>}
          </div>

          <div className="flex gap6" style={{ marginTop: 8, flexWrap: 'wrap' }}>
            {ASSIST_QUICK.map((t) => (
              <button key={t} className="btn btn-xs" disabled={busy} onClick={() => ask(t)}>{t}</button>
            ))}
          </div>

          <textarea className="textarea" style={{ marginTop: 8 }} rows={3}
            placeholder="向 AI 提问，可结合当前选中的患者…（Ctrl+Enter 发送）"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); ask() } }} />
        </>
      ) : (
        <>
          <textarea className="textarea" rows={3}
            placeholder="描述患者症状，例如：肚子疼、发烧 38.5℃，伴恶心呕吐 2 天"
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); guideRun() } }} />
          <div className="flex gap6" style={{ marginTop: 8, flexWrap: 'wrap' }}>
            {['肚子疼、发烧', '胸闷心悸、出冷汗', '咳嗽咳痰一周', '小孩发热 39℃'].map((t) => (
              <button key={t} className="btn btn-xs" disabled={busy} onClick={() => setText(t)}>{t}</button>
            ))}
          </div>

          {guide && (
            <div style={{ marginTop: 14 }}>
              <div className="between">
                <div><div className="tiny muted">建议关注科室</div><div style={{ fontSize: 20, fontWeight: 700 }}>{guide.dept}</div></div>
                <span className={'tag ' + (guide.urgency === '急诊' ? 'tag-danger' : guide.urgency === '尽快' ? 'tag-warn' : 'tag-ok')}>
                  紧急程度：{guide.urgency}
                </span>
              </div>
              <p className="small ink2" style={{ marginTop: 10, lineHeight: 1.8 }}>{guide.notes}</p>
              {guide.reasons && guide.reasons.length > 0 && (
                <div style={{ marginTop: 8 }}>
                  <div className="tiny muted">判断依据</div>
                  <ul className="small ink2" style={{ margin: '4px 0 0 18px', lineHeight: 1.8 }}>
                    {guide.reasons.map((r, i) => <li key={i}>{r}</li>)}
                  </ul>
                </div>
              )}
              <div className="alert alert-warn" style={{ marginTop: 10 }}>
                该建议仅供医生判断是否需要<b>转科、会诊或收入院</b>使用；是否转科由接诊医生决定。
              </div>
              <div className="tiny muted">
                结果来源：{SOURCE_LABEL[guide.source] || '内置规则'}{guide.source === 'fallback' ? '（AI 暂不可用，已自动降级）' : ''}
              </div>
            </div>
          )}
        </>
      )}
    </Modal>
  )
}


const USER_DEPTS = ['内科', '心血管内科', '神经内科', '消化内科', '呼吸内科', '外科', '骨科',
  '儿科', '妇产科', '皮肤科', '眼科', '耳鼻喉科']
const ROLE_LABEL = { doctor: '医生', admin: '管理员' }
const EMPTY_USER = { username: '', name: '', role: 'doctor', dept: '内科', title: '', phone: '', password: '' }
const EMPTY_EDIT = { name: '', role: 'doctor', dept: '内科', title: '', phone: '' }

function UsersModal({ onClose, notify, me }) {
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const [issued, setIssued] = useState(null)
  const [panel, setPanel] = useState(null)          // { mode:'create' } | { mode:'edit', user }
  const [form, setForm] = useState(EMPTY_USER)
  const [editForm, setEditForm] = useState(EMPTY_EDIT)

  const load = () => api.users().then(setRows).catch((e) => notify(e.message, 'danger'))
  useEffect(() => { load() }, [])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))
  const setEdit = (k) => (e) => setEditForm((f) => ({ ...f, [k]: e.target.value }))

  function openCreate() {
    setForm(EMPTY_USER)
    setPanel({ mode: 'create' })
  }

  function openEdit(row) {
    setEditForm({ name: row.name, role: row.role, dept: row.dept || '内科',
      title: row.title || '', phone: row.phone || '' })
    setPanel({ mode: 'edit', user: row })
  }

  async function create() {
    if (!form.username.trim() || !form.name.trim()) return notify('账号与姓名不能为空', 'warn')
    setBusy(true)
    try {
      const res = await api.createUser(form)
      setIssued({ title: `账号已创建：${res.user.username}`, username: res.user.username, password: res.password })
      setPanel(null)
      load()
      notify('账号已创建，初始口令只显示一次')
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function saveEdit() {
    if (!editForm.name.trim()) return notify('姓名不能为空', 'warn')
    setBusy(true)
    try {
      await api.updateUser(panel.user.id, editForm)
      setPanel(null)
      load()
      notify('账号信息已更新')
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function toggleActive(row) {
    try {
      await api.updateUser(row.id, { active: !row.active })
      load()
      notify(row.active ? `已停用 ${row.username}` : `已启用 ${row.username}`)
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  async function resetPassword(row) {
    if (!window.confirm(`重置 ${row.username} 的登录口令？新口令只显示一次。`)) return
    try {
      const res = await api.resetUserPassword(row.id)
      setIssued({ title: `口令已重置：${res.username}`, username: res.username, password: res.password })
      load()
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  const isCreate = panel?.mode === 'create'

  return (
    <>
      <Modal title="账号发放与权限" width={820} onClose={onClose}
        footer={<>
          <button className="btn" onClick={onClose}>关闭</button>
          <button className="btn btn-primary" onClick={openCreate}>新建账号</button>
        </>}>
        <div className="alert alert-info">
          新建账号或重置口令后，初始口令<strong>只显示一次</strong>；账号资料可随时用「编辑」修改。
          患者若忘记口令，请在登录页使用「忘记口令」自助重置。
        </div>

        {issued && (
          <div className="alert alert-ok" style={{ display: 'block' }}>
            <b>{issued.title}</b>
            <div className="flex gap8" style={{ marginTop: 8, flexWrap: 'wrap' }}>
              <input className="input mono" style={{ maxWidth: 180 }} readOnly value={issued.username} />
              <input className="input mono" style={{ maxWidth: 220 }} readOnly value={issued.password}
                onFocus={(e) => e.target.select()} />
              <button className="btn btn-xs" onClick={() => setIssued(null)}>我已记录</button>
            </div>
            <div className="tiny muted" style={{ marginTop: 6 }}>口令未保存到任何地方，关闭后无法再查看，只能重新重置。</div>
          </div>
        )}

        <div className="table-wrap">
          <table className="tbl" style={{ width: '100%' }}>
            <thead>
              <tr>
                <th>账号</th><th>姓名</th><th>角色</th><th>科室</th><th>手机号</th><th>状态</th>
                <th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows === null && <tr><td colSpan={7} className="muted small">加载中…</td></tr>}
              {rows && rows.length === 0 && <tr><td colSpan={7} className="muted small">暂无账号</td></tr>}
              {(rows || []).map((r) => (
                <tr key={r.id}>
                  <td className="mono">
                    {r.username}
                    {r.id === me.id && <span className="tag" style={{ marginLeft: 6 }}>当前</span>}
                  </td>
                  <td>{r.name}</td>
                  <td><span className={'tag ' + (r.role === 'admin' ? 'tag-brand' : 'tag-ok')}>{ROLE_LABEL[r.role] || r.role}</span></td>
                  <td>{r.dept}{r.title ? ' · ' + r.title : ''}</td>
                  <td className="mono tiny">{r.phoneMasked || '未绑定'}</td>
                  <td><span className={'tag ' + (r.active ? 'tag-ok' : 'tag-danger')}>{r.active ? '启用' : '停用'}</span></td>
                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <button className="btn btn-xs" onClick={() => openEdit(r)}>编辑</button>
                    <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => resetPassword(r)}>重置口令</button>
                    <button className="btn btn-xs" style={{ marginLeft: 6 }}
                      disabled={r.id === me.id}
                      onClick={() => toggleActive(r)}>{r.active ? '停用' : '启用'}</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Modal>

      {panel && (
        <Modal
          title={isCreate ? '新建账号' : `编辑账号 · ${panel.user.username}`}
          width={560}
          onClose={() => setPanel(null)}
          footer={<>
            <button className="btn" onClick={() => setPanel(null)}>取消</button>
            <button className="btn btn-primary" disabled={busy}
              onClick={isCreate ? create : saveEdit}>
              {busy ? '保存中…' : isCreate ? '创建账号' : '保存修改'}
            </button>
          </>}>
          {isCreate ? (
            <>
              <div className="row2">
                <div className="field">
                  <label>登录账号</label>
                  <input className="input mono" value={form.username} onChange={set('username')} placeholder="如 zhangsan" />
                </div>
                <div className="field">
                  <label>姓名</label>
                  <input className="input" value={form.name} onChange={set('name')} placeholder="如 张三" />
                </div>
                <div className="field">
                  <label>角色</label>
                  <select className="input" value={form.role} onChange={set('role')}>
                    <option value="doctor">医生（可接诊开方）</option>
                    <option value="admin">管理员（只读 · 运维）</option>
                  </select>
                </div>
                <div className="field">
                  <label>科室</label>
                  <select className="input" value={form.dept} onChange={set('dept')}>
                    {USER_DEPTS.map((d) => <option key={d} value={d}>{d}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label>职称</label>
                  <input className="input" value={form.title} onChange={set('title')} placeholder="如 主治医师" />
                </div>
                <div className="field">
                  <label>手机号</label>
                  <input className="input mono" value={form.phone} onChange={set('phone')} placeholder="选填，用于自助重置" />
                </div>
                <div className="field span2">
                  <label>初始口令（留空自动生成）</label>
                  <input className="input mono" value={form.password} onChange={set('password')}
                    placeholder="至少 8 位，含字母与数字" />
                </div>
              </div>
              <p className="tiny muted" style={{ marginTop: 2 }}>登录账号创建后不可修改；口令只在创建成功后显示一次。</p>
            </>
          ) : (
            <>
              <div className="row2">
                <div className="field">
                  <label>姓名</label>
                  <input className="input" value={editForm.name} onChange={setEdit('name')} />
                </div>
                <div className="field">
                  <label>角色</label>
                  <select className="input" value={editForm.role} onChange={setEdit('role')}>
                    <option value="doctor">医生</option>
                    <option value="admin">管理员</option>
                  </select>
                </div>
                <div className="field">
                  <label>科室</label>
                  <select className="input" value={editForm.dept} onChange={setEdit('dept')}>
                    {USER_DEPTS.map((d) => <option key={d} value={d}>{d}</option>)}
                  </select>
                </div>
                <div className="field">
                  <label>职称</label>
                  <input className="input" value={editForm.title} onChange={setEdit('title')} placeholder="如 主任医师" />
                </div>
                <div className="field span2">
                  <label>手机号（留空表示解绑）</label>
                  <input className="input mono" value={editForm.phone} onChange={setEdit('phone')} placeholder="11 位手机号" />
                </div>
              </div>
              <p className="tiny muted" style={{ marginTop: 2 }}>
                登录账号不可修改；改角色或停用需保留至少一个启用的管理员。
              </p>
            </>
          )}
        </Modal>
      )}
    </>
  )
}

const ADMIT_DEPTS = ['内科', '心血管内科', '神经内科', '消化内科', '呼吸内科', '外科', '骨科',
  '儿科', '妇产科', '皮肤科', '眼科', '耳鼻喉科']

/* 收入院申请页签（规范第三条第 2、11 款） */
function AdmissionTab({ sel, notify, isDoctor, onPrint }) {
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({ toDept: '', ward: '', bed: '', reason: '', diagnosis: '', urgent: false })

  const load = () => {
    if (!sel) return
    api.admissions(sel.id).then(setRows).catch(() => setRows([]))
  }
  useEffect(() => { setRows(null); load() }, [sel?.id])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  async function submit() {
    if (!sel) return notify('请先选择患者', 'warn')
    if (!form.toDept.trim()) return notify('请选择拟收入院科室', 'warn')
    if (!form.reason.trim()) return notify('请填写收入院理由', 'warn')
    setBusy(true)
    try {
      await api.createAdmission({ ...form, patientId: sel.id })
      setForm({ toDept: '', ward: '', bed: '', reason: '', diagnosis: '', urgent: false })
      load()
      notify('收入院申请已提交，已传送至住院科')
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function cancel(a) {
    const reason = window.prompt(`取消收入院申请 ${a.id}，请填写原因：`, '')
    if (reason === null) return
    try {
      await api.cancelAdmission(a.id, reason)
      load()
      notify('收入院申请已取消')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  async function admit(a) {
    if (!window.confirm(`确认 ${a.patient} 已办理 ${a.toDept} 入院手续？`)) return
    try {
      await api.admitPatient(a.id)
      load()
      notify('已标记为办理入院')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  return (
    <div>
      <div className="alert alert-info">
        <b>规范依据：</b>第三章第 2 款「支持医生处理……收入院等诊疗活动」，第 11 款「自动向有关部门传送……收住院等诊疗信息」。
        申请提交后记录申请医生与时间，可打印住院证；如需撤销请填写取消原因。
      </div>

      {isDoctor && sel && (
        <div className="card" style={{ marginBottom: 12 }}>
          <div className="card-hd"><h3>新建收入院申请</h3>
            <span className="tiny muted">当前患者 {sel.name}（{sel.sex} {sel.age} 岁，{sel.dept}）</span>
          </div>
          <div className="card-bd">
            <div className="row2">
              <div className="field">
                <label>拟收入院科室 *</label>
                <select className="input" value={form.toDept} onChange={set('toDept')}>
                  <option value="">请选择…</option>
                  {ADMIT_DEPTS.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </div>
              <div className="field">
                <label>拟收入院病区</label>
                <input className="input" value={form.ward} onChange={set('ward')} placeholder="如 内科一病区" />
              </div>
              <div className="field">
                <label>床号</label>
                <input className="input" value={form.bed} onChange={set('bed')} placeholder="如 12-3" />
              </div>
              <div className="field">
                <label>入院诊断</label>
                <input className="input" value={form.diagnosis} onChange={set('diagnosis')} placeholder="如 急性支气管炎" />
              </div>
              <div className="field span2">
                <label>收入院理由 *</label>
                <textarea className="textarea" rows={2} value={form.reason} onChange={set('reason')}
                  placeholder="简述病情、需收入院的原因与初步处置意见" />
              </div>
            </div>
            <label className="flex gap6" style={{ fontSize: 12.5, marginTop: 4, cursor: 'pointer' }}>
              <input type="checkbox" checked={form.urgent} onChange={(e) => setForm((f) => ({ ...f, urgent: e.target.checked }))} />
              急症收入院（需优先安排床位）
            </label>
            <div className="flex gap8" style={{ marginTop: 8 }}>
              <button className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? '提交中…' : '提交收入院申请'}</button>
              <span className="tiny muted">提交后自动传送至住院科并留痕</span>
            </div>
          </div>
        </div>
      )}

      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">收入院申请记录</span>
        <span className="tiny muted">共 {rows ? rows.length : 0} 条</span>
      </div>
      {rows === null ? <div className="empty">加载中…</div>
        : rows.length === 0 ? <div className="empty">该患者暂无收入院申请</div> : (
          <div className="table-wrap"><table className="tbl">
            <thead>
              <tr>
                <th>申请时间</th><th>拟入科室</th><th>病区/床号</th><th>入院诊断</th>
                <th>状态</th><th>申请医生</th><th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((a) => (
                <tr key={a.id} style={a.status === '已取消' ? { opacity: .6 } : undefined}>
                  <td className="num tiny">{a.createdAt}</td>
                  <td>
                    {a.toDept}
                    {a.urgent && <span className="tag tag-danger" style={{ marginLeft: 6 }}>急</span>}
                  </td>
                  <td className="small">{a.ward || '—'}{a.bed ? ' / ' + a.bed : ''}</td>
                  <td className="small">{a.diagnosis || '—'}</td>
                  <td>
                    <span className={'tag ' + (a.status === '已入院' ? 'tag-ok' : a.status === '已取消' ? 'tag-danger' : 'tag-warn')}>
                      {a.status}
                    </span>
                  </td>
                  <td className="small">{a.doctor}</td>
                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <button className="btn btn-xs" onClick={() => onPrint(a)}>打印住院证</button>
                    {isDoctor && a.status === '待入院' && (
                      <>
                        <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => admit(a)}>办理入院</button>
                        <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => cancel(a)}>取消</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
    </div>
  )
}

const SURGERY_KINDS = ['一般手术', '择期手术', '急诊手术', '微创手术']
const ANES_KINDS = ['局麻', '全麻', '椎管内麻醉', '硬膜外麻醉', '表面麻醉']

/* 手术申请页签（规范第三条第 2、11 款） */
function SurgeryTab({ sel, notify, isDoctor, onPrint }) {
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({
    name: '', kind: '一般手术', part: '', preop: '', indication: '', plan: '', anes: '', elective: true,
  })

  const load = () => {
    if (!sel) return
    api.surgeries(sel.id).then(setRows).catch(() => setRows([]))
  }
  useEffect(() => { setRows(null); load() }, [sel?.id])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  async function submit() {
    if (!sel) return notify('请先选择患者', 'warn')
    if (!form.name.trim()) return notify('请填写拟施手术名称', 'warn')
    if (!form.indication.trim()) return notify('请填写手术指征', 'warn')
    setBusy(true)
    try {
      await api.createSurgery({ ...form, patientId: sel.id })
      setForm({ name: '', kind: '一般手术', part: '', preop: '', indication: '', plan: '', anes: '', elective: true })
      load()
      notify('手术申请已提交，已传送至手术室')
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function cancel(s) {
    const reason = window.prompt(`取消手术申请 ${s.id}，请填写原因：`, '')
    if (reason === null) return
    try {
      await api.cancelSurgery(s.id, reason)
      load()
      notify('手术申请已取消')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  async function schedule(s) {
    if (!window.confirm(`确认 ${s.patient} 的「${s.name}」已递交手术室排班？`)) return
    try {
      await api.scheduleSurgery(s.id)
      load()
      notify('已标记为已排班')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  return (
    <div>
      <div className="alert alert-info">
        <b>规范依据：</b>第三章第 2 款「支持医生处理……手术等诊疗活动」，第 11 款「自动向有关部门传送……手术等诊疗信息」。
        手术申请须由主治医师及以上开立；提交后传送至手术室，可打印手术申请单。
      </div>

      {isDoctor && sel && (
        <div className="card" style={{ marginBottom: 12 }}>
          <div className="card-hd"><h3>新建手术申请</h3>
            <span className="tiny muted">当前患者 {sel.name}（{sel.sex} {sel.age} 岁，{sel.dept}）</span>
          </div>
          <div className="card-bd">
            <div className="row2">
              <div className="field">
                <label>拟施手术名称 *</label>
                <input className="input" value={form.name} onChange={set('name')} placeholder="如 腹腔镜胆囊切除术" />
              </div>
              <div className="field">
                <label>手术类别</label>
                <select className="input" value={form.kind} onChange={set('kind')}>
                  {SURGERY_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </div>
              <div className="field">
                <label>手术部位</label>
                <input className="input" value={form.part} onChange={set('part')} placeholder="如 胆囊" />
              </div>
              <div className="field">
                <label>拟麻醉方式</label>
                <select className="input" value={form.anes} onChange={set('anes')}>
                  <option value="">请选择…</option>
                  {ANES_KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </div>
              <div className="field">
                <label>术前诊断</label>
                <input className="input" value={form.preop} onChange={set('preop')} placeholder="如 慢性胆囊炎伴急性发作" />
              </div>
              <div className="field">
                <label>拟施手术方式</label>
                <input className="input" value={form.plan} onChange={set('plan')} placeholder="如 腹腔镜下全切" />
              </div>
              <div className="field span2">
                <label>手术指征 *</label>
                <textarea className="textarea" rows={2} value={form.indication} onChange={set('indication')}
                  placeholder="简述手术指征与术前评估结论" />
              </div>
            </div>
            <label className="flex gap6" style={{ fontSize: 12.5, marginTop: 4, cursor: 'pointer' }}>
              <input type="checkbox" checked={form.elective} onChange={(e) => setForm((f) => ({ ...f, elective: e.target.checked }))} />
              择期手术（不勾选则为急诊手术，需优先安排）
            </label>
            <div className="flex gap8" style={{ marginTop: 8 }}>
              <button className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? '提交中…' : '提交手术申请'}</button>
              <span className="tiny muted">提交后自动传送至手术室并留痕</span>
            </div>
          </div>
        </div>
      )}

      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">手术申请记录</span>
        <span className="tiny muted">共 {rows ? rows.length : 0} 条</span>
      </div>
      {rows === null ? <div className="empty">加载中…</div>
        : rows.length === 0 ? <div className="empty">该患者暂无手术申请</div> : (
          <div className="table-wrap"><table className="tbl">
            <thead>
              <tr>
                <th>申请时间</th><th>拟施手术</th><th>部位</th><th>类别</th>
                <th>麻醉</th><th>状态</th><th>申请医生</th><th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((s) => (
                <tr key={s.id} style={s.status === '已取消' ? { opacity: .6 } : undefined}>
                  <td className="num tiny">{s.createdAt}</td>
                  <td className="small">{s.name}</td>
                  <td className="small">{s.part || '—'}</td>
                  <td>
                    {s.kind}
                    {!s.elective && <span className="tag tag-danger" style={{ marginLeft: 6 }}>急</span>}
                  </td>
                  <td className="small">{s.anes || '—'}</td>
                  <td>
                    <span className={'tag ' + (s.status === '已安排' ? 'tag-ok' : s.status === '已取消' ? 'tag-danger' : 'tag-warn')}>
                      {s.status}
                    </span>
                  </td>
                  <td className="small">{s.doctor}</td>
                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <button className="btn btn-xs" onClick={() => onPrint(s)}>打印申请单</button>
                    {isDoctor && s.status === '待排班' && (
                      <>
                        <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => schedule(s)}>排班</button>
                        <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => cancel(s)}>取消</button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
    </div>
  )
}

/* 转科申请页签（规范第三条第 2、11 款） */
function TransferTab({ sel, notify, isDoctor, user, onPrint }) {
  const [rows, setRows] = useState(null)
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState({ toDept: '', reason: '', diagnosis: '', note: '' })

  const load = () => {
    if (!sel) return
    api.transfers(sel.id).then(setRows).catch(() => setRows([]))
  }
  useEffect(() => { setRows(null); load() }, [sel?.id])

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }))

  async function submit() {
    if (!sel) return notify('请先选择患者', 'warn')
    if (!form.toDept.trim()) return notify('请选择转入科室', 'warn')
    if (!form.reason.trim()) return notify('请填写转科理由', 'warn')
    setBusy(true)
    try {
      await api.createTransfer({ ...form, patientId: sel.id })
      setForm({ toDept: '', reason: '', diagnosis: '', note: '' })
      load()
      notify('转科申请已提交，已传送至转入科室')
    } catch (e) {
      notify(e.message, 'danger')
    } finally {
      setBusy(false)
    }
  }

  async function cancel(t) {
    const reason = window.prompt(`取消转科申请 ${t.id}，请填写原因：`, '')
    if (reason === null) return
    try {
      await api.cancelTransfer(t.id, reason)
      load()
      notify('转科申请已取消')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  async function receive(t) {
    if (!window.confirm(`确认接收 ${t.patient}（${t.fromDept} → ${t.toDept}）并转入本科室接诊？`)) return
    try {
      await api.receiveTransfer(t.id)
      load()
      notify('已接收转科，患者转入本科室待诊队列')
    } catch (e) {
      notify(e.message, 'danger')
    }
  }

  return (
    <div>
      <div className="alert alert-info">
        <b>规范依据：</b>第三章第 2 款「支持医生处理……诊疗活动」、第 11 款「自动向有关部门传送……诊疗信息」。
        由接诊医生发起转科申请，传送至转入科室；转入科室医生接收后患者进入其待诊队列。
        转科申请须由主治医师及以上开立；如需撤销请填写取消原因。
      </div>

      {isDoctor && sel && (
        <div className="card" style={{ marginBottom: 12 }}>
          <div className="card-hd"><h3>新建转科申请</h3>
            <span className="tiny muted">当前患者 {sel.name}（{sel.sex} {sel.age} 岁，{sel.dept}）</span>
          </div>
          <div className="card-bd">
            <div className="row2">
              <div className="field">
                <label>转入科室 *</label>
                <select className="input" value={form.toDept} onChange={set('toDept')}>
                  <option value="">请选择…</option>
                  {ADMIT_DEPTS.map((d) => <option key={d} value={d}>{d}</option>)}
                </select>
              </div>
              <div className="field">
                <label>当前诊断</label>
                <input className="input" value={form.diagnosis} onChange={set('diagnosis')} placeholder="如 急性阑尾炎" />
              </div>
              <div className="field span2">
                <label>转科理由 *</label>
                <textarea className="textarea" rows={2} value={form.reason} onChange={set('reason')}
                  placeholder="简述病情、需转科的专科原因与初步处置意见" />
              </div>
              <div className="field span2">
                <label>补充说明</label>
                <textarea className="textarea" rows={2} value={form.note} onChange={set('note')}
                  placeholder="可填写需转入科室重点关注的检查结果、用药情况等（选填）" />
              </div>
            </div>
            <div className="flex gap8" style={{ marginTop: 8 }}>
              <button className="btn btn-primary" disabled={busy} onClick={submit}>{busy ? '提交中…' : '提交转科申请'}</button>
              <span className="tiny muted">提交后自动传送至转入科室并留痕</span>
            </div>
          </div>
        </div>
      )}

      <div className="between" style={{ marginBottom: 8 }}>
        <span className="small muted">转科申请记录</span>
        <span className="tiny muted">共 {rows ? rows.length : 0} 条</span>
      </div>
      {rows === null ? <div className="empty">加载中…</div>
        : rows.length === 0 ? <div className="empty">该患者暂无转科申请</div> : (
          <div className="table-wrap"><table className="tbl">
            <thead>
              <tr>
                <th>申请时间</th><th>转出科室</th><th>转入科室</th><th>当前诊断</th>
                <th>状态</th><th>申请医生</th><th style={{ textAlign: 'right' }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((t) => (
                <tr key={t.id} style={t.status === '已取消' ? { opacity: .6 } : undefined}>
                  <td className="num tiny">{t.createdAt}</td>
                  <td className="small">{t.fromDept || '—'}</td>
                  <td className="small">{t.toDept}</td>
                  <td className="small">{t.diagnosis || '—'}</td>
                  <td>
                    <span className={'tag ' + (t.status === '已接收' ? 'tag-ok' : t.status === '已取消' ? 'tag-danger' : 'tag-warn')}>
                      {t.status}
                    </span>
                  </td>
                  <td className="small">{t.doctor}</td>
                  <td style={{ textAlign: 'right', whiteSpace: 'nowrap' }}>
                    <button className="btn btn-xs" onClick={() => onPrint(t)}>打印申请单</button>
                    {isDoctor && t.status === '待接收' && user?.dept === t.toDept && (
                      <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => receive(t)}>接收</button>
                    )}
                    {isDoctor && t.status === '待接收' && (
                      <button className="btn btn-xs" style={{ marginLeft: 6 }} onClick={() => cancel(t)}>取消</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table></div>
        )}
    </div>
  )
}

/* 用药咨询（规范第三条第 3 款：药品剂量、相互作用、配伍禁忌、适应症等） */
function ConsultModal({ dicts, onClose }) {
  const [q, setQ] = useState('')
  const [code, setCode] = useState('')
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  // 库存与咨询信息都实时取，避免多人开方时看到过期数据
  const [live, setLive] = useState(null)
  const [stockAt, setStockAt] = useState('')

  useEffect(() => {
    let alive = true
    const load = () => api.drugStock().then((d) => {
      if (!alive) return
      setLive(d.drugs || [])
      setStockAt(d.serverTime || '')
    }).catch(() => {})
    load()
    const timer = setInterval(load, 5000)
    return () => { alive = false; clearInterval(timer) }
  }, [])

  const source = live && live.length ? live : (dicts?.drugs || [])
  const rows = source.filter((d) =>
    !q || (d.name + d.generic + d.code + (d.trade || '')).toLowerCase().includes(q.toLowerCase()))

  async function load(c) {
    if (!c) return
    setBusy(true); setErr(''); setCode(c)
    try {
      setData(await api.drugConsult(c))
    } catch (e) {
      setData(null); setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="用药咨询（药品信息与相互作用）" width={700} onClose={onClose}
      footer={<button className="btn" onClick={onClose}>关闭</button>}>
      <div className="alert alert-info">
        <b>规范依据：</b>第三章第 3 款「提供处方的自动监测和咨询功能：药品剂量、药品相互作用、配伍禁忌、适应症等」。
        以下内容取自药品字典与相互作用规则库，供开方前查阅。
      </div>

      <div className="flex gap8" style={{ marginBottom: 8 }}>
        <input className="input" placeholder="输入药品名 / 编码查询…" value={q}
          onChange={(e) => setQ(e.target.value)} autoFocus />
        <span className="tiny muted" style={{ whiteSpace: 'nowrap' }}>
          库存实时更新{stockAt ? ` · ${stockAt.slice(11)}` : ''}
        </span>
      </div>
      <div className="pick-list" style={{ maxHeight: 190, overflowY: 'auto' }}>
        {rows.slice(0, 40).map((d) => (
          <button key={d.code} className="pick" onClick={() => load(d.code)}>
            <span style={{ flex: 1, minWidth: 0 }}>
              <span className="nm">{d.name} <span className="tag">{d.form}</span>{d.ins === '甲' && <span className="tag tag-ok">甲类</span>}</span>
              <span className="sub" style={{ display: 'block' }}>{d.spec} · ¥{d.price.toFixed(2)} · 库存 {d.stock}</span>
            </span>
          </button>
        ))}
        {rows.length === 0 && <div className="empty">无匹配药品</div>}
      </div>

      {err && <div className="alert alert-danger" style={{ marginTop: 10 }}>{err}</div>}
      {busy && <div className="tiny muted" style={{ marginTop: 8 }}>查询中…</div>}

      {data && (
        <div style={{ marginTop: 14 }}>
          <div className="between">
            <div>
              <div style={{ fontSize: 17, fontWeight: 700 }}>{data.name}</div>
              <div className="tiny muted">{data.code} · {data.spec} · {data.form} · {data.unit}/盒</div>
            </div>
            <div style={{ textAlign: 'right' }}>
              <div className="mono" style={{ fontSize: 15 }}>¥{data.price.toFixed(2)}</div>
              <div className="tiny muted">{data.ins} 类 · 库存 {data.stock}</div>
            </div>
          </div>

          <div className="pt-info" style={{ marginTop: 10, gridTemplateColumns: 'repeat(2, 1fr)' }}>
            <div><div className="k">常规用法与剂量</div>{data.usage || '—'}{data.maxDose ? `（上限 ${data.maxDose} ${data.doseUnit}）` : ''}</div>
            <div><div className="k">功能与适应症</div>{data.indication || '—'}</div>
            <div><div className="k">不良反应</div>{data.contra || '—'}</div>
            <div><div className="k">禁忌症</div>{data.allergen ? `对${data.allergen}过敏者禁用` : '—'}</div>
          </div>

          {data.interactions.length > 0 && (
            <div style={{ marginTop: 12 }}>
              <div className="small muted" style={{ marginBottom: 6 }}>已知相互作用（{data.interactions.length}）</div>
              {data.interactions.map((it, i) => (
                <div key={i} className={'alert ' + (it.level === '禁忌' || it.level === '严重' ? 'alert-danger' : 'alert-warn')}>
                  <b>与 {it.with}</b>（{it.level}）：{it.note}
                </div>
              ))}
            </div>
          )}
          {data.interactions.length === 0 && (
            <div className="tiny muted" style={{ marginTop: 10 }}>规则库中未登记该药的已知相互作用</div>
          )}

          <div className="alert alert-warn" style={{ marginTop: 12 }}>{data.disclaimer}</div>
        </div>
      )}
    </Modal>
  )
}
