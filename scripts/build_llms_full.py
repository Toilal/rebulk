"""Write llms-full.txt: every page of the docs site, in nav order, as plain Markdown."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import tomllib

FRONT_MATTER = re.compile(r"\A---\n.*?\n---\n+", re.DOTALL)


def nav_pages(nav: list[dict[str, str]]) -> list[str]:
    return [page for entry in nav for page in entry.values()]


def build(config_path: Path) -> Path:
    project = tomllib.loads(config_path.read_text(encoding="utf-8"))["project"]
    root = config_path.parent
    docs_dir = root / str(project.get("docs_dir", "docs"))
    site_dir = root / str(project.get("site_dir", "site"))
    site_url = project["site_url"]

    sections = [f"# {project['site_name']}\n\n> {project['site_description']}\n"]
    for page in nav_pages(project["nav"]):
        markdown = FRONT_MATTER.sub("", (docs_dir / page).read_text(encoding="utf-8"))
        url = site_url + ("" if page == "index.md" else page.removesuffix(".md") + "/")
        sections.append(f"<!-- Source: {url} -->\n\n{markdown.strip()}\n")

    output = site_dir / "llms-full.txt"
    output.write_text("\n---\n\n".join(sections), encoding="utf-8")
    return output


if __name__ == "__main__":
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else "zensical.toml")))
