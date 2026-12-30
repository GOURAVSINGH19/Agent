import { useCallback, useEffect, useRef, useState } from 'react'
import {
  errorText,
  latestConversation,
  listChats,
  listMessages,
  sendMessage,
  startConversation,
  type Auth,
  type ChatSummary,
  type SavedMessage,
} from './api'
import { checkForNews } from './checkForNews'

/** A message whose reply is still arriving. */
type Live = { question: string; text: string }

/** The key of a chat that has no id yet. */
const NEW = 'new'

/**
 * The customer's chats, and the one that is open.
 *
 * What the server saved is the truth. A reply that is still arriving is kept apart from it, by
 * chat, so the customer can open another chat while they wait.
 */
export function useChats(auth: Auth, onActivity: () => void) {
  const [chats, setChats] = useState<ChatSummary[] | null>(null)
  const [activeId, setActiveId] = useState<string | null>(null)
  const [unread, setUnread] = useState<ReadonlySet<string>>(new Set())
  const [saved, setSaved] = useState<SavedMessage[]>([])
  const [live, setLive] = useState<Record<string, Live>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  // The same facts for code that runs after a wait, when the values above may be old.
  const active = useRef<string | null>(null)
  const replying = useRef(new Set<string>())
  const savedCount = useRef(0)
  const touched = useRef(false)
  const listed = useRef<Map<string, string> | null>(null)

  const showSaved = useCallback((messages: SavedMessage[]) => {
    savedCount.current = messages.length
    setSaved(messages)
  }, [])

  /** Loads the list, and marks the other chats that have something new. Says if any do. */
  const refreshChats = useCallback(
    () =>
      listChats(auth).then((found) => {
        const before = listed.current
        listed.current = new Map(found.map((chat) => [chat.id, chat.updated_at]))
        setChats(found)
        const changed = found.filter(
          (chat) => before && chat.id !== active.current && before.get(chat.id) !== chat.updated_at,
        )
        if (changed.length > 0) {
          setUnread((marked) => new Set([...marked, ...changed.map((chat) => chat.id)]))
        }
        return changed.length > 0
      }),
    [auth],
  )

  // Open the newest chat, so that messages sent while the customer was away are not missed.
  useEffect(() => {
    refreshChats().catch((e) => setError(errorText(e)))
    latestConversation(auth)
      .then(
        (chat) => {
          if (!chat || touched.current) return
          active.current = chat.id
          setActiveId(chat.id)
          showSaved(chat.messages)
        },
        (e) => setError(errorText(e)),
      )
      .finally(() => {
        if (!touched.current) setLoading(false)
      })
  }, [auth, refreshChats, showSaved])

  // Look for messages that arrive later, such as a manager's decision.
  useEffect(() => {
    return checkForNews(async () => {
      const id = active.current
      if (!id || replying.current.has(id)) return null
      const messages = await listMessages(auth, id)
      if (id !== active.current || replying.current.has(id)) return null
      if (messages.length === savedCount.current) return false
      showSaved(messages)
      refreshChats().catch(() => {})
      onActivity()
      return true
    }, 3000)
  }, [auth, onActivity, refreshChats, showSaved])

  // The same for the chats that are not open.
  useEffect(() => {
    return checkForNews(async () => {
      const news = await refreshChats()
      if (news) onActivity()
      return news
    }, 10_000)
  }, [onActivity, refreshChats])

  /** Opens a saved chat, or an empty one for null. */
  const open = useCallback(
    async (id: string | null) => {
      touched.current = true
      active.current = id
      setActiveId(id)
      showSaved([])
      setError('')
      setLoading(id !== null)
      if (id === null) return
      setUnread((marked) => new Set([...marked].filter((other) => other !== id)))
      try {
        const messages = await listMessages(auth, id)
        if (active.current === id) showSaved(messages)
      } catch (e) {
        if (active.current === id) setError(errorText(e))
      } finally {
        if (active.current === id) setLoading(false)
      }
    },
    [auth, showSaved],
  )

  /** Sends a message to the open chat. Gives false if the server never got it. */
  async function send(content: string): Promise<boolean> {
    let key = active.current ?? NEW
    if (replying.current.has(key)) return false
    const show = (text: string) =>
      setLive((all) => ({ ...all, [key]: { question: content, text } }))
    const hide = (hidden: string) => {
      replying.current.delete(hidden)
      setLive((all) =>
        Object.fromEntries(Object.entries(all).filter(([other]) => other !== hidden)),
      )
    }

    touched.current = true
    replying.current.add(key)
    setLoading(false)
    setError('')
    show('')
    let reply = ''
    let problem = ''
    try {
      if (key === NEW) {
        const id = await startConversation(auth)
        key = id
        replying.current.add(id)
        show('')
        hide(NEW)
        if (active.current === null) {
          active.current = id
          setActiveId(id)
        }
      }
      await sendMessage(auth, key, content, (text) => {
        reply = text
        show(text)
      })
    } catch (e) {
      problem = errorText(e)
    }

    const [messages] =
      key === NEW
        ? [null]
        : await Promise.all([
            listMessages(auth, key).catch(() => null),
            refreshChats().catch(() => {}),
          ])
    const received = reply !== '' || messages?.at(-1)?.content === content
    if ((active.current ?? NEW) === key) {
      if (messages) showSaved(messages)
      else if (received) {
        // Keep what is on screen. The next look for messages puts the saved ones here.
        setSaved((before) => [
          ...before,
          { sender: 'customer', content },
          { sender: 'agent', content: reply },
        ])
      }
      setError(problem)
    }
    hide(key)
    onActivity()
    return received
  }

  const reply = live[activeId ?? NEW]
  // The server saves the question first, so a chat opened again in the middle already has it.
  const last = saved.at(-1)
  const already = reply && last?.sender === 'customer' && last.content === reply.question
  return {
    chats,
    activeId,
    unread,
    messages: already ? saved.slice(0, -1) : saved,
    live: reply,
    status: chats?.find((chat) => chat.id === activeId)?.status ?? 'active',
    rated: chats?.find((chat) => chat.id === activeId)?.rated ?? false,
    refresh: refreshChats,
    loading,
    error,
    open,
    send,
  }
}
