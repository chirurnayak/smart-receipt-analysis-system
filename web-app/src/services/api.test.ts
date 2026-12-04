import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ACCESS_TOKEN_KEY, hasValidStoredToken } from './api'

const storedValues = new Map<string, string>()

beforeEach(() => {
  storedValues.clear()
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => storedValues.get(key) ?? null,
    setItem: (key: string, value: string) => storedValues.set(key, value),
    removeItem: (key: string) => storedValues.delete(key),
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function tokenWithExpiry(exp: number): string {
  const payload = btoa(JSON.stringify({ exp }))
  return `header.${payload}.signature`
}

describe('hasValidStoredToken', () => {
  it('returns false when there is no stored token', () => {
    expect(hasValidStoredToken()).toBe(false)
  })

  it('accepts a well-formed token that has not expired', () => {
    storedValues.set(ACCESS_TOKEN_KEY, tokenWithExpiry(Math.floor(Date.now() / 1000) + 60))

    expect(hasValidStoredToken()).toBe(true)
    expect(storedValues.has(ACCESS_TOKEN_KEY)).toBe(true)
  })

  it('removes expired and malformed tokens', () => {
    storedValues.set(ACCESS_TOKEN_KEY, tokenWithExpiry(Math.floor(Date.now() / 1000) - 60))
    expect(hasValidStoredToken()).toBe(false)
    expect(storedValues.has(ACCESS_TOKEN_KEY)).toBe(false)

    storedValues.set(ACCESS_TOKEN_KEY, 'not-a-jwt')
    expect(hasValidStoredToken()).toBe(false)
    expect(storedValues.has(ACCESS_TOKEN_KEY)).toBe(false)
  })
})
