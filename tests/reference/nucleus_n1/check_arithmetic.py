"""Vérifie uniquement les égalités rationnelles déclarées dans le corpus N1."""

import json
from fractions import Fraction
from math import prod
from pathlib import Path


def main():
    cases = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
    seen = set()
    count = 0
    for case in cases:
        key = case["id"]
        if key in seen or not case["entree"] or not case["attendu"]:
            raise ValueError(f"{key}: doublon ou scénario incomplet")
        seen.add(key)
        for label, (terms, expected) in case.get("calculs", {}).items():
            if not terms or any(not term for term in terms):
                raise ValueError(f"{key}/{label}: somme ou produit vide")
            value = sum(prod(Fraction(factor) for factor in term) for term in terms)
            if value != Fraction(expected):
                raise ValueError(f"{key}/{label}: {value} != {expected}")
            count += 1
    print(f"{len(seen)} scénarios déclarés ; {count} égalités rationnelles vérifiées.")


if __name__ == "__main__":
    main()
