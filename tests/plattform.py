"""Hilfen für Tests, die unter Windows UND Linux laufen (Etappe 16 Schritt 6c): Die Suite läuft auch im Container auf
dem NAS (`python nas_paket.py --tests`). Unter Windows ändert keine dieser Hilfen etwas.

- `nur_windows(grund)`: Test oder Klasse nur unter Windows - für das, was es unter Linux nicht gibt (Registry,
  benannter Mutex, Dateisperren über kernel32, Schriftmaße von Segoe UI). Der Grund steht in der Ausgabe.
- `pfad(text)`: ein Pfad aus den Testdaten in der Schreibweise dieses Systems. Unter Linux wird aus `A\\B` `A/B` und
  aus `C:\\KID\\a.pdf` `/KID/a.pdf`. NICHT für Testdaten, die absichtlich von Windows stammen (etwa eine `aliase.json`
  mit `\\`, die auch unter Linux gelesen werden muss) - die bleiben, wie sie sind.
"""
import os
import unittest

WINDOWS = os.name == "nt"


def nur_windows(grund):
    return unittest.skipUnless(WINDOWS, "nur unter Windows: " + grund)


def pfad(text):
    if WINDOWS or not text:
        return text
    text = text.replace("\\", "/")
    if len(text) > 1 and text[1] == ":":          # Laufwerksbuchstabe: unter Linux ein Pfad ab der Wurzel
        text = text[2:] or "/"
    return text
