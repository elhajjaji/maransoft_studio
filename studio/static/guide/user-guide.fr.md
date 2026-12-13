# Guide d'utilisateur de UtilsParc Studio

UtilsParc Studio crée des applications web à partir d'une description écrite. Vous décrivez le besoin ; des agents écrivent, construisent et testent l'application ; puis le Studio la déploie. Vous la faites ensuite évoluer par demandes successives, et vous pouvez l'exporter pour la déployer ailleurs. La description peut être écrite dans n'importe quelle langue : l'application générée utilise la langue de la description.

Ce guide suit l'ordre d'utilisation : ouvrir le Studio, créer une application, suivre sa construction, l'utiliser, la faire évoluer, l'exporter, la supprimer. La dernière partie s'adresse aux administrateurs.

## Architecture

Le schéma d'architecture en haut de ce guide montre les briques du produit :

- **Interface web** : ce que vous voyez dans le navigateur (accueil, nouvelle application, fiche d'application, espace et usage, réglages, aide).
- **Serveur du Studio** : enregistre les applications, lance les constructions (plusieurs à la fois), les interrompt, mesure l'espace disque et prépare les exports.
- **Agents** (Claude) : le Rédacteur structure la description ; le Développeur écrit le code et les tests, puis corrige ce que signalent les contrôles.
- **Harnais** : le modèle d'application (Python, FastAPI), les contrôles qualité (tests, style, typage) et le déploiement Docker.
- **Forgejo embarqué** (mode serveur) : le Git embarqué garde un dépôt par application ; son registre d'images Docker garde l'image de chaque version ; ses comptes servent à se connecter au Studio.
- **Services externes facultatifs** : Azure DevOps (dépôt et pipeline), JFrog (images), Kubernetes (déploiement).
- **Application générée** : un dossier par application, avec son code, ses tests, sa description et son image Docker.
- **Export** : l'image plus des scripts Windows et Linux pour la pousser vers un registre et la déployer avec Docker Compose ou Kubernetes.

## Ouvrir le Studio

- **Sur votre poste** : double-cliquez sur `Studio.cmd` (dans le dossier `studio`), ou tapez `/app-harness:studio` dans Claude Code. Le Studio s'ouvre dans le navigateur à une adresse `127.0.0.1` et ne fonctionne que sur ce poste.
- **Sur le serveur d'équipe** : ouvrez l'adresse du Studio (par exemple `http://studio.<domaine>/`) et connectez-vous avec votre compte Forgejo. Vous pilotez vos propres applications ; les administrateurs pilotent toutes les applications.

La langue de l'interface se choisit dans le menu des langues (English, Français, العربية, Español, Italiano, Português, Русский, हिन्दी, 中文) ; le choix est mémorisé dans le navigateur.

L'accueil affiche le nombre d'applications, celles en ligne, l'état des outils du poste et les tâches en cours.

## Créer une application

Cliquez sur **« Nouvelle application »**. L'assistant compte quatre étapes ; l'aperçu à droite se met à jour pendant la saisie.

### 1. L'idée

- **Nom de l'application** : le nom lisible, par exemple « Application de gestion des notes de frais ».
- **Description** : ce que l'application doit faire, pour qui, avec quelles données et quelles règles. Écrivez en Markdown (titres `#`, listes `-`, `**gras**`). Partez d'un **modèle** (inventaire, réservation, demandes avec validation, plan vierge) si besoin.
- **« Améliorer avec l'agent Rédacteur »** : l'agent structure vos notes et documents, et liste les points à trancher.
- **Documents** (facultatif) : cahier des charges, comptes rendus, annexes, maquettes. Tous formats : Word, Excel, PowerPoint, PDF, e-mails, images, texte.
- **Accroche** (facultatif) : affichée sous le titre ; vide, c'est la première ligne de la description qui sert.
- **Dossier de l'application** : calculé à partir du nom. Le dernier dossier est le **nom technique** : minuscules sans accents, mots de liaison retirés (application, app, de, la…), mots reliés par `_`, préfixés par votre trigramme. Exemple : « Expense management application » donne `ael_expense_management`. Le chemin est recalculé à chaque changement du nom. Vous pouvez le modifier ; un dossier parent manquant sera créé.

Le message vert sous le nom confirme le nom technique et le dossier. Un message rouge explique ce qui bloque (dossier déjà utilisé, chemin incomplet…).

### 2. Le modèle

Choisissez le type d'application. Le modèle « Application web Python » fournit une API, une interface web, des tests et un Dockerfile.

### 3. Apparence et options

- **Couleur du bandeau** : chaque utilisateur peut la changer ensuite.
- **Préfixe Docker** : ajouté aux noms des conteneurs et de l'image (par exemple `app-expense-management`).
- **Options** : dépôt Git, installation, contrôles qualité, construction par l'agent Développeur, déploiement Docker, publication de l'image, et **« Diagnostic Claude »** : un rapport des erreurs liées à Claude, utile pour repérer un blocage au niveau de votre organisation.

### 4. Vérifier et créer

Relisez le récapitulatif, puis cliquez sur **« Créer l'application »**.

## Suivre une construction

- Le **journal de l'agent** montre chaque étape en direct : modèle, Git, installation, construction, contrôles, déploiement.
- Le message « l'agent travaille toujours » apparaît pendant les longues réflexions : la construction n'est pas bloquée.
- **Plusieurs constructions à la fois** : pendant une construction, « Lancer une autre application en parallèle » rouvre l'assistant. Le sablier de la barre latérale liste les tâches en cours.
- **« Interrompre et tout supprimer »** arrête la construction à tout moment et efface ce qui a été construit : code, dossier, conteneurs, image et dépôt.
- **Diagnostic Claude** (si l'option est cochée) : le résultat indique si les erreurs viennent de la politique de votre organisation, de l'authentification, d'un quota ou du réseau. « Télécharger le rapport » donne le détail, sans aucun secret.

## Utiliser l'application générée

- Depuis sa fiche : **« Lancer »** démarre l'application, **« Ouvrir »** l'affiche dans le navigateur.
- **La connexion est obligatoire.** Le compte administrateur s'appelle `admin` ; son mot de passe de développement est défini par `APP_ADMIN_PASSWORD`. Changez-le avant tout usage réel (fichier `.env` de l'application ou de l'export).
- L'administrateur de l'application crée les comptes des autres personnes.

## Faire évoluer une application

1. Ouvrez la fiche de l'application, onglet **« Description »**.
2. Rédigez une demande (ajout, suppression, correction, amélioration), puis cliquez sur **« Ajouter la demande »**. La version d'origine reste intacte ; chaque demande garde son auteur et sa date.
3. Le Studio écrit la description à jour dans le dossier de l'application pour les agents. L'historique montre les demandes **intégrées** et celles **à intégrer** : l'agent Développeur prend ces dernières à la prochaine construction.

Une **révision complète** remplace le texte de base quand vous voulez repartir d'un texte propre.

## Espace et usage

Le menu **« Espace et usage »** montre, pour chaque application :

- la place prise par chaque partie : code, historique Git, environnement Python, dépendances, images et volumes Docker ;
- la part de l'image propre à l'application seule (le reste est partagé avec les autres) ;
- le nombre de démarrages et d'ouvertures du code, et la date de dernière utilisation ;
- un accès rapide au dossier, au code (VS Code) et au chemin ;
- **« Supprimer et libérer »**, qui montre l'espace libéré avant de supprimer.

Triez par taille, par usage ou par ancienneté pour repérer les applications qui ne servent plus.

## Exporter et déployer ailleurs

Sur la fiche de l'application, carte **« Exporter pour déployer ailleurs »** :

1. Cochez ou non **« Inclure l'image »** : un fichier de plusieurs centaines de Mo, utile quand le serveur cible ne peut pas joindre le registre.
2. Cliquez sur **« Exporter l'image et les scripts »**, puis **« Télécharger le .zip »** ou **« Ouvrir le dossier »**.
3. Dans l'export, ouvrez `docker/.env` et **remplacez `CHANGE_ME`** par le mot de passe administrateur choisi. Les scripts de déploiement refusent de démarrer tant que ce n'est pas fait.

L'export contient :

- `push.ps1` (Windows) et `push.sh` (Linux) : poussent l'image vers un registre, après `docker login`, et mettent à jour `APP_IMAGE` dans `docker/.env`.
- `deploy-docker.ps1` et `deploy-docker.sh` : démarrent l'application avec `docker/docker-compose.yml` et `docker/.env`.
- `deploy-kube.ps1` et `deploy-kube.sh` : appliquent `kube/app.yaml` (Deployment, Service, Ingress) avec `kubectl`, et créent le secret de l'application à partir de `docker/.env`.
- `README.md` : les commandes exactes pour cette application.

Exemples sous Windows :

```
.\push.ps1 -Registry registry.example.com/team -Version 1.0.0
.\deploy-docker.ps1
.\deploy-kube.ps1 -Namespace team-di -Domain apps.example.com
```

Sous Linux : `./push.sh registry.example.com/team 1.0.0`, `./deploy-docker.sh`, `./deploy-kube.sh team-di apps.example.com`.

Quand le registre, le namespace et le domaine sont définis dans le Studio (voir Administration), les scripts fonctionnent sans arguments.

## Supprimer une application

- **« Retirer de la liste »** garde le dossier et le dépôt.
- **« Supprimer l'application… »** efface le code, l'historique Git, les conteneurs, l'image, les volumes et le dépôt. Un aperçu liste ce qui sera supprimé ; retapez le nom de l'application pour confirmer. Les éléments hébergés ailleurs (Azure DevOps, JFrog, Kubernetes) sont listés avec leur lien, à supprimer dans l'outil concerné.
- Supprimer une application en cours de construction arrête la construction et efface tout.

## Administration

Les pages **Réglages**, **Connexions** et **Comptes** sont protégées : mot de passe administrateur sur un poste, rôle administrateur sur le serveur.

### Réglages

- **Général** : préfixe Docker par défaut, dossier parent par défaut, **votre trigramme** (par exemple `AEL`). Sans trigramme, le Studio le déduit de votre nom Git (Prénom Nom → PNO). **Organisation** et **Équipe** : affichées dans la signature du Studio et des applications générées (par défaut « Mon organisation » et « Mon équipe »).
- **Export et déploiement** : valeurs utilisées dans les scripts d'export.
  - inclure l'image par défaut ;
  - registre d'images (vide : celui de JFrog) ;
  - port sur le serveur Docker, environnement, identifiant administrateur de l'application ;
  - pour Kubernetes : namespace, domaine, classe d'ingress, secret TLS (adresse https), secret de récupération d'image, nombre de réplicas, mémoire maximale. Vide : valeurs de la connexion Kubernetes.
- **Git** : auteur des commits, modèle d'adresse du dépôt distant, branche, push automatique.

Le Studio ne stocke aucun mot de passe d'application. Les jetons (Git, JFrog, Azure DevOps, Kubernetes) sont confiés aux outils du poste, jamais écrits en clair.

### Connexions

Toutes facultatives, désactivées par défaut :

- **JFrog** : publie l'image de chaque application.
- **Azure DevOps** : dépôt et pipeline (contrôles qualité, puis image Docker).
- **Kubernetes** : déploie l'image dans un namespace, à l'adresse `<nom>.<domaine>`.

### Comptes (mode serveur)

Création de comptes, rôle (utilisateur ou administrateur), mot de passe et activation. Ce sont les comptes du Forgejo embarqué.

## Questions fréquentes

- **« Le dossier existe déjà et n'est pas vide »** : changez le nom de l'application ou modifiez le dernier dossier du chemin.
- **Le nom technique n'a pas mon trigramme** : renseignez « Votre trigramme » dans Réglages > Général.
- **« refusé : commande bloquée par la politique Claude Code »** dans le journal : la politique de votre organisation interdit certaines commandes à l'agent. Le Studio lance lui-même les contrôles qualité après l'agent, et la construction continue. Pour un rapport, cochez l'option « Diagnostic Claude ».
- **« Docker ne répond pas »** : démarrez Docker Desktop, puis relancez l'action ou « Mesurer à nouveau ».
- **L'export est long** : l'image est construite si elle n'existe pas encore, puis enregistrée dans le fichier `.tar`. Décochez « Inclure l'image » si le serveur cible peut joindre le registre.
