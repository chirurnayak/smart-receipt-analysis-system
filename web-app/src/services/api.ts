import axios from 'axios'

export const ACCESS_TOKEN_KEY = 'receipt_access_token'
export const AUTH_EXPIRED_EVENT = 'receipt-auth-expired'

export function hasValidStoredToken(): boolean {
  const token = localStorage.getItem(ACCESS_TOKEN_KEY)
  if (!token) return false
  const parts = token.split('.')
  if (parts.length !== 3) {
    localStorage.removeItem(ACCESS_TOKEN_KEY)
    return false
  }
  try {
    const base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/')
    const payload = JSON.parse(atob(base64)) as { exp?: unknown }
    if (typeof payload.exp === 'number' && payload.exp * 1000 <= Date.now()) {
      localStorage.removeItem(ACCESS_TOKEN_KEY)
      return false
    }
    return true
  } catch {
    localStorage.removeItem(ACCESS_TOKEN_KEY)
    return false
  }
}

const api = axios.create({
  baseURL:
    import.meta.env.VITE_API_BASE_URL ||
    (import.meta.env.DEV ? 'http://127.0.0.1:8001/api/v1' : '/api/v1'),
  headers: {
    Accept: 'application/json',
    'Content-Type': 'application/json',
  },
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem(ACCESS_TOKEN_KEY)
  if (token) {
    config.headers.Authorization = `Bearer ${token}`
  } else {
    delete config.headers.Authorization
  }
  return config
})

api.interceptors.response.use(
  response => response,
  error => {
    if (axios.isAxiosError(error) && error.response?.status === 401) {
      const token = localStorage.getItem(ACCESS_TOKEN_KEY)
      if (token) {
        localStorage.removeItem(ACCESS_TOKEN_KEY)
        window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT))
      }
    }
    return Promise.reject(error)
  },
)

export default api
