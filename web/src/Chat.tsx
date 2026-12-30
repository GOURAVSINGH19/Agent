import { useCallback, useEffect, useRef, useState } from 'react'
import {
  errorText,
  getWaitTime,
  listOrders,
  rateChat,
  type Auth,
  type Order,
  type User,
  type WaitTime,
} from './api'
import { ChatList } from './ChatList'
import { Composer } from './Composer'
import { Conversation } from './Conversation'
import { Icon, type IconName } from './Icon'
import { Orders } from './Orders'
import { Shell } from './Shell'
import { Traces } from './Traces'
import { useChats } from './useChats'

export function Chat({ auth, user, onSignOut }: { auth: Auth; user: User; onSignOut: () => void }) {
  const [orders, setOrders] = useState<Order[] | null>(null)
  const [ordersError, setOrdersError] = useState('')
  const [showOrders, setShowOrders] = useState(
    () => window.matchMedia('(min-width: 1200px)').matches,
  )
  const [showTraces, setShowTraces] = useState(false)
  const [draft, setDraft] = useState('')
  const field = useRef<HTMLTextAreaElement>(null)

  const loadOrders = useCallback(() => {
    listOrders(auth).then(
      (found) => {
        setOrders(found)
        setOrdersError('')
      },
      (e) => setOrdersError(errorText(e)),
    )
  }, [auth])
  useEffect(loadOrders, [loadOrders])

  // A reply or a manager's decision can change a return, so the orders are loaded again.
  const chat = useChats(auth, loadOrders)
  const empty = !chat.loading && chat.messages.length === 0 && !chat.live
  const title = chat.chats?.find((c) => c.id === chat.activeId)?.title
  const error = chat.error || ordersError
  const closed = chat.status === 'closed'

  const [wait, setWait] = useState<WaitTime | null>(null)
  useEffect(() => {
    if (chat.status !== 'waiting_for_human') return
    getWaitTime(auth).then(setWait, () => setWait(null))
  }, [auth, chat.status, chat.activeId])

  function openChat(id: string | null) {
    setShowTraces(false)
    void chat.open(id)
  }

  /** Puts text in the message box for the customer to finish and send. */
  function prefill(text: string) {
    setDraft(text)
    if (window.matchMedia('(max-width: 860px)').matches) setShowOrders(false)
    // After the text is on the page, so the cursor lands behind it.
    requestAnimationFrame(() => {
      field.current?.focus()
      field.current?.setSelectionRange(text.length, text.length)
    })
  }

  async function send() {
    const content = draft.trim()
    setDraft('')
    // Give the text back if it never arrived, so it can be sent again.
    if (!(await chat.send(content))) setDraft((current) => current || content)
  }

  const composer = closed ? (
    <>
      {error && <p role="alert">{error}</p>}
      {chat.activeId && !chat.rated ? (
        <Rating
          onRate={async (rating) => {
            await rateChat(auth, chat.activeId!, rating)
            await chat.refresh()
          }}
        />
      ) : (
        <p className="note closed-note">This chat is closed. Start a new chat for anything else.</p>
      )}
    </>
  ) : (
    <>
      {error && <p role="alert">{error}</p>}
      <Composer
        field={field}
        draft={draft}
        onDraft={setDraft}
        onSend={send}
        onOrders={() => setShowOrders((shown) => !shown)}
        busy={chat.live !== undefined || chat.loading}
        placeholder={empty ? 'How can we help you today?' : 'Reply…'}
      />
    </>
  )

  return (
    <Shell
      user={user}
      onSignOut={onSignOut}
      title={showTraces ? 'Your requests' : (title ?? chat.live?.question ?? 'New chat')}
      sidebar={(close) => (
        <ChatList
          chats={chat.chats}
          activeId={showTraces ? null : chat.activeId}
          unread={chat.unread}
          onOpen={(id) => {
            openChat(id)
            close()
            if (id === null) requestAnimationFrame(() => field.current?.focus())
          }}
          showingTraces={showTraces}
          onTraces={() => {
            setShowTraces(true)
            close()
          }}
        />
      )}
      actions={
        !showTraces && (
          <button
            className="ghost labelled"
            aria-expanded={showOrders}
            onClick={() => setShowOrders((shown) => !shown)}
          >
            <Icon name="box" />
            Orders
          </button>
        )
      }
    >
      {showTraces ? (
        <Traces auth={auth} onOpenChat={openChat} />
      ) : (
        <div className="workspace">
          <main className={empty ? 'chat empty-chat' : 'chat'}>
            {empty ? (
              <h2 className="greeting">
                {greeting()}, {user.name.split(' ')[0]}
              </h2>
            ) : (
              <Conversation
                key={chat.activeId}
                messages={chat.messages}
                live={chat.live}
                status={chat.status}
                wait={wait}
              />
            )}
            <div className="column dock">
              {composer}
              {empty ? (
                <Suggestions orders={orders ?? []} onPick={prefill} />
              ) : (
                <p className="note fine-print">
                  Replies are written by AI and can be wrong. Check important details.
                </p>
              )}
            </div>
          </main>
          {showOrders && (
            <>
              <button
                className="backdrop"
                aria-label="Close orders"
                onClick={() => setShowOrders(false)}
              />
              <Orders orders={orders} onAsk={prefill} onClose={() => setShowOrders(false)} />
            </>
          )}
        </div>
      )}
    </Shell>
  )
}

function Suggestions({ orders, onPick }: { orders: Order[]; onPick: (text: string) => void }) {
  const returnable = orders
    .flatMap((order) => order.items.map((item) => ({ ...item, order: order.number })))
    .find((item) => !item.return_status)
  const choices: { icon: IconName; label: string; text: string }[] = [
    {
      icon: 'return',
      label: 'Return an item',
      text: returnable
        ? `I want to return the ${returnable.name} from order #${returnable.order} because `
        : 'I want to return ',
    },
    { icon: 'document', label: 'Return policy', text: 'How long do I have to return something?' },
    {
      icon: 'box',
      label: 'Track an order',
      text: orders[0] ? `Where is my order #${orders[0].number}?` : 'Where is my order?',
    },
    { icon: 'person', label: 'Talk to a person', text: 'I would like to talk to a person.' },
  ]
  return (
    <div className="suggestions">
      {choices.map(({ icon, label, text }) => (
        <button key={label} className="outline" onClick={() => onPick(text)}>
          <Icon name={icon} />
          {label}
        </button>
      ))}
    </div>
  )
}

/** Asks the customer to rate a closed chat from 1 to 5. */
function Rating({ onRate }: { onRate: (rating: number) => Promise<void> }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  return (
    <div className="rating">
      <p>How did we do in this chat?</p>
      <div className="actions" role="group" aria-label="Rate this chat from 1 to 5">
        {[1, 2, 3, 4, 5].map((score) => (
          <button
            key={score}
            className="outline"
            disabled={busy}
            aria-label={`${score} out of 5`}
            onClick={async () => {
              setBusy(true)
              setError('')
              try {
                await onRate(score)
              } catch (e) {
                setError(errorText(e))
                setBusy(false)
              }
            }}
          >
            {score}
          </button>
        ))}
      </div>
      <p className="note">1 is poor, 5 is great.</p>
      {error && <p role="alert">{error}</p>}
    </div>
  )
}

function greeting(): string {
  const hour = new Date().getHours()
  if (hour >= 5 && hour < 12) return 'Good morning'
  return hour >= 12 && hour < 18 ? 'Good afternoon' : 'Good evening'
}
