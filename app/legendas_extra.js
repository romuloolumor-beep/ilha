/* Ilha: linha do tempo sempre visível e legenda escrita à mão (entra depois do código da tela de legendas) */
(() => {
  // projeto da Ilha: quem salva é a janela de fora
  const prj = document.createElement("button"); prj.className = "btn ghost"; prj.id = "ilhaPrj"; prj.textContent = "Salvar projeto"; prj.title = "Guarda corte, cor, música e legendas num arquivo (⌘S)"; prj.style.cssText = "width:100%;margin-top:10px";
  const salva = como => parent !== window && parent.postMessage({ilha: "salvar", como}, "*");
  prj.onclick = () => salva(false); $("#cVideo").append(prj);
  addEventListener("keydown", e => { if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") { e.preventDefault(); if (document.activeElement.tagName === "TEXTAREA") document.activeElement.blur(); if (!e.repeat) setTimeout(() => salva(e.shiftKey), 400); } }, true);
  document.querySelector(".app").append($("#dock"));   // ocupa a largura toda, embaixo de tudo
  const btn = document.createElement("button"); btn.className = "btn ghost"; btn.id = "addCap"; btn.textContent = "+ Legenda"; btn.title = "Escreve uma legenda no ponto em que o vídeo está parado";
  $("#player").append(btn);
  btn.before($("#selInfo"));
  const dica = document.createElement("div"); dica.id = "tlDica"; dica.textContent = "Sem legendas ainda. Dê dois cliques aqui para escrever uma."; $("#tlin").append(dica);
  const vazio = document.createElement("p"); vazio.className = "hint"; vazio.id = "txVazio"; vazio.innerHTML = "Nenhuma legenda ainda. Clique em <b>+ Legenda</b> para escrever, ou em <b>Transcrever</b> para criar pela fala."; $("#lines").before(vazio);
  const apaga = document.createElement("button"); apaga.id = "selDel"; apaga.textContent = "Apagar"; $("#selInfo").append(apaga);

  // o mesmo aviso da cópia leve serve para o recorte da pessoa (modelo "Atrás de mim")
  const px0 = proxyState; proxyState = p => { px0(p); if (p && p.pessoa) document.querySelectorAll("*").forEach(e => { if (!e.children.length && e.textContent.startsWith("preparando prévia leve")) e.textContent = e.textContent.replace("preparando prévia leve", "separando você do fundo"); }); };
  // modelos próprios da Ilha e as fontes em destaque, no começo dos ajustes
  PACKS.push(["ilha", "Ilha"]);
  const st0 = selectTpl; selectTpl = id => { if ((TPLS.find(t => t.id === id) || {}).pack === "ilha" && !sel.size && opts.tpl !== id) Object.assign(opts, {accent: null, accentBase: null, accentTone: 0, color: "#FFFFFF", anim: "auto", out: "auto", sizePct: 100, hlScale: 100, boxW: null, font: null, hlFont: null}); st0(id); };   // entra igual ao vídeo de referência
  { const bx = document.createElement("div"), f = $("#font").closest(".two"), t = f.previousElementSibling, z = $("#hlScale").closest(".sl"); bx.className = "ftBox"; t.className = "ftT"; t.innerHTML = "<i>Aa</i>Fontes";
    bx.append(t, f, z); $("#cStyle").querySelector("h2").after(bx); }
  // fontes por tipo de vídeo, no topo da lista (as pagas trocadas por uma gratuita parecida, com o nome da original ao lado)
  { const GR = [["Ganchos e títulos", [["Oswald", "no lugar da Balboa"], ["Impact"], ["Barlow Condensed Black", "no lugar da Vanguard"], ["Bebas Neue"]]],
      ["Vídeo cinematográfico", [["Futura"], ["Unbounded", "no lugar da Epic Pro"], ["Cinzel", "no lugar da Trajan"], ["Bodoni Moda", "no lugar da Bethaine"]]],
      ["Storytelling", [["Playfair Display"], ["Coolvetica"], ["EB Garamond"], ["Inter"]]],
      ["Vlog diário", [["Clash Display"], ["Clash Grotesk"], ["Poppins"], ["Montserrat"], ["Tahoma"]]],
      ["Talking head", [["Switzer"], ["Great Vibes", "no lugar da Tempting"], ["Shadows Into Light"], ["Anton"]]],
      ["Vídeos educacionais", [["SF Pro Display"], ["Plus Jakarta Sans", "no lugar da Dopis"], ["Instrument Serif", "no lugar da Ivy Presto"], ["Helvetica Neue"], ["Helvetica"]]]];
    const b0 = buildStyleExtras;
    buildStyleExtras = function(){
      b0();
      const tem = new Set([...FONTS.bundled, ...FONTS.system]), q = x => x.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;");
      const h = GR.map(([g, l]) => { const ok = l.filter(([n]) => tem.has(n)); return ok.length ? `<optgroup label="${q(g)}">` + ok.map(([n, o]) => `<option value="${q(n)}">${q(n)}${o ? " · " + o : ""}</option>`).join("") + "</optgroup>" : ""; }).join("");
      for (const el of [$("#font"), $("#hlFont")]) { const v = el.value; el.options[0].insertAdjacentHTML("afterend", h); el.value = v; }
    };
    if (FONTS.bundled.length || FONTS.system.length) buildStyleExtras(); }

  const tl0 = renderTL, ph0 = movePH, ui0 = syncUI, tr0 = renderTrans, sel0 = renderSel;
  renderTL = function(){
    tl0();
    if (V) { const px = tlWidth() / V.duration, p = [1, 2, 5, 10, 30, 60].find(s => s * px >= 34) || 120; $("#tlin").style.backgroundSize = p * px + "px 100%"; }
    const so = !!V && !chunks.length;
    dica.classList.toggle("hidden", !so);
    if (!so) return;
    $("#tlw").classList.remove("hidden");
    $("#tlin").querySelectorAll(".tlb").forEach(e => e.remove());
    $("#tlin").style.width = tlWidth() + "px"; movePH(false);
  };
  movePH = function(follow = true){
    if (!V || chunks.length) return ph0(follow);
    const x = curT / V.duration * tlWidth(), sc = $("#tl");
    $("#tlph").style.left = x + "px";
    if (follow && (x < sc.scrollLeft + 20 || x > sc.scrollLeft + sc.clientWidth - 20)) sc.scrollLeft = Math.max(0, x - sc.clientWidth / 2);
  };
  syncUI = function(){
    ui0();
    prj.classList.toggle("hidden", !V);
    $("#cText").classList.toggle("hidden", !V);
    document.querySelectorAll("#cText .hint:not(#txVazio)").forEach(e => e.classList.toggle("hidden", !nWords)); vazio.classList.toggle("hidden", !!nWords);
  };
  renderTrans = function(){ tr0(); btn.disabled = !V || task.status === "running"; };
  renderSel = function(){ sel0(); if (sel.size) $("#selTxt").innerHTML = "<b>" + (sel.size === 1 ? "1 selecionada" : sel.size + " selecionadas") + "</b>"; $("#selClear").textContent = "Estilo geral"; $("#selTime").classList.toggle("hidden", !chunks.some(c => sel.has(c.a) && c.man && !c.mao)); };

  // o primeiro clique pode rolar a linha do tempo: vale o ponto em que ele clicou
  let clicou = 0;
  $("#tl").addEventListener("mousedown", e => { if (e.detail === 1 && V) { const r = $("#tlin").getBoundingClientRect(); clicou = (e.clientX - r.left) / r.width * V.duration; } }, true);
  let indo = false;
  async function nova(t){
    if (indo || !V || task.status === "running") return; indo = true;
    try {
      if (clipOn) stopClip(false);
      if (document.activeElement.blur) document.activeElement.blur();
      const r = await api("/api/chunk-add", {opts, t});
      if (r.error) return toast(r.error);
      gotChunks(r);
      const i = chunks.findIndex(c => c.a === r.a); if (i < 0) return;
      const ta = document.querySelectorAll("#lines .ln textarea")[i];
      if (ta) { ta.scrollIntoView({block: "nearest"}); ta.focus(); ta.select(); }
    } finally { indo = false; }
  }
  btn.onclick = () => nova(curT);
  $("#tl").addEventListener("dblclick", e => {
    if (e.target.closest(".tlb") || !V) return;
    const r = $("#tlin").getBoundingClientRect(); if (e.clientY > r.bottom) return;
    nova(clicou);
  });
  apaga.onclick = async e => {
    e.stopPropagation(); let r;
    for (const c of chunks.filter(c => sel.has(c.a)).reverse()) r = await api("/api/edit", {a: c.a, b: c.b, text: "", opts});
    sel = new Set(); if (r) gotChunks(r); schedulePreview(40);
  };

  /* vídeo que veio da aba Cortar: dá para exportar também o cortado sem legenda */
  const cru = document.createElement("button"); cru.className = "chk"; cru.dataset.o = "cru";
  cru.innerHTML = '<span class="bx"></span><span><b>Vídeo cortado, sem legenda</b><span>Para pôr embaixo da legenda transparente no Premiere.</span></span>';
  document.querySelector('.chk[data-o="mp4"]').before(cru);
  const avisoC = document.createElement("p"); avisoC.className = "hint"; avisoC.style.margin = "0 0 10px"; avisoC.textContent = "O corte ainda não foi salvo: ele é gravado aqui, junto com a legenda."; $("#cExport h2").after(avisoC);
  const su1 = syncUI; syncUI = function(){ const c = !!(V && V.corte); if (c && S.outputs.cru === undefined) S.outputs.cru = !!S.outputs.mov && !S.outputs.mp4; su1(); cru.classList.toggle("hidden", !c); avisoC.classList.toggle("hidden", !c); };

  /* Shift+Enter vai para a linha de baixo (Enter continua confirmando) */
  $("#lines").addEventListener("keydown", e => { if (e.key === "Enter" && e.shiftKey && e.target.tagName === "TEXTAREA") e.stopPropagation(); }, true);
  document.querySelectorAll(".hint").forEach(h => { if (h.textContent.includes("Enter confirma")) h.innerHTML = h.innerHTML.replace("(Enter confirma)", "(Enter confirma, <b>Shift+Enter</b> vai para a linha de baixo)"); });

  /* alças dos lados da caixa: mudam a largura, e o texto se ajeita em linhas */
  PER.push("boxW"); GEO.push("boxW");
  const largDe = a => { const c = chunks.find(c => c.a === a); return (c && c.ov && c.ov.boxW) || opts.boxW || 0; };
  const pb0 = paintBox;
  paintBox = function(){
    pb0(); const b = $("#cbox"); if (!b || b.querySelector(".lado")) return;
    b.title = "Arraste para mover · puxe um canto para mudar o tamanho · puxe um lado para mudar a largura · dois cliques selecionam esta legenda";
    for (const l of ["le", "ld"]) { const h = document.createElement("i"); h.className = "lado " + l; h.title = "Puxe para o lado: o texto se ajeita na largura. Dois cliques voltam ao padrão."; h.addEventListener("mousedown", ladoDown); h.addEventListener("dblclick", e => { e.stopPropagation(); if (BOX) { escolhe(); setStyle({boxW: null}); } }); b.append(h); }
  };
  const escolhe = () => { if (!S.geoAll && !sel.has(BOX.a)) { sel = new Set([BOX.a]); renderTL(); renderLines(); syncUI(); } };
  function ladoDown(e){
    if (e.button || !BOX || dragging) return;
    e.preventDefault(); e.stopPropagation(); escolhe();
    const img = $("#frameImg").getBoundingClientRect(), d = dragging = {mode: "lado", x: e.clientX, y: e.clientY, img, box: Object.assign({}, BOX), moved: false, busy: false, ch: null, done: false};
    const st = $("#stage").getBoundingClientRect(), cx = img.left + d.box.posX / 100 * img.width, g0 = Math.abs(e.clientX - cx) - (d.box.x1 - d.box.x0) * img.width / 2;
    const anda = ev => {
      if (dragging !== d || (!d.moved && Math.abs(ev.clientX - d.x) < 3)) return;
      const cabe = 2 * Math.min(d.box.posX, 100 - d.box.posX), w = clamp(2 * (Math.abs(ev.clientX - cx) - g0) / img.width * 100, 8, Math.max(8, Math.min(98, cabe)));
      d.ch = {boxW: Math.round(w * 10) / 10}; d.moved = true;
      const el = $("#cbox"); if (el) { el.style.left = cx - st.left - w / 200 * img.width - 7 + "px"; el.style.width = w / 100 * img.width + 14 + "px"; }
      liveCommit();
    };
    addEventListener("mousemove", anda); addEventListener("mouseup", () => { removeEventListener("mousemove", anda); boxUp(); }, {once: true});
  }
  /* puxar o canto aumenta a caixa junto com a letra */
  const bd0 = boxDown; boxDown = function(e){ bd0(e); if (dragging) dragging.larg = largDe(dragging.box.a); };
  const ss0 = setStyle; setStyle = function(ch, q){ const d = dragging; return ss0(d && d.mode === "size" && d.larg && ch.sizePct ? Object.assign({}, ch, {boxW: clamp(d.larg * ch.sizePct / d.box.sizePct, 8, 98)}) : ch, q); };

  /* divisórias: arrastar muda o tamanho, dois cliques voltam ao padrão */
  const M = __MEDIDAS__, app = document.querySelector(".app"), pv = document.querySelector(".pv"), mid = document.querySelector(".mid"), rt = $("#right"), dock = $("#dock");
  const lim = (v, a, b) => Math.max(a, Math.min(Math.max(a, b), v));
  const H = {};
  function aplica(){
    const W = document.querySelector("main").clientWidth, menor = W < 1000;
    const dir = M.rt ? lim(M.rt, 240, W - 480) : menor ? 270 : 360;
    app.style.setProperty("--rt", dir + "px");
    if (M.pv) app.style.setProperty("--pv", lim(M.pv, 180, W - dir - 226) + "px"); else app.style.removeProperty("--pv");
    app.style.setProperty("--tl", lim(M.tl || 58, 46, innerHeight * .35) + "px");
    const o = app.getBoundingClientRect(), a = pv.getBoundingClientRect(), b = rt.getBoundingClientRect(), c = dock.getBoundingClientRect();
    H.pv.style.cssText = `left:${a.right - o.left + 2}px;top:${a.top - o.top}px;height:${a.height}px`;
    H.rt.style.cssText = `left:${b.left - o.left - 16}px;top:${a.top - o.top}px;height:${a.height}px`;
    H.tl.style.cssText = `left:${c.left - o.left}px;top:${c.top - o.top - 13}px;width:${c.width}px`;
    H.tl.classList.toggle("hidden", !V);
  }
  for (const [k, nm] of [["pv", "o vídeo"], ["rt", "o texto"], ["tl", "a linha do tempo"]]) {
    const h = H[k] = document.createElement("div"); h.className = "rz " + (k === "tl" ? "rh" : "rv"); h.title = "Arraste para mudar o tamanho; dois cliques voltam ao padrão"; app.append(h);
    let d = null;
    h.addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); h.setPointerCapture(e.pointerId); d = {x: e.clientX, y: e.clientY, v: k === "pv" ? pv.offsetWidth : k === "rt" ? rt.offsetWidth : $("#tl").offsetHeight}; h.classList.add("on"); });
    h.addEventListener("pointermove", e => { if (!d) return; M[k] = Math.round(k === "pv" ? d.v + e.clientX - d.x : k === "rt" ? d.v - e.clientX + d.x : d.v - e.clientY + d.y); dispatchEvent(new Event("resize")); });
    const fim = () => { if (!d) return; d = null; h.classList.remove("on"); const r = {pv: pv.offsetWidth, rt: rt.offsetWidth, tl: $("#tl").offsetHeight}; if (M[k]) M[k] = r[k]; api("/api/ilha-medidas", M); };
    h.addEventListener("pointerup", fim); h.addEventListener("pointercancel", fim);
    h.addEventListener("dblclick", () => { delete M[k]; dispatchEvent(new Event("resize")); api("/api/ilha-medidas", M); });
  }
  addEventListener("resize", () => { aplica(); if (V) renderTL(); typeof paintBox === "function" && paintBox(); paintGuides(); });
  const av0 = applyVideo; applyVideo = function(r){ const x = av0(r); aplica(); return x; };
  aplica(); { const ro = new ResizeObserver(() => requestAnimationFrame(aplica)); [pv, rt, dock].forEach(x => ro.observe(x)); }
  renderTL(); syncUI();
})();
