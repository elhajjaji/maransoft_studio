#!/usr/bin/env python3
"""Génère une nouvelle application à partir d'un template du plugin.

Usage :
    python scaffold.py <nom> [--template python-api] [--dest DOSSIER] [--docker-prefix app] [--list]

Variables remplacées dans les fichiers : {{project_name}}, {{project_slug}},
{{package_name}}, {{year}}, {{description}}, {{accent}}, {{docker_prefix}}, {{docker_name}}.
`{{docker_name}}` vaut « <préfixe>-<slug> » (projet Compose, conteneurs, image) ; le préfixe est enregistré dans
`.harness/config.json` (clé `docker_prefix`) et vient de --docker-prefix ou de APP_HARNESS_DOCKER_PREFIX. Le segment de chemin `__package__` devient le nom
du package Python.
"""

from __future__ import annotations

import argparse
import html
import os
import re
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import DOCKER_PREFIX_ENV, docker_name, init_harness, normalize_docker_prefix, utf8_stdio  # noqa: E402

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".zip"}
ACCENTS = ("petrole", "prusse", "brique", "prune", "encre")
DEFAULT_ORGANIZATION = "Mon organisation"  # signature des applications ; réglable dans le Studio
DEFAULT_DESCRIPTION = (
    "Le registre de suivi des sujets de l'équipe. Chaque sujet avance à son rythme, du brouillon à la validation."
)


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    if not slug:
        raise ValueError(f"nom d'application invalide : {name!r}")
    return slug


# Mots sans valeur dans un nom technique : « Application de gestion des frais » → gestion_frais.
STOPWORDS = frozenset(
    "a au aux avec app appli application applications d de des du en et l la le les logiciel outil "
    "par pour sur un une".split()
)
TECH_NAME = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
TECH_MAX = 40


def trigram_from(person: str) -> str:
    """Trigramme d'une personne : 1re lettre du prénom + 2 premières du nom (Jeanne Dupont → JDU)."""
    words = re.findall(r"[A-Za-z]+", unicodedata.normalize("NFKD", person or "").encode("ascii", "ignore").decode())
    if len(words) < 2:
        return ""
    return (words[0][0] + "".join(words[1:])[:2]).upper()


def normalize_trigram(value: str | None) -> str:
    """Trigramme valide (2 à 4 lettres, majuscules) ou chaîne vide."""
    text = (value or "").strip().upper()
    return text if re.fullmatch(r"[A-Z]{2,4}", text) else ""


def technical_name(name: str, trigram: str | None = None) -> str:
    """Nom technique d'une application (dossier, package Python) : « ael_gestion_frais ».

    Minuscules sans accents, mots vides retirés (application, de, des…), mots joints par « _ »,
    40 caractères au maximum, préfixé par le trigramme de la personne qui demande la génération.
    """
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", ascii_name)
    if not words:
        raise ValueError(f"nom d'application invalide : {name!r}")
    kept = [w for w in words if w not in STOPWORDS] or words
    prefix = normalize_trigram(trigram).lower()
    if prefix and kept[0] == prefix:
        kept = kept[1:] or kept
    parts: list[str] = [prefix] if prefix else []
    for word in kept:
        if parts and len("_".join([*parts, word])) > TECH_MAX:
            break
        parts.append(word[:TECH_MAX])
    tech = "_".join(parts)
    return tech if tech[0].isalpha() else f"app_{tech}"


def variables(
    name: str,
    description: str | None = None,
    accent: str = "petrole",
    docker_prefix: str | None = None,
    tech: str | None = None,
    organization: str | None = None,
) -> dict[str, str]:
    """`tech` : nom technique choisi (dossier) ; il donne le package et, avec des tirets, le slug Docker/URL."""
    if tech:
        if not TECH_NAME.match(tech):
            raise ValueError(f"nom technique invalide : {tech!r}")
        slug, package = tech.replace("_", "-"), tech
    else:
        slug = slugify(name)
        package = slug.replace("-", "_")
    if package[0].isdigit():
        package = f"app_{package}"
    if accent not in ACCENTS:
        raise ValueError(f"couleur du bandeau inconnue '{accent}'. Disponibles : {', '.join(ACCENTS)}")
    return {
        "project_name": name,
        "project_slug": slug,
        "package_name": package,
        "year": time.strftime("%Y"),
        "description": (description or "").strip() or DEFAULT_DESCRIPTION,
        "accent": accent,
        "organization": (organization or "").strip() or DEFAULT_ORGANIZATION,
        "docker_prefix": normalize_docker_prefix(docker_prefix),
        "docker_name": docker_name(slug, docker_prefix),
    }


def render(text: str, values: dict[str, str]) -> str:
    for key, val in values.items():
        text = text.replace("{{" + key + "}}", val)
    return text


def available_templates() -> list[str]:
    return sorted(p.name for p in TEMPLATES_DIR.iterdir() if p.is_dir() and not p.name.startswith("_"))


def scaffold(
    name: str,
    template: str,
    dest: Path,
    *,
    description: str | None = None,
    accent: str = "petrole",
    docker_prefix: str | None = None,
    tech: str | None = None,
    organization: str | None = None,
) -> list[Path]:
    src = TEMPLATES_DIR / template
    if not src.is_dir() or template.startswith("_"):
        raise ValueError(f"template inconnu '{template}'. Disponibles : {', '.join(available_templates())}")
    values = variables(name, description, accent, docker_prefix, tech, organization)
    if dest.exists() and any(p.name not in {".git", ".harness"} for p in dest.iterdir()):
        raise FileExistsError(f"{dest} existe et n'est pas vide : choisis un autre --dest")
    created: list[Path] = []
    for path in sorted(src.rglob("*")):
        if path.is_dir() or "__pycache__" in path.parts:
            continue
        rel = Path(*[values["package_name"] if part == "__package__" else part for part in path.relative_to(src).parts])
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() in BINARY_SUFFIXES:
            target.write_bytes(path.read_bytes())
        else:
            file_values = values
            if path.suffix.lower() in {".html", ".htm", ".svg"}:
                file_values = {k: html.escape(v) for k, v in values.items()}
            target.write_text(render(path.read_text(encoding="utf-8"), file_values), encoding="utf-8", newline="\n")
        created.append(target)
    init_harness(dest)
    return created


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="?", help="nom de l'application (ex. « Suivi des dossiers »)")
    parser.add_argument("--template", default="python-api")
    parser.add_argument("--dest", help="dossier cible (défaut : ./<slug>)")
    parser.add_argument("--description", help="phrase d'accroche affichée sous le titre")
    parser.add_argument("--accent", default="petrole", choices=ACCENTS, help="couleur du bandeau par défaut")
    parser.add_argument(
        "--docker-prefix",
        default=os.environ.get(DOCKER_PREFIX_ENV, ""),
        help=f"préfixe des noms Docker, ex. app (défaut : variable {DOCKER_PREFIX_ENV}, sinon aucun)",
    )
    parser.add_argument("--list", action="store_true", help="liste les templates")
    args = parser.parse_args(argv)

    if args.list or not args.name:
        print("Templates disponibles : " + ", ".join(available_templates()))
        return 0 if args.list else 2
    dest = Path(args.dest or slugify(args.name)).resolve()
    try:
        created = scaffold(
            args.name,
            args.template,
            dest,
            description=args.description,
            accent=args.accent,
            docker_prefix=args.docker_prefix,
        )
    except (ValueError, FileExistsError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        return 1
    print(f"Application créée dans {dest} ({len(created)} fichiers, template {args.template})")
    for p in created:
        print(f"  {p.relative_to(dest).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
