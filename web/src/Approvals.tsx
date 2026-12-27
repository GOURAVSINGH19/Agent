import { useState } from 'react'
import { decideApproval, dollars, errorText, type Approval, type Auth } from './api'

type Props = {
  auth: Auth
  approvals: Approval[] | null
  loadError: string
  reload: () => Promise<unknown>
}

export function Approvals({ auth, approvals, loadError, reload }: Props) {
  const [deciding, setDeciding] = useState<string | null>(null)
  const [decisionError, setDecisionError] = useState('')

  async function decide(id: string, decision: 'approved' | 'rejected') {
    setDeciding(id)
    setDecisionError('')
    try {
      await decideApproval(auth, id, decision)
    } catch (e) {
      setDecisionError(errorText(e))
    }
    await reload()
    setDeciding(null)
  }

  const count = approvals?.length ?? 0
  const total = approvals?.reduce((sum, approval) => sum + approval.refund_cents, 0) ?? 0
  const error = decisionError || loadError
  return (
    <main className="approvals">
      <div className="column">
        <div>
          <h2 className="greeting">Refunds to approve</h2>
          <p className="lead">
            {count > 0
              ? `${count} waiting, ${dollars(total)} in total.`
              : "Refunds at or above your store's limit wait here for a decision."}
          </p>
        </div>
        {error && <p role="alert">{error}</p>}
        {!approvals && !error && <p className="note">Loading…</p>}
        {approvals && count === 0 && <p className="empty">Nothing is waiting.</p>}
        <ul>
          {approvals?.map((approval) => (
            <li key={approval.id}>
              <div className="refund">
                <strong>{approval.item_name}</strong>
                <span className="note">
                  Order #{approval.order_number} · asked{' '}
                  {new Date(approval.created_at).toLocaleString(undefined, {
                    dateStyle: 'medium',
                    timeStyle: 'short',
                  })}
                </span>
                <p>{approval.reason}</p>
              </div>
              <span className="amount">{dollars(approval.refund_cents)}</span>
              <div className="actions">
                <button
                  className="secondary"
                  disabled={deciding !== null}
                  onClick={() => decide(approval.id, 'rejected')}
                >
                  Reject
                </button>
                <button
                  className="primary"
                  disabled={deciding !== null}
                  onClick={() => decide(approval.id, 'approved')}
                >
                  Approve
                </button>
              </div>
            </li>
          ))}
        </ul>
      </div>
    </main>
  )
}
