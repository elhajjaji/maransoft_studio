#!/usr/bin/env python3
"""Démarre UnFabric Studio en mode serveur (Caddy + Studio + Forgejo) avec Docker Compose.

Usage :
    python deploy/unfabric.py up       # premier lancement compris : compte technique, jeton, puis tout le reste
    python deploy/unfabric.py status   # état des conteneurs et des URL
    python deploy/unfabric.py down     # arrête la plateforme (données conservées dans les volumes)
    python deploy/unfabric.py user add marie.dupont --email marie.dupont@exemple.ch --name "Marie Dupont" [--admin]
                                     # crée un compte Forgejo et lui donne accès au Studio (mot de passe provisoire)

Au premier `up` :
1. démarre Forgejo et attend qu'il réponde ;
2. crée le compte administrateur technique `unfabric-admin` (mot de passe aléatoire généré par Forgejo,
   enregistré dans deploy/secrets/forgejo-admin-password) ;
3. crée son jeton d'accès (dépôts, organisations, paquets) dans deploy/secrets/forgejo-token, monté dans le
   Studio comme secret Docker ;
4. crée l'organisation `di`, l'équipe `studio` (accès en écriture à tous les dépôts de l'organisation) et
   l'application OAuth « UnFabric Studio » qui permet de se connecter au Studio avec son compte Forgejo
   (identifiants dans deploy/secrets/unfabric-oauth.json, montés dans le Studio comme secret Docker) ;
5. construit et démarre le Studio et Caddy.

Droits dans le Studio : équipe `studio` = utilisateur ; équipe `Owners` (ou administrateur Forgejo) = administrateur.
Ils se gèrent dans Forgejo (Organisation di > Équipes) ou avec `user add`.

Les secrets ne sont jamais affichés : seul le chemin du fichier qui contient le mot de passe est indiqué.
Bibliothèque standard uniquement.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEPLOY = Path(__file__).resolve().parent
SECRETS = DEPLOY / "secrets"
TOKEN_FILE = SECRETS / "forgejo-token"
PASSWORD_FILE = SECRETS / "forgejo-admin-password"
OAUTH_FILE = SECRETS / "unfabric-oauth.json"
ANTHROPIC_FILE = SECRETS / "anthropic-api-key"  # clé d'API de l'agent Développeur, déposée par l'administrateur
FORGEJO = os.environ.get("UNFABRIC_FORGEJO_URL", "http://localhost:3000").rstrip("/")
STUDIO_URL = os.environ.get("UNFABRIC_STUDIO_URL", "http://studio.localhost/").rstrip("/") + "/"
ORG = "di"
TEAM = "studio"
TEAM_UNITS = ["repo.code", "repo.issues", "repo.pulls", "repo.releases", "repo.wiki", "repo.projects", "repo.packages"]
ADMIN = "unfabric-admin"
FORGEJO_HEALTH = "http://localhost:3000/api/healthz"
# write:admin : gestion des comptes Forgejo depuis l'écran « Administration > Comptes » du Studio.
SCOPES = "write:repository,write:package,write:organization,write:admin,read:user"
URLS = (
    ("UnFabric Studio", "http://studio.localhost/"),
    ("Forgejo", "http://localhost:3000/"),
    ("Applications", "http://<nom>.localhost/"),
)


def compose(*args: str, capture: bool = False, check: bool = True) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker")
    if not docker:
        sys.exit("Docker est introuvable : installez Docker Desktop (ou Docker Engine) puis relancez.")
    return subprocess.run(  # noqa: S603 - exécutable résolu, arguments fixes
        [docker, "compose", "-f", str(DEPLOY / "docker-compose.yml"), *args],
        cwd=DEPLOY,
        capture_output=capture,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=check,
    )


def forgejo(*args: str) -> subprocess.CompletedProcess[str]:
    """Commande d'administration Forgejo exécutée dans son conteneur (utilisateur git, jamais root)."""
    return compose("exec", "-T", "forgejo", "forgejo", *args, capture=True, check=False)


def write_secret(path: Path, value: str) -> None:
    """Écrit sur place (même fichier) : le montage du secret dans le Studio voit la nouvelle valeur."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(value)


def wait_forgejo(timeout: int = 180) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(FORGEJO_HEALTH, timeout=3) as resp:  # noqa: S310 - URL locale fixe
                if resp.status == 200:
                    return
        except OSError:
            pass
        time.sleep(2)
    sys.exit("Forgejo ne répond pas sur http://localhost:3000 : voir `docker compose -f deploy/docker-compose.yml logs forgejo`.")


def ensure_admin() -> None:
    listing = forgejo("admin", "user", "list", "--admin")
    if listing.returncode != 0:
        sys.exit(f"Liste des comptes Forgejo impossible :\n{listing.stderr or listing.stdout}")
    if re.search(rf"\b{ADMIN}\b", listing.stdout):
        return
    created = forgejo(
        "admin", "user", "create", "--admin", "--username", ADMIN, "--email", f"{ADMIN}@unfabric.local",
        "--random-password", "--must-change-password=false",
    )  # fmt: skip
    match = re.search(r"generated random password is '([^']+)'", created.stdout + created.stderr)
    if created.returncode != 0 or not match:
        sys.exit("Création du compte unfabric-admin impossible (voir la sortie de Forgejo ci-dessus).")
    write_secret(PASSWORD_FILE, match.group(1))
    print(f"Compte Forgejo « {ADMIN} » créé ; mot de passe dans {PASSWORD_FILE}")


def token_has_admin_scope(token: str) -> bool:
    """Jeton utilisable : appartient au compte technique actuel et peut gérer les comptes."""
    headers = {"Authorization": f"token {token}"}
    try:
        with urllib.request.urlopen(urllib.request.Request(f"{FORGEJO}/api/v1/user", headers=headers), timeout=10) as resp:  # noqa: S310
            if json.loads(resp.read() or b"{}").get("login") != ADMIN:
                return False  # jeton de l'ancien compte technique : on en crée un nouveau
        req = urllib.request.Request(f"{FORGEJO}/api/v1/admin/users?limit=1", headers=headers)  # noqa: S310
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 - URL locale de la plateforme
            return resp.status == 200
    except (urllib.error.HTTPError, OSError, ValueError):
        return False


def ensure_token() -> None:
    current = TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""
    if current and token_has_admin_scope(current):
        return
    if current:
        print("Jeton du Studio sans droit de gestion des comptes : renouvellement.")
    name = f"unfabric-studio-{time.strftime('%Y%m%d-%H%M%S')}"
    result = forgejo(
        "admin", "user", "generate-access-token", "--username", ADMIN, "--token-name", name, "--scopes", SCOPES, "--raw",
    )  # fmt: skip
    token = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else ""
    if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}", token):
        sys.exit("Création du jeton d'accès Forgejo impossible.")
    write_secret(TOKEN_FILE, token)
    print(f"Jeton d'accès du Studio enregistré dans {TOKEN_FILE}")
    if current:  # l'ancien jeton ne doit plus servir
        status, tokens = admin_api("GET", f"/users/{ADMIN}/tokens?limit=50")
        for old in tokens if status == 200 and isinstance(tokens, list) else []:
            if str(old.get("name", "")).startswith("unfabric-studio-") and old.get("name") != name:
                admin_api("DELETE", f"/users/{ADMIN}/tokens/{old['id']}")
                print(f"Ancien jeton « {old['name']} » supprimé")


def admin_api(method: str, path: str, body: dict[str, Any] | None = None) -> tuple[int, Any]:
    """API Forgejo au nom de unfabric-admin (authentification par mot de passe, lu dans deploy/secrets)."""
    password = PASSWORD_FILE.read_text(encoding="utf-8").strip()
    basic = base64.b64encode(f"{ADMIN}:{password}".encode()).decode()
    req = urllib.request.Request(  # noqa: S310 - URL locale de la plateforme
        f"{FORGEJO}/api/v1{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        method=method,
        headers={"Authorization": f"Basic {basic}", "Content-Type": "application/json", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310
            raw = resp.read()
            return resp.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw) if raw else None
        except ValueError:
            return exc.code, None


def expect(result: tuple[int, Any], ok: set[int], action: str) -> Any:
    status, data = result
    if status not in ok:
        detail = data.get("message", data) if isinstance(data, dict) else data
        sys.exit(f"{action} : refusé par Forgejo ({status}) {detail or ''}".rstrip())
    return data


def teams() -> dict[str, int]:
    data = expect(admin_api("GET", f"/orgs/{ORG}/teams?limit=50"), {200}, "Liste des équipes")
    return {str(t["name"]).lower(): int(t["id"]) for t in data}


def ensure_org_and_team() -> None:
    """Organisation `di` (dépôts et images du Studio) et équipe `studio` (ses utilisateurs)."""
    if admin_api("GET", f"/orgs/{ORG}")[0] == 404:
        expect(admin_api("POST", "/orgs", {"username": ORG, "visibility": "private"}), {201}, f"Création de l'organisation {ORG}")
        print(f"Organisation Forgejo « {ORG} » créée")
    if TEAM not in teams():
        body = {
            "name": TEAM,
            "description": "Utilisateurs de UnFabric Studio (accès en écriture aux dépôts de l'organisation)",
            "permission": "write",
            "includes_all_repositories": True,
            "can_create_org_repo": False,
            "units": TEAM_UNITS,
        }
        expect(admin_api("POST", f"/orgs/{ORG}/teams", body), {201}, f"Création de l'équipe {TEAM}")
        print(f"Équipe Forgejo « {TEAM} » créée")


def ensure_oauth() -> None:
    """Application OAuth « UnFabric Studio » : connexion au Studio avec les comptes Forgejo."""
    redirect = f"{STUDIO_URL}auth/callback"
    body = {"name": "UnFabric Studio", "redirect_uris": [redirect], "confidential_client": True}
    current: dict[str, Any] = {}
    if OAUTH_FILE.exists():
        try:
            current = json.loads(OAUTH_FILE.read_text(encoding="utf-8") or "{}")
        except ValueError:
            current = {}
    if current.get("id") and current.get("client_secret"):
        status, app = admin_api("GET", f"/user/applications/oauth2/{current['id']}")
        if status == 200 and app.get("redirect_uris") == [redirect]:
            return  # rien à changer (une mise à jour régénérerait le secret)
        if status == 200:
            # Nouvelle adresse du Studio : Forgejo régénère le secret à la mise à jour, on garde le nouveau.
            data = expect(admin_api("PATCH", f"/user/applications/oauth2/{current['id']}", body), {200}, "Mise à jour de l'application OAuth")
            if data.get("client_secret"):
                write_secret(OAUTH_FILE, json.dumps({k: data[k] for k in ("id", "client_id", "client_secret")}))
                print(f"Application OAuth du Studio mise à jour ({redirect})")
                return
            admin_api("DELETE", f"/user/applications/oauth2/{current['id']}")
    data = expect(admin_api("POST", "/user/applications/oauth2", body), {201}, "Création de l'application OAuth")
    write_secret(OAUTH_FILE, json.dumps({k: data[k] for k in ("id", "client_id", "client_secret")}))
    print(f"Application OAuth du Studio créée ({redirect}) ; identifiants dans {OAUTH_FILE}")


def add_user(login: str, email: str, name: str, admin: bool) -> int:
    """Crée un compte Forgejo (mot de passe provisoire, à changer à la 1re connexion) et l'ajoute à l'équipe."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,38}", login):
        sys.exit("Identifiant invalide : lettres, chiffres, points, tirets (40 caractères au maximum).")
    password = secrets.token_urlsafe(12)
    body = {
        "username": login,
        "email": email,
        "full_name": name or login,
        "password": password,
        "must_change_password": True,
        "send_notify": False,
    }
    status, data = admin_api("POST", "/admin/users", body)
    created = status == 201
    if not created and status != 422:  # 422 : le compte existe déjà, on ne change que ses droits
        expect((status, data), {201}, f"Création du compte {login}")
    team = "owners" if admin else TEAM
    ids = teams()
    if team not in ids:
        sys.exit(f"Équipe « {team} » introuvable : lancez d'abord `python deploy/unfabric.py up`.")
    expect(admin_api("PUT", f"/teams/{ids[team]}/members/{urllib.parse.quote(login)}"), {204}, f"Ajout à l'équipe {team}")
    role = "administrateur" if admin else "utilisateur"
    if created:
        print(f"Compte « {login} » créé ({role} du Studio).")
        print(f"Mot de passe provisoire, à transmettre à la personne (à changer à la 1re connexion) : {password}")
    else:
        print(f"Compte « {login} » existant : ajouté à l'équipe « {team} » ({role} du Studio).")
    return 0


# Avant le renommage, tout s'appelait « fabric » : projet Compose, volumes, réseau, secret OAuth, label des applications.
OLD_NAME = "fab" + "ric"  # écrit ainsi pour ne pas être pris par un renommage global
OLD_PROJECT = f"{OLD_NAME}-studio"
PROJECT = "unfabric-studio"
VOLUMES = ("caddy-data", "caddy-config", "studio-data", "forgejo-data", "forgejo-config")
OLD_OAUTH_FILE = SECRETS / f"{OLD_NAME}-oauth.json"
APPS_NETWORK = "unfabric-apps"


def docker_run(*args: str) -> subprocess.CompletedProcess[str]:
    docker = shutil.which("docker") or "docker"
    return subprocess.run(  # noqa: S603 - exécutable résolu, arguments fixes
        [docker, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )  # fmt: skip


def stop_old_project() -> None:
    """Arrête les conteneurs de l'ancien projet (ports 80 et 3000), sans toucher aux volumes."""
    if not shutil.which("docker"):
        return
    if docker_run("ps", "-aq", "--filter", f"label=com.docker.compose.project={OLD_PROJECT}").stdout.strip():
        print(f"Ancien projet « {OLD_PROJECT} » : arrêt de ses conteneurs (données conservées)…")
        subprocess.run([shutil.which("docker") or "docker", "compose", "-p", OLD_PROJECT, "down"], cwd=DEPLOY, check=False)  # noqa: S603


def migrate_old_install() -> None:
    """Reprend une installation d'avant le renommage : secret OAuth, puis copie des volumes (les anciens restent)."""
    if OLD_OAUTH_FILE.exists() and not OAUTH_FILE.exists():
        OLD_OAUTH_FILE.rename(OAUTH_FILE)
        print(f"Secret OAuth renommé en {OAUTH_FILE.name}")
    if not shutil.which("docker"):
        return
    todo = [v for v in VOLUMES if docker_run("volume", "inspect", f"{OLD_PROJECT}_{v}").returncode == 0
            and docker_run("volume", "inspect", f"{PROJECT}_{v}").returncode != 0]  # fmt: skip
    if not todo:
        return
    compose("down", check=False)  # rien ne doit écrire pendant la copie
    for vol in todo:
        print(f"Copie du volume {OLD_PROJECT}_{vol} vers {PROJECT}_{vol}…")
        docker_run("volume", "create", f"{PROJECT}_{vol}")
        copied = docker_run("run", "--rm", "-v", f"{OLD_PROJECT}_{vol}:/from:ro", "-v", f"{PROJECT}_{vol}:/to",
                            "alpine:3", "sh", "-c", "cp -a /from/. /to/")  # fmt: skip
        if copied.returncode != 0:
            docker_run("volume", "rm", f"{PROJECT}_{vol}")
            sys.exit(f"Copie du volume {vol} impossible : {copied.stderr.strip()}")
    print(f"Données reprises. Les anciens volumes « {OLD_PROJECT}_* » peuvent être supprimés une fois tout vérifié.")


def reconnect_old_apps() -> None:
    """Les applications déjà déployées rejoignent le nouveau réseau, pour que Caddy les serve toujours."""
    if not shutil.which("docker"):
        return
    for label in (f"{OLD_NAME}.studio=app", "unfabric.studio=app"):
        for container in docker_run("ps", "-aq", "--filter", f"label={label}").stdout.split():
            docker_run("network", "connect", APPS_NETWORK, container)  # déjà connectée : erreur ignorée


def up() -> int:
    stop_old_project()
    migrate_old_install()
    for secret in (TOKEN_FILE, OAUTH_FILE, ANTHROPIC_FILE):
        if not secret.exists():
            write_secret(secret, "")  # Compose exige que le fichier du secret existe dès le départ.
    compose("up", "-d", "forgejo")
    print("Attente de Forgejo…")
    wait_forgejo()
    ensure_admin()
    ensure_token()
    ensure_org_and_team()
    ensure_oauth()
    compose("up", "-d", "--build")
    reconnect_old_apps()
    compose("restart", "caddy")  # le Caddyfile est monté : un redémarrage le relit
    print("\nUnFabric Studio est démarré :")
    for label, url in URLS:
        print(f"  {label:<14} {url}")
    print(f"\nConnexion à Forgejo : {ADMIN} (mot de passe dans {PASSWORD_FILE})")
    if not ANTHROPIC_FILE.read_text(encoding="utf-8").strip():
        print(f"Agent Développeur : déposez une clé d'API Anthropic dans {ANTHROPIC_FILE}, puis relancez « up ».")
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["up", "down", "status", "user"])
    parser.add_argument("verb", nargs="?", choices=["add"], help="avec « user » : add")
    parser.add_argument("login", nargs="?", help="avec « user add » : identifiant du compte")
    parser.add_argument("--email", help="avec « user add » : adresse e-mail")
    parser.add_argument("--name", default="", help="avec « user add » : prénom et nom")
    parser.add_argument("--admin", action="store_true", help="avec « user add » : administrateur du Studio")
    args = parser.parse_args(argv)
    if args.action == "user":
        if args.verb != "add" or not args.login or not args.email:
            parser.error("usage : unfabric.py user add LOGIN --email ADRESSE [--name \"Prénom Nom\"] [--admin]")
        return add_user(args.login, args.email, args.name, args.admin)
    try:
        return run(args.action)
    except subprocess.CalledProcessError as exc:
        print(f"\nÉchec de « docker compose {' '.join(exc.cmd[4:])} » (code {exc.returncode}) : voir la sortie ci-dessus.")
        return 1


def run(action: str) -> int:
    if action == "up":
        return up()
    if action == "down":
        compose("down")
        return 0
    compose("ps")
    for label, url in URLS:
        print(f"  {label:<14} {url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
