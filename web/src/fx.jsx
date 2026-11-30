/* 全局指针特效：自定义光标companion、聚光、涟漪、卡片倾斜、磁吸、滚动进度。
   只在精细指针设备启用；触屏与 prefers-reduced-motion 直接跳过。 */
import { useEffect, useRef } from 'react'

const FINE = '(pointer: fine)'
const REDUCED = '(prefers-reduced-motion: reduce)'

const INTERACTIVE = [
  'a', 'button', 'summary', 'label', '[role="button"]', '[onclick]',
  '.btn', '.nav-item', '.tab', '.q-item', '.demo-item', '.tag',
  '.hp-links button', '.hp-feat', '.hp-step', '.kpi', '.pick-item',
].join(',')

const TEXTY = 'input,textarea,select,.input,.textarea'
const TILT = '.hp-card,.hp-feat,.hp-step,.hp-quote,.kpi,.pt-card,.hp-role,.hp-code'
const MAGNET = '.btn-primary,.hp-nav-cta .btn,.hp-actions .btn'

export function CursorFX() {
  const ringRef = useRef(null)
  const dotRef = useRef(null)
  const glowRef = useRef(null)
  const hostRef = useRef(null)

  useEffect(() => {
    const fine = window.matchMedia(FINE).matches
    const reduced = window.matchMedia(REDUCED).matches
    if (!fine || reduced) return undefined

    const ring = ringRef.current
    const dot = dotRef.current
    const glow = glowRef.current
    const host = hostRef.current
    if (!ring || !dot || !glow || !host) return undefined

    let rx = -100, ry = -100, dx = -100, dy = -100, gx = -100, gy = -100
    let tx = -100, ty = -100
    let raf = 0
    let hoverEl = null
    let tiltEl = null
    let magnetEl = null

    const onMove = (e) => {
      tx = e.clientX
      ty = e.clientY
      document.documentElement.style.setProperty('--fx-px', `${tx}px`)
      document.documentElement.style.setProperty('--fx-py', `${ty}px`)
      applyTilt(e)
      applyMagnet(e)
    }

    function applyTilt(e) {
      const el = e.target instanceof Element ? e.target.closest(TILT) : null
      if (tiltEl && tiltEl !== el) {
        tiltEl.classList.remove('is-tilting')
        tiltEl.style.transform = ''
        tiltEl = null
      }
      if (!el) return
      const r = el.getBoundingClientRect()
      const px = (e.clientX - r.left) / r.width - 0.5
      const py = (e.clientY - r.top) / r.height - 0.5
      el.classList.add('is-tilting')
      el.style.transform =
        `perspective(900px) rotateX(${(-py * 5).toFixed(2)}deg) rotateY(${(px * 6).toFixed(2)}deg) translateY(-2px)`
      el.style.setProperty('--fx-mx', `${((px + 0.5) * 100).toFixed(1)}%`)
      el.style.setProperty('--fx-my', `${((py + 0.5) * 100).toFixed(1)}%`)
      tiltEl = el
    }

    function applyMagnet(e) {
      const el = e.target instanceof Element ? e.target.closest(MAGNET) : null
      if (magnetEl && magnetEl !== el) {
        magnetEl.style.transform = ''
        magnetEl = null
      }
      if (!el) return
      const r = el.getBoundingClientRect()
      const ox = (e.clientX - (r.left + r.width / 2)) * 0.12
      const oy = (e.clientY - (r.top + r.height / 2)) * 0.16
      el.style.transform = `translate(${Math.max(-5, Math.min(5, ox)).toFixed(1)}px, ${Math.max(-4, Math.min(4, oy)).toFixed(1)}px)`
      magnetEl = el
    }

    const onOver = (e) => {
      const el = e.target instanceof Element ? e.target.closest(INTERACTIVE) : null
      if (el === hoverEl) return
      hoverEl = el
      host.classList.toggle('is-hover', !!el)
      host.classList.toggle('is-text', !!(e.target instanceof Element && e.target.closest(TEXTY)))
    }
    const onDown = () => host.classList.add('is-down')
    const onUp = () => host.classList.remove('is-down')
    const onLeave = () => {
      tx = -200; ty = -200
      host.style.opacity = '0'
    }
    const onEnter = () => { host.style.opacity = '1' }

    const loop = () => {
      rx += (tx - rx) * 0.22
      ry += (ty - ry) * 0.22
      dx += (tx - dx) * 0.45
      dy += (ty - dy) * 0.45
      gx += (tx - gx) * 0.08
      gy += (ty - gy) * 0.08
      ring.style.transform = `translate3d(${rx.toFixed(2)}px, ${ry.toFixed(2)}px, 0)`
      dot.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(2)}px, 0)`
      glow.style.transform = `translate3d(${gx.toFixed(2)}px, ${gy.toFixed(2)}px, 0)`
      raf = requestAnimationFrame(loop)
    }
    raf = requestAnimationFrame(loop)

    window.addEventListener('pointermove', onMove, { passive: true })
    window.addEventListener('pointerover', onOver, { passive: true })
    window.addEventListener('pointerdown', onDown, { passive: true })
    window.addEventListener('pointerup', onUp, { passive: true })
    document.addEventListener('mouseleave', onLeave)
    document.addEventListener('mouseenter', onEnter)

    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('pointermove', onMove)
      window.removeEventListener('pointerover', onOver)
      window.removeEventListener('pointerdown', onDown)
      window.removeEventListener('pointerup', onUp)
      document.removeEventListener('mouseleave', onLeave)
      document.removeEventListener('mouseenter', onEnter)
      if (tiltEl) tiltEl.style.transform = ''
      if (magnetEl) magnetEl.style.transform = ''
    }
  }, [])

  return (
    <>
      <div className="fx-spot" aria-hidden />
      <div className="fx-cursor" ref={hostRef} aria-hidden>
        <div className="fx-cursor__glow" ref={glowRef} />
        <div className="fx-cursor__ring" ref={ringRef} />
        <div className="fx-cursor__dot" ref={dotRef} />
      </div>
    </>
  )
}

/* 涟漪 + 滚动进度：一次性安装，卸载时移除。 */
export function usePageFX() {
  useEffect(() => {
    if (!window.matchMedia(FINE).matches) return undefined

    const onDown = (e) => {
      const el = e.target instanceof Element ? e.target.closest('button,.btn,.demo-item,.q-item,.hp-feat') : null
      if (!el) return
      const style = getComputedStyle(el)
      if (style.position === 'static') el.style.position = 'relative'
      el.style.overflow = 'hidden'
      const r = el.getBoundingClientRect()
      const size = Math.max(r.width, r.height)
      const span = document.createElement('span')
      span.className = 'fx-ripple'
      span.style.width = span.style.height = `${size}px`
      span.style.left = `${e.clientX - r.left - size / 2}px`
      span.style.top = `${e.clientY - r.top - size / 2}px`
      el.appendChild(span)
      window.setTimeout(() => span.remove(), 640)
    }

    const bar = document.createElement('div')
    bar.className = 'fx-progress'
    document.body.appendChild(bar)
    const onScroll = () => {
      const h = document.documentElement.scrollHeight - window.innerHeight
      bar.style.width = `${h > 0 ? Math.min(100, (window.scrollY / h) * 100) : 0}%`
    }

    window.addEventListener('pointerdown', onDown, { passive: true })
    window.addEventListener('scroll', onScroll, { passive: true })
    onScroll()

    return () => {
      window.removeEventListener('pointerdown', onDown)
      window.removeEventListener('scroll', onScroll)
      bar.remove()
    }
  }, [])
}
