# Eleconomy

**Français** · [English](README.en.md)

![Logo Eleconomy](docs/design/logo.png)

Suivez votre consommation d’électricité, vos dépenses TTC et votre budget dans Home Assistant. Eleconomy propose un panneau dédié et une carte Lovelace, en français et en anglais.

> **`0.1.0-beta.2` est une préversion expérimentale.** Installez uniquement une version proposée par Marketplace et sauvegardez Home Assistant avant de l’installer ou de la mettre à jour. Enedis et Hybride restent expérimentaux.

- **Consommation** : historique et comparaisons, calendrier, analyse par équipement ou groupe et estimation de la consommation de fond.
- **Dépenses** : Base, heures pleines/heures creuses et Tempo ; prix et abonnement TTC, tarifs historiques et changements programmés, budget et prévisions. Renseignez vos prix exacts ou utilisez une source compatible : Eleconomy ne fournit pas un catalogue universel et ne remplace pas une facture.
- **Confidentialité** : pas de télémétrie ni de compte Eleconomy. Après installation, le mode Local fonctionne sans Internet et sans Enedis. La finance détaillée utilise les permissions administrateur de Home Assistant.

Le panneau 5.1.C est décrit dans le [guide de l’interface](docs/INTERFACE.md). Les captures intégrées à ce document illustrent les versions antérieures.

![Ancien accueil Eleconomy avec des données synthétiques](docs/design/captures-05a/01-resume.png)

**Local** utilise les entités HA compatibles et constitue le seul mode qualifié pour le premier pilote réel. **Enedis** utilise l’historique d’une passerelle consentie, sans mesure en direct. **Hybride** ajoute cet historique à une mesure locale sans additionner deux fois la même énergie. MyElectricalData et Conso API sont facultatifs, expérimentaux et sans garantie de disponibilité.

**Compatibilité** : Home Assistant **2026.11.1** minimum ; Container Linux `amd64` qualifié en Local sur cette version, recette ciblée réussie sur Container 2026.12.0. HA OS et les autres architectures ne sont pas qualifiés.

## Installation

Dans **Paramètres → Marketplace → Ajouter depuis un lien**, ajoutez `https://github.com/Moosketair/home-assistant-eleconomy` comme intégration. Activez l’option de préversion, vérifiez le numéro affiché et installez la version publiée. Ajoutez **Eleconomy** dans **Appareils et services** et choisissez **Local** pour démarrer avec vos capteurs. Aucun référencement au catalogue n’est annoncé.

[Guide utilisateur : installation, sources, tarifs, carte et sauvegardes](docs/UTILISATION.md) · [Sauvegarde et repli manuel](docs/SAUVEGARDE.md) · [Notes bêta 2](docs/releases/0.1.0-beta.2.md)

[Développement](docs/DEVELOPMENT.md) · [Licence MIT](LICENSE) · [Visuels élaborés à partir de références générées avec ChatGPT et notices tierces](THIRD-PARTY-NOTICES.md)
