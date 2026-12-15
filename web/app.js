"use strict";
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];

const ICON_X = '<svg viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const EFFECTS = { zoom_in: "ซูมเข้า", zoom_out: "ซูมออก", pan_left: "เลื่อนซ้าย", pan_right: "เลื่อนขวา" };

const state = {
  channel: "tiktok", style: "fun", duration: "30", link: "", free_shipping: "0",
  images: [],          // upload ids
  script: null,
};
const defaults = { theme: "auto", voice: "th-TH-PremwadeeNeural", rate: "+10%", resolution: "",
                   use_ai: "1", api_key: "", bgm: "", bgm_name: "", bgm_volume: "0.15", price_card: "1" };
const settings = Object.assign({}, defaults, JSON.parse(localStorage.getItem("tp_settings") || "{}"));
const saveSettings = () => localStorage.setItem("tp_settings", JSON.stringify(settings));

// ---------- helpers ----------
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg; t.classList.add("show");
  clearTimeout(t._h); t._h = setTimeout(() => t.classList.remove("show"), 2400);
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await r.json();
  if (!r.ok || data.error) throw new Error(data.error || r.statusText);
  return data;
}
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
const readFile = (f) => new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = no; r.readAsDataURL(f); });

function switcher(id, value, onChange) {
  const el = $("#" + id);
  const set = (v) => el.querySelectorAll("button").forEach((b) => b.classList.toggle("active", b.dataset.v === String(v)));
  set(value);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    set(b.dataset.v); onChange(b.dataset.v);
  });
  return set;
}

// ---------- tabs & theme ----------
$$(".tab").forEach((t) => t.addEventListener("click", () => {
  $$(".tab").forEach((x) => x.classList.toggle("active", x === t));
  $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + t.dataset.page));
  history.replaceState(null, "", t.dataset.page === "create" ? location.pathname : "#" + t.dataset.page);
}));
window.addEventListener("load", () => {     // open the tab named in the URL, e.g. /#series
  const t = location.hash && document.querySelector(`.tab[data-page="${location.hash.slice(1).split("/")[0]}"]`);
  if (t) t.click();
});
const media = matchMedia("(prefers-color-scheme: dark)");
function applyTheme() {
  const dark = settings.theme === "dark" || (settings.theme === "auto" && media.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}
media.addEventListener("change", applyTheme);
applyTheme();

// ---------- omnibox ----------
const linkInput = $("#link");
linkInput.addEventListener("input", () => $("#omnibox").classList.toggle("has-text", !!linkInput.value.trim()));
$("#paste").addEventListener("click", async () => {
  try {
    linkInput.value = (await navigator.clipboard.readText()).trim();
    linkInput.dispatchEvent(new Event("input"));
    if (linkInput.value) $("#omnibox").requestSubmit();
  } catch { toast("เบราว์เซอร์ไม่อนุญาตให้อ่านคลิปบอร์ด กด Ctrl+V แทน"); linkInput.focus(); }
});
const setChannel = switcher("channel", state.channel, (v) => { state.channel = v; });

function note(msg, error = false) {
  const n = $("#note");
  n.hidden = !msg; n.textContent = msg || ""; n.classList.toggle("error", error);
}

$("#omnibox").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = linkInput.value.trim();
  if (!v) return linkInput.focus();
  const isLink = /^(https?:\/\/)?([\w-]+\.)*(shopee\.[a-z.]+|shp\.ee)\b/i.test(v) || /^https?:\/\//i.test(v);
  note("");
  if (!isLink) {
    $("#f-name").value = v; state.link = "";
    openEditor(); $("#f-details").focus();
    return;
  }
  const go = $("#go"); go.classList.add("loading");
  try {
    const d = await api("/api/shopee", { url: v });
    $("#f-name").value = d.name || "";
    if (d.price) $("#f-price").value = d.price;
    if (d.description) $("#f-details").value = d.description;
    if (d.rating) $("#f-rating").value = d.rating;
    if (d.reviews) $("#f-reviews").value = d.reviews;
    state.link = d.link;
    state.images.push(...d.images.filter((i) => !state.images.includes(i)));
    state.channel = "shopee"; setChannel("shopee");
    renderImages(); openEditor();
    note(d.note || `ดึงข้อมูลแล้ว${d.images.length ? ` · รูป ${d.images.length} รูป` : ""}`);
    if (!d.name) $("#f-name").focus();
  } catch (err) {
    note(err.message, true);
  } finally { go.classList.remove("loading"); }
});

function openEditor() { $("#editor").hidden = false; }

// ---------- product form ----------
switcher("style", state.style, (v) => { state.style = v; });
switcher("duration", state.duration, (v) => { state.duration = v; });
switcher("free_shipping", state.free_shipping, (v) => { state.free_shipping = v; });

function renderImages() {
  const box = $("#images");
  box.querySelectorAll(".thumb").forEach((t) => t.remove());
  const add = box.querySelector(".img-add");
  state.images.forEach((id, i) => {
    const d = document.createElement("div");
    d.className = "thumb";
    d.innerHTML = `<img src="/uploads/${id}"><span class="idx">${i + 1}</span><button class="x" title="ลบ">${ICON_X}</button>`;
    d.querySelector(".x").onclick = () => { state.images.splice(i, 1); renderImages(); renderScript(); };
    box.insertBefore(d, add);
  });
}
async function addImageFiles(files) {
  for (const f of files) {
    if (!f.type.startsWith("image/")) continue;
    try {
      const { id } = await api("/api/upload", { kind: "image", data: await readFile(f) });
      state.images.push(id); renderImages(); renderScript();
    } catch (e) { toast("อัปโหลดรูปไม่ได้: " + e.message); }
  }
}
$("#img-input").addEventListener("change", (e) => { addImageFiles(e.target.files); e.target.value = ""; });
const imgBox = $("#images");
["dragenter", "dragover"].forEach((ev) => imgBox.addEventListener(ev, (e) => { e.preventDefault(); imgBox.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) => imgBox.addEventListener(ev, () => imgBox.classList.remove("drag")));
imgBox.addEventListener("drop", (e) => { e.preventDefault(); addImageFiles(e.dataTransfer.files); });
document.addEventListener("paste", (e) => {           // paste an image straight from the clipboard
  if ($("#editor").hidden) return;
  const files = [...e.clipboardData.files].filter((f) => f.type.startsWith("image/"));
  if (files.length) addImageFiles(files);
});

function product() {
  return {
    name: $("#f-name").value.trim(), price: $("#f-price").value.trim(), promo: $("#f-promo").value.trim(),
    details: $("#f-details").value.trim(), audience: $("#f-audience").value.trim(),
    style: state.style, duration: +state.duration, channel: state.channel, link: state.link,
    images: state.images,
    rating: $("#f-rating").value.trim(), reviews: $("#f-reviews").value.trim(), sold: $("#f-sold").value.trim(),
    free_shipping: state.free_shipping === "1",
  };
}
function options() {
  return { use_ai: settings.use_ai === "1", api_key: settings.api_key, voice: settings.voice, rate: settings.rate,
           resolution: settings.resolution, bgm: settings.bgm, bgm_volume: +settings.bgm_volume,
           price_card: settings.price_card === "1" };
}

// ---------- script editor ----------
function slotHtml(sc, i) {
  const n = state.images.length;
  let inner;
  if (sc.media && sc.media_kind === "video") {
    inner = `<video src="/uploads/${sc.media}" muted loop autoplay playsinline></video><span class="tag clip">คลิป</span>`;
  } else if (sc.media) {
    inner = `<img src="/uploads/${sc.media}"><span class="tag clip">รูป</span>`;
  } else if (n) {
    inner = `<img src="/uploads/${state.images[(sc.image_index || 0) % n]}"><span class="tag">+ คลิป</span>`;
  } else {
    inner = `<span>+ แนบคลิป<br>/ รูป</span>`;
  }
  const x = sc.media ? `<button class="x" data-act="unmedia" title="เอาคลิปออก">${ICON_X}</button>` : "";
  return `<label class="slot" title="แนบคลิปจาก Flow / Dream Render หรือรูป">
            <input type="file" accept="video/*,image/*" hidden data-act="media">${inner}${x}</label>`;
}

function renderScript() {
  const s = state.script; const box = $("#script-box");
  if (!s) { box.hidden = true; return; }
  box.hidden = false;
  const n = Math.max(1, state.images.length);
  const last = s.scenes.length - 1;
  $("#scenes").innerHTML = s.scenes.map((sc, i) => `
    <div class="scene" data-i="${i}">
      <div class="scene-no">${i + 1}</div>
      ${slotHtml(sc, i)}
      <div class="scene-fields">
        ${i === 0 ? '<span class="sub">ฉาก hook · ใช้หัวข้อใหญ่ด้านบนแทนป้าย</span>'
          : i === last ? '<span class="sub">ฉากปิด · แสดงเช็กลิสต์ + ปุ่มสั่งซื้อแทนป้าย</span>'
          : `<input class="chip" data-k="chip" value="${esc(sc.chip)}" placeholder="ป้ายบนจอ เช่น ฝาซีลสนิท · เอียงไม่หยด">`}
        <textarea data-k="narration" rows="2" placeholder="คำพากย์ (ขึ้นเป็นซับด้วย)">${esc(sc.narration)}</textarea>
        <input data-k="keywords" value="${esc((sc.keywords || []).join(", "))}" placeholder="คำไฮไลต์สีเหลือง (คั่นด้วย ,)">
        <div class="scene-opts">
          <select data-k="image_index" title="รูปที่ใช้เมื่อไม่มีคลิป">${Array.from({ length: n }, (_, k) =>
            `<option value="${k}" ${(sc.image_index || 0) % n === k ? "selected" : ""}>รูป ${k + 1}</option>`).join("")}</select>
          <select data-k="effect">${Object.entries(EFFECTS).map(([k, v]) =>
            `<option value="${k}" ${sc.effect === k ? "selected" : ""}>${v}</option>`).join("")}</select>
          <button class="button small del" title="ลบฉาก">${ICON_X}</button>
        </div>
        <details class="prompt">
          <summary>prompt วิดีโอสำหรับ Flow / Dream Render</summary>
          <div class="shot">${esc(sc.shot || "")}</div>
          <textarea data-k="video_prompt" rows="4" placeholder="English prompt for the AI video generator">${esc(sc.video_prompt || "")}</textarea>
          <button class="button small" data-act="copy-prompt">คัดลอก prompt</button>
        </details>
      </div>
    </div>`).join("");
  $("#s-hook-title").value = s.hook_title || "";
  $("#s-hook-sub").value = s.hook_subtitle || "";
  $("#s-checklist").value = (s.checklist || []).join("\n");
  $("#s-cta").value = s.cta || "";
  $("#s-tags").value = (s.hashtags || []).join(" ");
  $("#s-caption").value = s.post_caption || "";
}
$("#scenes").addEventListener("input", (e) => {
  const k = e.target.dataset.k; if (!k) return;
  const i = +e.target.closest(".scene").dataset.i;
  const v = e.target.value;
  state.script.scenes[i][k] = k === "image_index" ? +v
    : k === "keywords" ? v.split(",").map((x) => x.trim()).filter(Boolean) : v;
  if (k === "image_index") renderScript();
});
$("#scenes").addEventListener("change", async (e) => {
  if (e.target.dataset.act !== "media") return;
  const f = e.target.files[0]; if (!f) return;
  const i = +e.target.closest(".scene").dataset.i;
  const slot = e.target.closest(".slot");
  slot.insertAdjacentHTML("beforeend", '<div class="busy"><span class="spinner"></span></div>');
  try {
    const kind = f.type.startsWith("video/") ? "video" : "image";
    if (kind === "video" && f.size > 150e6) throw new Error("คลิปใหญ่เกิน 150 MB");
    const d = await api("/api/upload", { kind, filename: f.name, data: await readFile(f) });
    Object.assign(state.script.scenes[i], { media: d.id, media_kind: d.kind });
  } catch (err) { toast("แนบไม่ได้: " + err.message); }
  renderScript();
});
$("#scenes").addEventListener("click", async (e) => {
  const sceneEl = e.target.closest(".scene"); if (!sceneEl) return;
  const i = +sceneEl.dataset.i;
  if (e.target.closest("[data-act=unmedia]")) {
    e.preventDefault();
    Object.assign(state.script.scenes[i], { media: "", media_kind: "" }); renderScript();
  } else if (e.target.closest("[data-act=copy-prompt]")) {
    await navigator.clipboard.writeText(state.script.scenes[i].video_prompt || ""); toast("คัดลอก prompt ฉาก " + (i + 1));
  } else if (e.target.closest(".del")) {
    state.script.scenes.splice(i, 1); renderScript();
  }
});
$("#add-scene").addEventListener("click", () => {
  const last = state.script.scenes.length - 1;   // insert before the closing scene
  state.script.scenes.splice(Math.max(1, last), 0,
    { narration: "", chip: "", keywords: [], shot: "", video_prompt: "", image_index: 0, effect: "zoom_in", media: "" });
  renderScript();
});
$("#copy-prompts").addEventListener("click", async () => {
  const text = state.script.scenes.map((s, i) => `--- ฉาก ${i + 1}: ${s.shot || ""}\n${s.video_prompt || ""}`).join("\n\n");
  await navigator.clipboard.writeText(text); toast("คัดลอก prompt ทั้งหมดแล้ว");
});
$("#s-hook-title").addEventListener("input", (e) => { state.script.hook_title = e.target.value; });
$("#s-hook-sub").addEventListener("input", (e) => { state.script.hook_subtitle = e.target.value; });
$("#s-checklist").addEventListener("input", (e) => {
  state.script.checklist = e.target.value.split("\n").map((x) => x.trim()).filter(Boolean);
});
$("#s-cta").addEventListener("input", (e) => { state.script.cta = e.target.value; });
$("#s-tags").addEventListener("input", (e) => { state.script.hashtags = e.target.value.split(/\s+/).filter(Boolean); });
$("#s-caption").addEventListener("input", (e) => { state.script.post_caption = e.target.value; });

function busy(b) { $("#btn-script").disabled = b; $("#btn-render").disabled = b; }

$("#btn-script").addEventListener("click", async () => {
  const p = product(); if (!p.name) { toast("ใส่ชื่อสินค้าก่อน"); return $("#f-name").focus(); }
  busy(true);
  const btn = $("#btn-script"); const html = btn.innerHTML;
  btn.innerHTML = '<span class="spinner"></span> กำลังเขียน…';
  try {
    const d = await api("/api/script", { product: p, use_ai: settings.use_ai === "1", api_key: settings.api_key });
    state.script = d.script; renderScript();
    const warn = d.logs.find((l) => l.startsWith("⚠️"));
    if (warn) toast(warn.slice(0, 120));
    $("#script-box").scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (e) { toast(e.message); }
  finally { btn.innerHTML = html; busy(false); }
});

// ---------- render ----------
$("#btn-render").addEventListener("click", async () => {
  const p = product(); if (!p.name) { toast("ใส่ชื่อสินค้าก่อน"); return $("#f-name").focus(); }
  if (state.script && !state.script.scenes.length) return toast("สคริปต์ไม่มีฉาก");
  busy(true);
  $("#result").hidden = true; $("#status").hidden = false;
  $("#bar").style.width = "0"; $("#log").textContent = "เริ่ม…";
  $("#status").scrollIntoView({ behavior: "smooth", block: "start" });
  try {
    const { job } = await api("/api/render", { product: p, script: state.script, options: options() });
    while (true) {
      await new Promise((r) => setTimeout(r, 600));
      const j = await fetch("/api/job/" + job).then((r) => r.json());
      $("#bar").style.width = (j.progress * 100).toFixed(1) + "%";
      const log = $("#log"); log.textContent = j.logs.join("\n"); log.scrollTop = log.scrollHeight;
      if (!j.done) continue;
      if (j.error) throw new Error(j.error);
      showResult(j); break;
    }
  } catch (e) { toast("ผิดพลาด: " + e.message); }
  finally { busy(false); }
});
function showResult(j) {
  const src = "/output/" + encodeURIComponent(j.video);
  $("#video").src = src;
  $("#download").href = src + "?dl=1";
  $("#download").setAttribute("download", j.video);
  $("#out-caption").value = j.caption;
  $("#result").hidden = false;
  $("#result").scrollIntoView({ behavior: "smooth", block: "start" });
}
$("#copy").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("#out-caption").value); toast("คัดลอกแล้ว");
});

// ---------- settings ----------
switcher("theme", settings.theme, (v) => { settings.theme = v; saveSettings(); applyTheme(); });
switcher("rate", settings.rate, (v) => { settings.rate = v; saveSettings(); });
switcher("use_ai", settings.use_ai, (v) => { settings.use_ai = v; saveSettings(); });
switcher("price_card", settings.price_card, (v) => { settings.price_card = v; saveSettings(); });
$("#api_key").value = settings.api_key;
$("#api_key").addEventListener("input", (e) => { settings.api_key = e.target.value.trim(); saveSettings(); });

const vol = $("#bgm-volume");
const volLabel = () => { $("#bgm-vol-label").textContent = Math.round(vol.value * 100) + "%"; };
vol.value = settings.bgm_volume; volLabel();
vol.addEventListener("input", () => { settings.bgm_volume = vol.value; saveSettings(); volLabel(); });
function showBgm() {
  $("#bgm-name").textContent = settings.bgm_name || "ไม่มี";
  $("#bgm-clear").hidden = !settings.bgm;
}
showBgm();
$("#bgm-input").addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = ""; if (!f) return;
  $("#bgm-name").textContent = "กำลังอัปโหลด…";
  try {
    const { id } = await api("/api/upload", { kind: "audio", filename: f.name, data: await readFile(f) });
    Object.assign(settings, { bgm: id, bgm_name: f.name }); saveSettings();
  } catch (err) { toast(err.message); }
  showBgm();
});
$("#bgm-clear").addEventListener("click", () => { Object.assign(settings, { bgm: "", bgm_name: "" }); saveSettings(); showBgm(); });

api("/api/config").then((cfg) => {
  $("#voice").innerHTML = Object.entries(cfg.voices).map(([label, id]) => `<button data-v="${id}">${esc(label)}</button>`).join("");
  switcher("voice", settings.voice, (v) => { settings.voice = v; saveSettings(); });
  if (!settings.resolution) settings.resolution = cfg.resolutions[0];
  $("#resolution").innerHTML = cfg.resolutions.map((r) => `<button data-v="${esc(r)}">${esc(r)}</button>`).join("");
  switcher("resolution", settings.resolution, (v) => { settings.resolution = v; saveSettings(); });
});

linkInput.focus();
