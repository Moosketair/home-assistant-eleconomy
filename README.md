# Eleconomy

**Français** · [English](README.en.md)

![Logo Eleconomy](docs/design/logo.png)

Suivez votre consommation d’électricité, vos dépenses TTC et votre budget dans Home Assistant. Eleconomy propose six pages, des entités facultatives et des cartes Lovelace, en français et en anglais.

> **`0.1.0-beta.8` est une préversion.** Utilisez Marketplace (le successeur de HACS sur ces versions de Home Assistant) et sauvegardez avant la mise à jour. Enedis et Hybride restent expérimentaux.

- **Consommation** : historique et comparaisons, calendrier, analyse par équipement ou groupe et estimation de la consommation de fond.
- **Dépenses** : Base, heures pleines/heures creuses et Tempo, avec la part fixe connue incluse dans les dépenses générales. Consultez le budget, la régularisation indicative et la mensualité conseillée. Eleconomy ne certifie pas les factures.
- **Confidentialité** : pas de télémétrie ni de compte Eleconomy. Après installation, le mode Local fonctionne sans Internet et sans Enedis. Les nouvelles entités sont facultatives et leur exposition financière requiert une confirmation.

![Accueil Eleconomy beta.6 avec des données de démonstration](docs/design/captures-beta6/accueil.png)

**Local** utilise les entités HA compatibles et constitue le parcours recommandé. **Enedis** utilise l’historique d’une passerelle consentie, sans mesure en direct. **Hybride** ajoute cet historique à une mesure locale sans additionner deux fois la même énergie. MyElectricalData et Conso API sont facultatifs, expérimentaux et sans garantie de disponibilité.

**Compatibilité** : Home Assistant **2026.11.1** minimum. Voir la [matrice et ses limites](docs/HA-COMPATIBILITY.md).

## Installation

Dans **Paramètres → Marketplace → Ajouter depuis un lien**, ajoutez `https://github.com/Moosketair/home-assistant-eleconomy` comme intégration. Si le dépôt est déjà présent, ouvrez sa fiche. Activez les préversions, sélectionnez **`0.1.0-beta.8`**, puis redémarrez Home Assistant après l’installation. Sur une installation neuve, ajoutez **Eleconomy** dans **Appareils et services** et choisissez **Local**. En mise à jour, conservez l’entrée existante.

[Guide utilisateur](docs/UTILISATION.md) · [Entités et cartes Lovelace](docs/ENTITES-ET-CARTES.md) · [Sauvegarde et restauration](docs/SAUVEGARDE.md) · [Notes beta.8](docs/releases/0.1.0-beta.8.md)

[Développement](docs/DEVELOPMENT.md) · [Licence MIT](LICENSE) · [Visuels élaborés à partir de références générées avec ChatGPT et notices tierces](THIRD-PARTY-NOTICES.md)
