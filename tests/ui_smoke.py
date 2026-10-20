"""Controllo dell'interfaccia in un browser headless, con il backend Python vero.

Facoltativo (richiede: pip install playwright && python -m playwright install chromium).
Uso:  python tests/ui_smoke.py [cartella_screenshot]
"""
import functools
import http.server
import shutil
import sys
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studycode.api import Api  # noqa: E402
from studycode.settings import Settings  # noqa: E402

METHODS = ["get_settings", "save_settings", "choose_folder", "open_last_folder",
           "list_dir", "read_file", "set_edit_mode", "write_file",
           "index_status", "lookup", "outline", "relations_at", "relations",
           "annotations", "annotate", "remove_annotation", "search_symbols",
           "set_analysis_mode", "sensitive_points", "flow_entries", "flow", "app_info"]
FIXTURE = ROOT / "tests" / "fixtures" / "py_demo"


def serve(directory: Path) -> int:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    handler = functools.partial(Quiet, directory=str(directory))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd.server_address[1]


def line_of(path: Path, needle: str) -> int:
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if needle in line:
            return n
    raise AssertionError(needle)


def main(shots: Path) -> None:
    tmp = Path(tempfile.mkdtemp())
    proj = tmp / "py_demo"
    shutil.copytree(FIXTURE, proj)
    shutil.copytree(ROOT / "tests" / "fixtures" / "js_ponte", proj / "js")  # l'esempio A -> B -> C
    shutil.copytree(ROOT / "tests" / "fixtures" / "py_oggetti", proj / "ogg")  # oggetti, dinamiche
    shutil.copytree(ROOT / "tests" / "fixtures" / "py_sensibili", proj / "sens")  # punti sensibili
    shutil.copytree(ROOT / "tests" / "fixtures" / "py_flusso", proj / "flusso")   # vista di flusso
    (proj / "run.sh").write_text("#!/bin/bash\npython3 -m app.main\n", encoding="utf-8")
    main_py = proj / "app" / "main.py"
    api = Api(Settings(tmp / "settings.json"), dialog=lambda start: str(proj))

    port = serve(ROOT / "studycode" / "ui")
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1320, "height": 820})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        for name in METHODS:
            page.expose_function("py_" + name, getattr(api, name))
        page.add_init_script(
            "window.pywebview={api:{" + ",".join(f"{m}:(...a)=>window.py_{m}(...a)" for m in METHODS) + "}};"
        )

        def cursor(line, col):
            page.evaluate(f"(() => {{ const e = monaco.editor.getEditors()[0]; e.focus(); e.setPosition({{lineNumber:{line}, column:{col}}}); }})()")

        def current_line():
            return page.evaluate("monaco.editor.getEditors()[0].getPosition().lineNumber")

        def wait_path(path):
            page.wait_for_function(f"document.getElementById('filebar-path').textContent === {path!r}")

        page.goto(f"http://127.0.0.1:{port}/index.html")
        page.wait_for_selector("#btn-open-2")
        page.wait_for_function("window.monaco !== undefined", timeout=20000)
        page.screenshot(path=str(shots / "1-benvenuto.png"))

        # --- M2: indice ----------------------------------------------------
        page.click("#btn-open-2")
        page.wait_for_function("document.getElementById('st-index').textContent.startsWith('Indice:')")
        assert "22 file" in page.text_content("#st-index"), page.text_content("#st-index")
        page.click('.node.dir[data-path="app"]')
        page.click('.node.file[data-path="app/main.py"]')
        wait_path("app/main.py")

        call_line = line_of(main_py, "    saluta(nome)")
        cursor(call_line, 6)

        # --- M3: collegamenti ----------------------------------------------
        page.wait_for_selector("#col-out .rrow")
        assert "def saluta(nome)" in page.text_content("#focus")
        assert "main" in page.text_content("#col-out")                # dopo: chi la usa
        assert "chiamata da" in page.text_content("#col-out")
        assert "Saluto" in page.text_content("#col-in")               # prima: cosa chiama
        assert "probabile" not in page.text_content("#col-in")      # Saluto(nome).stampa() è certo
        assert page.locator('.node.dir[data-path="app"] .rel-mark').count() == 1  # albero segnato
        page.click("#col-out .rrow .tw")                              # e chi usa main?
        page.wait_for_function("document.querySelectorAll('#col-out .rrow').length >= 2")
        assert "app/main.py" in page.locator("#col-out .rrow").nth(1).text_content()  # codice di modulo
        page.screenshot(path=str(shots / "2-collegamenti.png"))

        # --- nodo ponte (l'esempio JS): Prima creaFormatter/moduloA, Dopo report/moduloC ---
        page.click('.node.dir[data-path="js"]')
        page.click('.node.file[data-path="js/moduloB.js"]')
        wait_path("js/moduloB.js")
        cursor(3, 16)                                                 # su formattaCVE
        page.wait_for_function("document.getElementById('focus').textContent.includes('formattaCVE')")
        page.wait_for_selector("#col-out .rrow")
        before, after = page.text_content("#col-in"), page.text_content("#col-out")
        assert "creata da" in before and "creaFormatter" in before and "js/moduloA.js" in before, before
        assert "usata da" in after and "report" in after and "js/moduloC.js" in after, after
        page.screenshot(path=str(shots / "2b-nodo-ponte.png"))
        page.click("#col-out .rrow")                                  # va dove C la usa
        wait_path("js/moduloC.js")
        page.wait_for_function("document.getElementById('focus').textContent.includes('formattaCVE')")

        # --- chiamata dinamica e annotazione (solo in modalità Modifica) ---------------
        page.click('.node.dir[data-path="ogg"]')
        page.click('.node.file[data-path="ogg/azioni.py"]')
        wait_path("ogg/azioni.py")
        cursor(15, 12)                                                # getattr(obj, nome)()
        page.wait_for_function("document.getElementById('links-note').textContent.includes('dinamica')")
        assert page.locator("#focus .act").count() == 0               # in lettura: niente ✎
        page.click("#mode-edit")
        page.click("#focus .act")                                     # ✎ Indica la destinazione
        page.wait_for_selector("#picker:not([hidden])")
        page.fill("#picker-q", "maiusc")
        page.wait_for_function("document.querySelector('#picker-list .pick .nm')?.textContent === 'maiuscolo'")
        page.click("#picker-list .pick")
        page.click("#picker-save")
        page.wait_for_function("document.getElementById('focus').textContent.includes('maiuscolo')")
        assert "indicato da te" in page.text_content("#focus")
        assert (proj / ".studycode" / "annotazioni.json").exists()
        page.screenshot(path=str(shots / "2c-annotazione.png"))
        cursor(15, 5)                                                 # dentro dinamico: Prima mostra l'annotazione
        page.wait_for_function("document.getElementById('focus').textContent.includes('dinamico')")
        page.wait_for_selector("#col-in .act.remove")
        page.screenshot(path=str(shots / "2d-annotazione-prima.png"))
        page.click("#col-in .act.remove")                             # ✕ rimuove
        page.wait_for_function("document.getElementById('col-in').textContent.includes('dinamica')")
        page.click("#mode-read")
        page.click('.node.file[data-path="app/main.py"]')
        wait_path("app/main.py")
        cursor(line_of(main_py, "def main"), 6)                       # sulla definizione di main
        page.wait_for_function("document.getElementById('focus').textContent.includes('def main()')")
        page.click("#rel-pin")                                        # blocca su main
        cursor(1, 1)
        page.wait_for_timeout(400)
        assert "def main()" in page.text_content("#focus")
        page.click("#rel-pin")
        page.click("#tab-defs")                                       # scheda Definizioni (M2)
        cursor(call_line, 6)
        page.wait_for_selector(".def .match.import")
        first = page.locator(".def").first
        assert "app/servizi/saluti.py" in first.text_content()
        assert "main" in page.text_content("#rel-scope")
        page.screenshot(path=str(shots / "3-definizioni.png"))

        first.click()                                        # salto alla definizione
        wait_path("app/servizi/saluti.py")
        assert current_line() == line_of(proj / "app/servizi/saluti.py", "def saluta")
        assert page.is_enabled("#btn-back")
        page.click("#btn-back")                              # e ritorno
        wait_path("app/main.py")
        assert current_line() == call_line

        cursor(line_of(main_py, "S(nome).stampa()"), 5)      # F12 su un alias di import
        page.keyboard.press("F12")
        wait_path("app/servizi/saluti.py")
        assert current_line() == line_of(proj / "app/servizi/saluti.py", "class Saluto")
        page.keyboard.press("Alt+ArrowLeft")
        wait_path("app/main.py")

        cursor(line_of(main_py, "nome = os.environ"), 12)    # "os": libreria standard, non nel progetto
        page.wait_for_function("document.getElementById('rel-symbol').textContent === 'os'")
        page.wait_for_function("document.getElementById('rel-note').textContent.includes('Nessuna definizione')")
        assert "os" in page.text_content("#rel-imports")

        page.click('.node.file[data-path="run.sh"]')         # linguaggio non ancora analizzato
        wait_path("run.sh")
        cursor(2, 3)
        page.wait_for_function("document.getElementById('rel-note').textContent.includes('V2')")
        page.click('.node.file[data-path="app/main.py"]')
        wait_path("app/main.py")

        # --- M1: lettura/modifica -----------------------------------------
        cursor(1, 1)
        page.keyboard.type("XYZ")
        assert "XYZ" not in main_py.read_text(encoding="utf-8")
        page.click("#mode-edit")
        cursor(1, 1)
        page.keyboard.type("def aggiunta():\n    pass\n")
        assert page.is_visible("#dirty")
        page.keyboard.press("Control+s")
        page.wait_for_function("document.getElementById('dirty').hidden")
        assert main_py.read_text(encoding="utf-8").startswith("def aggiunta():")
        cursor(1, 6)                                         # l'indice segue il salvataggio
        page.wait_for_selector(".def .match.here")

        page.keyboard.type("altro ")
        page.click('.node.file[data-path="run.sh"]')
        page.wait_for_selector("#dialog:not([hidden])")
        page.click('[data-choice="discard"]')
        wait_path("run.sh")
        assert "altro" not in main_py.read_text(encoding="utf-8")

        # --- modalità analisi e punti sensibili ----------------------------
        page.click("#mode-edit")
        page.click("#btn-analysis")                          # forza la sola lettura
        page.wait_for_function("document.getElementById('tab-risks').getAttribute('aria-selected') === 'true'")
        page.wait_for_selector("#risk-list .rrow")
        assert page.is_disabled("#mode-edit") and page.is_hidden("#btn-save")
        assert "Analisi" in page.text_content("#st-mode")
        assert "subprocess.run" in page.text_content("#risk-list")
        page.screenshot(path=str(shots / "5-punti-sensibili.png"))
        page.click("#risk-cats .risk-chip.rete")              # filtro per categoria
        assert "subprocess" not in page.text_content("#risk-list")
        page.click("#risk-cats .risk-chip.rete")
        page.locator("#risk-list .rrow", has_text="subprocess.run").click()   # -> catena della funzione
        wait_path("sens/agente.py")
        page.wait_for_function("document.getElementById('focus').textContent.includes('esegui')")
        assert page.get_attribute("#rel-pin", "aria-pressed") == "true"
        page.wait_for_selector("#col-in .rrow")               # chi chiama esegui (Prima)
        page.screenshot(path=str(shots / "5b-catena-sensibile.png"))
        sens = proj / "sens" / "agente.py"
        before = sens.read_bytes()
        cursor(1, 1)
        page.keyboard.type("XYZ")
        assert sens.read_bytes() == before
        assert api.set_edit_mode(True)["error"] == "analysis_mode"
        page.click("#btn-analysis")
        assert page.is_enabled("#mode-edit")
        page.click("#rel-pin")
        page.click("#tab-defs")

        # --- vista di flusso (M3.5) -----------------------------------------
        assert page.is_hidden("#flow")                        # spenta di default
        page.click("#toggle-flow")
        page.wait_for_selector("#flow-grid .fstep")
        assert page.get_attribute("#toggle-flow", "aria-pressed") == "true"
        page.select_option("#flow-entry", "flusso/main.py::main")
        page.wait_for_function("document.querySelector('#flow-grid .fstep.entry')?.textContent.includes('main')"
                               " && document.querySelectorAll('#flow-grid .lane-head:not(.corner)').length === 4")
        lanes = page.locator("#flow-grid .lane-head:not(.corner)").all_text_contents()
        assert [x.rstrip("0123456789") for x in lanes] == ["flusso", "flusso/pkgA", "flusso/pkgB", "flusso/pkgC"], lanes
        assert page.locator("#flow-grid .jump").count() >= 8
        assert "pkgB→pkgC2" in page.text_content("#flow-sum").replace(" ", "")
        page.select_option("#flow-depth", "4")
        page.wait_for_function("document.body.textContent.includes('ricorsione')")
        page.screenshot(path=str(shots / "6-flusso.png"))
        page.locator("#flow-grid .fstep", has_text="report").click()     # passo -> collegamenti
        page.wait_for_function("document.getElementById('focus').textContent.includes('report')")
        page.click('#flow-group [data-group="module"]')
        page.wait_for_function("[...document.querySelectorAll('#flow-grid .lane-name')].some(e => e.textContent === 'sistema.py')")
        page.screenshot(path=str(shots / "6b-flusso-moduli.png"))
        # --- stampa / PDF (M5) ---------------------------------------------
        page.evaluate("window.print = () => { window.__printed = (window.__printed || 0) + 1; }")
        page.click("#btn-print")
        page.wait_for_selector("#print-dlg:not([hidden])")
        assert page.is_checked("#print-flow") and not page.is_checked("#print-code")
        page.check("#print-code")
        page.check("#print-rel")
        page.click("#print-go")
        page.wait_for_function("window.__printed === 1")
        assert page.locator("#print-root .p-ln").count() > 5           # codice con i numeri di riga
        assert page.locator("#print-root .p-flow .fstep").count() > 10
        assert page.locator("#print-root .p-rel .rrow").count() >= 1
        page.emulate_media(media="print")
        page.pdf(path=str(shots / "7-stampa.pdf"), print_background=True, prefer_css_page_size=True)
        page.emulate_media(media="screen")
        page.evaluate("window.dispatchEvent(new Event('afterprint'))")
        assert page.locator("#print-root > *").count() == 0

        page.locator("#flow-grid .fstep", has_text="registra_errore").dblclick()   # -> codice
        wait_path("flusso/main.py")                           # il punto della chiamata
        assert page.is_hidden("#flow")
        assert current_line() == line_of(proj / "flusso" / "main.py", "registra_errore")
        page.click("#rel-pin")
        page.click("#tab-defs")

        # --- tema, lingua, lato dell'albero ---------------------------------
        page.click('.node.file[data-path="app/main.py"]')
        wait_path("app/main.py")
        cursor(line_of(main_py, "    saluta(nome)"), 6)
        page.wait_for_selector(".def .match.import")
        page.click("#menu summary")
        page.select_option("#opt-theme", "dark")
        page.select_option("#opt-lang", "en")
        page.select_option("#opt-side", "left")
        page.click(".brand")
        page.wait_for_function("document.getElementById('st-index').textContent.startsWith('Index:')")
        page.click("#tab-links")
        page.wait_for_selector("#col-out .rrow")
        page.screenshot(path=str(shots / "4-scuro-en-sinistra.png"))
        assert page.text_content("#btn-open") == "Open folder"
        browser.close()

    real_errors = [e for e in errors if "favicon" not in e]
    assert not real_errors, real_errors
    print("OK: interfaccia verificata. Screenshot in", shots)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp())
    out.mkdir(parents=True, exist_ok=True)
    main(out)
