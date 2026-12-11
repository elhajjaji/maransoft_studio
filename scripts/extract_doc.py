#!/usr/bin/env python3
"""Importe et convertit en Markdown des documents de cadrage (cahier des charges, spécifications, annexes).

Usage :
    python extract_doc.py FICHIER... [--root PROJET] [--json]
    python extract_doc.py FICHIER --stdout        # affiche seulement l'extraction, sans rien copier

Formats lus sans dépendance : Markdown, texte, CSV/TSV, JSON, YAML, XML, HTML, e-mail (.eml), RTF,
Word (.docx, .docm), OpenDocument (.odt, .ods, .odp), PowerPoint (.pptx), Excel (.xlsx, .xlsm).
PDF : via pypdf (importé, sinon lancé à la volée avec `uv run --with pypdf`).
Images, anciens .doc/.xls/.msg et autres binaires : copiés et signalés « à lire par l'agent » (l'outil
Read lit les images et les PDF). L'extraction n'est jamais bloquante.

Les originaux sont copiés dans `.harness/specs/sources/`, chaque extraction dans `<nom>.md` à côté,
et `INDEX.md` récapitule le tout pour l'agent requirements-analyst.
"""

from __future__ import annotations

import argparse
import csv
import email
import email.policy
import html.parser
import io
import json
import re
import shutil
import subprocess
import sys
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
from harness_lib import HARNESS_DIR, utf8_stdio  # noqa: E402

SOURCES_DIR = Path(HARNESS_DIR) / "specs" / "sources"
CATALOG = "index.json"
MAX_TABLE_ROWS = 300
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".text", ".json", ".yaml", ".yml", ".xml", ".ini", ".toml", ".log", ".feature"}
OFFICE_SUFFIXES = {".docx", ".docm", ".xlsx", ".xlsm", ".pptx", ".odt", ".ods", ".odp"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}

NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "rel": "http://schemas.openxmlformats.org/package/2006/relationships",
    "dc": "http://purl.org/dc/elements/1.1/",
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
}


@dataclass
class Extraction:
    source: str
    kind: str
    status: str  # ok | partiel | a-lire
    title: str
    text: str
    note: str = ""

    @property
    def words(self) -> int:
        return len(self.text.split())

    def summary(self) -> dict[str, object]:
        data = asdict(self)
        del data["text"]
        data["words"] = self.words
        return data


# --------------------------------------------------------------------------- utilitaires


def decode(data: bytes) -> str:
    encodings = ("utf-16",) if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252")
    for enc in encodings:
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def md_table(rows: list[list[str]]) -> str:
    rows = [[c.replace("|", "\\|").replace("\n", " ").strip() for c in r] for r in rows if any(c.strip() for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1 : MAX_TABLE_ROWS + 1]]
    if len(rows) > MAX_TABLE_ROWS + 1:
        lines.append(f"\n_({len(rows) - MAX_TABLE_ROWS - 1} lignes supplémentaires non reproduites)_")
    return "\n".join(lines)


def first_title(text: str) -> str:
    for line in text.splitlines():
        clean = line.strip().lstrip("#").strip().strip("*").strip()
        if len(clean) >= 3 and not clean.startswith(("|", "<!--")):
            return clean[:120]
    return ""


def local(el: ET.Element) -> str:
    return el.tag.rsplit("}", 1)[-1] if isinstance(el.tag, str) else ""


# --------------------------------------------------------------------------- formats


def read_docx(zf: zipfile.ZipFile) -> tuple[str, str]:
    body = ET.fromstring(zf.read("word/document.xml")).find("w:body", NS)
    out: list[str] = []

    def para_text(p: ET.Element) -> str:
        parts = []
        for node in p.iter():
            name = local(node)
            if name == "t" and node.text:
                parts.append(node.text)
            elif name == "tab":
                parts.append("\t")
            elif name in {"br", "cr"}:
                parts.append("\n")
        return "".join(parts).strip()

    for block in list(body) if body is not None else []:
        name = local(block)
        if name == "p":
            text = para_text(block)
            if not text:
                continue
            style_el = block.find("w:pPr/w:pStyle", NS)
            style = (style_el.get(f"{{{NS['w']}}}val") or "").lower() if style_el is not None else ""
            level = re.search(r"(?:heading|titre|title)\s*(\d)?", style)
            if level:
                out.append("#" * min(int(level.group(1) or 1), 6) + " " + text)
            elif block.find("w:pPr/w:numPr", NS) is not None or "list" in style or "liste" in style:
                out.append(f"- {text}")
            else:
                out.append(text)
        elif name == "tbl":
            rows = [[para_text(c) for c in tr.findall("w:tc", NS)] for tr in block.findall("w:tr", NS)]
            out.append(md_table(rows))
    title = ""
    if "docProps/core.xml" in zf.namelist():
        el = ET.fromstring(zf.read("docProps/core.xml")).find("dc:title", NS)
        title = (el.text or "").strip() if el is not None else ""
    return "\n\n".join(out), title


def _column(ref: str) -> int:
    col = 0
    for ch in re.match(r"[A-Z]*", ref).group(0) or "A":  # type: ignore[union-attr]
        col = col * 26 + ord(ch) - 64
    return col


def read_xlsx(zf: zipfile.ZipFile) -> str:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in zf.namelist():
        for si in ET.fromstring(zf.read("xl/sharedStrings.xml")).findall("s:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['s']}}}t")))
    workbook = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    targets = {r.get("Id"): r.get("Target", "") for r in rels.findall("rel:Relationship", NS)}
    out = []
    for sheet in workbook.findall("s:sheets/s:sheet", NS):
        target = targets.get(sheet.get(f"{{{NS['r']}}}id"), "")
        path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
        if path not in zf.namelist():
            continue
        rows: list[list[str]] = []
        for row in ET.fromstring(zf.read(path)).iter(f"{{{NS['s']}}}row"):
            cells: dict[int, str] = {}
            for c in row.findall("s:c", NS):
                kind, v = c.get("t"), c.find("s:v", NS)
                if kind == "s" and v is not None and v.text is not None:
                    value = shared[int(v.text)]
                elif kind == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(f"{{{NS['s']}}}t"))
                else:
                    value = v.text if v is not None and v.text is not None else ""
                cells[_column(c.get("r", "A"))] = value
            if cells:
                rows.append([cells.get(i, "") for i in range(1, max(cells) + 1)])
        out.append(f"## Feuille « {sheet.get('name')} »\n\n{md_table(rows)}")
    return "\n\n".join(out)


def read_pptx(zf: zipfile.ZipFile) -> str:
    slides = sorted(
        (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
        key=lambda n: int(re.sub(r"\D", "", n.rsplit("/", 1)[-1])),
    )
    out = []
    for index, name in enumerate(slides, 1):
        paras = []
        for p in ET.fromstring(zf.read(name)).iter(f"{{{NS['a']}}}p"):
            text = "".join(t.text or "" for t in p.iter(f"{{{NS['a']}}}t")).strip()
            if text:
                paras.append(text)
        if paras:
            out.append(f"## Diapositive {index} : {paras[0]}\n\n" + "\n".join(f"- {t}" for t in paras[1:]))
    return "\n\n".join(out)


def read_odf(zf: zipfile.ZipFile) -> str:
    body = ET.fromstring(zf.read("content.xml")).find("office:body", NS)
    out: list[str] = []

    def walk(el: ET.Element) -> None:
        for child in el:
            name = local(child)
            text = "".join(child.itertext()).strip()
            if name == "h" and text:
                level = int(child.get(f"{{{NS['text']}}}outline-level", "1"))
                out.append("#" * min(level, 6) + " " + text)
            elif name == "p" and text:
                out.append(text)
            elif name == "list-item" and text:
                out.append(f"- {text}")
            elif name == "table":
                rows = [
                    ["".join(c.itertext()).strip() for c in r.findall("table:table-cell", NS)]
                    for r in child.iter(f"{{{NS['table']}}}table-row")
                ]
                caption = child.get(f"{{{NS['table']}}}name", "")
                out.append((f"## Tableau « {caption} »\n\n" if caption else "") + md_table(rows))
            else:
                walk(child)

    if body is not None:
        walk(body)
    return "\n\n".join(out)


class _HTMLText(html.parser.HTMLParser):
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tagname: str, attrs: list[tuple[str, str | None]]) -> None:
        if tagname in {"script", "style"}:
            self.skip += 1
        elif tagname in self.BLOCK:
            self.parts.append("\n")
            if tagname[0] == "h" and tagname[1:].isdigit():
                self.parts.append("#" * int(tagname[1:]) + " ")
            elif tagname == "li":
                self.parts.append("- ")
        elif tagname in {"td", "th"}:
            self.parts.append(" | ")

    def handle_endtag(self, tagname: str) -> None:
        if tagname in {"script", "style"}:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def read_html(data: bytes) -> str:
    parser = _HTMLText()
    parser.feed(decode(data))
    return re.sub(r"\n\s*\n+", "\n\n", "".join(parser.parts)).strip()


def read_rtf(data: bytes) -> str:
    text = decode(data)
    text = re.sub(r"\\'([0-9a-f]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252"), text)
    text = re.sub(r"\\(par|line)\b ?", "\n", text)
    text = re.sub(r"\{\\\*[^{}]*\}|\\[a-z]+-?\d* ?|[{}]", "", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def read_eml(data: bytes) -> str:
    # Décodage préalable : beaucoup d'e-mails exportés contiennent de l'UTF-8 sans charset déclaré.
    msg = email.message_from_string(decode(data), policy=email.policy.default)
    head = [f"**{k}** : {msg[k]}" for k in ("From", "To", "Date", "Subject") if msg[k]]
    body = msg.get_body(preferencelist=("plain", "html"))  # type: ignore[attr-defined]
    content = ""
    if body is not None:
        # Corps 7bit/8bit : déjà décodé avec le message ; get_content() le re-décoderait (mojibake).
        transfer = str(body.get("Content-Transfer-Encoding", "7bit")).strip().lower()
        plain = transfer in {"7bit", "8bit", "binary"}
        raw = str(body.get_payload()) if plain else body.get_content()
        content = read_html(raw.encode("utf-8")) if body.get_content_type() == "text/html" else raw
    attachments = [part.get_filename() for part in msg.iter_attachments() if part.get_filename()]  # type: ignore[attr-defined]
    extra = "\n\nPièces jointes : " + ", ".join(attachments) if attachments else ""
    return "\n".join(head) + "\n\n" + content.strip() + extra


PDF_SNIPPET = (
    "import sys, pypdf\n"
    "r = pypdf.PdfReader(sys.argv[1])\n"
    "sys.stdout.reconfigure(encoding='utf-8')\n"
    "for i, p in enumerate(r.pages, 1):\n"
    "    print(f'\\n## Page {i}\\n'); print(p.extract_text() or '')\n"
)


def read_pdf(path: Path) -> tuple[str, str]:
    try:
        import pypdf  # type: ignore[import-not-found]  # noqa: F401

        cmd = [sys.executable, "-c", PDF_SNIPPET, str(path)]
    except ImportError:
        uv = shutil.which("uv")
        if not uv:
            return "", "pypdf indisponible et uv absent : lire le PDF avec l'outil Read."
        cmd = [uv, "run", "--no-project", "--quiet", "--with", "pypdf", "python", "-c", PDF_SNIPPET, str(path)]
    out = subprocess.run(cmd, capture_output=True, timeout=300, check=False)  # noqa: S603 - arguments fixes
    text = out.stdout.decode("utf-8", "replace").strip()
    if out.returncode != 0:
        return "", "extraction PDF impossible : lire le PDF avec l'outil Read."
    if len(text.split()) < 20:
        return text, "PDF probablement scanné (peu de texte) : lire les pages avec l'outil Read (vision)."
    return text, ""


# --------------------------------------------------------------------------- aiguillage


def extract(path: Path) -> Extraction:
    suffix = path.suffix.lower()
    kind, text, title, note = suffix.lstrip(".") or "fichier", "", "", ""
    try:
        data = path.read_bytes()
        if suffix in TEXT_SUFFIXES:
            text = decode(data)
            if suffix == ".json":
                text = "```json\n" + json.dumps(json.loads(text), ensure_ascii=False, indent=2) + "\n```"
        elif suffix in {".csv", ".tsv"}:
            sample = decode(data)
            dialect = csv.Sniffer().sniff(sample[:4096], delimiters=",;\t") if suffix == ".csv" else csv.excel_tab
            text = md_table(list(csv.reader(io.StringIO(sample), dialect)))
        elif suffix in {".html", ".htm", ".xhtml"}:
            text = read_html(data)
        elif suffix == ".rtf":
            text = read_rtf(data)
        elif suffix == ".eml":
            text = read_eml(data)
            subject = re.search(r"^\*\*Subject\*\* : (.+)$", text, re.M)
            title = subject.group(1).strip() if subject else ""
        elif suffix in OFFICE_SUFFIXES and not zipfile.is_zipfile(path):
            note = "fichier Office illisible (corrompu ou ancien format binaire) : à lire avec l'outil Read ou à réexporter."
        elif suffix == ".pdf":
            text, note = read_pdf(path)
        elif zipfile.is_zipfile(path):
            with zipfile.ZipFile(path) as zf:
                names = set(zf.namelist())
                if "word/document.xml" in names:
                    text, title = read_docx(zf)
                elif "xl/workbook.xml" in names:
                    text = read_xlsx(zf)
                elif "ppt/presentation.xml" in names:
                    text = read_pptx(zf)
                elif "content.xml" in names:
                    text = read_odf(zf)
                else:
                    kind, note = "archive", "archive : " + ", ".join(sorted(names)[:40])
        elif suffix in IMAGE_SUFFIXES:
            kind, note = "image", "image (maquette, schéma, capture) : à lire avec l'outil Read (vision)."
        else:
            sample = data[:4096]
            printable = sum(32 <= b < 127 or b in (9, 10, 13) or b >= 0xC0 for b in sample) / max(len(sample), 1)
            if printable > 0.9:
                text = decode(data)
            else:
                note = "format binaire non converti : à lire avec l'outil Read ou à fournir en PDF/DOCX."
    except (zipfile.BadZipFile, ET.ParseError, ValueError, KeyError, IndexError, csv.Error, OSError, subprocess.TimeoutExpired) as exc:
        note = f"extraction incomplète ({type(exc).__name__}) : à lire avec l'outil Read."
    text = text.strip()
    status = "a-lire" if not text else "partiel" if note else "ok"
    return Extraction(path.name, kind, status, title or first_title(text) or path.stem, text, note)


def safe_name(name: str) -> str:
    cleaned = re.sub(r"[^\w.\- ()]+", "_", Path(name).name).strip(" .")
    return cleaned or "document"


def import_sources(root: Path, files: list[Path]) -> list[Extraction]:
    """Copie les fichiers dans .harness/specs/sources/, écrit les extractions et l'index."""
    target = root / SOURCES_DIR
    target.mkdir(parents=True, exist_ok=True)
    catalog_file = target / CATALOG
    try:
        catalog: dict[str, dict[str, object]] = json.loads(catalog_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        catalog = {}
    results = []
    for file in files:
        dest = target / safe_name(file.name)
        if file.resolve() != dest.resolve():
            shutil.copy2(file, dest)
        result = extract(dest)
        if result.text:
            header = f"<!-- Extraction automatique de « {dest.name} » ({result.kind}). Source de vérité : l'original. -->\n\n"
            (target / f"{dest.name}.md").write_text(header + result.text + "\n", encoding="utf-8", newline="\n")
        catalog[dest.name] = {**result.summary(), "extraction": f"{dest.name}.md" if result.text else None}
        results.append(result)
    catalog_file.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")
    write_index(target, catalog)
    return results


def write_index(target: Path, catalog: dict[str, dict[str, object]]) -> None:
    rows = [["Document", "Type", "État", "Titre", "Mots", "Extraction", "Remarque"]]
    for name, meta in sorted(catalog.items()):
        rows.append(
            [name, str(meta["kind"]), str(meta["status"]), str(meta["title"]), str(meta["words"]), str(meta["extraction"] or "—"), str(meta["note"])]
        )
    body = (
        "# Sources de la spécification\n\n"
        "Documents fournis (cahier des charges, spécifications, annexes, maquettes). L'agent `requirements-analyst` "
        "les lit tous : l'extraction `.md` quand elle existe, sinon l'original avec l'outil Read (images, PDF scannés).\n"
        "État : `ok` extraction complète, `partiel` à compléter par une lecture de l'original, `a-lire` original seulement.\n\n"
        + md_table(rows)
        + "\n"
    )
    (target / "INDEX.md").write_text(body, encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    utf8_stdio()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("files", nargs="+", type=Path)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="racine du projet (défaut : dossier courant)")
    parser.add_argument("--json", action="store_true", help="résultat en JSON")
    parser.add_argument("--stdout", action="store_true", help="affiche l'extraction sans rien copier")
    args = parser.parse_args(argv)

    missing = [f for f in args.files if not f.is_file()]
    if missing:
        print("Introuvable : " + ", ".join(map(str, missing)), file=sys.stderr)
        return 1
    if args.stdout:
        for f in args.files:
            res = extract(f)
            print(f"<!-- {res.source} | {res.kind} | {res.status} {res.note} -->\n{res.text}\n")
        return 0
    results = import_sources(args.root.resolve(), args.files)
    if args.json:
        print(json.dumps([r.summary() for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            print(f"[{r.status}] {r.source} ({r.kind}, {r.words} mots) : {r.title}" + (f" — {r.note}" if r.note else ""))
        print(f"Index : {(args.root / SOURCES_DIR / 'INDEX.md').as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
