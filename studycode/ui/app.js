/* StudyCode — interfaccia: apri cartella, albero, codice in Monaco, lettura/modifica (M1);
   indice dei simboli, definizioni del nome sotto il cursore, salto e ritorno (M2). */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  settings: null,
  folder: null,        // {root, name}
  file: null,          // dati del file aperto (path, encoding, mtime_ns, language, lines)
  savedVersion: 0,     // versione del modello Monaco all'ultimo salvataggio
  edit: false,
  editor: null,
  monaco: null,
  symbol: null,      // parola sotto il cursore
  cursor: null,      // posizione del cursore {lineNumber, column}
  lookup: null,      // risposta dell'indice per la parola sotto il cursore
  lookupSeq: 0,      // per scartare risposte arrivate in ritardo
  index: null,       // stato dell'indicizzazione
  history: [],       // posizioni da cui si è saltati, per "Indietro"
  flash: null,       // evidenziazione temporanea dopo un salto
  rel: null,         // collegamenti (chi chiama / cosa chiama) per la posizione del cursore
  relSeq: 0,
  relTab: "links",   // scheda attiva del pannello: links | defs
  pinned: false,     // pannello bloccato sulla funzione attuale
  relDecos: null,    // evidenziazioni dei collegamenti nel codice
};

// ---------- ponte con Python ----------
let api = null;
async function call(name, ...args) {
  const res = await api[name](...args);
  if (!res || !res.ok) {
    const err = new Error(res ? res.error : "internal");
    err.code = res ? res.error : "internal";
    throw err;
  }
  return res.data;
}

// ---------- testi ----------
function t(key, vars) {
  const dict = window.I18N[state.settings?.lang || "it"] || window.I18N.it;
  let s = dict[key] ?? window.I18N.it[key] ?? key;
  if (vars) for (const k in vars) s = s.replace(`{${k}}`, vars[k]);
  return s;
}
function applyTexts() {
  document.documentElement.lang = state.settings.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  $("mode").setAttribute("aria-label", t("mode_label"));
  if (!state.file) $("filebar-path").textContent = t("no_file");
  renderSymbol();
  renderRelations();
  renderIndex();
  $("rel-pin").title = t("pin_title");
  updateStatus();
}

let toastTimer;
function toast(msg, isError) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.toggle("error", !!isError);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, isError ? 6000 : 2500);
}
function showError(err) {
  const key = "err_" + (err.code || "generic");
  toast(window.I18N.it[key] ? t(key) : t("err_generic"), true);
}

// ---------- tema ----------
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
function effectiveTheme() {
  const pref = state.settings.theme;
  return pref === "system" ? (darkQuery.matches ? "dark" : "light") : pref;
}
function applyTheme() {
  const theme = effectiveTheme();
  document.documentElement.dataset.theme = theme;
  if (state.monaco) state.monaco.editor.setTheme(theme === "dark" ? "studycode-dark" : "studycode-light");
}
darkQuery.addEventListener?.("change", () => state.settings && applyTheme());

// ---------- disposizione ----------
function applyLayout() {
  const s = state.settings;
  const root = document.documentElement.style;
  root.setProperty("--tree-w", s.tree_width + "px");
  root.setProperty("--rel-h", s.relations_height + "px");
  $("workbench").dataset.side = s.tree_side;
  $("workbench").dataset.tree = s.show_tree ? "on" : "off";
  $("pane-code").dataset.rel = s.show_relations ? "on" : "off";
  for (const [btn, on] of [["toggle-tree", s.show_tree], ["toggle-rel", s.show_relations]]) {
    $(btn).classList.toggle("on", on);
    $(btn).setAttribute("aria-pressed", String(on));
  }
  $("opt-side").value = s.tree_side;
  $("opt-theme").value = s.theme;
  $("opt-lang").value = s.lang;
  state.editor?.layout();
}
async function saveSettings(changes) {
  Object.assign(state.settings, changes);
  try { state.settings = await call("save_settings", changes); } catch (e) { /* non essenziale */ }
}

function makeSplitter(el, { axis, cssVar, key, min, max, invert }) {
  let start = 0, startSize = 0;
  const current = () => state.settings[key];
  const set = (v) => {
    const size = Math.round(Math.min(Math.max(v, min), max()));
    state.settings[key] = size;
    document.documentElement.style.setProperty(cssVar, size + "px");
    state.editor?.layout();
  };
  el.addEventListener("pointerdown", (e) => {
    el.setPointerCapture(e.pointerId);
    el.classList.add("dragging");
    start = axis === "x" ? e.clientX : e.clientY;
    startSize = current();
  });
  el.addEventListener("pointermove", (e) => {
    if (!el.hasPointerCapture(e.pointerId)) return;
    const delta = (axis === "x" ? e.clientX : e.clientY) - start;
    set(startSize + (invert() ? -delta : delta));
  });
  el.addEventListener("pointerup", (e) => {
    el.releasePointerCapture(e.pointerId);
    el.classList.remove("dragging");
    saveSettings({ [key]: current() });
  });
  el.addEventListener("keydown", (e) => {
    const keys = axis === "x" ? ["ArrowLeft", "ArrowRight"] : ["ArrowUp", "ArrowDown"];
    const i = keys.indexOf(e.key);
    if (i < 0) return;
    e.preventDefault();
    const dir = i === 0 ? -1 : 1;
    set(current() + (invert() ? -dir : dir) * 20);
    saveSettings({ [key]: current() });
  });
}

// ---------- albero ----------
const ICONS = { python: "py", shell: "sh", rust: "rs", javascript: "js", typescript: "ts", java: "java",
  json: "{}", markdown: "md", html: "<>", css: "#", yaml: "yml", ini: "cfg" };

function nodeButton(entry, depth) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "node " + entry.type;
  b.style.setProperty("--depth", depth);
  b.dataset.path = entry.path;
  b.setAttribute("role", "treeitem");
  const tw = document.createElement("span"); tw.className = "tw";
  const nm = document.createElement("span"); nm.className = "nm"; nm.textContent = entry.name;
  if (entry.type === "dir") {
    tw.textContent = "▶";
    b.setAttribute("aria-expanded", "false");
    b.append(tw, nm);
  } else {
    const ic = document.createElement("span");
    ic.className = "ic " + entry.language;
    ic.textContent = ICONS[entry.language] || "·";
    b.append(tw, ic, nm);
  }
  b.title = entry.path;
  return b;
}

async function renderDir(container, rel, depth) {
  container.replaceChildren(note(t("loading"), depth));
  let entries;
  try { entries = await call("list_dir", rel); }
  catch (e) { container.replaceChildren(); showError(e); return; }
  if (!entries.length) { container.replaceChildren(note(t("empty_folder"), depth)); return; }
  const frag = document.createDocumentFragment();
  for (const entry of entries) {
    const btn = nodeButton(entry, depth);
    frag.append(btn);
    if (entry.type === "dir") {
      const kids = document.createElement("div");
      kids.setAttribute("role", "group");
      kids.hidden = true;
      frag.append(kids);
      btn.addEventListener("click", async () => {
        const open = btn.getAttribute("aria-expanded") === "true";
        btn.setAttribute("aria-expanded", String(!open));
        kids.hidden = open;
        if (!open && !kids.dataset.loaded) { kids.dataset.loaded = "1"; await renderDir(kids, entry.path, depth + 1); }
      });
    } else {
      btn.addEventListener("click", () => openFile(entry.path));
    }
  }
  container.replaceChildren(frag);
  markActive();
}
function note(text, depth) {
  const d = document.createElement("div");
  d.className = "note"; d.style.setProperty("--depth", depth); d.textContent = text;
  return d;
}
function markActive() {
  document.querySelectorAll(".node.active").forEach((n) => n.classList.remove("active"));
  if (!state.file) return;
  const el = document.querySelector(`.node.file[data-path="${CSS.escape(state.file.path)}"]`);
  el?.classList.add("active");
  markRelations();
}

// ---------- cartella ----------
async function openFolder(info) {
  if (!info) return;
  if (!(await confirmLeave())) return;
  state.folder = info;
  state.file = null;
  setEdit(false, true);
  closeEditorModel();
  $("crumb").textContent = info.root;
  $("crumb").title = info.root;
  $("welcome").hidden = true;
  $("editor").hidden = false;
  state.editor?.layout();
  state.history = [];
  updateBack();
  state.index = null;
  pollIndex();
  await renderDir($("tree"), "", 0);
  updateStatus();
}
async function chooseFolder() {
  try { await openFolder(await call("choose_folder")); } catch (e) { showError(e); }
}

// ---------- file ----------
function isDirty() {
  return !!(state.file && state.editor && state.editor.getModel()?.getAlternativeVersionId() !== state.savedVersion);
}
function closeEditorModel() {
  const model = state.editor?.getModel();
  state.editor?.setModel(null);
  model?.dispose();
  $("filebar-path").textContent = t("no_file");
  $("filebar-path").classList.add("muted");
  $("dirty").hidden = true;
  state.symbol = null;
  state.lookup = null;
  if (!state.pinned) state.rel = null;
  renderSymbol();
  renderRelations();
}
async function openFile(rel) {
  if (state.file && state.file.path === rel) return;
  if (!(await confirmLeave())) return;
  let data;
  try { data = await call("read_file", rel); } catch (e) { showError(e); return; }
  const m = state.monaco;
  const old = state.editor.getModel();
  const model = m.editor.createModel(data.content, data.language);
  state.editor.setModel(model);
  old?.dispose();
  state.file = data;
  state.savedVersion = model.getAlternativeVersionId();
  model.onDidChangeContent(() => { $("dirty").hidden = !isDirty(); });
  $("filebar-path").textContent = data.path;
  $("filebar-path").classList.remove("muted");
  $("dirty").hidden = true;
  markActive();
  updateSymbol(state.editor.getPosition());
  updateStatus();
  state.editor.focus();
}
async function saveFile() {
  if (!state.file || !state.edit) return false;
  const model = state.editor.getModel();
  try {
    const res = await call("write_file", state.file.path, model.getValue(), state.file.mtime_ns, state.file.encoding);
    state.file.mtime_ns = res.mtime_ns;
    state.file.lines = model.getLineCount();
    state.savedVersion = model.getAlternativeVersionId();
    $("dirty").hidden = true;
    updateStatus();
    toast(t("saved"));
    pollIndex();   // il file è stato rianalizzato: aggiorna conteggi e pannello
    return true;
  } catch (e) { showError(e); return false; }
}

// Ricarica da disco il file aperto, buttando le modifiche.
async function reloadCurrent() {
  if (!state.file) return;
  const model = state.editor.getModel();
  try {
    const data = await call("read_file", state.file.path);
    model.setValue(data.content);
    state.file = data;
  } catch (e) { showError(e); }
  state.savedVersion = model.getAlternativeVersionId();
  $("dirty").hidden = true;
  updateStatus();
}

// Dialogo "modifiche non salvate": risolve true se si può proseguire.
function confirmLeave() {
  if (!isDirty()) return Promise.resolve(true);
  const dlg = $("dialog");
  $("dlg-text").textContent = t("unsaved_text", { file: state.file.name });
  dlg.hidden = false;
  dlg.querySelector('[data-choice="save"]').focus();
  return new Promise((resolve) => {
    const finish = async (choice) => {
      dlg.hidden = true;
      dlg.removeEventListener("click", onClick);
      document.removeEventListener("keydown", onKey, true);
      if (choice === "save") return resolve(await saveFile());
      if (choice === "discard") { await reloadCurrent(); return resolve(true); }
      resolve(false);
    };
    const onClick = (e) => { const c = e.target.closest("[data-choice]")?.dataset.choice; if (c) finish(c); else if (e.target === dlg) finish("cancel"); };
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); finish("cancel"); } };
    dlg.addEventListener("click", onClick);
    document.addEventListener("keydown", onKey, true);
  });
}

// ---------- lettura / modifica ----------
async function setEdit(on, silent) {
  if (!on && state.edit && !(await confirmLeave())) return;
  try { await call("set_edit_mode", on); } catch (e) { showError(e); return; }
  state.edit = on;
  state.editor?.updateOptions({ readOnly: !on });
  $("mode-read").classList.toggle("on", !on);
  $("mode-edit").classList.toggle("on", on);
  $("mode-read").setAttribute("aria-pressed", String(!on));
  $("mode-edit").setAttribute("aria-pressed", String(on));
  $("btn-save").hidden = !on;
  updateStatus();
  if (!silent) toast(on ? t("edit_on") : t("edit_off"));
}

// ---------- barra di stato e pannello relazioni ----------
function updateStatus(pos) {
  const st = $("st-mode");
  st.textContent = state.edit ? t("mode_edit") : t("mode_read");
  st.className = state.edit ? "edit" : "";
  $("st-lang").textContent = state.file ? state.file.language : "";
  $("st-lines").textContent = state.file ? `${state.editor?.getModel()?.getLineCount() ?? state.file.lines} ${t("status_lines")}` : "";
  $("st-enc").textContent = state.file ? state.file.encoding.toUpperCase() : "";
  const p = pos || state.editor?.getPosition();
  $("st-pos").textContent = state.file && p ? `${t("status_ln")} ${p.lineNumber}, ${t("status_col")} ${p.column}` : "";
}
let lookupTimer;
function updateSymbol(pos) {
  const model = state.editor.getModel();
  const word = model && pos ? model.getWordAtPosition(pos) : null;
  state.symbol = word ? word.word : null;
  state.cursor = pos;
  renderSymbol();
  clearTimeout(lookupTimer);
  lookupTimer = setTimeout(() => {  // aspetta che il cursore si fermi
    if (state.relTab === "defs") runLookup();
    runRelations();
  }, 140);
}
async function runLookup() {
  clearTimeout(lookupTimer);
  const seq = ++state.lookupSeq;
  if (!state.file || !state.cursor) { state.lookup = null; renderSymbol(); return; }
  let res = null;
  try {
    res = await call("lookup", state.file.path, state.symbol || "", state.cursor.lineNumber, state.cursor.column);
  } catch (e) { /* il pannello resta vuoto */ }
  if (seq !== state.lookupSeq) return;  // nel frattempo il cursore si è spostato
  state.lookup = res;
  renderSymbol();
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function renderSymbol() {
  $("rel-symbol").textContent = state.symbol || t("relations_none");
  const L = state.lookup && state.lookup.word === (state.symbol || "") ? state.lookup : null;
  const running = state.index?.state === "running";

  $("rel-scope").textContent = L && L.indexed
    ? (L.scope ? t("in_scope", { scope: L.scope.qualname }) : t("module_level")) : "";

  const imps = $("rel-imports");
  imps.replaceChildren();
  for (const imp of L?.imports || []) {
    const row = el("div", "muted");
    row.append(t("imported_from") + " ", el("code", null, imp.module || "."));
    if (imp.name && imp.name !== "*") row.append(" → ", el("code", null, imp.name));
    row.append(` · ${t("status_ln")} ${imp.line}`);
    imps.append(row);
  }

  const defs = $("rel-defs");
  defs.replaceChildren();
  for (const d of L?.definitions || []) defs.append(defRow(d));

  let noteText = "";
  if (state.file && L) {
    if (!L.indexed) noteText = running ? t("index_wait") : t("not_indexed", { lang: state.file.language });
    else if (L.word && !L.definitions.length) noteText = running ? t("index_wait") : t("no_definitions");
    else if (L.more) noteText = t("more_results", { n: L.more });
  }
  $("rel-note").textContent = noteText;
}
function defRow(d) {
  const b = el("button", "def");
  b.type = "button";
  b.setAttribute("role", "listitem");
  const kind = el("span", "kind " + d.kind, t("kind_" + d.kind));
  const sig = el("span", "sig", d.kind === "class" || d.kind === "function" || d.kind === "method"
    ? d.signature : `${d.qualname}  ·  ${d.signature || ""}`);
  sig.title = d.signature || d.qualname;
  const where = el("span", "where", `${d.path}:${d.name_line}`);
  where.append(el("span", "match " + d.match, t("match_" + d.match)));
  b.append(kind, sig, where);
  if (d.doc) b.append(el("span", "doc", d.doc));
  b.addEventListener("click", () => goTo(d.path, d.name_line, d.name_col, d.name.length));
  return b;
}

// ---------- salto alle definizioni e ritorno ----------
function currentLocation() {
  if (!state.file || !state.editor) return null;
  const p = state.editor.getPosition();
  return p ? { path: state.file.path, line: p.lineNumber, col: p.column } : null;
}
function updateBack() {
  $("btn-back").disabled = state.history.length === 0;
}
function reveal(line, col, len) {
  const pos = { lineNumber: line, column: col };
  state.editor.setPosition(pos);
  state.editor.revealPositionInCenterIfOutsideViewport(pos);
  state.flash?.clear();
  if (len) {
    state.flash = state.editor.createDecorationsCollection([{
      range: new state.monaco.Range(line, col, line, col + len),
      options: { inlineClassName: "cm-flash" },
    }]);
    const flash = state.flash;
    setTimeout(() => flash.clear(), 1600);
  }
  state.editor.focus();
}
async function goTo(path, line, col, len) {
  const from = currentLocation();
  if (state.file?.path !== path) {
    await openFile(path);
    if (state.file?.path !== path) return;  // annullato o non riuscito
  }
  if (from && !(from.path === path && from.line === line)) {
    state.history.push(from);
    if (state.history.length > 50) state.history.shift();
    updateBack();
  }
  reveal(line, col, len);
}
async function goBack() {
  const loc = state.history.pop();
  updateBack();
  if (!loc) return;
  if (state.file?.path !== loc.path) {
    await openFile(loc.path);
    if (state.file?.path !== loc.path) { state.history.push(loc); updateBack(); return; }
  }
  reveal(loc.line, loc.col);
}
async function goToDefinition() {
  await runLookup();
  const d = state.lookup?.definitions?.find((x) => x.match !== "here");
  if (d) goTo(d.path, d.name_line, d.name_col, d.name.length);
}

// ---------- collegamenti: chi chiama / cosa chiama (M3) ----------
async function runRelations(force) {
  if (state.pinned && !force) return;
  const seq = ++state.relSeq;
  if (!state.file || !state.cursor) {
    if (!state.pinned) { state.rel = null; renderRelations(); }
    return;
  }
  let res = null;
  try {
    if (state.pinned && state.rel?.focus) res = await call("relations", state.rel.focus.id);  // aggiorna lo stesso simbolo
    else res = await call("relations_at", state.file.path, state.cursor.lineNumber, state.cursor.column);
  } catch (e) { /* il pannello resta com'era */ return; }
  if (seq !== state.relSeq) return;
  if (state.pinned && state.rel) res = Object.assign({}, state.rel, res);
  state.rel = res;
  renderRelations();
}

function confChip(conf) {
  return el("span", "conf " + conf, t("conf_" + conf));
}
function symbolLabel(s) {
  if (s.kind === "module") return s.path;
  return s.qualname || s.name;
}
function where(path, line) {
  return `${path}:${line}`;
}

function renderRelations() {
  const R = state.rel;
  const focusBox = $("focus");
  const inList = $("col-in"), outList = $("col-out");
  focusBox.replaceChildren();
  inList.replaceChildren();
  outList.replaceChildren();
  $("links-note").textContent = "";
  const running = state.index?.state === "running";

  const isModule = R?.focus?.kind === "module";
  setColTitle("col-in-title", "←", isModule ? t("col_importers") : t("col_callers"),
    R?.focus ? (isModule ? R.importers : R.callers)?.length : null);
  setColTitle("col-out-title", "→", isModule ? t("col_module_calls") : t("col_callees"),
    R?.focus ? R.callees?.length : null);

  if (!state.file || !R) {
    if (state.file && !state.pinned) $("links-note").textContent = running ? t("index_wait") : "";
    paintRelations();
    return;
  }
  if (R.indexed === false) {
    $("links-note").textContent = running ? t("index_wait") : t("not_indexed", { lang: state.file.language });
    paintRelations();
    return;
  }
  if (R.reason === "external") {
    focusBox.append(el("span", "sig", R.label), confChip(R.confidence));
    $("links-note").textContent = t(R.confidence === "external" ? "external_call" : "unknown_call", { label: R.label });
    paintRelations();
    return;
  }

  // intestazione: la funzione al centro dei collegamenti
  const f = R.focus;
  const kind = el("span", "kind " + f.kind, t("kind_" + f.kind));
  const sig = el("span", "sig", f.kind === "module" ? (f.signature || f.path) : (f.signature || f.qualname));
  sig.title = sig.textContent;
  const loc = el("button", "loc", where(f.path, f.name_line));
  loc.type = "button";
  loc.addEventListener("click", () => goTo(f.path, f.name_line, f.name_col, f.kind === "module" ? 0 : f.name.length));
  const why = el("span", "why", R.reason === "call" ? t("why_call", { line: R.site.line }) : t("why_" + R.reason));
  focusBox.append(kind, sig, loc, why);
  if (R.reason === "call" && R.confidence !== "certain") focusBox.append(confChip(R.confidence));
  if (R.candidates?.length) {
    const cands = el("div", "cands", t("candidates"));
    for (const c of R.candidates) {
      const b = el("button", "cand" + (c.id === f.id ? " on" : ""), c.qualname);
      b.type = "button";
      b.title = where(c.path, c.name_line);
      b.addEventListener("click", () => showRelationsOf(c.id, { candidates: R.candidates, reason: R.reason,
        site: R.site, confidence: R.confidence }));
      cands.append(b);
    }
    focusBox.append(cands);
  }

  // colonna sinistra: chi la chiama (o chi importa il modulo)
  const incoming = isModule ? R.importers : R.callers;
  if (!incoming.length) inList.append(el("div", "empty", isModule ? t("none_importers") : t("none_callers")));
  for (const g of incoming) inList.append(...callerRow(g, 0, [f.id], !isModule));

  // colonna destra: cosa chiama
  if (!R.callees.length) outList.append(el("div", "empty", t("none_callees")));
  for (const g of R.callees) outList.append(calleeRow(g));

  $("links-note").textContent = running ? t("index_wait") : t("links_hint");
  paintRelations();
}

function setColTitle(id, arrow, text, count) {
  const h = $(id);
  h.replaceChildren(el("span", "arrow", arrow), text);
  if (count != null) h.append(el("span", "muted", `(${count})`));
}

// Una riga "chiamante": clic -> va alla chiamata; ▸ -> mostra chi chiama a sua volta.
function callerRow(g, depth, ancestors, expandable) {
  const c = g.caller;
  const row = el("div", "rrow");
  row.setAttribute("role", "treeitem");
  row.tabIndex = 0;
  row.style.setProperty("--depth", depth);
  const loops = ancestors.includes(c.id);
  const canExpand = expandable && c.kind !== "module" && !loops && depth < 8;
  const tw = el("button", "tw", canExpand ? "▸" : "");
  tw.type = "button";
  const kind = el("span", "kind " + c.kind, t("kind_" + c.kind));
  const nm = el("span", "nm", c.kind === "module" ? c.path : c.qualname);
  nm.title = c.kind === "module" ? t("module_code") : (c.signature || c.qualname);
  const meta = el("span", "meta", where(g.sites[0].path, g.sites[0].line));
  if (g.sites.length > 1) meta.append(el("span", null, t("times", { n: g.sites.length })));
  if (loops) meta.append(el("span", "loop", t("loop")));
  meta.append(confChip(g.confidence));
  row.append(tw, kind, nm, meta);

  const holder = document.createDocumentFragment();
  holder.append(row);
  const kids = el("div");
  kids.setAttribute("role", "group");
  kids.hidden = true;
  holder.append(kids);

  const site = g.sites[0];
  const jump = () => goTo(site.path, site.line, site.col, site.end_col - site.col);
  row.addEventListener("click", (e) => { if (e.target !== tw) jump(); });
  row.addEventListener("keydown", (e) => {
    if (e.key === "Enter") jump();
    if (e.key === "ArrowRight" && canExpand && kids.hidden) tw.click();
    if (e.key === "ArrowLeft" && !kids.hidden) tw.click();
  });
  if (canExpand) {
    row.setAttribute("aria-expanded", "false");
    tw.addEventListener("click", async () => {
      const open = !kids.hidden;
      kids.hidden = open;
      tw.textContent = open ? "▸" : "▾";
      row.setAttribute("aria-expanded", String(!open));
      if (open || kids.dataset.loaded) return;
      kids.dataset.loaded = "1";
      kids.replaceChildren(el("div", "empty", t("loading")));
      let sub;
      try { sub = await call("relations", c.id); } catch (e) { kids.replaceChildren(); showError(e); return; }
      kids.replaceChildren();
      if (!sub.callers.length) {
        const empty = el("div", "empty", t("none_callers"));
        empty.style.paddingLeft = `${22 + (depth + 1) * 16}px`;
        kids.append(empty);
      }
      for (const sg of sub.callers) kids.append(...callerRow(sg, depth + 1, [...ancestors, c.id], true));
    });
  }
  return [holder];
}

// Una riga "chiamata": clic -> va alla definizione (o, se esterna, alla chiamata).
function calleeRow(g) {
  const ext = !g.targets.length;
  const target = g.targets[0];
  const row = el("button", "rrow" + (ext ? " ext" : ""));
  row.type = "button";
  row.setAttribute("role", "listitem");
  const kind = el("span", "kind " + (ext ? "" : target.kind), ext ? "" : t("kind_" + target.kind));
  const nm = el("span", "nm", ext ? g.label : (g.targets.length > 1
    ? `${target.name}  (${g.targets.map((x) => x.qualname).join(" | ")})` : target.qualname));
  nm.title = ext ? g.label : g.targets.map((x) => `${x.signature || x.qualname}  —  ${where(x.path, x.name_line)}`).join("\n");
  const meta = el("span", "meta", ext ? `${t("status_ln")} ${g.sites[0].line}` : where(target.path, target.name_line));
  if (g.sites.length > 1) meta.append(el("span", null, t("times", { n: g.sites.length })));
  meta.append(confChip(g.confidence));
  row.append(el("span", "tw"), kind, nm, meta);
  row.addEventListener("click", () => {
    if (ext) { const s = g.sites[0]; goTo(s.path, s.line, s.col, s.end_col - s.col); }
    else goTo(target.path, target.name_line, target.name_col, target.name.length);
  });
  return row;
}

async function showRelationsOf(symbolId, extra) {
  let res;
  try { res = await call("relations", symbolId); } catch (e) { showError(e); return; }
  state.rel = Object.assign({ indexed: true, reason: "definition" }, extra || {}, res);
  renderRelations();
}

// Evidenzia nel codice dove si usa la funzione e, nell'albero, i file collegati.
function paintRelations() {
  const R = state.rel;
  const m = state.monaco;
  if (state.editor && m) {
    const decos = [];
    if (R?.focus && state.file) {
      const f = R.focus;
      if (f.kind !== "module" && f.path === state.file.path)
        decos.push({ range: new m.Range(f.name_line, f.name_col, f.name_line, f.name_col + f.name.length),
          options: { inlineClassName: "cm-focus" } });
      for (const g of R.callers || [])
        for (const s of g.sites)
          if (s.path === state.file.path)
            decos.push({ range: new m.Range(s.line, s.col, s.line, s.end_col),
              options: { inlineClassName: "cm-callsite", overviewRuler: { color: "#2c4fa3", position: 4 } } });
    }
    if (state.relDecos) state.relDecos.set(decos);
    else state.relDecos = state.editor.createDecorationsCollection(decos);
  }
  markRelations();
}
function markRelations() {
  document.querySelectorAll(".node .rel-mark").forEach((n) => n.remove());
  const R = state.rel;
  if (!R?.focus) return;
  const inFiles = new Set(), outFiles = new Set();
  for (const g of (R.focus.kind === "module" ? R.importers : R.callers) || []) for (const s of g.sites) inFiles.add(s.path);
  for (const g of R.callees || []) for (const x of g.targets) outFiles.add(x.path);
  document.querySelectorAll(".node").forEach((node) => {
    const p = node.dataset.path;
    const isDir = node.classList.contains("dir");
    const hit = (set) => [...set].some((f) => (isDir ? f.startsWith(p + "/") : f === p));
    const hasIn = hit(inFiles), hasOut = hit(outFiles);
    if (!hasIn && !hasOut) return;
    const mark = el("span", "rel-mark");
    if (hasIn) mark.append(el("span", "in", "←"));
    if (hasOut) mark.append(el("span", "out", "→"));
    node.append(mark);
  });
}

function setRelTab(tab) {
  state.relTab = tab;
  for (const [id, name] of [["tab-links", "links"], ["tab-defs", "defs"]]) {
    $(id).classList.toggle("on", tab === name);
    $(id).setAttribute("aria-selected", String(tab === name));
  }
  $("rel-links").hidden = tab !== "links";
  $("rel-body").hidden = tab !== "defs";
  if (tab === "defs") runLookup();
}
function setPinned(on) {
  state.pinned = on;
  $("rel-pin").classList.toggle("on", on);
  $("rel-pin").setAttribute("aria-pressed", String(on));
  if (!on) runRelations();
}

// ---------- stato dell'indice ----------
let indexTimer;
async function pollIndex() {
  clearTimeout(indexTimer);
  let st;
  try { st = await call("index_status"); } catch (e) { return; }
  const wasRunning = state.index?.state === "running";
  state.index = st;
  renderIndex();
  if (st.state === "running") indexTimer = setTimeout(pollIndex, 250);
  else if (wasRunning || state.file) {  // ora i risultati sono completi
    runLookup();
    runRelations(true);
  }
}
function renderIndex() {
  const box = $("st-index");
  const st = state.index;
  box.className = "right";
  if (!st) { box.textContent = ""; return; }
  if (st.state === "running") {
    box.textContent = t("index_running", { done: st.done || 0, total: st.total || 0 });
    box.classList.add("busy");
  } else if (st.state === "done") {
    box.textContent = t("index_done", { files: st.files, symbols: st.symbols })
      + (st.files_with_errors ? t("index_errors", { n: st.files_with_errors }) : "");
  } else if (st.state === "unavailable") {
    box.textContent = t("index_unavailable");
    box.classList.add("warn");
  } else if (st.state === "error") {
    box.textContent = t("index_error");
    box.classList.add("warn");
  } else box.textContent = "";
}

// ---------- Monaco ----------
function loadMonaco() {
  return new Promise((resolve, reject) => {
    window.require.config({ paths: { vs: "vendor/monaco/vs" } });
    window.require(["vs/editor/editor.main"], () => resolve(window.monaco), reject);
  });
}
function defineThemes(m) {
  m.editor.defineTheme("studycode-light", { base: "vs", inherit: true, rules: [],
    colors: { "editor.background": "#ffffff", "editorLineNumber.foreground": "#9aa3b2", "editor.lineHighlightBackground": "#f3f5f8" } });
  m.editor.defineTheme("studycode-dark", { base: "vs-dark", inherit: true, rules: [],
    colors: { "editor.background": "#181e28", "editorLineNumber.foreground": "#5b6578", "editor.lineHighlightBackground": "#1e2532" } });
}

// ---------- avvio ----------
async function init() {
  api = window.pywebview.api;
  state.settings = await call("get_settings");
  applyTexts();
  applyTheme();
  applyLayout();

  const m = await loadMonaco();
  state.monaco = m;
  defineThemes(m);
  await document.fonts.load('14px "IBM Plex Mono"').catch(() => {});
  state.editor = m.editor.create($("editor"), {
    model: null,
    readOnly: true,
    automaticLayout: true,
    fontFamily: '"IBM Plex Mono", Consolas, monospace',
    fontSize: state.settings.font_size,
    minimap: { enabled: true },
    renderWhitespace: "selection",
    scrollBeyondLastLine: false,
    smoothScrolling: true,
    theme: effectiveTheme() === "dark" ? "studycode-dark" : "studycode-light",
  });
  m.editor.remeasureFonts();
  state.editor.addCommand(m.KeyMod.CtrlCmd | m.KeyCode.KeyS, () => saveFile());
  state.editor.addCommand(m.KeyCode.F12, () => goToDefinition());
  state.editor.addCommand(m.KeyMod.Alt | m.KeyCode.LeftArrow, () => goBack());
  state.editor.onDidChangeCursorPosition((e) => { updateStatus(e.position); updateSymbol(e.position); });

  // pulsanti
  $("btn-open").addEventListener("click", chooseFolder);
  $("btn-open-2").addEventListener("click", chooseFolder);
  $("btn-reopen").addEventListener("click", async () => {
    try { await openFolder(await call("open_last_folder")); } catch (e) { showError(e); }
  });
  $("mode-read").addEventListener("click", () => state.edit && setEdit(false));
  $("mode-edit").addEventListener("click", () => !state.edit && setEdit(true));
  $("btn-save").addEventListener("click", saveFile);
  $("toggle-tree").addEventListener("click", () => { saveSettings({ show_tree: !state.settings.show_tree }); applyLayout(); });
  $("toggle-rel").addEventListener("click", () => { saveSettings({ show_relations: !state.settings.show_relations }); applyLayout(); });
  $("opt-side").addEventListener("change", (e) => { saveSettings({ tree_side: e.target.value }); applyLayout(); });
  $("opt-theme").addEventListener("change", (e) => { saveSettings({ theme: e.target.value }); applyTheme(); });
  $("opt-lang").addEventListener("change", (e) => { saveSettings({ lang: e.target.value }); applyTexts(); });
  $("btn-back").addEventListener("click", goBack);
  $("tab-links").addEventListener("click", () => setRelTab("links"));
  $("tab-defs").addEventListener("click", () => setRelTab("defs"));
  $("rel-pin").addEventListener("click", () => setPinned(!state.pinned));
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveFile(); }
    if (e.altKey && e.key === "ArrowLeft" && !e.target.closest?.(".monaco-editor")) { e.preventDefault(); goBack(); }
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#menu")) $("menu").open = false; });

  makeSplitter($("split-tree"), { axis: "x", cssVar: "--tree-w", key: "tree_width", min: 160,
    max: () => Math.min(900, window.innerWidth - 360), invert: () => state.settings.tree_side === "right" });
  makeSplitter($("split-rel"), { axis: "y", cssVar: "--rel-h", key: "relations_height", min: 80,
    max: () => Math.min(900, window.innerHeight - 220), invert: () => true });

  if (state.settings.last_folder) {
    $("last-path").textContent = state.settings.last_folder;
    $("last-folder").hidden = false;
  }
  updateStatus();
}

let started = false;
function boot() {
  if (started || !window.pywebview?.api) return;
  started = true;
  init().catch((e) => { console.error(e); toast(t("err_internal"), true); });
}
window.addEventListener("pywebviewready", boot);
boot();
