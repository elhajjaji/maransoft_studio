# UtilsParc Studio user guide

UtilsParc Studio creates web applications from a written description. You describe the need; agents write, build and test the application; then the Studio deploys it. You then evolve it through successive requests, and you can export it to deploy it elsewhere. The description can be written in any language: the generated application uses the language of the description.

This guide follows the order of use: open the Studio, create an application, follow its build, use it, evolve it, export it, delete it. The last part is for administrators.

## Architecture

The architecture diagram at the top of this guide shows the building blocks of the product:

- **Web interface**: what you see in the browser (home, new application, application details, space and usage, settings, help).
- **Studio server**: records the applications, runs the builds (several at a time), stops them, measures disk space and prepares the exports.
- **Agents** (Claude): the Writer structures the description; the Developer writes the code and the tests, then fixes what the checks report.
- **Harness**: the application template (Python, FastAPI), the quality checks (tests, style, typing) and the Docker deployment.
- **Embedded Forgejo** (server mode): the embedded Git keeps one repository per application; its Docker image registry keeps the image of each version; its accounts are used to sign in to the Studio.
- **Optional external services**: Azure DevOps (repository and pipeline), JFrog (images), Kubernetes (deployment).
- **Generated application**: one folder per application, with its code, tests, description and Docker image.
- **Export**: the image plus Windows and Linux scripts to push it to a registry and deploy it with Docker Compose or Kubernetes.

## Opening the Studio

- **On your workstation**: double-click `Studio.cmd` (in the `studio` folder), or type `/app-harness:studio` in Claude Code. The Studio opens in the browser at a `127.0.0.1` address and only works on this workstation.
- **On the team server**: open the Studio address (for example `http://studio.<domain>/`) and sign in with your Forgejo account. You drive your own applications; administrators drive all applications.

The interface language is chosen from the language menu (English, Français, العربية, Español, Italiano, Português, Русский, हिन्दी, 中文); the choice is remembered in the browser.

The home page shows the number of applications, those online, the state of the workstation tools and the tasks in progress.

## Creating an application

Click **"New application"**. The wizard has four steps; the preview on the right updates as you type.

### 1. The idea

- **Application name**: the readable name, for example "Expense management application".
- **Description**: what the application must do, for whom, with which data and which rules. Write in Markdown (`#` headings, `-` lists, `**bold**`). Start from a **template** (inventory, booking, requests with approval, blank plan) if needed.
- **"Improve with the Writer agent"**: the agent structures your notes and documents, and lists the points to decide.
- **Documents** (optional): specifications, meeting notes, appendices, mock-ups. All formats: Word, Excel, PowerPoint, PDF, emails, images, text.
- **Tagline** (optional): shown under the title; when empty, the first line of the description is used.
- **Application folder**: computed from the name. The last folder is the **technical name**: lower case without accents, filler words removed (application, app, of, the…), words joined with `_`, prefixed with your trigram. Example: "Expense management application" gives `ael_expense_management`. The path is recomputed each time the name changes. You can edit it; a missing parent folder will be created.

The green message under the name confirms the technical name and the folder. A red message explains what is blocking (folder already in use, incomplete path…).

### 2. The template

Choose the type of application. The "Python web application" template provides an API, a web interface, tests and a Dockerfile.

### 3. Look and options

- **Banner colour**: each user can change it later.
- **Docker prefix**: added to the names of the containers and the image (for example `app-expense-management`).
- **Options**: Git repository, installation, quality checks, build by the Developer agent, Docker deployment, image publication, and **"Claude diagnostic"**: a report of the errors related to Claude, useful to spot a block at the level of your organisation.

### 4. Review and create

Read the summary, then click **"Create the application"**.

## Following a build

- The **agent log** shows each step live: template, Git, installation, build, checks, deployment.
- The message "the agent is still working" appears during long reasoning: the build is not stuck.
- **Several builds at the same time**: during a build, "Start another application in parallel" reopens the wizard. The hourglass in the side bar lists the tasks in progress.
- **"Stop and delete everything"** stops the build at any time and erases what was built: code, folder, containers, image and repository.
- **Claude diagnostic** (when the option is ticked): the result shows whether errors come from your organisation's policy, authentication, a quota or the network. "Download the report" gives the details, without any secret.

## Using the generated application

- From its page: **"Start"** launches the application, **"Open"** shows it in the browser.
- **Sign-in is required.** The administrator account is called `admin`; its development password is set by `APP_ADMIN_PASSWORD`. Change it before any real use (the `.env` file of the application or of the export).
- The application's administrator creates the accounts of the other people.

## Evolving an application

1. Open the application page, **"Description"** tab.
2. Write a request (addition, removal, fix, improvement), then click **"Add the request"**. The original version stays intact; each request keeps its author and date.
3. The Studio writes the up-to-date description into the application folder for the agents. The history shows the requests that are **integrated** and those **to integrate**: the Developer agent picks up the latter at the next build.

A **full revision** replaces the base text when you want to start again from a clean text.

## Space and usage

The **"Space and usage"** menu shows, for each application:

- the space taken by each part: code, Git history, Python environment, dependencies, Docker images and volumes;
- the share of the image that belongs to the application alone (the rest is shared with the others);
- the number of starts and of times the code was opened, and the date of last use;
- quick access to the folder, the code (VS Code) and the path;
- **"Delete and free"**, which shows the space freed before deleting.

Sort by size, by usage or by age to spot applications that are no longer used.

## Exporting and deploying elsewhere

On the application page, **"Export to deploy elsewhere"** card:

1. Tick **"Include the image"** or not: a file of several hundred MB, useful when the target server cannot reach the registry.
2. Click **"Export the image and the scripts"**, then **"Download the .zip"** or **"Open the folder"**.
3. In the export, open `docker/.env` and **replace `CHANGE_ME`** with the chosen administrator password. The deployment scripts refuse to start until this is done.

The export contains:

- `push.ps1` (Windows) and `push.sh` (Linux): push the image to a registry, after `docker login`, and update `APP_IMAGE` in `docker/.env`.
- `deploy-docker.ps1` and `deploy-docker.sh`: start the application with `docker/docker-compose.yml` and `docker/.env`.
- `deploy-kube.ps1` and `deploy-kube.sh`: apply `kube/app.yaml` (Deployment, Service, Ingress) with `kubectl`, and create the application's secret from `docker/.env`.
- `README.md`: the exact commands for this application.

Examples on Windows:

```
.\push.ps1 -Registry registry.example.com/team -Version 1.0.0
.\deploy-docker.ps1
.\deploy-kube.ps1 -Namespace team-di -Domain apps.example.com
```

On Linux: `./push.sh registry.example.com/team 1.0.0`, `./deploy-docker.sh`, `./deploy-kube.sh team-di apps.example.com`.

When the registry, the namespace and the domain are set in the Studio (see Administration), the scripts work without arguments.

## Deleting an application

- **"Remove from the list"** keeps the folder and the repository.
- **"Delete the application…"** erases the code, the Git history, the containers, the image, the volumes and the repository. A preview lists what will be deleted; type the application name again to confirm. Items hosted elsewhere (Azure DevOps, JFrog, Kubernetes) are listed with their link, to be deleted in the tool concerned.
- Deleting an application that is being built stops the build and erases everything.

## Administration

The **Settings**, **Connections** and **Accounts** pages are protected: administrator password on a workstation, administrator role on the server.

### Settings

- **General**: default Docker prefix, default parent folder, **your trigram** (for example `AEL`). Without a trigram, the Studio derives it from your Git name (First Last → FLA). **Organisation** and **Team**: shown in the signature of the Studio and of the generated applications (by default "My organisation" and "My team").
- **Export and deployment**: values used in the export scripts.
  - include the image by default;
  - image registry (empty: the JFrog one);
  - port on the Docker server, environment, administrator login of the application;
  - for Kubernetes: namespace, domain, ingress class, TLS secret (https address), image pull secret, number of replicas, maximum memory. Empty: values from the Kubernetes connection.
- **Git**: commit author, remote repository address pattern, branch, automatic push.

The Studio stores no application password. Tokens (Git, JFrog, Azure DevOps, Kubernetes) are handed to the workstation tools, never written in plain text.

### Connections

All optional, disabled by default:

- **JFrog**: publishes the image of each application.
- **Azure DevOps**: repository and pipeline (quality checks, then Docker image).
- **Kubernetes**: deploys the image in a namespace, at the address `<name>.<domain>`.

### Accounts (server mode)

Account creation, role (user or administrator), password and activation. These are the accounts of the embedded Forgejo.

## Frequently asked questions

- **"The folder already exists and is not empty"**: change the application name or edit the last folder of the path.
- **The technical name does not have my trigram**: set "Your trigram" in Settings > General.
- **"refused: command blocked by the Claude Code policy"** in the log: your organisation's policy forbids some commands to the agent. The Studio runs the quality checks itself after the agent, and the build goes on. For a report, tick the "Claude diagnostic" option.
- **"Docker is not responding"**: start Docker Desktop, then retry the action or "Measure again".
- **The export takes a long time**: the image is built if it does not exist yet, then saved into the `.tar` file. Untick "Include the image" if the target server can reach the registry.
