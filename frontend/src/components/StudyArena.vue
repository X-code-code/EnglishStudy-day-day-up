<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import type { ChoiceOption, WordItem } from '../types'
import { api } from '../services/api'
import { playSentenceAudio, playWordPronunciation } from '../utils/audio'
import SpellingStage from './SpellingStage.vue'
import WordDetailView from './WordDetailView.vue'

const props = defineProps<{
  bookId: string
  bookName: string
  mode: 'new' | 'review'
  scope: 'normal' | 'wrong' | 'all_learned'
  accent: 'us' | 'uk'
}>()

const emit = defineEmits<{
  exit: []
}>()

const loading = ref(true)
const errorMsg = ref('')

// Group queues (10 words per round)
const groupWords = ref<WordItem[]>([])
const choiceQueue = ref<WordItem[]>([])
const choiceRetryMap = ref<Map<string, WordItem>>(new Map())
const wordsWithChoiceError = ref<Set<string>>(new Set())
const choppedWords = ref<Set<string>>(new Set())

// Stage within a group: 'choice' | 'spell' | 'done'
const stage = ref<'choice' | 'spell' | 'done'>('choice')
const spellQueue = ref<WordItem[]>([])
const spellRetryMap = ref<Map<string, WordItem>>(new Map())

// Per-card state
const wrongPicks = ref<Set<number>>(new Set())
const hintLevel = ref<0 | 1 | 2>(0)
const correctFlashIndex = ref<number | null>(null)
const showFullDetail = ref(false)
const hideSentence = ref(false)
const bannerNotice = ref('')
const lastDone = ref<{ word: string; meaning: string } | null>(null)

const currentWord = computed(() => choiceQueue.value[0] || null)
const currentSpellWord = computed(() => spellQueue.value[0] || null)

const remainingChoiceCount = computed(() => choiceQueue.value.length + choiceRetryMap.value.size)
const remainingSpellCount = computed(() => spellQueue.value.length + spellRetryMap.value.size)

const primarySentence = computed(() => currentWord.value?.sentences?.[0] || null)

function highlightWord(sentence: string, target: string): { text: string; highlight: boolean }[] {
  if (!sentence || !target) return [{ text: sentence, highlight: false }]
  const stem = target.toLowerCase().slice(0, Math.max(3, target.length - 2))
  const escaped = stem.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const regex = new RegExp(`(${escaped}[a-zA-Z]*)`, 'gi')
  const parts: { text: string; highlight: boolean }[] = []
  let lastIndex = 0
  for (const m of sentence.matchAll(regex)) {
    const idx = m.index ?? 0
    if (idx > lastIndex) parts.push({ text: sentence.slice(lastIndex, idx), highlight: false })
    parts.push({ text: m[0], highlight: true })
    lastIndex = idx + m[0].length
  }
  if (lastIndex < sentence.length) parts.push({ text: sentence.slice(lastIndex), highlight: false })
  return parts.length ? parts : [{ text: sentence, highlight: false }]
}

function resetCardState() {
  wrongPicks.value = new Set()
  hintLevel.value = 0
  correctFlashIndex.value = null
  showFullDetail.value = false
}

function showBanner(msg: string) {
  bannerNotice.value = msg
  setTimeout(() => {
    if (bannerNotice.value === msg) bannerNotice.value = ''
  }, 2600)
}

async function loadNextGroup() {
  loading.value = true
  errorMsg.value = ''
  resetCardState()
  wordsWithChoiceError.value = new Set()
  choppedWords.value = new Set()
  choiceRetryMap.value = new Map()
  spellRetryMap.value = new Map()
  stage.value = 'choice'

  try {
    const res = await api.getStudySession(props.bookId, props.mode, 10, props.scope)
    groupWords.value = res.words
    choiceQueue.value = [...res.words]
    if (!res.words.length) {
      stage.value = 'done'
    }
  } catch (err: any) {
    errorMsg.value = err?.message || '加载学习队列失败'
  } finally {
    loading.value = false
  }
}

watch(
  () => currentWord.value?.word,
  (w) => {
    if (w && stage.value === 'choice' && !showFullDetail.value) {
      playWordPronunciation(currentWord.value!.display_word, props.accent)
    }
  }
)

function advanceChoiceQueue() {
  const finished = choiceQueue.value.shift()
  if (finished) {
    lastDone.value = { word: finished.display_word, meaning: finished.primary_meaning }
  }
  resetCardState()

  if (choiceQueue.value.length > 0) {
    return
  }

  // Pass complete: if any word in this pass had mistakes, loop only those error words!
  if (choiceRetryMap.value.size > 0) {
    const retryList = Array.from(choiceRetryMap.value.values())
    choiceRetryMap.value = new Map()
    // Reshuffle options for retry pass
    for (const item of retryList) {
      if (item.options) {
        item.options = [...item.options].sort(() => Math.random() - 0.5)
      }
    }
    choiceQueue.value = retryList
    showBanner(`本组有 ${retryList.length} 个词曾选错，开始巩固重刷`)
    return
  }

  // All 10 words passed choice cleanly!
  if (props.mode === 'review') {
    const toSpell = groupWords.value.filter((w) => !choppedWords.value.has(w.word))
    if (toSpell.length > 0) {
      spellQueue.value = [...toSpell]
      stage.value = 'spell'
      showBanner('四选一全部无误！进入本组拼写测试')
      return
    }
  }
  stage.value = 'done'
}

async function selectOption(idx: number, opt: ChoiceOption) {
  const word = currentWord.value
  if (!word || correctFlashIndex.value !== null || wrongPicks.value.has(idx)) return

  if (opt.is_correct) {
    correctFlashIndex.value = idx
    const hadErr = wrongPicks.value.size > 0 || wordsWithChoiceError.value.has(word.word)
    if (wrongPicks.value.size > 0) {
      choiceRetryMap.value.set(word.word, word)
    } else if (!wordsWithChoiceError.value.has(word.word)) {
      // First clean pass for this word in choice stage
      api.recordWordResult(word.word, 'pass_clean', props.mode).catch(() => {})
    } else {
      // Passed cleanly on retry pass
      api.recordWordResult(word.word, 'pass_with_errors', props.mode).catch(() => {})
    }
    setTimeout(() => {
      advanceChoiceQueue()
    }, 220)
    return
  }

  // Wrong option selected
  const nextWrong = new Set(wrongPicks.value)
  nextWrong.add(idx)
  wrongPicks.value = nextWrong
  wordsWithChoiceError.value.add(word.word)
  choiceRetryMap.value.set(word.word, word)

  const errCount = nextWrong.size
  if (errCount === 1) {
    hintLevel.value = 1
  } else if (errCount === 2) {
    hintLevel.value = 2
  } else if (errCount >= 3) {
    // 3rd wrong pick -> jump straight to full word detail view!
    showFullDetail.value = true
  }
}

function onReturnFromDetail() {
  // User finished reading full word detail -> come back and re-pick this same word until right!
  showFullDetail.value = false
  wrongPicks.value = new Set()
  hintLevel.value = 2
  if (currentWord.value) {
    playWordPronunciation(currentWord.value.display_word, props.accent)
  }
}

async function onChopCurrentWord() {
  const w = stage.value === 'spell' ? currentSpellWord.value : currentWord.value
  if (!w) return
  choppedWords.value.add(w.word)
  choiceRetryMap.value.delete(w.word)
  spellRetryMap.value.delete(w.word)
  api.recordWordResult(w.word, 'chop', props.mode).catch(() => {})

  if (stage.value === 'spell') {
    spellQueue.value.shift()
    lastDone.value = { word: w.display_word, meaning: '已斩' }
    if (spellQueue.value.length === 0) {
      if (spellRetryMap.value.size > 0) {
        spellQueue.value = Array.from(spellRetryMap.value.values())
        spellRetryMap.value = new Map()
      } else {
        stage.value = 'done'
      }
    }
  } else {
    showFullDetail.value = false
    advanceChoiceQueue()
  }
}

function onSpellPass(hadError: boolean) {
  const finished = spellQueue.value.shift()
  if (!finished) return
  lastDone.value = { word: finished.display_word, meaning: finished.primary_meaning }

  if (hadError) {
    spellRetryMap.value.set(finished.word, finished)
    api.recordWordResult(finished.word, 'spell_fail', 'review').catch(() => {})
  } else {
    api.recordWordResult(finished.word, 'spell_pass', 'review').catch(() => {})
  }

  if (spellQueue.value.length === 0) {
    if (spellRetryMap.value.size > 0) {
      const retryList = Array.from(spellRetryMap.value.values())
      spellRetryMap.value = new Map()
      spellQueue.value = retryList
      showBanner(`本组有 ${retryList.length} 个词曾拼错，继续拼写巩固`)
    } else {
      stage.value = 'done'
    }
  }
}

function onWordUpdated(updated: WordItem) {
  if (currentWord.value && currentWord.value.word === updated.word) {
    Object.assign(currentWord.value, updated)
  }
}

function manualHint() {
  if (hintLevel.value < 2) {
    hintLevel.value = (hintLevel.value + 1) as 0 | 1 | 2
  } else {
    showFullDetail.value = true
  }
}

function onKeyDown(e: KeyboardEvent) {
  if (stage.value !== 'choice') return
  if (showFullDetail.value) {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      onReturnFromDetail()
    }
    return
  }
  const w = currentWord.value
  if (!w || !w.options) return
  if (['1', '2', '3', '4'].includes(e.key)) {
    const idx = Number(e.key) - 1
    if (w.options[idx]) {
      e.preventDefault()
      selectOption(idx, w.options[idx])
    }
  } else if (e.key === ' ') {
    e.preventDefault()
    playWordPronunciation(w.display_word, props.accent)
  }
}

onMounted(() => {
  loadNextGroup()
  window.addEventListener('keydown', onKeyDown)
})

onUnmounted(() => {
  window.removeEventListener('keydown', onKeyDown)
})
</script>

<template>
  <div class="arena-shell">
    <!-- Loading -->
    <div v-if="loading" class="center-box">
      <div class="spinner"></div>
      <p>正在准备 10 词学习小组...</p>
    </div>

    <!-- Error -->
    <div v-else-if="errorMsg" class="center-box">
      <p class="err-msg">{{ errorMsg }}</p>
      <button class="primary-btn" @click="emit('exit')">返回首页</button>
    </div>

    <!-- Full Word Detail View (triggered on 3rd error) -->
    <WordDetailView
      v-else-if="showFullDetail && currentWord"
      :word="currentWord"
      :accent="accent"
      primary-action-label="继续重选"
      @next="onReturnFromDetail"
      @chop="onChopCurrentWord"
      @updated="onWordUpdated"
    />

    <!-- Stage B: Review Spelling Test -->
    <SpellingStage
      v-else-if="stage === 'spell' && currentSpellWord"
      :word="currentSpellWord"
      :remaining-count="remainingSpellCount"
      :last-done="lastDone"
      :accent="accent"
      @pass="onSpellPass"
      @chop="onChopCurrentWord"
      @back="emit('exit')"
    />

    <!-- Stage Done / Empty -->
    <div v-else-if="stage === 'done'" class="center-box done-card">
      <div class="done-icon">🎉</div>
      <h2 v-if="groupWords.length">本组 10 词已全部通关！</h2>
      <h2 v-else>{{ mode === 'new' ? '这本词书的新词已经学完啦' : '当前没有到期需要复习的单词' }}</h2>
      <p class="done-sub">
        {{ bookName }} · {{ mode === 'new' ? '新词模式' : '复习模式（认读+拼写）' }}
      </p>
      <div class="done-actions">
        <button class="ghost-btn" @click="emit('exit')">返回首页</button>
        <button v-if="groupWords.length" class="primary-btn" @click="loadNextGroup">继续下一组 (10词)</button>
      </div>
    </div>

    <!-- Stage A: 4-Choice Card (New Mode / Review Mode) -->
    <div v-else-if="currentWord" class="choice-page">
      <!-- Top Bar -->
      <div class="top-bar">
        <div class="top-left">
          <button class="back-btn" @click="emit('exit')">‹</button>
          <span class="remain-text">{{ mode === 'new' ? '需学习' : '需复习' }} {{ remainingChoiceCount }}</span>
          <span v-if="lastDone" class="last-done">✓ {{ lastDone.word }}: {{ lastDone.meaning }}</span>
        </div>
        <div class="top-right">
          <button
            class="icon-btn"
            :title="hideSentence ? '显示例句' : '隐藏例句'"
            @click="hideSentence = !hideSentence"
          >
            {{ hideSentence ? '👁' : '🙈' }}
          </button>
        </div>
      </div>

      <div v-if="bannerNotice" class="toast-banner">{{ bannerNotice }}</div>

      <!-- Word + Phonetic + Hints -->
      <div class="word-hero">
        <h1 class="hero-word">{{ currentWord.display_word }}</h1>
        <button class="phonetic-chip" @click="playWordPronunciation(currentWord.display_word, accent)">
          <span class="accent-pill">{{ accent === 'uk' ? '英' : '美' }} 🔊</span>
          <span class="ipa">
            /{{ ((accent === 'uk' ? currentWord.phonetic_uk : currentWord.phonetic_us) || currentWord.phonetic_us || '').replace(/^\/|\/$/g, '') }}/
          </span>
        </button>

        <!-- New Mode: sentence always shown (unless hidden); Review Mode: shown after 1st mistake -->
        <div class="context-area">
          <template v-if="!hideSentence && (mode === 'new' || hintLevel >= 1)">
            <div v-if="primarySentence" class="sent-box" @click="playSentenceAudio(primarySentence.en, accent)">
              <span v-if="primarySentence.from_exam" class="exam-tag">试卷原句</span>
              <span
                v-for="(seg, idx) in highlightWord(primarySentence.en, currentWord.display_word)"
                :key="idx"
                :class="{ 'bold-target': seg.highlight }"
              >{{ seg.text }}</span>
            </div>
            <!-- New mode 1st mistake -> full Chinese sentence translation -->
            <p v-if="mode === 'new' && hintLevel >= 1 && primarySentence?.cn" class="sent-cn-hint">
              {{ primarySentence.cn }}
            </p>
          </template>

          <!-- New mode 2nd mistake -> English definition hint -->
          <p v-if="mode === 'new' && hintLevel >= 2 && currentWord.english_def" class="def-hint">
            {{ currentWord.english_def.split('\n')[0] }}
          </p>

          <!-- Review mode 2nd mistake -> Root mnemonic (or English def fallback) -->
          <p v-if="mode === 'review' && hintLevel >= 2" class="def-hint">
            {{ currentWord.root_mnemonic || currentWord.english_def.split('\n')[0] || '再想想词义，错第3次将展示单词全解' }}
          </p>
        </div>
      </div>

      <!-- 4 Chinese Meaning Options -->
      <div class="options-list">
        <button
          v-for="(opt, idx) in currentWord.options || []"
          :key="idx"
          class="option-card"
          :class="{
            wrong: wrongPicks.has(idx),
            correct: correctFlashIndex === idx,
          }"
          @click="selectOption(idx, opt)"
        >
          <div class="opt-content">
            <div v-if="wrongPicks.has(idx)" class="opt-reveal-word">{{ opt.word }}</div>
            <div class="opt-meaning">{{ opt.meaning }}</div>
          </div>
          <span v-if="wrongPicks.has(idx)" class="opt-x">×</span>
          <span v-else-if="correctFlashIndex === idx" class="opt-check">✓</span>
        </button>
      </div>

      <!-- Bottom Bar -->
      <div class="bottom-bar">
        <button class="bottom-btn" @click="onChopCurrentWord">斩</button>
        <button class="bottom-btn" title="提示" @click="manualHint">💡</button>
        <button class="bottom-btn" title="重播发音" @click="playWordPronunciation(currentWord.display_word, accent)">🔊</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.arena-shell {
  height: 100%;
  width: 100%;
  background: #f5f7fa;
  display: flex;
  flex-direction: column;
}

.choice-page {
  flex: 1;
  display: flex;
  flex-direction: column;
  max-width: 640px;
  width: 100%;
  margin: 0 auto;
  height: 100%;
  position: relative;
}

.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
}

.top-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.back-btn {
  background: transparent;
  border: none;
  font-size: 28px;
  line-height: 1;
  color: #334155;
  cursor: pointer;
  padding: 0 4px;
}

.remain-text {
  font-size: 14px;
  color: #64748b;
  white-space: nowrap;
}

.last-done {
  font-size: 13px;
  color: #94a3b8;
  border-left: 1px solid #cbd5e1;
  padding-left: 10px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.icon-btn {
  background: transparent;
  border: none;
  font-size: 18px;
  cursor: pointer;
}

.toast-banner {
  background: #eff6ff;
  color: #1d4ed8;
  font-size: 13px;
  text-align: center;
  padding: 7px 14px;
  margin: 0 18px;
  border-radius: 8px;
}

.word-hero {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 8px 24px 12px;
  text-align: center;
}

.hero-word {
  font-size: 40px;
  font-weight: 700;
  color: #161b26;
  margin: 0 0 10px;
  letter-spacing: -0.5px;
}

.phonetic-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  border: none;
  cursor: pointer;
  color: #6b7280;
  font-size: 16px;
  margin-bottom: 14px;
}

.accent-pill {
  background: #e2e6ee;
  color: #4b5563;
  font-size: 12px;
  padding: 2px 7px;
  border-radius: 5px;
  font-weight: 600;
}

.context-area {
  max-width: 520px;
  width: 100%;
  min-height: 54px;
}

.sent-box {
  font-size: 16px;
  color: #1f2937;
  line-height: 1.55;
  cursor: pointer;
}

.exam-tag {
  display: inline-block;
  background: #fef3c7;
  color: #b45309;
  font-size: 11px;
  font-weight: 600;
  padding: 1px 6px;
  border-radius: 4px;
  margin-right: 6px;
  vertical-align: middle;
}

.bold-target {
  font-weight: 700;
  color: #0f172a;
}

.sent-cn-hint {
  margin: 8px 0 0;
  font-size: 14px;
  color: #64748b;
  line-height: 1.5;
}

.def-hint {
  margin: 8px 0 0;
  font-size: 13px;
  color: #94a3b8;
  line-height: 1.45;
}

.options-list {
  padding: 0 18px 14px;
  display: flex;
  flex-direction: column;
  gap: 11px;
}

.option-card {
  width: 100%;
  background: #ffffff;
  border: 1px solid #eef0f4;
  border-radius: 14px;
  padding: 16px 18px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  text-align: left;
  cursor: pointer;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
  transition: transform 0.08s, background-color 0.15s;
}

.option-card:active {
  transform: scale(0.99);
}

.option-card.wrong {
  background: #f5dfdf;
  border-color: #f0c9c9;
  cursor: default;
}

.option-card.correct {
  background: #dcfce7;
  border-color: #86efac;
}

.opt-content {
  flex: 1;
  min-width: 0;
}

.opt-reveal-word {
  font-size: 16px;
  font-weight: 600;
  color: #1f2937;
  margin-bottom: 2px;
}

.opt-meaning {
  font-size: 15px;
  color: #1e293b;
  line-height: 1.4;
}

.option-card.wrong .opt-meaning {
  color: #64748b;
  font-size: 14px;
}

.opt-x {
  color: #d94444;
  font-size: 20px;
  font-weight: 700;
  margin-left: 12px;
}

.opt-check {
  color: #16a34a;
  font-size: 20px;
  font-weight: 700;
  margin-left: 12px;
}

.bottom-bar {
  display: flex;
  justify-content: space-around;
  align-items: center;
  padding: 10px 18px 18px;
}

.bottom-btn {
  background: transparent;
  border: none;
  font-size: 16px;
  font-weight: 600;
  color: #475569;
  padding: 8px 24px;
  cursor: pointer;
}

.center-box {
  margin: auto;
  text-align: center;
  padding: 32px;
  max-width: 420px;
}

.done-icon {
  font-size: 48px;
  margin-bottom: 12px;
}

.done-sub {
  color: #64748b;
  font-size: 14px;
  margin-bottom: 20px;
}

.done-actions {
  display: flex;
  gap: 12px;
  justify-content: center;
}

.primary-btn {
  background: #2563eb;
  color: #ffffff;
  border: none;
  border-radius: 10px;
  padding: 11px 22px;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.ghost-btn {
  background: #e2e8f0;
  color: #1e293b;
  border: none;
  border-radius: 10px;
  padding: 11px 22px;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.spinner {
  width: 32px;
  height: 32px;
  border: 3px solid #cbd5e1;
  border-top-color: #2563eb;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
  margin: 0 auto 12px;
}

@keyframes spin {
  to { transform: rotate(360deg); }
}

.err-msg {
  color: #dc2626;
  margin-bottom: 14px;
}
</style>
