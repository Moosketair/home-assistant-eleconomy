# Compatibilité Home Assistant / Home Assistant compatibility

| Environnement / Environment | Qualification |
|---|---|
| Home Assistant Container 2026.11.1, Linux `amd64` | Minimum retenu ; mode Local qualifié en isolation. / Minimum supported version; Local mode qualified in isolation. |
| Home Assistant Container 2026.12.0, Linux `amd64` | Recette ciblée réussie ; ce n’est pas une qualification exhaustive. / Focused validation passed; not exhaustive qualification. |
| Home Assistant OS, autres architectures / other architectures | Non qualifiés, pas déclarés incompatibles. / Not qualified, not declared incompatible. |

La qualification initiale couvre le panneau et la carte, le mode Local hors ligne, et les restaurations native et à froid sur des volumes neufs. La bêta 2 conserve SQLite v10. Son remplacement local de paquet ne qualifie pas une mise à jour Marketplace. La restauration native chiffrée et la production ne sont pas qualifiées. MyElectricalData, Conso API et Hybride restent expérimentaux ; aucun compte Enedis réel, fichier authentique ou horaire HP/HC distant n’a été qualifié.

Initial validation covers the panel and card, offline Local use and native and cold-copy restores on fresh volumes. Beta 2 retains SQLite v10. Local package replacement does not qualify a Marketplace update. Encrypted native restore and production are unqualified. MyElectricalData, Conso API and Hybrid remain experimental. No real Enedis account, authentic export file or remotely reported peak/off-peak schedule has been qualified.

Le [rapport local bêta 3](releases/0.1.0-beta.3.md) distingue les nouveaux essais Core 2026.11.1 et 2026.12.0, les remplacements du code bêta 2 en environnement isolé et les cas qui restent non qualifiés. / The [local beta.3 report](releases/0.1.0-beta.3.md) distinguishes new tests on Core 2026.11.1 and 2026.12.0, isolated beta.2 package replacements and what remains unqualified.

Le [rapport local bêta 4 R1](releases/0.1.0-beta.4-r1.md) décrit le remplacement exact de bêta 3 et le retour avec restauration d’un volume cohérent ; un retour du code seul n’est pas qualifié. / The [local beta.4 R1 report](releases/0.1.0-beta.4-r1.md) covers exact beta.3 package replacement and rollback with a consistent restored volume; a code-only rollback is not qualified.

Pour 5.1.D, la matrice locale concerne Core 2026.11.1, 2026.12.0 et 2026.12.2 avec SQLite et Chromium. Le rapport 5.1.D associe les intégrales, les recettes ciblées et leurs réserves au commit testé. Aucun résultat de cette matrice ne qualifie MariaDB, PostgreSQL, HA OS, une mise à jour HACS réelle ou la production. / The 5.1.D local matrix targets Core 2026.11.1, 2026.12.0 and 2026.12.2 with SQLite and Chromium. See the 5.1.D delivery report for the full and targeted results and their limits on the tested commit.

[Guide utilisateur](UTILISATION.md) · [User guide](USER-GUIDE.md) · [Notes bêta 2 FR/EN](releases/0.1.0-beta.2.md)
