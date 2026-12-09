import { useEffect, useRef, useState } from 'react'
import { dte, expLong, expShort, hhmm } from './lib.js'

const sv = { fill: 'none', stroke: 'currentColor', strokeWidth: 1.7, strokeLinecap: 'round', strokeLinejoin: 'round' }
export const Icon = {
  dashboard: (
    <svg viewBox="0 0 24 24" {...sv}><rect x="3" y="3" width="7.5" height="9" rx="1.5" /><rect x="13.5" y="3" width="7.5" height="5" rx="1.5" /><rect x="13.5" y="11" width="7.5" height="10" rx="1.5" /><rect x="3" y="15" width="7.5" height="6" rx="1.5" /></svg>
  ),
  gex: (
    <svg viewBox="0 0 24 24" {...sv}><path d="M3 21h18" /><path d="M6 17V9M10 17V5M14 17v-6M18 17V8" /></svg>
  ),
  chart: (
    <svg viewBox="0 0 24 24" {...sv}><path d="M3 3v18h18" /><path d="M7 15l4-5 3 3 5-7" /></svg>
  ),
  calc: (
    <svg viewBox="0 0 24 24" {...sv}><rect x="5" y="3" width="14" height="18" rx="2" /><path d="M8 7h8M8 11h.01M12 11h.01M16 11h.01M8 15h.01M12 15h.01M16 15h.01M8 18h.01M12 18h.01M16 18h.01" /></svg>
  ),
  plug: (
    <svg viewBox="0 0 24 24" {...sv}><circle cx="6" cy="6" r="2.5" /><circle cx="18" cy="6" r="2.5" /><circle cx="6" cy="18" r="2.5" /><circle cx="18" cy="18" r="2.5" /><path d="M8 8l8 8M16 8l-8 8" /></svg>
  ),
  copy: (
    <svg viewBox="0 0 24 24" {...sv} width="18" height="18"><rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" /></svg>
  ),
  sliders: (
    <svg viewBox="0 0 24 24" {...sv} width="18" height="18"><path d="M4 7h10M18 7h2M4 17h4M12 17h8" /><circle cx="16" cy="7" r="2" /><circle cx="10" cy="17" r="2" /></svg>
  ),
  cal: (
    <svg viewBox="0 0 24 24" {...sv} width="20" height="20"><rect x="3" y="5" width="18" height="16" rx="2" /><path d="M3 10h18M8 3v4M16 3v4" /></svg>
  ),
  close: (
    <svg viewBox="0 0 24 24" {...sv} width="16" height="16"><path d="M6 6l12 12M18 6L6 18" /></svg>
  ),
}

export function ExpiryNav({ expiries, expiry, onChange, variant = 'pill' }) {
  const i = expiries.indexOf(expiry)
  const prev = () => i > 0 && onChange(expiries[i - 1])
  const next = () => i >= 0 && i < expiries.length - 1 && onChange(expiries[i + 1])
  if (variant === 'box') {
    return (
      <div className="expiry-box">
        <span className="muted">{Icon.cal}</span>
        <span>{expLong(expiry)} · {dte(expiry)}DTE</span>
        <button className="icon-btn ghost" disabled={i <= 0} onClick={prev}>‹</button>
        <button className="icon-btn ghost" disabled={i >= expiries.length - 1} onClick={next}>›</button>
      </div>
    )
  }
  return (
    <div className="expiry-nav">
      <button className="expiry-pill" title="Expiry">{expShort(expiry)} · {dte(expiry)}DTE</button>
      <button className="icon-btn ghost" disabled={i <= 0} onClick={prev}>‹</button>
      <button className="icon-btn" disabled={i >= expiries.length - 1} onClick={next}>›</button>
    </div>
  )
}

/** Re-keys its child whenever `value` changes so the .flash highlight replays. */
export function Flash({ value, children, className = '' }) {
  return <span key={String(value)} className={`flash ${className}`}>{children ?? value}</span>
}

export function useWidth() {
  const ref = useRef(null)
  const [w, setW] = useState(600)
  useEffect(() => {
    if (!ref.current) return
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, e.contentRect.width)))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])
  return [ref, w]
}

/** Tick-arc gauge: call share in green from the left, put share in red. */
export function Gauge({ callShare }) {
  const N = 72
  const cx = 200, cy = 205, r1 = 176, r2 = 150
  const nCall = Math.round(N * callShare)
  const ticks = []
  for (let i = 0; i < N; i++) {
    const a = ((215 - (250 * i) / (N - 1)) * Math.PI) / 180
    const long = i % 6 === 0
    const ri = long ? r2 - 6 : r2
    const t = i / (N - 1)
    const color = i < nCall ? `hsl(${155 - t * 25}, 68%, ${52 + t * 8}%)` : `hsl(${352 + t * 30}, 95%, ${64 - t * 4}%)`
    ticks.push(
      <line key={i} x1={cx + r1 * Math.cos(a)} y1={cy - r1 * Math.sin(a)} x2={cx + ri * Math.cos(a)} y2={cy - ri * Math.sin(a)}
        stroke={color} strokeWidth={long ? 3.4 : 2.6} strokeLinecap="round" style={{ animationDelay: `${i * 9}ms` }} />,
    )
  }
  return (
    <svg viewBox="0 0 400 330" width="100%" height="100%" style={{ position: 'absolute', inset: 0, overflow: 'visible' }}>
      <defs>
        <filter id="tickGlow" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation="3" result="b" />
          <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
        </filter>
      </defs>
      <g filter="url(#tickGlow)">{ticks}</g>
    </svg>
  )
}

/**
 * Minimal responsive SVG line chart.
 * series: [{ points: [{x, y}], color, width?, signed? }]  (signed → green above 0, red below)
 */
export function LineChart({ series, height = 220, yFmt = (v) => v, zero = false, tag = true, symmetric = false, xFmt = hhmm }) {
  const [ref, w] = useWidth()
  const uid = useRef(Math.random().toString(36).slice(2)).current
  const pad = { l: 8, r: 104, t: 14, b: 30 }
  const all = series.flatMap((s) => s.points)
  if (all.length < 2) {
    return <div ref={ref} style={{ height, display: 'grid', placeItems: 'center' }} className="muted">Collecting intraday history…</div>
  }
  const xs = all.map((p) => p.x), ys = all.map((p) => p.y)
  const x0 = Math.min(...xs), x1 = Math.max(...xs)
  let y0 = Math.min(...ys), y1 = Math.max(...ys)
  if (symmetric) {
    const m = Math.max(Math.abs(y0), Math.abs(y1)) * 1.15 || 1
    y0 = -m
    y1 = m
  } else {
    if (zero) { y0 = Math.min(y0, 0); y1 = Math.max(y1, 0) }
    const p = (y1 - y0) * 0.12 || Math.abs(y1) * 0.05 || 1
    y0 -= p
    y1 += p
  }
  const W = w, H = height
  const X = (x) => pad.l + ((x - x0) / (x1 - x0 || 1)) * (W - pad.l - pad.r)
  const Y = (y) => pad.t + (1 - (y - y0) / (y1 - y0 || 1)) * (H - pad.t - pad.b)
  const zeroY = Math.min(H, Math.max(0, Y(0)))
  const path = (pts) => pts.map((p, i) => `${i ? 'L' : 'M'}${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`).join('')

  const ticks = []
  const step = (x1 - x0) > 4 * 3600 ? 3600 : (x1 - x0) > 3600 ? 1800 : 600
  // align ticks to IST clock (UTC+5:30)
  for (let t = Math.ceil((x0 + 19800) / step) * step - 19800; t <= x1; t += step) ticks.push(t)

  return (
    <div ref={ref} style={{ width: '100%' }}>
      <svg width={W} height={H} style={{ display: 'block' }}>
        <defs>
          <clipPath id={`above-${uid}`}><rect x="0" y="0" width={W} height={zeroY} /></clipPath>
          <clipPath id={`below-${uid}`}><rect x="0" y={zeroY} width={W} height={Math.max(0, H - zeroY)} /></clipPath>
        </defs>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={X(t)} x2={X(t)} y1={pad.t} y2={H - pad.b} stroke="rgba(255,255,255,0.05)" />
            <text x={X(t)} y={H - 8} fill="#8b92a1" fontSize="13" textAnchor="middle" fontFamily="Geist Variable, Geist, sans-serif">{xFmt(t)}</text>
          </g>
        ))}
        {(() => {
          // hide an axis label when a series' value tag sits on top of it
          const tagYs = tag ? series.filter((s) => s.points.length).map((s) => Y(s.points[s.points.length - 1].y)) : []
          const clear = (y) => tagYs.every((t) => Math.abs(t - y) > 20)
          const yTop = pad.t + 4, yBot = H - pad.b - 8
          return (
            <>
              {clear(yTop) && <text x={W - 8} y={yTop + 8} fill="#8b92a1" fontSize="12" textAnchor="end" fontFamily="Geist Variable, Geist, sans-serif">{yFmt(y1)}</text>}
              {clear(yBot) && <text x={W - 8} y={yBot + 4} fill="#8b92a1" fontSize="12" textAnchor="end" fontFamily="Geist Variable, Geist, sans-serif">{yFmt(y0)}</text>}
            </>
          )
        })()}
        {zero && <line x1={pad.l} x2={W - pad.r} y1={zeroY} y2={zeroY} stroke="rgba(255,255,255,0.12)" />}
        {series.map((s, i) => {
          const d = path(s.points)
          const last = s.points[s.points.length - 1]
          const col = s.signed ? (last.y >= 0 ? '#3ddc97' : '#ff5d6c') : s.color
          const common = { d, fill: 'none', strokeWidth: s.width || 2, strokeLinejoin: 'round', strokeLinecap: 'round', pathLength: 1, className: 'draw' }
          return (
            <g key={i}>
              {s.signed ? (
                <>
                  <path {...common} stroke="#3ddc97" clipPath={`url(#above-${uid})`} style={{ filter: 'drop-shadow(0 0 6px rgba(61,220,151,0.5))' }} />
                  <path {...common} stroke="#ff5d6c" clipPath={`url(#below-${uid})`} style={{ filter: 'drop-shadow(0 0 6px rgba(255,93,108,0.5))' }} />
                </>
              ) : (
                <path {...common} stroke={s.color} style={{ filter: `drop-shadow(0 0 5px ${s.color}88)` }} />
              )}
              {tag && (
                <>
                  <line x1={pad.l} x2={W - pad.r} y1={Y(last.y)} y2={Y(last.y)} stroke={col} strokeDasharray="2 4" opacity="0.7" />
                  <rect x={W - pad.r + 4} y={Y(last.y) - 11} width={pad.r - 8} height={22} rx="3" fill={col} />
                  <text x={W - 10} y={Y(last.y) + 5} fill="#fff" fontSize="13" textAnchor="end" fontFamily="Geist Variable, Geist, sans-serif">{yFmt(last.y)}</text>
                </>
              )}
            </g>
          )
        })}
      </svg>
    </div>
  )
}
