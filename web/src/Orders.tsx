import { dollars, type Order, type ReturnStatus } from './api'
import { Icon } from './Icon'

const RETURN_LABELS: Record<ReturnStatus, string> = {
  pending_approval: 'Return waiting for approval',
  approved: 'Return approved',
  refunded: 'Refunded',
  rejected: 'Return not approved',
}

type Props = {
  orders: Order[] | null
  onAsk: (text: string) => void
  onClose: () => void
}

export function Orders({ orders, onAsk, onClose }: Props) {
  return (
    <aside
      className="orders"
      aria-label="Your orders"
      onKeyDown={(e) => e.key === 'Escape' && onClose()}
    >
      <div className="orders-head">
        <h2>Your orders</h2>
        <button className="ghost" aria-label="Close orders" onClick={onClose}>
          <Icon name="close" />
        </button>
      </div>
      {orders?.length === 0 && <p className="note">You have no orders yet.</p>}
      <ul>
        {orders?.map((order) => (
          <li key={order.number}>
            <div className="order-head">
              <span>
                #{order.number} ·{' '}
                {new Date(order.purchased_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
              </span>
              <span>{dollars(order.items.reduce((sum, item) => sum + item.price_cents, 0))}</span>
            </div>
            {order.items.map((item) => (
              <div key={item.id}>
                <strong>{item.name}</strong>
                {item.return_status && (
                  <span className="badge" data-status={item.return_status}>
                    {RETURN_LABELS[item.return_status]}
                  </span>
                )}
              </div>
            ))}
            {order.tracking_number && <span className="note">Tracking {order.tracking_number}</span>}
            <button
              className="secondary"
              aria-label={`Ask about order ${order.number}`}
              onClick={() => onAsk(`About order #${order.number}: `)}
            >
              Ask about this
            </button>
          </li>
        ))}
      </ul>
    </aside>
  )
}
