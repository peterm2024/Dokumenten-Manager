import logging
import os
import threading
import time
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler

import app_paths

MAX_ALTER_GEAENDERT = 60   # Sekunden: Wer länger nicht geschrieben wurde, wurde nur gelesen (ist_nur_zugriff)
NACHSCHAU_S = 30           # Sekunden zwischen zwei Ordner-Stempeln, wenn die Sammlung auf einem Netzlaufwerk liegt

class SyncHandler(FileSystemEventHandler):
    def __init__(self, callback):
        super().__init__()
        # Diese Funktion wird aufgerufen, sobald das Betriebssystem eine Änderung meldet
        self.callback = callback
        
    def on_any_event(self, event):
        # Wir ignorieren temporäre Dateien oder ganz spezifische Events nicht,
        # sondern leiten einfach das "Es hat sich was getan"-Signal an die GUI weiter.
        # EINE Ausnahme: ein bloßes „Ordner geändert" (DirModifiedEvent). Es begleitet
        # ohnehin jedes Anlegen/Löschen/Umbenennen einer Datei (deren Ereignisse kommen
        # sowieso) - und Windows meldet es zusätzlich verspätet, sobald der Ordner nach
        # einer Änderung das nächste Mal gelesen wird. Genau dieser Nachzügler löste
        # nach jedem eigenen Neulesen (sync_ui) ein zweites Neulesen aus: die
        # Vollautomatik las den Posteingang pro Dokument zweimal (FALLSTRICKE #68).
        if ist_reines_ordner_ereignis(event) or ist_nur_zugriff(event) or ist_oeffnen_oder_schliessen(event):
            return
        self.callback()


def ist_reines_ordner_ereignis(event):
    """True für ein „Ordner geändert"-Ereignis ohne eigenen Informationswert (siehe SyncHandler.on_any_event)."""
    return bool(getattr(event, "is_directory", False)) and getattr(event, "event_type", "") == "modified"


def ist_oeffnen_oder_schliessen(event):
    """True für bloßes Öffnen und Schließen einer Datei. Linux (inotify) meldet beides - auch das Lesen durch KID selbst,
    der Dienst weckte sich damit alle paar Sekunden. Was sich ändert, kommt ohnehin als eigenes Ereignis."""
    return getattr(event, "event_type", "") in ("opened", "closed", "closed_no_write")


def ist_nur_zugriff(event, jetzt=None):
    """
    True, wenn eine Datei als „geändert“ gemeldet wird, ihr Inhalt aber längst nicht mehr geändert wurde. Windows
    meldet so die neue Zugriffszeit, also schon das bloße Lesen: Jeder erste Klick auf ein Dokument baute darum Ordnerbaum
    und Liste neu auf (Peter 05.11.2026, FALLSTRICKE #106). Neue, umbenannte und gelöschte Dateien melden eine andere
    Ereignisart, und eine echte Änderung setzt die Änderungszeit auf jetzt. MAX_ALTER_GEAENDERT lässt Spielraum für die
    abweichende Uhr eines Netzlaufwerks. Lässt sich die Datei nicht prüfen, gilt das Ereignis.
    """
    if getattr(event, "is_directory", False) or getattr(event, "event_type", "") != "modified":
        return False
    try:
        return (time.time() if jetzt is None else jetzt) - os.path.getmtime(event.src_path) > MAX_ALTER_GEAENDERT
    except (OSError, TypeError, ValueError):
        return False

def ordner_stempel(wurzel):
    """
    {Ordner: Änderungszeit in ns} für alle Ordner unter `wurzel` (ohne Systemordner wie @eaDir). Jedes Anlegen, Löschen
    und Umbenennen einer Datei ändert die Änderungszeit ihres Ordners - auch über SMB, wo der Ordner-Wächter Änderungen
    auf dem NAS selbst (Dienst im Container) gar nicht meldet (Etappe 16 Schritt 6d-0, FALLSTRICKE #154). Ein
    geändertes PDF an seinem Platz ändert den Stempel nicht.
    """
    stempel = {}
    for ordner, _unterordner, _dateien in app_paths.begehe(wurzel):
        try:
            stempel[ordner] = os.stat(ordner).st_mtime_ns
        except OSError:
            pass
    return stempel


class FolderMonitor:
    def __init__(self, callback):
        self.observer = None
        self._nachschau = None     # (Thread, Stopp-Ereignis), nur bei einer Sammlung auf dem Netzlaufwerk
        self.callback = callback
        # Weitere Zuhörer (z.B. die Vollautomatik, auto_pilot_service.py) - werden nach dem
        # Haupt-Callback aufgerufen; ein Fehler in einem Zuhörer darf die GUI-Synchronisation
        # nicht abwürgen. Achtung: alles hier läuft auf dem Watchdog-Thread.
        self._listeners = []

    def add_listener(self, listener):
        if listener not in self._listeners:
            self._listeners.append(listener)

    def remove_listener(self, listener):
        if listener in self._listeners:
            self._listeners.remove(listener)

    def _dispatch(self):
        self.callback()
        for listener in list(self._listeners):
            try:
                listener()
            except Exception as e:
                logging.getLogger("DocManager").warning(f"Fehler in Watchdog-Zuhörer: {e}")

    def start_watching(self, path):
        self.stop_watching() # Alten Watcher stoppen, falls ein neuer Ordner gewählt wird
        
        if not path or not os.path.exists(path):
            return
            
        event_handler = SyncHandler(self._dispatch)
        self.observer = Observer()
        # recursive=True bedeutet: Er überwacht auch alle Unterordner!
        self.observer.schedule(event_handler, path, recursive=True)
        self.observer.start()
        if app_paths.ist_netzlaufwerk(path):
            stopp = threading.Event()
            thread = threading.Thread(target=self._nachschauen, args=(path, stopp), name="Ordner-Stempel", daemon=True)
            self._nachschau = (thread, stopp)
            thread.start()

    def _nachschauen(self, path, stopp):
        """
        Hintergrund-Thread für eine Sammlung auf dem Netzlaufwerk: alle NACHSCHAU_S Sekunden den Ordner-Stempel bilden
        und bei einer Änderung melden wie ein Wächter-Ereignis. Über SMB meldet der Wächter nur, was dieser Rechner
        selbst ändert - legt der Dienst auf dem NAS ab, sah das offene KID es bisher erst beim nächsten eigenen Neulesen
        (FALLSTRICKE #154). Eigene Änderungen melden danach beide; das zweite Neulesen ist harmlos (gleicher Stand),
        es wegzulassen hieße, eine Änderung des NAS im selben Zeitraum zu verpassen. Ist die Freigabe gerade nicht
        erreichbar (Stempel leer), bleibt der alte Stand, sonst läse KID beim Wegfallen und Wiederkommen zweimal neu.
        """
        alt = ordner_stempel(path)
        while not stopp.wait(NACHSCHAU_S):
            neu = ordner_stempel(path)
            if not neu or neu == alt or stopp.is_set():
                continue
            alt = neu
            try:
                self._dispatch()
            except Exception as e:      # Fenster schon zu o. Ä. - der Thread soll nicht still sterben
                logging.getLogger("DocManager").warning(f"Ordner-Stempel: Melden fehlgeschlagen: {e}")

    def stop_watching(self):
        if self._nachschau:
            thread, stopp = self._nachschau
            stopp.set()
            thread.join(timeout=2)      # ein Stempel über SMB dauert bei großen Sammlungen bis etwa 1 s
            self._nachschau = None
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None