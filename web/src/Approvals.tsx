import { useCallback, useEffect, useState } from 'react'
import { decideApproval, dollars, errorText, listApprovals, type Approval } from './api'

export function Approvals({ token }: { token: string }) {
  const [approvals, setApprovals] = useState<Approval[] | null>(null)
  const [deciding, setDeciding] = useState<string | null>(null)
  const [error, setError] = useState('')

  const load = useCallback(
    () => listApprovals(token).then(setApprovals, (e) => setError(errorText(e))),
    [token],
  )

  useEffect(() => {
    void load()
  }, [load])

  async function decide(id: string, decision: 'approved' | 'rejected') {
    setDeciding(id)
    setError('')
    try {
      await decideApproval(token, id, decision)
    } catch (e) {
      setError(errorText(e))
    }
    await load()
    setDeciding(null)
  }

  return (
    <main className="approvals">
      <h1>Refunds to approve</h1>
      <p>Refunds at or above your store's limit wait here for a decision.</p>
      {error && <p role="alert">{error}</p>}
      {approvals?.length === 0 && <p>Nothing is waiting.</p>}
      <ul>
        {approvals?.map((approval) => (
          <li key={approval.id}>
            <div>
              <strong>{dollars(approval.refund_cents)}</strong> for {approval.item_name}, order #
              {approval.order_number}
              <small>{approval.reason}</small>
            </div>
            <div className="actions">
              <button disabled={deciding !== null} onClick={() => decide(approval.id, 'approved')}>
                Approve
              </button>
              <button
                className="quiet"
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
