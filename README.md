# Eleconomy pour Home Assistant

La **préversion 0.2.0b7** simplifie les quatre cartes de dépenses de l’accueil. Elle nécessite Home Assistant Core 2026.11.1 ou une version ultérieure.

## Mise à jour depuis 0.2.0b6

1. **Conservez l’entrée Eleconomy et le dossier `.storage`** pour garder les réglages, la connexion et les relevés.
2. Dans **HACS → Eleconomy**, affichez les préversions et sélectionnez **0.2.0b7**. Si besoin, ouvrez le menu à trois points et choisissez **Télécharger à nouveau** pour accéder au choix de version.
3. Téléchargez la mise à jour, redémarrez Home Assistant et ouvrez **Eleconomy**. Aucune reconnexion ni réimportation n’est nécessaire.

## Lire les cartes

Les montants restent en euros quand vous changez la période ou l’unité de l’historique. Ouvrez le chevron d’une carte au clic, au toucher ou au clavier avec Entrée ou Espace pour consulter les dates, les dépenses d’énergie, l’abonnement et la période de comparaison.

- **Aujourd’hui** compare les dépenses à celles d’hier à la même heure.
- **Cycle en cours** compare les deux cycles au même stade. La ligne « Précédent clôturé » donne le montant du cycle précédent entier, abonnement inclus, même si l’estimation est encore indisponible. Lorsque des relevés ou des tarifs manquent, le détail explique pourquoi le total est absent.
- **Estimation fin de cycle** indique la date de clôture et compare l’estimation au cycle précédent terminé.
- **Dépenses de l’année** affiche l’année en cours et les dépenses connues depuis le 1er janvier.

Les flèches apparaissent uniquement si la comparaison est possible et si l’écart arrondi au centime est non nul. Quand la comparaison porte sur des journées communes, leur nombre figure dans le détail.
