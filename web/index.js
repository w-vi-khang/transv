const lib = document.getElementById("library");
const lastStatus = {};
let firstLoad = true;
let pollTimer = null;

const STATUS_TEXT = { queued: "Đang chờ", processing: "Đang xử lý", ready: "Đã xong", error: "Lỗi" };

async function loadStatus() {
  const box = document.getElementById("banners");
  try {
    const s = await api("/api/status");
    const out = [];
    const c = s.claude;
    if (!c.installed) {
      out.push(`<div class="banner err"><b>Chưa có Claude CLI.</b> Chạy <code>setup.ps1</code> hoặc cài Claude Code, rồi mở lại TransV.
        Bạn vẫn có thể dịch bằng Google Translate trong ⚙ Cài đặt.</div>`);
    } else if (c.loggedIn === false) {
      out.push(`<div class="banner warn"><b>Claude CLI chưa đăng nhập.</b> Mở terminal và chạy <code>claude auth login</code>,
        đăng nhập bằng tài khoản Claude của bạn, rồi tải lại trang này.</div>`);
    }
    if (!s.ffmpeg) out.push(`<div class="banner warn">Chưa có <b>ffmpeg</b>: không tạo được track lồng tiếng giữ âm thanh nền. Chạy <code>setup.ps1</code>.</div>`);
    box.innerHTML = out.join("");
    document.getElementById("demucs-note").textContent = s.demucs
      ? "Demucs đã cài: giọng người được tách, âm thanh khác giữ nguyên."
      : "Chưa cài Demucs (chạy setup.ps1 -WithSeparation). Hiện sẽ hạ âm lượng video khi lồng tiếng.";
    document.getElementById("offline-note").textContent = s.offline_voice
      ? "Áp dụng cho tiếng Việt. Lần đầu dùng sẽ tải giọng về máy (63 MB)."
      : "Chưa cài giọng offline: chạy lại setup.bat.";
  } catch (e) {
    box.innerHTML = `<div class="banner err">Không kết nối được server TransV: ${esc(e.message)}</div>`;
  }
}

function card(v) {
  const busy = v.status === "queued" || v.status === "processing";
  const pct = Math.round((v.progress || 0) * 100);
  // Subtitles can be watched while the rest is still being processed
  const canWatch = v.status === "ready" || v.translated || (v.stage === "Dịch" && pct > 0);
  return `
  <div class="card" data-id="${v.id}">
    <img src="https://i.ytimg.com/vi/${v.id}/mqdefault.jpg" alt="" loading="lazy">
    <div class="body">
      <div class="title" title="${esc(v.title)}">${esc(v.title)}</div>
      <div class="meta">${esc(v.channel || "")} ${v.source_lang ? "· " + esc(v.source_lang) + " → " + esc(v.target_lang || "") : ""}</div>
      <div><span class="badge ${v.status}">${STATUS_TEXT[v.status] || v.status}</span>
        ${busy ? `<span class="meta"> ${esc(v.stage || "")} ${pct ? pct + "%" : ""}</span>` : ""}
        ${v.status === "ready" && v.dub ? `<span class="meta"> · ${v.dub.mode === "track" ? "lồng tiếng giữ âm nền" : "lồng tiếng hạ âm lượng"}</span>` : ""}
      </div>
      ${busy ? `<div class="progress"><div style="width:${pct}%"></div></div>` : ""}
      ${v.error ? `<div class="error-text">${esc(v.error)}</div>` : ""}
      ${v.warning ? `<div class="warn-text">${esc(v.warning)}</div>` : ""}
      <div class="actions">
        ${canWatch ? `<a class="primary" href="/watch/${v.id}">▶ Xem</a>` : ""}
        ${!busy ? `<select data-redo title="Xử lý lại">
            <option value="">↻ Xử lý lại…</option>
            <option value="translate">Dịch lại</option>
            <option value="tts">Tạo lại giọng đọc</option>
            <option value="dub">${v.warning?.includes("Thử lại giọng Microsoft") ? "Thử lại giọng Microsoft" : v.warning?.includes("chưa có giọng AI") ? "Tạo tiếp giọng còn thiếu" : "Ghép lại lồng tiếng"}</option>
            <option value="all">Làm lại từ đầu</option>
          </select>` : ""}
        <button class="danger" data-del type="button">Xóa</button>
      </div>
    </div>
  </div>`;
}

async function loadLibrary() {
  clearTimeout(pollTimer);
  let videos = [];
  try { videos = await api("/api/videos"); } catch { /* server down */ }
  for (const v of videos) {
    const prev = lastStatus[v.id];
    if (!firstLoad && prev && prev !== v.status) {
      if (v.status === "ready") notify("Dịch xong", v.title, `/watch/${v.id}`);
      if (v.status === "error") toast(`Lỗi: ${v.title} – ${v.error || ""}`, "err");
    }
    lastStatus[v.id] = v.status;
  }
  firstLoad = false;
  const busy = videos.some((v) => v.status === "queued" || v.status === "processing");
  pollTimer = setTimeout(loadLibrary, busy ? 2000 : 15000);
  // Don't re-render under an open dropdown
  if (lib.contains(document.activeElement) && document.activeElement.tagName === "SELECT") return;
  lib.innerHTML = videos.length
    ? videos.map(card).join("")
    : `<div class="empty">Chưa có video nào. Dán link YouTube ở trên để bắt đầu.</div>`;
}

lib.addEventListener("click", async (e) => {
  const cardEl = e.target.closest(".card");
  if (!cardEl) return;
  if (e.target.matches("[data-del]")) {
    if (!confirmDelete(cardEl)) return;
    await api(`/api/videos/${cardEl.dataset.id}`, { method: "DELETE" });
    loadLibrary();
  }
});

function confirmDelete(cardEl) {
  const btn = cardEl.querySelector("[data-del]");
  if (btn.dataset.armed) return true;
  btn.dataset.armed = "1";
  btn.textContent = "Bấm lần nữa để xóa";
  setTimeout(() => { delete btn.dataset.armed; btn.textContent = "Xóa"; }, 3000);
  return false;
}

lib.addEventListener("change", async (e) => {
  if (!e.target.matches("[data-redo]") || !e.target.value) return;
  const id = e.target.closest(".card").dataset.id;
  await api("/api/videos", { method: "POST", body: { url: id, redo: e.target.value } });
  loadLibrary();
});

document.getElementById("submit-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = document.getElementById("url");
  if ("Notification" in window && Notification.permission === "default") Notification.requestPermission();
  try {
    const res = await api("/api/videos", { method: "POST", body: { url: input.value } });
    input.value = "";
    if (res.cached) {
      toast("Video này đã được dịch trước đó, mở bản đã lưu.", "ok");
      location.href = `/watch/${res.id}`;
      return;
    }
    toast("Đã thêm vào hàng đợi. Bạn sẽ được báo khi dịch xong.");
    loadLibrary();
  } catch (err) {
    toast(err.message, "err");
  }
});

// ---------- settings ----------
const dlg = document.getElementById("settings");
const form = document.getElementById("settings-form");

async function loadVoices(lang, current) {
  const sel = document.getElementById("voice-select");
  sel.innerHTML = `<option value="${esc(current)}">${esc(current)}</option>`;
  try {
    const voices = await api(`/api/voices?lang=${encodeURIComponent(lang)}`);
    if (voices.length) {
      sel.innerHTML = voices.map((v) => `<option value="${esc(v.name)}">${esc(v.label || v.name)} (${v.gender === "Female" ? "nữ" : v.gender === "Male" ? "nam" : v.gender})</option>`).join("");
      sel.value = voices.some((v) => v.name === current) ? current : voices[0].name;
    }
  } catch { /* keep current */ }
}

document.getElementById("btn-settings").addEventListener("click", async () => {
  const s = await api("/api/settings");
  for (const [k, v] of Object.entries(s)) if (form.elements[k] && k !== "voice") form.elements[k].value = v;
  await loadVoices(s.target_lang, s.voice);
  dlg.showModal();
});

form.elements.target_lang.addEventListener("change", (e) => loadVoices(e.target.value, ""));

dlg.addEventListener("close", async () => {
  if (dlg.returnValue !== "save") return;
  const body = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    body[el.name] = el.type === "number" ? Number(el.value) : el.value;
  }
  await api("/api/settings", { method: "PUT", body });
  toast("Đã lưu cài đặt.", "ok");
  loadStatus();
});

loadStatus();
loadLibrary();
