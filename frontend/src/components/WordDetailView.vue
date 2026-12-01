<script setup lang="ts">
import { computed, ref } from 'vue'
import type { WordItem } from '../types'
import { playSentenceAudio, playWordPronunciation } from '../utils/audio'
import { api } from '../services/api'

const props = defineProps<{
  word: WordItem
  accent: 'us' | 'uk'
  primaryActionLabel?: string
  showChop?: boolean
}>()

const emit = defineEmits<{
  next: []
  chop: []
  updated: [WordItem]
}>()

type DetailTab = 'phrases' | 'derivatives' | 'inflections' | 'english' | 'synonyms' | 'confusables'
const activeTab = ref<DetailTab>('phrases')
const enriching = ref(false)
const enrichError = ref('')

const tabs: { id: DetailTab; label: string }[] = [
  { id: 'phrases', label: '词组搭配' },
  { id: 'derivatives', label: '派生词' },
  { id: 'inflections', label: '单词变形' },
  { id: 'english', label: '英文释义' },
  { id: 'synonyms', label: '近义词' },
  { id: 'confusables', label: '形近词' },
]

const primarySentence = computed(() => props.word.sentences?.[0] || null)

function highlightWord(sentence: string, target: string): { text: string; highlight: boolean }[] {
  if (!sentence || !target) return [{ text: sentence, highlight: false }]
  const stem = target.toLowerCase().slice(0, Math.max(3, target.length - 2))
  const escaped = stem.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const regex = new RegExp(`(${escaped}[a-zA-Z]*)`, 'gi')
  const parts: { text: string; highlight: boolean }[] = []
  let lastIndex = 0
  for (const m of sentence.matchAll(regex)) {
    const idx = m.index ?? 0
    if (idx > lastIndex) {
      parts.push({ text: sentence.slice(lastIndex, idx), highlight: false })
    }
    parts.push({ text: m[0], highlight: true })
    lastIndex = idx + m[0].length
  }
  if (lastIndex < sentence.length) {
    parts.push({ text: sentence.slice(lastIndex), highlight: false })
  }
  return parts.length ? parts : [{ text: sentence, highlight: false }]
}

async function onToggleStar() {
  try {
    const res = await api.toggleStar(props.word.word)
    emit('updated', { ...props.word, starred: res.starred })
  } catch {
    // ignore transient error
  }
}

async function onEnrichAI() {
  if (enriching.value) return
  enriching.value = true
  enrichError.value = ''
  try {
    const res = await api.enrichWordWithAI(props.word.word)
    emit('updated', res.word)
  } catch (err: any) {
    enrichError.value = err?.message || '补全失败，请检查 .env 中的 API Key'
  } finally {
    enriching.value = false
  }
}
</script>

<template>
  <div class="detail-page">
    <div class="detail-scroll">
      <!-- Header: Word + Star -->
      <div class="detail-header">
        <div>
          <h1 class="detail-word">{{ word.display_word }}</h1>
          <div class="phonetic-row">
            <button
              v-if="word.phonetic_us"
              class="phonetic-pill"
              @click="playWordPronunciation(word.display_word, 'us')"
            >
              <span class="pill-tag">美 🔊</span>
              <span class="ipa">/{{ word.phonetic_us.replace(/^\/|\/$/g, '') }}/</span>
            </button>
            <button
              v-if="word.phonetic_uk"
              class="phonetic-pill"
              @click="playWordPronunciation(word.display_word, 'uk')"
            >
              <span class="pill-tag">英 🔊</span>
              <span class="ipa">/{{ word.phonetic_uk.replace(/^\/|\/$/g, '') }}/</span>
            </button>
          </div>
        </div>
        <button
          class="star-btn"
          :class="{ active: word.starred }"
          title="收藏单词"
          @click="onToggleStar"
        >
          {{ word.starred ? '★' : '☆' }}
        </button>
      </div>

      <!-- Core Chinese meanings -->
      <div class="core-trans">
        <div v-for="(t, i) in word.trans" :key="i" class="trans-line">
          <span v-if="t.pos" class="pos-tag">{{ t.pos }}</span>
          <span>{{ t.cn }}</span>
        </div>
      </div>

      <!-- Card 1: 词根助记 -->
      <div class="info-card">
        <div class="card-badge-row">
          <span class="card-badge">词根助记</span>
          <button
            v-if="!word.root_mnemonic || word.root_mnemonic.startsWith('构词拆解：')"
            class="enrich-btn"
            :disabled="enriching"
            @click="onEnrichAI"
          >
            {{ enriching ? '生成中...' : 'AI 补充解析' }}
          </button>
        </div>
        <p v-if="word.root_mnemonic" class="mnemonic-text">{{ word.root_mnemonic }}</p>
        <p v-else class="empty-tip">暂无词根助记，可点击右上角“AI 补充解析”自动生成并离线缓存。</p>
        <p v-if="enrichError" class="error-tip">{{ enrichError }}</p>
      </div>

      <!-- Card 2: 例句（无漫画配图，纯文字+朗读） -->
      <div class="info-card">
        <div class="card-badge-row">
          <span class="card-badge">{{ primarySentence?.from_exam ? '试卷原句' : '例句' }}</span>
        </div>
        <template v-if="primarySentence">
          <div class="sentence-row">
            <p class="sentence-en">
              <span
                v-for="(seg, idx) in highlightWord(primarySentence.en, word.display_word)"
                :key="idx"
                :class="{ 'hl-word': seg.highlight }"
              >{{ seg.text }}</span>
            </p>
            <button
              class="audio-icon-btn"
              title="朗读例句"
              @click="playSentenceAudio(primarySentence.en, accent)"
            >
              🔊
            </button>
          </div>
          <p v-if="primarySentence.cn" class="sentence-cn">{{ primarySentence.cn }}</p>
          <div v-if="word.sentences.length > 1" class="extra-sentences">
            <div v-for="(s, idx) in word.sentences.slice(1, 3)" :key="idx" class="extra-sent-item">
              <div class="sentence-row">
                <span class="extra-en">{{ s.en }}</span>
                <button class="audio-icon-btn small" @click="playSentenceAudio(s.en, accent)">🔊</button>
              </div>
              <div v-if="s.cn" class="extra-cn">{{ s.cn }}</div>
            </div>
          </div>
        </template>
        <p v-else class="empty-tip">暂无例句，可点击上方“AI 补充解析”生成双语例句。</p>
      </div>

      <!-- Card 3: 6-Tab Knowledge Section -->
      <div class="info-card">
        <div class="tab-pills">
          <button
            v-for="tb in tabs"
            :key="tb.id"
            class="tab-pill"
            :class="{ active: activeTab === tb.id }"
            @click="activeTab = tb.id"
          >
            {{ tb.label }}
          </button>
        </div>

        <div class="tab-body">
          <!-- 词组搭配 -->
          <template v-if="activeTab === 'phrases'">
            <div v-if="word.phrases.length" class="kv-list">
              <div v-for="(p, i) in word.phrases" :key="i" class="kv-item">
                <div class="kv-en">{{ p.en }}</div>
                <div class="kv-cn">{{ p.cn }}</div>
              </div>
            </div>
            <p v-else class="empty-tip">暂无词组搭配数据</p>
          </template>

          <!-- 派生词 -->
          <template v-else-if="activeTab === 'derivatives'">
            <div v-if="word.derivatives.length" class="kv-list">
              <div v-for="(grp, i) in word.derivatives" :key="i" class="deriv-group">
                <div v-if="grp.pos" class="deriv-pos">{{ grp.pos }}</div>
                <div v-for="(dw, j) in grp.words" :key="j" class="kv-item">
                  <span class="kv-en">{{ dw.word }}</span>
                  <span class="kv-cn"> — {{ dw.cn }}</span>
                </div>
              </div>
            </div>
            <p v-else class="empty-tip">暂无派生词数据</p>
          </template>

          <!-- 单词变形 -->
          <template v-else-if="activeTab === 'inflections'">
            <div v-if="word.inflections.length" class="inflection-grid">
              <div v-for="(inf, i) in word.inflections" :key="i" class="inf-chip">
                <span class="inf-label">{{ inf.label }}</span>
                <span class="inf-val">{{ inf.value }}</span>
              </div>
            </div>
            <p v-else class="empty-tip">该词暂无特殊变形记录</p>
          </template>

          <!-- 英文释义 -->
          <template v-else-if="activeTab === 'english'">
            <p v-if="word.english_def" class="eng-def">{{ word.english_def }}</p>
            <p v-else class="empty-tip">暂无英文释义</p>
          </template>

          <!-- 近义词 -->
          <template v-else-if="activeTab === 'synonyms'">
            <div v-if="word.synonyms.length" class="kv-list">
              <div v-for="(sy, i) in word.synonyms" :key="i" class="kv-item">
                <div class="kv-cn">{{ sy.pos }} {{ sy.cn }}</div>
                <div class="syno-words">{{ sy.words.join('  /  ') }}</div>
              </div>
            </div>
            <p v-else class="empty-tip">暂无近义词数据</p>
          </template>

          <!-- 形近词 -->
          <template v-else-if="activeTab === 'confusables'">
            <div v-if="word.confusables.length" class="kv-list">
              <div v-for="(cf, i) in word.confusables" :key="i" class="kv-item">
                <div class="kv-en">{{ cf.word }}</div>
                <div class="kv-cn">{{ cf.cn }}</div>
              </div>
            </div>
            <p v-else class="empty-tip">暂无形近词数据</p>
          </template>
        </div>
      </div>
    </div>

    <!-- Bottom Sticky Action Bar -->
    <div class="detail-footer">
      <button v-if="showChop !== false" class="chop-text-btn" @click="emit('chop')">斩</button>
      <button class="next-primary-btn" @click="emit('next')">
        {{ primaryActionLabel || '下一题' }}
      </button>
    </div>
  </div>
</template>

<style scoped>
.detail-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  background: #f5f7fa;
}

.detail-scroll {
  flex: 1;
  overflow-y: auto;
  padding: 18px 18px 24px;
  max-width: 680px;
  width: 100%;
  margin: 0 auto;
}

.detail-header {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  margin-bottom: 10px;
}

.detail-word {
  font-size: 32px;
  font-weight: 700;
  color: #161b26;
  margin: 0 0 8px;
  letter-spacing: -0.3px;
}

.phonetic-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.phonetic-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  border: none;
  padding: 2px 0;
  cursor: pointer;
  color: #6b7280;
  font-size: 14px;
}

.pill-tag {
  background: #e2e6ee;
  color: #4b5563;
  font-size: 11px;
  padding: 2px 7px;
  border-radius: 5px;
  font-weight: 600;
}

.ipa {
  font-family: 'Segoe UI', system-ui, sans-serif;
}

.star-btn {
  background: transparent;
  border: none;
  font-size: 26px;
  color: #cbd5e1;
  cursor: pointer;
  line-height: 1;
  padding: 4px;
}

.star-btn.active {
  color: #f59e0b;
}

.core-trans {
  margin: 10px 0 18px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.trans-line {
  font-size: 15px;
  color: #1f2937;
  line-height: 1.5;
}

.pos-tag {
  color: #6b7280;
  margin-right: 6px;
  font-weight: 500;
}

.info-card {
  background: #ffffff;
  border-radius: 14px;
  padding: 16px;
  margin-bottom: 14px;
  box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
}

.card-badge-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10px;
}

.card-badge {
  display: inline-block;
  background: #eef1f6;
  color: #475569;
  font-size: 12px;
  font-weight: 600;
  padding: 3px 9px;
  border-radius: 6px;
}

.enrich-btn {
  background: #eff6ff;
  color: #2563eb;
  border: 1px solid #bfdbfe;
  border-radius: 6px;
  padding: 3px 10px;
  font-size: 12px;
  cursor: pointer;
}

.enrich-btn:disabled {
  opacity: 0.6;
  cursor: default;
}

.mnemonic-text {
  font-size: 15px;
  color: #1e293b;
  line-height: 1.65;
  margin: 0;
  white-space: pre-line;
}

.sentence-row {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 10px;
}

.sentence-en {
  font-size: 16px;
  color: #161b26;
  line-height: 1.55;
  margin: 0;
}

.hl-word {
  color: #2563eb;
  font-weight: 600;
}

.sentence-cn {
  margin: 8px 0 0;
  font-size: 14px;
  color: #64748b;
  line-height: 1.5;
}

.extra-sentences {
  margin-top: 12px;
  padding-top: 10px;
  border-top: 1px dashed #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.extra-en {
  font-size: 14px;
  color: #334155;
}

.extra-cn {
  font-size: 13px;
  color: #64748b;
}

.audio-icon-btn {
  background: #eff6ff;
  border: none;
  border-radius: 8px;
  padding: 6px 9px;
  cursor: pointer;
  font-size: 15px;
  flex-shrink: 0;
}

.audio-icon-btn.small {
  padding: 3px 7px;
  font-size: 13px;
}

.tab-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 14px;
}

.tab-pill {
  background: #f1f3f7;
  color: #4b5563;
  border: none;
  border-radius: 999px;
  padding: 6px 13px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}

.tab-pill.active {
  background: #5b6475;
  color: #ffffff;
}

.tab-body {
  min-height: 60px;
}

.kv-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.kv-en {
  font-size: 15px;
  color: #161b26;
  font-weight: 500;
}

.kv-cn {
  font-size: 13px;
  color: #64748b;
  margin-top: 2px;
}

.deriv-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.deriv-pos {
  font-size: 12px;
  font-weight: 700;
  color: #4f46e5;
}

.syno-words {
  font-size: 15px;
  color: #2563eb;
  margin-top: 4px;
  font-weight: 500;
}

.inflection-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.inf-chip {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 13px;
}

.inf-label {
  color: #64748b;
  margin-right: 6px;
}

.inf-val {
  color: #0f172a;
  font-weight: 600;
}

.eng-def {
  font-size: 14px;
  color: #334155;
  line-height: 1.6;
  white-space: pre-line;
  margin: 0;
}

.empty-tip {
  font-size: 13px;
  color: #94a3b8;
  margin: 0;
}

.error-tip {
  font-size: 12px;
  color: #dc2626;
  margin: 8px 0 0;
}

.detail-footer {
  background: #ffffff;
  border-top: 1px solid #e5e7eb;
  padding: 10px 18px;
  display: flex;
  align-items: center;
  gap: 16px;
  max-width: 680px;
  width: 100%;
  margin: 0 auto;
  box-sizing: border-box;
}

.chop-text-btn {
  background: transparent;
  border: none;
  font-size: 16px;
  font-weight: 600;
  color: #4b5563;
  padding: 10px 16px;
  cursor: pointer;
}

.next-primary-btn {
  flex: 1;
  background: #e8efff;
  color: #2563eb;
  border: none;
  border-radius: 10px;
  height: 44px;
  font-size: 16px;
  font-weight: 600;
  cursor: pointer;
}

.next-primary-btn:hover {
  background: #dbe6ff;
}
</style>
