/* Ilha — painel do Premiere (UXP): sincronizar, reconectar, músicas, áudio e legendas.
 * A parte pesada roda no app Ilha (motor em segundo plano); a conversa é por arquivos em BR. */
const ppro = require("premierepro");
const fs = require("fs");
const os = require("os");
const uxp = require("uxp");

const HOME = String(os.homedir());
const BR = HOME + "/Library/Application Support/Ilha/ponte";
const APP_PATH = "/Applications/Ilha.app";
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CLIP = ppro.Constants.TrackItemType.CLIP;
const TABS = ["sync", "link", "music", "voice", "cap"];
const BTNS = ["b-sync", "b-link", "b-music", "b-voice", "b-trans", "b-cap"];
let busy = false, tab = "sync", toTimeline = true;

/* ---------------- motor ---------------- */
const exists = (p) => { try { fs.lstatSync(p); return true; } catch (_) { return false; } };
const readJSON = (p) => { try { return JSON.parse(fs.readFileSync(p, { encoding: "utf-8" })); } catch (_) { return null; } };
async function mkdirp(p) {
  let cur = "";
  for (const s of p.split("/").filter(Boolean)) { cur += "/" + s; if (!exists(cur)) { try { await fs.mkdir(cur); } catch (_) { /* já existe */ } } }
}
const alive = () => { const a = readJSON(BR + "/alive.json"); return !!a && Date.now() / 1000 - a.t < 6; };
async function ensureMotor() {
  await mkdirp(BR);
  if (alive()) return;
  say("Ligando o motor…");
  await fs.writeFile(BR + "/chamada.json", "{}", { encoding: "utf-8" });   // avisa que é o painel chamando, não um clique no Dock
  const err = await uxp.shell.openPath(APP_PATH, "Liga o motor da Ilha, que analisa o áudio e baixa as músicas.");
  if (err) throw new Error("Não consegui abrir a Ilha em Aplicativos: " + err);
  for (let i = 0; i < 360; i++) { await sleep(500); if (alive()) return; }   // na primeira vez pode baixar componentes
  throw new Error("O motor não ligou. Abra a Ilha pela pasta Aplicativos e tente de novo.");
}
async function ask(cmd, data, secs) {
  const id = Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  const req = BR + "/req-" + id, res = BR + "/res-" + id + ".json";
  await fs.writeFile(req + ".tmp", JSON.stringify(Object.assign({ cmd }, data || {})), { encoding: "utf-8" });
  await fs.rename(req + ".tmp", req + ".json");
  for (let i = 0; i < (secs || 15) * 10; i++) {
    await sleep(100);
    const r = readJSON(res);
    if (r) { try { await fs.unlink(res); } catch (_) { /* tudo bem */ } if (!r.ok) throw new Error(r.error); return r; }
  }
  throw new Error("O motor não respondeu. Tente de novo.");
}
async function job(cmd, data) {
  await ensureMotor();
  const id = (await ask(cmd, data)).task;
  show("b-cancel", true);
  try {
    for (;;) {
      await sleep(400);
      const t = (await ask("task")).task;
      if (t.id !== id) throw new Error("A tarefa foi interrompida.");
      if (t.status === "error") throw new Error(t.error);
      if (t.status === "done") return t.result;
      bar(t.progress * 0.9); say(t.msg);
    }
  } finally { show("b-cancel", false); }
}

/* ---------------- tela ---------------- */
function show(id, on) {
  const el = $(id), c = el.className.split(" ").filter((x) => x && x !== "hide");
  if (!on) c.push("hide");
  el.className = c.join(" ");
}
function say(t, kind) { $("msg").textContent = t || ""; $("msg").className = "msg" + (kind ? " " + kind : ""); }
function bar(f) { show("bar", f != null); if (f != null) $("bar").children[0].style.width = Math.round(Math.min(1, f) * 100) + "%"; }
function list(id, rows) {
  const box = $(id);
  while (box.firstChild) box.removeChild(box.firstChild);
  for (const r of rows) {
    const d = document.createElement("div"); d.className = "row";
    const n = document.createElement("div"); n.className = "n"; n.textContent = r.name; d.appendChild(n);
    if (r.side) { const s = document.createElement("div"); s.className = "s"; s.textContent = r.side; d.appendChild(s); }
    if (r.btn) { const b = document.createElement("div"); b.className = "b"; b.textContent = r.btn; b.addEventListener("click", r.act); d.appendChild(b); }
    box.appendChild(d);
  }
}
async function run(fn) {
  if (busy) return;
  busy = true; bar(0.02); say(""); list("list", []);
  for (const b of BTNS) $(b).className = "btn off";
  try { say(await fn(), "ok"); bar(null); } catch (e) { bar(null); say((e && e.message) || String(e), "err"); }
  busy = false;
  for (const b of BTNS) $(b).className = "btn";
  refresh();
}
const base = (p) => String(p).split(/[\\/]/).pop();
const plural = (n, a, b) => n + " " + (n === 1 ? a : b);

/* ---------------- Premiere ---------------- */
async function current(need) {
  const proj = await ppro.Project.getActiveProject();
  const seq = proj ? await proj.getActiveSequence() : null;
  if (need && !proj) throw new Error("Abra um projeto primeiro.");
  if (need === "seq" && !seq) throw new Error("Abra uma sequência na timeline.");
  return { proj, seq };
}
function transact(proj, name, build) {
  let ok = false;
  proj.lockedAccess(() => { ok = proj.executeTransaction((ca) => build(ca), "Ilha: " + name); });
  if (ok === false) throw new Error("O Premiere não aceitou a mudança (" + name + ").");
}
const big = (t) => BigInt(t.ticks);
const tt = (b) => ppro.TickTime.createWithTicks(String(b));
async function readItems(seq, only) {
  const out = [];
  for (const kind of only ? [only] : ["video", "audio"]) {
    const V = kind === "video";
    const n = await (V ? seq.getVideoTrackCount() : seq.getAudioTrackCount());
    for (let i = 0; i < n; i++) {
      const tr = await (V ? seq.getVideoTrack(i) : seq.getAudioTrack(i));
      for (const it of (await tr.getTrackItems(CLIP, false)) || []) out.push({ it, kind, track: i, start: big(await it.getStartTime()) });
    }
  }
  return out;
}
async function mediaPath(it) {
  try { const c = ppro.ClipProjectItem.cast(await it.getProjectItem()); return (c && (await c.getMediaFilePath())) || ""; } catch (_) { return ""; }
}

/* ---------------- 1. sincronizar ---------------- */
async function doSync() {
  const { proj, seq } = await current("seq");
  say("Lendo a timeline…");
  const tb = BigInt(await seq.getTimebase());
  const fps = 254016000000 / Number(tb);
  const fr = (b) => Math.round(Number(b) / Number(tb));
  const items = await readItems(seq);
  if (!items.length) throw new Error("A sequência está vazia.");
  const clips = [];
  let end = 0n;
  for (let i = 0; i < items.length; i++) {
    const x = items[i], e = big(await x.it.getEndTime()), a = big(await x.it.getInPoint());
    if (e > end) end = e;
    clips.push({ id: "c" + i, kind: x.kind, track: x.track, name: await x.it.getName(), path: await mediaPath(x.it),
      start: fr(x.start), end: fr(e), in: fr(a), out: fr(a) + fr(e) - fr(x.start) });
  }
  const r = await job("sync", { clips, fps });
  say("Criando a cópia da sequência…"); bar(0.92);

  // tudo acontece numa cópia
  const ids = (await proj.getSequences()).map((s) => String(s.guid));
  transact(proj, "copiar a sequência", (ca) => ca.addAction(seq.createCloneAction()));
  let copy = null;
  for (let i = 0; i < 25 && !copy; i++) { await sleep(200); copy = (await proj.getSequences()).find((s) => !ids.includes(String(s.guid))); }
  if (!copy) throw new Error("O Premiere não criou a cópia da sequência. Nada foi mudado.");

  // destino de cada clipe; primeiro todos vão para longe, depois cada um para o seu lugar (assim nenhum passa por cima de outro)
  const key = (x) => x.kind + x.track + "@";
  const plan = [];
  let far = end;
  r.groups.forEach((g, gi) => g.ids.forEach((id) => {
    const i = +id.slice(1), s = items[i].start, to = s + BigInt(g.delta) * tb;
    const e = to + BigInt(clips[i].end - clips[i].start) * tb;
    if (e > far) far = e;
    plan.push({ gi, k: key(items[i]), from: s, to: to < 0n ? 0n : to });
  }));
  const off = (far / tb + BigInt(Math.ceil(fps * 10))) * tb;
  for (const p of plan) p.away = p.from + off;
  say("Alinhando os clipes…"); bar(0.95);
  await settle(proj, copy, plan, "from", "away", true);
  await settle(proj, copy, plan, "away", "to", false);
  try { await proj.openSequence(copy); } catch (_) { /* fica no projeto */ }
  try { await proj.setActiveSequence(copy); } catch (_) { /* idem */ }

  const loose = r.groups.filter((g) => g.status !== "ok");
  list("list", loose.map((g) => ({ name: g.name, side: g.status })));
  const ok = r.groups.length - loose.length;
  return plural(ok, "clipe sincronizado", "clipes sincronizados") + " na cópia “" + copy.name + "”." +
    (loose.length ? " Estes ficaram no fim da timeline para você posicionar:" : "");
}
// leva os clipes de uma posição para outra e confere; se o Premiere levar vídeo e áudio juntos, não move duas vezes
async function settle(proj, seq, plan, A, B, desc) {
  const order = plan.slice().sort((a, b) => (a[A === "from" ? "from" : "to"] < b[A === "from" ? "from" : "to"] ? -1 : 1));
  if (desc) order.reverse();
  let left = order;
  for (let pass = 0; pass < 12 && left.length; pass++) {
    const now = {};
    for (const x of await readItems(seq)) now[x.kind + x.track + "@" + x.start] = x.it;
    left = left.filter((p) => p[A] !== p[B] && !(now[p.k + p[B]] && !now[p.k + p[A]]));
    if (!left.length) return;
    const seen = {}, go = [];
    for (const p of left) if (!seen[p.gi] && now[p.k + p[A]]) { seen[p.gi] = 1; go.push(p); }
    if (!go.length) break;
    transact(proj, "alinhar clipes", (ca) => { for (const p of go) ca.addAction(now[p.k + p[A]].createMoveAction(tt(p[B] - p[A]))); });
    await sleep(150);
  }
  if (left.length) throw new Error("O Premiere não moveu " + plural(left.length, "clipe", "clipes") + ". A cópia ficou incompleta; a sua sequência original está intacta.");
}

/* ---------------- 2. reconectar ---------------- */
async function offline(proj) {
  const out = [];
  const walk = async (folder) => {
    for (const i of await folder.getItems()) {
      let f = null, c = null;
      try { f = ppro.FolderItem.cast(i); } catch (_) { /* não é pasta */ }
      if (f) { await walk(f); continue; }
      try {
        c = ppro.ClipProjectItem.cast(i);
        if (c && (await c.isOffline())) { const p = await c.getMediaFilePath(); if (p) out.push({ c, path: p }); }
      } catch (_) { /* item sem mídia */ }
    }
  };
  await walk(await proj.getRootItem());
  return out;
}
async function countOffline() {
  try {
    const { proj } = await current();
    const n = proj ? (await offline(proj)).length : 0;
    $("offName").textContent = n ? plural(n, "mídia offline", "mídias offline") : "Nenhuma mídia offline";
  } catch (_) { /* o Premiere pode estar ocupado */ }
}
async function doLink() {
  const { proj } = await current("proj");
  const off = await offline(proj);
  if (!off.length) return "Está tudo conectado neste projeto.";
  const dir = await uxp.storage.localFileSystem.getFolder();
  if (!dir) return "";
  const r = await job("find", { folder: dir.nativePath, paths: [...new Set(off.map((o) => o.path))] });
  say("Reconectando…"); bar(0.95);
  let n = 0;
  const bad = [];
  for (const o of off) {
    const to = r.found[o.path];
    if (!to) { bad.push({ name: base(o.path), side: r.doubt.includes(o.path) ? "mais de um igual" : "não achei" }); continue; }
    let ok = false;
    try { ok = await o.c.changeMediaFilePath(to, false); } catch (_) { /* recusado */ }
    if (ok) n++; else bad.push({ name: base(o.path), side: "o Premiere recusou" });
  }
  list("list", bad);
  countOffline();
  if (!n) throw new Error("Não consegui reconectar nenhuma nessa pasta.");
  return plural(n, "mídia reconectada", "mídias reconectadas") + "." + (bad.length ? " Faltaram estas:" : "");
}

/* ---------------- 3. músicas ---------------- */
async function outDir(proj, name) {
  const p = String(proj.path || ""), i = p.lastIndexOf("/");
  return i > 0 ? p.slice(0, i) + "/" + name : HOME + "/Music/Ilha";
}
async function binFor(proj, name) {
  const root = await proj.getRootItem();
  const look = async () => { for (const i of await root.getItems()) { if (i.name !== name) continue; try { const f = ppro.FolderItem.cast(i); if (f) return f; } catch (_) { /* não é pasta */ } } return null; };
  let b = await look();
  if (!b) {
    transact(proj, "criar a pasta " + name, (ca) => ca.addAction(root.createBinAction(name, false)));
    for (let i = 0; i < 10 && !b; i++) { await sleep(200); b = await look(); }
  }
  return b;
}
async function bring(proj, binName, path) {
  const bin = await binFor(proj, binName);
  await proj.importFiles([path], true, bin, false);
  for (let k = 0; k < 40; k++) {
    await sleep(200);
    for (const i of await (bin || (await proj.getRootItem())).getItems()) {
      try { if ((await ppro.ClipProjectItem.cast(i).getMediaFilePath()).normalize() === path.normalize()) return i; } catch (_) { /* outro tipo */ }
    }
  }
  throw new Error("O arquivo ficou pronto, mas o Premiere não importou. Ele está em " + path);
}
// primeira trilha de áudio livre naquele trecho; se não houver, uma nova embaixo
async function placeAudio(proj, seq, item, at, seconds, name, also) {
  const a = big(at), b = a + BigInt(Math.ceil(seconds * 1000)) * 254016000n, n = await seq.getAudioTrackCount();
  let idx = n;
  for (let i = 0; i < n && idx === n; i++) {
    let free = true;
    for (const it of (await (await seq.getAudioTrack(i)).getTrackItems(CLIP, false)) || []) {
      if (big(await it.getStartTime()) < b && big(await it.getEndTime()) > a) { free = false; break; }
    }
    if (free) idx = i;
  }
  const ed = ppro.SequenceEditor.getEditor(seq);
  transact(proj, name, (ca) => {
    ca.addAction(idx < n ? ed.createOverwriteItemAction(item, at, 0, idx) : ed.createInsertProjectItemAction(item, at, 0, idx, true));
    if (also) ca.addAction(also());
  });
  return idx;
}
async function addMusic(cmd, data) {
  const { proj } = await current("proj");
  const m = await job(cmd, Object.assign({ dest: await outDir(proj, "Músicas") }, data));
  say("Importando no projeto…"); bar(0.93);
  const item = await bring(proj, "Músicas", m.path);
  if (!toTimeline) return "“" + m.name + "” está na pasta Músicas do projeto.";
  const { seq } = await current();
  if (!seq) return "“" + m.name + "” está na pasta Músicas. Não coloquei na timeline porque não há sequência aberta.";

  const idx = await placeAudio(proj, seq, item, await seq.getPlayerPosition(), m.seconds, "colocar a música");
  return "“" + m.name + "” está na trilha A" + (idx + 1) + ", no cursor.";
}
let lastDown = "";
async function downs() {
  if (!alive()) { show("downs", false); return; }
  const r = await ask("recent");
  show("downs", r.files.length > 0);
  const k = JSON.stringify(r.files);
  if (k === lastDown) return;
  lastDown = k;
  list("downList", r.files.map((f) => ({ name: f.name, btn: "Trazer", act: () => run(() => addMusic("bring", { path: f.path })) })));
}

/* ---------------- 4. áudio ---------------- */
const PRESETS = [
  ["natural", "Natural", "Só limpa e equilibra, sem mudar o timbre."],
  ["encorpada", "Encorpada", "Mais peso no grave, para voz fina."],
  ["clara", "Clara", "Mais presença e brilho, para entender cada palavra."],
  ["locucao", "Locução", "Cheia e na frente, para narração e anúncio."],
  ["lapela", "Lapela abafada", "Abre a voz do microfone embaixo da roupa, como nos votos."],
  ["camera", "Mic da câmera", "Reduz sala e vento de voz gravada de longe."],
  ["telefone", "Telefone", "Efeito de ligação."],
];
const V = { preset: "natural", ruido: 2, grave: 0, agudo: 0, canal: 0 };
function chip(parent, text, act) {
  const d = document.createElement("div"); d.className = "chip"; d.textContent = text; d.addEventListener("click", act); parent.appendChild(d); return d;
}
const paint = [];
function pick(box, key, opts) {
  for (const [v, t] of opts) { const c = chip(box, t, () => { V[key] = v; drawVoice(); }); paint.push(() => { c.className = "chip" + (V[key] === v ? " on" : ""); }); }
}
function stepper(box, key) {
  chip(box, "−", () => { V[key] = Math.max(-9, V[key] - 1.5); drawVoice(); });
  const v = document.createElement("div"); v.className = "v"; box.appendChild(v);
  chip(box, "+", () => { V[key] = Math.min(9, V[key] + 1.5); drawVoice(); });
  paint.push(() => { v.textContent = (V[key] > 0 ? "+" : "") + String(V[key]).replace(".", ",").replace("-", "−"); });
}
function drawVoice() { for (const f of paint) f(); $("vHint").textContent = PRESETS.find((p) => p[0] === V.preset)[2]; }
pick($("presets"), "preset", PRESETS);
pick($("c-ruido"), "ruido", [[0, "Não"], [1, "Leve"], [2, "Médio"], [3, "Forte"]]);
stepper($("c-grave"), "grave"); stepper($("c-agudo"), "agudo");
pick($("c-canal"), "canal", [[0, "Todos"], [1, "1"], [2, "2"]]);
drawVoice();

async function selectedAudio(seq) {
  const out = [];
  for (const x of await readItems(seq, "audio")) if (await x.it.getIsSelected()) out.push(x);
  return out;
}
const TPS = 254016000000;
async function voiceClips(seq) {
  const sel = await selectedAudio(seq), out = [], seen = {};
  if (!sel.length) throw new Error("Selecione na timeline os clipes de voz.");
  for (const x of sel) {
    const path = await mediaPath(x.it), sp = await x.it.getSpeed();
    if (!path) continue;
    if (sp && Math.abs(sp - 1) > 0.001) throw new Error("“" + (await x.it.getName()) + "” está com a velocidade alterada. Trate o áudio antes de mudar a velocidade.");
    const end = big(await x.it.getEndTime()), k = path + "@" + x.start;
    if (seen[k]) { seen[k].also.push(x); continue; }        // o mesmo som repetido em outra trilha
    seen[k] = { id: String(out.length), name: base(path), path, in: Number(big(await x.it.getInPoint())) / TPS, dur: Number(end - x.start) / TPS, x, end, also: [] };
    out.push(seen[k]);
  }
  if (!out.length) throw new Error("Esses clipes não têm arquivo de áudio.");
  return out;
}
const plain = (c) => ({ id: c.id, name: c.name, path: c.path, in: c.in, dur: c.dur });
async function preview(original) {
  const { seq } = await current("seq");
  const cs = await voiceClips(seq), at = big(await seq.getPlayerPosition());
  // a partir do cursor, se ele estiver em cima de um clipe selecionado
  let c = plain(cs[0]);
  const u = cs.find((k) => at >= k.x.start && at < k.end);
  if (u) { c = plain(u); const d = Math.max(0, Math.min(Number(at - u.x.start) / TPS, c.dur - 2)); c.in += d; c.dur -= d; }
  await job("preview", { clip: c, opts: Object.assign({}, V, { original }) });
  return "Tocando " + (original ? "o original" : "o tratado") + ".";
}
async function doVoice() {
  const { proj, seq } = await current("seq");
  const cs = await voiceClips(seq);
  await ensureMotor(); await ask("stop");
  const r = await job("voice", { clips: cs.map(plain), opts: V, dest: await outDir(proj, "Áudio tratado") });
  say("Colocando na timeline…"); bar(0.95);
  const tracks = [];
  for (const f of r.files) {
    const c = cs[+f.id], item = await bring(proj, "Áudio tratado", f.path);
    const i = await placeAudio(proj, seq, item, tt(c.x.start), c.dur - 0.001, "áudio tratado", () => c.x.it.createSetDisabledAction(true));
    for (const o of c.also) transact(proj, "desativar o original", (ca) => ca.addAction(o.it.createSetDisabledAction(true)));
    if (!tracks.includes("A" + (i + 1))) tracks.push("A" + (i + 1));
  }
  return plural(r.files.length, "clipe tratado", "clipes tratados") + " na trilha " + tracks.join(", ") + ". Para voltar atrás, ⌘Z ou reative o original.";
}

/* ---------------- 5. legendas (por dentro, o Legendas) ---------------- */
const LEG = HOME + "/Library/Application Support/Legendas";
const LEG_SEQ = LEG + "/premiere/sequencias";
const C = { styles: null, palette: [], thumbs: {}, opts: {}, def: {}, chunks: [], path: "", dur: 0, page: 0, pack: "virais", at: 0 };
const PER = 8;
const safeName = (s) => String(s || "sequencia").replace(/[\/\\:*?"<>|]+/g, "-").replace(/\s+/g, " ").trim().slice(0, 80) || "sequencia";
const clock = (t) => Math.floor(t / 60) + ":" + String(Math.floor(t % 60)).padStart(2, "0");
// o projeto entra no nome porque "Sequência 01" existe em todo projeto
const capFile = (proj, seq) => LEG_SEQ + "/" + safeName(base(proj.path || proj.name || "").replace(/\.prproj$/i, "") + " - " + seq.name) + ".mp4";
function presetPath() {
  const names = ["02 - Match Source - Low bitrate.epr", "01 - Match Source - Medium bitrate.epr", "00 - Match Source - Medium bitrate.epr"];
  const years = [];
  try { const m = parseInt(String(uxp.host.version).split(".")[0], 10); if (m > 20) years.push(2000 + m); } catch (_) { /* versão desconhecida */ }
  for (const y of years.concat([2027, 2026, 2025])) for (const n of names) {
    const p = `/Applications/Adobe Premiere Pro ${y}/Adobe Premiere Pro ${y}.app/Contents/MediaIO/systempresets/4E49434B_48323634/` + n;
    if (exists(p)) return p;
  }
  throw new Error("Não achei o preset de exportação H.264 do Premiere.");
}
async function waitFile(p, tick) {
  let last = -2, same = 0;
  for (let i = 0; i < 3600; i++) {
    let s = -1; try { s = fs.lstatSync(p).size; } catch (_) { /* ainda não existe */ }
    if (s > 0 && s === last) { if (++same >= 2) return; } else same = 0;
    last = s; if (s > 0) tick(s);
    await sleep(1000);
  }
  throw new Error("A exportação da sequência não terminou.");
}
// o aviso fica perto do botão usado: em cima ao transcrever, embaixo no resto
const HOMEPOS = $("status").parentNode;
function dock(top) { const st = $("status"); if (top) $("p-cap").insertBefore(st, $("capBody")); else HOMEPOS.insertBefore(st, $("downs")); }
async function doTranscribe() {
  const { proj, seq } = await current("seq");
  const out = capFile(proj, seq), preset = presetPath();
  await ensureMotor(); await mkdirp(LEG_SEQ);
  if (exists(out)) { try { await fs.unlink(out); } catch (_) { /* será sobrescrito */ } }
  say("Exportando uma cópia leve da sequência…");
  const ok = await ppro.EncoderManager.getManager().exportSequence(seq, ppro.Constants.ExportType.IMMEDIATELY, out, preset, true);
  if (ok === false && !exists(out)) throw new Error("O Premiere não exportou a sequência.");
  await waitFile(out, (s) => say("Exportando uma cópia leve da sequência… " + (s / 1048576).toFixed(1).replace(".", ",") + " MB"));
  const r = await job("leg_transcribe", { path: out });
  C.path = out; C.page = 0;
  await capLoad(); look(midOf(C.chunks[0]));
  return plural(r.words, "palavra", "palavras") + " em " + plural(C.chunks.length, "legenda", "legendas") + ". Escolha o estilo e confira o texto.";
}
async function capLoad() {
  const r = await ask("leg_state", { path: C.path }, 30);
  capTake(r);
}
function capTake(r) { C.chunks = r.chunks; C.opts = r.opts; C.def = r.defaults; C.dur = r.duration; capDraw(); }
const val = (k) => (C.opts[k] == null ? C.def[k] : C.opts[k]);
async function capSet(o, rebreak) {
  try {
    Object.assign(C.opts, o); capDraw();
    C.opts = (await ask("leg_set", { opts: o })).opts;
    if (rebreak) await capLoad(); else capDraw();
    look();
  } catch (e) { say(e.message, "err"); }
}
// prévia: só a última pedida aparece
const midOf = (c) => (c ? c.start + (c.end - c.start) * 0.85 : 0);      // já com a entrada terminada
let lookN = 0;
function look(t) {
  const n = ++lookN;
  if (t != null) C.at = t;
  setTimeout(async () => {
    if (n !== lookN || !C.path) return;
    try {
      const r = await ask("leg_frame", { path: C.path, t: C.at }, 60);
      if (n !== lookN) return;
      if (r.error) throw new Error(r.error);
      $("capImg").src = r.image; $("capImg").className = "prev" + (C.tall ? " tall" : "");
    } catch (e) { if (n === lookN) say(e.message, "err"); }
  }, 250);
}
async function lookAtPlayhead() {
  const { seq } = await current("seq");
  const t = (await seq.getPlayerPosition()).seconds;
  // fora de uma fala, vai para a legenda mais perto
  let best = null;
  C.chunks.forEach((c, i) => { const d = t < c.start ? c.start - t : t > c.end ? t - c.end : 0; if (!best || d < best.d) best = { d, c, i }; });
  if (best) { C.page = Math.floor(best.i / PER); capDraw(); }
  look(best && best.d > 0 ? midOf(best.c) : t);
}
function wipe(id) { const b = $(id); while (b.firstChild) b.removeChild(b.firstChild); return b; }
let capSig = "";
function capDraw() {
  if (!C.styles) return;
  const o = C.opts, tpl = C.styles.find((t) => t.id === o.tpl) || C.styles[0];
  const sig = JSON.stringify([C.pack, o.tpl, Object.keys(C.thumbs).length, C.thumbN]);
  if (sig !== capSig) {
    capSig = sig;
    const pk = wipe("capPacks");
    for (const [id, nm] of [["virais", "Virais"], ["capcut", "CapCut"]]) chip(pk, nm, () => { C.pack = id; capDraw(); }).className = "chip" + (C.pack === id ? " on" : "");
    const box = wipe("capStyles");
    for (const t of C.styles.filter((x) => x.pack === C.pack)) {
      const d = document.createElement("div"), i = document.createElement("div"), n = document.createElement("div");
      d.className = "sty" + (t.id === tpl.id ? " on" : ""); i.className = "in"; n.className = "t"; n.textContent = t.nome;
      if (C.thumbs[t.id]) { const m = document.createElement("img"); m.src = C.thumbs[t.id]; i.appendChild(m); }
      i.appendChild(n); d.appendChild(i);
      d.addEventListener("click", () => { const c = { tpl: t.id, posPct: null, maxWords: null, upper: null }; if (!C.opts.accentBase) c.accent = null; capSet(c, true); });
      box.appendChild(d);
    }
  }
  const cs = wipe("capCols"), now = String(o.accentBase || tpl.accent || "").toUpperCase();
  for (const p of C.palette) {
    const d = document.createElement("div"); d.className = "col" + (p.hex.toUpperCase() === now ? " on" : ""); d.style.backgroundColor = p.hex;
    d.addEventListener("click", () => capSet({ accentBase: p.hex, accentTone: 0, accent: p.hex }).then(loadThumbs)); cs.appendChild(d);
  }
  capPaint.forEach((f) => f());
  const pages = Math.max(1, Math.ceil(C.chunks.length / PER));
  C.page = Math.max(0, Math.min(C.page, pages - 1));
  const l = wipe("capList");
  for (const c of C.chunks.slice(C.page * PER, C.page * PER + PER)) {
    const d = document.createElement("div"), t = document.createElement("div"), i = document.createElement("input");
    d.className = "capt"; t.className = "tm"; t.textContent = clock(c.start); i.type = "text"; i.value = c.text;
    const mid = midOf(c);
    t.addEventListener("click", () => look(mid));
    i.addEventListener("change", async () => {
      const text = String(i.value).trim();
      if (!text) { i.value = c.text; return say("Para apagar uma legenda inteira, use o Ajuste fino.", "err"); }
      if (text === c.text) return;
      try { capTake(await ask("leg_edit", { path: C.path, a: c.a, b: c.b, old: c.text, text }, 30)); say(""); look(mid); }
      catch (e) { say(e.message, "err"); capLoad().catch(() => {}); }
    });
    d.appendChild(t); d.appendChild(i); l.appendChild(d);
  }
  $("pgL").textContent = C.chunks.length ? (C.page * PER + 1) + " a " + Math.min(C.chunks.length, C.page * PER + PER) + " de " + C.chunks.length : "";
}
const capPaint = [];
function capStep(id, key, step, min, max, unit) {
  const box = $(id), go = (d) => capSet({ [key]: Math.max(min, Math.min(max, Math.round(Number(val(key))) + d)) }, key === "maxWords");
  chip(box, "−", () => go(-step));
  const v = document.createElement("div"); v.className = "v"; box.appendChild(v);
  chip(box, "+", () => go(step));
  capPaint.push(() => { const x = val(key); v.textContent = x == null ? "" : Math.round(x) + unit; });
}
capStep("c-size", "sizePct", 10, 40, 220, "%"); capStep("c-words", "maxWords", 1, 1, 10, "");
// na tela, "+" sobe a legenda; no motor, posPct cresce para baixo
(() => {
  const box = $("c-pos"), go = (d) => capSet({ posPct: Math.max(5, Math.min(95, Math.round(Number(val("posPct"))) + d)) });
  chip(box, "Descer", () => go(4)); chip(box, "Subir", () => go(-4));
})();
async function loadThumbs() {
  try { C.thumbs = (await ask("leg_thumbs", {}, 90)).thumbs; C.thumbN = (C.thumbN || 0) + 1; capDraw(); } catch (_) { /* ficam só os nomes */ }
}
async function capOpen() {
  await ensureMotor(); say("");
  if (!C.styles) {
    const r = await ask("leg_styles", {}, 40);
    C.styles = r.styles; C.palette = r.palette; C.opts = r.opts;
    C.pack = (C.styles.find((t) => t.id === C.opts.tpl) || { pack: "virais" }).pack;
    loadThumbs();
  }
  C.path = "";        // relê: o texto pode ter mudado na janela do Legendas
}
async function capRefresh() {
  const { proj, seq } = await current();
  const p = seq ? capFile(proj, seq) : "", has = !!p && exists(p);
  $("capName").textContent = seq ? seq.name : "Nenhuma sequência aberta";
  if (p !== C.path || (has && !C.chunks.length && C.tried !== p)) {
    C.path = p; C.page = 0; C.chunks = []; C.tried = p; show("capImg", false);
    if (has) { try { await capLoad(); } catch (_) { /* ainda sem transcrição */ } if (C.chunks.length) look(midOf(C.chunks[0])); }
  }
  if (seq) { try { const f = await seq.getFrameSize(); C.tall = f.height > f.width; } catch (_) { C.tall = false; } }
  const on = C.chunks.length > 0;
  show("capBody", on);
  $("b-trans").textContent = on ? "Transcrever de novo" : "Transcrever a sequência";
  $("b-trans").className = on ? "btn ghost" : "btn";
  let info = seq ? "Termine os cortes antes: a legenda segue os tempos da sequência." : "Abra uma sequência na timeline.";
  if (on) info = Math.abs((await seq.getEndTime()).seconds - C.dur) > 0.5 ? "A duração da sequência mudou depois da transcrição. Transcreva de novo." : "Transcrita, com " + plural(C.chunks.length, "legenda", "legendas") + ".";
  $("capInfo").textContent = info;
}
async function doCaption() {
  const { proj, seq } = await current("seq");
  if (!C.chunks.length || C.path !== capFile(proj, seq)) throw new Error("Transcreva esta sequência primeiro.");
  const r = await job("leg_export", { path: C.path, outDir: await outDir(proj, "Legendas") });
  say("Colocando na timeline…"); bar(0.95);
  const item = await bring(proj, "Legendas", r.path);
  // trilha de vídeo mais alta, se estiver vazia; senão uma nova acima
  const n = await seq.getVideoTrackCount();
  const top = n > 1 ? (await (await seq.getVideoTrack(n - 1)).getTrackItems(CLIP, false)) || [] : [1];
  const idx = top.length ? n : n - 1, ed = ppro.SequenceEditor.getEditor(seq), zero = tt(0n);
  transact(proj, "colocar a legenda", (ca) => ca.addAction(idx < n
    ? ed.createOverwriteItemAction(item, zero, idx, 0) : ed.createInsertProjectItemAction(item, zero, idx, 0, true)));
  return "Legenda na trilha V" + (idx + 1) + ". Se já havia uma versão anterior, desative ou apague a trilha antiga.";
}
async function doFine() {
  if (!C.path) return;
  say("Abrindo o Legendas…");
  const isOn = () => { const a = readJSON(LEG + "/premiere/alive.json"); return !!a && Date.now() / 1000 - a.t < 6; };
  if (!isOn()) {
    const err = await uxp.shell.openPath("/Applications/Legendas.app", "Abre o Legendas para o ajuste fino.");
    if (err) throw new Error("Não consegui abrir o Legendas: " + err);
    for (let i = 0; i < 60 && !isOn(); i++) await sleep(500);
    if (!isOn()) throw new Error("O Legendas não abriu.");
  }
  // pedido direto ao app, pela ponte dele
  const f = LEG + "/premiere/req-" + Date.now().toString(36);
  await fs.writeFile(f + ".tmp", JSON.stringify({ cmd: "open", path: C.path }), { encoding: "utf-8" });
  await fs.rename(f + ".tmp", f + ".json");
  say("Ajuste por lá. Quando voltar, clique na aba Legendas para atualizar e depois em Colocar na timeline.");
}

/* ---------------- botões ---------------- */
async function refresh() {
  if (busy) return;
  try {
    if (tab === "sync") {
      const { seq } = await current();
      $("seqName").textContent = seq ? seq.name : "Nenhuma sequência aberta";
      $("seqInfo").textContent = seq ? plural(await seq.getVideoTrackCount(), "trilha de vídeo", "trilhas de vídeo") + ", " + (await seq.getAudioTrackCount()) + " de áudio" : "Abra uma sequência na timeline.";
    } else if (tab === "music") await downs();
    else if (tab === "cap") await capRefresh();
    else if (tab === "voice") {
      const { seq } = await current(), n = seq ? (await selectedAudio(seq)).length : 0;
      $("vSel").textContent = n ? plural(n, "clipe selecionado", "clipes selecionados") : "Nenhum clipe selecionado";
    }
  } catch (_) { /* o Premiere pode estar ocupado */ }
}
function open(t) {
  if (busy) return;
  tab = t; dock(false); say(""); bar(null); list("list", []);
  for (const x of TABS) { show("p-" + x, x === t); $("t-" + x).className = "tab" + (x === t ? " on" : ""); }
  show("downs", false);
  if (t === "link") countOffline();
  if (t === "music" || t === "cap") { busy = true; (t === "cap" ? capOpen() : ensureMotor()).then(() => say(""), (e) => say(e.message, "err")).then(() => { busy = false; refresh(); }); }
  else refresh();
}
for (const x of TABS) $("t-" + x).addEventListener("click", () => open(x));
$("sw").addEventListener("click", () => { toTimeline = !toTimeline; $("sw").className = "sw" + (toTimeline ? " on" : ""); });
$("b-sync").addEventListener("click", () => run(doSync));
$("b-link").addEventListener("click", () => run(doLink));
$("b-music").addEventListener("click", () => run(async () => {
  const url = String($("url").value || "").trim();
  if (!url) throw new Error("Cole o link da música primeiro.");
  const r = await addMusic("download", { url });
  $("url").value = "";
  return r;
}));
$("b-voice").addEventListener("click", () => run(doVoice));
$("b-orig").addEventListener("click", () => run(() => preview(true)));
$("b-prev").addEventListener("click", () => run(() => preview(false)));
$("b-trans").addEventListener("click", () => { if (!busy) { dock(true); run(doTranscribe); } });
$("b-cap").addEventListener("click", () => { if (!busy) { dock(false); run(doCaption); } });
$("b-look").addEventListener("click", () => lookAtPlayhead().catch((e) => say(e.message, "err")));
$("b-fine").addEventListener("click", () => { if (!busy) doFine().catch((e) => say(e.message, "err")); });
$("pgA").addEventListener("click", () => { C.page--; capDraw(); });
$("pgB").addEventListener("click", () => { C.page++; capDraw(); });
$("b-cancel").addEventListener("click", () => ask("cancel").catch(() => {}));
refresh();
setInterval(refresh, 3000);
setInterval(() => { if (exists(BR)) fs.writeFile(BR + "/painel.json", "{}", { encoding: "utf-8" }).catch(() => {}); }, 20000);
