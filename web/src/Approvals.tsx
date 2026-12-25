import { useCallback, useEffect, useState } from 'react'
import { decideApproval, dollars, errorText, listApprovals, type Approval, type Auth } from './api'

export function Approvals({ auth }: { auth: Auth }) {
  const [approvals, setApprovals] = useState<Approval[] | null>(null)
  const [deciding, setDeciding] = useState<string | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(
    () => listApprovals(auth).then(setApprovals, (e) => setError(errorText(e))),
    [auth],
  )

  useEffect(() => {
    void load()
  }, [load])

  async function decide(id: string, decision: 'approved' | 'rejected') {
    setDeciding(id)
    setError('')
    try {
      await decideApproval(auth, id, decision)
    } catch (e) {
      setError(errorText(e))
    }
    await load()
    setDeciding(null)
  }

  return (
    <main className="approvals">
      <div className="intro">
        <h1>Refunds to approve</h1>
        <p className="lead">Refunds at or above your store's limit wait here for a decision.</p>
      </div>
      {error && <p role="alert">{error}</p>}
      {approvals?.length === 0 && <p className="empty">Nothing is waiting.</p>}
      <ul>
        {approvals?.map((approval) => (
          <li key={approval.id}>
            <span className="amount">{dollars(approval.refund_cents)}</span>
            <div className="refund">
              <div>
                <strong>{approval.item_name}</strong>
                <span className="meta">Order #{approval.order_number}</span>
              </div>
              <p>{approval.reason}</p>
            </div>
            <div className="actions">
              <button disabled={deciding !== null} onClick={() => decide(approval.id, 'approved')}>
                Approve
              </button>
              <button
                className="secondary"
                disabled={deciding !== null}
                onClick={() => decide(approval.id, 'rejected')}
              >
                Reject
              </button>
            </div>
          </li>
        ))}
      </ul>
    </main>
  )
}
