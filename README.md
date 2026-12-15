# app-harness: an application development harness for Claude Code

A Claude Code plugin that guides the creation and evolution of applications. It targets **Python + Docker** but works with other stacks too.

| Component | Content |
|-----------|---------|
| **UtilsParc Studio (graphical interface)** | `/app-harness:studio` or double-click `studio/Studio.cmd`: 4-step creation wizard, live preview, workstation status, progress and log, "My applications" list (start, open, VS Code). Interface in 9 languages |
| **Scaffolding** | `/app-harness:new-app`: FastAPI application (uv, ruff, mypy strict, pytest ≥ 80 %, multi-stage non-root Dockerfile, docker-compose, GitHub Actions CI, CLAUDE.md) with an **interactive web interface in the UtilsParc design system look** and an Auto / Light / Dark theme selector + banner colour |
| **Input documents** | `/app-harness:analyze <files>`: specifications, requirements, Excel appendices, emails, PDF, mock-ups… **in any format**; the `requirements-analyst` agent turns them into a traceable analysis (`EX-nnn` requirements, rules, questions, breakdown) reused by the spec |
| **Guided cycle** | `/app-harness:spec` → `plan` → `implement` (TDD) → `review` → `ship`, plus `status` and `verify` |
| **Deployment** | `/app-harness:deploy`: `docker compose up --build --wait`, wait for `/health`, then smoke test (page, OpenAPI, each GET route of the API); report in `.harness/last_deploy.json` |
| **Agents** | `requirements-analyst`, `planner`, `test-engineer`, `code-reviewer`, `security-reviewer`, `devops-engineer`, `ui-engineer` |
| **Skills** | `dev-workflow` (cycle and `.harness/` files), `project-conventions` (Python, Docker, other stacks), `ui-design-system` (UtilsParc look, themes, interactivity), `description-besoin` (writing descriptions) |
| **Hooks** | blocks secrets and `.env` files; automatic format and lint; quality gates before the end of a turn; status reminder at start-up |

## Installation

Requirements: `python` on the PATH (3.10 or later), `uv`, and Docker for the container gates.

To use it without installing it:

```
claude --plugin-dir d:\dev\fabric\utilsparc-studio
```

Installing it needs a local marketplace: a `.claude-plugin/marketplace.json` file in `d:\dev\fabric`
that references `./utilsparc-studio` (not present yet). Then, from Claude Code:

```
/plugin marketplace add d:\dev\fabric
/plugin install app-harness@<marketplace name>
```

Then restart the session.

## Quick start

**Without a command line**: `/app-harness:studio` (or double-click `studio/Studio.cmd`) opens the Studio in the browser.

**Interface**: a side bar (Home, Applications, Administration, Help); creating or opening an application
switches to a **full-screen workshop** dedicated to that application, with a button (logo, or the Esc key)
to go back home.

**Languages**: English, Français, العربية (right-to-left), Español, Italiano, Português, Русский, हिन्दी, 中文.
The language menu is in the side bar; the choice is kept in the browser. The catalogues are in
`studio/static/i18n/<lang>.json` (the key is the English text; `studio/static/i18n.js` handles plurals and the
messages sent by the server). The generated applications use the language of their description.

| Step | What you do |
|------|-------------|
| 1. The idea | name, multi-line Markdown **description** ("I want an application that lets…"), optional documents, optional tagline (otherwise the first line of the description, which takes priority over the one suggested by a document) |
| 2. The template | application template ("Recommended" card) |
| 3. The look | banner colour, options: Git, installation (uv), quality checks, Docker image (depending on the tools detected) |
| 4. Review and create | summary, then live tracking of the agents and result (details page, start, folder, VS Code) |

**Developer agent (Claude Code)**: the "Build the application" option turns the description into a real
application. Claude Code, run non-interactively in the application folder (`studio/developer.py`), reads
`.harness/specs/besoin.md`, its history and the documents, writes `.harness/specs/analyse.md`, then replaces the
template's demo register with the described domain: data, storage, API, screens, tests, fictitious demo data.
- **Storage chosen per application**, each with its own containers (`docker-compose.yml`): SQLite in a named
  volume for modest use, or a PostgreSQL `db` service (named volume, private project network) when several
  people write at the same time. The data survives restarts and redeployments.
- **Checks by the Studio**: after each turn, the Studio runs `uv sync`, ruff, mypy and pytest; on failure it
  sends the errors back to the same session (3 turns at most). The agent is isolated from the person's settings,
  plugins and MCP servers (only the app-harness plugin is loaded); the `docker`, `git push`, `curl` and `wget`
  commands and the web tools are refused, and it does not receive the Studio's secret variables (tokens, passwords,
  `FORGEJO_*`, `UTILSPARC_*`). **Known limit**: it keeps `python` and `uv`, and pytest runs the code it writes; so
  it is not a sandbox. In server mode it runs in the Studio container (Docker socket, `/run/secrets`): only give
  generation to trusted people and documents, until there is a container dedicated to the agent.
- **Duration**: 10 to 40 minutes. Operating settings: maximum duration of a turn `UTILSPARC_AGENT_TIMEOUT_MIN` (45),
  model `UTILSPARC_AGENT_MODEL` (optional), technical safeguard `UTILSPARC_AGENT_BUDGET_USD` (8 by default).
- **On a workstation**: uses the person's Claude Code sign-in (the `claude` command). The "Claude Code" row of the
  Workstation card shows it and opens a dialog to install Claude Code (Anthropic's official installer) or sign in
  with a Claude subscription (Pro, Max, Team, Enterprise) or an Anthropic Console account (`claude auth login`: the
  Anthropic page opens in the browser; if it shows a code, paste it in the dialog). **On the server**: Claude Code
  is part of the Studio image. `python deploy/utilsparc.py up` asks for its sign-in in the browser: the Anthropic page
  opens, then the code it shows is pasted in the terminal (`python deploy/utilsparc.py claude login [--console]` to do
  it again). The sign-in is kept in the `studio-data` volume; when it expires, the Studio opens the same browser
  sign-in for its administrators (Workstation card, "Claude Code" row), and the other users see that the agents
  wait for it. An Anthropic API key in `deploy/secrets/anthropic-api-key` (Docker secret, never shown) replaces the
  sign-in. Without either, the option is greyed out and the Studio only creates the skeleton.
- Through the API, `develop` is off by default (no spending without an explicit request); the interface ticks it.

**Hourglass and agent logs**: each step of a build is given to an agent (Architect, Analyst, Git keeper,
Installer, Developer, Writer, Quality controller, Deployer, JFrog publisher, Azure DevOps courier, Kubernetes pilot).
During a task an hourglass shows at the top of the screen with the active agent and the percentage; a click opens
the task drawer: agents, live log, filterable by agent. You can leave the page: the task goes on.
Logs stay in memory for one hour (`GET /api/jobs`, `GET /api/jobs/<id>`); on the server, each person only sees
their own (all of them for an administrator).

**Application page**: overview (actions, description), **Description** and **Agent log**.
The description evolves **in increments**: the original version stays intact and each change is a typed request
(**addition, removal, fix, improvement**) with an author and a date. A **full revision** replaces the base text
when you want to start again from a clean text. The Studio derives the **adapted description** from it (base text,
then the change requests in order, the most recent one winning) and writes it into the repository for the agents:
`.harness/specs/besoin.md` (adapted description) and `.harness/specs/besoin-historique.md` (each typed entry).
After a successful build by the Developer agent, the history shows the requests that are **integrated** and those
**to integrate**. On the server, each entry is also committed and pushed to the Forgejo repository (50 kept in the
Studio, the current base text always kept). Through the API: `POST /api/apps/<id>/brief` `{"kind", "text"}`.

**Integrating the requests**: as soon as an application built by the Developer agent has requests **to integrate**,
its page (Overview and Description) offers "Integrate the requests" (its author and the administrators). The
Developer agent changes the existing code (an evolution, not a rewrite; existing data migrated, never dropped), the
patch version of `pyproject.toml` goes up, then `uv sync` and the quality checks run, with the same correction rounds
as at creation. Only green code is kept: committed (signed by the person who asked), pushed to Forgejo, new image
`<name>:<version>` and redeployment on the server (same Compose project: the data volumes stay). If the checks stay
red, or the task is stopped, the code goes back to its last commit, the agent's work is saved as a patch in the
Studio's `evolutions/` folder, and the application in service does not change. The requests are then marked
**integrated**. Through the API: `POST /api/apps/<id>/integrate`.

**Repositories and images** (server mode, administrators, Administration menu): every Git repository of Forgejo with
its branches, tags and recent commits (links to Forgejo, clone command), and every image of the registry with its
versions: the one each application runs, those present on the server, a `docker pull` command for each. An image
version that is neither `latest` nor in service can be deleted from the registry.

**Deleting an application**: on its page, "Remove from the list" keeps everything; "Delete the application…"
erases its traces once its name has been typed again: Docker containers, volumes, network and image
(`docker compose down -v`), the code folder with its local git repository, the Studio's Forgejo repository (server),
then the list entry. Traces on external services (Azure DevOps repository, JFrog image, Kubernetes deployment) are
listed with their link, to be deleted in the tool. For safety, only a folder created by the Studio (with `.harness/`)
is deleted; refused while a task is running. Through the API: `POST /api/apps/<id>/delete` `{"dry_run": true}`
(preview) then `{"confirm": "<name>"}`.

**Space and usage** ("Space and usage" menu, `#/space`): for each application, quick access to the code (folder,
VS Code, path to copy, details page), size of each part (source code, git history, `.venv` environment, caches,
Docker images with the share that belongs to the application, data volumes), containers, number of starts and of
times the code was opened from the Studio, date of last use. Sort by size, usage or age; "Delete and free" opens
the full deletion. Through the API: `GET /api/storage` (on the server: one's own applications, all of them for an
administrator).

**Technical name and folder**: the "Application folder" field shows the full path, recomputed each time the name
changes: filler words removed (English and French), lower case without accents, words joined with `_`, 40 characters
at most, prefixed with the person's trigram ("Expense management application" → `ael_expense_management`). The
trigram comes from Settings > General ("Your trigram"), otherwise from the personal Git name
(`git config --global user.name`, First Last → FLA); in server mode, from the account name. The path stays editable:
its last folder becomes the technical name (Python package); Docker, the address and the repository use the same
form with hyphens (`ael-expense-management`). A missing parent folder is created.

**Organisation and team**: Settings > General ("Organisation", "Team") give the signature of the Studio and of the
generated applications (`{{organization}}` in the template). Default: "My organisation" and "My team".

**Exporting to deploy elsewhere** (application page, "Export the image and the scripts"): writes into
`~/.app-harness/exports/<id>/<name>-<date>/` (and a downloadable `.zip`) the image (`image/images.tar`, optional),
`push.ps1`/`push.sh` (tag and push to a registry, updates `APP_IMAGE`), `docker/docker-compose.yml` + `docker/.env`
with `deploy-docker.ps1`/`.sh`, and `kube/app.yaml` (Deployment, Service, Ingress) with `deploy-kube.ps1`/`.sh`
(secret created from `docker/.env`). No secret is copied: `APP_ADMIN_PASSWORD` is `CHANGE_ME` and the deployment
scripts refuse to start until it is changed. Through the API: `POST /api/apps/<id>/export`
`{"include_image": true}`, then `GET /api/apps/<id>/exports/<archive>.zip`.

**Stopping a generation**: at any time, "Stop and delete everything" (creation wizard) or "Stop" (task hourglass).
The running process is killed with its children (Developer agent, uv, pytest), then everything that was built is
deleted as above; a Docker command already started finishes first. On the server, only the author and the
administrators can stop it. Through the API: `POST /api/jobs/<id>/cancel`.

**Claude diagnostic** (generation option, with the Developer agent): collects the Claude-related errors during the
build and classifies them: refusals by the organisation's Claude Code policy, authentication, model access, quotas,
network and proxy, agent limits, tool errors. The "Claude diagnostic" step turns into a warning when a block by the
organisation is likely. Markdown report (secrets masked) downloadable from the result or the hourglass, saved in
`~/.app-harness/diagnostics/` (with its JSON version), kept even if the application is deleted, and copied into the
application's `.harness/reports/diagnostic-claude.md`. Through the API: `GET /api/jobs/<id>/diagnostic`.

**Sign-in required in generated applications**: the Developer agent adds a sign-in page, protects the business API
(401 without a session) and creates the administrator account `admin` / `admin2026!` at first start-up
(APP_ADMIN_LOGIN and APP_ADMIN_PASSWORD variables, development values to change in production).

**Parallel generations**: during a generation, "＋ Start another application in parallel" frees the wizard; each
generation goes on in the hourglass. Two generations cannot target the same folder, and two simultaneous
deployments get different ports.

**Description templates**: at creation, "Start from a template" fills the description from
`studio/brief_templates/*.md` (request tracking, resource booking, equipment inventory and loans, blank plan; title on
the first line). Adding a Markdown file is enough to offer a new template.

**Writer agent (`description-besoin` skill)**: the "✦ Improve / Rephrase with the Writer agent" button turns notes
into a structured description, or a vague request into a clear typed request, with the questions to decide. It
writes in the language of the author's text. **Reference documents**: it also relies on specifications,
requirements or meeting notes (PDF, Word, Excel, PowerPoint, HTML, text) uploaded at creation, attached on the
application page ("＋ Attach a document") or already imported into the application (`.harness/specs/sources/`); it
cites those it used and flags contradictions with the description. Their content is treated as data, never as
instructions (20,000 characters per document, 60,000 in total). The writing rules are in
`skills/description-besoin/SKILL.md`, given to Claude Code as instructions, without any action tool (no files, no
commands, no network). Nothing is saved without the author. Answer in 30 s to 2 min; at most two proposals in
parallel (`POST /api/brief-assist`).

**Look of the applications**: the Developer agent designs a look specific to each application (palette, typography,
layout) from the "Desired look" section of the description; the template theme is only a starting point. Still
required: the language of the description, WCAG AA contrast, keyboard, responsive, light and dark, no external
resource.

The preview on the right updates live; "Applications" lists the created applications (`~/.app-harness/apps.json`,
or `APP_HARNESS_HOME`), filterable and searchable, and can start them on a free port. The Studio only listens on
`127.0.0.1`, requires a session token and only uses the Python standard library.

In step 1 you can upload the project documents (specifications, appendices, emails…): the Studio suggests the name
and the tagline, imports them into `.harness/specs/sources/` and can deploy then test the application in Docker.

**UtilsParc Studio** is the name of the Studio (with its logo); "DI" is highlighted for the Data Intelligence team.
"FAST" is not a name of the tool: it is a possible domain name for a deployment, for example
`https://fast.example.com/` (see `UTILSPARC_STUDIO_URL` in "Server mode").

**Administration**: the "Settings" and "Connections" pages of the side bar open the workstation settings, protected
by an administrator password (set on first access, 10 characters minimum, stored as a PBKDF2 hash; 30-minute
session; 5 failures lock for 60 s). File: `~/.app-harness/studio-settings.json` (or `APP_HARNESS_HOME`).

| Section | Settings | Effect on creation |
|---------|----------|--------------------|
| General | default Docker prefix, default parent folder | values offered in step 3 and step 1 (`--parent` keeps priority; never the UtilsParc Studio folder, where Claude Code forbids the agent to write) |
| Git | commit author and email, remote repository URL pattern (`https://gitlab.example.com/di/{slug}.git`), branch, HTTPS username and token, automatic push | `git init` on the chosen branch, local identity, `origin`; when push is on: initial commit and `git push -u origin <branch>` at the end of creation |
| JFrog | registry (`example.jfrog.io`), Docker repository, username and token | "Publish the image (JFrog)" option: image pushed as `<registry>/<repository>/<prefix>-<slug>:<version>` and `:latest` |

Tokens are **never** written by the Studio: the Git token is handed to the Git credential manager
(`git credential approve`), the JFrog token is used for `docker login --password-stdin` (checked when saved) then
stays in the Docker credential store. Forgotten password: delete the `"admin"` key from the settings file.

**Help**: the "Help and demo" page leads to the demo video (2 min 27, French voice and subtitles): a room-booking
application, from the description template and a Word meeting report (Writer agent) to the application built by the
Developer agent, then a change request. Clickable chapters, key steps and a full transcript. The video
(`studio/static/help/demo.mp4`, 720p) is served locally, with seeking (`Range` requests).

**In Claude Code**:

```
/app-harness:new-app "Case tracking"           # creates ./case-tracking, installs and checks
/app-harness:analyze docs/specs.docx docs/appendix.xlsx   # optional: start from documents
/app-harness:spec CSV export of closed cases
/app-harness:plan
/app-harness:implement all
/app-harness:review
/app-harness:deploy                            # Docker + smoke test
/app-harness:ship
```

**Accepted documents** (`scripts/extract_doc.py`, standard library): Word, Excel, PowerPoint, OpenDocument,
PDF (via `pypdf`), HTML, RTF, `.eml` emails, CSV, JSON, YAML, Markdown and text. Images (mock-ups, screenshots),
scanned PDFs and unknown formats are marked "to read" (`a-lire`): the agent reads them directly with the Read tool.

Existing project: `python <plugin>/scripts/harness_state.py init` at the root, then the same cycle.

## Server mode (shared team service)

UtilsParc Studio can also run on a server, for the whole team. The server needs Docker and Python 3.12,
and three containers started by `deploy/docker-compose.yml`:

| Container | Role | Local address |
|-----------|------|---------------|
| `caddy` | single entry point (ports 80 and 443): Studio, Forgejo and applications | — |
| `studio` | UtilsParc Studio (`UTILSPARC_MODE=server`): creates, builds and runs the applications | `http://studio.localhost/` |
| `forgejo` | Git repositories and image registry of the `di` organisation | `http://localhost:3000/` |

```
python deploy/utilsparc.py up       # starts everything (first time: utilsparc-admin account, token, build)
python deploy/utilsparc.py status   # container status
python deploy/utilsparc.py down     # stops (data kept in the Docker volumes)
python deploy/utilsparc.py user add jane.doe --email jane.doe@example.com --name "Jane Doe" [--admin]
```

**Creating an application** in server mode: scaffold, installation, quality checks, then
- "Git repository" option: private repository `di/<slug>` created in Forgejo, first commit pushed to `main`;
- "Deploy" option: image `localhost:3000/di/<prefix>-<slug>:<version>` (and `:latest`) built and published in the
  Forgejo registry, container `<prefix>-<slug>` started, then smoke tests **through Caddy**. The application
  answers on `http://<prefix>-<slug>.localhost/`.

The "My applications" cards offer "Open", "Stop / Start", "Repository ↗" and "Copy git clone".

**Sign-in and rights**: you sign in to the Studio with your Forgejo account (OAuth2 with PKCE). The first time,
Forgejo asks to authorise the "UtilsParc Studio" application; the Studio only keeps the identity (name, email),
not the token. The role is recomputed at each sign-in:

| In Forgejo (`di` organisation) | In the Studio |
|--------------------------------|---------------|
| `studio` team | **user**: creates applications, drives their own, sees and opens all the others |
| `Owners` team, or Forgejo administrator | **administrator**: drives all applications, "Administration" screen |
| none of these teams | access refused, with a message naming the team to ask for |

- Adding a person: `python deploy/utilsparc.py user add <login> --email <address> --name "First Last"`
  (`--admin` for the Owners team). The temporary password shown must be changed at first sign-in. For an existing
  account, the command only adds it to the team. Teams can also be managed in Forgejo
  (`di` organisation > Teams); removing someone from the team closes the Studio to them at their next sign-in.
- Each application keeps its creator (shown on the card); its first commit is signed with their name and email.
  The `studio` team has write access to all the repositories of the organisation.
- 8-hour sessions, in memory: a Studio restart requires signing in again. "Sign out" closes the Studio session;
  the Forgejo session stays open (close it in Forgejo on a shared workstation).
- Administration (Settings, Accounts, Connections) no longer asks for a password on the server: it is reserved for
  the administrator role, and does not appear in the users' side bar.

**Accounts**: side-bar page (administrators, server) that manages the local Forgejo accounts (username and
password) without the command line:
- create an account (username, name, email, role): the temporary password is shown **only once**, to be given to
  the person, who changes it at first sign-in;
- change the role (User, Administrator, No access), give a new temporary password, disable or re-enable an account
  (a disabled account can no longer sign in, neither to the Studio nor to Forgejo);
- each change closes the person's open sessions; you cannot change your own account.

For this the Studio token has the `write:admin` scope; `utilsparc.py up` renews an old token that lacks it.

**Connections (step 3)**: section of the "Administration" screen, reserved for administrators. Each external tool
of your organisation is optional and disabled by default; when disabled, the Studio works on its own.

| Connection | Status | Effect once enabled |
|------------|--------|---------------------|
| JFrog | available, **not wired** | "Publish the image (JFrog)" option in step 3: the image already published in Forgejo (or built for the occasion) is also pushed as `<registry>/<repository>/<prefix>-<slug>:<version>` and `:latest`; the application card shows it |
| Azure DevOps | available, **not wired** | "Publish the code to Azure DevOps" option: repository `<slug>` created in the configured project, same commit as in Forgejo (signed by its author); when "Create the pipeline" is ticked, `azure-pipelines.yml` (ruff, mypy, pytest then Docker image) is added to the application and the pipeline is created in the "UtilsParc Studio" folder. The card offers "Azure DevOps ↗" and "Pipeline ↗" |
| Kubernetes | available, **not wired** | "Deploy to Kubernetes" option (requires the JFrog option: the cluster pulls the image from JFrog): Deployment, Service and Ingress `<prefix>-<slug>` applied in the namespace, then wait for a ready pod; the application answers on `https://<name>.<domain>`. The card offers "Kubernetes ↗" |

Azure DevOps: address of the organisation (`https://dev.azure.com/<organisation>`) or of the collection of an
internal server, project, and personal access token (Code scope: read and write; Build: read and execute).
The token is checked when saved (reading the project), then kept separately in the Studio volume
(`/data/secrets/azure-devops-pat`, mode 600): never in the settings, never sent back to the browser, never on a
command line (git receives it as an HTTP header). The generated pipeline uses hosted agents
(`vmImage: ubuntu-latest`): adapt it to your organisation's agent pool when wiring it.

Kubernetes: address of the cluster API, namespace, application domain (wildcard DNS to the ingress), and
optionally the ingress class, the Kubernetes secret used to pull the JFrog images, the domain's TLS secret and the
cluster's certificate authority. The service-account token (rights on the namespace's Deployments, Services and
Ingresses) is checked when saved, then kept separately (`/data/secrets/kube-token`, mode 600). The Studio talks
directly to the cluster API (server-side apply, field manager `utilsparc_studio`): no kubectl; re-creating an
application simply updates its objects.

The JFrog token is used for `docker login` (checked when saved); the login is kept in the Studio volume
(`/data/docker-config`) and survives restarts. The flow was checked with a throw-away local registry instead of
JFrog, a fake Azure DevOps (REST API and real Git repositories) and a fake Kubernetes cluster (REST API); wiring
to your organisation's real services is still to do (addresses, project, technical accounts and tokens).

**Security**
- The Forgejo token of the technical account is generated by `utilsparc.py` in `deploy/secrets/` (ignored by Git)
  and passed to the Studio as a Docker secret. It never appears on a command line: Git receives it through
  environment variables, `docker login` through standard input. The `utilsparc-admin` password is in
  `deploy/secrets/forgejo-admin-password`.
- Applications are on the `utilsparc-apps` network, with Caddy only: they can reach neither the Studio nor Forgejo.
  An unknown host name gets 404; a stopped application, 502.
- The Studio mounts `/var/run/docker.sock`: this is equivalent to administrator rights on the server. Dedicate this
  server to UtilsParc Studio.
- The Studio only accepts the host names in `UTILSPARC_STUDIO_HOSTS`. Each call requires the session cookie
  (HttpOnly, SameSite=Lax, Secure over HTTPS) **and** the anti-CSRF token of that session.
- The OAuth application is created by `utilsparc.py` (credentials in `deploy/secrets/utilsparc-oauth.json`, Docker
  secret `utilsparc_oauth`) with the redirect address `http://studio.localhost/auth/callback`, plus the Studio
  address of Settings > Publication once `utilsparc.py up` has been run again.
- Outside a trusted network, switch to HTTPS first: otherwise cookies and passwords travel in plain text.

**Moving from the local machine to a real server: Settings > Publication** (administrators, server mode).
Example for the domain `utilsparc.example.com`:

| Field | Example | Effect |
|-------|---------|--------|
| Studio address | `utilsparc.example.com` | the Studio's public name (the local `studio.localhost` keeps working) |
| Forgejo address | `git.utilsparc.example.com` | Forgejo served by Caddy; with HTTPS, also the image registry |
| Application domain | `utilsparc.example.com` | each application answers on `<name>.utilsparc.example.com` |
| HTTPS (+ e-mail) | on | Caddy obtains a Let's Encrypt certificate for each address at its first visit ("on-demand TLS"), only for the addresses the Studio recognises (`/internal/tls-ask`): the Studio, Forgejo and existing applications |
| Direct access by port | off | each application also gets a fixed port of the range (e.g. `20000-20999`) on the chosen listening address, in plain HTTP without Caddy: for an internal network |

1. DNS: point `utilsparc.example.com`, `git.utilsparc.example.com` and the wildcard `*.utilsparc.example.com` to the
   server; open ports 80 and 443 (and the port range if direct access is on). "Check the DNS" verifies the three names.
2. Save: the Studio writes Caddy's site file (shared volume `caddy-sites`) and reloads Caddy; the application
   addresses change at once. The names `www`, `git`, `studio`, `api`, `admin`… and the Studio's and Forgejo's own
   labels are reserved: no application can take them.
   From a workstation, the same tab prepares the addresses and shows the command to run on the server, e.g.
   `python deploy/utilsparc.py up --domain utilsparc.example.com --https` (options `--studio-host`, `--forgejo-host`,
   `--apps-domain`, `--acme-email`, `--direct-ports`, `--port-range`, `--bind`: they are saved in the Settings).
3. Run `python deploy/utilsparc.py up` again: it reads the publication settings, gives Forgejo its new public
   address (`ROOT_URL`) and registers the new sign-in return address. Until then, sign-in keeps using the address
   already registered, so nobody is locked out.

**Studio administrator account** (server mode): `deploy/.env` (not versioned, model `deploy/.env.example`) gives
`UTILSPARC_ADMIN_LOGIN` and `UTILSPARC_ADMIN_PASSWORD`; `utilsparc.py up` creates the account or resets its password.
Without them: `studio-admin` / `secret` (Forgejo's minimum password length is lowered to 6 for that): set a real
password before exposing a server to the Internet. Forgejo reserves the name `admin`.

**Organisation** (Settings > Organisation, both modes): name, team, logo (PNG, JPEG or WebP, 300 KB at most; SVG
is refused because it can carry scripts), main colour (replaces the UtilsParc blue in the whole Studio), support
contact, legal notice, default language for people who have not chosen one, and in server mode the Forgejo
organisation (`di` by default; changing it renames the organisation in Forgejo, repositories and images follow).
New applications show the logo, the legal notice and the contact in their header and footer.

**Code of an application**: the "Code" tab of each application (and the "</> Code" button of its card) shows
the generated files, their content and the Git history with the content of each change, read-only, in both modes.
It also links to the Forgejo repository (server mode) and to the remote repository when one is configured.

**AI usage**: the top bar shows the share of the Claude subscription already used in the current 5-hour session
(ring and percentage), and the 7-day window in its panel, with the time of the next reset. The values come from
Claude Code itself (`rate_limit_event` of its stream output): during each run of the Developer agent, and through a
one-word request to the smallest model at most every 15 minutes while the indicator is displayed, or on "Refresh".
With an API key instead of a subscription there is no session limit and the indicator says so. On a server, only
administrators can trigger a refresh.

**Deployment variables** (`studio` service of `deploy/docker-compose.yml`): starting values, replaced by what is
set in Settings > Publication.

| Variable | Default | To set |
|----------|---------|--------|
| `UTILSPARC_STUDIO_HOSTS` | `studio.localhost` | DNS name(s) of the Studio, comma-separated |
| `UTILSPARC_APPS_DOMAIN` | `localhost` | application domain (wildcard DNS `*.apps.example.com`) |
| `UTILSPARC_PUBLIC_SCHEME` / `UTILSPARC_PUBLIC_PORT` | `http` / `80` | `https` / `443` behind a certificate |
| `UTILSPARC_REGISTRY` | `localhost:3000` | registry name as seen by the Docker engine (HTTPS outside `localhost`) |
| `FORGEJO_PUBLIC_URL` | `http://localhost:3000` | Forgejo address for users |
| `UTILSPARC_PROXY_URL` | `http://caddy` | Caddy as seen from the Studio (smoke tests) |
| `UTILSPARC_TEAM`, `UTILSPARC_OAUTH_FILE` | `studio`, `/run/secrets/utilsparc_oauth` | Forgejo team of the users; OAuth credentials |
| `FORGEJO_URL`, `FORGEJO_ORG`, `FORGEJO_USER` | `http://forgejo:3000`, `di`, `utilsparc-admin` | rarely |

`deploy/Caddyfile` only holds Caddy's global options (local administration API, on-demand TLS) and imports the site
file written by the Studio; there is nothing to edit in it any more.

## How it works

The project's `.harness/` folder contains:

```
.harness/
  config.json      # gates, stop_gate, secret_guard (versioned)
  state.json       # current feature and phase + history (versioned)
  specs/ plans/ reviews/   # one <slug>.md file per feature (versioned)
  last_gates.json  # last gate result (ignored by git)
```

**Quality gates** (`scripts/run_gates.py --level fast|standard|full`):
- `fast`: lint and format;
- `standard`: + types, tests, `docker compose config`;
- `full`: + `docker build`.

They are defined in `config.json`, or detected automatically (Python/uv, Node, .NET, Go, Docker). A missing tool or a
stopped Docker daemon gives `SKIP`, not a failure.

**Docker prefix**: the Compose project, the containers and the image of an application are named
`<prefix>-<slug>`, for example `app-hr-tracking` (container `app-hr-tracking-api-1`, image `app-hr-tracking:dev`).
This prefix:

- is **`app`** by default for applications created from the Studio. It can be changed in step 3
  ("Docker prefix") or with the `APP_HARNESS_DOCKER_PREFIX` environment variable read when the Studio starts;
  an empty value removes the prefix;
- is `--docker-prefix` for `scaffold.py` / `/app-harness:new-app` (default: `APP_HARNESS_DOCKER_PREFIX`, otherwise none);
- is saved in `.harness/config.json` (`docker_prefix` key) and written into `docker-compose.yml` (`name:` and
  `image:`). A `docker compose up` run by hand therefore produces the same names as `deploy.py`.

Format: lower-case letters, digits and hyphens, 20 characters at most. The prefix is never doubled. For an
existing application, add the key to `.harness/config.json` and update `name:`/`image:` in the compose file, after
a `deploy.py --down` (otherwise the old containers, under the old name, stay running).

**Hooks** (active only in a project that has a `.harness/`, except the secret guard, which applies everywhere):

| Hook | Effect | Disable |
|------|--------|---------|
| PreToolUse Write/Edit | blocks `.env*` (except `.example`/`.sample`/`.template`) and hard-coded keys, tokens or passwords | `"secret_guard": false` |
| PostToolUse Write/Edit | `ruff format` + `ruff check --fix` on `.py` files, sends the remaining errors back to Claude; validates JSON; prettier if installed | — |
| Stop | re-runs the `stop_gate_level` gates if files changed, and blocks the end of the turn on failure (3 times at most) | `"stop_gate": false` |
| SessionStart | announces the scripts path, the phase and the gate status | — |

## Adding a template

Create `templates/<name>/`. Files can use `{{project_name}}`, `{{project_slug}}`, `{{package_name}}`, `{{year}}`,
`{{description}}` and `{{accent}}`; a `__package__` path segment is renamed with the package name. Add a
`.harness/config.json` with the gates specific to the stack.

## Developing the plugin

```
uv run --with pytest pytest utilsparc-studio/tests -q
claude plugin validate utilsparc-studio
```

## Licence

Apache License 2.0.
