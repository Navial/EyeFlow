"""Alertes du lot 1 SANS base de données : horaires (schedule.py), états heure par heure de chaque règle, cycle de vie (hystérésis), gravité, messages,
validation des réglages, textes et envoi des e-mails (notify.py, avec un faux SMTP). Voir NOTES_M.md §5.
"""
import datetime as dt
import logging
from zoneinfo import ZoneInfo

import pytest

from flowmon import alerts, notify
from flowmon import schedule as sched
from flowmon.alerts import BREACH, NORMAL, SKIP, UNKNOWN

UTC = dt.timezone.utc
TZ = ZoneInfo("Europe/Brussels")
H = dt.timedelta(hours=1)
WEEK = {"mon": ["06:00-22:00"], "tue": ["06:00-22:00"], "wed": ["06:00-22:00"], "thu": ["06:00-22:00"], "fri": ["06:00-22:00"], "sat": ["06:00-14:00"], "sun": []}
MONDAY = dt.datetime(2026, 11, 2, 0, tzinfo=TZ).astimezone(UTC)       # lundi 2 novembre 2026, minuit local


def local(y, mo, d, h=0, m=0):
    return dt.datetime(y, mo, d, h, m, tzinfo=TZ).astimezone(UTC)


# ============================================================================ horaires
def test_parse_and_format_hhmm():
    assert sched.parse_hhmm("06:30") == 390 and sched.parse_hhmm("6:05") == 365 and sched.parse_hhmm("24:00") == 1440
    for bad in ("24:01", "25:00", "06:60", "6h30", "", None, 630):
        assert sched.parse_hhmm(bad) is None
    assert sched.format_hhmm(1440) == "24:00" and sched.format_hhmm(5) == "00:05"


def test_weekly_accepts_file_and_api_shapes_and_sorts():
    errors = []
    file_shape = sched.normalize_weekly(WEEK, errors)
    api_shape = sched.normalize_weekly({"1": [["06:00", "22:00"]], "6": [["06:00", "14:00"]], "7": []}, errors)
    assert not errors
    assert file_shape[1] == [(360, 1320)] and file_shape[7] == [] and file_shape[6] == [(360, 840)]
    assert api_shape[1] == [(360, 1320)] and api_shape[2] == []
    split = sched.normalize_weekly({"1": [["12:00", "14:00"], ["06:00", "10:00"]]}, errors)
    assert split[1] == [(360, 600), (720, 840)]


def test_weekly_validation_errors_are_all_reported():
    errors = []
    sched.normalize_weekly({"1": [["10:00", "09:00"]], "2": [["06:00", "10:00"], ["09:00", "12:00"]], "3": [["06:00", "25:00"]], "9": [["06:00", "07:00"]]}, errors)
    text = " | ".join(errors)
    assert len(errors) >= 4 and "se chevauchent" in text
    with pytest.raises(sched.ScheduleError) as exc:
        sched.normalize_weekly({"1": [["10:00", "09:00"]]})
    assert exc.value.errors


def test_night_shift_is_two_intervals_with_24h_end():
    schedule = sched.make_schedule("Europe/Brussels", {"1": [["22:00", "24:00"]], "2": [["00:00", "06:00"], ["22:00", "24:00"]]})
    assert schedule.weekly[1] == [(1320, 1440)]
    assert schedule.is_open(local(2026, 11, 2, 23, 30)) is True                  # lundi 23:30
    assert schedule.is_open(local(2026, 11, 3, 0, 0)) is True                    # mardi 00:00 : le poste continue
    assert schedule.is_open(local(2026, 11, 3, 6, 0)) is False                   # fin exclue
    assert schedule.to_api()["weekly"]["1"] == [["22:00", "24:00"]]


def test_is_open_and_hour_states_follow_local_time_through_dst():
    schedule = sched.make_schedule("Europe/Brussels", WEEK)
    assert schedule.declared and schedule.is_open(local(2026, 11, 2, 6)) is True and schedule.is_open(local(2026, 11, 2, 5, 59)) is False
    assert schedule.is_open(local(2026, 11, 2, 22)) is False
    assert schedule.hour_state(local(2026, 11, 2, 12)) == "open" and schedule.hour_state(local(2026, 11, 2, 2)) == "closed"
    assert sched.make_schedule("Europe/Brussels", {"1": [["06:30", "10:00"]]}).hour_state(local(2026, 11, 2, 6)) == "partial"
    # été : 06:00 locale = 04:00 UTC ; hiver : 06:00 locale = 05:00 UTC (le planning est en heure LOCALE)
    assert schedule.is_open(dt.datetime(2026, 7, 6, 4, tzinfo=UTC)) is True and schedule.is_open(dt.datetime(2026, 7, 6, 3, tzinfo=UTC)) is False
    assert schedule.is_open(dt.datetime(2026, 12, 7, 5, tzinfo=UTC)) is True and schedule.is_open(dt.datetime(2026, 12, 7, 4, tzinfo=UTC)) is False


def test_undeclared_schedule_is_unknown_never_closed():
    schedule = sched.make_schedule("Europe/Brussels", None)
    assert schedule.declared is False and schedule.is_open(local(2026, 11, 2, 12)) is None
    assert schedule.hour_state(local(2026, 11, 2, 12)) is None and schedule.open_minutes(local(2026, 11, 2, 12)) is None
    assert schedule.to_api()["declared"] is False


def test_closures_closed_and_open_days_and_overlap_precedence():
    closures = [{"from": "2026-11-11", "to": "2026-11-11", "label": "Armistice"},
                {"from": "2026-11-07", "to": "2026-11-08", "label": "Samedi exceptionnel", "kind": "open"}]
    schedule = sched.make_schedule("Europe/Brussels", WEEK, closures)
    assert schedule.is_open(local(2026, 11, 11, 12)) is False and schedule.is_closed_day(dt.date(2026, 11, 11))
    assert schedule.is_open(local(2026, 11, 8, 3)) is True                       # dimanche d'ouverture exceptionnelle : ouvert toute la journée
    assert not schedule.is_closed_day(dt.date(2026, 11, 8)) and schedule.closure_on(dt.date(2026, 11, 8)).kind == "open"
    # des périodes qui se recoupent sont acceptées : la plus courte l'emporte (un férié dans une fermeture annuelle)
    nested = sched.make_schedule("Europe/Brussels", WEEK, [{"from": "2026-12-24", "to": "2027-01-02", "label": "Fermeture annuelle"},
                                                           {"from": "2026-12-28", "to": "2026-12-28", "label": "Ouvert", "kind": "open"},
                                                           {"from": "2026-12-25", "to": "2026-12-25", "label": "Noël"}])
    assert nested.closure_on(dt.date(2026, 12, 28)).label == "Ouvert" and nested.is_open(local(2026, 12, 28, 3)) is True
    assert nested.closure_on(dt.date(2026, 12, 25)).label == "Noël" and nested.closure_on(dt.date(2026, 12, 30)).label == "Fermeture annuelle"
    assert nested.closure_on(dt.date(2027, 1, 3)) is None
    same_span_open_wins = sched.make_schedule("Europe/Brussels", WEEK, [{"from": "2026-11-02", "to": "2026-11-02", "label": "F"},
                                                                        {"from": "2026-11-02", "to": "2026-11-02", "label": "O", "kind": "open"}])
    assert same_span_open_wins.closure_on(dt.date(2026, 11, 2)).kind == "open"


def test_closure_validation():
    errors = []
    sched.normalize_closures([{"from": "2026-11-12", "to": "2026-11-11"}, {"from": "pas une date", "to": "2026-11-11"}, {"from": "2026-11-01", "kind": "autre"},
                              {"from": "2026-11-20", "label": "x" * 500}, "texte"], errors)
    assert len(errors) == 5
    assert sched.normalize_closures([{"from": "2026-11-11"}])[0].date_to == dt.date(2026, 11, 11)     # `to` absent = un seul jour


def test_site_block_validation_reports_file_errors():
    assert sched.validate_site_schedule({}) == []
    assert sched.validate_site_schedule({"hours": WEEK, "closures": [{"from": "2026-11-11", "to": "2026-11-11"}]}) == []
    assert sched.validate_site_schedule({"hours": {"mon": ["22:00-06:00"]}})                     # pas de passage minuit : deux intervalles
    assert sched.validate_site_schedule({"closures": [{"from": "2026-13-01"}]})


# ============================================================================ cycle de vie
def steps(pattern, start=MONDAY):
    """'..XX..?' : . = normal, X = breach, ? = inconnu, - = non applicable."""
    states = {".": NORMAL, "X": BREACH, "?": UNKNOWN, "-": SKIP}
    return [(start + i * H, states[c], {"value": float(i)} if c == "X" else None) for i, c in enumerate(pattern)]


def spans(episodes):
    return [(int((e.started_at - MONDAY) / H), None if e.ended_at is None else int((e.ended_at - MONDAY) / H)) for e in episodes]


def test_episode_opens_after_min_hours_and_starts_at_the_first_hour():
    assert spans(alerts.track_episodes(steps("..X..X...XX..."), min_hours=2, clear_hours=2)) == [(9, 11)]
    assert spans(alerts.track_episodes(steps("..X..X...XX..."), min_hours=1, clear_hours=2)) == [(2, 3), (5, 6), (9, 11)]


def test_hysteresis_one_normal_hour_does_not_close_but_clear_hours_do():
    episodes = alerts.track_episodes(steps("XXX.XXX..."), min_hours=2, clear_hours=2)
    assert spans(episodes) == [(0, 7)] and episodes[0].hours == 7                        # un seul `.` entre deux séries : pas de clôture
    assert spans(alerts.track_episodes(steps("XXX..XXX"), min_hours=2, clear_hours=2)) == [(0, 3), (5, None)]


def test_unknown_hours_are_neutral_and_break_an_opening_series():
    assert spans(alerts.track_episodes(steps("X?X"), min_hours=2, clear_hours=2)) == []                       # inconnu : la série d'ouverture est interrompue
    assert spans(alerts.track_episodes(steps("XX??.."), min_hours=2, clear_hours=2)) == [(0, 4)]              # inconnu ne ferme pas ni ne compte pour la clôture
    assert spans(alerts.track_episodes(steps("XX?.?."), min_hours=2, clear_hours=2)) == [(0, 3)]


def test_skipped_hours_are_neutral_both_ways():
    assert spans(alerts.track_episodes(steps("XX---.."), min_hours=2, clear_hours=2)) == [(0, 5)]
    assert spans(alerts.track_episodes(steps("X--X"), min_hours=2, clear_hours=2)) == [(0, None)]            # SKIP ne casse pas la série d'ouverture


def test_open_episode_carried_into_the_window_and_still_open_at_the_end():
    carry = MONDAY - 5 * H
    open_one = alerts.track_episodes(steps("...."), min_hours=2, clear_hours=2, carry=carry)
    assert spans(open_one) == [(-5, 0)]                                                      # la fenêtre commence par 2 heures normales : refermé à la première
    still = alerts.track_episodes(steps("XX"), min_hours=2, clear_hours=2, carry=carry)
    assert still[0].ended_at is None and still[0].started_at == carry and still[0].hours == 7


def test_episode_peak_and_breach_hours():
    episode = alerts.track_episodes(steps("..XXXX.."), min_hours=2, clear_hours=2)[0]
    assert episode.peak == 5.0 and episode.breach_hours == 4 and episode.last["value"] == 5.0


# ============================================================================ règles
def series_of(values, start=MONDAY):
    return {start + i * H: v for i, v in enumerate(values) if v is not None}


def test_no_data_rule_marks_missing_hours_after_the_first_value_only():
    hours = [MONDAY + i * H for i in range(6)]
    got = alerts.no_data_steps(series_of([None, 1, 1, None, None, 1]), hours, first_ts=MONDAY + H)
    assert [s for _, s, _ in got] == [SKIP, NORMAL, NORMAL, BREACH, BREACH, NORMAL]
    assert [s for _, s, _ in alerts.no_data_steps({}, hours, None)] == [SKIP] * 6               # flux jamais mesuré : pas d'alerte
    episodes = alerts.track_episodes(alerts.no_data_steps(series_of([1, None, None, None, 1, 1]), hours, MONDAY), min_hours=3, clear_hours=2)
    assert len(episodes) == 1 and episodes[0].hours == 3


def test_zero_is_a_value_not_an_absence():
    hours = [MONDAY + i * H for i in range(3)]
    assert [s for _, s, _ in alerts.no_data_steps(series_of([0, 0, 0]), hours, MONDAY)] == [NORMAL] * 3
    assert [s for _, s, _ in alerts.max_exceeded_steps(series_of([0, None, 5]), hours, 4)] == [NORMAL, UNKNOWN, BREACH]


def history(day_fn, days=16):
    """Série horaire de `days` jours depuis le lundi 2 nov : valeur = day_fn(heure locale, date)."""
    out = {}
    for i in range(days * 24):
        ts = MONDAY + i * H
        loc = ts.astimezone(TZ)
        out[ts] = day_fn(loc)
    return out


def test_off_hours_rule_basic_threshold_and_neutral_hours():
    schedule = sched.make_schedule("Europe/Brussels", WEEK)
    # usine : 40 kWh/h en ouverture, 0,6 la nuit ; une consommation de nuit de 20 kWh/h (> 35 % x 40 = 14) est anormale
    series = history(lambda loc: 40.0 if schedule.is_open(loc.astimezone(UTC)) else 0.6, days=18)
    night = local(2026, 11, 17, 23)                                                          # mardi 17 novembre 23:00 (fermé)
    series[night] = 20.0
    series[night + H] = 20.0
    hours = [local(2026, 11, 17, 21) + i * H for i in range(6)]                              # 21:00..02:00
    got = {h: s for h, s, _ in alerts.off_hours_steps(series, hours, schedule, 0.35)}
    assert got[local(2026, 11, 17, 21)] == SKIP                                              # ouvert
    assert got[local(2026, 11, 17, 22)] == NORMAL and got[night] == BREACH and got[night + H] == BREACH
    assert got[night + 2 * H] == NORMAL


def test_off_hours_rule_ignores_a_declared_closure_day_and_missing_values():
    schedule = sched.make_schedule("Europe/Brussels", WEEK, [{"from": "2026-11-17", "to": "2026-11-17", "label": "Arrêt"}])
    series = history(lambda loc: 40.0 if schedule.is_open(loc.astimezone(UTC)) else 0.6, days=16)
    got = alerts.off_hours_steps({**series, local(2026, 11, 17, 23): 30.0}, [local(2026, 11, 17, 23)], schedule, 0.35)
    assert got[0][1] == SKIP                                                                 # jour de fermeture déclaré : arrêt planifié
    plain = sched.make_schedule("Europe/Brussels", WEEK)
    missing = {k: v for k, v in series.items() if k != local(2026, 11, 17, 23)}
    assert alerts.off_hours_steps(missing, [local(2026, 11, 17, 23)], plain, 0.35)[0][1] == UNKNOWN


def test_off_hours_rule_needs_declared_schedule_and_reference_history():
    series = history(lambda loc: 40.0 if 6 <= loc.hour < 22 else 0.6, days=16)
    undeclared = sched.make_schedule("Europe/Brussels", None)
    assert alerts.off_hours_steps(series, [local(2026, 11, 17, 23)], undeclared, 0.35) == []         # règle inactive, jamais « toujours fermé »
    schedule = sched.make_schedule("Europe/Brussels", WEEK)
    short = {ts: v for ts, v in series.items() if ts < MONDAY + 30 * H}                              # trop peu d'heures de référence
    assert alerts.off_hours_steps({**short, local(2026, 11, 3, 23): 30.0}, [local(2026, 11, 3, 23)], schedule, 0.35)[0][1] == SKIP


def test_off_hours_rule_does_not_alert_on_equipment_that_always_runs():
    """Un socle de nuit élevé mais HABITUEL (chaudière, compresseur) ne lève pas d'alerte ; une hausse franche au-dessus de son habitude, si."""
    schedule = sched.make_schedule("Europe/Brussels", WEEK)
    series = history(lambda loc: 4.5 if schedule.is_open(loc.astimezone(UTC)) else 2.9, days=16)       # nuit = 64 % du niveau d'ouverture (> 35 %)
    hour = local(2026, 11, 17, 23)
    assert alerts.off_hours_steps(series, [hour], schedule, 0.35)[0][1] == NORMAL
    series[hour] = 6.0                                                                       # > 1,5 x l'habituel de nuit (2,9) et > 35 % du niveau d'ouverture
    state, info = alerts.off_hours_steps(series, [hour], schedule, 0.35)[0][1:]
    assert state == BREACH and info["usual"] == pytest.approx(2.9) and info["baseline"] == pytest.approx(4.5)


def test_abnormal_high_uses_same_weekday_and_hour_of_previous_weeks():
    series = history(lambda loc: 10.0 + (loc.hour % 3) * 0.1 + (0.0 if loc.weekday() < 5 else -5.0), days=60)
    target = local(2026, 12, 14, 9)                                                          # lundi, 6 lundis de référence précédents au moins
    assert alerts.abnormal_high_steps(series, [target], TZ, None, 4.0, 10.0)[0][1] == NORMAL
    series[target] = 25.0
    state, info = alerts.abnormal_high_steps(series, [target], TZ, None, 4.0, 10.0)[0][1:]
    assert state == BREACH and info["median"] == pytest.approx(10.0, abs=0.2) and info["limit"] < 25.0
    series[target] = 10.5                                                                    # sous la marge minimale de 10 % : pas d'alerte
    assert alerts.abnormal_high_steps(series, [target], TZ, None, 4.0, 10.0)[0][1] == NORMAL


def test_abnormal_high_needs_four_reference_points_and_skips_closure_days():
    series = history(lambda loc: 10.0, days=16)
    early = local(2026, 11, 16, 9)                                                           # une seule semaine de recul
    assert alerts.abnormal_high_steps({**series, early: 99.0}, [early], TZ, None, 4.0, 10.0)[0][1] == SKIP
    long = history(lambda loc: 10.0, days=60)
    day = local(2026, 12, 14, 9)
    schedule = sched.make_schedule("Europe/Brussels", WEEK, [{"from": "2026-12-14", "to": "2026-12-14"}])
    assert alerts.abnormal_high_steps({**long, day: 99.0}, [day], TZ, schedule, 4.0, 10.0)[0][1] == SKIP
    # un point de référence tombé un jour de fermeture n'en est pas un
    schedule = sched.make_schedule("Europe/Brussels", WEEK, [{"from": "2026-11-09", "to": "2026-11-09"}, {"from": "2026-11-16", "to": "2026-11-16"}])
    assert alerts.abnormal_high_steps({**long, day: 99.0}, [day], TZ, schedule, 4.0, 10.0)[0][1] == BREACH


def test_max_exceeded_threshold_is_strict():
    hours = [MONDAY + i * H for i in range(3)]
    assert [s for _, s, _ in alerts.max_exceeded_steps(series_of([37, 37.01, 12]), hours, 37)] == [NORMAL, BREACH, NORMAL]


def test_stock_low_threshold_capacity_and_unknown_level():
    hours = [MONDAY + i * H for i in range(4)]
    got = alerts.stock_low_steps({hours[0]: 2000.0, hours[1]: 1799.0, hours[3]: 1800.0}, hours, 12000.0, 15.0)
    assert [s for _, s, _ in got] == [NORMAL, BREACH, UNKNOWN, NORMAL]                       # niveau absent : jamais « à zéro »
    assert got[1][2]["pct"] == pytest.approx(14.99, abs=0.01) and got[1][2]["limit"] == 1800.0
    assert alerts.stock_low_steps({hours[0]: 1.0}, hours, None, 15.0) == []                  # capacité inconnue : règle non applicable


# ============================================================================ gravité, détail, messages
def episode(hours=1, min_pct=None):
    start = MONDAY
    e = alerts.Episode(start, start + (hours - 1) * H)
    e.min_pct = min_pct
    return e


def test_severity_escalation_and_manual_override():
    params = {"critical_hours": 12, "low_pct": 15.0}
    assert alerts.severity_for("no_data", episode(11), params, None, {}) == "warning"
    assert alerts.severity_for("no_data", episode(12), params, None, {}) == "critical"
    assert alerts.severity_for("no_data", episode(12), params, "info", {}) == "info"           # la gravité réglée à la main n'est plus montée
    assert alerts.severity_for("stock_low", episode(3, 7.6), params, None, {"min_pct": 7.6}) == "warning"
    assert alerts.severity_for("stock_low", episode(3, 7.4), params, None, {"min_pct": 7.4}) == "critical"      # sous la moitié du seuil
    assert alerts.severity_for("source_fallback", episode(), {}, None, {"fallback_to": "x"}) == "info"
    assert alerts.severity_for("source_fallback", episode(), {}, None, {}) == "critical"        # plus aucune source
    assert alerts.severity_for("source_drift", episode(), {}, None, {}) == "warning"


def test_detail_keeps_the_extremes_between_evaluations():
    e = alerts.Episode(MONDAY, MONDAY + 2 * H)
    e.add(MONDAY + 2 * H, {"value": 20.0, "max": 15.0})
    first = alerts.episode_detail("max_exceeded", e, "L", {}, None)
    assert first["observed"] == 20.0 and first["max"] == 15.0 and first["peak"] == 20.0 and first["unit"] == "L"
    later = alerts.Episode(MONDAY, MONDAY + 3 * H)
    later.add(MONDAY + 3 * H, {"value": 16.0, "max": 15.0})
    assert alerts.episode_detail("max_exceeded", later, "L", {}, first)["peak"] == 20.0         # le pic ne recule jamais
    stock = alerts.Episode(MONDAY, MONDAY)
    stock.add(MONDAY, {"level": 1616.0, "limit": 1800.0, "capacity": 12000.0, "pct": 13.47})
    detail = alerts.episode_detail("stock_low", stock, "kg", {"low_pct": 15.0}, None)
    assert detail["observed"] == 1616.0 and detail["expected"] == 1800.0 and detail["threshold_pct"] == 15.0 and detail["min_pct"] == 13.5


def test_message_keys_and_params_match_the_front_registry():
    """Clés `alerts.msg.*` et paramètres BRUTS lus par frontend/src/features/alerts/messages.ts (NOTES_M.md §5.8)."""
    fallback = {"source_name": "A", "source_names": {"en": "A"}, "since": "2026-11-17T13:00:00+00:00", "fallback_to": "b", "fallback_to_name": "B",
                "fallback_to_names": {"en": "B"}}
    cases = {
        "no_data": ({"hours": 4, "since": "x"}, "alerts.msg.no_data", {"hours", "since"}),
        "off_hours_consumption": ({"observed": 6.2, "expected": 3.7, "unit": "kWh", "hours": 6}, "alerts.msg.off_hours_consumption", {"value", "expected", "unit", "hours"}),
        "abnormal_high": ({"observed": 18.3, "expected": 14.5, "median": 10.7, "unit": "kWh", "hours": 2}, "alerts.msg.abnormal_high", {"value", "expected", "unit", "hours"}),
        "max_exceeded": ({"observed": 18.3, "max": 17.0, "unit": "kWh", "hours": 7}, "alerts.msg.max_exceeded", {"value", "max", "unit", "hours"}),
        "stock_low": ({"observed": 1616.6, "expected": 1800.0, "capacity": 12000.0, "pct": 13.5, "threshold_pct": 15.0, "unit": "kg"}, "alerts.msg.stock_low",
                      {"level", "threshold", "unit"}),
        "source_fallback": (fallback, "alerts.msg.source_fallback", {"source", "other", "since"}),
        "source_drift": ({"source_name": "A", "against_name": "B", "gap_pct": 20.8, "tolerance_pct": 15}, "alerts.msg.source_drift", {"source", "other", "gap_pct", "tolerance_pct"}),
    }
    for rule, (detail, key, names) in cases.items():
        message = alerts.message_of(rule, detail)
        assert message["key"] == key and names <= set(message["params"]), rule
    stock = alerts.message_of("stock_low", cases["stock_low"][0])["params"]
    assert stock["level"] == 1616.6 and stock["threshold"] == 1800.0 and stock["unit"] == "kg"          # même unité pour le niveau et le seuil
    none = alerts.message_of("source_fallback", {"source_name": "A", "since": "x"})
    assert none["key"] == "alerts.msg.source_none" and "other" not in none["params"]
    assert alerts.message_of("no_data", {})["params"] == {"hours": None, "since": None}       # absent = None, jamais 0


# ============================================================================ réglages des règles
def test_rule_registry_defaults_match_the_contract():
    assert alerts.RULES["no_data"].defaults()["hours"] == 3 and alerts.RULES["off_hours_consumption"].defaults()["ratio"] == 0.35
    assert alerts.RULES["abnormal_high"].defaults()["k"] == 4.0 and alerts.RULES["stock_low"].defaults()["low_pct"] == 15.0
    assert {code: [p.key for p in r.params] for code, r in alerts.RULES.items()} == {          # codes de réglages lus par l'interface (NOTES_M.md §5.8)
        "no_data": ["hours", "critical_hours", "clear_hours"], "off_hours_consumption": ["ratio", "min_hours", "clear_hours"],
        "abnormal_high": ["k", "min_hours", "min_excess_pct", "clear_hours"], "max_exceeded": ["min_hours", "clear_hours"], "stock_low": ["low_pct", "clear_hours"],
        "source_fallback": [], "source_drift": []}
    assert set(alerts.RULES) == {"no_data", "off_hours_consumption", "abnormal_high", "max_exceeded", "stock_low", "source_fallback", "source_drift"}
    for definition in alerts.RULES.values():
        for p in definition.params:
            assert p.min <= p.default <= p.max and p.schema().keys() == {"key", "type", "min", "max", "unit"}


def test_validate_rule_update_keeps_only_differences_and_reports_every_error():
    enabled, severity, stored = alerts.validate_rule_update("no_data", True, "warning", {"hours": 3, "critical_hours": 24, "clear_hours": 2})
    assert enabled is True and severity is None and stored == {"critical_hours": 24}          # défaut = rien d'enregistré
    assert alerts.validate_rule_update("no_data", False, "critical", {})[:2] == (False, "critical")
    with pytest.raises(alerts.RuleError) as exc:
        alerts.validate_rule_update("no_data", "oui", "grave", {"hours": 0.5, "bidon": 1, "critical_hours": True})
    assert len(exc.value.errors) == 5
    with pytest.raises(alerts.RuleError):
        alerts.validate_rule_update("inconnue", True, "info", {})
    with pytest.raises(alerts.RuleError):
        alerts.validate_rule_update("no_data", True, "info", {"hours": 49})                  # borne max incluse = 48
    assert alerts.validate_rule_update("no_data", True, "info", {"hours": 48})[2] == {"hours": 48}
    assert alerts.merge_params("abnormal_high", {"k": 6})["k"] == 6 and alerts.merge_params("abnormal_high", None)["min_excess_pct"] == 10.0


# ============================================================================ e-mails
ENV = {"FLOWMON_SMTP_HOST": "smtp.example.test", "FLOWMON_SMTP_PORT": "2525", "FLOWMON_SMTP_USER": "alertes@example.test",
       "FLOWMON_SMTP_PASSWORD": "s3cret-pw", "FLOWMON_SMTP_FROM": "flowmon@example.test"}


def test_smtp_settings_from_environment():
    assert notify.smtp_settings({}) is None and notify.smtp_settings({"FLOWMON_SMTP_HOST": "  "}) is None
    s = notify.smtp_settings(ENV)
    assert (s.host, s.port, s.user, s.sender, s.starttls) == ("smtp.example.test", 2525, "alertes@example.test", "flowmon@example.test", True)
    assert notify.smtp_settings({**ENV, "FLOWMON_SMTP_STARTTLS": "off"}).starttls is False
    assert notify.smtp_settings({"FLOWMON_SMTP_HOST": "h", "FLOWMON_SMTP_PORT": "abc"}).port == 587
    assert notify.smtp_settings({"FLOWMON_SMTP_HOST": "h", "FLOWMON_SMTP_USER": "me@x.test"}).sender == "me@x.test"
    assert "s3cret-pw" not in repr(s) and "s3cret-pw" not in str(s)                          # jamais le mot de passe dans une trace
    assert notify.public_url({"FLOWMON_PUBLIC_URL": "https://flow.example.test/"}) == "https://flow.example.test" and notify.public_url({}) is None


def test_scrub_removes_the_password_from_error_texts():
    s = notify.smtp_settings(ENV)
    assert "s3cret-pw" not in notify._scrub("AUTH failed for s3cret-pw", s) and "***" in notify._scrub("AUTH failed for s3cret-pw", s)


ALERTS = [
    {"rule": "no_data", "severity": "critical", "started_at": MONDAY, "entity_name": "Osmoseur", "detail": {"hours": 14, "since": "2026-11-18T07:00:00+00:00"}},
    {"rule": "stock_low", "severity": "warning", "started_at": MONDAY, "entity_name": "Silo de billes", "detail": {"observed": 1616.6, "expected": 1800.0, "pct": 13.5, "unit": "kg"}},
    {"rule": "source_fallback", "severity": "info", "started_at": MONDAY, "entity_name": None,
     "detail": {"source_name": "Grid meter (main)", "source_names": {"fr": "Compteur réseau (principal)"}, "fallback_to": "b", "fallback_to_name": "Backup",
                "fallback_to_names": {"fr": "Secours"}, "since": "2026-11-17T13:00:00+00:00"}},
]


@pytest.mark.parametrize("lang", ["en", "fr", "it"])
def test_email_text_is_complete_in_every_language(lang):
    subject, body = notify.render_email(lang, "Usine démo", ALERTS, "https://flow.example.test", "warning", TZ)
    assert subject.startswith("[flowmon]") and "3" in subject and "Usine démo" in subject
    assert "https://flow.example.test/#/alerts" in body and "Osmoseur" in body and "Silo de billes" in body
    for bad in ("None", "{", "}", "alerts.msg", "undefined", "nan"):
        assert bad not in body, (lang, bad, body)
    assert body.index("Osmoseur") < body.index("Silo de billes") or body.index("Silo de billes") < body.index("Osmoseur")      # groupé par équipement
    assert "1617" in body and "1800" in body
    assert "\r" not in body and not body.endswith("\n\n")


def test_email_french_wording_and_localised_source_names():
    _, body = notify.render_email("fr", "Usine démo", ALERTS, None, "warning", TZ)
    assert "Aucune valeur depuis 14 h" in body and "Stock bas" in body and "Compteur réseau (principal)" in body and "Secours" in body
    assert "#/alerts" not in body                                                            # pas d'adresse publique : pas de lien
    assert "13,5" in body                                                                    # virgule décimale
    subject, _ = notify.render_email("fr", "Usine", ALERTS[:1], None, "info", TZ)
    assert subject == "[flowmon] 1 nouvelle(s) alerte(s) — Usine"
    assert notify.render_message("xx", "no_data", {"hours": 3, "since": None}, TZ).startswith("No value")                       # langue inconnue : anglais, sans inventer de date


def test_render_message_never_prints_a_missing_number_as_zero():
    text = notify.render_message("en", "max_exceeded", {"observed": None, "max": 15, "unit": "L"}, TZ)
    assert "None" not in text and " 0 " not in text


class FakeSMTP:
    sent = []
    fail = None

    def __init__(self, host, port, timeout=None):
        self.host, self.port, self.logged_in, self.tls = host, port, None, False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.tls = True

    def login(self, user, password):
        self.logged_in = (user, password)

    def send_message(self, message):
        if FakeSMTP.fail:
            raise FakeSMTP.fail
        FakeSMTP.sent.append((self, message))


def test_send_mail_uses_starttls_and_login_without_a_real_server(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], None
    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    message = notify.EmailMessage()
    message["Subject"], message["From"], message["To"] = "s", "a@x.test", "b@x.test"
    message.set_content("corps")
    notify.send_mail(notify.smtp_settings(ENV), message)
    server, got = FakeSMTP.sent[0]
    assert (server.host, server.port, server.tls, server.logged_in) == ("smtp.example.test", 2525, True, ("alertes@example.test", "s3cret-pw")) and got["To"] == "b@x.test"
    FakeSMTP.sent = []
    notify.send_mail(notify.smtp_settings({**ENV, "FLOWMON_SMTP_STARTTLS": "0", "FLOWMON_SMTP_USER": ""}), message)
    assert FakeSMTP.sent[0][0].tls is False and FakeSMTP.sent[0][0].logged_in is None


def test_logging_never_contains_the_password(caplog):
    caplog.set_level(logging.DEBUG)
    s = notify.smtp_settings(ENV)
    logging.getLogger("flowmon.notify").info("réglages : %s", s)
    assert "s3cret-pw" not in caplog.text


# ============================================================================ fichier d'usine : horaires et seuil de stock bas
def _config_errors(mutator):
    import yaml
    from pathlib import Path
    from flowmon.config import normalize, validate
    raw = yaml.safe_load((Path(__file__).resolve().parents[2] / "config" / "usine_demo.yaml").read_text(encoding="utf-8"))
    mutator(raw)
    return validate(normalize(raw))[0]


def test_demo_file_declares_hours_closures_max_and_low_pct():
    from pathlib import Path
    from flowmon.config import read_config
    cfg = read_config(Path(__file__).resolve().parents[2] / "config" / "usine_demo.yaml")
    schedule = sched.make_schedule(cfg["site"]["timezone"], cfg["site"]["hours"], cfg["site"]["closures"])
    assert schedule.declared and schedule.is_open(local(2026, 11, 18, 4)) and not schedule.is_open(local(2026, 11, 18, 22)) and not schedule.is_open(local(2026, 11, 22, 12))
    assert [str(c.date_from) for c in schedule.closures] == ["2026-11-11", "2026-12-25", "2027-01-01"]
    flows = {f["code"]: f for f in cfg["flows"]}
    assert flows["fournisseur_mazout>citerne_mazout:mazout"]["low_pct"] == 20 and flows["tableau_elec>compresseur:elec"]["max"] == 37
    assert flows["citerne_mazout>chaudiere:mazout"]["max"] == 60 and flows["injection_pv"]["usage"] == "transit"


def test_file_validation_rejects_bad_hours_closures_and_low_pct():
    ok = _config_errors(lambda raw: None)
    assert ok == []
    assert any("site" in e for e in _config_errors(lambda raw: raw["site"].update(hours={"mon": ["22:00-06:00"]})))
    assert any("site" in e for e in _config_errors(lambda raw: raw["site"].update(hours={"lundi": ["06:00-22:00"]})))
    assert any("site" in e for e in _config_errors(lambda raw: raw["site"].update(closures=[{"from": "2026-12-02", "to": "2026-12-01"}])))
    def low(value):
        def mutate(raw):
            next(f for f in raw["flows"] if f.get("to") == "citerne_mazout" and f.get("usage") == "storage")["low_pct"] = value
        return _config_errors(mutate)
    assert low(20) == [] and low(0.5) == []
    for bad in (0, 100, -3, "vingt", True):
        assert any("low_pct" in e for e in low(bad)), bad

    def on_consumption(raw):
        next(f for f in raw["flows"] if f.get("to") == "compresseur" and f.get("resource") == "elec")["low_pct"] = 20
    assert any("low_pct" in e and "storage" in e for e in _config_errors(on_consumption))
    assert _config_errors(lambda raw: raw["site"].update(hours=None, closures=None)) == []             # sans horaires : valide, règle inactive
