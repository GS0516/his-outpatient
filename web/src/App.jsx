import { useEffect, useState } from 'react'
import Home from './pages/Home'
import Login from './pages/Login'
import Workstation from './pages/Workstation'
import Registration from './pages/Registration'
import { api, getToken, setToken } from './api'
import { CursorFX, usePageFX } from './fx'

const current = () => (location.hash.replace(/^#\/?/, '') || '')

export default function App() {
  const [user, setUser] = useState(null)
  const [route, setRoute] = useState(current())
  const [booting, setBooting] = useState(!!getToken())

  usePageFX()

  useEffect(() => {
    const onHash = () => setRoute(current())
    window.addEventListener('hashchange', onHash)
    return () => window.removeEventListener('hashchange', onHash)
  }, [])

  useEffect(() => {
    if (!getToken()) { setBooting(false); return }
    api.me()
      .then(setUser)
      .catch(() => { setToken(''); setUser(null) })
      .finally(() => setBooting(false))
  }, [])

  /* 已登录访问登录页 → 工作台 */
  useEffect(() => {
    if (route === 'login' && user) location.hash = '#/app'
  }, [route, user])

  /* 未登录访问工作台 → 登录页 */
  useEffect(() => {
    if (route === 'app' && !user && !booting) location.hash = '#/login'
  }, [route, user, booting])

  let view
  if (booting) {
    view = (
      <div className="boot">
        <div className="boot-card">
          <span className="boot-ring" />
          <b>正在验证登录状态…</b>
          <small>正在加载会话与角色信息</small>
        </div>
      </div>
    )
  } else if (route === 'login') {
    view = (
      <Login
        onLogin={(data) => {
          setToken(data.token)
          setUser(data.user)
          location.hash = '#/app'
        }}
        onHome={() => { location.hash = '#/' }}
      />
    )
  } else if (route === 'app') {
    view = user ? (
      <Workstation
        user={user}
        onLogout={() => { setToken(''); setUser(null); location.hash = '#/' }}
      />
    ) : (
      <div className="boot">
        <div className="boot-card">
          <span className="boot-ring" />
          <b>正在跳转登录…</b>
          <small>未检测到有效会话</small>
        </div>
      </div>
    )
  } else if (route === 'reg') {
    view = user ? (
      <Registration
        user={user}
        onLogout={() => { setToken(''); setUser(null); location.hash = '#/' }}
        onBack={() => { location.hash = '#/app' }}
      />
    ) : (
      <div className="boot">
        <div className="boot-card">
          <span className="boot-ring" />
          <b>正在跳转登录…</b>
          <small>未检测到有效会话</small>
        </div>
      </div>
    )
  } else {
    view = <Home user={user} onStart={() => { location.hash = user ? '#/app' : '#/login' }} />
  }

  return (
    <>
      <CursorFX />
      {view}
    </>
  )
}
