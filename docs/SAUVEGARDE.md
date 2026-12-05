# Sauvegarde, restauration et repli manuel

## Sauvegarder et restaurer sans dissocier les données

| Élément | Emplacement |
|---|---|
| Programme et ressources installés | `/config/custom_components/eleconomy/`, remplaçable lors d’une mise à jour. Conserver la version et l’empreinte du paquet qui accompagne la sauvegarde. |
| Entrée de configuration, registres, tableaux de bord | Stockage natif de Home Assistant (`/config/.storage/` pour les éléments gérés en stockage natif). Ne pas recréer une entrée pour restaurer son identité. |
| Tarifs, historiques, agrégats, provenance | `/config/.storage/eleconomy/<entry_id>.sqlite` v10 et éventuels `-wal`, `-shm`, `-journal`. |
| Identifiants de passerelle expérimentale | `/config/.storage/eleconomy.gateway.<référence>` ; Store séparé, pas une preuve de chiffrement au repos. |

Les préférences du panneau qui résident dans le navigateur ne suivent pas la sauvegarde Home Assistant. Sauvegarder les données de Recorder externe séparément : elles ne sont pas dans la copie de `/config`.

1. Dans **Paramètres → Système → Sauvegardes**, produire une sauvegarde native locale de la configuration, avec l’historique si Recorder utilise sa SQLite locale. Préférer une sauvegarde chiffrée et conserver la clé d’urgence séparément ; protéger toute copie téléchargée, qui peut avoir été déchiffrée à l’export. La restauration native chiffrée et celle des identifiants de passerelle ne sont pas qualifiées.
2. En complément, arrêter complètement et normalement le bon Home Assistant. Sans écrivain actif, copier tout le volume `/config` vers une destination privée, permissions et fichiers cachés compris. Ne pas dissocier les fichiers auxiliaires de leur base. Si l’arrêt normal ou la source du volume sont incertains, interrompre la procédure. Contrôler l’intégrité de la copie puis redémarrer l’instance d’origine sans modifier son volume.
3. Vérifier la restauration sur une **instance isolée et un volume neuf**, avec version compatible. Importer l’archive native depuis l’accueil Home Assistant, ou peupler le volume arrêté avec la copie à froid avant démarrage. Comparer les sources, options, tarifs, historiques, provenance et tableau de bord ; vérifier aussi la collecte d’un nouvel incrément sans doublon. Le succès de la recette native ne garantit pas une transaction commune de tous les éléments de `.storage` lors de toutes les rotations de WAL.

Ne pas remplacer un fichier SQLite isolé pendant le fonctionnement. Le remplacement externe simultané SQLite et journal n’est pas pris en charge.

## Repli manuel

Après sauvegardes, vérifier [la compatibilité](HA-COMPATIBILITY.md) et utiliser le paquet complet d’un tag autorisé, avec le bundle déjà construit. Depuis ses fichiers, copier `custom_components/eleconomy/` dans la configuration Home Assistant, sans copier les sources de développement, archives ou tests et sans écraser un dossier actif. Redémarrer Home Assistant, ajouter **Eleconomy** et configurer le [mode Local](UTILISATION.md#choisir-ses-sources-locales). L’intégration n’écrit pas les préférences Énergie de Home Assistant. Ne pas mélanger le gestionnaire Marketplace et le repli manuel pour une même installation.

## Désactiver, désinstaller et revenir en arrière

- **Mise à jour :** sauvegarder, vérifier la version et remplacer le code sans supprimer l’entrée ni SQLite. Les historiques réels doivent être intégralement préservés lors des futures mises à jour.
- **Incident :** désactiver l’entrée est réversible. Avant un retour arrière, faire une copie à froid séparée de l’état récent, puis restaurer le point vérifié sur un volume de remplacement avec le paquet et la version Home Assistant correspondants. Un point ancien ne contient pas les données acquises depuis ; conserver le volume récent. Pas de fusion manuelle ni de suppression SQLite pour dépanner.
- **Retrait volontaire :** sauvegarder, supprimer l’entrée et retirer les cartes configurées. Désinstaller via le gestionnaire utilisé, ou mettre les fichiers manuels en quarantaine hors de `custom_components` pendant la maintenance, puis redémarrer. La base dédiée est conservée ; une nouvelle entrée ne l’adopte pas automatiquement. Pour une passerelle, révoquer séparément le consentement chez l’opérateur.

[English backup and restore guide](USER-GUIDE.md#backup-and-restore)
