import { useLayoutEffect, type FormEvent, type KeyboardEvent, type RefObject } from 'react'
import { Icon } from './Icon'

const LIMIT = 4000
const MAX_HEIGHT = 240

type Props = {
  field: RefObject<HTMLTextAreaElement | null>
  draft: string
  onDraft: (draft: string) => void
  onSend: () => void
  /** Leave it out to have no Orders button. */
  onOrders?: () => void
  busy: boolean
  placeholder: string
}

export function Composer({ field, draft, onDraft, onSend, onOrders, busy, placeholder }: Props) {
  // Grow with the text.
  useLayoutEffect(() => {
    const box = field.current
    if (!box) return
    box.style.setProperty('height', 'auto')
    box.style.setProperty('height', `${Math.min(box.scrollHeight, MAX_HEIGHT)}px`)
  }, [draft, field])

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!busy && draft.trim()) onSend()
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // A touch keyboard has no Shift+Enter, so there Enter starts a new line.
    const touch = window.matchMedia('(pointer: coarse)').matches
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing || touch) return
    submit(event)
  }

  return (
    <form className="composer" onSubmit={submit}>
      <textarea
        ref={field}
        rows={1}
        aria-label="Message"
        placeholder={placeholder}
        maxLength={LIMIT}
        value={draft}
        onChange={(e) => onDraft(e.target.value)}
        onKeyDown={onKeyDown}
      />
      <div className="composer-bar">
        {onOrders && (
          <button type="button" className="ghost labelled" onClick={onOrders}>
            <Icon name="box" />
            Orders
          </button>
        )}
        {draft.length > LIMIT - 500 && (
          <span className="note">{LIMIT - draft.length} characters left</span>
        )}
        <button className="send" aria-label="Send message" disabled={busy || !draft.trim()}>
          <Icon name="send" />
        </button>
      </div>
    </form>
  )
}
