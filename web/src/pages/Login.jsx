import { useEffect, useState } from 'react'
import { api, setToken } from '../api'
import Modal from '../components/Modal'

// 演示口令是否打进产物：
//   - 本地开发（import.meta.env.DEV）默认开启
//   - 生产构建默认关闭；演示部署可显式开启：VITE_DEMO_FILL=1 pnpm build
const DEMO_FILL = import.meta.env.DEV || import.meta.env.VITE_DEMO_FILL === '1'
const DEMO = [
  { u: 'doctor', p: DEMO_FILL ? 'Doctor@123' : '', name: '医生 · 陈志远', desc: '接诊 · 开方' },
  { u: 'admin', p: DEMO_FILL ? 'Admin@123' : '', name: '管理员 · 王建国', desc: '只读 · 运维' },
]

const POINTS = [
  ['医生开方', '管理员只读，越权操作被拦截'],
  ['金额核算', '按药品字典单价自动计价'],
  ['用药审查', '过敏、相互作用、剂量、禁忌'],
  ['全程留痕', '人、时间、对象、来源'],
]

export default function Login({ onLogin, onHome }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [busy, setBusy] = useState(false)
  const [showReset, setShowReset] = useState(false)
  const [deptAccounts, setDeptAccounts] = useState([])
  const [captchaId, setCaptchaId] = useState('')
  const [captchaSvg, setCaptchaSvg] = useState('')
  const [captchaCode, setCaptchaCode] = useState('')

  const refreshCaptcha = () => {
    api.getCaptcha()
      .then((r) => { setCaptchaId(r.captchaId); setCaptchaSvg(r.svg); setCaptchaCode('') })
      .catch(() => {})
  }

  useEffect(() => {
    api.demoAccounts().then(setDeptAccounts).catch(() => setDeptAccounts([]))
    refreshCaptcha()
  }, [])

  async function submit(e) {
    e.preventDefault()
    setError('')
    setNotice('')
    if (!username || !password) { setError('请输入用户名与密码'); return }
    if (!captchaCode.trim()) { setError('请输入验证码'); return }
    setBusy(true)
    try {
      const data = await api.login(username.trim(), password, captchaId, captchaCode.trim())
      setToken(data.token)
      onLogin(data)
    } catch (err) {
      if (err.status === 429 || err.status === 403) setError(err.message)
      else setError(err.message || '用户名或密码错误')
      setPassword('')
      setCaptchaCode('')
      refreshCaptcha()
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-wrap">
      <section className="login-brand">
        <div className="lb-orbit" aria-hidden>
          <span className="lb-blob lb-blob--a" />
          <span className="lb-blob lb-blob--b" />
          <span className="lb-blob lb-blob--c" />
          <span className="lb-ring-wrap lb-ring-wrap--1">
            <span className="lb-ring lb-ring--1"><i className="lb-ring__dot" /></span>
          </span>
          <span className="lb-ring-wrap lb-ring-wrap--2">
            <span className="lb-ring lb-ring--2"><i className="lb-ring__dot" /></span>
          </span>
          <span className="lb-ring-wrap lb-ring-wrap--3">
            <span className="lb-ring lb-ring--3" />
          </span>
          <span className="lb-beam" />
        </div>

        <header className="lb-logo">
          <span className="mark">＋</span>
          <span>门诊医生工作站<small>HIS · OUTPATIENT</small></span>
        </header>

        <div className="lb-body">
          <p className="lb-eyebrow">依据《医院信息系统基本功能规范》第三章</p>
          <h1>从接诊到处方<br /><span>一张病历走完</span></h1>
          <p className="lb-lead">
            病历、诊断、处方、处置、材料、检验检查申请与文书打印，一次录入全程流转；
            提交即锁定，修改须走作废流程。
          </p>
          <ul className="lb-feats">
            {POINTS.map(([t, d]) => (
              <li key={t}><b>{t}</b><span>{d}</span></li>
            ))}
          </ul>
        </div>

        <div className="lb-meta">
          <span><i className="dot dot--ok" />服务在线</span>
          <span>账号由系统管理员发放</span>
          <span>登录失败 5 次锁定 15 分钟</span>
        </div>

        <div className="lb-foot">
          <span>2026 秋季 · 医院信息系统实验</span>
          <span className="mono">v3.1.0</span>
        </div>
      </section>

      <section className="login-panel">
        <div className="lp-stack">
          <form className="login-card" onSubmit={submit}>
            <div className="lp-head">
              <h2>账号登录</h2>
              <p className="sub">使用医院统一账号，登录行为将被记录</p>
            </div>

            <div className="field">
              <label htmlFor="u">用户名</label>
              <input id="u" className="input" autoComplete="username" value={username}
                onChange={(e) => setUsername(e.target.value)} placeholder="请输入用户名" />
            </div>
            <div className="field">
              <label htmlFor="p">密码</label>
              <input id="p" className="input" type="password" autoComplete="current-password" value={password}
                onChange={(e) => setPassword(e.target.value)} placeholder="请输入密码" />
            </div>
            <div className="field">
              <label htmlFor="c">验证码</label>
              <div className="captcha-row">
                <input id="c" className="input captcha-input" value={captchaCode}
                  onChange={(e) => setCaptchaCode(e.target.value.toUpperCase())}
                  placeholder="请输入验证码" maxLength={4} autoComplete="off" />
                <button type="button" className="captcha-img" title="点击刷新验证码" onClick={refreshCaptcha}>
                  {captchaSvg ? <img src={captchaSvg} alt="验证码" /> : <span className="captcha-loading">加载中</span>}
                </button>
              </div>
            </div>

            {error && <div className="alert alert-danger lp-err">{error}</div>}
            {notice && <div className="alert alert-ok lp-err">{notice}</div>}

            <button className="btn btn-primary lp-submit" disabled={busy}>{busy ? '登录中…' : '登 录'}</button>

            <div className="lp-links">
              <button type="button" className="link" onClick={() => setShowReset(true)}>
                忘记口令 / 修改口令
              </button>
              <span className="dot-sep" />
              <span className="tiny muted">需绑定手机验证码</span>
            </div>

            <div className="demo">
              <div className="demo-title">演示账号（点击一键填入）</div>
              <div className="demo-grid">
                {DEMO.map((d) => (
                  <button type="button" key={d.u} className="demo-item"
                    onClick={() => {
                      setUsername(d.u)
                      setPassword(d.p)
                      setError('')
                    }}>
                    <b>{d.name}</b>
                    <span>{d.u} · {d.desc}</span>
                  </button>
                ))}
              </div>

              {deptAccounts.length > 0 && (
                <>
                  <div className="demo-title" style={{ marginTop: 14 }}>
                    各科室医生（点击一键填入，登录后只看到本科室患者）
                  </div>
                  <div className="demo-grid demo-grid--dept">
                    {deptAccounts.map((d) => (
                      <button type="button" key={d.username} className="demo-item"
                        onClick={() => {
                          setUsername(d.username)
                          setPassword(DEMO_FILL ? 'Doctor@123' : '')
                          setError('')
                        }}>
                        <b>{d.dept}</b>
                        <span>{d.name} · {d.username}</span>
                      </button>
                    ))}
                  </div>
                </>
              )}

              <p className="demo-note">
                各科室医生账号相互隔离：只可见本科室患者，跨科室读写一律拒绝。
              </p>
            </div>
          </form>

          <div className="lp-note">
            <button type="button" className="link" onClick={onHome}>返回首页</button>
            <span className="dot-sep" />
            <span>门诊医生工作站 · v3.1.0</span>
          </div>
        </div>
      </section>

      {showReset && (
        <ResetModal
          initialUsername={username}
          onClose={() => setShowReset(false)}
          onDone={(r) => {
            setShowReset(false)
            setUsername(r.username)
            setPassword('')
            setError('')
            setNotice(`口令已更新（${r.verifiedBy}验证），请用新口令登录`)
          }}
        />
      )}
    </div>
  )
}

function ResetModal({ onClose, onDone, initialUsername }) {
  const [username, setUsername] = useState(initialUsername || '')
  const [code, setCode] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [hint, setHint] = useState('')
  const [info, setInfo] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [cool, setCool] = useState(0)

  useEffect(() => {
    if (!cool) return undefined
    const t = setTimeout(() => setCool((c) => c - 1), 1000)
    return () => clearTimeout(t)
  }, [cool])

  async function sendCode() {
    setErr('')
    if (!username.trim()) return setErr('请先填写登录账号')
    setBusy(true)
    try {
      const r = await api.resetCode(username.trim())
      setHint(r.hint || '')
      if (r.demoCode) {
        // 演示模式（未接短信网关）：用浏览器原生弹窗把验证码提示出来，并自动填入
        window.alert(
          `【演示模式】验证码：${r.demoCode}\n\n` +
          `正式环境会把这条验证码发送到绑定手机 ${r.hint || '（未绑定）'}，页面不会显示。`
        )
        setCode(r.demoCode)
        setInfo('')
      } else {
        setInfo(r.message || '验证码已发送')
      }
      setCool(60)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function submit(e) {
    e.preventDefault()
    setErr('')
    if (!username.trim()) return setErr('请填写登录账号')
    if (!code.trim()) return setErr('请先获取并填写短信验证码')
    if (pw.length < 8) return setErr('新口令至少 8 位')
    if (pw !== pw2) return setErr('两次输入的新口令不一致')
    setBusy(true)
    try {
      const r = await api.selfReset({
        username: username.trim(),
        password: pw,
        smsCode: code.trim(),
      })
      onDone(r)
    } catch (e2) {
      setErr(e2.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="忘记口令 / 修改口令" width={460} onClose={onClose}
      footer={<>
        <button className="btn" onClick={onClose}>取消</button>
        <button className="btn btn-primary" disabled={busy} onClick={submit}>
          {busy ? '提交中…' : '确认重置'}
        </button>
      </>}>
      <div className="alert alert-info">
        为确认是本人操作，重置口令需要<strong>绑定手机号收到的验证码</strong>。
        没绑定手机号或收不到验证码，请联系系统管理员在「账号发放」中处理。
      </div>

      <div className="field">
        <label>登录账号</label>
        <input className="input mono" value={username} onChange={(e) => setUsername(e.target.value)}
          placeholder="如 doctor" autoComplete="username" />
      </div>

      <div className="field">
        <label>短信验证码{hint ? `（发送至 ${hint}）` : ''}</label>
        <div className="flex gap8">
          <input className="input mono" value={code} onChange={(e) => setCode(e.target.value)}
            placeholder="6 位数字" maxLength={6} inputMode="numeric" />
          <button type="button" className="btn" disabled={busy || cool > 0} onClick={sendCode}
            style={{ whiteSpace: 'nowrap' }}>
            {cool > 0 ? `${cool}s 后重发` : '获取验证码'}
          </button>
        </div>
      </div>

      {info && <div className="alert alert-ok" style={{ marginBottom: 10 }}>{info}</div>}

      <div className="field">
        <label>新口令</label>
        <input className="input" type="password" value={pw} onChange={(e) => setPw(e.target.value)}
          placeholder="至少 8 位，需含字母与数字" autoComplete="new-password" />
      </div>
      <div className="field">
        <label>确认新口令</label>
        <input className="input" type="password" value={pw2} onChange={(e) => setPw2(e.target.value)}
          placeholder="再输入一次" autoComplete="new-password" />
      </div>

      {err && <div className="alert alert-danger" style={{ marginBottom: 4 }}>{err}</div>}
      <p className="tiny muted" style={{ lineHeight: 1.7 }}>
        重置后旧口令立即失效；同一来源 10 分钟内最多尝试 10 次。
      </p>
    </Modal>
  )
}
