import { useState } from 'react'

/** Shown instead of the app when the server has a password set and this browser has no session. */
export default function Login({ onDone }) {
  const [pw, setPw] = useState('')
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setErr(null)
    try {
      const r = await fetch('/api/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: pw }) })
      if (!r.ok) {
        let msg = 'Login failed'
        try { msg = (await r.json()).detail || msg } catch { /* ignore */ }
        throw new Error(msg)
      }
      onDone()
    } catch (e2) {
      setErr(e2.message)
      setBusy(false)
    }
  }

  return (
    <div className="login-wrap">
      <form className="card glass login-card" onSubmit={submit}>
        <h1>GEX India</h1>
        <p className="muted">Enter the app password to continue.</p>
        <input type="password" autoFocus autoComplete="current-password" placeholder="Password"
          value={pw} onChange={(e) => setPw(e.target.value)} aria-label="Password" />
        {err && <div className="login-err" role="alert">{err}</div>}
        <button className="btn primary" disabled={busy || !pw}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </div>
  )
}
