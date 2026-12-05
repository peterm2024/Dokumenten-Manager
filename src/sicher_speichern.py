"""
Sicher schreiben: Ein Abbruch darf nie eine halbe Datei am Platz des Originals hinterlassen (ARCHITEKTUR_REVIEW.md, R1, R2).

Alle Schreibwege für JSON-Dateien und das Ersetzen von PDFs laufen hierüber. Das Muster: Die neue Fassung geht in eine
Temp-Datei daneben, wird auf die Platte gezwungen und ersetzt das Ziel dann mit `os.replace` in einem Schritt.
`shutil.move` kann das nicht: Unter Windows scheitert dort das Umbenennen auf ein vorhandenes Ziel, und es kopiert
stattdessen über das Original (FALLSTRICKE #115). Hält ein anderes Programm das Ziel offen, gibt es einen Notweg: an Ort und
Stelle überschreiben, die Temp-Datei bleibt bis zum Schluss, bei einem Fehler kommt das Original zurück (FALLSTRICKE #118).

Unlesbares wird nie überschrieben: `lade_json` legt eine beschädigte Datei als `<Name>.kaputt` beiseite und meldet das über
`beiseite_gelegt`, das `gui` beim Start anzeigt. Nur Standardbibliothek, ohne tkinter.
"""
import gc
import json
import logging
import os
import shutil
import sys
import threading
import time

VERSUCHE = 3
WARTEZEIT_S = 0.3

_log = logging.getLogger("DocManager")
_sperre = threading.Lock()
beiseite_gelegt = []     # Pfade der .kaputt-Dateien, die noch niemand angezeigt hat


def ersetze_datei(temp, ziel, versuche=VERSUCHE, wartezeit=WARTEZEIT_S):
    """Temp-Datei ersetzt das Ziel in einem Schritt, das Ziel bleibt bei einem Fehler unberührt. Kurze Sperren durch Explorer-
    Vorschau, Virenscanner oder Indexdienst überbrückt die Wiederholung (FALLSTRICKE #27, #60). Hält ein Programm das Ziel
    offen und erlaubt nur das Löschen nicht, wird es nach den Versuchen an Ort und Stelle überschrieben (`_ueberschreibe`,
    FALLSTRICKE #118). Erlaubt es auch das Schreiben nicht, kommt der OSError beim Aufrufer an, das Ziel bleibt unberührt."""
    with open(temp, "rb+") as f:
        os.fsync(f.fileno())
    for versuch in range(1, versuche + 1):
        try:
            os.replace(temp, ziel)
            return
        except PermissionError as gesperrt:
            if versuch >= versuche:
                if not os.path.exists(ziel):
                    raise
                try:
                    _ueberschreibe(temp, ziel)
                except PermissionError:
                    raise gesperrt from None     # auch Schreiben verboten: die ursprüngliche Meldung (WinError 32) ist klarer
                return
            time.sleep(wartezeit)
        except OSError:
            if versuch >= versuche:
                raise
            time.sleep(wartezeit)


def _ueberschreibe(temp, ziel):
    """Notweg, wenn ein anderes Programm das Ziel offen hält (WinError 32): den Inhalt an Ort und Stelle ersetzen, so wie
    `shutil.move` es bis v0.9.25 immer tat. Das geschieht nicht in einem Schritt. Darum bleibt die Temp-Datei bis zum Schluss
    liegen, und scheitert das Schreiben, kommt das Original zurück (FALLSTRICKE #118). Die Meldung nennt, wer Ziel und
    Temp-Datei hält - abgefragt, solange die Sperre besteht (FALLSTRICKE #158)."""
    wer = _wer_haelt(ziel, temp)
    with open(temp, "rb") as f:
        neu = f.read()
    with open(ziel, "r+b") as z:      # scheitert sofort und ohne Schaden, wenn der Halter auch kein Schreiben erlaubt
        alt = z.read()
        try:
            z.seek(0)
            z.write(neu)
            z.truncate()
            z.flush()
            os.fsync(z.fileno())
        except Exception:
            z.seek(0)
            z.write(alt)
            z.truncate()
            z.flush()
            raise
    meldung = f"{os.path.basename(ziel)} war von {wer} geöffnet und wurde an Ort und Stelle überschrieben"
    if not _entferne_temp(temp):
        meldung += f"; die Temp-Datei {os.path.basename(temp)} ließ sich nicht löschen"
    _log.warning(meldung)


def _entferne_temp(temp, versuche=VERSUCHE, wartezeit=WARTEZEIT_S):
    """Temp-Datei nach dem Notweg löschen. Einmal gescheitert, blieb sie bis v0.9.38 still liegen - in Lauf1b bei jedem
    Speichern (FALLSTRICKE #158). Darum mehrere Versuche; vor dem zweiten gibt `gc.collect` Dateien frei, die in KID nur
    noch ein vergessenes Objekt offen hält. :return: True, wenn die Datei weg ist"""
    for versuch in range(1, versuche + 1):
        try:
            os.remove(temp)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if versuch >= versuche:
                return False
            if versuch == 1:
                gc.collect()
            time.sleep(wartezeit)
    return False


def _wer_haelt(ziel, temp):
    """Text für die Notweg-Meldung: welche Programme Ziel und Temp-Datei offen halten (FALLSTRICKE #158). Ist es KID
    selbst, kommt dazu, woran die anderen Threads gerade arbeiten - nur Modul, Zeile und Funktion, nie Daten."""
    ziel_h, temp_h = _halter(ziel), _halter(temp)
    text = ziel_h or "einem anderen Programm"
    if temp_h:
        text += f" (Temp-Datei: {temp_h})"
    if _EIGENER in (ziel_h + temp_h):
        try:
            faeden = _eigene_faeden()
        except Exception:      # nur Diagnose
            faeden = ""
        text += f" [KID arbeitet gerade in: {faeden}]" if faeden else ""
    return text


_EIGENER = "KID selbst"


def _halter(pfad):
    """Namen der Programme, die die Datei offen halten, über den Windows Restart Manager; "" wenn unbekannt oder nicht
    Windows. Der eigene Prozess heißt „KID selbst“."""
    if os.name != "nt":
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        class _Prozess(ctypes.Structure):
            _fields_ = [("dwProcessId", wintypes.DWORD), ("ProcessStartTime", wintypes.FILETIME)]

        class _Info(ctypes.Structure):
            _fields_ = [("Process", _Prozess), ("strAppName", wintypes.WCHAR * 256),
                        ("strServiceShortName", wintypes.WCHAR * 64), ("ApplicationType", wintypes.DWORD),
                        ("AppStatus", wintypes.ULONG), ("TSSessionId", wintypes.DWORD), ("bRestartable", wintypes.BOOL)]

        rm = ctypes.WinDLL("rstrtmgr")
        sitzung, schluessel = wintypes.DWORD(), ctypes.create_unicode_buffer(64)
        if rm.RmStartSession(ctypes.byref(sitzung), 0, schluessel):
            return ""
        try:
            if rm.RmRegisterResources(sitzung, 1, (wintypes.LPCWSTR * 1)(pfad), 0, None, 0, None):
                return ""
            noetig, anzahl, grund, infos = wintypes.UINT(), wintypes.UINT(10), wintypes.DWORD(), (_Info * 10)()
            if rm.RmGetList(sitzung, ctypes.byref(noetig), ctypes.byref(anzahl), infos, ctypes.byref(grund)):
                return ""
            namen = [_EIGENER if infos[i].Process.dwProcessId == os.getpid() else infos[i].strAppName
                     for i in range(anzahl.value)]
        finally:
            rm.RmEndSession(sitzung)
        return ", ".join(dict.fromkeys(namen))
    except Exception:          # nur Diagnose: darf das Speichern nie stören
        return ""


def _eigene_faeden():
    """Je anderem Thread die innerste Stelle in KIDs eigenem Code („modul:zeile funktion“), mit „ | “ getrennt."""
    eigener_ordner = os.path.dirname(os.path.abspath(__file__))
    namen = {t.ident: t.name for t in threading.enumerate()}
    stellen = []
    for ident, rahmen in sys._current_frames().items():
        if ident == threading.get_ident():
            continue
        while rahmen is not None and not os.path.abspath(rahmen.f_code.co_filename).startswith(eigener_ordner):
            rahmen = rahmen.f_back
        if rahmen is not None:
            stellen.append(f"{namen.get(ident, '?')}: {os.path.splitext(os.path.basename(rahmen.f_code.co_filename))[0]}"
                           f":{rahmen.f_lineno} {rahmen.f_code.co_name}")
    return " | ".join(stellen)


def verschiebe(quelle, ziel, versuche=VERSUCHE, wartezeit=WARTEZEIT_S):
    """
    Wie shutil.move, aber robust gegen zwei Windows-Realitäten:

    1. KEINE stillen Datei-Duplikate bei einem fehlgeschlagenen Verschieben:
       shutil.move fällt bei einem os.rename()-Fehler (z.B. weil die Datei gerade
       von einem anderen Prozess gelesen wird, siehe FALLSTRICKE #27) intern auf
       Kopieren+Löschen zurück. Schlägt dabei NUR das Löschen der Quelle fehl
       (die Kopie am Ziel steht schon), blieben bisher zwei Kopien derselben Datei
       liegen, ohne dass die Fehlermeldung das erkennen ließ. Die überzählige
       Ziel-Kopie wird in diesem Fall wieder aufgeräumt.

    2. Wiederholungsversuche bei TRANSIENTEN Sperren ([WinError 32]): kurzlebige
       Leser (Virenscanner, zweite Programm-Instanz, Index-Nachlesen) geben die
       Datei meist nach Sekundenbruchteilen wieder frei - erst nach
       `versuche` gescheiterten Anläufen wird der Fehler weitergereicht.
    """
    for versuch in range(1, versuche + 1):
        try:
            shutil.move(quelle, ziel)
            return
        except OSError:
            if os.path.exists(ziel) and os.path.exists(quelle):
                try:
                    os.remove(ziel)
                except OSError:
                    pass
            if versuch >= versuche:
                raise
            time.sleep(wartezeit)


def _entferne_leise(pfad):
    try:
        os.remove(pfad)
    except OSError:
        pass


def schreibe_json(pfad, daten, **dump_optionen):
    """Schreibt JSON atomar, legt den Ordner bei Bedarf an. Die Temp-Datei trägt Prozess und Thread im Namen, zwei Schreiber
    kommen sich also nicht in die Quere. Fehler gehen als Ausnahme an den Aufrufer, das Ziel bleibt dann unverändert."""
    ordner = os.path.dirname(pfad)
    if ordner:
        os.makedirs(ordner, exist_ok=True)
    temp = f"{pfad}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(daten, f, **dump_optionen)
        ersetze_datei(temp, pfad)
    except Exception:
        _entferne_leise(temp)
        raise


def sichere_kopie(pfad, ziel):
    """Kopie, die auch bei einem Abbruch entweder ganz oder gar nicht am Ziel liegt (für tags.json.bak)."""
    temp = f"{ziel}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        shutil.copy2(pfad, temp)
        ersetze_datei(temp, ziel)
    except Exception:
        _entferne_leise(temp)
        raise


def lege_beiseite(pfad):
    """Benennt eine unlesbare Datei in `<Name>.kaputt` um (`.kaputt2` usw., wenn es die schon gibt) und merkt sie für die
    Anzeige. Liefert den neuen Pfad, None wenn auch das nicht ging."""
    ziel = pfad + ".kaputt"
    nummer = 1
    while os.path.exists(ziel):
        nummer += 1
        ziel = f"{pfad}.kaputt{nummer}"
    try:
        os.replace(pfad, ziel)
    except OSError as e:
        _log.error(f"Beschädigte Datei konnte nicht beiseitegelegt werden: {pfad}: {e}")
        return None
    _log.warning(f"Beschädigte Datei beiseitegelegt: {ziel}")
    with _sperre:
        beiseite_gelegt.append(ziel)
    return ziel


def lade_json(pfad):
    """JSON lesen. Ist die Datei beschädigt, kommt sie aus dem Weg, bevor der ValueError beim Aufrufer ankommt: Was der danach
    speichert, überschreibt sie nicht. Fehlt die Datei oder ist sie gesperrt, kommt der OSError unverändert an."""
    try:
        with open(pfad, encoding="utf-8") as f:
            return json.load(f)
    except ValueError:
        lege_beiseite(pfad)
        raise


def nimm_beiseite_gelegte():
    """Die noch nicht angezeigten .kaputt-Dateien, danach ist die Liste leer."""
    with _sperre:
        namen = list(beiseite_gelegt)
        beiseite_gelegt.clear()
    return namen
