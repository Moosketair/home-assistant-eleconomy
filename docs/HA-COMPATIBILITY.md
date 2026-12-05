# Compatibilité Home Assistant / Home Assistant compatibility

| Environnement / Environment | Qualification |
|---|---|
| Home Assistant Container 2026.11.1, Linux `amd64` | Minimum retenu ; mode Local qualifié en isolation. / Minimum supported version; Local mode qualified in isolation. |
| Home Assistant Container 2026.12.0, Linux `amd64` | Recette ciblée réussie ; ce n’est pas une qualification exhaustive. / Focused validation passed; not exhaustive qualification. |
| Home Assistant OS, autres architectures / other architectures | Non qualifiés, pas déclarés incompatibles. / Not qualified, not declared incompatible. |

La recette Container couvre notamment le chargement à froid du panneau et de la carte, le mode Local sans Internet après installation, et la sauvegarde native et la copie à froid restaurées sur des volumes neufs. Le téléchargement Marketplace, la restauration native chiffrée, les identifiants de passerelle et la production ne sont pas qualifiés. MyElectricalData, Conso API et Hybride restent expérimentaux : aucun compte Enedis réel, fichier authentique ou horaire HP/HC distant n’a été qualifié.

The Container checks cover cold loading of the panel and card, offline Local use after installation, and restoration from a native backup and a cold copy on fresh volumes. Marketplace download, encrypted native restore, gateway credentials restore and production are unqualified. MyElectricalData, Conso API and Hybrid remain experimental. No real Enedis account, authentic export file or remotely reported peak/off-peak schedule has been qualified.

[Guide utilisateur](UTILISATION.md) · [User guide](USER-GUIDE.md) · [Notes FR/EN](releases/0.1.0-beta.1.md)
