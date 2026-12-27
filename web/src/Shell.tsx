import { useEffect, useRef, useState, type ReactNode } from 'react'
import type { User } from './api'
import { Icon } from './Icon'
import { applyTheme, savedTheme, THEMES, type Theme } from './theme'

/** Below this width the side panels cover the page. The same number is in index.css. */
const isNarrow = () => window.matchMedia('(max-width: 860px)').matches

type Props = {
  user: User
  onSignOut: () => void
  title: string
  /** What the sidebar holds. Call `close` after a choice, so a phone shows the page again. */
  sidebar: (close: () => void) => ReactNode
  actions?: ReactNode
  children: ReactNode
}

/** The sidebar and top bar around the customer's chat and the manager's pages. */
export function Shell({ user, onSignOut, title, sidebar, actions, children }: Props) {
  const [open, setOpen] = useState(() => !isNarrow())
  const closeIfNarrow = () => {
    if (isNarrow()) setOpen(false)
  }

  return (
    <div className="shell">
      {open && <button className="backdrop" aria-label="Close menu" onClick={() => setOpen(false)} />}
      <aside
        className="sidebar"
        data-open={open}
        inert={!open}
        onKeyDown={(e) => e.key === 'Escape' && closeIfNarrow()}
      >
        <div className="sidebar-inner">
          <div className="brand">
            <span className="mark" aria-hidden="true">
              {user.store_name.charAt(0)}
            </span>
            <strong>{user.store_name}</strong>
            <button className="ghost" aria-label="Close sidebar" onClick={() => setOpen(false)}>
              <Icon name="sidebar" />
            </button>
          </div>
          {sidebar(closeIfNarrow)}
          <Account user={user} onSignOut={onSignOut} />
        </div>
      </aside>
      <div className="page">
        <header className="topbar">
          {!open && (
            <button className="ghost" aria-label="Open sidebar" onClick={() => setOpen(true)}>
              <Icon name="sidebar" />
            </button>
          )}
          <h1>{title}</h1>
          {actions}
        </header>
        {children}
      </div>
    </div>
  )
}

function Account({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const [open, setOpen] = useState(false)
  const [theme, setTheme] = useState<Theme>(savedTheme)
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    if (!open) return
    const onPointer = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      trigger.current?.focus()
    }
    document.addEventListener('pointerdown', onPointer)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  return (
    <div className="account" ref={root}>
      {open && (
        <div className="menu">
          <div className="themes" role="group" aria-label="Theme">
            {THEMES.map((name) => (
              <button
                key={name}
                aria-pressed={theme === name}
                onClick={() => {
                  applyTheme(name)
                  setTheme(name)
                }}
              >
                {name}
              </button>
            ))}
          </div>
          <button className="row" onClick={onSignOut}>
            <Icon name="signOut" />
            Sign out
          </button>
        </div>
      )}
      <button
        ref={trigger}
        className="row"
        aria-expanded={open}
        onClick={() => setOpen((shown) => !shown)}
      >
        <span className="avatar" aria-hidden="true">
          {user.name.charAt(0)}
        </span>
        <span className="who">
          {user.name}
          <small>{user.role}</small>
        </span>
        <Icon name="chevron" />
      </button>
    </div>
  )
}
