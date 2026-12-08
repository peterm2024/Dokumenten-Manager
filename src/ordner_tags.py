"""
Ordner-Tags (Etappe 17 Schritt 3, KONZEPT_TAGS_FUER_VIELE Teil B): Peter legt je Ordner Tags fest, die jedes dort
abgelegte Dokument bekommt - seine Regel, nicht die der KI (FALLSTRICKE #120). Sie gelten auch für alle Unterordner.

Gespeichert in `ordner_tags.json` im Daten-Ordner der Sammlung: {"version": 1, "ordner": {"A/B": ["Tag", ...]}}.
Die Ordner stehen relativ zur Sammlung und mit `/` getrennt, damit der Dienst auf dem NAS dieselbe Datei liest;
verglichen wird ohne Rücksicht auf Groß/klein (Windows). Ohne GUI und ohne PDF-Zugriff, nur Standardbibliothek und
eigene Module (test_modulgrenzen).
"""
import logging
import os

import app_paths
import sicher_speichern
import tag_katalog

VERSION = 1
VORSCHLAG_AB_DOKUMENTEN = 3     # kleinere Ordner bekommen keinen Vorschlag (Messung: dort mischt es sich)
VORSCHLAG_ANTEIL = 0.9          # ein Tag, das mindestens so viele Dokumente des Ordners tragen

_log = logging.getLogger("DocManager")


def pfad(master_folder):
    return app_paths.ordner_tags_path(master_folder)


def schluessel(rel):
    """Ordner relativ zur Sammlung -> Schlüssel in der Datei: `/` als Trenner, ohne Ränder; die Sammlung selbst = ""."""
    teile = [t for t in str(rel or "").replace("\\", "/").split("/") if t and t != "."]
    return "/".join(teile)


def _gleich(a, b):
    return a.casefold() == b.casefold()


def _ohne_doppelte(tags):
    aus = []
    for t in tags or ():
        t = " ".join(str(t).split()) if isinstance(t, str) else ""
        if t and not any(_gleich(t, a) for a in aus):
            aus.append(t)
    return aus


# ---------- Laden und Speichern ----------
def lade(master_folder):
    """{Schlüssel: [Tags]}; leer, wenn es die Datei nicht gibt oder sie unlesbar ist (beschädigt: beiseitegelegt)."""
    try:
        daten = sicher_speichern.lade_json(pfad(master_folder))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        _log.warning(f"Ordner-Tags nicht lesbar: {e}")
        return {}
    ordner = daten.get("ordner") if isinstance(daten, dict) else None
    if not isinstance(ordner, dict):
        return {}
    eintraege = {}
    for rel, tags in ordner.items():
        tags = _ohne_doppelte(tags if isinstance(tags, list) else [])
        if tags:
            eintraege[schluessel(rel)] = tags
    return eintraege


def speichere(master_folder, eintraege):
    """Schreibt die Regeln (leere fallen weg). :return: True bei Erfolg."""
    daten = {"version": VERSION,
             "ordner": {schluessel(k): _ohne_doppelte(v) for k, v in sorted(eintraege.items()) if _ohne_doppelte(v)}}
    try:
        sicher_speichern.schreibe_json(pfad(master_folder), daten, ensure_ascii=False, indent=2)
        return True
    except OSError as e:
        _log.warning(f"Ordner-Tags nicht gespeichert: {e}")
        return False


# ---------- Regeln lesen ----------
def _eintrag(eintraege, rel):
    k = schluessel(rel)
    for schl, tags in eintraege.items():
        if _gleich(schl, k):
            return tags
    return []


def eigene(eintraege, rel):
    """Die Tags, die genau für diesen Ordner festgelegt sind."""
    return list(_eintrag(eintraege, rel))


def _von_eltern(eintraege, rel):
    teile = schluessel(rel).split("/") if schluessel(rel) else []
    tags = []
    for i in range(len(teile)):           # "" (Sammlung), "A", "A/B", ... ohne den Ordner selbst
        tags += _eintrag(eintraege, "/".join(teile[:i]))
    return _ohne_doppelte(tags)


def geerbte(eintraege, rel):
    """Die Tags der Elternordner (von oben nach unten), ohne die, die der Ordner selbst auch hat - für die Anzeige."""
    eigen = eigene(eintraege, rel)
    return [t for t in _von_eltern(eintraege, rel) if not any(_gleich(t, e) for e in eigen)]


def tags_fuer(eintraege, rel):
    """Alle Tags, die ein Dokument in diesem Ordner bekommt: die der Elternordner zuerst, dann die eigenen."""
    return _ohne_doppelte(_von_eltern(eintraege, rel) + eigene(eintraege, rel))


# ---------- Regeln ändern (liefern ein neues Dict) ----------
def mit_tags(eintraege, rel, tags):
    """Regeln mit diesen Tags für den Ordner; eine leere Liste entfernt die Regel."""
    k = schluessel(rel)
    neu = {schl: list(v) for schl, v in eintraege.items() if not _gleich(schl, k)}
    tags = _ohne_doppelte(tags)
    if tags:
        neu[k] = tags
    return neu


def umbenannt(eintraege, alt, neu_rel):
    """Ordner in KID umbenannt oder verschoben: seine Regel und die aller Unterordner wandern mit."""
    alt_k, neu_k = schluessel(alt), schluessel(neu_rel)
    if not alt_k:
        return dict(eintraege)
    aus = {}
    for schl, tags in eintraege.items():
        if _gleich(schl, alt_k):
            schl = neu_k
        elif schl.casefold().startswith(alt_k.casefold() + "/"):
            schl = neu_k + schl[len(alt_k):]
        aus[schl] = list(tags)
    return aus


def ordner_umbenannt(master_folder, alt_abs, neu_abs):
    """In KID umbenannter Ordner (folder_manager.rename_folder): Regeln in der Datei nachführen.
    :return: True, wenn sich die Datei geändert hat."""
    eintraege = lade(master_folder)
    if not eintraege:
        return False
    neu = umbenannt(eintraege, os.path.relpath(alt_abs, master_folder), os.path.relpath(neu_abs, master_folder))
    return neu != eintraege and speichere(master_folder, neu)


def ordner_geloescht(master_folder, ordner_abs):
    """In KID gelöschter (leerer) Ordner (folder_manager.loesche_leeren_ordner, 08.12.2026): seine Regel entfällt - sonst
    bekäme ein später gleichnamig neu angelegter Ordner still die alten Tags. :return: True, wenn sich die Datei änderte."""
    eintraege = lade(master_folder)
    k = schluessel(os.path.relpath(ordner_abs, master_folder))
    neu = {s: t for s, t in eintraege.items() if not _gleich(s, k)}
    return bool(k) and neu != eintraege and speichere(master_folder, neu)


# ---------- Vorschläge und Anwenden ----------
def vorschlaege(tag_listen, ab=VORSCHLAG_AB_DOKUMENTEN, anteil=VORSCHLAG_ANTEIL):
    """
    Tags, die mindestens `anteil` der Dokumente eines Ordners schon tragen - als Vorschlag zum Abhaken.
    `tag_listen` = eine Tag-Liste je Dokument. Unter `ab` Dokumenten keine Vorschläge. :return: [(Tag, Anzahl)],
    häufigste zuerst; Schreibweise = die häufigste.
    """
    if len(tag_listen) < ab:
        return []
    zaehler, schreibweisen = {}, {}
    for tags in tag_listen:
        for t in _ohne_doppelte(tags):
            k = t.casefold()
            zaehler[k] = zaehler.get(k, 0) + 1
            schreibweisen.setdefault(k, {}).setdefault(t, 0)
            schreibweisen[k][t] += 1
    grenze = anteil * len(tag_listen)
    treffer = [(max(schreibweisen[k], key=schreibweisen[k].get), n) for k, n in zaehler.items() if n >= grenze]
    return sorted(treffer, key=lambda x: (-x[1], x[0].casefold()))


def ergaenzt(vorhandene, dazu):
    """Vorhandene Tags samt `dazu` (ohne Doppelte, Groß/klein egal, Reihenfolge der vorhandenen bleibt).
    :return: (neue Liste, ob sich etwas geändert hat)."""
    vorhanden = _ohne_doppelte(vorhandene)
    neu = _ohne_doppelte(vorhanden + list(dazu or ()))
    return neu, len(neu) != len(vorhanden)


def mit_oberkategorien(tags, eltern):
    """Tags samt ihren Oberkategorien davor - wie beim Doppelklick im Tag-Baum (Auto-Hierarchie).
    `eltern` = {Tag klein: [Oberkategorien von oben nach unten]} (tag_katalog.tag_parents)."""
    aus = []
    for t in tags:
        aus += list((eltern or {}).get(t.casefold(), ())) + [t]
    return _ohne_doppelte(aus)


def plan_anwenden(dokumente, eintraege, eltern=None):
    """
    Welche Dokumente bekommen welche Tags dazu? `dokumente` = [(Pfad relativ zur Sammlung, vorhandene Tags)].
    Jedes bekommt die Tags seines Ordners (samt Elternordnern und Oberkategorien); vorhandene bleiben.
    :return: [(Pfad, neue vollständige Tag-Liste)] - nur Dokumente, bei denen sich etwas ändert.
    """
    plan = []
    for rel, vorhandene in dokumente:
        ordner = schluessel(rel).rpartition("/")[0]
        dazu = mit_oberkategorien(tags_fuer(eintraege, ordner), eltern)
        neu, geaendert = ergaenzt(vorhandene, dazu)
        if geaendert:
            plan.append((rel, neu))
    return plan


def tags_fuer_ablage(master_folder, ziel_rel):
    """
    Tags, die die Ablage einem Dokument im Zielordner dazuschreibt (ablage_ausfuehren, Bauschritt 3): Ordner-Tags samt
    Elternordnern und ihren Oberkategorien aus dem Katalog der Sammlung (tags.json, wie der Dienst ihn liest). Ohne
    Regel leer - der Katalog wird dann gar nicht gelesen.
    """
    tags = tags_fuer(lade(master_folder), ziel_rel)
    if not tags:
        return []
    knoten = tag_katalog.lade(app_paths.tags_path(master_folder))
    return mit_oberkategorien(tags, tag_katalog.tag_parents(knoten) if knoten else {})
