export interface WordTrans {
  pos: string
  cn: string
}

export interface WordSentence {
  en: string
  cn: string
  from_exam?: boolean
}

export interface WordPhrase {
  en: string
  cn: string
}

export interface WordDerivativeGroup {
  pos: string
  words: { word: string; cn: string }[]
}

export interface WordInflection {
  label: string
  value: string
}

export interface WordSynonymGroup {
  pos: string
  cn: string
  words: string[]
}

export interface WordConfusable {
  word: string
  cn: string
}

export interface ChoiceOption {
  word: string
  meaning: string
  is_correct: boolean
}

export interface WordItem {
  word: string
  display_word: string
  phonetic_us: string
  phonetic_uk: string
  trans: WordTrans[]
  primary_meaning: string
  english_def: string
  root_mnemonic: string
  sentences: WordSentence[]
  phrases: WordPhrase[]
  derivatives: WordDerivativeGroup[]
  inflections: WordInflection[]
  synonyms: WordSynonymGroup[]
  confusables: WordConfusable[]
  status: 'new' | 'learning' | 'mastered' | 'chopped'
  starred: boolean
  in_wrong_book: boolean
  wrong_count: number
  reps: number
  due_at: string
  source_sentence?: string
  source_sentence_cn?: string
  options?: ChoiceOption[]
}

export interface BookInfo {
  id: string
  name: string
  description: string
  category: 'exam' | 'built_in' | 'custom'
  total: number
  new_count: number
  learned_count: number
  due_count: number
  chopped_count: number
  wrong_count: number
}

export interface AppSettings {
  active_book_id: string
  daily_new_goal: number
  group_size: number
  accent: 'us' | 'uk'
  auto_play_audio: boolean
}

export interface DashboardData {
  settings: AppSettings
  active_book: BookInfo | null
  books: BookInfo[]
  today: {
    day: string
    new_done: number
    review_done: number
    spell_done: number
    need_new_today: number
    need_review: number
  }
}

export interface StudySession {
  book_id: string
  mode: 'new' | 'review'
  scope: string
  total_pending: number
  group_size: number
  words: WordItem[]
}
