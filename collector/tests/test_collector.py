"""Tests du collecteur avec un faux Home Assistant et un faux flowmon (vrais sockets locaux, voir fakes.py). Aucune dépendance externe."""
from __future__ import annotations

import dataclasses
import datetime as dt
import io
import json
import logging

import pytest

from fakes import FakeFlowmon, FakeHA
from flowmon_collector import logs
from flowmon_collector.cli import check
from flowmon_collector.collector import State, extract_readings, numeric, run_pass
from flowmon_collector.homeassistant import HAError, HomeAssistant
from flowmon_collector.sender import Flowmon, SendError
from flowmon_collector.settings import ConfigError, Mapping, Settings, load
from flowmon_collector.wsclient import OP_TEXT, decode_frame, encode_frame

UTC = dt.timezone.utc
T0 = dt.datetime(2026, 12, 9, 8, 0, tzinfo=UTC)
TOKEN = "fmi_" + "t" * 43
LEVEL = "sensor.niveau_citerne"


def at(minutes: float) -> dt.datetime:
    return T0 + dt.timedelta(minutes=minutes)


@pytest.fixture
def ha():
    server = FakeHA()
    yield server
    server.close()


@pytest.fixture
def fm():
    server = FakeFlowmon(token=TOKEN, sensors={"niv_citerne_mazout": None})
    yield server
    server.close()


@pytest.fixture
def log_stream():
    stream = io.StringIO()
    logs.setup("debug", secrets=(TOKEN, "ha-token-for-tests-0123456789"), stream=stream)
    yield stream
    logs.setup("info")


def settings(ha, fm, tmp_path, **kw) -> Settings:
    base = Settings(flowmon_url=fm.url, flowmon_token=fm.token, sensors=(Mapping(LEVEL, "niv_citerne_mazout"),), ha_api=ha.url + "/api",
                    ha_ws=ha.url.replace("http", "ws") + "/api/websocket", ha_token=ha.token, ha_mode="direct",
                    state_file=tmp_path / "state.json")
    return dataclasses.replace(base, **kw)


def clients(cfg, sleeps=None):
    sleeps = [] if sleeps is None else sleeps
    return HomeAssistant(cfg.ha_api, cfg.ha_ws, cfg.ha_token, timeout=5), Flowmon(cfg.flowmon_url, cfg.flowmon_token, sleep=sleeps.append, timeout=5)


def sent(fm) -> list[dict]:
    return [r for call in fm.calls if call for r in call]


# ============================================================================ fonctions pures
def test_non_numeric_states_give_nothing_never_zero():
    for state in ("unavailable", "unknown", "", "on", "nan", "inf", "-inf", None, True):
        assert numeric(state) is None, state
    assert numeric("0") == 0.0 and numeric("42.5") == 42.5 and numeric("-3") == -3.0


def test_extract_keeps_only_real_instants_after_start():
    start = at(0)
    rows = [{"state": "50", "last_changed": start.isoformat(), "last_updated": start.isoformat()},       # état initial horodaté « début » : écarté
            {"state": "unavailable", "last_changed": at(5).isoformat(), "last_updated": at(5).isoformat()},
            {"state": "49.5", "last_changed": at(7).isoformat(), "last_updated": at(9).isoformat()}]
    live = {"state": "49.5", "last_reported": at(20).isoformat()}
    assert extract_readings(rows, live, start) == [(at(7), 49.5), (at(9), 49.5), (at(20), 49.5)]
    assert extract_readings(rows, {"state": "unknown", "last_reported": at(30).isoformat()}, start) == [(at(7), 49.5), (at(9), 49.5)]
    assert extract_readings([], {"state": "12", "last_reported": "2026-12-09T08:00:00"}, start - dt.timedelta(hours=2)) == []   # sans fuseau : rien


# ============================================================================ passage complet
def test_first_pass_sends_history_and_live_report_then_only_new_readings(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    for minute, value in ((1, "80"), (2, "80"), (3, "79.5"), (4, "unavailable"), (6, "79"), (8, "79")):
        e.write(value, at(minute))
    cfg = settings(ha, fm, tmp_path)
    h, f = clients(cfg)
    report = run_pass(cfg, h, f, State(cfg.state_file), now=at(10))
    assert report.ok and report.accepted == 4
    assert [(r["ts"], r["value"]) for r in sent(fm)] == [(at(1).isoformat(), 80.0), (at(3).isoformat(), 79.5), (at(6).isoformat(), 79.0),
                                                         (at(8).isoformat(), 79.0)]    # 8 = last_reported (même valeur, pas de ligne d'historique)
    real = {t.isoformat() for t in e.reports}
    assert all(r["ts"] in real for r in sent(fm)), "un instant envoyé doit être un vrai rapport du capteur"
    assert json.loads(cfg.state_file.read_text())["cursors"] == {f"{LEVEL}|niv_citerne_mazout": at(8).isoformat()}

    # niveau stable : le capteur rapporte la même valeur ; seul last_reported avance
    fm.calls.clear()
    e.write("79", at(14))
    report = run_pass(cfg, h, f, State(cfg.state_file), now=at(15))
    assert [(r["ts"], r["value"]) for r in sent(fm)] == [(at(14).isoformat(), 79.0)]
    assert ha.history_calls[-1][1] == at(8)                       # l'historique est relu depuis le curseur
    # état initial fabriqué par HA (horodaté au début demandé = curseur) : jamais renvoyé
    assert at(8).isoformat() not in [r["ts"] for r in sent(fm)]

    # rien de nouveau : aucun appel à flowmon
    fm.calls.clear()
    report = run_pass(cfg, h, f, State(cfg.state_file), now=at(16))
    assert report.readings == 0 and fm.calls == []


def test_stable_sensor_that_reports_only_on_change_sends_nothing_new(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("60", at(1))
    cfg = settings(ha, fm, tmp_path)
    h, f = clients(cfg)
    run_pass(cfg, h, f, State(cfg.state_file), now=at(5))
    fm.calls.clear()
    report = run_pass(cfg, h, f, State(cfg.state_file), now=at(65))     # une heure sans rapport : le collecteur n'invente aucune lecture
    assert report.readings == 0 and fm.calls == []


def test_batches_respect_the_limit(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    for i in range(23):
        e.write(str(50 + i), at(i))
    cfg = settings(ha, fm, tmp_path, max_batch=10)
    run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(30))
    assert [len(c) for c in fm.calls] == [10, 10, 3]
    assert len(fm.stored) == 23


def test_rate_limit_waits_retry_after_then_resends(ha, fm, tmp_path, log_stream):
    ha.entity(LEVEL).write("50", at(1))
    fm.script = [(429, {"code": "rate_limited"}, {"Retry-After": "7"})]
    cfg = settings(ha, fm, tmp_path)
    sleeps = []
    report = run_pass(cfg, *clients(cfg, sleeps), State(cfg.state_file), now=at(2))
    assert sleeps == [7.0] and report.ok and report.accepted == 1 and len(fm.calls) == 2


def test_server_errors_back_off_then_give_up_without_moving_the_cursor(ha, fm, tmp_path, log_stream):
    ha.entity(LEVEL).write("50", at(1))
    fm.script = [(503, {}, {})] * 6
    cfg = settings(ha, fm, tmp_path)
    sleeps = []
    report = run_pass(cfg, *clients(cfg, sleeps), State(cfg.state_file), now=at(2))
    assert report.error and sleeps == [5.0, 10.0, 20.0, 40.0, 80.0]
    assert State(cfg.state_file).cursors == {}
    # au passage suivant, flowmon répond : la lecture part (pas de perte)
    report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(3))
    assert report.ok and report.accepted == 1


def test_reports_seen_during_an_internet_outage_are_kept_until_flowmon_confirms(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("40", at(1))
    cfg = settings(ha, fm, tmp_path)
    run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(2))
    for minute in (5, 10):                                                # deux rapports sans changement, flowmon injoignable
        e.write("40", at(minute))
        fm.script = [(503, {}, {})] * 6
        report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(minute + 1))
        assert report.error
    assert sorted(State(cfg.state_file).pending[cfg.sensors[0].key]) == [at(5), at(10)]
    fm.calls.clear()
    report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(12))
    assert report.ok and [r["ts"] for r in sent(fm)] == [at(5).isoformat(), at(10).isoformat()]
    assert State(cfg.state_file).pending == {}


def test_network_down_keeps_everything_for_later(ha, tmp_path, log_stream):
    ha.entity(LEVEL).write("50", at(1))
    down = FakeFlowmon(token=TOKEN, sensors={"niv_citerne_mazout": None})
    url = down.url
    down.close()                                                         # plus personne n'écoute : connexion refusée
    cfg = dataclasses.replace(settings(ha, down, tmp_path), flowmon_url=url)
    sleeps = []
    report = run_pass(cfg, *clients(cfg, sleeps), State(cfg.state_file), now=at(2))
    assert report.error and len(sleeps) == 5 and State(cfg.state_file).cursors == {}


def test_bad_token_stops_at_once(ha, fm, tmp_path, log_stream):
    ha.entity(LEVEL).write("50", at(1))
    cfg = settings(ha, fm, tmp_path, flowmon_token="fmi_" + "x" * 43)
    sleeps = []
    report = run_pass(cfg, *clients(cfg, sleeps), State(cfg.state_file), now=at(2))
    assert "401" in report.error and sleeps == [] and len(fm.calls) == 1
    assert State(cfg.state_file).cursors == {}
    assert "x" * 43 not in log_stream.getvalue()


def test_rejections_are_logged_and_only_final_ones_move_the_cursor(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("50", at(1))
    e.write("-2", at(2))                                                  # niveau négatif : refusé par flowmon (bad_value), définitif
    e.write("49", at(3))
    cfg = settings(ha, fm, tmp_path)
    run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(4))
    assert "bad_value" in log_stream.getvalue()
    assert State(cfg.state_file).cursors[f"{LEVEL}|niv_citerne_mazout"] == at(3)

    # capteur inconnu de flowmon : refus corrigeable -> curseur bloqué, lectures renvoyées au passage suivant
    other = Mapping("sensor.debit", "code_faux")
    d = ha.entity("sensor.debit", unit="L/h")
    d.write("10", at(1))
    d.write("11", at(2))
    cfg2 = dataclasses.replace(cfg, sensors=cfg.sensors + (other,))
    run_pass(cfg2, *clients(cfg2), State(cfg2.state_file), now=at(5))
    assert "unknown_sensor" in log_stream.getvalue() and other.key not in State(cfg2.state_file).cursors
    fm.sensors["code_faux"] = None                                        # corrigé dans flowmon
    fm.calls.clear()
    report = run_pass(cfg2, *clients(cfg2), State(cfg2.state_file), now=at(6))
    assert report.accepted == 2 and State(cfg2.state_file).cursors[other.key] == at(2)


def test_unit_mismatch_sends_nothing(ha, fm, tmp_path, log_stream):
    ha.entity(LEVEL, unit="cm").write("120", at(1))
    cfg = settings(ha, fm, tmp_path, sensors=(Mapping(LEVEL, "niv_citerne_mazout", unit="%"),))
    report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(2))
    assert fm.calls == [] and not report.ok and "unité" in log_stream.getvalue()


def test_unknown_entity_is_reported(ha, fm, tmp_path, log_stream):
    cfg = settings(ha, fm, tmp_path, sensors=(Mapping("sensor.absent", "niv_citerne_mazout"),))
    report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(2))
    assert fm.calls == [] and report.skipped == ["sensor.absent|niv_citerne_mazout"]


def test_without_websocket_history_changes_are_still_sent(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("50", at(1))
    e.write("50", at(9))
    ha.ws_enabled = False
    cfg = settings(ha, fm, tmp_path)
    report = run_pass(cfg, *clients(cfg), State(cfg.state_file), now=at(10))
    assert [r["ts"] for r in sent(fm)] == [at(1).isoformat()] and report.ok
    assert "last_reported" in log_stream.getvalue()


def test_catch_up_is_limited_and_says_so(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("70", at(0))
    cfg = settings(ha, fm, tmp_path, catchup_days=1)
    state = State(cfg.state_file)
    state.cursors[cfg.sensors[0].key] = at(-3 * 24 * 60)
    state.save()
    now = at(2 * 24 * 60)
    e.write("69", now - dt.timedelta(hours=2))
    run_pass(cfg, *clients(cfg), State(cfg.state_file), now=now)
    assert ha.history_calls[-1][1] == now - dt.timedelta(days=1)
    assert "perdue" in log_stream.getvalue()
    assert [r["ts"] for r in sent(fm)] == [(now - dt.timedelta(hours=2)).isoformat()]


def test_sending_twice_is_harmless(ha, fm, tmp_path, log_stream):
    ha.entity(LEVEL).write("50", at(1))
    cfg = settings(ha, fm, tmp_path)
    run_pass(cfg, *clients(cfg), State(tmp_path / "a.json"), now=at(2))
    report = run_pass(cfg, *clients(cfg), State(tmp_path / "b.json"), now=at(2))      # curseur perdu : tout est renvoyé
    assert report.duplicates == 1 and report.accepted == 0 and len(fm.stored) == 1


# ============================================================================ secrets
def test_tokens_never_reach_the_log(ha, fm, tmp_path, log_stream):
    logs.log.error("essai %s et %s", TOKEN, "Bearer ha-token-for-tests-0123456789")
    try:
        raise RuntimeError(f"échec avec {TOKEN}")
    except RuntimeError:
        logs.log.exception("trace")
    logs.log.warning("autre jeton fmi_AbC-123_xyz")
    text = log_stream.getvalue()
    assert TOKEN not in text and "ha-token-for-tests" not in text and "fmi_AbC" not in text and text.count("***") >= 4


def test_settings_repr_hides_secrets(ha, fm, tmp_path):
    text = repr(settings(ha, fm, tmp_path))
    assert TOKEN not in text and ha.token not in text


# ============================================================================ réglages
def _write(tmp_path, data) -> str:
    path = tmp_path / "options.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


def test_addon_mode_uses_the_supervisor(tmp_path):
    path = _write(tmp_path, {"flowmon_url": "https://flowmon.example/", "flowmon_token": TOKEN,
                             "sensors": [{"entity_id": "sensor.Niveau_Citerne", "sensor": "niv_citerne_mazout"}], "interval_minutes": 5})
    cfg = load(path, env={"SUPERVISOR_TOKEN": "sup-token-0123456789"})
    assert (cfg.ha_api, cfg.ha_ws, cfg.ha_mode) == ("http://supervisor/core/api", "ws://supervisor/core/websocket", "supervisor")
    assert cfg.flowmon_url == "https://flowmon.example" and cfg.sensors[0].entity_id == "sensor.niveau_citerne"
    assert cfg.state_file == tmp_path / "flowmon_collector_state.json" and cfg.catchup_days == 10


def test_script_mode_and_tokens_from_environment(tmp_path):
    path = _write(tmp_path, {"flowmon_url": "https://flowmon.example", "ha_url": "https://ha.example:8123/",
                             "sensors": [{"entity_id": "sensor.a", "sensor": "a", "unit": "%"}]})
    cfg = load(path, env={"FLOWMON_INGEST_TOKEN": TOKEN, "HA_TOKEN": "user-token-0123456789"})
    assert (cfg.ha_api, cfg.ha_ws, cfg.ha_mode) == ("https://ha.example:8123/api", "wss://ha.example:8123/api/websocket", "direct")
    assert cfg.flowmon_token == TOKEN and cfg.sensors[0].unit == "%"


@pytest.mark.parametrize("data, message", [
    ({"flowmon_token": TOKEN, "sensors": [{"entity_id": "sensor.a", "sensor": "a"}]}, "flowmon_url"),
    ({"flowmon_url": "https://f", "flowmon_token": "abc", "sensors": [{"entity_id": "sensor.a", "sensor": "a"}]}, "fmi_"),
    ({"flowmon_url": "https://f", "flowmon_token": TOKEN, "sensors": []}, "sensors"),
    ({"flowmon_url": "https://f", "flowmon_token": TOKEN, "sensors": [{"entity_id": "niveau", "sensor": "a"}]}, "entity_id"),
    ({"flowmon_url": "https://f", "flowmon_token": TOKEN, "sensors": [{"entity_id": "sensor.a", "sensor": "a"}], "interval_minutes": 0}, "interval"),
    ({"flowmon_url": "ftp://f", "flowmon_token": TOKEN, "sensors": [{"entity_id": "sensor.a", "sensor": "a"}]}, "http"),
])
def test_bad_settings_are_explained(tmp_path, data, message):
    with pytest.raises(ConfigError, match=message):
        load(_write(tmp_path, data), env={"SUPERVISOR_TOKEN": "s" * 20})


def test_no_home_assistant_access(tmp_path):
    with pytest.raises(ConfigError, match="Home Assistant"):
        load(_write(tmp_path, {"flowmon_url": "https://f", "flowmon_token": TOKEN, "sensors": [{"entity_id": "sensor.a", "sensor": "a"}]}), env={})


# ============================================================================ check
def test_check_describes_entities_and_probes_without_writing(ha, fm, tmp_path, log_stream):
    e = ha.entity(LEVEL)
    e.write("55", at(1))
    fm.sensors["planned_code"] = "not_ingestable"
    cfg = settings(ha, fm, tmp_path, sensors=(Mapping(LEVEL, "niv_citerne_mazout"), Mapping(LEVEL, "code_inconnu"),
                                              Mapping(LEVEL, "planned_code")))
    out = io.StringIO()
    code = check(cfg, *clients(cfg), out=out, now=at(30))
    text = out.getvalue()
    assert code == 1 and fm.stored == {}
    assert "unité : '%' ; state_class : 'measurement'" in text
    assert "niv_citerne_mazout : connu, reçoit des lectures" in text
    assert "code_inconnu : INCONNU" in text and "planned_code : REFUSE" in text
    assert "aucun rapport depuis plus de 15 min" in text
    assert TOKEN not in text


def test_check_reports_a_refused_token(ha, fm, tmp_path):
    ha.entity(LEVEL).write("55", at(1))
    cfg = settings(ha, fm, tmp_path, flowmon_token="fmi_" + "x" * 43)
    out = io.StringIO()
    assert check(cfg, *clients(cfg), out=out, now=at(2)) == 1 and "401" in out.getvalue()


def test_home_assistant_token_refused(ha, fm, tmp_path):
    cfg = settings(ha, fm, tmp_path, ha_token="wrong-token-0123456789")
    h, _ = clients(cfg)
    with pytest.raises(HAError, match="refuse"):
        h.config()
    with pytest.raises(HAError, match="jeton refusé"):
        h.live_states([LEVEL])


# ============================================================================ websocket
def test_websocket_frames_roundtrip():
    for size in (0, 5, 125, 126, 70000):
        payload = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
        frame = encode_frame(OP_TEXT, payload, mask=b"\x01\x02\x03\x04")
        pos = 0

        def read(n):
            nonlocal pos
            pos += n
            return frame[pos - n:pos]

        assert decode_frame(read) == (True, OP_TEXT, payload)


def test_sender_probe_needs_a_token(fm):
    with pytest.raises(SendError) as info:
        Flowmon(fm.url, "fmi_" + "y" * 43, sleep=lambda s: None).probe(["niv_citerne_mazout"])
    assert info.value.fatal


def test_logging_level_is_set():
    logs.setup("warning")
    assert logs.log.level == logging.WARNING
    logs.setup("info")
