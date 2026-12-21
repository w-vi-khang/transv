// Watch page: YouTube player + translated subtitles + AI dub kept in sync.
const vid = decodeURIComponent(location.pathname.split("/").pop());
const $ = (id) => document.getElementById(id);

const prefs = {
  sub: localStorage.getItem("transv.sub") || "tr",
  dub: localStorage.getItem("transv.dub") !== "0",
  dubVol: Number(localStorage.getItem("transv.dubVol") || 100),
};
let video = null;
let segs = [];
let player = null;
let playerReady = false;
let settings = { duck_volume: 15 };

// Two audio paths:
//  - "track": a full dubbed soundtrack (human voice removed only on spoken lines); YouTube is muted
//  - "duck":  one short AI clip per line; YouTube volume is lowered while it plays
const track = new Audio();
const clip = new Audio();
track.preload = "auto";
clip.preload = "auto";
let clipSeg = null;
let mutedByUs = false;
let ducked = false;
let baseVolume = 100;

// ------------------------------------------------------------------ data
async function loadVideo() {
  try {
    video = await api(`/api/videos/${vid}`);
  } catch (e) {
    $("status").textContent = e.message;
    return;
  }
  segs = video.segments || [];
  document.title = `TransV – ${video.title}`;
  $("title").textContent = video.title;
  if (video.dub && video.dub.mode === "track") {
    const src = `/media/${vid}/${video.dub.file}?v=${Math.round(video.finished || 0)}`;
    if (!track.src.endsWith(src)) track.src = src;
  }
  renderStatus();
  renderTranscript();
  if (video.status !== "ready" && video.status !== "error") setTimeout(loadVideo, 3000);
  else if (video.status === "ready" && wasProcessing) notify("Dịch xong", video.title);
  wasProcessing = video.status === "queued" || video.status === "processing";
}
let wasProcessing = false;

function renderStatus() {
  const v = video;
  let text = "";
  if (v.status === "ready") {
    const mode = v.dub?.mode === "track" ? "giữ nguyên âm thanh nền" : "hạ âm lượng video khi đọc";
    text = `${segs.length} câu · ${v.source_lang || "?"} → ${v.target_lang} · lồng tiếng: ${mode}`;
  } else if (v.status === "error") {
    text = "Lỗi: " + (v.error || "");
  } else {
    const pct = Math.round((v.progress || 0) * 100);
    text = `Đang xử lý: ${v.stage || ""} ${pct}% — bạn có thể xem phần đã dịch, trang tự cập nhật.`;
  }
  if (v.warning) text += " · " + v.warning;
  $("status").textContent = text;
}

let renderedCount = -1;
function renderTranscript() {
  const done = segs.filter((s) => s.tr).length;
  if (done === renderedCount) return;
  renderedCount = done;
  $("transcript").innerHTML = segs
    .map((s) => `<div class="seg" data-i="${s.id}"><time>${fmtTime(s.start)}</time>
      <div>${esc(s.tr || "…")}<div class="o">${esc(s.text)}</div></div></div>`)
    .join("");
}

$("transcript").addEventListener("click", (e) => {
  const row = e.target.closest(".seg");
  if (row && playerReady) {
    player.seekTo(segs[Number(row.dataset.i)].start, true);
    player.playVideo();
  }
});

// ------------------------------------------------------------------ player
window.onYouTubeIframeAPIReady = () => {
  player = new YT.Player("player", {
    videoId: vid,
    playerVars: { fs: 0, rel: 0, playsinline: 1, iv_load_policy: 3, cc_load_policy: 0, modestbranding: 1 },
    events: {
      onReady: () => {
        playerReady = true;
        baseVolume = player.getVolume();
        try { player.unloadModule("captions"); } catch { /* not loaded */ }
      },
      onStateChange: (e) => {
        if (e.data === YT.PlayerState.PLAYING) {
          try { player.unloadModule("captions"); } catch { /* ignore */ }
        }
      },
      onError: (e) => {
        const msg = e.data === 101 || e.data === 150
          ? "Chủ kênh không cho phép phát video này ngoài YouTube."
          : `YouTube player lỗi (${e.data}).`;
        toast(msg, "err");
      },
    },
  });
};

function segIndexAt(t) {
  let lo = 0, hi = segs.length - 1, ans = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >> 1;
    if (segs[mid].start <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1;
  }
  return ans;
}

function setDuck(on) {
  if (on && !ducked) {
    baseVolume = player.getVolume();
    player.setVolume(Math.min(baseVolume, Number(settings.duck_volume ?? 15)));
    ducked = true;
  } else if (!on && ducked) {
    player.setVolume(baseVolume);
    ducked = false;
  }
}

function setMuted(on) {
  if (on && !player.isMuted()) { player.mute(); mutedByUs = true; }
  if (!on && mutedByUs) { player.unMute(); mutedByUs = false; }
}

let shownSub = null;
let activeRow = null;
function showSub(seg) {
  const key = seg ? seg.id + prefs.sub + (seg.tr || "") : "none" + prefs.sub;
  if (key === shownSub) return;
  shownSub = key;
  const box = $("subs");
  if (!seg || prefs.sub === "off") { box.innerHTML = ""; return; }
  const tr = seg.tr ? `<span class="line">${esc(seg.tr)}</span>` : "";
  const orig = `<span class="line">${esc(seg.text)}</span>`;
  if (prefs.sub === "tr") box.innerHTML = tr || orig;
  else if (prefs.sub === "orig") box.innerHTML = orig;
  else box.innerHTML = `<div class="orig">${orig}</div>${tr}`;
}

function highlight(i) {
  const row = $("transcript").querySelector(`.seg[data-i="${i}"]`);
  if (row === activeRow) return;
  activeRow?.classList.remove("active");
  activeRow = row;
  if (row) {
    row.classList.add("active");
    if (!$("transcript").matches(":hover")) row.scrollIntoView({ block: "center", behavior: "smooth" });
  }
}

function tick() {
  if (!playerReady || !segs.length) return;
  const t = player.getCurrentTime();
  const playing = player.getPlayerState() === YT.PlayerState.PLAYING;
  const rate = player.getPlaybackRate() || 1;
  const i = segIndexAt(t);
  const seg = i >= 0 ? segs[i] : null;

  const dubAvail = video.has_tts;
  const useTrack = prefs.dub && video.dub?.mode === "track";
  const useDuck = prefs.dub && dubAvail && !useTrack;

  // Subtitle stays up while either the original line or its AI voice is playing
  const visibleUntil = seg ? Math.max(seg.end, prefs.dub && seg.tts ? seg.start + seg.tts.dur : 0) + 0.15 : 0;
  showSub(seg && t < visibleUntil ? seg : null);
  if (seg) highlight(seg.id);

  // --- full dubbed soundtrack
  if (useTrack) {
    setMuted(true);
    track.volume = prefs.dubVol / 100;
    track.playbackRate = rate;
    if (playing) {
      if (track.paused) { track.currentTime = t; track.play().catch(() => {}); }
      else if (Math.abs(track.currentTime - t) > 0.3) track.currentTime = t;
    } else if (!track.paused) track.pause();
  } else {
    if (!track.paused) track.pause();
    setMuted(false);
  }

  // --- per-line clips + ducking
  const active = useDuck && seg && seg.tts && t < seg.start + seg.tts.dur ? seg : null;
  if (active && playing) {
    const offset = t - active.start;
    clip.volume = prefs.dubVol / 100;
    clip.playbackRate = rate;
    if (clipSeg !== active.id) {
      clipSeg = active.id;
      clip.src = `/media/${vid}/${active.tts.file}`;
      clip.currentTime = offset;
      clip.play().catch(() => {});
    } else if (clip.paused && !clip.ended && offset < active.tts.dur - 0.15) {
      clip.currentTime = offset;
      clip.play().catch(() => {});
    } else if (!clip.paused && Math.abs(clip.currentTime - offset) > 0.35) {
      clip.currentTime = offset;
    }
    setDuck(true);
  } else {
    if (!clip.paused) clip.pause();
    if (!active) clipSeg = null;
    setDuck(false);
  }
}
setInterval(tick, 80);

// ------------------------------------------------------------------ controls
function syncControls() {
  $("sub-mode").value = prefs.sub;
  $("dub-toggle").classList.toggle("on", prefs.dub);
  $("dub-toggle").textContent = prefs.dub ? "🔊 Lồng tiếng AI: bật" : "🔈 Lồng tiếng AI: tắt";
  $("dub-vol").value = prefs.dubVol;
  localStorage.setItem("transv.sub", prefs.sub);
  localStorage.setItem("transv.dub", prefs.dub ? "1" : "0");
  localStorage.setItem("transv.dubVol", prefs.dubVol);
  shownSub = null;
}

$("sub-mode").addEventListener("change", (e) => { prefs.sub = e.target.value; syncControls(); });
$("dub-toggle").addEventListener("click", () => { prefs.dub = !prefs.dub; syncControls(); });
$("dub-vol").addEventListener("input", (e) => { prefs.dubVol = Number(e.target.value); syncControls(); });
$("fs").addEventListener("click", toggleFullscreen);

function toggleFullscreen() {
  if (document.fullscreenElement) document.exitFullscreen();
  else $("stage").requestFullscreen();
}

document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea")) return;
  const k = e.key.toLowerCase();
  if (k === "c") {
    const order = ["tr", "both", "orig", "off"];
    prefs.sub = order[(order.indexOf(prefs.sub) + 1) % order.length];
    syncControls();
    toast("Phụ đề: " + $("sub-mode").selectedOptions[0].textContent);
  } else if (k === "d") {
    prefs.dub = !prefs.dub;
    syncControls();
  } else if (k === "f") {
    toggleFullscreen();
  } else if (k === " " && playerReady) {
    e.preventDefault();
    player.getPlayerState() === YT.PlayerState.PLAYING ? player.pauseVideo() : player.playVideo();
  }
});

api("/api/settings").then((s) => { settings = s; }).catch(() => {});
syncControls();
loadVideo();
