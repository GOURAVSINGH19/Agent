import { useEffect, useState } from 'react'
import { dollars, errorText, listTraces, type Auth, type Trace } from './api'
import { checkForNews } from './checkForNews'

const REQUESTS: Record<NonNullable<Trace['route']>, string> = {
  return: 'Return',
  exchange: 'Exchange',
  order_status: 'Order status',
  question: 'Question',
  human: 'Talk to a person',
}

type Tone = 'good' | 'wait' | 'bad'
type Step = { title: string; detail?: string; tone?: Tone }

/** What happened to each request, newest first. */
export function Traces({ auth, onOpenChat }: { auth: Auth; onOpenChat: (id: string) => void }) {
  const [traces, setTraces] = useState<Trace[] | null>(null)
  const [error, setError] = useState('')

  // Look again now and then, because a manager can decide on a return at any time.
  useEffect(() => {
    let shown = ''
    const load = () =>
      listTraces(auth).then(
        (found) => {
          setTraces(found)
          setError('')
          const news = JSON.stringify(found) !== shown
          shown = JSON.stringify(found)
          return news
        },
        (e) => {
          setError(errorText(e))
          return false
        },
      )
    void load()
    return checkForNews(load, 10_000)
  }, [auth])

  return (
    <main className="traces">
      <div className="column">
        <div>
          <h2 className="greeting">Your requests</h2>
          <p className="lead">Open a request to see how it was handled, step by step.</p>
        </div>
        {error && <p role="alert">{error}</p>}
        {!traces && !error && <p className="note">Loading…</p>}
        {traces?.length === 0 && (
          <p className="empty">Nothing yet. A request appears here once it has been answered.</p>
        )}
        <ul>
          {traces?.map((trace) => (
            <li key={trace.id}>
              <Request trace={trace} onOpenChat={onOpenChat} />
            </li>
          ))}
        </ul>
      </div>
    </main>
  )
}

function Request({ trace, onOpenChat }: { trace: Trace; onOpenChat: (id: string) => void }) {
  const steps = stepsOf(trace)
  const outcome = steps[steps.length - 1]
  return (
    <details>
      <summary>
        <span className="request">
          <strong className="ellipsis">{trace.question}</strong>
          <span className="note">
            {trace.route ? REQUESTS[trace.route] : 'Not understood'} ·{' '}
            {new Date(trace.finished_at).toLocaleString(undefined, {
              dateStyle: 'medium',
              timeStyle: 'short',
            })}
          </span>
        </span>
        <span className="badge" data-tone={outcome.tone}>
          {outcome.title}
        </span>
      </summary>
      <ol>
        {steps.map((step) => (
          <li key={step.title} data-tone={step.tone}>
            {step.title}
            {step.detail && <span className="note">{step.detail}</span>}
          </li>
        ))}
      </ol>
      <dl>
        <Fact name="Answer started" value={seconds(trace.answer_ms)} />
        <Fact name="Total time" value={seconds(trace.total_ms)} />
        <Fact name="AI model" value={trace.model ?? 'None'} />
        <Fact name="AI calls" value={trace.model_calls.toLocaleString()} />
        <Fact name="Tokens read" value={trace.input_tokens.toLocaleString()} />
        <Fact name="Tokens written" value={trace.output_tokens.toLocaleString()} />
      </dl>
      <button className="secondary" onClick={() => onOpenChat(trace.conversation_id)}>
        Open chat
      </button>
    </details>
  )
}

function Fact({ name, value }: { name: string; value: string }) {
  return (
    <div>
      <dt>{name}</dt>
      <dd>{value}</dd>
    </div>
  )
}

/** The steps in order. The last one is where the request stands now. */
function stepsOf(trace: Trace): Step[] {
  const steps: Step[] = [
    { title: 'Message received', detail: trace.question },
    trace.route
      ? { title: 'Request understood', detail: `Handled as: ${REQUESTS[trace.route]}` }
      : { title: 'Request not understood' },
  ]
  const returned = trace.return_request
  if (returned) {
    steps.push({
      title: 'Return created',
      detail: `${returned.item_name}, ${dollars(returned.refund_cents)}`,
    })
  }
  if (trace.failed) {
    const detail = 'Something went wrong on our side, so a person will reply in the chat.'
    steps.push({ title: 'Passed to a person', detail, tone: 'wait' })
  } else if (trace.route === 'human') {
    steps.push({ title: 'Passed to a person', detail: 'As you asked.', tone: 'wait' })
  } else {
    steps.push({ title: 'Answered', detail: `In ${seconds(trace.total_ms)}`, tone: 'good' })
  }
  switch (returned?.status) {
    case 'pending_approval':
      steps.push({ title: 'Waiting for a manager', tone: 'wait' })
      break
    case 'approved':
      steps.push({ title: 'Return approved', detail: 'Not paid yet.', tone: 'wait' })
      break
    case 'refunded':
      steps.push({ title: 'Refunded', detail: dollars(returned!.refund_cents), tone: 'good' })
      break
    case 'rejected':
      steps.push({ title: 'Return not approved', detail: 'Nothing was paid.', tone: 'bad' })
  }
  return steps
}

const seconds = (ms: number | null) => (ms === null ? 'None' : `${(ms / 1000).toFixed(1)} s`)
