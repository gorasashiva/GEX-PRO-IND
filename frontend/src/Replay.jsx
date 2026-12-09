import { useEffect, useMemo } from 'react'
import { dayLong, expLong, hhmm, hhmmss } from './lib.js'

const SPEEDS = [[60, '1 min/s'], [300, '5 min/s'], [900, '15 min/s']]

/** Index of the last time ≤ ts (0 if ts is before the first). */
export function timeIndex(times, ts) {
  let lo = 0, hi = times.length - 1, best = 0
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    if (times[mid] <= ts) { best = mid; lo = mid + 1 } else hi = mid - 1
  }
  return best
}

/** Sessions recorded for `symbol`, keyed by day (newest first). */
export function daysFor(index, symbol) {
  return index
    .map((d) => ({ day: d.day, sessions: d.sessions.filter((s) => s.symbol === symbol) }))
    .filter((d) => d.sessions.length)
}

export function ReplayBar({ index, symbol, replay, setReplay, times, onExit }) {
  const days = useMemo(() => daysFor(index, symbol), [index, symbol])
  const day = days.find((d) => d.day === replay.day)
  const sessions = day?.sessions || []
  const sess = sessions.find((s) => s.expiry === replay.expiry)
  const i = times.length ? timeIndex(times, replay.ts) : 0
  const atEnd = times.length > 0 && i >= times.length - 1
  const set = (patch) => setReplay((r) => ({ ...r, ...patch }))

  // playback: advance the clock `speed` seconds of market time per real second
  useEffect(() => {
    if (!replay.playing || !times.length) return
    const id = setInterval(() => {
      setReplay((r) => {
        const next = r.ts + r.speed / 4
        const last = times[times.length - 1]
        return next >= last ? { ...r, ts: last, playing: false } : { ...r, ts: next }
      })
    }, 250)
    return () => clearInterval(id)
  }, [replay.playing, times, setReplay])

  const step = (d) => times.length && set({ playing: false, ts: times[Math.max(0, Math.min(times.length - 1, i + d))] })
  const play = () => set(atEnd ? { ts: times[0], playing: true } : { playing: !replay.playing })
  const pickDay = (d) => {
    const ss = days.find((x) => x.day === d)?.sessions || []
    const keep = ss.find((s) => s.expiry === replay.expiry)
    set({ day: d, expiry: (keep || ss[0])?.expiry, ts: 0, playing: false })
  }

  if (!days.length) {
    return (
      <div className="replay-bar">
        <span className="replay-tag"><span className="rec" />Replay</span>
        <span className="muted">No recorded sessions for {symbol} yet. Data is saved while the platform runs during market hours.</span>
        <span style={{ flex: 1 }} />
        <button className="btn small" onClick={onExit}>Back to live</button>
      </div>
    )
  }

  return (
    <div className="replay-bar">
      <span className="replay-tag"><span className="rec" />Replay</span>
      <select value={replay.day || ''} onChange={(e) => pickDay(e.target.value)} title="Session day">
        {days.map((d) => <option key={d.day} value={d.day}>{dayLong(d.day)}</option>)}
      </select>
      <select value={replay.expiry || ''} onChange={(e) => set({ expiry: e.target.value, ts: 0, playing: false })} title="Expiry">
        {sessions.map((s) => <option key={s.expiry} value={s.expiry}>{expLong(s.expiry)} exp{s.src === 'demo' ? ' · demo' : ''}</option>)}
      </select>
      <div className="replay-ctl">
        <button className="icon-btn ghost" title="Session open" onClick={() => step(-1e9)}>⏮</button>
        <button className="icon-btn ghost" title="Back one snapshot" onClick={() => step(-1)}>‹</button>
        <button className="icon-btn play" title={replay.playing ? 'Pause' : 'Play'} onClick={play}>{replay.playing ? '❚❚' : '▶'}</button>
        <button className="icon-btn ghost" title="Forward one snapshot" onClick={() => step(1)}>›</button>
        <button className="icon-btn ghost" title="Session close" onClick={() => step(1e9)}>⏭</button>
      </div>
      <span className="replay-time mono">{times.length ? hhmmss(times[i]) : '--:--:--'}</span>
      <div className="replay-track">
        <input type="range" min={0} max={Math.max(0, times.length - 1)} value={i}
          onChange={(e) => set({ playing: false, ts: times[Number(e.target.value)] })}
          style={{ '--p': times.length > 1 ? `${(i / (times.length - 1)) * 100}%` : '0%' }} />
        <div className="replay-ends muted">
          <span>{times.length ? hhmm(times[0]) : ''}</span>
          <span>{sess ? `${sess.count.toLocaleString('en-IN')} snapshots` : ''}</span>
          <span>{times.length ? hhmm(times[times.length - 1]) : ''}</span>
        </div>
      </div>
      <select value={replay.speed} onChange={(e) => set({ speed: Number(e.target.value) })} title="Playback speed">
        {SPEEDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
      </select>
      <button className="btn small" onClick={onExit}>Back to live</button>
    </div>
  )
}
