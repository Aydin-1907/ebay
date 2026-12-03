"""Nachbau: Spruch-Motive aus Radar-Funden als eigene Druckdatei - in Masse.

Uebernommen aus Druckhelden (dkaky, ``app/studio/nachbau.py``, Stand 28.11.2026),
dort entschieden vom Betreiber: „Mir gehts auch eher um die motive mit spruch. Die
lassen wir nach erstellen". Betreiber Medienwerk am 30.11.2026: „der gleiche
Gedankengang soll stattfinden. Die Analyse soll gleich sein und die Empfehlungen
sollen dann auf den Analysen basieren."

Der Weg, Stufe fuer Stufe:

1. **Analyse** - dieselbe Bildanalyse wie dort (``llm.beschreibe_motiv``): Wortlaut,
   Zeilen, Schrift, Stil, Aufbau, Thema, Figur. Gespeichert an der Idee
   (``radar/beschreibung.py``).
2. **Empfehlung** - aus den analysierten Funden die mit Spruch, ohne Figur/Serie,
   ohne Marken-/Lizenzbefund (``safety/marken_schutz``), je Spruch einmal, das
   staerkste Marktsignal zuerst.
3. **Spruch pruefen** - VOR der Erzeugung korrigiert eine KI offensichtliche
   Lesefehler („EESTE MAMA" -> „BESTE MAMA"). Unter 80 % Aehnlichkeit gilt die
   Korrektur als Umdichtung und wird verworfen.
4. **Erzeugen** - immer ueber ``generation.service.erzeuge``: Schutzfilter,
   Motivart-Pruefung und Kostenbremse laufen wie bei jedem Studio-Motiv.
5. **Nachlesen** - NACH der Erzeugung liest eine KI den Text im Bild Buchstabe
   fuer Buchstabe. Falsch -> neuer Versuch mit den falschen Woertern buchstabiert,
   hoechstens ``MAX_VERSUCHE``. Falscher Text wird archiviert, nie angeboten.
6. **Zwei Fassungen** - weisse Schrift fuer dunkle Ware, daraus ohne Kosten die
   Fassung fuer helle Ware (``schriftfarbe.helle_ware_fassung``).

Zwei Stufen der Aehnlichkeit (Standard ``frei``, dort nach dem Testpaket gewaehlt):

``mittel``  Nur die Beschreibung aus der Bildanalyse: die Idee wird uebernommen,
            die Zeichnung entsteht neu.
``frei``    Nur Spruch und Thema: eigene Bildidee, eigene Schrift, eigener Aufbau.

Die dritte Stufe des Originals (``nah``: das fremde Produktfoto als Bildvorlage)
ist bewusst NICHT uebernommen - sie baut die fremde Gestaltung nach, nicht nur
den Spruch. Die Wortlaut-Sperre aus ``umwandlung`` gilt hier nicht: der Nachbau
uebernimmt den Spruch absichtlich; geschuetzt wird ueber ``marken_schutz`` und den
Schutzfilter der Erzeugung.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from dataclasses import dataclass, replace
from datetime import datetime
from io import BytesIO
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.studio import kosten, service
from app.studio.models import MotivIdee, StudioDesign
from app.studio.radar import beschreibung as radar_beschreibung
from app.studio.safety import marken_schutz

logger = logging.getLogger("app.studio.radar.nachbau")

STUFEN = ("mittel", "frei")
STANDARD_STUFEN = ("frei",)
#: So oft wird eine Stufe hoechstens erzeugt, wenn der Text im Bild falsch ist.
#: Betreiber 30.11.2026: „Ich gebe dir aber maximal einen Versuch. Also es muss immer
#: für diese 4 bis 6 Cent klappen." Ein falsches Bild wird archiviert, nicht wiederholt.
MAX_VERSUCHE = 1
#: Laengere Sprueche treffen im ersten Versuch zu selten - sie werden gar nicht erst
#: empfohlen, statt Geld fuer ein Bild auszugeben, das danach im Archiv landet.
MAX_WOERTER = 8
MAX_ZEILEN = 4
#: Ab so vielen Buchstaben (oder mit Umlaut/ß) wird ein Wort im Prompt buchstabiert.
BUCHSTABIEREN_AB = 8
#: Wie aehnlich eine Spruch-Korrektur dem Gelesenen bleiben muss (0..1). Darunter hat
#: die Text-KI nicht korrigiert, sondern umgedichtet - dann gilt das Gelesene.
MIN_AEHNLICHKEIT = 0.8
#: Ab so vielen Vorkommen gilt ein Wort als Lautmalerei-Wiederholung („MI MI MI").
WIEDERHOLUNG_AB = 3
#: Hoechstens so viele Vorlagen je Lauf - ein Tippfehler soll keine 5000 Bilder bestellen.
MAX_JE_LAUF = 300

#: Aufgerundete Richtwerte fuer die Textaufrufe je Stueck (Bildanalyse mit dem
#: Standardmodell, Spruchpruefung, Nachlesen mit ``nachbau_lesemodell``). Der
#: Bildpreis kommt vom Anbieter selbst. Lieber zu hoch: die Vorschau soll eher
#: zu viel ansagen als zu wenig.
ANALYSE_USD = 0.002
PRUEFEN_USD = 0.001
LESEN_USD = 0.006

DRUCKREGEL = (
    "Ergebnis: eine druckfertige Druckdatei fuer den Textildruck - nur das Motiv, "
    "freigestellt, zentriert, mit sauberen, scharfen Kanten. Kein Kleidungsstueck, kein "
    "Stoff, keine Falten, keine Produktansicht, kein Mensch, keine Fotoszene, keine "
    "Schlagschatten. "
    "Farben: Aller Text ist reinweiss (#FFFFFF). Ist das Motiv einfarbig, ist alles "
    "reinweiss. Hat es mehrere Farben, bekommen die Bildteile kraeftige Farben - aber "
    "kein Weiss, kein Schwarz und keine sehr hellen Grautoene. Keine schwarzen "
    "Umrandungen, Schatten, Baender oder Flaechen hinter dem Text. Die Buchstaben "
    "stehen frei: kein Kasten, kein Banner, kein Schild, keine Sprechblase, kein Rahmen. "
    "Rechtschreibung: Jedes Wort steht Buchstabe fuer Buchstabe exakt so im Bild wie "
    "angegeben - kein Buchstabe vertauscht, keiner vergessen, keiner dazu. Deutsche "
    "Umlaute und das Eszett exakt: Ä, Ö, Ü, ä, ö, ü, ß - nie als AE, OE, UE oder SS."
)

#: Satzteile der Bildanalyse, die vom Foto erzaehlen statt vom Motiv.
_FOTOTEIL = re.compile(
    r"t[-\s]?shirt|shirt|hoodie|pullover|pulli|tasse|stoff|aermel|ärmel|kragen|"
    r"model|getragen|traegt|trägt|hintergrund|mockup|foto",
    flags=re.IGNORECASE,
)


class TextFehler(RuntimeError):
    """Der Text im Bild stimmt auch nach dem letzten Versuch nicht - nie anbieten."""


@dataclass(frozen=True)
class Vorlage:
    """Ein analysierter Radar-Fund mit Spruch, der nachgebaut werden darf."""

    idee_id: int
    titel: str
    zeilen: tuple[str, ...]
    lesung: dict
    bild_url: str
    signal: float | None = None
    #: Was die Bildanalyse las - nur gesetzt, wenn die Spruchpruefung korrigiert hat.
    zeilen_gelesen: tuple[str, ...] = ()

    @property
    def spruch(self) -> str:
        return " ".join(self.zeilen)

    def als_dict(self) -> dict:
        return {"idee_id": self.idee_id, "spruch": self.spruch, "zeilen": list(self.zeilen),
                "thema": str(self.lesung.get("thema") or ""), "signal": self.signal,
                "bild_url": self.bild_url}


# --------------------------------------------------------------------------
# Empfehlung: welche Funde taugen zum Nachbau?
# --------------------------------------------------------------------------

def _zeilen(text: Any) -> tuple[str, ...]:
    """„WENN DU KEINE\\n BESITZT" -> ("WENN DU KEINE", "BESITZT"); auch literales ``\\n``."""
    roh = str(text or "").replace("\\n", "\n")
    return tuple(z.strip() for z in roh.split("\n") if z.strip())


def hat_spruch(lesung: dict | None) -> bool:
    """Mindestens zwei Woerter Text - und keine Figur/Serie (das waere ein Fan-Artikel)."""
    d = lesung or {}
    if str(d.get("figur") or "").strip():
        return False
    return len(re.findall(r"[A-Za-zÄÖÜäöüß']{2,}", str(d.get("text_woertlich") or ""))) >= 2


def pruefe_idee(idee: MotivIdee) -> tuple[Vorlage | None, str]:
    """Die Vorlage zu einer Idee - oder (None, Grund), warum sie nicht taugt."""
    if not idee.bild_url:
        return None, "kein Produktfoto"
    lesung = radar_beschreibung.gelesen(idee)
    if not lesung:
        return None, "noch nicht analysiert"
    if lesung.get("sicher") is False:
        return None, "Analyse unsicher"
    if not hat_spruch(lesung):
        return None, "Figur/Serie" if str(lesung.get("figur") or "").strip() else "kein Spruch"
    zeilen = _zeilen(lesung.get("text_woertlich"))
    woerter = len(re.findall(r"\S+", " ".join(zeilen)))
    if woerter > MAX_WOERTER or len(zeilen) > MAX_ZEILEN:
        return None, f"Spruch zu lang für einen Versuch ({woerter} Wörter, {len(zeilen)} Zeilen)"
    befund = (marken_schutz.pruefe_text(" ".join(zeilen), idee.fremdtitel or "",
                                        str(lesung.get("motiv") or ""))
              or marken_schutz.aus_figur(lesung.get("figur")))
    if befund is not None:
        return None, f"Schutzrecht – {befund.text}"
    return Vorlage(idee_id=idee.id, titel=idee.fremdtitel or "", zeilen=zeilen,
                   lesung=lesung, bild_url=str(idee.bild_url), signal=idee.signal), ""


def schon_nachgebaut(db: Session) -> dict[int, bool]:
    """Ideen mit Nachbau -> ``True``, wenn mindestens ein Motiv brauchbar (nicht archiviert) ist.

    ``False`` heisst: es gab nur Fehlversuche (Text mehrfach falsch). Auch die kommen
    nicht von selbst noch einmal - jeder Versuch kostet -, aber sie werden als
    „Aktion erforderlich" gezaehlt statt still zu verschwinden (Eiserne Regel 2).
    """
    ids: dict[int, bool] = {}
    for meta, status in db.execute(select(StudioDesign.meta_json, StudioDesign.status)
                                   .where(StudioDesign.meta_json.like('%"nachbau"%'))):
        try:
            nb = json.loads(meta or "{}").get("nachbau") or {}
        except ValueError:
            continue
        if nb.get("idee_id"):
            n = int(nb["idee_id"])
            ids[n] = ids.get(n, False) or status != "archived"
    return ids


def _offene_ideen(db: Session, idee_ids: list[int] | None = None) -> list[MotivIdee]:
    abfrage = select(MotivIdee).where(MotivIdee.bild_url.is_not(None))
    if idee_ids:
        abfrage = abfrage.where(MotivIdee.id.in_(idee_ids))
    else:
        abfrage = abfrage.where(MotivIdee.status == "neu")
    ideen = list(db.scalars(abfrage))
    # Staerkstes Marktsignal zuerst, ohne Signal ans Ende (nicht als 0 werten).
    ideen.sort(key=lambda i: (i.signal is None, -(i.signal or 0.0), i.id))
    return ideen


def empfehlungen(db: Session, *, anzahl: int | None = None,
                 idee_ids: list[int] | None = None) -> dict:
    """Die Nachbau-Empfehlungen aus den Analysen - nur lesen, kostet nichts.

    Je Spruch hoechstens eine Vorlage (die mit dem staerksten Signal), schon
    nachgebaute Ideen nie. ``ausgeschlossen`` zaehlt, was warum nicht in Frage kam.
    """
    belegt = schon_nachgebaut(db)
    vorlagen: dict[str, Vorlage] = {}
    gruende: Counter[str] = Counter()
    ohne_analyse: list[int] = []
    for idee in _offene_ideen(db, idee_ids):
        if idee.id in belegt:
            gruende["schon nachgebaut" if belegt[idee.id]
                    else "Text mehrfach falsch (Aktion erforderlich)"] += 1
            continue
        vorlage, grund = pruefe_idee(idee)
        if vorlage is None:
            if grund == "noch nicht analysiert":
                ohne_analyse.append(idee.id)
            gruende[grund.split(" – ")[0]] += 1
            continue
        if vorlage.spruch.lower() in vorlagen:
            gruende["Spruch doppelt"] += 1
            continue
        vorlagen[vorlage.spruch.lower()] = vorlage
    # Die Obergrenze gilt IMMER - auch ohne ``anzahl``; sonst bestellte ein leeres
    # Feld bei unbegrenztem Budget jeden Fund.
    grenze = obergrenze(anzahl)
    return {"vorlagen": list(vorlagen.values())[:grenze], "ausgeschlossen": dict(gruende),
            "ohne_analyse": ohne_analyse}


def obergrenze(anzahl: int | None) -> int:
    """Wie viele Vorlagen ein Lauf hoechstens nimmt - nie mehr als ``MAX_JE_LAUF``."""
    return max(0, min(int(anzahl) if anzahl is not None else MAX_JE_LAUF, MAX_JE_LAUF))


def bilder_hoechstens(anzahl: int | None, *, bereit: int, ohne_analyse: int) -> int:
    """So viele Vorlagen kann ein Lauf MIT vorgeschalteter Analyse hoechstens erzeugen.

    Die Vorschau darf nicht nur die schon analysierten zaehlen: der Lauf analysiert
    erst nach und erzeugt dann auch aus den neu gefundenen Spruechen.
    """
    return min(obergrenze(anzahl), bereit + min(ohne_analyse, analyse_grenze(anzahl)))


def analyse_grenze(anzahl: int | None) -> int:
    """Wie viele Funde ein Lauf hoechstens analysiert (dreimal ``anzahl``: nicht jeder
    Fund traegt einen freien Spruch)."""
    return min(obergrenze(anzahl) * 3, MAX_JE_LAUF)


def kosten_vorschau(*, vorlagen: int, stufen: tuple[str, ...] = STANDARD_STUFEN,
                    zu_analysieren: int = 0, anbieter: str = "openai") -> dict:
    """Was ein Lauf kostet: mindestens (alles im ersten Versuch richtig) und hoechstens.

    Der Bildpreis kommt vom Anbieter (``geschaetzte_kosten``), die Textaufrufe sind
    aufgerundete Richtwerte. Ohne Kosten rechnet nur der Platzhalter-Anbieter.
    """
    from app.studio.generation import service as gen

    try:
        dienst = gen.waehle_anbieter(anbieter)
        bild = float(getattr(dienst, "geschaetzte_kosten", lambda: 0.0)())
    except ValueError:
        # Ohne Schluessel laesst sich der Anbieter nicht bauen - die Vorschau soll
        # trotzdem den Preis nennen, den die Kostenbremse spaeter ansetzt.
        from app.studio.generation import openai_provider

        if anbieter != "openai":
            raise
        dienst, bild = None, float(openai_provider._PREIS_USD["medium"])
    bilder = max(0, int(vorlagen)) * len(stufen)
    analyse = max(0, int(zu_analysieren)) * ANALYSE_USD
    pruefen = max(0, int(vorlagen)) * PRUEFEN_USD
    mindestens = analyse + pruefen + bilder * (bild + LESEN_USD)
    hoechstens = analyse + pruefen + bilder * MAX_VERSUCHE * (bild + LESEN_USD)
    return {"bild_usd": round(bild, 4), "bilder": bilder,
            "mindestens_usd": round(mindestens, 2), "hoechstens_usd": round(hoechstens, 2),
            "anbieter": getattr(dienst, "name", anbieter)}


# --------------------------------------------------------------------------
# Prompts
# --------------------------------------------------------------------------

def _ohne_fototeile(text: Any) -> str:
    """Satzteile ueber Shirt, Stoff, Model, Hintergrund weglassen - sonst zeichnet das
    Modell das Shirt mit und die Motivart-Pruefung haelt an."""
    teile = re.split(r"(?<=[.;,])\s+", str(text or "").strip())
    return " ".join(t for t in teile if t and not _FOTOTEIL.search(t)).strip(" ,;")


def _spruchblock(zeilen: tuple[str, ...]) -> str:
    """Der Wortlaut fuer den Prompt. Zeilen nur, wenn die Lesung welche kennt."""
    if len(zeilen) > 1:
        text = "; ".join(f"Zeile {i}: „{z}“" for i, z in enumerate(zeilen, 1))
    else:
        text = f"„{zeilen[0]}“" if zeilen else "„“"
    schwer = [w for w in dict.fromkeys(re.findall(r"[A-Za-zÄÖÜäöüß]+", " ".join(zeilen)))
              if len(w) >= BUCHSTABIEREN_AB or re.search(r"[ÄÖÜäöüß]", w)]
    buchstabiert = (" Schreibweise Buchstabe fuer Buchstabe: "
                    + "; ".join(f"„{w}“ = {'-'.join(w)}" for w in schwer) + ".") if schwer else ""
    return (f"Der Text des Motivs lautet woertlich - {text}. Massgeblich ist "
            "allein dieser Wortlaut: kein Wort dazu, keines weg, keine Uebersetzung."
            f"{buchstabiert} Die Schrift ist gut lesbar, jeder Buchstabe klar vom "
            "naechsten getrennt, nichts verdeckt oder angeschnitten.")


def prompt_fuer(vorlage: Vorlage, stufe: str) -> str:
    """Der Prompt einer Stufe. Die Druckregel kommt in ``erzeuge`` dazu."""
    if stufe not in STUFEN:
        raise ValueError(f"Unbekannte Stufe: {stufe}")
    lesung = vorlage.lesung
    spruch = _spruchblock(vorlage.zeilen)
    if stufe == "mittel":
        felder = [("Bild", lesung.get("motiv")), ("Textanordnung", lesung.get("text_anordnung")),
                  ("Schrift", lesung.get("schrift")), ("Stil", lesung.get("stil")),
                  ("Aufbau", lesung.get("komposition"))]
        text = " ".join(f"{name}: {_ohne_fototeile(wert).rstrip('.')}."
                        for name, wert in felder if _ohne_fototeile(wert))
        # Spruch ZUERST: was am Anfang steht, gewichtet das Bildmodell am staerksten.
        return (f"{spruch} Druckmotiv in eigener Umsetzung nach dieser Beschreibung - die "
                f"Idee uebernehmen, Linien und Details neu zeichnen. {text}")
    thema = _ohne_fototeile(lesung.get("thema"))
    zum_thema = f" zum Thema {thema}" if thema else ""
    return (f"Voellig eigenes Druckmotiv{zum_thema}. Eigene Bildidee, eigene Schrift, "
            "eigener Aufbau: ein starkes Typo-Design mit hoechstens einem passenden "
            f"Bildelement. {spruch}")


# --------------------------------------------------------------------------
# Text: vorher nachdenken, nachher nachlesen
# --------------------------------------------------------------------------

def _warte(coro):
    """Eine async-KI-Methode aus synchronem Code aufrufen (Router-Thread wie Skript)."""
    import asyncio
    import concurrent.futures

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with concurrent.futures.ThreadPoolExecutor(1) as ausfuehrer:
        return ausfuehrer.submit(asyncio.run, coro).result()


def _frage(llm: Any, methode: str, **argumente) -> dict:
    """Eine KI-Methode aufrufen - mit einem FRISCHEN Zugang, wenn keiner mitkommt.

    ``get_llm_client`` ist zwischengespeichert, sein async-Client haengt an der
    Ereignisschleife des ersten Aufrufs; ``_warte`` startet je Aufruf eine neue.
    Mit dem gespeicherten Zugang scheiterte dort jeder zweite Aufruf an „Event
    loop is closed" (Druckhelden, 27.11.2026).
    """
    if llm is None:
        from app.integrations import get_llm_client

        zugang, eigener = get_llm_client.__wrapped__(), True
    else:
        zugang, eigener = llm, False

    async def _lauf():
        try:
            return await getattr(zugang, methode)(**argumente)
        finally:
            if eigener:
                for name in ("_openai", "_anthropic"):
                    offen = getattr(zugang, name, None)
                    if offen is not None:
                        try:
                            await offen.close()
                        except Exception:  # noqa: BLE001 - Aufraeumen darf nie stoeren
                            pass

    return _warte(_lauf()) or {}


def buchstaben(text: Any) -> str:
    """Nur Buchstaben und Ziffern, gross - so wird Soll und Ist verglichen."""
    t = str(text or "").replace("ß", "SS").replace("ẞ", "SS").upper()
    return re.sub(r"[^0-9A-ZÄÖÜ]", "", t)


def _woerter(text: Any) -> list[str]:
    return [w for w in (buchstaben(t) for t in str(text or "").split()) if w]


def mit_geprueftem_spruch(vorlage: Vorlage, *, llm: Any = None) -> Vorlage:
    """VOR der Erzeugung Lesefehler im Spruch korrigieren lassen - vorsichtig.

    Eine Korrektur gilt nur, wenn sie dem Gelesenen aehnlich bleibt und keinen
    Markennamen hineinbringt - sonst bleibt der gelesene Wortlaut.
    """
    from difflib import SequenceMatcher

    antwort = _frage(llm, "pruefe_spruch", zeilen=list(vorlage.zeilen),
                     thema=str(vorlage.lesung.get("thema") or ""))
    neu = tuple(z.strip() for z in (antwort or {}).get("zeilen") or [] if str(z).strip())
    if not neu or antwort.get("fehler") or neu == vorlage.zeilen:
        return vorlage
    aehnlich = SequenceMatcher(None, buchstaben(vorlage.spruch),
                               buchstaben(" ".join(neu))).ratio()
    if aehnlich < MIN_AEHNLICHKEIT or marken_schutz.pruefe_text(" ".join(neu)):
        logger.info("Spruch-Korrektur verworfen (%.2f): %r -> %r", aehnlich, vorlage.spruch, neu)
        return vorlage
    logger.info("Spruch korrigiert: %r -> %r (%s)", vorlage.spruch, neu, antwort.get("grund"))
    return replace(vorlage, zeilen=neu, zeilen_gelesen=vorlage.zeilen)


def _lesbar_auf_grau(bild: Any) -> str:
    """Motiv auf Mittelgrau als data:-Adresse - auf Weiss waere die weisse Schrift
    unsichtbar, auf Schwarz die schwarzen Teile."""
    import base64

    from PIL import Image

    grund = Image.new("RGBA", bild.size, (96, 96, 96, 255))
    grund.alpha_composite(bild.convert("RGBA"))
    puffer = BytesIO()
    grund.convert("RGB").save(puffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(puffer.getvalue()).decode("ascii")


def nur_wiederholung_anders(soll: Any, ist: Any) -> bool:
    """Weicht der gelesene Text NUR in der Zahl einer Lautmalerei-Wiederholung ab?

    Die Lese-KI verzaehlt sich bei „MI MI MI" (Druckhelden 28.11.2026: 4 von 11
    verworfenen Motiven waren Fehlalarme). Jedes andere Wort muss stimmen.
    """
    soll_w, ist_w = _woerter(soll), _woerter(ist)
    haeufig = {w for w, n in Counter(soll_w).items() if n >= WIEDERHOLUNG_AB}
    if not haeufig:
        return False

    def _ohne_wiederholung(woerter: list[str]) -> list[str]:
        raus: list[str] = []
        for w in woerter:
            if not (raus and w == raus[-1] and w in haeufig):
                raus.append(w)
        return raus

    return _ohne_wiederholung(soll_w) == _ohne_wiederholung(ist_w)


def pruefe_bildtext(bild: Any, vorlage: Vorlage, *, llm: Any = None) -> dict:
    """NACH der Erzeugung: steht im Bild genau der Spruch?

    ``ok`` ist True (stimmt), False (falsch) oder None (nicht pruefbar - dann ist
    das Motiv ungeprueft, nicht richtig).
    """
    antwort = _frage(llm, "lies_motivtext", bild_uri=_lesbar_auf_grau(bild))
    if antwort.get("fehler"):
        return {"ok": None, "fehler": str(antwort["fehler"])[:200], "soll": vorlage.spruch}
    gelesen = str(antwort.get("text") or "").replace("\\n", "\n")
    if buchstaben(gelesen) == buchstaben(vorlage.spruch):
        return {"ok": True, "gelesen": gelesen, "soll": vorlage.spruch}
    if nur_wiederholung_anders(vorlage.spruch, gelesen):
        return {"ok": True, "gelesen": gelesen, "soll": vorlage.spruch,
                "wiederholung_abweichend": True}
    return {"ok": False, "gelesen": gelesen, "soll": vorlage.spruch}


def fehlerhinweis(vorlage: Vorlage, gelesen: Any) -> str:
    """Zusatz fuer den Neuversuch: WELCHES Wort war falsch - Buchstabe fuer Buchstabe."""
    ist = set(_woerter(gelesen))
    falsch = [w for w in dict.fromkeys(_woerter(vorlage.spruch)) if w not in ist]
    if falsch:
        buchstabiert = "; ".join(f"„{w}“ = {'-'.join(w)}" for w in falsch[:6])
        return (f" ACHTUNG: Ein frueherer Versuch hat diese Woerter falsch geschrieben: "
                f"{buchstabiert}. Schreibe sie genau so, Buchstabe fuer Buchstabe.")
    return (f" ACHTUNG: Ein frueherer Versuch hatte zu viele oder zu wenige Woerter. "
            f"Der Text hat genau {len(_woerter(vorlage.spruch))} Woerter - nicht mehr, "
            "nicht weniger.")


def transparent_anteil(bild: Any) -> float:
    """Anteil der vollstaendig durchsichtigen Pixel (0..1) - dem Auge nicht glauben."""
    werte = bild.convert("RGBA").getchannel("A").histogram()
    return round(werte[0] / max(1, sum(werte)), 3)


# --------------------------------------------------------------------------
# Erzeugen
# --------------------------------------------------------------------------

def _speichere(bild: Any, bildordner: Path, stufe: str, spruch: str) -> Path:
    ordner = Path(bildordner)
    ordner.mkdir(parents=True, exist_ok=True)
    sauber = re.sub(r"[^a-z0-9]+", "-", spruch.lower()).strip("-")[:40] or "spruch"
    ziel = ordner / f"{datetime.now():%Y%m%d-%H%M%S-%f}-nachbau-{stufe}-{sauber}.png"
    bild.save(ziel, "PNG")
    return ziel


def _ablegen(db: Session, vorlage: Vorlage, stufe: str, ergebnis: Any, prompt: str,
             bildordner: Path, textpruefung: dict) -> StudioDesign:
    """Bild + Fassung fuer helle Ware ablegen und als Motiv speichern."""
    from app.studio.postprocess import schriftfarbe

    bild = ergebnis.bild.image
    pfad = _speichere(bild, bildordner, stufe, vorlage.spruch)
    fassungen = {"weisse_schrift": f"/studio/bilder/{pfad.name}"}
    try:
        fassungen["dunkle_schrift"] = f"/studio/bilder/{schriftfarbe.helle_ware_fassung(pfad).name}"
    except Exception as exc:  # noqa: BLE001 - das bezahlte Motiv bleibt, nur die Fassung fehlt
        logger.warning("Hell-Fassung fuer %s gescheitert: %s", pfad.name, exc)
        fassungen["fehler"] = str(exc)[:200]
    meta = {
        "nachbau": {"stufe": stufe, "idee_id": vorlage.idee_id, "spruch": list(vorlage.zeilen),
                    "spruch_gelesen": list(vorlage.zeilen_gelesen or vorlage.zeilen),
                    "vorlage_bild": vorlage.bild_url, "signal": vorlage.signal},
        "radar": {"idee_id": vorlage.idee_id, "thema": vorlage.lesung.get("thema"),
                  "beschreibung": vorlage.lesung},
        "prompt": prompt,
        "fassungen": fassungen,
        "transparent_anteil": transparent_anteil(bild),
        "kosten_usd": ergebnis.kosten_usd,
        "textpruefung": textpruefung,
    }
    titel = f"Nachbau {stufe}: {vorlage.spruch}"
    if textpruefung.get("ok") is False:
        titel = f"Textfehler · {titel}"
    elif textpruefung.get("ok") is None:
        # Nicht pruefbar ist nicht richtig: sichtbar kennzeichnen, selbst nachlesen.
        titel = f"Text ungeprüft · {titel}"
    design = service.create_design(
        db, title=titel[:255], source=ergebnis.bild.provider,
        image_url=f"/studio/bilder/{pfad.name}", meta_json=json.dumps(meta, ensure_ascii=False))
    if textpruefung.get("ok") is False:
        # Falscher Text wird nie angeboten - archiviert, nicht geloescht (Eiserne Regel 2).
        design = service.set_design_status(db, design_id=design.id, status="archived")
    return design


def baue_stufe(db: Session, vorlage: Vorlage, stufe: str, *, bildordner: Path,
               anbieter: str = "openai", llm: Any = None,
               versuche: int = MAX_VERSUCHE) -> StudioDesign:
    """Eine Stufe erzeugen und den Text im Bild nachlesen - bis zu ``versuche`` mal.

    Stimmt der Text, ist das Motiv ein Entwurf. Stimmt er nach dem letzten Versuch
    nicht, liegen alle Versuche archiviert da und ``TextFehler`` geht nach oben.
    ``BudgetErschoepft`` und ``MotivGesperrt`` ebenfalls.
    """
    from app.studio.generation import service as gen

    prompt = prompt_fuer(vorlage, stufe)
    pruefung: dict = {}
    hinweis = ""
    for versuch in range(1, max(1, versuche) + 1):
        text = prompt + hinweis
        ergebnis = gen.erzeuge(db, prompt=text, anbieter=anbieter, druckregel=DRUCKREGEL)
        # Ab hier ist bezahlt: was jetzt scheitert, darf das Bild nicht mitnehmen.
        try:
            gelesen = pruefe_bildtext(ergebnis.bild.image, vorlage, llm=llm)
        except Exception as exc:  # noqa: BLE001 - nicht pruefbar ist nicht falsch
            logger.warning("Textkontrolle Idee %s gescheitert: %s", vorlage.idee_id, exc)
            gelesen = {"ok": None, "fehler": str(exc)[:200], "soll": vorlage.spruch}
        pruefung = {**gelesen, "versuch": versuch}
        design = _ablegen(db, vorlage, stufe, ergebnis, text, bildordner, pruefung)
        if pruefung["ok"] is not False:
            return design
        logger.info("Textfehler Idee %s/%s Versuch %s: %r", vorlage.idee_id, stufe, versuch,
                    pruefung.get("gelesen"))
        hinweis = fehlerhinweis(vorlage, pruefung.get("gelesen"))
    raise TextFehler(f"Text nach {max(1, versuche)} Versuchen falsch - gelesen: "
                     f"{pruefung.get('gelesen')!r}")


def baue_nach(db: Session, vorlage: Vorlage, *, bildordner: Path,
              stufen: tuple[str, ...] = STANDARD_STUFEN, anbieter: str = "openai",
              llm: Any = None, versuche: int = MAX_VERSUCHE) -> dict:
    """Spruch pruefen, dann alle gewuenschten Stufen. Ein Fehler kostet nur seine Stufe.

    Leeres Budget bricht ab (``BudgetErschoepft`` geht nach oben); ein gesperrter
    Spruch beendet die Vorlage, denn jede Stufe traegt denselben Text. Gelingt
    mindestens eine Stufe, haengt das erste Motiv an der Idee und sie gilt als
    uebernommen.
    """
    from app.studio.generation import service as gen

    vorlage = mit_geprueftem_spruch(vorlage, llm=llm)
    fertig: dict[str, int] = {}
    fehler: dict[str, str] = {}
    ungeprueft = 0
    budget: kosten.BudgetErschoepft | None = None
    for stufe in stufen:
        try:
            design = baue_stufe(db, vorlage, stufe, bildordner=bildordner, anbieter=anbieter,
                                llm=llm, versuche=versuche)
        except kosten.BudgetErschoepft as exc:
            budget = exc      # erst das Fertige festhalten, dann melden
            break
        except gen.MotivGesperrt as exc:
            fehler[stufe] = f"gesperrt: {exc}"
            break
        except Exception as exc:  # noqa: BLE001 - eine Stufe darf die anderen nicht stoppen
            db.rollback()     # eine kaputte Sitzung riss sonst jede Folgestufe mit
            logger.warning("Nachbau Idee %s/%s fehlgeschlagen: %s", vorlage.idee_id, stufe, exc)
            fehler[stufe] = str(exc)[:300]
            continue
        fertig[stufe] = design.id
        ungeprueft += design.title.startswith("Text ungeprüft")
    _vermerke(db, vorlage.idee_id, fertig, fehler)
    ergebnis = {"idee_id": vorlage.idee_id, "spruch": vorlage.spruch,
                "korrigiert_von": " ".join(vorlage.zeilen_gelesen) or None,
                "designs": fertig, "fehler": fehler, "ungeprueft": ungeprueft}
    if budget is not None:
        budget.teilergebnis = ergebnis
        raise budget
    return ergebnis


def _vermerke(db: Session, idee_id: int, fertig: dict[str, int], fehler: dict[str, str]) -> None:
    """Ergebnis an der Idee festhalten: uebernommen - oder sichtbar „Aktion erforderlich"."""
    idee = db.get(MotivIdee, idee_id)
    if idee is None:
        return
    if fertig:
        idee.design_id = idee.design_id or next(iter(fertig.values()))
        idee.status = "uebernommen"
    elif fehler:
        idee.notiz = (f"Nachbau gescheitert ({datetime.now():%d.%m.%Y}) – Aktion erforderlich: "
                      + "; ".join(f"{s}: {t}" for s, t in fehler.items()))[:2000]
    else:
        return
    db.commit()


def analysiere(db: Session, idee_ids: list[int], *, llm: Any = None) -> dict:
    """Die Bildanalyse fuer noch nicht analysierte Funde nachholen (Stufe 1)."""
    ideen = [i for i in (db.get(MotivIdee, n) for n in idee_ids) if i is not None]
    if not ideen:
        return {"versucht": 0, "beschrieben": 0, "ohne_bild": 0, "fehler": []}
    if llm is None:
        from app.integrations import get_llm_client

        llm = get_llm_client.__wrapped__()
    return _warte(radar_beschreibung.beschreibe_alle(db, ideen, hoechstens=len(ideen), llm=llm))


# --------------------------------------------------------------------------
# Sammellauf im Hintergrund - hunderte Motive brauchen Stunden, keine Anfrage.
# --------------------------------------------------------------------------

_SPERRE = threading.Lock()
_STAND: dict[str, Any] = {"laeuft": False}


def stand() -> dict:
    """Der Stand des letzten Sammellaufs (Kopie)."""
    with _SPERRE:
        return json.loads(json.dumps(_STAND, default=str))


def _setze(**werte: Any) -> None:
    with _SPERRE:
        _STAND.update(werte)


#: So viele Motive hintereinander ohne pruefbaren Text, dann haelt der Lauf an: die
#: Textkontrolle ist dann ausgefallen (Modellname, Rate-Limit), und ohne sie waere
#: der Schutz vor falschem Text still ausser Kraft.
UNGEPRUEFT_STOPP = 3
#: Analyse in Bloecken - dazwischen wird auf „Anhalten" geachtet.
ANALYSE_BLOCK = 10


def _abbrechen_gewuenscht() -> bool:
    with _SPERRE:
        return bool(_STAND.get("abbrechen"))


def _zaehle(ergebnis: dict) -> int:
    """Ein Vorlagen-Ergebnis in den Stand buchen; liefert die ungeprueften Motive."""
    with _SPERRE:
        _STAND["fertig"] += len(ergebnis["designs"])
        _STAND["ungeprueft"] += ergebnis.get("ungeprueft", 0)
        if ergebnis["fehler"]:
            _STAND["fehler"].append({"idee_id": ergebnis["idee_id"],
                                     "spruch": ergebnis["spruch"],
                                     "fehler": ergebnis["fehler"]})
    return ergebnis.get("ungeprueft", 0)


def _analysiere_in_bloecken(db: Session, offen: list[int], llm: Any) -> bool:
    """Stufe 1 fuer den Lauf. False, wenn unterwegs angehalten wurde."""
    _setze(phase="analyse", analyse_offen=len(offen),
           analyse={"versucht": 0, "beschrieben": 0, "ohne_bild": 0, "fehler": []})
    for start in range(0, len(offen), ANALYSE_BLOCK):
        if _abbrechen_gewuenscht():
            return False
        teil = analysiere(db, offen[start:start + ANALYSE_BLOCK], llm=llm)
        with _SPERRE:
            summe = _STAND["analyse"]
            for k in ("versucht", "beschrieben", "ohne_bild"):
                summe[k] += teil.get(k, 0)
            summe["fehler"].extend(teil.get("fehler", [])[:20])
    return True


def _sammellauf(sitzung: Callable[[], Session], *, idee_ids: list[int] | None,
                anzahl: int | None, stufen: tuple[str, ...], anbieter: str,
                bildordner: Path, analysieren: bool, llm: Any) -> None:
    db = sitzung()
    try:
        if analysieren:
            offen = empfehlungen(db, idee_ids=idee_ids)["ohne_analyse"][:analyse_grenze(anzahl)]
            if not _analysiere_in_bloecken(db, offen, llm):
                _setze(phase="abgebrochen")
                return
        vorlagen = empfehlungen(db, anzahl=anzahl, idee_ids=idee_ids)["vorlagen"]
        _setze(phase="erzeugen", gesamt=len(vorlagen), erledigt=0)
        ohne_pruefung_in_folge = 0
        for nr, vorlage in enumerate(vorlagen, 1):
            if _abbrechen_gewuenscht():
                _setze(phase="abgebrochen")
                break
            _setze(aktuell=vorlage.spruch)
            try:
                ergebnis = baue_nach(db, vorlage, bildordner=bildordner, stufen=stufen,
                                     anbieter=anbieter, llm=llm)
            except kosten.BudgetErschoepft as exc:
                teil = getattr(exc, "teilergebnis", None)
                if teil:
                    _zaehle(teil)
                _setze(phase="budget erschoepft", meldung=str(exc), erledigt=nr)
                break
            ungeprueft = _zaehle(ergebnis)
            _setze(erledigt=nr)
            ohne_pruefung_in_folge = (ohne_pruefung_in_folge + 1
                                      if ergebnis["designs"] and ungeprueft == len(ergebnis["designs"])
                                      else 0)
            if ohne_pruefung_in_folge >= UNGEPRUEFT_STOPP:
                _setze(phase="angehalten",
                       meldung=f"{UNGEPRUEFT_STOPP} Motive in Folge ohne Textkontrolle - "
                               "die Lese-KI antwortet nicht. Erst pruefen, dann weiter.")
                break
        else:
            _setze(phase="fertig")
    except Exception as exc:  # noqa: BLE001 - der Lauf meldet, statt still zu sterben
        logger.exception("Nachbau-Sammellauf abgebrochen")
        _setze(phase="fehler", meldung=str(exc)[:300])
    finally:
        db.close()
        _setze(laeuft=False, aktuell=None, ende=datetime.now().isoformat(timespec="seconds"))


def starte(sitzung: Callable[[], Session], *, idee_ids: list[int] | None = None,
           anzahl: int | None = None, stufen: tuple[str, ...] = STANDARD_STUFEN,
           anbieter: str = "openai", bildordner: Path, analysieren: bool = True,
           llm: Any = None, im_hintergrund: bool = True) -> dict:
    """Einen Sammellauf starten - nur einer zur Zeit. Gibt den Anfangsstand zurueck."""
    unbekannt = [s for s in stufen if s not in STUFEN]
    if unbekannt or not stufen:
        raise ValueError(f"Unbekannte Stufe: {', '.join(unbekannt) or '(keine)'}")
    with _SPERRE:
        if _STAND.get("laeuft"):
            raise RuntimeError("Es laeuft schon ein Nachbau.")
        _STAND.clear()
        _STAND.update(laeuft=True, phase="start", gesamt=0, erledigt=0, fertig=0, fehler=[],
                      ungeprueft=0, stufen=list(stufen), beginn=datetime.now().isoformat(timespec="seconds"))
    argumente = dict(idee_ids=idee_ids, anzahl=anzahl, stufen=tuple(stufen), anbieter=anbieter,
                     bildordner=Path(bildordner), analysieren=analysieren, llm=llm)
    if im_hintergrund:
        try:
            threading.Thread(target=_sammellauf, args=(sitzung,), kwargs=argumente,
                             name="nachbau", daemon=True).start()
        except RuntimeError as exc:
            _setze(laeuft=False, phase="fehler", meldung=str(exc)[:300])
            raise
    else:
        _sammellauf(sitzung, **argumente)
    return stand()


def abbrechen() -> dict:
    """Den laufenden Sammellauf nach dem aktuellen Motiv anhalten."""
    _setze(abbrechen=True)
    return stand()
