"use strict";
// ---------- stick man clips ----------
const ST = { cfg: null, s: JSON.parse(localStorage.getItem("tp_stick") || "null"), format: "story", len: "45" };
const ACTION_TH = {
  stand: "ยืน", talk: "พูด", walk: "เดิน", run: "วิ่ง", wave: "โบกมือ", point: "ชี้", think: "คิด", celebrate: "ดีใจ",
  shocked: "ตกใจ", sad: "เศร้า", cry: "ร้องไห้", angry: "โกรธ", shrug: "ยักไหล่", facepalm: "กุมขมับ", sit: "นั่ง",
  hold: "ถือของ", dance: "เต้น", fall: "ล้ม", sleep: "นอน",
};
const EMO_TH = { neutral: "เฉยๆ", happy: "ยิ้ม", sad: "เศร้า", angry: "โกรธ", surprised: "ตกใจ" };
const BG_TH = { white: "พื้นขาว", paper: "กระดาษ", sky: "ท้องฟ้า", night: "กลางคืน" };
const COLOR_TH = { black: "ดำ", red: "แดง", blue: "น้ำเงิน", green: "เขียว", orange: "ส้ม", purple: "ม่วง" };

const stSave = () => localStorage.setItem("tp_stick", JSON.stringify(ST.s));
const opt = (list, cur, label = {}) => list.map((v) => `<option value="${v}" ${v === cur ? "selected" : ""}>${label[v] || v}</option>`).join("");
const newActor = () => ({ name: "", x: 0.5, to_x: 0.5, action: "talk", emotion: "neutral", facing: "right",
                          prop: "none", color: "black", say: "" });
const newScene = () => ({ narration: "", caption: "", keywords: [], background: "white", split_left: "", split_right: "",
                          actors: [newActor()], objects: [] });

switcher("st-format", ST.format, (v) => { ST.format = v; });
switcher("st-len", ST.len, (v) => { ST.len = v; });

async function stInit() {
  ST.cfg = await api("/api/stick/config");
  if (ST.s) stShow();
}

function stShow() {
  $("#st-box").hidden = false;
  $("#st-title").value = ST.s.title || "";
  $("#st-post").value = ST.s.post_caption || "";
  $("#st-tags").value = (ST.s.hashtags || []).join(" ");
  stRenderScenes();
}

function stRenderScenes() {
  const C = ST.cfg;
  $("#st-scenes").innerHTML = ST.s.scenes.map((sc, i) => `
    <div class="scene st-scene" data-i="${i}">
      <div class="scene-no">${i + 1}</div>
      <div class="slot st-prev" title="ภาพตัวอย่าง (กดเพื่อรีเฟรช)"><img alt=""></div>
      <div class="scene-fields">
        <textarea data-k="narration" rows="2" placeholder="คำบรรยาย (เสียงพากย์ + ซับ)">${esc(sc.narration)}</textarea>
        <div class="st-grid">
          <input data-k="caption" value="${esc(sc.caption)}" placeholder="ข้อความใหญ่บนจอ">
          <input data-k="keywords" value="${esc((sc.keywords || []).join(", "))}" placeholder="คำไฮไลต์เหลือง (คั่น ,)">
          <select data-k="background">${opt(C.backgrounds, sc.background, BG_TH)}</select>
        </div>
        <div class="st-grid two">
          <input data-k="split_left" value="${esc(sc.split_left)}" placeholder="จอแบ่ง: ป้ายซ้าย (เช่น คนจน)">
          <input data-k="split_right" value="${esc(sc.split_right)}" placeholder="ป้ายขวา (เช่น คนรวย)">
        </div>
        <div class="st-list">${(sc.actors || []).map((a, j) => `
          <div class="st-actor" data-j="${j}" data-list="actors">
            <input data-a="name" value="${esc(a.name)}" placeholder="ชื่อ">
            <select data-a="action">${opt(C.actions, a.action, ACTION_TH)}</select>
            <select data-a="emotion">${opt(C.emotions, a.emotion, EMO_TH)}</select>
            <select data-a="color">${opt(C.colors, a.color, COLOR_TH)}</select>
            <select data-a="prop" title="ของในมือ">${opt(C.props, a.prop, { none: "มือเปล่า" })}</select>
            <label class="num" title="ตำแหน่ง 0 = ซ้ายสุด 1 = ขวาสุด">x<input data-a="x" type="number" min="0" max="1" step="0.05" value="${a.x}"></label>
            <label class="num" title="เดินไปที่ (เท่ากับ x = ไม่เดิน)">→<input data-a="to_x" type="number" min="0" max="1" step="0.05" value="${a.to_x ?? a.x}"></label>
            <select data-a="facing">${opt(["right", "left"], a.facing, { right: "หันขวา", left: "หันซ้าย" })}</select>
            <input data-a="say" class="say" value="${esc(a.say)}" placeholder="คำพูดในบอลลูน">
            <button class="x2" data-act="del-item" title="ลบ">${ICON_X}</button>
          </div>`).join("")}
          ${(sc.objects || []).map((o, j) => `
          <div class="st-obj" data-j="${j}" data-list="objects">
            <select data-a="type">${opt(C.objects, o.type)}</select>
            <label class="num">x<input data-a="x" type="number" min="0" max="1" step="0.05" value="${o.x}"></label>
            <label class="num" title="0 = วางบนพื้น">y<input data-a="y" type="number" min="0" max="1" step="0.05" value="${o.y}"></label>
            <select data-a="size">${opt(["small", "medium", "large"], o.size, { small: "เล็ก", medium: "กลาง", large: "ใหญ่" })}</select>
            <button class="x2" data-act="del-item" title="ลบ">${ICON_X}</button>
          </div>`).join("")}
        </div>
        <div class="scene-opts">
          <button class="button small" data-act="add-actor">+ ตัวละคร</button>
          <button class="button small" data-act="add-obj">+ สิ่งของ</button>
          <button class="button small" data-act="up" title="เลื่อนขึ้น">↑</button>
          <button class="button small del" data-act="del-scene" title="ลบฉาก">${ICON_X}</button>
        </div>
      </div>
    </div>`).join("");
  ST.s.scenes.forEach((_, i) => stPreview(i));
}

const prevTimers = {};
function stPreview(i, delay = 0) {
  clearTimeout(prevTimers[i]);
  prevTimers[i] = setTimeout(async () => {
    const img = document.querySelector(`.st-scene[data-i="${i}"] .st-prev img`);
    if (!img || !ST.s.scenes[i]) return;
    try { img.src = (await api("/api/stick/preview", { scene: ST.s.scenes[i] })).image; }
    catch (e) { img.removeAttribute("src"); }
  }, delay);
}

$("#st-scenes").addEventListener("input", (e) => {
  const row = e.target.closest(".st-scene"); if (!row) return;
  const i = +row.dataset.i, sc = ST.s.scenes[i], el = e.target;
  if (el.dataset.k) {
    sc[el.dataset.k] = el.dataset.k === "keywords" ? el.value.split(",").map((x) => x.trim()).filter(Boolean) : el.value;
  } else if (el.dataset.a) {
    const item = el.closest("[data-list]");
    const obj = sc[item.dataset.list][+item.dataset.j];
    const before = obj.x;
    obj[el.dataset.a] = el.type === "number" ? +el.value : el.value;
    if (el.dataset.a === "x" && item.dataset.list === "actors" && obj.to_x === before) {   // not walking: move both
      obj.to_x = obj.x; item.querySelector('[data-a="to_x"]').value = obj.x;
    }
  }
  stSave();
  if (el.dataset.k !== "narration") stPreview(i, 350);
});

$("#st-scenes").addEventListener("click", (e) => {
  const prev = e.target.closest(".st-prev");
  const btn = e.target.closest("[data-act]");
  const row = e.target.closest(".st-scene"); if (!row) return;
  const i = +row.dataset.i, sc = ST.s.scenes[i];
  if (prev) return stPreview(i);
  if (!btn) return;
  const act = btn.dataset.act;
  if (act === "add-actor") { if (sc.actors.length >= 4) return toast("ฉากละไม่เกิน 4 ตัว"); sc.actors.push(newActor()); }
  if (act === "add-obj") sc.objects.push({ type: "money", x: 0.75, y: 0, size: "medium" });
  if (act === "del-item") { const it = btn.closest("[data-list]"); sc[it.dataset.list].splice(+it.dataset.j, 1); }
  if (act === "del-scene") { if (ST.s.scenes.length <= 1) return toast("ต้องมีอย่างน้อย 1 ฉาก"); ST.s.scenes.splice(i, 1); }
  if (act === "up" && i > 0) [ST.s.scenes[i - 1], ST.s.scenes[i]] = [ST.s.scenes[i], ST.s.scenes[i - 1]];
  stSave(); stRenderScenes();
});

$("#st-title").addEventListener("input", (e) => { ST.s.title = e.target.value; stSave(); });
$("#st-post").addEventListener("input", (e) => { ST.s.post_caption = e.target.value; stSave(); });
$("#st-tags").addEventListener("input", (e) => { ST.s.hashtags = e.target.value.split(/\s+/).filter(Boolean); stSave(); });
$("#st-add-scene").addEventListener("click", () => { ST.s.scenes.push(newScene()); stSave(); stRenderScenes(); });
$("#st-clear").addEventListener("click", () => {
  if (!confirm("ล้างสคริปต์สติกแมนทั้งหมด?")) return;
  ST.s = null; stSave(); $("#st-box").hidden = true;
});

$("#st-write").addEventListener("click", async () => {
  const topic = $("#st-topic").value.trim();
  if (!topic) return toast("ใส่หัวข้อก่อน");
  if (ST.s && !confirm("เขียนใหม่ทับสคริปต์เดิม?")) return;
  const btn = $("#st-write"), html = btn.innerHTML;
  btn.disabled = true; btn.querySelector("span").textContent = "กำลังเขียน…";
  try {
    const r = await api("/api/stick/script", { topic, format: ST.format, seconds: +ST.len, notes: $("#st-notes").value,
                                               use_ai: settings.use_ai === "1", api_key: settings.api_key });
    (r.logs || []).filter((l) => l.startsWith("⚠️")).forEach((l) => toast(l));
    ST.s = r.script; stSave(); stShow();
    $("#st-result").hidden = true;
  } catch (e) { toast("ผิดพลาด: " + e.message); }
  finally { btn.disabled = false; btn.innerHTML = html; }
});

$("#st-render").addEventListener("click", async () => {
  const btn = $("#st-render"); btn.disabled = true;
  $("#st-result").hidden = true; $("#st-status").hidden = false;
  $("#st-bar").style.width = "0"; $("#st-log").textContent = "เริ่ม…";
  try {
    const { job } = await api("/api/stick/render", { script: ST.s, options: {
      voice: settings.voice, rate: settings.rate, resolution: settings.resolution,
      bgm: settings.bgm, bgm_volume: +settings.bgm_volume * 0.8 } });
    while (true) {
      await new Promise((r) => setTimeout(r, 700));
      const j = await fetch("/api/job/" + job).then((r) => r.json());
      $("#st-bar").style.width = (j.progress * 100).toFixed(1) + "%";
      const log = $("#st-log"); log.textContent = j.logs.join("\n"); log.scrollTop = log.scrollHeight;
      if (!j.done) continue;
      if (j.error) throw new Error(j.error);
      const src = "/output/" + encodeURIComponent(j.video);
      $("#st-video").src = src;
      $("#st-download").href = src + "?dl=1"; $("#st-download").setAttribute("download", j.video);
      $("#st-caption").value = j.caption;
      $("#st-result").hidden = false;
      break;
    }
  } catch (e) { toast("ผิดพลาด: " + e.message); }
  finally { btn.disabled = false; }
});
$("#st-copy-cap").addEventListener("click", async () => {
  await navigator.clipboard.writeText($("#st-caption").value); toast("คัดลอกแล้ว");
});

stInit().catch((e) => toast("โหลดสติกแมนไม่ได้: " + e.message));
