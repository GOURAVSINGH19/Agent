import { useEffect, useState } from 'react'
import { errorText, getMetrics, type Auth, type Metrics } from './api'

const percent = (share: number | null) => (share === null ? '–' : `${Math.round(share * 100)}%`)
const seconds = (ms: number | null) => (ms === null ? '–' : `${(ms / 1000).toFixed(1)} s`)

/** The store's numbers for the last 30 days, set against the goals. */
export function Numbers({ auth }: { auth: Auth }) {
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    getMetrics(auth).then(setMetrics, (e) => setError(errorText(e)))
  }, [auth])

  const outcomes = Object.entries(metrics?.outcomes ?? {}).sort((a, b) => b[1] - a[1])
  return (
    <main className="approvals">
      <div className="column">
        <div>
          <h2 className="greeting">Numbers</h2>
          <p className="lead">The last 30 days of your store, set against the goals.</p>
        </div>
        {error && <p role="alert">{error}</p>}
        {!metrics && !error && <p className="note">Loading…</p>}
        {metrics && (
          <ul>
            <Row
              name="Chats closed without a person"
              value={percent(metrics.automation_rate)}
              goal="at least 70%"
              detail={`${metrics.chats_without_a_person} of ${metrics.chats} chats`}
            />
            <Row
              name="Customer rating (CSAT)"
              value={metrics.csat === null ? '–' : `${metrics.csat} / 5`}
              goal="above 4.5"
              detail={`${metrics.ratings} ratings`}
            />
            <Row
              name="First text, half of replies"
              value={seconds(metrics.first_text.p50_ms)}
              goal="within 1 s"
              detail={`95% within ${seconds(metrics.first_text.p95_ms)}, goal 2.5 s`}
            />
            <Row
              name="Actual answer, half of replies"
              value={seconds(metrics.answer.p50_ms)}
              detail={`95% within ${seconds(metrics.answer.p95_ms)}`}
            />
            <Row
              name="Model tokens this month"
              value={metrics.tokens_this_month.toLocaleString()}
              detail={`of ${metrics.monthly_token_limit.toLocaleString()} allowed`}
            />
            <Row
              name="Replies by outcome"
              value={String(metrics.replies)}
              detail={outcomes
                .map(([name, count]) => `${name.replace(/_/g, ' ')} ${count}`)
                .join(' · ')}
            />
          </ul>
        )}
      </div>
    </main>
  )
}

type RowProps = { name: string; value: string; goal?: string; detail?: string }

function Row({ name, value, goal, detail }: RowProps) {
  return (
    <li>
      <div className="refund">
        <strong>{name}</strong>
        <span className="note">
          {goal && `Goal: ${goal}. `}
          {detail}
        </span>
      </div>
      <span className="amount">{value}</span>
    </li>
  )
}
