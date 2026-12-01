import type { AppSettings, BookInfo, DashboardData, StudySession, WordItem } from '../types'

const BASE_URL = ''

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(`${BASE_URL}${url}`, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  const data = await resp.json()
  if (!resp.ok) {
    throw new Error(data?.error || `请求失败 (${resp.status})`)
  }
  return data as T
}

export const api = {
  getDashboard(bookId?: string): Promise<DashboardData> {
    const q = bookId ? `?book_id=${encodeURIComponent(bookId)}` : ''
    return requestJson(`/api/dashboard${q}`)
  },

  listBooks(): Promise<{ books: BookInfo[] }> {
    return requestJson('/api/books')
  },

  createBook(name: string, description = ''): Promise<{ ok: boolean; book: BookInfo }> {
    return requestJson('/api/books', {
      method: 'POST',
      body: JSON.stringify({ name, description }),
    })
  },

  importWordsToBook(bookId: string, words: string): Promise<{ ok: boolean; added: number }> {
    return requestJson(`/api/books/${encodeURIComponent(bookId)}/import`, {
      method: 'POST',
      body: JSON.stringify({ words, reopen_if_chopped: true }),
    })
  },

  getBookWords(
    bookId: string,
    opts: { search?: string; filter?: string; page?: number; pageSize?: number } = {}
  ): Promise<{ total: number; page: number; page_size: number; items: WordItem[] }> {
    const params = new URLSearchParams()
    if (opts.search) params.set('search', opts.search)
    if (opts.filter) params.set('filter', opts.filter)
    params.set('page', String(opts.page || 1))
    params.set('page_size', String(opts.pageSize || 40))
    return requestJson(`/api/books/${encodeURIComponent(bookId)}/words?${params.toString()}`)
  },

  updateSettings(patch: Partial<AppSettings>): Promise<{ ok: boolean; settings: AppSettings }> {
    return requestJson('/api/settings', {
      method: 'POST',
      body: JSON.stringify(patch),
    })
  },

  getStudySession(
    bookId: string,
    mode: 'new' | 'review',
    groupSize = 10,
    scope: 'normal' | 'wrong' | 'all_learned' = 'normal'
  ): Promise<StudySession> {
    const params = new URLSearchParams({
      book_id: bookId,
      mode,
      group_size: String(groupSize),
      scope,
    })
    return requestJson(`/api/study/session?${params.toString()}`)
  },

  recordWordResult(
    word: string,
    outcome: 'pass_clean' | 'pass_with_errors' | 'chop' | 'spell_pass' | 'spell_fail',
    mode: 'new' | 'review'
  ): Promise<{ ok: boolean }> {
    return requestJson('/api/study/result', {
      method: 'POST',
      body: JSON.stringify({ word, outcome, mode }),
    })
  },

  toggleStar(word: string): Promise<{ ok: boolean; starred: boolean }> {
    return requestJson(`/api/words/${encodeURIComponent(word)}/star`, { method: 'POST' })
  },

  getWordDetail(word: string): Promise<WordItem> {
    return requestJson(`/api/words/${encodeURIComponent(word)}`)
  },

  enrichWordWithAI(word: string): Promise<{ ok: boolean; word: WordItem }> {
    return requestJson(`/api/words/${encodeURIComponent(word)}/enrich`, { method: 'POST' })
  },
}
