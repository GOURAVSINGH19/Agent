import { useLayoutEffect, useRef, useState } from 'react'
import type { ChatSummary, SavedMessage, WaitTime } from './api'
import { Icon } from './Icon'

/** The server sends this line first, before it has an answer. It is not part of the reply. */
const ACKNOWLEDGEMENT = 'Let me check that for you.'

type Props = {
  messages: SavedMessage[]
  live?: { question: string; text: string }
  status?: ChatSummary['status']
  /** What the store's recent replies say about the wait for a person. */
  wait?: WaitTime | null
  /** A manager is reading: say which replies the AI agent wrote. */
  forStaff?: boolean
}

export function Conversation({ messages, live, status, wait, forStaff }: Props) {
  const box = useRef<HTMLDivElement>(null)
  // Follow the newest text, unless the customer scrolled up to read.
  const [atEnd, setAtEnd] = useState(true)
  const following = useRef(true)
  const question = live?.question

  const toEnd = () => {
    if (box.current) box.current.scrollTop = box.current.scrollHeight
  }

  useLayoutEffect(() => {
    if (question !== undefined) following.current = true
  }, [question])

  useLayoutEffect(() => {
    if (following.current) toEnd()
  }, [messages, live])

  function onScroll() {
    const { scrollHeight, scrollTop, clientHeight } = box.current!
    following.current = scrollHeight - scrollTop - clientHeight < 40
    setAtEnd(following.current)
  }

  const reply = live?.text.replace(ACKNOWLEDGEMENT, '').trimStart()
  return (
    <div className="conversation">
      <div className="lines" ref={box} onScroll={onScroll}>
        <div className="column" role="log" aria-label="Chat" aria-busy={live !== undefined}>
          {messages.map((message, index) => (
            <Message key={index} {...message} forStaff={forStaff} />
          ))}
          {live && (
            <>
              <Message sender="customer" content={live.question} />
              {reply ? (
                <Message sender="agent" content={reply} writing />
              ) : (
                <p className="thinking">
                  <span className="pulse" aria-hidden="true" />
                  {live.text ? 'Checking your orders and the store policy' : 'Reading your message'}
                </p>
              )}
            </>
          )}
          {status === 'waiting_for_human' && !live && (
            <p className="handover">
              <Icon name="person" />
              A person on our team will reply here. {waitText(wait)} You can add more details
              while you wait.
            </p>
          )}
        </div>
      </div>
      {!atEnd && (
        <button className="to-end" aria-label="Go to the newest message" onClick={toEnd}>
          <Icon name="down" />
        </button>
      )}
    </div>
  )
}

type MessageProps = SavedMessage & { writing?: boolean; forStaff?: boolean }

function Message({ sender, content, writing, forStaff }: MessageProps) {
  if (sender === 'customer') return <p className="customer">{content}</p>
  return (
    <div className="agent">
      {sender === 'human' && <span className="note">Support team</span>}
      {sender === 'agent' && forStaff && <span className="note">AI agent</span>}
      <p>{content}</p>
      {!writing && <CopyButton text={content} />}
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
    } catch {
      return // The browser refused, so do not claim that it worked.
    }
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  return (
    <button className="ghost copy" aria-label={copied ? 'Copied' : 'Copy reply'} onClick={copy}>
      <Icon name={copied ? 'check' : 'copy'} />
    </button>
  )
}

/** Only a time the store's own replies show. Without one, it says so instead of guessing. */
function waitText(wait?: WaitTime | null): string {
  if (!wait || wait.typical_minutes === null) return 'We cannot say yet how long it will take.'
  const minutes = wait.typical_minutes
  if (minutes >= 120) return `Lately, half of the replies came within ${Math.round(minutes / 60)} hours.`
  return `Lately, half of the replies came within ${minutes} minute${minutes === 1 ? '' : 's'}.`
}
