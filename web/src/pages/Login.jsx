import { useState } from 'react'
import { api, setToken } from '../api'

// 演示口令是否打进产物：
//   - 本地开发（import.meta.env.DEV）默认开启
//   - 生产构建默认关闭；演示部署可显式开启：VITE_DEMO_FILL=1 pnpm build
const DEMO_FILL = import.meta.env.DEV || import.meta.env.VITE_DEMO_FILL === '1'
const DEMO = [
  { u: 'doctor', p: DEMO_FILL ? 'Doctor@123' : '', name: '医生 · 陈志远' },
  { u: 'admin', p: DEMO_FILL ? 'Admin@123' : '', name: '管理员 · 王建国' },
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
        <div className="lb-orbit" aria-hidden><i /><i /><i /></div>
        <div className="lb-logo">
          <span className="mark">＋</span>
          <span>门诊医生工作站<small style={{ display: 'block', fontWeight: 400, fontSize: 10, letterSpacing: '.14em', color: 'var(--muted)' }}>HIS · OUTPATIENT</small></span>
        </div>
        <div className="lb-main">
          <h1>从接诊到处方<br /><span>一张病历走完</span></h1>
          <p>依据《医院信息系统基本功能规范》第三章实现：病历、ICD-10 诊断、处方、处置、材料、检验检查申请、合理用药审查、结果比较与打印传送。</p>
          <ul className="lb-list">
            <li><i>01</i> 医生开方 / 管理员只读，越权返回 403</li>
            <li><i>02</i> 口令 bcrypt 哈希，JWT 带角色与过期时间</li>
            <li><i>03</i> 金额服务端计算，提交事务化并锁定</li>
            <li><i>04</i> 操作审计留痕：人、时间、对象、IP</li>
          </ul>
          <div className="lb-badges">
            {['JWT + RBAC', '单事务提交', '五维用药审查', '全程审计', 'AI 分诊'].map((b) => (
              <span key={b}>{b}</span>
            ))}
          </div>
          <div className="lb-checks">
            <div><b>服务</b><span className="dot dot--ok" />在线</div>
            <div><b>口令</b><span>bcrypt · cost 12</span></div>
            <div><b>会话</b><span>JWT 8 小时过期</span></div>
            <div><b>数据</b><span>SQLite · 本地</span></div>
          </div>
        </div>
        <div className="lb-foot"><span>2026 秋季 · 医院信息系统实验</span><span className="mono">v3.0.0</span></div>
      </section>

      <section className="login-panel">
        <form className="login-card" onSubmit={submit}>
          <h2>账号登录</h2>
          <p className="sub">请使用医院统一账号登录，登录行为将被记录</p>
          <div className="field">
            <label htmlFor="u">用户名</label>
            <input id="u" className="input" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="doctor" />
          </div>
          <div className="field">
            <label htmlFor="p">密码</label>
            <input id="p" className="input" type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="请输入密码" />
          </div>
          {error && <div className="alert alert-danger" style={{ marginBottom: 10 }}>{error}</div>}
          <button className="btn btn-primary" style={{ width: '100%', height: 42 }} disabled={busy}>{busy ? '登录中…' : '登 录'}</button>

          <div className="demo">
            <div className="demo-title">演示账号（{DEMO_FILL ? '点击一键填入' : '点击填入用户名'}）</div>
            <div className="demo-grid">
              {DEMO.map((d) => (
                <button type="button" key={d.u} className="demo-item"
                  onClick={() => {
                    setUsername(d.u)
                    setPassword(d.p)
                    setError(d.p ? '' : '演示口令不随页面下发，请输入管理员提供的密码')
                  }}>
                  <b>{d.name}</b><span>{d.u}</span>
                </button>
              ))}
            </div>
            <p className="tiny muted" style={{ marginTop: 10, lineHeight: 1.7 }}>
              口令以 bcrypt 哈希存储，仓库与前端产物内均无明文；医生可接诊开方，管理员只读查阅。
            </p>
          </div>
        </form>
        <div className="lp-note">
          <span><i className="dot dot--ok" />服务在线</span>
          <span>登录失败 5 次锁定 15 分钟</span>
          <span className="mono">HIS · v3.0.0</span>
        </div>
      </section>
    </div>
  )
}
