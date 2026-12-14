"""T-HARD: Anti-hardcoding audit across skills/starfall-review/scripts/starfall/."""

from __future__ import annotations

from pathlib import Path
import re

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Employee ID", re.compile(r"\bSTF\d{3}\b")),
    ("Grant ID", re.compile(r"\bSF-G[\w-]+\b")),
    ("City", re.compile(r"\b(?:Mexico City|Austin|Los Angeles|Seattle)\b")),
    ("Country", re.compile(r"\b(?:Mexico|United States)\b")),
    ("Game Team", re.compile(r"\b(?:Neon Siege|Moonbound|Mythic Harbor)\b")),
    ("Job Family", re.compile(r"\b(?:Engineering|Game Design|Production)\b")),
    ("Reference Figure", re.compile(r"\b(?:374,?768\.74|1,?940,?551\.36|294,?745\.14|80,?023\.58|160,?008|86,?730|42,?440)\b")),
    ("Hardcoded Plan Year", re.compile(r"\b2027\b")),
    ("Hardcoded Source Filename", re.compile(r"0[1-6]_Starfall_")),
]


def test_t_hard_no_hardcoding_in_production_package(repo_root: Path) -> None:
    """Scan every .py file in scripts/starfall/ and fail on any domain literal."""
    pkg_dir = repo_root / "skills" / "starfall-review" / "scripts" / "starfall"
    py_files = sorted(pkg_dir.rglob("*.py"))
    assert py_files, "Expected Python modules in starfall package"

    violations: list[str] = []
    for path in py_files:
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for label, pattern in FORBIDDEN_PATTERNS:
                m = pattern.search(line)
                if m:
                    violations.append(
                        f"{path.relative_to(repo_root)}:{lineno} [{label}] matched '{m.group(0)}'"
                    )

    assert not violations, "Hardcoding violations found:\n" + "\n".join(violations)
