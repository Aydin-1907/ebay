"""Titel und Beschreibung der Studio-Angebote - nach dem Regelwerk von Druckhelden.

Uebernommen aus Druckhelden (dkaky): ``app/integrations/llm.py`` (_LISTING_SYSTEM),
``app/services/titelvielfalt.py``, ``app/services/zielgruppe.py``,
``app/services/anreicherung_text.py`` und ``app/services/versand_hinweis.py``, Stand
28.11.2026. Betreiber Medienwerk am 30.11.2026: „übertrag das für mich bitte auch in
demselben Stil, also dass es Variationen in den Titeln gibt ... und auch eine dynamische
Produktbeschreibung mit den unterschiedlichen Absätzen ... Das Einzige, was du bei der
Beschreibung bei mir weglassen kannst, ist der Hinweis auf die Kleinunternehmerregel."

TITEL - die Regeln dort, in dieser Rangfolge:

1. **Zielgruppe zuerst**: richtet sich der Spruch an Oma, Papa, Chef ... (der ADRESSAT, nicht
   ein Objekt wie „ich habe eine Tochter"), beginnt der Titel mit ihr. Vier Vorlagen
   rotieren („Oma Spruch T-Shirt Witzig ...", „Vater T-Shirt Für Väter Mit Spruch ...",
   „Opa T-Shirt Lustig ... Geschenk Für Opa", „Chef T-Shirt Mit Aufdruck ..."). Beginnt der
   Spruch selbst mit der Gruppe („Bester Chef der Welt"), steht der Spruch vorn.
2. **Spruch zuerst**: jedes Shirt mit Spruch beginnt mit dem GANZEN Spruch (bis 55 Zeichen),
   danach die Ware; das Ende rotiert („T-Shirt", „Print T-Shirt", „T-Shirt Mit Spruch").
3. **Ohne Spruch** rotiert die Form: Produkt zuerst, „Print ...", „Bedrucktes ...", Motiv
   zuerst, „<Motiv> Motiv T-Shirt".

Die Form haengt fest am Angebot (Motiv-Nummer + Produkt): dasselbe Angebot bekommt immer
denselben Titel, verschiedene Angebote bekommen verschiedene. Title Case statt Versalien,
Spruch nur auf Deutsch oder Englisch, „Witzig/Lustig" nur MIT Spruch, Kinderware bekommt
keine Eltern-Vorlage, nichts wird doppelt, nie ueber 80 Zeichen.

BESCHREIBUNG - Bloecke mit Emoji-Kopf, je 1 bis 2 Saetze oder eine Liste mit „• ":
Einstieg (drei kurze Aussagen), Motiv, Material & Qualitaet, Farben & Groessen, Druck,
Anlass & Zielgruppe, Vielseitig einsetzbar, Pflegehinweis, Lieferumfang, Fusszeile (Versand,
Fragen). Koepfe und Einstieg rotieren mit derselben Zahl wie der Titel. Der § 19-Satz
entfaellt - Medienwerk ist regelbesteuert, der Preis nennt die MwSt.
"""
from __future__ import annotations

import html
import re
import zlib
from dataclasses import dataclass
from typing import Any, Iterable

TITEL_MAX = 80
#: Bis zu dieser Laenge steht ein Spruch GANZ vorn (Regelwerk: „bis etwa 55 Zeichen").
SPRUCH_VORN_MAX = 55
#: Der Adressat steht im Kopf des Spruchs; ein spaetes Wort ist meist die Pointe.
ZIELGRUPPE_IM_KOPF = 8

# --------------------------------------------------------------------------
# Rotation
# --------------------------------------------------------------------------
TITELFORMEN = ("produkt_zuerst", "print", "bedruckt", "motiv_zuerst", "motiv_worte")
#: Enden hinter dem Spruch: (vor der Ware, hinter der Ware).
SPRUCH_ENDEN: tuple[tuple[tuple[str, ...], tuple[str, ...]], ...] = (
    ((), ()),                       # „Ich Bin In Rente T-Shirt ..."
    (("Print",), ()),               # „Ich Bin In Rente Print T-Shirt ..."
    ((), ("Mit", "Spruch")),        # „Ich Bin In Rente T-Shirt Mit Spruch ..."
)
ZG_VORLAGEN = ("spruch_witzig", "fuer_mit_spruch", "lustig_geschenk", "mit_aufdruck")
STIMMUNG = ("Witzig", "Lustig", "Fun")


def rotationszahl(design_id: Any, produkt_key: str) -> int:
    """Feste Zahl je Angebot - dasselbe Motiv als T-Shirt und als Hoodie sieht verschieden aus."""
    return zlib.crc32(f"{design_id}:{produkt_key}".encode("utf-8"))


# --------------------------------------------------------------------------
# Zielgruppe im Spruch
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Zielgruppe:
    name: str                   # so beginnt der Titel: „Opa"
    fuer: str | None            # Mehrzahl hinter „Für" - None, wo sie nicht klingt
    woerter: frozenset[str]     # Formen, die die Gruppe schon nennen


#: (Name im Titel, Mehrzahl, Woerter auf dem Shirt) - nur GANZE Woerter: „Opa" steckt nicht
#: in „Europa", ein „Chefkoch" ist kein Chef. Englische Woerter (Dad, Mom) bewusst nicht.
_GRUPPEN = (
    ("Oma", "Omas", ("oma", "omas", "omi", "omis")),
    ("Opa", "Opas", ("opa", "opas", "opi", "opis")),
    ("Papa", "Väter", ("papa", "papi", "vati")),
    ("Vater", "Väter", ("vater", "väter")),
    ("Mama", "Mütter", ("mama", "mami", "mutti")),
    ("Mutter", "Mütter", ("mutter", "mütter")),
    ("Chef", "Chefs", ("chef", "chefs")),
    ("Chefin", "Chefinnen", ("chefin", "chefinnen")),
    ("Kollege", "Kollegen", ("kollege", "kollegen")),
    ("Kollegin", "Kolleginnen", ("kollegin", "kolleginnen")),
    ("Bruder", "Brüder", ("bruder", "brüder")),
    ("Schwester", "Schwestern", ("schwester", "schwestern")),
    ("Sohn", "Söhne", ("sohn", "söhne")),
    ("Tochter", "Töchter", ("tochter", "töchter")),
    ("Onkel", None, ("onkel",)),
    ("Tante", "Tanten", ("tante", "tanten")),
    ("Enkel", None, ("enkel",)),
    ("Enkelin", "Enkelinnen", ("enkelin", "enkelinnen")),
    ("Patenonkel", None, ("patenonkel",)),
    ("Patentante", "Patentanten", ("patentante", "patentanten")),
    ("Ehemann", "Ehemänner", ("ehemann", "ehemänner")),
    ("Ehefrau", "Ehefrauen", ("ehefrau", "ehefrauen")),
    ("Lehrer", None, ("lehrer",)),
    ("Lehrerin", "Lehrerinnen", ("lehrerin", "lehrerinnen")),
    ("Rentner", None, ("rentner", "rente", "ruhestand")),
    ("Rentnerin", "Rentnerinnen", ("rentnerin", "rentnerinnen")),
)
_WORT_ZU_GRUPPE = {w: (name, fuer) for name, fuer, ws in _GRUPPEN for w in ws}
_GRUPPEN_WOERTER = {name: frozenset((*ws, name.lower(), (fuer or "").lower())) - {""}
                    for name, fuer, ws in _GRUPPEN}
#: Ein Beiwort davor macht das Wort zur Anrede: „Bester Chef", „Meine Oma".
_ANREDE = frozenset({"bester", "beste", "bestes", "liebster", "liebste", "mein", "meine", "stolzer",
                     "stolze", "super", "coolster", "coolste", "weltbester", "weltbeste"})
#: Steht eins davon in den drei Woertern davor, ist die Gruppe OBJEKT, nicht Adressat
#: („ich habe eine Tochter", „nicht in Rente").
_OBJEKT_DAVOR = frozenset({"habe", "hab", "hat", "haben", "eine", "einen", "einer", "keine",
                           "kein", "nicht", "ohne", "meiner", "meinem", "meinen"})
_NUR_ALS_ANREDE = frozenset({"chef", "chefs", "chefin", "chefinnen"})
_GENITIV_DANACH = frozenset({"meines", "deines", "seines", "ihres", "unseres", "eures", "des"})
_FESTE_WENDUNG = frozenset({("mutter", "natur"), ("mutter", "erde"), ("onkel", "sam")})


def _token(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-zäöüß0-9']+", (text or "").lower()) if t]


def zielgruppe_im_spruch(spruch: str | None) -> Zielgruppe | None:
    """Der ADRESSAT des Spruchs - oder None."""
    tok = _token(spruch or "")
    for i, t in enumerate(tok[:ZIELGRUPPE_IM_KOPF]):
        if t not in _WORT_ZU_GRUPPE:
            continue
        davor = tok[max(0, i - 3):i]
        if any(w in _OBJEKT_DAVOR for w in davor):
            continue
        if t in _NUR_ALS_ANREDE and not (i == 0 or tok[i - 1] in _ANREDE):
            continue
        if i + 1 < len(tok) and (tok[i + 1] in _GENITIV_DANACH or (t, tok[i + 1]) in _FESTE_WENDUNG):
            continue
        name, fuer = _WORT_ZU_GRUPPE[t]
        return Zielgruppe(name, fuer, _GRUPPEN_WOERTER[name])
    return None


def spruch_beginnt_mit(spruch: str, zg: Zielgruppe) -> bool:
    tok = _token(spruch)
    return bool(tok) and (tok[0] in zg.woerter or (len(tok) > 1 and tok[0] in _ANREDE
                                                    and tok[1] in zg.woerter))


# --------------------------------------------------------------------------
# Schreibweise
# --------------------------------------------------------------------------
def _wortfall(wort: str) -> str:
    """„KAFFEE" -> „Kaffee", „T-SHIRT" -> „T-Shirt", „ICH'S" -> „Ich's"; Ziffern bleiben."""
    def teil(t: str) -> str:
        if not t or any(c.isdigit() for c in t):
            return t
        return t[:1].upper() + t[1:].lower()
    return "-".join(teil(t) for t in wort.split("-"))


def title_case(text: str) -> str:
    """Kein Titel in Versalien (Regelwerk 03.09.2026) - erster Buchstabe gross, Rest klein."""
    return " ".join(_wortfall(w) for w in (text or "").split())


def _kern(wort: str) -> str:
    return re.sub(r"[^\wäöüß%]", "", wort.lower())


# --------------------------------------------------------------------------
# Titel
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class TitelStoff:
    """Was ein Titel braucht - alles schon gesaeubert."""

    wort: str                       # die Ware: „T-Shirt", „Hoodie", „Tasse"
    geschlecht: str                 # n | m | f - fuer „Bedrucktes/Bedruckter/Bedruckte"
    spruch: str = ""                # leer: kein Spruch (oder nicht deutsch/englisch)
    kern: str = ""                  # Motiv/Themenwort fuer Formen ohne Spruch
    anlaesse: tuple[str, ...] = ()  # Zielgruppe/Anlass-Begriffe, schon nach Suchwert sortiert
    fueller: tuple[str, ...] = ()   # Standardbegriffe zum Auffuellen
    kinder: bool = False
    textil: bool = True


_BEDRUCKT = {"n": "Bedrucktes", "m": "Bedruckter", "f": "Bedruckte"}


def _fuelle(basis: list[str], kandidaten: Iterable[str], limit: int = TITEL_MAX) -> str:
    """Begriffe anhaengen, solange sie passen und kein Wort doppelt wird."""
    titel_ = " ".join(w for w in basis if w).strip()
    benutzt = {_kern(w) for w in titel_.split()}
    for kandidat in kandidaten:
        woerter = [_kern(w) for w in kandidat.split() if _kern(w)]
        if not woerter or any(w in benutzt for w in woerter if len(w) > 2):
            continue
        if len(titel_) + 1 + len(kandidat) <= limit:
            titel_ = f"{titel_} {kandidat}"
            benutzt.update(woerter)
    return titel_


def _passt(teile: list[str]) -> bool:
    return len(" ".join(t for t in teile if t)) <= TITEL_MAX


def _zielgruppen_kopf(st: TitelStoff, zg: Zielgruppe, zahl: int) -> list[str] | None:
    """Die Vorlagen „Zielgruppe zuerst" - die erste, die mit dem ganzen Spruch passt."""
    spruch = title_case(st.spruch)
    nennt = any(t in zg.woerter for t in _token(st.spruch))
    vorlagen = [v for v in ZG_VORLAGEN
                if v in ("mit_aufdruck", "spruch_witzig")
                or (v == "fuer_mit_spruch" and zg.fuer)
                or (v == "lustig_geschenk" and not nennt)]
    for k in range(len(vorlagen)):
        v = vorlagen[(zahl + k) % len(vorlagen)]
        if v == "spruch_witzig":
            teile = [zg.name, "Spruch", st.wort, "Witzig", spruch]
        elif v == "fuer_mit_spruch":
            teile = [zg.name, st.wort, "Für", zg.fuer or "", "Mit", "Spruch", spruch]
        elif v == "lustig_geschenk":
            teile = [zg.name, st.wort, "Lustig", spruch, "Geschenk", "Für", zg.name]
        else:
            teile = [zg.name, st.wort, "Mit", "Aufdruck", spruch]
        if _passt(teile):
            return teile
    return None


#: Ein Satz vorn braucht mindestens so viele Woerter - sonst ist es ein Ausruf, kein Spruch.
SATZ_VORN_MIN_WOERTER = 3
#: Fuellwoerter, die bei einem LANGEN Spruch nicht zu den Stichworten zaehlen.
_STOPPWOERTER = frozenset({
    "ich", "du", "er", "sie", "es", "wir", "ihr", "bin", "bist", "ist", "sind", "war", "habe",
    "hab", "hat", "und", "oder", "aber", "der", "die", "das", "den", "dem", "des", "ein", "eine",
    "einen", "einem", "einer", "im", "in", "am", "an", "auf", "zu", "zum", "zur", "mit", "von",
    "für", "nicht", "nur", "noch", "schon", "so", "da", "dass", "wenn", "weil", "mich", "mir",
    "dich", "dir", "mein", "meine", "dein", "deine", "the", "a", "an", "and", "of", "to", "is"})
STICHWORTE_MAX = 40


def vorderer_satz(spruch: str) -> str:
    """Der Spruch selbst, wenn er vorn passt - sonst sein erster ganzer Satz (bis ! ? .)."""
    if len(spruch) <= SPRUCH_VORN_MAX:
        return spruch
    # Der laengste Anfang, der an einer Satzgrenze endet und noch vorn passt.
    grenzen = [m.end() for m in re.finditer(r"[!?.](?=\s)", spruch)]
    passend = [spruch[:g].strip() for g in grenzen if g <= SPRUCH_VORN_MAX]
    satz = passend[-1] if passend else ""
    return satz if len(satz.split()) >= SATZ_VORN_MIN_WOERTER else ""


def stichworte(spruch: str, laenge: int = STICHWORTE_MAX) -> str:
    """Ein LANGER Spruch wird auf seine zugkraeftigen Woerter gekuerzt (Regelwerk 03.09.2026:
    „nicht der gesamte aufdruck muss in den titel. Nur stichworte reichen manchmal")."""
    raus: list[str] = []
    for w in title_case(re.sub(r"[!?.,;:„“\"]", " ", spruch)).split():
        if w.lower() in _STOPPWOERTER or w in raus:
            continue
        if len(" ".join([*raus, w])) > laenge:
            break
        raus.append(w)
    return " ".join(raus)


def _spruch_kopf(st: TitelStoff, zahl: int) -> list[str] | None:
    spruch = title_case(vorderer_satz(st.spruch))
    if not spruch:
        return None
    enden = [e for e in SPRUCH_ENDEN if st.textil or not e[0]]
    vor, nach = enden[zahl % len(enden)]
    teile = [spruch, *vor, st.wort, *nach]
    return teile if _passt(teile) else None


def _form_kopf(st: TitelStoff, zahl: int) -> list[str]:
    form = TITELFORMEN[zahl % len(TITELFORMEN)]
    kern = st.kern
    if form == "print" and st.textil:
        return ["Print", st.wort, kern]
    if form == "bedruckt":
        return [_BEDRUCKT.get(st.geschlecht, "Bedrucktes"), st.wort, kern]
    if form == "motiv_zuerst" and kern:
        return [kern, st.wort]
    if form == "motiv_worte" and kern and "motiv" not in kern.lower().split():
        return [kern, "Motiv", st.wort]
    return [st.wort, kern]


#: Weibliche Zielgruppen - neben ihnen steht kein „Herren" (Regelwerk, #1723 dort).
_WEIBLICH = frozenset({"Oma", "Mama", "Mutter", "Chefin", "Kollegin", "Schwester", "Tochter",
                       "Tante", "Enkelin", "Patentante", "Ehefrau", "Lehrerin", "Rentnerin"})


def titel(st: TitelStoff, *, zahl: int) -> str:
    """Der Titel nach dem Regelwerk - Zielgruppe zuerst, Spruch zuerst, sonst Rotation."""
    kopf: list[str] | None = None
    zg = None if st.kinder or not st.spruch else zielgruppe_im_spruch(st.spruch)
    if st.spruch:
        if zg is not None and not spruch_beginnt_mit(st.spruch, zg):
            kopf = _zielgruppen_kopf(st, zg, zahl)
        if kopf is None:
            kopf = _spruch_kopf(st, zahl)
    stimmung: list[str] = []
    if kopf is None and st.spruch:
        # Langer Spruch: ein angeschnittenes Zitat steht nie vorn - die Form der Rotation
        # traegt seine Stichworte, die Stimmung bleibt (es IST ein Spruch-Shirt).
        kern = stichworte(st.spruch) or st.kern
        kopf = _form_kopf(TitelStoff(st.wort, st.geschlecht, kern=kern, textil=st.textil), zahl)
        stimmung = [STIMMUNG[(zahl // 3) % len(STIMMUNG)]]
    elif kopf is None:
        kopf = _form_kopf(st, zahl)
    else:
        # „Witzig/Lustig" nur MIT Spruch - die Stimmung ist die Kaufabsicht.
        stimmung = [STIMMUNG[(zahl // 3) % len(STIMMUNG)]]
    fueller = list(st.fueller)
    anlaesse = list(st.anlaesse)
    if {w for w in kopf if w} & set(STIMMUNG):
        # Die Vorlage nennt die Stimmung schon („Opa Spruch T-Shirt Witzig") - kein zweites Mal.
        stimmung = []
    if stimmung or {w for w in kopf if w} & set(STIMMUNG):
        # Genau EIN Stimmungswort im Titel - die Rotation waehlt es, die Fueller nicht.
        fueller = [f for f in fueller if f not in STIMMUNG]
        anlaesse = [a for a in anlaesse if a not in STIMMUNG]
    if zg is not None:
        falsch = "Herren" if zg.name in _WEIBLICH else "Damen"
        fueller = [f for f in fueller if f != falsch]
    text = _fuelle(kopf, [*stimmung, *anlaesse, *fueller])
    return text[:TITEL_MAX].rstrip(" ,;:-–")


# --------------------------------------------------------------------------
# Beschreibung
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Block:
    kopf: str                       # Emoji + Stichwort; leer = Absatz ohne Kopf
    zeilen: tuple[str, ...]         # Saetze; Listenzeilen beginnen mit „• "


def _waehle(varianten: tuple[str, ...], zahl: int, versatz: int = 0) -> str:
    return varianten[(zahl + versatz) % len(varianten)]


_KOEPFE = {
    "motiv": ("🎨 Das Motiv", "🖌️ Zum Motiv", "✏️ Das Design"),
    "material": ("🧵 Material & Qualität", "👕 Stoff & Schnitt", "🧵 Qualität"),
    "tasse_material": ("☕ Material & Qualität", "☕ Die Tasse", "☕ Qualität"),
    "varianten": ("🌈 Farben & Größen", "📏 Größen & Farben", "🌈 Auswahl"),
    "druck": ("🖨️ Der Druck", "🖨️ Druck & Herstellung", "🖨️ So wird gedruckt"),
    "anlass": ("🎁 Anlass & Geschenkidee", "🎁 Perfekt als Geschenk", "🎉 Für wen?"),
    "einsatz": ("✅ Vielseitig einsetzbar", "✅ Passt überall", "✅ Für jeden Tag"),
}
_EINSTIEG = (
    "{a}. Eigenes Motiv. Für dich gedruckt.",
    "{a}. Klare Botschaft. Starker Druck.",
    "{a}. Auf Bestellung gedruckt. Ein echter Hingucker.",
)
EINSATZ_TEXTIL = "Alltag, Freizeit, Büro, Party, Festival, Urlaub und als Geschenk."
EINSATZ_TASSE = "Büro, Frühstück, Kaffeepause, Teezeit und als Geschenk."
PFLEGE = ("🧺 Pflegehinweis", ("Bei 30 °C auf links waschen, so bleibt der Druck lange schön.",))
FUSS = (
    ("🚚 Bearbeitung und Versand", (
        "Jedes Stück wird nach deiner Bestellung für dich gedruckt und danach verschickt. "
        "Sobald dein Paket unterwegs ist, bekommst du die Sendungsverfolgung.",)),
    ("🗓️ Lieferzeit", ("Bitte beachte vor dem Kauf die bei eBay angegebene voraussichtliche "
                       "Lieferzeit.",)),
    ("📩 Fragen?", ("Unser Kundenservice hilft jederzeit gerne.",)),
)


@dataclass(frozen=True)
class BeschreibungsStoff:
    name: str                       # Motivname aus dem Verkaufstext
    label: str                      # „T-Shirt", „Tasse"
    absatz: str                     # Motivabsatz aus dem Verkaufstext
    spruch: str = ""
    material: tuple[str, ...] = ()  # „Material: ..."-Zeilen
    schnitt: tuple[str, ...] = ()   # Stichpunkte des Produkts
    farben: tuple[str, ...] = ()
    groessen: tuple[str, ...] = ()
    druck: str | None = None
    kontext: tuple[str, ...] = ()   # „Zielgruppe: ...", „Anlass: ..."
    geschenk: str = ""              # Suchbegriff-Absatz je Produkt
    textil: bool = True
    marke: str = ""


def bloecke(st: BeschreibungsStoff, *, zahl: int) -> list[Block]:
    """Die Bloecke in fester Reihenfolge; Koepfe und Einstieg je Angebot verschieden."""
    aufhaenger = f"„{title_case(st.spruch)}“" if st.spruch else st.name
    out = [Block("", (_waehle(_EINSTIEG, zahl).format(a=aufhaenger),))]
    out.append(Block(_waehle(_KOEPFE["motiv"], zahl, 1), (st.absatz or st.name,)))
    stoff = tuple(f"• {z}" for z in (*st.material, *st.schnitt) if z)
    if stoff:
        out.append(Block(_waehle(_KOEPFE["material" if st.textil else "tasse_material"], zahl, 2),
                         stoff))
    if st.textil and (st.farben or st.groessen):
        zeilen = []
        if st.farben:
            zeilen.append(f"• Farben: {', '.join(st.farben)}")
        if st.groessen:
            zeilen.append(f"• Größen: {', '.join(st.groessen)}")
        out.append(Block(_waehle(_KOEPFE["varianten"], zahl, 3), tuple(zeilen)))
    druck = [st.druck] if st.druck else []
    druck.append("Eigenes Motiv, auf Bestellung für dich gedruckt.")
    out.append(Block(_waehle(_KOEPFE["druck"], zahl, 4), tuple(druck)))
    anlass = tuple(z for z in (st.geschenk, *(f"• {k}" for k in st.kontext)) if z)
    if anlass:
        out.append(Block(_waehle(_KOEPFE["anlass"], zahl, 5), anlass))
    out.append(Block(_waehle(_KOEPFE["einsatz"], zahl, 6),
                     (EINSATZ_TEXTIL if st.textil else EINSATZ_TASSE,)))
    if st.textil:
        out.append(Block(*PFLEGE))
    out.append(Block("📦 Lieferumfang", (f"• 1 × {st.label} mit Aufdruck",)))
    out.extend(Block(k, z) for k, z in FUSS)
    out.append(Block("💶 Preis", ("Preis inkl. 19 % MwSt., Versand inklusive.",)))
    if st.marke:
        out.append(Block("", (f"Ein Motiv von {st.marke}.",)))
    return out


def ohne_gedankenstrich(text: str) -> str:
    """Regelwerk: keine Gedankenstriche als Satzzeichen im Fliesstext."""
    return re.sub(r"\s+[–—]\s+", ", ", text or "")


def als_html(bloecke_: Iterable[Block]) -> str:
    """Jeder Block ein Absatz: fetter Kopf, darunter die Zeilen. Alles escaped."""
    teile = []
    for b in bloecke_:
        zeilen = "<br>".join(html.escape(ohne_gedankenstrich(z), quote=False) for z in b.zeilen)
        if b.kopf:
            teile.append(f"<p><b>{html.escape(b.kopf, quote=False)}</b><br>{zeilen}</p>")
        else:
            teile.append(f"<p>{zeilen}</p>")
    return "".join(teile)
