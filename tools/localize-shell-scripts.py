#!/usr/bin/env python3
"""Generate the Chinese copies of the official shell scripts.

The repository's scripts stay upstream English: 3x-ui's Go suite extracts
functions out of `install.sh`, `update.sh` and `x-ui.sh` and asserts on the
English text they print, so translating those files in place breaks
`go test ./...`. Users get generated Chinese copies instead:

    install.sh -> install-cn.sh   (the official installer flow, in Chinese)
    x-ui.sh    -> x-ui-cn.sh      (the official menu script, in Chinese)

Each copy is produced from the current English source plus a line-level
English -> Chinese dictionary derived from the fork's v1.1.0 translation and
its exact upstream base commit:

    tools/install-cn-lines.json
    tools/x-ui-cn-lines.json

On top of that the generator:

  * translates strings upstream added after that base (see EXTRA_TRANSLATIONS);
  * re-renders `show_menu()` and the `show_usage()` box with display-width
    padding, so the official boxes stay aligned with Chinese labels;
  * makes `install-cn.sh` install `x-ui-cn.sh` to /usr/local/bin when the
    panel install finishes;
  * makes `x-ui-cn.sh`'s install entry point run `install-cn.sh` and its
    `update_menu()` refresh the Chinese copy itself;
  * prepends a generated-file marker header.

The English sources are never written. Running the tool twice is safe.

Usage:
    localize-shell-scripts.py [--check] [SOURCE_DIR] [OUTPUT_DIR]

SOURCE_DIR defaults to the current directory, OUTPUT_DIR to SOURCE_DIR.
`--check` regenerates in memory and exits 1 when a committed copy is stale.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path


# (source, output, dictionary, generated kind)
TARGETS = (
    ("x-ui.sh", "x-ui-cn.sh", "x-ui-cn-lines.json", "xui"),
    ("install.sh", "install-cn.sh", "install-cn-lines.json", "install"),
)

HEADER_MARKER = "XUI_CN_GENERATED"

MENU_HEADER = "3X-UI 面板管理脚本"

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

CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")

BOX_BORDER_RE = re.compile(r"^[╔╚]─+[╗╝]$")
ENTRY_RE = re.compile(r"^([│|])\s*\$\{green\}(\d+)\.\$\{plain\}\s+(.*?)\s*([│|])$")
HEADER_RE = re.compile(r"^([│|])\s*\$\{green\}(.+?)\$\{plain\}\s*([│|])$")
SELECTION_RE = re.compile(
    r'(?m)^(?P<prefix>[ \t]*(?:echo && )?read -rp )'
    r'"Please enter your selection \[0-(?P<max>\d+)\]: "(?P<rest>.*)$'
)

BOX_TOP_RE = re.compile(r"([┌╔])(─+)([┐╗])")
BOX_BOTTOM_RE = re.compile(r"([└╚])(─+)([┘╝])")
ANSI_VAR_RE = re.compile(r"\$\{[^}]*\}")

UPDATE_MENU_RE = re.compile(r"(?ms)^update_menu\(\) \{.*?^\}\n")

# Strings added upstream after the v1.1.0 translation was derived (LibreSpeed,
# Web Base Path hardening, IP-certificate flow, SSL/IP-limit tweaks). Whole
# fragments, not lines, so indentation changes upstream do not break them.
# Deep diagnostics of the IP-certificate helper block are intentionally left in
# English.
EXTRA_TRANSLATIONS = (
    ("Run as root (needed for install and user management).", "需要 root 权限（安装和用户管理需要）。"),
    (
        r"What do you want to do?\n1) Use\n2) Install/Update\n3) Delete",
        r"请选择：\n1) 运行\n2) 安装/更新\n3) 删除",
    ),
    ("LibreSpeed is not installed!", "LibreSpeed 尚未安装！"),
    ("Installing/Updating LibreSpeed...", "正在安装/更新 LibreSpeed…"),
    ("Missing dependency: $dep", "缺少依赖：$dep"),
    ("Unsupported architecture: $(uname -m)", "不支持的架构：$(uname -m)"),
    ("No release asset named $asset", "未找到名为 $asset 的发布资产"),
    ("Downloading $asset...", "正在下载 $asset…"),
    ("No checksum available, aborting.", "没有可用的校验和，已中止。"),
    (
        r"Checksum mismatch!\n expected: $expected\n actual:   $actual",
        r"校验和不匹配！\n 预期：$expected\n 实际：   $actual",
    ),
    ("Checksum OK.", "校验和正常。"),
    ("Install failed.", "安装失败。"),
    ("LibreSpeed was deleted!", "LibreSpeed 已删除！"),
    ("Invalid option.", "选项无效。"),
    ("Could not create user $ls_user", "无法创建用户 $ls_user"),
    ("Starting LibreSpeed...", "正在启动 LibreSpeed…"),
    ("Resetting Web Base Path", "正在重置面板访问路径"),
    ("Operation canceled.", "操作已取消。"),
    (
        "Your Web Base Path will be: ${green}${config_webBasePath}${plain}",
        "面板访问路径将被设置为：${green}${config_webBasePath}${plain}",
    ),
    (
        "Please use ${config_webBasePath} to access the panel.",
        "请使用 ${config_webBasePath} 访问面板。",
    ),
    (
        "Choose an option (a running panel will restart to apply the change): ",
        "请选择（运行中的面板会重启以应用更改）： ",
    ),
    (
        "IP Limit removed. Future updates will respect this choice.",
        "已移除 IP 限制，后续更新会保留此选择。",
    ),
    (
        "IPv6 access URL: https://[${ipv6_addr}]:${existing_port}${existing_webBasePath}${plain}",
        "IPv6 访问地址：https://[${ipv6_addr}]:${existing_port}${existing_webBasePath}${plain}",
    ),
    (
        "  - Validity: ~6 days (auto-renews via the x-ui IP certificate job)",
        "  - 有效期：约 6 天（由 x-ui 的 IP 证书任务自动续期）",
    ),
    ("The port was not changed.", "端口未更改。"),
    ("Could not remove the managed IP certificate.", "无法移除已托管的 IP 证书。"),
    ("IP certificate renewed.", "IP 证书已续期。"),
    ("IP certificate renewal failed.", "IP 证书续期失败。"),
    ("Certificate files installed and verified successfully", "证书文件已安装并验证通过"),
    ("Your domain is: ${domain}, checking it...", "域名：${domain}，正在检查…"),
    (
        "It's recommended to put x-ui restart at the end, so it won't raise an error if other services fails",
        "建议把重启 x-ui 放在最后，这样其它服务失败时不会报错",
    ),
    ("Please set a domain name:", "请设置域名："),
    ("Your domain name is set to: ${CF_Domain}", "域名已设置为：${CF_Domain}"),
    ("Please set the Global API Key:", "请设置 Global API Key："),
    ("Please set up the registered email:", "请设置注册邮箱："),
    ("Please set the API Token:", "请设置 API Token："),
    ("Enable IP Limit before changing its ban duration.", "请先启用 IP 限制，再修改封禁时长。"),
    ("Could not save the IP Limit preference.", "无法保存 IP 限制设置。"),
    ("IP Limit setup did not finish.", "IP 限制配置未完成。"),
    ("IP Limit removal did not finish.", "IP 限制移除未完成。"),
    ("Could not uninstall Fail2ban.", "无法卸载 Fail2ban。"),
    (
        "IP Limit bans need iptables and ip6tables, which could not be installed.",
        "IP 限制需要 iptables 和 ip6tables，但安装失败。",
    ),
    ("The listen IP was not cleared.", "监听 IP 未清除。"),
    ("Please enter the correct number [0-29]", "请输入正确的序号 [0-29]"),
    ("  docker restart <container_name>", "  docker restart <容器名>"),
    ("  docker stop <container_name>", "  docker stop <容器名>"),
    # install.sh: strings the v1.1.0 translation predates.
    (
        "Unable to read webBasePath; leaving existing settings unchanged.",
        "无法读取 webBasePath，保留现有设置不变。",
    ),
    (
        "Certificate valid for ~6 days, auto-renews via the x-ui IP certificate job.",
        "证书有效期约 6 天，由 x-ui 的 IP 证书任务自动续期。",
    ),
    (
        "Could not register ${XUI_ACME_EMAIL} with Let's Encrypt; continuing without it.",
        "无法用 ${XUI_ACME_EMAIL} 注册 Let's Encrypt，继续安装（不带邮箱）。",
    ),
    ("Please use a newer version (at least v2.3.5).", "请使用较新版本（至少 v2.3.5）。"),
    ("Port $port is already in use. Choose another panel port.", "端口 $port 已被占用，请换一个面板端口。"),
    (
        "This release does not support the persistent IP Limit setup policy. Skipping automatic setup.",
        "此版本不支持持久化 IP 限制策略，跳过自动配置。",
    ),
    (
        "Fail2ban setup did not finish. Use the IP Limit menu to check its configuration.",
        "Fail2ban 配置未完成，请到「IP 限制」菜单检查配置。",
    ),
    (
        "Failed to fetch x-ui version, it may be due to GitHub API restrictions, please try it later",
        "获取 x-ui 版本失败，可能是 GitHub API 限制，请稍后重试。",
    ),
    (
        "ERROR: Database migration failed; stopping installation.",
        "错误：数据库迁移失败，正在停止安装。",
    ),
    # Interactive prompts of the embedded IP-certificate helper. These strings
    # carry shell-escaped \n, so the fragments are raw strings.
    (r"Detecting public IPv6 addresses...\n", r"正在检测公网 IPv6 地址…\n"),
    (r"Detected IPv6 candidates:\n", r"检测到以下 IPv6 地址：\n"),
    (r"Detected IPv6 (%s):\n%s\n", r"检测到 IPv6（%s）：\n%s\n"),
    (
        "Choose a number, m for manual entry, or Enter to skip: ",
        "请输入编号，m 手动输入，直接回车跳过： ",
    ),
    (r"Invalid selection.\n", r"选择无效。\n"),
    (r"No suitable public IPv6 address was detected.\n", r"未检测到合适的公网 IPv6 地址。\n"),
    (
        r"Temporary IPv6 addresses can change; renewal requires this address to remain reachable.\n",
        r"临时 IPv6 地址会变化；续期时需要该地址仍可访问。\n",
    ),
    ("Include %s in the SSL certificate? [y/N]: ", "是否把 %s 包含进 SSL 证书？[y/N]： "),
    (r"Please answer y or n.\n", r"请输入 y 或 n。\n"),
    (
        "Enter a public IPv6 address manually or press Enter to skip: ",
        "请手动输入公网 IPv6 地址，或直接回车跳过： ",
    ),
    (
        r"Invalid public IPv6 address. Enter one address, without a subnet or zone ID.\n",
        r"公网 IPv6 地址无效：只填一个地址，不要带子网或 zone ID。\n",
    ),
    (r"Invalid public IPv6 in XUI_SSL_IPV6: %s\n", r"XUI_SSL_IPV6 中的公网 IPv6 无效：%s\n"),
    (
        r"IP certificate issuance failed. Check external port 80 on each selected address.\n",
        r"IP 证书签发失败：请检查每个已选地址的外部 80 端口。\n",
    ),
    (
        r"A valid certificate is installed. Panel reload failed and will be retried by the IP certificate job.\n",
        r"已有有效证书；面板重载失败，IP 证书任务会稍后重试。\n",
    ),
    (
        r"CA revocation failed. Removing local renewal state and files.\n",
        r"CA 吊销失败，正在清理本地续期状态与文件。\n",
    ),
    # Web Base Path submenu and the remaining x-ui messages.
    ("Please answer yes or no (Enter defaults to No).", "请输入 yes 或 no（直接回车默认为 No）。"),
    ("Choose Web Base Path configuration:", "请选择面板访问路径的配置方式："),
    ("1. Generate a random Web Base Path", "1. 生成随机访问路径"),
    ("2. Set a custom Web Base Path", "2. 自定义访问路径"),
    ("Failed to generate a random Web Base Path.", "生成随机访问路径失败。"),
    ("Enter your custom Web Base Path: ", "请输入自定义访问路径： "),
    (
        "Invalid Web Base Path. Use letters, digits, hyphens or underscores in nonempty segments separated by single slashes.",
        "访问路径无效：请使用字母、数字、连字符或下划线，各段之间用单个斜杠分隔。",
    ),
    ("Invalid selection. Choose 0, 1 or 2.", "选择无效，请输入 0、1 或 2。"),
    (
        "Failed to read the current Web Base Path; no settings changed.",
        "读取当前访问路径失败，未修改任何设置。",
    ),
    (
        "No change is necessary; this Web Base Path is already configured.",
        "无需修改，该访问路径已配置。",
    ),
    (
        "Failed to update the Web Base Path; the panel was not restarted.",
        "更新访问路径失败，面板未重启。",
    ),
    (
        "Could not verify the saved Web Base Path; the panel was not restarted.",
        "无法确认保存的访问路径，面板未重启。",
    ),
    ("Web Base Path updated successfully.", "访问路径更新成功。"),
    ("Deleted the specified ports:", "已删除指定端口："),
    ("FDeghy (geoip_IR.dat, geosite_IR.dat)", "FDeghy（geoip_IR.dat、geosite_IR.dat）"),
    (
        "IP Limit bans apply host-wide and can interrupt other clients behind a shared relay.",
        "IP 限制封禁作用于整台主机，可能影响共享中转后面的其他客户端。",
    ),
    ("IP Limit enforcement is opted out.", "已选择不启用 IP 限制。"),
    (
        "Keeping Fail2ban because other jails are present or its configuration could not be verified.",
        "检测到其它 jail 或无法验证配置，保留 Fail2ban。",
    ),
    # install.sh messages that the Go tests also pin in the English source.
    ("Invalid port. Enter a number between 1 and 65535.", "端口无效，请输入 1-65535 之间的数字。"),
    (
        "Failed to configure panel settings; installation aborted.",
        "配置面板设置失败，安装已中止。",
    ),
    # IP-certificate helper diagnostics.
    (
        r"Dual-stack IP certificates require acme.sh 3.1.5 or newer. Upgrade acme.sh and retry; the confirmed IPv6 was not omitted.\n",
        r"双栈 IP 证书需要 acme.sh 3.1.5 或更高版本。请升级 acme.sh 后重试；已确认的 IPv6 地址不会被丢弃。\n",
    ),
    (
        r"Cannot serve HTTP-01 over both IPv4 and IPv6 on port %s. Check socat, IPv6 support and port conflicts. No certificate request was sent.\n",
        r"无法在端口 %s 上同时通过 IPv4 和 IPv6 提供 HTTP-01 验证。请检查 socat、IPv6 支持与端口冲突。未发送证书申请。\n",
    ),
    (
        r"Could not enable the OpenRC cron service for IP certificate renewal.\n",
        r"无法为 IP 证书续期启用 OpenRC cron 服务。\n",
    ),
    (r"IP certificates require flock. Install it and retry.\n", r"IP 证书需要 flock，请安装后重试。\n"),
    (
        r"Wait for the existing acme.sh command to finish, then retry IP certificate setup.\n",
        r"请等待现有的 acme.sh 命令结束后再重试 IP 证书配置。\n",
    ),
    (
        r"An existing acme.sh command started during migration. Retry IP certificate setup after it exits.\n",
        r"迁移期间有 acme.sh 命令启动，请等它结束后再重试 IP 证书配置。\n",
    ),
    (
        r"Could not remove disposable IP certificate files at %s.\n",
        r"无法删除 %s 处的临时 IP 证书文件。\n",
    ),
    (
        r"Invalid IP certificate generation journal. Keep recovery files at %s.\n",
        r"IP 证书代际日志无效，请保留 %s 处的恢复文件。\n",
    ),
    (
        r"Invalid ACME home in the IP certificate journal. Keep recovery files at %s.\n",
        r"IP 证书日志中的 ACME 主目录无效，请保留 %s 处的恢复文件。\n",
    ),
    (r"ACME recovery copy remains at %s\n", r"ACME 恢复副本仍保留在 %s\n"),
    (
        r"IP certificate recovery could not complete. Keep recovery files at %s and retry after resolving the error.\n",
        r"IP 证书恢复未能完成，请保留 %s 处的恢复文件，解决错误后重试。\n",
    ),
    (r"Could not detach the IP certificate journal at %s\n", r"无法分离 %s 处的 IP 证书日志\n"),
    (
        r"Could not remove the disposable IP certificate journal at %s\n",
        r"无法删除 %s 处的临时 IP 证书日志\n",
    ),
    (r"Could not clear the IP certificate reload marker.\n", r"无法清除 IP 证书重载标记。\n"),
    (r"Could not read crontab: %s\n", r"无法读取 crontab：%s\n"),
    (r"Could not stage the IP certificate and key.\n", r"无法暂存 IP 证书和私钥。\n"),
    (
        r"Staged IP certificate failed SAN, validity or private-key checks.\n",
        r"暂存的 IP 证书未通过 SAN、有效期或私钥校验。\n",
    ),
    (r"Could not remove incomplete renewal helper %s\n", r"无法删除不完整的续期助手 %s\n"),
    (
        r"Invalid IP certificate identifier; no ACME request was sent.\n",
        r"IP 证书标识无效，未发送 ACME 请求。\n",
    ),
    (r"Invalid IP certificate identifier.\n", r"IP 证书标识无效。\n"),
    (r"IP certificate renewal requires crontab.\n", r"IP 证书续期需要 crontab。\n"),
    # Upstream firewall "Allow/Block Ping (ICMP)" feature (firewall submenu #8).
    ("Allow/Block Ping (ICMP)", "允许 / 禁止 Ping（ICMP）"),
    (
        "ufw is not installed. Install the firewall first (option 1).",
        "ufw 未安装，请先安装防火墙（选项 1）。",
    ),
    (
        "No echo-request rule found in ${ufw_rules_folder}/before.rules, so it was left unchanged.",
        "未在 ${ufw_rules_folder}/before.rules 中找到 echo-request 规则，保持原样。",
    ),
    ("The server currently answers ping.", "服务器当前响应 Ping。"),
    (
        "Block ping (ICMP echo requests) on IPv4 and IPv6?",
        "要禁止 IPv4 和 IPv6 的 Ping（ICMP echo request）吗？",
    ),
    ("The server currently ignores ping.", "服务器当前忽略 Ping。"),
    (
        "Allow ping (ICMP echo requests) on IPv4 and IPv6?",
        "要允许 IPv4 和 IPv6 的 Ping（ICMP echo request）吗？",
    ),
    (
        "Could not update the echo-request rule in ${ufw_rules_folder}/${file}.",
        "无法更新 ${ufw_rules_folder}/${file} 中的 echo-request 规则。",
    ),
    (
        "ufw reload failed. The rules files are updated, but the running firewall still uses the old rule.",
        "ufw 重载失败：规则文件已更新，但运行中的防火墙仍在使用旧规则。",
    ),
    (
        "The firewall is not active, so the change applies once it is enabled.",
        "防火墙当前未启用，启用后该更改才会生效。",
    ),
    ("Ping is now blocked.", "Ping 已被禁止。"),
    ("Ping is now allowed.", "Ping 已被允许。"),
    # Server public IPv4 prompt.
    ("Please enter your server's public IPv4 address: ", "请输入服务器的公网 IPv4 地址： "),
    ("Invalid IPv4 address. Please try again.", "IPv4 地址无效，请重试。"),
    ("No server IP was given.", "未提供服务器 IP。"),
    # Upstream hardening: loopback bind, checksum verification, staged installs.
    (
        "Failed to set the panel listen IP to 127.0.0.1, so installation stops here with the x-ui service stopped. Fix the error above, then rerun the installer.",
        "设置面板监听 IP 为 127.0.0.1 失败，安装在此停止，x-ui 服务已停止。请先修复上面的错误，然后重新运行安装程序。",
    ),
    (
        "✓ Panel listen IP set to 127.0.0.1. Direct public access is closed once the service starts; a reverse proxy can still expose it.",
        "✓ 面板监听 IP 已设为 127.0.0.1。服务启动后将关闭公网直连；仍可通过反向代理对外访问。",
    ),
    (
        'Checksum mismatch for $(basename "${file}"): expected ${expected:-<none>}, got ${actual}',
        '校验和不匹配：$(basename "${file}")，期望 ${expected:-<none>}，实际 ${actual}',
    ),
    ("Checksum verified: ${actual}", "校验和已验证：${actual}"),
    (
        "No checksum published for legacy release ${tag} (pre-v3.8.0), skipping verification",
        "旧版本 ${tag}（v3.8.0 之前）未发布校验和，跳过验证",
    ),
    (
        'Could not verify checksum for $(basename "${file}") (HTTP ${code}, curl exit ${curl_rc}); proceeding because XUI_ALLOW_UNVERIFIED_UPDATE=true',
        '无法验证 $(basename "${file}") 的校验和（HTTP ${code}，curl 退出码 ${curl_rc}）；因 XUI_ALLOW_UNVERIFIED_UPDATE=true，继续安装',
    ),
    (
        'Failed to verify checksum for $(basename "${file}") (HTTP ${code}, curl exit ${curl_rc}). Set XUI_ALLOW_UNVERIFIED_UPDATE=true to override.',
        '校验 $(basename "${file}") 失败（HTTP ${code}，curl 退出码 ${curl_rc}）。如需跳过，请设置 XUI_ALLOW_UNVERIFIED_UPDATE=true。',
    ),
    ("Custom bin backup retained at ${custom_bin_backup}", "自定义 bin 备份已保留在 ${custom_bin_backup}"),
    ("Failed to restart the previous x-ui service", "重启之前的 x-ui 服务失败"),
    ("Invalid XUI_MAIN_FOLDER", "XUI_MAIN_FOLDER 无效"),
    ("Failed to enter install parent directory: ${install_parent}", "无法进入安装父目录：${install_parent}"),
    ("Failed to create install staging directory", "无法创建安装暂存目录"),
    (
        "Failed to extract the x-ui release archive -- the previous installation was left untouched",
        "解压 x-ui 发布归档失败——之前的安装保持不变",
    ),
    (
        "Extracted release must contain a real x-ui directory and a nonempty regular x-ui binary -- the previous installation was left untouched",
        "解压出的发布包必须包含真实的 x-ui 目录和非空的常规 x-ui 二进制文件——之前的安装保持不变",
    ),
    ("Could not back up linked bin/; installation aborted", "无法备份链接形式的 bin/；安装已中止"),
    ("Could not back up bin/; installation aborted", "无法备份 bin/；安装已中止"),
    ("Could not remove the previous x-ui tree", "无法删除之前的 x-ui 目录树"),
    ("Installation destination still exists: ${xui_folder}", "安装目标仍然存在：${xui_folder}"),
    ("Failed to move staged x-ui tree into ${xui_folder}", "无法将暂存的 x-ui 目录树移动到 ${xui_folder}"),
    ("Failed to enter ${xui_folder}", "无法进入 ${xui_folder}"),
    ("Installed x-ui binary is invalid", "已安装的 x-ui 二进制文件无效"),
    ("Could not enumerate custom bin files", "无法枚举自定义 bin 文件"),
    ("Could not restore custom bin file: ${rel}", "无法恢复自定义 bin 文件：${rel}"),
    ("Custom files restored; backup remains at ${custom_bin_backup}", "自定义文件已恢复；备份保留在 ${custom_bin_backup}"),
    (
        "ERROR: The panel could not be restricted to 127.0.0.1; stopping installation.",
        "错误：无法将面板限制为仅监听 127.0.0.1，停止安装。",
    ),
    # Upstream x-ui.sh additions and older strings that were never translated.
    ("Invalid panel version format: ${tag_version}", "面板版本格式无效：${tag_version}"),
    ("Downloading and installing panel version ${tag_version}...", "正在下载并安装面板版本 ${tag_version}..."),
    ("The listen IP was not set.", "监听 IP 未设置。"),
    ("Unsupported OS for automatic socat installation", "不支持自动安装 socat 的操作系统"),
    (
        "Found incomplete acme.sh state for ${domain} (no valid certificate files); cleaning it up and re-issuing.",
        "发现 ${domain} 的 acme.sh 状态不完整（没有有效的证书文件），正在清理并重新签发。",
    ),
    (
        "Enable IP Limit and restart the running panel to apply the choice?",
        "要启用 IP 限制并重启正在运行的面板来应用该选择吗？",
    ),
    ("Install Fail2ban and enable IP Limit?", "要安装 Fail2ban 并启用 IP 限制吗？"),
    ("PostgreSQL (external)", "PostgreSQL（外部）"),
    (
        "${red}Error:${plain} Invalid choice. Please enter 1 or 2.",
        "${red}错误：${plain} 选择无效，请输入 1 或 2。",
    ),
)

UPDATE_MENU_CN = '''update_menu() {
    echo -e "${yellow}正在更新中文管理脚本…${plain}"
    local url target temp
    url="https://raw.githubusercontent.com/kakbga/3x-ui/main/x-ui-cn.sh"
    target=$(realpath "$0")
    temp="/usr/bin/x-ui-cn-temp.$$"
    rm -f "$temp"
    if ! curl -fLRo "$temp" "$url" || [[ ! -s "$temp" ]]; then
        rm -f "$temp"
        echo -e "${red}更新失败，请检查网络。${plain}"
        return 1
    fi
    chmod +x "$temp"
    if ! mv -f "$temp" "$target"; then
        rm -f "$temp"
        echo -e "${red}更新失败，无法写入 ${target}。${plain}"
        return 1
    fi
    echo -e "${green}更新完成，重新打开菜单即可生效。${plain}"
    exit 0
}
'''



def display_width(text: str) -> int:
    width = 0
    for char in text:
        if unicodedata.combining(char):
            continue
        width += 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1
    return width


def box_width(block: str) -> int:
    for line in block.split("\n"):
        if BOX_BORDER_RE.match(line):
            return display_width(line)
    return 0


def entry_line(lead: str, number: str, label: str, border: str, width: int) -> str:
    rendered = f"{lead}  {number}. {label}"
    pad = width - display_width(rendered) - 1 if width else 1
    return f"{lead}  ${{green}}{number}.${{plain}} {label}{' ' * max(1, pad)}{border}"


def header_line(lead: str, label: str, border: str, width: int) -> str:
    rendered = f"{lead}  {label}"
    pad = width - display_width(rendered) - 1 if width else 1
    return f"{lead}  ${{green}}{label}${{plain}}{' ' * max(1, pad)}{border}"


def localize_block(block: str, width: int) -> tuple[str, list[int], int]:
    lines = block.split("\n")
    numbers: list[int] = []
    translated = 0
    output: list[str] = []
    for line in lines:
        entry = ENTRY_RE.match(line)
        if entry:
            lead, number, label, border = entry.groups()
            label = label.strip()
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
        output.append(line)
    return "\n".join(output), numbers, translated


def localize_menu(text: str) -> tuple[str | None, str, int]:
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

    prompt = SELECTION_RE.search(new_body)
    if prompt:
        upper = max(numbers)
        replacement = f'{prompt.group("prefix")}"请输入选项 [0-{upper}]: "{prompt.group("rest")}'
        new_body = new_body[: prompt.start()] + replacement + new_body[prompt.end() :]

    return text[: function.end()] + new_body + text[body_end:], f"{translated} menu entries", translated


PLACEHOLDER_RE = re.compile(r'\$\{[^}]*\}|\$\([^)]*\)|\$[A-Za-z_][A-Za-z0-9_]*|%[sdq]|\\n|\\t')
BOX_LINE_CHARS = "│|║╔╗╚╝─┌┐└┘├┤┬┴┼"


def _outside_quotes(line: str) -> str:
    """Return the shell code of a line with quoted text removed.

    An unterminated double quote means the string continues on the next line
    (upstream splits a few messages that way); everything after it is text.
    """
    out: list[str] = []
    i, n = 0, len(line)
    in_double = False
    while i < n:
        ch = line[i]
        if in_double:
            if ch == "\\":
                i += 2
                continue
            if ch == '"':
                in_double = False
                out.append('"')
            i += 1
            continue
        if ch == '"':
            in_double = True
            out.append('"')
            i += 1
            continue
        if ch == "'":
            j = line.find("'", i + 1)
            if j < 0:
                j = n - 1
            out.append("''")
            i = j + 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def translation_is_safe(english: str, chinese: str) -> bool:
    """A dictionary entry may reword text but must never change shell code.

    Comments and box-drawing lines are pure text. For code lines the shell
    code outside quoted strings, and the placeholder set (${var}, $(...), %s,
    \\n), must be identical; otherwise the legacy translation is stale or
    dangerous and must not be applied.
    """
    stripped = english.lstrip()
    if stripped.startswith("#") or (stripped and stripped[0] in BOX_LINE_CHARS):
        return True
    if _outside_quotes(english) != _outside_quotes(chinese):
        return False
    return sorted(PLACEHOLDER_RE.findall(english)) == sorted(PLACEHOLDER_RE.findall(chinese))


def translate_lines(text: str, dictionary: dict[str, str]) -> tuple[str, int, list[str]]:
    output: list[str] = []
    translated = 0
    skipped: list[str] = []
    for line in text.split("\n"):
        replacement = dictionary.get(line)
        if replacement is None:
            output.append(line)
            continue
        if not translation_is_safe(line, replacement):
            # Never let an old dictionary entry rewrite code (a legacy entry
            # once turned WebPort="${WebPort:-80}" into a broken expansion).
            skipped.append(line.strip())
            output.append(line)
            continue
        output.append(replacement)
        translated += 1
    return "\n".join(output), translated, skipped


def apply_extras(text: str) -> tuple[str, int]:
    applied = 0
    for english, chinese in EXTRA_TRANSLATIONS:
        count = text.count(english)
        if count:
            text = text.replace(english, chinese)
            applied += count
    return text, applied


AUTO_TRANSLATIONS_FILE = "auto-translations.json"
AUTO_PLACEHOLDER_RE = re.compile(
    r"\$\{[^{}]*\}|\$\([^()]*\)|\$[A-Za-z_][A-Za-z0-9_]*|\$[0-9]+|%[-#0-9.]*[sdq]|\\[nt]"
)


def load_auto_translations() -> dict[str, str]:
    """DeepL results kept in tools/auto-translations.json (fragment -> Chinese)."""
    path = Path(__file__).resolve().parent / AUTO_TRANSLATIONS_FILE
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"::warning file={AUTO_TRANSLATIONS_FILE}::cannot read: {error}", file=sys.stderr)
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(key): str(value) for key, value in data.items() if isinstance(value, str)}


def auto_translation_is_safe(english: str, chinese: str) -> bool:
    """Machine translations may only swap words: same placeholders, no new quotes."""
    if not chinese.strip() or chinese == english:
        return False
    if sorted(AUTO_PLACEHOLDER_RE.findall(english)) != sorted(AUTO_PLACEHOLDER_RE.findall(chinese)):
        return False
    if chinese.count('"') != english.count('"') or chinese.count("`") != english.count("`"):
        return False
    if chinese.count("$") != english.count("$") or chinese.count("\\") != english.count("\\"):
        return False
    return True


def apply_auto_translations(text: str) -> tuple[str, int]:
    """Third layer, after the legacy dictionary and EXTRA_TRANSLATIONS."""
    auto = load_auto_translations()
    applied = 0
    for english in sorted(auto, key=len, reverse=True):
        chinese = auto[english]
        if not english or english not in text:
            continue
        if not auto_translation_is_safe(english, chinese):
            print(f"::warning::auto translation skipped (would change placeholders): {english[:80]!r}")
            continue
        count = text.count(english)
        text = text.replace(english, chinese)
        applied += count
    return text, applied


def relayout_boxes(text: str) -> tuple[str, int]:
    """Re-pad every `│ ... │` box so Chinese labels keep the right border."""
    lines = text.split("\n")
    output: list[str] = []
    fixed = 0
    index = 0
    while index < len(lines):
        line = lines[index]
        top = BOX_TOP_RE.search(line)
        if not top:
            output.append(line)
            index += 1
            continue
        width = len(top.group(2)) + 2
        output.append(line)
        index += 1
        while index < len(lines):
            current = lines[index]
            if BOX_BOTTOM_RE.search(current):
                output.append(current)
                index += 1
                break
            if current.startswith(("│", "|")):
                lead = current[0]
                rest = current[1:].rstrip()
                if rest.endswith(("│", "|")):
                    border = rest[-1]
                    rest = rest[:-1].rstrip()
                else:
                    # Older translations dropped the right border while
                    # replacing the whole "- Label ... │" tail; put it back.
                    border = "│"
                visible = ANSI_VAR_RE.sub("", rest)
                pad = width - 2 - display_width(visible)
                if pad < 0:
                    pad = 0
                output.append(f"{lead}{rest}{' ' * pad}{border}")
                fixed += 1
                index += 1
                continue
            output.append(current)
            index += 1
    return "\n".join(output), fixed


def postprocess_xui(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []

    install_old = "bash <(curl -Ls https://raw.githubusercontent.com/kakbga/3x-ui/main/install.sh)"
    install_new = "bash <(curl -Ls https://raw.githubusercontent.com/kakbga/3x-ui/main/install-cn.sh)"
    if install_old in text:
        text = text.replace(install_old, install_new)
        notes.append("install entry point -> install-cn.sh")
    else:
        notes.append("install entry point not found; left as upstream")

    legacy_old = "https://raw.githubusercontent.com/kakbga/3x-ui/v$tag_version/install.sh"
    legacy_old_braced = "https://raw.githubusercontent.com/kakbga/3x-ui/v${tag_version}/install.sh"
    legacy_new = "https://raw.githubusercontent.com/kakbga/3x-ui/main/install-cn.sh"
    for old_url in (legacy_old_braced, legacy_old):
        if old_url in text:
            text = text.replace(old_url, legacy_new)
            notes.append("legacy install -> install-cn.sh")
            break

    if UPDATE_MENU_RE.search(text):
        text = UPDATE_MENU_RE.sub(lambda _match: UPDATE_MENU_CN, text, count=1)
        notes.append("update_menu() updates x-ui-cn.sh")
    else:
        notes.append("update_menu() not found; left as upstream")

    # Upstream x-ui.sh calls LOGW "..." but never defines LOGW, so those
    # warnings die with "command not found". The English source stays untouched;
    # add a working warning logger to the Chinese copy only.
    if 'LOGW "' in text and "LOGW()" not in text:
        anchor = 'function LOGI() {\n    echo -e "${green}[INF] $* ${plain}"\n}\n'
        if anchor in text:
            text = text.replace(
                anchor,
                anchor + '\nfunction LOGW() {\n    echo -e "${yellow}[WRN] $* ${plain}"\n}\n',
                1,
            )
            notes.append("added the missing LOGW warning helper")

    return text, notes


def postprocess_install(text: str) -> tuple[str, list[str]]:
    notes: list[str] = []
    # The official installer fetches the fork's menu script and installs it as
    # /usr/bin/x-ui. For the Chinese copy that script is x-ui-cn.sh, so the
    # installed management menu is Chinese too.
    old = "https://raw.githubusercontent.com/kakbga/3x-ui/${script_ref}/x-ui.sh"
    new = "https://raw.githubusercontent.com/kakbga/3x-ui/main/x-ui-cn.sh"
    if old in text:
        text = text.replace(old, new, 1)
        notes.append("installs x-ui-cn.sh as /usr/bin/x-ui")
    else:
        notes.append("x-ui.sh fetch URL not found; left as upstream")
    return text, notes


def add_header(text: str, output: str) -> str:
    header = (
        f"# 本文件是官方 {output.replace('-cn', '')} 的完整中文副本，"
        "由 tools/localize-shell-scripts.py 生成。\n"
        f"# {HEADER_MARKER}：请勿手工修改；上游更新后由同步工作流重新生成。\n"
        "# 官方仓库脚本保持英文原版，供 CI 回归测试使用。\n"
    )
    newline = text.find("\n")
    if newline < 0:
        return header + text
    return text[: newline + 1] + header + text[newline + 1 :]


def remaining_english_display_lines(text: str) -> list[str]:
    leftovers: list[str] = []
    for line in text.splitlines():
        if CJK_RE.search(line):
            continue
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        if not re.search(r'(echo -e "|read -rp "|printf ")', line):
            continue
        quoted = re.search("[\"']([^\"']{4,})[\"']", line)
        if quoted and re.search(r"[A-Za-z]{3,}", ANSI_VAR_RE.sub("", quoted.group(1))):
            leftovers.append(stripped)
    return leftovers


def load_dictionary(path: Path) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data:
        raise RuntimeError(f"{path} is not a non-empty JSON object")
    return data


def generate(
    source: Path,
    dictionary: dict[str, str],
    kind: str,
    output: str,
) -> tuple[str, dict[str, object]]:
    original = source.read_text(encoding="utf-8")
    text, translated, skipped = translate_lines(original, dictionary)
    text, extras = apply_extras(text)
    text, auto_applied = apply_auto_translations(text)
    stats: dict[str, object] = {
        "translated_lines": translated,
        "extra_fragments": extras,
        "auto_fragments": auto_applied,
        "skipped_unsafe": skipped,
    }
    if kind == "xui":
        text, menu_message, menu_count = localize_menu(text)
        if text is None:
            raise RuntimeError(menu_message)
        text, box_fixed = relayout_boxes(text)
        text, notes = postprocess_xui(text)
        stats["menu_message"] = menu_message
        stats["menu_entries"] = menu_count
        stats["usage_box_lines"] = box_fixed
    else:
        text, box_fixed = relayout_boxes(text)
        text, notes = postprocess_install(text)
        stats["usage_box_lines"] = box_fixed
    stats["notes"] = notes
    text = add_header(text, output)
    return text, stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate install-cn.sh and x-ui-cn.sh from the English sources.",
    )
    parser.add_argument("--check", action="store_true", help="verify the copies are up to date")
    parser.add_argument("source_dir", nargs="?", default=".")
    parser.add_argument("output_dir", nargs="?")
    args = parser.parse_args()

    source_dir = Path(args.source_dir)
    output_dir = Path(args.output_dir) if args.output_dir else source_dir
    tool_dir = Path(__file__).resolve().parent

    stale: list[str] = []
    for source_name, output_name, dictionary_name, kind in TARGETS:
        source = source_dir / source_name
        if not source.is_file():
            print(f"error: {source} not found", file=sys.stderr)
            return 2
        dictionary_path = tool_dir / dictionary_name
        if not dictionary_path.is_file():
            print(f"error: {dictionary_path} not found", file=sys.stderr)
            return 2
        dictionary = load_dictionary(dictionary_path)
        try:
            generated, stats = generate(source, dictionary, kind, output_name)
        except RuntimeError as error:
            print(f"::warning file={source_name}::{error}; leaving {output_name} untouched")
            return 1
        output = output_dir / output_name
        if args.check:
            if output.is_file() and output.read_text(encoding="utf-8") == generated:
                print(f"{output_name}: up to date")
            else:
                print(f"{output_name}: stale; run tools/localize-shell-scripts.py", file=sys.stderr)
                stale.append(output_name)
            continue

        output_dir.mkdir(parents=True, exist_ok=True)
        output.write_text(generated, encoding="utf-8", newline="\n")
        leftovers = remaining_english_display_lines(generated)
        print(
            f"{output_name}: {stats['translated_lines']} translated lines, "
            f"{stats['extra_fragments']} extra fragments"
            + (f", {stats['auto_fragments']} auto fragments" if stats.get("auto_fragments") else "")
            + (
                f", {stats['menu_message']}, {stats['usage_box_lines']} usage-box lines padded"
                if kind == "xui"
                else ""
            )
        )
        for note in stats["notes"]:
            print(f"  - {note}")
        skipped_unsafe = stats.get("skipped_unsafe") or []
        if skipped_unsafe:
            print(f"  - {len(skipped_unsafe)} dictionary entry skipped: it would have changed shell code")
            for line in skipped_unsafe[:5]:
                print(f"      {line[:110]}")
        if leftovers:
            print(f"  - {len(leftovers)} display line(s) still English (upstream changed them)")
            for line in leftovers[:5]:
                print(f"      {line[:110]}")

    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
