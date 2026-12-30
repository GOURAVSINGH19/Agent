import { useCallback, useEffect, useRef, useState } from 'react'
import {
  errorText,
  listWaitingMessages,
  moveChat,
  replyToChat,
  type Auth,
  type SavedMessage,
  type WaitingChat,
} from './api'
import { checkForNews } from './checkForNews'
import { Composer } from './Composer'
import { Conversation } from './Conversation'

type ListProps = {
  chats: WaitingChat[] | null
  error: string
  onOpen: (chat: WaitingChat) => void
}

/** The chats that the agent handed to a person. */
export function WaitingChats({ chats, error, onOpen }: ListProps) {
  const waiting = chats?.filter((chat) => chat.needs_reply).length ?? 0
  return (
    <main className="approvals">
      <div className="column">
        <div>
          <h2 className="greeting">Chats to answer</h2>
          <p className="lead">
            {waiting > 0
              ? `${waiting} waiting for a reply, the longest wait first.`
              : 'Chats that the AI agent passes to a person wait here for your reply.'}
          </p>
        </div>
        {error && <p role="alert">{error}</p>}
        <AlertsButton />
        {!chats && !error && <p className="note">Loading…</p>}
        {chats?.length === 0 && <p className="empty">Nothing is waiting.</p>}
        <ul>
          {chats?.map((chat) => (
            <li key={chat.id}>
              <div className="refund">
                <strong>{chat.customer_name}</strong>
                <span className="note">
                  Last message{' '}
                  {new Date(chat.updated_at).toLocaleString(undefined, {
                    dateStyle: 'medium',
                    timeStyle: 'short',
                  })}
                </span>
                <p>{chat.preview}</p>
              </div>
              <span className="badge" data-tone={chat.needs_reply ? undefined : 'good'}>
                {chat.needs_reply ? 'Needs a reply' : 'Answered'}
              </span>
              <div className="actions">
                <button
                  className={chat.needs_reply ? 'primary' : 'secondary'}
                  aria-label={`Open the chat with ${chat.customer_name}`}
                  onClick={() => onOpen(chat)}
                >
                  Open
                </button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </main>
  )
}

type ChatProps = { auth: Auth; id: string; onChange: () => void; onDone: () => void }

/** One chat, with a box to answer the customer, and buttons to close it or give it back. */
export function StaffChat({ auth, id, onChange, onDone }: ChatProps) {
  const [messages, setMessages] = useState<SavedMessage[] | null>(null)
  const [draft, setDraft] = useState('')
  const [sending, setSending] = useState(false)
  const [error, setError] = useState('')
  const field = useRef<HTMLTextAreaElement>(null)
  const count = useRef(0)

  /** Loads the messages. Says if there are new ones. */
  const load = useCallback(async () => {
    const found = await listWaitingMessages(auth, id)
    // Messages are only ever added, so a shorter list is an older answer that came late.
    if (found.length <= count.current) return false
    count.current = found.length
    setMessages(found)
    return true
  }, [auth, id])

  useEffect(() => {
    load().catch((e) => setError(errorText(e)))
    return checkForNews(async () => {
      const news = await load()
      if (news) onChange()
      return news
    }, 3000)
  }, [load, onChange])

  async function send() {
    setSending(true)
    setError('')
    try {
      await replyToChat(auth, id, draft.trim())
    } catch (e) {
      setError(errorText(e))
      setSending(false)
      return // The text stays in the box, so it can be sent again.
    }
    setDraft('')
    await load().catch((e) => setError(`Your reply was sent. ${errorText(e)}`))
    setSending(false)
    onChange()
  }

  async function move(to: 'close' | 'hand-back') {
    setSending(true)
    setError('')
    try {
      await moveChat(auth, id, to)
    } catch (e) {
      setError(errorText(e))
      setSending(false)
      return
    }
    onChange()
    onDone()
  }

  return (
    <div className="workspace">
      <main className="chat">
        {messages ? (
          <Conversation messages={messages} forStaff />
        ) : (
          <div className="conversation">
            {!error && <p className="column note">Loading…</p>}
          </div>
        )}
        <div className="column dock">
          {error && <p role="alert">{error}</p>}
          <Composer
            field={field}
            draft={draft}
            onDraft={setDraft}
            onSend={send}
            busy={sending || !messages}
            placeholder="Reply to the customer…"
          />
          <div className="actions">
            <button className="secondary" disabled={sending} onClick={() => move('hand-back')}>
              Give back to the AI agent
            </button>
            <button className="secondary" disabled={sending} onClick={() => move('close')}>
              Close chat
            </button>
          </div>
          <p className="note fine-print">
            The customer sees your reply in their chat, from “Support team”.
          </p>
        </div>
      </main>
    </div>
  )
}


/** Asks once for desktop alerts, so a manager hears about a waiting customer. */
function AlertsButton() {
  const [asked, setAsked] = useState(
    () => !('Notification' in window) || Notification.permission !== 'default',
  )
  if (asked) return null
  return (
    <button
      className="outline"
      onClick={() => Notification.requestPermission().finally(() => setAsked(true))}
    >
      Alert me when a customer is waiting
    </button>
  )
}
