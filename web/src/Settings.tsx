import { useEffect, useState, type FormEvent } from 'react'
import {
  errorText,
  getSettings,
  inviteManager,
  listManagers,
  saveSettings,
  type Auth,
  type StoreSettings,
  type TeamMember,
} from './api'

const CATEGORIES = ['accessories', 'apparel', 'electronics', 'food', 'footwear', 'home', 'stationery']

/** The store's limits, and the managers who can use this screen. */
export function Settings({ auth }: { auth: Auth }) {
  return (
    <main className="approvals">
      <div className="column">
        <div>
          <h2 className="greeting">Settings</h2>
          <p className="lead">The limits the AI agent follows, and who manages the store.</p>
        </div>
        <Limits auth={auth} />
        <Managers auth={auth} />
      </div>
    </main>
  )
}

function Limits({ auth }: { auth: Auth }) {
  const [form, setForm] = useState<StoreSettings | null>(null)
  const [note, setNote] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    getSettings(auth).then(setForm, (e) => setError(errorText(e)))
  }, [auth])

  async function save(event: FormEvent) {
    event.preventDefault()
    if (!form) return
    setBusy(true)
    setError('')
    setNote('')
    try {
      setForm(await saveSettings(auth, form))
      setNote('Saved. New chats use these limits.')
    } catch (e) {
      setError(errorText(e))
    }
    setBusy(false)
  }

  if (!form) return error ? <p role="alert">{error}</p> : <p className="note">Loading…</p>
  const opened = new Set(form.no_exchange_once_opened)
  return (
    <form className="settings" onSubmit={save}>
      <label>
        Return window, in days
        <input
          type="number"
          min={1}
          max={365}
          required
          value={form.return_window_days}
          onChange={(e) => setForm({ ...form, return_window_days: Number(e.target.value) })}
        />
      </label>
      <label>
        Refunds paid without a manager, up to (dollars)
        <input
          type="number"
          min={0}
          max={10000}
          step={0.01}
          required
          value={form.auto_refund_limit_cents / 100}
          onChange={(e) =>
            setForm({ ...form, auto_refund_limit_cents: Math.round(Number(e.target.value) * 100) })
          }
        />
      </label>
      <fieldset>
        <legend>Kinds of item that cannot be exchanged once opened</legend>
        {CATEGORIES.map((category) => (
          <label key={category} className="check">
            <input
              type="checkbox"
              checked={opened.has(category)}
              onChange={(e) => {
                const next = new Set(opened)
                if (e.target.checked) next.add(category)
                else next.delete(category)
                setForm({ ...form, no_exchange_once_opened: [...next] })
              }}
            />
            {category}
          </label>
        ))}
      </fieldset>
      <p className="note">Your policy text must say the same, or the change is refused.</p>
      {error && <p role="alert">{error}</p>}
      {note && <p className="note">{note}</p>}
      <div className="actions">
        <button className="primary" disabled={busy}>
          Save limits
        </button>
      </div>
    </form>
  )
}

function Managers({ auth }: { auth: Auth }) {
  const [team, setTeam] = useState<TeamMember[] | null>(null)
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    listManagers(auth).then(setTeam, (e) => setError(errorText(e)))
  }, [auth])

  async function invite(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      await inviteManager(auth, email.trim(), name.trim())
      setEmail('')
      setName('')
      setTeam(await listManagers(auth))
    } catch (e) {
      setError(errorText(e))
    }
    setBusy(false)
  }

  return (
    <section className="settings">
      <h3>Managers</h3>
      <ul>
        {team?.map((member) => (
          <li key={member.email}>
            <div className="refund">
              <strong>{member.name}</strong>
              <span className="note">{member.email}</span>
            </div>
            <span className="badge" data-tone={member.joined ? 'good' : undefined}>
              {member.joined ? 'Joined' : 'Invited'}
            </span>
          </li>
        ))}
      </ul>
      <form onSubmit={invite}>
        <label>
          Name
          <input required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label>
          Email
          <input
            type="email"
            required
            maxLength={320}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <p className="note">
          They join by signing in to this app with that email. Send them the app's address.
        </p>
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button className="secondary" disabled={busy}>
            Add manager
          </button>
        </div>
      </form>
    </section>
  )
}
