import { useEffect, useRef, useState } from 'react'
import { createChart, CrosshairMode, LineStyle } from 'lightweight-charts'
import { api, hhmm, hhmmss, inr, num, liveSocket, useVisibleInterval } from './lib.js'
import { BalanceCard, GaugeCard } from './Dashboard.jsx'
import { GexChain, GexGraph } from './Gex.jsx'

const IST_OFFSET = 19800 // lightweight-charts renders UTC; shift epochs so the axis reads IST

function ema(data, n) {
  const k = 2 / (n + 1)
  let prev = null
  return data.map((c) => {
    prev = prev == null ? c.close : c.close * k + prev * (1 - k)
    return { time: c.time, value: +prev.toFixed(2) }
  })
}

// Replay: finished candles as they were, and the candle in progress built only from what had traded by `ts`:
// whole 1-minute bars so far, then the current minute from its open to the replayed price.
function replayBars(raw, mins, span, ts, spot) {
  const done = raw.filter((c) => c.time + span <= ts)
  const cur = raw.find((c) => c.time <= ts && ts < c.time + span)
  if (!cur) return done
  let bar = null
  const add = (o, h, l, c) => {
    if (!bar) bar = { time: cur.time, open: o, high: h, low: l, close: c }
    else { bar.high = Math.max(bar.high, h); bar.low = Math.min(bar.low, l); bar.close = c }
  }
  for (const m of mins) if (m.time >= cur.time && m.time + 60 <= ts) add(m.open, m.high, m.low, m.close)
  const now = mins.find((m) => m.time <= ts && ts < m.time + 60 && m.time >= cur.time)
  if (now) {
    const p = spot != null ? Math.min(now.high, Math.max(now.low, spot)) : now.open
    add(now.open, Math.max(now.open, p), Math.min(now.open, p), p)
  }
  if (!bar) add(cur.open, cur.open, cur.open, cur.open) // 1-minute data not loaded yet: just the open
  return [...done, bar]
}

export default function ChartPage({ board, symbol }) {
  const el = useRef(null)
  const chart = useRef(null)
  const series = useRef({})
  const lines = useRef([])
  const fitted = useRef(false)
  const [interval, setIntervalMin] = useState(() => Number(localStorage.getItem('candleInt')) || 5)
  const [showEma, setShowEma] = useState(true)
  const [dock, setDock] = useState(() => localStorage.getItem('dock') || 'none')
  const [legend, setLegend] = useState(null)
  const [info, setInfo] = useState('')
  const [err, setErr] = useState(null)

  // create chart once
  useEffect(() => {
    const c = createChart(el.current, {
      autoSize: true,
      layout: { background: { color: 'transparent' }, textColor: '#9aa1b0', fontFamily: "'Geist Variable', Geist, sans-serif", fontSize: 12 },
      grid: { vertLines: { color: 'rgba(255,255,255,0.04)' }, horzLines: { color: 'rgba(255,255,255,0.04)' } },
      rightPriceScale: { borderColor: 'rgba(255,255,255,0.08)' },
      timeScale: { borderColor: 'rgba(255,255,255,0.08)', timeVisible: true, secondsVisible: false, rightOffset: 6 },
      crosshair: { mode: CrosshairMode.Normal },
    })
    series.current.candles = c.addCandlestickSeries({
      upColor: '#3ddc97', downColor: '#ff5d6c', borderVisible: false, wickUpColor: 'rgba(61,220,151,0.8)', wickDownColor: 'rgba(255,93,108,0.8)',
      priceLineColor: '#ffd166', priceLineStyle: LineStyle.Dotted,
    })
    series.current.ema9 = c.addLineSeries({ color: '#7c9bff', lineWidth: 1, priceLineVisible: false, crosshairMarkerVisible: false })
    series.current.ema21 = c.addLineSeries({ color: '#a78bfa', lineWidth: 1, priceLineVisible: false, crosshairMarkerVisible: false })
    c.subscribeCrosshairMove((p) => {
      const d = p?.seriesData?.get(series.current.candles)
      setLegend(d || null)
    })
    chart.current = c
    return () => { c.remove(); chart.current = null }
  }, [])

  // candles: REST history (live: last few sessions; replay: that one session, cut at the replayed moment)
  const replayDay = board.replay ? board.session_day : null
  const replayTs = board.replay ? board.ts : null
  const expiry = board.expiry // MCX: the chart shows the future underlying this expiry
  const [raw, setRaw] = useState([])
  const loadRaw = useRef(null)
  useEffect(() => {
    let alive = true
    fitted.current = false
    setRaw([])
    loadRaw.current = async () => {
      try {
        const r = await api('candles', { symbol, interval, day: replayDay, expiry })
        if (alive) { setRaw(r); setErr(null) }
      } catch (e) {
        if (alive) setErr(e.message)
      }
    }
    loadRaw.current()
    return () => { alive = false; loadRaw.current = null }
  }, [symbol, interval, replayDay, expiry])
  // replay: 1-minute bars of the same session, to build the forming candle the way it traded
  const [raw1, setRaw1] = useState([])
  useEffect(() => {
    setRaw1([])
    if (!replayDay || interval === 1) return
    let alive = true
    api('candles', { symbol, interval: 1, day: replayDay, expiry }).then((r) => alive && setRaw1(r)).catch(() => {})
    return () => { alive = false }
  }, [symbol, interval, replayDay, expiry])
  const replaySpot = board.replay ? board.spot : null

  // REST re-sync (ticks do the real-time part); also the fallback whenever the live feed is down
  const [live, setLive] = useState({ state: 'off', p: null, t: null })
  useVisibleInterval(replayDay ? null : () => loadRaw.current?.(), live.state === 'live' ? 60000 : 20000)

  // chart-time bars + EMA state, mutated in place by ticks
  const bars = useRef([])
  const emas = useRef({ 9: [], 21: [] })
  useEffect(() => {
    if (!chart.current) return
    const shown = replayTs ? replayBars(raw, interval === 1 ? raw : raw1, interval * 60, replayTs, replaySpot) : raw
    const data = shown.map((c) => ({ time: c.time + IST_OFFSET, open: c.open, high: c.high, low: c.low, close: c.close }))
    bars.current = data
    const e9 = ema(data, 9), e21 = ema(data, 21)
    emas.current = { 9: e9.map((x) => x.value), 21: e21.map((x) => x.value) }
    series.current.candles.setData(data)
    series.current.ema9.setData(e9)
    series.current.ema21.setData(e21)
    if (!raw.length) return
    const opts = { weekday: 'short', month: 'short', day: 'numeric', timeZone: 'Asia/Kolkata' }
    if (replayTs) {
      setInfo(`${interval}m · replay ${new Date(replayTs * 1000).toLocaleDateString('en-US', opts)} · to ${hhmm(replayTs)}`)
    } else {
      const last = new Date(raw[raw.length - 1].time * 1000)
      const sessions = new Set(raw.map((c) => new Date(c.time * 1000).toLocaleDateString('en-CA', { timeZone: 'Asia/Kolkata' }))).size
      setInfo(`${interval}m · ${last.toLocaleDateString('en-US', opts)} · ${sessions} sessions`)
    }
    if (!fitted.current) {
      // replay: frame the whole session so candles fill in left → right as it plays
      const n = raw.length
      chart.current.timeScale().setVisibleLogicalRange(
        replayTs ? { from: -2, to: n + 6 } : { from: Math.max(0, n - Math.round(375 / interval) - 5), to: n + 6 })
      fitted.current = true
    }
  }, [raw, raw1, replayTs, replaySpot, interval])

  // live ticks over WebSocket → update the forming candle (or open the next one) and the EMAs
  useEffect(() => {
    if (replayDay) { setLive({ state: 'off', p: null, t: null }); return }
    let alive = true, lastPaint = 0
    const span = interval * 60
    const onTick = (p, t) => {
      const data = bars.current
      if (!data.length || !chart.current) return
      const tt = Math.floor(t) + IST_OFFSET
      let bar = data[data.length - 1]
      if (tt < bar.time) return
      if (tt < bar.time + span) {
        bar.high = Math.max(bar.high, p); bar.low = Math.min(bar.low, p); bar.close = p
      } else {
        bar = { time: bar.time + Math.floor((tt - bar.time) / span) * span, open: p, high: p, low: p, close: p }
        data.push(bar)
      }
      series.current.candles.update({ ...bar })
      const i = data.length - 1
      for (const n of [9, 21]) {
        const arr = emas.current[n], k = 2 / (n + 1)
        const prev = i > 0 && arr[i - 1] != null ? arr[i - 1] : p
        arr[i] = +(p * k + prev * (1 - k)).toFixed(2)
        series.current[`ema${n}`].update({ time: bar.time, value: arr[i] })
      }
      const now = performance.now()
      if (now - lastPaint > 250) { lastPaint = now; setLive({ state: 'live', p, t }) }
    }
    setLive((l) => ({ ...l, state: 'connecting' }))
    const unsub = liveSocket.sub({ kind: 'ticks', symbol, expiry }, (m) => {
      if (m.p != null) onTick(m.p, m.t)
      else if (m.type === 'error') setErr(m.error)
    }, (up) => setLive((l) => ({ ...l, state: up ? 'live' : 'offline' })))
    return () => { alive = false; unsub() }
  }, [symbol, interval, replayDay, expiry])

  useEffect(() => {
    series.current.ema9?.applyOptions({ visible: showEma })
    series.current.ema21?.applyOptions({ visible: showEma })
  }, [showEma])

  // level lines
  useEffect(() => {
    const s = series.current.candles
    if (!s || !board) return
    lines.current.forEach((l) => s.removePriceLine(l))
    lines.current = []
    const lv = board.levels
    const add = (price, color, title, style = LineStyle.Solid, lineWidth = 2) =>
      lines.current.push(s.createPriceLine({ price, color, lineWidth, lineStyle: style, axisLabelVisible: true, title }))
    // CR: thickness = how much it stands out from the next-biggest call strike near price
    // (big walls capped rallies more often in our data; a CR barely ahead of its neighbour is contested)
    const near = (board.strikes || []).filter((k) => Math.abs(k.strike - board.spot) / board.spot <= 0.03)
    if (lv.call_resistance) {
      const others = near.filter((k) => k.strike !== lv.call_resistance.strike).map((k) => k.call_gex)
      const second = others.length ? Math.max(...others) : 0
      const x = second > 0 ? lv.call_resistance.gex / second : null
      const w = x == null || x >= 2 ? 4 : x >= 1.4 ? 3 : 2
      add(lv.call_resistance.strike, '#3ddc97', `CR ${inr(lv.call_resistance.gex)}${x ? ` · ${x.toFixed(1)}×` : ''}`, LineStyle.Solid, w)
    }
    // PS: thin + dotted, it hasn't acted as support in our data; a break has led to more downside
    if (lv.put_support) add(lv.put_support.strike, '#ff5d6c', `PS ${inr(lv.put_support.gex)} · break = more ↓`, LineStyle.Dotted, 1)
    if (lv.hvl) add(lv.hvl, '#ffd166', 'HVL', LineStyle.Dashed)
  }, [board])

  // trade ideas → arrows on the candle where each fired (shorts above the bar)
  const ideas = board.ideas || []
  const ideaKey = ideas.map((i) => `${i.id}:${i.r60 ?? ''}`).join(',')
  useEffect(() => {
    const s = series.current.candles
    if (!s) return
    const span = interval * 60
    const marks = ideas.map((i) => {
      const t = Math.floor((i.t + IST_OFFSET) / span) * span
      const red = i.side === 'short'
      return {
        time: t, position: red ? 'aboveBar' : 'belowBar', shape: red ? 'arrowDown' : 'arrowUp',
        color: i.tier === 1 ? (red ? '#ff5d6c' : '#3ddc97') : '#ffd166',
        text: `T${i.tier}${i.strong ? "★" : ""} ${i.side}`,
      }
    }).sort((a, b) => a.time - b.time)
    s.setMarkers(marks)
  }, [ideaKey, interval, raw])
  const lastIdea = ideas[ideas.length - 1]
  const [hideIdea, setHideIdea] = useState(null)

  const pickInterval = (v) => { localStorage.setItem('candleInt', v); setIntervalMin(v) }
  // dock width: drag the divider; kept between 24% and 70% of the chart, remembered
  const [dockW, setDockW] = useState(() => Number(localStorage.getItem('dockW')) || 44)
  const body = useRef(null)
  const startDrag = (e) => {
    e.preventDefault()
    const box = body.current.getBoundingClientRect()
    let w = dockW
    const move = (ev) => {
      w = Math.min(70, Math.max(24, ((box.right - ev.clientX) / box.width) * 100))
      setDockW(w)
    }
    const up = () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      document.body.classList.remove('dragging-x')
      localStorage.setItem('dockW', Math.round(w))
    }
    document.body.classList.add('dragging-x')
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
  }
  const pickDock = (v) => { localStorage.setItem('dock', v); setDock(v) }

  // Room to run: negative gamma → distance to the next level below; positive → next level above.
  const neg = board.totals.regime === 'negative'
  const above = board.ladder.filter((l) => l.level > board.spot) // sorted high → low
  const below = board.ladder.filter((l) => l.level < board.spot)
  const nearestAbove = above[above.length - 1]
  const nearestBelow = below[0]
  const target = neg ? nearestBelow : nearestAbove
  const pts = target ? Math.abs(target.level - board.spot) : null
  const fill = pts != null ? Math.min(28, Math.round((pts / (board.step * 8)) * 28)) : 0
  const col = neg ? '#ff5d6c' : '#3ddc97'
  const up = legend ? legend.close >= legend.open : true

  return (
    <div className="page" style={{ maxWidth: 'none' }}>
      <div className="chart-shell">
        <div className="chart-toolbar">
          <select value={interval} onChange={(e) => pickInterval(Number(e.target.value))}>
            {[1, 5, 15, 60].map((v) => <option key={v} value={v}>{v === 60 ? '1h' : `${v}m`}</option>)}
          </select>
          <button className="btn small" onClick={() => setShowEma(!showEma)}>＋ Indicators {showEma ? '· EMA 9/21' : ''}</button>
          <span className="muted">{info}</span>
          {!replayDay && (
            <span className={`live-chip ${live.state}`} title={live.t ? `last tick ${hhmmss(live.t)} IST` : ''}>
              <i />{live.state === 'live' ? 'LIVE' : live.state === 'connecting' ? 'CONNECTING' : 'OFFLINE · polling'}
              {live.p != null && <b key={live.p} className="flash">{num(live.p, 2)}</b>}
            </span>
          )}
          <span style={{ flex: 1 }} />
          <span className="muted" style={{ fontSize: 13 }}>Dock</span>
          <div className="pills">
            {[['none', 'Chart only'], ['net', 'Net Gamma'], ['chain', 'GEX Chain'], ['graph', 'GEX Graph']].map(([k, l]) => (
              <button key={k} className={`pill ${dock === k ? 'active' : ''}`} style={{ padding: '5px 12px', fontSize: 13 }} onClick={() => pickDock(k)}>{l}</button>
            ))}
          </div>
          <button className="btn small" onClick={() => chart.current?.timeScale().fitContent()}>⟲ fit</button>
        </div>
        {err && <div className="err-banner" style={{ margin: 12 }}>Candles: {err}</div>}
        <div className="chart-body" ref={body}>
          <div className="chart-area">
            <div ref={el} style={{ position: 'absolute', inset: 0 }} />
            <div className="legend">
              <div className="muted">{board.label || symbol} · {interval}m · IST</div>
              {legend && (
                <div className={up ? 'green' : 'red'}>
                  <span className="muted">O</span> {num(legend.open, 2)} <span className="muted">H</span> {num(legend.high, 2)}{' '}
                  <span className="muted">L</span> {num(legend.low, 2)} <span className="muted">C</span> {num(legend.close, 2)}
                </div>
              )}
              {showEma && <div><span style={{ color: '#7c9bff' }}>EMA 9</span> · <span style={{ color: '#a78bfa' }}>EMA 21</span></div>}
              {target && <div style={{ color: col }}>Room to Run · {target.name} {num(target.level)} · {num(pts, 1)} pts</div>}
            </div>
            <div className="rtr">
              <div className="caps" style={{ fontSize: 11 }}>Room to run <span style={{ color: col, marginLeft: 6, padding: '1px 6px', background: neg ? 'rgba(255,93,108,0.15)' : 'rgba(61,220,151,0.15)', borderRadius: 4 }}>{neg ? '−GEX' : '+GEX'}</span></div>
              <div className="big">{pts != null ? num(pts, 1) : '—'} <span className="caps" style={{ fontSize: 11 }}>pts</span></div>
              <div className="ticks">{Array.from({ length: 28 }, (_, i) => <i key={i} style={i < fill ? { background: col } : undefined} />)}</div>
              <div style={{ fontSize: 14 }}>{target ? <>{neg ? '▼' : '▲'} {target.name} <b style={{ color: col }}>{num(target.level)}</b></> : 'no level beyond price'}</div>
            </div>
            {lastIdea && hideIdea !== lastIdea.id && <IdeaCard idea={lastIdea} count={ideas.length} onClose={() => setHideIdea(lastIdea.id)} />}
            {nearestAbove && (
              <div className="badge" style={{ top: 186 }}>▲ {above.length} above · {nearestAbove.name} <b>{num(nearestAbove.level)}</b></div>
            )}
            {nearestBelow && (
              <div className="badge" style={{ bottom: 40 }}>▼ {below.length} below · {nearestBelow.name} <b>{num(nearestBelow.level)}</b></div>
            )}
          </div>
          {dock !== 'none' && (
            <div className="dock-resizer" onPointerDown={startDrag} onDoubleClick={() => { setDockW(44); localStorage.setItem('dockW', 44) }}
              title="Drag to resize · double-click to reset" />
          )}
          {dock !== 'none' && (
            <div className="dock" style={{ width: `${dockW}%` }}>
              {dock === 'net' && (
                <div className="grid" style={{ padding: 14 }}>
                  <GaugeCard board={board} />
                  <BalanceCard board={board} height={180} />
                </div>
              )}
              {dock === 'chain' && <GexChain board={board} compact />}
              {dock === 'graph' && <GexGraph board={board} compact />}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

function IdeaCard({ idea, count, onClose }) {
  const res = idea.r60 ?? idea.r30
  const done = idea.r60 != null
  const col = idea.tier === 1 ? (idea.side === 'short' ? 'var(--red)' : 'var(--green)') : '#ffd166'
  return (
    <div className="idea-card" style={{ borderColor: col }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8 }}>
        <b style={{ color: col }}>{idea.side === 'short' ? '▼' : '▲'} {idea.title}</b>
        <button className="idea-x" onClick={onClose} title="hide">×</button>
      </div>
      <div className="muted" style={{ fontSize: 12 }}>
        {idea.headline} · Tier {idea.tier}{idea.strong ? ' ★' : ''} · {hhmm(idea.t)} @ {num(idea.spot, 1)}{count > 1 ? ` · ${count} today` : ''}
      </div>
      <div style={{ marginTop: 6 }}>{idea.why}</div>
      <div style={{ marginTop: 4 }}><span className="muted">Plan:</span> {idea.plan}</div>
      {res != null && (
        <div style={{ marginTop: 4 }} className={res > 0 ? 'green' : 'red'}>
          {done ? '60 min' : '30 min'}: {res > 0 ? 'worked' : 'not yet'} ({res > 0 ? '+' : ''}{res.toFixed(2)}%)
        </div>
      )}
    </div>
  )
}
