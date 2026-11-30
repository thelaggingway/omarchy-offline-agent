#!/usr/bin/env python3
"""Build local SQLite FTS5 index over Omarchy manual and arch-wiki-docs."""
import argparse
import html
import os
import re
import sqlite3
import time
from pathlib import Path

DATA_DIR = Path(os.environ.get("OFFLINE_AGENT_DATA_DIR", Path.home() / ".local/share/offline-agent"))
DEFAULT_DB = Path(os.environ.get("OFFLINE_AGENT_DOCS_DB", DATA_DIR / "local_docs.db"))
DEFAULT_OMARCHY_MANUAL = Path.home() / ".local/share/omarchy/manual"
DEFAULT_ARCH_WIKI = Path("/usr/share/doc/arch-wiki/html/en")

SCRIPT_STYLE_RE = re.compile(r"<(script|style|nav)[^>]*>.*?</\1>", re.S | re.I)
TAG_RE = re.compile(r"<[^>]+>")
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
WS_RE = re.compile(r"\s+")


def clean_html(raw: str) -> tuple[str, str]:
    m = TITLE_RE.search(raw)
    title = html.unescape(m.group(1)).replace(" - ArchWiki", "").strip() if m else ""
    body = SCRIPT_STYLE_RE.sub(" ", raw)
    body = TAG_RE.sub(" ", body)
    body = html.unescape(body)
    body = WS_RE.sub(" ", body).strip()
    return title, body


def main():
    parser = argparse.ArgumentParser(description="Build offline SQLite FTS5 index for Omarchy + Arch Wiki")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--omarchy-manual", type=Path, default=DEFAULT_OMARCHY_MANUAL)
    parser.add_argument("--arch-wiki", type=Path, default=DEFAULT_ARCH_WIKI)
    args = parser.parse_args()

    t0 = time.time()
    args.db.parent.mkdir(parents=True, exist_ok=True)
    if args.db.exists():
        args.db.unlink()

    conn = sqlite3.connect(str(args.db))
    conn.execute("PRAGMA journal_mode=OFF")
    conn.execute("PRAGMA synchronous=OFF")
    conn.execute("CREATE VIRTUAL TABLE docs USING fts5(corpus, title, path, content, tokenize='porter unicode61')")

    rows = []
    if args.omarchy_manual.exists():
        for p in sorted(args.omarchy_manual.glob("*.md")):
            text = p.read_text(encoding="utf-8", errors="ignore")
            title = p.stem.replace("-", " ").title()
            for line in text.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            rows.append(("omarchy", title, str(p.relative_to(args.omarchy_manual)), text))

    wiki_count = 0
    if args.arch_wiki.exists():
        for p in sorted(args.arch_wiki.rglob("*.html")):
            try:
                raw = p.read_text(encoding="utf-8", errors="ignore")
            except Exception:
                continue
            title, text = clean_html(raw)
            if not title:
                title = p.stem.replace("_", " ")
            if len(text) > 100:
                rows.append(("arch-wiki", title, p.name, text[:60000]))
                wiki_count += 1

    conn.executemany("INSERT INTO docs(corpus, title, path, content) VALUES (?, ?, ?, ?)", rows)
    conn.execute("INSERT INTO docs(docs) VALUES('optimize')")
    conn.commit()
    conn.close()
    print(f"Indexed {len(rows)} docs (omarchy={len(rows)-wiki_count}, arch-wiki={wiki_count}) in {time.time()-t0:.1f}s -> {args.db}")


if __name__ == "__main__":
    main()
