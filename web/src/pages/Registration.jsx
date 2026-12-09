import { useCallback, useEffect, useMemo, useState } from 'react'
import { api } from '../api'
import Modal from '../components/Modal'

/* 挂号 / 排班号源 / 收费（核心实体：科室、排班号源、挂号单、收费单）。
   后端契约见 server/app/routers/registration.py。 */

const PERIOD = ['上午', '下午']
const PAY_METHODS = ['现金', '微信', '支付宝', '医保', '银行卡']

function fmtMoney(n) { return `¥${(Number(n) || 0).toFixed(2)}` }

export default function Registration({ user, onLogout, onBack }) {
  const isAdmin = user.role === 'admin'
  const [tab, setTab] = useState('register') // register 挂号 | charge 收费
  const [toast, setToast] = useState('')

  const notify = (text, tone = 'ok') => {
    setToast({ text, tone })
    setTimeout(() => setToast(''), 2800)
  }

  return (
    <div className="shell">
      <aside className="side">
        <div className="side-hd">
          <span className="mark">＋</span>
          <span>挂号收费<small>REGISTRATION · HIS</small></span>
        </div>
        <nav className="side-nav">
          <button className={'nav-item' + (tab === 'register' ? ' on' : '')} onClick={() => setTab('register')}>
            <span>▤</span><span className="label">挂号 / 号源</span>
          </button>
          <button className={'nav-item' + (tab === 'charge' ? ' on' : '')} onClick={() => setTab('charge')}>
            <span>¥</span><span className="label">收费 / 退费</span>
          </button>
        </nav>
        <div className="side-ft">
          <div className="user-chip">
            <span className="av">{user.name.slice(0, 1)}</span>
            <span className="meta" style={{ minWidth: 0 }}>
              <span className="nm" style={{ display: 'block' }}>{user.name}</span>
              <span className="rl">{user.role === 'doctor' ? '医生' : '管理员'} · {user.dept}</span>
            </span>
            <button className="btn btn-xs btn-ghost" style={{ marginLeft: 'auto' }} onClick={onLogout}>退出</button>
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="top">
          <div className="crumb">工作台 / <b>{tab === 'register' ? '挂号 / 号源' : '收费 / 退费'}</b></div>
          <div className="top-right">
            <span className="tag tag-brand">{isAdmin ? '管理员' : '医生'}</span>
            <span className="tag" style={{ fontFamily: 'var(--mono)' }}>v3.1.0</span>
            <button className="btn btn-xs btn-ghost" onClick={onBack}>返回工作台</button>
          </div>
        </header>

        <main className="view">
          {toast && <div className={'toast toast-' + (toast.tone === 'danger' ? 'danger' : 'ok')}>{toast.text}</div>}
          {tab === 'register' && <RegisterTab user={user} notify={notify} />}
          {tab === 'charge' && <ChargeTab user={user} notify={notify} />}
        </main>
      </div>
    </div>
  )
}

/* ============================================================ 挂号页 */
function RegisterTab({ user, notify }) {
  const isAdmin = user.role === 'admin'
  const [depts, setDepts] = useState([])
  const [schedules, setSchedules] = useState([])
  const [regs, setRegs] = useState([])
  const [patients, setPatients] = useState([])
  const [dateFilter, setDateFilter] = useState('')
  const [deptFilter, setDeptFilter] = useState('')
  const [modal, setModal] = useState(null)

  const load = useCallback(() => {
    Promise.all([api.departments(), api.schedules(), api.registrations(), api.patients()])
      .then(([d, s, r, p]) => { setDepts(d); setSchedules(s); setRegs(r); setPatients(p) })
      .catch((e) => notify(e.message, 'danger'))
  }, [notify])

  useEffect(() => { load() }, [load])

  const filtered = schedules.filter((s) =>
    (!dateFilter || s.date === dateFilter) && (!deptFilter || s.dept === deptFilter))

  const deptById = useMemo(() => {
    const m = {}; depts.forEach((d) => { m[d.id] = d }); return m
  }, [depts])

  const patientById = useMemo(() => {
    const m = {}; patients.forEach((p) => { m[p.id] = p }); return m
  }, [patients])

  return (
    <>
      <div className="page-hd">
        <div>
          <h1>挂号 / 排班号源</h1>
          <p>查看科室与医生排班，为患者挂号（自动扣减号源库存）；号源约满或停诊自动拦截。</p>
        </div>
      </div>

      {/* 科室目录 */}
      <div className="card">
        <div className="card-hd between">
          <b>科室目录（{depts.length}）</b>
          {isAdmin && <button className="btn btn-sm" onClick={() => setModal({ type: 'newDept' })}>＋ 新增科室</button>}
        </div>
        <div className="dept-grid">
          {depts.map((d) => (
            <div key={d.id} className="dept-chip">
              <span className="nm">{d.name}</span>
              <span className="sub">{d.location || '—'}</span>
            </div>
          ))}
          {depts.length === 0 && <div className="empty">暂无科室</div>}
        </div>
      </div>

      {/* 号源列表 */}
      <div className="card">
        <div className="card-hd between">
          <b>排班号源（{filtered.length}）</b>
          <div className="flex gap8" style={{ flexWrap: 'wrap' }}>
            <input className="input input-sm" type="date" value={dateFilter}
              onChange={(e) => setDateFilter(e.target.value)} />
            <select className="select select-sm" value={deptFilter} onChange={(e) => setDeptFilter(e.target.value)}>
              <option value="">全部科室</option>
              {depts.map((d) => <option key={d.id} value={d.name}>{d.name}</option>)}
            </select>
            {isAdmin && <button className="btn btn-sm" onClick={() => setModal({ type: 'newSchedule' })}>＋ 新增号源</button>}
          </div>
        </div>
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr><th>科室</th><th>医生</th><th>日期</th><th>时段</th><th>挂号费</th><th>号源</th><th>状态</th><th /></tr>
            </thead>
            <tbody>
              {filtered.map((s) => {
                const full = s.remaining <= 0
                const off = s.status !== '可挂号'
                return (
                  <tr key={s.id}>
                    <td>{s.dept}</td>
                    <td><div className="cell-main">{s.doctor}</div></td>
                    <td className="mono tiny">{s.date}</td>
                    <td>{s.period}</td>
                    <td>{fmtMoney(s.fee)}</td>
                    <td>
                      <span className={full ? 'stock-out' : s.remaining <= 5 ? 'stock-low' : 'stock-ok'}>
                        {s.remaining} / {s.total}
                      </span>
                    </td>
                    <td>
                      <span className={'tag ' + (off ? 'tag-danger' : 'tag-ok')}>{s.status}</span>
                    </td>
                    <td>
                      <button className="btn btn-xs" disabled={full || off}
                        onClick={() => setModal({ type: 'register', schedule: s })}>挂号</button>
                    </td>
                  </tr>
                )
              })}
              {filtered.length === 0 && <tr><td colSpan={8} className="empty">无号源</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {/* 挂号单列表 */}
      <div className="card">
        <div className="card-hd between">
          <b>挂号单（{regs.length}）</b>
        </div>
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr><th>患者</th><th>科室 / 医生</th><th>日期</th><th>序号</th><th>挂号费</th><th>支付</th><th>状态</th><th /></tr>
            </thead>
            <tbody>
              {regs.map((r) => (
                <tr key={r.id}>
                  <td><div className="cell-main">{r.patient}</div><div className="cell-sub mono">{r.patientId}</div></td>
                  <td>{r.dept} · {r.doctor}</td>
                  <td className="mono tiny">{r.date} {r.period}</td>
                  <td>{r.seq} 号</td>
                  <td>{fmtMoney(r.fee)}</td>
                  <td><span className={'tag ' + (r.payStatus === '已退费' ? 'tag-danger' : 'tag-ok')}>{r.payStatus}</span></td>
                  <td><span className="tag">{r.status}</span></td>
                  <td>
                    {(r.status === '待诊') && (
                      <button className="btn btn-xs btn-danger" onClick={() => setModal({ type: 'refundReg', reg: r })}>退号</button>
                    )}
                  </td>
                </tr>
              ))}
              {regs.length === 0 && <tr><td colSpan={8} className="empty">暂无挂号单</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {modal?.type === 'newDept' && <NewDeptModal onClose={() => setModal(null)} onDone={load} />}
      {modal?.type === 'newSchedule' && (
        <NewScheduleModal depts={depts} onClose={() => setModal(null)} onDone={load} />
      )}
      {modal?.type === 'register' && (
        <RegisterModal schedule={modal.schedule} patients={patients} deptById={deptById}
          onClose={() => setModal(null)} onDone={() => { load(); notify('挂号成功') }} />
      )}
      {modal?.type === 'refundReg' && (
        <RefundModal title="退号" target={modal.reg.patient + ' · ' + modal.reg.date + ' ' + modal.reg.period}
          onClose={() => setModal(null)} onOk={(reason) => api.refundRegistration(modal.reg.id, reason).then(() => { setModal(null); load(); notify('退号成功') }).catch((e) => notify(e.message, 'danger'))} />
      )}
    </>
  )
}

/* ============================================================ 收费页 */
function ChargeTab({ user, notify }) {
  const isAdmin = user.role === 'admin'
  const [pending, setPending] = useState([])
  const [charges, setCharges] = useState([])
  const [modal, setModal] = useState(null)

  const load = useCallback(() => {
    Promise.all([api.pendingPrescriptions(), api.charges()])
      .then(([p, c]) => { setPending(p); setCharges(c) })
      .catch((e) => notify(e.message, 'danger'))
  }, [notify])

  useEffect(() => { load() }, [load])

  return (
    <>
      <div className="page-hd">
        <div>
          <h1>收费 / 退费</h1>
          <p>对待收费处方生成收费单并锁定为已收费；退费仅管理员可操作，退费后处方回到待收费。</p>
        </div>
      </div>

      {/* 待收费处方 */}
      <div className="card">
        <div className="card-hd between">
          <b>待收费处方（{pending.length}）</b>
        </div>
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr><th>患者</th><th>诊断</th><th>开单医生</th><th>金额</th><th>时间</th><th /></tr>
            </thead>
            <tbody>
              {pending.map((r) => (
                <tr key={r.id}>
                  <td><div className="cell-main">{r.patient}</div><div className="cell-sub mono">{r.patientId}</div></td>
                  <td>{r.diagnosis || '—'}</td>
                  <td>{r.doctor}</td>
                  <td className="money">{fmtMoney(r.total)}</td>
                  <td className="mono tiny">{r.createdAt}</td>
                  <td>
                    <button className="btn btn-xs btn-primary" onClick={() => setModal({ type: 'charge', rx: r })}>收费</button>
                  </td>
                </tr>
              ))}
              {pending.length === 0 && <tr><td colSpan={6} className="empty">暂无待收费处方</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {/* 收费单列表 */}
      <div className="card">
        <div className="card-hd between">
          <b>收费单（{charges.length}）</b>
        </div>
        <div className="table-wrap">
          <table className="tbl">
            <thead>
              <tr><th>患者</th><th>金额</th><th>支付方式</th><th>收费员</th><th>状态</th><th>时间</th><th /></tr>
            </thead>
            <tbody>
              {charges.map((c) => (
                <tr key={c.id}>
                  <td><div className="cell-main">{c.patient}</div><div className="cell-sub mono">{c.patientId}</div></td>
                  <td className="money">{fmtMoney(c.total)}</td>
                  <td>{c.payMethod}</td>
                  <td>{c.cashier}</td>
                  <td><span className={'tag ' + (c.status === '已退费' ? 'tag-danger' : 'tag-ok')}>{c.status}</span></td>
                  <td className="mono tiny">{c.createdAt}</td>
                  <td>
                    {isAdmin && c.status === '已收费' && (
                      <button className="btn btn-xs btn-danger" onClick={() => setModal({ type: 'refundCharge', charge: c })}>退费</button>
                    )}
                  </td>
                </tr>
              ))}
              {charges.length === 0 && <tr><td colSpan={7} className="empty">暂无收费单</td></tr>}
            </tbody>
          </table>
        </div>
      </div>

      {modal?.type === 'charge' && (
        <ChargeModal rx={modal.rx} onClose={() => setModal(null)}
          onDone={() => { load(); notify('收费成功') }} />
      )}
      {modal?.type === 'refundCharge' && (
        <RefundModal title="退费" target={modal.charge.patient + ' · ' + fmtMoney(modal.charge.total)}
          onClose={() => setModal(null)} onOk={(reason) => api.refundCharge(modal.charge.id, reason).then(() => { setModal(null); load(); notify('退费成功') }).catch((e) => notify(e.message, 'danger'))} />
      )}
    </>
  )
}

/* ============================================================ 弹窗 */
function NewDeptModal({ onClose, onDone }) {
  const [name, setName] = useState('')
  const [location, setLocation] = useState('')
  const [intro, setIntro] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function submit() {
    if (!name.trim()) return setErr('请填写科室名称')
    setBusy(true); setErr('')
    try {
      await api.createDepartment({ name: name.trim(), location: location.trim(), intro: intro.trim() })
      onDone(); onClose()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal title="新增科室" width={460} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" disabled={busy} onClick={submit}>保存</button></>}>
      <div className="field"><label>科室名称</label><input className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="如 皮肤科" autoFocus /></div>
      <div className="field"><label>位置</label><input className="input" value={location} onChange={(e) => setLocation(e.target.value)} placeholder="如 门诊楼 4 层 C 区" /></div>
      <div className="field"><label>简介</label><textarea className="textarea" value={intro} onChange={(e) => setIntro(e.target.value)} placeholder="科室简介" /></div>
      {err && <div className="alert alert-danger">{err}</div>}
    </Modal>
  )
}

function NewScheduleModal({ depts, onClose, onDone }) {
  const doctors = useMemo(() => {
    // 后端 create_schedule 需要 doctor_id；这里从前端现有信息无法拿到医生 id，
    // 因此改为提示用户：号源由管理员在后端维护（见 registration.py）。
    // 为简化演示，本弹窗仅支持按科室+医生名创建，医生 id 需后端已存在。
    return []
  }, [])
  const [dept, setDept] = useState('')
  const [date, setDate] = useState('')
  const [period, setPeriod] = useState('上午')
  const [total, setTotal] = useState(20)
  const [fee, setFee] = useState(0)
  const [doctorName, setDoctorName] = useState('')
  const [doctorId, setDoctorId] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit() {
    if (!doctorId.trim()) return setErr('请填写医生账号 ID（如 U001 / doc_nei）')
    if (!date) return setErr('请选择日期')
    setBusy(true); setErr('')
    try {
      await api.createSchedule({
        doctor_id: doctorId.trim(), date, period, total: Number(total) || 20, fee: Number(fee) || 0, status: '可挂号',
      })
      onDone(); onClose()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal title="新增排班号源" width={480} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" disabled={busy} onClick={submit}>保存</button></>}>
      <div className="field"><label>医生账号 ID</label><input className="input mono" value={doctorId} onChange={(e) => setDoctorId(e.target.value)} placeholder="如 U001（内科 陈志远）" autoFocus /></div>
      <div className="flex gap8">
        <div className="field" style={{ flex: 1 }}><label>日期</label><input className="input" type="date" value={date} onChange={(e) => setDate(e.target.value)} /></div>
        <div className="field" style={{ flex: 1 }}><label>时段</label>
          <select className="select" value={period} onChange={(e) => setPeriod(e.target.value)}>
            {PERIOD.map((p) => <option key={p} value={p}>{p}</option>)}
          </select>
        </div>
      </div>
      <div className="flex gap8">
        <div className="field" style={{ flex: 1 }}><label>号源总量</label><input className="input" type="number" min={1} max={500} value={total} onChange={(e) => setTotal(e.target.value)} /></div>
        <div className="field" style={{ flex: 1 }}><label>挂号费（元）</label><input className="input" type="number" min={0} step={0.5} value={fee} onChange={(e) => setFee(e.target.value)} /></div>
      </div>
      <p className="tiny muted">医生账号需在后端已存在（user 表）；科室由该医生账号的 dept 字段决定。</p>
      {err && <div className="alert alert-danger">{err}</div>}
    </Modal>
  )
}

function RegisterModal({ schedule, patients, deptById, onClose, onDone }) {
  const [patientId, setPatientId] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function submit() {
    if (!patientId) return setErr('请选择患者')
    setBusy(true); setErr('')
    try {
      await api.createRegistration({ schedule_id: schedule.id, patient_id: patientId })
      onDone(); onClose()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal title="挂号" width={480} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" disabled={busy} onClick={submit}>确认挂号</button></>}>
      <div className="alert alert-info">
        {schedule.dept} · {schedule.doctor} · {schedule.date} {schedule.period} · 挂号费 {fmtMoney(schedule.fee)} · 剩余 {schedule.remaining} 号
      </div>
      <div className="field">
        <label>选择患者</label>
        <select className="select" value={patientId} onChange={(e) => setPatientId(e.target.value)}>
          <option value="">请选择患者</option>
          {patients.map((p) => <option key={p.id} value={p.id}>{p.name}（{p.id} · {p.dept || '—'}）</option>)}
        </select>
      </div>
      {err && <div className="alert alert-danger">{err}</div>}
    </Modal>
  )
}

function ChargeModal({ rx, onClose, onDone }) {
  const [method, setMethod] = useState('微信')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function submit() {
    setBusy(true); setErr('')
    try {
      await api.createCharge({ prescription_id: rx.id, pay_method: method })
      onDone(); onClose()
    } catch (e) { setErr(e.message) } finally { setBusy(false) }
  }
  return (
    <Modal title="收费" width={460} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-primary" disabled={busy} onClick={submit}>确认收费</button></>}>
      <div className="alert alert-info">
        患者 {rx.patient} · 金额 {fmtMoney(rx.total)} · 诊断 {rx.diagnosis || '—'}
      </div>
      <div className="field">
        <label>支付方式</label>
        <select className="select" value={method} onChange={(e) => setMethod(e.target.value)}>
          {PAY_METHODS.map((m) => <option key={m} value={m}>{m}</option>)}
        </select>
      </div>
      {rx.items && rx.items.length > 0 && (
        <div className="table-wrap" style={{ marginTop: 10 }}>
          <table className="tbl">
            <thead><tr><th>药品</th><th>数量</th><th>金额</th></tr></thead>
            <tbody>
              {rx.items.map((it, i) => (
                <tr key={i}><td>{it.name} · {it.spec}</td><td>{it.qty}</td><td>{fmtMoney(it.amount)}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {err && <div className="alert alert-danger">{err}</div>}
    </Modal>
  )
}

function RefundModal({ title, target, onClose, onOk }) {
  const [reason, setReason] = useState('')
  const [busy, setBusy] = useState(false)
  return (
    <Modal title={title} width={440} onClose={onClose}
      footer={<><button className="btn" onClick={onClose}>取消</button><button className="btn btn-danger" disabled={busy} onClick={async () => { setBusy(true); await onOk(reason.trim()); }}>确认</button></>}>
      <div className="alert alert-info">{target}</div>
      <div className="field"><label>原因</label><textarea className="textarea" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="如 患者取消就诊 / 重复收费" /></div>
    </Modal>
  )
}
