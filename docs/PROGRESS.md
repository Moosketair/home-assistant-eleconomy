# Suivi Eleconomy

## 0.1.0-beta.5

Qualification locale **FAIL** après l’audit initial et deux contre-audits. Sur `e2418f0`, une purge peut encore retirer un coût Recorder établi, et la compaction statistique peut masquer un sous-total pendant le recalcul. Les deux défauts ont été reproduits sur données synthétiques. Le candidat reste local et non publiable. Voir le [bilan public de qualification](releases/0.1.0-beta.5.md). Aucune intervention sur une installation personnelle.

### Finition R1 — même version

Qualification locale **FAIL**, après l’audit initial et les deux contre-audits autorisés. Sur `1fefa05`, les défauts de purge et de compaction sont corrigés dans leurs témoins. Deux variantes avant expiration des deltas Recorder masquent encore un coût justifié, dont un rejeu identique qui peut aussi masquer les kWh. Voir le [bilan R1](releases/0.1.0-beta.5-r1.md). Candidat conservé localement, non publiable.

## 0.1.0-beta.4

Qualification locale **FAIL** après l’audit initial et deux contre-audits. Une nouvelle échéance saisie comme exception peut encore être imputée à un cycle facturé sans confirmation. Le candidat reste local, non publié. Voir le [rapport de qualification](releases/0.1.0-beta.4.md).

### Finition R1 — même version

Qualification locale **PASS avec réserves**, contre-audit indépendant final **PASS** après deux cycles R1. Le [rapport R1](releases/0.1.0-beta.4-r1.md) décrit le rattachement financier, les protections Recorder, la restauration à froid et les limites. Rien n’a été publié.

## 0.1.0-beta.3

Qualification locale **PASS avec réserves**, contre-audit final **PASS** après deux cycles. Voir le [rapport consolidé](releases/0.1.0-beta.3.md) pour les limites et les essais de compatibilité.

### Finition R1 — même version

Qualification locale **PASS avec réserves**, contre-audit final **PASS** après deux cycles R1. Le [rapport R1](releases/0.1.0-beta.3-r1.md) décrit les corrections, les essais Core/Chromium et les limites.
