import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  dollars,
  errorText,
  type Auth,
  latestConversation,
  listMessages,
  listOrders,
  sendMessage,
  startConversation,
  type Order,
} from './api'

type Line = { from: 'customer' | 'agent'; text: string }

export function Chat({ auth }: { auth: Auth }) {
  const [orders, setOrders] = useState<Order[]>([])
  const [lines, setLines] = useState<Line[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const conversationId = useRef<string | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const sending = useRef(false)

  // Show the newest chat again, so that messages sent while we were away are not lost.
  useEffect(() => {
    latestConversation(auth).then(
      (chat) => {
        if (!chat || conversationId.current) return
        conversationId.current = chat.id
        setLines(chat.messages.map((m) => ({ from: m.sender, text: m.content })))
      },
      (e) => setError(errorText(e)),
    )
  }, [auth])

  // Look for new messages, such as a manager's decision.
  useEffect(() => {
    const timer = setInterval(async () => {
      const id = conversationId.current
      if (!id || sending.current) return
      const saved = await listMessages(auth, id).catch(() => null)
      if (!saved || sending.current || id !== conversationId.current) return
      setLines((current) => {
        // A reply on screen starts with "Let me check that", so compare the ends.
        const added = saved.filter(
          (m) => m.sender === 'agent' && !current.some((l) => l.text.trim().endsWith(m.content)),
        )
        if (added.length === 0) return current
        return [...current, ...added.map((m) => ({ from: m.sender, text: m.content }))]
      })
    }, 3000)
    return () => clearInterval(timer)
  }, [auth])

  useEffect(() => {
    listOrders(auth).then(setOrders, (e) => setError(errorText(e)))
  }, [auth])

  useEffect(() => {
    end.current?.scrollIntoView({ block: 'nearest' })
  }, [lines])

  async function send(event: FormEvent) {
    event.preventDefault()
    const content = draft.trim()
    if (!content || busy) return
    const before: Line[] = [...lines, { from: 'customer', text: content }]
    sending.current = true
    setBusy(true)
    setError('')
    setDraft('')
    setLines(before)
    try {
      conversationId.current ??= await startConversation(auth)
      await sendMessage(auth, conversationId.current, content, (text) =>
        setLines([...before, { from: 'agent', text }]),
      )
    } catch (e) {
      setError(errorText(e))
    } finally {
      sending.current = false
      setBusy(false)
    }
  }

  return (
    <main className="chat">
      <section className="orders" aria-label="Your orders">
        <h2>Your orders</h2>
        <ul>
          {orders.map((order) => (
            <li key={order.number}>
              <div className="row meta">
                <span>#{order.number}</span>
                <span>{dollars(order.items.reduce((sum, item) => sum + item.price_cents, 0))}</span>
              </div>
              <strong>{order.items.map((item) => item.name).join(', ')}</strong>
              <span className="meta">
                Bought {new Date(order.purchased_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section className="conversation" aria-label="Chat">
        <div className="lines" aria-live="polite">
          {lines.length === 0 && (
            <p className="hint">Ask about a return, an exchange or where your order is.</p>
          )}
          {lines.map((line, index) => (
            <p key={index} className={line.from}>
              {line.text}
            </p>
          ))}
          {busy && lines.at(-1)?.from === 'customer' && (
            <div className="typing">
              <span className="sr-only">Writing a reply</span>
              <i />
              <i />
              <i />
            </div>
          )}
          <div ref={end} />
        </div>
        {error && <p role="alert">{error}</p>}
        <button
          type="button"
          className="secondary"
          disabled={busy || lines.length === 0}
          onClick={() => {
            conversationId.current = null
            setLines([])
          }}
        >
          New chat
        </button>
        <form onSubmit={send}>
          <input
            aria-label="Message"
            placeholder="Write a message"
            maxLength={4000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
          <button disabled={busy || !draft.trim()}>Send</button>
        </form>
      </section>
    </main>
  )
}
