import { Component } from 'react'

/** Keeps one broken view from blanking the whole app; offers a retry instead. */
export default class ErrorBoundary extends Component {
  state = { error: null }

  static getDerivedStateFromError(error) {
    return { error }
  }

  componentDidCatch(error, info) {
    console.error('View crashed:', error, info?.componentStack)
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="page">
        <div className="err-banner">
          This view hit an error: {String(this.state.error?.message || this.state.error)}{' '}
          <button className="btn small" onClick={() => this.setState({ error: null })}>Retry</button>
        </div>
      </div>
    )
  }
}
