#!/usr/bin/env python3
"""Guard the fork's shell-script contract with 3x-ui's own CI.

Upstream's Go suite extracts individual functions out of `install.sh`,
`update.sh` and `x-ui.sh` and asserts on the English text they print. A single
translated message makes `go test ./...` fail, so this tool fails fast when the
contract is broken before the sync workflow commits anything:

  * `install.sh`, `update.sh` and `x-ui.sh` must contain no CJK at all;
  * `install-cn.sh` and `x-ui-cn.sh` must be the generated Chinese copies:
    each carries the generator marker and mirrors every function of its
    English source;
  * every English anchor the Go tests match must still be present;
  * all scripts must point at this fork, never at the upstream repository.

Exit status: 0 = contract intact (warnings allowed), 1 = contract broken.
Run from the repository root: `python3 tools/verify-shell-scripts.py`.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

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
ENGLISH_ONLY = ("install.sh", "update.sh", "x-ui.sh")

# (English source, generated full Chinese copy)
CN_PAIRS = (
    ("x-ui.sh", "x-ui-cn.sh"),
    ("install.sh", "install-cn.sh"),
)

CN_COPY_MARKER = "XUI_CN_GENERATED"

FUNC_RE = re.compile(r"(?m)^([A-Za-z_][A-Za-z0-9_]*)\(\) \{")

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


def check_english_only(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        error(f"{name} is missing", path=name)
        return
    for number, line in cjk_lines(path.read_text(encoding="utf-8"))[:5]:
        error(f"{name}:{number}: non-English text in the official script: {line!r}", path=name)


def script_test_sources() -> str:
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
                "review REQUIRED_ANCHORS)",
                path=name,
            )


def check_urls(name: str) -> None:
    path = ROOT / name
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    if "mhsanaei/3x-ui" in text.lower():
        error(f"{name}: still points at the upstream repository", path=name)
    if "kakbga/3x-ui" not in text:
        warn(f"{name}: no reference to this fork's repository", path=name)


def check_cn_copy(source_name: str, copy_name: str) -> None:
    source = ROOT / source_name
    copy = ROOT / copy_name
    if not copy.is_file():
        error(f"{copy_name} is missing", path=copy_name)
        return
    text = copy.read_text(encoding="utf-8")
    if CN_COPY_MARKER not in text:
        error(
            f"{copy_name} is not the generated copy (missing {CN_COPY_MARKER}); "
            "run tools/localize-shell-scripts.py",
            path=copy_name,
        )
    if not text.startswith("#!/bin/bash"):
        warn(f"{copy_name} does not start with the upstream bash shebang", path=copy_name)
    if not CJK_RE.search(text):
        error(f"{copy_name}: expected Chinese text", path=copy_name)
    if "mhsanaei/3x-ui" in text.lower():
        error(f"{copy_name}: must download from this fork, not upstream", path=copy_name)
    if not source.is_file():
        return
    original = source.read_text(encoding="utf-8")
    missing = sorted(set(FUNC_RE.findall(original)) - set(FUNC_RE.findall(text)))
    extra = sorted(set(FUNC_RE.findall(text)) - set(FUNC_RE.findall(original)))
    if missing:
        error(
            f"{copy_name} lost upstream functions (regenerate it): " + ", ".join(missing[:5]),
            path=copy_name,
        )
    if extra:
        error(
            f"{copy_name} defines functions {source_name} does not have: " + ", ".join(extra[:5]),
            path=copy_name,
        )
    if text.count("\n") < original.count("\n") * 0.9:
        error(f"{copy_name} is much shorter than {source_name}; the copy is incomplete", path=copy_name)


def main() -> int:
    for name in ENGLISH_ONLY:
        check_english_only(name)
    tests = script_test_sources()
    for name in ENGLISH_ONLY:
        check_anchors(name, tests)
        check_urls(name)
    for source_name, copy_name in CN_PAIRS:
        check_cn_copy(source_name, copy_name)

    if errors:
        print()
        print(f"FAILED: {len(errors)} shell-script contract violation(s)", file=sys.stderr)
        return 1
    if warnings:
        print()
        print(f"ok with {len(warnings)} warning(s)")
    else:
        print("ok: official scripts keep their English test contract; Chinese copies are in place")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
