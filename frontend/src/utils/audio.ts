let currentAudio: HTMLAudioElement | null = null

export function stopAudio(): void {
  if (currentAudio) {
    currentAudio.pause()
    currentAudio.currentTime = 0
    currentAudio = null
  }
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    window.speechSynthesis.cancel()
  }
}

export function speakViaTTS(text: string, accent: 'us' | 'uk' = 'us'): void {
  if (typeof window === 'undefined' || !('speechSynthesis' in window) || !text.trim()) {
    return
  }
  try {
    window.speechSynthesis.cancel()
    const utter = new SpeechSynthesisUtterance(text)
    utter.lang = accent === 'uk' ? 'en-GB' : 'en-US'
    utter.rate = 0.94
    window.speechSynthesis.speak(utter)
  } catch {
    // Ignore TTS failures on unsupported environments
  }
}

export function playWordPronunciation(word: string, accent: 'us' | 'uk' = 'us', baseUrl = ''): void {
  const clean = word.trim()
  if (!clean) return
  stopAudio()

  // Single word / short phrase -> try cached Youdao MP3 endpoint first, fallback to offline TTS
  const url = `${baseUrl}/api/audio/${accent}/${encodeURIComponent(clean)}`
  try {
    const audio = new Audio(url)
    currentAudio = audio
    audio.onerror = () => {
      if (currentAudio === audio) {
        currentAudio = null
      }
      speakViaTTS(clean, accent)
    }
    const p = audio.play()
    if (p && typeof p.catch === 'function') {
      p.catch(() => {
        speakViaTTS(clean, accent)
      })
    }
  } catch {
    speakViaTTS(clean, accent)
  }
}

export function playSentenceAudio(sentence: string, accent: 'us' | 'uk' = 'us', baseUrl = ''): void {
  const clean = sentence.trim()
  if (!clean) return
  stopAudio()
  const url = `${baseUrl}/api/audio/${accent}/${encodeURIComponent(clean)}`
  try {
    const audio = new Audio(url)
    currentAudio = audio
    audio.onerror = () => {
      if (currentAudio === audio) {
        currentAudio = null
      }
      speakViaTTS(clean, accent)
    }
    const p = audio.play()
    if (p && typeof p.catch === 'function') {
      p.catch(() => speakViaTTS(clean, accent))
    }
  } catch {
    speakViaTTS(clean, accent)
  }
}
