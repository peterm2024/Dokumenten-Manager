import hashlib
import os
import posixpath
import re
import shutil
import sys

# Zentrale Pfad-Logik für den Daten-Ordner (siehe KONZEPT_FILE_INDEX.md, Abschnitt 5.1):
# Alle sammlungs-gebundenen App-Dateien liegen in EINEM Ordner NEBEN dem Hauptordner —
# bewusst außerhalb der Watchdog-Überwachung (FALLSTRICKE #3: Rückkopplungsschleifen).
#
#   <Elternordner>/
#   ├── <Hauptordner>/        # die Dokumente (überwacht)
#   └── <Hauptordner>-Daten/  # App-Intern (nicht überwacht)
#       ├── Papierkorb/
#       ├── tags.json
#       ├── index.sqlite      # ab Phase 1 (Sammlung auf Netzlaufwerk: lokal je Rechner, siehe index_path)
#       ├── aliase.json       # Absender-Aliase der Vollautomatik (ordner_aliase.py)
#       ├── tags_ignoriert.json  # Ignorierliste für KI-Tag-Vorschläge (tag_ignorierliste.py)
#       ├── Vollautomatik-Protokoll.txt  # eine Zeile pro automatisch abgelegtem Dokument
#       ├── wissen.sqlite     # Wiki von Hand (wissen.py)
#       ├── Dienst/           # nur mit Ablagedienst auf dem NAS: eigener Index, dienst.log, settings.json
#       └── dokumenten_manager.log
#
# Suffix bewusst OHNE App-Namen: Der Ordner steht direkt neben dem Hauptordner,
# der Kontext ist offensichtlich — und ein Hauptordner namens "KID" ergäbe sonst
# das alberne "KID-KID-Daten".
#
# Die settings.json bleibt bewusst bei der App: Sie enthält den Pfad zum Hauptordner
# und muss gefunden werden, BEVOR dieser bekannt ist (Henne-Ei).

DATA_DIR_SUFFIX = "-Daten"
TRASH_DIR_NAME = "Papierkorb"
LOG_FILE_NAME = "dokumenten_manager.log"
TAGS_FILE_NAME = "tags.json"
INDEX_FILE_NAME = "index.sqlite"
ALIASE_FILE_NAME = "aliase.json"
ORDNER_TAGS_FILE_NAME = "ordner_tags.json"     # Tags je Ordner (ordner_tags.py)
TAGS_IGNORIERT_FILE_NAME = "tags_ignoriert.json"
DUBLETTEN_GEPRUEFT_FILE_NAME = "dubletten_geprueft.json"
PAPIERKORB_HERKUNFT_FILE_NAME = "papierkorb_herkunft.json"
PROTOKOLL_FILE_NAME = "Vollautomatik-Protokoll.txt"
ZULETZT_BENUTZT_FILE_NAME = "zuletzt_benutzt.json"
WISSEN_FILE_NAME = "wissen.sqlite"
# Spiegel der im Wiki ausgeschlossenen Steckbrief-Merkmale für den Dienst, der das Wiki nie öffnet (Etappe 16 Schritt 5a)
MERKMAL_AUS_FILE_NAME = "steckbrief_ausgeschlossen.json"
POSTEINGANG_SPERRE_FILE_NAME = "posteingang_sperre.json"
WIKI_SPERRE_FILE_NAME = "wiki_sperre.json"
NAS_AUSTAUSCH_FILE_NAME = "nas_austausch.json"
DIENST_DIR_NAME = "Dienst"
BENCHMARK_FILE_NAME = "benchmark.json"
TESSDATA_DIR_NAME = "tessdata"


def _master_valid(master_folder):
    return bool(master_folder) and os.path.isdir(master_folder)


def data_dir(master_folder):
    """Pfad des KID-Daten-Ordners neben dem Hauptordner (ohne ihn anzulegen)."""
    master_folder = os.path.abspath(master_folder)
    parent = os.path.dirname(master_folder)
    return os.path.join(parent, os.path.basename(master_folder) + DATA_DIR_SUFFIX)


def trash_dir(master_folder):
    """Pfad des Papierkorbs innerhalb des KID-Daten-Ordners."""
    return os.path.join(data_dir(master_folder), TRASH_DIR_NAME)


def log_path(master_folder):
    """Pfad der Logdatei; ohne gültigen Hauptordner Fallback ins Arbeitsverzeichnis."""
    if not _master_valid(master_folder):
        return LOG_FILE_NAME
    return os.path.join(data_dir(master_folder), LOG_FILE_NAME)


def tags_path(master_folder):
    """Pfad der tags.json (Tag-Katalog gehört zur Sammlung); Fallback ins Arbeitsverzeichnis."""
    if not _master_valid(master_folder):
        return TAGS_FILE_NAME
    return os.path.join(data_dir(master_folder), TAGS_FILE_NAME)


def index_path(master_folder):
    """
    Pfad der Suchindex-Datenbank (Phase 1 des File-Index-Konzepts). Liegt die Sammlung auf einem Netzlaufwerk, hält
    jeder Rechner seinen eigenen Index lokal (Etappe 10 Schritt 6, KONZEPT_DIENSTMODUS): Sonst schrieben z.B. das
    Panel im Dienstmodus und ein KID mit Oberfläche auf einem anderen PC gleichzeitig in dieselbe SQLite-Datei - über
    ein Netzlaufwerk sperrt SQLite nicht zuverlässig, die Datei kann kaputtgehen. Der Index ist nur ein Zwischenspeicher
    und lässt sich jederzeit aus den PDFs neu aufbauen; den ersten lokalen Index kopiert index_manager aus dem
    gemeinsamen (geteilter_index_path), damit nicht alles neu gelesen werden muss.
    """
    if ist_netzlaufwerk(master_folder):
        return lokaler_index_path(master_folder)
    return geteilter_index_path(master_folder)


def geteilter_index_path(master_folder):
    """Der Index im Daten-Ordner neben der Sammlung - der einzige, solange sie auf einer eigenen Platte liegt."""
    return os.path.join(data_dir(master_folder), INDEX_FILE_NAME)


def lokaler_index_path(master_folder):
    """Index dieses Rechners für eine Sammlung auf dem Netzlaufwerk: %LOCALAPPDATA%\\KID\\Index\\<Name>-<Kennung>.
    Die Kennung hängt am vollständigen Pfad - zwei Sammlungen gleichen Namens kommen sich nicht in die Quere."""
    basis = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    kanonisch = os.path.normcase(os.path.abspath(master_folder)).rstrip("\\/")
    name = re.sub(r"[^\w.-]", "_", os.path.basename(kanonisch) or "Sammlung")[:40]
    kennung = hashlib.sha1(kanonisch.encode("utf-8")).hexdigest()[:12]
    return os.path.join(basis, "KID", "Index", f"{name}-{kennung}", INDEX_FILE_NAME)


def ist_netzlaufwerk(pfad):
    """True für einen UNC-Pfad (\\\\server\\freigabe\\…) oder ein verbundenes Netzlaufwerk (Windows meldet DRIVE_REMOTE)."""
    if not pfad:
        return False
    pfad = os.path.abspath(pfad)
    if pfad.startswith(("\\\\?\\", "\\\\.\\")):        # Langform \\?\C:\… bzw. \\?\UNC\server\…
        rest = pfad[4:]
        if rest.upper().startswith("UNC\\"):
            return True
        pfad = rest
    elif pfad.startswith("\\\\"):
        return True
    laufwerk = os.path.splitdrive(pfad)[0]
    if sys.platform != "win32" or not laufwerk:
        return False
    try:
        import ctypes
        return ctypes.windll.kernel32.GetDriveTypeW(laufwerk + "\\") == 4   # DRIVE_REMOTE
    except Exception:
        return False


def aliase_path(master_folder):
    """Pfad der Absender-Alias-Datei der Vollautomatik (siehe ordner_aliase.py)."""
    return os.path.join(data_dir(master_folder), ALIASE_FILE_NAME)


def ordner_tags_path(master_folder):
    """Pfad der Ordner-Tags: Peters Tags je Ordner für neue Post (siehe ordner_tags.py)."""
    return os.path.join(data_dir(master_folder), ORDNER_TAGS_FILE_NAME)


def tags_ignoriert_path(master_folder):
    """Pfad der Ignorierliste für KI-Tag-Vorschläge (siehe tag_ignorierliste.py)."""
    return os.path.join(data_dir(master_folder), TAGS_IGNORIERT_FILE_NAME)


def dubletten_geprueft_path(master_folder):
    """Pfad des Dubletten-Gedächtnisses (geprüfte Paare, siehe dubletten_geprueft.py)."""
    return os.path.join(data_dir(master_folder), DUBLETTEN_GEPRUEFT_FILE_NAME)


def papierkorb_herkunft_path(master_folder):
    """Pfad des Papierkorb-Gedächtnisses (Herkunftsordner gelöschter Dateien, siehe papierkorb_herkunft.py)."""
    return os.path.join(data_dir(master_folder), PAPIERKORB_HERKUNFT_FILE_NAME)


def zuletzt_benutzt_path(master_folder):
    """Pfad der „Zuletzt benutzt“-Liste der Sammlung (siehe zuletzt_benutzt.py)."""
    return os.path.join(data_dir(master_folder), ZULETZT_BENUTZT_FILE_NAME)


def wissen_path(master_folder):
    """Pfad der Wissensbasis „Wiki von Hand“ (wissen.py, KONZEPT_WIKI_VON_HAND F3) - nicht im alten Wiki-Ordner."""
    return os.path.join(data_dir(master_folder), WISSEN_FILE_NAME)


def merkmal_aus_path(master_folder):
    """Spiegel der ausgeschlossenen Steckbrief-Merkmale (wissen.py) - liest der Dienst statt des Wikis."""
    return os.path.join(data_dir(master_folder), MERKMAL_AUS_FILE_NAME)


def benchmark_path(master_folder):
    """Ergebnisse des Werkzeugs „Benchmark“ (benchmark.py, Etappe 13) - nur Zahlen, Modell- und Kartennamen."""
    return os.path.join(data_dir(master_folder), BENCHMARK_FILE_NAME)


def posteingang_sperre_path(master_folder):
    """Lebenszeichen der Hintergrund-Automatik im Dienstmodus (posteingang_sperre.py, Etappe 10 Schritt 4)."""
    return os.path.join(data_dir(master_folder), POSTEINGANG_SPERRE_FILE_NAME)


def nas_austausch_path(master_folder):
    """Einrichtung des Austauschs mit dem Dienst auf dem NAS - je Sammlung, nicht in settings.json (Etappe 16
    Schritt 7c): Eine andere geöffnete Sammlung (etwa KID-Test) hat die Datei nicht und tauscht nichts aus."""
    return os.path.join(data_dir(master_folder), NAS_AUSTAUSCH_FILE_NAME)


def wiki_sperre_path(master_folder):
    """Wer das Wiki gerade bearbeitet (Rechner, Lebenszeichen; posteingang_sperre.py, Etappe 16 Schritt 5b)."""
    return os.path.join(data_dir(master_folder), WIKI_SPERRE_FILE_NAME)


def dienst_dir(master_folder):
    """Eigener Bereich des Ablagedienstes ohne Bildschirm (Suchindex, Log, settings.json) - im Daten-Ordner, damit auch er
    in einem verschlüsselten NAS-Ordner liegt (dienst_ohne_bildschirm.py)."""
    return os.path.join(data_dir(master_folder), DIENST_DIR_NAME)


def protokoll_path(master_folder):
    """Pfad des angehörigenfreundlichen Vollautomatik-Protokolls (siehe auto_pilot_service.py)."""
    return os.path.join(data_dir(master_folder), PROTOKOLL_FILE_NAME)


def bundled_default_path(filename):
    """
    Pfad einer mitgelieferten Vorlagen-Datei (tags_default.json, folder_default.json):
    neben dem Quellcode - bzw. in der gepackten EXE im PyInstaller-Entpackordner
    (sys._MEIPASS, per --add-data eingebettet, siehe README "Release bauen").
    Im Quellcode-Betrieb liegt der Code seit dem Aufräumen (05.09.2026) in src/,
    die Vorlagen bleiben aber im Projekt-Root - also eine Ebene über diesem Modul.
    """
    basis = getattr(sys, "_MEIPASS", None)
    if basis is None:
        basis = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(basis, filename)


def ensure_default_file(filename, logger=None):
    """
    Sorgt dafür, dass eine Vorlagen-Datei im Arbeitsverzeichnis liegt: fehlt sie dort,
    wird die mitgelieferte Kopie hingelegt (danach frei anpassbar). Praxistest 30.08.2026:
    die EXE brachte keine tags_default.json mit, also bekam der Beta-Tester nur den winzigen
    eingebauten Notfall-Katalog (Dokument -> Angebot, Rechnung) statt der ausgelieferten
    Kategorien - und die Vollautomatik hatte nichts, worin sie neue Tags einsortieren konnte.
    :return: True, wenn die Datei (jetzt) vorhanden ist
    """
    if os.path.exists(filename):
        return True
    quelle = bundled_default_path(filename)
    if not os.path.exists(quelle) or os.path.abspath(quelle) == os.path.abspath(filename):
        return False
    try:
        shutil.copyfile(quelle, filename)
        if logger:
            logger.info(f"Vorlage '{filename}' aus dem Programmpaket übernommen.")
        return True
    except OSError as e:
        if logger:
            logger.error(f"Vorlage '{filename}' konnte nicht kopiert werden: {e}")
        return False


def app_dir():
    """
    Installationsordner der App: neben main.py - bzw. neben der gepackten EXE.
    Achtung: in der EXE zeigt __file__ in den PyInstaller-Entpackordner (Temp),
    nicht dorthin, wo der Nutzer die EXE abgelegt hat (FALLSTRICKE #37).
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # Quellcode-Betrieb: main.py liegt im Projekt-Root, dieses Modul in src/ darunter.
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def tessdata_dir():
    """
    Ordner mit den Tesseract-OCR-Sprachdaten (deu.traineddata), sammlungsUNabhängig.
    Reihenfolge: eigener 'tessdata'-Ordner neben main.py/EXE (Nutzer kann bessere
    Sprachdaten hinlegen), sonst die in der EXE eingebettete Kopie (--add-data
    "tessdata;tessdata", siehe README "Release bauen"). Liefert immer einen Pfad;
    ob er existiert, prüfen die Aufrufer mit os.path.isdir.
    """
    eigener = os.path.join(app_dir(), TESSDATA_DIR_NAME)
    if os.path.isdir(eigener):
        return eigener
    eingebettet = bundled_default_path(TESSDATA_DIR_NAME)
    return eingebettet if os.path.isdir(eingebettet) else eigener


# Ein Dateisystem, zwei Sichten (Etappe 16): Dieselbe Sammlung sieht Windows ohne Unterschied zwischen Groß- und
# Kleinschreibung und mit "\\", ein Dienst auf dem NAS (Linux) mit Unterschied und mit "/". os.path.normcase gleicht das
# nur unter Windows aus - darum vergleicht und sucht die Ablage über die folgenden Helfer, auf jedem System gleich.

MAX_NAMEN_BYTES = 143       # längster Name in einem verschlüsselten Synology-Ordner (eCryptfs), in Byte als UTF-8


def pfad_schluessel(pfad):
    """Vergleichsform eines Pfads (auch relativ zur Sammlung): Schreibweise und Trenner egal; "" bleibt ""."""
    return posixpath.normpath(pfad.replace("\\", "/")).lower() if pfad else ""


def mit_systemtrenner(pfad):
    """Pfad aus einer gemeinsam genutzten Datei (aliase.json) mit dem Trenner dieses Systems."""
    return pfad.replace("\\", "/").replace("/", os.sep)


def vorhandener_name(ordner, name):
    """Wie `name` in diesem Ordner wirklich geschrieben ist („allianz“ -> „Allianz“); None, wenn es ihn nicht gibt. Die
    genaue Schreibweise geht vor. Unter Windows, wo sie egal ist, kommt `name` zurück."""
    if os.path.lexists(os.path.join(ordner, name)):
        return name
    klein = name.lower()
    try:
        return min((n for n in os.listdir(ordner) if n.lower() == klein), default=None)
    except OSError:
        return None


def existiert(pfad):
    """os.path.exists ohne Rücksicht auf die Schreibweise: Unter Linux liegen „Brief.pdf“ und „brief.pdf“ nebeneinander,
    über die Windows-Freigabe ist dann nur eine davon zu öffnen."""
    ordner, name = os.path.split(pfad)
    return vorhandener_name(ordner, name) is not None


def wirklicher_pfad(basis, relativ):
    """`relativ` unter `basis`, vorhandene Ordner in ihrer wirklichen Schreibweise - damit neben „Allianz“ nie „allianz“
    entsteht. Was es nicht gibt, bleibt wie angegeben."""
    pfad = basis
    for teil in mit_systemtrenner(relativ).split(os.sep):
        if teil not in ("", "."):
            pfad = os.path.join(pfad, vorhandener_name(pfad, teil) or teil)
    return pfad


def kuerze_namen(stamm, ende):
    """stamm + ende, der Stamm so gekürzt, dass der Name in MAX_NAMEN_BYTES passt."""
    platz = MAX_NAMEN_BYTES - len(ende.encode("utf-8"))
    if len(stamm.encode("utf-8")) > platz:
        stamm = stamm.encode("utf-8")[:platz].decode("utf-8", "ignore").rstrip(" .")
    return stamm + ende


def temp_neben(pfad, endung=".tmp"):
    """Temp-Datei im selben Ordner („Brief.pdf.tmp“), deren Name nie zu lang wird."""
    ordner, name = os.path.split(pfad)
    stamm, ext = os.path.splitext(name)
    return os.path.join(ordner, kuerze_namen(stamm, ext + endung))


# Ordner, die NAS oder Windows selbst in einer Freigabe bzw. auf einem Laufwerk anlegen (klein geschrieben): Vorschaubilder
# und Suchdaten (@eaDir), Papierkörbe, Schnappschüsse. Sie gehören nie zur Sammlung (Etappe 16 Schritt 1).
SYSTEMORDNER = frozenset((
    "@eadir", "#recycle", "#snapshot", "@tmp",                  # Synology
    "@recycle", "@recently-snapshot",                           # QNAP
    "$recycle.bin", "system volume information", "lost+found",  # Windows, Linux
))


def ist_systemordner(name):
    """True für einen Ordnernamen aus SYSTEMORDNER, egal in welcher Schreibweise."""
    return name.lower() in SYSTEMORDNER


def begehe(ordner):
    """os.walk durch die Sammlung ohne Systemordner - jeder Durchgang durch die Sammlung nimmt diesen (Test prüft das).
    Wie bei os.walk darf der Aufrufer die Unterordner-Liste an Ort und Stelle weiter kürzen."""
    for wurzel, unterordner, dateien in os.walk(ordner):
        unterordner[:] = [u for u in unterordner if not ist_systemordner(u)]
        yield wurzel, unterordner, dateien


def is_trash_path(path, master_folder):
    """
    Prüft pfadbasiert, ob eine Datei/ein Ordner im Papierkorb liegt.
    Akzeptiert absolute Pfade und Pfade relativ zum Hauptordner (wie sie in den
    Treeview-values stehen, z.B. "..\\KID-KID-Daten\\Papierkorb\\x.pdf").
    Ersetzt die früheren '"-Papierkorb" in pfad'-Stringvergleiche.
    """
    if not path or not _master_valid(master_folder):
        return False
    abs_path = os.path.abspath(os.path.join(master_folder, path))
    return pfad_schluessel(abs_path).startswith(pfad_schluessel(trash_dir(master_folder)))


def migrate_legacy_layout(master_folder):
    """
    Zieht Altbestände in den KID-Daten-Ordner um (einmalig, nur falls das Ziel
    noch nicht existiert): alten Papierkorb <Hauptordner>-Papierkorb, Logdatei
    aus dem Elternordner und die tags.json aus dem Arbeitsverzeichnis.
    :return: Liste von Beschreibungen der durchgeführten Aktionen (fürs Log).
    """
    if not _master_valid(master_folder):
        return []

    actions = []
    target_dir = data_dir(master_folder)
    master_folder = os.path.abspath(master_folder)
    parent = os.path.dirname(master_folder)

    # Kurzlebiger Zwischenstand der Entwicklung: Falls der Daten-Ordner schon
    # unter dem alten Suffix "-KID-Daten" angelegt wurde, komplett umbenennen.
    old_data_dir = os.path.join(parent, os.path.basename(master_folder) + "-KID-Daten")
    if os.path.isdir(old_data_dir) and not os.path.exists(target_dir):
        try:
            shutil.move(old_data_dir, target_dir)
            actions.append(f"Daten-Ordner umbenannt: {old_data_dir} -> {target_dir}")
        except OSError as e:
            actions.append(f"Daten-Ordner: Umbenennung fehlgeschlagen ({e})")

    os.makedirs(target_dir, exist_ok=True)

    migrations = [
        # (alter Pfad, neuer Pfad, Beschreibung)
        (os.path.join(parent, os.path.basename(master_folder) + "-Papierkorb"),
         trash_dir(master_folder), "Papierkorb"),
        (os.path.join(parent, LOG_FILE_NAME),
         os.path.join(target_dir, LOG_FILE_NAME), "Logdatei"),
        (os.path.abspath(TAGS_FILE_NAME),
         os.path.join(target_dir, TAGS_FILE_NAME), "Tag-Katalog (tags.json)"),
    ]

    for old_path, new_path, name in migrations:
        try:
            if os.path.exists(old_path) and not os.path.exists(new_path):
                shutil.move(old_path, new_path)
                actions.append(f"{name} migriert: {old_path} -> {new_path}")
        except OSError as e:
            actions.append(f"{name}: Migration fehlgeschlagen ({e}) — alter Ort bleibt bestehen")

    return actions
