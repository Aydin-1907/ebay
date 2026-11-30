"""Fremde Schutzrechte erkennen, BEVOR ein Motiv nachgebaut wird.

Uebernommen aus Druckhelden (dkaky), Stand 27.11.2026. Dort hat eBay innerhalb von
60 Tagen 38 Angebote wegen Marken- und Lizenzverstoessen abgeschaltet; die Liste
unten ist aus genau diesen Faellen gebaut und um bekannte Rechteinhaber ergaenzt.
Die Muster der entfernten Angebote:

* Serien, Filme, Animes, Spiele: Breaking Bad/Heisenberg, The Boys, Bleach, Manhunt 2.
* Disney-Figuren: Minnie Maus (Ohren und Sonnenbrille, Text „Bäm! Erwachsen").
* Echte Personen und Bands: Boris Brejcha, SDP.
* Firmenlogos: Lübzer.
* Behoerden-Parodie: „Bundesinstitut für verantwortungslosen Alkoholkonsum".

Zwei Stufen, beide kostenlos:

1. ``LISTE``: eindeutige Namen. Mehrdeutige Alltagswoerter (Queen, Friends, Puma,
   Tesla ...) stehen bewusst NICHT darin - sie sperrten sonst harmlose Sprueche.
2. ``figur`` aus der Bildanalyse (``beschreibe_motiv``): nennt sie eine Figur MIT
   Serie/Spiel („Ichigo Kurosaki (Bleach)"), ist das eine lizenzierte Figur.

Das ergaenzt die Sperrliste der Erzeugung (``safety/blocklist.yaml``), ersetzt sie
nicht: die laeuft in ``generation.service.erzeuge`` fuer jedes Motiv weiter.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


LIZENZ, PERSON, MARKE, HOHEIT = "lizenz", "person", "marke", "hoheitszeichen"
ART_TEXT = {LIZENZ: "Lizenz (Serie/Film/Spiel/Figur)", PERSON: "echte Person/Band",
            MARKE: "fremde Marke", HOHEIT: "Hoheitszeichen/Behörde"}

#: Eindeutige Namen je Art. Schreibweise egal (klein, Umlaute als ae/oe/ue, Satzzeichen weg).
LISTE: dict[str, tuple[str, ...]] = {
    LIZENZ: (
        # von eBay entfernt (27.11.2026)
        "breaking bad", "heisenberg", "walter white", "soldier boy", "homelander", "the boys",
        "bleach anime", "ichigo", "kurosaki", "urahara", "needy streamer overload", "manhunt",
        "minnie maus", "minnie mouse",
        # Disney, Pixar, Marvel, Star Wars
        "disney", "pixar", "mickey maus", "micky maus", "mickey mouse", "donald duck",
        "lilo und stitch", "lilo stitch", "toy story", "lightning mcqueen", "die eiskoenigin",
        "marvel", "avengers", "spider man", "spiderman", "iron man", "captain america", "deadpool",
        "wolverine", "star wars", "darth vader", "mandalorian", "grogu", "baby yoda",
        # Warner, DC, Universal, Paramount
        "harry potter", "hogwarts", "batman", "superman", "wonder woman", "dc comics",
        "looney tunes", "bugs bunny", "tom und jerry", "tom and jerry", "scooby doo",
        "game of thrones", "minions", "jurassic park", "transformers", "ghostbusters",
        "spongebob", "paw patrol", "peppa wutz", "peppa pig", "barbie",
        # Serien
        "simpsons", "rick and morty", "rick und morty", "south park", "family guy",
        "peaky blinders", "stranger things", "squid game", "dunder mifflin", "central perk",
        "star trek", "the walking dead", "sons of anarchy", "better call saul",
        # Horror-Figuren
        "freddy krueger", "jason voorhees", "pennywise", "michael myers",
        # Anime und Manga
        "naruto", "one piece", "ruffy", "luffy", "dragon ball", "son goku", "vegeta",
        "demon slayer", "kimetsu", "attack on titan", "shingeki no kyojin", "jujutsu kaisen",
        "my hero academia", "death note", "chainsaw man", "spy x family", "evangelion",
        "sailor moon", "totoro", "studio ghibli", "tokyo ghoul", "hunter x hunter", "jojos bizarre",
        "hello kitty", "sanrio", "kuromi", "pokemon", "pikachu",
        # Spiele
        "nintendo", "super mario", "zelda", "sonic the hedgehog", "minecraft", "fortnite",
        "among us", "call of duty", "grand theft auto", "rockstar games", "five nights at freddy",
        "fnaf", "playstation", "xbox", "world of warcraft", "league of legends",
        # Kinderfiguren
        "biene maja", "pumuckl", "benjamin bluemchen", "bibi blocksberg", "asterix", "obelix",
        "schluempfe", "smurfs", "sesamstrasse", "sesame street", "garfield", "snoopy",
        "winnie pooh", "winnie the pooh", "bluey", "cocomelon", "lego", "playmobil",
    ),
    PERSON: (
        # von eBay entfernt (27.11.2026)
        "boris brejcha", "sdp",
        "rammstein", "metallica", "ac dc", "iron maiden", "kurt cobain", "slipknot",
        "linkin park", "guns n roses", "pink floyd", "led zeppelin", "beatles", "rolling stones",
        "freddie mercury", "michael jackson", "elvis presley", "tupac", "2pac", "eminem",
        "taylor swift", "helene fischer", "andreas gabalier", "die aerzte", "die toten hosen",
        "boehse onkelz", "onkelz", "modern talking", "david hasselhoff", "tokio hotel",
        "apache 207", "capital bra", "haftbefehl", "udo lindenberg", "dj oetzi", "mickie krause",
        "messi", "cristiano ronaldo", "neymar", "mbappe", "trump", "putin", "merkel",
        "schwarzenegger", "chuck norris", "bud spencer", "terence hill", "keanu reeves", "mr bean",
    ),
    MARKE: (
        # von eBay entfernt (27.11.2026)
        "luebzer", "luebz", "brauerei luebz",
        "jaegermeister", "krombacher", "bitburger", "warsteiner", "paulaner", "erdinger",
        "radeberger", "veltins", "holsten", "flensburger", "rothaus", "augustiner", "hofbraeu",
        "heineken", "corona extra", "budweiser", "guinness", "jack daniels", "jim beam",
        "captain morgan", "bacardi", "absolut vodka", "red bull", "monster energy", "coca cola",
        "pepsi", "haribo", "nutella", "mcdonalds", "burger king",
        "nike", "adidas", "reebok", "under armour", "the north face",
        "gucci", "louis vuitton", "chanel", "prada", "versace", "balenciaga", "lacoste",
        "tommy hilfiger", "ralph lauren", "calvin klein", "levis",
        "harley davidson", "ferrari", "porsche", "lamborghini", "bmw", "mercedes benz",
        "volkswagen", "simson", "trabant", "ducati", "kawasaki", "yamaha", "ktm",
        "stihl", "husqvarna", "john deere", "fendt", "claas", "playboy", "netflix", "youtube",
        "tiktok", "instagram", "ikea",
    ),
    HOHEIT: (
        # von eBay entfernt (27.11.2026): „Bundesinstitut für verantwortungslosen Alkoholkonsum"
        "bundesadler", "bundesinstitut", "bundesamt", "bundesministerium", "bundeswehr",
    ),
}


#: Nie ein Schutzrecht, auch wenn die KI es meint (Durchsicht 27.11.2026: 1984 von Orwell ist seit
#: 2021 gemeinfrei, Drachen/Wikinger/Samurai sind Allgemeinwoerter).
FREI: frozenset[str] = frozenset((
    "1984", "george orwell", "orwell", "big brother", "schroedinger", "schroedingers katze",
    "schroedinger s cat", "dragon", "drachen", "dragon spirit", "lost", "spirit", "samurai",
    "bushido", "wikinger", "viking", "odin", "odins", "valhalla", "ragnar", "teufel", "katze",
    "panda", "flamingo", "sigma", "oldtimer", "ouzo", "deutsche flagge", "deutsches wappen",
    "einhorn", "unicorn", "hase", "hasen", "schaf", "fee", "dart", "darts", "triple twenty",
))


@dataclass(frozen=True)
class Befund:
    art: str            # lizenz | person | marke | hoheitszeichen
    name: str           # was gefunden wurde, so wie es im Text steht
    quelle: str         # liste | figur | ki

    @property
    def text(self) -> str:
        return f"{ART_TEXT.get(self.art, self.art)}: {self.name}"

    def als_dict(self) -> dict:
        return {"art": self.art, "name": self.name, "quelle": self.quelle, "text": self.text}


def norm(text) -> str:
    """Klein, Umlaute ausgeschrieben, alles ausser Buchstaben/Ziffern -> Leerzeichen."""
    t = str(text or "").lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), ("é", "e"), ("è", "e")):
        t = t.replace(a, b)
    return " " + re.sub(r"[^a-z0-9]+", " ", t).strip() + " "


_NORMIERT: tuple[tuple[str, str, str], ...] = tuple(
    (art, name, norm(name)) for art, namen in LISTE.items() for name in namen)


def pruefe_text(*texte) -> Befund | None:
    """Stufe 1: steht ein bekannter Name in einem der Texte? Ganze Woerter, keine Teilwoerter."""
    gesamt = " ".join(norm(t) for t in texte if t)
    if not gesamt.strip():
        return None
    for art, name, muster in _NORMIERT:
        if muster in gesamt:
            return Befund(art, name, "liste")
    return None


def aus_figur(figur) -> Befund | None:
    """Stufe 2: „Ichigo Kurosaki (Bleach)" - eine Figur MIT Serie/Spiel ist eine Lizenz.

    Ohne Klammer (z. B. „Sensenmann", „Weihnachtsmann") nur, wenn die Liste den Namen kennt."""
    f = str(figur or "").strip()
    if not f:
        return None
    if re.search(r"\([^)]{2,}\)", f):
        return Befund(LIZENZ, f[:120], "figur")
    b = pruefe_text(f)
    return Befund(b.art, b.name, "figur") if b else None


