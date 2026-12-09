#!/usr/bin/env python3
"""Reapply this fork's repository, UI and release customizations after a sync.

Scope, deliberately narrow: this tool rewires *where* things come from and a few
UI/release details. It never translates or rewrites a message, prompt or
control-flow line in `install.sh` / `update.sh` / `x-ui.sh`. Upstream's Go
regression suite (`scripts_base_path_test.go`, `scripts_menu_base_path_test.go`,
`scripts_fail2ban_test.go`) extracts functions from those scripts and asserts on
their English output, so translating them breaks `go test ./...`. Chinese UX is
provided by `install-cn.sh` and by `x-ui-cn.sh`, the full Chinese copy that
`tools/localize-shell-scripts.py` generates from the untouched `x-ui.sh`.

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
        # Upstream still spells the repository lowercase in the legacy-install
        # helper and the uninstall hint; without this the fork would download
        # upstream installers. URL-only, like the replacements above.
        text = text.replace(
            "https://raw.githubusercontent.com/mhsanaei/3x-ui/master/",
            "https://raw.githubusercontent.com/kakbga/3x-ui/main/",
        )
        text = text.replace(
            "https://raw.githubusercontent.com/mhsanaei/3x-ui/",
            "https://raw.githubusercontent.com/kakbga/3x-ui/",
        )
        if "mhsanaei/3x-ui" in text.lower():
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
    """Point the in-panel updater, the sidebar link and the version badge at the fork."""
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

    # Dev builds are stamped "dev+<commit>" by config.GetPanelVersion. Show them
    # as a Chinese label. This lives in the badge, not in panel-version.ts, so
    # the shared formatter keeps upstream's behaviour and upstream's
    # panel-version.test.ts keeps passing.
    needle = "  const label = formatPanelVersion(version);\n"
    replacement = (
        "  // 开发版显示中文标签；其余版本沿用官方 formatPanelVersion 的格式。\n"
        "  const devBuild = /^dev\\+([0-9a-f]{7,40})$/i.exec(version.trim());\n"
        "  const label = devBuild ? `开发版 ${devBuild[1].slice(0, 8)}` : formatPanelVersion(version);\n"
    )
    if needle in text:
        text = text.replace(needle, replacement, 1)
    elif "开发版 ${devBuild[1].slice(0, 8)}" not in text:
        raise RuntimeError("Could not find the version badge label in AppSidebar.tsx")
    write(sidebar, text)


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

    # Keep GitHub's release comparison target aligned with the force-moved tag.
    # This has to ride on `gh release edit` (JSON) instead of a raw
    # `gh api --method PATCH --field` (form encoded): the installation token the
    # workflow runs with gets 403 "Resource not accessible by integration" from
    # the form-encoded PATCH, while the JSON edit path works.
    previous_patch = '''          # Keep GitHub's release comparison target aligned with the moved tag.
          release_id=$(retry gh release view dev-latest --json databaseId --jq .databaseId)
          retry gh api --method PATCH "repos/${GITHUB_REPOSITORY}/releases/${release_id}" \\
            --field "target_commitish=${COMMIT}"

'''
    text = text.replace(previous_patch, "")

    edit_needle = '--title "开发版 ${short}" --notes "${notes}"; then'
    edit_target = '--target "${COMMIT}" --title "开发版 ${short}" --notes "${notes}"; then'
    if edit_target not in text:
        if edit_needle not in text:
            raise RuntimeError("Could not find the dev release edit call in release.yml")
        text = text.replace(edit_needle, edit_target, 1)
    if "releases/${release_id}" in text or '--field "target_commitish' in text:
        raise RuntimeError("release.yml still patches the dev release through the raw API")

    if "个人自用构建" not in text:
        print(
            "warning: release.yml: upstream changed the dev-release notes; "
            "the fork's Chinese notes were not applied"
        )

    # Ship the Chinese menu script as x-ui.sh inside the release archive:
    # update.sh copies that file to /usr/bin/x-ui, so panel updates keep the
    # Chinese menu instead of reverting to the English source.
    text = replace(
        text,
        "          cp x-ui.sh x-ui/",
        "          cp x-ui-cn.sh x-ui/x-ui.sh",
        path=path,
    )
    if "          cp x-ui-cn.sh x-ui/x-ui.sh" not in text:
        raise RuntimeError("release.yml does not ship the Chinese x-ui.sh copy")

    write(path, text)


def use_fork_docker_image() -> None:
    """Publish the container images under this fork, with the Chinese menu."""
    path = ROOT / ".github/workflows/docker.yml"
    if path.exists():
        text = read(path)
        text = text.replace("ghcr.io/mhsanaei/3x-ui", "ghcr.io/kakbga/3x-ui")
        text = text.replace("hsanaeii/3x-ui", "lqutyy/3x-ui")
        if "mhsanaei/3x-ui" in text:
            raise RuntimeError("Failed to replace the image name in docker.yml")

        # Keep the multi-arch build fast: the QEMU-emulated legacy platforms
        # (arm/v6, arm/v7, 386) dominated the runtime, and the GitHub Actions
        # build cache makes tag rebuilds much faster.
        text = text.replace(
            "platforms: linux/amd64,linux/arm64/v8,linux/arm/v7,linux/arm/v6,linux/386",
            "platforms: linux/amd64,linux/arm64/v8",
        )
        if "cache-from: type=gha" not in text:
            text = text.replace(
                "          push: true\n",
                "          push: true\n"
                "          pull: true\n"
                "          cache-from: type=gha,scope=xui-docker\n"
                "          cache-to: type=gha,mode=max,scope=xui-docker\n",
                1,
            )
        if "cache-from: type=gha" not in text:
            raise RuntimeError("docker.yml does not use the buildx GHA cache")
        write(path, text)

    # The image installs the menu script as /usr/bin/x-ui; use the Chinese copy
    # so `docker exec -it <container> x-ui` is Chinese too.
    dockerfile = ROOT / "Dockerfile"
    text = read(dockerfile)
    old = "COPY --from=builder /app/x-ui.sh /usr/bin/x-ui"
    new = "COPY --from=builder /app/x-ui-cn.sh /usr/bin/x-ui"
    if old in text:
        text = text.replace(old, new, 1)
    if new not in text:
        raise RuntimeError("Dockerfile does not install the Chinese x-ui.sh copy")
    write(dockerfile, text)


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
