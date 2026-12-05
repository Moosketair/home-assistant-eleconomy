# Architecture Eleconomy

L’intégration `eleconomy` s’exécute dans Home Assistant. Le moteur Python normalise les observations, agrège par source et période et conserve la provenance. SQLite v10 stocke observations, états de reprise et révisions. Le frontend TypeScript est compilé en un unique module local ; le panneau et la carte utilisent les API authentifiées de Home Assistant. La finance détaillée et l’import sont réservés aux administrateurs.

Les entités de sources sont choisies par sémantique. Les mesures d’appareils ne s’additionnent pas au compteur général. Un index incomplet, une période non qualifiée ou un prix absent ne deviennent pas des zéros. Les données Énergie de Home Assistant ne sont pas modifiées. L’intégration n’impose aucune télémétrie ni passerelle.

## Complément 04.E — preuves distantes et import local

Les preuves distantes sont séparées des mesures locales. Une journée distante complète ou une courbe distante complète correctement qualifiée peut servir à la consolidation ; une série incomplète ne déloge pas une journée complète. Les preuves de tarif sont distinctes du total d’énergie. Les horaires déclarés ne sont pas automatiquement des prix ni des périodes applicables. L’import de fichiers commence par un aperçu en lecture : l’administrateur confirme les nouvelles données, avec contrôle d’identité et protection contre doublons et conflits. Voir les [formats d’import](ENEDIS-IMPORT.md) et [passerelles expérimentales](GATEWAYS.md).

La configuration, les identifiants éventuels et le fichier SQLite ne sont pas stockés dans le code installé. Voir [sauvegarde et reprise](SAUVEGARDE.md).
