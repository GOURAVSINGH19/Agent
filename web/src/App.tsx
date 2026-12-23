import { useEffect, useState } from 'react'
import { errorText, listDevUsers, login, type User } from './api'
import { Approvals } from './Approvals'
import { Chat } from './Chat'

type Session = { token: string; user: User }

export default function App() {
  const [session, setSession] = useState<Session | null>(null)

  if (!session) return <SignIn onSignIn={setSession} />
  return (
    <>
      <header>
        <strong>{session.user.store_name} support</strong>
        <span>
          {session.user.name} ({session.user.role}){' '}
          <button className="quiet" onClick={() => setSession(null)}>
            Sign out
          </button>
        </span>
      </header>
      {session.user.role === 'manager' ? (
        <Approvals token={session.token} />
      ) : (
        <Chat token={session.token} />
      )}
    </>
  )
}

function SignIn({ onSignIn }: { onSignIn: (session: Session) => void }) {
  const [users, setUsers] = useState<User[] | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    listDevUsers().then(setUsers, (e) => setError(errorText(e)))
  }, [])

  const stores = [...new Set(users?.map((user) => user.store_name))]

  return (
    <main className="sign-in">
      <h1>Store support</h1>
      <p>Choose a test user. Customers see the chat, managers see refund approvals. Each store only sees its own data.</p>
      {users?.length === 0 && <p>No test users yet. Run the seed command from the README.</p>}
      {stores.map((store) => (
        <section key={store}>
          <h2>{store}</h2>
          {users
            ?.filter((user) => user.store_name === store)
            .map((user) => (
              <button
                key={user.id}
                onClick={() => login(user.id).then(onSignIn, (e) => setError(errorText(e)))}
              >
                {user.name} ({user.role})
              </button>
            ))}
        </section>
      ))}
      {error && <p role="alert">{error}</p>}
    </main>
  )
}
