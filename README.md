# Eleconomy pour Home Assistant

La **préversion 0.2.0b9** reprend automatiquement les relevés Enedis manquants sur les **sept derniers jours civils terminés**, jusqu’à hier inclus, en heure de Paris. Elle nécessite Home Assistant Core 2026.11.1 ou une version ultérieure.

## Mise à jour depuis 0.2.0b8

1. **Conservez l’entrée Eleconomy et le dossier `.storage`** pour garder les réglages, la connexion, les contrats et l’historique.
2. Dans **HACS → Eleconomy**, affichez les préversions et sélectionnez **0.2.0b9**. Au besoin, ouvrez le menu à trois points et choisissez **Télécharger à nouveau** pour [sélectionner une version](https://www.hacs.xyz/docs/use/repositories/dashboard/).
3. Téléchargez la mise à jour, redémarrez Home Assistant puis ouvrez **Eleconomy → Paramètres → Historique**. Une connexion MyElectricalData déjà valide reste utilisable.

## Vérifier le rattrapage automatique

Regardez la période indiquée, le nombre de jours complets et la prochaine lecture prévue. En cas de report, laissez passer l’échéance annoncée. Le planificateur réexamine les jours manquants au passage suivant, même après un redémarrage. Pour tester cette reprise, laissez le bouton **Récupérer les relevés Enedis maintenant** au repos. Il reste limité à la veille.

Après la lecture, vérifiez les **dates reçues** et la couverture. Dans l’historique, choisissez un jour puis **Voir les relevés** pour connaître les sources retenues. Une journée connue uniquement par Home Assistant, ou complétée par lui, reste candidate tant qu’elle se trouve dans la fenêtre. Une journée entièrement couverte par Enedis est ignorée, y compris lorsqu’elle provient d’un CSV ou d’un XLSX valide.

Les dates manquantes consécutives sont regroupées. Le bloc le plus récent est traité en premier. Hors report, le compteur conserve son créneau du matin. Une réponse partielle peut laisser des jours à compléter. Le prochain essai dépend du délai communiqué par la passerelle ou du créneau prévu par Eleconomy.

La fenêtre avance chaque jour à minuit. Les relevés plus anciens restent consultables et les imports manuels CSV et XLSX restent disponibles. La disponibilité des données et les quotas dépendent du fournisseur.
