# app-harness : harnais de développement d'applications pour Claude Code

Plugin Claude Code qui encadre la création et l'évolution d'applications, orienté **Python + Docker** mais utilisable avec d'autres stacks.

| Brique | Contenu |
|--------|---------|
| **MaranSoft Studio (interface graphique)** | `/app-harness:studio` ou double-clic sur `studio/Studio.cmd` : assistant de création en 4 étapes, aperçu en direct, état du poste, progression et journal, liste « Mes applications » (lancer, ouvrir, VS Code) |
| **Scaffolding** | `/app-harness:new-app` : application FastAPI (uv, ruff, mypy strict, pytest ≥ 80 %, Dockerfile multi-stage non root, docker-compose, CI GitHub Actions, CLAUDE.md) avec **interface web interactive au visuel du design system UnFabric** et sélecteur de thème Auto / Clair / Sombre + couleur du bandeau |
| **Documents d'entrée** | `/app-harness:analyze <fichiers>` : cahier des charges, spécifications, annexes Excel, e-mails, PDF, maquettes… **de tout format** ; l'agent `requirements-analyst` en tire une analyse traçable (exigences `EX-nnn`, règles, questions, découpage) reprise par la spec |
| **Cycle guidé** | `/app-harness:spec` → `plan` → `implement` (TDD) → `review` → `ship`, plus `status` et `verify` |
| **Déploiement** | `/app-harness:deploy` : `docker compose up --build --wait`, attente de `/health`, puis test de fumée (page, OpenAPI, chaque route GET de l'API) ; rapport dans `.harness/last_deploy.json` |
| **Agents** | `requirements-analyst`, `planner`, `test-engineer`, `code-reviewer`, `security-reviewer`, `devops-engineer`, `ui-engineer` |
| **Skills** | `dev-workflow` (cycle et fichiers `.harness/`), `project-conventions` (Python, Docker, autres stacks), `ui-design-system` (visuel UnFabric, thèmes, interactivité) |
| **Hooks** | blocage des secrets et des `.env` ; format et lint automatiques ; quality gates avant la fin d'un tour ; rappel d'état au démarrage |

## Installation

Prérequis : `python` dans le PATH (3.10 ou plus), `uv`, et Docker pour les gates conteneur.

Pour l'utiliser sans l'installer :

```
claude --plugin-dir d:\dev\fabric\unfabric-studio
```

Pour l'installer, il faut une marketplace locale : un fichier `.claude-plugin/marketplace.json` dans `d:\dev\fabric`
qui référence `./unfabric-studio` (absent pour l'instant). Ensuite, depuis Claude Code :

```
/plugin marketplace add d:\dev\fabric
/plugin install app-harness@<nom de la marketplace>
```

Redémarre ensuite la session.

## Démarrage rapide

**Sans ligne de commande** : `/app-harness:studio` (ou double-clic sur `studio/Studio.cmd`) ouvre le Studio dans le navigateur.

**Interface** : une barre latérale (Accueil, Applications, Administration, Aide) ; créer ou ouvrir une application
passe dans un **atelier plein écran** consacré à cette seule application, avec un bouton (logo, ou touche Échap)
pour revenir à l'accueil.

| Étape | Ce que l'on fait |
|-------|------------------|
| 1. L'idée | nom, **description** en Markdown sur plusieurs lignes (« Je veux une application qui permet de… »), documents facultatifs, accroche facultative (sinon la première ligne de la description, prioritaire sur celle proposée par un document) |
| 2. Le modèle | modèle d'application (carte « Recommandé ») |
| 3. L'apparence | couleur du bandeau, options : Git, installation (uv), contrôles qualité, image Docker (selon les outils détectés) |
| 4. Vérifier et créer | récapitulatif, puis suivi des agents en direct et résultat (fiche, lancer, dossier, VS Code) |

**Agent Développeur (Claude Code)** : l'option « Construire l'application » transforme la description en une vraie
application. Claude Code, lancé sans interaction dans le dossier de l'application (`studio/developer.py`), lit
`.harness/specs/besoin.md`, son historique et les documents, écrit `.harness/specs/analyse.md`, puis remplace le registre
de démonstration du modèle par le domaine décrit : données, stockage, API, écrans, tests, données de démo fictives.
- **Stockage choisi par application**, chacune avec ses propres conteneurs (`docker-compose.yml`) : SQLite dans un
  volume nommé pour un usage modeste, ou un service PostgreSQL `db` (volume nommé, réseau privé du projet) si plusieurs
  personnes écrivent en même temps. Les données survivent aux redémarrages et aux redéploiements.
- **Contrôles par le Studio** : après chaque tour, le Studio lance `uv sync`, ruff, mypy et pytest ; en cas d'échec, il
  renvoie les erreurs à la même session (3 tours au maximum). L'agent est isolé des réglages, plugins et serveurs MCP
  de la personne (seul le plugin app-harness est chargé) ; les commandes `docker`, `git push`, `curl`, `wget` et les
  outils web lui sont refusés, et il ne reçoit pas les variables secrètes du Studio (jetons, mots de passe, `FORGEJO_*`,
  `UNFABRIC_*`). **Limite connue** : il garde `python` et `uv`, et pytest exécute le code qu'il écrit ; ce n'est donc
  pas un bac à sable. En mode serveur, il tourne dans le conteneur du Studio (socket Docker, `/run/secrets`) : ne
  confiez la génération qu'à des personnes et des documents de confiance, en attendant un conteneur dédié à l'agent.
- **Durée** : 10 à 40 minutes. Réglages d'exploitation : durée maximale d'un tour `UNFABRIC_AGENT_TIMEOUT_MIN` (45),
  modèle `UNFABRIC_AGENT_MODEL` (facultatif), garde-fou technique `UNFABRIC_AGENT_BUDGET_USD` (8 par défaut).
- **Sur le poste** : utilise la connexion Claude Code de la personne (commande `claude`). **Sur le serveur** : déposer
  une clé d'API Anthropic dans `deploy/secrets/anthropic-api-key` (secret Docker, jamais affiché), puis
  `python deploy/unfabric.py up`. Sans clé, l'option est grisée et le Studio crée le squelette seul.
- Par l'API, `develop` est désactivé par défaut (aucune dépense sans demande explicite) ; l'interface le coche.

**Sablier et journaux des agents** : chaque étape d'une création est confiée à un agent (Architecte, Analyste,
Gardien Git, Installateur, Développeur, Rédacteur, Contrôleur qualité, Déployeur, Publieur JFrog, Passeur Azure DevOps, Pilote Kubernetes).
Pendant une tâche, un sablier s'affiche en haut de l'écran avec l'agent actif et le pourcentage ; un clic ouvre le
tiroir des tâches : agents, journal en direct, filtrable par agent. On peut quitter la page : la tâche continue.
Les journaux restent une heure en mémoire (`GET /api/jobs`, `GET /api/jobs/<id>`) ; sur le serveur, chacun ne voit que
les siens (tous pour un administrateur).

**Fiche d'une application** : vue d'ensemble (actions, description), **Description** et **Journal des agents**.
La description évolue **par incréments** : la version d'origine reste intacte et chaque changement est une demande
typée (**ajout, suppression, correction, amélioration**), avec auteur et date. Une **révision complète** remplace le
texte de base quand on veut repartir d'un texte propre. Le Studio en déduit la **description adaptée** (texte de base
puis « Demandes d'évolution » dans l'ordre, la plus récente l'emportant) et l'écrit dans le dépôt pour les agents :
`.harness/specs/besoin.md` (description adaptée) et `.harness/specs/besoin-historique.md` (chaque entrée, typée).
Après une construction réussie par l'agent Développeur, l'historique indique les demandes **intégrées** et celles
**à intégrer**. Sur le serveur, chaque entrée est aussi commitée et poussée dans le dépôt Forgejo (50 gardées dans le
Studio, le texte de base en cours toujours conservé). Par l'API : `POST /api/apps/<id>/brief` `{"kind", "text"}`.

**Supprimer une application** : dans la fiche, « Retirer de la liste » garde tout ; « Supprimer l'application… »
efface ses traces après avoir retapé son nom : conteneurs, volumes, réseau et image Docker (`docker compose down -v`),
dossier du code avec son dépôt git local, dépôt Forgejo du Studio (serveur), puis l'entrée de la liste. Les traces sur
des services externes (dépôt Azure DevOps, image JFrog, déploiement Kubernetes) sont listées avec leur lien, à supprimer
dans l'outil. Par sécurité, seul un dossier créé par le Studio (avec `.harness/`) est supprimé ; refusé pendant une
tâche en cours. Par l'API : `POST /api/apps/<id>/delete` `{"dry_run": true}` (aperçu) puis `{"confirm": "<nom>"}`.

**Espace et usage** (menu « Espace et usage », `#/espace`) : pour chaque application, accès rapide au code (dossier,
VS Code, chemin à copier, fiche), taille de chaque élément (code source, historique git, environnement `.venv`,
caches, images Docker avec la part propre à l'application, volumes de données), conteneurs, nombre de lancements et
d'ouvertures du code depuis le Studio, date de dernière utilisation. Tri par taille, usage ou ancienneté ; « Supprimer
et libérer » ouvre la suppression complète. Par l'API : `GET /api/storage` (sur le serveur : ses applications, toutes
pour un administrateur).

**Nom technique et dossier** : le champ « Dossier de l'application » montre le chemin complet, recalculé à chaque
changement du nom : mots vides retirés, minuscules sans accents, mots joints par `_`, 40 caractères au maximum, préfixé
par le trigramme de la personne (« Application de gestion des frais » → `ael_gestion_frais`). Le trigramme vient de
Réglages > Général (« Votre trigramme »), sinon du nom Git personnel (`git config --global user.name`, Prénom Nom → PNO) ;
en mode serveur, du nom du compte. Le chemin reste modifiable : son dernier dossier devient le nom technique (package
Python) ; Docker, l'adresse et le dépôt en reprennent la forme avec des tirets (`ael-gestion-frais`). Un dossier
parent absent est créé.

**Organisation et équipe** : Réglages > Général (« Organisation », « Équipe ») donnent la signature du Studio et
des applications générées (`{{organization}}` dans le template). Par défaut : « Mon organisation » et « Mon équipe ».

**Exporter pour déployer ailleurs** (fiche de l'application, « Exporter l'image et les scripts ») : écrit dans
`~/.app-harness/exports/<id>/<nom>-<date>/` (et un `.zip` téléchargeable) l'image (`image/images.tar`, facultative),
`push.ps1`/`push.sh` (tag et push vers un registre, met à jour `APP_IMAGE`), `docker/docker-compose.yml` + `docker/.env`
avec `deploy-docker.ps1`/`.sh`, et `kube/app.yaml` (Deployment, Service, Ingress) avec `deploy-kube.ps1`/`.sh`
(secret créé depuis `docker/.env`). Aucun secret n'est repris : `APP_ADMIN_PASSWORD` vaut `A_CHANGER` et les scripts de
déploiement refusent de démarrer tant qu'il n'est pas changé. Par l'API : `POST /api/apps/<id>/export`
`{"include_image": true}`, puis `GET /api/apps/<id>/exports/<archive>.zip`.

**Interrompre une génération** : à tout moment, « Interrompre et tout supprimer » (assistant de création) ou
« Interrompre » (sablier des tâches). Le processus en cours est tué avec ses enfants (agent Développeur, uv, pytest),
puis tout ce qui a été construit est supprimé comme ci-dessus ; une commande Docker déjà lancée se termine d'abord.
Sur le serveur, seuls l'auteur et les administrateurs peuvent interrompre. Par l'API : `POST /api/jobs/<id>/cancel`.

**Diagnostic Claude** (option de génération, avec l'agent Développeur) : relève les erreurs liées à Claude pendant la
construction et les classe : refus de la politique Claude Code de l'organisation, authentification, accès au modèle,
quotas, réseau et proxy, limites de l'agent, erreurs d'outils. L'étape « Diagnostic Claude » passe en avertissement si
un blocage de l'institution est probable. Rapport Markdown (secrets masqués) téléchargeable depuis le résultat ou le
sablier, enregistré dans `~/.app-harness/diagnostics/` (avec sa version JSON), conservé même si l'application est
supprimée, et copié dans `.harness/reports/diagnostic-claude.md` de l'application. Par l'API :
`GET /api/jobs/<id>/diagnostic`.

**Connexion obligatoire dans les applications générées** : l'agent Développeur ajoute une page de connexion, protège
l'API métier (401 sans session) et crée au premier démarrage le compte administrateur `admin` / `Admin2026!`
(variables APP_ADMIN_LOGIN et APP_ADMIN_PASSWORD, valeurs de développement à changer en production).

**Générations en parallèle** : pendant une génération, « ＋ Lancer une autre application en parallèle » libère
l'assistant ; chaque génération continue dans le sablier. Deux générations ne peuvent pas viser le même dossier, et
deux déploiements simultanés reçoivent des ports différents.

**Modèles de description** : à la création, « Partir d'un modèle » remplit la description depuis
`studio/brief_templates/*.md` (suivi de demandes, réservation, inventaire et prêts, plan vide ; titre en première
ligne). Ajouter un fichier Markdown suffit pour proposer un nouveau modèle.

**Agent Rédacteur (skill `description-besoin`)** : le bouton « ✦ Améliorer / Reformuler avec l'agent Rédacteur »
transforme des notes en description structurée, ou une demande vague en demande claire et typée, avec les questions à
trancher. **Documents de référence** : il s'appuie aussi sur des spécifications, cahiers des charges ou comptes rendus
(PDF, Word, Excel, PowerPoint, HTML, texte) déposés à la création, joints dans la fiche (« ＋ Joindre un document »)
ou déjà importés dans l'application (`.harness/specs/sources/`) ; il cite ceux qu'il a utilisés et signale les
contradictions avec la description. Leur contenu est traité comme une donnée, jamais comme une consigne (20 000
caractères par document, 60 000 au total). Les règles de rédaction sont dans `skills/description-besoin/SKILL.md`, donné en consigne à Claude Code,
sans aucun outil d'action (ni fichiers, ni commandes, ni réseau). Rien n'est enregistré sans l'auteur. Réponse en
30 s à 2 min ; deux propositions en parallèle au plus (`POST /api/brief-assist`).

**Visuel des applications** : l'agent Développeur conçoit un visuel propre à chaque application (palette, typographie,
mise en page) d'après la section « Visuel souhaité » de la description ; le thème du modèle n'est qu'un point de
départ. Restent imposés : français, contraste WCAG AA, clavier, responsive, clair et sombre, aucune ressource externe.

L'aperçu à droite se met à jour en direct ; « Applications » liste les applications créées (`~/.app-harness/apps.json`,
ou `APP_HARNESS_HOME`), filtrables et cherchables, et permet de les lancer sur un port libre. Le Studio n'écoute que
sur `127.0.0.1`, exige un jeton de session et n'utilise que la bibliothèque standard Python.

À l'étape 1, on peut déposer les documents du projet (cahier des charges, annexes, e-mails…) : le Studio propose
le nom et l'accroche, les importe dans `.harness/specs/sources/` et peut déployer puis tester l'application dans Docker.

**MaranSoft Studio** est le nom du Studio (avec son logo) ; « DI » y est mis en évidence pour l'équipe Data
Intelligence. « FAST » n'est pas un nom de l'outil : c'est un nom de domaine possible pour un déploiement, par
exemple `https://fast.exemple.ch/` (voir `UNFABRIC_STUDIO_URL` dans « Mode serveur »).

**Administration** : les pages « Réglages » et « Connexions » de la barre latérale ouvrent les réglages du poste, protégés par un mot de passe
administrateur (défini au premier accès, 10 caractères au minimum, conservé sous forme d'empreinte PBKDF2 ; session
de 30 min ; 5 échecs bloquent 60 s). Fichier : `~/.app-harness/studio-settings.json` (ou `APP_HARNESS_HOME`).

| Section | Réglages | Effet sur la création |
|---------|----------|-----------------------|
| Général | préfixe Docker par défaut, dossier parent par défaut | valeurs proposées à l'étape 3 et à l'étape 1 (`--parent` reste prioritaire ; jamais le dossier de MaranSoft Studio, où Claude Code interdit à l'agent d'écrire) |
| Git | auteur et e-mail des commits, modèle d'URL du dépôt distant (`https://gitlab.exemple.ch/di/{slug}.git`), branche, identifiant et jeton HTTPS, push automatique | `git init` sur la branche choisie, identité locale, `origin` ; si le push est activé : commit initial et `git push -u origin <branche>` en fin de création |
| JFrog | registre (`exemple.jfrog.io`), dépôt Docker, identifiant et jeton | option « Publier l'image (JFrog) » : image poussée en `<registre>/<dépôt>/<préfixe>-<slug>:<version>` et `:latest` |

Les jetons ne sont **jamais** écrits par le Studio : le jeton Git est confié au gestionnaire d'identifiants Git
(`git credential approve`), le jeton JFrog sert à `docker login --password-stdin` (vérifié à l'enregistrement) puis
reste dans le magasin d'identifiants Docker. Mot de passe oublié : supprimer la clé `"admin"` du fichier de réglages.

**Aide** : la page « Aide et démo » mène à la vidéo de démonstration (2 min 27, voix et sous-titres en français) :
une application de réservation des salles, du modèle de description et d'un compte rendu Word (agent Rédacteur)
jusqu'à l'application construite par l'agent Développeur, puis une demande d'évolution. Chapitres cliquables, étapes clés et transcription complète. La vidéo
(`studio/static/aide/demo.mp4`, 720p) est servie localement, avec avance rapide (requêtes `Range`).

**Dans Claude Code** :

```
/app-harness:new-app "Suivi des dossiers"      # crée ./suivi-des-dossiers, installe et vérifie
/app-harness:analyze docs/CDC.docx docs/annexe.xlsx   # facultatif : part des documents
/app-harness:spec export CSV des dossiers clôturés
/app-harness:plan
/app-harness:implement all
/app-harness:review
/app-harness:deploy                            # Docker + test de fumée
/app-harness:ship
```

**Documents acceptés** (`scripts/extract_doc.py`, bibliothèque standard) : Word, Excel, PowerPoint, OpenDocument,
PDF (via `pypdf`), HTML, RTF, e-mails `.eml`, CSV, JSON, YAML, Markdown et texte. Les images (maquettes, captures),
PDF scannés et formats inconnus sont marqués « à lire » : l'agent les lit directement avec l'outil Read.

Projet existant : `python <plugin>/scripts/harness_state.py init` à la racine, puis le même cycle.

## Mode serveur (service partagé de l'équipe)

MaranSoft Studio peut aussi tourner sur un serveur, pour toute l'équipe. Il faut Docker et Python 3.12 sur ce serveur,
et trois conteneurs démarrés par `deploy/docker-compose.yml` :

| Conteneur | Rôle | Adresse locale |
|-----------|------|----------------|
| `caddy` | point d'entrée unique (port 80) : Studio et applications | — |
| `studio` | MaranSoft Studio (`UNFABRIC_MODE=server`) : crée, construit et lance les applications | `http://studio.localhost/` |
| `forgejo` | dépôts Git et registre d'images de l'organisation `di` | `http://localhost:3000/` |

```
python deploy/unfabric.py up       # démarre tout (1re fois : compte unfabric-admin, jeton, construction)
python deploy/unfabric.py status   # état des conteneurs
python deploy/unfabric.py down     # arrête (données conservées dans les volumes Docker)
python deploy/unfabric.py user add marie.dupont --email marie.dupont@exemple.ch --name "Marie Dupont" [--admin]
```

**Créer une application** en mode serveur : scaffold, installation, contrôles qualité, puis
- option « Dépôt Git » : dépôt privé `di/<slug>` créé dans Forgejo, premier commit poussé sur `main` ;
- option « Déployer » : image `localhost:3000/di/<préfixe>-<slug>:<version>` (et `:latest`) construite et publiée dans
  le registre Forgejo, conteneur `<préfixe>-<slug>` lancé, puis tests de fumée **à travers Caddy**. L'application
  répond sur `http://<préfixe>-<slug>.localhost/`.

Les cartes « Mes applications » proposent « Ouvrir », « Arrêter / Lancer », « Dépôt ↗ » et « Copier git clone ».

**Connexion et droits** : on se connecte au Studio avec son compte Forgejo (OAuth2 avec PKCE). La première fois,
Forgejo demande d'autoriser l'application « MaranSoft Studio » ; le Studio ne garde que l'identité (nom, e-mail),
pas le jeton. Le rôle est recalculé à chaque connexion :

| Dans Forgejo (organisation `di`) | Dans le Studio |
|----------------------------------|----------------|
| équipe `studio` | **utilisateur** : crée des applications, pilote les siennes, voit et ouvre toutes les autres |
| équipe `Owners`, ou administrateur Forgejo | **administrateur** : pilote toutes les applications, écran « Administration » |
| aucune de ces équipes | accès refusé, avec un message qui indique l'équipe à demander |

- Ajouter une personne : `python deploy/unfabric.py user add <login> --email <adresse> --name "Prénom Nom"`
  (`--admin` pour l'équipe Owners). Le mot de passe provisoire affiché est à changer à la première connexion. Pour un
  compte existant, la commande ne fait que l'ajouter à l'équipe. On peut aussi gérer les équipes dans Forgejo
  (Organisation `di` > Équipes) ; retirer quelqu'un de l'équipe lui ferme le Studio à sa prochaine connexion.
- Chaque application garde son créateur (affiché sur la carte) ; son premier commit est signé de son nom et de son
  e-mail. L'équipe `studio` a accès en écriture à tous les dépôts de l'organisation.
- Sessions de 8 h, en mémoire : un redémarrage du Studio demande de se reconnecter. « Se déconnecter » ferme la
  session du Studio ; la session Forgejo reste ouverte (à fermer dans Forgejo sur un poste partagé).
- L'administration (Réglages, Comptes, Connexions) ne demande plus de mot de passe sur le serveur : elle est réservée
  au rôle administrateur, et n'apparaît pas dans la barre latérale des utilisateurs.

**Comptes** : page de la barre latérale (administrateurs, serveur) qui gère les comptes Forgejo locaux (identifiant et mot de
passe), sans passer par la ligne de commande :
- créer un compte (identifiant, nom, e-mail, rôle) : le mot de passe provisoire s'affiche **une seule fois**, à
  transmettre à la personne, qui le change à sa première connexion ;
- changer le rôle (Utilisateur, Administrateur, Aucun accès), donner un nouveau mot de passe provisoire, désactiver ou
  réactiver un compte (un compte désactivé ne peut plus se connecter, ni au Studio ni à Forgejo) ;
- chaque changement ferme les sessions ouvertes de la personne ; on ne peut pas modifier son propre compte.

Le jeton du Studio a pour cela le droit `write:admin` ; `unfabric.py up` renouvelle un ancien jeton qui ne l'a pas.

**Connexions (étape 3)** : section de l'écran « Administration », réservée aux administrateurs. Chaque outil
externe de votre organisation est facultatif et désactivé par défaut ; désactivé, le Studio fonctionne seul.

| Connexion | État | Effet une fois activée |
|-----------|------|------------------------|
| JFrog | disponible, **non branchée** | option « Publier l'image (JFrog) » à l'étape 3 : l'image déjà publiée dans Forgejo (ou construite pour l'occasion) est aussi poussée en `<registre>/<dépôt>/<préfixe>-<slug>:<version>` et `:latest` ; la carte de l'application l'indique |
| Azure DevOps | disponible, **non branchée** | option « Publier le code dans Azure DevOps » : dépôt `<slug>` créé dans le projet configuré, même commit que dans Forgejo (signé par son auteur) ; si « Créer le pipeline » est coché, `azure-pipelines.yml` (ruff, mypy, pytest puis image Docker) est ajouté à l'application et le pipeline est créé dans le dossier « MaranSoft Studio ». La carte propose « Azure DevOps ↗ » et « Pipeline ↗ » |
| Kubernetes | disponible, **non branchée** | option « Déployer dans Kubernetes » (exige l'option JFrog : le cluster télécharge l'image depuis JFrog) : Deployment, Service et Ingress `<préfixe>-<slug>` appliqués dans l'espace de noms, puis attente d'un pod prêt ; l'application répond sur `https://<nom>.<domaine>`. La carte propose « Kubernetes ↗ » |

Azure DevOps : adresse de l'organisation (`https://dev.azure.com/<organisation>`) ou de la collection d'un serveur
interne, projet, et jeton d'accès personnel (droits Code : lecture et écriture ; Build : lecture et exécution).
Le jeton est vérifié à l'enregistrement (lecture du projet), puis conservé à part dans le volume du Studio
(`/data/secrets/azure-devops-pat`, droits 600) : jamais dans les réglages, jamais renvoyé au navigateur, jamais sur
une ligne de commande (git le reçoit en en-tête HTTP). Le pipeline généré utilise les agents hébergés
(`vmImage: ubuntu-latest`) : à adapter au pool d'agents de votre organisation au moment du branchement.

Kubernetes : adresse de l'API du cluster, espace de noms, domaine des applications (DNS joker vers l'ingress), et
en option la classe d'ingress, le secret Kubernetes qui permet de télécharger les images JFrog, le secret TLS du
domaine et le certificat de l'autorité du cluster. Le jeton du compte de service (droits sur les Deployments,
Services et Ingresses de l'espace de noms) est vérifié à l'enregistrement puis conservé à part
(`/data/secrets/kube-token`, droits 600). Le Studio parle directement à l'API du cluster (server-side apply,
gestionnaire `unfabric_studio`) : pas de kubectl ; recréer une application met simplement ses objets à jour.

Le jeton JFrog sert à `docker login` (vérifié à l'enregistrement) ; la connexion est conservée dans le volume du
Studio (`/data/docker-config`) et survit aux redémarrages. Le parcours a été vérifié avec un registre local jetable
à la place de JFrog, un faux Azure DevOps (API REST et dépôts Git réels) et un faux cluster Kubernetes (API REST) ; les
branchements sur les vrais services de votre organisation restent à faire (adresses, projet, comptes techniques et jetons).

**Sécurité**
- Le jeton Forgejo du compte technique est généré par `unfabric.py` dans `deploy/secrets/` (ignoré par Git) et transmis
  au Studio comme secret Docker. Il n'apparaît jamais dans une ligne de commande : Git le reçoit par variables
  d'environnement, `docker login` par l'entrée standard. Le mot de passe de `unfabric-admin` est dans
  `deploy/secrets/forgejo-admin-password`.
- Les applications sont sur le réseau `unfabric-apps`, avec Caddy seulement : elles ne peuvent joindre ni le Studio
  ni Forgejo. Un nom d'hôte inconnu reçoit 404 ; une application arrêtée, 502.
- Le Studio monte `/var/run/docker.sock` : c'est l'équivalent de droits administrateur sur le serveur. Réservez ce
  serveur à MaranSoft Studio.
- Le Studio n'accepte que les noms d'hôte de `UNFABRIC_STUDIO_HOSTS`. Chaque appel exige le cookie de session
  (HttpOnly, SameSite=Lax, Secure en HTTPS) **et** le jeton anti-CSRF propre à cette session.
- L'application OAuth est créée par `unfabric.py` (identifiants dans `deploy/secrets/unfabric-oauth.json`, secret
  Docker `unfabric_oauth`) avec l'adresse de retour `http://studio.localhost/auth/callback`. Sur un serveur, lancer
  `unfabric.py` avec `UNFABRIC_STUDIO_URL=https://studio.exemple.ch/` et `UNFABRIC_FORGEJO_URL` pour la mettre à jour.
- Hors d'un réseau de confiance, passez d'abord en HTTPS : sinon les cookies et les mots de passe circulent en clair.

**Passer de la machine locale à un vrai serveur** : modifier les variables du service `studio` dans
`deploy/docker-compose.yml`.

| Variable | Par défaut | À régler |
|----------|------------|----------|
| `UNFABRIC_STUDIO_HOSTS` | `studio.localhost` | nom(s) DNS du Studio, séparés par des virgules |
| `UNFABRIC_APPS_DOMAIN` | `localhost` | domaine des applications (DNS joker `*.apps.exemple.ch`) |
| `UNFABRIC_PUBLIC_SCHEME` / `UNFABRIC_PUBLIC_PORT` | `http` / `80` | `https` / `443` derrière un certificat |
| `UNFABRIC_REGISTRY` | `localhost:3000` | nom du registre vu par le moteur Docker (HTTPS hors `localhost`) |
| `FORGEJO_PUBLIC_URL` | `http://localhost:3000` | adresse de Forgejo pour les utilisateurs |
| `UNFABRIC_PROXY_URL` | `http://caddy` | Caddy vu depuis le Studio (tests de fumée) |
| `UNFABRIC_TEAM`, `UNFABRIC_OAUTH_FILE` | `studio`, `/run/secrets/unfabric_oauth` | équipe Forgejo des utilisateurs ; identifiants OAuth |
| `FORGEJO_URL`, `FORGEJO_ORG`, `FORGEJO_USER` | `http://forgejo:3000`, `di`, `unfabric-admin` | rarement |

Côté Caddy, ses variables `UNFABRIC_STUDIO_HOST` et `UNFABRIC_APPS_DOMAIN` (même fichier) doivent suivre les mêmes noms ;
pour le HTTPS, retirer `auto_https off` et les préfixes `http://`. `unfabric.py up` redémarre Caddy pour relire ce fichier.

## Fonctionnement

Le dossier `.harness/` du projet contient :

```
.harness/
  config.json      # gates, stop_gate, secret_guard (versionné)
  state.json       # fonctionnalité et phase courantes + historique (versionné)
  specs/ plans/ reviews/   # un fichier <slug>.md par fonctionnalité (versionnés)
  last_gates.json  # dernier résultat des gates (ignoré par git)
```

**Quality gates** (`scripts/run_gates.py --level fast|standard|full`) :
- `fast` : lint et format ;
- `standard` : + types, tests, `docker compose config` ;
- `full` : + `docker build`.

Elles sont définies dans `config.json`, ou détectées automatiquement (Python/uv, Node, .NET, Go, Docker). Un outil absent ou un daemon Docker arrêté donne `SKIP`, pas un échec.

**Préfixe Docker** : le projet Compose, les conteneurs et l'image d'une application portent le nom
`<préfixe>-<slug>`, par exemple `app-suivi-rh` (conteneur `app-suivi-rh-api-1`, image `app-suivi-rh:dev`). Ce préfixe :

- vaut **`app`** par défaut pour les applications créées depuis le Studio. On peut le changer à l'étape 3
  (« Préfixe Docker ») ou via la variable d'environnement `APP_HARNESS_DOCKER_PREFIX` lue au démarrage du Studio ;
  une valeur vide supprime le préfixe ;
- vaut `--docker-prefix` pour `scaffold.py` / `/app-harness:new-app` (défaut : `APP_HARNESS_DOCKER_PREFIX`, sinon aucun) ;
- est enregistré dans `.harness/config.json` (clé `docker_prefix`) et écrit dans `docker-compose.yml` (`name:` et
  `image:`). Un `docker compose up` lancé à la main produit donc les mêmes noms que `deploy.py`.

Format : lettres minuscules, chiffres et tirets, 20 caractères au maximum. Le préfixe n'est jamais doublé. Pour une
application existante, ajoutez la clé dans `.harness/config.json` et mettez à jour `name:`/`image:` du compose, après
un `deploy.py --down` (sinon les anciens conteneurs, à l'ancien nom, restent démarrés).

**Hooks** (actifs uniquement dans un projet qui a un `.harness/`, sauf le garde-secrets qui s'applique partout) :

| Hook | Effet | Désactiver |
|------|-------|-----------|
| PreToolUse Write/Edit | bloque `.env*` (sauf `.example`/`.sample`/`.template`) et les clés, jetons ou mots de passe en dur | `"secret_guard": false` |
| PostToolUse Write/Edit | `ruff format` + `ruff check --fix` sur les `.py`, renvoie les erreurs restantes à Claude ; valide le JSON ; prettier si installé | — |
| Stop | relance les gates `stop_gate_level` si des fichiers ont changé, et bloque la fin du tour en cas d'échec (3 fois au plus) | `"stop_gate": false` |
| SessionStart | annonce le chemin des scripts, la phase et l'état des gates | — |

## Ajouter un template

Crée `templates/<nom>/`. Les fichiers peuvent utiliser `{{project_name}}`, `{{project_slug}}`, `{{package_name}}`, `{{year}}`, `{{description}}` et `{{accent}}` ; un segment de chemin `__package__` est renommé avec le nom du package. Ajoute un `.harness/config.json` avec les gates propres à la stack.

## Développer le plugin

```
uv run --with pytest pytest unfabric-studio/tests -q
claude plugin validate unfabric-studio
```
