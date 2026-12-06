"""Compact day-level evidence. Never serialize the original observation sequence."""

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal

from .model import ZERO
from .tariffs import Catalog, Contract


def catalog_from(db, zone):
    rows = db.execute("""
        SELECT effective,revision,contract_id,kind,regime,payload,requested_end,ceiling
        FROM contract_revisions
        WHERE action IS NOT 'cancel' AND (effective,contract_id,revision) IN (
            SELECT effective,contract_id,max(revision) FROM contract_revisions GROUP BY effective,contract_id
        ) ORDER BY effective,kind,contract_id
    """)
    contracts = []
    terms = []
    for at, rev, ident, kind, regime, raw, requested_end, ceiling in rows:
        payload = json.loads(raw)
        contract = replace(Contract.parse(at, rev, regime, {**payload, "end": requested_end}),
                           contract_id=ident)
        if kind == "contract":
            terms.append(contract)
        else:
            manual = terms[-1] if terms else None
            if (manual is None or manual.contract_id != ident
                    or (manual.end is not None and manual.end <= at)
                    # A correction of the commercial identity must not use a
                    # price vector attested for another supplier/offer/regime.
                    or (contract.supplier, contract.offer, contract.regime) !=
                    (manual.supplier, manual.offer, manual.regime)):
                continue
            end = min((stop for stop in (requested_end, ceiling, manual.end) if stop is not None), default=None)
            contract = replace(contract, end=end, hc=manual.hc, seasons=manual.seasons,
                               season_transition=manual.season_transition,
                               season_uncertain=manual.season_uncertain)
        contracts.append(contract)
    # Each active start supersedes the previous version, never an implicit
    # resumption after a bounded price expires. Older journal rows stay intact.
    for i, following in enumerate(contracts[1:]):
        c = contracts[i]
        if c.end is None or following.effective < c.end:
            contracts[i] = replace(c, end=following.effective)
    colors = {date.fromisoformat(day): color for day, color in db.execute("""
        SELECT day,color FROM tempo_revisions WHERE (day,revision) IN (
            SELECT day,max(revision) FROM tempo_revisions GROUP BY day
        ) AND color IS NOT NULL
    """)}
    return Catalog(zone, contracts, colors, terms=terms)


def evidence_row(db, day, epoch, origin, basis):
    row = db.execute("""SELECT payload FROM finance_evidence
        WHERE day=? AND epoch=? AND origin=? AND basis=?""", (day, epoch, origin, basis)).fetchone()
    return unpack(row[0]) if row else {}


def unpack(payload, amount=Decimal):
    return {(a, b): [left, right, amount(kwh)]
            for a, b, left, right, kwh in json.loads(payload)}


def pack(groups):
    return json.dumps([[a, b, left, right, str(kwh)]
                       for (a, b), (left, right, kwh) in sorted(groups.items())],
                      separators=(",", ":"))


def add_evidence(groups, slices, left, right, kwh):
    touched = [(a, b, r) for a, b, r in slices if a < right and left < b]
    if not touched or left < touched[0][0] or right > touched[-1][1]:
        return
    if not all(r.contract and (r.category is not None or r.segment is not None) for _, _, r in touched):
        return
    # Versions may differ only by supplier or subscription. Preserve a whole
    # economically homogeneous delta; do not apportion it at the version edge.
    classes = {(r.category, r.segment if r.category is None else None) for _, _, r in touched}
    if len(classes) != 1:
        return
    key = touched[0][0], touched[-1][1]
    cell = groups.get(key)
    if cell is None:
        # Bound archive size even with a long sequence of intra-day corrections.
        if len(groups) < 128:
            groups[key] = [left, right, kwh]
    else:
        cell[0] = min(cell[0], left)
        cell[1] = max(cell[1], right)
        cell[2] += kwh


def span_evidence(groups, catalog, day, part):
    if part.quality != "recorder_unverified" and part.value > ZERO:
        slices = catalog.slices(day)
        if len(slices) > 1 or (slices and slices[0][2].segment):
            add_evidence(groups, slices, part.start, part.end, part.value)


def observe_tempo(db, day, color, origin):
    label = day.isoformat()
    old = db.execute("""SELECT revision,color,origin FROM tempo_revisions WHERE day=?
        ORDER BY revision DESC LIMIT 1""", (label,)).fetchone()
    if not old:
        db.execute("INSERT INTO tempo_revisions VALUES (?,1,?,?)", (label, color, origin))
        return True
    if old[1] != color and old[2] not in ("manual", "conflicting_ha", "jour_tempo"):
        db.execute("INSERT INTO tempo_revisions VALUES (?,?,NULL,'conflicting_ha')", (label, old[0]+1))
        return True
    return False
