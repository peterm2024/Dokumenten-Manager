"""
Rückspielprobe (Etappe 17 Schritt 4, 05.12.2026): Taugt eine zurückgespielte Sicherung der Sammlung etwas?

Eine Sicherung zählt erst, wenn sie einmal zurückgespielt wurde (Umzugsbedingung: Versionen, eine Kopie außer Haus,
einmal zurückgespielt). Dieses Skript vergleicht die zurückgespielte Kopie mit der echten Sammlung - Sammlungsordner
und Daten-Ordner daneben (`<Sammlung>-Daten`: Tag-Katalog, Wiki, Ordner-Tags, Aliase, Papierkorb …):

  gleich       Inhalt Byte für Byte gleich (SHA-256)
  neuer        im Original seit der Sicherung geändert - erwartet, die Kopie muss sich aber öffnen lassen
  neu          im Original seit der Sicherung dazugekommen - erwartet
  FEHLT        älter als die Sicherung, fehlt aber in der Kopie
  ABWEICHUNG   älter als die Sicherung, Inhalt aber anders (beschädigt oder falsch zurückgespielt)
  nur Kopie    in der Kopie, im Original nicht mehr (seit der Sicherung gelöscht oder verschoben) - nur gezählt

Dazu: jede abweichende PDF der Kopie lässt sich öffnen, jede JSON-Datei lesen, jede SQLite-Datenbank besteht
`PRAGMA integrity_check` (das Wiki `wissen.sqlite` lässt sich nicht neu aufbauen). Der Suchindex, das Log und die
Sperrdateien sind egal - KID baut sie neu auf.

Als „Stand der Sicherung“ gilt die jüngste Änderungszeit in der Kopie (Rückspielprogramme übernehmen die
Änderungszeit der Originale). Ausgegeben werden nur Zahlen und KIDs eigene Dateinamen im Daten-Ordner; die Namen
der Dokumente stehen nur in der Berichtsdatei, wenn `--bericht` angegeben ist (privat, enthält echte Namen).

    python sicherung_pruefen.py <Sammlung> <zurückgespielte Kopie der Sammlung>
    python sicherung_pruefen.py <Sammlung> <Kopie> --daten-kopie=<Kopie des Daten-Ordners>   # sonst <Kopie>-Daten
    python sicherung_pruefen.py <Sammlung> <Kopie> --bericht=<Datei>     # Einzelfälle mit Dateinamen

Code 0: Kopie brauchbar. Code 1: etwas fehlt, weicht ab oder ist defekt.
"""
import contextlib
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile

HIER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HIER, "src"))

import app_paths  # noqa: E402

# FAT/exFAT speichern Änderungszeiten auf 2 s genau - eine Kopie auf einer USB-Platte darf so viel jünger/älter sein
TOLERANZ_S = 2
# Im Daten-Ordner: neu aufbaubar oder flüchtig - fehlen oder abweichen ist kein Mangel
EGAL = {app_paths.INDEX_FILE_NAME.lower(), app_paths.LOG_FILE_NAME.lower(),
        app_paths.POSTEINGANG_SPERRE_FILE_NAME.lower(), app_paths.WIKI_SPERRE_FILE_NAME.lower()}
KATEGORIEN = ("gleich", "neuer", "neu", "FEHLT", "ABWEICHUNG", "nur Kopie", "egal")


def bestand(wurzel, sammlung=True):
    """{relativer Pfad mit "/": (Größe, Änderungszeit)} aller Dateien unter `wurzel`. In der Sammlung ohne
    Systemordner (app_paths.begehe), im Daten-Ordner alles. Fehlt der Ordner: leer."""
    erg = {}
    if not os.path.isdir(wurzel):
        return erg
    gehe = app_paths.begehe if sammlung else os.walk
    for ordner, _, dateien in gehe(wurzel):
        for name in dateien:
            pfad = os.path.join(ordner, name)
            try:
                st = os.stat(pfad)
            except OSError:
                continue
            erg[os.path.relpath(pfad, wurzel).replace(os.sep, "/")] = (st.st_size, st.st_mtime)
    return erg


def pruefsumme(pfad, block=1 << 20):
    h = hashlib.sha256()
    with open(pfad, "rb") as f:
        for stueck in iter(lambda: f.read(block), b""):
            h.update(stueck)
    return h.hexdigest()


def stand_der_sicherung(kopie):
    """Jüngste Änderungszeit in der Kopie (None bei leerer Kopie)."""
    return max((m for _, m in kopie.values()), default=None)


def vergleiche(original, kopie, gleicher_inhalt, stand, egal=lambda rel: False):
    """Ordnet jede Datei einer Kategorie zu. `gleicher_inhalt(rel)` vergleicht den Inhalt (nur bei gleicher Größe
    gefragt), `egal(rel)` markiert neu aufbaubare Dateien. :return: {Kategorie: [rel, …]}"""
    erg = {k: [] for k in KATEGORIEN}
    for rel, (groesse, mtime) in sorted(original.items()):
        juenger = stand is None or mtime > stand + TOLERANZ_S
        if rel not in kopie:
            erg["egal" if egal(rel) else "neu" if juenger else "FEHLT"].append(rel)
            continue
        k_groesse, k_mtime = kopie[rel]
        if groesse == k_groesse and gleicher_inhalt(rel):
            erg["gleich"].append(rel)
        elif egal(rel):
            erg["egal"].append(rel)
        elif mtime > k_mtime + TOLERANZ_S:
            erg["neuer"].append(rel)                 # nach der Sicherung geändert
        else:
            erg["ABWEICHUNG"].append(rel)
    erg["nur Kopie"] = sorted(rel for rel in kopie if rel not in original)
    return erg


def pruefe_json(pfad):
    """None, wenn lesbar, sonst die Fehlerart."""
    try:
        with open(pfad, encoding="utf-8") as f:
            json.load(f)
        return None
    except (OSError, ValueError) as e:
        return type(e).__name__


def pruefe_sqlite(pfad):
    """(Fehler oder None, {Tabelle: Zeilen}). Geprüft wird eine Kopie in einem Temp-Ordner: Die Sicherung bleibt
    unberührt (keine -journal/-wal daneben), und Netzwerkpfade samt Snapshot-Ordner („#snapshot“) brauchen keine
    `file:`-URI - dort machten die zwei Schrägstriche am Anfang eine ungültige Adresse daraus, und „#“ schnitt sie ab
    (06.12.2026, erste Probe direkt auf dem NAS)."""
    with tempfile.TemporaryDirectory() as tmp:
        ziel = os.path.join(tmp, "probe.sqlite")
        try:
            shutil.copyfile(pfad, ziel)
            if os.path.exists(pfad + "-wal"):             # noch nicht eingearbeitete Änderungen gehören dazu
                shutil.copyfile(pfad + "-wal", ziel + "-wal")
        except OSError as e:
            return type(e).__name__, {}
        try:
            # closing: `with sqlite3.connect()` schließt die Verbindung nicht - der Temp-Ordner bliebe gesperrt
            with contextlib.closing(sqlite3.connect(ziel)) as db:
                ergebnis = db.execute("PRAGMA integrity_check").fetchone()[0]
                tabellen = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
                zeilen = {t: db.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tabellen}
            return (None if ergebnis == "ok" else "integrity_check: " + str(ergebnis)[:80]), zeilen
        except sqlite3.Error as e:
            return type(e).__name__, {}


def _ist_egal(rel):
    return rel.rsplit("/", 1)[-1].lower() in EGAL


def pruefe_teil(wurzel_original, wurzel_kopie, sammlung, ist_lesbar):
    """Vergleicht einen Teil (Sammlung oder Daten-Ordner). :return: (Kategorien, [(Datei, Mangel)], Stand)"""
    original = bestand(wurzel_original, sammlung)
    kopie = bestand(wurzel_kopie, sammlung)
    stand = stand_der_sicherung(kopie)

    def gleich(rel):
        return pruefsumme(os.path.join(wurzel_original, rel)) == pruefsumme(os.path.join(wurzel_kopie, rel))

    erg = vergleiche(original, kopie, gleich, stand, egal=(lambda rel: False) if sammlung else _ist_egal)
    maengel = []
    # Was die Kopie anders hat als das Original, muss sich wenigstens öffnen lassen
    for rel in erg["neuer"] + erg["ABWEICHUNG"] + erg["nur Kopie"]:
        pfad = os.path.join(wurzel_kopie, rel)
        endung = rel.lower().rsplit(".", 1)[-1]
        if endung == "pdf" and not ist_lesbar(pfad):
            maengel.append((rel, "PDF lässt sich nicht öffnen"))
        elif endung == "json":
            fehler = pruefe_json(pfad)
            if fehler:
                maengel.append((rel, "JSON unlesbar: " + fehler))
    return erg, maengel, stand


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    optionen = dict(a[2:].split("=", 1) for a in argv if a.startswith("--") and "=" in a)
    if len(args) != 2:
        print(__doc__)
        return 2
    sammlung, kopie = (os.path.abspath(a) for a in args)
    daten_original = app_paths.data_dir(sammlung)
    daten_kopie = os.path.abspath(optionen.get("daten-kopie") or kopie + app_paths.DATA_DIR_SUFFIX)
    for pfad, was in ((sammlung, "Sammlung"), (kopie, "Kopie")):
        if not os.path.isdir(pfad):
            print(f"ABBRUCH: {was} nicht gefunden.")
            return 2
    if os.path.normcase(sammlung) == os.path.normcase(kopie):
        print("ABBRUCH: Sammlung und Kopie sind derselbe Ordner.")
        return 2

    from pdf_handler import PDFHandler
    schlecht = False
    bericht = []
    for name, orig, kop, ist_sammlung in (("Sammlung", sammlung, kopie, True),
                                          ("Daten-Ordner", daten_original, daten_kopie, False)):
        erg, maengel, stand = pruefe_teil(orig, kop, ist_sammlung, PDFHandler.ist_lesbar)
        pdfs = sum(1 for k in ("gleich", "neuer", "FEHLT", "ABWEICHUNG") for r in erg[k] if r.lower().endswith(".pdf"))
        print(f"{name}: " + ", ".join(f"{k} {len(erg[k])}" for k in KATEGORIEN if erg[k] or k in ("gleich", "FEHLT",
                                                                                                    "ABWEICHUNG")))
        if ist_sammlung:
            print(f"  PDFs im Original (ohne neue): {pdfs}")
        if stand is None:
            print("  Kopie leer oder nicht da")
            schlecht = True
        if maengel:
            print(f"  defekt in der Kopie: {len(maengel)}")
        if not ist_sammlung:
            # KIDs eigene Dateien: Namen sind unbedenklich (feste Namen aus app_paths)
            jsons = [r for r in os.listdir(kop) if r.lower().endswith(".json")] if os.path.isdir(kop) else []
            print(f"  JSON-Dateien geprüft: {len(jsons)}")
            for rel in sorted(r for r in os.listdir(kop) if r.lower().endswith((".sqlite", ".json"))) \
                    if os.path.isdir(kop) else []:
                pfad = os.path.join(kop, rel)
                if rel.lower().endswith(".sqlite"):
                    if rel.lower() in EGAL:
                        continue
                    fehler, zeilen = pruefe_sqlite(pfad)
                    vorbild = pruefe_sqlite(os.path.join(orig, rel))[1] if os.path.exists(os.path.join(orig, rel)) else {}
                    print(f"  {rel}: {'OK' if not fehler else fehler}, Zeilen Kopie {sum(zeilen.values())}"
                          f" / Original {sum(vorbild.values())}")
                    if fehler:
                        maengel.append((rel, fehler))
                elif pruefe_json(pfad):
                    print(f"  {rel}: unlesbar")
                    maengel.append((rel, "JSON unlesbar"))
        if erg["FEHLT"] or erg["ABWEICHUNG"] or maengel:
            schlecht = True
        for k in ("FEHLT", "ABWEICHUNG", "neuer", "neu", "nur Kopie"):
            bericht += [f"{name}\t{k}\t{r}" for r in erg[k]]
        bericht += [f"{name}\tdefekt\t{r}\t{grund}" for r, grund in maengel]

    if optionen.get("bericht"):
        with open(optionen["bericht"], "w", encoding="utf-8") as f:
            f.write("\n".join(bericht) + "\n")
        print(f"Einzelfälle: {len(bericht)} Zeilen in der Berichtsdatei")
    print("ERGEBNIS: " + ("NICHT BRAUCHBAR - siehe FEHLT/ABWEICHUNG/defekt" if schlecht else "Kopie brauchbar"))
    return 1 if schlecht else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
