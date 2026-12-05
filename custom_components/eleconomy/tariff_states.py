"""Translate native text fields to the established exact-state source mapping."""

import json
import re
import unicodedata

from .engine.model import REGIMES

_PERIODS = {
    "hp": ("hp", "heure pleine", "heures pleines", "peak", "peak hours"),
    "hc": ("hc", "heure creuse", "heures creuses", "off peak", "off peak hours"),
}
_TEMPO = {"blue": ("bleu", "blue"), "white": ("blanc", "white"), "red": ("rouge", "red")}
# PTEC, TIC historique. NTARF (standard) is only a contract-specific index number.
_TEMPO_TIC = {"blue_hp": "hpjb", "blue_hc": "hcjb", "white_hp": "hpjw", "white_hc": "hcjw",
              "red_hp": "hpjr", "red_hc": "hcjr"}


def fields(regime, serialized):
    mapping = json.loads(serialized) if serialized else {}
    return {f"state_{cat}": "\n".join(state for state, target in mapping.items() if target == cat)
            for cat in REGIMES[regime].categories}


def serialize(regime, inputs, saved=None):
    # Preserve the exact bytes/strings of unchanged beta.1 mappings. A legacy
    # state itself containing a newline cannot be represented safely here.
    original = fields(regime, saved)
    if saved and all(inputs.get(key, "") == value for key, value in original.items()):
        return saved
    mapping = {}
    old = json.loads(saved) if saved else {}
    for cat in REGIMES[regime].categories:
        key = f"state_{cat}"
        value = inputs.get(key, "")
        if not isinstance(value, str) or len(value) > 16_384:
            raise ValueError("period_map")
        # Do not strip or normalize the values actually sent by HA.
        prior_aliases = [state for state, target in old.items() if target == cat]
        if value == original[key]:
            aliases = prior_aliases
        else:
            if any("\n" in state or "\r" in state for state in prior_aliases):
                raise ValueError("legacy_multiline")
            aliases = value.split("\n")
        for state in filter(None, aliases):
            if state in mapping or state in ("unknown", "unavailable") or len(state) > 255:
                raise ValueError("period_map")
            mapping[state] = cat
    if not 1 <= len(mapping) <= 64:
        raise ValueError("period_map")
    return json.dumps(mapping, sort_keys=True, ensure_ascii=False)


def suggestions(state, regime):
    if state is None or regime == "base":
        return {}
    options = state.attributes.get("options", ())
    # Match only actual states or the sensor's advertised state enumeration.
    available = [state.state, *(options[:128] if isinstance(options, (list, tuple)) else ())]

    def normalized(raw):
        return re.sub(r"[\s_-]+", " ", "".join(
            c for c in unicodedata.normalize("NFKD", raw.casefold())
            if not unicodedata.combining(c))).strip()

    mapping = {}
    for raw in dict.fromkeys(v for v in available if isinstance(v, str) and 0 < len(v) <= 255
                            and "\n" not in v and "\r" not in v):
        label = normalized(raw)
        for period, labels in _PERIODS.items():
            if regime == "hphc" and (label in labels or label == {"hp": "hp..", "hc": "hc.."}[period]):
                mapping[raw] = period
            elif regime == "tempo":
                for color, colors in _TEMPO.items():
                    cat = f"{color}_{period}"
                    if (label == _TEMPO_TIC[cat]
                            or any(label in (f"{p} {c}", f"{c} {p}") for p in labels for c in colors)):
                        mapping[raw] = cat
    return fields(regime, json.dumps(mapping))
