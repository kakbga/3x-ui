#!/usr/bin/env python3
"""Guard the fork's shell-script contract with 3x-ui's own CI.

Upstream's Go suite extracts individual functions out of `install.sh`,
`update.sh` and `x-ui.sh` and asserts on the English text they print. A single
translated message makes `go test ./...` fail, so this tool fails fast when the
contract is broken before the sync workflow commits anything:

  * `install.sh` and `update.sh` must contain no CJK at all;
  * `x-ui.sh` may contain CJK only inside `show_menu()`;
  * every English anchor the Go tests match must still be present;
  * the Chinese wrappers must exist, be Chinese and point at this fork.

Exit status: 0 = contract intact (warnings allowed), 1 = contract broken.
Run from the repository root: `python3 tools/verify-shell-scripts.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

# CJK ideographs, CJK punctuation and full-width forms. Box-drawing characters
# (─ │ ╔ ╚) and symbols such as ⚠ ✓ are intentionally not included.
CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

# Strings the upstream Go tests match. Losing one of these breaks
# scripts_base_path_test.go, scripts_menu_base_path_test.go or
# scripts_fail2ban_test.go, so they are treated as hard requirements.
REQUIRED_ANCHORS = {
    "install.sh": (
        "config_after_install() {",
        "install_x-ui() {",
        "is_port_in_use() {",
        "normalize_panel_port() {",
        "select_panel_port() {",
        "gen_random_string() {",
        "Unable to read webBasePath",
        "Database migration failed",
        "Failed to fetch x-ui version",
        "Failed to configure panel settings; installation aborted.",
        'min_version="1.0.0"',
    ),
    "update.sh": (
        "_fail() {",
        "update_x-ui() {",
        "config_after_update() {",
        "_install_xui_service_unit() {",
        "Database migration failed",
        "Failed to fetch x-ui version",
    ),
    "x-ui.sh": (
        "show_menu() {",
        "normalize_menu_webbasepath() {",
        "confirm_menu_webbasepath() {",
        "read_menu_webbasepath() {",
        "reset_webbasepath() {",
        "Operation canceled",
        "Please answer yes or no",
        "Invalid selection",
        "No change is necessary",
        "Invalid Web Base Path",
        "updated successfully",
        "Failed to update",
        "Could not verify",
    ),
}

# Scripts that must stay byte-for-byte upstream apart from URL rewiring.
ENGLISH_ONLY = ("install.sh", "update.sh")

WRAPPERS = ("install-cn.sh", "x-ui-cn.sh")

errors: list[str] = []
warnings: list[str] = []


def error(message: str, *, path: str | None = None) -> None:
    errors.append(message)
    if path:
        print(f"::error file={path}::{message}")
    else:
        print(f"error: {message}", file=sys.stderr)


def warn(message: str, *, path: str | None = None) -> None:
    warnings.append(message)
    if path:
        print(f"::warning file={path}::{message}")
    else:
        print(f"warning: {message}", file=sys.stderr)


def cjk_lines(text: str) -> list[tuple[int, str]]:
    hits = []
    for number, line in enumerate(text.splitlines(), start=1):
        if CJK_RE.search(line):
            hits.append((number, line.strip()))
    return hits


def show_menu_span(text: str) -> tuple[int, int] | None:
    function = re.search(r"(?m)^show_menu\(\) \{\n", text)
    if not function:
        return None
    body_end = text.find("\n}\n", function.end())
    if body_end < 0:
        return None
    return function.end(), body_end


def check_english_only(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        error(f"{name} is missing", path=name)
        return
    hits = cjk_lines(path.read_text(encoding="utf-8"))
    for number, line in hits[:5]:
        error(f"{name}:{number}: non-English text must not be added to the official script: {line!r}", path=name)


def check_menu_only(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        error(f"{name} is missing", path=name)
        return
    text = path.read_text(encoding="utf-8")
    span = show_menu_span(text)
    if span is None:
        error(f"{name}: show_menu() could not be located", path=name)
        return
    start, end = span
    menu = text[start:end]
    for number, line in cjk_lines(text[:start] + "\n" * menu.count("\n") + text[end:]):
        error(
            f"{name}:{number}: non-English text outside show_menu(): {line!r}",
            path=name,
        )
    if not CJK_RE.search(menu):
        warn(
            f"{name}: show_menu() is not localized (upstream menu layout changed?); "
            "the Chinese menu will be missing",
            path=name,
        )


def script_test_sources() -> str:
    """All Go test sources, used to tell a stale anchor from a lost contract."""
    return "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(ROOT.glob("*_test.go"))
    )


def check_anchors(name: str, tests: str) -> None:
    path = ROOT / name
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    for anchor in REQUIRED_ANCHORS.get(name, ()):
        if anchor in text:
            continue
        # Structural anchors (function definitions) must always exist. Message
        # anchors are a hard error only while the Go tests still assert on
        # them; if upstream rewrote the script *and* its tests together, the
        # entry is stale and a warning is enough.
        if anchor.endswith("() {") or anchor in tests:
            error(
                f"{name}: required upstream text is missing, upstream CI will fail on it: {anchor!r}",
                path=name,
            )
        else:
            warn(
                f"{name}: anchor {anchor!r} is gone (upstream changed it and its tests; "
                "review REQUIRED_ANCHORS in tools/verify-shell-scripts.py)",
                path=name,
            )


def check_urls(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    if "MHSanaei/3x-ui" in text:
        error(f"{name}: still points at the upstream repository", path=name)
    if "kakbga/3x-ui" not in text:
        warn(f"{name}: no reference to this fork's repository", path=name)


def check_wrappers() -> None:
    for name in WRAPPERS:
        path = ROOT / name
        if not path.is_file():
            error(f"{name} is missing", path=name)
            continue
        text = path.read_text(encoding="utf-8")
        if not text.startswith("#!"):
            error(f"{name}: missing shebang", path=name)
        if not CJK_RE.search(text):
            error(f"{name}: expected Chinese user-facing text", path=name)
        if "MHSanaei/3x-ui" in text:
            error(f"{name}: must download from this fork, not upstream", path=name)
        if "kakbga/3x-ui" not in text:
            warn(f"{name}: no reference to this fork's repository", path=name)


def main() -> int:
    for name in ENGLISH_ONLY:
        check_english_only(name)
    check_menu_only("x-ui.sh")
    tests = script_test_sources()
    for name in (*ENGLISH_ONLY, "x-ui.sh"):
        check_anchors(name, tests)
        check_urls(name)
    check_wrappers()

    if errors:
        print()
        print(f"FAILED: {len(errors)} shell-script contract violation(s)", file=sys.stderr)
        return 1
    if warnings:
        print()
        print(f"ok with {len(warnings)} warning(s)")
    else:
        print("ok: official scripts keep their English test contract; wrappers are in place")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
