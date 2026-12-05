# Eleconomy

**Français** · [English](README.en.md)

![Logo Eleconomy](docs/design/logo.png)

Suivez votre consommation d’électricité, vos dépenses TTC et votre budget dans Home Assistant. Eleconomy propose un panneau dédié et une carte Lovelace, en français et en anglais.

> **Première bêta `0.1.0-beta.1` expérimentale. N’installez que si le tag est proposé par Marketplace.** Sauvegardez Home Assistant avant installation. Des défauts peuvent subsister ; les passerelles et fichiers authentiques Enedis n’ont pas été qualifiés en réel, et Home Assistant OS n’a pas encore été qualifié.

- **Consommation** : historique et comparaisons, calendrier, analyse par équipement ou groupe et estimation de la consommation de fond.
- **Dépenses** : Base, heures pleines/heures creuses et Tempo ; prix et abonnement TTC, tarifs historiques et changements programmés, budget et prévisions. Renseignez vos prix exacts ou utilisez une source compatible : Eleconomy ne fournit pas un catalogue universel et ne remplace pas une facture.
- **Confidentialité** : pas de télémétrie ni de compte Eleconomy. Après installation, le mode Local fonctionne sans Internet et sans Enedis. La finance détaillée utilise les permissions administrateur de Home Assistant.

![Résumé Eleconomy avec des données synthétiques](docs/design/captures-05a/01-resume.png)

**Local** utilise les entités HA compatibles et constitue le seul mode qualifié pour le premier pilote réel. **Enedis** utilise l’historique d’une passerelle consentie, sans mesure en direct. **Hybride** ajoute cet historique à une mesure locale sans additionner deux fois la même énergie. MyElectricalData et Conso API sont facultatifs, expérimentaux et sans garantie de disponibilité.

**Compatibilité** : Home Assistant **2026.11.1** minimum ; Container Linux `amd64` qualifié en Local sur cette version, recette ciblée réussie sur Container 2026.12.0. HA OS et les autres architectures ne sont pas qualifiés.

## Installation après publication

Dans **Paramètres → Marketplace → Ajouter depuis un lien**, ajoutez `https://github.com/Moosketair/home-assistant-eleconomy` comme intégration. Activez l’option de préversion, installez la bêta, redémarrez Home Assistant puis ajoutez **Eleconomy** et configurez vos sources. Vérifiez le numéro de préversion avant de confirmer l’installation ; aucun référencement au catalogue n’est annoncé.

[Guide utilisateur : installation, sources, tarifs, carte et sauvegardes](docs/UTILISATION.md) · [Sauvegarde et repli manuel](docs/SAUVEGARDE.md) · [Notes de version](docs/releases/0.1.0-beta.1.md)

[Développement](docs/DEVELOPMENT.md) · [Licence MIT](LICENSE) · [Visuels élaborés à partir de références générées avec ChatGPT et notices tierces](THIRD-PARTY-NOTICES.md)
