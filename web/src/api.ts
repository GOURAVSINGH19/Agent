export type User = {
  id: number
  name: string
  role: 'customer' | 'manager'
  store_name: string
}

export type Order = {
  number: string
  purchased_at: string
  items: { id: number; name: string; price_cents: number }[]
}

export type Approval = {
  id: string
  order_number: string
  item_name: string
  refund_cents: number
  reason: string
}

const BASE = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000'

/** How to prove who is asking: a fresh Clerk token each time, and the store they are at. */
export type Auth = { getToken: () => Promise<string | null>; store: string }

async function request(path: string, auth: Auth, body?: unknown): Promise<Response> {
  // Clerk's tokens live about a minute, so ask for one with every request.
  const headers: Record<string, string> = {
    Authorization: `Bearer ${await auth.getToken()}`,
    'X-Store': auth.store,
  }
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(BASE + path, {
      method: body === undefined ? 'GET' : 'POST',
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error('Cannot reach the API. Check that it is running on port 8000.')
  }
  if (!response.ok) {
    const problem = await response.json().catch(() => null)
    const detail = problem?.detail
    throw new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
  }
  return response
}

export const me = async (auth: Auth): Promise<User> => (await request('/auth/me', auth)).json()

export const listOrders = async (auth: Auth): Promise<Order[]> =>
  (await request('/orders', auth)).json()

export const startConversation = async (auth: Auth): Promise<string> =>
  (await (await request('/conversations', auth, {})).json()).id

/** Sends a message and calls `onText` with the reply so far each time more arrives. */
export async function sendMessage(
  auth: Auth,
  conversationId: string,
  content: string,
  onText: (text: string) => void,
): Promise<void> {
  const response = await request(`/conversations/${conversationId}/messages`, auth, { content })
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let text = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    text += value
    onText(text)
  }
}

export type SavedMessage = { sender: 'customer' | 'agent'; content: string }

export const latestConversation = async (
  auth: Auth,
): Promise<{ id: string; messages: SavedMessage[] } | null> =>
  (await request('/conversations/latest', auth)).json()

export const listMessages = async (auth: Auth, id: string): Promise<SavedMessage[]> =>
  (await request(`/conversations/${id}/messages`, auth)).json()

export const listApprovals = async (auth: Auth): Promise<Approval[]> =>
  (await request('/approvals', auth)).json()

export const decideApproval = async (
  auth: Auth,
  id: string,
  decision: 'approved' | 'rejected',
): Promise<void> => {
  await request(`/approvals/${id}/decision`, auth, { decision })
}

export const dollars = (cents: number) =>
  (cents / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' })

export const errorText = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong'
