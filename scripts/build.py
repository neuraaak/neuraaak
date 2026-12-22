#!/usr/bin/env python3
"""Draw the SVG images of the profile README, in dark and light variants.

    python3 scripts/build.py            # fetch the GitHub API, then draw
    python3 scripts/build.py --offline  # redraw from data/repos.json

Standard library only. Texts are drawn as outlines (data/glyphs.json), so the
images look the same everywhere without loading a font.
"""

from __future__ import annotations

import json
import math
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ASSETS = ROOT / "assets"

WIDTH = 840
CARD_WIDTH, CARD_HEIGHT = 408, 212
CARD_MARGIN = 6  # transparent, separates the rows of cards
HEADING_WIDTH = 420  # half the page, so that titles stay readable on a phone

THEMES = {
    "dark": {
        "bg": "#1b1d19", "surface": "#23251f", "rule": "#3b3d34", "text": "#d8d6cc",
        "muted": "#a3a399", "accent": "#b8de2c", "accent_text": "#b8de2c",
        "ink": "#1b1d19", "dot": "#ecebe4", "dot_opacity": ".16",
    },
    "light": {
        "bg": "#f6f5ee", "surface": "#fdfcf7", "rule": "#d3d1c4", "text": "#1b1d19",
        "muted": "#5f6157", "accent": "#b8de2c", "accent_text": "#55690b",
        "ink": "#1b1d19", "dot": "#1b1d19", "dot_opacity": ".16",
    },
}

# Orbits of the header: (maximum age in days, radius, label, seconds per turn).
ORBITS = [(1, 44, "24h", 70), (7, 76, "7d", 110), (30, 108, "30d", 160), (math.inf, 140, "older", 220)]


def load(name: str):
    return json.loads((DATA / name).read_text(encoding="utf-8"))


GLYPHS = load("glyphs.json")
ICONS = load("icons.json")


# --- GitHub --------------------------------------------------------------


def api(path: str):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-readme"}
    if token := os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(f"https://api.github.com/{path}", headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response)


def latest_release(login: str, repo: str) -> str | None:
    try:
        return api(f"repos/{login}/{repo}/releases/latest")["tag_name"]
    except urllib.error.HTTPError as error:
        if error.code == 404:  # normal answer for a repository without release
            return None
        raise


def fetch_repos(login: str) -> list[dict]:
    """Public repositories, without forks, archives and this repository."""
    repos = [
        {
            "name": repo["name"],
            "description": repo["description"] or "",
            "language": repo["language"],
            "pushed_at": repo["pushed_at"],
            "release": latest_release(login, repo["name"]),
        }
        for repo in api(f"users/{login}/repos?per_page=100&sort=pushed")
        if not (repo["fork"] or repo["archived"] or repo["private"])
        and repo["name"].lower() != login.lower()
    ]
    if not repos:
        sys.exit("GitHub returned no repository: images left unchanged.")
    return repos


# --- Drawing -------------------------------------------------------------


class Canvas:
    """SVG document in which every glyph is defined once, then reused."""

    def __init__(self, width: int, height: int, theme: str, title: str):
        self.width, self.height, self.title = width, height, title
        self.color = THEMES[theme]
        self.glyphs: dict[tuple[str, str], str] = {}
        self.body: list[str] = []
        self.defs: list[str] = []
        self.style = ""

    def add(self, markup: str) -> None:
        self.body.append(markup)

    def text(self, x, y, content, size, font="body", fill="text", tracking=0.0, anchor="start") -> float:
        """Draw one line and return the x coordinate where it ends."""
        width = measure(content, size, font, tracking)
        x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
        scale, pen, uses = size / 1000, 0.0, []
        for char in content:
            char = char if char in GLYPHS[font] else "?"
            advance, path = GLYPHS[font][char]
            if path:
                ref = self.glyphs.setdefault((font, char), f"g{len(self.glyphs)}")
                uses.append(f'<use href="#{ref}" x="{pen:.0f}"/>')
            pen += advance + tracking * 1000
        self.add(
            f'<g fill="{self.color.get(fill, fill)}" transform="translate({x:.1f} {y:.1f}) '
            f'scale({scale:.4f})">{"".join(uses)}</g>'
        )
        return x + width

    def icon(self, name: str, x: float, y: float, size: float, fill="muted") -> None:
        if path := ICONS.get(name.lower()):
            self.add(
                f'<path fill="{self.color[fill]}" transform="translate({x} {y}) scale({size / 24:.4f})" d="{path}"/>'
            )

    def panel(self, x, y, width, height, radius=16, fill="surface", stroke="rule") -> None:
        self.add(
            f'<rect x="{x + .5}" y="{y + .5}" width="{width - 1}" height="{height - 1}" rx="{radius}" '
            f'fill="{self.color[fill]}" stroke="{self.color[stroke]}"/>'
        )

    def dots(self, cx: str, cy: str, radius: str, fill="dot", opacity=None) -> None:
        """Dot grid fading out from a focal point, as on neuraaak.fr."""
        opacity = opacity or self.color["dot_opacity"]
        self.defs.append(
            '<pattern id="p" width="20" height="20" patternUnits="userSpaceOnUse">'
            f'<circle cx="2" cy="2" r="1.1" fill="{self.color[fill]}" fill-opacity="{opacity}"/></pattern>'
            f'<radialGradient id="f" cx="{cx}" cy="{cy}" r="{radius}"><stop offset=".2" stop-color="#fff"/>'
            '<stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'
            f'<mask id="m"><rect width="{self.width}" height="{self.height}" fill="url(#f)"/></mask>'
        )
        self.add(f'<rect x="1" y="1" width="{self.width - 2}" height="{self.height - 2}" rx="16" fill="url(#p)" mask="url(#m)"/>')

    def save(self, path: Path) -> None:
        glyphs = "".join(f'<path id="{ref}" d="{GLYPHS[f][c][1]}"/>' for (f, c), ref in self.glyphs.items())
        style = f"<style>{self.style}</style>" if self.style else ""
        path.write_text(
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.width} {self.height}" '
            f'width="{self.width}" height="{self.height}" role="img"><title>{escape(self.title)}</title>'
            f'{style}<defs>{glyphs}{"".join(self.defs)}</defs>{"".join(self.body)}</svg>\n',
            encoding="utf-8",
        )


def measure(content: str, size: float, font="body", tracking=0.0) -> float:
    table = GLYPHS[font]
    units = sum(table.get(char, table["?"])[0] + tracking * 1000 for char in content)
    return units * size / 1000


def wrap(content: str, size: float, width: float, max_lines: int) -> list[str]:
    lines = [""]
    for word in content.split():
        candidate = f"{lines[-1]} {word}".strip()
        if lines[-1] and measure(candidate, size) > width:
            lines.append(word)
        else:
            lines[-1] = candidate
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        while measure(lines[-1] + "…", size) > width:
            lines[-1] = lines[-1].rsplit(" ", 1)[0]
        lines[-1] = lines[-1].rstrip(" ,.;:") + "…"
    return lines


def parse_date(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


# --- Images --------------------------------------------------------------


def draw_hero(theme: str, profile: dict, repos: list[dict], now: datetime) -> Canvas:
    canvas = Canvas(WIDTH, 352, theme, f"Neuraaak — {profile['role']}")
    color = canvas.color
    canvas.style = (
        "@keyframes b{50%{opacity:0}}@keyframes r{to{transform:rotate(360deg)}}"
        ".c{animation:b 1.2s steps(1) infinite}.o{animation:r linear infinite}"
        "@media (prefers-reduced-motion:reduce){.c,.o{animation:none}}"
    )
    canvas.panel(0, 0, WIDTH, 352, fill="bg")
    canvas.dots("80%", "45%", "50%")

    canvas.text(40, 62, profile["role"].upper(), 15, "mono", "muted", .08)
    end = canvas.text(35, 190, "Neuraaak", 106, "display", tracking=-.045)
    canvas.add(f'<rect class="c" x="{end + 8:.1f}" y="180" width="42" height="11" fill="{color["accent"]}"/>')
    for index, line in enumerate(wrap(profile["tagline"], 22, 455, 3)):
        canvas.text(40, 244 + index * 30, line, 22)

    # Every public repository is a dot; the closer to the centre, the more
    # recent its last push.
    cx, cy = 678, 176
    groups: list[list[dict]] = [[] for _ in ORBITS]
    for repo in repos:
        age = (now - parse_date(repo["pushed_at"])).total_seconds() / 86400
        groups[next(i for i, orbit in enumerate(ORBITS) if age <= orbit[0])].append(repo)

    for index, (_, radius, label, _) in enumerate(ORBITS):
        dash = ' stroke-dasharray="3 5"' if index == len(ORBITS) - 1 else ""
        canvas.add(f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{color["rule"]}"{dash}/>')
        width = measure(label, 12, "mono")
        canvas.add(f'<rect x="{cx - width / 2 - 4:.1f}" y="{cy + radius - 8}" width="{width + 8:.1f}" height="16" fill="{color["bg"]}"/>')
        canvas.text(cx, cy + radius + 4, label, 12, "mono", "muted", anchor="middle")
    canvas.add(f'<g transform="translate({cx} {cy})">')
    canvas.add(f'<rect x="-7" y="-7" width="14" height="14" rx="3" fill="{color["text"]}"/>')
    for index, ((_, radius, _, seconds), group) in enumerate(zip(ORBITS, groups)):
        canvas.add(f'<g class="o" style="animation-duration:{seconds}s">')
        for position, _ in enumerate(sorted(group, key=lambda repo: repo["name"].lower())):
            angle = 2 * math.pi * position / len(group) + index * 1.1 + .4
            x, y = radius * math.cos(angle), radius * math.sin(angle)
            size, fill = [(7, "accent"), (6, "accent"), (5, "muted"), (4, "muted")][index]
            canvas.add(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{size}" fill="{color[fill]}" stroke="{color["bg"]}" stroke-width="2"/>')
        canvas.add("</g>")
    canvas.add("</g>")
    return canvas


def draw_heading(theme: str, number: str, title: str) -> Canvas:
    canvas = Canvas(HEADING_WIDTH, 48, theme, title)
    end = canvas.text(0, 34, number, 17, "mono", "accent_text")
    end = canvas.text(end + 14, 34, title, 30, "display", tracking=-.03)
    start = round(end + 20)
    ticks = "".join(f"M{x + .5} 31v{-9 if (x - start) % 60 == 0 else -5}" for x in range(start, HEADING_WIDTH, 12))
    canvas.add(f'<path d="{ticks}" stroke="{canvas.color["rule"]}"/>')
    return canvas


def draw_card(theme: str, repo: dict, kind: str) -> Canvas:
    canvas = Canvas(CARD_WIDTH, CARD_HEIGHT + 2 * CARD_MARGIN, theme, f"{repo['name']} — {repo['description']}")
    canvas.add(f'<g transform="translate(0 {CARD_MARGIN})">')
    canvas.panel(0, 0, CARD_WIDTH, CARD_HEIGHT)
    canvas.add(f'<circle cx="28" cy="33" r="4" fill="{canvas.color["accent"]}"/>')
    canvas.text(40, 38, kind, 14, "mono", "muted")
    if language := repo["language"]:
        start = CARD_WIDTH - 24 - measure(language, 14, "mono")
        canvas.text(start, 38, language, 14, "mono", "muted")
        canvas.icon(language, start - 23, 25, 16)
    canvas.text(23, 84, repo["name"], 31, "display", tracking=-.03)
    for index, line in enumerate(wrap(repo["description"], 16.5, CARD_WIDTH - 48, 3)):
        canvas.text(24, 114 + index * 22, line, 16.5, fill="muted")
    pushed = parse_date(repo["pushed_at"])
    canvas.text(24, 190, f"updated {pushed.day} {pushed:%b %Y}", 13, "mono", "muted")
    if repo["release"]:
        canvas.text(CARD_WIDTH - 24, 190, repo["release"], 13, "mono", "accent_text", anchor="end")
    canvas.add("</g>")
    return canvas


def draw_stack(theme: str, columns: list[dict]) -> Canvas:
    title = "; ".join(f"{c['title']}: {', '.join(label for _, label in c['items'])}" for c in columns)
    canvas = Canvas(WIDTH, 208, theme, title)
    gap = 16
    width = (WIDTH - gap * (len(columns) - 1)) / len(columns)
    for index, column in enumerate(columns):
        x = index * (width + gap)
        canvas.panel(x, 0, width, 208)
        canvas.text(x + 24, 38, column["title"], 14, "mono", "muted")
        for row, (icon, label) in enumerate(column["items"]):
            y = 88 + row * 42
            canvas.icon(icon, x + 24, y - 20, 23, "accent_text")
            canvas.text(x + 60, y, label, 27, "display", tracking=-.025)
    return canvas


def draw_contact(theme: str) -> Canvas:
    canvas = Canvas(WIDTH, 172, theme, "Let's build something? dev@neuraaak.fr")
    canvas.panel(0, 0, WIDTH, 172, fill="accent", stroke="accent")
    canvas.dots("100%", "50%", "60%", fill="ink", opacity=".28")
    canvas.text(37, 88, "Let’s build something?", 56, "display", "ink", -.04)
    canvas.text(40, 132, "dev@neuraaak.fr", 20, "mono", "ink")
    canvas.add(f'<path d="M762 104l36-36M770 68h28v28" fill="none" stroke="{canvas.color["ink"]}" stroke-width="5"/>')
    return canvas


def main() -> None:
    profile = load("profile.json")
    if "--offline" in sys.argv:
        repos = load("repos.json")
    else:
        repos = fetch_repos(profile["login"])
        (DATA / "repos.json").write_text(json.dumps(repos, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    now = datetime.now(timezone.utc)
    by_name = {repo["name"]: repo for repo in repos}
    ASSETS.mkdir(exist_ok=True)
    for theme in THEMES:
        images = {
            "hero": draw_hero(theme, profile, repos, now),
            "heading-projects": draw_heading(theme, "01 /", "Projects"),
            "heading-libraries": draw_heading(theme, "02 /", "The ez* libraries"),
            "heading-stack": draw_heading(theme, "03 /", "Stack"),
            "stack": draw_stack(theme, profile["stack"]),
            "contact": draw_contact(theme),
        }
        for item in profile["featured"]:
            if item["repo"] not in by_name:
                sys.exit(f"Featured repository not found among public ones: {item['repo']}")
            images[f"card-{item['repo'].lower()}"] = draw_card(theme, by_name[item["repo"]], item["kind"])
        for name, canvas in images.items():
            canvas.save(ASSETS / f"{name}-{theme}.svg")
    print(f"{len(repos)} repositories, images written to {ASSETS.relative_to(ROOT)}/")


if __name__ == "__main__":
    main()
