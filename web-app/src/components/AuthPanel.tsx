import { useState, type FormEvent } from 'react'
import { ArrowRight, Lock, Mail, ScanLine, ShieldCheck, User as UserIcon } from 'lucide-react'
import { ACCESS_TOKEN_KEY } from '../services/api'
import { getCurrentUser, getErrorMessage, loginUser, registerUser, type User } from '../services/backend'

interface AuthPanelProps {
  onAuthenticated: (user: User) => void
}

function AuthPanel({ onAuthenticated }: AuthPanelProps) {
  const [isRegistering, setIsRegistering] = useState(false)
  const [name, setName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    setLoading(true)
    try {
      if (isRegistering) {
        await registerUser(name, email, password)
      }
      const token = await loginUser(email, password)
      localStorage.setItem(ACCESS_TOKEN_KEY, token)
      onAuthenticated(await getCurrentUser())
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Unable to sign in. Please try again.'))
    } finally {
      setLoading(false)
    }
  }

  return (
    <main className="auth-screen">
      <form className="auth-card page-enter" onSubmit={submit}>
        <div className="brand auth-brand">
          <div className="brand-icon">
            <ScanLine size={20} strokeWidth={2.4} />
          </div>
          <div>
            <h2>ReceiptIQ</h2>
            <span>SMART RECEIPT OCR</span>
          </div>
        </div>
        <p className="eyebrow">{isRegistering ? 'CREATE ACCOUNT' : 'WELCOME BACK'}</p>
        <h1>{isRegistering ? 'Create your account' : 'Sign in to continue'}</h1>
        <p className="subtitle">Your receipts, OCR templates, and payment records are encrypted and private to your account.</p>

        {isRegistering && (
          <label className="form-field">
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
              <UserIcon size={13} color="#a1a1aa" /> Full Name
            </span>
            <input
              autoComplete="name"
              required
              maxLength={100}
              placeholder="Alex Morgan"
              value={name}
              onChange={event => setName(event.target.value)}
            />
          </label>
        )}
        <label className="form-field">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
            <Mail size={13} color="#a1a1aa" /> Email Address
          </span>
          <input
            type="email"
            autoComplete="email"
            required
            placeholder="name@company.com"
            value={email}
            onChange={event => setEmail(event.target.value)}
          />
        </label>
        <label className="form-field">
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: '6px' }}>
            <Lock size={13} color="#a1a1aa" /> Password
          </span>
          <input
            type="password"
            autoComplete={isRegistering ? 'new-password' : 'current-password'}
            minLength={isRegistering ? 8 : undefined}
            required
            placeholder={isRegistering ? 'Minimum 8 characters' : 'Enter your password'}
            value={password}
            onChange={event => setPassword(event.target.value)}
          />
        </label>

        {error && <p className="form-error" role="alert">{error}</p>}
        <button className="primary-button auth-submit" type="submit" disabled={loading}>
          {loading ? 'Please wait…' : isRegistering ? 'Create account' : 'Sign in'}
          {!loading && <ArrowRight size={15} />}
        </button>

        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', gap: '6px', marginTop: '16px', fontSize: '11px', color: '#71717a' }}>
          <ShieldCheck size={13} color="#4ade80" />
          <span>Protected workspace session</span>
        </div>

        <p className="auth-switch">
          {isRegistering ? 'Already registered?' : 'New here?'}{' '}
          <button type="button" onClick={() => {
            setIsRegistering(value => !value)
            setError('')
          }}>
            {isRegistering ? 'Sign in' : 'Create an account'}
          </button>
        </p>
      </form>
    </main>
  )
}

export default AuthPanel
