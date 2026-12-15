"use strict";
// Series page. Uses helpers from app.js: $, $$, api, toast, esc, readFile, switcher, settings, saveSettings, ICON_X

const SR = {
  list: [], genres: {}, emotions: [], narrator: "บรรยาย",
  s: null,          // current series
  ep: null,         // current episode number
  genre: "drama", neps: "10", epsec: "60",
};
const VOICE_OPTS = { "th-TH-PremwadeeNeural": "หญิง 1", "th-TH-AcharaNeural": "หญิง 2", "th-TH-NiwatNeural": "ชาย" };
const PITCH_OPTS = ["-18Hz", "-10Hz", "+0Hz", "+10Hz", "+18Hz"];
const COLORS = ["#ffd640", "#78dcff", "#ff96b4", "#96f096", "#d2aaff", "#ffb46e"];

if (settings.show_names === undefined) settings.show_names = "1";
switcher("show_names", settings.show_names, (v) => { settings.show_names = v; saveSettings(); });

// ---------- loading ----------
async function srLoadList(selectId) {
  const d = await api("/api/series");
  Object.assign(SR, { list: d.series, genres: d.genres, emotions: d.emotions, narrator: d.narrator });
  if (!$("#sr-genre").children.length) {
    $("#sr-genre").innerHTML = Object.entries(SR.genres).map(([k, v]) =>
      `<button data-v="${k}" title="${esc(v)}">${esc(v.split(" ")[0])}</button>`).join("");
    switcher("sr-genre", SR.genre, (v) => { SR.genre = v; });
  }
  renderList();
  if (selectId) await openSeries(selectId);
}
function renderList() {
  $("#sr-list").innerHTML =
    SR.list.map((s) => `<button class="button ${SR.s && SR.s.id === s.id ? "active" : ""}" data-id="${s.id}">
       ${esc(s.title || "ไม่มีชื่อ")} <span class="count">${s.written}/${s.episodes} ตอน</span></button>`).join("") +
    `<button class="button ${SR.s ? "" : "active"}" data-id="">+ ซีรีส์ใหม่</button>`;
}
$("#sr-list").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.id) openSeries(b.dataset.id);
  else { SR.s = null; SR.ep = null; $("#sr-view").hidden = true; $("#sr-new").hidden = false; renderList(); }
});
async function openSeries(id) {
  const d = await api("/api/series/" + id);
  SR.s = d.series; SR.ep = null;
  $("#sr-new").hidden = true; $("#sr-view").hidden = false;
  renderList(); renderBible(); renderChars(); renderEps(); renderEpisode();
}
const SR_START = location.hash.split("/");        // #series/<id>/<ep> opens that series + episode
$$('.tab[data-page="series"]').forEach((t) => t.addEventListener("click", () => {
  if (SR.list.length || SR.s) return;
  const [, id, ep] = SR_START[0] === "#series" ? SR_START : [];
  srLoadList(id).then(() => {
    if (ep && SR.s && epObj(+ep)) { SR.ep = +ep; renderEps(); renderEpisode(); }
  }).catch((e) => toast(e.message));
}));
function srHash() {
  if (SR.s) history.replaceState(null, "", `#series/${SR.s.id}` + (SR.ep ? `/${SR.ep}` : ""));
}

// ---------- autosave ----------
let saveTimer;
function touch() {
  $("#sr-saved").textContent = "· กำลังบันทึก…";
  clearTimeout(saveTimer);
  saveTimer = setTimeout(saveNow, 700);
}
async function saveNow() {
  clearTimeout(saveTimer);
  if (!SR.s) return;
  try {
    const d = await api("/api/series/save", { series: SR.s });
    SR.s.updated = d.series.updated;
    // keep voice assignments the server filled in
    d.series.characters.forEach((c, i) => { if (SR.s.characters[i]) Object.assign(SR.s.characters[i], { voice: c.voice, pitch: c.pitch, color: c.color }); });
    $("#sr-saved").textContent = "· บันทึกแล้ว";
    const item = SR.list.find((x) => x.id === SR.s.id);
    if (item && item.title !== SR.s.title) { item.title = SR.s.title; renderList(); }
  } catch (e) { $("#sr-saved").textContent = "· บันทึกไม่ได้: " + e.message; }
}

// ---------- new series ----------
switcher("sr-neps", SR.neps, (v) => { SR.neps = v; });
switcher("sr-epsec", SR.epsec, (v) => { SR.epsec = v; });
$("#sr-create").addEventListener("click", async () => {
  const premise = $("#sr-premise").value.trim();
  if (!premise) { toast("ใส่ไอเดียเรื่องก่อน"); return $("#sr-premise").focus(); }
  const btn = $("#sr-create"); const html = btn.innerHTML;
  btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> กำลังสร้างซีรีส์…';
  try {
    const d = await api("/api/series/bible", {
      premise, genre: SR.genre, n_episodes: +SR.neps, ep_seconds: +SR.epsec, cast_notes: $("#sr-cast").value.trim(),
      use_ai: settings.use_ai === "1", api_key: settings.api_key,
    });
    const warn = d.logs.find((l) => l.startsWith("⚠️")); if (warn) toast(warn.slice(0, 140));
    $("#sr-premise").value = ""; $("#sr-cast").value = "";
    await srLoadList(d.series.id);
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; btn.innerHTML = html; }
});

// ---------- bible ----------
const BIBLE = { "#sr-title": "title", "#sr-logline": "logline", "#sr-tone": "tone", "#sr-setting": "setting",
                "#sr-style": "visual_style", "#sr-arc": "season_arc" };
function renderBible() {
  for (const [sel, k] of Object.entries(BIBLE)) $(sel).value = SR.s[k] || "";
  $("#sr-saved").textContent = "";
}
for (const [sel, k] of Object.entries(BIBLE)) $(sel).addEventListener("input", (e) => { SR.s[k] = e.target.value; touch(); });

// ---------- characters ----------
function renderChars() {
  $("#sr-chars").innerHTML = SR.s.characters.map((c, i) => `
    <div class="char" data-i="${i}">
      <label class="slot" title="รูปตัวละคร (ใช้อ้างอิง + ให้ AI ดูหน้าตา)">
        <input type="file" accept="image/*" hidden data-act="photo">
        ${c.photo ? `<img src="/uploads/${c.photo}">` : "<span>+ รูป</span>"}
      </label>
      <div class="char-fields">
        <div class="char-row">
          <span class="dot" style="background:${COLORS[(c.color || 0) % COLORS.length]}"></span>
          <input data-k="name" value="${esc(c.name)}" placeholder="ชื่อ">
          <input data-k="role" value="${esc(c.role)}" placeholder="บทบาท">
        </div>
        <div class="char-row">
          <select data-k="voice" title="เสียงพากย์">${Object.entries(VOICE_OPTS).map(([v, l]) =>
            `<option value="${v}" ${c.voice === v ? "selected" : ""}>${l}</option>`).join("")}</select>
          <select data-k="pitch" title="โทนเสียง (ใช้แยกตัวละครที่เสียงเดียวกัน)">${PITCH_OPTS.map((p) =>
            `<option value="${p}" ${c.pitch === p ? "selected" : ""}>โทน ${p.replace("Hz", "")}</option>`).join("")}</select>
          <button class="button small" data-act="del-char" title="ลบตัวละคร" style="margin-left:auto">${ICON_X}</button>
        </div>
        <input data-k="personality" value="${esc(c.personality)}" placeholder="นิสัย / เป้าหมาย / ความลับ">
        <textarea data-k="look" rows="3" placeholder="LOOK (English): Thai woman, 25, long black hair...">${esc(c.look)}</textarea>
      </div>
    </div>`).join("");
}
$("#sr-chars").addEventListener("input", (e) => {
  const k = e.target.dataset.k; if (!k) return;
  const i = +e.target.closest(".char").dataset.i;
  const old = SR.s.characters[i].name;
  SR.s.characters[i][k] = e.target.value;
  if (k === "name") {   // keep dialogue speakers in sync with a renamed character
    SR.s.episodes.forEach((ep) => (ep.scenes || []).forEach((sc) => (sc.lines || []).forEach((l) => {
      if (l.speaker === old) l.speaker = e.target.value;
    })));
  }
  touch();
});
$("#sr-chars").addEventListener("change", async (e) => {
  if (e.target.dataset.act !== "photo") return;
  const f = e.target.files[0]; if (!f) return;
  const i = +e.target.closest(".char").dataset.i;
  try {
    const d = await api("/api/upload", { kind: "image", data: await readFile(f) });
    SR.s.characters[i].photo = d.id; renderChars(); touch();
  } catch (err) { toast(err.message); }
});
$("#sr-chars").addEventListener("click", (e) => {
  if (!e.target.closest("[data-act=del-char]")) return;
  const i = +e.target.closest(".char").dataset.i;
  if (!confirm(`ลบตัวละคร "${SR.s.characters[i].name}"?`)) return;
  SR.s.characters.splice(i, 1); renderChars(); touch();
});
$("#sr-add-char").addEventListener("click", () => {
  SR.s.characters.push({ name: "ตัวละครใหม่", role: "", personality: "", look: "", gender: "female",
                         voice: "th-TH-AcharaNeural", pitch: "+0Hz", color: SR.s.characters.length % COLORS.length });
  renderChars(); touch();
});

// ---------- episodes list ----------
function epObj(n) { return SR.s.episodes.find((e) => e.number === n); }
function renderEps() {
  $("#sr-eps").innerHTML = SR.s.episodes.map((e) => {
    const badge = e.video ? '<span class="badge video">มีวิดีโอ</span>'
      : (e.scenes && e.scenes.length) ? '<span class="badge ok">บทพร้อม</span>' : '<span class="badge">ยังไม่เขียน</span>';
    return `<div class="ep-row ${SR.ep === e.number ? "active" : ""}" data-n="${e.number}">
      <span class="n">EP.${e.number}</span>
      <span class="t">${esc(e.title || "")}<small>${esc((e.outline || "").slice(0, 70))}</small></span>${badge}</div>`;
  }).join("");
}
$("#sr-eps").addEventListener("click", (e) => {
  const row = e.target.closest(".ep-row"); if (!row) return;
  SR.ep = +row.dataset.n; renderEps(); renderEpisode();
  $("#sr-ep").scrollIntoView({ behavior: "smooth", block: "start" });
});
$("#sr-add-ep").addEventListener("click", () => {
  const n = Math.max(0, ...SR.s.episodes.map((e) => e.number)) + 1;
  SR.s.episodes.push({ number: n, title: `ตอนที่ ${n}`, outline: "" });
  SR.ep = n; renderEps(); renderEpisode(); touch();
});

// ---------- episode editor ----------
function renderEpisode() {
  srHash();
  const ep = SR.ep && epObj(SR.ep);
  $("#sr-ep").hidden = !ep;
  if (!ep) return;
  $("#sr-ep-no").textContent = "EP." + ep.number;
  $("#sr-ep-title").value = ep.title || "";
  $("#sr-ep-outline").value = ep.outline || "";
  const has = !!(ep.scenes && ep.scenes.length);
  $("#sr-write span").textContent = has ? "เขียนบทใหม่" : "เขียนบทตอนนี้";
  $("#sr-scenes-wrap").hidden = !has;
  $("#sr-status").hidden = true;
  $("#sr-result").hidden = !ep.video;
  if (ep.video) showEpVideo(ep.video, "");
  if (!has) return;
  $("#sr-cliff").value = ep.cliffhanger || "";
  $("#sr-teaser").value = ep.next_teaser || "";
  $("#sr-summary").value = ep.summary || "";
  renderScenes();
}
function speakerOptions(cur) {
  const names = SR.s.characters.map((c) => c.name).concat([SR.narrator]);
  if (cur && !names.includes(cur)) names.push(cur);
  return names.map((n) => `<option ${n === cur ? "selected" : ""}>${esc(n)}</option>`).join("");
}
function renderScenes() {
  const ep = epObj(SR.ep);
  $("#sr-scenes").innerHTML = ep.scenes.map((sc, i) => {
    const media = sc.media
      ? (sc.media_kind === "video" || /\.(mp4|mov|webm|m4v)$/i.test(sc.media)
        ? `<video src="/uploads/${sc.media}" muted loop autoplay playsinline></video><span class="tag clip">คลิป</span>`
        : `<img src="/uploads/${sc.media}"><span class="tag clip">รูป</span>`)
      : `<span>+ แนบคลิป<br>จาก Flow</span>`;
    return `<div class="scene" data-i="${i}">
      <div class="scene-no">${i + 1}</div>
      <label class="slot"><input type="file" accept="video/*,image/*" hidden data-act="media">${media}
        ${sc.media ? `<button class="x" data-act="unmedia" title="เอาออก">${ICON_X}</button>` : ""}</label>
      <div class="scene-fields">
        <div class="char-row">
          <input data-k="location" value="${esc(sc.location)}" placeholder="สถานที่ · เวลา">
          <input data-k="caption" value="${esc(sc.caption)}" placeholder="ข้อความบนจอ (ไม่บังคับ)">
        </div>
        <div class="lines">${(sc.lines || []).map((l, j) => `
          <div class="line" data-j="${j}">
            <select data-l="speaker">${speakerOptions(l.speaker)}</select>
            <select data-l="emotion">${SR.emotions.map((m) => `<option ${m === l.emotion ? "selected" : ""}>${m}</option>`).join("")}</select>
            <input data-l="text" value="${esc(l.text)}" placeholder="บทพูด">
            <button class="x2" data-act="del-line" title="ลบบรรทัด">${ICON_X}</button>
          </div>`).join("")}
        </div>
        <div class="scene-opts">
          <button class="button small" data-act="add-line">+ บทพูด</button>
          <label class="check"><input type="checkbox" data-k="clip_audio" ${sc.clip_audio ? "checked" : ""}> ใช้เสียงจากคลิป</label>
          <button class="button small del" data-act="del-scene" title="ลบฉาก">${ICON_X}</button>
        </div>
        <details class="prompt">
          <summary>prompt วิดีโอ (Flow / Veo)</summary>
          <div class="shot">${esc(sc.shot || "")}</div>
          <textarea data-k="video_prompt" rows="5">${esc(sc.video_prompt || "")}</textarea>
          <button class="button small" data-act="copy-prompt">คัดลอก prompt</button>
        </details>
      </div>
    </div>`;
  }).join("");
}
const epField = { "#sr-ep-title": "title", "#sr-ep-outline": "outline", "#sr-cliff": "cliffhanger",
                  "#sr-teaser": "next_teaser", "#sr-summary": "summary" };
for (const [sel, k] of Object.entries(epField)) {
  $(sel).addEventListener("input", (e) => {
    epObj(SR.ep)[k] = e.target.value; touch();
    if (k === "title") renderEps();
  });
}
$("#sr-scenes").addEventListener("input", (e) => {
  const sceneEl = e.target.closest(".scene"); if (!sceneEl) return;
  const sc = epObj(SR.ep).scenes[+sceneEl.dataset.i];
  if (e.target.dataset.k) {
    sc[e.target.dataset.k] = e.target.type === "checkbox" ? e.target.checked : e.target.value;
  } else if (e.target.dataset.l) {
    sc.lines[+e.target.closest(".line").dataset.j][e.target.dataset.l] = e.target.value;
  } else return;
  touch();
});
$("#sr-scenes").addEventListener("change", async (e) => {
  if (e.target.dataset.k === "clip_audio") { epObj(SR.ep).scenes[+e.target.closest(".scene").dataset.i].clip_audio = e.target.checked; touch(); return; }
  if (e.target.dataset.act !== "media") return;
  const f = e.target.files[0]; if (!f) return;
  const sc = epObj(SR.ep).scenes[+e.target.closest(".scene").dataset.i];
  const slot = e.target.closest(".slot");
  slot.insertAdjacentHTML("beforeend", '<div class="busy"><span class="spinner"></span></div>');
  try {
    const kind = f.type.startsWith("video/") ? "video" : "image";
    if (kind === "video" && f.size > 150e6) throw new Error("คลิปใหญ่เกิน 150 MB");
    const d = await api("/api/upload", { kind, filename: f.name, data: await readFile(f) });
    Object.assign(sc, { media: d.id, media_kind: d.kind }); touch();
  } catch (err) { toast("แนบไม่ได้: " + err.message); }
  renderScenes();
});
$("#sr-scenes").addEventListener("click", async (e) => {
  const sceneEl = e.target.closest(".scene"); if (!sceneEl) return;
  const ep = epObj(SR.ep);
  const i = +sceneEl.dataset.i; const sc = ep.scenes[i];
  const act = e.target.closest("[data-act]")?.dataset.act;
  if (!act || act === "media") return;
  if (act === "unmedia") { e.preventDefault(); Object.assign(sc, { media: "", media_kind: "", clip_audio: false }); }
  else if (act === "add-line") sc.lines.push({ speaker: SR.s.characters[0]?.name || SR.narrator, emotion: "ปกติ", text: "" });
  else if (act === "del-line") sc.lines.splice(+e.target.closest(".line").dataset.j, 1);
  else if (act === "del-scene") { if (!confirm(`ลบฉาก ${i + 1}?`)) return; ep.scenes.splice(i, 1); }
  else if (act === "copy-prompt") { await navigator.clipboard.writeText(sc.video_prompt || ""); return toast(`คัดลอก prompt ฉาก ${i + 1}`); }
  renderScenes(); touch();
});
$("#sr-add-scene").addEventListener("click", () => {
  epObj(SR.ep).scenes.push({ location: "", caption: "", shot: "", video_prompt: "", media: "", media_kind: "",
                             clip_audio: false, lines: [{ speaker: SR.narrator, emotion: "ปกติ", text: "" }] });
  renderScenes(); touch();
});
$("#sr-copy-prompts").addEventListener("click", async () => {
  const ep = epObj(SR.ep);
  const text = ep.scenes.map((sc, i) => `--- EP${ep.number} ฉาก ${i + 1}: ${sc.location || ""} · ${sc.shot || ""}\n${sc.video_prompt || ""}`).join("\n\n");
  await navigator.clipboard.writeText(text); toast("คัดลอก prompt ทั้งตอนแล้ว");
});

$("#sr-write").addEventListener("click", async () => {
  const ep = epObj(SR.ep);
  if (ep.scenes && ep.scenes.length && !confirm("เขียนบทใหม่จะทับบทเดิม (รวมคลิปที่แนบไว้) ต่อเลยไหม?")) return;
  await saveNow();
  const btn = $("#sr-write"); const html = btn.innerHTML;
  btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> กำลังเขียน…';
  try {
    const d = await api("/api/series/episode", { id: SR.s.id, number: SR.ep, notes: $("#sr-ep-notes").value.trim(),
                                                  use_ai: settings.use_ai === "1", api_key: settings.api_key });
    const warn = d.logs.find((l) => l.startsWith("⚠️")); if (warn) toast(warn.slice(0, 140));
    SR.s = d.series; renderEps(); renderEpisode();
    const it = SR.list.find((x) => x.id === SR.s.id);
    if (it) { it.written = SR.s.episodes.filter((e) => e.scenes && e.scenes.length).length; renderList(); }
  } catch (e) { toast(e.message); }
  finally { btn.disabled = false; btn.innerHTML = html; renderEpisode(); }
});

$("#sr-render").addEventListener("click", async () => {
  await saveNow();
  const btn = $("#sr-render"); btn.disabled = true;
  $("#sr-result").hidden = true; $("#sr-status").hidden = false;
  $("#sr-bar").style.width = "0"; $("#sr-log").textContent = "เริ่ม…";
  const n = SR.ep;
  try {
    const { job } = await api("/api/series/render", { id: SR.s.id, number: n, options: {
      resolution: settings.resolution, bgm: settings.bgm, bgm_volume: +settings.bgm_volume * 0.8,
      show_names: settings.show_names !== "0" } });
    while (true) {
      await new Promise((r) => setTimeout(r, 700));
      const j = await fetch("/api/job/" + job).then((r) => r.json());
      $("#sr-bar").style.width = (j.progress * 100).toFixed(1) + "%";
      const log = $("#sr-log"); log.textContent = j.logs.join("\n"); log.scrollTop = log.scrollHeight;
      if (!j.done) continue;
      if (j.error) throw new Error(j.error);
      epObj(n).video = j.video; renderEps();
      if (SR.ep === n) showEpVideo(j.video, j.caption);
      break;
    }
  } catch (e) { toast("ผิดพลาด: " + e.message); }
  finally { btn.disabled = false; }
});
function showEpVideo(name, caption) {
  const src = "/output/" + encodeURIComponent(name);
  if (!$("#sr-video").src.endsWith(encodeURIComponent(name))) $("#sr-video").src = src;
  $("#sr-download").href = src + "?dl=1";
  $("#sr-download").setAttribute("download", name);
  if (caption) $("#sr-caption").value = caption;
  else fetch("/output/" + encodeURIComponent(name.replace(/\.mp4$/, "_caption.txt")))
    .then((r) => (r.ok ? r.text() : "")).then((t) => { $("#sr-caption").value = t; });
  $("#sr-result").hidden = false;
}
$("#sr-copy-cap").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("#sr-caption").value); toast("คัดลอกแล้ว");
});

$("#sr-delete").addEventListener("click", async () => {
  if (!SR.s || !confirm(`ลบซีรีส์ "${SR.s.title}" ทั้งเรื่อง? (วิดีโอที่สร้างแล้วยังอยู่ในโฟลเดอร์ output)`)) return;
  await api("/api/series/delete", { id: SR.s.id });
  SR.s = null; SR.ep = null;
  $("#sr-view").hidden = true; $("#sr-new").hidden = false;
  srLoadList();
});
