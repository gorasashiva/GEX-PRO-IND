// API client + formatting helpers (Indian number system, IST times)
import { useEffect, useRef, useSyncExternalStore } from 'react'

/** Latest spot tick, kept outside React state so a tick re-renders only the prices that show it. */
export const liveSpot = (() => {
  let v = null
  const subs = new Set()
  return {
    get: () => v,
    set: (x) => { v = x; subs.forEach((f) => f()) },
    sub: (f) => { subs.add(f); return () => subs.delete(f) },
  }
})()

/** Live price for `symbol`, or `fallback` (the board's spot) until a tick arrives. */
export function useLiveSpot(symbol, fallback) {
  const v = useSyncExternalStore(liveSpot.sub, liveSpot.get)
  return v && v.symbol === symbol ? v.p : fallback
}

/** setInterval that pauses while the window is hidden and fires right away when it is shown again. */
export function useVisibleInterval(fn, ms) {
  const ref = useRef(fn)
  ref.current = fn
  useEffect(() => {
    if (!fn) return
    let id = null
    const start = () => { if (id == null) id = setInterval(() => ref.current?.(), ms) }
    const stop = () => { clearInterval(id); id = null }
    const onVis = () => { if (document.hidden) stop(); else { ref.current?.(); start() } }
    if (!document.hidden) start()
    document.addEventListener('visibilitychange', onVis)
    return () => { stop(); document.removeEventListener('visibilitychange', onVis) }
  }, [ms, !fn]) // eslint-disable-line react-hooks/exhaustive-deps
}

/** ws:// URL on the current host. */
export function wsUrl(path, params) {
  const qs = new URLSearchParams(Object.entries(params || {}).filter(([, v]) => v != null && v !== ''))
  return `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}${path}?${qs}`
}

// session ran out (or password changed on the server): reload once so the login screen shows
function authExpired() {
  if (!sessionStorage.getItem('auth-reload')) { sessionStorage.setItem('auth-reload', '1'); location.reload() }
}

export async function api(path, params) {
  const qs = params ? '?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== '')) : ''
  const r = await fetch(`/api/${path}${qs}`)
  if (r.status === 401) authExpired()
  if (!r.ok) {
    let msg = `${r.status}`
    try { msg = (await r.json()).detail || msg } catch { /* ignore */ }
    throw new Error(msg)
  }
  return r.json()
}

export async function apiPost(path, body) {
  const r = await fetch(`/api/${path}`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (r.status === 401) authExpired()
  if (!r.ok) throw new Error((await r.text()) || r.status)
  return r.json()
}

const MINUS = '−'

/** Compact rupee amount: ₹1,234 Cr / ₹12.5 L / ₹45K */
export function inr(v, { sign = false, sym = true } = {}) {
  if (v == null || Number.isNaN(v)) return '—'
  const a = Math.abs(v)
  let s
  if (a >= 1e7) {
    const cr = a / 1e7
    s = cr.toLocaleString('en-IN', { maximumFractionDigits: cr >= 1000 ? 0 : cr >= 100 ? 1 : 2 }) + ' Cr'
  } else if (a >= 1e5) s = (a / 1e5).toFixed(1) + ' L'
  else if (a >= 1e3) s = (a / 1e3).toFixed(0) + 'K'
  else s = a.toFixed(0)
  const pre = v < 0 ? MINUS : sign ? '+' : ''
  return pre + (sym ? '₹' : '') + s
}

export function num(v, d = 0) {
  if (v == null || Number.isNaN(v)) return '—'
  return Number(v).toLocaleString('en-IN', { maximumFractionDigits: d, minimumFractionDigits: d })
}

export function signed(v, d = 0) {
  if (v == null || Number.isNaN(v)) return '—'
  return (v < 0 ? MINUS : '+') + num(Math.abs(v), d)
}

export const IST = 'Asia/Kolkata'

export function hhmm(ts) {
  return new Date(ts * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: IST })
}
export function hhmmss(ts) {
  return new Date(ts * 1000).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false, timeZone: IST })
}

export function todayIST() {
  return new Date().toLocaleDateString('en-CA', { timeZone: IST })
}

let asOfDay = null
/** While replaying, DTE is counted from the replayed day instead of today. */
export function setAsOfDay(day) { asOfDay = day }

export function dte(expiry) {
  if (!expiry) return 0
  const a = new Date((asOfDay || todayIST()) + 'T00:00:00Z')
  const b = new Date(expiry + 'T00:00:00Z')
  return Math.max(0, Math.round((b - a) / 86400000))
}

export function expLong(expiry) {
  if (!expiry) return ''
  return new Date(expiry + 'T00:00:00Z').toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
}
export function expShort(expiry) {
  return expiry ? expiry.slice(5) : ''
}
export function dayLong(day) {
  if (!day) return ''
  return new Date(day + 'T00:00:00Z').toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'UTC' }).toUpperCase()
}

/** Pick the strikes around spot, sorted high → low. */
export function visibleStrikes(board, each = 15) {
  const s = [...board.strikes].sort((a, b) => a.strike - b.strike)
  let i = s.findIndex((x) => x.strike >= board.spot)
  if (i < 0) i = s.length
  return s.slice(Math.max(0, i - each), i + each).reverse()
}

/** Session point at/before `ts`. */
export function sessionAt(session, ts) {
  let best = null
  for (const p of session) {
    if (p.ts <= ts) best = p
    else break
  }
  return best
}

export function levelsText(board) {
  const lv = board.levels
  return [
    `${board.symbol} ${board.expiry} · spot ${num(board.spot, 2)}`,
    lv.call_resistance && `Call Resistance ${num(lv.call_resistance.strike)} (${inr(lv.call_resistance.gex)})`,
    lv.put_support && `Put Support ${num(lv.put_support.strike)} (${inr(lv.put_support.gex)})`,
    lv.hvl && `HVL ${num(lv.hvl, 2)}`,
    `Net GEX ${inr(board.totals.net_gex)} · ${board.totals.regime} gamma`,
  ].filter(Boolean).join('\n')
}

/* ---------- one WebSocket per tab for every live stream ----------
 * liveSocket.sub({ kind: 'board' | 'ticks', symbol, expiry }, onMessage, onUp) → unsubscribe()
 * Switching symbol sends one small message on the open socket instead of opening a new
 * connection (each new one costs a full TLS handshake, ~0.6 s when the server is far away).
 * onUp(true/false) reports whether the socket is connected, so callers can fall back to polling. */
export const liveSocket = (() => {
  let ws = null, retry = null, delay = 1000, n = 0, idle = null
  const subs = new Map() // id -> { msg, onMessage, onUp }
  const send = (obj) => { if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj)) }
  const upAll = (v) => subs.forEach((s) => s.onUp?.(v))
  const open = () => {
    clearTimeout(retry)
    if (ws || !subs.size) return
    ws = new WebSocket(wsUrl('/ws'))
    ws.onopen = () => {
      delay = 1000
      subs.forEach((s, id) => send({ op: 'sub', id, ...s.msg }))
      upAll(true)
    }
    ws.onmessage = (ev) => {
      let m
      try { m = JSON.parse(ev.data) } catch { return }
      if (m.id) subs.get(m.id)?.onMessage(m)
    }
    ws.onclose = () => {
      ws = null
      upAll(false)
      if (subs.size) { retry = setTimeout(open, delay); delay = Math.min(delay * 2, 15000) }
    }
    ws.onerror = () => ws?.close()
  }
  return {
    sub(msg, onMessage, onUp) {
      const id = `s${++n}`
      subs.set(id, { msg, onMessage, onUp })
      clearTimeout(idle)
      if (ws && ws.readyState === WebSocket.OPEN) { send({ op: 'sub', id, ...msg }); onUp?.(true) } else open()
      return () => {
        if (!subs.delete(id)) return
        send({ op: 'unsub', id })
        // keep the socket a little while after the last stream goes, so the next one (e.g. a symbol switch) reuses it
        if (!subs.size) { clearTimeout(idle); idle = setTimeout(() => { if (!subs.size && ws) ws.close() }, 60000) }
      }
    },
  }
})()
