"""
Autostart im Dienstmodus (Etappe 10 Schritt 9, Peter 25.11.2026: „Dienstmodus … als Checkbox in den Einstellungen“). Nur
Standardbibliothek.

Trägt dieses KID als Autostart-App des angemeldeten Windows-Kontos ein (Registry, HKEY_CURRENT_USER, „Run“) - ohne
Administratorrechte, im Task-Manager unter „Autostart-Apps“ zu sehen. Dort kann man einen Eintrag auch abschalten; Windows
lässt ihn dann stehen und merkt sich das getrennt („StartupApproved“). Der Zustand steht bewusst nur bei Windows und nicht in
der settings.json: So zeigt das Häkchen immer, was bei der nächsten Anmeldung wirklich geschieht.

Es gibt einen Eintrag je Konto. Zeigt er auf ein anderes KID (anderer Ordner, ältere EXE), gilt er hier als „anderes“; das
Häkchen ersetzt ihn.
"""
import os
import subprocess
import sys

import app_paths

try:
    import winreg
except ImportError:                    # nur unter Windows vorhanden
    winreg = None

SCHALTER = "--dienst"
NEUSTART = "--neustart"                # nach „Jetzt im Dienstmodus starten“: das alte KID beendet sich gerade noch
VOM_DIENST = "--vom-dienst"            # Oberfläche aus dem Dienst heraus (Etappe 18): danach wieder in den Dienst
NAME = "KID Dienstmodus"
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
FREIGABE = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"

AN, AUS, ABGESCHALTET, ANDERES = "an", "aus", "abgeschaltet", "anderes"


def moeglich():
    return winreg is not None


def programm():
    """Aufruf dieses KID als Liste: die EXE, im Quellcode-Betrieb pythonw (ohne Konsolenfenster) mit main.py."""
    if getattr(sys, "frozen", False):
        return [os.path.abspath(sys.executable)]
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [pythonw if os.path.exists(pythonw) else sys.executable, os.path.join(app_paths.app_dir(), "main.py")]


def befehl():
    """Die Befehlszeile, die Windows bei der Anmeldung startet."""
    return subprocess.list2cmdline([*programm(), SCHALTER])


def _lies(schluessel):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, schluessel) as k:
            return winreg.QueryValueEx(k, NAME)[0]
    except OSError:
        return None


def _loesche(schluessel):
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, schluessel, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, NAME)
    except FileNotFoundError:
        pass


def eingetragen():
    """Die eingetragene Befehlszeile (auch die eines anderen KID) oder ""."""
    return str(_lies(RUN) or "") if moeglich() else ""


def zustand():
    """AN, AUS, ABGESCHALTET (im Task-Manager) oder ANDERES (eingetragen ist ein anderes KID)."""
    wert = eingetragen()
    if not wert:
        return AUS
    if os.path.normcase(wert) != os.path.normcase(befehl()):
        return ANDERES
    frei = _lies(FREIGABE)
    # Windows schreibt 12 Byte, das erste ist gerade (02/06) = an, ungerade (03/07) = abgeschaltet
    return ABGESCHALTET if isinstance(frei, bytes) and frei and frei[0] % 2 else AN


def setze(an):
    """Eintragen bzw. austragen; ein Abschalten im Task-Manager ist damit aufgehoben. Wirft OSError, wenn Windows es
    verbietet (Firmenrichtlinie)."""
    if an:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, befehl())
    else:
        _loesche(RUN)
    _loesche(FREIGABE)


def starte_dienst():
    """Dieses KID als neuen Prozess im Dienstmodus starten. Der wartet, bis das alte die Sammlung freigibt (einzelstart)."""
    _starte(SCHALTER, NEUSTART)


def starte_oberflaeche():
    """„Zur Standardansicht wechseln“ im Dienst (Etappe 18): KID mit Oberfläche als neuen Prozess starten. Er wartet, bis der
    Dienst die Sammlung freigibt, und startet beim Schließen wieder den Dienst."""
    _starte(VOM_DIENST)


def _starte(*schalter):
    umgebung = dict(os.environ)
    if getattr(sys, "frozen", False):
        # Sonst hielte die neue EXE sich für einen Teil der alten und benutzte deren Entpack-Ordner, der gleich verschwindet
        umgebung["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([*programm(), *schalter], cwd=app_paths.app_dir(), env=umgebung)
