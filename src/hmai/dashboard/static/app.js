"use strict";
const $ = (id) => document.getElementById(id);
const SEASON = { spring: "Primavera", summer: "Verão", autumn: "Outono", winter: "Inverno" };
const MODE = { running: "IA jogando", paused: "Pausado / manual", stopping: "Encerrando" };
let activeTab = "ranking";
let lastSlowRefresh = 0;

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const pct = (x) => (x == null ? "—" : Math.round(x * 100) + "%");
const time = (ts) => new Date(ts * 1000).toLocaleTimeString();
const conf = (r) => (r ? `${r.source} · conf ${pct(r.confidence)}` : "não reconhecido");

async function api(path, body) {
  const opts = body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {};
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

function setBar(el, v) { el.style.width = `${Math.round((v || 0) * 100)}%`; el.style.background = v > 0.75 ? "var(--green)" : v > 0.5 ? "var(--amber)" : "var(--red)"; }

function table(headers, rows) {
  if (!rows.length) return '<p class="muted">Nada registrado ainda.</p>';
  return `<table><thead><tr>${headers.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function renderStatus(s) {
  $("modeDot").className = "dot " + (s.mode || "");
  $("mode").textContent = MODE[s.mode] || s.mode || "—";
  $("pauseReason").textContent = s.pause_reason || s.current_action || "";
  const st = s.state || {};
  if (st.season && st.day) {
    $("calendar").textContent = `${SEASON[st.season.value] || st.season.value} ${st.day.value} · Ano ${st.year ? st.year.value : "?"}`;
    $("calConf").textContent = conf(st.day);
  }
  if (st.time_minutes) {
    const m = st.time_minutes.value;
    $("clock").textContent = `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
  } else $("clock").textContent = "—";
  $("clockConf").textContent = conf(st.time_minutes);
  $("money").textContent = st.money ? `${st.money.value} G` : "—";
  $("moneyConf").textContent = conf(st.money);

  const g = s.goal || {};
  $("goal").textContent = g.activity_name || ({ observe: "Observando", wait: "Aguardando", reactive: "Reagindo", idle: "Sem atividade executável", pause: "Pausa solicitada" }[g.kind] || "—");
  $("goalReason").textContent = g.reason ? `${g.reason} · ${g.advisor || ""} · conf ${pct(g.confidence)}` : "";
  $("plan").innerHTML = (g.plan || []).map((p) => `<span class="chip">${esc(p)}</span>`).join("→");
  $("next").textContent = s.next || "—";

  const o = s.observation || {};
  $("scene").textContent = o.black ? "tela preta" : o.scene || "—";
  setBar($("sceneBar"), o.scene_confidence); $("sceneConf").textContent = pct(o.scene_confidence);
  $("dialog").textContent = o.dialog ? (o.has_choice ? "sim (escolha)" : "sim") : "não";
  setBar($("dialogBar"), o.dialog_confidence); $("dialogConf").textContent = pct(o.dialog_confidence);
  $("candidates").textContent = o.candidates && o.candidates.length ? "Candidatas: " + o.candidates.map((c) => `${c[0]} ${pct(c[1])}`).join(" · ") : "Nenhuma cena rotulada ainda.";
  const comp = s.components || {};
  $("components").textContent = Object.entries(comp).map(([k, v]) => `${k}: ${v}`).join(" · ");
  $("fps").textContent = s.fps ? `${s.fps} fps · ciclo ${s.cycle}` : "";
  $("overlay").textContent = `${MODE[s.mode] || ""} · ${o.black ? "tela preta" : o.scene || ""}`;

  if (activeTab === "ranking") {
    $("tab-ranking").innerHTML = table(["Atividade", "Categoria", "Utilidade", "Situação"], (s.ranking || []).map((c) => [
      esc(c.name), esc(c.category), c.executable ? c.utility.toFixed(2) : "—",
      c.executable ? `<span class="ok">executável</span> ${c.path.length ? "via " + esc(c.path.join(" → ")) : ""}` : `<span class="warn">${esc(c.blocked_reason)}</span>`,
    ]));
  }
  if (activeTab === "messages") {
    $("tab-messages").innerHTML = table(["Hora", "Evento"], (s.messages || []).map((m) => [time(m.ts), `<span class="${m.level === "error" ? "err" : m.level}">${esc(m.text)}${m.count > 1 ? ` (×${m.count})` : ""}</span>`]));
  }
}

function mapSvg(places, edges, current) {
  if (!places.length) return '<p class="muted">Nenhum lugar descoberto ainda. Ao iniciar (F6), o agente cria lugares sozinho.</p>';
  const W = 640, H = 360, R = Math.min(W, H) / 2 - 50, cx = W / 2, cy = H / 2;
  const pos = {};
  places.forEach((p, i) => { const a = (2 * Math.PI * i) / places.length - Math.PI / 2; pos[p.label] = [cx + R * Math.cos(a), cy + R * Math.sin(a)]; });
  const seen = new Set();
  const lines = edges.filter((e) => pos[e.from_place] && pos[e.to_place]).map((e) => {
    const k = e.from_place + ">" + e.to_place; if (seen.has(k)) return ""; seen.add(k);
    const [x1, y1] = pos[e.from_place], [x2, y2] = pos[e.to_place];
    const rep = e.actions && e.actions.length;
    return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${rep ? "#5fd38a" : "#8fa198"}" stroke-width="2" marker-end="url(#arr)" ${rep ? "" : 'stroke-dasharray="4 4"'}/>`;
  }).join("");
  const nodes = places.map((p) => {
    const [x, y] = pos[p.label]; const cur = p.label === current;
    return `<g><image href="/api/place/${encodeURIComponent(p.label)}.png" x="${x - 34}" y="${y - 26}" width="68" height="51" preserveAspectRatio="xMidYMid slice"/>
      <rect x="${x - 34}" y="${y - 26}" width="68" height="51" fill="none" stroke="${cur ? "#f0b84a" : "#2a3631"}" stroke-width="${cur ? 3 : 1}"/>
      <text x="${x}" y="${y + 40}" fill="#e7efe9" font-size="11" text-anchor="middle">${esc(p.name || p.label)} · ${p.visits}×</text></g>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${H}" width="100%"><defs><marker id="arr" viewBox="0 0 10 10" refX="22" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M0,0L10,5L0,10z" fill="#5fd38a"/></marker></defs>${lines}${nodes}</svg>`;
}

async function renderSlow() {
  if (activeTab === "map") {
    const m = await api("/api/map");
    const mo = m.motor || {};
    const found = m.places.length, target = m.known_locations.length;
    $("tab-map").innerHTML =
      `<p>Lugares descobertos: <b>${found}</b> · conexões: <b>${m.edges.length}</b> · nós explorados: <b>${m.explored_nodes}</b> · interações: <b>${m.interactions.length}</b>` +
      ` · agora em <b>${esc(m.current || "—")}</b> (entrou por ${esc(m.entered_from || "início")})</p>` +
      mapSvg(m.places, m.edges, m.current) +
      `<p class="muted">Verde contínuo = rota que ele sabe repetir; tracejado = conexão observada.</p>` +
      `<h3>Controles aprendidos</h3><p>Avançar diálogo: <b>${esc(mo.dialog_button || "testando " + (mo.testing_dialog_button || "—"))}</b> · direções que movem: <b>${esc((mo.working_moves || []).join(", ") || "—")}</b>${mo.pending_move_test ? " · testando " + esc(mo.pending_move_test) : ""}</p>` +
      table(["Botão", "Contexto", "Testes", "Avançou diálogo", "Mudança média"], m.buttons.map((b) => [esc(b.button), esc(b.context), b.n, pct(b.dialog_advanced / b.n), (b.change_sum / b.n).toFixed(3)])) +
      `<h3>Interações descobertas</h3>${table(["Lugar", "Entrada", "Ações", "Efeito", "Vezes"], m.interactions.map((i) => [esc(i.place), esc(i.entry_from || "início"), esc(i.seq), esc(i.effect), i.count]))}` +
      `<h3>Locais do vale (pesquisa) — ${target} conhecidos</h3><p>${m.known_locations.map((l) => `<span class="chip">${esc(l.name)}</span>`).join(" ")}</p>`;
  } else if (activeTab === "decisions") {
    const d = await api("/api/decisions");
    $("tab-decisions").innerHTML = table(["Hora", "Ciclo", "Tipo", "Atividade", "Motivo", "Conf.", "Fonte"], d.map((x) => [time(x.ts), x.cycle, esc(x.kind), esc(x.activity_id || ""), esc(x.reason), pct(x.confidence), esc(x.advisor || "")]));
  } else if (activeTab === "memory") {
    const m = await api("/api/memory");
    $("tab-memory").innerHTML =
      `<h3>Inventário</h3>${table(["Item", "Qtd"], Object.entries(m.inventory).map(([k, v]) => [esc(k), v]))}` +
      `<h3>Desempenho por atividade</h3>${table(["Atividade", "Execuções", "Sucesso", "Duração média", "Recompensa"], m.stats.map((s) => [esc(s.activity_id), s.n, pct(s.ok / s.n), (s.avg_s || 0).toFixed(1) + "s", (s.avg_reward || 0).toFixed(2)]))}` +
      `<h3>Rotinas</h3>${table(["Rotina", "Status", "OK", "Falhas", "Última falha"], m.routines.map((r) => [esc(r.routine), r.status === "ok" ? '<span class="ok">ok</span>' : `<span class="warn">${esc(r.status)}</span>`, r.successes, r.failures, esc(r.last_failure || "")]))}` +
      `<h3>Animais</h3>${table(["Nome", "Espécie", "Último cuidado", "Cuidados"], m.animals.map((a) => [esc(a.name), esc(a.species), esc(a.last_cared || ""), a.care_count]))}` +
      `<h3>Plantações</h3>${table(["Canteiro", "Cultura", "Plantado", "Última rega"], m.crops.map((c) => [esc(c.plot), esc(c.crop), esc(c.planted), esc(c.last_watered || "")]))}` +
      `<h3>Relacionamentos</h3>${table(["Morador", "Conversas", "Presentes", "Última"], m.relationships.map((r) => [esc(r.villager), r.talks, r.gifts, esc(r.last_talk || "")]))}` +
      `<h3>Locais conhecidos</h3>${table(["Local", "Visitas"], m.locations.map((l) => [esc(l.label), l.visits]))}` +
      `<h3>Erros e aprendizados</h3>${table(["Hora", "Tipo", "Mensagem"], m.errors.map((e) => [time(e.ts), esc(e.category), esc(e.message)]))}`;
  } else if (activeTab === "knowledge") {
    const k = await api("/api/knowledge");
    const item = (f) => [`<span class="badge ${f.status}">${f.status}</span>`, esc(f.text) + (f.note ? `<div class="muted">${esc(f.note)}</div>` : "") + (f.test ? `<div class="muted">Teste: ${esc(f.test)}</div>` : "")];
    $("sceneList").innerHTML = k.scenes.map((s) => `<option value="${esc(s)}">`).join("");
    $("tab-knowledge").innerHTML =
      `<h3>Fatos</h3>${table(["Status", "Fato"], k.facts.map(item))}` +
      `<h3>Hipóteses a testar</h3>${table(["Status", "Hipótese"], k.hypotheses.map(item))}` +
      `<h3>Rotinas gravadas</h3>${table(["Rotina", "Tipo", "Início", "Fim", "Duração"], Object.entries(k.routines).map(([n, r]) => [esc(n), r.kind, esc(r.start), esc(r.end || ""), r.duration + "s"]))}` +
      `<h3>Cenas rotuladas</h3><p>${k.scenes.map((s) => `<span class="chip">${esc(s)}</span>`).join(" ") || '<span class="muted">nenhuma</span>'}</p>`;
  }
}

async function tick() {
  try { renderStatus(await api("/api/status")); } catch (e) { $("mode").textContent = "painel desconectado"; }
  const img = $("frame");
  const next = new Image();
  next.onload = () => { img.src = next.src; };
  next.src = "/api/frame.jpg?t=" + Date.now();
  if (Date.now() - lastSlowRefresh > 3000) { lastSlowRefresh = Date.now(); renderSlow().catch(() => {}); }
}

document.querySelectorAll("[data-action]").forEach((b) => b.addEventListener("click", () => api("/api/control", { action: b.dataset.action }).catch(alert)));
$("toggleManual").addEventListener("click", async () => {
  const s = await api("/api/status");
  await api("/api/control", { action: s.mode === "running" ? "manual" : "auto" });
});
const label = (kind) => {
  const name = kind === "scene" ? $("labelInput").value.trim() : kind;
  if (!name) return alert("Digite um rótulo");
  api("/api/label", { label: name, kind }).catch((e) => alert(e.message));
};
$("labelScene").addEventListener("click", () => label("scene"));
$("labelDialog").addEventListener("click", () => label("dialog"));
$("labelNoDialog").addEventListener("click", () => label("no_dialog"));
$("reload").addEventListener("click", () => api("/api/reload", {}).then((r) => alert(`Rotinas: ${r.routines} · exemplos de cena: ${r.scene_samples}`)).catch((e) => alert(e.message)));
$("saveCal").addEventListener("click", () => api("/api/calendar", { year: +$("calYear").value, season: $("calSeason").value, day: +$("calDay").value, money: $("calMoney").value }).catch((e) => alert(e.message)));
document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
  activeTab = t.dataset.tab;
  document.querySelectorAll(".tabpane").forEach((p) => p.classList.toggle("hidden", p.id !== "tab-" + activeTab));
  lastSlowRefresh = 0;
}));
setInterval(tick, 500);
tick();
