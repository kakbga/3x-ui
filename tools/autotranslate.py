#!/usr/bin/env python3
"""Fill untranslated messages of the Chinese copies with DeepL.

Runs after `tools/localize-shell-scripts.py` in the sync workflow:

  1. regenerate the copies with the legacy dictionaries + EXTRA_TRANSLATIONS;
  2. scan both copies for user-facing English sentences that are still left;
  3. send only those (never code) to the DeepL API, with shell placeholders
     masked out; a translation that loses a placeholder is discarded;
  4. store the results in tools/auto-translations.json and regenerate again,
     so the generator applies them as the third translation layer.

Nothing here can break the sync: a missing DEEPL_API_KEY, a network error or
an API quota problem only prints a warning and leaves the text English.
Results are cached, so the same sentence is never translated twice.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

TOOL_DIR = Path(__file__).resolve().parent
ROOT = TOOL_DIR.parent
CACHE_PATH = TOOL_DIR / "auto-translations.json"
GENERATOR = TOOL_DIR / "localize-shell-scripts.py"
COPIES = ("x-ui-cn.sh", "install-cn.sh")

CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")
PLACEHOLDER_RE = re.compile(
    r"\$\{[^{}]*\}|\$\([^()]*\)|\$[A-Za-z_][A-Za-z0-9_]*|\$[0-9]+|%[-#0-9.]*[sdq]|\\[nt]"
)
TOKEN_RE = re.compile(r"⟦\s*(\d+)\s*⟧")
DISPLAY_LINE_RE = re.compile(r"(?:^|\s)(?:echo|printf|read\s+-[A-Za-z]*p[A-Za-z]*|LOG[IWED]|confirm)\b")
QUOTED_RE = re.compile(r'"((?:\\.|[^"\\])*)"')
PROMPT_CALL_RE = re.compile(r"^\s*prompt_or_default\s+")

COMMAND_PREFIXES = (
    "ssh ",
    "scp ",
    "http://",
    "https://",
    "docker ",
    "bash ",
    "curl ",
    "wget ",
    "psql ",
    "PGPASSWORD=",
    "systemctl ",
    "journalctl ",
    "apt ",
    "apt-get ",
    "apk ",
    "dnf ",
    "yum ",
    "rm ",
    "mv ",
    "cp ",
    "chmod ",
    "chown ",
    "mkdir ",
    "tar ",
    "unzip ",
    "ln ",
    "./",
    "/usr",
    "/etc",
    "/var",
    "/root",
)

IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*\s*=")


def looks_like_message(fragment: str) -> bool:
    """Heuristic filter: prose a user can read, not shell code or config."""
    if CJK_RE.search(fragment):
        return False
    text = PLACEHOLDER_RE.sub(" ", fragment).strip()
    if len(text) < 15:
        return False
    if "://" in text:
        return False
    if text.startswith("#") or text.startswith(COMMAND_PREFIXES):
        return False
    if text.startswith("-A ") or text.startswith("-I ") or text.startswith("host "):
        return False
    if "$" in text:  # an unmasked expansion / shell code leaked into prose
        return False
    if ASSIGN_RE.match(text) or " = " in text:
        return False
    if IPV4_RE.search(text) or "::" in text or "/128" in text or "/32" in text:
        return False
    if "sleep " in text or "; echo" in text or "printf '" in text:
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'’-]{1,}", text)
    if len(words) < 3:
        return False
    if not any(ch.islower() for ch in text):
        return False
    return True


def looks_like_prompt(fragment: str) -> bool:
    """Prompt text passed to prompt_or_default (a bit shorter than messages)."""
    if CJK_RE.search(fragment):
        return False
    text = PLACEHOLDER_RE.sub(" ", fragment).strip()
    if len(text) < 8 or "://" in text:
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'’-]{1,}", text)
    return len(words) >= 2 and any(ch.islower() for ch in text)


MENU_ENTRY_RE = re.compile(r"^[│|]\s*\$\{green\}(\d+)\.\$\{plain\}\s+(.+?)\s*[│|]\s*$")


def collect_menu_labels(text: str) -> list[str]:
    """English labels of show_menu() entries that are still untranslated.

    Menu lines are plain text inside the show_menu echo block, so the normal
    echo/LOG scanner never sees them. They are translated through
    auto-translations.json exactly like the manual MENU_LABELS entries.
    """
    start = re.search(r"(?m)^show_menu\(\) \{\n", text)
    if not start:
        return []
    end = text.find("\n}\n", start.end())
    block = text[start.end() : end if end >= 0 else len(text)]
    labels: list[str] = []
    for line in block.splitlines():
        match = MENU_ENTRY_RE.match(line.strip())
        if not match:
            continue
        label = match.group(2).strip()
        if not label or CJK_RE.search(label) or not re.search(r"[A-Za-z]{2,}", label):
            continue
        if label not in labels:
            labels.append(label)
    return labels


def collect_candidates(text: str) -> list[str]:
    found: list[str] = []
    for line in text.splitlines():
        if CJK_RE.search(line):
            continue
        if line.lstrip().startswith("#"):
            continue
        if PROMPT_CALL_RE.match(line):
            for match in QUOTED_RE.finditer(line):
                fragment = match.group(1)
                if looks_like_prompt(fragment) and fragment not in found:
                    found.append(fragment)
        if re.search(r"\bgrep\b", line):
            continue  # search patterns, not messages
        if not DISPLAY_LINE_RE.search(line):
            continue
        for match in QUOTED_RE.finditer(line):
            fragment = match.group(1)
            if looks_like_message(fragment) and fragment not in found:
                found.append(fragment)
    for label in collect_menu_labels(text):
        if label not in found:
            found.append(label)
    return found


def mask_placeholders(text: str) -> tuple[str, list[str]]:
    tokens: list[str] = []

    def replace(match: re.Match[str]) -> str:
        tokens.append(match.group(0))
        return f"⟦{len(tokens) - 1}⟧"

    return PLACEHOLDER_RE.sub(replace, text), tokens


def unmask_placeholders(text: str, tokens: list[str]) -> str | None:
    """Restore masked placeholders; return None when any token was damaged."""
    found = [int(value) for value in TOKEN_RE.findall(text)]
    if sorted(found) != list(range(len(tokens))):
        return None
    restored = TOKEN_RE.sub(lambda match: tokens[int(match.group(1))], text)
    if "⟦" in restored or "⟧" in restored:
        return None
    return restored


def deepl_request(texts: list[str], key: str) -> list[str]:
    url = os.environ.get("DEEPL_API_URL", "").strip()
    if not url:
        url = (
            "https://api-free.deepl.com/v2/translate"
            if key.endswith(":fx")
            else "https://api.deepl.com/v2/translate"
        )
    payload = json.dumps(
        {"text": texts, "source_lang": "EN", "target_lang": "ZH-HANS", "preserve_formatting": True}
    ).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Authorization": "DeepL-Auth-Key " + key,
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))
    translations = [item.get("text", "") for item in data.get("translations", [])]
    if len(translations) != len(texts):
        raise RuntimeError("DeepL returned a different number of translations than texts")
    return translations


def translate_fragments(fragments: list[str], key: str) -> dict[str, str]:
    result: dict[str, str] = {}
    batch_size = 25
    for start in range(0, len(fragments), batch_size):
        batch = fragments[start : start + batch_size]
        masked: list[str] = []
        all_tokens: list[list[str]] = []
        for fragment in batch:
            text, tokens = mask_placeholders(fragment)
            masked.append(text)
            all_tokens.append(tokens)
        try:
            translations = deepl_request(masked, key)
        except Exception as error:  # keep translations from earlier batches
            print(f"::warning::DeepL request failed: {error}")
            break
        for fragment, tokens, translated in zip(batch, all_tokens, translations):
            restored = unmask_placeholders(translated, tokens)
            if restored is None:
                print(f"::warning::DeepL dropped a placeholder in {fragment[:70]!r}; skipped")
                continue
            if sorted(PLACEHOLDER_RE.findall(restored)) != sorted(PLACEHOLDER_RE.findall(fragment)):
                print(f"::warning::DeepL changed placeholders in {fragment[:70]!r}; skipped")
                continue
            if restored.count('"') != fragment.count('"') or restored.count("`") != fragment.count("`"):
                print(f"::warning::DeepL added quotes in {fragment[:70]!r}; skipped")
                continue
            if restored.count("$") != fragment.count("$") or restored.count("\\") != fragment.count("\\"):
                print(f"::warning::DeepL added shell characters in {fragment[:70]!r}; skipped")
                continue
            if fragment.endswith(" ") and not restored.endswith(" "):
                restored += " "
            if restored.strip() == fragment.strip():
                # DeepL returned the source unchanged (a command, a proper
                # noun...). It is not a translation, so do not cache it.
                continue
            if restored.strip():
                result[fragment] = restored
    return result


def load_cache() -> dict[str, str]:
    if not CACHE_PATH.is_file():
        return {}
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items() if isinstance(value, str)}


def save_cache(cache: dict[str, str]) -> None:
    CACHE_PATH.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def run_generator() -> None:
    subprocess.run(
        [sys.executable, str(GENERATOR), str(ROOT), str(ROOT)],
        check=True,
        cwd=ROOT,
    )


def main() -> int:
    run_generator()

    candidates: list[str] = []
    for name in COPIES:
        text = (ROOT / name).read_text(encoding="utf-8")
        for fragment in collect_candidates(text):
            if fragment not in candidates:
                candidates.append(fragment)

    cache = load_cache()
    pending = [fragment for fragment in candidates if fragment not in cache]
    print(f"auto-translate: {len(candidates)} untranslated message(s), {len(pending)} new")
    if not pending:
        return 0

    key = os.environ.get("DEEPL_API_KEY", "").strip()
    if not key:
        print("DEEPL_API_KEY is not set; skipping DeepL translation")
        return 0

    try:
        translated = translate_fragments(pending, key)
    except Exception as error:  # network/API problems must never fail the sync
        print(f"::warning::DeepL translation failed: {error}")
        return 0

    if translated:
        cache.update(translated)
        save_cache(cache)
        run_generator()
    print(f"auto-translate: stored {len(translated)} translation(s) in {CACHE_PATH.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
