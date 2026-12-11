#!/usr/bin/env python3
"""Hook PreToolUse (Write|Edit|MultiEdit) : bloque l'écriture de secrets.

- refuse d'écrire dans .env / .env.<env> (mais autorise .env.example, .sample, .template) ;
- refuse un contenu contenant une clé/jeton/mot de passe qui ne ressemble pas à un exemple.

Exit 2 = blocage, le message stderr est renvoyé à Claude.
Désactivable par projet : "secret_guard": false dans .harness/config.json.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from _bootstrap import SCRIPTS_DIR  # noqa: F401
from harness_lib import load_config, project_root, read_hook_input, utf8_stdio

ALLOWED_ENV_SUFFIXES = (".example", ".sample", ".template", ".dist", ".defaults")

PATTERNS: list[tuple[str, re.Pattern[str], int]] = [
    ("clé d'accès AWS", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), 0),
    ("clé privée", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP |ENCRYPTED )?PRIVATE KEY-----"), 0),
    ("jeton GitHub", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"), 0),
    ("jeton GitLab", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"), 0),
    ("jeton Slack", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"), 0),
    ("clé API Google", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), 0),
    ("clé API (sk-…)", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{24,}"), 0),
    ("mot de passe dans une URL de connexion",
     re.compile(r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|amqps?|mssql)://[^:\s/@]+:([^@\s]+)@"), 1),
    ("secret en dur",
     re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret|private[_-]?key)"
                r"\b[\"']?\s*[:=]\s*[\"']([^\"'\s]{8,})[\"']"), 1),
]

PLACEHOLDER_HINTS = (
    "changeme", "change-me", "change_me", "example", "exemple", "placeholder", "dummy", "xxx", "your",
    "<", ">", "${", "{{", "%(", "test", "fake", "redacted", "***", "...", "secret_here", "todo", "replace",
    "os.environ", "getenv", "settings.",
)


def is_placeholder(value: str) -> bool:
    low = value.lower()
    return any(h in low for h in PLACEHOLDER_HINTS) or len(set(value)) <= 2


def env_file_blocked(file_path: str) -> bool:
    name = Path(file_path).name.lower()
    if name == ".env":
        return True
    return name.startswith(".env.") and not name.endswith(ALLOWED_ENV_SUFFIXES)


def find_secret(text: str) -> str | None:
    for label, rx, group in PATTERNS:
        for m in rx.finditer(text):
            if not is_placeholder(m.group(group)):
                return label
    return None


def contents(tool_input: dict) -> list[str]:
    texts = [tool_input.get("content"), tool_input.get("new_string")]
    texts += [e.get("new_string") for e in tool_input.get("edits") or [] if isinstance(e, dict)]
    return [t for t in texts if isinstance(t, str) and t]


def main() -> int:
    utf8_stdio()
    data = read_hook_input()
    tool_input = data.get("tool_input") or {}
    file_path = tool_input.get("file_path") or ""
    root = project_root(data.get("cwd"))
    if load_config(root).get("secret_guard", True) is False:
        return 0

    if file_path and env_file_blocked(file_path):
        print(
            f"[app-harness] Écriture dans '{Path(file_path).name}' bloquée : les fichiers .env contiennent des secrets "
            "réels et ne doivent pas être produits par l'agent. Documente les variables (nom, rôle, valeur "
            "d'exemple factice) dans la section « Configuration » du README et laisse l'utilisateur renseigner .env.",
            file=sys.stderr,
        )
        return 2
    for text in contents(tool_input):
        label = find_secret(text)
        if label:
            print(
                f"[app-harness] Écriture bloquée dans '{file_path}' : {label} détecté(e). Ne mets jamais de secret "
                "en dur : lis-le depuis l'environnement (pydantic-settings / os.environ) et documente la variable "
                "dans la section « Configuration » du README, avec une valeur factice (ex. 'changeme').",
                file=sys.stderr,
            )
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
