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
  flow: { on: false, entries: null, entry: null, group: "package", depth: 3, probable: false, data: null, sel: -1, seq: 0 },
  risks: null,       // punti sensibili del progetto {categories, items, truncated}
  riskFilter: null,  // categoria selezionata; null = tutte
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
  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => { el.placeholder = t(el.dataset.i18nPlaceholder); });
  document.querySelectorAll("[data-i18n-title]").forEach((el) => { el.title = t(el.dataset.i18nTitle); });
  renderRisks();
  if (state.flow.entries) fillFlowEntries();
  if (state.flow.on) renderFlow();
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
  state.risks = null;
  state.riskFilter = null;
  resetFlow();
  renderRisks();
  if (state.settings.analysis_mode) setRelTab("risks");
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
  if (on && state.settings.analysis_mode) { toast(t("err_analysis_mode"), true); return; }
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
  renderRelations();  // mostra o nasconde i pulsanti delle annotazioni
  if (!silent) toast(on ? t("edit_on") : t("edit_off"));
}

// ---------- barra di stato e pannello relazioni ----------
function updateStatus(pos) {
  const st = $("st-mode");
  const analysis = !!state.settings?.analysis_mode;
  st.textContent = analysis ? t("mode_analysis") : state.edit ? t("mode_edit") : t("mode_read");
  st.className = analysis ? "analysis" : state.edit ? "edit" : "";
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
  const beforeList = $("col-in"), afterList = $("col-out");
  focusBox.replaceChildren();
  beforeList.replaceChildren();
  afterList.replaceChildren();
  $("links-note").textContent = "";
  const running = state.index?.state === "running";

  const isModule = R?.focus?.kind === "module";
  setColTitle("col-in-title", "◂", isModule ? t("col_module_before") : t("col_before"),
    R?.focus ? R.before?.length : null, t("col_before_hint"));
  setColTitle("col-out-title", "▸", isModule ? t("col_module_after") : t("col_after"),
    R?.focus ? R.after?.length : null, t("col_after_hint"));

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
    const msg = R.confidence === "external" ? "external_call" : R.confidence === "dynamic" ? "dynamic_call" : "unknown_call";
    let note = t(msg, { label: R.label });
    if (R.confidence !== "external" && R.site) {
      if (state.edit) {
        const b = el("button", "act", "✎ " + t("annotate"));
        b.type = "button";
        b.addEventListener("click", () => openPicker(R.site));
        focusBox.append(b);
      } else note += " " + t("annotate_edit_hint");
    }
    $("links-note").textContent = note;
    paintRelations();
    return;
  }

  // intestazione: il nodo al centro del flusso
  const f = R.focus;
  const kind = el("span", "kind " + f.kind, t("kind_" + f.kind));
  const sig = el("span", "sig", f.kind === "module" ? (f.signature || f.path) : (f.signature || f.qualname));
  sig.title = sig.textContent;
  const mod = el("button", "loc", where(f.path, f.name_line));
  mod.type = "button";
  mod.addEventListener("click", () => goTo(f.path, f.name_line, f.name_col, f.kind === "module" ? 0 : f.name.length));
  const why = el("span", "why", (R.reason === "call" || R.reason === "reference")
    ? t("why_" + R.reason, { line: R.site.line }) : t("why_" + R.reason));
  focusBox.append(kind, sig, mod, why);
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

  // sinistra: PRIMA (da cosa dipende)  —  destra: DOPO (chi lo usa)
  if (!R.before.length) beforeList.append(el("div", "empty", t(isModule ? "none_module_before" : "none_before")));
  for (const g of R.before) beforeList.append(...flowRow(g, "before", 0, [f.id]));
  if (!R.after.length) afterList.append(el("div", "empty", t(isModule ? "none_importers" : "none_after")));
  for (const g of R.after) afterList.append(...flowRow(g, "after", 0, [f.id]));

  $("links-note").textContent = running ? t("index_wait") : t("links_hint");
  paintRelations();
}

function setColTitle(id, arrow, text, count, hint) {
  const h = $(id);
  h.replaceChildren(el("span", "arrow", arrow), text);
  if (count != null) h.append(el("span", "muted", `(${count})`));
  h.title = hint || "";
}

// Una riga del flusso. side = "before" (da cosa dipende) | "after" (chi lo usa).
// Clic: va al codice. ▸: continua la catena nella stessa direzione.
function flowRow(g, side, depth, ancestors) {
  const nodes = side === "before" ? g.nodes : [g.node];
  const node = nodes[0];
  const ext = !node;
  const row = el("div", "rrow" + (ext ? " ext" : ""));
  row.setAttribute("role", "treeitem");
  row.tabIndex = 0;
  row.style.setProperty("--depth", depth);
  const loops = !ext && ancestors.includes(node.id);
  const canExpand = !ext && node.kind !== "module" && !loops && depth < 8;
  const tw = el("button", "tw", canExpand ? "▸" : "");
  tw.type = "button";
  tw.tabIndex = -1;
  const rel = el("span", "rel " + g.rel, t("rel_" + g.rel));
  const nm = el("span", "nm");
  if (ext) nm.textContent = g.label;
  else if (node.kind === "module") nm.textContent = t("module_code");
  else nm.textContent = nodes.length > 1 ? `${node.name}  (${nodes.map((x) => x.qualname).join(" | ")})` : node.qualname;
  nm.title = ext ? g.label : nodes.map((x) => `${x.signature || x.qualname}\n${where(x.path, x.name_line)}`).join("\n\n");
  const modName = el("span", "mod", ext ? "" : node.path);
  const meta = el("span", "meta");
  const site = g.sites[0];
  const line = ext || side === "after" ? site.line : node.name_line;
  meta.append(el("span", null, `${t("status_ln")} ${line}`));
  if (g.sites.length > 1) meta.append(el("span", null, t("times", { n: g.sites.length })));
  if (loops) meta.append(el("span", "loop", t("loop")));
  meta.append(confChip(g.confidence));
  if (side === "before" && state.edit && site.caller !== undefined && !String(site.text).startsWith("@")) {
    if (g.confidence === "annotated" && g.annotation) {
      const x = el("button", "act remove", "✕");
      x.type = "button";
      x.title = t("remove_annotation");
      x.addEventListener("click", (e) => { e.stopPropagation(); removeAnnotation(g.annotation); });
      meta.append(x);
    } else if (["dynamic", "probable", "unknown"].includes(g.confidence)) {
      const b = el("button", "act", t("annotate_short"));
      b.type = "button";
      b.title = t("annotate");
      b.addEventListener("click", (e) => { e.stopPropagation(); openPicker(site); });
      meta.append(b);
    }
  }
  const main = el("span", "main");
  main.append(nm, modName);
  row.append(tw, rel, main, meta);

  const holder = document.createDocumentFragment();
  holder.append(row);
  const kids = el("div");
  kids.setAttribute("role", "group");
  kids.hidden = true;
  holder.append(kids);

  const jump = () => {
    if (side === "after" || ext) goTo(site.path, site.line, site.col, site.end_col - site.col);
    else goTo(node.path, node.name_line, node.name_col, node.kind === "module" ? 0 : node.name.length);
  };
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
      try { sub = await call("relations", node.id); } catch (e) { kids.replaceChildren(); showError(e); return; }
      kids.replaceChildren();
      const list = side === "before" ? sub.before : sub.after;
      if (!list.length) {
        const empty = el("div", "empty", t(side === "before" ? "none_before" : "none_after"));
        empty.style.paddingLeft = `${22 + (depth + 1) * 16}px`;
        kids.append(empty);
      }
      for (const sg of list) kids.append(...flowRow(sg, side, depth + 1, [...ancestors, node.id]));
    });
  }
  return [holder];
}

// ---------- annotazioni: "questa chiamata porta lì" (solo in modalità Modifica) ----------
const picker = { site: null, chosen: null, seq: 0, timer: null };
function openPicker(site) {
  picker.site = site;
  picker.chosen = null;
  $("picker-call").textContent = `${site.text}  —  ${site.path}:${site.line}`;
  $("picker-q").value = "";
  $("picker-note").value = "";
  $("picker-save").disabled = true;
  $("picker").hidden = false;
  searchPicker("");
  $("picker-q").focus();
}
function closePicker() {
  $("picker").hidden = true;
  picker.site = null;
}
async function searchPicker(q) {
  const seq = ++picker.seq;
  let items = [];
  try { items = await call("search_symbols", q, 40); } catch (e) { return; }
  if (seq !== picker.seq) return;
  const list = $("picker-list");
  list.replaceChildren();
  for (const s of items) {
    const b = el("button", "pick" + (picker.chosen?.id === s.id ? " on" : ""));
    b.type = "button";
    b.setAttribute("role", "option");
    b.append(el("span", "kind", t("kind_" + s.kind)), el("span", "nm", s.qualname), el("span", "where", where(s.path, s.name_line)));
    b.title = s.signature || s.qualname;
    b.addEventListener("click", () => {
      picker.chosen = s;
      list.querySelectorAll(".pick").forEach((n) => n.classList.remove("on"));
      b.classList.add("on");
      b.setAttribute("aria-selected", "true");
      $("picker-save").disabled = false;
    });
    b.addEventListener("dblclick", () => savePicker());
    list.append(b);
  }
}
async function savePicker() {
  if (!picker.site || !picker.chosen) return;
  const s = picker.site;
  try {
    await call("annotate", s.path, s.line, s.col, s.caller || "", s.text, picker.chosen.id, $("picker-note").value);
  } catch (e) { showError(e); return; }
  closePicker();
  toast(t("annotate_saved"));
  runRelations(true);
}
async function removeAnnotation(id) {
  try { await call("remove_annotation", id); } catch (e) { showError(e); return; }
  toast(t("annotate_removed"));
  runRelations(true);
}

async function showRelationsOf(symbolId, extra) {
  let res;
  try { res = await call("relations", symbolId); } catch (e) { showError(e); return; }
  state.rel = Object.assign({ indexed: true, reason: "definition" }, extra || {}, res);
  renderRelations();
}

// Evidenzia nel codice dove il nodo viene usato e, nell'albero, i file collegati.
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
      for (const g of R.after || [])
        for (const s of g.sites)
          if (s.path === state.file.path && s.end_col > s.col)
            decos.push({ range: new m.Range(s.line, s.col, s.line, s.end_col),
              options: { inlineClassName: "cm-callsite", overviewRuler: { color: "#1f7a4d", position: 4 } } });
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
  const beforeFiles = new Set(), afterFiles = new Set();
  for (const g of R.before || []) for (const x of g.nodes) beforeFiles.add(x.path);
  for (const g of R.after || []) afterFiles.add(g.node.path);
  beforeFiles.delete(R.focus.path);
  afterFiles.delete(R.focus.path);
  document.querySelectorAll(".node").forEach((node) => {
    const p = node.dataset.path;
    const isDir = node.classList.contains("dir");
    const hit = (set) => [...set].some((f) => (isDir ? f.startsWith(p + "/") : f === p));
    const isFocus = !isDir && p === R.focus.path;
    const hasBefore = hit(beforeFiles), hasAfter = hit(afterFiles);
    if (!hasBefore && !hasAfter && !isFocus) return;
    const mark = el("span", "rel-mark");
    if (hasBefore) mark.append(el("span", "in", "◂"));
    if (isFocus) mark.append(el("span", "here", "●"));
    if (hasAfter) mark.append(el("span", "out", "▸"));
    node.append(mark);
  });
}

function setRelTab(tab) {
  state.relTab = tab;
  for (const [id, name] of [["tab-links", "links"], ["tab-defs", "defs"], ["tab-risks", "risks"]]) {
    $(id).classList.toggle("on", tab === name);
    $(id).setAttribute("aria-selected", String(tab === name));
  }
  $("rel-links").hidden = tab !== "links";
  $("rel-body").hidden = tab !== "defs";
  $("rel-risks").hidden = tab !== "risks";
  $("rel-pin").hidden = tab === "risks";
  if (tab === "defs") runLookup();
  if (tab === "risks" && !state.risks) runRisks();
}

// ---------- vista di flusso (M3.5) ----------
// Le corsie sono i pacchetti (o i moduli); le righe sono i passi, nell'ordine in cui il codice
// li esegue partendo dal punto di ingresso. La linea orizzontale segna il salto di corsia.
function setFlow(on) {
  const F = state.flow;
  F.on = on;
  $("flow").hidden = !on;
  $("editor").style.visibility = on ? "hidden" : "";  // Monaco disegna minimappa e barre sopra a tutto
  $("toggle-flow").classList.toggle("on", on);
  $("toggle-flow").setAttribute("aria-pressed", String(on));
  if (on && state.folder) {
    if (!F.entries) loadFlowEntries();
    else renderFlow();
  }
  if (on && !state.folder) renderFlow();
  if (!on) state.editor?.layout();
}
async function loadFlowEntries() {
  const F = state.flow;
  try { F.entries = await call("flow_entries"); } catch (e) { F.entries = []; }
  if (!F.entry || !F.entries.some((x) => x.node.id === F.entry)) F.entry = F.entries[0]?.node.id || null;
  fillFlowEntries();
  runFlow();
}
function entryLabel(node) {
  return node.kind === "module" ? node.path : `${node.qualname}  (${node.path})`;
}
function fillFlowEntries() {
  const F = state.flow, sel = $("flow-entry");
  sel.replaceChildren();
  const groups = {};
  for (const e of F.entries || []) {
    if (!groups[e.why]) {
      groups[e.why] = el("optgroup");
      groups[e.why].label = t("flow_why_" + e.why);
    }
    const o = el("option", "", entryLabel(e.node));
    o.value = e.node.id;
    groups[e.why].append(o);
  }
  if (F.custom && !(F.entries || []).some((e) => e.node.id === F.custom.id)) {
    const g = el("optgroup");
    g.label = t("flow_why_here");
    const o = el("option", "", entryLabel(F.custom));
    o.value = F.custom.id;
    g.append(o);
    sel.append(g);
  }
  for (const why of ["main", "script", "root"]) if (groups[why]) sel.append(groups[why]);
  sel.disabled = !sel.options.length;
  if (F.entry) sel.value = F.entry;
}
async function runFlow() {
  const F = state.flow;
  if (!F.on) return;
  if (!state.folder || !F.entry) { F.data = null; renderFlow(); return; }
  const seq = ++F.seq;
  let data;
  try { data = await call("flow", F.entry, F.group, F.depth, F.probable); } catch (e) { showError(e); return; }
  if (seq !== F.seq) return;
  F.data = data;
  F.sel = -1;
  renderFlow();
}
function laneName(id) {
  return id ? id.split("/").pop() : (state.folder?.name || "/");
}
function renderFlow() {
  const F = state.flow, D = F.data;
  const grid = $("flow-grid"), sum = $("flow-sum");
  grid.replaceChildren();
  sum.replaceChildren();
  $("flow-open").disabled = F.sel < 0;
  for (const b of $("flow-group").querySelectorAll(".seg-btn")) {
    b.classList.toggle("on", b.dataset.group === F.group);
    b.setAttribute("aria-pressed", String(b.dataset.group === F.group));
  }
  if (!state.folder) { grid.append(el("p", "muted flow-empty", t("flow_no_folder"))); return; }
  if (!F.entries) { grid.append(el("p", "muted flow-empty", t("flow_loading"))); return; }
  if (!F.entry) {
    grid.append(el("p", "muted flow-empty", state.index?.state === "running" ? t("flow_loading") : t("flow_no_entries")));
    return;
  }
  if (!D) return;

  // riepilogo: quante volte il flusso passa da un pacchetto all'altro
  sum.append(el("span", "flow-count", t("flow_count", { steps: D.steps.length, lanes: D.lanes.length })));
  if (D.transitions.length) {
    sum.append(el("span", "muted", t("flow_moves")));
    for (const m of D.transitions.slice(0, 8)) {
      const c = el("span", "move");
      c.append(el("b", "", laneName(m.from)), el("span", "arr", "→"), el("b", "", laneName(m.to)), el("span", "n", String(m.count)));
      sum.append(c);
    }
  }
  const notes = [];
  if (D.hidden) notes.push(t("flow_hidden", { n: D.hidden }));
  if (D.truncated) notes.push(t("flow_truncated"));
  if (notes.length) sum.append(el("span", "muted flow-notes", notes.join(" ")));

  const L = D.lanes.length;
  grid.style.gridTemplateColumns = `2.75rem repeat(${L}, minmax(11.5rem, 1fr))`;
  grid.style.setProperty("--lanes", String(L));
  grid.append(el("div", "lane-head corner"));
  D.lanes.forEach((ln, i) => {
    const h = el("div", "lane-head");
    h.style.gridColumn = String(i + 2);
    const name = el("span", "lane-name", laneName(ln.id));
    h.title = ln.id || state.folder?.name || "";
    if (ln.id.includes("/")) h.append(el("span", "lane-dir", ln.id.slice(0, ln.id.lastIndexOf("/") + 1)));
    h.append(name, el("span", "lane-n", String(ln.count)));
    grid.append(h);
    const rail = el("div", "lane-rail");
    rail.style.gridColumn = String(i + 2);
    if (i % 2) rail.classList.add("alt");
    rail.style.gridRow = `2 / ${D.steps.length + 2}`;
    grid.append(rail);
  });
  let prev = null;
  D.steps.forEach((st, i) => {
    const row = i + 2;
    const num = el("div", "step-n", i === 0 ? "" : String(i));
    num.style.gridRow = String(row);
    grid.append(num);
    if (prev !== null && prev !== st.lane_index) {  // salto di corsia
      const a = Math.min(prev, st.lane_index), b = Math.max(prev, st.lane_index);
      const j = el("div", "jump " + (st.lane_index > prev ? "right" : "left"));
      j.style.gridRow = String(row);
      j.style.gridColumn = `${a + 2} / ${b + 3}`;
      j.style.setProperty("--span", String(b - a + 1));
      grid.append(j);
    }
    prev = st.lane_index;
    grid.append(flowStep(st, i, row));
  });
}
function flowStep(st, i, row) {
  const F = state.flow;
  const b = el("button", "fstep" + (i === 0 ? " entry" : "") + (F.sel === i ? " sel" : "")
    + (st.confidence === "probable" ? " probable" : "") + (st.confidence === "dynamic" ? " dynamic" : "")
    + (st.repeat || st.recursive ? " seen" : ""));
  b.type = "button";
  b.setAttribute("role", "listitem");
  b.style.gridRow = String(row);
  b.style.gridColumn = String(st.lane_index + 2);
  b.style.setProperty("--d", String(Math.max(0, st.depth - 1)));
  const n = st.node;
  const top = el("span", "fs-top");
  if (st.depth > 1) top.append(el("span", "fs-depth", "↳"));
  top.append(el("span", "fs-name", n ? (n.kind === "module" ? n.name : n.qualname) : st.label));
  if (st.times > 1) top.append(el("span", "fs-times", "×" + st.times));
  b.append(top);
  const tags = el("span", "fs-tags");
  const tag = (cls, key, vars) => tags.append(el("span", "ftag " + cls, t(key, vars)));
  for (const c of st.ctx || []) tag("ctx " + c, "flow_ctx_" + c);
  if (st.use) tag("use", "flow_use");
  if (st.made_by) tag("made", "flow_made_by", { name: st.made_by.qualname });
  if (st.recursive) tag("flag", "flow_recursive");
  else if (st.repeat) tag("flag", "flow_repeat");
  if (st.more) tag("flag more", "flow_more");
  if (st.confidence === "probable") tag("conf", "conf_probable");
  if (st.confidence === "dynamic") tag("conf", "flow_dynamic");
  if (st.alternatives?.length) tag("conf", "flow_alternatives", { n: st.alternatives.length });
  if (tags.childElementCount) b.append(tags);
  const where = st.site ? `${st.site.path}:${st.site.line}` : n ? `${n.path}:${n.name_line}` : "";
  b.title = `${n ? (n.signature || n.qualname) : st.label}\n${where}\n${t("flow_step_hint")}`;
  b.addEventListener("click", () => selectFlowStep(i));
  b.addEventListener("dblclick", () => openFlowStep(i));
  b.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && e.shiftKey) { e.preventDefault(); openFlowStep(i); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const next = $("flow-grid").querySelectorAll(".fstep")[i + (e.key === "ArrowDown" ? 1 : -1)];
      if (next) { next.focus(); next.click(); }
    }
  });
  return b;
}
async function selectFlowStep(i) {
  const F = state.flow;
  F.sel = i;
  $("flow-grid").querySelectorAll(".fstep").forEach((x, k) => x.classList.toggle("sel", k === i));
  $("flow-open").disabled = false;
  const st = F.data.steps[i];
  if (!st.node) return;
  state.pinned = true;
  $("rel-pin").classList.add("on");
  $("rel-pin").setAttribute("aria-pressed", "true");
  state.relSeq++;
  if (state.relTab !== "links") setRelTab("links");
  await showRelationsOf(st.node.id);
}
async function openFlowStep(i) {
  const st = state.flow.data?.steps[i];
  if (!st) return;
  setFlow(false);
  if (st.site) await goTo(st.site.path, st.site.line, st.site.col, st.site.end_col - st.site.col);
  else if (st.node) await goTo(st.node.path, st.node.name_line, st.node.name_col, st.node.kind === "module" ? 0 : st.node.name.length);
}
function flowFromHere() {
  const f = state.rel?.focus;
  if (!f || !["function", "method", "class", "module"].includes(f.kind)) { toast(t("flow_here_none"), true); return; }
  const F = state.flow;
  F.custom = f;
  F.entry = f.id;
  fillFlowEntries();
  runFlow();
}
function resetFlow() {
  const F = state.flow;
  Object.assign(F, { entries: null, entry: null, custom: null, data: null, sel: -1 });
  if (F.on) { renderFlow(); loadFlowEntries(); }
}

// ---------- stampa ed export PDF (M5) ----------
// Si stampa una pagina pulita (codice colorato con i numeri di riga, collegamenti, flusso)
// con la finestra di stampa di Windows: «Salva come PDF» o «Microsoft Print to PDF» danno il PDF.
// Niente rete, niente programmi esterni.
function openPrint() {
  const hasFile = !!state.file, hasRel = !!state.rel?.focus, hasFlow = !!state.flow.data;
  if (!hasFile && !hasRel && !hasFlow) { toast(t("print_nothing"), true); return; }
  const set = (id, ok, name) => {
    $(id).disabled = !ok;
    $(id).checked = ok;
    $(id + "-name").textContent = ok ? name : "";
  };
  set("print-code", hasFile, state.file?.path || "");
  set("print-rel", hasRel, hasRel ? (state.rel.focus.kind === "module" ? state.rel.focus.path : state.rel.focus.qualname) : "");
  set("print-flow", hasFlow, hasFlow ? entryLabel(state.flow.data.entry) : "");
  if (hasFlow && state.flow.on) { $("print-code").checked = false; $("print-rel").checked = false; }
  $("print-dlg").hidden = false;
  $("print-go").focus();
}
function closePrint() { $("print-dlg").hidden = true; }
function printHeader(title, sub) {
  const h = el("header", "p-head");
  h.append(el("h1", "", title));
  const meta = [state.folder?.name, sub, new Date().toLocaleString(state.settings.lang === "en" ? "en-GB" : "it-IT"),
    "StudyCode " + (state.version || "")].filter(Boolean);
  h.append(el("p", "", meta.join("  ·  ")));
  return h;
}
async function printCode(root) {
  const m = state.monaco, model = state.editor.getModel();
  const sec = el("section", "p-sec p-code");
  sec.append(printHeader(state.file.path, `${state.file.language}, ${model.getLineCount()} ${t("status_lines")}`));
  const html = await m.editor.colorize(model.getValue(), model.getLanguageId(), { tabSize: 4 });
  // Monaco mette i colori dei token in un foglio di stile valido solo a schermo: li copiamo per la stampa
  const rules = [];
  for (const sheet of document.styleSheets) {
    let list = [];
    try { list = [...sheet.cssRules]; } catch (e) { continue; }
    for (const r of list) if (/^\.mtk\d+|^\.mtk[ib]/.test(r.selectorText || "")) rules.push(".print-root " + r.cssText);
  }
  const style = el("style");
  style.textContent = rules.join("\n");
  sec.append(style);
  const lines = html.split(/<br\/?>/);
  if (lines.length > 1 && lines[lines.length - 1] === "") lines.pop();
  const body = el("div", "p-lines");
  const parts = [];
  lines.forEach((ln, i) => { parts.push(`<div class="p-ln"><span class="p-no">${i + 1}</span><span class="p-tx">${ln || " "}</span></div>`); });
  body.innerHTML = parts.join("");  // HTML prodotto da Monaco: il testo del file è già protetto
  sec.append(body);
  root.append(sec);
}
function printRelations(root) {
  const f = state.rel.focus;
  const sec = el("section", "p-sec p-rel");
  sec.append(printHeader(t("print_rel"), f.kind === "module" ? f.path : `${f.qualname} — ${f.path}:${f.name_line}`));
  sec.append($("focus").cloneNode(true), $("cols").cloneNode(true));
  root.append(sec);
}
function printFlow(root) {
  const D = state.flow.data;
  const sec = el("section", "p-sec p-flow");
  sec.append(printHeader(t("print_flow"), `${entryLabel(D.entry)}, ${t(state.flow.group === "package" ? "flow_packages" : "flow_modules").toLowerCase()}, ${t("flow_depth").toLowerCase()} ${D.depth}`));
  sec.append($("flow-sum").cloneNode(true), $("flow-grid").cloneNode(true));
  root.append(sec);
}
async function doPrint() {
  const root = $("print-root");
  root.replaceChildren();
  const want = { code: $("print-code").checked, rel: $("print-rel").checked, flow: $("print-flow").checked };
  closePrint();
  if (!want.code && !want.rel && !want.flow) return;
  const m = state.monaco;
  const dark = effectiveTheme() === "dark";
  if (dark) m.editor.setTheme("studycode-light");  // colori del codice leggibili su carta
  try {
    if (want.code && state.file) await printCode(root);
    if (want.rel && state.rel?.focus) printRelations(root);
    if (want.flow && state.flow.data) printFlow(root);
  } catch (e) { console.error(e); toast(t("err_internal"), true); }
  document.body.classList.add("printing");
  const done = () => {
    document.body.classList.remove("printing");
    root.replaceChildren();
    if (dark) m.editor.setTheme("studycode-dark");
    window.removeEventListener("afterprint", done);
  };
  window.addEventListener("afterprint", done);
  setTimeout(() => window.print(), 30);
}

// ---------- modalità analisi e punti sensibili ----------
// Analisi: il progetto non si può modificare (lo impone anche Python). Serve per studiare
// codice di cui non ci si fida: StudyCode lo legge soltanto, non lo esegue mai.
async function setAnalysis(on) {
  if (on && state.edit) {
    if (!(await confirmLeave())) return;
  }
  try { await call("set_analysis_mode", on); } catch (e) { showError(e); return; }
  state.settings.analysis_mode = on;
  if (on && state.edit) {
    state.edit = false;
    state.editor?.updateOptions({ readOnly: true });
  }
  applyAnalysis();
  toast(on ? t("analysis_on") : t("analysis_off"));
  if (on && state.folder) setRelTab("risks");
}
function applyAnalysis() {
  const on = !!state.settings.analysis_mode;
  document.body.classList.toggle("analysis", on);
  $("btn-analysis").classList.toggle("on", on);
  $("btn-analysis").setAttribute("aria-pressed", String(on));
  $("mode-edit").disabled = on;
  $("mode-read").classList.toggle("on", !state.edit);
  $("mode-edit").classList.toggle("on", state.edit);
  $("mode-read").setAttribute("aria-pressed", String(!state.edit));
  $("mode-edit").setAttribute("aria-pressed", String(state.edit));
  $("btn-save").hidden = !state.edit;
  updateStatus();
  renderRelations();
}
async function runRisks() {
  if (!state.folder) return;
  try { state.risks = await call("sensitive_points"); } catch (e) { state.risks = null; return; }
  renderRisks();
}
function renderRisks() {
  const R = state.risks;
  const cats = $("risk-cats"), list = $("risk-list");
  cats.textContent = ""; list.textContent = "";
  const total = R ? R.items.length : 0;
  $("risks-count").textContent = R ? String(total) + (R.truncated ? "+" : "") : "";
  $("risks-count").classList.toggle("hot", total > 0);
  if (!R) return;
  if (state.riskFilter && !R.items.some((x) => x.category === state.riskFilter)) state.riskFilter = null;
  const all = el("button", "chip" + (state.riskFilter ? "" : " on"), `${t("risk_all")} ${total}`);
  all.type = "button";
  all.addEventListener("click", () => { state.riskFilter = null; renderRisks(); });
  cats.append(all);
  for (const c of R.categories) {
    if (!c.count) continue;
    const b = el("button", `chip risk-chip ${c.id}` + (state.riskFilter === c.id ? " on" : ""), `${t("risk_" + c.id)} ${c.count}`);
    b.type = "button";
    b.title = t("risk_" + c.id + "_hint");
    b.addEventListener("click", () => { state.riskFilter = state.riskFilter === c.id ? null : c.id; renderRisks(); });
    cats.append(b);
  }
  const items = R.items.filter((x) => !state.riskFilter || x.category === state.riskFilter);
  if (!items.length) {
    list.append(el("p", "muted empty", state.index?.state === "running" ? t("risks_wait") : t("risks_none")));
    return;
  }
  for (const it of items.slice(0, 500)) {
    const row = el("button", "rrow risk");
    row.type = "button";
    row.setAttribute("role", "listitem");
    row.append(el("span", "tw"), el("span", `rel risk-chip ${it.category}`, t("risk_" + it.category)));
    const main = el("span", "main");
    main.append(el("span", "nm", it.label));
    const n = it.node;
    main.append(el("span", "mod", n.kind === "module" ? t("risk_module_level") : `${t("risk_in")} ${n.qualname}`));
    row.append(main);
    const meta = el("span", "meta");
    meta.append(el("span", "", `${it.site.path}:${it.site.line}`));
    row.append(meta);
    row.title = t("risk_open_hint");
    row.addEventListener("click", () => openRisk(it));
    list.append(row);
  }
  if (items.length > 500) list.append(el("p", "muted empty", t("risks_more", { n: items.length - 500 })));
}
// Dal punto sensibile alla catena: chi ha creato/chiama la funzione che lo contiene (Prima)
// e dove finisce il suo risultato (Dopo).
async function openRisk(it) {
  await goTo(it.site.path, it.site.line, it.site.col, it.site.end_col - it.site.col);
  if (state.file?.path !== it.site.path) return;
  state.pinned = true;
  $("rel-pin").classList.add("on");
  $("rel-pin").setAttribute("aria-pressed", "true");
  state.relSeq++;
  setRelTab("links");
  await showRelationsOf(it.node.id);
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
    if (state.relTab === "risks" || state.settings.analysis_mode || state.risks) runRisks();
    if (state.flow.on) loadFlowEntries();
    else state.flow.entries = null;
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
  try { state.version = (await call("app_info")).version; } catch (e) { state.version = ""; }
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
  $("tab-risks").addEventListener("click", () => setRelTab("risks"));
  $("btn-analysis").addEventListener("click", () => setAnalysis(!state.settings.analysis_mode));
  $("toggle-flow").addEventListener("click", () => setFlow(!state.flow.on));
  $("btn-print").addEventListener("click", openPrint);
  $("print-cancel").addEventListener("click", closePrint);
  $("print-go").addEventListener("click", doPrint);
  $("print-dlg").addEventListener("click", (e) => { if (e.target === $("print-dlg")) closePrint(); });
  $("print-dlg").addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); closePrint(); } });
  state.editor.addCommand(m.KeyMod.CtrlCmd | m.KeyCode.KeyP, openPrint);
  $("flow-entry").addEventListener("change", (e) => { state.flow.entry = e.target.value; runFlow(); });
  $("flow-here").addEventListener("click", flowFromHere);
  $("flow-group").addEventListener("click", (e) => {
    const g = e.target.closest("[data-group]")?.dataset.group;
    if (g && g !== state.flow.group) { state.flow.group = g; runFlow(); }
  });
  $("flow-depth").addEventListener("change", (e) => { state.flow.depth = Number(e.target.value); runFlow(); });
  $("flow-probable").addEventListener("change", (e) => { state.flow.probable = e.target.checked; runFlow(); });
  $("flow-open").addEventListener("click", () => openFlowStep(state.flow.sel));
  $("rel-pin").addEventListener("click", () => setPinned(!state.pinned));
  $("picker-cancel").addEventListener("click", closePicker);
  $("picker-save").addEventListener("click", savePicker);
  $("picker").addEventListener("click", (e) => { if (e.target === $("picker")) closePicker(); });
  $("picker").addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.preventDefault(); closePicker(); }
    if (e.key === "Enter" && e.target === $("picker-q")) {
      e.preventDefault();
      const first = $("picker-list").querySelector(".pick");
      if (first) { first.click(); first.focus(); }
    }
  });
  $("picker-q").addEventListener("input", (e) => {
    clearTimeout(picker.timer);
    picker.timer = setTimeout(() => searchPicker(e.target.value), 120);
  });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") { e.preventDefault(); saveFile(); }
    if (e.altKey && e.key === "ArrowLeft" && !e.target.closest?.(".monaco-editor")) { e.preventDefault(); goBack(); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "p") { e.preventDefault(); openPrint(); }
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
  applyAnalysis();
}

let started = false;
function boot() {
  if (started || !window.pywebview?.api) return;
  started = true;
  init().catch((e) => { console.error(e); toast(t("err_internal"), true); });
}
window.addEventListener("pywebviewready", boot);
boot();
