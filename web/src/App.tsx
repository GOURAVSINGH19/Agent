import { useAuth, useClerk, SignIn } from '@clerk/react'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { errorText, me, type Auth, type User } from './api'
import { Approvals } from './Approvals'
import { Chat } from './Chat'

/** Each store links to the app as ?store=its-slug. Kept for the trip through Clerk. */
function chosenStore(): string {
  const named = new URLSearchParams(window.location.search).get('store')
  if (named) sessionStorage.setItem('store', named)
  return named ?? sessionStorage.getItem('store') ?? ''
}

export default function App() {
  const { isLoaded, isSignedIn, userId } = useAuth()
  const store = chosenStore()

  if (!store) {
    return <Notice>Open the support link from your store. It ends in ?store= and its name.</Notice>
  }
  if (!isLoaded) return <Notice>Loading…</Notice>
  if (!isSignedIn) {
    return (
      <main className="sign-in">
        <SignIn routing="hash" fallbackRedirectUrl={`/?store=${encodeURIComponent(store)}`} />
      </main>
    )
  }
  // The key starts everything again when another person signs in.
  return <Account key={userId} store={store} />
}

function Account({ store }: { store: string }) {
  const { getToken } = useAuth()
  const { signOut } = useClerk()
  const [user, setUser] = useState<User | null>(null)
  const [error, setError] = useState('')

  // The pages reload when `auth` changes, so it must not change on every render.
  const latestGetToken = useRef(getToken)
  useEffect(() => {
    latestGetToken.current = getToken
  }, [getToken])
  const auth = useMemo<Auth>(() => ({ getToken: () => latestGetToken.current(), store }), [store])

  useEffect(() => {
    me(auth).then(setUser, (e) => setError(errorText(e)))
  }, [auth])

  if (error) {
    return (
      <Notice>
        <span role="alert">{error}</span>
        <button className="secondary" onClick={() => signOut()}>
          Sign out
        </button>
      </Notice>
    )
  }
  if (!user) return <Notice>Loading…</Notice>
  return (
    <>
      <header>
        <strong className="brand">{user.store_name} support</strong>
        <div className="account">
          <span>{user.name}</span>
          <span className="role">{user.role}</span>
          <button className="secondary" onClick={() => signOut()}>
            Sign out
          </button>
        </div>
      </header>
      {user.role === 'manager' ? <Approvals auth={auth} /> : <Chat auth={auth} />}
    </>
  )
}

function Notice({ children }: { children: ReactNode }) {
  return (
    <main className="sign-in">
      <p className="empty">{children}</p>
    </main>
  )
}
