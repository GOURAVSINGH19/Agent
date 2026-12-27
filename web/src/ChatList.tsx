import { useState } from 'react'
import type { ChatSummary } from './api'
import { Icon } from './Icon'

type Props = {
  chats: ChatSummary[] | null
  activeId: string | null
  unread: ReadonlySet<string>
  onOpen: (id: string | null) => void
  onTraces: () => void
  showingTraces: boolean
}

export function ChatList(props: Props) {
  const { chats, activeId, unread, onOpen, onTraces, showingTraces } = props
  const [query, setQuery] = useState('')
  const wanted = query.trim().toLowerCase()
  const found = (chats ?? []).filter((chat) => chat.title.toLowerCase().includes(wanted))

  return (
    <>
      <button className="row new-chat" onClick={() => onOpen(null)}>
        <span className="round">
          <Icon name="plus" />
        </span>
        New chat
      </button>
      <button
        className="row"
        aria-current={showingTraces ? 'page' : undefined}
        onClick={onTraces}
      >
        <Icon name="steps" />
        Your requests
      </button>
      <label className="search">
        <Icon name="search" />
        <input
          type="search"
          aria-label="Search chats"
          placeholder="Search chats"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      <nav className="chats" aria-label="Your chats">
        {chats && found.length === 0 && (
          <p className="note">{wanted ? 'No chats match.' : 'Your chats will be kept here.'}</p>
        )}
        {byAge(found).map(([age, group]) => (
          <section key={age}>
            <h2>{age}</h2>
            {group.map((chat) => (
              <button
                key={chat.id}
                className="row"
                aria-current={chat.id === activeId ? 'page' : undefined}
                title={chat.title}
                onClick={() => onOpen(chat.id)}
              >
                <span className="ellipsis">{chat.title}</span>
                {chat.status === 'waiting_for_human' && (
                  <span className="waiting" role="img" aria-label="Waiting for a person">
                    <Icon name="person" />
                  </span>
                )}
                {unread.has(chat.id) && (
                  <span className="dot" role="img" aria-label="New message" />
                )}
              </button>
            ))}
          </section>
        ))}
      </nav>
    </>
  )
}

/** Groups chats that are already sorted, newest first. */
function byAge(chats: ChatSummary[]): [string, ChatSummary[]][] {
  const today = new Date().setHours(0, 0, 0, 0)
  const groups = new Map<string, ChatSummary[]>()
  for (const chat of chats) {
    const days = Math.round((today - new Date(chat.updated_at).setHours(0, 0, 0, 0)) / 86_400_000)
    const age =
      days <= 0 ? 'Today' : days === 1 ? 'Yesterday' : days <= 7 ? 'Previous 7 days' : 'Older'
    groups.set(age, [...(groups.get(age) ?? []), chat])
  }
  return [...groups]
}
