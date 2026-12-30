export type User = {
  id: number
  name: string
  role: 'customer' | 'manager'
  store_name: string
}

export type ReturnStatus = 'pending_approval' | 'approved' | 'refunded' | 'rejected'

export type Order = {
  number: string
  purchased_at: string
  tracking_number: string | null
  items: { id: number; name: string; price_cents: number; return_status: ReturnStatus | null }[]
}

export type Approval = {
  id: string
  order_number: string
  item_name: string
  refund_cents: number
  reason: string
  created_at: string
}

const BASE = import.meta.env.VITE_API_URL ?? 'http://127.0.0.1:8000'

/** How to prove who is asking: a fresh Clerk token each time, and the store they are at. */
export type Auth = { getToken: () => Promise<string | null>; store: string }

async function request(
  path: string,
  auth: Auth,
  body?: unknown,
  method?: 'PUT',
): Promise<Response> {
  // Clerk's tokens live about a minute, so ask for one with every request.
  const headers: Record<string, string> = {
    Authorization: `Bearer ${await auth.getToken()}`,
    'X-Store': auth.store,
  }
  if (body !== undefined) headers['Content-Type'] = 'application/json'

  let response: Response
  try {
    response = await fetch(BASE + path, {
      method: method ?? (body === undefined ? 'GET' : 'POST'),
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

export type SavedMessage = { sender: 'customer' | 'agent' | 'human'; content: string }

export type ChatSummary = {
  id: string
  title: string
  status: 'active' | 'waiting_for_human' | 'closed'
  rated: boolean
  updated_at: string
}

export type WaitTime = { typical_minutes: number | null; chats_waiting: number }

export const getWaitTime = async (auth: Auth): Promise<WaitTime> =>
  (await request('/conversations/wait-time', auth)).json()

export const listChats = async (auth: Auth): Promise<ChatSummary[]> =>
  (await request('/conversations', auth)).json()

export const latestConversation = async (
  auth: Auth,
): Promise<{ id: string; messages: SavedMessage[] } | null> =>
  (await request('/conversations/latest', auth)).json()

export const listMessages = async (auth: Auth, id: string): Promise<SavedMessage[]> =>
  (await request(`/conversations/${id}/messages`, auth)).json()

/** How one message was handled. */
export type Trace = {
  id: string
  conversation_id: string
  question: string
  finished_at: string
  route: 'return' | 'exchange' | 'order_status' | 'question' | 'human' | null
  failed: boolean
  model: string | null
  model_calls: number
  input_tokens: number
  output_tokens: number
  answer_ms: number | null
  total_ms: number
  return_request: { item_name: string; refund_cents: number; status: ReturnStatus } | null
}

export const listTraces = async (auth: Auth): Promise<Trace[]> =>
  (await request('/traces', auth)).json()

export const listApprovals = async (auth: Auth): Promise<Approval[]> =>
  (await request('/approvals', auth)).json()

export const decideApproval = async (
  auth: Auth,
  id: string,
  decision: 'approved' | 'rejected',
): Promise<void> => {
  await request(`/approvals/${id}/decision`, auth, { decision })
}

/** A chat that the agent handed to a person. */
export type WaitingChat = {
  id: string
  customer_name: string
  preview: string
  needs_reply: boolean
  updated_at: string
}

export const listWaitingChats = async (auth: Auth): Promise<WaitingChat[]> =>
  (await request('/waiting-chats', auth)).json()

export const listWaitingMessages = async (auth: Auth, id: string): Promise<SavedMessage[]> =>
  (await request(`/waiting-chats/${id}/messages`, auth)).json()

export const replyToChat = async (auth: Auth, id: string, content: string): Promise<void> => {
  await request(`/waiting-chats/${id}/messages`, auth, { content })
}

/** Ends a waiting chat, or gives it back to the AI agent. */
export const moveChat = async (auth: Auth, id: string, to: 'close' | 'hand-back'): Promise<void> => {
  await request(`/waiting-chats/${id}/${to}`, auth, {})
}

export const dollars = (cents: number) =>
  (cents / 100).toLocaleString('en-US', { style: 'currency', currency: 'USD' })

export const errorText = (error: unknown) =>
  error instanceof Error ? error.message : 'Something went wrong'

/** The numbers behind the goals, for one store. */
export type Metrics = {
  since: string
  chats: number
  chats_without_a_person: number
  automation_rate: number | null
  ratings: number
  csat: number | null
  replies: number
  first_text: { p50_ms: number | null; p95_ms: number | null }
  answer: { p50_ms: number | null; p95_ms: number | null }
  outcomes: Record<string, number>
  tokens_this_month: number
  monthly_token_limit: number
}

export const getMetrics = async (auth: Auth): Promise<Metrics> =>
  (await request('/metrics', auth)).json()

export const rateChat = async (auth: Auth, id: string, rating: number): Promise<void> => {
  await request(`/conversations/${id}/rating`, auth, { rating })
}

/** The limits the rules use. The policy text must say the same. */
export type StoreSettings = {
  name: string
  return_window_days: number
  auto_refund_limit_cents: number
  no_exchange_once_opened: string[]
}

export const getSettings = async (auth: Auth): Promise<StoreSettings> =>
  (await request('/store/settings', auth)).json()

export const saveSettings = async (
  auth: Auth,
  settings: Omit<StoreSettings, 'name'>,
): Promise<StoreSettings> => (await request('/store/settings', auth, settings, 'PUT')).json()

export type TeamMember = { email: string; name: string; joined: boolean }

export const listManagers = async (auth: Auth): Promise<TeamMember[]> =>
  (await request('/store/managers', auth)).json()

export const inviteManager = async (auth: Auth, email: string, name: string): Promise<void> => {
  await request('/store/managers', auth, { email, name })
}
