import { useCallback, useEffect, useRef, useState } from 'react'
import {
  errorText,
  listApprovals,
  listWaitingChats,
  type Approval,
  type Auth,
  type User,
  type WaitingChat,
} from './api'
import { Approvals } from './Approvals'
import { checkForNews } from './checkForNews'
import { Icon } from './Icon'
import { Numbers } from './Numbers'
import { Settings } from './Settings'
import { Shell } from './Shell'
import { StaffChat, WaitingChats } from './StaffChats'

type Props = { auth: Auth; user: User; onSignOut: () => void }

const TITLES: Record<string, string> = {
  refunds: 'Refunds',
  numbers: 'Numbers',
  settings: 'Settings',
}

/** The manager's pages: refunds to approve, chats that wait for a person, and the numbers. */
export function Manager({ auth, user, onSignOut }: Props) {
  const refunds = useList<Approval>(auth, listApprovals)
  const chats = useList<WaitingChat>(auth, listWaitingChats)
  const [page, setPage] = useState<'refunds' | 'chats' | 'numbers' | 'settings'>('refunds')
  const [open, setOpen] = useState<{ id: string; name: string } | null>(null)

  const go = (to: typeof page) => {
    setPage(to)
    setOpen(null)
  }
  const toReply = chats.items?.filter((chat) => chat.needs_reply).length ?? 0
  useWaitingAlert(toReply)

  return (
    <Shell
      user={user}
      onSignOut={onSignOut}
      title={TITLES[page] ?? open?.name ?? 'Chats'}
      sidebar={(close) => (
        <nav className="chats" aria-label="Pages">
          <button
            className="row"
            aria-current={page === 'refunds' ? 'page' : undefined}
            onClick={() => {
              go('refunds')
              close()
            }}
          >
            <Icon name="return" />
            <span className="ellipsis">Refunds</span>
            <Count of={refunds.items?.length ?? 0} />
          </button>
          <button
            className="row"
            aria-current={page === 'chats' ? 'page' : undefined}
            onClick={() => {
              go('chats')
              close()
            }}
          >
            <Icon name="person" />
            <span className="ellipsis">Chats</span>
            <Count of={toReply} />
          </button>
          <button
            className="row"
            aria-current={page === 'numbers' ? 'page' : undefined}
            onClick={() => {
              go('numbers')
              close()
            }}
          >
            <Icon name="steps" />
            <span className="ellipsis">Numbers</span>
          </button>
          <button
            className="row"
            aria-current={page === 'settings' ? 'page' : undefined}
            onClick={() => {
              go('settings')
              close()
            }}
          >
            <Icon name="document" />
            <span className="ellipsis">Settings</span>
          </button>
        </nav>
      )}
      actions={
        open && (
          <button className="ghost labelled" onClick={() => setOpen(null)}>
            All chats
          </button>
        )
      }
    >
      {page === 'settings' ? (
        <Settings auth={auth} />
      ) : page === 'numbers' ? (
        <Numbers auth={auth} />
      ) : page === 'refunds' ? (
        <Approvals
          auth={auth}
          approvals={refunds.items}
          loadError={refunds.error}
          reload={refunds.load}
        />
      ) : open ? (
        <StaffChat
          key={open.id}
          auth={auth}
          id={open.id}
          onChange={chats.load}
          onDone={() => setOpen(null)}
        />
      ) : (
        <WaitingChats
          chats={chats.items}
          error={chats.error}
          onOpen={(chat) => setOpen({ id: chat.id, name: chat.customer_name })}
        />
      )}
    </Shell>
  )
}

function Count({ of }: { of: number }) {
  return of > 0 && <span className="count">{of}</span>
}

/** A list from the API that is loaded again now and then, so new rows appear without a reload. */
function useList<T>(auth: Auth, fetchList: (auth: Auth) => Promise<T[]>) {
  const [items, setItems] = useState<T[] | null>(null)
  const [error, setError] = useState('')
  const shown = useRef('')

  /** Loads the list. Says if it changed. */
  const load = useCallback(
    () =>
      fetchList(auth).then(
        (found) => {
          setItems(found)
          setError('')
          const before = shown.current
          shown.current = JSON.stringify(found)
          return shown.current !== before
        },
        (e) => {
          setError(errorText(e))
          return false
        },
      ),
    [auth, fetchList],
  )

  useEffect(() => {
    void load()
    return checkForNews(load, 15_000)
  }, [load])

  return { items, error, load }
}

/** Shows the number of chats to answer in the tab title, and alerts when it goes up. */
function useWaitingAlert(toReply: number) {
  const before = useRef(toReply)
  useEffect(() => {
    document.title = toReply > 0 ? `(${toReply}) Support` : 'Support'
    const more = toReply > before.current
    before.current = toReply
    if (more && 'Notification' in window && Notification.permission === 'granted') {
      new Notification('A customer is waiting for a person', {
        body: `${toReply} chat${toReply === 1 ? '' : 's'} to answer`,
      })
    }
  }, [toReply])
}
