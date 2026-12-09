import { useEffect, useState } from 'react'
import { api, apiPost, num } from './lib.js'

const rupee = (v) => (Number.isFinite(v) ? '₹' + num(v, 0) : '—')

function Field({ label, value, onChange, step = 'any', suffix }) {
  return (
    <div className="field">
      <label>{label}{suffix ? ` (${suffix})` : ''}</label>
      <input type="number" step={step} value={value} onChange={(e) => onChange(e.target.value === '' ? '' : Number(e.target.value))} />
    </div>
  )
}

/* ---------------- Calculator ---------------- */
export function Calculator({ board, symbols }) {
  const [sym, setSym] = useState(board?.symbol || 'NIFTY')
  const lotOf = (s) => symbols.find((x) => x.symbol === s)?.lot || 1
  const [lot, setLot] = useState(lotOf(sym))
  useEffect(() => setLot(lotOf(sym)), [sym, symbols]) // eslint-disable-line react-hooks/exhaustive-deps

  // position sizing
  const [capital, setCapital] = useState(200000)
  const [riskPct, setRiskPct] = useState(2)
  const [entry, setEntry] = useState(120)
  const [stop, setStop] = useState(95)
  const riskPerLot = Math.max(0, (entry - stop) * lot)
  const riskBudget = (capital * riskPct) / 100
  const lotsByRisk = riskPerLot > 0 ? Math.floor(riskBudget / riskPerLot) : 0
  const lotsByCap = entry > 0 ? Math.floor(capital / (entry * lot)) : 0
  const lots = Math.min(lotsByRisk, lotsByCap)

  // income planner
  const [target, setTarget] = useState(5000)
  const [ptsPerTrade, setPtsPerTrade] = useState(10)
  const [trades, setTrades] = useState(2)
  const [winRate, setWinRate] = useState(60)
  const [lossPts, setLossPts] = useState(8)
  const [prem, setPrem] = useState(120)
  const expPerLot = trades * lot * ((winRate / 100) * ptsPerTrade - (1 - winRate / 100) * lossPts)
  const lotsNeeded = expPerLot > 0 ? Math.ceil(target / expPerLot) : null
  const capitalNeeded = lotsNeeded ? lotsNeeded * lot * prem : null

  return (
    <div className="page">
      <h1 className="dash-title">Calculator</h1>
      <div style={{ display: 'flex', gap: 12, alignItems: 'center', marginBottom: 20 }}>
        <select value={sym} onChange={(e) => setSym(e.target.value)}>
          {symbols.map((s) => <option key={s.symbol}>{s.symbol}</option>)}
        </select>
        <span className="muted">lot size</span>
        <input type="number" value={lot} style={{ width: 100 }} onChange={(e) => setLot(Number(e.target.value) || 1)} />
      </div>
      <div className="grid" style={{ gridTemplateColumns: '1fr 1fr' }}>
        <div className="card">
          <div className="caps" style={{ marginBottom: 16 }}>Position sizing (options buying)</div>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Field label="Capital" suffix="₹" value={capital} onChange={setCapital} />
            <Field label="Risk per trade" suffix="%" value={riskPct} onChange={setRiskPct} />
            <Field label="Entry premium" suffix="₹" value={entry} onChange={setEntry} />
            <Field label="Stop-loss premium" suffix="₹" value={stop} onChange={setStop} />
          </div>
          <div className="muted" style={{ marginTop: 8 }}>Lots to trade</div>
          <div className="result">{lots} <span className="muted" style={{ fontSize: 18 }}>lots · {num(lots * lot)} qty</span></div>
          <div className="kv"><span className="muted">Risk budget</span><span>{rupee(riskBudget)}</span></div>
          <div className="kv"><span className="muted">Risk per lot</span><span>{rupee(riskPerLot)}</span></div>
          <div className="kv"><span className="muted">Capital deployed</span><span>{rupee(lots * lot * entry)}</span></div>
          <div className="kv"><span className="muted">Max loss at stop</span><span className="red">{rupee(lots * riskPerLot)}</span></div>
          {lotsByCap < lotsByRisk && <div className="muted" style={{ marginTop: 10, fontSize: 13 }}>Capped by available capital, not risk.</div>}
        </div>
        <div className="card">
          <div className="caps" style={{ marginBottom: 16 }}>Income planner</div>
          <div className="grid" style={{ gridTemplateColumns: '1fr 1fr', gap: 12 }}>
            <Field label="Daily income target" suffix="₹" value={target} onChange={setTarget} />
            <Field label="Avg premium paid" suffix="₹" value={prem} onChange={setPrem} />
            <Field label="Points captured on wins" value={ptsPerTrade} onChange={setPtsPerTrade} />
            <Field label="Points lost on losses" value={lossPts} onChange={setLossPts} />
            <Field label="Trades per day" value={trades} onChange={setTrades} step="1" />
            <Field label="Win rate" suffix="%" value={winRate} onChange={setWinRate} />
          </div>
          <div className="muted" style={{ marginTop: 8 }}>Lots needed per trade</div>
          <div className="result">{lotsNeeded ?? '—'} <span className="muted" style={{ fontSize: 18 }}>{lotsNeeded ? `lots · capital ${rupee(capitalNeeded)}` : 'negative expectancy'}</span></div>
          <div className="kv"><span className="muted">Expected per lot per day</span><span className={expPerLot >= 0 ? 'green' : 'red'}>{rupee(expPerLot)}</span></div>
          <div className="kv"><span className="muted">Expected monthly (20 days)</span><span>{lotsNeeded ? rupee(lotsNeeded * expPerLot * 20) : '—'}</span></div>
          <div className="kv"><span className="muted">Return on capital / month</span><span>{lotsNeeded ? `${num((lotsNeeded * expPerLot * 20 / capitalNeeded) * 100, 1)}%` : '—'}</span></div>
        </div>
      </div>
      <div className="footnote" style={{ fontSize: 13 }}>Planning tool only. It ignores brokerage, STT, slippage and gap risk. Not investment advice.</div>
    </div>
  )
}

/* ---------------- Integrations (Dhan) ---------------- */
export function Integrations({ symbols, onSaved }) {
  const [s, setS] = useState(null)
  const [token, setToken] = useState('')
  const [clientId, setClientId] = useState('')
  const [check, setCheck] = useState(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api('settings').then((d) => { setS(d); setClientId(d.client_id || '') }).catch((e) => setCheck({ ok: false, message: e.message }))
  }, [])
  if (!s) return <div className="page muted">Loading…</div>

  const save = async (patch) => {
    setBusy(true)
    setCheck(null)
    try {
      const r = await apiPost('settings', patch)
      setS(r.settings)
      setClientId(r.settings.client_id || '')
      setToken('')
      setCheck(r.check || { ok: true, message: r.mode === 'demo' ? 'Saved. Running on demo data.' : 'Saved.' })
      onSaved?.()
    } catch (e) {
      setCheck({ ok: false, message: e.message })
    } finally {
      setBusy(false)
    }
  }
  const exp = s.token_expires ? new Date(s.token_expires * 1000) : null
  const expired = exp && exp < new Date()
  const togglePoll = (sym) => {
    const list = s.poll_symbols.includes(sym) ? s.poll_symbols.filter((x) => x !== sym) : [...s.poll_symbols, sym]
    setS({ ...s, poll_symbols: list })
  }

  return (
    <div className="page" style={{ maxWidth: 1100 }}>
      <h1 className="dash-title">Integrations</h1>
      <div className="card" style={{ marginBottom: 20 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div style={{ fontSize: 22, fontWeight: 600 }}>Dhan</div>
            <div className="muted">Option chain, greeks and intraday candles via DhanHQ v2 APIs</div>
          </div>
          <span className="status">
            <span className="dot" style={{ background: s.has_token && !s.demo ? (expired ? 'var(--red)' : 'var(--green)') : 'var(--purple)' }} />
            {s.has_token && !s.demo ? (expired ? 'Token expired' : 'Connected') : 'Demo data'}
          </span>
        </div>
        <div style={{ marginTop: 20 }}>
          <div className="field">
            <label>Access token {s.has_token && <span className="mono">(saved: {s.token_hint})</span>}</label>
            <textarea rows={3} placeholder="Paste your Dhan access token (eyJ…)" value={token} onChange={(e) => setToken(e.target.value)} />
          </div>
          <div className="field" style={{ maxWidth: 360 }}>
            <label>Client ID (auto-detected from the token if left blank)</label>
            <input value={clientId} onChange={(e) => setClientId(e.target.value)} placeholder="1000000001" />
          </div>
          {exp && <div className={expired ? 'red' : 'muted'} style={{ marginBottom: 12 }}>Token {expired ? 'expired' : 'expires'} {exp.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</div>}
          <div style={{ display: 'flex', gap: 10 }}>
            <button className="btn primary" disabled={busy} onClick={() => save({ access_token: token, client_id: clientId, demo: false })}>
              {busy ? 'Checking…' : 'Save & test connection'}
            </button>
            {s.has_token && <button className="btn" onClick={() => save({ clear_token: true })}>Remove token</button>}
          </div>
          {check && <div className={`notice ${check.ok ? 'ok' : 'err'}`} style={{ marginTop: 14 }}>{check.message}</div>}
          <div className="muted" style={{ marginTop: 16, fontSize: 13, lineHeight: 1.6 }}>
            Get a token at web.dhan.co → My Profile → <b>Access DhanHQ APIs</b> → Generate access token. Tokens are valid for about 24 hours.
            The token is stored only on this machine in <span className="mono">data/settings.json</span> and is sent only to api.dhan.co.
            Your Dhan account needs the Data API plan for option chain and chart data.
          </div>
        </div>
      </div>

      <TelegramCard />

      <div className="card">
        <div style={{ fontSize: 20, fontWeight: 600, marginBottom: 14 }}>Engine settings</div>
        <div className="field">
          <label>Indices polled continuously during market hours (Dhan allows one option-chain call every 3s, so each extra index slows the refresh)</label>
          <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
            {symbols.map((x) => (
              <label key={x.symbol} className="toggle"><input type="checkbox" checked={s.poll_symbols.includes(x.symbol)} onChange={() => togglePoll(x.symbol)} />{x.label || x.symbol}</label>
            ))}
          </div>
        </div>
        <div className="field">
          <label>Lot sizes (update when NSE/BSE revise them)</label>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
            {Object.entries(s.lot_sizes).map(([k, v]) => (
              <div key={k} style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span className="muted" style={{ fontSize: 13 }}>{k}</span>
                <input type="number" value={v} style={{ width: 80 }} onChange={(e) => setS({ ...s, lot_sizes: { ...s.lot_sizes, [k]: Number(e.target.value) } })} />
              </div>
            ))}
          </div>
        </div>
        <label className="toggle" style={{ marginBottom: 10 }}>
          <input type="checkbox" checked={s.oi_in_contracts} onChange={(e) => setS({ ...s, oi_in_contracts: e.target.checked })} />
          Option-chain OI is in contracts (multiply by lot size). Leave off if Dhan reports OI in quantity.
        </label>
        <br />
        <label className="toggle" style={{ marginBottom: 16 }}>
          <input type="checkbox" checked={s.demo} onChange={(e) => setS({ ...s, demo: e.target.checked })} />
          Force demo data (ignore token)
        </label>
        <div className="field" style={{ maxWidth: 240 }}>
          <label>Risk-free rate (for gamma re-pricing)</label>
          <input type="number" step="0.005" value={s.risk_free_rate} onChange={(e) => setS({ ...s, risk_free_rate: Number(e.target.value) })} />
        </div>
        <button className="btn primary" disabled={busy} onClick={() => save({
          poll_symbols: s.poll_symbols, lot_sizes: s.lot_sizes, oi_in_contracts: s.oi_in_contracts, demo: s.demo, risk_free_rate: s.risk_free_rate,
        })}>Save settings</button>
      </div>
    </div>
  )
}

/* ---------------- Telegram alerts ---------------- */
function TelegramCard() {
  const [a, setA] = useState(null)
  const [token, setToken] = useState('')
  const [chat, setChat] = useState('')
  const [ratio, setRatio] = useState(2)
  const [msg, setMsg] = useState(null)
  const [busy, setBusy] = useState(false)

  const load = (d) => { setA(d); setChat(d.chat_id || ''); setRatio(d.ratio) }
  useEffect(() => { api('alerts').then(load).catch((e) => setMsg({ ok: false, message: e.message })) }, [])
  if (!a) return null

  const run = async (fn) => {
    setBusy(true)
    setMsg(null)
    try { setMsg(await fn()) } catch (e) { setMsg({ ok: false, message: e.message }) } finally { setBusy(false) }
  }
  const save = (patch) => run(async () => {
    const d = await apiPost('alerts', patch)
    load(d)
    setToken('')
    return { ok: true, message: 'Saved.' }
  })
  const fmtT = (t) => new Date(t * 1000).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
  const on = a.enabled && a.has_token && a.chat_id

  return (
    <div className="card" style={{ marginBottom: 20 }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <div>
          <div style={{ fontSize: 22, fontWeight: 600 }}>Telegram alerts</div>
          <div className="muted">Near-expiry (0DTE) call GEX vs put GEX: alert when one side is {ratio}× the other</div>
        </div>
        <span className="status">
          <span className="dot" style={{ background: on ? (a.last_error ? 'var(--red)' : 'var(--green)') : 'var(--purple)' }} />
          {on ? (a.last_error ? 'Send failing' : 'On') : 'Off'}
        </span>
      </div>
      <div style={{ marginTop: 20 }}>
        <div className="field" style={{ maxWidth: 520 }}>
          <label>Bot token {a.has_token && <span className="mono">(saved: {a.token_hint})</span>}</label>
          <input type="password" autoComplete="off" placeholder="123456789:AA…" value={token} onChange={(e) => setToken(e.target.value)} />
        </div>
        <div style={{ display: 'flex', gap: 16, flexWrap: 'wrap' }}>
          <div className="field" style={{ width: 220 }}>
            <label>Chat ID</label>
            <input value={chat} onChange={(e) => setChat(e.target.value)} placeholder="123456789 or -100…" />
          </div>
          <div className="field" style={{ width: 160 }}>
            <label>Ratio (×)</label>
            <input type="number" step="0.1" min="1.1" max="20" value={ratio} onChange={(e) => setRatio(Number(e.target.value))} />
          </div>
        </div>
        <label className="toggle" style={{ marginBottom: 14 }}>
          <input type="checkbox" checked={a.enabled} onChange={(e) => save({ enabled: e.target.checked })} />
          Send alerts
        </label>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          <button className="btn primary" disabled={busy} onClick={() => save({ token, chat_id: chat, ratio })}>Save</button>
          <button className="btn" disabled={busy || !a.has_token || !a.chat_id} onClick={() => run(() => apiPost('alerts/test', {}))}>Send test message</button>
          {a.has_token && <button className="btn" disabled={busy} onClick={() => save({ clear_token: true })}>Remove token</button>}
        </div>
        {msg && <div className={`notice ${msg.ok ? 'ok' : 'err'}`} style={{ marginTop: 14 }}>{msg.message}</div>}
        {a.last_error && <div className="notice err" style={{ marginTop: 14 }}>Last send failed: {a.last_error}</div>}
        {a.recent.length > 0 && (
          <div style={{ marginTop: 18 }}>
            <div className="muted" style={{ fontSize: 13, marginBottom: 6 }}>Recent alerts</div>
            {a.recent.map((r) => (
              <div key={r.t} className="mono" style={{ fontSize: 13, lineHeight: 1.8 }}>
                {fmtT(r.t)} · {r.symbol} {r.expiry} · <span className={r.side === 'calls' ? 'green' : 'red'}>{r.side === 'calls' ? 'Calls' : 'Puts'} {r.ratio}×</span>
              </div>
            ))}
          </div>
        )}
        <div className="muted" style={{ marginTop: 16, fontSize: 13, lineHeight: 1.6 }}>
          Checked on every refresh of each polled market's nearest expiry while it is open. After an alert, the same side alerts again
          only once the ratio has dropped below {(ratio * 0.9).toFixed(1)}× and at least 15 min have passed; a flip to the other side alerts at once.
          The token is stored on the server only and never shown again in full.
        </div>
      </div>
    </div>
  )
}
