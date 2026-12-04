#!/usr/bin/env python3
"""Translate only the display block of x-ui.sh's interactive menu.

Why only that block: 3x-ui's own Go suite extracts individual functions out of
`install.sh`, `update.sh` and `x-ui.sh` and asserts on the English messages they
print ("Unable to read webBasePath", "Database migration failed", "Operation
canceled", ...). Translating those messages is what made
`scripts_base_path_test.go`, `scripts_menu_base_path_test.go` and
`scripts_fail2ban_test.go` fail.

The fork therefore no longer localizes the official scripts: `install.sh` and
`update.sh` stay byte-for-byte upstream (`apply-local-overrides.py` only rewires
repository URLs), and this tool rewrites nothing but the `echo -e "..."` block
that renders the menu inside `show_menu()`. Every prompt, message and
control-flow line outside that block keeps upstream's English wording, so the
Go tests keep matching. A fully Chinese experience is provided by the separate
wrappers `install-cn.sh` and `x-ui-cn.sh`, which never edit the official
scripts.

Usage:
    localize-shell-scripts.py [--check] [--strict] [SOURCE_DIR] [OUTPUT_DIR]

SOURCE_DIR defaults to the current directory, OUTPUT_DIR to SOURCE_DIR. The
only file read and written is `x-ui.sh`; it is rewritten in place when no
OUTPUT_DIR is given.

`--check` verifies that the menu is localized without writing anything.
`--strict` exits 1 when the block cannot be located instead of leaving the file
untouched (the sync workflow runs without --strict so an upstream refactor
never blocks the automated sync; `tools/verify-shell-scripts.py` still warns).
"""

from __future__ import annotations

import argparse
import re
import sys
import unicodedata
from pathlib import Path


# Menu header shown above the numbered entries.
MENU_HEADER = "3X-UI 面板管理脚本"

# Upstream label -> Chinese label. Unknown labels are kept verbatim so an
# upstream menu change degrades to one untranslated line instead of an error.
MENU_LABELS = {
    "Exit Script": "退出脚本",
    "Install": "安装面板",
    "Update": "更新面板",
    "Update to Dev Channel (latest commit)": "更新到开发版（最新提交）",
    "Update Menu": "更新管理脚本",
    "Legacy Version": "安装 / 切换历史版本",
    "Uninstall": "卸载面板",
    "Reset Username & Password": "重置用户名和密码",
    "Reset Web Base Path": "重置面板访问路径",
    "Reset Settings": "重置面板设置",
    "Change Port": "修改面板端口",
    "View Current Settings": "查看当前设置",
    "Start": "启动面板",
    "Stop": "停止面板",
    "Restart": "重启面板",
    "Restart Xray": "重启 Xray",
    "Check Status": "查看运行状态",
    "Logs Management": "日志管理",
    "Enable Autostart": "启用开机自启",
    "Disable Autostart": "禁用开机自启",
    "SSL Certificate Management": "SSL 证书管理",
    "Cloudflare SSL Certificate": "Cloudflare SSL 证书",
    "IP Limit Management": "IP 限制（Fail2ban）管理",
    "Firewall Management": "防火墙管理",
    "SSH Port Forwarding Management": "SSH 端口转发管理",
    "PostgreSQL Management": "PostgreSQL 管理",
    "Enable BBR": "启用 BBR",
    "Update Geo Files": "更新 Geo Data 文件",
    "Speedtest by Ookla": "Ookla 网络测速",
    "Librespeed": "LibreSpeed 网络测速",
}

# CJK used to decide whether a menu block is already translated.
CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

BOX_BORDER_RE = re.compile(r"^[╔╚]─+[╗╝]$")
BOX_SEPARATOR_RE = re.compile(r"^[│|]─+[│|]$")
ENTRY_RE = re.compile(r"^([│|])\s*\$\{green\}(\d+)\.\$\{plain\}\s+(.*?)\s*([│|])$")
HEADER_RE = re.compile(r"^([│|])\s*\$\{green\}(.+?)\$\{plain\}\s*([│|])$")
SELECTION_RE = re.compile(
    r'(?m)^(?P<prefix>[ \t]*(?:echo && )?read -rp )'
    r'"Please enter your selection \[0-(?P<max>\d+)\]: "(?P<rest>.*)$'
)


def display_width(text: str) -> int:
    """Terminal columns used by `text`; CJK glyphs are double width."""
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def box_width(block: str) -> int:
    """Width of the menu box, read from its top/bottom border."""
    for line in block.split("\n"):
        if BOX_BORDER_RE.match(line):
            return display_width(line)
    return 0


def entry_line(lead: str, number: str, label: str, border: str, width: int) -> str:
    # ${green}/${plain} are zero-width after expansion, so pad to the width the
    # terminal actually shows: border + two spaces + "N. " + label + border.
    rendered = f"{lead}  {number}. {label}"
    pad = width - display_width(rendered) - 1 if width else 1
    return f"{lead}  ${{green}}{number}.${{plain}} {label}{' ' * max(1, pad)}{border}"


def header_line(lead: str, label: str, border: str, width: int) -> str:
    rendered = f"{lead}  {label}"
    pad = width - display_width(rendered) - 1 if width else 1
    return f"{lead}  ${{green}}{label}${{plain}}{' ' * max(1, pad)}{border}"


def localize_block(block: str, width: int) -> tuple[str, list[int], int]:
    """Rewrite the menu lines; return (block, entry numbers, label count)."""
    lines = block.split("\n")
    numbers: list[int] = []
    translated = 0
    output: list[str] = []
    for line in lines:
        entry = ENTRY_RE.match(line)
        if entry:
            lead, number, label, border = entry.groups()
            label = label.strip()
            # Entries are re-padded so the right border stays aligned even
            # though Chinese glyphs occupy two terminal columns each.
            chinese = MENU_LABELS.get(label, label)
            translated += 1
            numbers.append(int(number))
            output.append(entry_line(lead, number, chinese, border, width))
            continue
        header = HEADER_RE.match(line)
        if header:
            lead, _label, border = header.groups()
            output.append(header_line(lead, MENU_HEADER, border, width))
            continue
        # Box borders, separators and blank lines are copied verbatim.
        output.append(line)
    return "\n".join(output), numbers, translated


def localize(text: str) -> tuple[str | None, str, int]:
    """Return (localized text or None, message, menu entry count)."""
    function = re.search(r"(?m)^show_menu\(\) \{\n", text)
    if not function:
        return None, "could not locate show_menu() in x-ui.sh", 0
    body_end = text.find("\n}\n", function.end())
    if body_end < 0:
        return None, "could not locate the closing brace of show_menu()", 0
    body = text[function.end() : body_end]

    opening = re.search(r'(?m)^([ \t]*)echo -e "\n', body)
    if not opening:
        return None, "could not locate the menu echo block in show_menu()", 0
    block_start = opening.end()
    closing = re.search(r'(?m)^"\s*$', body[block_start:])
    if not closing:
        return None, "could not locate the end of the menu echo block", 0
    block_end = block_start + closing.start()
    block = body[block_start:block_end]

    width = box_width(block)
    new_block, numbers, translated = localize_block(block, width)
    if not numbers:
        return None, "no numbered menu entries found in show_menu()", 0

    new_body = body[:block_start] + new_block + body[block_end:]

    # The selection prompt is display-only too, and its upper bound follows the
    # menu. It is only rewritten when the menu itself was localized.
    prompt = SELECTION_RE.search(new_body)
    if prompt:
        upper = max(numbers)
        replacement = f'{prompt.group("prefix")}"请输入选项 [0-{upper}]: "{prompt.group("rest")}'
        new_body = new_body[: prompt.start()] + replacement + new_body[prompt.end() :]

    message = f"localized {translated} menu entries (0-{max(numbers)})"
    return text[: function.end()] + new_body + text[body_end:], message, translated


def menu_is_localized(text: str) -> bool:
    function = re.search(r"(?m)^show_menu\(\) \{\n", text)
    if not function:
        return False
    body_end = text.find("\n}\n", function.end())
    if body_end < 0:
        return False
    return bool(CJK_RE.search(text[function.end() : body_end]))


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Localize only the display block of x-ui.sh's menu.",
    )
    parser.add_argument("--check", action="store_true", help="verify without writing")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 when the menu block cannot be located",
    )
    parser.add_argument("source_dir", nargs="?", default=".")
    parser.add_argument("output_dir", nargs="?")
    args = parser.parse_args()

    source_dir = Path(args.source_dir)
    output_dir = Path(args.output_dir) if args.output_dir else source_dir
    source = source_dir / "x-ui.sh"
    if not source.is_file():
        print(f"error: {source} not found", file=sys.stderr)
        return 2

    text = source.read_text(encoding="utf-8")

    if args.check:
        if menu_is_localized(text):
            print("x-ui.sh: menu is localized")
            return 0
        print("x-ui.sh: menu is NOT localized", file=sys.stderr)
        return 1

    localized, message, _count = localize(text)
    if localized is None:
        # Never fail the upstream sync over a layout change: report it through a
        # GitHub Actions annotation (and tools/verify-shell-scripts.py) instead.
        print(f"::warning file=x-ui.sh::{message}; leaving the script untouched")
        if output_dir != source_dir:
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "x-ui.sh").write_text(text, encoding="utf-8", newline="\n")
        return 1 if args.strict else 0

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "x-ui.sh").write_text(localized, encoding="utf-8", newline="\n")
    print(f"x-ui.sh: {message}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
