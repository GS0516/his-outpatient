import { useState } from 'react'
import { api, setToken } from '../api'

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
  ['金额核算', '按药品字典价自动计价'],
  ['用药审查', '过敏、相互作用、剂量、禁忌'],
  ['全程留痕', '人、时间、对象、来源'],
]

export default function Login({ onLogin, onHome }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setError('')
    if (!username || !password) { setError('请输入用户名与密码'); return }
    setBusy(true)
    try {
      const data = await api.login(username.trim(), password)
      setToken(data.token)
      onLogin(data)
    } catch (err) {
      if (err.status === 429 || err.status === 403) setError(err.message)
      else setError('用户名或密码错误')
      setPassword('')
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

            {error && <div className="alert alert-danger lp-err">{error}</div>}

            <button className="btn btn-primary lp-submit" disabled={busy}>{busy ? '登录中…' : '登 录'}</button>

            <div className="demo">
              <div className="demo-title">演示账号{DEMO_FILL ? '（点击一键填入）' : '（点击填入用户名）'}</div>
              <div className="demo-grid">
                {DEMO.map((d) => (
                  <button type="button" key={d.u} className="demo-item"
                    onClick={() => {
                      setUsername(d.u)
                      setPassword(d.p)
                      setError(d.p ? '' : '演示口令不随页面下发，请输入管理员提供的密码')
                    }}>
                    <b>{d.name}</b>
                    <span>{d.u} · {d.desc}</span>
                  </button>
                ))}
              </div>
              <p className="demo-note">医生可接诊开方，管理员只读查阅；账号与口令由系统管理员统一发放。</p>
            </div>
          </form>

          <div className="lp-note">
            <button type="button" className="link" onClick={onHome}>返回首页</button>
            <span className="dot-sep" />
            <span>门诊医生工作站 · v3.1.0</span>
          </div>
        </div>
      </section>
    </div>
  )
}
