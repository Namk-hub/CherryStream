(() => {
  const audio = document.getElementById("global-audio");
  if (!audio) return;

  const csrfToken =
    document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";

  const playerBar = document.getElementById("player-bar");
  const coverImgEl = document.getElementById("player-cover-img");
  const discFallbackEl = document.getElementById("player-disc-fallback");
  const titleEl = document.getElementById("player-title");
  const metaEl = document.getElementById("player-meta");
  const playBtn = document.getElementById("player-play-btn");
  const prevBtn = document.getElementById("player-prev-btn");
  const nextBtn = document.getElementById("player-next-btn");
  const seekEl = document.getElementById("player-seek");
  const currentTimeEl = document.getElementById("player-current-time");
  const totalTimeEl = document.getElementById("player-total-time");
  const volumeEl = document.getElementById("player-volume");
  const toastEl = document.getElementById("player-toast");
  const toastMsgEl = document.getElementById("player-toast-msg");

  let queue = [];
  let currentIndex = -1;
  let activeHistoryId = null;
  let maxListenedSeconds = 0;
  let lastSyncedSeconds = 0;
  let isScrubbing = false;

  function setRangeVisual(rangeInput, pct) {
    if (!rangeInput) return;
    const clamped = Math.max(0, Math.min(100, Number(pct) || 0));
    rangeInput.style.setProperty("--range-progress", `${clamped}%`);
  }

  function showToast(message, isError = true) {
    if (!toastEl || !toastMsgEl) return;
    toastMsgEl.textContent = message;
    toastEl.classList.remove("d-none", "alert-warning", "alert-success", "alert-danger");
    toastEl.classList.add(isError ? "alert-warning" : "alert-success");
    clearTimeout(toastEl._hideTimer);
    toastEl._hideTimer = setTimeout(() => toastEl.classList.add("d-none"), 4500);
  }

  function formatSec(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
    const total = Math.floor(seconds);
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${mins}:${secs.toString().padStart(2, "0")}`;
  }

  function refreshQueue() {
    queue = Array.from(document.querySelectorAll(".js-play-track"));
  }

  function highlightCurrentRow(songId) {
    document.querySelectorAll(".track-row, .song-cover-card, .search-mini-card").forEach((el) => {
      el.classList.toggle("is-playing", Number(el.dataset.songId) === Number(songId));
    });
  }

  async function postJson(url, body, keepalive = false) {
    return fetch(url, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
        "X-Requested-With": "XMLHttpRequest",
        Accept: "application/json",
      },
      body: JSON.stringify(body),
      keepalive,
    });
  }

  async function startHistoryLog(songId) {
    activeHistoryId = null;
    maxListenedSeconds = 0;
    lastSyncedSeconds = 0;
    try {
      const resp = await postJson("/history/log", { song_id: songId, play_duration: 0 });
      if (resp.ok) {
        const data = await resp.json();
        activeHistoryId = data.history_id || null;
      }
    } catch (_err) {
      // Non-fatal
    }
  }

  async function flushHistoryProgress(keepalive = false) {
    if (!activeHistoryId || maxListenedSeconds <= lastSyncedSeconds) return;
    const secs = Math.floor(maxListenedSeconds);
    lastSyncedSeconds = secs;
    try {
      await postJson(
        `/history/log/${activeHistoryId}/progress`,
        { play_duration: secs },
        keepalive
      );
    } catch (_err) {
      // Non-fatal
    }
  }

  function updatePlayStateUI(playing) {
    if (playBtn) {
      playBtn.innerHTML = playing
        ? '<i class="bi bi-pause-fill fs-5"></i>'
        : '<i class="bi bi-play-fill fs-5"></i>';
    }
    if (playerBar) {
      playerBar.classList.toggle("is-playing", Boolean(playing));
    }
  }

  async function playFromElement(btn) {
    refreshQueue();
    const songId = Number(btn.dataset.songId);
    const title = btn.dataset.songTitle || "Unknown Track";
    const artists = btn.dataset.songArtists || "Unknown Artist";
    const album = btn.dataset.songAlbum || "Single";
    const audioUrl = btn.dataset.audioUrl;
    const audioExists = btn.dataset.audioExists === "1";
    const coverUrl = btn.dataset.coverUrl || "";

    if (!audioExists) {
      showToast(
        `No audio file has been uploaded yet for "${title}". Ask an admin to upload audio while editing the song.`,
        true
      );
      return;
    }

    await flushHistoryProgress();
    currentIndex = queue.indexOf(btn);

    titleEl.textContent = title;
    metaEl.textContent = `${artists} • ${album}`;
    if (coverImgEl && discFallbackEl) {
      if (coverUrl) {
        coverImgEl.src = coverUrl;
        coverImgEl.classList.remove("d-none");
        discFallbackEl.classList.add("d-none");
        discFallbackEl.classList.remove("d-sm-block");
      } else {
        coverImgEl.src = "";
        coverImgEl.classList.add("d-none");
        discFallbackEl.classList.remove("d-none");
        discFallbackEl.classList.add("d-sm-block");
      }
    }
    highlightCurrentRow(songId);

    if (seekEl) {
      seekEl.value = "0";
      setRangeVisual(seekEl, 0);
    }
    if (currentTimeEl) currentTimeEl.textContent = "0:00";

    try {
      const probe = await fetch(audioUrl, { method: "GET", headers: { Range: "bytes=0-1" } });
      if (!probe.ok) {
        let errText = `Unable to play "${title}".`;
        try {
          const data = await probe.json();
          if (data.error) errText = data.error;
        } catch (_e) {}
        showToast(errText, true);
        return;
      }
    } catch (_err) {
      showToast(`Network error while loading "${title}".`, true);
      return;
    }

    audio.src = audioUrl;
    audio.play()
      .then(() => {
        updatePlayStateUI(true);
        startHistoryLog(songId);
      })
      .catch(() => {
        showToast(`Browser could not start playback for "${title}".`, true);
      });
  }

  document.addEventListener("click", (event) => {
    const playTrigger = event.target.closest(".js-play-track");
    if (playTrigger) {
      event.preventDefault();
      playFromElement(playTrigger);
      return;
    }

    const favBtn = event.target.closest(".js-fav-btn");
    if (favBtn) {
      event.preventDefault();
      const url = favBtn.dataset.favUrl;
      postJson(url, {})
        .then(async (resp) => {
          const data = await resp.json();
          if (!resp.ok) {
            showToast(data.error || "Could not update favourites.", true);
            return;
          }
          const icon = favBtn.querySelector("i");
          if (data.is_favourite) {
            favBtn.classList.remove("btn-outline-secondary");
            favBtn.classList.add("btn-cherry");
            if (icon) icon.className = "bi bi-heart-fill";
          } else {
            favBtn.classList.remove("btn-cherry");
            favBtn.classList.add("btn-outline-secondary");
            if (icon) icon.className = "bi bi-heart";
          }
          showToast(data.message, false);
        })
        .catch(() => showToast("Failed to update favourite.", true));
    }
  });

  if (playBtn) {
    playBtn.addEventListener("click", () => {
      if (!audio.src) {
        refreshQueue();
        if (queue.length > 0) playFromElement(queue[0]);
        return;
      }
      if (audio.paused) {
        audio.play().then(() => updatePlayStateUI(true)).catch(() => {});
      } else {
        audio.pause();
        updatePlayStateUI(false);
        flushHistoryProgress();
      }
    });
  }

  if (prevBtn) {
    prevBtn.addEventListener("click", () => {
      refreshQueue();
      if (queue.length === 0) return;
      const target = currentIndex > 0 ? currentIndex - 1 : 0;
      playFromElement(queue[target]);
    });
  }

  if (nextBtn) {
    nextBtn.addEventListener("click", () => {
      refreshQueue();
      if (queue.length === 0) return;
      const target = currentIndex >= 0 && currentIndex + 1 < queue.length ? currentIndex + 1 : 0;
      playFromElement(queue[target]);
    });
  }

  function syncSeekDisplay() {
    if (Number.isFinite(audio.duration) && audio.duration > 0) {
      const pct = (audio.currentTime / audio.duration) * 100;
      if (!isScrubbing && seekEl) {
        seekEl.value = pct.toFixed(1);
        setRangeVisual(seekEl, pct);
      }
      if (totalTimeEl) totalTimeEl.textContent = formatSec(audio.duration);
    }
    if (currentTimeEl) currentTimeEl.textContent = formatSec(audio.currentTime);
  }

  audio.addEventListener("loadedmetadata", syncSeekDisplay);
  audio.addEventListener("durationchange", syncSeekDisplay);

  audio.addEventListener("timeupdate", () => {
    syncSeekDisplay();
    if (audio.currentTime > maxListenedSeconds) {
      maxListenedSeconds = audio.currentTime;
      if (Math.floor(maxListenedSeconds) - lastSyncedSeconds >= 5) {
        flushHistoryProgress();
      }
    }
  });

  audio.addEventListener("ended", () => {
    updatePlayStateUI(false);
    setRangeVisual(seekEl, 100);
    flushHistoryProgress();
    refreshQueue();
    if (currentIndex >= 0 && currentIndex + 1 < queue.length) {
      playFromElement(queue[currentIndex + 1]);
    }
  });

  audio.addEventListener("pause", () => {
    updatePlayStateUI(false);
    flushHistoryProgress();
  });

  audio.addEventListener("play", () => updatePlayStateUI(true));

  if (seekEl) {
    setRangeVisual(seekEl, 0);
    seekEl.addEventListener("pointerdown", () => {
      isScrubbing = true;
    });
    seekEl.addEventListener("pointerup", () => {
      isScrubbing = false;
    });
    seekEl.addEventListener("input", () => {
      const pct = Number(seekEl.value);
      setRangeVisual(seekEl, pct);
      if (Number.isFinite(audio.duration) && audio.duration > 0) {
        audio.currentTime = (pct / 100) * audio.duration;
        if (currentTimeEl) currentTimeEl.textContent = formatSec(audio.currentTime);
      }
    });
  }

  if (volumeEl) {
    setRangeVisual(volumeEl, Number(volumeEl.value) * 100);
    volumeEl.addEventListener("input", () => {
      const vol = Number(volumeEl.value);
      audio.volume = vol;
      setRangeVisual(volumeEl, vol * 100);
    });
  }

  window.addEventListener("pagehide", () => flushHistoryProgress(true));

  // Populate Add-to-Playlist modal if present
  const playlistModal = document.getElementById("addToPlaylistModal");
  if (playlistModal) {
    const plNameInput = document.getElementById("modal-playlist-name");
    const plSelect = document.getElementById("modal-playlist-select");

    if (plNameInput && plSelect) {
      plNameInput.addEventListener("input", () => {
        if (plNameInput.value.trim()) plSelect.value = "";
      });
      plSelect.addEventListener("change", () => {
        if (plSelect.value) plNameInput.value = "";
      });
    }

    playlistModal.addEventListener("show.bs.modal", (event) => {
      const trigger = event.relatedTarget;
      if (!trigger) return;
      document.getElementById("modal-song-id").value = trigger.dataset.songId;
      document.getElementById("modal-song-title").textContent = trigger.dataset.songTitle;
      if (plNameInput) plNameInput.value = "";
      if (plSelect && plSelect.options.length > 1) {
        plSelect.selectedIndex = 1;
      }
    });
  }

  // Live filter on Client Home track grid/list
  const homeFilter = document.getElementById("home-song-filter");
  if (homeFilter) {
    const countEl = document.getElementById("home-track-count");
    homeFilter.addEventListener("input", () => {
      const query = homeFilter.value.trim().toLowerCase();
      const cards = document.querySelectorAll(".song-cover-card-col");
      const rows = document.querySelectorAll(".track-row");
      let visible = 0;

      if (cards.length > 0) {
        cards.forEach((col) => {
          const text = (col.dataset.searchText || col.textContent).toLowerCase();
          const show = !query || text.includes(query);
          col.classList.toggle("d-none", !show);
          if (show) visible += 1;
        });
      } else {
        rows.forEach((row) => {
          const text = row.textContent.toLowerCase();
          const show = !query || text.includes(query);
          row.classList.toggle("d-none", !show);
          if (show) visible += 1;
        });
      }
      if (countEl) countEl.textContent = String(visible);
    });
  }
})();
