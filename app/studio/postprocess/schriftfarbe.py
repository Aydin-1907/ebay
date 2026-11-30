"""Weisse Schrift fuer dunkle Shirts, schwarze Schrift fuer das weisse Shirt.

Vorgabe des Betreibers (18.09.2026): Die Schrift ist immer weiss - nur auf dem
weissen Shirt ist sie schwarz. Das Bildmodell bekommt deshalb die Anweisung, den
Schriftzug reinweiss zu setzen (``SCHRIFTREGEL``), das Motiv aber ohne Weiss.
Fuer das weisse Shirt entsteht aus derselben Datei eine Fassung, in der alle
weissen Pixel dunkel sind. Es wird nichts neu erzeugt und nichts bezahlt.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

SCHRIFTREGEL = (
    "Der Schriftzug steht in kraeftiger, sehr gut lesbarer Druckschrift "
    "(serifenlose Blockschrift, Versalien, gleichmaessige Strichstaerke), "
    "keine Schreibschrift, keine Handschrift, keine Kalligrafie, keine "
    "verspielten Buchstaben. Die Buchstaben sind mindestens so hoch wie ein "
    "Zehntel der gesamten Bildhoehe - aus Armlaenge Entfernung klar lesbar, "
    "nicht nur eine feine Unterschrift. Die Schriftfarbe ist reines Weiss "
    "(#FFFFFF). Das kleine Motiv verwendet kein Weiss. "
    "Deutsche Umlaute und das Eszett werden exakt so gesetzt, wie sie im "
    "Schriftzug stehen: Ä, Ö, Ü, ä, ö, ü und ß - niemals als AE, OE, UE oder SS "
    "umschreiben, niemals die Punkte weglassen. "
    "Die Buchstaben stehen frei direkt auf dem Hintergrund: KEIN Kasten, keine "
    "gefuellte Flaeche, kein Banner, kein Schild, kein Etikett, keine Sprechblase "
    "und kein Rahmen hinter oder um den Text."
)

DUNKEL = (17, 17, 17)
#: Ab dieser Helligkeit (und darunter liegender Saettigung) gilt ein Pixel als "weiss".
_HELL = 200
_SAETTIGUNG = 40

#: Fund 14.11.2026: Der Tausch griff nur bei EXAKT "#FFFFFF"/"white" - "Sand"
#: (#D6C4A6, siehe ``mockup_plan.FARBEN``) und jede helle Printify-Variante ausser
#: "White" bekamen weiterhin die weisse Schrift und waren darauf schlecht lesbar.
#: Jetzt entscheidet die WAHRGENOMMENE HELLIGKEIT der Ware, nicht der Name.
HELLIGKEITS_SCHWELLE = 170

#: Namen heller Printify-Varianten, die KEINEN Hex-Wert mitliefern (nur den Titel,
#: siehe ``printify/factory.ist_weisse_variante``). Teilstring-Treffer, Gross-/
#: Kleinschreibung egal. Ergaenzen, sobald ein neuer Blueprint eine weitere helle
#: Farbe anbietet - lieber eine Zeile mehr hier als eine weisse Schrift auf Sand.
HELLE_FARBNAMEN: frozenset[str] = frozenset({
    "white", "natural", "sand", "cream", "ivory", "bone", "ash", "silver",
    "light grey", "light gray", "beige", "vanilla", "oatmeal", "stone", "weiß",
})


def _helligkeit(rgb: tuple[int, int, int]) -> float:
    """Wahrgenommene Helligkeit 0-255 (ITU-R BT.601)."""
    r, g, b = rgb
    return 0.299 * r + 0.587 * g + 0.114 * b


def ist_helle_farbe(hex_farbe: str, *, schwelle: int = HELLIGKEITS_SCHWELLE) -> bool:
    """Braucht diese Farbe die dunkle Schrift-Fassung? Nach Helligkeit, nicht nach Name."""
    h = (hex_farbe or "").lstrip("#")
    if len(h) != 6:
        return False
    try:
        rgb = tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return False
    return _helligkeit(rgb) >= schwelle


def ist_heller_farbname(name: str) -> bool:
    """Dasselbe fuer Varianten, von denen nur ein Name (kein Hex) vorliegt."""
    n = (name or "").strip().lower()
    return any(schluessel in n for schluessel in HELLE_FARBNAMEN)


def dunkle_fassung_pfad(quelle: Path) -> Path:
    return quelle.with_name(f"{quelle.stem}-schwarzschrift.png")


def dunkle_fassung(quelle: Path) -> Path:
    """Legt neben ``quelle`` die Fassung mit dunkler statt weisser Schrift ab.

    Aus der Quelle wird nichts veraendert. Liegt die Fassung schon und ist
    juenger als die Quelle, wird sie wiederverwendet.
    """
    ziel = dunkle_fassung_pfad(quelle)
    if ziel.is_file() and ziel.stat().st_mtime >= quelle.stat().st_mtime:
        return ziel
    with Image.open(quelle) as roh:
        rgba = np.array(roh.convert("RGBA"))
    rgb = rgba[..., :3].astype(np.int16)
    hell = rgb.min(axis=-1) >= _HELL
    blass = (rgb.max(axis=-1) - rgb.min(axis=-1)) <= _SAETTIGUNG
    weiss = hell & blass
    rgba[weiss, 0], rgba[weiss, 1], rgba[weiss, 2] = DUNKEL
    Image.fromarray(rgba, "RGBA").save(ziel, "PNG")
    return ziel


# --------------------------------------------------------------------------
# Fassung fuer helle Ware - nur die SCHRIFT wird umgefaerbt (uebernommen aus
# Druckhelden/dkaky, Stand 28.11.2026, dort „Fassung 3").
#
# ``dunkle_fassung`` oben faerbt JEDES weisse Pixel dunkel - auch die weissen
# Augen einer Katze. ``helle_ware_fassung`` trennt Schrift von Grafik: eine
# weisse Flaeche, die Farbe beruehrt, gehoert zur Grafik und bleibt weiss. Und
# sie tauscht die schwarze Kontur der Schrift gegen Weiss - sonst stuende dunkle
# Schrift auf dunkler Kontur und waere unsichtbar. Gebraucht vom Nachbau
# (``app/studio/radar/nachbau.py``); die bestehenden Wege nutzen weiter
# ``dunkle_fassung``.
# --------------------------------------------------------------------------

#: Stand der Umfaerbung, steht in jeder erzeugten Datei (PNG-Text).
FASSUNG = "3"
_MARKE = "druckhelden_fassung"
#: Mehr Saettigung (max - min), als Weiss haben darf: farbig - das ist Grafik.
_FARBIG = 40
#: Erst ab dieser Deckkraft verbindet ein Pixel Flaechen; ein Rest-Schleier verbindet nichts.
_DECKEND = 32
#: Auf dieser Kantenlaenge werden Schrift und Grafik getrennt - schnell, Luecken bleiben.
_TRENN_KANTE = 1000
#: Bis zu dieser Helligkeit gilt ein Pixel als "schwarz" (Umrandung, Schatten).
_SCHWARZ = 60
#: Ein Buchstabe ohne Kontur, der die Grafik streift: hoechstens so hoch (Anteil am Bild)
#: und mindestens so viel seines Randes grenzt an durchsichtigen Grund.
_BUCHSTABE_HOEHE = 0.3
_BUCHSTABE_FREI = 0.5


def _weiss_maske(rgba):
    rgb = rgba[..., :3].astype(np.int16)
    hell = rgb.min(axis=-1) >= _HELL
    blass = (rgb.max(axis=-1) - rgb.min(axis=-1)) <= _SAETTIGUNG
    return hell & blass


def _schrift_teile(rgba):
    """(Weiss der Schrift, Kontur der Schrift) - Masken in voller Bildgroesse.

    * Eine weisse Flaeche, die Farbe beruehrt, gehoert zur Grafik (Pfote, Wolle, Licht).
      Der Bauch eines Buchstabens beruehrt nur seine schwarze Kontur - auch dort, wo das
      Wort die Grafik streift.
    * Kontur der Schrift: Schwarz, das an Schrift-Weiss grenzt, und alles Schwarz, das daran
      haengt - aber nie Schwarz direkt an Farbe (Augen, Fellkontur).
    Ohne jede Farbe ist alles Schrift (reiner Spruch). Gerechnet wird verkleinert
    (Blockmaximum, damit keine Verbindung verloren geht) und wieder aufgeblasen.
    """
    import math

    import numpy as np

    h, w = rgba.shape[:2]
    alpha = rgba[..., 3]
    rgb = rgba[..., :3].astype(np.int16)
    sichtbar = alpha > 0
    deckend = alpha >= _DECKEND
    weiss = _weiss_maske(rgba) & sichtbar
    schwarz = (rgb.max(axis=-1) <= _SCHWARZ) & sichtbar
    farbig = deckend & ((rgb.max(axis=-1) - rgb.min(axis=-1)) > _FARBIG)
    if not farbig.any():
        return weiss, schwarz
    k = max(1, math.ceil(max(h, w) / _TRENN_KANTE))
    w_k = _block_max(weiss & deckend, k)
    s_k = _block_max(schwarz & deckend, k)
    # Farbige Spritzer und getoente Einzelpixel IN einem Buchstaben sind keine Grafik
    # (Motiv 38: Matsch auf „SPIELE", Motiv 50: das „E" in „GEH") - weg mit allem, was
    # schmaler als drei Bildpunkte ist (Oeffnen: schrumpfen, dann wieder wachsen).
    f_k = _block_max(farbig, k)
    f_k = _dehne(~_dehne(~f_k, 1), 1) & f_k
    d_k = _block_max(deckend, k)
    an_farbe = _verbunden(w_k & _dehne(f_k, 1), w_k)
    schrift_k = (w_k & ~an_farbe) | _freie_buchstaben(an_farbe, d_k)
    kontur_k = _verbunden(s_k & _dehne(schrift_k, 1), s_k & ~_dehne(f_k, 2))

    def gross(m):
        return np.repeat(np.repeat(m, k, axis=0), k, axis=1)[:h, :w]

    return weiss & gross(schrift_k), schwarz & gross(kontur_k)




def _freie_buchstaben(an_farbe, deckend):
    """Weisse Flaechen, die Farbe beruehren und trotzdem Schrift sind.

    Motiv 77: „REICH" ohne Kontur, die Buchstaben stehen auf den Katzenohren. Eine Pfote
    oder ein Fell ist von Kontur und Farbe umschlossen oder gross; ein Buchstabe ist
    klein und grenzt ueberwiegend an durchsichtigen Grund.
    """
    import numpy as np

    if not an_farbe.any():
        return an_farbe
    marke = _beschrifte(an_farbe)
    nummern = marke[an_farbe]
    aussen = an_farbe & _dehne(~an_farbe, 1)          # Rand: grenzt an etwas anderes
    frei = aussen & _dehne(~deckend, 1)               # ... und dort an durchsichtigen Grund
    rand_n = np.bincount(marke[aussen], minlength=marke.size)
    frei_n = np.bincount(marke[frei], minlength=marke.size)
    zeilen = np.nonzero(an_farbe)[0]
    oben = np.full(marke.size, an_farbe.shape[0]); unten = np.zeros(marke.size, dtype=int)
    np.minimum.at(oben, nummern, zeilen)
    np.maximum.at(unten, nummern, zeilen)
    hoehe = unten - oben + 1
    ist_buchstabe = ((frei_n >= _BUCHSTABE_FREI * np.maximum(rand_n, 1))
                     & (hoehe <= _BUCHSTABE_HOEHE * an_farbe.shape[0]) & (rand_n > 0))
    return an_farbe & ist_buchstabe[marke]


def _beschrifte(maske):
    """Jedem zusammenhaengenden Feld eine Nummer geben (kleinster Index, 4er-Nachbarschaft)."""
    import numpy as np

    leer = maske.size
    marke = np.where(maske, np.arange(maske.size).reshape(maske.shape), leer)
    while True:
        neu = marke.copy()
        neu[1:, :] = np.minimum(neu[1:, :], marke[:-1, :])
        neu[:-1, :] = np.minimum(neu[:-1, :], marke[1:, :])
        neu[:, 1:] = np.minimum(neu[:, 1:], marke[:, :-1])
        neu[:, :-1] = np.minimum(neu[:, :-1], marke[:, 1:])
        neu[~maske] = leer
        if np.array_equal(neu, marke):
            return np.where(maske, marke, 0)
        marke = neu


def _dehne(maske, schritte: int):
    """Maske um ``schritte`` Pixel wachsen lassen (4er-Nachbarschaft)."""
    feld = maske.copy()
    for _ in range(schritte):
        neu = feld.copy()
        neu[1:, :] |= feld[:-1, :]
        neu[:-1, :] |= feld[1:, :]
        neu[:, 1:] |= feld[:, :-1]
        neu[:, :-1] |= feld[:, 1:]
        feld = neu
    return feld


def _block_max(maske, k: int):
    import numpy as np

    if k == 1:
        return maske.copy()
    h, w = maske.shape
    hk, wk = -(-h // k), -(-w // k)
    voll = np.zeros((hk * k, wk * k), dtype=bool)
    voll[:h, :w] = maske
    return voll.reshape(hk, k, wk, k).any(axis=(1, 3))


def _verbunden(saat, maske):
    """Alles in ``maske``, was ueber ``maske`` mit ``saat`` zusammenhaengt (4er-Nachbarschaft)."""
    import numpy as np

    feld = saat & maske
    while True:
        neu = feld.copy()
        neu[1:, :] |= feld[:-1, :]
        neu[:-1, :] |= feld[1:, :]
        neu[:, 1:] |= feld[:, :-1]
        neu[:, :-1] |= feld[:, 1:]
        neu &= maske
        if np.array_equal(neu, feld):
            return feld
        feld = neu


def _speichern(rgba, ziel: Path) -> None:
    from PIL.PngImagePlugin import PngInfo

    info = PngInfo()
    info.add_text(_MARKE, FASSUNG)
    Image.fromarray(rgba, "RGBA").save(ziel, "PNG", pnginfo=info)


def helle_ware_fassung_pfad(quelle: Path) -> Path:
    return Path(quelle).with_name(f"{Path(quelle).stem}-hellware.png")


def helle_ware_fassung(quelle: Path) -> Path:
    """Fassung fuer helle Ware: Schrift-Weiss wird dunkel UND ihre schwarze Kontur weiss.

    Die Grafik behaelt ihre schwarzen Konturen und weissen Lichter. Nichts wird
    neu erzeugt, die Quelle bleibt unberuehrt.
    """
    quelle = Path(quelle)
    ziel = helle_ware_fassung_pfad(quelle)
    with Image.open(quelle) as roh:
        rgba = np.array(roh.convert("RGBA"))
    weiss, schwarz = _schrift_teile(rgba)
    rgba[weiss, 0], rgba[weiss, 1], rgba[weiss, 2] = DUNKEL
    rgba[schwarz, 0], rgba[schwarz, 1], rgba[schwarz, 2] = (255, 255, 255)
    _speichern(rgba, ziel)
    return ziel


def hat_weisse_schrift(quelle: Path) -> bool:
    """Traegt das Bild sichtbares Weiss? Ohne Weiss braucht helle Ware keine eigene Datei."""
    with Image.open(quelle) as roh:
        rgba = np.array(roh.convert("RGBA"))
    return bool((_weiss_maske(rgba) & (rgba[..., 3] > 0)).any())
