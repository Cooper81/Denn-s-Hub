# Copyright (c) 2026 Cooper81 - MIT License
"""Builds site/anleitung.html (the manual in the homepage look) from README.md. Run by the Pages workflow, so the
page never drifts from the README. Usage: python docs/build_docs.py   (needs the "markdown" package)."""
import html
import re
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
REPO = "https://github.com/Cooper81/Denn-s-Hub"


def slugify(value: str, separator: str = "-") -> str:
    """Same anchors as GitHub, so links to README sections work on this page too."""
    value = re.sub(r"[^\w\- ]", "", value.strip().lower())
    return value.replace(" ", separator)


def build() -> str:
    readme = (ROOT / "README.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    body = readme[readme.index("<!-- handbuch -->") + len("<!-- handbuch -->") :]  # the part above is on the homepage already
    body = re.sub(r'<img src="docs/icons/[^>]*>\s*|<a name="[^"]*"></a>\n*', "", body)  # GitHub-only decoration
    md = markdown.Markdown(extensions=["fenced_code", "tables", "sane_lists", "toc"],
                           extension_configs={"toc": {"slugify": slugify, "toc_depth": "2"}})
    content = md.convert(body)
    # links that only make sense inside the repository
    content = re.sub(r'href="(?!https?:|#|mailto:)([^"]+)"', lambda m: f'href="{REPO}/blob/main/{m.group(1)}"', content)
    sections = [s for s in re.split(r"(?=<h2 )", content) if s.strip()]
    cards = "\n".join(f'<article class="doc">{s}</article>' for s in sections)
    index = "".join(f'<a href="#{t["id"]}">{html.escape(t["name"], quote=False) if "&" not in t["name"] else t["name"]}</a>'
                    for t in md.toc_tokens)
    return f"""<!DOCTYPE html>
<!-- Generated from README.md by docs/build_docs.py - do not edit. -->
<html lang="de">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Denn's Hub – Anleitung</title>
  <meta name="description" content="Anleitung zu Denn's Hub: Image flashen, installieren, Proxmox, Home Assistant, Apps und Editor.">
  <link rel="icon" href="logo.webp">
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <header class="top">
    <a class="brand" href="index.html"><img src="logo.webp" alt="" width="40" height="40"><span><b>DENN'S</b> HUB</span></a>
    <nav>
      <a href="index.html#bilder">Bilder</a>
      <a href="index.html#funktionen">Funktionen</a>
      <a href="index.html#download">Download</a>
      <a href="anleitung.html">Anleitung</a>
      <a href="{REPO}">GitHub</a>
    </nav>
  </header>
  <main class="docs">
    <section>
      <p class="tag">ANLEITUNG</p>
      <h1>So richtest du <span class="grad">Denn's Hub</span> ein.</h1>
      <div class="toc">{index}</div>
{cards}
    </section>
  </main>
  <footer>
    <p>© 2026 Cooper81 · <a href="{REPO}/blob/main/LICENSE">MIT-Lizenz</a> · <a href="{REPO}">GitHub</a></p>
  </footer>
</body>
</html>
"""


if __name__ == "__main__":
    out = ROOT / "site" / "anleitung.html"
    out.write_text(build(), encoding="utf-8", newline="\n")
    print(f"{out} geschrieben")
