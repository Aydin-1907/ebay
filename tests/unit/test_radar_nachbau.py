"""Nachbau aus Radar-Funden: Analyse -> Empfehlung -> Spruch pruefen -> erzeugen -> nachlesen.

Uebernommen aus Druckhelden (``app/studio/nachbau.py``). Erzeugt wird hier nur mit dem
Platzhalter-Anbieter (kostet nichts); die KI ist eine Attrappe.
"""
from __future__ import annotations

import json

import pytest
from fastapi import HTTPException
from PIL import Image, ImageDraw

from app.studio.models import MotivIdee, StudioDesign
from app.studio.postprocess import schriftfarbe
from app.studio.radar import nachbau
from app.studio.safety import marken_schutz


def _idee(db, *, titel="Shirt", text="BESTE\nMAMA", signal=None, figur="", thema="Mama",
          bild="https://i.ebayimg.com/x.jpg", analysiert=True, sicher=True, motiv="Herz"):
    idee = MotivIdee(quelle_plattform="ebay", quelle_shop="fremd", fremdtitel=titel,
                     bild_url=bild, status="neu", signal=signal)
    if analysiert:
        idee.beschreibung = json.dumps({"text_woertlich": text, "figur": figur, "thema": thema,
                                        "motiv": motiv, "schrift": "fette Versalien",
                                        "stil": "Vektor", "sicher": sicher})
    db.add(idee)
    db.commit()
    return idee


class _KI:
    """Attrappe: korrigiert wie vorgegeben und liest nacheinander die vorgegebenen Texte."""

    def __init__(self, gelesen=("BESTE\nMAMA",), korrektur=None):
        self.gelesen = list(gelesen)
        self.korrektur = korrektur
        self.gelesen_aufrufe = 0

    async def pruefe_spruch(self, *, zeilen, thema=""):
        return {"zeilen": self.korrektur or list(zeilen), "geaendert": bool(self.korrektur)}

    async def lies_motivtext(self, *, bild_uri):
        assert bild_uri.startswith("data:image/png;base64,")
        text = self.gelesen[min(self.gelesen_aufrufe, len(self.gelesen) - 1)]
        self.gelesen_aufrufe += 1
        return {"text": text}


# ---------------------------------------------------------------- Empfehlung

def test_empfehlungen_staerkstes_signal_zuerst_und_gruende(db):
    schwach = _idee(db, text="BESTE\nMAMA", signal=10)
    stark = _idee(db, text="ICH GEH\nANGELN", signal=50)
    _idee(db, text="BESTE MAMA", signal=5)                       # gleicher Spruch, schwaecher
    _idee(db, text="BLEACH FOREVER", figur="Ichigo Kurosaki (Bleach)")
    _idee(db, text="SAY MY NAME", titel="Breaking Bad Heisenberg Shirt")
    _idee(db, analysiert=False)
    _idee(db, text="", motiv="nur ein Baum")

    e = nachbau.empfehlungen(db)

    assert [v.idee_id for v in e["vorlagen"]] == [stark.id, schwach.id]
    assert e["vorlagen"][1].zeilen == ("BESTE", "MAMA")
    assert e["ausgeschlossen"] == {"Spruch doppelt": 1, "Figur/Serie": 1, "Schutzrecht": 1,
                                   "noch nicht analysiert": 1, "kein Spruch": 1}
    assert len(e["ohne_analyse"]) == 1


def test_empfehlungen_ohne_schon_nachgebaute_und_mit_obergrenze(db):
    a = _idee(db, text="EINS ZWEI", signal=3)
    _idee(db, text="DREI VIER", signal=2)
    db.add(StudioDesign(title="x", status="draft",
                        meta_json=json.dumps({"nachbau": {"idee_id": a.id}})))
    db.commit()

    e = nachbau.empfehlungen(db, anzahl=5)

    assert [v.spruch for v in e["vorlagen"]] == ["DREI VIER"]
    assert e["ausgeschlossen"]["schon nachgebaut"] == 1


def test_unsichere_analyse_wird_nicht_nachgebaut(db):
    idee = _idee(db, sicher=False)
    assert nachbau.pruefe_idee(idee) == (None, "Analyse unsicher")


# ---------------------------------------------------------------- Prompts

def test_prompt_frei_traegt_spruch_zeilenweise_und_kein_shirt(db):
    v, _ = nachbau.pruefe_idee(_idee(db, thema="Mama auf schwarzem T-Shirt"))
    p = nachbau.prompt_fuer(v, "frei")
    assert "Zeile 1: „BESTE“; Zeile 2: „MAMA“" in p
    assert "Voellig eigenes Druckmotiv" in p
    assert "Shirt" not in p


def test_prompt_mittel_nimmt_die_analyse(db):
    v, _ = nachbau.pruefe_idee(_idee(db, motiv="Ein Herz mit Krone. Getragen von einem Model."))
    p = nachbau.prompt_fuer(v, "mittel")
    assert "Bild: Ein Herz mit Krone." in p and "Model" not in p
    assert "Schrift: fette Versalien." in p
    with pytest.raises(ValueError):
        nachbau.prompt_fuer(v, "nah")


# ---------------------------------------------------------------- Text vorher / nachher

def test_spruchpruefung_uebernimmt_lesefehler_aber_keine_umdichtung(db):
    v, _ = nachbau.pruefe_idee(_idee(db, text="EESTE\nMAMA"))
    korrigiert = nachbau.mit_geprueftem_spruch(v, llm=_KI(korrektur=["BESTE", "MAMA"]))
    assert korrigiert.zeilen == ("BESTE", "MAMA")
    assert korrigiert.zeilen_gelesen == ("EESTE", "MAMA")

    umgedichtet = nachbau.mit_geprueftem_spruch(v, llm=_KI(korrektur=["LIEBSTE", "OMA", "EVER"]))
    assert umgedichtet.zeilen == ("EESTE", "MAMA")


def test_spruchpruefung_laesst_keinen_markennamen_hinein(db):
    v, _ = nachbau.pruefe_idee(_idee(db, text="NIK\nMAMA"))
    assert v is not None
    assert nachbau.mit_geprueftem_spruch(v, llm=_KI(korrektur=["NIKE", "MAMA"])).zeilen == v.zeilen


def test_bildtext_richtig_falsch_wiederholung_und_unpruefbar(db):
    bild = Image.new("RGBA", (40, 40), (0, 0, 0, 0))
    v, _ = nachbau.pruefe_idee(_idee(db, text="MI MI MI\nICH GEH"))

    assert nachbau.pruefe_bildtext(bild, v, llm=_KI(["MI MI MI ICH GEH"]))["ok"] is True
    assert nachbau.pruefe_bildtext(bild, v, llm=_KI(["MI MI MI MI\\nICH GEH"]))["ok"] is True
    assert nachbau.pruefe_bildtext(bild, v, llm=_KI(["MI MI MI ICH CEH"]))["ok"] is False

    class _Blind(_KI):
        async def lies_motivtext(self, *, bild_uri):
            return {"fehler": "Bildanalyse nicht verfuegbar"}

    assert nachbau.pruefe_bildtext(bild, v, llm=_Blind())["ok"] is None


def test_fehlerhinweis_buchstabiert_das_falsche_wort(db):
    v, _ = nachbau.pruefe_idee(_idee(db, text="ICH GEH\nANGELN"))
    assert "„GEH“ = G-E-H" in nachbau.fehlerhinweis(v, "ICH CEH ANGELN")
    assert "genau 3 Woerter" in nachbau.fehlerhinweis(v, "ICH GEH ANGELN ANGELN")


# ---------------------------------------------------------------- Erzeugen

def test_baue_nach_wiederholt_bei_textfehler_und_archiviert_den_fehlversuch(db, tmp_path):
    idee = _idee(db, text="ICH GEH\nANGELN", signal=9)
    v, _ = nachbau.pruefe_idee(idee)
    ki = _KI(gelesen=["ICH CEH ANGELN", "ICH GEH\nANGELN"])

    # Neuversuche nur, wenn ausdruecklich erlaubt - Standard ist EIN Versuch.
    e = nachbau.baue_nach(db, v, bildordner=tmp_path, anbieter="mock", llm=ki, versuche=2)

    designs = db.query(StudioDesign).order_by(StudioDesign.id).all()
    assert [d.status for d in designs] == ["archived", "draft"]
    assert designs[0].title.startswith("Textfehler · Nachbau frei:")
    meta = json.loads(designs[1].meta_json)
    assert meta["nachbau"]["idee_id"] == idee.id
    assert meta["textpruefung"]["ok"] is True and meta["textpruefung"]["versuch"] == 2
    assert "G-E-H" in meta["prompt"]
    assert (tmp_path / meta["fassungen"]["dunkle_schrift"].rsplit("/", 1)[1]).is_file()
    assert e["designs"] == {"frei": designs[1].id} and e["fehler"] == {}
    db.refresh(idee)
    assert idee.status == "uebernommen" and idee.design_id == designs[1].id


def test_druckregel_ersetzt_die_allgemeinen_druckzusaetze(db, monkeypatch):
    from app.studio.generation import service as gen

    gesehen = []
    echt = gen.waehle_anbieter

    def _fange(name=None):
        dienst = echt("mock")
        original = dienst.generate

        def _generate(request):
            gesehen.append(request.prompt)
            return original(request)

        dienst.generate = _generate
        return dienst

    monkeypatch.setattr(gen, "waehle_anbieter", _fange)
    gen.erzeuge(db, prompt="Typo-Motiv BESTE MAMA", anbieter="mock", druckregel=nachbau.DRUCKREGEL)
    assert gesehen[0].endswith(nachbau.DRUCKREGEL)
    assert gen.motivregeln.ZUSATZ not in gesehen[0]


def test_baue_stufe_gibt_nach_den_versuchen_auf(db, tmp_path):
    v, _ = nachbau.pruefe_idee(_idee(db, text="ICH GEH\nANGELN"))
    with pytest.raises(nachbau.TextFehler):
        nachbau.baue_stufe(db, v, "frei", bildordner=tmp_path, anbieter="mock",
                           llm=_KI(gelesen=["FALSCH"]), versuche=2)
    assert {d.status for d in db.query(StudioDesign)} == {"archived"}


def test_sammellauf_ohne_hintergrund(db, tmp_path):
    from app.database import SessionLocal

    _idee(db, text="ICH GEH\nANGELN", signal=4)
    _idee(db, text="BESTE\nMAMA", signal=7)
    ki = _KI(gelesen=["BESTE MAMA", "ICH GEH ANGELN"])

    s = nachbau.starte(SessionLocal, anzahl=5, anbieter="mock", bildordner=tmp_path,
                       analysieren=False, llm=ki, im_hintergrund=False)

    assert s["laeuft"] is False and s["phase"] == "fertig"
    assert s["gesamt"] == 2 and s["fertig"] == 2 and s["fehler"] == []
    with pytest.raises(ValueError):
        nachbau.starte(SessionLocal, stufen=("nah",), bildordner=tmp_path, im_hintergrund=False)


def test_obergrenze_gilt_auch_ohne_anzahl(monkeypatch, db):
    monkeypatch.setattr(nachbau, "MAX_JE_LAUF", 2)
    for i in range(4):
        _idee(db, text=f"SPRUCH NUMMER {i}", signal=i)
    assert len(nachbau.empfehlungen(db)["vorlagen"]) == 2
    assert nachbau.bilder_hoechstens(None, bereit=1, ohne_analyse=10) == 2


def test_kostenvorschau_zaehlt_funde_die_erst_die_analyse_freilegt():
    # 0 bereit, 100 unanalysiert, 20 gewuenscht: bis zu 20 Motive, nicht 0.
    assert nachbau.bilder_hoechstens(20, bereit=0, ohne_analyse=100) == 20
    assert nachbau.bilder_hoechstens(20, bereit=3, ohne_analyse=5) == 8
    assert nachbau.analyse_grenze(20) == 60


def test_ungepruefter_text_wird_gekennzeichnet_und_der_lauf_haelt_an(db, tmp_path):
    from app.database import SessionLocal

    class _Blind(_KI):
        async def lies_motivtext(self, *, bild_uri):
            return {"fehler": "Modell nicht erreichbar"}

    for i in range(5):
        _idee(db, text=f"SPRUCH NUMMER {i}", signal=i)

    s = nachbau.starte(SessionLocal, anzahl=5, anbieter="mock", bildordner=tmp_path,
                       analysieren=False, llm=_Blind(), im_hintergrund=False)

    assert s["phase"] == "angehalten" and s["erledigt"] == nachbau.UNGEPRUEFT_STOPP
    assert s["ungeprueft"] == nachbau.UNGEPRUEFT_STOPP
    titel = [d.title for d in db.query(StudioDesign)]
    assert titel and all(t.startswith("Text ungeprüft · Nachbau frei:") for t in titel)


def test_bezahltes_bild_bleibt_wenn_die_textkontrolle_wirft(db, tmp_path):
    class _Kaputt(_KI):
        async def lies_motivtext(self, *, bild_uri):
            raise RuntimeError("kaputt")

    v, _ = nachbau.pruefe_idee(_idee(db))
    design = nachbau.baue_stufe(db, v, "frei", bildordner=tmp_path, anbieter="mock", llm=_Kaputt())
    assert design.status == "draft" and design.title.startswith("Text ungeprüft")


def test_gescheiterte_idee_wird_als_aktion_erforderlich_gefuehrt(db, tmp_path):
    idee = _idee(db, text="ICH GEH\nANGELN")
    v, _ = nachbau.pruefe_idee(idee)
    e = nachbau.baue_nach(db, v, bildordner=tmp_path, anbieter="mock",
                          llm=_KI(gelesen=["FALSCH"]), versuche=1)

    assert e["designs"] == {} and "frei" in e["fehler"]
    db.refresh(idee)
    assert idee.status == "neu" and "Aktion erforderlich" in idee.notiz
    gruende = nachbau.empfehlungen(db)["ausgeschlossen"]
    assert gruende == {"Text mehrfach falsch (Aktion erforderlich)": 1}


def test_budget_ende_behaelt_das_fertige(db, tmp_path, monkeypatch):
    from app.studio import kosten
    from app.studio.generation import service as gen

    echt = gen.erzeuge
    aufrufe = {"n": 0}

    def _knapp(*a, **kw):
        aufrufe["n"] += 1
        if aufrufe["n"] > 1:
            raise kosten.BudgetErschoepft("Tagesbudget erschoepft")
        return echt(*a, **kw)

    monkeypatch.setattr(gen, "erzeuge", _knapp)
    idee = _idee(db, text="BESTE\nMAMA")
    v, _ = nachbau.pruefe_idee(idee)

    with pytest.raises(kosten.BudgetErschoepft) as fehler:
        nachbau.baue_nach(db, v, bildordner=tmp_path, stufen=("frei", "mittel"),
                          anbieter="mock", llm=_KI())

    assert list(fehler.value.teilergebnis["designs"]) == ["frei"]
    db.refresh(idee)
    assert idee.status == "uebernommen"


def test_kosten_vorschau_ein_versuch_heisst_fester_preis():
    """Betreiber 30.11.2026: „Ich gebe dir aber maximal einen Versuch" - also kein
    Neuversuch, und die Obergrenze ist der Normalpreis."""
    assert nachbau.MAX_VERSUCHE == 1
    k = nachbau.kosten_vorschau(vorlagen=10, stufen=("frei",), anbieter="openai")
    assert k["bilder"] == 10
    assert 0 < k["mindestens_usd"] == k["hoechstens_usd"]
    assert nachbau.kosten_vorschau(vorlagen=10, anbieter="mock")["bild_usd"] == 0


def test_zu_langer_spruch_wird_fuer_einen_versuch_nicht_empfohlen(db):
    lang = "DAS IST EIN VIEL ZU LANGER SPRUCH FUER EIN EINZIGES BILD OHNE FEHLER"
    vorlage, grund = nachbau.pruefe_idee(_idee(db, text=lang))
    assert vorlage is None and grund.startswith("Spruch zu lang")


def test_prompt_nennt_spruch_zuerst_und_buchstabiert_schwere_woerter(db):
    v, _ = nachbau.pruefe_idee(_idee(db, text="ÜBERSTUNDEN\nKÖNIGIN"))
    p = nachbau.prompt_fuer(v, "mittel")
    assert p.index("„ÜBERSTUNDEN“") < p.index("Bild:")
    assert "Ü-B-E-R-S-T-U-N-D-E-N" in p and "K-Ö-N-I-G-I-N" in p
    assert "gut lesbar" in p


@pytest.fixture
def studio_an(monkeypatch):
    from app.studio import guard

    monkeypatch.setattr(guard, "studio_enabled", lambda: True)
    guard.invalidate()
    yield
    guard.invalidate()


def test_empfehlungen_ueber_die_schnittstelle(db, client, studio_an):
    _idee(db, text="ICH GEH\nANGELN", signal=4)
    _idee(db, analysiert=False)

    antwort = client.get("/api/v1/studio/radar/nachbau/empfehlungen?anzahl=10"
                         "&stufen=mittel,frei&anbieter=mock")

    assert antwort.status_code == 200
    d = antwort.json()
    assert [v["spruch"] for v in d["vorlagen"]] == ["ICH GEH ANGELN"]
    assert d["ohne_analyse"] == 1
    assert d["vorlagen_hoechstens"] == 2          # 1 bereit + 1, den die Analyse freilegen kann
    assert d["kosten"]["bilder"] == 4             # zwei Stufen
    assert d["stand"]["laeuft"] is False
    assert client.get("/api/v1/studio/radar/nachbau/empfehlungen?stufen=nah").status_code == 422
    assert client.post("/api/v1/studio/radar/nachbau", json={"anzahl": 3}).status_code == 400


def test_start_ohne_bestaetigung_wird_abgelehnt():
    from app.studio import router
    from app.studio.schemas import NachbauIn

    with pytest.raises(HTTPException) as fehler:
        router.radar_nachbau_starten(NachbauIn(anzahl=3))
    assert fehler.value.status_code == 400


# ---------------------------------------------------------------- Bausteine

def test_marken_schutz_liste_und_figur():
    assert marken_schutz.pruefe_text("Breaking Bad Fan").art == marken_schutz.LIZENZ
    assert marken_schutz.pruefe_text("Lübzer Bier").art == marken_schutz.MARKE
    assert marken_schutz.pruefe_text("Beste Mama der Welt") is None
    assert marken_schutz.aus_figur("Ichigo Kurosaki (Bleach)").quelle == "figur"
    assert marken_schutz.aus_figur("Sensenmann") is None


def test_helle_ware_fassung_faerbt_nur_die_schrift(tmp_path):
    bild = Image.new("RGBA", (200, 100), (0, 0, 0, 0))
    g = ImageDraw.Draw(bild)
    g.rectangle([10, 10, 60, 60], fill=(0, 0, 0, 255))            # Kontur der Schrift
    g.rectangle([18, 18, 52, 52], fill=(255, 255, 255, 255))      # Schrift
    g.ellipse([120, 10, 190, 80], fill=(200, 40, 40, 255))        # Grafik
    g.ellipse([140, 30, 160, 50], fill=(255, 255, 255, 255))      # Auge in der Grafik
    quelle = tmp_path / "m.png"
    bild.save(quelle)

    hell = Image.open(schriftfarbe.helle_ware_fassung(quelle)).convert("RGBA")

    assert hell.getpixel((35, 35)) == (17, 17, 17, 255)
    assert hell.getpixel((12, 12)) == (255, 255, 255, 255)
    assert hell.getpixel((150, 40)) == (255, 255, 255, 255)
    assert hell.getpixel((125, 45)) == (200, 40, 40, 255)
    assert Image.open(quelle).getpixel((35, 35)) == (255, 255, 255, 255)
    assert schriftfarbe.hat_weisse_schrift(quelle)
