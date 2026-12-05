# Ablagedienst ohne Bildschirm (Etappe 16 Schritt 6): KID legt im Container auf dem NAS ab.
# Gebaut aus dem Paket, das `python nas_paket.py` zusammenstellt - nicht direkt aus dem Repo.
FROM python:3.14-slim-bookworm

# tzdata: mit TZ=Europe/Berlin stimmen die Uhrzeiten im Protokoll (im Spike stand UTC, eine Stunde zu früh)
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*

# Nur was der Dienst braucht (PyMuPDF, Pillow, watchdog) - dieselben Versionen wie in requirements.txt
COPY requirements-dienst.txt /kid/requirements-dienst.txt
RUN pip install --no-cache-dir -r /kid/requirements-dienst.txt

# Quellcode (src/) und Sprachdaten der Texterkennung (tessdata/) wie neben main.py
COPY kid /kid
RUN chmod -R a+rX /kid

ENV HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Berlin
WORKDIR /kid
CMD ["python", "src/dienst_ohne_bildschirm.py"]
