<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import type { WordItem } from '../types'
import { playWordPronunciation } from '../utils/audio'

const props = defineProps<{
  word: WordItem
  remainingCount: number
  lastDone: { word: string; meaning: string } | null
  accent: 'us' | 'uk'
}>()

const emit = defineEmits<{
  pass: [hadError: boolean]
  chop: []
  back: []
}>()

const typed = ref('')
const showWrongFeedback = ref(false)
const wrongInputSnapshot = ref('')
const hadErrorThisWord = ref(false)
const showHintBox = ref(false)
const showPassedFlash = ref(false)

const rows = [
  ['q', 'w', 'e', 'r', 't', 'y', 'u', 'i', 'o', 'p'],
  ['a', 's', 'd', 'f', 'g', 'h', 'j', 'k', 'l'],
  ['z', 'x', 'c', 'v', 'b', 'n', 'm'],
]

const hintText = computed(() => {
  const w = props.word.display_word
  const ph = props.accent === 'uk' ? props.word.phonetic_uk : props.word.phonetic_us
  const prefix = w.slice(0, Math.min(2, Math.max(1, Math.floor(w.length / 3))))
  return `${ph ? '/' + ph.replace(/^\/|\/$/g, '') + '/  ·  ' : ''}提示首字母: ${prefix}${'_'.repeat(Math.max(0, w.length - prefix.length))}`
})

watch(
  () => props.word.word,
  () => {
    typed.value = ''
    showWrongFeedback.value = false
    wrongInputSnapshot.value = ''
    hadErrorThisWord.value = false
    showHintBox.value = false
    showPassedFlash.value = false
    playWordPronunciation(props.word.display_word, props.accent)
  },
  { immediate: true }
)

function appendChar(ch: string) {
  if (showPassedFlash.value) return
  if (showWrongFeedback.value) {
    // Starting a clean re-type clears the orange-red mismatch view once user types
    showWrongFeedback.value = false
    typed.value = ''
  }
  if (typed.value.length < 36) {
    typed.value += ch
  }
}

function backspace() {
  if (showPassedFlash.value) return
  if (showWrongFeedback.value) {
    showWrongFeedback.value = false
    typed.value = ''
    return
  }
  typed.value = typed.value.slice(0, -1)
}

function submitSpelling() {
  if (showPassedFlash.value) return
  const candidate = typed.value.trim().toLowerCase()
  const expected = props.word.display_word.trim().toLowerCase()
  if (!candidate) return

  if (candidate === expected) {
    showWrongFeedback.value = false
    showPassedFlash.value = true
    playWordPronunciation(props.word.display_word, props.accent)
    setTimeout(() => {
      emit('pass', hadErrorThisWord.value)
    }, 260)
  } else {
    // Wrong or incomplete: turn orange-red, show correct word below, and play pronunciation!
    hadErrorThisWord.value = true
    wrongInputSnapshot.value = typed.value.trim()
    showWrongFeedback.value = true
    playWordPronunciation(props.word.display_word, props.accent)
  }
}

function skipToNext() {
  if (showPassedFlash.value) return
  if (!showWrongFeedback.value) {
    // First reveal the answer if user clicks "下一题" before trying
    hadErrorThisWord.value = true
    wrongInputSnapshot.value = typed.value.trim() || '（未拼写）'
    showWrongFeedback.value = true
    playWordPronunciation(props.word.display_word, props.accent)
    return
  }
  emit('pass', true)
}

function onKeyDown(e: KeyboardEvent) {
  if (e.ctrlKey || e.metaKey || e.altKey) return
  const target = e.target as HTMLElement | null
  if (target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA')) return

  if (/^[a-zA-Z\-']$/.test(e.key)) {
    e.preventDefault()
    appendChar(e.key.toLowerCase())
  } else if (e.key === 'Backspace') {
    e.preventDefault()
    backspace()
  } else if (e.key === 'Enter') {
    e.preventDefault()
    submitSpelling()
  }
}

onMounted(() => window.addEventListener('keydown', onKeyDown))
onUnmounted(() => window.removeEventListener('keydown', onKeyDown))
</script>

<template>
  <div class="spell-page">
    <!-- Top bar -->
    <div class="top-bar">
      <div class="top-left">
        <button class="back-btn" @click="emit('back')">‹</button>
        <span class="remain-text">需拼写 {{ remainingCount }}</span>
        <span v-if="lastDone" class="last-done">✓ {{ lastDone.word }}: {{ lastDone.meaning }}</span>
      </div>
      <div class="top-right">
        <button class="icon-btn" title="提示" @click="showHintBox = !showHintBox">💡</button>
      </div>
    </div>

    <!-- Center Prompt & Input Display -->
    <div class="spell-center">
      <div v-if="showWrongFeedback" class="wrong-display">
        <div class="wrong-typed">{{ wrongInputSnapshot }}</div>
        <div class="correct-word">{{ word.display_word }}</div>
        <div class="retry-tip">请照着正确单词再拼写一遍，或点“下一题”稍后重拼</div>
      </div>

      <div v-else class="typing-display">
        <span class="typed-text" :class="{ passed: showPassedFlash }">{{ typed }}</span>
        <span v-if="!showPassedFlash" class="caret"></span>
      </div>

      <div class="meaning-prompt">{{ word.primary_meaning }}</div>
      <div v-if="showHintBox" class="hint-line">{{ hintText }}</div>
    </div>

    <!-- Utility Bar (斩 / 💡 / 🔊) -->
    <div class="util-bar">
      <button class="util-btn" @click="emit('chop')">斩</button>
      <button class="util-btn" @click="showHintBox = !showHintBox">💡</button>
      <button class="util-btn" @click="playWordPronunciation(word.display_word, accent)">🔊</button>
    </div>

    <!-- Built-in Anti-Autocomplete QWERTY Keyboard -->
    <div class="keyboard-wrap">
      <div v-for="(row, rIdx) in rows" :key="rIdx" class="kb-row">
        <div v-if="rIdx === 2" class="kb-spacer"></div>
        <button
          v-for="ch in row"
          :key="ch"
          class="kb-key"
          @click="appendChar(ch)"
        >
          {{ ch }}
        </button>
        <button
          v-if="rIdx === 2"
          class="kb-key kb-back"
          title="删除"
          @click="backspace"
        >
          ⌫
        </button>
      </div>

      <!-- Bottom Submit / Next row -->
      <div class="kb-actions">
        <button class="btn-secondary" @click="skipToNext">下一题</button>
        <button
          class="btn-submit"
          :disabled="!typed.trim() && !showWrongFeedback"
          @click="submitSpelling"
        >
          提交
        </button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.spell-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #f5f7fa;
  user-select: none;
}

.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
  max-width: 680px;
  width: 100%;
  margin: 0 auto;
  box-sizing: border-box;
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
  font-size: 26px;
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

.spell-center {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 12px 24px;
  text-align: center;
}

.typing-display {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 54px;
  margin-bottom: 10px;
}

.typed-text {
  font-size: 38px;
  font-weight: 600;
  color: #161b26;
  letter-spacing: 0.5px;
}

.typed-text.passed {
  color: #16a34a;
}

.caret {
  display: inline-block;
  width: 2.5px;
  height: 36px;
  background: #4f6ef7;
  margin-left: 2px;
  animation: blink 1s infinite;
}

@keyframes blink {
  0%, 49% { opacity: 1; }
  50%, 100% { opacity: 0; }
}

.wrong-display {
  margin-bottom: 12px;
}

.wrong-typed {
  font-size: 38px;
  font-weight: 600;
  color: #e86a33;
  line-height: 1.2;
}

.correct-word {
  font-size: 36px;
  font-weight: 700;
  color: #161b26;
  margin-top: 4px;
}

.retry-tip {
  font-size: 12px;
  color: #94a3b8;
  margin-top: 6px;
}

.meaning-prompt {
  font-size: 17px;
  color: #334155;
  max-width: 480px;
  line-height: 1.5;
}

.hint-line {
  margin-top: 10px;
  font-size: 14px;
  color: #64748b;
}

.util-bar {
  display: flex;
  justify-content: space-around;
  align-items: center;
  max-width: 520px;
  width: 100%;
  margin: 0 auto 10px;
  padding: 4px 16px;
}

.util-btn {
  background: transparent;
  border: none;
  font-size: 16px;
  font-weight: 600;
  color: #475569;
  cursor: pointer;
  padding: 6px 18px;
}

.keyboard-wrap {
  background: #ebeef3;
  padding: 10px 6px 14px;
  width: 100%;
  box-sizing: border-box;
}

.kb-row {
  display: flex;
  justify-content: center;
  gap: 5px;
  margin-bottom: 7px;
  max-width: 620px;
  margin-left: auto;
  margin-right: auto;
}

.kb-spacer {
  flex: 0.45;
}

.kb-key {
  flex: 1;
  max-width: 52px;
  height: 44px;
  background: #ffffff;
  border: none;
  border-radius: 7px;
  font-size: 20px;
  font-weight: 500;
  color: #111827;
  box-shadow: 0 1px 1px rgba(0, 0, 0, 0.14);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: center;
}

.kb-key:active {
  background: #e2e8f0;
  transform: translateY(1px);
}

.kb-back {
  flex: 1.35;
  max-width: 70px;
  background: #d7dce4;
  font-size: 18px;
}

.kb-actions {
  display: flex;
  gap: 10px;
  max-width: 620px;
  margin: 10px auto 0;
  padding: 0 4px;
}

.btn-secondary {
  flex: 1;
  height: 44px;
  border: none;
  border-radius: 10px;
  background: #dde4f6;
  color: #2563eb;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.btn-submit {
  flex: 1.4;
  height: 44px;
  border: none;
  border-radius: 10px;
  background: #2563eb;
  color: #ffffff;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
}

.btn-submit:disabled {
  background: #cbd2df;
  color: #f8fafc;
  cursor: default;
}
</style>
