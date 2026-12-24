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

async function request(path: string, token?: string, body?: unknown): Promise<Response> {
  const headers: Record<string, string> = {}
  if (token) headers.Authorization = `Bearer ${token}`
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

export const listDevUsers = async (): Promise<User[]> =>
  (await request('/auth/dev-users')).json()

export const login = async (userId: number): Promise<{ token: string; user: User }> =>
  (await request('/auth/dev-login', undefined, { user_id: userId })).json()

export const listOrders = async (token: string): Promise<Order[]> =>
  (await request('/orders', token)).json()

export const startConversation = async (token: string): Promise<string> =>
  (await (await request('/conversations', token, {})).json()).id

/** Sends a message and calls `onText` with the reply so far each time more arrives. */
export async function sendMessage(
  token: string,
  conversationId: string,
  content: string,
  onText: (text: string) => void,
): Promise<void> {
  const response = await request(`/conversations/${conversationId}/messages`, token, { content })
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
  token: string,
): Promise<{ id: string; messages: SavedMessage[] } | null> =>
  (await request('/conversations/latest', token)).json()

export const listMessages = async (token: string, id: string): Promise<SavedMessage[]> =>
  (await request(`/conversations/${id}/messages`, token)).json()

export const listApprovals = async (token: string): Promise<Approval[]> =>
  (await request('/approvals', token)).json()

export const decideApproval = async (
  token: string,
  id: string,
  decision: 'approved' | 'rejected',
): Promise<void> => {
  await request(`/approvals/${id}/decision`, token, { decision })
}

export const dollars = (cents: number) =>
  (cents / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' })

export const errorText = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong'
