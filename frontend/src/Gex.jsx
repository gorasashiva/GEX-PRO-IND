import { Fragment, useEffect, useMemo, useState } from 'react'
import { api, dayLong, expLong, hhmm, inr, levelsText, num, signed, useLiveSpot, visibleStrikes } from './lib.js'
import { ExpiryNav, Flash, Icon, LineChart } from './ui.jsx'

const RANGES = [10, 15, 25, 40]
const short = (v) => (v == null ? '—' : inr(v, { sign: true, sym: false }))

/* ---------------- strike history (drops down in place) ---------------- */
export function StrikeHistory({ symbol, expiry, strike, onClose, day0 = null, upto = null }) {
  const [day, setDay] = useState(day0)
  useEffect(() => setDay(day0), [day0])
  const [data, setData] = useState(null)
  useEffect(() => {
    let alive = true
    const load = () => api('history', { symbol, expiry, strike, day }).then((d) => alive && setData(d)).catch(() => {})
    load()
    const id = setInterval(load, 15000)
    return () => { alive = false; clearInterval(id) }
  }, [symbol, expiry, strike, day])

  // in replay, stop the line at the replayed moment when looking at that same day
  const all = data?.points || []
  const pts = upto && data?.day === day0 ? all.filter((p) => p.ts <= upto) : all
  const a = pts[0], z = pts[pts.length - 1]
  const days = data?.days || []
  const di = days.indexOf(data?.day)
  const Move = ({ label, k, color }) => (
    <div>
      <span className="muted">{label} </span>
      {a ? (
        <>
          <b>{inr(a[k])}</b> <span className="muted">→</span> <b>{inr(z[k])}</b>{' '}
          <span className={z[k] - a[k] >= 0 ? 'green' : 'red'}>{inr(z[k] - a[k], { sign: true })}</span>
        </>
      ) : <span className="muted">—</span>}
      <span className="sq" style={{ background: color, marginLeft: 10 }} />
    </div>
  )
  return (
    <div className="history" onClick={(e) => e.stopPropagation()}>
      <div className="hh">
        <div>
          <div className="caps">Strike GEX</div>
          <div className="num" style={{ fontSize: 30 }}>{num(strike)} <span className="muted" style={{ fontSize: 15, fontFamily: 'var(--sans)' }}>{expLong(expiry)} exp</span></div>
        </div>
        <div className="move">
          <Move label="call" k="call_gex" color="var(--green)" />
          <Move label="put" k="put_gex" color="var(--red)" />
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <button className="icon-btn ghost" disabled={di <= 0} onClick={() => setDay(days[di - 1])}>‹</button>
          <span className="mono" style={{ fontSize: 13 }}>{dayLong(data?.day)}</span>
          <button className="icon-btn ghost" disabled={di < 0 || di >= days.length - 1} onClick={() => setDay(days[di + 1])}>›</button>
          {onClose && <button className="icon-btn" onClick={onClose}>{Icon.close}</button>}
        </div>
      </div>
      <div style={{ marginTop: 12 }}>
        <LineChart height={210} yFmt={(v) => inr(v)} series={[
          { points: pts.map((p) => ({ x: p.ts, y: p.call_gex })), color: '#3ddc97' },
          { points: pts.map((p) => ({ x: p.ts, y: p.put_gex })), color: '#ff5d6c' },
        ]} />
      </div>
    </div>
  )
}

/* ---------------- shared header ---------------- */
function LivePrice({ board }) {
  const p = useLiveSpot(board.symbol, board.spot)
  const live = !board.replay && (board.market_open || board.mode === 'demo')
  return <Flash value={num(live ? p : board.spot, 2)} className="price-val" />
}

// overall call vs put GEX for this expiry, and which side is bigger
function GexTotals({ board }) {
  const c = board.totals.call_gex || 0, p = board.totals.put_gex || 0
  const big = Math.max(c, p), small = Math.min(c, p)
  const x = small > 0 ? big / small : null
  return (
    <span className="gex-totals">
      <span title="Total call GEX"><i className="dot" style={{ background: 'var(--green)' }} />Calls <b className="num">{inr(c, { sym: false })}</b></span>
      <span title="Total put GEX"><i className="dot" style={{ background: 'var(--red)' }} />Puts <b className="num">{inr(p, { sym: false })}</b></span>
      {x != null && <span className={`gex-ratio ${c >= p ? 'green' : 'red'}`} title="Bigger side ÷ smaller side">{c >= p ? 'Calls' : 'Puts'} {x.toFixed(1)}×</span>}
    </span>
  )
}

function BoardHead({ board, title, note, expiries, expiry, setExpiry, onGear, template, cols, compact }) {
  return (
    <div className="board-head">
      <div className="top">
        <span className="tag">{board.symbol}</span>
        <span className="board-title">{title}</span>
        {!compact && note && <span className="board-note">{note}</span>}
        <span style={{ flex: 1 }} />
        {!compact && <GexTotals board={board} />}
        <span className="price-lbl">PRICE</span>
        <LivePrice board={board} />
        {!compact && expiries && <ExpiryNav expiries={expiries} expiry={expiry} onChange={setExpiry} />}
        {onGear && <button className="icon-btn" onClick={onGear} title="Strikes shown">{Icon.sliders}</button>}
      </div>
      {compact && <div className="top sub"><GexTotals board={board} /></div>}
      <div className="cols" style={{ gridTemplateColumns: template }}>
        {cols.map(([l, align], i) => <div key={i} style={{ textAlign: align || 'center', padding: '0 10px' }}>{l}</div>)}
      </div>
    </div>
  )
}

function useRange() {
  const [range, setRange] = useState(() => Number(localStorage.getItem('range')) || 15)
  const cycle = () => {
    const n = RANGES[(RANGES.indexOf(range) + 1) % RANGES.length]
    localStorage.setItem('range', n)
    setRange(n)
  }
  return [range, cycle]
}

function outOfViewNote(board, rows) {
  const lv = board.levels
  const shown = new Set(rows.map((r) => r.strike))
  const notes = []
  for (const [name, l] of [['call resistance', lv.call_resistance], ['put support', lv.put_support]]) {
    if (l && !shown.has(l.strike)) notes.push(`${name} ${num(l.strike)} is ${l.strike > board.spot ? 'above' : 'below'} price, outside strikes shown`)
  }
  return notes.join(' · ')
}

/** Iterate rows high→low, inserting the price divider and an optional history drop-down. */
function Rows({ board, rows, render, open, setOpen }) {
  let dividerDone = false
  return rows.map((s, i) => {
    const showDivider = !dividerDone && s.strike < board.spot && (i === 0 || rows[i - 1].strike >= board.spot)
    if (showDivider) dividerDone = true
    return (
      <Fragment key={s.strike}>
        {showDivider && <div className="price-divider">price {num(board.spot, 2)}</div>}
        {render(s)}
        {open === s.strike && (
          <StrikeHistory symbol={board.symbol} expiry={board.expiry} strike={s.strike} onClose={() => setOpen(null)}
            day0={board.replay ? board.session_day : null} upto={board.replay ? board.ts : null} />
        )}
      </Fragment>
    )
  })
}

/* ---------------- Graph ---------------- */
function Bar({ v, prev, side, level, max }) {
  const w = (v / max) * 100
  const pw = prev != null ? (Math.max(0, prev) / max) * 100 : null
  const green = side === 'left'
  const fill = level
    ? 'linear-gradient(90deg, #ffffff, #e9ecf5)'
    : green
      ? 'linear-gradient(270deg, rgba(61,220,151,0.85), rgba(61,220,151,0.28))'
      : 'linear-gradient(90deg, rgba(255,93,108,0.85), rgba(255,93,108,0.28))'
  const ring = level ? `0 0 0 2px ${green ? '#3ddc97' : '#ff5d6c'}, 0 0 22px -4px ${green ? '#3ddc97' : '#ff5d6c'}` : 'none'
  const inside = w > 55
  const lbl = side === 'left'
    ? (inside ? { right: `calc(${w}% - 10px)`, transform: 'translateX(100%)' } : { right: `calc(${w}% + 8px)` })
    : (inside ? { left: `calc(${w}% - 10px)`, transform: 'translateX(-100%)' } : { left: `calc(${w}% + 8px)` })
  return (
    <div className={`bar-cell ${side}`}>
      {pw != null && <div className="gline" style={{ width: `${pw}%`, background: green ? 'rgba(61,220,151,0.6)' : 'rgba(255,93,108,0.6)' }} />}
      <div className="gbar" style={{ width: `${w}%`, background: fill, boxShadow: ring }} />
      <span className="gval" style={{ ...lbl, color: level && inside ? '#111' : undefined, fontWeight: level ? 600 : 400 }}>
        {inr(v)}{level && <span className="level-chip" style={{ background: green ? '#3ddc97' : '#ff5d6c', color: '#05060a' }}>{green ? 'CR' : 'PS'}</span>}
      </span>
    </div>
  )
}

export function GexGraph({ board, expiries, expiry, setExpiry, compact = false }) {
  const [range, cycle] = useRange()
  const [open, setOpen] = useState(null)
  const rows = visibleStrikes(board, compact ? 12 : range)
  const cr = board.levels.call_resistance?.strike, ps = board.levels.put_support?.strike
  const max = Math.max(1, ...rows.flatMap((s) => [s.call_gex, s.put_gex,
    s.d1h_call != null ? s.call_gex - s.d1h_call : 0, s.d1h_put != null ? s.put_gex - s.d1h_put : 0]))
  const template = compact ? '1fr 90px 1fr' : '80px 80px 1fr 110px 1fr 80px 80px'
  const cols = compact
    ? [['CALL GEX', 'right'], ['STRIKE'], ['PUT GEX', 'left']]
    : [['+1HR'], ['+15m'], ['CALL GEX', 'right'], ['STRIKE'], ['PUT GEX', 'left'], ['+15m'], ['+1HR']]

  return (
    <div className="board">
      <BoardHead board={board} title="GEX Graph" expiries={expiries} expiry={expiry} setExpiry={setExpiry}
        onGear={compact ? null : cycle} template={template} cols={cols} compact={compact}
        note={outOfViewNote(board, rows)} />
      <div className="rows">
        <Rows board={board} rows={rows} open={open} setOpen={setOpen} render={(s) => (
          <div className="r" style={{ gridTemplateColumns: template, borderBottom: 0 }} onClick={() => setOpen(open === s.strike ? null : s.strike)}>
            {!compact && <div className="c muted" style={{ textAlign: 'center' }}>{short(s.d1h_call)}</div>}
            {!compact && <div className="c muted" style={{ textAlign: 'center' }}>{short(s.d15m_call)}</div>}
            <Bar max={max} v={s.call_gex} prev={s.d1h_call != null ? s.call_gex - s.d1h_call : null} side="left" level={s.strike === cr} />
            <div className="strike" style={{ fontSize: 16, color: s.strike === cr ? 'var(--green)' : s.strike === ps ? 'var(--red)' : undefined }}>{num(s.strike)}</div>
            <Bar max={max} v={s.put_gex} prev={s.d1h_put != null ? s.put_gex - s.d1h_put : null} side="right" level={s.strike === ps} />
            {!compact && <div className="c muted" style={{ textAlign: 'center' }}>{short(s.d15m_put)}</div>}
            {!compact && <div className="c muted" style={{ textAlign: 'center' }}>{short(s.d1h_put)}</div>}
          </div>
        )} />
      </div>
    </div>
  )
}

/* ---------------- Chain ---------------- */
const cell = { alignSelf: 'stretch', display: 'flex', alignItems: 'center', fontSize: 17 }

export function GexChain({ board, expiries, expiry, setExpiry, compact = false }) {
  const [range, cycle] = useRange()
  const [open, setOpen] = useState(null)
  const rows = visibleStrikes(board, compact ? 12 : range)
  const spot = board.spot
  const cr = board.levels.call_resistance?.strike, ps = board.levels.put_support?.strike
  const topBuilder = board.builders['15m'].top?.strike
  const otmMax = Math.max(1, ...rows.map((s) => Math.max(s.strike > spot ? s.call_gex : 0, s.strike < spot ? s.put_gex : 0)))
  const heat = (v, otm) => {
    if (!otm) return ''
    if (v >= otmMax * 0.5) return 'box-red'
    if (v >= otmMax * 0.25) return 'box-orange'
    return ''
  }
  const template = compact ? '1.2fr 100px 1.2fr' : '1fr 1fr 1.3fr 120px 1.3fr 1fr 1fr'
  const cols = compact
    ? [['CALL GEX', 'right'], ['STRIKE'], ['PUT GEX', 'left']]
    : [['1H', 'right'], ['+15M', 'right'], ['CALL GEX', 'right'], ['STRIKE'], ['PUT GEX', 'left'], ['+15M', 'left'], ['1H', 'left']]
  return (
    <div className="board">
      <BoardHead board={board} title="GEX Chain" expiries={expiries} expiry={expiry} setExpiry={setExpiry}
        onGear={compact ? null : cycle} template={template} cols={cols} compact={compact}
        note={outOfViewNote(board, rows) || (topBuilder ? `${num(topBuilder)} added the most gamma in 15 min` : '')} />
      <div className="rows">
        <Rows board={board} rows={rows} open={open} setOpen={setOpen} render={(s) => {
          const callItm = s.strike < spot, putItm = s.strike > spot
          const ci = callItm ? 'itm' : '', pi = putItm ? 'itm' : ''
          const cc = s.strike === cr ? 'box-white' : heat(s.call_gex, !callItm)
          const pc = s.strike === ps ? 'box-white' : heat(s.put_gex, !putItm)
          return (
            <div className={`r ${s.strike === topBuilder ? 'builder-row' : ''}`} style={{ gridTemplateColumns: template, height: compact ? 46 : 60 }}
              onClick={() => setOpen(open === s.strike ? null : s.strike)}>
              {!compact && <div className={`c ${ci}`} style={{ ...cell, justifyContent: 'flex-end' }}><span><span className="dim">1h </span>{short(s.d1h_call)}</span></div>}
              {!compact && <div className={`c ${ci}`} style={{ ...cell, justifyContent: 'flex-end' }}>{short(s.d15m_call)}</div>}
              <div className={`c ${ci}`} style={{ ...cell, justifyContent: 'flex-end', fontSize: 18 }}>
                <span className={cc} style={{ padding: '8px 12px' }}>{inr(s.call_gex, { sym: false })}</span>
              </div>
              <div className="strike" style={{ fontSize: compact ? 17 : 23 }}>{num(s.strike)}</div>
              <div className={`c ${pi}`} style={{ ...cell, fontSize: 18 }}>
                <span className={pc} style={{ padding: '8px 12px' }}>{inr(s.put_gex, { sym: false })}</span>
              </div>
              {!compact && <div className={`c ${pi}`} style={cell}>{short(s.d15m_put)}</div>}
              {!compact && <div className={`c ${pi}`} style={cell}><span><span className="dim">1h </span>{short(s.d1h_put)}</span></div>}
            </div>
          )
        }} />
      </div>
    </div>
  )
}

/* ---------------- Compare (rupee GEX vs share GEX) ---------------- */
function Compare({ board, expiries, expiry, setExpiry }) {
  const [range, cycle] = useRange()
  const rows = visibleStrikes(board, range)
  const lot = board.lot
  const template = '1fr 1fr 130px 1fr 1fr'
  return (
    <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
      <div style={{ padding: '22px 30px 10px', display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' }}>
        <div>
          <div style={{ fontSize: 24, fontWeight: 600 }}>GEX conventions compare</div>
          <div className="muted" style={{ fontSize: 17, marginTop: 6 }}>price <b style={{ color: '#fff' }}>{num(board.spot, 2)}</b> · same chain, two conventions</div>
        </div>
        <div style={{ display: 'flex', gap: 8 }}>
          <ExpiryNav expiries={expiries} expiry={expiry} onChange={setExpiry} />
          <button className="icon-btn" onClick={cycle}>{Icon.sliders}</button>
        </div>
      </div>
      <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', padding: '6px 30px 10px' }}>
        <div className="card" style={{ background: 'rgba(255,255,255,0.04)', borderRadius: 12 }}>
          <b style={{ fontSize: 18 }}>Rupee GEX</b>
          <div className="muted" style={{ marginTop: 6 }}>₹ per 1% move · our board</div>
        </div>
        <div className="card" style={{ background: 'rgba(255,255,255,0.04)', borderRadius: 12, textAlign: 'right' }}>
          <b style={{ fontSize: 18 }}>Share GEX</b>
          <div className="muted" style={{ marginTop: 6 }}>net qty dealers trade per 1-point move · call − put · lot {lot}</div>
        </div>
      </div>
      <div className="rows" style={{ padding: '0 30px 20px' }}>
        <div className="cols" style={{ gridTemplateColumns: template, padding: '12px 0' }}>
          <div style={{ textAlign: 'right', paddingRight: 12 }}>CALL GEX</div><div style={{ paddingLeft: 12 }}>PUT GEX</div>
          <div style={{ textAlign: 'center' }}>STRIKE</div><div style={{ textAlign: 'center' }}>NET (Δ QTY)</div><div style={{ textAlign: 'center' }}>NET LOTS</div>
        </div>
        <Rows board={board} rows={rows} open={null} setOpen={() => {}} render={(s) => (
          <div className="r" style={{ gridTemplateColumns: template, height: 54, cursor: 'default' }}>
            <div className={`c ${s.strike < board.spot ? 'itm' : ''}`} style={{ ...cell, justifyContent: 'flex-end' }}>{inr(s.call_gex)}</div>
            <div className={`c ${s.strike > board.spot ? 'itm' : ''}`} style={cell}>{inr(s.put_gex)}</div>
            <div className="c" style={{ textAlign: 'center', fontWeight: 600, fontSize: 17 }}>{num(s.strike)}</div>
            <div className={`c ${s.share_net >= 0 ? 'green' : 'red'}`} style={{ textAlign: 'center', fontWeight: 600, fontSize: 17 }}>{signed(s.share_net)}</div>
            <div className={`c ${s.share_net >= 0 ? 'green' : 'red'}`} style={{ textAlign: 'center', fontSize: 16 }}>{signed(s.share_net / lot, 1)}</div>
          </div>
        )} />
      </div>
    </div>
  )
}

/* ---------------- Timeline ---------------- */
function Timeline({ board }) {
  const strikes = visibleStrikes(board, 25).map((s) => s.strike)
  const [strike, setStrike] = useState(board.levels.call_resistance?.strike ?? strikes[0])
  const s = board.session
  const changes = useMemo(() => {
    const out = []
    let prev = null
    for (const p of s) {
      if (!prev || p.cr !== prev.cr || p.ps !== prev.ps) out.push(p)
      prev = p
    }
    return out.slice(-12).reverse()
  }, [s])
  return (
    <div className="grid" style={{ gap: 20 }}>
      <div className="card">
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <b style={{ fontSize: 20 }}>Strike timeline</b>
          <select value={strike} onChange={(e) => setStrike(Number(e.target.value))}>
            {strikes.map((k) => <option key={k} value={k}>{num(k)}</option>)}
          </select>
          {board.levels.call_resistance && <button className="btn small" onClick={() => setStrike(board.levels.call_resistance.strike)}>Call Resistance</button>}
          {board.levels.put_support && <button className="btn small" onClick={() => setStrike(board.levels.put_support.strike)}>Put Support</button>}
        </div>
        <StrikeHistory symbol={board.symbol} expiry={board.expiry} strike={strike}
          day0={board.replay ? board.session_day : null} upto={board.replay ? board.ts : null} />
      </div>
      <div className="grid g-1-2">
        <div className="card">
          <b style={{ fontSize: 20 }}>Level changes</b>
          <div className="muted" style={{ margin: '6px 0 10px' }}>when Call Resistance / Put Support moved strike</div>
          {changes.length === 0 && <div className="muted">No history yet.</div>}
          {changes.map((p) => (
            <div className="kv" key={p.ts}>
              <span className="mono">{hhmm(p.ts)}</span>
              <span>CR <b className="green">{num(p.cr)}</b> · PS <b className="red">{num(p.ps)}</b></span>
            </div>
          ))}
        </div>
        <div className="card">
          <b style={{ fontSize: 20 }}>Price vs HVL</b>
          <div className="muted" style={{ margin: '6px 0 10px' }}>spot (yellow) and zero-gamma level (purple) through the session</div>
          <LineChart height={260} yFmt={(v) => num(v)} series={[
            { points: s.filter((p) => p.hvl).map((p) => ({ x: p.ts, y: p.hvl })), color: '#a78bfa' },
            { points: s.map((p) => ({ x: p.ts, y: p.spot })), color: '#ffd166' },
          ]} />
        </div>
      </div>
    </div>
  )
}

/* ---------------- page ---------------- */
export default function GexPage(props) {
  const [tab, setTab] = useState(() => localStorage.getItem('gexTab') || 'Graph')
  const [copied, setCopied] = useState(false)
  const pick = (t) => { localStorage.setItem('gexTab', t); setTab(t) }
  const copy = async () => {
    try { await navigator.clipboard.writeText(levelsText(props.board)) } catch { /* clipboard blocked */ }
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }
  return (
    <div className="page">
      <div className="gex-tabs">
        <div className="pills">
          {['Graph', 'Chain', 'Compare', 'Timeline'].map((t) => (
            <button key={t} className={`pill ${tab === t ? 'active' : ''}`} onClick={() => pick(t)}>{t}</button>
          ))}
        </div>
        <div className="right"><button className="btn" onClick={copy}>{Icon.copy}{copied ? 'Copied' : 'Copy levels'}</button></div>
      </div>
      {tab === 'Graph' && <GexGraph {...props} />}
      {tab === 'Chain' && <GexChain {...props} />}
      {tab === 'Compare' && <Compare {...props} />}
      {tab === 'Timeline' && <Timeline {...props} />}
    </div>
  )
}
