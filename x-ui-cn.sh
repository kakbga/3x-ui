#!/usr/bin/env bash
# 3x-ui 中文管理菜单（外层包装）
#
# 本脚本不修改、不翻译官方脚本，只调用官方提供的程序：
#   * /usr/local/x-ui/x-ui      面板二进制：setting / cert / -v
#   * /usr/bin/x-ui             官方管理脚本：update / install / uninstall / 菜单
# 服务启停由 systemd（Linux）或 rc-service（Alpine）完成，与官方脚本做法一致；
# 官方脚本的英文输出原样保留，以便对照上游文档排错。
#
# 用法：
#   sudo x-ui-cn          # 打开中文管理菜单（安装向导会把它装到 /usr/local/bin）
#   sudo bash x-ui-cn.sh  # 在仓库目录内直接运行
#
# 可用环境变量覆盖（主要用于自定义安装位置）：
#   XUI_MAIN_FOLDER    面板安装目录，默认 /usr/local/x-ui
#   XUI_OFFICIAL_CLI   官方管理脚本路径，默认 /usr/bin/x-ui
#   XUI_LOG_FOLDER     日志目录，默认 /var/log/x-ui

set -uo pipefail

readonly FORK_REPO="kakbga/3x-ui"
readonly RAW_MAIN="https://raw.githubusercontent.com/${FORK_REPO}/main"
readonly OFFICIAL_INSTALL_URL="${RAW_MAIN}/install-cn.sh"

XUI_FOLDER="${XUI_MAIN_FOLDER:-/usr/local/x-ui}"
XUI_BIN="${XUI_FOLDER}/x-ui"
OFFICIAL_CLI="${XUI_OFFICIAL_CLI:-/usr/bin/x-ui}"
LOG_FOLDER="${XUI_LOG_FOLDER:-/var/log/x-ui}"

C_RED=$'\033[0;31m'
C_GREEN=$'\033[0;32m'
C_YELLOW=$'\033[0;33m'
C_PLAIN=$'\033[0m'
if [[ ! -t 1 ]]; then
    C_RED=""
    C_GREEN=""
    C_YELLOW=""
    C_PLAIN=""
fi
readonly C_RED C_GREEN C_YELLOW C_PLAIN

info() { printf '%s\n' "$*"; }
ok() { printf '%s%s%s\n' "$C_GREEN" "$*" "$C_PLAIN"; }
warn() { printf '%s%s%s\n' "$C_YELLOW" "$*" "$C_PLAIN"; }
fail() { printf '%s%s%s\n' "$C_RED" "$*" "$C_PLAIN" >&2; }

is_docker() {
    [[ -f /.dockerenv ]] || [[ ${XUI_IN_DOCKER:-} == "true" ]]
}

is_alpine() {
    [[ -f /etc/alpine-release ]]
}

service_manager_present() {
    if is_alpine; then
        command -v rc-service > /dev/null 2>&1
    else
        command -v systemctl > /dev/null 2>&1
    fi
}

service_action() {
    local action="$1"
    if is_alpine; then
        rc-service x-ui "$action"
        return
    fi
    systemctl "$action" x-ui
}

require_root() {
    if [[ "$(id -u)" != "0" ]]; then
        fail "该操作需要 root 权限，请使用：sudo x-ui-cn"
        return 1
    fi
}

require_installed() {
    if [[ ! -x $XUI_BIN ]]; then
        fail "未检测到面板程序（$XUI_BIN），可能尚未安装。"
        info "请先运行中文安装向导：sudo bash install-cn.sh"
        return 1
    fi
}

ask() {
    local __var="$1" __prompt="$2" __default="${3:-}" __answer=""
    if ! IFS= read -rp "$__prompt" __answer; then
        printf '\n' >&2
        return 1
    fi
    if [[ -z $__answer ]]; then
        __answer="$__default"
    fi
    printf -v "$__var" '%s' "$__answer"
}

ask_secret() {
    local __var="$1" __prompt="$2" __answer=""
    if ! IFS= read -rsp "$__prompt" __answer; then
        printf '\n' >&2
        return 1
    fi
    printf '\n'
    printf -v "$__var" '%s' "$__answer"
}

confirm_zh() {
    local prompt="$1" default="${2:-n}" hint="[y/N]" answer=""
    if [[ $default == y ]]; then
        hint="[Y/n]"
    fi
    while true; do
        if ! IFS= read -rp "$prompt $hint：" answer; then
            printf '\n' >&2
            return 1
        fi
        answer="${answer//[[:space:]]/}"
        case "${answer,,}" in
            y | yes | 是) return 0 ;;
            n | no | 否) return 1 ;;
            '')
                [[ $default == y ]] && return 0
                return 1
                ;;
            *) warn "请输入 y 表示是，n 表示否。" ;;
        esac
    done
}

valid_port() {
    local port="$1"
    [[ $port =~ ^[0-9]{1,5}$ ]] || return 1
    port="${port#"${port%%[!0]*}"}"
    [[ -n $port ]] || return 1
    ((10#$port >= 1 && 10#$port <= 65535))
}

valid_username() {
    [[ $1 =~ ^[A-Za-z0-9_.@-]{3,32}$ ]]
}

valid_password() {
    local password="$1"
    [[ ${#password} -ge 8 && ${#password} -le 128 ]] || return 1
    [[ $password != *[[:space:]]* ]]
}

normalize_webpath() {
    local raw="$1"
    raw="${raw#/}"
    raw="${raw%/}"
    [[ -n $raw ]] || return 1
    [[ $raw =~ ^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*$ ]] || return 1
    case "/${raw}/" in
        *"/../"* | *"/./"*) return 1 ;;
    esac
    printf '/%s/\n' "$raw"
}

port_in_use() {
    local port="$1"
    if command -v ss > /dev/null 2>&1; then
        ss -ltn 2> /dev/null | awk -v pattern=":${port}$" '$4 ~ pattern { found = 1 } END { exit !found }'
        return
    fi
    if command -v netstat > /dev/null 2>&1; then
        netstat -lnt 2> /dev/null | awk -v pattern=":${port} " '$4 ~ pattern { found = 1 } END { exit !found }'
        return
    fi
    return 1
}

fetch_url() {
    local url="$1" dest="$2"
    if command -v curl > /dev/null 2>&1; then
        curl -fLsS --retry 3 --retry-delay 2 --connect-timeout 15 -o "$dest" "$url"
        return
    fi
    if command -v wget > /dev/null 2>&1; then
        wget -q -O "$dest" --tries=3 --timeout=30 "$url"
        return
    fi
    return 1
}

settings_value() {
    local key="$1"
    "$XUI_BIN" setting -show true 2> /dev/null |
        awk -v key="$key" -F': ' '$1 == key { sub(/^[^:]*: ?/, ""); print; exit }'
}

# 调用面板二进制修改设置，并把官方原始输出转给用户。
setting_apply() {
    local output status
    output=$("$XUI_BIN" setting "$@" 2>&1)
    status=$?
    printf '%s\n' "$output"
    if ((status != 0)); then
        fail "修改失败（退出码 $status）。"
        return 1
    fi
    return 0
}

xui_pid_present() {
    command -v pgrep > /dev/null 2>&1 && pgrep -f "$XUI_BIN" > /dev/null 2>&1
}

pause() {
    printf '\n'
    read -rp "按回车返回主菜单…" || true
}

# ── 菜单渲染：与官方 x-ui.sh 保持同样的方框样式（50 列，右侧边框对齐）──
# 官方菜单是手工用空格对齐的 ASCII；中文是双宽字符，所以这里按显示列数补空格。

# 终端显示列数：ASCII 1 列，中日韩/全角字符 2 列。
# 用“字符数 + (UTF-8 字节数 - 字符数) / 2”估算：不依赖 wc -L，Alpine/BusyBox 也能用。
display_width() {
    local text="$1" chars bytes
    chars=${#text}
    bytes=$(printf '%s' "$text" | LC_ALL=C wc -c)
    printf '%s' $((chars + (bytes - chars) / 2))
}

menu_pad() {
    local visible="$1" inner="$2" width pad
    width=$(display_width "$visible")
    pad=$((inner - width))
    ((pad < 0)) && pad=0
    printf '%*s' "$pad" ''
}

readonly MENU_INNER=48

menu_rule() { printf '─%.0s' {1..48}; }
menu_border_top() { printf '╔'; menu_rule; printf '╗\n'; }
menu_border_bottom() { printf '╚'; menu_rule; printf '╝\n'; }
menu_separator() { printf '│'; menu_rule; printf '│\n'; }

menu_title() {
    local title="$1"
    printf '│  %s%s%s%s│\n' "$C_GREEN" "$title" "$C_PLAIN" "$(menu_pad "  $title" "$MENU_INNER")"
}

menu_item() {
    local number="$1" label="$2"
    printf '│  %s%s.%s %s%s│\n' \
        "$C_GREEN" "$number" "$C_PLAIN" "$label" "$(menu_pad "  ${number}. ${label}" "$MENU_INNER")"
}

xray_running() {
    if command -v pgrep > /dev/null 2>&1; then
        pgrep -f 'xray-linux' > /dev/null 2>&1
        return
    fi
    # shellcheck disable=SC2009
    ps -ef 2> /dev/null | grep -F 'xray-linux' | grep -v grep > /dev/null 2>&1
}

panel_state_text() {
    if [[ ! -x $XUI_BIN ]]; then
        printf '%s未安装%s' "$C_RED" "$C_PLAIN"
        return
    fi
    if is_docker; then
        if xui_pid_present; then
            printf '%s运行中%s' "$C_GREEN" "$C_PLAIN"
        else
            printf '%s未运行%s' "$C_YELLOW" "$C_PLAIN"
        fi
        return
    fi
    if is_alpine; then
        if rc-service x-ui status > /dev/null 2>&1; then
            printf '%s运行中%s' "$C_GREEN" "$C_PLAIN"
        else
            printf '%s未运行%s' "$C_YELLOW" "$C_PLAIN"
        fi
        return
    fi
    if ! command -v systemctl > /dev/null 2>&1; then
        printf '未知'
        return
    fi
    case "$(systemctl is-active x-ui 2> /dev/null || true)" in
        active) printf '%s运行中%s' "$C_GREEN" "$C_PLAIN" ;;
        failed) printf '%s启动失败%s' "$C_RED" "$C_PLAIN" ;;
        *) printf '%s未运行%s' "$C_YELLOW" "$C_PLAIN" ;;
    esac
}

autostart_text() {
    if [[ ! -x $XUI_BIN ]]; then
        printf '—'
        return
    fi
    if is_docker; then
        printf '由 Docker 管理'
        return
    fi
    if is_alpine; then
        if rc-update show 2> /dev/null | grep -q 'x-ui'; then
            printf '%s已启用%s' "$C_GREEN" "$C_PLAIN"
        else
            printf '%s未启用%s' "$C_RED" "$C_PLAIN"
        fi
        return
    fi
    if ! command -v systemctl > /dev/null 2>&1; then
        printf '未知'
        return
    fi
    case "$(systemctl is-enabled x-ui 2> /dev/null || true)" in
        enabled) printf '%s已启用%s' "$C_GREEN" "$C_PLAIN" ;;
        *) printf '%s未启用%s' "$C_RED" "$C_PLAIN" ;;
    esac
}

menu_status() {
    printf '面板状态：%s\n' "$(panel_state_text)"
    printf '开机自启：%s\n' "$(autostart_text)"
    if xray_running; then
        printf 'Xray 状态：%s运行中%s\n' "$C_GREEN" "$C_PLAIN"
    else
        printf 'Xray 状态：%s未运行%s\n' "$C_RED" "$C_PLAIN"
    fi
}

print_menu() {
    printf '\n'
    menu_border_top
    menu_title "3X-UI 面板管理脚本"
    menu_item "0" "退出脚本"
    menu_separator
    menu_item "1" "启动面板"
    menu_item "2" "停止面板"
    menu_item "3" "重启面板"
    menu_item "4" "重启 Xray"
    menu_separator
    menu_item "5" "查看运行状态"
    menu_item "6" "查看当前设置"
    menu_item "7" "修改面板端口"
    menu_item "8" "重置用户名和密码"
    menu_item "9" "重置面板访问路径"
    menu_item "10" "查看 / 重置 API Token"
    menu_item "11" "日志管理"
    menu_separator
    menu_item "12" "启用开机自启"
    menu_item "13" "禁用开机自启"
    menu_separator
    menu_item "14" "更新面板"
    menu_item "15" "安装面板（中文向导）"
    menu_separator
    menu_item "16" "打开官方菜单（SSL 证书等）"
    menu_item "17" "卸载面板（危险）"
    menu_border_bottom
    menu_status
}

show_status() {
    require_installed || return 1
    local version state enabled
    version=$("$XUI_BIN" -v 2> /dev/null || true)
    info "面板版本：${version:-未知}"

    if is_docker; then
        info "运行环境：Docker 容器（服务由容器管理）"
        if xui_pid_present; then
            ok "面板进程：运行中"
        else
            warn "面板进程：未运行"
        fi
        return 0
    fi

    if ! service_manager_present; then
        warn "未找到 systemctl 或 rc-service，无法读取服务状态。"
        return 0
    fi

    if is_alpine; then
        rc-service x-ui status
        return
    fi

    state=$(systemctl is-active x-ui 2> /dev/null || true)
    case "$state" in
        active) ok "面板服务：运行中" ;;
        inactive) warn "面板服务：已停止" ;;
        failed) fail "面板服务：启动失败（请查看日志）" ;;
        *) info "面板服务：${state:-未知}" ;;
    esac

    enabled=$(systemctl is-enabled x-ui 2> /dev/null || true)
    case "$enabled" in
        enabled) info "开机自启：已启用" ;;
        disabled) info "开机自启：未启用" ;;
        *) info "开机自启：${enabled:-未知}" ;;
    esac
}

show_settings() {
    require_installed || return 1
    local output port path default_credential cert_file
    if ! output=$("$XUI_BIN" setting -show true 2>&1); then
        fail "读取面板设置失败："
        printf '%s\n' "$output"
        return 1
    fi
    port=$(printf '%s\n' "$output" | awk -F': ' '/^port: /{print $2; exit}')
    path=$(printf '%s\n' "$output" | awk '/^webBasePath: /{sub(/^webBasePath: ?/, ""); print; exit}')
    default_credential=$(printf '%s\n' "$output" | awk -F': ' '/^hasDefaultCredential: /{print $2; exit}')
    if [[ -z $port || -z $path ]]; then
        warn "无法解析设置输出，以下为官方原始输出："
        printf '%s\n' "$output"
        return 0
    fi

    cert_file=$("$XUI_BIN" setting -getCert true 2> /dev/null | awk -F': ' '/^cert: /{print $2; exit}')
    info "面板端口：$port"
    info "面板访问路径：$path"
    if [[ -n $cert_file ]]; then
        ok "SSL：已启用（HTTPS）"
        info "证书文件：$cert_file"
    else
        warn "SSL：未启用（面板走 HTTP，建议配置证书，见菜单第 16 项）"
    fi
    if [[ $default_credential == "true" ]]; then
        warn "登录凭据仍是默认值，请立即用菜单第 8 项修改。"
    fi
}

start_panel() {
    require_installed || return 1
    if is_docker; then
        warn "当前在 Docker 容器内：面板是容器主进程，请在宿主机执行 docker restart <容器名>。"
        return 0
    fi
    require_root || return 1
    if service_action start; then
        sleep 1
        ok "已发送启动命令。"
        show_status
    else
        fail "启动失败，请查看日志（菜单第 11 项）。"
        return 1
    fi
}

stop_panel() {
    require_installed || return 1
    if is_docker; then
        warn "当前在 Docker 容器内：请在宿主机执行 docker stop <容器名>。"
        return 0
    fi
    require_root || return 1
    if service_action stop; then
        sleep 1
        ok "已停止面板。"
    else
        fail "停止失败，请查看日志（菜单第 11 项）。"
        return 1
    fi
}

restart_panel() {
    require_installed || return 1
    if is_docker; then
        warn "当前在 Docker 容器内：请在宿主机执行 docker restart <容器名>。"
        return 0
    fi
    require_root || return 1
    if service_action restart; then
        sleep 1
        ok "已重启面板。"
        show_status
    else
        fail "重启失败，请查看日志（菜单第 11 项）。"
        return 1
    fi
}

restart_xray() {
    require_installed || return 1
    if is_docker; then
        warn "当前在 Docker 容器内：重启容器即可重启面板与 Xray。"
        return 0
    fi
    require_root || return 1
    if service_action reload; then
        ok "已向面板发送重新加载信号，Xray 会随之重启（稍后可在日志中确认）。"
    else
        fail "发送重新加载信号失败。"
        return 1
    fi
}

change_port() {
    require_installed || return 1
    require_root || return 1
    local current port
    current=$(settings_value port)
    info "当前面板端口：${current:-未知}"
    while true; do
        ask port "请输入新的面板端口（1-65535，回车取消）：" "" || return 1
        if [[ -z $port ]]; then
            info "已取消。"
            return 0
        fi
        if ! valid_port "$port"; then
            warn "端口无效，请输入 1-65535 之间的数字。"
            continue
        fi
        port="${port#"${port%%[!0]*}"}"
        if [[ $port == "$current" ]]; then
            info "端口未变化。"
            return 0
        fi
        if port_in_use "$port"; then
            warn "端口 $port 已被占用。"
            confirm_zh "仍然使用该端口吗？" n || continue
        fi
        break
    done
    if ! setting_apply -port "$port"; then
        return 1
    fi
    if [[ $(settings_value port) == "$port" ]]; then
        ok "端口已修改为 $port。"
    else
        warn "已提交修改，但未能从面板设置中确认新端口。"
    fi
    if confirm_zh "是否立即重启面板使端口生效？" y; then
        restart_panel
    fi
}

change_credentials() {
    require_installed || return 1
    require_root || return 1
    local user pass repeat output status
    ask user "新用户名（3-32 位字母/数字/_ . @ -，回车跳过）：" "" || return 1
    if [[ -n $user ]] && ! valid_username "$user"; then
        fail "用户名格式无效。"
        return 1
    fi
    ask_secret pass "新密码（至少 8 位且不含空格，回车跳过）：" || return 1
    if [[ -n $pass ]]; then
        if ! valid_password "$pass"; then
            fail "密码需至少 8 位且不含空格。"
            return 1
        fi
        ask_secret repeat "请再次输入新密码：" || return 1
        if [[ $pass != "$repeat" ]]; then
            fail "两次输入的密码不一致，已取消。"
            return 1
        fi
    fi
    if [[ -z $user && -z $pass ]]; then
        info "未修改任何内容。"
        return 0
    fi

    local -a arguments=()
    if [[ -n $user ]]; then
        arguments+=(-username "$user")
    fi
    if [[ -n $pass ]]; then
        arguments+=(-password "$pass")
    fi
    output=$("$XUI_BIN" setting "${arguments[@]}" 2>&1)
    status=$?
    printf '%s\n' "$output"
    if ((status != 0)); then
        fail "修改登录凭据失败（退出码 $status）。"
        return 1
    fi
    ok "登录凭据已更新，请在浏览器中用新凭据重新登录。"
}

change_webpath() {
    require_installed || return 1
    require_root || return 1
    local current input normalized
    current=$(settings_value webBasePath)
    info "当前访问路径：${current:-未知}"
    ask input "新的访问路径（如 mypanel，回车取消）：" "" || return 1
    if [[ -z $input ]]; then
        info "已取消。"
        return 0
    fi
    if ! normalized=$(normalize_webpath "$input"); then
        fail "访问路径无效：仅允许字母、数字、_ . -，并用单个 / 分段。"
        return 1
    fi
    if [[ $normalized == "$current" ]]; then
        info "访问路径未变化。"
        return 0
    fi
    if ! setting_apply -webBasePath "$normalized"; then
        return 1
    fi
    if [[ $(settings_value webBasePath) == "$normalized" ]]; then
        ok "访问路径已修改为 $normalized。"
    else
        warn "已提交修改，但未能从面板设置中确认新路径。"
    fi
    if confirm_zh "是否立即重启面板使访问路径生效？" y; then
        restart_panel
    fi
}

reset_api_token() {
    require_installed || return 1
    require_root || return 1
    warn "该操作会生成新的 API Token，旧 Token 会立即失效。"
    confirm_zh "确认继续吗？" n || {
        info "已取消。"
        return 0
    }
    local output status
    output=$("$XUI_BIN" setting -getApiToken 2>&1)
    status=$?
    printf '%s\n' "$output"
    if ((status != 0)); then
        fail "生成 API Token 失败（退出码 $status）。"
        return 1
    fi
    ok "请立即保存新的 API Token。"
}

show_logs() {
    local lines=100
    if [[ ! -x $XUI_BIN ]]; then
        warn "未检测到面板程序（$XUI_BIN），仍尝试读取服务日志。"
    fi
    if is_alpine; then
        if [[ -r /var/log/messages ]]; then
            grep -F 'x-ui[' /var/log/messages | tail -n "$lines"
            return 0
        fi
    fi
    if command -v journalctl > /dev/null 2>&1 && service_manager_present; then
        journalctl -u x-ui -n "$lines" --no-pager
        return 0
    fi
    if [[ -r ${LOG_FOLDER}/3x-ui.log ]]; then
        tail -n "$lines" "${LOG_FOLDER}/3x-ui.log"
        return 0
    fi
    warn "未找到可用日志：请检查 journald 或 ${LOG_FOLDER}。"
}

enable_autostart() {
    require_installed || return 1
    if is_docker; then
        warn "在 Docker 中由容器的 restart 策略控制开机自启。"
        return 0
    fi
    require_root || return 1
    if is_alpine; then
        if rc-update add x-ui default; then
            ok "已启用开机自启。"
        else
            fail "启用开机自启失败。"
            return 1
        fi
        return 0
    fi
    if systemctl enable x-ui; then
        ok "已启用开机自启。"
    else
        fail "启用开机自启失败。"
        return 1
    fi
}

disable_autostart() {
    require_installed || return 1
    if is_docker; then
        warn "在 Docker 中请把容器的 restart 策略改为 no。"
        return 0
    fi
    require_root || return 1
    if is_alpine; then
        if rc-update del x-ui; then
            ok "已禁用开机自启。"
        else
            fail "禁用开机自启失败。"
            return 1
        fi
        return 0
    fi
    if systemctl disable x-ui; then
        ok "已禁用开机自启。"
    else
        fail "禁用开机自启失败。"
        return 1
    fi
}

update_panel() {
    require_root || return 1
    if [[ ! -x $OFFICIAL_CLI ]]; then
        fail "未找到官方管理脚本 $OFFICIAL_CLI。"
        return 1
    fi
    warn "将调用官方更新流程（update.sh），更新期间面板会短暂停止并重启。"
    warn "官方输出为英文，这是刻意保持的原版行为。"
    if ! confirm_zh "确认开始更新吗？" y; then
        info "已取消。"
        return 0
    fi
    "$OFFICIAL_CLI" update
}

install_panel() {
    require_root || return 1
    if [[ ! -x $OFFICIAL_CLI ]]; then
        fail "未找到官方管理脚本 $OFFICIAL_CLI。"
        return 1
    fi
    local script_dir local_script tmp
    script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" 2> /dev/null && pwd) || script_dir=""
    local_script="${script_dir}/install-cn.sh"
    if [[ -n $script_dir && -f $local_script ]]; then
        info "使用仓库内的中文安装向导：$local_script"
        bash "$local_script"
        return
    fi

    if ! command -v curl > /dev/null 2>&1 && ! command -v wget > /dev/null 2>&1; then
        warn "未找到 curl/wget，改用官方英文安装脚本。"
        "$OFFICIAL_CLI" install
        return
    fi
    tmp=$(mktemp) || {
        warn "无法创建临时文件，改用官方英文安装脚本。"
        "$OFFICIAL_CLI" install
        return
    }
    info "正在下载中文安装向导…"
    if fetch_url "$OFFICIAL_INSTALL_URL" "$tmp" && grep -q '中文安装向导' "$tmp"; then
        bash "$tmp"
    else
        warn "下载中文安装向导失败，改用官方英文安装脚本。"
        "$OFFICIAL_CLI" install
    fi
    rm -f -- "$tmp"
}

open_official_menu() {
    if [[ ! -x $OFFICIAL_CLI ]]; then
        fail "未找到官方管理脚本 $OFFICIAL_CLI。"
        return 1
    fi
    info "以下为官方管理菜单。SSL 证书管理在第 20 项，Cloudflare 证书在第 21 项。"
    info "按 0 退出官方菜单后会回到本中文菜单。"
    "$OFFICIAL_CLI"
}

uninstall_panel() {
    require_root || return 1
    if [[ ! -x $OFFICIAL_CLI ]]; then
        fail "未找到官方管理脚本 $OFFICIAL_CLI。"
        return 1
    fi
    warn "卸载会删除面板程序、/etc/x-ui 配置与数据库、系统服务单元，且无法恢复。"
    warn "如果只想升级，请使用菜单第 14 项「更新面板」。"
    if ! confirm_zh "确定继续卸载吗？" n; then
        info "已取消。"
        return 0
    fi
    local typed
    ask typed "请输入「卸载面板」四个字以确认：" "" || return 1
    if [[ $typed != "卸载面板" ]]; then
        fail "确认文字不匹配，已取消。"
        return 1
    fi
    info "接下来官方脚本会用英文再确认一次，请输入 y。"
    "$OFFICIAL_CLI" uninstall
}

is_menu_choice() {
    case "$1" in
        0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | q | Q) return 0 ;;
        *) return 1 ;;
    esac
}

main() {
    local choice
    while true; do
        print_menu
        # 空回车或非法输入只重新提示，不重复打印整个菜单。
        while true; do
            if ! IFS= read -rp "请选择操作 [0-17]：" choice; then
                printf '\n'
                info "已退出 3X-UI 面板管理脚本。"
                return 0
            fi
            choice="${choice//[[:space:]]/}"
            [[ -z $choice ]] && continue
            if is_menu_choice "$choice"; then
                break
            fi
            warn "无效选项，请输入 0-17。"
        done
        case "$choice" in
            1) start_panel ;;
            2) stop_panel ;;
            3) restart_panel ;;
            4) restart_xray ;;
            5) show_status ;;
            6) show_settings ;;
            7) change_port ;;
            8) change_credentials ;;
            9) change_webpath ;;
            10) reset_api_token ;;
            11) show_logs ;;
            12) enable_autostart ;;
            13) disable_autostart ;;
            14) update_panel ;;
            15) install_panel ;;
            16) open_official_menu ;;
            17) uninstall_panel ;;
            0 | q | Q) break ;;
        esac
        pause
    done
    info "已退出 3X-UI 面板管理脚本。"
}

main "$@"
