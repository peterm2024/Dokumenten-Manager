"""
Paket für den Ablagedienst ohne Bildschirm auf dem NAS bauen (Etappe 16 Schritt 6, KONZEPT_NAS_DIENST).

    python nas_paket.py [--einstellungen DATEI] [--ziel ORDNER] [--tests [--arbeitsstand]]

Legt einen Ordner an, der als Projekt in den Container Manager des NAS kommt (dorthin kopieren, Projekt „aus
vorhandener compose.yaml“ anlegen, bauen und starten):

    Dockerfile               aus nas/ (wie alle Textdateien hier mit Linux-Zeilenenden)
    compose.yaml             aus nas/compose.yaml mit den eigenen Werten eingesetzt
    requirements-dienst.txt  PyMuPDF, Pillow, watchdog aus requirements.txt (dieselben Versionen, ohne den Mail-Import)
    kid/                     src/, icon/, Vorlagen und LICENSE im COMMITTETEN Stand (git archive HEAD) + tessdata/
    paket.txt                Commit und Zeitpunkt - was gerade auf dem NAS läuft

Mit `--tests` (Schritt 6c) entsteht stattdessen ein einmal laufendes Projekt „kid-tests“: `nas/Dockerfile.tests` und
`nas/compose.tests.yaml`, in `kid/` der öffentliche Stand wie im Quellcode-Spiegel (`veroeffentlichen.spiegel_stand` -
ohne FAHRPLAN, ToDo, Konzepte und Arbeitsnotizen; die Suite läuft dort für sich) samt `tessdata/`. Das Ergebnis schreibt
der Container nach `ergebnis/tests.txt` im Projektordner. `--arbeitsstand` nimmt dafür den noch nicht committeten
Stand (`git stash create`, ändert nichts am Repo) - so lassen sich Korrekturen vor dem Commit unter Linux prüfen.

Die eigenen Werte (Adresse des KI-Servers, MAC zum Wecken, Benutzernummer, Ordner) stehen in einer Datei außerhalb des
Repos, Muster `nas/einstellungen.beispiel.env`; im Repo stehen nur Musterwerte. Ein vorhandener Zielordner wird nur
ersetzt, wenn er ein früheres Paket ist (`paket.txt`) - nie ein fremder Ordner.
"""
import argparse
import datetime
import io
import os
import re
import shutil
import string
import subprocess
import sys
import tarfile

WURZEL = os.path.dirname(os.path.abspath(__file__))
STANDARD_EINSTELLUNGEN = os.path.join(os.path.expanduser("~"), "KID-Messungen", "nas_dienst", "einstellungen.env")
STANDARD_ZIEL = os.path.join(os.path.expanduser("~"), "KID-Messungen", "nas_dienst", "paket")
STANDARD_ZIEL_TESTS = os.path.join(os.path.expanduser("~"), "KID-Messungen", "nas_dienst", "tests_paket")
AUS_GIT = ("src", "icon", "folder_default.json", "tags_default.json", "LICENSE")
DIENST_PAKETE = ("pymupdf", "pillow", "watchdog")       # was der Dienst aus requirements.txt braucht
KENNUNG = "KID-NAS-Paket"                               # erste Zeile von paket.txt

_MAC = re.compile(r"^[0-9A-Fa-f]{2}([:-][0-9A-Fa-f]{2}){5}$")
PRUEFUNG = {
    "KID_UID": (re.compile(r"^\d+$").match, "eine Zahl"),
    "KID_GID": (re.compile(r"^\d+$").match, "eine Zahl"),
    "KID_ORDNER": (lambda w: w.startswith("/") and ":" not in w, "ein Pfad auf dem NAS, beginnend mit /"),
    "KID_AUSTAUSCH_NAME": (lambda w: bool(w) and "/" not in w and w not in (".", ".."), "ein Ordnername ohne /"),
    "KID_KI": (lambda w: w.startswith(("http://", "https://")), "eine Adresse mit http://"),
    "KID_WECKEN": (lambda w: not w or _MAC.match(w), "leer oder eine MAC wie 02:00:00:00:00:01"),
}


class Fehler(Exception):
    pass


def lies_einstellungen(text):
    """KEY=WERT je Zeile, # für Kommentare. Fehlende, unbekannte oder unpassende Werte sind ein Fehler.
    :return: {KEY: WERT}"""
    werte = {}
    for nr, zeile in enumerate(text.splitlines(), 1):
        zeile = zeile.strip()
        if not zeile or zeile.startswith("#"):
            continue
        if "=" not in zeile:
            raise Fehler(f"Zeile {nr}: KEY=WERT erwartet")
        name, wert = (t.strip() for t in zeile.split("=", 1))
        if name not in PRUEFUNG:
            raise Fehler(f"Zeile {nr}: unbekannte Einstellung {name}")
        if any(z in wert for z in '"$\'\\'):
            raise Fehler(f"{name}: ohne Anführungszeichen, $ und \\")
        passt, erwartet = PRUEFUNG[name]
        if not passt(wert):
            raise Fehler(f"{name}: erwartet {erwartet}")
        werte[name] = wert
    fehlt = [n for n in PRUEFUNG if n not in werte]
    if fehlt:
        raise Fehler("Es fehlen: " + ", ".join(fehlt))
    return werte


def compose_aus_vorlage(vorlage, werte):
    """Die ${...}-Werte der Vorlage einsetzen; ein Platzhalter ohne Wert ist ein Fehler."""
    try:
        return string.Template(vorlage).substitute(werte)
    except KeyError as e:
        raise Fehler(f"Die Vorlage braucht {e.args[0]}") from None


def dienst_anforderungen(text):
    """Die Zeilen von requirements.txt, die der Dienst braucht - jede genau einmal, mit fester Version."""
    zeilen = {}
    for zeile in text.splitlines():
        name = re.split(r"[=<>!~\[; ]", zeile.strip(), maxsplit=1)[0].lower()
        if name in DIENST_PAKETE:
            if "==" not in zeile:
                raise Fehler(f"{name} ohne feste Version in requirements.txt")
            zeilen[name] = zeile.strip()
    fehlt = [n for n in DIENST_PAKETE if n not in zeilen]
    if fehlt:
        raise Fehler("Nicht in requirements.txt: " + ", ".join(fehlt))
    return "".join(zeilen[n] + "\n" for n in DIENST_PAKETE)


def _git(*args):
    return subprocess.run(["git", *args], cwd=WURZEL, capture_output=True, check=True).stdout


def _ziel_frei_machen(ziel):
    if not os.path.exists(ziel):
        return
    if os.listdir(ziel):
        try:
            with open(os.path.join(ziel, "paket.txt"), encoding="utf-8") as f:
                frueher = f.readline().strip() == KENNUNG
        except OSError:
            frueher = False
        if not frueher:
            raise Fehler(f"{ziel} ist nicht leer und kein früheres Paket - bitte einen anderen Zielordner angeben")
    shutil.rmtree(ziel)


def _oeffentlicher_stand(stand="HEAD"):
    """{Pfad: Inhalt} wie im Quellcode-Spiegel (ohne Privates)."""
    import veroeffentlichen
    return veroeffentlichen.spiegel_stand(stand)


def arbeitsstand():
    """Commit-Kennung des Arbeitsstands (`git stash create`, schreibt nichts); ohne Änderungen HEAD."""
    return _git("stash", "create").decode().strip() or "HEAD"


def baue(ziel, einstellungen_text, jetzt=None, tests=False, stand="HEAD"):
    """Das Paket nach `ziel` schreiben - den Dienst, mit `tests` den einmaligen Testlauf (`stand`: welcher Commit für
    die Tests, Standard HEAD). :return: Commit (kurz)"""
    werte = lies_einstellungen(einstellungen_text)
    endung = ".tests" if tests else ""
    with open(os.path.join(WURZEL, "nas", f"compose{endung}.yaml"), encoding="utf-8") as f:
        compose = compose_aus_vorlage(f.read(), werte)
    with open(os.path.join(WURZEL, "nas", f"Dockerfile{endung}"), encoding="utf-8") as f:   # Git checkt mit CRLF aus
        dockerfile = f.read()
    with open(os.path.join(WURZEL, "requirements.txt"), encoding="utf-8") as f:
        anforderungen = dienst_anforderungen(f.read())
    tessdata = os.path.join(WURZEL, "tessdata")
    if not os.path.isfile(os.path.join(tessdata, "deu.traineddata")):
        raise Fehler("tessdata/deu.traineddata fehlt - ohne sie keine Texterkennung im Dienst")
    commit = _git("rev-parse", "--short", "HEAD").decode().strip()
    if stand != "HEAD":
        commit += " + Arbeitsstand (nicht committet)"
    oeffentlich = _oeffentlicher_stand(stand) if tests else None
    archiv = None if tests else _git("archive", "--format=tar", "HEAD", *AUS_GIT)

    _ziel_frei_machen(ziel)
    kid = os.path.join(ziel, "kid")
    os.makedirs(kid)
    if tests:
        for pfad, inhalt in oeffentlich.items():
            datei = os.path.join(kid, *pfad.split("/"))
            os.makedirs(os.path.dirname(datei), exist_ok=True)
            with open(datei, "wb") as f:
                f.write(inhalt)
        os.makedirs(os.path.join(ziel, "ergebnis"))
    else:
        with tarfile.open(fileobj=io.BytesIO(archiv)) as tar:
            tar.extractall(kid, filter="data")
    shutil.copytree(tessdata, os.path.join(kid, "tessdata"))
    for name, inhalt in (("Dockerfile", dockerfile), ("compose.yaml", compose), ("requirements-dienst.txt", anforderungen),
                         ("paket.txt", f"{KENNUNG}\nCommit {commit}\nGebaut "
                                       f"{(jetzt or datetime.datetime.now()):%Y-%m-%d %H:%M}\n")):
        with open(os.path.join(ziel, name), "w", encoding="utf-8", newline="\n") as f:   # Linux liest es
            f.write(inhalt)
    return commit


def main(argv=None):
    p = argparse.ArgumentParser(description="Paket für den KID-Ablagedienst auf dem NAS bauen")
    p.add_argument("--einstellungen", default=STANDARD_EINSTELLUNGEN, help="eigene Werte (Muster: nas/einstellungen.beispiel.env)")
    p.add_argument("--ziel", help="Ordner für das Paket (Standard unter KID-Messungen/nas_dienst)")
    p.add_argument("--tests", action="store_true", help="einmaliger Testlauf der Suite statt des Dienstes (Schritt 6c)")
    p.add_argument("--arbeitsstand", action="store_true", help="mit --tests: nicht committete Änderungen mit testen")
    a = p.parse_args(argv)
    ziel = a.ziel or (STANDARD_ZIEL_TESTS if a.tests else STANDARD_ZIEL)
    try:
        with open(a.einstellungen, encoding="utf-8") as f:
            text = f.read()
    except OSError:
        print(f"Einstellungen nicht gefunden: {a.einstellungen} (Muster: nas/einstellungen.beispiel.env)")
        return 1
    offen = _git("status", "--porcelain", "--", *(() if a.tests else AUS_GIT)).decode().strip()
    try:
        commit = baue(ziel, text, tests=a.tests, stand=arbeitsstand() if a.tests and a.arbeitsstand else "HEAD")
    except Fehler as e:
        print(f"Abgebrochen: {e}")
        return 1
    print(f"Paket mit Commit {commit} in {ziel}")
    if offen and not a.arbeitsstand:
        print("Achtung: Es gibt nicht committete Änderungen - das Paket enthält den Stand des letzten Commits.")
    print("Weiter: den Ordner aufs NAS kopieren, im Container Manager ein Projekt mit dieser compose.yaml anlegen, "
          "bauen und starten.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
