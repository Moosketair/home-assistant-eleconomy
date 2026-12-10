"""Dated tariff catalogue resolved from the business journal."""

import json
from dataclasses import replace
from datetime import date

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
