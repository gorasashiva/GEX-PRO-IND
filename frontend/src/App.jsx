import { Fragment, Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
import { api, dayLong, hhmm, liveSpot, setAsOfDay, todayIST, useVisibleInterval, wsUrl } from './lib.js'
import { ReplayBar, daysFor } from './Replay.jsx'
import ErrorBoundary from './ErrorBoundary.jsx'
import { Icon } from './ui.jsx'
import Dashboard from './Dashboard.jsx'
import GexPage from './Gex.jsx'

// heavier, less-used pages load on first visit (keeps the first paint small)
// After an app update the old page may ask for a chunk that no longer exists; reload once to get the new build.
const load = (fn) => () => fn().then((m) => { sessionStorage.removeItem('chunk-reload'); return m }).catch((e) => {
  if (!sessionStorage.getItem('chunk-reload')) { sessionStorage.setItem('chunk-reload', '1'); location.reload(); return new Promise(() => {}) }
  throw e
})
const ChartPage = lazy(load(() => import('./ChartPage.jsx')))
const Calculator = lazy(load(() => import('./Tools.jsx').then((m) => ({ default: m.Calculator }))))
const Integrations = lazy(load(() => import('./Tools.jsx').then((m) => ({ default: m.Integrations }))))
const Skeleton = () => <div className="page"><div className="skeleton"><div style={{ height: 60, width: '45%' }} /><div /><div style={{ height: 380 }} /></div></div>

const NAV = [
  ['MARKET', [['dashboard', 'Dashboard', Icon.dashboard], ['gex', 'GEX', Icon.gex], ['chart', 'Chart', Icon.chart]]],
  ['TOOLS', [['calculator', 'Calculator', Icon.calc], ['integrations', 'Integrations', Icon.plug]]],
]
const NEEDS_BOARD = new Set(['dashboard', 'gex', 'chart'])

export default function App() {
  const [page, setPage] = useState(() => localStorage.getItem('page') || 'dashboard')
  const [symbol, setSymbol] = useState(() => localStorage.getItem('symbol') || 'NIFTY')
  const [symbols, setSymbols] = useState([])
  const [expiries, setExpiries] = useState([])
  const [expiry, setExpiry] = useState(null)
  const [board, setBoard] = useState(null)
  const [error, setError] = useState(null)
  const [status, setStatus] = useState(null)
  const [version, setVersion] = useState(0)
  // replay: { day, expiry, ts, playing, speed } while revisiting a recorded session, else null
  const [replay, setReplay] = useState(null)
  const [rIndex, setRIndex] = useState([])
  const [times, setTimes] = useState([])
  const replaying = replay != null

  const go = (p) => { localStorage.setItem('page', p); setPage(p) }
  const pickSymbol = (s) => { localStorage.setItem('symbol', s); setSymbol(s) }

  useEffect(() => {
    api('symbols').then(setSymbols).catch(() => {})
    const loadStatus = () => api('status').then(setStatus).catch(() => {})
    loadStatus()
  }, [version])
  useVisibleInterval(() => api('status').then(setStatus).catch(() => {}), 15000)

  // expiries for the symbol
  useEffect(() => {
    setBoard(null)
    setExpiry(null)
    setError(null)
    if (replaying) return
    api('expiries', { symbol })
      .then((list) => {
        const up = list.filter((e) => e >= todayIST())
        const use = up.length ? up : list
        setExpiries(use)
        setExpiry(use[0] || null)
      })
      .catch((e) => setError(e.message))
  }, [symbol, version, status?.mode, replaying]) // reload when switching demo ↔ live

  // board polling every 5s
  const loadBoard = useCallback(async () => {
    if (!expiry) return
    try {
      const b = await api('board', { symbol, expiry })
      if (b.symbol !== symbol) return
      if (b.expiry !== expiry) {
        // backend swapped an unknown expiry for the nearest real one → resync the list
        api('expiries', { symbol }).then((list) => setExpiries(list.filter((e) => e >= todayIST()))).catch(() => {})
        setExpiry(b.expiry)
      }
      setBoard(b)
      setError(null)
    } catch (e) {
      setError(e.message)
    }
  }, [symbol, expiry])

  useEffect(() => {
    if (replaying) return
    setBoard((b) => (b && !b.replay && b.expiry === expiry && b.symbol === symbol ? b : null))
    loadBoard()
  }, [loadBoard, replaying])
  // poll only while the window is visible; catch up immediately when it comes back
  // live board: pushed over a WebSocket on every refresh (plus spot ticks); HTTP polling only while it's down
  const [wsUp, setWsUp] = useState(false)
  useEffect(() => {
    if (replaying || !expiry) return
    let ws = null, retry = null, alive = true, delay = 1000
    const connect = () => {
      if (!alive) return
      ws = new WebSocket(wsUrl('/ws/board', { symbol, expiry }))
      ws.onmessage = (ev) => {
        let m
        try { m = JSON.parse(ev.data) } catch { return }
        if (m.type === 'board') {
          const b = m.board
          if (b.symbol !== symbol) return
          if (b.expiry !== expiry) { setExpiry(b.expiry); return }
          delay = 1000
          setBoard(b)
          setError(null)
          setWsUp(true)
        } else if (m.type === 'tick') {
          liveSpot.set({ symbol, p: m.p, t: m.t })
        } else if (m.type === 'error') {
          setError(m.error)
        } else if (m.type === 'loading') {
          setWsUp(true) // pushed as soon as Dhan's queue reaches it; no need to poll meanwhile
        }
      }
      ws.onclose = () => {
        if (!alive) return
        setWsUp(false)
        retry = setTimeout(connect, delay)
        delay = Math.min(delay * 2, 15000)
      }
      ws.onerror = () => ws.close()
    }
    connect()
    return () => {
      alive = false; clearTimeout(retry); setWsUp(false)
      if (!ws) return
      ws.onclose = ws.onmessage = ws.onerror = null
      // closing a socket mid-handshake logs a browser warning; let it open, then close it
      if (ws.readyState === WebSocket.CONNECTING) ws.onopen = () => ws.close()
      else ws.close()
    }
  }, [symbol, expiry, replaying])
  useVisibleInterval(replaying || wsUp ? null : loadBoard, 5000) // eslint-disable-line react-hooks/exhaustive-deps

  /* ---------------- replay ---------------- */
  const startReplay = async () => {
    try {
      const idx = await api('replay/index')
      setRIndex(idx)
      const days = daysFor(idx, symbol)
      const d = days.find((x) => x.sessions.some((s) => s.src === 'live')) || days[0]
      setBoard(null)
      setError(null)
      setReplay({ day: d?.day || null, expiry: d?.sessions[0]?.expiry || null, ts: 0, playing: false, speed: 60 })
    } catch (e) {
      setError(e.message)
    }
  }
  const exitReplay = () => { setReplay(null); setTimes([]); setBoard(null) }

  // switching symbol mid-replay: stay on the same day/time of day if that symbol was recorded then
  useEffect(() => {
    if (!replay) return
    const days = daysFor(rIndex, symbol)
    const day = days.find((d) => d.day === replay.day)
    if (day && day.sessions.some((s) => s.expiry === replay.expiry)) return
    const d = day || days[0]
    const shift = replay.ts && d && replay.day ? replay.ts + (Date.parse(d.day) - Date.parse(replay.day)) / 1000 : 0
    setReplay((r) => ({ ...r, day: d?.day || null, expiry: d?.sessions[0]?.expiry || null, ts: shift, playing: false }))
  }, [symbol, rIndex]) // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    setTimes([])
    if (!replay?.day || !replay?.expiry) return
    let alive = true
    api('replay/times', { symbol, expiry: replay.expiry, day: replay.day })
      .then((t) => alive && setTimes(t))
      .catch((e) => alive && setError(e.message))
    return () => { alive = false }
  }, [symbol, replay?.day, replay?.expiry]) // eslint-disable-line react-hooks/exhaustive-deps

  const seq = useRef(0)
  useEffect(() => {
    if (!replay?.day || !replay?.expiry || !times.length) return
    const n = ++seq.current
    const ts = Math.max(replay.ts || 0, times[0])
    api('replay/board', { symbol, expiry: replay.expiry, day: replay.day, ts })
      .then((b) => { if (n === seq.current) { setBoard(b); setError(null) } })
      .catch((e) => n === seq.current && setError(e.message))
  }, [symbol, replay?.day, replay?.expiry, replay?.ts, times]) // eslint-disable-line react-hooks/exhaustive-deps

  const mode = status?.mode
  const symOpen = status?.open ? status.open[symbol] : status?.market_open
  const exch = symbols.find((s) => s.symbol === symbol)?.exchange || ''
  const statusLabel = mode === 'demo' ? 'Demo data' : symOpen ? `${exch} live` : `${exch} closed`
  const statusColor = mode === 'demo' ? 'var(--purple)' : symOpen ? 'var(--green)' : 'var(--dim)'
  setAsOfDay(replaying ? replay.day : null) // DTE counts from the replayed day
  const rExpiries = replaying ? (rIndex.find((d) => d.day === replay.day)?.sessions || []).filter((s) => s.symbol === symbol).map((s) => s.expiry) : []
  const props = replaying
    ? { board, symbol, symbols, expiries: rExpiries, expiry: replay.expiry, setExpiry: (e) => setReplay((r) => ({ ...r, expiry: e, ts: 0, playing: false })) }
    : { board, symbol, expiries, expiry, setExpiry, symbols }

  // glass sheen follows the pointer on whichever card is hovered
  const onPointerMove = (e) => {
    const card = e.target.closest?.('.card')
    if (!card) return
    const r = card.getBoundingClientRect()
    card.style.setProperty('--mx', `${e.clientX - r.left}px`)
    card.style.setProperty('--my', `${e.clientY - r.top}px`)
  }
  const tone = board && NEEDS_BOARD.has(page) ? (board.totals.net_gex < 0 ? 'app-short' : 'app-long') : ''
  const live = mode === 'demo' || symOpen

  return (
    <div className={`${tone} ${replaying ? 'replaying' : ''}`} style={{ height: '100%' }}>
      <div className="aurora"><i /><i /><i /></div>
      <div className="shell">
        <aside className="sidebar">
          <div className="brand"><span className="brand-mark" />GEX <span>India</span></div>
          {NAV.map(([group, items]) => (
            <div key={group}>
              <div className="nav-group caps">{group}</div>
              {items.map(([id, label, icon]) => (
                <button key={id} className={`nav-item ${page === id ? 'active' : ''}`} onClick={() => go(id)} title={label}>{icon}<span>{label}</span></button>
              ))}
            </div>
          ))}
          <div className="foot muted">Market-data tool, not investment advice.</div>
        </aside>
        <main className="main" onPointerMove={onPointerMove}>
          <div className="topbar">
            <div className="topbar-inner">
              <div className="pills">
                {symbols.map((s, i) => (
                  <Fragment key={s.symbol}>
                    {i > 0 && s.kind !== symbols[i - 1].kind && <span className="pill-sep" title="MCX commodities" />}
                    <button className={`pill ${symbol === s.symbol ? 'active' : ''}`} onClick={() => pickSymbol(s.symbol)}
                      title={`${s.symbol} · ${s.exchange}`}>
                      {s.label}
                      {status?.open?.[s.symbol] && mode !== 'demo' && <i className="pill-live" />}
                    </button>
                  </Fragment>
                ))}
              </div>
              <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
                {mode === 'demo' && !replaying && <button className="btn small" onClick={() => go('integrations')}>Connect Dhan</button>}
                <button className={`btn small replay-btn ${replaying ? 'on' : ''}`} onClick={replaying ? exitReplay : startReplay}
                  title={replaying ? 'Return to the live board' : 'Revisit a recorded session'}>
                  <span className="rw">⟲</span>{replaying ? 'Exit replay' : 'Replay'}
                </button>
                {replaying ? (
                  <span className="status"><span className="dot" style={{ background: 'var(--yellow)', color: 'var(--yellow)' }} />
                    {replay.day ? `${dayLong(replay.day)}${board?.replay ? ` · ${hhmm(board.ts)}` : ''}` : 'Replay'}</span>
                ) : (
                  <span className="status"><span className={`dot ${live ? 'live' : ''}`} style={{ background: statusColor, color: statusColor }} />{statusLabel}</span>
                )}
              </div>
            </div>
            {replaying && NEEDS_BOARD.has(page) && (
              <ReplayBar index={rIndex} symbol={symbol} replay={replay} setReplay={setReplay} times={times} onExit={exitReplay} />
            )}
          </div>
        {error && NEEDS_BOARD.has(page) && (
          <div className="page" style={{ paddingBottom: 0 }}>
            <div className="err-banner">
              {error}{' '}
              {/Dhan|401|token|auth/i.test(error) && <button className="btn small" onClick={() => go('integrations')}>Check Dhan token</button>}
            </div>
          </div>
        )}
          {NEEDS_BOARD.has(page) && !board && !error && (
            <div className="page"><div className="skeleton"><div style={{ height: 60, width: '45%' }} /><div /><div style={{ height: 380 }} /></div></div>
          )}
          <ErrorBoundary key={`${page}-${symbol}`}>
          <div className="view">
            {board && page === 'dashboard' && <Dashboard {...props} />}
            {board && page === 'gex' && <GexPage {...props} />}
            <Suspense fallback={<Skeleton />}>
              {board && page === 'chart' && <ChartPage {...props} />}
              {page === 'calculator' && <Calculator {...props} />}
              {page === 'integrations' && <Integrations symbols={symbols} onSaved={() => setVersion((v) => v + 1)} />}
            </Suspense>
          </div>
          </ErrorBoundary>
        </main>
      </div>
    </div>
  )
}
