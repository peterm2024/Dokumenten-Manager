"""
Dokumentstatus (Etappe 17 Schritt 2, KONZEPT_DOKUMENTSTATUS.md): höchstens ein Bearbeitungsstand je Dokument, gespeichert
als `KID_STATUS` im PDF (pdf_handler). Hier nur die Werteliste und das Bereinigen einer Eingabe - ohne tkinter und
ohne PDF-Zugriff, nur Standardbibliothek (test_modulgrenzen).

Die Liste in der settings.json ist nur die Auswahl, nicht die Wahrheit: Ein Status im PDF, der nicht (mehr) in der Liste
steht, gilt trotzdem.
"""

EINSTELLUNG_WERTE = "dokumentstatus_werte"      # settings.json: Liste der angebotenen Werte, in dieser Reihenfolge
# Peter 05.12.2026: ein Feld, Abgelehnt/Akzeptiert/Termin bleiben dabei, Erledigt bleibt als Status stehen
STARTLISTE = ("Offen", "In Arbeit", "Bezahlen", "Einreichen", "Erledigt", "Abgelehnt", "Akzeptiert", "Termin")
MAX_ZEICHEN = 40
# Anzeige ohne Status (Peter 05.12.2026: ein leeres Feld sieht nicht gut aus) - NUR Anzeige, ins PDF kommt nie ein
# Platzhalter: sonst müssten alle Dokumente neu geschrieben werden, und `status:*` fände jedes
LEER_IN_DER_LISTE = "–"          # „– kein Status –“ im Feld: status_feld.LEER_IM_FELD (übersetzt)


def anzeige(status):
    """Text für die Spalte „Status“ der Dokumentenliste."""
    return status or LEER_IN_DER_LISTE


def werte(gespeichert):
    """Die angebotenen Werte aus der Einstellung (Liste von Texten), ohne leere und doppelte (Groß/klein egal);
    ohne brauchbare Einstellung die Startliste."""
    if not isinstance(gespeichert, (list, tuple)):
        return list(STARTLISTE)
    aus, gesehen = [], set()
    for w in gespeichert:
        w = bereinige(w) if isinstance(w, str) else ""
        if w and w.lower() not in gesehen:
            aus.append(w)
            gesehen.add(w.lower())
    return aus


def bereinige(text, bekannte=()):
    """Eingabe -> gespeicherter Wert: Leerraum zusammengezogen, ohne '|' (Trennzeichen im PDF-Feld), höchstens
    MAX_ZEICHEN. Passt sie ohne Rücksicht auf Groß/klein zu einem bekannten Wert, gilt dessen Schreibweise
    („offen“ -> „Offen“). "" = kein Status."""
    t = " ".join((text or "").replace("|", " ").split())[:MAX_ZEICHEN].strip()
    for b in bekannte:
        if b.lower() == t.lower():
            return b
    return t


def mit_neuem_wert(liste, wert):
    """Liste samt `wert` hinten dran, falls er neu ist (Groß/klein egal); None, wenn sich nichts ändert."""
    if not wert or any(w.lower() == wert.lower() for w in liste):
        return None
    return list(liste) + [wert]


# ---------- Werteliste bearbeiten (Einstellungen, Bauschritt 5) ----------
# Nur die Auswahl ändert sich: Dokumente mit einem umbenannten oder gelöschten Wert behalten ihn im PDF und bleiben
# über status: findbar (KONZEPT_DOKUMENTSTATUS Abschnitt 3).

def verschoben(liste, i, richtung):
    """(neue Liste, neue Position) mit dem Wert an Position `i` eine Stelle hoch (-1) bzw. runter (+1); am Rand
    unverändert."""
    j = i + richtung
    if not 0 <= i < len(liste) or not 0 <= j < len(liste):
        return list(liste), i
    neu = list(liste)
    neu[i], neu[j] = neu[j], neu[i]
    return neu, j


def umbenannt(liste, i, text):
    """Liste mit dem Wert an Position `i` umbenannt; None bei leerem Text oder wenn es den Namen schon gibt
    (Groß/klein egal - nur die Schreibweise des Werts selbst darf sich ändern)."""
    neu_wert = bereinige(text)
    if not neu_wert or not 0 <= i < len(liste):
        return None
    if any(k != i and w.lower() == neu_wert.lower() for k, w in enumerate(liste)):
        return None
    neu = list(liste)
    neu[i] = neu_wert
    return neu


def ohne(liste, i):
    """Liste ohne den Wert an Position `i`."""
    return [w for k, w in enumerate(liste) if k != i]
