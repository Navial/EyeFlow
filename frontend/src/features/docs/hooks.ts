import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useMemo } from 'react'
import { deleteJson, getJson, postJson, putJson } from '../../api/client'
import { useTree } from '../../api/queries'
import { equipmentChoices } from './model'
import type { DocImage, DocLang, DocPage, DocRow, EquipmentDoc } from '../../api/types'

export const DOCS_KEY = ['docs'] as const

export function useDocsConfig() {
  return useQuery({
    queryKey: [...DOCS_KEY, 'config'],
    queryFn: ({ signal }) => getJson<{ auto_translation: boolean }>('/wiki/config', undefined, signal),
    staleTime: 5 * 60_000,
  })
}

/** Liste des pages, ou résultats de recherche quand `q` n'est pas vide. */
export function useDocPages(lang: DocLang, q: string) {
  const query = q.trim()
  return useQuery({
    queryKey: [...DOCS_KEY, 'pages', lang, query],
    queryFn: ({ signal }) => getJson<{ meta: { q: string | null }; rows: DocRow[] }>('/wiki/pages', query ? { lang, q: query } : { lang }, signal),
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  })
}

export function useDocPage(id: number | null, lang: DocLang) {
  return useQuery({
    queryKey: [...DOCS_KEY, 'page', id, lang],
    queryFn: ({ signal }) => getJson<DocPage>(`/wiki/pages/${id}`, { lang }, signal),
    enabled: id !== null,
    staleTime: 0,
  })
}

/** Fiche d'un équipement (sa description), dans `lang` ou à défaut dans la langue source de la page. */
export function useEquipmentDoc(code: string | null, lang: DocLang) {
  return useQuery({
    queryKey: [...DOCS_KEY, 'equipment', code, lang],
    queryFn: ({ signal }) => getJson<EquipmentDoc>(`/wiki/equipment/${encodeURIComponent(code!)}`, { lang }, signal),
    enabled: code !== null,
    staleTime: 0,
  })
}

/** Écrit la description d'un équipement : la page est créée à la première description. `baseRev` = la `rev` lue (absent si la version n'existe pas). */
export function useSaveEquipmentDoc() {
  const refresh = useRefreshDocs()
  return useMutation({
    mutationFn: (v: { code: string; lang: DocLang; body: string; baseRev?: number }) =>
      putJson<EquipmentDoc>(`/wiki/equipment/${encodeURIComponent(v.code)}`, { lang: v.lang, body: v.body, base_rev: v.baseRev }),
    onSuccess: refresh,
  })
}

function useRefreshDocs() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: DOCS_KEY })
}

export function useCreateDoc() {
  const refresh = useRefreshDocs()
  return useMutation({
    mutationFn: (v: { source_lang: DocLang; title: string; body: string; parent_id?: number | null }) => postJson<DocPage>('/wiki/pages', v),
    onSuccess: refresh,
  })
}

/** Crée (baseRev absent) ou modifie une version ; `baseRev` = la `rev` lue, pour que le serveur refuse si quelqu'un a modifié entre-temps. */
export function useSaveDocVersion(id: number) {
  const refresh = useRefreshDocs()
  return useMutation({
    mutationFn: (v: { lang: DocLang; title: string; body: string; baseRev?: number }) =>
      putJson<DocPage>(`/wiki/pages/${id}/versions/${v.lang}`, { title: v.title, body: v.body, base_rev: v.baseRev }),
    onSuccess: refresh,
  })
}

export function useAutoTranslate(id: number) {
  const refresh = useRefreshDocs()
  return useMutation({
    mutationFn: (v: { lang: DocLang; overwrite: boolean }) => postJson<DocPage>(`/wiki/pages/${id}/versions/${v.lang}/auto`, { overwrite: v.overwrite }),
    onSuccess: refresh,
  })
}

export function useDeleteDocVersion(id: number) {
  const refresh = useRefreshDocs()
  return useMutation({ mutationFn: (lang: DocLang) => deleteJson<DocPage>(`/wiki/pages/${id}/versions/${lang}`), onSuccess: refresh })
}

export function useDeleteDoc() {
  const refresh = useRefreshDocs()
  return useMutation({ mutationFn: (id: number) => deleteJson(`/wiki/pages/${id}`), onSuccess: refresh })
}

/** Place la page sous `parent_id` (null = racine), devant la page sœur `before_id` (absent = à la fin). */
export function useMoveDoc() {
  const refresh = useRefreshDocs()
  return useMutation({
    mutationFn: (v: { id: number; parent_id: number | null; before_id?: number | null }) =>
      putJson<DocPage>(`/wiki/pages/${v.id}/move`, { parent_id: v.parent_id, before_id: v.before_id ?? null }),
    onSuccess: refresh,
  })
}

export const MAX_IMAGE_BYTES = 5 * 1024 * 1024

const toBase64 = (file: File): Promise<string> => new Promise((resolve, reject) => {
  const reader = new FileReader()
  reader.onload = () => resolve(String(reader.result).split(',')[1] ?? '')
  reader.onerror = () => reject(reader.error)
  reader.readAsDataURL(file)
})

/** Envoie une image (le serveur vérifie le type d'après son contenu) ; renvoie son adresse. */
export async function uploadDocImage(file: File): Promise<DocImage> {
  if (file.size > MAX_IMAGE_BYTES) throw new Error('image too large')
  return postJson<DocImage>('/wiki/images', { name: file.name || 'image', data: await toBase64(file) })
}

/** Équipements de l'usine, pour choisir celui vers lequel on crée un lien. */
export function useEquipmentChoices() {
  const tree = useTree().data
  return useMemo(() => equipmentChoices(tree), [tree])
}
