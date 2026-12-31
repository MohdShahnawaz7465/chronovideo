// =========================================================================
// CHRONOVIDEO FRONTEND — STATE, NAVIGATION, RAG, NOTES, QUIZ & FLASHCARDS
// =========================================================================
let ytPlayer = null;
let isYtApiReady = false;
let isVideoLoaded = false;
let currentVideoId = "";
let activeSegments = [];
let activeChapters = [];
let activeMetadata = {};
let activeSuggestions = [];
let selectedSuggestionIndex = -1;
let currentFilteredSuggestions = [];
let timeUpdateInterval = null;
let currentResourceType = 'youtube'; // 'youtube', 'media', 'pdf'
let activeFileUrl = '';
let autoScrollEnabled = true;

// Notes, Quiz & Flashcards caches (always cleared per lecture via resetLectureState)
let cachedNotesByLang = {}; // key: `${style}_${lang}`
let currentNotesLanguage = 'en';
let currentNotesStyle = 'detailed';
let currentNotesView = 'paper';
let cachedQuizData = null;
let quizAnswers = {};
let cachedFlashcardsData = null;
let currentCardIndex = 0;
let currentCardFlipped = false;

// Request sequencing & abort controllers to prevent stale overwrites or dropped clicks
let indexRequestSeq = 0;
let indexAbortController = null;
let notesRequestSeq = 0;
let notesAbortController = null;
let quizAbortController = null;
let flashcardsAbortController = null;

const MAX_UPLOAD_MB = 50;
const MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024;
const TIMESTAMP_ONLY_RE = /^\s*\[?\d{1,2}:\d{2}(?::\d{2})?(?:\s*[-–—]\s*\d{1,2}:\d{2}(?::\d{2})?)?\]?\s*$/;
const BULLET_PREFIX_RE = /^(?:[•·●▪▸\-*]+|\u21b3|->|→)\s*/;

const DEFAULT_LANGUAGES = [
  { code: 'en', name: 'English', native: 'English', flag: '🇬🇧', default: true },
  { code: 'hinglish', name: 'Hinglish', native: 'Hinglish', flag: '🇮🇳' },
  { code: 'hi', name: 'Hindi', native: 'हिन्दी', flag: '🇮🇳' },
  { code: 'es', name: 'Spanish', native: 'Español', flag: '🇪🇸' },
  { code: 'fr', name: 'French', native: 'Français', flag: '🇫🇷' },
  { code: 'de', name: 'German', native: 'Deutsch', flag: '🇩🇪' },
  { code: 'ja', name: 'Japanese', native: '日本語', flag: '🇯🇵' },
  { code: 'bn', name: 'Bengali', native: 'বাংলা', flag: '🇮🇳' },
  { code: 'ta', name: 'Tamil', native: 'தமிழ்', flag: '🇮🇳' },
  { code: 'te', name: 'Telugu', native: 'తెలుగు', flag: '🇮🇳' },
];

// =========================================================================
// UTILITIES — ESCAPING, SAFE URLS, NETWORK RETRIES & STATUS PILL
// =========================================================================
function escapeHtml(text) {
  if (text === null || text === undefined) return "";
  const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
  return String(text).replace(/[&<>"']/g, m => map[m]);
}

function escapeRegex(str) {
  return String(str).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

function isSafeUrl(url) {
  if (!url) return false;
  const trimmed = String(url).trim();
  return trimmed.startsWith('/') || trimmed.startsWith('https://') || trimmed.startsWith('http://');
}

function parseTimestampToSeconds(ts) {
  const parts = String(ts || '').trim().split(':').map(n => parseInt(n, 10));
  if (parts.some(n => Number.isNaN(n) || n < 0)) return 0;
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return parts[0] || 0;
}

function stripBulletPrefix(text) {
  const raw = String(text || '').trim();
  const isSub = raw.startsWith('↳') || raw.startsWith('->') || raw.startsWith('→');
  let clean = raw.replace(BULLET_PREFIX_RE, '').trim();
  clean = clean.replace(BULLET_PREFIX_RE, '').trim();
  return { clean, isSub };
}

function isMeaningfulBox(box) {
  const s = String(box || '').trim();
  return s.length >= 4 && !TIMESTAMP_ONLY_RE.test(s);
}

function formatSeconds(totalSec) {
  const secVal = Math.max(0, Math.floor(Number(totalSec) || 0));
  const hrs = Math.floor(secVal / 3600);
  const mins = Math.floor((secVal % 3600) / 60);
  const secs = Math.floor(secVal % 60);
  if (hrs > 0) {
    return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  }
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
}

function setStatusPill(text, state = 'ready') {
  const stat = document.getElementById('index-stat');
  const pill = document.getElementById('status-pill');
  const dot = document.getElementById('status-dot');
  if (stat) stat.innerText = text;
  if (pill) {
    pill.classList.remove('is-busy', 'is-error');
    if (state === 'busy') pill.classList.add('is-busy');
    if (state === 'error') pill.classList.add('is-error');
  }
  if (dot) {
    dot.style.background =
      state === 'error' ? '#ef4444' :
      state === 'busy' ? '#f59e0b' : 'var(--green)';
  }
}

function setIndexingButtonsDisabled(disabled, label = 'Open') {
  const navBtn = document.getElementById('btn-index');
  const heroBtn = document.getElementById('btn-hero-submit');
  if (navBtn) {
    navBtn.disabled = disabled;
    navBtn.innerText = disabled ? 'Loading...' : label;
  }
  if (heroBtn) {
    heroBtn.disabled = disabled;
    const span = heroBtn.querySelector('span');
    if (span) span.innerText = disabled ? 'Loading...' : label;
  }
}

function showToast(msg) {
  const container = document.getElementById('toast-container');
  if (!container) return;
  const toast = document.createElement('div');
  toast.className = 'toast-item';
  toast.innerText = String(msg || '');
  container.appendChild(toast);
  setTimeout(() => {
    toast.style.opacity = '0';
    setTimeout(() => toast.remove(), 220);
  }, 2600);
}

async function fetchWithRetry(url, options = {}, config = {}) {
  const { retries = 1, timeoutMs = 28000, onRetry = null } = config;
  const externalSignal = options.signal;

  for (let attempt = 0; attempt <= retries; attempt++) {
    const controller = new AbortController();
    let timedOut = false;
    const timer = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);

    const abortHandler = () => controller.abort();
    if (externalSignal) {
      if (externalSignal.aborted) {
        clearTimeout(timer);
        const abortErr = new Error('Request cancelled');
        abortErr.name = 'AbortError';
        throw abortErr;
      }
      externalSignal.addEventListener('abort', abortHandler, { once: true });
    }

    try {
      const resp = await fetch(url, { ...options, signal: controller.signal });
      clearTimeout(timer);
      if (externalSignal) externalSignal.removeEventListener('abort', abortHandler);

      if ((resp.status === 502 || resp.status === 503 || resp.status === 504) && attempt < retries) {
        if (onRetry) onRetry(attempt + 1);
        await new Promise(r => setTimeout(r, 1200 * (attempt + 1)));
        continue;
      }
      return resp;
    } catch (err) {
      clearTimeout(timer);
      if (externalSignal) externalSignal.removeEventListener('abort', abortHandler);
      if (externalSignal && externalSignal.aborted) {
        throw err;
      }
      if (attempt < retries && (timedOut || err.name === 'TypeError')) {
        if (onRetry) onRetry(attempt + 1);
        await new Promise(r => setTimeout(r, 1200 * (attempt + 1)));
        continue;
      }
      if (timedOut) {
        throw new Error('Server took too long to respond. It may be waking up — please try again.');
      }
      throw new Error('Could not reach server (connection reset or offline). Please retry.');
    }
  }
}

async function parseErrorDetail(resp, fallbackMsg) {
  try {
    const data = await resp.json();
    if (data && data.detail) return String(data.detail);
  } catch (_e) { /* non-JSON body */ }
  return `${fallbackMsg} (HTTP ${resp.status})`;
}

// =========================================================================
// SAFE MARKDOWN + LATEX PROTECTION + CLICKABLE INLINE TIMESTAMPS
// =========================================================================
function renderMathSafely(el) {
  if (el && typeof window.renderMathInElement === 'function') {
    try {
      window.renderMathInElement(el, {
        delimiters: [
          { left: '$$', right: '$$', display: true },
          { left: '$', right: '$', display: false }
        ],
        throwOnError: false
      });
    } catch (_e) { /* keep plain text if math fails */ }
  }
}

function formatInlineTextSafe(rawText, options = {}) {
  const { highlightMark = false, linkTimestamps = false } = options;
  if (!rawText) return "";

  const placeholders = [];
  const stash = (html) => {
    const key = `\u0000PH_${placeholders.length}\u0000`;
    placeholders.push(html);
    return key;
  };

  let s = String(rawText);

  // 1. Protect inline code ticks first
  s = s.replace(/`([^`\n]+)`/g, (_m, code) =>
    stash(`<code class="md-inline-code">${escapeHtml(code)}</code>`)
  );

  // 2. Protect LaTeX display/inline math from markdown italic parsing
  s = s.replace(/\$\$([\s\S]+?)\$\$/g, (m) => stash(escapeHtml(m)));
  s = s.replace(/(^|[^\\])\$(?!\s)([^\n$]+?)(?<!\s)\$/g, (_m, lead, expr) => {
    // Avoid mistaking plain currency like "$10 and $20"
    if (/^\d+(?:[.,]\d+)?$/.test(expr.trim())) return _m;
    return `${lead}${stash(escapeHtml('$' + expr + '$'))}`;
  });

  // 3. Escape all remaining HTML (strict XSS protection)
  s = escapeHtml(s);

  // 4. Inline formatting
  if (highlightMark) {
    s = s.replace(/\*\*(.+?)\*\*/g, '<mark>$1</mark>');
  } else {
    s = s.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  }
  s = s.replace(/(?<!\*)\*([^*\n]+?)\*(?!\*)/g, '<em>$1</em>');

  // 5. Optional clickable inline [MM:SS] / [HH:MM:SS] timestamp chips
  if (linkTimestamps) {
    s = s.replace(/\[(\d{1,2}:\d{2}(?::\d{2})?)\]/g, (_m, ts) => {
      const sec = parseTimestampToSeconds(ts);
      const safeTs = escapeHtml(ts);
      return `<button type="button" class="inline-ts-btn" data-seek="${sec}" title="Jump to ${safeTs}">▶ ${safeTs}</button>`;
    });
  }

  // 6. Restore stashed code/math placeholders
  s = s.replace(/\u0000PH_(\d+)\u0000/g, (_m, idx) => placeholders[Number(idx)] || '');
  return s;
}

function formatHandwrittenText(str) {
  return formatInlineTextSafe(str, { highlightMark: true, linkTimestamps: false });
}

function renderMarkdownSafe(text, options = {}) {
  const { linkTimestamps = false } = options;
  if (!text) return "";

  const codeBlocks = [];
  let src = String(text).replace(/\r\n/g, '\n');

  // Extract fenced code blocks before line parsing
  src = src.replace(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g, (_m, lang, code) => {
    const idx = codeBlocks.length;
    const langTag = lang ? `<span class="md-code-lang">${escapeHtml(lang)}</span>` : '';
    codeBlocks.push(
      `<div class="md-code-block">${langTag}<pre><code>${escapeHtml(code.trimEnd())}</code></pre></div>`
    );
    return `\n\u0000CODE_${idx}\u0000\n`;
  });

  const lines = src.split('\n');
  const out = [];
  let listType = null; // 'ul' | 'ol' | null

  const closeList = () => {
    if (listType) {
      out.push(`</${listType}>`);
      listType = null;
    }
  };

  for (const rawLine of lines) {
    const line = rawLine.trimEnd();
    const trimmed = line.trim();

    if (!trimmed) {
      closeList();
      continue;
    }

    const codeMatch = trimmed.match(/^\u0000CODE_(\d+)\u0000$/);
    if (codeMatch) {
      closeList();
      out.push(codeBlocks[Number(codeMatch[1])] || '');
      continue;
    }

    if (/^(?:---+|\*\*\*+)$/.test(trimmed)) {
      closeList();
      out.push('<hr class="md-hr">');
      continue;
    }

    const hMatch = trimmed.match(/^(#{1,4})\s+(.+)$/);
    if (hMatch) {
      closeList();
      const level = Math.min(3, hMatch[1].length);
      out.push(`<h${level} class="md-h${level}">${formatInlineTextSafe(hMatch[2], { linkTimestamps })}</h${level}>`);
      continue;
    }

    const bqMatch = trimmed.match(/^>\s?(.*)$/);
    if (bqMatch) {
      closeList();
      out.push(`<blockquote class="md-quote">${formatInlineTextSafe(bqMatch[1], { linkTimestamps })}</blockquote>`);
      continue;
    }

    const ulMatch = line.match(/^(\s*)[-*•·]\s+(.+)$/);
    if (ulMatch) {
      if (listType !== 'ul') {
        closeList();
        out.push('<ul class="md-list">');
        listType = 'ul';
      }
      const cls = ulMatch[1].length >= 2 ? ' class="md-sub-li"' : '';
      out.push(`<li${cls}>${formatInlineTextSafe(ulMatch[2], { linkTimestamps })}</li>`);
      continue;
    }

    const olMatch = line.match(/^\s*\d+[.)]\s+(.+)$/);
    if (olMatch) {
      if (listType !== 'ol') {
        closeList();
        out.push('<ol class="md-list md-ol">');
        listType = 'ol';
      }
      out.push(`<li>${formatInlineTextSafe(olMatch[1], { linkTimestamps })}</li>`);
      continue;
    }

    closeList();
    out.push(`<p class="md-p">${formatInlineTextSafe(trimmed, { linkTimestamps })}</p>`);
  }

  closeList();
  return out.join('\n');
}

// =========================================================================
// CENTRALIZED LECTURE STATE RESET
// =========================================================================
function setBanner(id, message, type = 'warning') {
  const el = document.getElementById(id);
  if (!el) return;
  if (!message) {
    el.style.display = 'none';
    el.innerHTML = '';
    return;
  }
  el.className = id === 'lecture-warning-banner'
    ? `warning-banner is-${type}`
    : `notes-status-bar is-${type}`;
  el.innerText = message;
  el.style.display = 'flex';
}

function resetLanguageUiToDefault() {
  currentNotesLanguage = 'en';
  const textEl = document.getElementById('current-lang-text');
  if (textEl) textEl.innerText = 'English';
  document.querySelectorAll('.lang-opt-item').forEach(el => {
    el.classList.toggle('active', el.dataset.lang === 'en');
  });
}

function resetLectureState() {
  // Abort stale in-flight requests
  if (notesAbortController) { try { notesAbortController.abort(); } catch (_e) {} notesAbortController = null; }
  if (quizAbortController) { try { quizAbortController.abort(); } catch (_e) {} quizAbortController = null; }
  if (flashcardsAbortController) { try { flashcardsAbortController.abort(); } catch (_e) {} flashcardsAbortController = null; }
  notesRequestSeq++;

  // Clear caches
  cachedNotesByLang = {};
  cachedQuizData = null;
  quizAnswers = {};
  cachedFlashcardsData = null;
  currentCardIndex = 0;
  currentCardFlipped = false;
  activeSegments = [];
  activeChapters = [];
  activeSuggestions = [];
  activeMetadata = {};
  resetLanguageUiToDefault();

  // Clear banners
  setBanner('lecture-warning-banner', '');
  setBanner('notes-status-banner', '');
  setBanner('quiz-status-banner', '');
  setBanner('flashcards-status-banner', '');

  // Clear transcript filter & bridge
  const tFilter = document.getElementById('transcript-filter');
  if (tFilter) tFilter.value = '';
  const bridge = document.getElementById('transcript-search-bridge');
  if (bridge) bridge.remove();

  // Clear previous Q&A chat bubbles and restore empty state
  const chatStream = document.getElementById('chat-stream');
  if (chatStream) {
    chatStream.innerHTML = `
      <div class="chat-empty-state" id="chat-empty-state">
        <span style="font-weight:600; color:var(--text-1); font-size:13.5px;">Ask a question or explore topics</span>
        <span style="font-size:12px; color:var(--text-3); max-width:340px;">Select a question below or search above to jump directly to that part of the video.</span>
        <div class="example-queries" id="example-queries-box"></div>
      </div>
    `;
  }
  const qInput = document.getElementById('query-input');
  if (qInput) qInput.value = '';

  // Clear Notes containers
  const paperCont = document.getElementById('notes-paper-container');
  const techCont = document.getElementById('notes-tech-container');
  if (paperCont) {
    paperCont.innerHTML = `
      <div class="empty-inline-state">
        <div style="margin-bottom: 6px; font-weight: 500; color: var(--text-2);">Ready to generate lecture notes</div>
        <div style="font-size: 12px;">Choose a style above to generate handwritten or markdown notes.</div>
      </div>
    `;
  }
  if (techCont) techCont.innerHTML = '';

  // Clear Quiz & Flashcards containers
  const quizScore = document.getElementById('quiz-score-pill');
  if (quizScore) quizScore.style.display = 'none';
  const quizCont = document.getElementById('quiz-container');
  if (quizCont) {
    quizCont.innerHTML = `
      <div class="empty-inline-state">
        <div style="margin-bottom: 6px; font-weight: 500; color: var(--text-2);">Test your understanding</div>
        <div style="font-size: 12px;">Generating questions when you switch to this tab.</div>
      </div>
    `;
  }
  const fcPill = document.getElementById('flashcards-count-pill');
  if (fcPill) fcPill.style.display = 'none';
  const fcCont = document.getElementById('flashcards-container');
  if (fcCont) {
    fcCont.innerHTML = `
      <div class="empty-inline-state">
        <div style="margin-bottom: 6px; font-weight: 500; color: var(--text-2);">Active recall flashcards</div>
        <div style="font-size: 12px;">Cards will be generated when you switch to this tab.</div>
      </div>
    `;
  }

  // Reset time badge
  const timeStat = document.getElementById('display-time-stat');
  if (timeStat) {
    timeStat.style.display = 'none';
    timeStat.innerText = '00:00';
  }
}

function getActiveCachedNotes(style = currentNotesStyle, lang = currentNotesLanguage) {
  return cachedNotesByLang[`${style}_${lang || 'en'}`] || null;
}

// =========================================================================
// 1. LANDING MODE & VIEW NAVIGATION
// =========================================================================
function switchLandingMode(mode) {
  const tabUrl = document.getElementById('landing-tab-url');
  const tabFile = document.getElementById('landing-tab-file');
  const boxUrl = document.getElementById('landing-url-box');
  const boxFile = document.getElementById('landing-file-box');
  const strip = document.getElementById('landing-samples-strip');

  const isUrl = mode === 'url';
  if (tabUrl) { tabUrl.classList.toggle('active', isUrl); tabUrl.setAttribute('aria-selected', String(isUrl)); }
  if (tabFile) { tabFile.classList.toggle('active', !isUrl); tabFile.setAttribute('aria-selected', String(!isUrl)); }
  if (boxUrl) boxUrl.style.display = isUrl ? 'flex' : 'none';
  if (boxFile) boxFile.style.display = isUrl ? 'none' : 'flex';
  if (strip) strip.style.display = isUrl ? 'flex' : 'none';
}

function showLandingView() {
  document.body.classList.remove('in-workspace');
  const landing = document.getElementById('view-landing');
  const workspace = document.getElementById('view-workspace');
  const topUrl = document.getElementById('top-url-bar');
  const backBtn = document.getElementById('btn-back-home');
  const exportTop = document.getElementById('btn-export-top');

  if (landing) landing.style.display = 'flex';
  if (workspace) workspace.style.display = 'none';
  if (topUrl) topUrl.style.display = 'none';
  if (backBtn) backBtn.style.display = 'none';
  if (exportTop) exportTop.style.display = 'none';

  const banner = document.getElementById('active-session-banner');
  const bannerText = document.getElementById('active-banner-text');
  if (banner && bannerText && isVideoLoaded) {
    banner.style.display = 'inline-flex';
    const title = activeMetadata.title || `Video (${currentVideoId})`;
    bannerText.innerText = `Continue watching: ${title.length > 52 ? title.slice(0, 52) + '...' : title}`;
  }
}

function showWorkspaceView() {
  document.body.classList.add('in-workspace');
  const landing = document.getElementById('view-landing');
  const workspace = document.getElementById('view-workspace');
  const topUrl = document.getElementById('top-url-bar');
  const backBtn = document.getElementById('btn-back-home');
  const exportTop = document.getElementById('btn-export-top');

  if (landing) landing.style.display = 'none';
  if (workspace) workspace.style.display = 'grid';
  if (topUrl) topUrl.style.display = 'flex';
  if (backBtn) backBtn.style.display = 'inline-flex';
  if (exportTop) exportTop.style.display = 'inline-flex';
}

function extractClientYoutubeId(urlOrId) {
  if (!urlOrId) return null;
  const clean = urlOrId.trim();
  if (/^[A-Za-z0-9_-]{11}$/.test(clean)) return clean;
  const match = clean.match(/(?:v=|\/v\/|embed\/|youtu\.be\/|\/embed\/|\/watch\?v=|&v=)([a-zA-Z0-9_-]{11})/);
  if (match) return match[1];
  const shorts = clean.match(/youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})/);
  if (shorts) return shorts[1];
  const live = clean.match(/youtube\.com\/live\/([a-zA-Z0-9_-]{11})/);
  if (live) return live[1];
  return null;
}

// =========================================================================
// 2. VIDEO / PDF / MEDIA PLAYERS
// =========================================================================
function loadVideoImmediately(vidId) {
  if (!vidId) return;
  resetLectureState();
  currentVideoId = vidId;
  currentResourceType = 'youtube';
  activeFileUrl = '';

  const extLabel = document.getElementById('external-link-label');
  if (extLabel) extLabel.innerText = 'YouTube ↗';

  const playerInner = document.getElementById('player-box-inner');
  if (!playerInner) return;

  playerInner.innerHTML = '';
  const iframe = document.createElement('iframe');
  iframe.id = 'yt-embed-player';
  iframe.src = `https://www.youtube.com/embed/${encodeURIComponent(vidId)}?enablejsapi=1&autoplay=1&rel=0&modestbranding=1`;
  iframe.frameBorder = '0';
  iframe.allow = 'accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share';
  iframe.allowFullscreen = true;
  iframe.style.cssText = 'position:absolute; top:0; left:0; width:100%; height:100%; border:0;';
  playerInner.appendChild(iframe);

  bindYTPlayerWrapper('yt-embed-player');
  startTimeTracking();
}

function renderResourcePlayer(type, fileUrl, meta) {
  const playerInner = document.getElementById('player-box-inner');
  if (!playerInner) return;
  const extLabel = document.getElementById('external-link-label');
  if (extLabel) extLabel.innerText = type === 'pdf' ? 'Open PDF ↗' : 'Open File ↗';

  if (!isSafeUrl(fileUrl)) {
    playerInner.innerHTML = '<div class="empty-inline-state">Invalid lecture file URL.</div>';
    return;
  }

  playerInner.innerHTML = '';
  if (type === 'pdf') {
    const iframe = document.createElement('iframe');
    iframe.id = 'pdf-viewer-frame';
    iframe.src = `${fileUrl}#page=1`;
    iframe.style.cssText = 'position:absolute; top:0; left:0; width:100%; height:100%; border:none; background:#242424;';
    playerInner.appendChild(iframe);
  } else if (type === 'media') {
    const isVideo = meta.media_type === 'video';
    if (isVideo) {
      const video = document.createElement('video');
      video.id = 'local-media-player';
      video.controls = true;
      video.autoplay = true;
      video.style.cssText = 'position:absolute; top:0; left:0; width:100%; height:100%; object-fit:contain; background:#000;';
      const source = document.createElement('source');
      source.src = fileUrl;
      video.appendChild(source);
      playerInner.appendChild(video);
    } else {
      const wrap = document.createElement('div');
      wrap.style.cssText = 'position:absolute; top:0; left:0; width:100%; height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; background:#1e1e1e; padding:24px;';
      const icon = document.createElement('div');
      icon.style.cssText = 'font-size:42px; margin-bottom:12px;';
      icon.textContent = '🎙️';
      const titleDiv = document.createElement('div');
      titleDiv.style.cssText = 'font-weight:600; font-size:14.5px; color:var(--text-1); margin-bottom:16px; text-align:center;';
      titleDiv.textContent = meta.title || 'Audio Lecture';
      const audio = document.createElement('audio');
      audio.id = 'local-media-player';
      audio.controls = true;
      audio.autoplay = true;
      audio.style.cssText = 'width:100%; max-width:440px;';
      const source = document.createElement('source');
      source.src = fileUrl;
      audio.appendChild(source);
      wrap.append(icon, titleDiv, audio);
      playerInner.appendChild(wrap);
    }

    const localPlayer = document.getElementById('local-media-player');
    if (localPlayer) {
      localPlayer.ontimeupdate = () => {
        const cur = localPlayer.currentTime;
        const dur = localPlayer.duration;
        const timeStat = document.getElementById('display-time-stat');
        if (timeStat && Number.isFinite(dur) && dur > 0) {
          timeStat.style.display = 'inline-flex';
          timeStat.innerText = `${formatSeconds(cur)} / ${formatSeconds(dur)}`;
        }
        highlightActiveTranscript(cur);
        updateActiveChapterPill(cur);
      };
    }
  }
}

function bindYTPlayerWrapper(iframeId) {
  if (window.YT && window.YT.Player) {
    try {
      if (ytPlayer && typeof ytPlayer.destroy === 'function') {
        try { ytPlayer.destroy(); } catch (_e) {}
      }
      ytPlayer = new YT.Player(iframeId, {
        events: {
          onReady: onPlayerReady,
          onStateChange: onPlayerStateChange,
          onError: onPlayerError
        }
      });
    } catch (e) {
      console.warn('YouTube API bind notice:', e);
    }
  }
}

function onYouTubeIframeAPIReady() {
  isYtApiReady = true;
  if (document.getElementById('yt-embed-player')) {
    bindYTPlayerWrapper('yt-embed-player');
  }
}

function onPlayerReady() {
  startTimeTracking();
}

function onPlayerStateChange(event) {
  if (window.YT && event.data === YT.PlayerState.PLAYING) {
    startTimeTracking();
  }
}

function onPlayerError(event) {
  console.warn('YouTube Player Event Code:', event.data);
  if (event.data === 150 || event.data === 101) {
    showToast("Video restricted by owner. Click 'YouTube ↗' to watch externally.");
  }
}

function seekToMoment(seconds) {
  const sec = Math.max(0, Number(seconds) || 0);
  if (currentResourceType === 'pdf') {
    const pageNum = Math.max(1, Math.floor(sec));
    const pdfFrame = document.getElementById('pdf-viewer-frame');
    if (pdfFrame && isSafeUrl(activeFileUrl)) {
      pdfFrame.src = `${activeFileUrl}#page=${pageNum}`;
    }
    highlightActiveTranscript(pageNum);
    updateActiveChapterPill(pageNum);
    showToast(`Jumped to Slide Page ${pageNum}`);
    return;
  }

  if (currentResourceType === 'media') {
    const localPlayer = document.getElementById('local-media-player');
    if (localPlayer) {
      localPlayer.currentTime = sec;
      localPlayer.play().catch(() => {});
      highlightActiveTranscript(sec);
      updateActiveChapterPill(sec);
      showToast(`Jumped to ${formatSeconds(sec)}`);
    }
    return;
  }

  let handled = false;
  if (ytPlayer && typeof ytPlayer.seekTo === 'function') {
    try {
      ytPlayer.seekTo(sec, true);
      ytPlayer.playVideo();
      handled = true;
    } catch (_err) {}
  }

  if (!handled) {
    const iframe = document.getElementById('yt-embed-player');
    if (iframe && iframe.contentWindow) {
      try {
        iframe.contentWindow.postMessage(JSON.stringify({ event: 'command', func: 'seekTo', args: [sec, true] }), 'https://www.youtube.com');
        iframe.contentWindow.postMessage(JSON.stringify({ event: 'command', func: 'playVideo', args: [] }), 'https://www.youtube.com');
      } catch (_e) {}
    }
  }

  highlightActiveTranscript(sec);
  updateActiveChapterPill(sec);
}

window.addEventListener('message', (event) => {
  if (event.origin && !event.origin.includes('youtube.com')) return;
  try {
    if (typeof event.data === 'string') {
      const data = JSON.parse(event.data);
      if (data.event === 'infoDelivery' && data.info && typeof data.info.currentTime === 'number') {
        const currentSec = data.info.currentTime;
        const durationSec = data.info.duration || 0;
        const timeStat = document.getElementById('display-time-stat');
        if (timeStat && durationSec > 0) {
          timeStat.style.display = 'inline-flex';
          timeStat.innerText = `${formatSeconds(currentSec)} / ${formatSeconds(durationSec)}`;
        }
        highlightActiveTranscript(currentSec);
        updateActiveChapterPill(currentSec);
      }
    }
  } catch (_e) {}
});

function buildDirectLectureUrl(seconds = 0) {
  const sec = Math.max(0, Math.floor(Number(seconds) || 0));
  if (currentResourceType !== 'youtube' && isSafeUrl(activeFileUrl)) {
    return activeFileUrl;
  }
  if (!currentVideoId) return '#';
  return `https://www.youtube.com/watch?v=${encodeURIComponent(currentVideoId)}&t=${sec}s`;
}

function openExternalYouTube(seconds = null) {
  let sec = 0;
  try {
    if (seconds !== null) sec = Math.floor(seconds);
    else if (ytPlayer && typeof ytPlayer.getCurrentTime === 'function') sec = Math.floor(ytPlayer.getCurrentTime());
  } catch (_e) {}
  const url = buildDirectLectureUrl(sec);
  if (url !== '#' && isSafeUrl(url)) {
    window.open(url, '_blank', 'noopener,noreferrer');
  }
}

function copyCurrentPlaybackUrl() {
  if (currentResourceType !== 'youtube' && isSafeUrl(activeFileUrl)) {
    const fullUrl = activeFileUrl.startsWith('/') ? window.location.origin + activeFileUrl : activeFileUrl;
    navigator.clipboard.writeText(fullUrl).then(() => showToast('Copied lecture file URL')).catch(() => showToast('Clipboard unavailable'));
    return;
  }
  if (!currentVideoId) {
    showToast('Load a lecture first');
    return;
  }
  let sec = 0;
  try {
    if (ytPlayer && typeof ytPlayer.getCurrentTime === 'function') sec = Math.floor(ytPlayer.getCurrentTime());
  } catch (_e) {}
  const url = buildDirectLectureUrl(sec);
  navigator.clipboard.writeText(url).then(() => showToast(`Copied timestamp link (${formatSeconds(sec)})`)).catch(() => showToast('Clipboard unavailable'));
}

// =========================================================================
// 3. FILE UPLOAD & YOUTUBE INGESTION
// =========================================================================
async function handleLectureFileUpload(file) {
  if (!file) return;

  const validExts = ['.pdf', '.mp3', '.wav', '.m4a', '.mp4', '.mkv', '.webm', '.aac', '.flac', '.ogg'];
  const dotIdx = file.name.lastIndexOf('.');
  const ext = dotIdx >= 0 ? file.name.substring(dotIdx).toLowerCase() : '';
  if (!validExts.includes(ext)) {
    showToast(`Unsupported format: ${ext || 'unknown'}. Use PDF, MP4, or MP3.`);
    return;
  }
  if (file.size === 0) {
    showToast('Selected file is empty.');
    return;
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    showToast(`File too large. Maximum allowed size is ${MAX_UPLOAD_MB} MB.`);
    return;
  }

  const progressBox = document.getElementById('landing-upload-progress');
  const statusText = document.getElementById('upload-status-text');
  if (progressBox) progressBox.style.display = 'block';
  if (statusText) statusText.innerText = `Processing ${file.name} (Extracting slides/audio)...`;
  setStatusPill('Uploading...', 'busy');

  const fd = new FormData();
  fd.append('file', file);

  try {
    const resp = await fetchWithRetry('/api/upload-file', { method: 'POST', body: fd }, {
      retries: 1,
      timeoutMs: 90000,
      onRetry: () => {
        if (statusText) statusText.innerText = 'Server waking up — retrying upload...';
      }
    });

    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, 'Upload processing failed'));
    }
    const data = await resp.json();
    if (!data.success) {
      throw new Error(data.detail || 'Upload processing failed');
    }

    if (progressBox) progressBox.style.display = 'none';
    resetLectureState();
    showWorkspaceView();

    currentVideoId = data.video_id;
    activeFileUrl = data.file_url || '';
    activeMetadata = data.metadata || {};
    activeSegments = data.segments || [];
    activeChapters = data.chapters || [];
    activeSuggestions = data.suggestions || [];
    currentResourceType = activeMetadata.type === 'pdf' ? 'pdf' : (activeMetadata.type === 'media' ? 'media' : 'youtube');
    isVideoLoaded = true;

    renderResourcePlayer(currentResourceType, activeFileUrl, activeMetadata);

    document.getElementById('display-title').innerText = activeMetadata.title || file.name;
    document.getElementById('display-author').innerText = activeMetadata.author || 'Uploaded Lecture';
    document.getElementById('display-chunk-stat').innerText = `${activeSegments.length} items`;
    const chStat = document.getElementById('chapter-count-stat');
    if (chStat) chStat.innerText = `${activeChapters.length} sections`;
    setStatusPill('Ready', 'ready');

    // Fixed: was calling non-existent renderChaptersStrip()
    renderChapters(activeChapters);
    renderTranscript(activeSegments);
    renderTopicPills(activeChapters, activeSuggestions);
    renderExampleQueries(activeSuggestions);
    switchTab('transcript');

    showToast(`Loaded ${file.name} successfully!`);
  } catch (err) {
    if (progressBox) progressBox.style.display = 'none';
    setStatusPill('Error', 'error');
    showToast(`Upload error: ${err.message}`);
  }
}

function indexFromHero() {
  const input = document.getElementById('hero-url-input');
  const url = (input ? input.value : '').trim();
  if (!url) {
    showToast('Please paste a YouTube lecture URL or 11-character ID.');
    return;
  }

  const vidId = extractClientYoutubeId(url);
  if (!vidId) {
    showToast('Invalid YouTube URL or Video ID. Please check the link.');
    return;
  }

  const navInput = document.getElementById('video-url-input');
  if (navInput) navInput.value = url;

  indexCurrentVideo(url);
}

function selectSampleAndOpen(vidId) {
  const url = `https://www.youtube.com/watch?v=${vidId}`;
  const heroIn = document.getElementById('hero-url-input');
  const navIn = document.getElementById('video-url-input');
  if (heroIn) heroIn.value = url;
  if (navIn) navIn.value = url;
  indexCurrentVideo(url);
}

async function indexCurrentVideo(overrideUrl = null) {
  const input = document.getElementById('video-url-input');
  const url = (overrideUrl !== null ? overrideUrl : (input ? input.value : '')).trim();
  if (!url) {
    showToast('Please paste a YouTube lecture URL.');
    return;
  }

  const vidId = extractClientYoutubeId(url);
  if (!vidId) {
    showToast('Invalid YouTube URL or Video ID. Please check the link.');
    setStatusPill('Ready', 'ready');
    return;
  }

  if (input) input.value = url;

  if (indexAbortController) {
    try { indexAbortController.abort(); } catch (_e) {}
  }
  indexAbortController = new AbortController();
  const reqSeq = ++indexRequestSeq;

  showWorkspaceView();
  if (vidId !== currentVideoId || !isVideoLoaded) {
    loadVideoImmediately(vidId);
  } else {
    // Re-indexing same video: clear warning & stale UI
    setBanner('lecture-warning-banner', '');
  }

  document.getElementById('display-title').innerText = 'Loading lecture...';
  document.getElementById('display-author').innerText = '';
  document.getElementById('display-chunk-stat').innerText = 'Indexing...';
  const chStat = document.getElementById('chapter-count-stat');
  if (chStat) chStat.innerText = '';
  const chStrip = document.getElementById('chapters-strip');
  if (chStrip) chStrip.innerHTML = '<div class="empty-chip">Analyzing chapters...</div>';
  document.getElementById('transcript-feed').innerHTML = `
    <div class="empty-inline-state">
      <div class="inline-spinner"></div>
      <div style="color: var(--text-1); font-weight: 500; margin-bottom: 4px;">Loading transcript...</div>
      <div style="color: var(--text-3); font-size: 12px;">Video playback starts above while indexing completes.</div>
    </div>
  `;
  const pBar = document.getElementById('topic-pills-bar');
  if (pBar) pBar.innerHTML = '';
  renderExampleQueries([]);

  setIndexingButtonsDisabled(true);
  setStatusPill('Indexing...', 'busy');

  // Parallel suggestion prefetch
  fetch(`/api/suggestions?video_id=${encodeURIComponent(vidId)}`)
    .then(r => (r.ok ? r.json() : null))
    .then(data => {
      if (data && data.suggestions && data.suggestions.length > 0 && currentVideoId === vidId && reqSeq === indexRequestSeq) {
        activeSuggestions = data.suggestions;
        renderTopicPills(activeChapters, activeSuggestions);
        renderExampleQueries(activeSuggestions);
      }
    })
    .catch(() => {});

  try {
    const resp = await fetchWithRetry('/api/index', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url }),
      signal: indexAbortController.signal,
    }, {
      retries: 1,
      timeoutMs: 35000,
      onRetry: () => {
        if (reqSeq === indexRequestSeq) {
          setStatusPill('Waking server...', 'busy');
          showToast('Server is waking up — retrying...');
        }
      }
    });

    if (reqSeq !== indexRequestSeq) return;

    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, 'Failed to index lecture'));
    }
    const data = await resp.json();
    if (!data.success) {
      throw new Error(data.detail || 'Could not index lecture.');
    }

    currentVideoId = data.video_id;
    activeSegments = data.segments || [];
    activeChapters = data.chapters || [];
    activeMetadata = data.metadata || {};
    activeSuggestions = data.suggestions || [];
    isVideoLoaded = true;

    const activeIframe = document.getElementById('yt-embed-player');
    if (!activeIframe || !activeIframe.src.includes(encodeURIComponent(currentVideoId))) {
      loadVideoImmediately(currentVideoId);
    }

    document.getElementById('display-title').innerText = activeMetadata.title || `Video (${currentVideoId})`;
    document.getElementById('display-author').innerText = activeMetadata.author || 'YouTube Creator';
    document.getElementById('display-chunk-stat').innerText = `${activeSegments.length} timestamps`;
    if (chStat) chStat.innerText = `${activeChapters.length} chapters`;
    setStatusPill('Ready', 'ready');

    if (data.is_synthetic_fallback || data.warning) {
      setBanner(
        'lecture-warning-banner',
        data.warning || 'Live YouTube captions were unavailable; showing a fallback outline.',
        'warning'
      );
    } else {
      setBanner('lecture-warning-banner', '');
    }

    renderChapters(activeChapters);
    renderTranscript(activeSegments);
    renderTopicPills(activeChapters, activeSuggestions);
    renderExampleQueries(activeSuggestions);

    // If user switched lectures while already on Notes / Quiz / Cards, reload that active tab automatically
    const activeTabView = document.querySelector('.tab-body.active');
    if (activeTabView) {
      if (activeTabView.id === 'view-notes') loadStudyNotes(currentNotesStyle, currentNotesLanguage);
      else if (activeTabView.id === 'view-quiz') loadQuiz(true);
      else if (activeTabView.id === 'view-flashcards') loadFlashcards(true);
    }

    showToast(`Ready! ${activeSegments.length} moments indexed.`);
  } catch (err) {
    if (err.name === 'AbortError' || reqSeq !== indexRequestSeq) return;
    setStatusPill('Error', 'error');
    document.getElementById('display-title').innerText = 'Could not load lecture';
    document.getElementById('display-chunk-stat').innerText = 'Error';
    if (chStrip) chStrip.innerHTML = '';
    setBanner('lecture-warning-banner', err.message, 'error');
    const feed = document.getElementById('transcript-feed');
    if (feed) {
      feed.innerHTML = '';
      const box = document.createElement('div');
      box.className = 'empty-inline-state';
      const titleEl = document.createElement('div');
      titleEl.style.cssText = 'color:#f87171; font-weight:600; margin-bottom:6px;';
      titleEl.innerText = 'Failed to index lecture';
      const msgEl = document.createElement('div');
      msgEl.style.cssText = 'font-size:12px; color:var(--text-3); margin-bottom:12px;';
      msgEl.innerText = err.message;
      const retryBtn = document.createElement('button');
      retryBtn.className = 'notes-action-btn';
      retryBtn.type = 'button';
      retryBtn.innerText = 'Try Again';
      retryBtn.onclick = () => indexCurrentVideo(url);
      box.append(titleEl, msgEl, retryBtn);
      feed.appendChild(box);
    }
    showToast(`Error: ${err.message}`);
  } finally {
    if (reqSeq === indexRequestSeq) {
      setIndexingButtonsDisabled(false);
    }
  }
}

// =========================================================================
// 4. CHAPTERS, TRANSCRIPT & SYNC
// =========================================================================
function renderChapters(chapters) {
  const container = document.getElementById('chapters-strip');
  if (!container) return;
  container.innerHTML = '';

  if (!chapters || chapters.length === 0) {
    container.innerHTML = '<div class="empty-chip">No chapters detected yet.</div>';
    return;
  }

  chapters.forEach((chap, idx) => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = `chapter-item ${idx === 0 ? 'active' : ''}`;
    chip.dataset.start = chap.start_sec;
    chip.dataset.end = chap.end_sec;
    chip.innerHTML = `
      <span class="chapter-time">${escapeHtml(chap.time_str || formatSeconds(chap.start_sec))}</span>
      <span>${escapeHtml(chap.title || `Section ${idx + 1}`)}</span>
    `;
    chip.onclick = () => seekToMoment(chap.start_sec);
    container.appendChild(chip);
  });
}

function renderTranscript(segments) {
  const container = document.getElementById('transcript-feed');
  if (!container) return;
  container.innerHTML = '';

  if (!segments || segments.length === 0) {
    container.innerHTML = '<div class="empty-inline-state">No transcript segments available for this lecture.</div>';
    return;
  }

  segments.forEach((seg, idx) => {
    const row = document.createElement('div');
    row.className = 'transcript-row-item';
    row.id = `trans-row-${idx}`;
    row.dataset.start = seg.start_sec;
    row.dataset.end = seg.end_sec;
    row.dataset.text = (seg.text || '').toLowerCase();
    row.setAttribute('role', 'button');
    row.tabIndex = 0;

    row.innerHTML = `
      <span class="row-timestamp">${escapeHtml(seg.time_str || formatSeconds(seg.start_sec))}</span>
      <span>${escapeHtml(seg.text || '')}</span>
    `;
    row.onclick = () => seekToMoment(seg.start_sec);
    row.onkeydown = (e) => {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        seekToMoment(seg.start_sec);
      }
    };
    container.appendChild(row);
  });
}

function filterTranscript(term) {
  const query = (term || '').trim().toLowerCase();
  const container = document.getElementById('transcript-feed');
  if (!container) return;

  const oldBridge = document.getElementById('transcript-search-bridge');
  if (oldBridge) oldBridge.remove();
  const oldEmpty = document.getElementById('transcript-empty-filter');
  if (oldEmpty) oldEmpty.remove();

  let visibleCount = 0;
  document.querySelectorAll('.transcript-row-item').forEach(row => {
    if (!query || (row.dataset.text || '').includes(query)) {
      row.style.display = 'flex';
      visibleCount++;
    } else {
      row.style.display = 'none';
    }
  });

  if (query.length >= 2) {
    const bridge = document.createElement('div');
    bridge.className = 'transcript-search-bridge';
    bridge.id = 'transcript-search-bridge';
    bridge.innerHTML = `
      <div style="display:flex; align-items:center; gap:6px;">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>
        <span>Search video for <strong>"${escapeHtml(term)}"</strong></span>
      </div>
      <span style="font-size:11px; font-weight:500; color:var(--accent);">Search ↗</span>
    `;
    bridge.onclick = () => quickAsk(term);
    container.prepend(bridge);
  }

  if (query && visibleCount === 0 && activeSegments.length > 0) {
    const emptyMsg = document.createElement('div');
    emptyMsg.id = 'transcript-empty-filter';
    emptyMsg.className = 'empty-inline-state';
    emptyMsg.innerText = `No exact transcript matches for "${term}". Try semantic Search above.`;
    container.appendChild(emptyMsg);
  }
}

function toggleAutoScroll() {
  autoScrollEnabled = !autoScrollEnabled;
  const btn = document.getElementById('btn-autoscroll');
  if (btn) btn.style.color = autoScrollEnabled ? 'var(--accent)' : 'var(--text-3)';
  showToast(`Auto-scroll ${autoScrollEnabled ? 'enabled' : 'disabled'}`);
}

function startTimeTracking() {
  if (timeUpdateInterval) clearInterval(timeUpdateInterval);
  timeUpdateInterval = setInterval(() => {
    try {
      if (currentResourceType !== 'youtube') return;
      if (!ytPlayer || typeof ytPlayer.getCurrentTime !== 'function') return;
      const currentSec = ytPlayer.getCurrentTime();
      if (typeof currentSec !== 'number' || Number.isNaN(currentSec)) return;

      const durationSec = (ytPlayer.getDuration && typeof ytPlayer.getDuration === 'function')
        ? ytPlayer.getDuration()
        : 0;

      const timeStat = document.getElementById('display-time-stat');
      if (timeStat) {
        timeStat.style.display = 'inline-flex';
        timeStat.innerText = durationSec > 0
          ? `${formatSeconds(currentSec)} / ${formatSeconds(durationSec)}`
          : formatSeconds(currentSec);
      }

      highlightActiveTranscript(currentSec);
      updateActiveChapterPill(currentSec);
    } catch (_e) {}
  }, 500);
}

function highlightActiveTranscript(sec) {
  const rows = document.querySelectorAll('.transcript-row-item');
  rows.forEach(row => {
    const start = parseFloat(row.dataset.start);
    const end = parseFloat(row.dataset.end);
    if (sec >= start && sec < end) {
      if (!row.classList.contains('active-moment')) {
        rows.forEach(r => r.classList.remove('active-moment'));
        row.classList.add('active-moment');
        if (autoScrollEnabled) {
          row.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        }
      }
    }
  });
}

function updateActiveChapterPill(sec) {
  const chips = document.querySelectorAll('.chapter-item');
  chips.forEach(chip => {
    const start = parseFloat(chip.dataset.start);
    const end = parseFloat(chip.dataset.end);
    if (sec >= start && sec <= end) {
      chips.forEach(c => c.classList.remove('active'));
      chip.classList.add('active');
    }
  });
}

// =========================================================================
// 5. SEARCH, AUTOCOMPLETE & HYBRID RAG Q&A
// =========================================================================
function handleQueryInput(val) {
  const q = (val || '').trim().toLowerCase();
  const popover = document.getElementById('autocomplete-popover');
  selectedSuggestionIndex = -1;

  if (!q) {
    showDefaultSuggestions();
    return;
  }

  currentFilteredSuggestions = filterSuggestions(q);
  if (currentFilteredSuggestions.length === 0) {
    if (popover) popover.style.display = 'none';
    return;
  }

  renderSuggestionsList(currentFilteredSuggestions, q);
  if (popover) popover.style.display = 'flex';
}

function handleQueryFocus() {
  const input = document.getElementById('query-input');
  const val = (input ? input.value : '').trim();
  if (!val) showDefaultSuggestions();
  else handleQueryInput(val);
}

function showDefaultSuggestions() {
  const popover = document.getElementById('autocomplete-popover');
  if (!popover) return;
  const title = document.getElementById('popover-title');
  if (title) title.innerText = 'Suggested searches';

  if (activeSuggestions && activeSuggestions.length > 0) {
    currentFilteredSuggestions = activeSuggestions.slice(0, 8);
  } else {
    const dyn = [];
    (activeChapters || []).slice(0, 6).forEach(c => {
      if (c.title && !c.title.startsWith('Section ')) {
        dyn.push(`Where is ${c.title} explained?`);
      }
    });
    currentFilteredSuggestions = dyn.length > 0 ? dyn.slice(0, 8) : [
      'What are the core concepts covered?',
      'Where is the code walkthrough?',
      'Time and space complexity',
      'Summary of this lecture'
    ];
  }

  renderSuggestionsList(currentFilteredSuggestions, '');
  popover.style.display = 'flex';
}

function filterSuggestions(query) {
  let pool = activeSuggestions;
  if (!pool || pool.length === 0) {
    pool = (activeChapters || [])
      .filter(c => c.title && !c.title.startsWith('Section '))
      .flatMap(c => [c.title, `Where is ${c.title} explained?`]);
  }
  if (!pool || pool.length === 0) return [];

  const q = query.toLowerCase();
  const prefix = pool.filter(s => s.toLowerCase().startsWith(q));
  const sub = pool.filter(s => !s.toLowerCase().startsWith(q) && s.toLowerCase().includes(q));
  const words = q.split(' ').filter(w => w.length > 2);
  const keyword = pool.filter(s => !prefix.includes(s) && !sub.includes(s) && words.some(w => s.toLowerCase().includes(w)));
  return [...prefix, ...sub, ...keyword].slice(0, 8);
}

function renderSuggestionsList(items, query) {
  const list = document.getElementById('autocomplete-list');
  if (!list) return;
  list.innerHTML = '';

  items.forEach((item, idx) => {
    const div = document.createElement('div');
    div.className = 'popover-item';
    div.dataset.index = String(idx);

    let textHtml = escapeHtml(item);
    if (query) {
      const regex = new RegExp(`(${escapeRegex(query)})`, 'gi');
      textHtml = textHtml.replace(regex, '<span class="match-highlight">$1</span>');
    }

    div.innerHTML = `
      <span class="popover-item-icon">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="11" cy="11" r="8"></circle>
          <line x1="21" y1="21" x2="16.65" y2="16.65"></line>
        </svg>
      </span>
      <span style="flex:1;">${textHtml}</span>
      <span style="color:var(--text-3); font-size:10px; font-family:var(--font-mono);">↵</span>
    `;
    div.onmousedown = (e) => { e.preventDefault(); selectSuggestion(item); };
    div.onmouseenter = () => highlightSuggestionIndex(idx, false);
    list.appendChild(div);
  });
}

function handleQueryKeydown(e) {
  const popover = document.getElementById('autocomplete-popover');
  const isVisible = popover && popover.style.display !== 'none';

  if (e.key === 'ArrowDown') {
    if (!isVisible) { showDefaultSuggestions(); return; }
    e.preventDefault();
    highlightSuggestionIndex(selectedSuggestionIndex + 1, true);
  } else if (e.key === 'ArrowUp') {
    if (!isVisible) return;
    e.preventDefault();
    highlightSuggestionIndex(selectedSuggestionIndex - 1, true);
  } else if (e.key === 'Enter') {
    if (isVisible && selectedSuggestionIndex >= 0 && selectedSuggestionIndex < currentFilteredSuggestions.length) {
      e.preventDefault();
      selectSuggestion(currentFilteredSuggestions[selectedSuggestionIndex]);
    } else {
      closeSuggestions();
      sendSearchQuery();
    }
  } else if (e.key === 'Escape') {
    closeSuggestions();
  }
}

function highlightSuggestionIndex(idx, updateInput = false) {
  const items = document.querySelectorAll('.popover-item');
  if (items.length === 0) return;
  if (idx < 0) idx = items.length - 1;
  if (idx >= items.length) idx = 0;

  selectedSuggestionIndex = idx;
  items.forEach((it, i) => {
    const isActive = i === idx;
    it.classList.toggle('active-item', isActive);
    if (isActive) {
      it.scrollIntoView({ block: 'nearest' });
      if (updateInput && currentFilteredSuggestions[idx]) {
        document.getElementById('query-input').value = currentFilteredSuggestions[idx];
      }
    }
  });
}

function selectSuggestion(item) {
  document.getElementById('query-input').value = item;
  closeSuggestions();
  sendSearchQuery();
}

function closeSuggestions() {
  const popover = document.getElementById('autocomplete-popover');
  if (popover) popover.style.display = 'none';
  selectedSuggestionIndex = -1;
}

function renderTopicPills(chapters, suggestions) {
  const bar = document.getElementById('topic-pills-bar');
  if (!bar) return;
  bar.innerHTML = '';

  const topics = [];
  (chapters || []).forEach(c => {
    const t = (c.title || '').split(':')[0].trim();
    if (t && t.length < 32 && !t.startsWith('Section ') && !topics.includes(t)) {
      topics.push(t);
    }
  });
  if (topics.length < 6 && suggestions) {
    suggestions.forEach(s => {
      if (!s.includes('?') && s.length < 28 && !topics.includes(s)) topics.push(s);
    });
  }

  topics.slice(0, 6).forEach(topic => {
    const pill = document.createElement('button');
    pill.type = 'button';
    pill.className = 'topic-pill';
    pill.innerText = topic;
    pill.onclick = () => quickAsk(topic);
    bar.appendChild(pill);
  });
}

function renderExampleQueries(suggestions) {
  const box = document.getElementById('example-queries-box');
  if (!box) return;

  let items = [];
  if (suggestions && suggestions.length > 0) {
    items = suggestions.filter(s => s.includes('?')).slice(0, 3);
    if (items.length === 0) items = suggestions.slice(0, 3);
  }
  if (items.length === 0) {
    items = [
      'What are the core concepts covered in this video?',
      'Where is the step-by-step walkthrough?',
      'Summary and key takeaways'
    ];
  }

  box.innerHTML = '';
  items.forEach(q => {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'example-query-btn';
    btn.innerHTML = `<span>${escapeHtml(q)}</span><span style="color:var(--text-3);">↗</span>`;
    btn.onclick = () => quickAsk(q);
    box.appendChild(btn);
  });
}

async function sendSearchQuery() {
  const input = document.getElementById('query-input');
  const query = (input ? input.value : '').trim();
  if (!query) return;
  if (!currentVideoId) {
    showToast('Load a lecture first to search inside it.');
    return;
  }

  closeSuggestions();
  const emptyState = document.getElementById('chat-empty-state');
  if (emptyState) emptyState.style.display = 'none';

  appendUserBubble(query);
  if (input) input.value = '';

  const btn = document.getElementById('btn-ask');
  if (btn) btn.disabled = true;

  try {
    const resp = await fetchWithRetry('/api/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: currentVideoId, query })
    }, { retries: 1, timeoutMs: 25000 });

    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, 'Search failed'));
    }
    const data = await resp.json();
    appendAiBubble(data);
  } catch (err) {
    appendAiBubble({
      answer: `Unable to retrieve answer: ${err.message}`,
      primary_timestamp: null,
      primary_seconds: 0,
      citations: [],
      source: 'error',
      is_fallback: true
    });
  } finally {
    if (btn) btn.disabled = false;
  }
}

function quickAsk(q) {
  switchTab('search');
  const input = document.getElementById('query-input');
  if (input) input.value = q;
  sendSearchQuery();
}

function appendUserBubble(text) {
  const stream = document.getElementById('chat-stream');
  if (!stream) return;
  const wrapper = document.createElement('div');
  wrapper.className = 'chat-message-group';
  wrapper.innerHTML = `<div class="user-msg">${escapeHtml(text)}</div>`;
  stream.appendChild(wrapper);
  stream.scrollTop = stream.scrollHeight;
}

function formatSourceBadge(source, isFallback) {
  const labels = {
    gemini_rag: 'Gemini RAG',
    groq_rag: 'Groq RAG',
    gemini_llm: 'Gemini AI',
    groq_llm: 'Groq AI',
    pdf_extraction: 'PDF Slides',
    extractive_fallback: 'Extractive Fallback',
    empty: 'No Matches',
    error: 'Error'
  };
  const label = labels[source] || (isFallback ? 'Fallback' : 'Indexed');
  const cls = source === 'error' ? 'source-badge is-error' : (isFallback ? 'source-badge is-fallback' : 'source-badge');
  return `<span class="${cls}">${escapeHtml(label)}</span>`;
}

function appendAiBubble(data) {
  const stream = document.getElementById('chat-stream');
  if (!stream) return;
  const wrapper = document.createElement('div');
  wrapper.className = 'chat-message-group';

  const hasTimestamp = Boolean(data.primary_timestamp);
  const sec = Math.max(0, Math.floor(Number(data.primary_seconds) || 0));
  const tsText = data.primary_timestamp ? String(data.primary_timestamp) : formatSeconds(sec);
  const isYt = currentResourceType === 'youtube';
  const directUrl = buildDirectLectureUrl(sec);

  const card = document.createElement('div');
  card.className = 'ai-msg';

  const metaRow = document.createElement('div');
  metaRow.className = 'ai-meta-row';
  let retrievalChip = '';
  if (data.retrieval_method === 'hybrid_gemini_bm25') {
    retrievalChip = '<span class="retrieval-badge is-semantic" title="Gemini semantic embeddings + BM25">Gemini Semantic</span>';
  } else if (data.retrieval_method === 'hybrid_hash384_bm25') {
    retrievalChip = '<span class="retrieval-badge" title="Deterministic BLAKE2b hashing + BM25 fallback">Hash + BM25</span>';
  }
  metaRow.innerHTML = `${formatSourceBadge(data.source, Boolean(data.is_fallback))}${retrievalChip}`;
  card.appendChild(metaRow);

  const body = document.createElement('div');
  body.className = 'ai-answer-body';
  body.innerHTML = renderMarkdownSafe(data.answer || '', { linkTimestamps: true });
  card.appendChild(body);

  if (hasTimestamp) {
    const tsBox = document.createElement('div');
    tsBox.className = 'ai-timestamp-box';

    const label = document.createElement('span');
    label.style.cssText = 'font-family:var(--font-mono); font-size:11.5px; color:var(--text-2);';
    label.innerHTML = `At <strong style="color:var(--accent);">${escapeHtml(tsText)}</strong>`;

    const actions = document.createElement('div');
    actions.style.cssText = 'display:flex; gap:6px; flex-wrap:wrap;';

    const jumpBtn = document.createElement('button');
    jumpBtn.type = 'button';
    jumpBtn.className = 'timestamp-btn-seek';
    jumpBtn.innerHTML = `<svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg><span>Jump to ${escapeHtml(tsText)}</span>`;
    jumpBtn.onclick = () => seekToMoment(sec);
    actions.appendChild(jumpBtn);

    if (isSafeUrl(directUrl)) {
      const extLink = document.createElement('a');
      extLink.href = directUrl;
      extLink.target = '_blank';
      extLink.rel = 'noopener noreferrer';
      extLink.className = 'btn-action';
      extLink.innerText = isYt ? 'YouTube ↗' : 'View File ↗';
      actions.appendChild(extLink);

      const copyBtn = document.createElement('button');
      copyBtn.type = 'button';
      copyBtn.className = 'btn-action';
      copyBtn.innerText = 'Copy';
      copyBtn.onclick = () => {
        const full = directUrl.startsWith('/') ? window.location.origin + directUrl : directUrl;
        navigator.clipboard.writeText(full).then(() => showToast('Copied link')).catch(() => showToast('Clipboard unavailable'));
      };
      actions.appendChild(copyBtn);
    }

    tsBox.append(label, actions);
    card.appendChild(tsBox);
  }

  // Render all citations from backend
  const citations = Array.isArray(data.citations) ? data.citations : [];
  if (citations.length > 1) {
    const citRow = document.createElement('div');
    citRow.className = 'citations-row';
    const citLabel = document.createElement('span');
    citLabel.className = 'citations-label';
    citLabel.innerText = 'Sources:';
    citRow.appendChild(citLabel);

    citations.forEach(c => {
      const cBtn = document.createElement('button');
      cBtn.type = 'button';
      cBtn.className = 'citation-chip';
      const cSec = Math.max(0, Math.floor(Number(c.seconds) || 0));
      cBtn.title = c.text || '';
      cBtn.innerText = `[${c.timestamp || formatSeconds(cSec)}]`;
      cBtn.onclick = () => seekToMoment(cSec);
      citRow.appendChild(cBtn);
    });
    card.appendChild(citRow);
  }

  wrapper.appendChild(card);
  stream.appendChild(wrapper);
  renderMathSafely(body);
  stream.scrollTop = stream.scrollHeight;
}

// =========================================================================
// 6. STUDY NOTES, HANDWRITTEN NOTEBOOK & TRANSLATION
// =========================================================================
function switchNotesStyle(style) {
  currentNotesStyle = style || 'detailed';
  document.querySelectorAll('.notes-style-pill').forEach(p => p.classList.remove('active'));
  const pill = document.getElementById(`pill-style-${currentNotesStyle}`);
  if (pill) pill.classList.add('active');

  const cached = getActiveCachedNotes(currentNotesStyle, currentNotesLanguage);
  if (cached) {
    renderCurrentNotes(cached);
  } else {
    loadStudyNotes(currentNotesStyle, currentNotesLanguage);
  }
}

function switchNotesView(view) {
  currentNotesView = view;
  const btnPaper = document.getElementById('btn-view-paper');
  const btnTech = document.getElementById('btn-view-tech');
  const paperCont = document.getElementById('notes-paper-container');
  const techCont = document.getElementById('notes-tech-container');

  const isPaper = view === 'paper';
  if (btnPaper) btnPaper.classList.toggle('active', isPaper);
  if (btnTech) btnTech.classList.toggle('active', !isPaper);
  if (paperCont) paperCont.style.display = isPaper ? 'block' : 'none';
  if (techCont) techCont.style.display = isPaper ? 'none' : 'block';
}

function renderNotesStatusBanner(data, requestedLang) {
  const banner = document.getElementById('notes-status-banner');
  if (!banner) return;

  const badgeHtml = formatSourceBadge(data.source, Boolean(data.is_fallback));
  const messages = [];
  let level = 'info';

  if (data.translation_fallback) {
    level = 'warning';
    messages.push(`Translation to "${requestedLang}" unavailable — showing English notes.`);
  } else if (data.is_fallback) {
    level = 'warning';
    messages.push('Extractive fallback notes (configure Gemini/Groq API key for full AI synthesis).');
  } else if (data.language && data.language !== 'en') {
    messages.push(`Translated to ${data.language.toUpperCase()}`);
  }

  banner.className = `notes-status-bar is-${level} noprint`;
  banner.innerHTML = `${badgeHtml}<span>${escapeHtml(messages.join(' • ') || 'Ready')}</span>`;
  banner.style.display = 'flex';
}

function renderCurrentNotes(data, requestedLang = currentNotesLanguage) {
  if (!data) return;
  const paperCont = document.getElementById('notes-paper-container');
  const techCont = document.getElementById('notes-tech-container');

  const title = data.title || 'Lecture Notes';
  const summary = data.summary || '';
  const sections = Array.isArray(data.sections) ? data.sections : [];
  const codeSnippet = data.code_snippet || '';
  const complexity = data.complexity || '';

  renderNotesStatusBanner(data, requestedLang);

  // 1. Render Notebook Paper
  if (paperCont) {
    const sectionsHtml = sections.map((sec, idx) => {
      const startSec = Math.max(0, Math.floor(Number(sec.start) || 0));
      const timeBadge = sec.time_str || formatSeconds(startSec);
      const boxHtml = isMeaningfulBox(sec.box)
        ? `<div class="box">${formatHandwrittenText(sec.box)}</div>`
        : '';

      const pointsHtml = (sec.points || [])
        .map(p => stripBulletPrefix(p))
        .filter(item => item.clean.length > 0)
        .map(item => item.isSub
          ? `<li class="sub-step"><span class="bullet-sym">↳</span><span>${formatHandwrittenText(item.clean)}</span></li>`
          : `<li><span class="bullet-sym">-</span><span>${formatHandwrittenText(item.clean)}</span></li>`
        ).join('');

      return `
        <section>
          <button type="button" class="mark-time" data-seek="${startSec}" title="Jump video to ${escapeHtml(timeBadge)}">${escapeHtml(timeBadge)}</button>
          <h3>${escapeHtml(sec.heading || `Section ${idx + 1}`)}</h3>
          ${boxHtml}
          <ul>${pointsHtml}</ul>
        </section>
      `;
    }).join('');

    const codeHtml = codeSnippet
      ? `<section class="paper-extra-section"><h3>Implementation Code</h3><pre class="paper-code-block"><code>${escapeHtml(codeSnippet.trim())}</code></pre></section>`
      : '';
    const compHtml = complexity
      ? `<section class="paper-extra-section"><div class="paper-complexity-box"><strong>COMPLEXITY ANALYSIS:</strong><br>${formatHandwrittenText(complexity).replace(/\n/g, '<br>')}</div></section>`
      : '';

    paperCont.innerHTML = `
      <article class="paper">
        <h2>${escapeHtml(title)}</h2>
        ${summary ? `<p class="sum">${formatHandwrittenText(summary)}</p>` : ''}
        ${sectionsHtml || '<p class="sum">No note sections were generated for this lecture.</p>'}
        ${codeHtml}
        ${compHtml}
      </article>
    `;
    renderMathSafely(paperCont);
  }

  // 2. Render Clean Tech Markdown
  if (techCont) {
    techCont.innerHTML = renderMarkdownSafe(data.markdown || '', { linkTimestamps: true });
    renderMathSafely(techCont);
  }
}

async function loadStudyNotes(style = currentNotesStyle, lang = currentNotesLanguage) {
  if (!currentVideoId) {
    showToast('Load a video first to create notes');
    return null;
  }

  const targetLang = (lang || 'en').toLowerCase().trim();
  const targetStyle = (style || 'detailed').toLowerCase().trim();
  const cacheKey = `${targetStyle}_${targetLang}`;

  if (cachedNotesByLang[cacheKey]) {
    renderCurrentNotes(cachedNotesByLang[cacheKey], targetLang);
    return cachedNotesByLang[cacheKey];
  }

  // Cancel previous pending request instead of silently dropping clicks
  if (notesAbortController) {
    try { notesAbortController.abort(); } catch (_e) {}
  }
  notesAbortController = new AbortController();
  const reqSeq = ++notesRequestSeq;

  const paperCont = document.getElementById('notes-paper-container');
  const techCont = document.getElementById('notes-tech-container');
  const styleLabel = targetStyle === 'asis' ? 'Teacher-Verbatim' : (targetStyle === 'short' ? 'Cheat Sheet' : 'Detailed');
  const langLabel = targetLang === 'en' ? '' : ` (${targetLang.toUpperCase()})`;
  const loadingHtml = `
    <div class="empty-inline-state" style="padding:48px 24px;">
      <div class="inline-spinner"></div>
      <div style="font-weight: 500; color: var(--text-1); font-size: 13.5px; margin-bottom: 4px;">Synthesizing ${escapeHtml(styleLabel)}${escapeHtml(langLabel)} Notes...</div>
      <div style="font-size: 12px; color: var(--text-3);">Extracting key formulas, dry-runs, and timeline sync</div>
    </div>
  `;
  if (paperCont) paperCont.innerHTML = loadingHtml;
  if (techCont) techCont.innerHTML = loadingHtml;
  setBanner('notes-status-banner', '');

  try {
    const resp = await fetchWithRetry('/api/generate-notes', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: currentVideoId, style: targetStyle, language: targetLang }),
      signal: notesAbortController.signal
    }, {
      retries: 1,
      timeoutMs: 32000,
      onRetry: () => {
        if (reqSeq === notesRequestSeq) showToast('Retrying notes generation...');
      }
    });

    if (reqSeq !== notesRequestSeq) return null;

    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, 'Failed to generate notes'));
    }
    const data = await resp.json();
    if (!data.success) {
      throw new Error(data.detail || 'Notes generation returned unsuccessful status.');
    }

    // Never cache a translation fallback under the target foreign language key
    if (data.translation_fallback) {
      cachedNotesByLang[`${targetStyle}_en`] = { ...data, language: 'en' };
      const textEl = document.getElementById('current-lang-text');
      if (textEl) textEl.innerText = 'English (fallback)';
      showToast(`Translation to ${targetLang.toUpperCase()} unavailable — showing English.`);
    } else {
      cachedNotesByLang[cacheKey] = data;
    }

    renderCurrentNotes(data, targetLang);
    return data;
  } catch (err) {
    if (err.name === 'AbortError' || reqSeq !== notesRequestSeq) return null;
    const renderErr = (container) => {
      if (!container) return;
      container.innerHTML = '';
      const box = document.createElement('div');
      box.className = 'empty-inline-state';
      box.style.color = '#f87171';
      const titleEl = document.createElement('div');
      titleEl.style.cssText = 'font-weight:600; margin-bottom:6px;';
      titleEl.innerText = 'Failed to generate notes';
      const msgEl = document.createElement('div');
      msgEl.style.cssText = 'font-size:12px; color:var(--text-3); margin-bottom:12px;';
      msgEl.innerText = err.message;
      const retryBtn = document.createElement('button');
      retryBtn.type = 'button';
      retryBtn.className = 'notes-action-btn';
      retryBtn.innerText = 'Try Again';
      retryBtn.onclick = () => loadStudyNotes(targetStyle, targetLang);
      box.append(titleEl, msgEl, retryBtn);
      container.appendChild(box);
    };
    renderErr(paperCont);
    renderErr(techCont);
    return null;
  }
}

function populateLanguagesMenu(languages) {
  const menu = document.getElementById('lang-dropdown-menu');
  if (!menu) return;
  const list = Array.isArray(languages) && languages.length > 0 ? languages : DEFAULT_LANGUAGES;
  menu.innerHTML = '';

  list.forEach(lang => {
    const item = document.createElement('button');
    item.type = 'button';
    item.setAttribute('role', 'menuitem');
    item.className = `lang-opt-item ${lang.code === currentNotesLanguage ? 'active' : ''}`;
    item.dataset.lang = lang.code;

    const badge = lang.default
      ? '<span class="lang-badge">Default</span>'
      : (lang.code === 'hinglish' ? '<span class="lang-badge is-accent">Popular</span>' : '');
    const displayLabel = lang.native && lang.native !== lang.name
      ? `${lang.native} (${lang.name})`
      : lang.name;

    item.innerHTML = `<span>${escapeHtml(lang.flag || '🌐')}</span><span style="flex:1; text-align:left;">${escapeHtml(displayLabel)}</span>${badge}`;
    item.onclick = () => selectNotesLanguage(lang.code, displayLabel);
    menu.appendChild(item);
  });
}

async function fetchSupportedLanguages() {
  populateLanguagesMenu(DEFAULT_LANGUAGES);
  try {
    const resp = await fetch('/api/languages');
    if (resp.ok) {
      const data = await resp.json();
      if (Array.isArray(data) && data.length > 0) {
        populateLanguagesMenu(data);
      }
    }
  } catch (_e) { /* keep static fallback */ }
}

function toggleLangDropdown(event) {
  if (event) event.stopPropagation();
  const menu = document.getElementById('lang-dropdown-menu');
  const btn = document.getElementById('btn-lang-selector');
  if (!menu) return;
  const opening = menu.style.display === 'none' || !menu.style.display;
  menu.style.display = opening ? 'block' : 'none';
  if (btn) btn.setAttribute('aria-expanded', String(opening));
}

function closeLangDropdown() {
  const menu = document.getElementById('lang-dropdown-menu');
  const btn = document.getElementById('btn-lang-selector');
  if (menu) menu.style.display = 'none';
  if (btn) btn.setAttribute('aria-expanded', 'false');
}

function selectNotesLanguage(code, name) {
  closeLangDropdown();
  currentNotesLanguage = code || 'en';
  document.querySelectorAll('.lang-opt-item').forEach(el => {
    el.classList.toggle('active', el.dataset.lang === currentNotesLanguage);
  });
  const textEl = document.getElementById('current-lang-text');
  if (textEl) textEl.innerText = String(name || code).split(' ')[0];

  showToast(`Notes language: ${name}`);
  loadStudyNotes(currentNotesStyle, currentNotesLanguage);
}

function copyNotesToClipboard() {
  const activeData = getActiveCachedNotes() || getActiveCachedNotes(currentNotesStyle, 'en');
  const text = activeData ? activeData.markdown : '';
  if (!text) {
    showToast('Generate notes first...');
    return;
  }
  navigator.clipboard.writeText(text)
    .then(() => showToast('Copied notes to clipboard'))
    .catch(() => showToast('Clipboard permission denied'));
}

async function downloadNotesMarkdown() {
  if (!currentVideoId) {
    showToast('Load a lecture first');
    return;
  }
  let activeData = getActiveCachedNotes();
  if (!activeData) {
    showToast('Generating notes first...');
    activeData = await loadStudyNotes(currentNotesStyle, currentNotesLanguage);
  }
  if (!activeData || !activeData.markdown) {
    showToast('Could not export Markdown — notes unavailable.');
    return;
  }
  const blob = new Blob([activeData.markdown], { type: 'text/markdown;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  const langSuffix = (activeData.language && activeData.language !== 'en') ? `_${activeData.language}` : '';
  a.href = url;
  a.download = `ChronoVideo_${currentVideoId}_${currentNotesStyle}${langSuffix}_Notes.md`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
  showToast('Downloaded Markdown notes');
}

async function downloadRuledNotesPdf() {
  if (!currentVideoId) {
    showToast('Load a lecture first to export notes');
    return;
  }

  if (!getActiveCachedNotes()) {
    showToast('Generating notes first...');
    await loadStudyNotes(currentNotesStyle, currentNotesLanguage);
  }

  const btnTop = document.getElementById('btn-export-top');
  const btnInner = document.getElementById('btn-export-pdf');
  const origTopHtml = btnTop ? btnTop.innerHTML : '';
  const origInnerHtml = btnInner ? btnInner.innerHTML : '';
  const spinHtml = '<span class="btn-spinner"></span><span>Building PDF...</span>';

  if (btnTop) { btnTop.disabled = true; btnTop.innerHTML = spinHtml; }
  if (btnInner) { btnInner.disabled = true; btnInner.innerHTML = spinHtml; }
  showToast('Compiling ruled notebook PDF...');

  try {
    const title = (activeMetadata && activeMetadata.title) ? activeMetadata.title : '';
    const author = (activeMetadata && activeMetadata.author) ? activeMetadata.author : '';

    const resp = await fetchWithRetry('/api/export-notes-pdf', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        video_id: currentVideoId,
        style: currentNotesStyle,
        language: currentNotesLanguage || 'en',
        title,
        instructor: author
      })
    }, { retries: 1, timeoutMs: 40000 });

    if (!resp.ok) {
      throw new Error(await parseErrorDetail(resp, 'PDF export failed'));
    }

    const unicodeWarn = resp.headers.get('X-PDF-Unicode-Warning') === '1';
    const blob = await resp.blob();
    let filename = `ChronoVideo_${currentVideoId}_${currentNotesStyle}_Notes.pdf`;
    const disposition = resp.headers.get('Content-Disposition') || '';
    const match = disposition.match(/filename="?([^"]+)"?/);
    if (match && match[1]) filename = match[1];

    const blobUrl = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = blobUrl;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    window.URL.revokeObjectURL(blobUrl);

    if (unicodeWarn) {
      showToast('PDF downloaded (note: server fallback font may limit non-Latin scripts — use Print for full Devanagari/JP).');
    } else {
      showToast('Downloaded Ruled Notebook PDF!');
    }
  } catch (err) {
    console.warn('Direct PDF download failed, using browser print:', err);
    showToast('Server PDF unavailable — opening print view...');
    printNotes();
  } finally {
    if (btnTop) { btnTop.disabled = false; btnTop.innerHTML = origTopHtml; }
    if (btnInner) { btnInner.disabled = false; btnInner.innerHTML = origInnerHtml; }
  }
}

async function printNotes() {
  if (!getActiveCachedNotes() && !getActiveCachedNotes(currentNotesStyle, 'en')) {
    showToast('Generating notes first before printing...');
    await loadStudyNotes(currentNotesStyle, currentNotesLanguage);
  }
  switchTab('notes');
  switchNotesView('paper');
  setTimeout(() => window.print(), 200);
}

// =========================================================================
// 7. INTERACTIVE QUIZ TAB
// =========================================================================
async function loadQuiz(forceRefresh = false) {
  if (!currentVideoId) {
    showToast('Load a lecture first to generate a quiz');
    return;
  }
  if (!forceRefresh && cachedQuizData) {
    renderQuiz(cachedQuizData);
    return;
  }

  if (quizAbortController) { try { quizAbortController.abort(); } catch (_e) {} }
  quizAbortController = new AbortController();
  const container = document.getElementById('quiz-container');
  const scorePill = document.getElementById('quiz-score-pill');
  if (scorePill) scorePill.style.display = 'none';
  setBanner('quiz-status-banner', '');
  if (container) {
    container.innerHTML = '<div class="empty-inline-state"><div class="inline-spinner"></div><div>Generating lecture quiz...</div></div>';
  }

  try {
    const resp = await fetchWithRetry('/api/generate-quiz', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: currentVideoId, style: 'detailed', language: 'en' }),
      signal: quizAbortController.signal
    }, { retries: 1, timeoutMs: 28000 });

    if (!resp.ok) throw new Error(await parseErrorDetail(resp, 'Failed to generate quiz'));
    const data = await resp.json();
    cachedQuizData = data;
    quizAnswers = {};
    renderQuiz(data);
  } catch (err) {
    if (err.name === 'AbortError' || !container) return;
    container.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'empty-inline-state';
    box.style.color = '#f87171';
    box.innerHTML = `<div style="font-weight:600; margin-bottom:6px;">Failed to load quiz</div><div style="font-size:12px; color:var(--text-3); margin-bottom:12px;">${escapeHtml(err.message)}</div>`;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'notes-action-btn';
    btn.innerText = 'Try Again';
    btn.onclick = () => loadQuiz(true);
    box.appendChild(btn);
    container.appendChild(box);
  }
}

function updateQuizScore(items) {
  const pill = document.getElementById('quiz-score-pill');
  if (!pill) return;
  const total = items.length;
  const answered = Object.keys(quizAnswers).length;
  if (answered === 0) {
    pill.style.display = 'none';
    return;
  }
  const correct = items.filter((q, i) => quizAnswers[i] === q.correct_index).length;
  pill.style.display = 'inline-flex';
  pill.innerText = `Score: ${correct}/${answered} (${total} total)`;
}

function renderQuiz(data) {
  const container = document.getElementById('quiz-container');
  if (!container) return;
  const items = Array.isArray(data.quiz) ? data.quiz : [];
  const banner = document.getElementById('quiz-status-banner');
  if (banner) {
    const isFb = Boolean(data.is_fallback);
    banner.className = `notes-status-bar is-${isFb ? 'warning' : 'info'}`;
    banner.innerHTML = `${formatSourceBadge(data.source, isFb)}<span>${isFb ? 'Extractive chapter-based quiz (add API key for AI MCQs).' : 'AI-generated from this lecture.'}</span>`;
    banner.style.display = 'flex';
  }

  container.innerHTML = '';
  if (items.length === 0) {
    container.innerHTML = '<div class="empty-inline-state">No quiz questions available for this lecture yet.</div>';
    return;
  }

  items.forEach((q, qIdx) => {
    const card = document.createElement('div');
    card.className = 'quiz-card';
    const qHead = document.createElement('div');
    qHead.className = 'quiz-question';
    qHead.innerHTML = `<span class="quiz-num">Q${qIdx + 1}</span><span>${formatInlineTextSafe(q.question || '')}</span>`;
    card.appendChild(qHead);

    const optsWrap = document.createElement('div');
    optsWrap.className = 'quiz-options';
    const selectedIdx = quizAnswers[qIdx];
    const hasAnswered = selectedIdx !== undefined;

    (q.options || []).forEach((opt, optIdx) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'quiz-option';
      if (hasAnswered) {
        if (optIdx === q.correct_index) btn.classList.add('is-correct');
        else if (optIdx === selectedIdx) btn.classList.add('is-wrong');
      }
      btn.innerText = opt;
      btn.onclick = () => {
        if (quizAnswers[qIdx] !== undefined) return;
        quizAnswers[qIdx] = optIdx;
        renderQuiz(data);
      };
      optsWrap.appendChild(btn);
    });
    card.appendChild(optsWrap);

    if (hasAnswered) {
      const fb = document.createElement('div');
      fb.className = `quiz-feedback ${selectedIdx === q.correct_index ? 'is-correct' : 'is-wrong'}`;
      const exp = document.createElement('div');
      exp.innerHTML = `<strong>${selectedIdx === q.correct_index ? 'Correct!' : 'Not quite.'}</strong> ${formatInlineTextSafe(q.explanation || '')}`;
      fb.appendChild(exp);

      const sec = Math.max(0, Math.floor(Number(q.review_sec) || 0));
      const ts = q.review_time_str || formatSeconds(sec);
      const jump = document.createElement('button');
      jump.type = 'button';
      jump.className = 'inline-ts-btn';
      jump.innerText = `▶ Review at ${ts}`;
      jump.onclick = () => seekToMoment(sec);
      fb.appendChild(jump);
      card.appendChild(fb);
    }

    container.appendChild(card);
  });

  if (Object.keys(quizAnswers).length > 0) {
    const resetBtn = document.createElement('button');
    resetBtn.type = 'button';
    resetBtn.className = 'notes-action-btn';
    resetBtn.style.alignSelf = 'center';
    resetBtn.innerText = 'Reset Answers';
    resetBtn.onclick = () => { quizAnswers = {}; renderQuiz(data); };
    container.appendChild(resetBtn);
  }

  updateQuizScore(items);
  renderMathSafely(container);
}

// =========================================================================
// 8. INTERACTIVE FLASHCARDS TAB
// =========================================================================
async function loadFlashcards(forceRefresh = false) {
  if (!currentVideoId) {
    showToast('Load a lecture first to generate flashcards');
    return;
  }
  if (!forceRefresh && cachedFlashcardsData) {
    renderFlashcards(cachedFlashcardsData);
    return;
  }

  if (flashcardsAbortController) { try { flashcardsAbortController.abort(); } catch (_e) {} }
  flashcardsAbortController = new AbortController();
  const container = document.getElementById('flashcards-container');
  const pill = document.getElementById('flashcards-count-pill');
  if (pill) pill.style.display = 'none';
  setBanner('flashcards-status-banner', '');
  if (container) {
    container.innerHTML = '<div class="empty-inline-state"><div class="inline-spinner"></div><div>Building flashcards...</div></div>';
  }

  try {
    const resp = await fetchWithRetry('/api/generate-flashcards', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ video_id: currentVideoId, style: 'detailed', language: 'en' }),
      signal: flashcardsAbortController.signal
    }, { retries: 1, timeoutMs: 28000 });

    if (!resp.ok) throw new Error(await parseErrorDetail(resp, 'Failed to generate flashcards'));
    const data = await resp.json();
    cachedFlashcardsData = data;
    currentCardIndex = 0;
    currentCardFlipped = false;
    renderFlashcards(data);
  } catch (err) {
    if (err.name === 'AbortError' || !container) return;
    container.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'empty-inline-state';
    box.style.color = '#f87171';
    box.innerHTML = `<div style="font-weight:600; margin-bottom:6px;">Failed to load flashcards</div><div style="font-size:12px; color:var(--text-3); margin-bottom:12px;">${escapeHtml(err.message)}</div>`;
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'notes-action-btn';
    btn.innerText = 'Try Again';
    btn.onclick = () => loadFlashcards(true);
    box.appendChild(btn);
    container.appendChild(box);
  }
}

function renderFlashcards(data) {
  const container = document.getElementById('flashcards-container');
  const pill = document.getElementById('flashcards-count-pill');
  if (!container) return;

  const cards = Array.isArray(data.flashcards) ? data.flashcards : [];
  const banner = document.getElementById('flashcards-status-banner');
  if (banner) {
    const isFb = Boolean(data.is_fallback);
    banner.className = `notes-status-bar is-${isFb ? 'warning' : 'info'}`;
    banner.innerHTML = `${formatSourceBadge(data.source, isFb)}<span>${isFb ? 'Extractive chapter cards (add API key for AI cards).' : 'AI-generated concept cards.'}</span>`;
    banner.style.display = 'flex';
  }

  container.innerHTML = '';
  if (cards.length === 0) {
    container.innerHTML = '<div class="empty-inline-state">No flashcards available for this lecture yet.</div>';
    return;
  }

  currentCardIndex = Math.max(0, Math.min(currentCardIndex, cards.length - 1));
  const card = cards[currentCardIndex];
  if (pill) {
    pill.style.display = 'inline-flex';
    pill.innerText = `${currentCardIndex + 1} / ${cards.length}`;
  }

  const cardEl = document.createElement('div');
  cardEl.className = `flashcard ${currentCardFlipped ? 'is-flipped' : ''}`;
  cardEl.setAttribute('role', 'button');
  cardEl.tabIndex = 0;
  cardEl.setAttribute('aria-label', currentCardFlipped ? 'Flashcard answer (click to flip back)' : 'Flashcard question (click to reveal answer)');

  const flip = () => {
    currentCardFlipped = !currentCardFlipped;
    renderFlashcards(data);
  };
  cardEl.onclick = flip;
  cardEl.onkeydown = (e) => {
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      flip();
    }
  };

  const cat = document.createElement('div');
  cat.className = 'flashcard-cat';
  cat.innerText = `${card.category || 'Concept'} • ${currentCardFlipped ? 'Answer' : 'Prompt (click to flip)'}`;

  const body = document.createElement('div');
  body.className = 'flashcard-body';
  body.innerHTML = formatInlineTextSafe(currentCardFlipped ? (card.back || '') : (card.front || ''));

  const sec = Math.max(0, Math.floor(Number(card.seconds) || 0));
  const ts = card.time_str || formatSeconds(sec);
  const foot = document.createElement('div');
  foot.className = 'flashcard-foot';
  const jump = document.createElement('button');
  jump.type = 'button';
  jump.className = 'inline-ts-btn';
  jump.innerText = `▶ Jump to ${ts}`;
  jump.onclick = (e) => {
    e.stopPropagation();
    seekToMoment(sec);
  };
  foot.appendChild(jump);

  cardEl.append(cat, body, foot);
  container.appendChild(cardEl);

  const nav = document.createElement('div');
  nav.className = 'flashcard-nav';
  const prevBtn = document.createElement('button');
  prevBtn.type = 'button';
  prevBtn.className = 'notes-action-btn';
  prevBtn.disabled = currentCardIndex === 0;
  prevBtn.innerText = '← Prev';
  prevBtn.onclick = () => { currentCardIndex--; currentCardFlipped = false; renderFlashcards(data); };

  const flipBtn = document.createElement('button');
  flipBtn.type = 'button';
  flipBtn.className = 'notes-action-btn primary';
  flipBtn.innerText = currentCardFlipped ? 'Show Prompt' : 'Flip Card';
  flipBtn.onclick = flip;

  const nextBtn = document.createElement('button');
  nextBtn.type = 'button';
  nextBtn.className = 'notes-action-btn';
  nextBtn.disabled = currentCardIndex >= cards.length - 1;
  nextBtn.innerText = 'Next →';
  nextBtn.onclick = () => { currentCardIndex++; currentCardFlipped = false; renderFlashcards(data); };

  nav.append(prevBtn, flipBtn, nextBtn);
  container.appendChild(nav);
  renderMathSafely(cardEl);
}

// =========================================================================
// 9. TAB SWITCHING & FEATURED LECTURES MODAL
// =========================================================================
function switchTab(tabName) {
  document.querySelectorAll('.tab-button').forEach(b => {
    b.classList.remove('active');
    b.setAttribute('aria-selected', 'false');
  });
  document.querySelectorAll('.tab-body').forEach(v => v.classList.remove('active'));

  const btn = document.getElementById(`tab-${tabName}-btn`);
  const view = document.getElementById(`view-${tabName}`);
  if (btn) {
    btn.classList.add('active');
    if (btn.getAttribute('role') === 'tab') btn.setAttribute('aria-selected', 'true');
  }
  if (view) view.classList.add('active');

  if (tabName === 'notes' && currentVideoId && !getActiveCachedNotes()) {
    loadStudyNotes(currentNotesStyle, currentNotesLanguage);
  } else if (tabName === 'quiz' && currentVideoId && !cachedQuizData) {
    loadQuiz(false);
  } else if (tabName === 'flashcards' && currentVideoId && !cachedFlashcardsData) {
    loadFlashcards(false);
  }
}

async function openLibraryModal() {
  const modal = document.getElementById('library-modal');
  const list = document.getElementById('sample-lectures-list');
  if (!modal || !list) return;
  modal.style.display = 'flex';
  list.innerHTML = '<div class="empty-inline-state"><div class="inline-spinner"></div><div>Loading featured lectures...</div></div>';

  try {
    const resp = await fetchWithRetry('/api/sample-lectures', {}, {
      retries: 1,
      timeoutMs: 18000,
      onRetry: () => {
        list.innerHTML = '<div class="empty-inline-state"><div class="inline-spinner"></div><div>Waking server — retrying...</div></div>';
      }
    });
    if (!resp.ok) throw new Error(await parseErrorDetail(resp, 'Failed to load samples'));
    const lectures = await resp.json();
    if (!Array.isArray(lectures) || lectures.length === 0) {
      list.innerHTML = '<div class="empty-inline-state">No featured lectures available.</div>';
      return;
    }

    list.innerHTML = '';
    lectures.forEach(l => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'sample-row';
      row.innerHTML = `
        <div style="text-align:left;">
          <div style="font-weight:600; font-size:13px; color:var(--text-1);">${escapeHtml(l.title)}</div>
          <div style="font-size:11.5px; color:var(--text-3); margin-top:2px;">${escapeHtml(l.instructor)} • ${escapeHtml(l.duration)}</div>
        </div>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color:var(--accent); flex-shrink:0;"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
      `;
      row.onclick = () => selectSampleLecture(l.id);
      list.appendChild(row);
    });
  } catch (err) {
    list.innerHTML = '';
    const box = document.createElement('div');
    box.className = 'empty-inline-state';
    box.innerHTML = `<div style="margin-bottom:8px; color:#f87171;">Failed to load samples</div><div style="font-size:12px; color:var(--text-3); margin-bottom:10px;">${escapeHtml(err.message)}</div>`;
    const retry = document.createElement('button');
    retry.type = 'button';
    retry.className = 'notes-action-btn';
    retry.innerText = 'Retry';
    retry.onclick = () => openLibraryModal();
    box.appendChild(retry);
    list.appendChild(box);
  }
}

function closeLibraryModal() {
  const modal = document.getElementById('library-modal');
  if (modal) modal.style.display = 'none';
}

function selectSampleLecture(vidId) {
  closeLibraryModal();
  selectSampleAndOpen(vidId);
}

// =========================================================================
// 10. GLOBAL LISTENERS & BOOTSTRAP
// =========================================================================
document.addEventListener('click', (e) => {
  // Delegated inline timestamp jump buttons (from RAG & Clean Tech Markdown)
  const tsBtn = e.target.closest('[data-seek]');
  if (tsBtn) {
    e.preventDefault();
    seekToMoment(Number(tsBtn.getAttribute('data-seek')) || 0);
    return;
  }

  const wrapper = document.querySelector('.search-input-wrapper');
  if (wrapper && !wrapper.contains(e.target)) {
    closeSuggestions();
  }

  const langMenu = document.getElementById('lang-dropdown-menu');
  if (langMenu && langMenu.style.display !== 'none' && !e.target.closest('#btn-lang-selector') && !e.target.closest('#lang-dropdown-menu')) {
    closeLangDropdown();
  }
});

document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') {
    const modal = document.getElementById('library-modal');
    if (modal && modal.style.display !== 'none') {
      closeLibraryModal();
    }
    closeLangDropdown();
    closeSuggestions();
  }
});

window.onload = () => {
  showLandingView();
  fetchSupportedLanguages();
};
