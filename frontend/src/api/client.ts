const API_BASE = '/api/v1'

function authHeaders(): HeadersInit {
  const token = getStoredToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

export async function register(data: {
  username: string
  email: string
  password: string
  employee_id: string
}) {
  const res = await fetch(`${API_BASE}/auth/register`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? 'Registration failed')
  }
  return res.json()
}

export async function signin(data: { username: string; password: string }) {
  const res = await fetch(`${API_BASE}/auth/signin`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? 'Invalid credentials')
  }
  return res.json()
}

export async function getCurrentSession() {
  const res = await fetch(`${API_BASE}/chat/sessions/current`, {
    headers: authHeaders(),
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? 'Failed to load conversation')
  }
  return res.json()
}

export async function sendChatMessage(data: {
  text?: string
  audio?: Blob
  conversationId?: number
}) {
  const formData = new FormData()
  if (data.text) formData.append('text', data.text)
  if (typeof data.conversationId === 'number') {
    formData.append('conversation_id', String(data.conversationId))
  }
  if (data.audio) formData.append('audio', data.audio, 'voice.webm')

  const res = await fetch(`${API_BASE}/chat/message`, {
    method: 'POST',
    headers: authHeaders(),
    body: formData,
  })
  if (!res.ok) {
    const err = await res.json().catch(() => ({}))
    throw new Error(err.detail ?? 'Failed to send message')
  }
  return res.json()
}

export function getStoredToken(): string | null {
  return localStorage.getItem('jarvis_token')
}

export function setStoredToken(token: string): void {
  localStorage.setItem('jarvis_token', token)
}

export function clearStoredToken(): void {
  localStorage.removeItem('jarvis_token')
}
