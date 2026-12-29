    // =========================================================================
    // STATE & NAVIGATION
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
    let cachedNotesMarkdown = "";
    let cachedNotesByStyle = { detailed: null, asis: null, short: null };
    let currentNotesLanguage = 'en'; // DEFAULT IS ENGLISH if none selected
    let cachedNotesByLang = {};      // key: `${style}_${lang}`
    let currentNotesStyle = 'detailed';
    let currentNotesView = 'paper';
    let isGeneratingNotes = false;

    // Landing Mode: YouTube URL vs Offline File
    function switchLandingMode(mode) {
      const tabUrl = document.getElementById('landing-tab-url');
      const tabFile = document.getElementById('landing-tab-file');
      const boxUrl = document.getElementById('landing-url-box');
      const boxFile = document.getElementById('landing-file-box');
      const strip = document.getElementById('landing-samples-strip');

      if (mode === 'url') {
        if (tabUrl) tabUrl.classList.add('active');
        if (tabFile) tabFile.classList.remove('active');
        if (boxUrl) boxUrl.style.display = 'flex';
        if (boxFile) boxFile.style.display = 'none';
        if (strip) strip.style.display = 'flex';
      } else {
        if (tabUrl) tabUrl.classList.remove('active');
        if (tabFile) tabFile.classList.add('active');
        if (boxUrl) boxUrl.style.display = 'none';
        if (boxFile) boxFile.style.display = 'flex';
        if (strip) strip.style.display = 'none';
      }
    }

    // View Switching: Landing vs Workspace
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

      // Resume banner if user previously indexed a lecture
      const banner = document.getElementById('active-session-banner');
      const bannerText = document.getElementById('active-banner-text');
      if (banner && isVideoLoaded) {
        banner.style.display = 'inline-flex';
        const title = activeMetadata.title || `Video (${currentVideoId})`;
        bannerText.innerText = `Continue watching: ${title.length > 55 ? title.slice(0, 55) + '...' : title}`;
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
      const match = clean.match(/(?:v=|\/v\/|embed\/|youtu\.be\/|\/embed\/|\/watch\?v=|\&v=)([a-zA-Z0-9_-]{11})/);
      if (match) return match[1];
      const shorts = clean.match(/youtube\.com\/shorts\/([a-zA-Z0-9_-]{11})/);
      if (shorts) return shorts[1];
      return null;
    }

    function loadVideoImmediately(vidId) {
      if (!vidId) return;
      currentVideoId = vidId;
      currentResourceType = 'youtube';
      activeFileUrl = '';

      // Reset notes state for new video
      cachedNotesByStyle = { detailed: null, asis: null, short: null };
      cachedNotesMarkdown = "";
      const paperCont = document.getElementById('notes-paper-container');
      const techCont = document.getElementById('notes-tech-container');
      if (paperCont) {
        paperCont.innerHTML = `
          <div style="padding: 40px 20px; text-align: center; color: var(--text-3);">
            <div style="margin-bottom: 8px; font-weight: 500; color: var(--text-2);">Ready to generate lecture notes</div>
            <div style="font-size: 12px;">Choose a style above to generate handwritten or markdown notes.</div>
          </div>
        `;
      }
      if (techCont) techCont.innerHTML = '';

      const playerInner = document.getElementById('player-box-inner');
      if (!playerInner) return;

      // Render high-performance direct YouTube iframe (Zero-second lag, impossible to black-screen)
      playerInner.innerHTML = `
        <iframe 
          id="yt-embed-player"
          src="https://www.youtube.com/embed/${encodeURIComponent(vidId)}?enablejsapi=1&autoplay=1&rel=0&modestbranding=1" 
          frameborder="0" 
          allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" 
          allowfullscreen
          style="position:absolute; top:0; left:0; width:100%; height:100%; border:0;"
        ></iframe>
      `;

      bindYTPlayerWrapper('yt-embed-player');
      startTimeTracking();
    }

    function renderResourcePlayer(type, fileUrl, meta) {
      const playerInner = document.getElementById('player-box-inner');
      if (!playerInner) return;

      if (type === 'pdf') {
        playerInner.innerHTML = `
          <iframe 
            id="pdf-viewer-frame" 
            src="${escapeHtml(fileUrl)}#page=1" 
            style="position:absolute; top:0; left:0; width:100%; height:100%; border:none; background:#242424;"
          ></iframe>
        `;
      } else if (type === 'media') {
        const isVideo = meta.media_type === 'video';
        if (isVideo) {
          playerInner.innerHTML = `
            <video 
              id="local-media-player" 
              controls 
              autoplay 
              style="position:absolute; top:0; left:0; width:100%; height:100%; object-fit:contain; background:#000;"
            >
              <source src="${escapeHtml(fileUrl)}">
            </video>
          `;
        } else {
          playerInner.innerHTML = `
            <div style="position:absolute; top:0; left:0; width:100%; height:100%; display:flex; flex-direction:column; align-items:center; justify-content:center; background:#1e1e1e; padding:24px;">
              <div style="font-size:42px; margin-bottom:12px;">🎙️</div>
              <div style="font-weight:600; font-size:14.5px; color:var(--text-1); margin-bottom:16px; text-align:center;">${escapeHtml(meta.title || "Audio Lecture")}</div>
              <audio id="local-media-player" controls autoplay style="width:100%; max-width:440px;">
                <source src="${escapeHtml(fileUrl)}">
              </audio>
            </div>
          `;
        }

        const localPlayer = document.getElementById('local-media-player');
        if (localPlayer) {
          localPlayer.ontimeupdate = () => {
            const cur = localPlayer.currentTime;
            highlightActiveTranscript(cur);
            updateActiveChapterPill(cur);
          };
        }
      }
    }

    async function handleLectureFileUpload(file) {
      if (!file) return;

      const validExts = ['.pdf', '.mp3', '.wav', '.m4a', '.mp4', '.mkv', '.webm', '.aac', '.flac', '.ogg'];
      const ext = file.name.substring(file.name.lastIndexOf('.')).toLowerCase();
      if (!validExts.includes(ext)) {
        showToast(`Unsupported format: ${ext}. Please use PDF, MP4, or MP3.`);
        return;
      }

      // Show upload progress indicator
      const progressBox = document.getElementById('landing-upload-progress');
      const statusText = document.getElementById('upload-status-text');
      if (progressBox) progressBox.style.display = 'block';
      if (statusText) statusText.innerText = `Processing ${file.name} (Extracting slides/audio)...`;

      const fd = new FormData();
      fd.append('file', file);

      try {
        const resp = await fetch('/api/upload-file', {
          method: 'POST',
          body: fd
        });
        const data = await resp.json();
        if (!resp.ok) {
          throw new Error(data.detail || "Upload processing failed");
        }

        if (progressBox) progressBox.style.display = 'none';

        // Switch to workspace view
        showWorkspaceView();

        // Save session state
        currentVideoId = data.video_id;
        activeFileUrl = data.file_url;
        activeMetadata = data.metadata || {};
        activeSegments = data.segments || [];
        activeChapters = data.chapters || [];
        activeSuggestions = data.suggestions || [];
        currentResourceType = activeMetadata.type === 'pdf' ? 'pdf' : (activeMetadata.type === 'media' ? 'media' : 'youtube');
        isVideoLoaded = true;

        // Reset notes cache
        cachedNotesByStyle = { detailed: null, asis: null, short: null };
        cachedNotesMarkdown = "";
        const paperCont = document.getElementById('notes-paper-container');
        const techCont = document.getElementById('notes-tech-container');
        if (paperCont) {
          paperCont.innerHTML = `
            <div style="padding: 40px 20px; text-align: center; color: var(--text-3);">
              <div style="margin-bottom: 8px; font-weight: 500; color: var(--text-2);">Ready to generate lecture notes</div>
              <div style="font-size: 12px;">Choose a style above to generate handwritten or markdown notes.</div>
            </div>
          `;
        }
        if (techCont) techCont.innerHTML = '';

        // Render player or PDF iframe
        renderResourcePlayer(currentResourceType, activeFileUrl, activeMetadata);

        // Update display titles
        document.getElementById('display-title').innerText = activeMetadata.title || file.name;
        document.getElementById('display-author').innerText = activeMetadata.author || "Uploaded Lecture";
        document.getElementById('display-chunk-stat').innerText = `${activeSegments.length} items`;
        const chStat = document.getElementById('chapter-count-stat');
        if (chStat) chStat.innerText = `${activeChapters.length} sections`;
        const statPill = document.getElementById('index-stat');
        if (statPill) statPill.innerText = "Ready";

        // Render Chapters & Transcript
        renderChaptersStrip(activeChapters);
        renderTranscript(activeSegments);

        // Render Topic Pills & Suggestions
        renderTopicPills(activeChapters, activeSuggestions);
        renderExampleQueries(activeSuggestions);

        showToast(`Loaded ${file.name} successfully!`);
      } catch (err) {
        if (progressBox) progressBox.style.display = 'none';
        showToast(`Error: ${err.message}`);
      }
    }

    function bindYTPlayerWrapper(iframeId) {
      if (window.YT && window.YT.Player) {
        try {
          if (ytPlayer && typeof ytPlayer.destroy === 'function') {
            try { ytPlayer.destroy(); } catch(e) {}
          }
          ytPlayer = new YT.Player(iframeId, {
            events: {
              'onReady': onPlayerReady,
              'onStateChange': onPlayerStateChange,
              'onError': onPlayerError
            }
          });
        } catch(e) {
          console.warn("YouTube API bind notice:", e);
        }
      }
    }

    function indexFromHero() {
      const input = document.getElementById('hero-url-input');
      const url = (input ? input.value : "").trim();
      if (!url) return;
      
      const navInput = document.getElementById('video-url-input');
      if (navInput) navInput.value = url;
      
      const vidId = extractClientYoutubeId(url);
      if (vidId) {
        showWorkspaceView();
        loadVideoImmediately(vidId);

        // Instantly reset old data so previous video state doesn't persist
        activeSegments = [];
        activeChapters = [];
        activeSuggestions = [];

        document.getElementById('display-title').innerText = "Loading lecture...";
        document.getElementById('display-author').innerText = "";
        document.getElementById('display-chunk-stat').innerText = "Indexing...";
        const chStat = document.getElementById('chapter-count-stat');
        if (chStat) chStat.innerText = "";
        const statPill = document.getElementById('index-stat');
        if (statPill) statPill.innerText = "Indexing...";

        const chStrip = document.getElementById('chapters-strip');
        if (chStrip) chStrip.innerHTML = '<div style="font-size:12px; color:var(--text-3); padding:8px 4px;">Analyzing chapters...</div>';

        document.getElementById('transcript-feed').innerHTML = `
          <div style="padding: 32px 20px; text-align: center; color: var(--text-3); font-size: 13px;">
            <div style="color: var(--text-1); font-weight: 500; margin-bottom: 6px;">Loading transcript...</div>
            <div style="color: var(--text-3); font-size: 12px;">Video playback starts instantly above.</div>
          </div>
        `;

        const pBar = document.getElementById('topic-pills-bar');
        if (pBar) pBar.innerHTML = '';
        renderExampleQueries([]);

        // Fast parallel prefetch of suggestions
        fetch(`/api/suggestions?video_id=${vidId}`)
          .then(r => r.json())
          .then(data => {
            if (data.suggestions && data.suggestions.length > 0 && currentVideoId === vidId) {
              activeSuggestions = data.suggestions;
              renderTopicPills(activeChapters, activeSuggestions);
              renderExampleQueries(activeSuggestions);
            }
          })
          .catch(() => {});
      } else {
        showWorkspaceView();
      }

      indexCurrentVideo();
    }

    function selectSampleAndOpen(vidId) {
      const url = `https://www.youtube.com/watch?v=${vidId}`;
      const heroIn = document.getElementById('hero-url-input');
      const navIn = document.getElementById('video-url-input');
      if (heroIn) heroIn.value = url;
      if (navIn) navIn.value = url;
      showWorkspaceView();
      loadVideoImmediately(vidId);
      indexCurrentVideo();
    }

    // Clean, robust markdown formatter (Zero external dependencies)
    function renderMarkdownSafe(text) {
      if (!text) return "";
      let html = escapeHtml(text);
      html = html.replace(/\*\*(.*?)\*\*/g, '<strong style="color:#fff;">$1</strong>');
      html = html.replace(/\*(.*?)\*/g, '<em>$1</em>');
      html = html.replace(/`([^`]+)`/g, '<code style="background:var(--bg-subtle);padding:2px 5px;border-radius:3px;font-family:var(--font-mono);font-size:11.5px;color:var(--accent);">$1</code>');
      html = html.replace(/^&gt;\s*(.*?)$/gm, '<blockquote style="border-left:2px solid var(--accent);padding-left:10px;margin:6px 0;color:var(--text-2);">$1</blockquote>');
      html = html.replace(/\n\n+/g, '</p><p style="margin-top:8px;">');
      html = html.replace(/\n/g, '<br>');
      return `<p>${html}</p>`;
    }

    // =========================================================================
    // 1. YOUTUBE IFRAME INITIALIZATION
    // =========================================================================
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
      if (event.data === YT.PlayerState.PLAYING) {
        startTimeTracking();
      }
    }

    function onPlayerError(event) {
      console.warn("YouTube Player Event Code:", event.data);
      if (event.data === 150 || event.data === 101) {
        showToast("Video restricted by owner. Click 'YouTube' to watch externally.");
      }
    }

    // Jump in player (Handles YouTube, Local Media, and PDF Slides)
    function seekToMoment(seconds) {
      if (currentResourceType === 'pdf') {
        const pageNum = Math.max(1, Math.floor(seconds));
        const pdfFrame = document.getElementById('pdf-viewer-frame');
        if (pdfFrame && activeFileUrl) {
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
          localPlayer.currentTime = seconds;
          localPlayer.play().catch(() => {});
          highlightActiveTranscript(seconds);
          updateActiveChapterPill(seconds);
          showToast(`Jumped to ${formatSeconds(seconds)}`);
        }
        return;
      }

      const sec = Math.max(0, parseFloat(seconds) || 0);
      let handled = false;

      if (ytPlayer && typeof ytPlayer.seekTo === 'function') {
        try {
          ytPlayer.seekTo(sec, true);
          ytPlayer.playVideo();
          handled = true;
        } catch (err) {}
      }

      if (!handled) {
        const iframe = document.getElementById('yt-embed-player');
        if (iframe && iframe.contentWindow) {
          try {
            iframe.contentWindow.postMessage(JSON.stringify({
              event: 'command',
              func: 'seekTo',
              args: [sec, true]
            }), '*');
            iframe.contentWindow.postMessage(JSON.stringify({
              event: 'command',
              func: 'playVideo',
              args: []
            }), '*');
          } catch(e) {}
        }
      }

      highlightActiveTranscript(sec);
      updateActiveChapterPill(sec);
    }

    // Listen to postMessage info delivery directly from YouTube iframe
    window.addEventListener('message', (event) => {
      try {
        if (typeof event.data === 'string') {
          const data = JSON.parse(event.data);
          if (data.event === 'infoDelivery' && data.info && typeof data.info.currentTime === 'number') {
            const currentSec = data.info.currentTime;
            const durationSec = data.info.duration || 0;
            const timeStat = document.getElementById('display-time-stat');
            if (timeStat && durationSec > 0) {
              timeStat.innerText = `${formatSeconds(currentSec)} / ${formatSeconds(durationSec)}`;
            }
            highlightActiveTranscript(currentSec);
            updateActiveChapterPill(currentSec);
          }
        }
      } catch(e) {}
    });

    function openExternalYouTube(seconds = null) {
      if (currentResourceType !== 'youtube' && activeFileUrl) {
        window.open(activeFileUrl, '_blank');
        return;
      }
      let sec = 0;
      try {
        if (seconds !== null) sec = Math.floor(seconds);
        else if (ytPlayer && typeof ytPlayer.getCurrentTime === 'function') sec = Math.floor(ytPlayer.getCurrentTime());
      } catch(e) {}
      window.open(`https://www.youtube.com/watch?v=${currentVideoId}&t=${sec}s`, '_blank');
    }

    function copyCurrentPlaybackUrl() {
      if (currentResourceType !== 'youtube' && activeFileUrl) {
        const fullUrl = window.location.origin + activeFileUrl;
        navigator.clipboard.writeText(fullUrl).then(() => {
          showToast("Copied lecture file URL");
        });
        return;
      }
      let sec = 0;
      try {
        if (ytPlayer && typeof ytPlayer.getCurrentTime === 'function') sec = Math.floor(ytPlayer.getCurrentTime());
      } catch(e) {}
      const url = `https://www.youtube.com/watch?v=${currentVideoId}&t=${sec}s`;
      navigator.clipboard.writeText(url).then(() => {
        showToast(`Copied timestamp link (${formatSeconds(sec)})`);
      });
    }

    function formatSeconds(total_sec) {
      const secVal = Math.max(0, Math.floor(total_sec || 0));
      const hrs = Math.floor(secVal / 3600);
      const mins = Math.floor((secVal % 3600) / 60);
      const secs = Math.floor(secVal % 60);
      if (hrs > 0) {
        return `${String(hrs).padStart(2, '0')}:${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
      }
      return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
    }

    // =========================================================================
    // 2. VIDEO INGESTION & VECTOR INDEXING
    // =========================================================================
    async function indexCurrentVideo() {
      const input = document.getElementById('video-url-input');
      const url = (input ? input.value : "").trim();
      if (!url) return;

      const vidId = extractClientYoutubeId(url);
      if (vidId && vidId !== currentVideoId) {
        loadVideoImmediately(vidId);

        // Instantly reset old state so previous video data is cleared
        activeSegments = [];
        activeChapters = [];
        activeSuggestions = [];

        document.getElementById('display-title').innerText = "Loading lecture...";
        document.getElementById('display-author').innerText = "";
        document.getElementById('display-chunk-stat').innerText = "Indexing...";
        const chStat = document.getElementById('chapter-count-stat');
        if (chStat) chStat.innerText = "";
        const statPill = document.getElementById('index-stat');
        if (statPill) statPill.innerText = "Indexing...";

        const chStrip = document.getElementById('chapters-strip');
        if (chStrip) chStrip.innerHTML = '<div style="font-size:12px; color:var(--text-3); padding:8px 4px;">Analyzing chapters...</div>';

        document.getElementById('transcript-feed').innerHTML = `
          <div style="padding: 32px 20px; text-align: center; color: var(--text-3); font-size: 13px;">
            <div style="color: var(--text-1); font-weight: 500; margin-bottom: 6px;">Loading transcript...</div>
            <div style="color: var(--text-3); font-size: 12px;">Video playback starts instantly above.</div>
          </div>
        `;

        const pBar = document.getElementById('topic-pills-bar');
        if (pBar) pBar.innerHTML = '';
        renderExampleQueries([]);

        // Prefetch suggestions
        fetch(`/api/suggestions?video_id=${vidId}`)
          .then(r => r.json())
          .then(data => {
            if (data.suggestions && data.suggestions.length > 0 && currentVideoId === vidId) {
              activeSuggestions = data.suggestions;
              renderTopicPills(activeChapters, activeSuggestions);
              renderExampleQueries(activeSuggestions);
            }
          })
          .catch(() => {});
      }

      const btn = document.getElementById('btn-index');
      if (btn) {
        btn.innerText = 'Indexing...';
        btn.disabled = true;
      }
      const statPill = document.getElementById('index-stat');
      if (statPill) statPill.innerText = "Indexing...";

      try {
        const resp = await fetch('/api/index', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: url })
        });
        const data = await resp.json();

        if (data.success) {
          currentVideoId = data.video_id;
          activeSegments = data.segments || [];
          activeChapters = data.chapters || [];
          activeMetadata = data.metadata || {};
          activeSuggestions = data.suggestions || [];

          isVideoLoaded = true;
          showWorkspaceView();
          
          // Ensure player matches current video
          const activeIframe = document.getElementById('yt-embed-player');
          if (!activeIframe || !activeIframe.src.includes(currentVideoId)) {
            loadVideoImmediately(currentVideoId);
          }

          // Update UI
          document.getElementById('display-title').innerText = activeMetadata.title || `Video (${currentVideoId})`;
          document.getElementById('display-author').innerText = activeMetadata.author || "YouTube Creator";
          document.getElementById('display-chunk-stat').innerText = `${activeSegments.length} timestamps`;
          document.getElementById('chapter-count-stat').innerText = `${activeChapters.length} chapters`;
          if (statPill) statPill.innerText = `Ready`;

          renderChapters(activeChapters);
          renderTranscript(activeSegments);
          renderTopicPills(activeChapters, activeSuggestions);
          renderExampleQueries(activeSuggestions);

          showToast(`Ready! ${activeSegments.length} moments indexed.`);
        }
      } catch (err) {
        showToast('Error indexing video: ' + err);
        if (statPill) statPill.innerText = `Ready`;
      } finally {
        if (btn) {
          btn.innerText = 'Open';
          btn.disabled = false;
        }
      }
    }

    // =========================================================================
    // 3. CHAPTERS & TRANSCRIPT RENDERING
    // =========================================================================
    function renderChapters(chapters) {
      const container = document.getElementById('chapters-strip');
      container.innerHTML = '';
      chapters.forEach((chap, idx) => {
        const chip = document.createElement('div');
        chip.className = `chapter-item ${idx === 0 ? 'active' : ''}`;
        chip.dataset.start = chap.start_sec;
        chip.dataset.end = chap.end_sec;
        chip.innerHTML = `
          <span class="chapter-time">${escapeHtml(chap.time_str)}</span>
          <span>${escapeHtml(chap.title)}</span>
        `;
        chip.onclick = () => seekToMoment(chap.start_sec);
        container.appendChild(chip);
      });
    }

    function renderTranscript(segments) {
      const container = document.getElementById('transcript-feed');
      container.innerHTML = '';

      segments.forEach((seg, idx) => {
        const row = document.createElement('div');
        row.className = 'transcript-row-item';
        row.id = `trans-row-${idx}`;
        row.dataset.start = seg.start_sec;
        row.dataset.end = seg.end_sec;
        row.dataset.text = (seg.text || '').toLowerCase();

        row.innerHTML = `
          <span class="row-timestamp">${escapeHtml(seg.time_str)}</span>
          <span>${escapeHtml(seg.text)}</span>
        `;
        row.onclick = () => seekToMoment(seg.start_sec);
        container.appendChild(row);
      });
    }

    function filterTranscript(term) {
      const query = (term || '').trim().toLowerCase();
      const container = document.getElementById('transcript-feed');
      const oldBridge = document.getElementById('transcript-search-bridge');
      if (oldBridge) oldBridge.remove();

      let visibleCount = 0;
      document.querySelectorAll('.transcript-row-item').forEach(row => {
        if (!query || row.dataset.text.includes(query)) {
          row.style.display = 'flex';
          visibleCount++;
        } else {
          row.style.display = 'none';
        }
      });

      // Bridge to Search when user filters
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
        bridge.onclick = () => {
          quickAsk(term);
        };
        container.prepend(bridge);
      }
    }

    function toggleAutoScroll() {
      autoScrollEnabled = !autoScrollEnabled;
      const btn = document.getElementById('btn-autoscroll');
      btn.style.color = autoScrollEnabled ? 'var(--accent)' : 'var(--text-3)';
      showToast(`Auto-scroll ${autoScrollEnabled ? 'enabled' : 'disabled'}`);
    }

    // =========================================================================
    // 4. SYNCHRONIZED TIME TRACKER
    // =========================================================================
    function startTimeTracking() {
      if (timeUpdateInterval) clearInterval(timeUpdateInterval);
      timeUpdateInterval = setInterval(() => {
        try {
          if (!ytPlayer || typeof ytPlayer.getCurrentTime !== 'function') return;
          const currentSec = ytPlayer.getCurrentTime();
          if (typeof currentSec !== 'number' || isNaN(currentSec)) return;

          const durationSec = (ytPlayer.getDuration && typeof ytPlayer.getDuration === 'function') ? ytPlayer.getDuration() : 1261;

          const timeStat = document.getElementById('display-time-stat');
          if (timeStat) {
            timeStat.innerText = `${formatSeconds(currentSec)} / ${formatSeconds(durationSec)}`;
          }

          highlightActiveTranscript(currentSec);
          updateActiveChapterPill(currentSec);
        } catch(e) {}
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
    // 5. SEARCH, AUTOCOMPLETE & CONCEPT Q&A
    // =========================================================================
    function handleQueryInput(val) {
      const q = (val || "").trim().toLowerCase();
      const popover = document.getElementById("autocomplete-popover");
      selectedSuggestionIndex = -1;

      if (!q) {
        showDefaultSuggestions();
        return;
      }

      currentFilteredSuggestions = filterSuggestions(q);
      if (currentFilteredSuggestions.length === 0) {
        popover.style.display = "none";
        return;
      }

      renderSuggestionsList(currentFilteredSuggestions, q);
      popover.style.display = "flex";
    }

    function handleQueryFocus() {
      const input = document.getElementById("query-input");
      const val = (input ? input.value : "").trim();
      if (!val) {
        showDefaultSuggestions();
      } else {
        handleQueryInput(val);
      }
    }

    function showDefaultSuggestions() {
      const popover = document.getElementById("autocomplete-popover");
      if (!popover) return;
      const title = document.getElementById("popover-title");
      if (title) title.innerText = "Suggested searches";

      if (activeSuggestions && activeSuggestions.length > 0) {
        currentFilteredSuggestions = activeSuggestions.slice(0, 8);
      } else {
        const dyn = [];
        if (activeChapters && activeChapters.length > 0) {
          activeChapters.slice(0, 6).forEach(c => {
            if (c.title && !c.title.startsWith("Topic Section")) {
              dyn.push(`Where is ${c.title} explained?`);
            }
          });
        }
        const titleText = (document.getElementById('display-title') ? document.getElementById('display-title').innerText : "").trim();
        if (titleText && !titleText.includes("Loading") && !titleText.includes("Lecture Video")) {
          const clean = titleText.replace(/^(?:L\d+[\.\s:]*|Lecture\s*\d+[\.\s:]*)/i, '').split('|')[0].trim();
          if (clean) {
            dyn.push(`What is ${clean}?`);
            dyn.push(`How does ${clean} work?`);
            dyn.push(`Key concepts in ${clean}`);
          }
        }
        currentFilteredSuggestions = dyn.length > 0 ? dyn.slice(0, 8) : [
          "What are the core concepts covered?",
          "Where is the code walkthrough?",
          "Time and space complexity",
          "Summary of this lecture"
        ];
      }

      renderSuggestionsList(currentFilteredSuggestions, "");
      popover.style.display = "flex";
    }

    function filterSuggestions(query) {
      let pool = activeSuggestions;
      if (!pool || pool.length === 0) {
        const dyn = [];
        if (activeChapters && activeChapters.length > 0) {
          activeChapters.forEach(c => {
            if (c.title && !c.title.startsWith("Topic Section")) {
              dyn.push(c.title);
              dyn.push(`Where is ${c.title} explained?`);
            }
          });
        }
        const titleText = (document.getElementById('display-title') ? document.getElementById('display-title').innerText : "").trim();
        if (titleText && !titleText.includes("Loading") && !titleText.includes("Lecture Video")) {
          const clean = titleText.replace(/^(?:L\d+[\.\s:]*|Lecture\s*\d+[\.\s:]*)/i, '').split('|')[0].trim();
          if (clean) {
            dyn.push(clean);
            dyn.push(`What is ${clean}?`);
            dyn.push(`How does ${clean} work?`);
          }
        }
        pool = dyn;
      }
      if (!pool || pool.length === 0) return [];

      const q = query.toLowerCase();
      const prefix = pool.filter(s => s.toLowerCase().startsWith(q));
      const sub = pool.filter(s => !s.toLowerCase().startsWith(q) && s.toLowerCase().includes(q));
      const words = q.split(" ").filter(w => w.length > 2);
      const keyword = pool.filter(s => {
        if (prefix.includes(s) || sub.includes(s)) return false;
        return words.some(w => s.toLowerCase().includes(w));
      });

      return [...prefix, ...sub, ...keyword].slice(0, 8);
    }

    function renderSuggestionsList(items, query) {
      const list = document.getElementById("autocomplete-list");
      if (!list) return;
      list.innerHTML = "";

      items.forEach((item, idx) => {
        const div = document.createElement("div");
        div.className = "popover-item";
        div.dataset.index = idx;

        let textHtml = escapeHtml(item);
        if (query) {
          const regex = new RegExp(`(${escapeRegex(query)})`, "gi");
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

        div.onmousedown = (e) => {
          e.preventDefault();
          selectSuggestion(item);
        };

        div.onmouseenter = () => {
          highlightSuggestionIndex(idx, false);
        };

        list.appendChild(div);
      });
    }

    function handleQueryKeydown(e) {
      const popover = document.getElementById("autocomplete-popover");
      const isVisible = popover && popover.style.display !== "none";

      if (e.key === "ArrowDown") {
        if (!isVisible) {
          showDefaultSuggestions();
          return;
        }
        e.preventDefault();
        highlightSuggestionIndex(selectedSuggestionIndex + 1, true);
      } else if (e.key === "ArrowUp") {
        if (!isVisible) return;
        e.preventDefault();
        highlightSuggestionIndex(selectedSuggestionIndex - 1, true);
      } else if (e.key === "Enter") {
        if (isVisible && selectedSuggestionIndex >= 0 && selectedSuggestionIndex < currentFilteredSuggestions.length) {
          e.preventDefault();
          selectSuggestion(currentFilteredSuggestions[selectedSuggestionIndex]);
        } else {
          closeSuggestions();
          sendSearchQuery();
        }
      } else if (e.key === "Escape") {
        closeSuggestions();
      }
    }

    function highlightSuggestionIndex(idx, updateInput = false) {
      const items = document.querySelectorAll(".popover-item");
      if (items.length === 0) return;

      if (idx < 0) idx = items.length - 1;
      if (idx >= items.length) idx = 0;

      selectedSuggestionIndex = idx;
      items.forEach((it, i) => {
        if (i === idx) {
          it.classList.add("active-item");
          it.scrollIntoView({ block: "nearest" });
          if (updateInput && currentFilteredSuggestions[idx]) {
            document.getElementById("query-input").value = currentFilteredSuggestions[idx];
          }
        } else {
          it.classList.remove("active-item");
        }
      });
    }

    function selectSuggestion(item) {
      document.getElementById("query-input").value = item;
      closeSuggestions();
      sendSearchQuery();
    }

    function closeSuggestions() {
      const popover = document.getElementById("autocomplete-popover");
      if (popover) popover.style.display = "none";
      selectedSuggestionIndex = -1;
    }

    function escapeRegex(str) {
      return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    }

    // Close popover when clicking anywhere outside
    document.addEventListener("click", (e) => {
      const wrapper = document.querySelector(".search-input-wrapper");
      if (wrapper && !wrapper.contains(e.target)) {
        closeSuggestions();
      }
    });

    function renderTopicPills(chapters, suggestions) {
      const bar = document.getElementById('topic-pills-bar');
      if (!bar) return;
      bar.innerHTML = '';

      const topics = [];
      (chapters || []).forEach(c => {
        const t = (c.title || '').split(':')[0].trim();
        if (t && t.length < 32 && !t.startsWith("Topic Section") && !topics.includes(t)) {
          topics.push(t);
        }
      });

      // Supplement with short topic concepts from suggestions if needed
      if (topics.length < 6 && suggestions) {
        suggestions.forEach(s => {
          if (!s.includes('?') && s.length < 28 && !topics.includes(s)) {
            topics.push(s);
          }
        });
      }

      topics.slice(0, 6).forEach(topic => {
        const pill = document.createElement('div');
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
        const titleText = (document.getElementById('display-title') ? document.getElementById('display-title').innerText : "").trim();
        if (titleText && !titleText.includes("Loading") && !titleText.includes("Lecture Video")) {
          const clean = titleText.replace(/^(?:L\d+[\.\s:]*|Lecture\s*\d+[\.\s:]*)/i, '').split('|')[0].trim();
          items = [
            `What is ${clean}?`,
            `How does ${clean} work?`,
            `Where is ${clean} explained?`
          ];
        } else {
          items = [
            'What are the core concepts covered in this video?',
            'Where is the step-by-step walkthrough?',
            'Summary and key takeaways'
          ];
        }
      }

      box.innerHTML = items.map(q => `
        <div class="example-query-btn" data-q="${escapeHtml(q)}" onclick="quickAsk(this.dataset.q)">
          <span>${escapeHtml(q)}</span>
          <span style="color:var(--text-3);">↗</span>
        </div>
      `).join('');
    }

    async function sendSearchQuery() {
      const input = document.getElementById('query-input');
      const query = input.value.trim();
      if (!query) return;

      closeSuggestions();

      // Hide empty state if visible
      const emptyState = document.getElementById('chat-empty-state');
      if (emptyState) emptyState.style.display = 'none';

      appendUserBubble(query);
      input.value = '';

      const btn = document.getElementById('btn-ask');
      btn.disabled = true;

      try {
        const resp = await fetch('/api/search', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ video_id: currentVideoId, query: query })
        });
        const data = await resp.json();
        appendAiBubble(data);
      } catch (err) {
        appendAiBubble({
          answer: 'Unable to retrieve answer: ' + err,
          primary_timestamp: '00:00',
          primary_seconds: 0,
          citations: []
        });
      } finally {
        btn.disabled = false;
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
      const wrapper = document.createElement('div');
      wrapper.className = 'chat-message-group';
      wrapper.innerHTML = `<div class="user-msg">${escapeHtml(text)}</div>`;
      stream.appendChild(wrapper);
      stream.scrollTop = stream.scrollHeight;
    }

    function appendAiBubble(data) {
      const stream = document.getElementById('chat-stream');
      const wrapper = document.createElement('div');
      wrapper.className = 'chat-message-group';

      const sec = Math.floor(data.primary_seconds || 0);
      const isYt = currentResourceType === 'youtube';
      const directUrl = isYt ? `https://www.youtube.com/watch?v=${currentVideoId}&t=${sec}s` : (activeFileUrl || '#');

      const formattedAnswer = renderMarkdownSafe(data.answer || "");

      wrapper.innerHTML = `
        <div class="ai-msg">
          <div>${formattedAnswer}</div>

          <div class="ai-timestamp-box">
            <span style="font-family:var(--font-mono); font-size:11.5px; color:var(--text-2);">
              At <strong style="color:var(--accent);">${escapeHtml(data.primary_timestamp)}</strong>
            </span>

            <div style="display:flex; gap:6px;">
              <button class="timestamp-btn-seek" onclick="seekToMoment(${data.primary_seconds})">
                <svg width="10" height="10" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
                <span>Jump to ${data.primary_timestamp}</span>
              </button>
              <a href="${directUrl}" target="_blank" class="btn-action">
                <span>${isYt ? 'YouTube ↗' : 'View File ↗'}</span>
              </a>
              <button class="btn-action" onclick="navigator.clipboard.writeText('${directUrl}'); showToast('Copied link');">
                <span>Copy</span>
              </button>
            </div>
          </div>
        </div>
      `;

      stream.appendChild(wrapper);
      stream.scrollTop = stream.scrollHeight;
    }

    // =========================================================================
    // 6. STUDY NOTES & HANDWRITTEN NOTEBOOK
    // =========================================================================
    function switchNotesStyle(style) {
      if (!style) style = 'detailed';
      currentNotesStyle = style;

      document.querySelectorAll('.notes-style-pill').forEach(p => p.classList.remove('active'));
      const pill = document.getElementById(`pill-style-${style}`);
      if (pill) pill.classList.add('active');

      const cacheKey = `${style}_${currentNotesLanguage || 'en'}`;
      if (cachedNotesByLang[cacheKey]) {
        renderCurrentNotes(cachedNotesByLang[cacheKey]);
      } else {
        loadStudyNotes(style, currentNotesLanguage || 'en');
      }
    }

    function switchNotesView(view) {
      currentNotesView = view;
      const btnPaper = document.getElementById('btn-view-paper');
      const btnTech = document.getElementById('btn-view-tech');
      const paperCont = document.getElementById('notes-paper-container');
      const techCont = document.getElementById('notes-tech-container');

      if (view === 'paper') {
        if (btnPaper) btnPaper.classList.add('active');
        if (btnTech) btnTech.classList.remove('active');
        if (paperCont) paperCont.style.display = 'block';
        if (techCont) techCont.style.display = 'none';
      } else {
        if (btnPaper) btnPaper.classList.remove('active');
        if (btnTech) btnTech.classList.add('active');
        if (paperCont) paperCont.style.display = 'none';
        if (techCont) techCont.style.display = 'block';
      }
    }

    function formatHandwrittenText(str) {
      if (!str) return '';
      let escaped = escapeHtml(String(str));
      // Convert markdown **text** to <mark>text</mark> yellow highlighter
      return escaped.replace(/\*\*(.+?)\*\*/g, '<mark>$1</mark>');
    }

    function renderCurrentNotes(data) {
      if (!data) return;
      const paperCont = document.getElementById('notes-paper-container');
      const techCont = document.getElementById('notes-tech-container');

      const title = data.title || "Lecture Notes";
      const summary = data.summary || "";
      const sections = data.sections || [];

      // 1. Render Notebook Paper
      if (paperCont) {
        let sectionsHtml = "";
        sections.forEach((sec, idx) => {
          const timeBadge = sec.time_str || formatSeconds(sec.start || 0);
          const startSec = Math.floor(sec.start || 0);

          let boxHtml = "";
          if (sec.box) {
            boxHtml = `<div class="box">${formatHandwrittenText(sec.box)}</div>`;
          }

          let pointsHtml = "";
          (sec.points || []).forEach(p => {
            const pStr = String(p).trim();
            const isSubStep = pStr.startsWith("↳") || pStr.startsWith("->");
            const cleanP = pStr.replace(/^[↳\->\s]+/, '');
            if (isSubStep) {
              pointsHtml += `
                <li class="sub-step">
                  <span class="bullet-sym">↳</span>
                  <span>${formatHandwrittenText(cleanP)}</span>
                </li>
              `;
            } else {
              pointsHtml += `
                <li>
                  <span class="bullet-sym">-</span>
                  <span>${formatHandwrittenText(cleanP)}</span>
                </li>
              `;
            }
          });

          sectionsHtml += `
            <section>
              <a class="mark-time" onclick="seekToMoment(${startSec}); return false;" title="Jump video to ${timeBadge}">${timeBadge}</a>
              <h3>${escapeHtml(sec.heading || `Section ${idx + 1}`)}</h3>
              ${boxHtml}
              <ul>
                ${pointsHtml}
              </ul>
            </section>
          `;
        });

        paperCont.innerHTML = `
          <article class="paper">
            <h2>${escapeHtml(title)}</h2>
            ${summary ? `<p class="sum">${escapeHtml(summary)}</p>` : ''}
            ${sectionsHtml}
          </article>
        `;
      }

      // 2. Render Clean Tech Markdown
      if (techCont) {
        techCont.innerHTML = renderMarkdownSafe(data.markdown || "");
        renderMathSafely(techCont);
        if (paperCont) renderMathSafely(paperCont);
      }
    }

    async function loadStudyNotes(style = currentNotesStyle, lang = currentNotesLanguage) {
      if (!currentVideoId) {
        showToast("Load a video first to create notes");
        return;
      }
      if (isGeneratingNotes) return;
      isGeneratingNotes = true;

      // Default language is 'en' (English) if none selected
      const targetLang = (lang || currentNotesLanguage || 'en').toLowerCase().trim();
      currentNotesLanguage = targetLang;
      currentNotesStyle = style;

      const cacheKey = `${style}_${targetLang}`;
      if (cachedNotesByLang[cacheKey]) {
        renderCurrentNotes(cachedNotesByLang[cacheKey]);
        isGeneratingNotes = false;
        return;
      }

      const paperCont = document.getElementById('notes-paper-container');
      const techCont = document.getElementById('notes-tech-container');

      const styleLabel = style === 'asis' ? 'Teacher-Verbatim' : (style === 'short' ? 'Cheat Sheet' : 'Detailed');
      const langLabel = targetLang === 'en' ? '' : ` (${targetLang.toUpperCase()})`;
      const loadingHtml = `
        <div style="padding: 48px 24px; text-align: center; color: var(--text-3);">
          <div style="width: 28px; height: 28px; border: 2.5px solid var(--accent); border-top-color: transparent; border-radius: 50%; margin: 0 auto 12px; animation: spinNotes 0.8s linear infinite;"></div>
          <div style="font-weight: 500; color: var(--text-1); font-size: 13.5px; margin-bottom: 4px;">Synthesizing ${styleLabel}${langLabel} Notes...</div>
          <div style="font-size: 12px; color: var(--text-3);">Extracting key formulas, dry-runs, and timeline sync</div>
        </div>
      `;
      if (paperCont) paperCont.innerHTML = loadingHtml;
      if (techCont) techCont.innerHTML = loadingHtml;

      try {
        const resp = await fetch('/api/generate-notes', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ video_id: currentVideoId, style: style, language: targetLang })
        });
        const data = await resp.json();
        cachedNotesByLang[cacheKey] = data;
        cachedNotesByStyle[style] = data;
        cachedNotesMarkdown = data.markdown || "";
        renderCurrentNotes(data);
      } catch (err) {
        const errHtml = `
          <div style="padding: 32px 20px; text-align: center; color: #ef4444;">
            <div style="font-weight: 600; margin-bottom: 6px;">Failed to generate notes</div>
            <div style="font-size: 12px; color: var(--text-3); margin-bottom: 12px;">${escapeHtml(String(err))}</div>
            <button class="notes-action-btn" onclick="loadStudyNotes('${style}', '${targetLang}')" style="margin: 0 auto;">Try Again</button>
          </div>
        `;
        if (paperCont) paperCont.innerHTML = errHtml;
        if (techCont) techCont.innerHTML = errHtml;
      } finally {
        isGeneratingNotes = false;
      }
    }

    function toggleLangDropdown(event) {
      if (event) event.stopPropagation();
      const menu = document.getElementById('lang-dropdown-menu');
      if (menu) {
        menu.style.display = (menu.style.display === 'none' || !menu.style.display) ? 'block' : 'none';
      }
    }

    document.addEventListener('click', (e) => {
      const menu = document.getElementById('lang-dropdown-menu');
      if (menu && menu.style.display !== 'none' && !e.target.closest('#btn-lang-selector') && !e.target.closest('#lang-dropdown-menu')) {
        menu.style.display = 'none';
      }
    });

    function selectNotesLanguage(code, name) {
      const menu = document.getElementById('lang-dropdown-menu');
      if (menu) menu.style.display = 'none';

      document.querySelectorAll('.lang-opt-item').forEach(el => el.classList.remove('active'));
      const activeOpt = document.querySelector(`.lang-opt-item[data-lang="${code}"]`);
      if (activeOpt) activeOpt.classList.add('active');

      const textEl = document.getElementById('current-lang-text');
      if (textEl) textEl.innerText = name.split(' ')[0];

      currentNotesLanguage = code || 'en';
      showToast(`Notes language: ${name}`);
      loadStudyNotes(currentNotesStyle, currentNotesLanguage);
    }

    function copyNotesToClipboard() {
      const activeData = cachedNotesByStyle[currentNotesStyle];
      const text = (activeData && activeData.markdown) ? activeData.markdown : cachedNotesMarkdown;
      if (!text) {
        showToast("Generate notes first...");
        return;
      }
      navigator.clipboard.writeText(text).then(() => {
        showToast("Copied notes to clipboard");
      });
    }

    function downloadNotesMarkdown() {
      const activeData = cachedNotesByStyle[currentNotesStyle];
      const markdown = (activeData && activeData.markdown) ? activeData.markdown : cachedNotesMarkdown;
      if (!markdown) {
        showToast("Generating notes first...");
        loadStudyNotes(currentNotesStyle).then(() => downloadNotesMarkdown());
        return;
      }
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `ChronoVideo_${currentVideoId}_${currentNotesStyle}_Notes.md`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      showToast("Downloaded Markdown notes");
    }

    async function downloadRuledNotesPdf() {
      if (!currentVideoId) {
        showToast("Load a lecture first to export notes");
        return;
      }

      // If notes not yet loaded for this style, load first
      if (!cachedNotesByStyle[currentNotesStyle]) {
        showToast("Generating notes first...");
        await loadStudyNotes(currentNotesStyle);
      }

      const btnTop = document.getElementById('btn-export-top');
      const btnInner = document.getElementById('btn-export-pdf');
      const origTopHtml = btnTop ? btnTop.innerHTML : '';
      const origInnerHtml = btnInner ? btnInner.innerHTML : '';

      const spinHtml = `
        <div style="width:11px; height:11px; border:2px solid var(--accent); border-top-color:transparent; border-radius:50%; animation:spinNotes 0.8s linear infinite; display:inline-block; vertical-align:middle; margin-right:4px;"></div>
        <span>Building PDF...</span>
      `;

      if (btnTop) { btnTop.disabled = true; btnTop.innerHTML = spinHtml; }
      if (btnInner) { btnInner.disabled = true; btnInner.innerHTML = spinHtml; }

      showToast("Compiling ruled notebook PDF...");

      try {
        const title = (activeMetadata && activeMetadata.title) ? activeMetadata.title : "";
        const author = (activeMetadata && activeMetadata.author) ? activeMetadata.author : "";

        const resp = await fetch('/api/export-notes-pdf', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            video_id: currentVideoId,
            style: currentNotesStyle,
            language: currentNotesLanguage || 'en',
            title: title,
            instructor: author
          })
        });

        if (!resp.ok) {
          throw new Error(`PDF endpoint returned ${resp.status}`);
        }

        const blob = await resp.blob();
        let filename = `ChronoVideo_${currentVideoId}_${currentNotesStyle}_Notes.pdf`;
        const disposition = resp.headers.get('Content-Disposition') || '';
        const match = disposition.match(/filename="?([^"]+)"?/);
        if (match && match[1]) {
          filename = match[1];
        }

        const blobUrl = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = blobUrl;
        a.download = filename;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        window.URL.revokeObjectURL(blobUrl);

        showToast("Downloaded Ruled Notebook PDF!");
      } catch (err) {
        console.error("Direct PDF download failed, using browser print:", err);
        showToast("Opening print view for PDF export...");
        printNotes();
      } finally {
        if (btnTop) { btnTop.disabled = false; btnTop.innerHTML = origTopHtml; }
        if (btnInner) { btnInner.disabled = false; btnInner.innerHTML = origInnerHtml; }
      }
    }

    function downloadMarkdownFile() {
      downloadRuledNotesPdf();
    }

    function printNotes() {
      if (!cachedNotesByStyle[currentNotesStyle]) {
        showToast("Generating notes first before printing...");
        loadStudyNotes(currentNotesStyle).then(() => {
          switchNotesView('paper');
          setTimeout(() => window.print(), 300);
        });
        return;
      }
      switchNotesView('paper');
      setTimeout(() => window.print(), 100);
    }

    // =========================================================================
    // 7. TAB SWITCHING
    // =========================================================================
    function switchTab(tabName) {
      document.querySelectorAll('.tab-button').forEach(b => { b.classList.remove('active'); b.setAttribute('aria-selected', 'false'); });
      document.querySelectorAll('.tab-body').forEach(v => v.classList.remove('active'));

      const btn = document.getElementById(`tab-${tabName}-btn`);
      const view = document.getElementById(`view-${tabName}`);
      if (btn) btn.classList.add('active');
        if (btn.getAttribute('role') === 'tab') btn.setAttribute('aria-selected', 'true');
      if (view) view.classList.add('active');

      if (tabName === 'notes' && !cachedNotesByStyle[currentNotesStyle]) {
        loadStudyNotes(currentNotesStyle);
      }
    }

    // =========================================================================
    // 8. SAMPLE VIDEOS MODAL
    // =========================================================================
    async function openLibraryModal() {
      const modal = document.getElementById('library-modal');
      const list = document.getElementById('sample-lectures-list');
      modal.style.display = 'flex';

      try {
        const resp = await fetch('/api/sample-lectures');
        const lectures = await resp.json();
        list.innerHTML = lectures.map(l => `
          <div class="sample-row" onclick="selectSampleLecture('${escapeHtml(l.id)}')">
            <div>
              <div style="font-weight:600; font-size:13px; color:var(--text-1);">${escapeHtml(l.title)}</div>
              <div style="font-size:11.5px; color:var(--text-3); margin-top:2px;">${escapeHtml(l.instructor)} • ${escapeHtml(l.duration)}</div>
            </div>
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="color:var(--accent);"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg>
          </div>
        `).join('');
      } catch (err) {
        list.innerHTML = '<div style="color:var(--text-3);">Failed to load samples.</div>';
      }
    }

    function closeLibraryModal() {
      document.getElementById('library-modal').style.display = 'none';
    }

    function selectSampleLecture(vidId) {
      closeLibraryModal();
      selectSampleAndOpen(vidId);
    }

    // =========================================================================
    // 9. TOAST NOTIFICATIONS
    // =========================================================================
    function showToast(msg) {
      const container = document.getElementById('toast-container');
      const toast = document.createElement('div');
      toast.className = 'toast-item';
      toast.innerText = msg;
      container.appendChild(toast);
      setTimeout(() => {
        toast.style.opacity = '0';
        setTimeout(() => toast.remove(), 200);
      }, 2400);
    }

    function escapeHtml(text) {
      if (!text) return "";
      const map = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;' };
      return String(text).replace(/[&<>"']/g, m => map[m]);
    }

    // Initialize on page load (Default to clean Landing Hero experience)
    window.onload = () => {
      showLandingView();
    };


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
