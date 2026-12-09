import '@fontsource-variable/geist'
import '@fontsource/geist-mono/400.css'
import '@fontsource/geist-mono/500.css'
import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import Login from './Login.jsx'
import './styles.css'

// When the server is password-protected (APP_PASSWORD), ask for it before mounting the app.
function Gate() {
  const [state, setState] = useState('checking')
  const check = () => fetch('/api/auth').then((r) => r.json())
    .then((a) => {
      if (a.ok) sessionStorage.removeItem('auth-reload')
      setState(a.required && !a.ok ? 'login' : 'ok')
    })
    .catch(() => setState('ok')) // server unreachable: let the app show its own offline state
  useEffect(() => { check() }, [])
  if (state === 'checking') return null
  if (state === 'login') return <Login onDone={check} />
  return <App />
}

createRoot(document.getElementById('root')).render(<Gate />)
