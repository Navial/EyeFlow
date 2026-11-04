import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCurrentLang } from '../i18n'
import { ApiError, authEventFor, bumpSessionEpoch, getJson, onAuthEvent, parseRetryAfter, patchJson, postJson, type AuthEvent } from './client'

function reply(status: number, body?: unknown, headers: Record<string, string> = {}): Response {
  if (status === 204) return new Response(null, { status })
  return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json', ...headers } })
}

describe('Retry-After et événements de session', () => {
  it('parseRetryAfter : secondes entières >= 1 ; absent ou illisible = null', () => {
    expect(parseRetryAfter('57')).toBe(57)
    expect(parseRetryAfter(' 12 ')).toBe(12)
    expect(parseRetryAfter('0')).toBe(1)
    expect(parseRetryAfter('1.2')).toBe(2)
    expect(parseRetryAfter(null)).toBeNull()
    expect(parseRetryAfter(undefined)).toBeNull()
    expect(parseRetryAfter('Wed, 21 Oct 2026 07:28:00 GMT')).toBeNull()
    expect(parseRetryAfter('-5')).toBeNull()
  })
  it('seuls 401 not_authenticated et 403 must_change_password sont des événements de session', () => {
    expect(authEventFor(401, 'not_authenticated')).toBe('unauthenticated')
    expect(authEventFor(403, 'must_change_password')).toBe('must_change_password')
    // un mauvais mot de passe (401) n'est PAS une session perdue
    expect(authEventFor(401, 'invalid_credentials')).toBeNull()
    expect(authEventFor(401, '')).toBeNull()
    expect(authEventFor(403, 'forbidden')).toBeNull()
    expect(authEventFor(429, 'too_many_attempts')).toBeNull()
  })
})

describe('requêtes', () => {
  const fetchMock = vi.fn()
  const events: AuthEvent[] = []
  let off: () => void
  beforeEach(() => {
    fetchMock.mockReset()
    events.length = 0
    vi.stubGlobal('fetch', fetchMock)
    off = onAuthEvent((e) => events.push(e))
    setCurrentLang('en')
  })
  afterEach(() => { off(); vi.unstubAllGlobals() })

  it('GET : cookie de même origine, pas de Content-Type', async () => {
    fetchMock.mockResolvedValue(reply(200, { ok: true }))
    expect(await getJson('/zones', { a: 1, b: undefined })).toEqual({ ok: true })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/v1/zones?a=1')
    expect(init.credentials).toBe('same-origin')
    expect(init.headers['Content-Type']).toBeUndefined()
    expect(init.method).toBe('GET')
  })
  it('POST / PATCH : toujours Content-Type JSON, même sans corps (sinon 415)', async () => {
    fetchMock.mockResolvedValue(reply(204))
    await postJson('/auth/logout')
    let init = fetchMock.mock.calls[0][1]
    expect(init.method).toBe('POST')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(init.body).toBeUndefined()
    expect(init.credentials).toBe('same-origin')

    fetchMock.mockResolvedValue(reply(200, { user: { id: 1 } }))
    await patchJson('/auth/me', { language: 'it' })
    init = fetchMock.mock.calls[1][1]
    expect(init.method).toBe('PATCH')
    expect(init.headers['Content-Type']).toBe('application/json')
    expect(init.body).toBe('{"language":"it"}')
  })
  it('204 : pas de corps, la promesse se résout', async () => {
    fetchMock.mockResolvedValue(reply(204))
    await expect(postJson('/admin/users/3/reject')).resolves.toBeUndefined()
  })
  it('erreur : statut, code, détail du serveur et Retry-After sont conservés', async () => {
    fetchMock.mockResolvedValue(reply(429, { detail: 'Too many failed attempts, please try again later', code: 'too_many_attempts' }, { 'Retry-After': '57' }))
    const e = await postJson('/auth/login', { email: 'a', password: 'b' }).catch((x) => x)
    expect(e).toBeInstanceOf(ApiError)
    expect(e).toMatchObject({ status: 429, code: 'too_many_attempts', retryAfter: 57, detail: 'Too many failed attempts, please try again later' })
    expect(events).toEqual([])
  })
  it('corps d’erreur absent, non JSON ou à `detail` en liste : jamais d’exception de lecture', async () => {
    fetchMock.mockResolvedValueOnce(new Response('<html>502</html>', { status: 502 }))
    expect(await getJson('/x').catch((x) => x)).toMatchObject({ status: 502, code: '', detail: '' })
    fetchMock.mockResolvedValueOnce(reply(422, { detail: [{ loc: ['body', 'email'], msg: 'x' }], code: 'validation_error' }))
    const e = await postJson('/auth/register', {}).catch((x) => x)
    expect(e.code).toBe('validation_error')
    expect(e.detail).toContain('loc')
  })
  it('serveur injoignable : erreur de statut 0', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'))
    expect(await getJson('/zones').catch((x) => x)).toMatchObject({ status: 0 })
  })
  it('401 not_authenticated sur n’importe quelle requête : événement « unauthenticated »', async () => {
    fetchMock.mockResolvedValue(reply(401, { detail: 'Authentication required', code: 'not_authenticated' }))
    await getJson('/graph').catch(() => undefined)
    expect(events).toEqual(['unauthenticated'])
  })
  it('401 invalid_credentials (mauvais mot de passe) : AUCUN événement, l’utilisateur n’est pas déconnecté', async () => {
    fetchMock.mockResolvedValue(reply(401, { detail: 'Invalid email or password', code: 'invalid_credentials' }))
    await postJson('/auth/login', {}).catch(() => undefined)
    expect(events).toEqual([])
  })
  it('403 must_change_password : événement pour afficher le changement forcé', async () => {
    fetchMock.mockResolvedValue(reply(403, { detail: 'You must change', code: 'must_change_password' }))
    await getJson('/zones').catch(() => undefined)
    expect(events).toEqual(['must_change_password'])
  })
  it('un 401 d’une requête partie AVANT une connexion / déconnexion est ignoré (il ne coupe pas la session neuve)', async () => {
    let release: (r: Response) => void = () => undefined
    fetchMock.mockReturnValue(new Promise<Response>((resolve) => { release = resolve }))
    const pending = getJson('/graph').catch(() => undefined)
    bumpSessionEpoch()                                   // connexion pendant que la requête est en vol
    release(reply(401, { detail: 'x', code: 'not_authenticated' }))
    await pending
    expect(events).toEqual([])
    // et une requête partie après le changement compte normalement
    fetchMock.mockResolvedValue(reply(401, { detail: 'x', code: 'not_authenticated' }))
    await getJson('/graph').catch(() => undefined)
    expect(events).toEqual(['unauthenticated'])
  })
})
