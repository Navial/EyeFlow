/** Appels d'administration : chemins, méthodes, corps et paramètres exacts du contrat (NOTES_N.md §7.8.1 et §7.8.2). */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { setCurrentLang } from '../i18n'
import { fetchAudit, fetchAuditFacets } from './audit'
import { createUser, deleteUser, listSessions, patchUser, putUserAlertNotifications, revokeAllSessions, revokeSession } from './auth'
import { ApiError, setCurrentProject } from './client'

const fetchMock = vi.fn()
const json = (status: number, body?: unknown): Response =>
  status === 204 ? new Response(null, { status }) : new Response(JSON.stringify(body ?? {}), { status, headers: { 'Content-Type': 'application/json' } })
const last = () => {
  const [url, init] = fetchMock.mock.calls.at(-1) as [string, RequestInit]
  return { url, method: init.method, body: init.body === undefined ? undefined : JSON.parse(String(init.body)), headers: init.headers as Record<string, string> }
}

beforeEach(() => { fetchMock.mockReset(); vi.stubGlobal('fetch', fetchMock); setCurrentProject('usine_nord') })
afterEach(() => { vi.unstubAllGlobals(); setCurrentProject(null); setCurrentLang('en') })

describe('comptes', () => {
  it('création : POST /admin/users, réponse {user, temporary_password}', async () => {
    fetchMock.mockResolvedValue(json(201, { user: { id: 5 }, temporary_password: 'Abcd-1234' }))
    const res = await createUser({ email: 'a@x.be', display_name: 'Ada', role: 'viewer', language: 'fr' })
    expect(res.temporary_password).toBe('Abcd-1234')
    expect(last()).toMatchObject({ method: 'POST', body: { email: 'a@x.be', display_name: 'Ada', role: 'viewer', language: 'fr' } })
    expect(last().url).toBe('/api/v1/admin/users')                         // jamais de ?project= : les comptes sont communs à toutes les usines
    expect(last().headers['Content-Type']).toBe('application/json')
  })
  it('modification : PATCH avec nom, e-mail, rôle', async () => {
    fetchMock.mockResolvedValue(json(200, { user: { id: 5 } }))
    await patchUser(5, { display_name: 'Ada L.', email: 'n@x.be', role: 'manager' })
    expect(last()).toMatchObject({ method: 'PATCH', body: { display_name: 'Ada L.', email: 'n@x.be', role: 'manager' } })
    expect(last().url).toBe('/api/v1/admin/users/5')
  })
  it('alertes d’un autre compte : PUT /users/{id}/alert-notifications, champs absents non envoyés', async () => {
    fetchMock.mockResolvedValue(json(200, { alert_email: true, alert_min_severity: 'critical', smtp_configured: false }))
    const res = await putUserAlertNotifications(5, { alert_min_severity: 'critical' })
    expect(res.smtp_configured).toBe(false)
    expect(last()).toMatchObject({ method: 'PUT', body: { alert_min_severity: 'critical' } })
    expect(last().url).toContain('/api/v1/users/5/alert-notifications')
  })
  it('suppression : DELETE avec l’e-mail en paramètre (encodé), sans projet', async () => {
    fetchMock.mockResolvedValue(json(204))
    await deleteUser(5, 'a+b@x.be')
    expect(last().method).toBe('DELETE')
    expect(last().url).toBe('/api/v1/admin/users/5?confirm=a%2Bb%40x.be')
  })
  it('suppression : 422 confirm_mismatch et 409 self_delete / invalid_state gardent leur code', async () => {
    for (const [status, code] of [[422, 'confirm_mismatch'], [409, 'self_delete'], [409, 'invalid_state']] as const) {
      fetchMock.mockResolvedValueOnce(json(status, { detail: 'x', code }))
      const error = await deleteUser(5, 'a@x.be').catch((e: unknown) => e)
      expect(error).toBeInstanceOf(ApiError)
      expect((error as ApiError).code).toBe(code)
      expect((error as ApiError).status).toBe(status)
    }
  })
  it('sessions : liste nue, une session, toutes les sessions', async () => {
    fetchMock.mockResolvedValueOnce(json(200, [{ id: 'abc', current: true }]))
    expect(await listSessions(5)).toEqual([{ id: 'abc', current: true }])
    expect(last()).toMatchObject({ method: 'GET', url: '/api/v1/admin/users/5/sessions' })
    fetchMock.mockResolvedValueOnce(json(204))
    await revokeSession(5, 'a/b c')
    expect(last()).toMatchObject({ method: 'DELETE', url: '/api/v1/admin/users/5/sessions/a%2Fb%20c' })
    fetchMock.mockResolvedValueOnce(json(204))
    await revokeAllSessions(5)
    expect(last()).toMatchObject({ method: 'DELETE', url: '/api/v1/admin/users/5/sessions' })
  })
})

describe('journal', () => {
  it('lecture : paramètres présents seulement, `project` du filtre jamais remplacé par l’usine courante', async () => {
    fetchMock.mockResolvedValue(json(200, { rows: [], next_before: null }))
    await fetchAudit({ from: '2026-11-16T23:00:00Z', category: 'config', actor: 3, project: 'none', q: 'vapeur', limit: 50, before: 120 })
    const url = new URL(last().url, 'http://x')
    expect(url.pathname).toBe('/api/v1/admin/audit')
    expect(Object.fromEntries(url.searchParams)).toEqual({ from: '2026-11-16T23:00:00Z', category: 'config', actor: '3', project: 'none', q: 'vapeur', limit: '50', before: '120' })
    expect(last().method).toBe('GET')
  })
  it('sans filtre d’usine : aucun `project` (le projet affiché ne filtre pas le journal commun)', async () => {
    fetchMock.mockResolvedValue(json(200, { rows: [], next_before: null }))
    await fetchAudit({ limit: 50 })
    expect(new URL(last().url, 'http://x').searchParams.has('project')).toBe(false)
  })
  it('facettes', async () => {
    fetchMock.mockResolvedValue(json(200, { actors: [], projects: [], actions: [] }))
    await fetchAuditFacets()
    expect(last().url).toBe('/api/v1/admin/audit/facets')
  })
})
