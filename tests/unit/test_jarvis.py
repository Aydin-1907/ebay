"""Jarvis: Hintergrund-Helfer sehen, anhalten, fortsetzen, Uhrzeit aendern (30.11.2026).

"am ende möchte ich alle im hintergrund laufenden mechanismen sehen und jeder zeit
ein anklicken und abändern können"
"""
from __future__ import annotations

import json

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from app import jarvis


def _nichts() -> None:
    return None


@pytest.fixture
def sched():
    s = BackgroundScheduler(timezone="UTC")
    for a in jarvis.AGENTEN:
        s.add_job(_nichts, CronTrigger(hour=5, minute=30, timezone="UTC"), id=a.job_id)
    s.start()
    yield s
    s.shutdown(wait=False)


def _agent(sched, job_id):
    return next(a for a in jarvis.agenten(sched) if a["id"] == job_id)


def test_jeder_job_erscheint_als_agent_mit_klartext(sched):
    alle = jarvis.agenten(sched)
    assert {a["id"] for a in alle} == {a.job_id for a in jarvis.AGENTEN}
    a = _agent(sched, "trend_radar_taeglich")
    assert a["zustand"] == "wartet" and a["plan_text"].startswith("täglich um 05:30")
    assert a["naechster_lauf"] and a["kosten"]


def test_ohne_zeitplaner_sind_alle_aus():
    assert {a["zustand"] for a in jarvis.agenten(None)} == {"aus"}


def test_pausieren_und_fortsetzen_wird_gemerkt(sched, tmp_path):
    datei = tmp_path / "plan.json"
    jarvis.pausiere(sched, "trend_radar_taeglich", datei=datei)
    assert _agent(sched, "trend_radar_taeglich")["zustand"] == "pausiert"
    assert json.loads(datei.read_text(encoding="utf-8"))["trend_radar_taeglich"]["pausiert"] is True
    jarvis.setze_fort(sched, "trend_radar_taeglich", datei=datei)
    assert _agent(sched, "trend_radar_taeglich")["zustand"] == "wartet"


def test_neue_uhrzeit_in_deutscher_zeit_und_pause_bleibt(sched, tmp_path):
    datei = tmp_path / "plan.json"
    jarvis.pausiere(sched, "optimierung_flop_taeglich", datei=datei)
    jarvis.setze_zeitplan(sched, "optimierung_flop_taeglich", stunde="7", minute="15", datei=datei)
    a = _agent(sched, "optimierung_flop_taeglich")
    assert a["zustand"] == "pausiert"
    assert a["plan_text"] == "täglich um 07:15 (deutsche Zeit)"


def test_ungueltige_uhrzeit_und_fremder_job_werden_abgewiesen(sched, tmp_path):
    with pytest.raises(jarvis.JarvisFehler, match="Uhrzeit"):
        jarvis.setze_zeitplan(sched, "fee_sync_2h", stunde="25", minute="0", datei=tmp_path / "p.json")
    with pytest.raises(jarvis.JarvisFehler, match="Unbekannt"):
        jarvis.pausiere(sched, "irgendwas", datei=tmp_path / "p.json")
    assert not (tmp_path / "p.json").exists()


def test_gemerkte_aenderungen_gelten_nach_neustart(sched, tmp_path):
    datei = tmp_path / "plan.json"
    datei.write_text(json.dumps({"listing_stats_daily": {"pausiert": True, "stunde": "4", "minute": "5"},
                                 "fremder_job": {"pausiert": True}}), encoding="utf-8")
    jarvis.wende_an(sched, datei)
    a = _agent(sched, "listing_stats_daily")
    assert a["zustand"] == "pausiert" and a["plan_text"] == "täglich um 04:05 (deutsche Zeit)"


def test_kaputte_datei_bricht_nichts(tmp_path):
    datei = tmp_path / "plan.json"
    datei.write_text("{kaputt", encoding="utf-8")
    assert jarvis.lies(datei) == {}


def test_schnittstelle_liefert_uebersicht():
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        r = c.get("/api/v1/jarvis")
    assert r.status_code == 200
    j = r.json()
    assert {"agenten", "spaeher", "helfer", "zeitplaner_laeuft"} <= set(j)
    assert len(j["agenten"]) == len(jarvis.AGENTEN)
