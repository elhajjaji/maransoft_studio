# Changelog

## Unreleased

### "Update" and "Versions" tabs (replace "Description")
- **Update**: the draft of the next version. The current description (read-only), the new request (addition, removal,
  correction, improvement, or a full rewrite), documents attached to this update, "Rephrase with the Writer agent",
  an optional tag on the version in service, then "Validate and generate the new version": the request is recorded and
  integrated at once (agent, checks, data copy, new image, redeployment). `POST /api/apps/<id>/change`
  (`documents`, `tag`). The documents are imported into `.harness/specs/sources/` and named to the agent.
- **Versions**: one list, read from the Git history (no second numbering): version, request(s), commit, image, date,
  tag. `GET /api/apps/<id>/versions`.
  - Tag a version (a Git tag, published to Forgejo on the server): `POST /api/apps/<id>/tag-version`. A tagged
    version is not purged unless confirmed twice.
  - Go back (server): the version's code returns as a new commit (history never rewritten), its image is redeployed,
    the later requests are marked undone, and the data the version had can be put back. `POST /api/apps/<id>/rollback`.
  - Data copies: before each update the application is stopped for a moment and its volumes copied
    (`backups/<app>/<version>/` in the Studio's data).
  - Purge: one version, or all but the last N, loses its image and its data copy; its line stays in the history but it
    can no longer be put back. The version in service is never purged. `POST /api/apps/<id>/purge-versions`.

### Default administrator of generated applications
- `admin` / `admin2026!` (was `admin` / `secret`), in the build prompt, the live check and the README. Applications
  already built keep their account until their password is changed.

### Developer agent: self-correction on the running application
- After ruff, mypy and pytest, the Studio starts the application for real (uvicorn, temporary data, `scripts/livecheck.py`)
  and checks it: start-up, smoke test of every GET route, 20 sign-ins each followed at once by the identity route
  (session race), then, if Playwright is installed, the home page and the sign-in form in a browser (JavaScript errors,
  HTTP 5xx) and the server log (no traceback). The errors go back to the agent like the quality errors.
- The loop stops when a round brings the same errors again (no more budget spent going round in circles); a round that
  ends on a technical error is retried instead of stopping the loop. Default rounds: 4 (`UTILSPARC_AGENT_ROUNDS`).
- Build prompt: the SQLite path is read from `APP_DB_PATH`, so the check can use a temporary database.

### Change requests integrated into existing applications
- "Integrate the requests" on the application page (Overview and Description), for its author and the
  administrators: the Developer agent integrates the requests still "to integrate" into the existing code, the checks
  run, then the new version is committed, pushed to Forgejo and redeployed (patch version + 1, data volumes kept).
  Until now the requests were only saved: nothing applied them.
- Only green code is kept: if the checks stay red or the task is stopped, the code goes back to its last commit
  (agent's work saved as a patch in the Studio's `evolutions/` folder) and the application in service does not change.
  Stopping an integration never deletes the application.
- `POST /api/apps/<id>/integrate`; `brief_pending` in `GET /api/apps`.
- `deploy/docker-compose.yml`: `UTILSPARC_FORGEJO_BIND` (e.g. `127.0.0.1`) keeps Forgejo's port 3000 off the Internet.

### Each application gets a logo of its own
- The Developer agent now designs an SVG mark for the application (`img/app-logo.svg`, evoking its business, in its
  palette), shown with its name in the banner and on the sign-in page and used as the favicon. Until now every
  application showed the same generic placeholder; `img/logo.svg` stays the organisation's logo.

### A full revision no longer silently drops change requests
- Saving a full revision when requests were made since the base text now asks for confirmation, listing them and
  those not integrated yet (they would never be built). The server refuses such a revision without `"confirm": true`
  (409). "Start again from this text" warns that the text does not contain the later requests.
  Before, restoring the original text 73 seconds after a request cancelled that request without any warning.

### Repositories and images (server mode, administrators)
- New page "Repositories and images" (Administration menu): every Git repository of Forgejo (private ones included)
  with its branches, tags and recent commits, clone command and links to Forgejo; every image of the registry with its
  tags (newest first), the version each application runs, the versions present on the server and the containers
  using them, a `docker pull` command per version.
- Deleting an image version from the registry: refused for `latest` and for a version in service.
- `GET /api/admin/forge`, `POST /api/admin/forge/delete-image`.

## 1.1.0 (2026-12-12): publication, organisation, friendlier interface, AI usage

### Publication (server mode, Settings > Publication)
- Public addresses set in the Studio: Studio, Forgejo and application domain (e.g. `<name>.utilsparc.example.com`).
  The Studio writes Caddy's sites and reloads it; `deploy/Caddyfile` now only holds the global options.
- HTTPS with one Let's Encrypt certificate per address at its first visit, only for addresses the Studio knows.
- Optional direct access by port: a fixed port per application, in a chosen range and on a chosen address.
- "Check the DNS" button; names reserved for the platform (`git`, `www`, `studio`…) refused for applications.
- `deploy/utilsparc.py up` applies the new Forgejo address and registers the new sign-in address; until then,
  sign-in keeps the registered one.

- The "Domain and publication" tab is also visible on a workstation, read-only, with an explanation: the
  addresses apply to the shared server.

### New application
- Optional "Technical name" field (folder, Python package, Docker container, address `<technical-name>.domain`):
  empty, it is computed from the name; for a name without Latin letters (Arabic, Chinese…) the Studio asks for one
  instead of using an anonymous identifier. Works in both modes.

### Organisation (Settings > Organisation)
- Logo, main colour, support contact, legal notice, default language, and the Forgejo organisation (server mode;
  renamed in Forgejo). Shown in the Studio and in new applications (header and footer).

### Interface
- Settings in tabs (Organisation, General, Publication, Export, Git, Security) with a save bar always visible;
  the workstation administrator session is kept for the browser tab instead of asking at each visit.
- Application cards: Start, Open and Stop straight from the card, direct-access address when enabled.
- Home page: placeholders while the list loads instead of "0 application"; the list loads several times faster
  (addresses probed in parallel).
- Top bar: "Appearance" panel (theme and named colours) instead of the row of swatches; organisation card in the
  sidebar with its logo, contact and legal notice; default names translated.
- New AI usage indicator: share of the Claude subscription used in the current 5-hour session, and over 7 days.
- New "Code" tab on each application (and "</> Code" on the cards): the generated files, their content and the Git
  history with each change, read-only, without Git or Forgejo at hand. Links to the Forgejo repository (server
  mode) and to the remote repository when one is set (credentials never shown).

### Deployment and fixes
- `utilsparc.py up --domain …` (and `--https`, `--direct-ports`…): public addresses given on the command line;
  Settings > Domain and publication is editable from a workstation (it prepares the server's addresses, checks the DNS).
- Administrator account from `deploy/.env` (`studio-admin` / `secret` by default), recreated at each `up`.
- Optional technical name when creating an application; warning when it cannot be derived from the name.
- Fix: the Studio image now contains the whole Claude Code plugin (skills, agents, commands, hooks): the Writer agent
  failed on a server with "No such file … SKILL.md".
- Generated applications: default administrator `admin` / `secret`; the session is committed before the sign-in
  response (a sign-in could be followed by "Session expired").

## 1.0.2 (2026-12-12): the code is named UtilsParc Studio too

- Every remaining "UnFabric" name is now "UtilsParc": `deploy/utilsparc.py` (was `deploy/unfabric.py`), the
  `UTILSPARC_*` environment variables (were `UNFABRIC_*`), the Compose project, volumes, network, OAuth secret,
  application label and technical account (`utilsparc-admin`), the session cookies and the design-system name.
- Upgrading a server: `python deploy/utilsparc.py up` stops the old project, copies its volumes and OAuth secret,
  reconnects the deployed applications and creates the new technical account and token. The old volumes stay
  until you delete them. Set any `UNFABRIC_*` variable you had customised under its `UTILSPARC_*` name.
- People signed in to a server Studio sign in again once (renamed session cookie).

## 1.0.1 (2026-12-12): new demo video, user guide in nine languages

### Help
- New demo video (2 min 37): the goal of the Studio, three use cases built by the agents and their results
  (contractor hours, quick notes, homework help), then the architecture. One video, nine voices and nine
  subtitle tracks; eight chapters, transcript translated.
- The user guide and its architecture diagram are translated into the nine interface languages and follow the
  interface language; code in the guide reads left to right in Arabic.

### Fixes
- The running-tasks drawer no longer shows the text "null" next to each Stop button.
- Agents' UI guidance: `replaceChildren()` and `append()` must only receive nodes and strings.

## 1.0.0 (2026-12-12): first stable version

UtilsParc Studio: describe an application in your own words; agents write it, build it and test it, and the
Studio deploys it.

### Studio
- Modern interface with a collapsible menu, UtilsParc Studio branding and a redesigned home page.
- Interface in nine languages: English, French, Arabic (right to left), Spanish, Italian, Portuguese, Russian,
  Hindi and Chinese. Code base and documentation in English (Apache 2.0 licence).
- Application names in any script (Arabic, Cyrillic, Devanagari, Chinese…): stable technical name.
- Docker deployment picks a free port even when another container publishes the default one.
- Description editor shapes every script correctly (Arabic letters joined).

### Help
- New demo video, filmed in the nine interface languages, with a male voice and subtitles in each language
  (fully vowelled Arabic). Voice and subtitles follow the interface language and can be changed under the video;
  chapters and full transcript are translated.

### Claude Code (Writer and Developer agents)
- Workstation: the "Claude Code" row of the Workstation card shows the real sign-in state and opens a dialog to
  install Claude Code or sign in (Claude subscription or Anthropic Console), in the browser.
- Server: `python deploy/unfabric.py up` signs the Studio container's Claude Code in, in the browser
  (`unfabric.py claude login` to do it again). When the sign-in expires, the Studio asks its administrators to sign
  in again, in the browser. An Anthropic API key in `deploy/secrets/anthropic-api-key` still replaces the sign-in.
