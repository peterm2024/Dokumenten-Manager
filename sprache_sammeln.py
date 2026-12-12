"""
Sammler für die Übersetzung (Englische Version, KONZEPT_ENGLISCH.md): liest alle `_("…")`- und `n_("…", "…", n)`-Texte
aus src/ und main.py und gleicht sprachen/en.json ab - fehlende Einträge kommen mit leerer Übersetzung dazu, vorhandene bleiben.

    python sprache_sammeln.py            # en.json ergänzen, Lücken und Unbenutztes melden
    python sprache_sammeln.py --pruefen  # nur melden, nichts schreiben (Code 1 bei Lücken)

Die Funktionen nutzt auch tests/test_sprache.py.
"""
import ast
import json
import os
import re
import sys

WURZEL = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(WURZEL, "src")
KATALOG = os.path.join(WURZEL, "sprachen", "en.json")

# Aufrufe, deren Text der Nutzer sieht - in umgestellten Modulen muss er durch _() laufen (tests/test_sprache.py)
UI_AUFRUFE = {"showinfo", "showwarning", "showerror", "askyesno", "askokcancel", "askyesnocancel", "askstring",
              "Label", "Button", "Checkbutton", "Radiobutton", "LabelFrame", "add_command", "add_cascade",
              "add_checkbutton", "add_radiobutton", "Tooltip", "erledigt", "title", "heading", "frage",
              # E2: Texte, die später gesetzt werden, und Menü-Suchen über den Text (entryconfig("Umbenennen (F2)")
              # findet den Eintrag nur, wenn der Suchtext genauso übersetzt ist wie das Menü)
              "config", "configure", "entryconfig", "entryconfigure", "phase",
              # E3: Eingabe- und Dateidialoge, Meldungen über Hilfsfunktionen (Fehler beim PDF-Schreiben, kurze Hinweise)
              "ask_string", "askdirectory", "askopenfilename", "askopenfilenames", "asksaveasfilename", "_melde",
              "_hinweis_kurz", "werkzeugfenster",
              # E4: Hilfsfunktionen der Werkzeuge (Erklärzeilen und Häkchen der Einstellungen, Reiter, Fortschritt)
              "askretrycancel", "_hinweis", "_schalter", "_reiter", "_auswahl", "ProgressDialog", "mac_meldung",
              "_status_fehler", "_zeige_text",
              # E4b: Eingabefehler des Wikis (wissen.py) erscheinen im Meldungsfenster
              "Eingabefehler", "Menubutton"}
UI_SCHLUESSEL = {"text", "label", "message", "title", "platzhalter"}
NUR_SCHLUESSEL = {"heading", "config", "configure"}
FARBE = re.compile(r"#[0-9a-fA-F]{3,8}")
# E4: Werkzeug-Namen stehen im Menü (BaseTool.name / menu_label)
UI_EIGENSCHAFTEN = {"name", "menu_label"}


def _quelldateien():
    yield os.path.join(WURZEL, "main.py")                      # Startmeldungen (E3)
    for wurzel, _unter, dateien in os.walk(SRC):
        for name in dateien:
            if name.endswith(".py") and name != "sprache.py":     # sprache.py reicht nur durch
                yield os.path.join(wurzel, name)


def texte_in(pfad):
    """[(Text, Zeile)] aller _()/n_()-Aufrufe einer Datei; nicht-literale Argumente als (None, Zeile)."""
    with open(pfad, encoding="utf-8") as f:
        baum = ast.parse(f.read(), pfad)
    funde = []
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.Call) and isinstance(knoten.func, ast.Name) and knoten.func.id in ("_", "n_"):
            argumente = knoten.args[:2] if knoten.func.id == "n_" else knoten.args[:1]
            for arg in argumente:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    funde.append((arg.value, knoten.lineno))
                else:
                    funde.append((None, knoten.lineno))
    return funde


def alle_texte():
    """{Text: [„datei:zeile“, ...]} über ganz src/; nicht-literale Aufrufe unter dem Schlüssel None."""
    texte = {}
    for pfad in _quelldateien():
        for text, zeile in texte_in(pfad):
            texte.setdefault(text, []).append(f"{os.path.relpath(pfad, WURZEL)}:{zeile}")
    return texte


def ohne_uebersetzung(pfad):
    """[(Zeile, Text)] sichtbarer Texte in UI-Aufrufen, die NICHT durch _() laufen (Literal oder f-String)."""
    with open(pfad, encoding="utf-8") as f:
        baum = ast.parse(f.read(), pfad)
    funde = []
    for knoten in ast.walk(baum):
        if not isinstance(knoten, ast.Call):
            continue
        name = knoten.func.attr if isinstance(knoten.func, ast.Attribute) else getattr(knoten.func, "id", "")
        if name not in UI_AUFRUFE:
            continue
        # heading("count", text=…), config(…): vorne stehen Spalten-IDs, gezeigt wird nur der Text nach text=/label=
        vorne = [] if name in NUR_SCHLUESSEL else list(knoten.args)
        werte = vorne + [kw.value for kw in knoten.keywords if kw.arg in UI_SCHLUESSEL]
        for wert in werte:
            funde += [(knoten.lineno, text) for text in _roh(wert)]
    return funde + rohe_werkzeug_namen(baum)


def rohe_werkzeug_namen(baum):
    """E4: `def name(self): return "PDF-Inspektor"` - Werkzeug-Name und Menütext stehen im Tools-Menü und in jeder
    Meldung des Werkzeugs; [(Zeile, Text)] der Rückgaben, die nicht durch _() laufen."""
    if isinstance(baum, str):
        with open(baum, encoding="utf-8") as f:
            baum = ast.parse(f.read(), baum)
    funde = []
    for knoten in ast.walk(baum):
        if isinstance(knoten, ast.FunctionDef) and knoten.name in UI_EIGENSCHAFTEN:
            for r in ast.walk(knoten):
                if isinstance(r, ast.Return) and r.value is not None:
                    funde += [(r.lineno, text) for text in _roh(r.value)]
    return funde


def _roh(wert):
    """Sichtbare Texte in einem Ausdruck, die nicht durch _() laufen: Literal, f-String mit Wörtern, auch in
    „"Werte: " + …“ und „a if x else b“ (E4) - ohne Wörter (" (", f"\n{e}") zählt nichts."""
    if isinstance(wert, ast.Constant):
        if not isinstance(wert.value, str) or FARBE.fullmatch(wert.value):      # „#c0392b“ ist kein Text
            return []
        return [wert.value] if any(c.isalpha() for c in wert.value) else []
    if isinstance(wert, ast.JoinedStr):
        teile = [t.value for t in wert.values if isinstance(t, ast.Constant) and isinstance(t.value, str)]
        return ["<f-String>"] if any(c.isalpha() for t in teile for c in t) else []
    if isinstance(wert, ast.BinOp) and isinstance(wert.op, (ast.Add, ast.Mod)):
        return _roh(wert.left) + _roh(wert.right)
    if isinstance(wert, ast.IfExp):
        return _roh(wert.body) + _roh(wert.orelse)
    if isinstance(wert, (ast.Tuple, ast.List)):
        return [t for e in wert.elts for t in _roh(e)]
    if isinstance(wert, ast.Call) and isinstance(wert.func, ast.Attribute) and wert.func.attr == "format":
        return _roh(wert.func.value)                   # "… {n} …".format(n=n) ohne _()
    return []


def lade_katalog(pfad=KATALOG):
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def main(argv):
    pruefen = "--pruefen" in argv
    texte = alle_texte()
    nicht_literal = texte.pop(None, [])
    katalog = lade_katalog()
    fehlend = sorted(t for t in texte if t not in katalog)
    leer = sorted(t for t in texte if t in katalog and not katalog[t])
    unbenutzt = sorted(t for t in katalog if t not in texte)
    print(f"{len(texte)} Texte im Code, {len(katalog)} im Katalog: {len(fehlend)} neu, {len(leer)} ohne Übersetzung, "
          f"{len(unbenutzt)} unbenutzt")
    for stelle in nicht_literal:
        print(f"  kein fester Text in _(): {stelle}")
    if not pruefen and fehlend:
        katalog.update({t: "" for t in fehlend})
        os.makedirs(os.path.dirname(KATALOG), exist_ok=True)
        with open(KATALOG, "w", encoding="utf-8", newline="\n") as f:
            json.dump(dict(sorted(katalog.items(), key=lambda kv: kv[0].lower())), f, ensure_ascii=False, indent=1)
            f.write("\n")
        print(f"  {len(fehlend)} neue Einträge in {os.path.relpath(KATALOG, WURZEL)} - Übersetzung eintragen")
    return 1 if (fehlend or leer or nicht_literal) and pruefen else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
