#!/usr/bin/env python3
"""Generates a new application from a plugin template.

Usage :
    python scaffold.py <name> [--template python-api] [--dest FOLDER] [--docker-prefix app] [--list]

Variables replaced in the files: {{project_name}}, {{project_slug}},
{{package_name}}, {{year}}, {{description}}, {{accent}}, {{docker_prefix}}, {{docker_name}}.
`{{docker_name}}` is "<prefix>-<slug>" (Compose project, containers, image); the prefix is saved in
`.harness/config.json` (`docker_prefix` key) and comes from --docker-prefix or APP_HARNESS_DOCKER_PREFIX. The path segment `__package__` becomes the name
of the Python package.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import os
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import DOCKER_PREFIX_ENV, docker_name, init_harness, normalize_docker_prefix, utf8_stdio  # noqa: E402

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".zip"}
ACCENTS = ("petrole", "prusse", "brique", "prune", "encre")
DEFAULT_ORGANIZATION = "My organisation"  # signature of the applications; can be set in the Studio
DEFAULT_DESCRIPTION = (
    "The team's register for tracking topics. Each topic moves at its own pace, from draft to approval."
)


def slugify(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")
    if not slug:
        raise ValueError(f"invalid application name: {name!r}")
    return slug


# Words with no value in a technical name: "Expense management application" → expense_management.
STOPWORDS = frozenset(
    "a an and au aux avec app appli application applications d de des du en et for l la le les logiciel of outil "
    "par pour sur the to tool un une with".split()
)
TECH_NAME = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
TECH_MAX = 40


def trigram_from(person: str) -> str:
    """A person's trigram: 1st letter of the first name + first 2 of the last name (Jane Doe → JDO)."""
    words = re.findall(r"[A-Za-z]+", unicodedata.normalize("NFKD", person or "").encode("ascii", "ignore").decode())
    if len(words) < 2:
        return ""
    return (words[0][0] + "".join(words[1:])[:2]).upper()


def normalize_trigram(value: str | None) -> str:
    """Valid trigram (2 to 4 letters, uppercase) or empty string."""
    text = (value or "").strip().upper()
    return text if re.fullmatch(r"[A-Z]{2,4}", text) else ""


def technical_name(name: str, trigram: str | None = None) -> str:
    """Technical name of an application (folder, Python package): "ael_gestion_frais".

    Lowercase without accents, stop words removed (application, of, the…), words joined by "_",
    40 characters at most, prefixed with the trigram of the person requesting the generation.
    A name written without Latin letters gives "app_<6 hex digits>" (stable for the same name).
    """
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    words = re.findall(r"[a-z0-9]+", ascii_name)
    if not words:
        if not any(ch.isalnum() for ch in name):
            raise ValueError(f"invalid application name: {name!r}")
        # Name without Latin letters (Arabic, Cyrillic, Devanagari, Chinese…): stable short identifier.
        digest = hashlib.sha1(name.strip().encode("utf-8")).hexdigest()[:6]
        prefix = normalize_trigram(trigram).lower()
        return f"{prefix}_app_{digest}" if prefix else f"app_{digest}"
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
    brand: dict[str, Any] | None = None,
) -> dict[str, str]:
    """`tech`: chosen technical name (folder); it gives the package and, with hyphens, the Docker/URL slug."""
    if tech:
        if not TECH_NAME.match(tech):
            raise ValueError(f"invalid technical name: {tech!r}")
        slug, package = tech.replace("_", "-"), tech
    else:
        slug = slugify(name)
        package = slug.replace("-", "_")
    if package[0].isdigit():
        package = f"app_{package}"
    if accent not in ACCENTS:
        raise ValueError(f"unknown banner colour '{accent}'. Available: {', '.join(ACCENTS)}")
    return {
        "project_name": name,
        "project_slug": slug,
        "package_name": package,
        "year": time.strftime("%Y"),
        "description": (description or "").strip() or DEFAULT_DESCRIPTION,
        "accent": accent,
        "organization": (organization or "").strip() or DEFAULT_ORGANIZATION,
        **brand_values(brand, (organization or "").strip() or DEFAULT_ORGANIZATION),
        "docker_prefix": normalize_docker_prefix(docker_prefix),
        "docker_name": docker_name(slug, docker_prefix),
    }


def brand_values(brand: dict[str, Any] | None, organization: str) -> dict[str, str]:
    """Organisation identity (Studio Settings > Organisation) for the header and footer of the application."""
    brand = brand or {}
    contact = str(brand.get("contact") or "").strip()
    logo = brand.get("logo")
    ext = Path(str(logo)).suffix.lower() if logo else ""
    return {
        "logo_src": f"/img/org-logo{ext}" if ext in {".png", ".jpg", ".webp"} else "/img/logo.svg",
        "legal": str(brand.get("legal") or "").strip() or f"© {time.strftime('%Y')} {organization}",
        "contact_href": (f"mailto:{contact}" if "@" in contact and not contact.startswith("https://") else contact) or "#",
        "contact_label": contact.removeprefix("mailto:") if contact else "",
        "contact_hidden": "" if contact else "hidden",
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
    brand: dict[str, Any] | None = None,
) -> list[Path]:
    """`brand`: optional organisation identity: logo (path of a PNG/JPEG/WebP file), contact, legal notice."""
    src = TEMPLATES_DIR / template
    if not src.is_dir() or template.startswith("_"):
        raise ValueError(f"unknown template '{template}'. Available: {', '.join(available_templates())}")
    values = variables(name, description, accent, docker_prefix, tech, organization, brand)
    if dest.exists() and any(p.name not in {".git", ".harness"} for p in dest.iterdir()):
        raise FileExistsError(f"{dest} exists and is not empty: choose another --dest")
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
    logo = Path(str((brand or {}).get("logo") or ""))
    if values["logo_src"] != "/img/logo.svg" and logo.is_file():
        target = dest / "src" / values["package_name"] / "web" / "static" / values["logo_src"].lstrip("/")
        if target.parent.is_dir():
            target.write_bytes(logo.read_bytes())
            created.append(target)
    init_harness(dest)
    return created


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name", nargs="?", help="application name (e.g. “Case tracking”)")
    parser.add_argument("--template", default="python-api")
    parser.add_argument("--dest", help="target folder (default: ./<slug>)")
    parser.add_argument("--description", help="tagline shown under the title")
    parser.add_argument("--accent", default="petrole", choices=ACCENTS, help="default banner colour")
    parser.add_argument(
        "--docker-prefix",
        default=os.environ.get(DOCKER_PREFIX_ENV, ""),
        help=f"prefix of Docker names, e.g. app (default: {DOCKER_PREFIX_ENV} variable, otherwise none)",
    )
    parser.add_argument("--list", action="store_true", help="lists the templates")
    args = parser.parse_args(argv)

    if args.list or not args.name:
        print("Available templates: " + ", ".join(available_templates()))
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
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Application created in {dest} ({len(created)} files, template {args.template})")
    for p in created:
        print(f"  {p.relative_to(dest).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
