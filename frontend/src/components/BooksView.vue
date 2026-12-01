<script setup lang="ts">
import { onMounted, ref, watch } from 'vue'
import type { BookInfo, WordItem } from '../types'
import { api } from '../services/api'
import { playWordPronunciation } from '../utils/audio'
import WordDetailView from './WordDetailView.vue'

const props = defineProps<{
  books: BookInfo[]
  activeBookId: string
  accent: 'us' | 'uk'
}>()

const emit = defineEmits<{
  switchBook: [bookId: string]
  refresh: []
}>()

const selectedBookId = ref(props.activeBookId || 'zhuan_sheng_ben')
const searchText = ref('')
const statusFilter = ref<'all' | 'new' | 'learned' | 'wrong' | 'chopped' | 'starred'>('all')
const words = ref<WordItem[]>([])
const total = ref(0)
const page = ref(1)
const loading = ref(false)
const inspectWord = ref<WordItem | null>(null)

// Create / Import modal
const showImportModal = ref(false)
const importBookName = ref('')
const importText = ref('')
const importing = ref(false)

async function loadWords() {
  loading.value = true
  try {
    const res = await api.getBookWords(selectedBookId.value, {
      search: searchText.value,
      filter: statusFilter.value,
      page: page.value,
      pageSize: 40,
    })
    words.value = res.items
    total.value = res.total
  } finally {
    loading.value = false
  }
}

watch([selectedBookId, statusFilter], () => {
  page.value = 1
  loadWords()
})

let searchTimer: number | null = null
function onSearchInput() {
  if (searchTimer) window.clearTimeout(searchTimer)
  searchTimer = window.setTimeout(() => {
    page.value = 1
    loadWords()
  }, 250)
}

async function openWord(w: WordItem) {
  try {
    inspectWord.value = await api.getWordDetail(w.word)
    playWordPronunciation(w.display_word, props.accent)
  } catch {
    inspectWord.value = w
  }
}

async function handleImport() {
  if (!importText.value.trim()) return
  importing.value = true
  try {
    let targetId = selectedBookId.value
    if (importBookName.value.trim()) {
      const created = await api.createBook(importBookName.value.trim(), '手动导入自定义词书')
      targetId = created.book.id
    }
    const res = await api.importWordsToBook(targetId, importText.value)
    showImportModal.value = false
    importBookName.value = ''
    importText.value = ''
    selectedBookId.value = targetId
    emit('refresh')
    await loadWords()
    alert(`成功导入 ${res.added} 个单词并自动补全词典信息！`)
  } catch (err: any) {
    alert(err?.message || '导入失败')
  } finally {
    importing.value = false
  }
}

onMounted(loadWords)
</script>

<template>
  <div class="books-shell">
    <!-- Inspect single word full detail -->
    <div v-if="inspectWord" class="detail-overlay">
      <div class="overlay-top">
        <button class="back-btn" @click="inspectWord = null">‹ 返回词表</button>
      </div>
      <div class="overlay-body">
        <WordDetailView
          :word="inspectWord"
          :accent="accent"
          primary-action-label="关闭详情"
          :show-chop="false"
          @next="inspectWord = null"
          @updated="(u) => (inspectWord = u)"
        />
      </div>
    </div>

    <template v-else>
      <div class="books-layout">
        <!-- Book Selector Bar -->
        <div class="book-strip">
          <div
            v-for="b in books"
            :key="b.id"
            class="book-pill"
            :class="{ selected: selectedBookId === b.id, active: activeBookId === b.id }"
            @click="selectedBookId = b.id"
          >
            <div class="bp-top">
              <span class="bp-name">{{ b.name }}</span>
              <span v-if="activeBookId === b.id" class="bp-badge">当前主修</span>
            </div>
            <div class="bp-meta">{{ b.learned_count }} / {{ b.total }} 词 · 错词 {{ b.wrong_count }}</div>
          </div>
          <button class="new-book-btn" @click="showImportModal = true">+ 导入生词/建词书</button>
        </div>

        <!-- Toolbar -->
        <div class="toolbar">
          <div class="toolbar-left">
            <input
              v-model="searchText"
              class="search-input"
              placeholder="搜索英文单词或中文释义..."
              @input="onSearchInput"
            />
            <button
              v-if="selectedBookId !== activeBookId"
              class="set-active-btn"
              @click="emit('switchBook', selectedBookId)"
            >
              设为当前主修词书
            </button>
          </div>

          <div class="filter-tabs">
            <button
              v-for="f in [
                { id: 'all', label: '全部' },
                { id: 'new', label: '未学' },
                { id: 'learned', label: '已学' },
                { id: 'wrong', label: '错词本' },
                { id: 'starred', label: '收藏' },
                { id: 'chopped', label: '已斩' },
              ]"
              :key="f.id"
              class="filter-pill"
              :class="{ active: statusFilter === f.id }"
              @click="statusFilter = f.id as any"
            >
              {{ f.label }}
            </button>
          </div>
        </div>

        <!-- Word List -->
        <div class="word-list-card">
          <div v-if="loading" class="list-empty">加载中...</div>
          <div v-else-if="!words.length" class="list-empty">该筛选条件下暂无单词</div>
          <div v-else class="word-rows">
            <div
              v-for="w in words"
              :key="w.word"
              class="word-row"
              @click="openWord(w)"
            >
              <div class="wr-main">
                <div class="wr-head">
                  <span class="wr-word">{{ w.display_word }}</span>
                  <span v-if="w.phonetic_us" class="wr-ipa">/{{ w.phonetic_us.replace(/^\/|\/$/g, '') }}/</span>
                  <span v-if="w.in_wrong_book" class="tag-wrong">错词</span>
                  <span v-if="w.status === 'chopped'" class="tag-chop">已斩</span>
                  <span v-else-if="w.status === 'mastered'" class="tag-done">已掌握</span>
                </div>
                <div class="wr-meaning">{{ w.primary_meaning }}</div>
              </div>
              <button
                class="wr-audio"
                title="发音"
                @click.stop="playWordPronunciation(w.display_word, accent)"
              >
                🔊
              </button>
            </div>
          </div>

          <!-- Pagination -->
          <div v-if="total > 40" class="pager">
            <button :disabled="page <= 1" @click="page--; loadWords()">上一页</button>
            <span>第 {{ page }} 页 / 共 {{ Math.ceil(total / 40) }} 页（{{ total }} 词）</span>
            <button :disabled="page * 40 >= total" @click="page++; loadWords()">下一页</button>
          </div>
        </div>
      </div>
    </template>

    <!-- Import Modal -->
    <div v-if="showImportModal" class="modal-mask" @click.self="showImportModal = false">
      <div class="modal-box">
        <h3>导入单词到词书</h3>
        <p class="modal-tip">每行一个英文单词（或用逗号/空格分隔），留空词书名则导入当前选中的词书。</p>
        <input
          v-model="importBookName"
          class="modal-input"
          placeholder="新词书名称（可选，留空则导入当前词书）"
        />
        <textarea
          v-model="importText"
          class="modal-textarea"
          rows="7"
          placeholder="例如：&#10;humiliate&#10;sibling&#10;ambiguous"
        ></textarea>
        <div class="modal-actions">
          <button class="btn-cancel" @click="showImportModal = false">取消</button>
          <button class="btn-ok" :disabled="importing" @click="handleImport">
            {{ importing ? '导入中...' : '确认导入' }}
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.books-shell {
  height: 100%;
  display: flex;
  flex-direction: column;
  background: #f5f7fa;
  overflow: hidden;
}

.books-layout {
  max-width: 960px;
  width: 100%;
  margin: 0 auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  height: 100%;
  box-sizing: border-box;
  gap: 12px;
}

.book-strip {
  display: flex;
  gap: 10px;
  overflow-x: auto;
  padding-bottom: 4px;
  flex-shrink: 0;
}

.book-pill {
  background: #ffffff;
  border: 1.5px solid #e2e8f0;
  border-radius: 12px;
  padding: 10px 14px;
  min-width: 175px;
  cursor: pointer;
  flex-shrink: 0;
}

.book-pill.selected {
  border-color: #2563eb;
  background: #eff6ff;
}

.bp-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 6px;
}

.bp-name {
  font-size: 14px;
  font-weight: 700;
  color: #0f172a;
}

.bp-badge {
  background: #2563eb;
  color: #ffffff;
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 999px;
}

.bp-meta {
  font-size: 12px;
  color: #64748b;
  margin-top: 4px;
}

.new-book-btn {
  background: #ffffff;
  border: 1.5px dashed #94a3b8;
  border-radius: 12px;
  padding: 10px 16px;
  font-size: 13px;
  font-weight: 600;
  color: #2563eb;
  cursor: pointer;
  flex-shrink: 0;
}

.toolbar {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 10px;
  flex-shrink: 0;
}

.toolbar-left {
  display: flex;
  gap: 8px;
  flex: 1;
  min-width: 240px;
}

.search-input {
  flex: 1;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 8px 12px;
  font-size: 14px;
}

.set-active-btn {
  background: #2563eb;
  color: #ffffff;
  border: none;
  border-radius: 10px;
  padding: 8px 14px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.filter-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.filter-pill {
  background: #e2e8f0;
  color: #475569;
  border: none;
  border-radius: 999px;
  padding: 6px 12px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
}

.filter-pill.active {
  background: #1e293b;
  color: #ffffff;
}

.word-list-card {
  flex: 1;
  background: #ffffff;
  border-radius: 14px;
  border: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.word-rows {
  flex: 1;
  overflow-y: auto;
}

.word-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 16px;
  border-bottom: 1px solid #f1f5f9;
  cursor: pointer;
}

.word-row:hover {
  background: #f8fafc;
}

.wr-head {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.wr-word {
  font-size: 16px;
  font-weight: 700;
  color: #0f172a;
}

.wr-ipa {
  font-size: 13px;
  color: #64748b;
}

.tag-wrong {
  background: #fee2e2;
  color: #dc2626;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
}

.tag-chop {
  background: #f1f5f9;
  color: #64748b;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
}

.tag-done {
  background: #dcfce7;
  color: #16a34a;
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
}

.wr-meaning {
  font-size: 13px;
  color: #475569;
  margin-top: 3px;
}

.wr-audio {
  background: #eff6ff;
  border: none;
  border-radius: 8px;
  padding: 6px 10px;
  cursor: pointer;
}

.pager {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 10px 16px;
  border-top: 1px solid #f1f5f9;
  font-size: 13px;
  color: #64748b;
}

.pager button {
  background: #f1f5f9;
  border: none;
  border-radius: 8px;
  padding: 6px 12px;
  cursor: pointer;
}

.pager button:disabled {
  opacity: 0.4;
  cursor: default;
}

.list-empty {
  padding: 48px;
  text-align: center;
  color: #94a3b8;
}

.detail-overlay {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.overlay-top {
  background: #ffffff;
  border-bottom: 1px solid #e2e8f0;
  padding: 10px 16px;
}

.overlay-body {
  flex: 1;
  overflow: hidden;
}

.back-btn {
  background: transparent;
  border: none;
  font-size: 15px;
  font-weight: 600;
  color: #2563eb;
  cursor: pointer;
}

.modal-mask {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 50;
}

.modal-box {
  background: #ffffff;
  border-radius: 14px;
  padding: 20px;
  width: 100%;
  max-width: 440px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.modal-box h3 {
  margin: 0;
}

.modal-tip {
  margin: 0;
  font-size: 13px;
  color: #64748b;
}

.modal-input,
.modal-textarea {
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 14px;
  width: 100%;
  box-sizing: border-box;
}

.modal-actions {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  margin-top: 4px;
}

.btn-cancel {
  background: #f1f5f9;
  border: none;
  border-radius: 8px;
  padding: 8px 16px;
  cursor: pointer;
}

.btn-ok {
  background: #2563eb;
  color: #ffffff;
  border: none;
  border-radius: 8px;
  padding: 8px 16px;
  font-weight: 600;
  cursor: pointer;
}
</style>
