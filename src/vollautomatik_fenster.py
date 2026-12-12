"""
Statusfenster der Watchdog-Vollautomatik (Nutzerwunsch 31.08.2026): Solange der
Automatikmodus eingeschaltet ist, steht ein kleines, offenes Fenster mit einer
laufenden Animation auf dem Schirm - man sieht SOFORT, dass die Vollautomatik an ist.
Es zeigt den aktuellen Zustand ("Warte auf Dokumente", "Dokument 3 von 47 wird von
der KI gelesen" mit Countdown, "wird einsortiert", Ergebnis) und ZWEI Vorschaubilder
nebeneinander (Nutzerwunsch 04.09.2026): links das zuletzt fertige Dokument samt
"Abgelegt in…", rechts das gerade verarbeitete mit Countdown — vorher stand unter dem
Bild des AKTUELLEN Dokuments das Ergebnis des VORIGEN, das las sich wie eine falsche
Zuordnung. Zieht man das Fenster größer oder maximiert es, wachsen beide Vorschaubilder mit (25.11.2026,
`vorschau_masse`).

Dokumente nur kurz zeigen (Etappe 10, KONZEPT_DIENSTMODUS F1-F3, Peter 17.11.2026): Vorschaubild, Dateiname,
Zielordner, neuer Name und Grund eines Dokuments sind höchstens `anzeigedauer` Sekunden zu sehen, gerechnet ab dem
ersten Erscheinen im Fenster; danach steht dort nur noch „✓ abgelegt“ bzw. „⚠ unsicher“. Ring, Zustand und der
Zähler „Heute: … abgelegt, … unsicher“ bleiben immer sichtbar. Einstellungen: `vollautomatik_anzeigedauer` mit
Oberfläche (Standard: nie ausblenden, wie bisher), `dienst_anzeigedauer` im Dienstmodus (Standard 30 s), 0 = gar
nicht zeigen; `dienst_fenster_faktor` vergrößert das Fenster im Dienstmodus (Standard 1,5-fach).

Arbeitsteilung: auto_pilot_service (Hintergrund-Thread) meldet Ereignisse über
root.after an melde()/synchronisiere() - alles hier läuft NUR auf dem Hauptthread.
Fenster offen <=> Vollautomatik eingeschaltet: Das Schließen (X oder Knopf) schaltet
den Automatikmodus aus, das Einschalten öffnet das Fenster (synchronisiere).
"""

import io
import os
import time
import tkinter as tk
from tkinter import messagebox, ttk

from pdf_handler import PDFHandler
from sprache import _
from ui_utils import UIUtils
import ui_theme

VORSCHAU_GRUND = ui_theme.FARBEN["vorschau"]   # Fläche hinter dem Vorschaubild (wie die Vorschau im Hauptfenster)

try:
    from PIL import Image, ImageTk
    HAS_PIL = True
except ImportError:  # pragma: no cover - Pillow ist Laufzeit-Abhängigkeit
    HAS_PIL = False

CONFIG_KEY = "auto_pilot_enabled"
# Alle Maße gelten für 100 % Skalierung und werden über _px() hochgerechnet.
BASIS_BREITE = 410                 # Fensterbreite (zwei Vorschau-Spalten nebeneinander)
THUMB_BREITE = 170                 # Breite eines Vorschaubilds in Pixeln
THUMB_HOEHE = 226                  # Höhe des Vorschaubild-Felds (A4-Verhältnis)
ANIMATION_MS = 120                 # Drehgeschwindigkeit des Aktivitätsrings
COUNTDOWN_MS = 500                 # Aktualisierung der Restzeit-Anzeige
VORSCHAU_DPI = 150                 # einmal scharf rendern (rund 45 ms), beim Vergrößern wird nur noch skaliert
EINPASSEN_MS = 80                  # Vorschau erst anpassen, wenn das Ziehen am Fensterrand kurz ruht
MAX_GRUND = 160                    # längere Begründungen werden für die Anzeige gekürzt

# Dokumente nur kurz zeigen (Etappe 10)
EINSTELLUNG_DAUER = "vollautomatik_anzeigedauer"       # mit Oberfläche; None = nie ausblenden
EINSTELLUNG_DAUER_DIENST = "dienst_anzeigedauer"       # im Dienstmodus
EINSTELLUNG_FAKTOR = "dienst_fenster_faktor"           # Fenstergröße im Dienstmodus
DAUER_DIENST_STANDARD = 30
FAKTOR_STANDARD = 1.5
# Auswahl in den Einstellungen (Text, Wert) - None = nie ausblenden, 0 = nie zeigen
DAUER_WAHL = ((_("nie ausblenden"), None), (_("gar nicht zeigen"), 0), (_("10 Sekunden"), 10), (_("30 Sekunden"), 30),
              (_("1 Minute"), 60), (_("2 Minuten"), 120), (_("5 Minuten"), 300))
FAKTOR_WAHL = ((_("normal"), 1.0), (_("1,25-fach"), 1.25), (_("1,5-fach"), 1.5), (_("2-fach"), 2.0))
AUSGEBLENDET_FARBE = "#d8d8d8"


def anzeigedauer(config, dienst):
    """Sekunden, die ein Dokument im Fenster zu sehen ist; None = nie ausblenden. Unbrauchbare Werte -> Standard."""
    schluessel, standard = ((EINSTELLUNG_DAUER_DIENST, DAUER_DIENST_STANDARD) if dienst else (EINSTELLUNG_DAUER, None))
    try:
        wert = config.get(schluessel, standard)
    except Exception:
        return standard
    if wert is None:
        return None
    try:
        wert = int(wert)
    except (TypeError, ValueError):
        return standard
    return wert if wert >= 0 else standard


def fenster_faktor(config):
    """Vergrößerung des Statusfensters im Dienstmodus, begrenzt auf 1- bis 3-fach."""
    try:
        return min(3.0, max(1.0, float(config.get(EINSTELLUNG_FAKTOR, FAKTOR_STANDARD))))
    except (TypeError, ValueError, AttributeError):
        return FAKTOR_STANDARD


def restzeit(dauer, erst_gesehen, jetzt):
    """Wie lange darf ein Dokument noch zu sehen sein? None = unbegrenzt, 0 = gar nicht mehr."""
    if dauer is None:
        return None
    return max(0.0, dauer - (jetzt - erst_gesehen))


def vorschau_masse(breite, hoehe, basis_breite, basis_hoehe):
    """Größtes Vorschaubild im Seitenverhältnis der Basisgröße, das in `breite` x `hoehe` passt - nie kleiner als die
    Basisgröße (Peter 25.11.2026: Im großen Fenster blieb die Vorschau klein). :return: (Breite, Höhe)"""
    faktor = max(1.0, min(breite / basis_breite, hoehe / basis_hoehe))
    return int(basis_breite * faktor), int(basis_hoehe * faktor)


def zaehler_text(abgelegt, unsicher, letzte_runde=None):
    """Zählerzeile ohne Inhalte: „Heute: 3 abgelegt, 1 unsicher · zuletzt nachgesehen 14:32“."""
    text = _("Heute: {abgelegt} abgelegt, {unsicher} unsicher").format(abgelegt=abgelegt, unsicher=unsicher)
    if letzte_runde is not None:
        text += _(" · zuletzt nachgesehen {uhrzeit}").format(uhrzeit=f"{letzte_runde:%H:%M}")
    return text


class VollautomatikFenster(tk.Toplevel):
    """Nur über synchronisiere()/melde() benutzen - siehe Modul-Docstring."""

    def __init__(self, app, ueber_kid=False):
        super().__init__(app.root)
        # Unsichtbar aufbauen, erst platzieren, dann zeigen: sonst ist das Fenster schon während des Aufbaus
        # sichtbar, Windows setzt es auf seine Standardposition (versetzt, oben links) und die eigene
        # Platzierung geht unter (gemessen 02.11.2026: berechnet +1317+745, angezeigt +264+182)
        self.withdraw()
        self.app = app
        # Dienstmodus (dienstmodus.py): einziges Fenster von KID - mittig, eigener Titel, „Dienst beenden“, größer
        self._dienst = bool(getattr(app, "dienstmodus", False))
        self._faktor = fenster_faktor(app.config) if self._dienst else 1.0
        self.title(_("KID – Hintergrund-Automatik") if self._dienst else _("Vollautomatik läuft"))
        self._winkel = 0
        self._countdown_ende = None
        self._bild = None              # PhotoImage-Referenz (sonst räumt Tk sie weg)
        self._bild_links = None        # dito für die "Zuletzt abgelegt"-Spalte
        self._quelle = None            # scharf gerendertes Bild dazu - Vorlage fürs Skalieren, wenn das Fenster wächst
        self._quelle_links = None
        self._einpassen_id = None
        self._letzte_groesse = None    # Fenstergröße beim letzten Einpassen
        self._war_maximiert = False
        self._fest = 0                 # Höhe von allem außer der Vorschau (größter Wert bei dieser Fenstergröße)
        self._anim_id = None
        self._countdown_id = None
        self._aufgebaut = False        # erst nach der ersten Platzierung darf nachjustiert werden
        self._erst_gesehen = {}        # Pfad -> time.monotonic() des ersten Erscheinens (Ausblenden nach Zeit)
        self._pfad_rechts = None       # Dokument der "In Arbeit"-Spalte
        self._ausblenden_ids = {}      # Spalte -> after-Kennung des geplanten Ausblendens
        self._links_sicher = True      # Ergebnis des Dokuments in der linken Spalte (für den Platzhalter)

        # Alle Pixelmaße mit der Bildschirm-Skalierung multiplizieren: der Beta-Tester fährt
        # 125 % Skalierung UND 125 % Schriftgröße - Tk vergrößert dann die Schrift, feste
        # Pixelwerte aber nicht, und der Text lief unten aus dem Fenster (FALLSTRICKE #42).
        self._skalierung = UIUtils.skalierung(self) * self._faktor
        self._breite = self._px(BASIS_BREITE)
        self._thumb_breite = self._px(THUMB_BREITE)
        self._thumb_hoehe = self._px(THUMB_HOEHE)
        self._basis_thumb = (self._thumb_breite, self._thumb_hoehe)
        umbruch = self._breite - self._px(30)
        rand = self._px(12)

        kopf = ttk.Frame(self)
        kopf.pack(fill=tk.X, padx=rand, pady=(self._px(10), self._px(4)))
        ring = self._px(26)
        self._anim = tk.Canvas(kopf, width=ring, height=ring, highlightthickness=0)
        self._anim.pack(side=tk.LEFT, padx=(0, self._px(8)))
        ttk.Label(kopf, text=_("Hintergrund-Automatik läuft") if self._dienst else _("Vollautomatik ist EINGESCHALTET"),
                  font=self._schrift(1, fett=True), wraplength=umbruch - ring).pack(side=tk.LEFT)

        # Vor dem dehnbaren Inhalt: wird das Fenster kleiner gezogen, verliert nicht der Knopf seinen Platz
        if self._dienst:
            # Etappe 18 (Peter 12.12.2026): aus dem Dienst direkt in das gewohnte Fenster und danach wieder zurück
            knoepfe = ttk.Frame(self)
            knoepfe.pack(side=tk.BOTTOM, pady=(self._px(6), self._px(10)))
            ttk.Button(knoepfe, text=_("Zur Standardansicht wechseln"), command=self._zur_oberflaeche).pack(
                side=tk.LEFT, padx=self._px(4), ipadx=self._px(6), ipady=self._px(4))
            ttk.Button(knoepfe, text=_("Dienst beenden"), command=self._ausschalten).pack(
                side=tk.LEFT, padx=self._px(4), ipadx=self._px(6), ipady=self._px(4))
        else:
            ttk.Button(self, text=_("Vollautomatik ausschalten"), command=self._ausschalten).pack(
                side=tk.BOTTOM, pady=(self._px(6), self._px(10)))

        self.status_var = tk.StringVar()
        zeile_status = ttk.Label(self, textvariable=self.status_var, anchor="w", justify=tk.LEFT,
                                 wraplength=umbruch, **self._schrift_kw())
        zeile_status.pack(fill=tk.X, padx=rand)
        # Zähler ohne Inhalte (Etappe 10): steht er still, obwohl Post kam, sieht man das
        self.zaehler_var = tk.StringVar()
        zeile_zaehler = ttk.Label(self, textvariable=self.zaehler_var, anchor="w", foreground="gray35",
                                  wraplength=umbruch, **self._schrift_kw())
        zeile_zaehler.pack(fill=tk.X, padx=rand, pady=(self._px(2), 0))
        self._breite_zeilen = [zeile_status, zeile_zaehler]   # Umbruch folgt der Fensterbreite

        # Zwei Spalten (Nutzerwunsch 04.09.2026): LINKS das zuletzt fertige Dokument samt
        # "Abgelegt in…", RECHTS das gerade verarbeitete mit Fortschritt und Countdown -
        # so gehört jede Angabe sichtbar zu IHREM Bild.
        spalten_umbruch = self._thumb_breite + self._px(12)
        mitte = ttk.Frame(self)
        mitte.pack(fill=tk.BOTH, expand=True, padx=rand, pady=(self._px(6), 0))
        self._rahmen, self._spalten_zeilen = [], []
        mitte.columnconfigure(0, weight=1, uniform="spalte")
        mitte.columnconfigure(1, weight=1, uniform="spalte")

        def _spalte(spalte_nr, titel):
            # Ohne Dehnung (sticky nur oben): Titel, Bild und Text bleiben als Block zusammen, in einem breiten Fenster
            # mittig in ihrer Hälfte
            spalte = ttk.Frame(mitte)
            spalte.grid(row=0, column=spalte_nr, sticky="n",
                        padx=(0, self._px(8)) if spalte_nr == 0 else 0)
            ttk.Label(spalte, text=titel, anchor="center", font=self._schrift(0, fett=True)).pack(fill=tk.X)
            rahmen = tk.Frame(spalte, width=self._thumb_breite + self._px(12),
                              height=self._thumb_hoehe + self._px(8), bg=ui_theme.FARBEN["rand"])
            rahmen.pack(pady=(self._px(2), self._px(2)))
            rahmen.pack_propagate(False)
            self._rahmen.append(rahmen)
            thumb = tk.Label(rahmen, bg=VORSCHAU_GRUND, anchor="center")
            thumb.pack(fill=tk.BOTH, expand=True, padx=2, pady=2)
            name_var = tk.StringVar()
            name = ttk.Label(spalte, textvariable=name_var, anchor="center",
                             foreground="gray30", wraplength=spalten_umbruch, **self._schrift_kw())
            name.pack(fill=tk.X)
            self._spalten_zeilen.append(name)
            return spalte, thumb, name_var

        spalte_links, self._thumb_links, self.links_name_var = _spalte(0, _("Zuletzt abgelegt"))
        spalte_rechts, self._thumb, self.doku_var = _spalte(1, _("In Arbeit"))

        # Ergebnis des zuletzt abgelegten Dokuments: bleibt stehen, bis das nächste fertig
        # ist (Nutzerwunsch 31.08.2026 - man will sehen, WOHIN einsortiert wurde, und bei
        # "unsicher" auch WARUM) - jetzt direkt unter SEINEM Vorschaubild in der linken Spalte.
        self.ergebnis_var = tk.StringVar()
        self._ergebnis_label = ttk.Label(spalte_links, textvariable=self.ergebnis_var, anchor="w",
                                         justify=tk.LEFT, wraplength=spalten_umbruch, **self._schrift_kw())
        self._ergebnis_label.pack(fill=tk.X, pady=(self._px(2), 0))
        self._spalten_zeilen.append(self._ergebnis_label)

        # Fortschritt und Countdown gehören zum Dokument in Arbeit -> rechte Spalte.
        self.fortschritt_var = tk.StringVar()
        ttk.Label(spalte_rechts, textvariable=self.fortschritt_var, anchor="center",
                  foreground="gray40", **self._schrift_kw()).pack(fill=tk.X)
        self.countdown_var = tk.StringVar()
        ttk.Label(spalte_rechts, textvariable=self.countdown_var, anchor="center",
                  foreground="gray40", **self._schrift_kw()).pack(fill=tk.X)

        self.protocol("WM_DELETE_WINDOW", self._ausschalten)
        self.melde("warten")
        self._zeige_zaehler()
        self._passe_groesse_an(am_mauszeiger=True, ueber_kid=ueber_kid)
        self.bind("<Configure>", self._groesse_geaendert, add="+")
        self.deiconify()
        # Sichtbar bleiben, aber nichts blockieren: kein grab_set (nicht modal). Nicht hinter dem Hauptfenster
        # verschwinden, sonst glaubt man, es läuft nichts (Nutzerwunsch 31.08.2026). Über ALLEN Programmen nur im
        # Dienstmodus, wo es das einzige Fenster ist; mit Hauptfenster holt KID es nach vorn, sobald KID den Fokus
        # bekommt (B1, Peter 21.11.2026: es stand sonst auch über fremden Programmen). Kein transient: dann
        # verschwände es mit dem minimierten Hauptfenster.
        if self._dienst:
            self.attributes("-topmost", True)
        else:
            vorn_halten(app)
        self.lift()
        self._animiere()
        self._tick_countdown()

    def _px(self, wert):
        """Rechnet einen bei 100 % gedachten Pixelwert auf die tatsächliche Skalierung um."""
        return int(round(wert * self._skalierung))

    def _schrift(self, delta=0, fett=False):
        """Schrift, die mit der Windows-Textgröße und im Dienstmodus mit dem Fensterfaktor wächst."""
        groesse = int(round(UIUtils.schriftgroesse(self, delta) * self._faktor))
        return ("TkDefaultFont", groesse, "bold") if fett else ("TkDefaultFont", groesse)

    def _schrift_kw(self):
        """Schrift für normale Textzeilen: ohne Vergrößerung die Standardschrift wie bisher (kein font-Argument)."""
        return {"font": self._schrift()} if self._faktor != 1.0 else {}

    def _passe_groesse_an(self, am_mauszeiger=False, ueber_kid=False):
        """Fenster auf die wirklich benötigte Höhe bringen (nur wachsen, nie springen).

        Die Ergebniszeile ist mal zwei-, mal vierzeilig und bei großer Schrift deutlich
        höher — eine feste Fenstergröße schnitt sie unten ab (FALLSTRICKE #42).
        """
        if not (am_mauszeiger or self._aufgebaut):
            return          # vor der ersten Platzierung gibt es noch keine gültige Geometrie
        if not am_mauszeiger:
            self._passe_vorschau_an()     # erst die Vorschau Platz machen lassen, dann notfalls das Fenster
        self.update_idletasks()
        hoehe = self.winfo_reqheight()
        if am_mauszeiger and self._dienst:
            # Dienstmodus: kein Hauptfenster, an dem man sich ausrichten könnte - mittig auf den Hauptbildschirm
            x = max(0, (self.winfo_screenwidth() - self._breite) // 2)
            y = max(0, (self.winfo_screenheight() - hoehe) // 2)
            self.geometry(f"{self._breite}x{hoehe}+{x}+{y}")
            self._aufgebaut = True
        elif am_mauszeiger:
            UIUtils.position_near_mouse(self, self._breite, hoehe, ueber_kid=ueber_kid)
            self._aufgebaut = True
        elif hoehe > self.winfo_height() and not self._maximiert():
            breite = max(self._breite, self.winfo_width())      # von Hand breiter gezogen bleibt breiter
            # Bezug ist der eigene Ort, nicht die Maus - sonst sprang das Fenster beim Wachsen auf den Monitor,
            # auf dem man gerade in einem anderen Programm arbeitet (Peter 02.11.2026)
            x, y = UIUtils._begrenzt_auf_monitor(self, self.winfo_x(), self.winfo_y(), breite, hoehe,
                                                 bezug=(self.winfo_x() + breite // 2, self.winfo_y() + 10))
            self.geometry(f"{breite}x{hoehe}+{x}+{y}")

    # ------------------------------------------------------------------ Vorschau wächst mit dem Fenster
    def _maximiert(self):
        return self.state() == "zoomed"

    def _groesse_geaendert(self, event):
        """<Configure> feuert bei jedem Pixel und auch für jedes Element im Fenster - erst bei Ruhe einmal anpassen."""
        if event.widget is not self or (event.width, event.height) == self._letzte_groesse:
            return
        if self._einpassen_id:
            self.after_cancel(self._einpassen_id)
        self._einpassen_id = self.after(EINPASSEN_MS, self._einpassen)

    def _einpassen(self):
        self._einpassen_id = None
        if not self.winfo_exists():
            return
        maximiert = self._maximiert()
        self._passe_vorschau_an()
        if self._war_maximiert and not maximiert:
            self._passe_groesse_an()      # im großen Fenster kam Text dazu, für den das alte kleine zu niedrig ist
        self._war_maximiert = maximiert

    def _passe_vorschau_an(self):
        """Beide Vorschaubilder so groß, wie das Fenster nach Abzug der Texte zulässt, nie kleiner als die Basisgröße."""
        if not self._aufgebaut or self.state() not in ("normal", "zoomed"):
            return                        # verborgen oder minimiert: die Maße sagen nichts
        groesse = (self.winfo_width(), self.winfo_height())
        if groesse != self._letzte_groesse:
            self._letzte_groesse, self._fest = groesse, 0
        for zeile in self._breite_zeilen:
            zeile.configure(wraplength=groesse[0] - self._px(30))
        spalte = (groesse[0] - 2 * self._px(12)) // 2 - self._px(8) - self._px(12)
        vorher = (self._thumb_breite, self._thumb_hoehe)
        for _runde in range(4):           # ein kleineres Bild bricht den Text darunter schmaler um, der wird dann höher
            self.update_idletasks()
            # Der größte Textbedarf bei dieser Fenstergröße zählt: sonst spränge die Vorschau mit jedem kurzen oder
            # langen Ergebnistext auf und ab
            self._fest = max(self._fest, self.winfo_reqheight() - self._thumb_hoehe)
            neu = vorschau_masse(spalte, groesse[1] - self._fest, *self._basis_thumb)
            if neu == (self._thumb_breite, self._thumb_hoehe):
                break
            self._thumb_breite, self._thumb_hoehe = neu
            for rahmen in self._rahmen:
                rahmen.configure(width=neu[0] + self._px(12), height=neu[1] + self._px(8))
            for zeile in self._spalten_zeilen:
                zeile.configure(wraplength=neu[0] + self._px(12))
        if vorher == (self._thumb_breite, self._thumb_hoehe):
            return
        if self._quelle is not None:
            self._bild = self._skaliert(self._quelle)
            self._thumb.config(image=self._bild)
        if self._quelle_links is not None:
            self._bild_links = self._skaliert(self._quelle_links)
            self._thumb_links.config(image=self._bild_links)

    # ------------------------------------------------------------------ Zustände
    def melde(self, ereignis, pfad=None, nummer=None, gesamt=None, schaetzung=None, text=None,
              ziel=None, grund=None, details=None):
        """Zustandswechsel anzeigen (NUR vom Hauptthread; der Dienst geht über root.after)."""
        if not self.winfo_exists():
            return
        if ereignis == "warten":
            self.status_var.set(_("Warte auf neue Dokumente im Posteingang…"))
            self.fortschritt_var.set("")
            self._countdown_ende = None
        elif ereignis == "runde":
            self.status_var.set(_("{n} Dokument(e) im Posteingang erkannt.").format(n=gesamt))
        elif ereignis == "analyse":
            self.status_var.set(_("Dokument wird von der KI gelesen…"))
            if nummer and gesamt:
                self.fortschritt_var.set(f"Dokument {nummer} von {gesamt}")
            self._countdown_ende = time.monotonic() + (schaetzung or 30.0)
            self._zeige_dokument(pfad)
        elif ereignis in ("zweitmeinung", "ablage"):
            # Stapelbetrieb je Modell (28.10.2026): nach dem Lesen eines Stapels kommen erst die
            # Zweitmeinungen, dann die Ablagen - das Bild zeigt jeweils das Dokument dieser Phase
            self.status_var.set(_("Zweitmeinung zur Ordnerwahl…") if ereignis == "zweitmeinung"
                                else _("Wird geprüft und einsortiert…"))
            if nummer and gesamt:
                self.fortschritt_var.set(f"Dokument {nummer} von {gesamt}")
            self._countdown_ende = None
            self.countdown_var.set("")
            self._zeige_dokument(pfad)
        elif ereignis == "einsortieren":
            self.status_var.set(_("Wird einsortiert…"))
            self._countdown_ende = None
            self.countdown_var.set("")
        elif ereignis == "fertig":
            self.status_var.set(self._ohne_namen(text or _("Fertig."), pfad))
            self._countdown_ende = None
            self.countdown_var.set("")
            # Das erledigte Dokument wandert mitsamt Bild von "In Arbeit" nach
            # "Zuletzt abgelegt" - das Ergebnis steht so unter SEINEM Vorschaubild.
            self._uebernimm_links(pfad, ziel, grund)
            self._zeige_dokument(None)
            self._zeige_zaehler()
        elif ereignis == "fremd":
            # Posteingang wird von einem KID auf einem anderen Rechner überwacht (posteingang_sperre.py)
            self.status_var.set(text or _("Diesen Posteingang überwacht ein anderes KID - hier pausiert die Automatik."))
            self.fortschritt_var.set("")
            self._countdown_ende = None
            self.countdown_var.set("")
        elif ereignis == "texterkennung":
            # Etappe 16 Schritt 5: Scan ohne lesbare Textebene - der Dienst ergänzt sie vor der Ablage
            self.status_var.set(_("Texterkennung: Das Dokument hat keinen lesbaren Text, KID ergänzt ihn…"))
            if nummer and gesamt:
                self.fortschritt_var.set(f"Dokument {nummer} von {gesamt}")
            self._countdown_ende = None
            self.countdown_var.set("")
            self._zeige_dokument(pfad)
        elif ereignis in ("server_weg", "server_wecken", "gpu_weg"):
            if ereignis == "server_weg":
                self.status_var.set(_("KI-Server nicht erreichbar – Dokumente bleiben im Posteingang. "
                                      "Nächster Versuch in ca. 1 Minute."))
            elif ereignis == "server_wecken":
                # Etappe 16 Schritt 4: Der Dienst hat den schlafenden KI-Server per Wake-on-LAN geweckt
                self.status_var.set(_("KI-Server schläft – Weck-Signal gesendet, warte bis zu 5 Minuten. "
                                      "Die Dokumente bleiben so lange im Posteingang."))
            else:
                # FALLSTRICKE #67: Server erreichbar, aber ohne Grafikkarte - jeder Aufruf
                # würde Minuten dauern. Pausieren und den Menschen auf den Server verweisen.
                self.status_var.set(_("KI-Server rechnet ohne Grafikkarte (viel zu langsam) – Dokumente bleiben "
                                      "im Posteingang. Bitte den Server prüfen (nvidia-smi, ggf. VM neu starten). "
                                      "Nächster Versuch in ca. 1 Minute."))
            wartend = _("{n} Dokument(e) warten im Posteingang").format(n=gesamt) if gesamt else ""
            self.fortschritt_var.set(" – ".join(t for t in (wartend, details or "") if t))
            self._countdown_ende = None
            self.countdown_var.set("")
            if pfad:
                # Peter 26.11.2026: die wartende Post schon zeigen, nicht erst wenn der KI-Server da ist
                self._zeige_dokument(pfad)
        # Jeder Text kann mehrzeilig werden (lange Dateinamen, große Schrift) — Fenster
        # danach auf die benötigte Höhe nachziehen, damit nichts unten abgeschnitten wird.
        self._passe_groesse_an()

    # ------------------------------------------------------------------ Dokumente nur kurz zeigen
    def _dauer(self):
        return anzeigedauer(self.app.config, self._dienst)

    def _rest(self, pfad):
        """Restliche Anzeigezeit dieses Dokuments (None = unbegrenzt); merkt sich das erste Erscheinen."""
        if not pfad:
            return 0.0
        jetzt = time.monotonic()
        return restzeit(self._dauer(), self._erst_gesehen.setdefault(pfad, jetzt), jetzt)

    def _ohne_namen(self, text, pfad):
        """Statuszeile mit Dateinamen („Ablage fehlgeschlagen: x.pdf“): bei abgelaufener Anzeigezeit ohne den Namen."""
        name = os.path.basename(pfad) if pfad else ""
        if name and name in text and self._rest(pfad) == 0:
            return text.replace(name, _("ein Dokument"))
        return text

    def _plane_ausblenden(self, spalte, rest, ausblenden):
        """Ausblenden einer Spalte nach `rest` Sekunden einplanen (eine geplante Aktion je Spalte)."""
        alt = self._ausblenden_ids.pop(spalte, None)
        if alt:
            try:
                self.after_cancel(alt)
            except Exception:
                pass
        if rest is not None:
            self._ausblenden_ids[spalte] = self.after(int(rest * 1000) + 50, ausblenden)

    def _blende_rechts_aus(self):
        """„In Arbeit“: Bild und Name weg, das Dokument wird weiter bearbeitet (Fortschritt bleibt)."""
        self._ausblenden_ids.pop("rechts", None)
        if not self.winfo_exists():
            return
        self._bild = self._quelle = None       # sonst brächte das nächste Vergrößern des Fensters das Dokument zurück
        self.doku_var.set("")
        self._thumb.config(image="", text=_("in Arbeit") if self._pfad_rechts else "", bg=AUSGEBLENDET_FARBE,
                           font=self._schrift(2, fett=True))

    def _blende_links_aus(self, sicher=None):
        """„Zuletzt abgelegt“: nur noch ✓ abgelegt / ⚠ unsicher, ohne Bild, Name, Ordner und Grund."""
        self._ausblenden_ids.pop("links", None)
        if not self.winfo_exists():
            return
        if sicher is None:
            sicher = self._links_sicher
        self._bild_links = self._quelle_links = None
        self.links_name_var.set("")
        self._thumb_links.config(image="", text=_("✓ abgelegt") if sicher else _("⚠ unsicher"), bg=AUSGEBLENDET_FARBE,
                                 fg="#2f7d32" if sicher else "#b06000", font=self._schrift(2, fett=True))
        self.ergebnis_var.set("")

    def _zeige_zaehler(self):
        dienst = getattr(self.app, "auto_pilot_service", None)
        if dienst is None or not hasattr(dienst, "zaehler_heute"):
            self.zaehler_var.set("")
            return
        try:
            abgelegt, unsicher = dienst.zaehler_heute()
            self.zaehler_var.set(zaehler_text(abgelegt, unsicher, getattr(dienst, "letzte_runde", None)))
        except Exception:
            self.zaehler_var.set("")

    # ------------------------------------------------------------------ Vorschaubilder
    def _render(self, pfad):
        bild = Image.open(io.BytesIO(PDFHandler.render_page_png(pfad, dpi=VORSCHAU_DPI)))
        bild.load()
        return bild

    def _skaliert(self, bild):
        faktor = min(self._thumb_breite / bild.width, self._thumb_hoehe / bild.height)
        bild = bild.resize((max(1, int(bild.width * faktor)), max(1, int(bild.height * faktor))))
        return ImageTk.PhotoImage(bild)

    def _zeige_dokument(self, pfad):
        """Vorschaubild des gerade bearbeiteten Dokuments — mit pfad=None wird das Feld geleert."""
        bisher, self._pfad_rechts = self._pfad_rechts, pfad
        if not pfad:
            self._plane_ausblenden("rechts", None, None)
            self._bild = self._quelle = None
            self.doku_var.set("")
            self._thumb.config(image="", text="", bg=VORSCHAU_GRUND, font="TkDefaultFont")
            return
        rest = self._rest(pfad)
        if rest == 0:
            self._blende_rechts_aus()
            return
        self.doku_var.set(os.path.basename(pfad))
        self._thumb.config(bg=VORSCHAU_GRUND, font="TkDefaultFont")
        self._plane_ausblenden("rechts", rest, self._blende_rechts_aus)
        if not HAS_PIL or (pfad == bisher and self._quelle is not None):
            return     # dasselbe Dokument schon im Bild (wartende Post meldet sich alle 10 s) - nicht neu rendern
        try:
            self._quelle = self._render(pfad)
            self._bild = self._skaliert(self._quelle)
            self._thumb.config(image=self._bild, text="")
        except Exception:
            self._bild = self._quelle = None
            self._thumb.config(image="", text=_("(keine Vorschau)"))

    def _uebernimm_links(self, pfad, ziel, grund):
        """
        Erledigtes Dokument in die "Zuletzt abgelegt"-Spalte übernehmen: Das schon
        gerenderte Vorschaubild der "In Arbeit"-Spalte wird weitergereicht (kein
        zweites Rendern); fehlt es (Fenster mitten im Lauf geöffnet), wird aus dem
        Pfad nachgerendert - der zeigt nach dem Verschieben aber meist ins Leere,
        dann bleibt das Feld eben leer. Ist die Anzeigezeit des Dokuments schon um,
        steht dort gleich nur „✓ abgelegt“ / „⚠ unsicher“.
        """
        if not ziel:
            return   # nichts abgelegt (Fehlerfall) - die Meldung steht schon oben im Status
        self._links_sicher = not grund
        rest = self._rest(pfad) if pfad else None
        if pfad:
            self._erst_gesehen.pop(pfad, None)   # das Dokument ist durch; die Anzeige links läuft mit `rest` weiter
        if rest == 0:
            self._plane_ausblenden("links", None, None)
            self._blende_links_aus(self._links_sicher)
            return
        self._thumb_links.config(bg=VORSCHAU_GRUND, fg="black", font="TkDefaultFont")
        if self._bild is not None:
            self._bild_links, self._quelle_links = self._bild, self._quelle
            self._thumb_links.config(image=self._bild_links, text="")
        elif pfad and HAS_PIL:
            try:
                self._quelle_links = self._render(pfad)
                self._bild_links = self._skaliert(self._quelle_links)
                self._thumb_links.config(image=self._bild_links, text="")
            except Exception:
                self._bild_links = self._quelle_links = None
                self._thumb_links.config(image="", text=_("(keine Vorschau)"))
        self.links_name_var.set(self.doku_var.get() or os.path.basename(pfad or ""))
        self._zeige_ergebnis(ziel, grund)
        self._plane_ausblenden("links", rest, self._blende_links_aus)

    def _zeige_ergebnis(self, ziel, grund):
        """Hält fest, wohin das zuletzt bearbeitete Dokument gewandert ist (und warum unsicher)."""
        ordner = os.path.dirname(ziel) or _("(Hauptordner)")
        neuer_name = os.path.basename(ziel)
        if grund and len(grund) > MAX_GRUND:
            grund = grund[:MAX_GRUND].rstrip() + "…"   # Fenster nicht sprengen
        if grund:
            self.ergebnis_var.set(_("⚠ Unsicher – abgelegt in:\n{ordner}\nals: {name}\nGrund: {grund}").format(
                ordner=ordner, name=neuer_name, grund=grund))
            self._ergebnis_label.configure(foreground="#b06000")
        else:
            self.ergebnis_var.set(_("✓ Abgelegt in:\n{ordner}\nals: {name}").format(ordner=ordner, name=neuer_name))
            self._ergebnis_label.configure(foreground="#2f7d32")

    # ------------------------------------------------------------------ Laufende Timer
    def _animiere(self):
        """Drehender Ring als Lebenszeichen - das war der ausdrückliche Wunsch: auf einen Blick sehen, dass es läuft."""
        if not self.winfo_exists():
            return
        self._winkel = (self._winkel + 25) % 360
        self._anim.delete("all")
        r = self._px(26) - self._px(3)
        breite = max(3, self._px(3))
        self._anim.create_oval(self._px(3), self._px(3), r, r, outline="#d0d0d0", width=breite)
        self._anim.create_arc(self._px(3), self._px(3), r, r, start=-self._winkel, extent=100,
                              style=tk.ARC, outline="#2f7d32", width=breite)
        self._anim_id = self.after(ANIMATION_MS, self._animiere)

    def _tick_countdown(self):
        if not self.winfo_exists():
            return
        if self._countdown_ende is not None:
            rest = self._countdown_ende - time.monotonic()
            if rest > 0:
                self.countdown_var.set(_("KI-Antwort: noch ca. {sekunden} s").format(sekunden=int(rest) + 1))
            else:
                self.countdown_var.set(_("KI braucht etwas länger als geschätzt…"))
        self._zeige_zaehler()      # „zuletzt nachgesehen“ läuft auch ohne neue Dokumente mit
        self._countdown_id = self.after(COUNTDOWN_MS, self._tick_countdown)

    # ------------------------------------------------------------------ Aus
    def destroy(self):
        """Laufende Timer abbestellen — sonst meldet Tk nach dem Schließen 'invalid command name'."""
        for kennung in [self._anim_id, self._countdown_id, self._einpassen_id] + list(self._ausblenden_ids.values()):
            if kennung:
                try:
                    self.after_cancel(kennung)
                except Exception:
                    pass
        self._anim_id = self._countdown_id = self._einpassen_id = None
        self._ausblenden_ids = {}
        super().destroy()

    def _zur_oberflaeche(self):
        """Dienstmodus: Dienst beenden und KID mit Hauptfenster öffnen; beim Schließen geht es zurück in den Dienst
        (dienstmodus.zur_oberflaeche). Ohne Rückfrage - es geht nichts verloren, der Posteingang wartet nur kurz."""
        wechsel = getattr(self.app, "zur_oberflaeche", None)
        if wechsel is not None:
            wechsel()

    def _ausschalten(self):
        """Fenster zu = Vollautomatik aus (die eine, für Senioren verständliche Regel). Im Dienstmodus beendet das den
        ganzen Dienst - mit Rückfrage, auf einem Touch-Panel tippt man leicht daneben (KONZEPT_DIENSTMODUS F4)."""
        if self._dienst:
            if messagebox.askyesno(_("Dienst beenden"),
                                   _("Soll die Hintergrund-Automatik beendet werden?\n\nNeue Dokumente im Posteingang "
                                     "bleiben dann liegen, bis KID wieder gestartet wird."), parent=self, default="no"):
                self.app.beenden()
            return
        try:
            self.app.config.set(CONFIG_KEY, False)
        except Exception:
            pass
        dienst = getattr(self.app, "auto_pilot_service", None)
        if dienst is not None:
            dienst.anstossen()
        self.destroy()


def vorn_halten(app):
    """Statusfenster über dem Hauptfenster halten, ohne es über andere Programme zu legen (B1): bekommt KID den Fokus,
    kommt das Statusfenster mit nach vorn. Einmal je App gebunden; die Bindung am Hauptfenster greift für alle seine
    Elemente, nicht für eigene Fenster (Toplevel)."""
    if getattr(app, "_statusfenster_vorn_gebunden", False):
        return
    app._statusfenster_vorn_gebunden = True
    app.root.bind("<FocusIn>", lambda _e: nach_vorn(app), add="+")


def nach_vorn(app):
    """Statusfenster direkt über das Hauptfenster heben - nicht, solange das Mail-Fenster offen ist (zuruecktreten)."""
    fenster = getattr(app, "vollautomatik_fenster", None)
    if fenster is None or getattr(app, "_statusfenster_zurueck", False):
        return
    try:
        if fenster.winfo_exists() and fenster.winfo_viewable():
            fenster.lift(app.root)
    except tk.TclError:
        pass


def zuruecktreten(app, ja):
    """Solange das Mail-Fenster offen ist, liegt das Statusfenster nicht obenauf, sonst verdeckt es dessen Knöpfe (Abnahme
    06.11.2026): im Dienstmodus ohne -topmost, sonst ohne das Nach-vorn-Holen (B1). Danach wieder wie vorher."""
    app._statusfenster_zurueck = bool(ja)
    fenster = getattr(app, "vollautomatik_fenster", None)
    if fenster is not None and fenster.winfo_exists() and getattr(fenster, "_dienst", False):
        fenster.attributes("-topmost", not ja)


def synchronisiere(app, beim_start=False):
    """Fenster öffnen/schließen, passend zur Einstellung (NUR vom Hauptthread aufrufen). `beim_start`: KID öffnet
    das Fenster von sich aus - dann über dem Hauptfenster statt am Mauszeiger (UIUtils._anker)."""
    dienst = bool(getattr(app, "dienstmodus", False))   # Dienstmodus (dienstmodus.py): immer an, kein Hauptfenster
    try:
        aktiv = dienst or bool(app.config.get(CONFIG_KEY, False))
    except Exception:
        return
    fenster = getattr(app, "vollautomatik_fenster", None)
    offen = fenster is not None and fenster.winfo_exists()
    if aktiv and not offen:
        root = getattr(app, "root", None)
        if not dienst and root is not None and not root.winfo_viewable():
            # Beim Programmstart erst, wenn das Hauptfenster steht - vorher kennt Tk seine Größe nicht, und das
            # Fenster könnte sich nicht „über KID“ öffnen, falls man schon in ein anderes Programm gewechselt ist
            root.after(200, lambda: synchronisiere(app, beim_start))
            return
        app.vollautomatik_fenster = VollautomatikFenster(app, ueber_kid=beim_start)
    elif not aktiv and offen:
        fenster.destroy()


def melde(app, ereignis, **daten):
    """Ereignis ans Fenster durchreichen, falls es offen ist (NUR vom Hauptthread aufrufen)."""
    fenster = getattr(app, "vollautomatik_fenster", None)
    if fenster is not None and fenster.winfo_exists():
        fenster.melde(ereignis, **daten)
