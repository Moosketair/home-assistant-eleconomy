# Eleconomy 0.2.0b2

Eleconomy affiche la consommation et les dépenses d’électricité dans Home Assistant. Cette préversion requiert Home Assistant 2026.11.1 ou ultérieur et le fuseau Europe/Paris.

## Mettre à jour depuis 0.2.0b1

1. Dans HACS, ouvrez Eleconomy. Affichez les préversions et choisissez explicitement **0.2.0b2**. Si nécessaire, utilisez **Retélécharger** pour choisir la version. Le dépôt personnalisé est [Moosketair/home-assistant-eleconomy](https://github.com/Moosketair/home-assistant-eleconomy), de type **Intégration**.
2. Redémarrez Home Assistant. **Gardez l’entrée Eleconomy 0.2.0b1 existante, ses réglages et son historique. Ne supprimez ni ne recréez l’entrée et conservez son stockage `.storage`.**
3. Ouvrez **Eleconomy → Paramètres → Historique**. Sélectionnez votre XLSX ou CSV de consommation Enedis. Contrôlez la période, le compteur, les kWh et les lignes écartées dans l’aperçu avant de confirmer l’import.

Une entrée des versions 0.1 est incompatible avec cette préversion.

## Importer un fichier Enedis

Utilisez l’export de consommation d’origine, de 8 Mio maximum. Les courbes à intervalles et les totaux journaliers sont reconnus. L’aperçu expire après dix minutes. Vérifiez le compteur si le fichier ne contient pas son identifiant. Le fichier est traité par Home Assistant. La passerelle MyElectricalData reste facultative.

Pour le foyer, les courbes Enedis priment sur les relevés locaux. En l’absence de courbe Enedis complète, un total journalier conserve ses kWh sans répartition horaire ni HP/HC. Le coût HP/HC reste alors incomplet.

## Tableau de bord

Les appareils sont déjà inclus dans le foyer. Le coût de chaque appareil correspond à son énergie. Sur les périodes où 0.2.0b1 a seulement conservé les kWh, le coût peut rester incomplet. **Relire l’historique local** peut compléter le coût si les créneaux sont encore dans Recorder.

L’estimation de fin de mois utilise les jours terminés et entièrement couverts, avec l’abonnement compté une seule fois. Trois capteurs Home Assistant exposent la consommation du jour, les dépenses du jour et l’estimation de fin de mois.
