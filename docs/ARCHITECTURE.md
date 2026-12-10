# Architecture Eleconomy

L’intégration `eleconomy` s’exécute dans Home Assistant. Le moteur Python normalise les observations, agrège par source et période et conserve la provenance. Depuis beta.5, le [noyau est la seule référence active](NUCLEUS-N4.md) et stocke ses preuves et le catalogue dans une base liée à l’entrée. Le frontend TypeScript est compilé en un unique module local ; le panneau et la carte utilisent les API authentifiées de Home Assistant. La finance détaillée et l’import sont réservés aux administrateurs.

Les entités de sources sont choisies par sémantique. Les mesures d’appareils ne s’additionnent pas au compteur général. Un index incomplet, une période non qualifiée ou un prix absent ne deviennent pas des zéros. Les données Énergie de Home Assistant ne sont pas modifiées. L’intégration n’impose aucune télémétrie ni passerelle.

## Historique — complément 04.E, preuves distantes et import local

Les preuves distantes sont séparées des mesures locales. Une journée distante complète ou une courbe distante complète correctement qualifiée peut servir à la consolidation ; une série incomplète ne déloge pas une journée complète. Les preuves de tarif sont distinctes du total d’énergie. Les horaires déclarés ne sont pas automatiquement des prix ni des périodes applicables. L’import de fichiers commence par un aperçu en lecture : l’administrateur confirme les nouvelles données, avec contrôle d’identité et protection contre doublons et conflits. Voir les [formats d’import](ENEDIS-IMPORT.md) et [passerelles expérimentales](GATEWAYS.md).

La configuration, les identifiants éventuels et le fichier SQLite ne sont pas stockés dans le code installé. Voir [sauvegarde et reprise](SAUVEGARDE.md).

## Bêta 3 — reprise Recorder et contrat

La [récupération historique HA](HISTORY.md) reconstruit uniquement des agrégats journaliers de statistiques horaires, avec provenance `statistics`. Les curseurs par demande et par époque utilisent la table `settings`, sans migration du schéma v10. Profil et curseur sont dans la même transaction d’écriture. Les comparaisons exigent une preuve de couverture mesurée ; les intervalles disponibles de Recorder sont exposés séparément. Ni les statistiques horaires ni les états d’un registre TIC non identifié ne constituent des preuves d’une ventilation.

Un abonnement annuel est enregistré comme montant décimal annuel ; chaque prorata utilise exactement le douzième rationnel dans le modèle mensuel. Les versions historiques sans ce champ conservent leur interprétation. Saisons optionnelles : des débuts de périodes, une heure de transition éventuelle et un drapeau d’incertitude. Les anciennes règles de calendrier sont conservées à la lecture des versions existantes.

## Bêta 4 — compatibilité locale

SQLite reste en v10. Les reprises ciblées ajoutent un bilan compact par source au curseur existant. Une écriture statistique avant la borne conservatrice archive la déclaration de continuité avec le lot qui l’utilise ; les données conservent l’origine `statistics`. Les opérations historiques continuent de partager le verrou Recorder. La reprise utilise des profils journaliers : aucun ajout massif d’états HA ni de demi-heures synthétiques. L’import de températures n’est pas activé : la moyenne horaire Recorder ne prouve ni la couverture dans l’heure ni la continuité d’identité, et n’est pas interchangeable avec le profil de température pondéré actuel.

La configuration des paiements distingue le plan de prélèvements de la période facturée. La version antérieure peut lire la base v10, mais le retour en arrière avec des options bêta.4 modifiées n’est pas qualifié (par exemple les exceptions de l’échéancier). Conserver une sauvegarde cohérente de Home Assistant avant changement de version.

## Bêta 5 R1 — cycle de vie des preuves locales

L’énergie et sa couverture sont distinctes des enveloppes utilisées pour appliquer le tarif. L’archivage applique la même règle d’appartenance que la lecture, puis ne retient que des blocs monétaires. Une réorganisation des profils ne rend pas les anciennes quantités périmées, mais ne permet pas de reconstituer des mesures fines après rétention. Voir la [matrice de conservation et de qualification R1](releases/0.1.0-beta.5-r1.md).

## Cible Beta.5.N1 — noyau isolé

Le [contrat N1](NUCLEUS-N1.md) fixe la référence énergétique durable et la valorisation à la lecture pour le futur noyau. Il ne décrit pas un changement du moteur installé.

Le [noyau N2 de laboratoire](NUCLEUS-N2.md) isole la sélection, la persistance et la valorisation sans raccordement au moteur actif. La décision de transition consignée dans N1 exclut la conversion des anciens bilans et préserve les paramètres métier.
