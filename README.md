# Eleconomy 0.2.0b3 · Préversion

Eleconomy affiche la consommation et les dépenses d’électricité dans Home Assistant. Cette préversion requiert Home Assistant 2026.11.1 ou ultérieur et le fuseau Europe/Paris.

## Mettre à jour depuis 0.2.0b2

1. **Gardez l’entrée Eleconomy 0.2.0b2 et son stockage `.storage`**, avec les réglages et l’historique existants. Ne supprimez ni ne recréez l’intégration.
2. Dans HACS, ouvrez Eleconomy, affichez les préversions et sélectionnez explicitement **0.2.0b3**. Si nécessaire, utilisez **Retélécharger** pour choisir la version. Le dépôt personnalisé est [Moosketair/home-assistant-eleconomy](https://github.com/Moosketair/home-assistant-eleconomy), de type **Intégration**.
3. Redémarrez Home Assistant et ouvrez Eleconomy. Dans **Paramètres**, ajustez au besoin le **jour de début du cycle** et enregistrez.

Une entrée des versions 0.1 est incompatible avec cette préversion.

## Accueil et cycle

Les cartes **Aujourd’hui**, **Cycle en cours** et **Estimation à la clôture** restent en euros. L’historique en dessous permet de consulter les dépenses ou la consommation. La vue **Mois** suit le cycle de facturation.

Le cycle commence le 1er par défaut. Si le mois ne possède pas le jour choisi, il commence le dernier jour de ce mois. La clôture est le dernier jour inclus.

Les flèches sur les cartes indiquent un écart lorsque les relevés couvrent suffisamment la période de comparaison. Le détail donne sa référence et la répartition des montants entre énergie et abonnement. Pour **Semaine** et **Année**, la comparaison est accessible à la demande dans le détail du cycle.

## Fichiers Enedis

Dans **Paramètres → Historique**, ouvrez le XLSX ou CSV de consommation, de 8 Mio maximum. Vérifiez le compteur, la période, les kWh et les lignes écartées dans l’aperçu avant de confirmer l’import. Un total journalier conserve ses kWh sans inventer de répartition horaire ni HP/HC.
