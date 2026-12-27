"""Executable ports of every N1 scenario; only synthetic SQLite files."""

from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from fractions import Fraction as F
from itertools import permutations
import json
from pathlib import Path
from threading import Event

import pytest

from custom_components.eleconomy.engine.model import HALF, HOUR, SECOND, Reading, bounds, instant
from custom_components.eleconomy.engine.tariffs import effective_at
from custom_components.eleconomy.nucleus.imports import Imports
from custom_components.eleconomy.nucleus.proofs import Cell, Series, cell, mean_watts, proof_id, statistic
from custom_components.eleconomy.nucleus.store import Change, Stale, Store

J = date(2026, 12, 5)
M = Series("general", 1, meter="synthetic-main")
STAT = Series(M.source, M.epoch, "statistics", meter=M.meter)
RAW = Series(M.source, M.epoch, "recorder", meter=M.meter)
W = Series("watts", 1, role="power")
OFF = Series("official", 1, "official", meter=M.meter, authority="fixture-official")
CURVE = Series("curve", 1, "curve", meter=M.meter, authority=OFF.authority)
FILE = Series("declared", 1, "file", meter=M.meter)
HPHC = {"hp": ".17568", "hc": ".135828"}
FIXTURES = json.loads((Path(__file__).parent / "reference/nucleus_n1/cases.json").read_text())


def test_contiguous_cells_keep_exact_cost_across_tariff_edges(tmp_path):
    lab = Lab(tmp_path / "edges.sqlite")
    lab.hc()
    lab.price(".271", at="08:00", version=2)
    lab.put([("04:00", "05:00", F(1, 3)), ("05:00", "05:59", F(2, 7)),
             ("05:59", "06:01", F(1, 11)), ("06:01", "07:00", 1),
             ("07:00", "08:00", 2), ("08:00", "09:00", F(1, 7)),
             ("09:00", "10:00", F(2, 7))], index=True)
    cost = lab.read().cost
    hp, hc = F(HPHC["hp"]), F(HPHC["hc"])
    assert cost.justified == (F(1, 3)+F(2, 7))*hc + 3*hp + F(3, 7)*F(".271")
    assert cost.estimated == (hp+hc)/22
    assert cost.estimated_kwh == F(1, 11)


class Lab:
    def __init__(self, path, mode="local"):
        self.store = Store(path, mode=mode)
        self.mode = mode
        self.era = self.store.era()

    def reopen(self):
        self.store = Store(self.store.path, mode=self.mode)
        return self.store

    def at(self, hour="00:00", day=J):
        if isinstance(hour, int):
            return self.domain(day)[0] + hour * HOUR
        if hour == "24:00":
            return self.domain(day)[1]
        return effective_at(f"{day}T{hour}", self.store.zone)

    def domain(self, day=J):
        return bounds(day, self.store.zone)

    def price(self, price=".20", *, day=J, at="00:00", version=1, **kwargs):
        regime = kwargs.pop("regime", "base")
        payload = {"supplier": "Fixture", "prices": price if isinstance(price, dict) else {"base": price}, **kwargs}
        self.store.set_contract(self.at(at, day), version, regime, payload, era=self.era)

    def hc(self, price=None, **kwargs):
        self.price(price or HPHC, regime="hphc", hc="22:00-06:00", **kwargs)

    def change(self, entries, *, s=M, day=J, scope="grid", version=0, correct=None, bridge=False,
               quality=None, index=False):
        q = quality or {"statistics": "statistical", "file": "declared", "filecurve": "declared"}.get(s.origin, "measured")
        cells = tuple(item if isinstance(item, Cell) else
                      cell(self.at(item[0], day), self.at(item[1], day), item[2], quality=q, index=index)
                      for item in entries)
        return Change(scope, day, s, cells, bridge, version, correct)

    def apply(self, *changes, **kwargs):
        return self.store.apply(changes, self.store.ticket(changes), **kwargs)

    def put(self, entries, **kwargs):
        return self.apply(self.change(entries, **kwargs))

    def points(self, points, *, s=M, session="one", day=J, unit="kWh", scope="grid", **kwargs):
        observations = [(scope, s, Reading(self.at(t, day), v), unit) for t, v in points]
        return self.store.collect(observations, era=self.era, session=session, **kwargs)

    def read(self, day=J, scope="grid"):
        return self.store.read(scope, day)

    def q(self, day=J, scope="grid"):
        r = self.read(day, scope)
        return r.view.kwh, r.cost.justified

    def purge(self, days=91, **kwargs):
        return self.store.purge(self.at("12:00", J + timedelta(days=days)), era=self.era, **kwargs)

    def close(self, day=J):
        self.store.close(self.domain(day)[1], era=self.era)


def fail_commit():
    raise RuntimeError("interrupted before commit")


def index_base(lab):
    lab.price(".30")
    for (time, observed), expected in zip((("08:00", 100), ("09:00", 101), ("10:00", 103)), (None, 1, 3)):
        lab.points([(time, observed)])
        assert lab.q()[0] == expected
    r = lab.read()
    assert r.view.support == ((lab.at("08:00"), lab.at("10:00")),)
    assert r.as_of == lab.at("10:00") and r.cost.justified == F(".90") and r.cost.total is None
    assert r.gaps == ((lab.at(), lab.at("08:00")), (lab.at("10:00"), lab.at("24:00")))
    lab.points([("08:00", 100), ("09:00", 100)], scope="equipment:zero")
    assert lab.q(scope="equipment:zero") == (0, 0)


def register(s, category, *, calendar=False):
    return Series(category, 1, s.origin, "register", category, s.meter, calendar)


def index_registres(lab):
    lab.hc({"hp": ".20", "hc": ".10"})
    hp, hc = (register(M, name) for name in ("hp", "hc"))
    lab.points([("00:00", 100), ("24:00", 104)])
    lab.points([("00:00", 30), ("24:00", 33)], s=hp)
    assert lab.q()[1] is None
    lab.points([("00:00", 70), ("24:00", 71)], s=hc)
    assert lab.q() == (4, F(".70"))
    assert lab.read().cost.categories == {"hp": 3, "hc": 1}
    assert not lab.store.boundary_needed(lab.at("06:00"), hp)
    lab.hc({"hp": ".21", "hc": ".10"}, at="12:30")
    assert lab.store.boundary_needed(lab.at("12:30"), hp)
    assert not lab.store.boundary_needed(lab.at("12:30"), hc)
    lab.put([("00:00", "24:00", "3.9")], correct=lab.domain(), version=1)
    assert lab.q() == (F("3.9"), None)


def frontiere_courte(lab):
    lab.hc()
    for n, s in enumerate((M, RAW)):
        scope = f"equipment:{n}"
        if s == M:
            lab.points([("05:55", 30), ("06:05", 31)], scope=scope)
        else:
            lab.put([("05:55", "06:05", 1)], s=s, scope=scope, index=True)
        r = lab.read(scope=scope)
        assert (r.view.kwh, r.cost.justified, r.cost.estimated, r.cost.unattributed_kwh, r.cost.unpriced_kwh) == (
            1, None, F(".155754"), 1, 0)
        assert r.cost.estimated_categories == {"hp": F(".5"), "hc": F(".5")}
        lab.put([("05:55", "06:00", ".75"), ("06:00", "06:05", ".25")], s=s, scope=scope, index=True,
                version=1, correct=(lab.at("05:55"), lab.at("06:05")))
        r = lab.read(scope=scope)
        assert r.cost.categories == {"hc": F(".75"), "hp": F(".25")}
        assert (r.view.kwh, r.cost.justified, r.cost.estimated, r.cost.unpriced_kwh) == (1, F(".145791"), None, 0)


def frontiere_interdite(lab):
    lab.hc()
    lab.points([("05:55", 0), ("06:05:01", 1)])
    lab.put([("05:30", "06:30", 1)], s=STAT, scope="equipment:stats")
    for scope in ("grid", "equipment:stats"):
        r = lab.read(scope=scope)
        assert (r.view.kwh, r.cost.estimated, r.cost.unpriced_kwh) == (1, None, 1)
    lab.points([("05:55", 0), ("06:05", 1)], scope="equipment:short")
    lab.hc({"hc": ".10", "hp": None}, version=2)
    assert lab.read(scope="equipment:short").cost.unpriced_kwh == 1
    lab.price({"hc": ".10", "hp": ".20"}, regime="hphc", version=3)  # unknown schedule
    assert lab.read(scope="equipment:short").cost.estimated is None
    lab.price(".10", version=4)
    lab.price(".20", at="06:00")
    assert lab.read(scope="equipment:short").cost.unpriced_kwh == 1
    lab.hc(version=5)
    lab.hc(version=2, at="06:00")
    lab.hc({"hp": ".25", "hc": ".135828"}, at="06:02")
    assert lab.read(scope="equipment:short").cost.estimated is None
    lab.points([("05:55", 0), ("06:00", None), ("06:05", 1)], scope="equipment:broken")
    assert lab.q(scope="equipment:broken") == (None, None)
    lab.hc({"hp": ".20", "hc": ".20"}, version=6)
    lab.hc({"hp": ".20", "hc": ".20"}, version=3, at="06:00")
    lab.hc({"hp": ".20", "hc": ".20"}, version=2, at="06:02")
    r = lab.read(scope="equipment:short")
    assert r.cost.justified == F(".20") and r.cost.unattributed_kwh == 1 and r.cost.estimated is None


def statistical_registers(lab, total, hp, hc, *, scope="grid"):
    lab.apply(*(lab.change([("00:00", "24:00", q)], s=s, scope=scope)
                for s, q in ((STAT, total), (register(STAT, "hp"), hp), (register(STAT, "hc"), hc))))


def temoin_5_decembre(lab):
    lab.hc(monthly="23.39")
    statistical_registers(lab, "25.612", "14.976", "10.357")
    lab.close()
    r = lab.read()
    assert r.view.kwh == F("25.612")
    assert (r.cost.estimated_kwh, r.cost.unattributed_kwh, r.cost.unpriced_kwh, r.cost.estimated) == (
         F("25.333"), F(".279"), F(".279"), F("4.037754276"))
    assert r.cost.justified is None and r.cost.subscription == F(2339, 3100) and r.cost.total is None
    assert r.coverage == {("statistics", "statistical"): 24*HOUR}
    for days in (5, 91):
        lab.purge(days)
        assert lab.read() == r
    for i, (q, hp, hc, expected) in enumerate((
        ("25.333", "14.976", "10.357", "4.037754276"), ("25.300", "14.976", "10.357", None),
        ("40", "14.976", "10.357", None), ("4.5", "2.02", "2", None),
    )):
        scope = f"equipment:{i}"
        statistical_registers(lab, q, hp, hc, scope=scope)
        report = lab.read(scope=scope)
        assert (report.view.kwh, report.cost.estimated) == (F(q), F(expected) if expected else None)


def temoin_index_prix(lab):
    lab.hc()
    lab.hc({"hp": ".20", "hc": ".135828"}, at="12:30")
    statistical_registers(lab, 24, 16, 8)
    cost = lab.read().cost
    assert (cost.estimated_kwh, cost.estimated, cost.unpriced_kwh, cost.justified) == (8, F("1.086624"), 16, None)


def tempo(lab):
    lab.price({"blue_hc": ".10", "red_hp": ".50", "red_hc": ".20"}, regime="tempo", day=J-timedelta(days=1))
    for day, color in ((J-timedelta(days=1), "blue"), (J, "red")):
        lab.store.set_color(day, color, era=lab.era)
    lab.put([(0, 6, 1), (6, 22, 2), (22, 24, 1)])
    tomorrow = J+timedelta(days=1)
    lab.put([(0, 6, 1)], day=tomorrow)
    assert lab.q() == (4, F("1.30"))
    views = lab.store.window("grid", lab.at(6), lab.at(6, tomorrow))
    assert sum(v.kwh for v, _ in views) == 4 and sum(c.justified for _, c in views) == F("1.40")
    assert lab.store.boundary_needed(lab.at(6), M)
    red_hc = register(M, "red_hc")
    lab.points([("22:00", 10)], s=red_hc, scope="equipment:tempo")
    lab.points([("06:00", 12)], s=red_hc, scope="equipment:tempo", day=tomorrow)
    assert lab.q(scope="equipment:tempo") == lab.q(day=tomorrow, scope="equipment:tempo") == (None, None)
    (v, c), = lab.store.window("equipment:tempo", lab.at(6), lab.at(6, tomorrow))
    assert (v.kwh, c.justified) == (2, F(".40"))
    lab.store.set_color(J, None, era=lab.era)
    assert lab.q() == (4, F(".10")) and lab.read().cost.unpriced_kwh == 3


def puissance(lab):
    lab.price(".30")
    lab.points([("10:00", 600), ("10:05", 1200), ("10:16", 900), ("10:18", 300)], s=W, unit="W")
    r = lab.read()
    assert r.view.kwh == F(".08") and r.cost.justified is None and r.cost.estimated == F(".024")
    assert r.coverage == {("direct", "estimated"): 420*SECOND}
    assert r.view.support == ((lab.at("10:00"), lab.at("10:05")), (lab.at("10:16"), lab.at("10:18")))
    assert lab.store.live("grid", W, lab.at("10:18"), session="one")["eur_per_hour"] == F(".09")
    assert lab.store.live("grid", W, lab.at("10:24"), session="one")["eur_per_hour"] is None
    with pytest.raises(ValueError):
        lab.points([("10:19", 301)], s=W, unit="VA")
    lab.hc(version=2)
    p = Series("tariff", 1, role="period")
    lab.points([("10:18", "hc")], s=p, unit=None)
    assert lab.store.live("grid", W, lab.at("10:18"), session="one", period=p,
                          prefer_observed=True)["category"] == "hc"


def minuit(lab):
    tomorrow = J+timedelta(days=1)
    lab.price(".30")
    lab.points([("23:50", 98), ("23:55", 99)])
    lab.close()
    assert lab.read().closed and lab.q() == (1, F(".30")) and lab.q(tomorrow) == (None, None)
    lab.points([("00:05", 101)], day=tomorrow)
    assert lab.q() == (1, F(".30")) and lab.q(tomorrow) == (None, None)
    (v, c), = lab.store.window("grid", lab.at("23:55"), lab.at("00:05", tomorrow))
    assert (v.kwh, c.justified, c.estimated) == (2, F(".60"), None)
    lab.points([("00:10", 102)], day=tomorrow)
    views = lab.store.window("grid", lab.at(), lab.at("24:00", tomorrow))
    assert lab.q(tomorrow) == (1, F(".30")) and sum(v.kwh for v, _ in views) == 4


def dst_fixe(lab):
    for month, day, hours, noon, fixed in ((3, 29, 23, 11, F(35, 23)), (10, 25, 25, 13, F(37, 25))):
        d = date(2026, month, day)
        lab.price(".20", day=d, monthly="31")
        lab.price(".20", day=d, at="12:00", monthly="62")
        a, b = lab.domain(d)
        assert lab.at("12:00", d)-a == noon*HOUR
        cells = [mean_watts(t, t+HALF, 200) for t in range(a, b, HALF)]
        assert len(cells) == 2*hours
        assert [x.utcoffset() for c in cells if (x := instant(c.start).astimezone(lab.store.zone)).hour == 2
                and x.minute == 0] == ([] if month == 3 else [timedelta(hours=2), timedelta(hours=1)])
        lab.put(cells, s=CURVE, day=d)
        assert lab.read(d).cost.subscription == fixed
        lab.price(".20", day=d, version=2, annual="372")
        lab.price(".20", day=d, version=2, at="12:00", annual="372")
        assert lab.read(d).cost.subscription == 1 and lab.read(d, "equipment:one").cost.subscription is None


def reprise_reset(lab):
    for abrupt, scope in ((True, "grid"), (False, "equipment:normal")):
        lab.points([("08:00", 100), ("09:00", 102)], scope=scope)
        if abrupt:
            with pytest.raises(RuntimeError):
                lab.points([("09:10", 103)], scope=scope, before_commit=fail_commit)
        else:
            lab.points([("09:10", 103)], scope=scope)
        lab.reopen()
        assert lab.store.checkpoint(scope, M)[1] == lab.at("09:00" if abrupt else "09:10")
        lab.points([("09:00", 102)], scope=scope)
        # N1 explicitly specifies a reset. Supply the dated attestation: a
        # transient reading of zero alone cannot prove this premise.
        marker = instant(lab.at("09:40")).isoformat()
        lab.store.collect([(scope, M, Reading(lab.at(t), q, reset), "kWh") for t, q, reset in (
            ("09:30", 104, None), ("09:40", 0, marker), ("09:55", ".5", marker),
        )], era=lab.era, session="two")
        r = lab.read(scope=scope)
        assert r.view.kwh == F("2.5" if abrupt else "3.5")
        assert r.view.support[-1:] == ((lab.at("09:40"), lab.at("09:55")),)


def temoin_jour(lab):
    lab.hc()
    lab.put([(i, i+1, "1.446") for i in range(10)], s=STAT)
    lab.put([("10:00", "10:20", "5.03")], s=RAW)
    r = lab.read()
    assert lab.q() == (F("5.03"), F(".8836704"))
    assert r.cost.categories == {"hp": F("5.03")}
    assert r.coverage == {("recorder", "measured"): 20*60*SECOND}
    assert r.as_of == lab.at("10:20") and r.cost.total is None
    lab.purge()
    assert lab.read() == r


def equipement(lab):
    lab.hc(monthly="23.39")
    scope = "equipment:one"
    lab.put([(0, 24, "20.35")], s=STAT, scope=scope)
    tomorrow = J+timedelta(days=1)
    lab.put([(1, 2, 2)], s=STAT, day=tomorrow, scope=scope)
    reports = [lab.read(d, scope) for d in (J, tomorrow)]
    assert sum(r.view.kwh for r in reports) == F("22.35")
    assert sum(r.cost.estimated_kwh for r in reports) == 2 and reports[0].cost.unpriced_kwh == F("20.35")
    assert reports[1].cost.estimated == F(".271656") and all(r.cost.subscription is None for r in reports)
    assert lab.q() == (None, None)
    lab.purge(95)
    assert [lab.read(d, scope) for d in (J, tomorrow)] == reports


def _prefix(lab, *, gapped=False, scope="grid"):
    direct = lab.change([("07:00", "07:20", 1)], scope=scope)
    raw = [("04:45", "05:00", 1), ("05:00", "05:10", 1), ("05:20", "05:25", 1)] if gapped else [
        ("05:01", "05:12", 2)]
    raw += [("07:10", "07:30", 5)]
    return direct, lab.change(raw, s=RAW, scope=scope)


def fusion(lab):
    lab.price()
    expected = None
    for i, order in enumerate(permutations(range(3))):
        scope = f"equipment:{i}"
        changes = (*_prefix(lab, scope=scope), lab.change([(h, h+1, 1) for h in range(8)], s=STAT, scope=scope))
        for index in order:
            lab.apply(changes[index])
        r = lab.read(scope=scope)
        assert (r.view.kwh, r.cost.justified) == (3, F(".60"))
        assert r.coverage == {("direct", "measured"): 1200*SECOND,
                              ("recorder", "measured"): 660*SECOND}
        expected = expected or r.view
        assert r.view == expected
    lab.apply(_prefix(lab)[0])
    lab.put([("05:01", "05:12", 2)], s=Series("other", 2, "recorder", meter="different"))
    assert lab.q()[0] != 3


def r1_suffixe(lab):
    lab.price(".30")
    lab.apply(*_prefix(lab))
    r = lab.read()
    jobs = Imports(lab.store)
    jobs.start("pending", {}, era=lab.era)
    for delay, price in ((0, ".40"), (5, ".40"), (91, ".40")):
        if delay:
            lab.purge(delay)
        assert lab.put([("07:30", "07:50", 3)], s=RAW) == 0
        lab.price(price, version=delay+2)
        after = lab.read()
        assert (after.view.kwh, after.cost.justified, after.revision) == (3, F("1.20"), r.revision)
        assert jobs.status("pending")["status"] == "active"


def r1_rejeu(lab):
    lab.price(".30")
    changes = _prefix(lab)
    lab.apply(*changes)
    r = lab.read()
    assert (r.view.kwh, r.cost.justified) == (3, F(".90"))
    lab.price(".90", at="08:00")
    jobs = Imports(lab.store)
    jobs.start("pending", {}, era=lab.era)
    for delay in (0, 5, 91):
        if delay:
            lab.purge(delay)
        assert lab.apply(*changes) == 0
        assert lab.read() == r and jobs.status("pending")["cursor"] == 0
    jobs.stop("pending", "cancelled", era=lab.era)
    assert lab.read() == r


def retention_prefixe(lab):
    lab.price()
    lab.price(".30", at="05:00")
    lab.apply(*_prefix(lab, gapped=True))
    for t, value in (("09:00", 0), ("09:30", 1)):
        lab.points([(t, value)], scope="equipment:other")
    lab.store.add_half_detail(lab.at("05:00"), "some-detail", 1, era=lab.era)
    r = lab.read()
    assert (r.view.kwh, r.cost.justified, sum(r.coverage.values())) == (4, F("1.10"), 3000*SECOND)
    assert (lab.at("05:10"), lab.at("05:20")) in r.gaps
    assert lab.purge(5) == 2
    with pytest.raises(RuntimeError):
        lab.purge(before_commit=fail_commit)
    assert lab.read() == r and lab.purge() >= 1
    assert lab.read() == r and lab.purge() == 0


def retention_stat(lab):
    lab.price()
    lab.put([(0, 1, 1), (1, 2, 1)], s=STAT)
    lab.price(".30", version=2)
    r = lab.read()
    assert r.view.kwh == 2 and r.cost.estimated == F(".60") and r.cost.justified is None
    lab.purge()
    lab.reopen()
    assert lab.read() == r
    lab.put([("03:00", "03:20", 1)])
    lab.price(".20", version=3)
    lab.price(".30", at="01:00")
    assert lab.q() == (1, F(".30"))
    lab.price(".30", at="00:30")
    assert lab.q() == (1, F(".30")) and lab.read().cost.unpriced_kwh == 0


def ttc_stable(lab):
    lab.price(monthly="31")
    lab.put([(0, 24, "8.25")], s=RAW)
    lab.close()
    r = lab.read()
    assert r.cost.total == F("2.65")
    lab.price(".30", version=2, monthly="31")
    jobs = Imports(lab.store)
    jobs.start("ordinary", {}, era=lab.era)
    assert lab.read().cost.total == F("3.475")
    jobs.stop("ordinary", "cancelled", era=lab.era)
    assert lab.read().cost.total == F("3.475") and lab.read().revision == r.revision


def enrichissement_prefixe(lab):
    lab.price()
    lab.price(".30", at="05:00")
    lab.put([("04:45", "05:00", 1), ("05:00", "05:12", 1), ("07:10", "07:30", 5)], s=RAW)
    lab.apply(_prefix(lab)[0])
    lab.purge()
    lab.put([("07:30", "07:50", 3)], s=RAW)
    assert lab.q() == (3, F(".80"))
    proof = lab.change([(0, 1, 1)], s=STAT)
    ticket = lab.store.ticket((proof,))
    assert lab.q() == (3, F(".80"))
    lab.store.apply((proof,), ticket)
    assert lab.q() == (3, F(".80"))


def distribution_et_heures(lab):
    lab.put([(0, 1, 1), (1, 2, 3)], s=STAT)
    lab.purge()
    lab.price()
    lab.price(".40", at="01:00")
    r = lab.read()
    assert (r.view.kwh, r.cost.estimated, r.cost.justified) == (4, F("1.40"), None)
    assert lab.put([(0, 1, 3), (1, 2, 1)], s=STAT, version=1, correct=(lab.at(0), lab.at(2))) == 1
    assert lab.read().cost.estimated == F("1.00") and lab.read().revision == r.revision+1
    lab.put([(0, 1, 2)])
    assert lab.q() == (2, F(".40"))
    assert {g.series.origin: [c.kwh for c in g.cells] for g in lab.read().view.native} == {
        "direct": [2]}


def prix_en_lecture(lab):
    lab.put([(12, 13, 2)], s=STAT)
    lab.purge()
    r = lab.read()
    assert lab.q() == (2, None) and r.cost.unpriced_kwh == 2
    lab.price(".30")
    assert lab.read().cost.estimated == F(".60") and lab.read().cost.justified is None
    lab.price(".40", version=2)
    assert lab.read().cost.estimated == F(".80") and lab.read().revision == r.revision
    lab.price(".30", version=3)
    lab.price(".40", at="12:30")
    assert lab.q() == (2, None) and lab.read().cost.unpriced_kwh == 2
    lab.put([(12, "12:30", 1), ("12:30", 13, 1)], scope="equipment:halves")
    assert lab.q(scope="equipment:halves") == (2, F(".70"))
    lab.purge()
    assert lab.q(scope="equipment:halves") == (2, F(".70"))


def partitions(lab):
    lab.hc({"hp": ".20", "hc": ".50"})
    opaque = Cell(((lab.at(0), lab.at(6)), (lab.at(7), lab.at(24))), 1)
    lab.put([(6, 7, 1), opaque])
    chosen = lab.read().view
    s = Series("subset", 1, role="partition", category="hc", target=proof_id(chosen))
    lab.put([(1, 2, 1)], s=s)
    r = lab.read()
    assert (r.view.kwh, r.cost.justified, r.cost.justified_kwh) == (2, F(".50"), 1)
    lab.hc({"hp": ".20", "hc": None}, version=2)
    lab.purge()
    assert lab.q() == (2, F(".20"))
    lab.hc({"hp": ".20", "hc": ".50"}, version=3)
    assert lab.read() == r
    lab.hc({"hp": ".50", "hc": ".20"}, version=4)
    assert lab.q() == (2, F(".20"))
    hp = Series("subset2", 1, role="partition", category="hp", target=proof_id(chosen))
    lab.put([(6, 7, 1)], s=hp)
    assert lab.q() == (2, F(".70"))


def enedis(lab):
    lab = Lab(lab.store.path.with_name("official.sqlite"), "enedis")
    lab.hc({"hp": ".20", "hc": ".10"})
    curve = tuple(mean_watts(t, t+HALF, 600 if i < 12 or i >= 44 else 325)
                  for i, t in enumerate(range(*lab.domain(), HALF)))
    lab.put(curve, s=CURVE)
    assert lab.q() == (10, F("1.52"))
    lab.put([(0, 24, 10)], s=OFF)
    r = lab.read()
    assert r.view.native[0].series == OFF and r.cost.categories == {"hp": F("5.2"), "hc": F("4.8")}
    lab.put([], s=OFF)
    assert lab.read() == r
    lab.put([(0, 24, 9)], s=CURVE, version=1, correct=lab.domain())
    assert lab.q() == (10, None) and lab.read().curve_difference == 1
    lab.put([], s=OFF, version=2, correct=lab.domain())
    assert lab.q() == (None, None)
    with pytest.raises(Stale):
        lab.put(curve, s=CURVE)
    d = J+timedelta(days=1)
    unrelated = Series("other-curve", 1, "curve", meter="other")
    lab.put([(0, 24, 10)], s=unrelated, day=d)
    lab.put([(0, 24, 10)], s=OFF, day=d)
    assert not lab.read(d).view.alternative


def hybride(lab):
    lab = Lab(lab.store.path.with_name("hybrid.sqlite"), "hybrid")
    lab.hc({"hp": ".20", "hc": ".10"}, day=J-timedelta(days=2))
    days = [J+timedelta(days=i) for i in range(-2, 3)]
    for d in days:
        lab.put([(0, 6, 2), (6, 22, 6), (22, 24, 1)], day=d)
    assert lab.q() == (9, F("1.50"))
    for d in days:
        lab.put([(0, 24, 11)], s=OFF, day=d)
    assert lab.read().difference()[0] == 2
    lab.put([(0, 24, 10)], s=OFF, version=1, correct=lab.domain())
    r = lab.read()
    assert lab.q() == (10, None) and r.difference() == (1, F(1, 9), True)
    assert (r.local.kwh, r.local_cost.justified) == (9, F("1.50"))
    assert all(all(lab.read(d).difference()[2] for d in days[i:i+3]) for i in range(3))
    lab.purge(95)
    assert lab.read() == r
    lab.put([(0, 24, "9.4")], s=OFF, version=2, correct=lab.domain())
    assert not any(all(lab.read(d).difference()[2] for d in days[i:i+3]) for i in range(3))


def fichier(lab):
    lab.price()
    p = lab.change([(0, 24, 5)], s=FILE)
    preview = lab.store.ticket((p,))
    assert lab.q() == (None, None)
    assert lab.store.apply((p,), preview) == 1
    assert lab.q() == (5, 1) and lab.read().coverage == {("file", "declared"): 24*HOUR}
    assert lab.apply(p) == 0
    with pytest.raises(ValueError):
        lab.put([(0, 24, 6)], s=FILE)
    lab.put([(0, 24, 6)], s=FILE, version=1, correct=lab.domain())
    assert lab.q() == (6, F("1.20"))


def import_(lab):
    d1, d2 = J-timedelta(days=1), J-timedelta(days=2)
    lab.price(day=d1)
    jobs = Imports(lab.reopen())
    jobs.start("setup", {"sources": ["general"]}, era=lab.era)
    Imports(lab.reopen()).start("setup", {"sources": ["general"]}, era=lab.era)
    assert jobs.status("setup")["percent"] is None
    jobs.plan("setup", [(d, "grid", M.source) for d in (d1, J, d2)], era=lab.era, today=J)
    first, second, third = (lab.change(data, day=d, s=STAT)
                            for d, data in ((J, [(0, 6, 3)]), (d2, [(0, 24, 6)]), (d1, [(0, 1, 2)])))
    jobs.phase("setup", "validate", era=lab.era)
    assert jobs.publish("setup", 0, [((first,), "ok"), ((second,), "ok")], lab.store.ticket((first, second)))
    assert lab.q(d2) == (6, None)
    lab.points([("06:01", 100), ("06:10", 101)])
    assert lab.q() == (1, F(".20"))
    jobs.phase("setup", "publish", era=lab.era)
    with pytest.raises(RuntimeError):
        jobs.publish("setup", 2, [((third,), "partial")], lab.store.ticket((third,)), before_commit=fail_commit)
    jobs.stop("setup", "interrupted", era=lab.era)
    jobs = Imports(lab.reopen())
    assert jobs.status("setup")["published"] == 2 and lab.q(d1) == (None, None)
    jobs.stop("setup", "active", era=lab.era)
    ticket = lab.store.ticket((third,))
    assert jobs.publish("setup", 2, [((third,), "partial")], ticket)
    assert not jobs.publish("setup", 2, [((third,), "partial")], ticket)
    assert lab.q(d1) == (None, None) and jobs.status("setup")["percent"] == 99
    jobs.verify("setup", era=lab.era)
    assert jobs.status("setup") == Imports(lab.reopen()).status("setup")
    assert jobs.status("setup")["status"] == "partial" and jobs.status("setup")["days_with_unpriced"] == 0
    for status in ("success", "failed", "cancelled"):
        jobs.start(status, {}, era=lab.era)
        jobs.plan(status, [(d2, "grid", M.source)], era=lab.era)
        if status == "success":
            jobs.publish(status, 0, [((second,), "ok")], lab.store.ticket((second,)))
            jobs.verify(status, era=lab.era)
        else:
            jobs.stop(status, status, era=lab.era)
            with pytest.raises(Stale):
                jobs.publish(status, 0, [((second,), "ok")], lab.store.ticket((second,)))
        assert jobs.status(status)["status"] == ("partial" if status == "success" else status)
        assert lab.q(d2) == (None, None)


def concurrence_effacement(lab):
    lab.price()
    lab.put([(0, 1, 1), (1, 2, 2)], s=RAW)
    attempted = lab.change([(3, 4, 1)], s=STAT)
    ticket = lab.store.ticket((attempted,))
    assert lab.q()[0] == 3
    peer = Store(lab.store.path)
    lab.put([], s=RAW, version=1, correct=(lab.at(0), lab.at(1)))
    assert peer.read("grid", J).view.kwh == 2
    lab.put([(0, 1, 4)], s=RAW, version=2, correct=(lab.at(0), lab.at(1)))
    prepared = peer.prepared_read("grid", J)
    era, report = prepared.era, prepared.report
    assert report.view.kwh == 6
    with pytest.raises(Stale):
        lab.store.apply((attempted,), ticket)
    with pytest.raises(RuntimeError):
        lab.store.simulate_erase(lab.at(7), era=era, before_commit=fail_commit)
    assert lab.q()[0] == 6 and lab.store.era() == era
    sent = []
    peer.deliver(prepared, sent.append)
    lab.store.simulate_erase(lab.at(7), era=era)
    with pytest.raises(Stale):
        peer.deliver(prepared, sent.append)
    assert sent == [report]
    with pytest.raises(Stale):
        peer.apply((attempted,), ticket)
    with pytest.raises(ValueError):
        lab.apply(attempted)
    assert lab.q() == (None, None)
    lab.store.simulate_erase(lab.at(9), era=era+1, factory=True)
    assert lab.reopen().factory_pending()
    with pytest.raises(Stale):
        lab.store.collect([], era=era+2, session="new")


def paiements_reference(lab):
    # This downstream consumer remains the existing implementation; no new
    # scheduler is introduced. Use the nucleus's total as its monetary input.
    from custom_components.eleconomy.engine.forecast import plan_settings, settlement, update_payment_plan

    lab.price("1", monthly="0")
    lab.put([(0, 24, 1800)], s=RAW)
    lab.close()
    total = lab.read().cost.total
    assert total == 1800
    raw = {"start": "2026-03-01", "end": "2027-03-01", "schedule": {
        "first": "2026-03-05", "day": 5, "count": 11, "amount": "150", "balance_date": "2027-02-05",
    }}
    plan = plan_settings(update_payment_plan({}, raw, confirm=True))
    result = settlement(total, plan, J+timedelta(days=1))
    assert (result["presumed_paid"], result["future_planned"], result["settlement"]) == (1500, 150, 150)
    assert not any(p["status"] == "presumed" for p in plan["payments"])
    assert settlement(total, plan, J)["payment_states"][str(J)] == "today"
    unlinked = plan_settings(update_payment_plan({}, raw))
    assert settlement(total, unlinked, J)["settlement"] is None


@pytest.mark.parametrize("case", FIXTURES, ids=[c["id"] for c in FIXTURES])
def test_n1(case, tmp_path):
    globals()[case["id"].replace("-", "_") + ("_" if case["id"] == "import" else "")](Lab(tmp_path / "n2.sqlite"))


def test_statistic_normalisation():
    start = HOUR
    assert statistic(start, "1", "1.25", "100", "100.25", previous_at=0).kwh == F(".25")
    for invalid in ({"previous_at": -1}, {"previous_at": 0, "reset_changed": True}):
        with pytest.raises(ValueError):
            statistic(start, "1", "1.25", "100", "100.25", **invalid)


def test_refuse_foreign_database(tmp_path):
    import sqlite3

    path = tmp_path / "foreign.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE example(x)")
    previous = path.read_bytes()
    with pytest.raises(ValueError):
        Store(path)
    assert path.read_bytes() == previous


def test_concurrent_collection_and_import_atomic_snapshot(tmp_path):
    lab = Lab(tmp_path / "concurrent.sqlite")
    lab.price()
    lab.points([("00:00", 100), ("01:00", 101)])
    jobs = Imports(lab.store)
    jobs.start("request", {}, era=0)
    jobs.plan("request", [(J, "grid", M.source)], era=0)
    change = lab.change([(2, 3, 5)], s=STAT)
    ticket = lab.store.ticket((change,))
    inside, release = Event(), Event()

    def gate():
        inside.set()
        assert release.wait(5)

    with ThreadPoolExecutor() as pool:
        write = pool.submit(lab.points, [("02:00", 102)], before_commit=gate)
        try:
            assert inside.wait(5)
            assert lab.q() == (1, F(".20")) and lab.store.checkpoint("grid", M)[1] == lab.at(1)
            assert jobs.status("request")["cursor"] == 0
        finally:
            release.set()
        write.result(timeout=5)
    assert lab.q() == (2, F(".40")) and lab.store.checkpoint("grid", M)[1] == lab.at(2)
    with pytest.raises(Stale):
        jobs.publish("request", 0, [((change,), "ok")], ticket)
    assert jobs.status("request")["cursor"] == 0
    jobs.publish("request", 0, [((change,), "ok")], lab.store.ticket((change,)))
    assert lab.q() == (2, F(".40"))


def test_transport_handoff_blocks_erase_until_transfer(tmp_path):
    lab = Lab(tmp_path / "handoff.sqlite")
    lab.put([(0, 1, 1)])
    prepared = lab.store.prepared_read("grid", J)
    handing, release, launched = Event(), Event(), Event()
    events = []

    def handoff(payload):
        handing.set()
        assert release.wait(5)
        events.append(("sent", payload.view.kwh))

    def erase():
        launched.set()
        lab.store.simulate_erase(lab.at(2), era=prepared.era, before_commit=lambda: events.append(("erase", None)))

    with ThreadPoolExecutor() as pool:
        sending = pool.submit(lab.store.deliver, prepared, handoff)
        try:
            assert handing.wait(5)
            erasing = pool.submit(erase)
            assert launched.wait(5)
            assert events == []
        finally:
            release.set()
        sending.result(timeout=5)
        erasing.result(timeout=5)
    assert events == [("sent", 1), ("erase", None)]
    with pytest.raises(Stale):
        lab.store.deliver(prepared, handoff)


def test_attachment_identity_and_persisted_comparison(tmp_path):
    lab = Lab(tmp_path / "hybrid.sqlite", "hybrid")
    lab.hc()
    lab.put([(0, 24, 2)])
    subset = Series("attested", 1, role="partition", category="hc", target=proof_id(lab.read().view))
    lab.put([(1, 2, 1)], s=subset)
    exact = lab.q()[1]
    lab.put([(0, 24, 3)], s=OFF)
    lab.put([(0, 24, 4)], s=CURVE)
    before = lab.read()
    assert before.curve_difference == -1 and before.local_cost.justified == exact == F(".135828")
    lab.purge()
    lab.put([("01:00", "01:20", 5)], s=RAW)
    assert lab.read() == before
    lab.put([(0, 24, 6)], s=M, version=1, correct=lab.domain())
    assert lab.read().local.kwh == 6 and not lab.read().local.alternative


def test_civil_correction_retracts_its_whole_indivisible_bridge(tmp_path):
    lab = Lab(tmp_path / "bridge.sqlite")
    d = J+timedelta(days=1)
    lab.price()
    lab.points([("23:45", 10), ("23:55", 11)])
    lab.points([("00:05", 13)], day=d)
    left, right = lab.at("23:55"), lab.at("00:05", d)
    before = lab.store.window("grid", left, right)
    assert before[0][0].kwh == 2 and before[0][1].justified == F(".40")
    removal = lab.change([], day=d, version=1, correct=(lab.at(0, d), right))
    with pytest.raises(RuntimeError):
        lab.apply(removal, before_commit=fail_commit)
    assert lab.reopen().window("grid", left, right) == before
    lab.apply(removal)
    assert lab.reopen().window("grid", left, right) == ()
    assert lab.q() == (1, F(".20"))


def test_revocation_fences_a_curve_whose_candidate_payload_expired(tmp_path):
    lab = Lab(tmp_path / "withdrawal.sqlite", "enedis")
    lab.price()
    curve = lab.change([(0, 1, 1)], s=CURVE)
    assert lab.apply(curve) == 1
    lab.put([(0, 24, 12)], s=OFF)
    assert lab.purge() == 1
    lab.put([], s=OFF, version=1, correct=lab.domain())
    assert lab.q() == (None, None)
    lab.reopen()
    with pytest.raises(Stale):
        lab.apply(curve)
    assert lab.q() == (None, None)
    lab.put([(0, 24, 11)], s=OFF, version=2, correct=lab.domain())
    with pytest.raises(Stale):
        lab.apply(curve)
    assert lab.q() == (11, F("2.20"))


def test_conflicting_registers_and_unknown_category_with_uniform_price(tmp_path):
    lab = Lab(tmp_path / "conflict.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"}, monthly="0")
    lab.put([(0, 6, 0), (6, 22, 4), (22, 24, 0)])
    lab.put([(0, 24, 3)], s=register(M, "hp"))
    lab.put([(0, 24, 1)], s=register(M, "hc"))
    lab.close()
    cost = lab.reopen().read("grid", J).cost
    assert cost.justified == F(".80") and cost.total is None and "partition_conflict" in cost.missing
    lab.price({"hp": ".20", "hc": ".20"}, regime="hphc", version=2)
    lab.put([(3, 4, 1)], scope="equipment:unmapped")
    r = lab.read(scope="equipment:unmapped")
    assert r.cost.justified == F(".20") and r.cost.unattributed_kwh == 1 and not r.cost.categories


def test_window_uses_attested_bridge_partition_after_purge(tmp_path):
    lab = Lab(tmp_path / "bridge-part.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"})
    left, right = lab.at("23:55"), lab.at("00:05", J+timedelta(days=1))
    m = Series("no-calendar", 1, calendar=False)
    lab.put([cell(left, right, 2)], s=m, bridge=True)
    (native, cost), = lab.store.window("grid", left, right)
    assert cost.justified is None
    attached = Series("bridge-register", 1, role="partition", category="hc", target=proof_id(native))
    lab.put([cell(left, right, 2)], s=attached, bridge=True)
    lab.purge()
    (view, cost), = lab.reopen().window("grid", lab.at(6), lab.at(6, J+timedelta(days=1)))
    assert view.kwh == 2 and view.alternative[0].series == attached and cost.justified == F(".20")


@pytest.mark.parametrize("initially_published", [True, False])
def test_import_final_verifies_the_actual_source(initially_published, tmp_path):
    lab = Lab(tmp_path / "verify.sqlite")
    jobs = Imports(lab.store)
    jobs.start("request", {}, era=0)
    jobs.plan("request", [(J, "grid", M.source)], era=0)
    replacement = Series("other-series", 2)
    proofs = (lab.change([(0, 1, 1)]),) if initially_published else ()
    if not initially_published:
        lab.put([(0, 1, 2)], s=replacement)
    jobs.publish("request", 0, [(proofs, "ok")], lab.store.ticket(proofs))
    assert jobs.status("request")["cursor"] == 1
    if initially_published:
        lab.put([], version=1, correct=lab.domain())
        lab.put([(0, 1, 2)], s=replacement)
    assert lab.reopen().read("grid", J).view.native[0].series == replacement
    jobs = Imports(lab.store)
    jobs.verify("request", era=0)
    status = jobs.status("request")
    assert status["status"] == "partial" and status["still_published"] == 0
    assert status["withdrawn_after_publication"] == int(initially_published)


def test_prepared_response_cannot_cross_databases(tmp_path):
    a = Lab(tmp_path / "entry-a.sqlite")
    b = Lab(tmp_path / "entry-b.sqlite")
    a.put([(0, 1, 1)])
    prepared = a.store.prepared_read("grid", J)
    a.store.simulate_erase(a.at(1), era=0)
    sent = []
    with pytest.raises(Stale):
        b.store.deliver(prepared, sent.append)
    assert sent == [] and b.store.era() == 0


def test_initialization_interrupted_before_publication_can_retry(tmp_path, monkeypatch):
    from custom_components.eleconomy.nucleus import store

    path = tmp_path / "retry.sqlite"
    with monkeypatch.context() as patch:
        def link_failure(*_):
            fail_commit()

        patch.setattr(store, "link", link_failure)
        with pytest.raises(RuntimeError):
            Store(path)
    assert not path.exists()
    assert Store(path).era() == 0


def test_archived_rejected_bridge_cannot_return_after_civil_correction(tmp_path):
    lab = Lab(tmp_path / "bridge-replay.sqlite")
    d = J+timedelta(days=1)
    left, right = lab.at("23:55"), lab.at("00:05", d)
    live = lab.change([cell(left, right, 1)], bridge=True)
    raw = lab.change([cell(left, right, 2)], s=RAW, bridge=True)
    lab.apply(live, raw)
    assert lab.store.window("grid", left, right)[0][0].kwh == 1
    assert lab.purge() == 1
    lab.put([], s=RAW, day=d, version=1, correct=(lab.at(0, d), right))
    lab.put([], bridge=True, version=1, correct=(left, right))
    assert lab.reopen().window("grid", left, right) == ()
    with pytest.raises(Stale):
        lab.apply(raw)  # ticket is deliberately fresh, input revision is not
    assert lab.store.window("grid", left, right) == ()
    lab.apply(lab.change([cell(left, right, 3)], s=RAW, bridge=True, version=2, correct=(left, right)))
    assert lab.store.window("grid", left, right)[0][0].kwh == 3


def test_partial_official_withdrawal_preserves_disjoint_curve(tmp_path):
    lab = Lab(tmp_path / "partial-withdrawal.sqlite", "enedis")
    lab.price()
    disjoint = lab.change([(1, 2, 1)], s=CURVE)
    lab.apply(disjoint, lab.change([(0, 1, 2)], s=CURVE))
    lab.put([(0, 24, 10)], s=OFF)
    assert lab.q() == (10, 2)
    lab.put([], s=OFF, version=1, correct=(lab.at(0), lab.at(1)))
    assert lab.reopen().read("grid", J).view.native[0].cells == disjoint.cells
    assert lab.q() == (1, F(".20")) and lab.apply(disjoint) == 0
    with pytest.raises(Stale):
        lab.put([(0, 1, 2)], s=CURVE)


def test_intrinsic_partition_cannot_override_contradictory_proof(tmp_path):
    lab = Lab(tmp_path / "partition-conflict.sqlite")
    lab.hc({"hp": ".20", "hc": ".10"}, monthly="0")
    lab.put([(0, 6, 0), (6, 22, 4), (22, 24, 0)])
    attached = Series("intrinsic", 1, role="partition", category="hc", target=proof_id(lab.read().view))
    lab.put([(6, 22, 4)], s=attached)
    lab.close()
    lab.purge()
    r = lab.reopen().read("grid", J)
    assert r.view.kwh == 4 and r.cost.justified == F(".80")
    assert "partition_conflict" in r.cost.missing and r.cost.total is None


def test_window_retains_partition_when_it_contains_whole_proof_not_whole_day(tmp_path):
    lab = Lab(tmp_path / "projection.sqlite")
    lab.price({"hp": ".20", "hc": ".10"}, regime="hphc")
    lab.put([(7, 8, 1)], s=Series("unmapped", 1, calendar=False))
    attached = Series("attested", 1, role="partition", category="hc", target=proof_id(lab.read().view))
    lab.put([(7, 8, 1)], s=attached)
    day = lab.read()
    lab.purge()
    day_after = lab.reopen().read("grid", J)
    (view, cost), = lab.store.window("grid", lab.at(6), lab.at(6, J+timedelta(days=1)))
    assert view == day_after.view == day.view
    assert cost.justified == day.cost.justified == F(".10")
    assert lab.store.window("grid", lab.at("07:30"), lab.at(8)) == ()


def test_import_verify_detects_loss_of_hour_when_source_remains(tmp_path):
    lab = Lab(tmp_path / "verify-support.sqlite")
    jobs = Imports(lab.store)
    jobs.start("request", {}, era=0)
    jobs.plan("request", [(J, "grid", M.source)], era=0)
    lab.price()
    p = lab.change([(0, 1, 1), (2, 3, 1)], s=STAT)
    jobs.publish("request", 0, [((p,), "ok")], lab.store.ticket((p,)))
    assert lab.read().view.kwh == 2 and lab.read().cost.estimated == F(".40")
    lab.put([], s=STAT, version=1, correct=(lab.at(0), lab.at(1)))
    jobs = Imports(lab.reopen())
    assert lab.read().view.kwh == 1 and lab.read().cost.estimated == F(".20")
    jobs.verify("request", era=0)
    status = jobs.status("request")
    assert status["cursor"] == status["still_published"] == status["support_reduced_after_publication"] == 1
    assert status["withdrawn_after_publication"] == 0 and status["status"] == "partial"
