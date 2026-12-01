<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { DashboardData } from './types'
import { api } from './services/api'
import StudyArena from './components/StudyArena.vue'
import BooksView from './components/BooksView.vue'

type MainTab = 'home' | 'books' | 'settings'
const tab = ref<MainTab>('home')
const dashboard = ref<DashboardData | null>(null)
const loading = ref(true)
const activeStudy = ref<{
  mode: 'new' | 'review'
  scope: 'normal' | 'wrong' | 'all_learned'
} | null>(null)

async function refreshDashboard(bookId?: string) {
  loading.value = true
  try {
    dashboard.value = await api.getDashboard(bookId)
  } finally {
    loading.value = false
  }
}

const activeBook = computed(() => dashboard.value?.active_book || null)
const accent = computed(() => dashboard.value?.settings.accent || 'us')

async function switchBook(bookId: string) {
  await api.updateSettings({ active_book_id: bookId })
  await refreshDashboard(bookId)
}

async function updateSetting(patch: Record<string, any>) {
  await api.updateSettings(patch)
  await refreshDashboard()
}

function exitStudy() {
  activeStudy.value = null
  refreshDashboard()
}

onMounted(() => refreshDashboard())
</script>

<template>
  <div class="app-root">
    <!-- Active Study Mode Fullscreen -->
    <StudyArena
      v-if="activeStudy && activeBook"
      :book-id="activeBook.id"
      :book-name="activeBook.name"
      :mode="activeStudy.mode"
      :scope="activeStudy.scope"
      :accent="accent"
      @exit="exitStudy"
    />

    <!-- Main Shell -->
    <div v-else class="main-shell">
      <header class="app-header">
        <div class="brand">
          <span class="brand-dot"></span>
          <span>专升本背词 &amp; 试卷提词</span>
        </div>
        <nav class="nav-tabs">
          <button :class="{ active: tab === 'home' }" @click="tab = 'home'">今日学习</button>
          <button :class="{ active: tab === 'books' }" @click="tab = 'books'">词书与词表</button>
          <button :class="{ active: tab === 'settings' }" @click="tab = 'settings'">设置</button>
        </nav>
      </header>

      <main class="main-content">
        <!-- Tab 1: Home Dashboard -->
        <div v-if="tab === 'home'" class="home-wrap">
          <div v-if="loading && !dashboard" class="loading-tip">正在载入词书与学习进度...</div>

          <template v-else-if="dashboard && activeBook">
            <!-- Active Book Card -->
            <section class="hero-card">
              <div class="hc-top">
                <div>
                  <div class="hc-label">正在学习词书</div>
                  <h2 class="hc-title">{{ activeBook.name }}</h2>
                  <p class="hc-desc">{{ activeBook.description }}</p>
                </div>
                <button class="switch-btn" @click="tab = 'books'">切换词书</button>
              </div>

              <div class="progress-track">
                <div
                  class="progress-fill"
                  :style="{
                    width: activeBook.total
                      ? `${Math.min(100, Math.round(((activeBook.learned_count + activeBook.chopped_count) / activeBook.total) * 100))}%`
                      : '0%',
                  }"
                ></div>
              </div>
              <div class="progress-stats">
                <span>已学 {{ activeBook.learned_count }} / {{ activeBook.total }} 词</span>
                <span>已斩 {{ activeBook.chopped_count }} · 错词本 {{ activeBook.wrong_count }}</span>
              </div>
            </section>

            <!-- Today Counters -->
            <section class="today-grid">
              <div class="stat-box">
                <div class="sb-num">{{ dashboard.today.need_new_today }}</div>
                <div class="sb-label">今日待学新词</div>
                <div class="sb-sub">已完成 {{ dashboard.today.new_done }} / 目标 {{ dashboard.settings.daily_new_goal }}</div>
              </div>
              <div class="stat-box">
                <div class="sb-num accent">{{ activeBook.due_count }}</div>
                <div class="sb-label">当前需复习</div>
                <div class="sb-sub">含四选一 + 拼写通关</div>
              </div>
              <div class="stat-box">
                <div class="sb-num warn">{{ activeBook.wrong_count }}</div>
                <div class="sb-label">错词待巩固</div>
                <div class="sb-sub">今日拼写 {{ dashboard.today.spell_done }} 词</div>
              </div>
            </section>

            <!-- Dual Study Launch Buttons -->
            <section class="launch-row">
              <button
                class="launch-btn primary"
                :disabled="activeBook.new_count === 0"
                @click="activeStudy = { mode: 'new', scope: 'normal' }"
              >
                <div class="lb-title">开始背新词</div>
                <div class="lb-sub">10 词一组 · 英文例句四选一（错 3 次看全解）</div>
              </button>

              <button
                class="launch-btn secondary"
                @click="
                  activeStudy = {
                    mode: 'review',
                    scope: activeBook.due_count > 0 ? 'normal' : 'all_learned',
                  }
                "
              >
                <div class="lb-title">
                  {{ activeBook.due_count > 0 ? `开始复习 (${activeBook.due_count})` : '自由复习已学词' }}
                </div>
                <div class="lb-sub">10 词一组 · 裸词四选一通关后进入拼写测试</div>
              </button>
            </section>

            <!-- Quick Wrong Book Practice -->
            <section class="quick-links">
              <button
                v-if="activeBook.wrong_count > 0"
                class="quick-chip"
                @click="activeStudy = { mode: 'review', scope: 'wrong' }"
              >
                🎯 专练错词本 ({{ activeBook.wrong_count }} 词)
              </button>
              <button class="quick-chip" @click="tab = 'books'">
                📚 浏览词表 / 手动导词
              </button>
            </section>
          </template>
        </div>

        <!-- Tab 2: Books & Word Table -->
        <BooksView
          v-else-if="tab === 'books' && dashboard"
          :books="dashboard.books"
          :active-book-id="dashboard.settings.active_book_id"
          :accent="accent"
          @switch-book="switchBook"
          @refresh="refreshDashboard()"
        />

        <!-- Tab 3: Settings -->
        <div v-else-if="tab === 'settings' && dashboard" class="settings-wrap">
          <div class="setting-card">
            <h3>学习偏好设置</h3>

            <div class="setting-row">
              <div>
                <div class="sr-title">发音口音偏好</div>
                <div class="sr-sub">支持美音 / 英音真人缓存与离线语音兜底</div>
              </div>
              <div class="seg-group">
                <button
                  :class="{ active: accent === 'us' }"
                  @click="updateSetting({ accent: 'us' })"
                >
                  美音 US
                </button>
                <button
                  :class="{ active: accent === 'uk' }"
                  @click="updateSetting({ accent: 'uk' })"
                >
                  英音 UK
                </button>
              </div>
            </div>

            <div class="setting-row">
              <div>
                <div class="sr-title">每日新词目标</div>
                <div class="sr-sub">建议每次按 10 词一组完成，当前每组固定 10 词</div>
              </div>
              <div class="seg-group">
                <button
                  v-for="g in [10, 20, 30, 50]"
                  :key="g"
                  :class="{ active: dashboard.settings.daily_new_goal === g }"
                  @click="updateSetting({ daily_new_goal: g })"
                >
                  {{ g }} 词
                </button>
              </div>
            </div>
          </div>

          <div class="setting-card">
            <h3>下一步功能预告</h3>
            <p class="sr-sub">
              第 2 阶段将把“彩笔试卷拍照提词（带原题例句）”与“手机局域网扫码双向同步”直接接入此界面，第 3 阶段打包为安卓独立安装包（.apk）。
            </p>
          </div>
        </div>
      </main>
    </div>
  </div>
</template>

<style scoped>
.app-root {
  height: 100vh;
  width: 100vw;
  overflow: hidden;
  background: #f5f7fa;
}

.main-shell {
  display: flex;
  flex-direction: column;
  height: 100%;
}

.app-header {
  background: #ffffff;
  border-bottom: 1px solid #e2e8f0;
  padding: 12px 20px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px;
}

.brand {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 17px;
  font-weight: 700;
  color: #0f172a;
}

.brand-dot {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  background: #2563eb;
}

.nav-tabs {
  display: flex;
  gap: 6px;
  background: #f1f5f9;
  padding: 4px;
  border-radius: 10px;
}

.nav-tabs button {
  background: transparent;
  border: none;
  border-radius: 8px;
  padding: 6px 14px;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
}

.nav-tabs button.active {
  background: #ffffff;
  color: #0f172a;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.06);
}

.main-content {
  flex: 1;
  overflow-y: auto;
}

.home-wrap,
.settings-wrap {
  max-width: 820px;
  margin: 0 auto;
  padding: 20px 16px 32px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.loading-tip {
  text-align: center;
  padding: 48px;
  color: #64748b;
}

.hero-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 16px;
  padding: 20px;
}

.hc-top {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}

.hc-label {
  font-size: 12px;
  color: #2563eb;
  font-weight: 600;
  margin-bottom: 4px;
}

.hc-title {
  margin: 0;
  font-size: 22px;
  color: #0f172a;
}

.hc-desc {
  margin: 6px 0 0;
  font-size: 13px;
  color: #64748b;
}

.switch-btn {
  background: #eff6ff;
  color: #2563eb;
  border: none;
  border-radius: 8px;
  padding: 7px 14px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  white-space: nowrap;
}

.progress-track {
  height: 8px;
  background: #eef2f6;
  border-radius: 999px;
  margin-top: 16px;
  overflow: hidden;
}

.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, #3b82f6, #2563eb);
  border-radius: 999px;
  transition: width 0.3s;
}

.progress-stats {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: #64748b;
  margin-top: 8px;
}

.today-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
}

.stat-box {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  padding: 16px;
}

.sb-num {
  font-size: 28px;
  font-weight: 700;
  color: #0f172a;
}

.sb-num.accent {
  color: #2563eb;
}

.sb-num.warn {
  color: #e86a33;
}

.sb-label {
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  margin-top: 2px;
}

.sb-sub {
  font-size: 12px;
  color: #94a3b8;
  margin-top: 4px;
}

.launch-row {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}

@media (max-width: 640px) {
  .today-grid,
  .launch-row {
    grid-template-columns: 1fr;
  }
}

.launch-btn {
  border: none;
  border-radius: 16px;
  padding: 20px;
  text-align: left;
  cursor: pointer;
  transition: transform 0.08s;
}

.launch-btn:active {
  transform: scale(0.99);
}

.launch-btn.primary {
  background: linear-gradient(135deg, #2563eb, #4f46e5);
  color: #ffffff;
}

.launch-btn.secondary {
  background: #ffffff;
  color: #0f172a;
  border: 1.5px solid #cbd5e1;
}

.launch-btn:disabled {
  opacity: 0.5;
  cursor: default;
}

.lb-title {
  font-size: 19px;
  font-weight: 700;
}

.lb-sub {
  font-size: 13px;
  opacity: 0.82;
  margin-top: 6px;
}

.quick-links {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
}

.quick-chip {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 999px;
  padding: 8px 16px;
  font-size: 13px;
  font-weight: 600;
  color: #334155;
  cursor: pointer;
}

.setting-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 14px;
  padding: 18px 20px;
}

.setting-card h3 {
  margin: 0 0 14px;
}

.setting-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 12px 0;
  border-top: 1px solid #f1f5f9;
  gap: 12px;
  flex-wrap: wrap;
}

.sr-title {
  font-size: 15px;
  font-weight: 600;
  color: #0f172a;
}

.sr-sub {
  font-size: 13px;
  color: #64748b;
  margin-top: 2px;
}

.seg-group {
  display: flex;
  gap: 6px;
  background: #f1f5f9;
  padding: 4px;
  border-radius: 10px;
}

.seg-group button {
  background: transparent;
  border: none;
  border-radius: 7px;
  padding: 6px 12px;
  font-size: 13px;
  font-weight: 600;
  color: #475569;
  cursor: pointer;
}

.seg-group button.active {
  background: #ffffff;
  color: #2563eb;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}
</style>
