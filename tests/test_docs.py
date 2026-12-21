import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_readme_is_short_for_users():
    """The users are 40 to 60 years old: the README is one short page. The details are in docs/."""
    assert len((ROOT / "README.md").read_text(encoding="utf-8").splitlines()) <= 60


def test_local_links_in_the_docs_go_to_real_files():
    for page in (ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))):
        for target in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", page.read_text(encoding="utf-8")):
            if "://" not in target:
                assert (page.parent / target).exists(), f"{page.name}: {target}"
