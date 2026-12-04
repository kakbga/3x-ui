#!/usr/bin/env python3
"""Reapply this fork's repository, UI and release customizations after a sync.

Scope, deliberately narrow: this tool rewires *where* things come from and a few
UI/release details. It never translates or rewrites a message, prompt or
control-flow line in `install.sh` / `update.sh`. Upstream's Go regression suite
(`scripts_base_path_test.go`, `scripts_menu_base_path_test.go`,
`scripts_fail2ban_test.go`) extracts functions from those scripts and asserts on
their English output, so translating them breaks `go test ./...`. Chinese UX is
provided by the standalone `install-cn.sh` / `x-ui-cn.sh` wrappers instead, and
the only change made to `x-ui.sh` is the menu display block rewritten by
`tools/localize-shell-scripts.py`.

What is applied here:
  * the sponsor slots, the sponsor route and their translation keys are removed;
  * every release/asset/raw/API URL in `install.sh`, `update.sh`, `x-ui.sh` and
    the panel updater points at kakbga/3x-ui;
  * `install.sh`'s minimum supported tag is lowered to this fork's v1.x release
    scheme (a version constant, plus the English message that quotes it);
  * the sidebar version link, the dev-build version label and the release
    workflow keep this fork's conventions.

Every edit is keyed on its own result, so running the tool twice is safe.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

UPSTREAM_REPO = "MHSanaei/3x-ui"
FORK_REPO = "kakbga/3x-ui"

# Every URL family the fork has to own. Both the release download and the
# raw.githubusercontent fetch must resolve to this fork, otherwise `x-ui update`
# or the installer would silently install upstream builds.
URL_PREFIXES = (
    "https://github.com/{}/",
    "https://raw.githubusercontent.com/{}/",
    "https://api.github.com/repos/{}/",
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def replace(
    text: str,
    old: str,
    new: str,
    *,
    path: Path,
    required: bool = True,
) -> str:
    """Replace `old` with `new`, tolerating a file that already has `new`."""
    if old not in text:
        if new in text:
            return text
        if required:
            raise RuntimeError(f"{path.relative_to(ROOT)}: expected to find {old[:80]!r}")
        print(f"warning: {path.relative_to(ROOT)}: {old[:80]!r} not found; skipped")
        return text
    return text.replace(old, new)


def remove_sponsor_ui() -> None:
    """Drop the sponsor slots, sponsor page and their translation keys."""
    targets = {
        "frontend/src/pages/index/IndexPage.tsx": [
            "import SponsorSlot from '@/components/sponsor/SponsorSlot';",
            '<SponsorSlot slot="dashboard" />',
        ],
        "frontend/src/pages/login/LoginPage.tsx": [
            "import SponsorSlot from '@/components/sponsor/SponsorSlot';",
            '<SponsorSlot slot="login" variant="compact" className="login-sponsor" />',
        ],
        "frontend/src/routes/panelRoutes.tsx": [
            "CrownOutlined,",
            "const SponsorsPage = lazy(() => import('@/pages/sponsors/SponsorsPage'));",
            "{ path: '/sponsors', titleKey: 'menu.sponsors', icon: CrownOutlined, component: SponsorsPage },",
        ],
    }

    for relative, snippets in targets.items():
        path = ROOT / relative
        lines = [
            line
            for line in read(path).splitlines(keepends=True)
            if not any(snippet in line for snippet in snippets)
        ]
        text = re.sub(r"\n{3,}", "\n\n", "".join(lines))

        if relative.endswith("IndexPage.tsx") and "SponsorSlot" in text:
            raise RuntimeError(f"Unrecognized sponsor placement remains in {relative}")
        if relative.endswith("LoginPage.tsx") and "SponsorSlot" in text:
            raise RuntimeError(f"Unrecognized sponsor placement remains in {relative}")
        if relative.endswith("panelRoutes.tsx") and ("SponsorsPage" in text or "'/sponsors'" in text):
            raise RuntimeError(f"Unrecognized sponsor route remains in {relative}")

        write(path, text)

    palette = ROOT / "frontend/src/components/command-palette/CommandPalette.tsx"
    text = re.sub(r"^\s*'/sponsors':.*\n", "", read(palette), flags=re.MULTILINE)
    if "'/sponsors'" in text:
        raise RuntimeError("Unrecognized sponsor command-palette entry remains")
    write(palette, text)

    translation_dir = ROOT / "internal/web/translation"
    locale_files = sorted(translation_dir.glob("*.json"))
    if not locale_files:
        raise RuntimeError("No translation JSON files found")
    for path in locale_files:
        data = json.loads(read(path))
        data.get("menu", {}).pop("sponsors", None)
        write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def point_scripts_at_fork() -> None:
    """Point the official shell scripts at this fork without touching their text.

    Only URLs change: no message, prompt or control-flow line is rewritten, so
    the English strings asserted by the Go tests stay intact.
    """
    for name in ("install.sh", "update.sh", "x-ui.sh"):
        path = ROOT / name
        text = read(path)
        for prefix in URL_PREFIXES:
            text = text.replace(prefix.format(UPSTREAM_REPO), prefix.format(FORK_REPO))
        if UPSTREAM_REPO in text:
            raise RuntimeError(f"{name} still points at the upstream repository")
        write(path, text)


def lower_install_min_version() -> None:
    """Accept this fork's v1.x tags when the installer is given an explicit tag.

    Upstream refuses anything below v2.3.5; this fork publishes v1.x releases.
    The no-argument "latest release" path skips this check, but `x-ui` menu
    option 5 and `install-cn.sh <tag>` pass a tag explicitly, so the floor has
    to match. This is a version constant plus the English sentence quoting it —
    no message that the Go tests assert on.
    """
    path = ROOT / "install.sh"
    text = read(path)
    text = replace(
        text,
        'min_version="2.3.5"',
        'min_version="1.0.0"',
        path=path,
        required=False,
    )
    text = replace(
        text,
        "Please use a newer version (at least v2.3.5).",
        "Please use a newer version (at least v1.0.0).",
        path=path,
        required=False,
    )
    if 'min_version="1.0.0"' not in text:
        raise RuntimeError('install.sh: the minimum supported tag was not lowered to v1.0.0')
    if "at least v2.3.5" in text:
        raise RuntimeError("install.sh: the minimum-version message still says v2.3.5")
    write(path, text)


def point_panel_at_fork() -> None:
    """Point the in-panel updater, the sidebar link and the version label at the fork."""
    panel = ROOT / "internal/web/service/panel/panel.go"
    text = read(panel)
    text = text.replace(
        f"https://raw.githubusercontent.com/{UPSTREAM_REPO}/",
        f"https://raw.githubusercontent.com/{FORK_REPO}/",
    )
    text = text.replace(
        f"https://api.github.com/repos/{UPSTREAM_REPO}/",
        f"https://api.github.com/repos/{FORK_REPO}/",
    )
    if UPSTREAM_REPO in text:
        raise RuntimeError("Panel updater still points at the upstream repository")
    write(panel, text)

    sidebar = ROOT / "frontend/src/layouts/AppSidebar.tsx"
    text = re.sub(
        r"const REPO_URL = 'https://github\.com/(?:MHSanaei/3x-ui|kakbga/3x-ui(?:/releases/tag/dev-latest)?)';",
        "const REPO_URL = 'https://github.com/kakbga/3x-ui';",
        read(sidebar),
    )
    if "const REPO_URL = 'https://github.com/kakbga/3x-ui';" not in text:
        raise RuntimeError("AppSidebar version link still points at the upstream repository")
    write(sidebar, text)

    # Dev builds are stamped "dev+<commit>" by config.GetPanelVersion; show them
    # as a Chinese label instead of the raw identifier.
    panel_version = ROOT / "frontend/src/lib/panel-version.ts"
    text = read(panel_version)
    text = text.replace(
        '// Format a panel version for display. Dev builds report a "dev+<commit>"\n'
        "// identity (see config.GetPanelVersion); show those — and any other\n"
        '// non-numeric label — verbatim. Semantic versions get a single normalized "v"\n'
        '// prefix, so a raw "v3.4.0" tag and a bare "3.4.0" both render as "v3.4.0"\n'
        '// instead of doubling up to "vv3.4.0".',
        "// Format panel versions for display. Dev builds show a Chinese label with\n"
        "// the first eight commit characters; semantic versions get one normalized \"v\"\n"
        "// prefix so already-prefixed tags are not doubled.",
    )
    if "const devBuild = /^dev\\+([0-9a-f]{7,40})$/i.exec(v);" not in text:
        needle = "  if (!v) return '';\n"
        replacement = (
            needle
            + "  const devBuild = /^dev\\+([0-9a-f]{7,40})$/i.exec(v);\n"
            + "  if (devBuild) return `开发版 ${devBuild[1].slice(0, 8)}`;\n"
        )
        if needle not in text:
            raise RuntimeError("Could not find the panel version formatter in panel-version.ts")
        text = text.replace(needle, replacement, 1)
    write(panel_version, text)


def customize_release_workflow() -> None:
    """Keep the rolling dev-latest release and the Windows UCRT64 build working."""
    path = ROOT / ".github/workflows/release.yml"
    text = read(path)
    if "  publish-dev:" not in text:
        raise RuntimeError("release.yml no longer defines the rolling dev-latest release")

    for old, new in (
        # Upstream already migrated to UCRT64; keep the legacy MINGW64 pairs so
        # an older upstream branch still converges on the same environment.
        ("msystem: MINGW64", "msystem: UCRT64"),
        ("mingw-w64-x86_64-gcc", "mingw-w64-ucrt-x86_64-gcc"),
        ("mingw-w64-x86_64-sqlite3", "mingw-w64-ucrt-x86_64-sqlite3"),
        ("mingw-w64-x86_64-pkg-config", "mingw-w64-ucrt-x86_64-pkgconf"),
        # MSYS2 ships the UCRT64 tool as pkgconf; the old alias name is what
        # broke this fork's Windows build.
        ("mingw-w64-ucrt-x86_64-pkg-config", "mingw-w64-ucrt-x86_64-pkgconf"),
    ):
        text = text.replace(old, new)
    if any(
        marker in text
        for marker in (
            "msystem: MINGW64",
            "mingw-w64-x86_64-gcc",
            "mingw-w64-x86_64-sqlite3",
            "mingw-w64-x86_64-pkg-config",
            "mingw-w64-x86_64-pkgconf",
            "mingw-w64-ucrt-x86_64-pkg-config",
        )
    ):
        raise RuntimeError("release.yml still configures the deprecated MINGW64 environment")

    text = replace(
        text,
        "    if: github.event_name == 'push' && github.ref == 'refs/heads/main'",
        "    if: (github.event_name == 'push' || github.event_name == 'workflow_dispatch') "
        "&& github.ref == 'refs/heads/main'",
        path=path,
    )
    if "workflow_dispatch') && github.ref == 'refs/heads/main'" not in text:
        raise RuntimeError("release.yml cannot publish dev-latest after an automated sync")

    # Cosmetic: the dev-release notes are a fork preference, so a wording change
    # upstream must not abort the sync. The functional edits below stay strict.
    text = replace(
        text,
        '''          notes="Rolling development build — installs via the panel's Dev update channel.

          commit=${COMMIT}
          built=$(date -u +%Y-%m-%dT%H:%M:%SZ)

          Automated per-commit build from main. Not a stable release."''',
        '''          notes="个人自用构建，基于 3X-UI 官网 main 分支编译。

          构建时间（北京时间，UTC+8）=$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')

          此版本已移除赞助展示，并提供中文安装交互提示。

          这是滚动开发版，随官网更新，不是正式稳定版。

          <!-- commit=${COMMIT} -->"''',
        path=path,
        required=False,
    )
    text = text.replace(
        "构建时间=$(date -u +%Y-%m-%dT%H:%M:%SZ)",
        "构建时间（北京时间，UTC+8）=$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S')",
    )
    text = text.replace('"Dev build ${short}"', '"开发版 ${short}"')
    text = text.replace('"开发版构建 ${short}"', '"开发版 ${short}"')

    release_upload = (
        "          retry gh release upload dev-latest dev-artifacts/*.tar.gz "
        "dev-artifacts/*.zip dev-artifacts/*.sha256 --clobber"
    )
    release_target_update = '''          # Keep GitHub's release comparison target aligned with the moved tag.
          release_id=$(retry gh release view dev-latest --json databaseId --jq .databaseId)
          retry gh api --method PATCH "repos/${GITHUB_REPOSITORY}/releases/${release_id}" \\
            --field "target_commitish=${COMMIT}"

'''
    if release_target_update.strip() not in text:
        if release_upload not in text:
            raise RuntimeError(
                "Could not find the dev release upload step to update its target metadata"
            )
        text = text.replace(release_upload, release_target_update + release_upload, 1)

    if "个人自用构建" not in text:
        print(
            "warning: release.yml: upstream changed the dev-release notes; "
            "the fork's Chinese notes were not applied"
        )
    write(path, text)


def use_fork_docker_image() -> None:
    """Publish the container images under this fork's names."""
    path = ROOT / ".github/workflows/docker.yml"
    if not path.exists():
        return

    text = read(path)
    text = text.replace("ghcr.io/mhsanaei/3x-ui", "ghcr.io/kakbga/3x-ui")
    text = text.replace("hsanaeii/3x-ui", "lqutyy/3x-ui")
    if "mhsanaei/3x-ui" in text:
        raise RuntimeError("Failed to replace the image name in docker.yml")
    write(path, text)


def main() -> None:
    steps = (
        ("sponsor UI", remove_sponsor_ui),
        ("shell script URLs", point_scripts_at_fork),
        ("installer minimum tag", lower_install_min_version),
        ("panel URL and version label", point_panel_at_fork),
        ("release workflow", customize_release_workflow),
        ("docker image", use_fork_docker_image),
    )
    for label, step in steps:
        step()
        print(f"applied: {label}")


if __name__ == "__main__":
    main()
