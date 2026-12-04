#!/usr/bin/env bash
# 3x-ui 中文安装向导（外层包装）
#
# 官方 install.sh / update.sh 保持纯英文原版：上游的 Go 回归测试会抽取这些脚本里的
# 函数并匹配其英文输出（如 "Unable to read webBasePath"、"Database migration
# failed"），一旦翻译就会让 `go test ./...` 失败。因此本脚本不修改、不复制、不翻译
# 官方脚本，而是在外层完成中文交互：
#   * 用中文收集端口、数据库、账号、SSL 等选择；
#   * 把选择翻译成官方脚本本来就支持的环境变量（XUI_PANEL_PORT、XUI_SSL_MODE …）；
#   * 以 XUI_NONINTERACTIVE=1 调用官方 install.sh，官方脚本自身的英文交互提示不会
#     出现，但其英文日志原样保留（便于对照上游文档排错）。
# 安装完成后可选用同样的方式把中文管理菜单 x-ui-cn 安装到 /usr/local/bin。
#
# 用法：
#   sudo bash install-cn.sh               # 安装本仓库最新正式版
#   sudo bash install-cn.sh --dev         # 安装本仓库滚动开发版（dev-latest）
#   sudo bash install-cn.sh v1.0.9        # 安装指定版本
#   bash install-cn.sh --dry-run          # 只走一遍中文问答并打印配置，不安装
#   bash install-cn.sh --help             # 查看帮助
#
# 可用环境变量覆盖（主要用于调试）：
#   XUI_INSTALLER      本地官方 install.sh 路径
#   XUI_INSTALLER_URL  官方 install.sh 下载地址
#   XUI_CN_MENU_URL    中文管理菜单 x-ui-cn.sh 下载地址
#   XUI_SKIP_MENU=1    安装完成后不安装中文管理菜单

set -uo pipefail

readonly FORK_REPO="kakbga/3x-ui"
readonly RAW_MAIN="https://raw.githubusercontent.com/${FORK_REPO}/main"
readonly DEFAULT_INSTALLER_URL="${RAW_MAIN}/install.sh"
readonly MENU_URL="${RAW_MAIN}/x-ui-cn.sh"
readonly MENU_TARGET="/usr/local/bin/x-ui-cn"
readonly XUI_FOLDER="${XUI_MAIN_FOLDER:-/usr/local/x-ui}"
readonly XUI_BIN="${XUI_FOLDER}/x-ui"
readonly RESULT_FILE="/etc/x-ui/install-result.env"

# 只在输出到终端时上色，写日志/重定向时保持纯文本。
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
die() {
    fail "$*"
    exit 1
}

cleanup() {
    if [[ -n "${tmp_installer:-}" ]]; then
        rm -f -- "$tmp_installer"
    fi
    if [[ -n "${tmp_menu:-}" ]]; then
        rm -f -- "$tmp_menu"
    fi
}
trap cleanup EXIT

usage() {
    cat <<'EOF'
3x-ui 中文安装向导

用法：
  sudo bash install-cn.sh [选项] [版本号]

选项：
  --dev            安装滚动开发版（dev-latest），随上游 main 更新
  --tag <版本号>   安装指定版本，例如 --tag v1.0.9
  --dry-run        只走一遍中文问答并打印将要使用的配置，不下载、不安装
  -h, --help       显示本帮助

示例：
  sudo bash install-cn.sh
  sudo bash install-cn.sh --dev
  sudo bash install-cn.sh v1.0.9

说明：
  官方 install.sh 保持英文原版并通过本脚本的环境变量驱动；
  中文管理菜单安装后可用 `sudo x-ui-cn` 打开。
EOF
}

init_defaults() {
    DRY_RUN=0
    TAG=""
    INSTALLER=""
    INSTALL_ENV=()
    INSTALL_UNSET=()
    INSTALL_COMMAND=()
    tmp_installer=""
    tmp_menu=""
    PANEL_PORT=""
    DB_MODE="sqlite"
    DB_DSN=""
    SSL_MODE="none"
    SSL_DOMAIN=""
    ACME_EMAIL=""
    ACME_PORT=""
    CUSTOM_CERT=""
    CUSTOM_KEY=""
    IPV6_ADDR=""
    SERVER_IP=""
    WEB_PATH=""
    ADMIN_USER=""
    ADMIN_PASS=""
    ENABLE_FAIL2BAN="false"
    INSTALL_MENU=1
}

banner() {
    printf '\n'
    ok "════════════════════════════════════════════"
    ok "        3X-UI 中文安装向导（install-cn）"
    ok "════════════════════════════════════════════"
    info "  仓库：https://github.com/${FORK_REPO}"
    info "  本向导只做中文问答，安装动作全部由官方 install.sh 完成。"
    if [[ $DRY_RUN -eq 0 ]]; then
        warn "  提示：官方脚本的安装日志仍为英文，这是刻意保持的原版行为。"
    fi
}

parse_args() {
    while (($#)); do
        case "$1" in
            -h | --help)
                usage
                exit 0
                ;;
            --dry-run)
                DRY_RUN=1
                ;;
            --dev)
                TAG="dev"
                ;;
            --tag)
                shift
                [[ $# -gt 0 ]] || die "--tag 需要一个版本号参数，例如 --tag v1.0.9"
                TAG="$1"
                ;;
            --tag=*)
                TAG="${1#--tag=}"
                ;;
            -*)
                die "未知参数：$1（使用 --help 查看用法）"
                ;;
            *)
                [[ -z $TAG ]] || die "只能指定一个版本号，已使用：$TAG"
                TAG="$1"
                ;;
        esac
        shift
    done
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

# 保证中文问答从终端读取：`curl ... | bash` 时 stdin 是管道，不是键盘。
ensure_tty() {
    [[ -t 0 ]] && return 0
    if [[ -r /dev/tty ]]; then
        exec < /dev/tty
        return 0
    fi
    return 1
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

valid_ipv4() {
    local value="$1" octet
    local -a octets=()
    [[ $value =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]] || return 1
    IFS=. read -r -a octets <<< "$value"
    for octet in "${octets[@]}"; do
        ((10#$octet <= 255)) || return 1
    done
}

valid_domain() {
    local domain="$1"
    [[ ${#domain} -ge 4 && ${#domain} -le 253 ]] || return 1
    [[ $domain == *.* ]] || return 1
    [[ $domain =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] || return 1
    [[ $domain != *..* ]]
}

valid_username() {
    [[ $1 =~ ^[A-Za-z0-9_.@-]{3,32}$ ]]
}

valid_password() {
    local password="$1"
    [[ ${#password} -ge 8 && ${#password} -le 128 ]] || return 1
    [[ $password != *[[:space:]]* ]]
}

# 输出规范化后的访问路径（/name/）；无效时返回非 0。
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

preflight() {
    if [[ "$(id -u)" != "0" ]]; then
        die "需要 root 权限：请使用 sudo bash install-cn.sh"
    fi
    if ! command -v curl > /dev/null 2>&1 && ! command -v wget > /dev/null 2>&1; then
        die "缺少 curl 或 wget，无法下载安装脚本。请先安装其一，例如：apt install -y curl"
    fi
    if [[ -x $XUI_BIN ]]; then
        warn "检测到已安装的面板：$XUI_BIN"
        info "升级已有面板请使用 x-ui-cn 的「更新面板」；继续本向导会按全新安装重新部署。"
        confirm_zh "仍要继续吗？" n || exit 0
    fi
}

choose_port() {
    printf '\n'
    info "① 面板端口"
    info "   1. 自动选择随机空闲端口（推荐）"
    info "   2. 手动指定端口"
    local choice answer
    ask choice "请选择 [1]：" "1" || return 1
    case "$choice" in
        2)
            while true; do
                ask answer "请输入面板端口（1-65535）：" "" || return 1
                if ! valid_port "$answer"; then
                    warn "端口无效，请输入 1-65535 之间的数字。"
                    continue
                fi
                answer="${answer#"${answer%%[!0]*}"}"
                if port_in_use "$answer"; then
                    warn "端口 ${answer} 已被占用。"
                    confirm_zh "仍然使用该端口吗？" n || continue
                fi
                PANEL_PORT="$answer"
                return 0
            done
            ;;
        *)
            PANEL_PORT=""
            ;;
    esac
}

choose_database() {
    printf '\n'
    info "② 数据库"
    info "   1. SQLite（默认，客户端数量 < 500 时推荐）"
    info "   2. 在本机安装 PostgreSQL（客户端多、节点多时推荐）"
    info "   3. 使用已有的 PostgreSQL 服务器（需要输入 DSN）"
    local choice dsn
    ask choice "请选择 [1]：" "1" || return 1
    case "$choice" in
        2)
            DB_MODE="postgres-local"
            ;;
        3)
            while true; do
                ask dsn "请输入 PostgreSQL DSN：" "" || return 1
                if [[ $dsn == postgres://* || $dsn == postgresql://* ]] &&
                    [[ $dsn == *@*/* ]] &&
                    [[ $dsn != *[[:space:]]* ]]; then
                    DB_MODE="postgres-external"
                    DB_DSN="$dsn"
                    return 0
                fi
                warn "DSN 无效。格式示例：postgres://user:pass@127.0.0.1:5432/xui?sslmode=disable"
                confirm_zh "重新输入？" y || return 1
            done
            ;;
        *)
            DB_MODE="sqlite"
            ;;
    esac
}

choose_account() {
    printf '\n'
    info "③ 面板登录账号与访问路径（直接回车表示自动生成强随机值）"
    local answer normalized
    ask answer "登录用户名（回车自动生成）：" "" || return 1
    if [[ -n $answer ]]; then
        if valid_username "$answer"; then
            ADMIN_USER="$answer"
        else
            warn "用户名需为 3-32 位字母、数字或 _ . @ -，已改为自动生成。"
        fi
    fi
    while true; do
        ask_secret answer "登录密码（至少 8 位且不含空格，回车自动生成）：" || return 1
        [[ -z $answer ]] && break
        if valid_password "$answer"; then
            ADMIN_PASS="$answer"
            break
        fi
        warn "密码需至少 8 位且不含空格，请重新输入（回车自动生成）。"
    done
    ask answer "面板访问路径（如 mypanel，回车自动生成）：" "" || return 1
    if [[ -n $answer ]]; then
        if normalized=$(normalize_webpath "$answer"); then
            WEB_PATH="$normalized"
        else
            warn "访问路径无效（仅允许字母、数字、_ . -，用单个 / 分段），已改为自动生成。"
        fi
    fi
}

choose_domain_ssl() {
    SSL_MODE="domain"
    local domain email port
    while true; do
        ask domain "请输入面板域名（例如 panel.example.com）：" "" || return 1
        valid_domain "$domain" && break
        warn "域名格式无效，请重新输入。"
    done
    SSL_DOMAIN="$domain"
    ask email "Let's Encrypt 注册邮箱（回车跳过）：" "" || return 1
    ACME_EMAIL="$email"
    ask port "ACME HTTP-01 验证端口 [80]：" "80" || return 1
    if ! valid_port "$port"; then
        warn "端口无效，改用 80。"
        port="80"
    fi
    ACME_PORT="$port"
}

choose_ip_ssl() {
    SSL_MODE="ip"
    local answer
    info "IP 证书会使用官方脚本自动检测到的公网 IPv4 地址。"
    ask answer "如需强制指定公网 IPv4（回车跳过）：" "" || return 1
    if [[ -n $answer ]]; then
        if valid_ipv4 "$answer"; then
            SERVER_IP="$answer"
        else
            warn "IPv4 格式无效，已忽略，由官方脚本自动检测。"
            SERVER_IP=""
        fi
    fi
    ask answer "如服务器有固定 IPv6，可填写完整地址（回车跳过）：" "" || return 1
    if [[ -z $answer ]]; then
        IPV6_ADDR=""
    elif [[ $answer == *:* && $answer =~ ^[0-9A-Fa-f:.]+$ ]]; then
        IPV6_ADDR="$answer"
    else
        warn "IPv6 格式看起来无效，已忽略；可稍后在官方菜单中为 IP 证书补充 IPv6。"
        IPV6_ADDR=""
    fi
}

choose_custom_ssl() {
    SSL_MODE="custom"
    local cert key domain
    while true; do
        ask cert "证书文件（fullchain/chain）的绝对路径：" "" || return 1
        if [[ -f $cert && -r $cert && -s $cert ]]; then
            break
        fi
        warn "文件不存在、不可读或为空：$cert"
    done
    while true; do
        ask key "私钥文件（private key）的绝对路径：" "" || return 1
        if [[ -f $key && -r $key && -s $key ]]; then
            break
        fi
        warn "文件不存在、不可读或为空：$key"
    done
    ask domain "证书对应的域名（用于显示访问地址，回车跳过）：" "" || return 1
    CUSTOM_CERT="$cert"
    CUSTOM_KEY="$key"
    SSL_DOMAIN="$domain"
}

choose_ssl() {
    printf '\n'
    info "④ SSL 证书"
    info "   1. Let's Encrypt 域名证书（90 天，自动续期，需要 80 端口可访问）"
    info "   2. Let's Encrypt IP 证书（约 6 天，自动续期，需要 80 端口可访问）"
    info "   3. 暂不配置（面板走 HTTP，仅建议在反向代理或 SSH 隧道之后使用）"
    info "   4. 使用已有证书文件（安装完成后自动导入）"
    local choice
    ask choice "请选择 [2]：" "2" || return 1
    case "$choice" in
        1 | domain) choose_domain_ssl ;;
        3 | none)
            SSL_MODE="none"
            warn "已选择不配置 SSL：登录凭据与 Cookie 将以明文传输，请配合反向代理或 SSH 隧道。"
            ;;
        4 | custom) choose_custom_ssl ;;
        2 | ip | "") choose_ip_ssl ;;
        *)
            warn "无效选择，按 IP 证书处理。"
            choose_ip_ssl
            ;;
    esac
}

choose_extras() {
    printf '\n'
    info "⑤ IP 限制（Fail2ban）"
    info "   为面板的「IP 限制」功能安装 Fail2ban 规则，可自动封禁异常来源。"
    if confirm_zh "是否启用 IP 限制（Fail2ban）？" n; then
        ENABLE_FAIL2BAN="true"
    else
        ENABLE_FAIL2BAN="false"
    fi

    printf '\n'
    info "⑥ 中文管理菜单"
    if [[ ${XUI_SKIP_MENU:-0} == "1" ]]; then
        INSTALL_MENU=0
        info "   XUI_SKIP_MENU=1，安装完成后不安装 x-ui-cn。"
    elif confirm_zh "安装完成后是否安装中文管理菜单（x-ui-cn）？" y; then
        INSTALL_MENU=1
    else
        INSTALL_MENU=0
    fi
}

collect_all() {
    choose_port || return 1
    choose_database || return 1
    choose_account || return 1
    choose_ssl || return 1
    choose_extras || return 1
    return 0
}

print_plan() {
    printf '\n'
    ok "---------------- 安装配置确认 ----------------"
    if [[ -n $PANEL_PORT ]]; then
        info "  面板端口：$PANEL_PORT"
    else
        info "  面板端口：随机（由官方脚本挑选空闲端口）"
    fi
    case "$DB_MODE" in
        postgres-local) info "  数据库：PostgreSQL（本机安装）" ;;
        postgres-external) info "  数据库：PostgreSQL（外部服务器）" ;;
        *) info "  数据库：SQLite" ;;
    esac
    if [[ -n $ADMIN_USER ]]; then
        info "  登录用户名：$ADMIN_USER（密码已设置）"
    else
        info "  登录凭据：自动生成 10 位随机用户名与密码"
    fi
    if [[ -n $WEB_PATH ]]; then
        info "  访问路径：$WEB_PATH"
    else
        info "  访问路径：自动生成 18 位随机路径"
    fi
    case "$SSL_MODE" in
        domain) info "  SSL：Let's Encrypt 域名证书（$SSL_DOMAIN）" ;;
        ip) info "  SSL：Let's Encrypt IP 证书" ;;
        custom) info "  SSL：安装完成后导入已有证书（$CUSTOM_CERT）" ;;
        *) info "  SSL：不启用（仅 HTTP）" ;;
    esac
    if [[ $ENABLE_FAIL2BAN == "true" ]]; then
        info "  IP 限制（Fail2ban）：启用"
    else
        info "  IP 限制（Fail2ban）：不启用"
    fi
    if [[ -n $TAG ]]; then
        info "  安装版本：$TAG"
    else
        info "  安装版本：本仓库最新正式版"
    fi
    if [[ $INSTALL_MENU -eq 1 ]]; then
        info "  中文管理菜单：安装到 $MENU_TARGET"
    else
        info "  中文管理菜单：不安装"
    fi
    ok "----------------------------------------------"
}

build_install_env() {
    INSTALL_ENV=("XUI_NONINTERACTIVE=1")
    INSTALL_UNSET=()

    if [[ -n $PANEL_PORT ]]; then
        INSTALL_ENV+=("XUI_PANEL_PORT=$PANEL_PORT")
    else
        # 官方脚本用 ${XUI_PANEL_PORT+x} 判断是否自定义端口，空值会让它报错，
        # 因此随机端口时必须把该变量从子进程环境里移除。
        INSTALL_UNSET+=("XUI_PANEL_PORT")
    fi

    case "$DB_MODE" in
        postgres-local)
            INSTALL_ENV+=("XUI_DB_TYPE=postgres")
            INSTALL_UNSET+=("XUI_DB_DSN")
            ;;
        postgres-external)
            INSTALL_ENV+=("XUI_DB_TYPE=postgres" "XUI_DB_DSN=$DB_DSN")
            ;;
        *)
            INSTALL_ENV+=("XUI_DB_TYPE=sqlite")
            INSTALL_UNSET+=("XUI_DB_DSN")
            ;;
    esac

    if [[ -n $ADMIN_USER ]]; then
        INSTALL_ENV+=("XUI_USERNAME=$ADMIN_USER")
    fi
    if [[ -n $ADMIN_PASS ]]; then
        INSTALL_ENV+=("XUI_PASSWORD=$ADMIN_PASS")
    fi
    if [[ -n $WEB_PATH ]]; then
        INSTALL_ENV+=("XUI_WEB_BASE_PATH=$WEB_PATH")
    fi
    if [[ -n $SERVER_IP ]]; then
        INSTALL_ENV+=("XUI_SERVER_IP=$SERVER_IP")
    fi

    case "$SSL_MODE" in
        domain)
            INSTALL_ENV+=("XUI_SSL_MODE=domain" "XUI_DOMAIN=$SSL_DOMAIN")
            if [[ -n $ACME_EMAIL ]]; then
                INSTALL_ENV+=("XUI_ACME_EMAIL=$ACME_EMAIL")
            fi
            if [[ -n $ACME_PORT ]]; then
                INSTALL_ENV+=("XUI_ACME_HTTP_PORT=$ACME_PORT")
            fi
            ;;
        ip)
            INSTALL_ENV+=("XUI_SSL_MODE=ip")
            if [[ -n $IPV6_ADDR ]]; then
                INSTALL_ENV+=("XUI_SSL_IPV6=$IPV6_ADDR")
            fi
            ;;
        custom | none | *)
            INSTALL_ENV+=("XUI_SSL_MODE=none")
            ;;
    esac

    INSTALL_ENV+=("XUI_ENABLE_FAIL2BAN=$ENABLE_FAIL2BAN")
}

print_dry_run() {
    printf '\n'
    warn "演练模式（--dry-run）：以下内容不会真正执行。"
    build_install_command
    info "  实际将执行的命令："
    local item
    for item in "${INSTALL_COMMAND[@]}"; do
        case "$item" in
            XUI_PASSWORD=*) info "    XUI_PASSWORD=********" ;;
            *) info "    $item" ;;
        esac
    done
    if [[ $SSL_MODE == custom ]]; then
        info "  安装后：$XUI_BIN cert -webCert $CUSTOM_CERT -webCertKey $CUSTOM_KEY"
    fi
    if [[ $INSTALL_MENU -eq 1 ]]; then
        info "  安装后：下载 x-ui-cn.sh 并安装到 $MENU_TARGET"
    fi
}

# 本脚本所在目录；通过 `bash -s`（curl | bash）或进程替换执行时没有真实文件，
# 此时返回失败，由调用方改用下载路径。
script_directory() {
    local source="${BASH_SOURCE[0]:-}"
    [[ -n $source && -f $source ]] || return 1
    cd -- "$(dirname -- "$source")" 2> /dev/null && pwd
}

resolve_installer() {
    local script_dir local_script
    script_dir=$(script_directory) || script_dir=""
    local_script="${script_dir}/install.sh"

    if [[ -n ${XUI_INSTALLER:-} ]]; then
        [[ -f $XUI_INSTALLER ]] || die "XUI_INSTALLER 指定的文件不存在：$XUI_INSTALLER"
        INSTALLER="$XUI_INSTALLER"
        info "使用指定的官方安装脚本：$INSTALLER"
        return 0
    fi

    if [[ -n $script_dir && -f $local_script ]] && grep -Fq "$FORK_REPO" "$local_script"; then
        INSTALLER="$local_script"
        info "使用仓库内的官方安装脚本：$INSTALLER"
        return 0
    fi
    if [[ -n $script_dir && -f $local_script ]]; then
        warn "仓库内的 install.sh 尚未指向本仓库，改为下载本仓库版本。"
    fi

    local url="${XUI_INSTALLER_URL:-$DEFAULT_INSTALLER_URL}"
    info "正在下载官方安装脚本：$url"
    tmp_installer=$(mktemp) || die "无法创建临时文件，安装已中止。"
    if ! fetch_url "$url" "$tmp_installer"; then
        die "下载官方安装脚本失败，请检查网络或 GitHub 访问是否正常。"
    fi
    if ! grep -q 'install_x-ui()' "$tmp_installer"; then
        die "下载到的内容不是官方安装脚本（可能被网络或代理拦截）。"
    fi
    INSTALLER="$tmp_installer"
    ok "官方安装脚本已就绪。"
}

# 组装官方安装脚本的调用命令：env [-u NAME]… KEY=VALUE… bash <install.sh> [tag]
# 用数组而不是字符串，避免密码、路径里的特殊字符被 shell 二次解释。
build_install_command() {
    local item
    INSTALL_COMMAND=(env)
    if ((${#INSTALL_UNSET[@]})); then
        for item in "${INSTALL_UNSET[@]}"; do
            INSTALL_COMMAND+=(-u "$item")
        done
    fi
    INSTALL_COMMAND+=("${INSTALL_ENV[@]}" bash "${INSTALLER:-<官方 install.sh>}")
    if [[ -n $TAG ]]; then
        INSTALL_COMMAND+=("$TAG")
    fi
}

run_installer() {
    build_install_command

    printf '\n'
    info "开始执行官方安装脚本（以下为官方英文原始日志）："
    printf '\n'
    if ! "${INSTALL_COMMAND[@]}" < /dev/null; then
        fail "官方安装脚本执行失败。"
        info "常见原因：GitHub 访问受限、端口被占用、依赖安装失败、数据库连接失败。"
        info "修正后可直接重新运行本向导（sudo bash install-cn.sh）。"
        return 1
    fi
    ok "官方安装脚本执行完成。"
}

restart_panel() {
    if [[ -f /etc/alpine-release ]]; then
        rc-service x-ui restart
        return
    fi
    if command -v systemctl > /dev/null 2>&1; then
        systemctl restart x-ui
        return
    fi
}

verify_install() {
    if [[ ! -x $XUI_BIN ]]; then
        warn "未在 $XUI_BIN 找到面板程序，安装可能没有完成，请检查上面的官方日志。"
        return 0
    fi
    local version
    version=$("$XUI_BIN" -v 2> /dev/null || true)
    ok "面板程序已就位：${version:-未知版本}"
}

apply_custom_certificate() {
    [[ $SSL_MODE == custom ]] || return 0
    printf '\n'
    info "正在导入已有证书…"
    if ! "$XUI_BIN" cert -webCert "$CUSTOM_CERT" -webCertKey "$CUSTOM_KEY"; then
        warn "证书导入失败；面板仍可正常使用，稍后可通过官方菜单（第 20 项）重新配置。"
        return 0
    fi
    local current
    current=$("$XUI_BIN" setting -getCert true 2> /dev/null | awk -F': ' '/^cert: /{print $2; exit}')
    if [[ $current != "$CUSTOM_CERT" ]]; then
        warn "无法确认证书已写入面板设置（当前值：${current:-空}），请稍后在官方菜单中核对。"
    else
        ok "证书已写入面板设置。"
    fi
    restart_panel || warn "重启面板失败，请稍后手动重启。"
    rewrite_access_url
}

# 读取 install-result.env 中的单个变量（该文件由官方脚本写入，值为 shell 引号格式；
# 这里用到的端口和访问路径不含特殊字符，直接按 KEY=VALUE 读取即可）。
result_value() {
    local key="$1"
    awk -v key="$key" -F= '$1 == key { sub(/^[^=]*=/, ""); print; exit }' "$RESULT_FILE" 2> /dev/null
}

# 自定义证书时官方脚本仍按 HTTP 写了访问地址，这里把 install-result.env 里
# 的 XUI_ACCESS_URL 修正为 https，避免 MOTD 显示错误地址。
rewrite_access_url() {
    [[ -r $RESULT_FILE ]] || return 0
    local port path host url
    port=$(result_value XUI_PANEL_PORT)
    path=$(result_value XUI_WEB_BASE_PATH)
    host="${SSL_DOMAIN:-${SERVER_IP:-}}"
    [[ -n $port && -n $host ]] || return 0
    url="https://${host}:${port}/${path#/}"
    if grep -q '^XUI_ACCESS_URL=' "$RESULT_FILE" 2> /dev/null; then
        sed -i "s#^XUI_ACCESS_URL=.*#XUI_ACCESS_URL=${url}#" "$RESULT_FILE" 2> /dev/null || true
    fi
}

install_cn_menu() {
    [[ $INSTALL_MENU -eq 1 ]] || return 0
    printf '\n'
    local source_script script_dir
    script_dir=$(script_directory) || script_dir=""
    source_script="${script_dir}/x-ui-cn.sh"
    info "正在安装中文管理菜单：$MENU_TARGET"
    if [[ -n $script_dir && -f $source_script ]]; then
        if install -m 755 "$source_script" "$MENU_TARGET"; then
            ok "中文管理菜单已安装：sudo x-ui-cn"
        else
            warn "安装中文管理菜单失败，稍后可手动复制 x-ui-cn.sh 到 $MENU_TARGET。"
        fi
        return 0
    fi

    tmp_menu=$(mktemp) || {
        warn "无法创建临时文件，跳过中文管理菜单安装。"
        return 0
    }
    if ! fetch_url "${XUI_CN_MENU_URL:-$MENU_URL}" "$tmp_menu"; then
        warn "下载中文管理菜单失败，跳过安装。"
        return 0
    fi
    if ! grep -q 'XUI_CN_GENERATED' "$tmp_menu"; then
        warn "下载到的内容不是中文管理脚本（缺少生成标记），跳过安装。"
        return 0
    fi
    if install -m 755 "$tmp_menu" "$MENU_TARGET"; then
        ok "中文管理菜单已安装：sudo x-ui-cn"
    else
        warn "安装中文管理菜单失败，稍后可手动复制 x-ui-cn.sh 到 $MENU_TARGET。"
    fi
}

print_summary() {
    printf '\n'
    ok "════════════════════════════════════════════"
    ok "            3X-UI 安装完成"
    ok "════════════════════════════════════════════"
    if [[ -r $RESULT_FILE ]]; then
        (
            # shellcheck disable=SC1090
            . "$RESULT_FILE"
            printf '  面板地址：%s\n' "${XUI_ACCESS_URL:-未知}"
            printf '  登录用户名：%s\n' "${XUI_USERNAME:-未知}"
            printf '  登录密码：%s\n' "${XUI_PASSWORD:-未知}"
            printf '  面板端口：%s\n' "${XUI_PANEL_PORT:-未知}"
            printf '  访问路径：%s\n' "${XUI_WEB_BASE_PATH:-未知}"
            printf '  数据库：%s\n' "${XUI_DB_TYPE:-未知}"
            printf '  API Token：%s\n' "${XUI_API_TOKEN:-未知}"
        )
        warn "请立即把上面的密码与 API Token 保存到安全位置，之后不会再次完整显示。"
    else
        info "未找到安装结果文件（$RESULT_FILE），可用 sudo x-ui-cn 查看面板设置。"
    fi
    if [[ -x $MENU_TARGET ]]; then
        printf '\n'
        ok "此后运行  sudo x-ui-cn  即可打开中文管理菜单。"
    fi
    printf '\n'
}

main() {
    init_defaults
    parse_args "$@"
    banner

    if [[ $DRY_RUN -eq 0 ]]; then
        preflight
        ensure_tty || die "无法从终端读取输入：请直接在终端中运行（例如 sudo bash install-cn.sh）。"
    fi

    collect_all || die "读取输入失败，安装已取消。"
    print_plan
    build_install_env

    if [[ $DRY_RUN -eq 1 ]]; then
        print_dry_run
        return 0
    fi

    confirm_zh "确认按以上配置开始安装吗？" y || {
        info "已取消安装。"
        return 0
    }

    resolve_installer || exit 1
    run_installer || exit 1
    verify_install
    apply_custom_certificate
    install_cn_menu
    print_summary
    return 0
}

# 只有直接执行时才进入主流程；被 source 时仅提供函数（便于本地测试）。
# `curl ... | bash -s` 时 BASH_SOURCE 未定义，也按“直接执行”处理。
if [[ -z "${BASH_SOURCE[0]:-}" || "${BASH_SOURCE[0]}" == "$0" ]]; then
    main "$@"
fi
