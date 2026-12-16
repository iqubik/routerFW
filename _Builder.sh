#!/bin/bash
# file: _Builder.sh
# Гарантируем, что мы работаем в папке скрипта
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

VER_NUM="4.80"
if [ -f "system/version.env" ]; then
    loaded_ver=$(grep -E '^ROUTERFW_VERSION=' "system/version.env" | head -1 | cut -d'=' -f2- | tr -d '"'\''[:space:]\r')
    [ -n "$loaded_ver" ] && VER_NUM="$loaded_ver"
fi

# Bootstrap — dict not yet available
# Функции очистки могут вызваться до загрузки словаря, поэтому сообщения здесь хардкодом.
cleanup_runtime() {
    if [[ "${DOCKER_CONFIG_CREATED:-0}" == "1" && -n "${DOCKER_CONFIG_DIR:-}" ]]; then
        rm -rf -- "$DOCKER_CONFIG_DIR"
    fi
}

cleanup_interrupt() {
    if [[ "${batch_active:-0}" == 1 ]]; then clear_batch_queue_panel; fi
    echo -e "\n${C_ERR}[INTERRUPT]${C_RST} ${L_INT_CLEAN:-[INTERRUPT]}"
    if [[ "${batch_active:-0}" == 1 ]]; then
        trap '' SIGINT SIGTERM
        cancel_batch_workers
    fi
    cleanup_runtime
    echo -e "${C_RST}"
    exit 130
}
trap cleanup_runtime EXIT
trap cleanup_interrupt SIGINT SIGTERM

# Настройка цветов ANSI
ESC=$(printf '\033')
C_KEY="${ESC}[93m"   # Bright Yellow
C_LBL="${ESC}[36m"   # Cyan/Blue
C_GRY="${ESC}[90m"   # Gray
C_VAL="${ESC}[92m"   # Bright Green
C_OK="${ESC}[92m"    # Bright Green
C_ERR="${ESC}[91m"   # Bright Red
C_RST="${ESC}[0m"    # Reset

# === CLI: lang/runtime flags in any position; strip them and keep effective args ===
effective_1="" effective_2="" effective_3="" effective_4="" effective_5="" effective_6="" effective_7="" effective_8="" effective_9=""
_cli_args=("" "$1" "$2" "$3" "$4" "$5" "$6" "$7" "$8" "$9")
_idx=1
_i=1
RUNTIME_OVERRIDE="${ROUTERFW_RUNTIME:-auto}"
RUNTIME_EXPLICIT=0
[ -n "${ROUTERFW_RUNTIME:-}" ] && RUNTIME_EXPLICIT=1
while [ $_i -le 9 ]; do
    _arg="${_cli_args[$_i]}"
    [ -z "$_arg" ] && { ((_i++)); continue; }
    if [[ "${_arg,,}" == --lang=* ]]; then
        _val="${_arg:7}"
        case "${_val^^}" in
            RU|EN|FA|ZH) FORCE_LANG="${_val^^}" ;;
            *) CLI_LANG_ERROR=1 ;;
        esac
        ((_i++))
        continue
    fi
    if [[ "${_arg,,}" == --lang || "${_arg,,}" == -l ]]; then
        _next="${_cli_args[$((_i+1))]}"
        case "${_next^^}" in
            RU|EN|FA|ZH) FORCE_LANG="${_next^^}" ;;
            *) CLI_LANG_ERROR=1 ;;
        esac
        [ -n "$_next" ] && ((_i++))
        ((_i++))
        continue
    fi
    if [[ "$_arg" == --runtime=* ]] && [ ${#_arg} -ge 11 ]; then
        _val="${_arg:10}"
        _val="${_val,,}"
        if [[ "$_val" =~ ^(auto|docker|podman)$ ]]; then
            RUNTIME_OVERRIDE="${_val,,}"
            RUNTIME_EXPLICIT=1
        else
            CLI_RUNTIME_ERROR=1
        fi
        ((_i++))
        continue
    fi
    if [[ "$_arg" == --runtime || "$_arg" == -r ]]; then
        _next="${_cli_args[$((_i+1))]}"
        _next="${_next,,}"
        if [[ -n "$_next" && "$_next" =~ ^(auto|docker|podman)$ ]]; then
            RUNTIME_OVERRIDE="${_next,,}"
            RUNTIME_EXPLICIT=1
            ((_i+=2))
            continue
        fi
        CLI_RUNTIME_ERROR=1
        [ -n "$_next" ] && ((_i++))
        ((_i++))
        continue
    fi
    eval "effective_$_idx=\"\$_arg\""
    ((_idx++))
    ((_i++))
    [ $_idx -gt 9 ] && break
done

# === ЯЗЫКОВОЙ МОДУЛЬ ===
# AUTO только если язык не задан из CLI
FORCE_LANG="${FORCE_LANG^^}"
case "$FORCE_LANG" in RU|EN|FA|ZH) ;; *) FORCE_LANG="AUTO" ;; esac
SYS_LANG="EN"
ru_score=0

if [[ "$FORCE_LANG" == AUTO ]]; then
    # Предварительные переменные для лога детекции (будут перезаписаны в словаре, но нужны дефолты)
    L_CHK_ENV="Environment LANG"
    L_CHK_LOCALE="System Locale"
    L_CHK_TZ="Timezone Check"
    L_CHK_WSL="WSL: Windows UI lang"

    # 1. Проверка переменной окружения LANG (4 балла)
    if [[ "$LANG" == *"ru"* ]]; then
        ((ru_score+=4))
        L_CHK_ENV_RES="${C_OK}RU${C_RST} [+4]"
    else
        L_CHK_ENV_RES="${C_ERR}EN${C_RST}"
    fi

    # 2. Проверка команды locale (3 балла)
    if command -v locale >/dev/null 2>&1; then
        if locale | grep -qi "ru_RU"; then
            ((ru_score+=3))
            L_CHK_LOCALE_RES="${C_OK}RU${C_RST} [+3]"
        else
            L_CHK_LOCALE_RES="${C_ERR}EN${C_RST}"
        fi
    fi

    # 3. Проверка временной зоны (2 балла)
    if [ -f /etc/timezone ]; then
        if grep -qi "Moscow\|Europe/Russian" /etc/timezone; then
            ((ru_score+=2))
            L_CHK_TZ_RES="${C_OK}RU${C_RST} [+2]"
        fi
    elif command -v timedatectl >/dev/null 2>&1; then
        if timedatectl | grep -qi "Moscow"; then
            ((ru_score+=2))
            L_CHK_TZ_RES="${C_OK}RU${C_RST} [+2]"
        fi
    fi
    [ -z "$L_CHK_TZ_RES" ] && L_CHK_TZ_RES="${C_ERR}EN${C_RST}"

    # 4. В WSL: системная локаль Windows (5 баллов) — Get-WinSystemLocale отражает язык системы, в отличие от CurrentUICulture (в WSL даёт en)
    _win_locale=""
    if [ $ru_score -lt 5 ] && grep -qi microsoft /proc/version 2>/dev/null; then
        if command -v powershell.exe >/dev/null 2>&1; then
            _win_locale=$(powershell.exe -NoProfile -NonInteractive -Command '(Get-WinSystemLocale).Name' </dev/null 2>/dev/null | tr -d '\r\n')
        fi
        if [[ "$_win_locale" == *"ru"* ]]; then
            ((ru_score+=5))
            L_CHK_WSL_RES="${C_OK}RU${C_RST} [+5]"
        else
            L_CHK_WSL_RES="${C_ERR}EN${C_RST}"
        fi
    fi

    # Логика суждения
    if [ $ru_score -ge 5 ]; then SYS_LANG="RU"; fi

    # Match whole locale tags, not substrings. Do not select Simplified
    # Chinese for zh-TW/HK/MO or Iranian Persian for Dari (fa-AF).
    locale_interface_language() {
        local tag="${1,,}"
        tag="${tag%%.*}"
        tag="${tag%%@*}"
        tag="${tag//_/-}"
        case "$tag" in
            fa|fa-ir) printf '%s' FA ;;
            zh-cn|zh-sg|zh-hans|zh-hans-*) printf '%s' ZH ;;
        esac
    }

    _posix_locale="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
    _extra_lang=$(locale_interface_language "$_posix_locale")
    case "${_posix_locale,,}" in
        ''|c|c.*|posix|en|en[-_]*)
            [ -n "$_extra_lang" ] || _extra_lang=$(locale_interface_language "$_win_locale") ;;
    esac
    [ -z "$_extra_lang" ] || SYS_LANG="$_extra_lang"
else
    SYS_LANG="$FORCE_LANG"
fi
REQUESTED_LANG="$SYS_LANG"

# === СЛОВАРЬ (DICTIONARY) ===
load_lang() {
    local line key val
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ -z "$line" || "$line" == \#* ]] && continue
        key="${line%%=*}"
        val="${line#*=}"
        val="${val//\{C_VAL\}/$C_VAL}"
        val="${val//\{C_RST\}/$C_RST}"
        val="${val//\{C_ERR\}/$C_ERR}"
        val="${val//\{C_GRY\}/$C_GRY}"
        val="${val//\{C_LBL\}/$C_LBL}"
        val="${val//\{C_KEY\}/$C_KEY}"
        val="${val//\{C_OK\}/$C_OK}"
        printf -v "$key" '%s' "$val"
    done < "$1"
}

select_language_dictionary() {
    SYS_LANG="$REQUESTED_LANG"
    LANG_FILE="system/lang/${SYS_LANG,,}.env"
    if [ ! -f "$LANG_FILE" ]; then
        SYS_LANG=EN
        LANG_FILE=system/lang/en.env
    fi
    export SYS_LANG
    [ ! -f "$LANG_FILE" ] || load_lang "$LANG_FILE"
}

select_language_dictionary
[ -n "${CLI_LANG_ERROR:-}" ] && echo -e "${L_CLI_ERR_LANG}" && exit 1
if [ -n "${CLI_RUNTIME_ERROR:-}" ]; then
    printf '%s[CLI] %s%s\n' "$C_ERR" "${L_CLI_ERR_RUNTIME}" "$C_RST"
    exit 1
fi


# Явный выбор не запускает определение языка и не печатает его диагностику.
if [ "$FORCE_LANG" == "AUTO" ]; then
    echo -e "${C_LBL}[INIT]${C_RST} $L_DETECT_TITLE"
    echo -e "  ${C_GRY}-${C_RST} ${L_CHK_ENV}${L_CHK_ENV_RES}"
    if [ -n "$L_CHK_LOCALE_RES" ]; then
        echo -e "  ${C_GRY}-${C_RST} ${L_CHK_LOCALE}${L_CHK_LOCALE_RES}"
    fi
    echo -e "  ${C_GRY}-${C_RST} ${L_CHK_TZ}${L_CHK_TZ_RES}"
    if [ -n "$L_CHK_WSL_RES" ]; then
        echo -e "  ${C_GRY}-${C_RST} ${L_CHK_WSL}${L_CHK_WSL_RES}"
    fi
    echo -e "${C_LBL}[INIT]${C_RST} ${L_VERDICT} ${C_OK}${L_LANG_NAME}${C_RST} ($L_DETECT_SCORE ${ru_score}/10)"
else
    echo -e "${C_LBL}[INIT]${C_RST} $L_DETECT_FORCED ${C_VAL}${SYS_LANG}${C_RST}"
fi
echo ""

# === КОНФИГУРАЦИЯ ===
PROJECT_DIR=$(pwd)  # Должно быть выше всего, что использует пути
export DOCKER_BUILDKIT=1
BUILD_MODE="IMAGE"
UPDATE_CACHE=''
if [[ -z "$effective_1" && -z ${ROUTERFW_NO_UPDATE:-} && -f system/check_update.sh ]]; then
    UPDATE_CACHE=tmp/routerfw-update-sh-v2.txt
    if [[ -z ${ROUTERFW_TEST_MODE:-} && -t 1 ]] && mkdir -p tmp 2>/dev/null; then
        bash system/check_update.sh "$VER_NUM" "$UPDATE_CACHE" </dev/null >/dev/null 2>&1 &
    fi
fi
echo -e "$L_INIT_ENV"

CONTAINER_RUNTIME=""
CONTAINER_LABEL=""
COMPOSE_LABEL=""
CONTAINER_CMD=(docker)
COMPOSE_CMD=(docker compose)
COMPOSE_FILES=()
COMPOSE_DOWN_REMOVE_ORPHANS=1
PODMAN_WINDOWS_DOCKERFILE_FIX=0
WINDOWS_PODMAN_QUEUE_PROVIDER=0
PODMAN_MACHINE_HINT=""
RUNTIME_ERROR_MESSAGE_1=""
RUNTIME_ERROR_MESSAGE_2=""
RUNTIME_ERROR_MESSAGE_3=""
ROUTERFW_RUNTIME="${RUNTIME_OVERRIDE,,}"
RUNTIME_READY=0
DOCKER_CONFIG_CREATED=0
DOCKER_CONFIG_DIR=""
DOCKER_WINDOWS_BRIDGE=0

clear_menu_screen() {
    # Очистка только для меню; команды CLI и перенаправленный вывод не трогаем.
    if [[ -z "${CLI_CMD:-}" && -z "${ROUTERFW_NO_CLS:-}" &&
          -t 1 ]] && { [[ -t 0 ]] || [[ ${1:-} == output-tty ]]; } &&
       [[ ${TERM:-dumb} != dumb || -n ${WT_SESSION:-} || ( -z ${TERM:-} && -n ${WSL_INTEROP:-} ) ]]; then
        local clear_term=${TERM:-dumb}
        local -a clear_args=(-x)
        [[ "$clear_term" != dumb ]] || clear_term=xterm-256color
        # В Windows Terminal очистка с -x оставляет старую прокрутку
        # на экране. Используем тот же полный clear, что работает вручную.
        if [[ -n ${WT_SESSION:-} || -n ${WSL_INTEROP:-} || -n ${WSL_DISTRO_NAME:-} ||
              ${DOCKER_WINDOWS_BRIDGE:-0} == 1 ]]; then
            clear_args=()
        fi
        if ! TERM="$clear_term" command clear "${clear_args[@]}" 2>/dev/null; then
            # Минимальная система без ncurses или записи для TERM.
            printf '\033[H\033[2J\033[H'
        fi
    fi
}

is_wsl_environment() {
    grep -qi microsoft /proc/version 2>/dev/null
}

write_compose_env_file() {
    local env_file="$1"
    {
        printf 'SYS_LANG=%s\n' "${SYS_LANG:-EN}"
        printf 'SELECTED_CONF=%s\n' "${SELECTED_CONF:-}"
        printf 'COMPOSE_PROJECT_NAME=%s\n' "${COMPOSE_PROJECT_NAME:-}"
        printf 'HOST_OUTPUT_DIR=%s\n' "${HOST_OUTPUT_DIR:-}"
        printf 'HOST_PKGS_DIR=%s\n' "${HOST_PKGS_DIR:-}"
        printf 'HOST_PATCHES_DIR=%s\n' "${HOST_PATCHES_DIR:-}"
        printf 'HOST_FILES_DIR=%s\n' "${HOST_FILES_DIR:-}"
        printf 'ROUTERFW_BUILD_RUN_ID=%s\n' "${ROUTERFW_BUILD_RUN_ID:-}"
        printf 'ROUTERFW_SRC_PREBUILT=%s\n' "${ROUTERFW_SRC_PREBUILT:-}"
        printf 'ROUTERFW_SB_SHARED_DL=%s\n' "${ROUTERFW_SB_SHARED_DL:-0}"
        printf 'ROUTERFW_SRC_PREBUILT_HOST_TOOLS=%s\n' "${ROUTERFW_SRC_PREBUILT_HOST_TOOLS:-}"
        printf 'ROUTERFW_SRC_PREBUILT_TOOLCHAIN=%s\n' "${ROUTERFW_SRC_PREBUILT_TOOLCHAIN:-}"
        printf 'ROUTERFW_SRC_PREBUILT_LLVM=%s\n' "${ROUTERFW_SRC_PREBUILT_LLVM:-}"
        printf 'ROUTERFW_BIND_RW_SUFFIX=%s\n' "${ROUTERFW_BIND_RW_SUFFIX:-}"
        printf 'ROUTERFW_BIND_RO_SUFFIX=%s\n' "${ROUTERFW_BIND_RO_SUFFIX:-}"
        printf 'ROUTERFW_BIND_PROFILES_SUFFIX=%s\n' "${ROUTERFW_BIND_PROFILES_SUFFIX:-}"
    } > "$env_file"
}

compose_files_for() {
    local base="$1"
    COMPOSE_FILES=("$base")
    if [ "$CONTAINER_RUNTIME" = "podman" ]; then
        case "$base" in
            system/docker-compose.yaml)
                COMPOSE_FILES+=("system/podman-compose.yaml")
                ;;
            system/docker-compose-src.yaml)
                COMPOSE_FILES+=("system/podman-compose-src.yaml")
                ;;
        esac
    fi
}

run_compose() {
    local base="$1"
    shift
    # Старые podman-compose умеют --remove-orphans у up, но не у down.
    # Снимаем только этот флаг у проектной очистки; тома и exit-код не трогаем.
    if [[ "${CONTAINER_RUNTIME:-}" == podman && "${COMPOSE_DOWN_REMOVE_ORPHANS:-1}" == 0 &&
          "${1:-}" == -p && "${3:-}" == down && "${4:-}" == --remove-orphans ]]; then
        local cleanup_project="$2"
        shift 4
        set -- -p "$cleanup_project" down "$@"
    fi
    local compose_args=()
    local env_args=()
    local compose_env_file=""
    local compose_output_file=""
    local compose_attempt=1
    local compose_max_attempts=3
    local compose_status=0
    local -a compose_deadline=()
    if [ -n "${compose_call_timeout:-}" ]; then
        compose_deadline=(timeout --foreground --kill-after=5 "$compose_call_timeout")
    fi
    local f COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-routerfw}"
    # podman-compose 1.0.x подставляет переменные раньше, чем обрабатывает -p.
    if [[ "${1:-}" == -p && -n "${2:-}" ]]; then COMPOSE_PROJECT_NAME=$2; fi
    compose_files_for "$base"
    if [ "$CONTAINER_RUNTIME" = "podman" ]; then
        # Windows Compose получает эту часть окружения через --env-file; env ниже нужен нативному Compose.
        local ROUTERFW_BIND_RW_SUFFIX=:z ROUTERFW_BIND_RO_SUFFIX=:ro,z ROUTERFW_BIND_PROFILES_SUFFIX=:ro,z
        env_args=(
            "COMPOSE_PROJECT_NAME=$COMPOSE_PROJECT_NAME"
            "ROUTERFW_BIND_RW_SUFFIX=:z"
            "ROUTERFW_BIND_RO_SUFFIX=:ro,z"
            "ROUTERFW_BIND_PROFILES_SUFFIX=:ro,z"
        )
    fi
    if [ "${DOCKER_WINDOWS_BRIDGE:-0}" = "1" ]; then
        compose_env_file=".routerfw-compose-env-$$-$RANDOM"
        write_compose_env_file "$compose_env_file"
        compose_args+=(--env-file "$compose_env_file")
        # Тот же дефект Windows podman-compose 1.6.0, что и в BAT: C: ошибочно считают URL.
        if [[ "${PODMAN_WINDOWS_DOCKERFILE_FIX:-0}" == 1 && "${1:-}" == -p ]]; then
            case "${3:-}" in
                build|up|run)
                    local dockerfile="" compose_arg
                    for compose_arg in "${@:4}"; do
                        case "$base/$compose_arg" in
                            system/docker-compose.yaml/builder-openwrt) dockerfile=system/dockerfile ;;
                            system/docker-compose.yaml/builder-oldwrt) dockerfile=system/dockerfile.legacy ;;
                            system/docker-compose-src.yaml/builder-src-openwrt) dockerfile=system/src.dockerfile ;;
                            system/docker-compose-src.yaml/builder-src-oldwrt) dockerfile=system/src.dockerfile.legacy ;;
                        esac
                        [[ -z "$dockerfile" ]] || break
                    done
                    [[ -z "$dockerfile" ]] || compose_args+=("--podman-build-args=-f $dockerfile")
                    ;;
            esac
        fi
    fi
    if [ -n "${ROUTERFW_TEST_COMPOSE_LOG:-}" ]; then
        {
            if [ ${#env_args[@]} -gt 0 ]; then
                printf '%s ' "${env_args[@]}"
            fi
            printf '%s' "${COMPOSE_CMD[*]}"
            [ -n "$compose_env_file" ] && printf ' --env-file %s' "$compose_env_file"
            for f in "${COMPOSE_FILES[@]}"; do
                printf ' -f %s' "$f"
            done
            for arg in "$@"; do
                printf ' %s' "$arg"
            done
            printf '\n'
        } >> "$ROUTERFW_TEST_COMPOSE_LOG"
        [ -n "$compose_env_file" ] && rm -f -- "$compose_env_file"
        return 0
    fi
    for f in "${COMPOSE_FILES[@]}"; do
        compose_args+=(-f "$f")
    done
    if [[ "$base" == system/docker-compose.yaml && -n "${batch_compose_override:-}" ]]; then
        compose_args+=(-f "$batch_compose_override")
    fi
    if [ "${DOCKER_WINDOWS_BRIDGE:-0}" = "1" ]; then
        # An interactive container must inherit real terminal handles. Piping its
        # output through tee breaks Windows/WSL console interop (menuconfig/shell).
        # Keep the captured/retry route for non-interactive build commands only.
        if [[ "${COMPOSE_LABEL:-}" == docker*compose* ]]; then
            compose_args+=(--ansi always)
        fi
        local interactive_arg
        for interactive_arg in "$@"; do
            case "$interactive_arg" in
                -it|-ti|--tty|--interactive)
                    "${compose_deadline[@]}" env "${env_args[@]}" "${COMPOSE_CMD[@]}" "${compose_args[@]}" "$@"
                    compose_status=$?
                    [ -z "$compose_env_file" ] || rm -f -- "$compose_env_file"
                    return "$compose_status"
                    ;;
            esac
        done
        # Таймаутная очистка не делает повторов; Windows-потомок не должен
        # держать промежуточный pipe tee после завершения клиента.
        if [[ -n "${compose_call_timeout:-}" ]]; then
            "${compose_deadline[@]}" env "${env_args[@]}" "${COMPOSE_CMD[@]}" "${compose_args[@]}" "$@"
            compose_status=$?
            rm -f -- "$compose_env_file"
            return "$compose_status"
        fi
        while :; do
            compose_output_file=".routerfw-compose-output-$$-$RANDOM.log"
            "${compose_deadline[@]}" env "${env_args[@]}" "${COMPOSE_CMD[@]}" "${compose_args[@]}" "$@" 2>&1 | tee "$compose_output_file"
            compose_status=${PIPESTATUS[0]}
            if [ -z "${compose_call_timeout:-}" ] && [ "$compose_status" -ne 0 ] \
                && [ "$compose_attempt" -lt "$compose_max_attempts" ] \
                && grep -q "UtilAcceptVsock" "$compose_output_file" 2>/dev/null; then
                rm -f -- "$compose_output_file"
                echo -e "${C_KEY}[WARN]${C_RST} $L_COMPOSE_RETRY (${compose_attempt}/${compose_max_attempts})..."
                sleep $((compose_attempt * 2))
                compose_attempt=$((compose_attempt + 1))
                continue
            fi
            rm -f -- "$compose_output_file"
            [ -n "$compose_env_file" ] && rm -f -- "$compose_env_file"
            return "$compose_status"
        done
    fi
    "${compose_deadline[@]}" env "${env_args[@]}" "${COMPOSE_CMD[@]}" "${compose_args[@]}" "$@"
    compose_status=$?
    [ -n "$compose_env_file" ] && rm -f -- "$compose_env_file"
    return "$compose_status"
}

# Capture only the non-interactive build. Keep scanner, post-build prompts and
# menuconfig/shell on their original terminal handles.
run_single_build_compose() {
    local profile="$1" mode="$2" log_root="firmware_output/.build_logs" log stamp
    shift 2
    if [[ -n "${ROUTERFW_ACCEPTANCE_PROJECT:-}" || -n "${ROUTERFW_TEST_COMPOSE_LOG:-}" ]]; then
        run_compose "$@"
        return "$?"
    fi
    mkdir -p -- "$log_root" || return 1
    stamp=$(date +%Y%m%d-%H%M%S) || return 1
    log=$(mktemp --suffix=.log "$log_root/$stamp-sh-$mode-$profile-XXXXXXXX") || return 1
    printf '%s: %s\n' "$L_LOG_HEAD_FILE" "$log"
    run_compose "$@" 2>&1 | tee -a -- "$log"
    local -a status=("${PIPESTATUS[@]}")
    if (( status[0] != 0 )); then
        return "${status[0]}"
    fi
    return "${status[1]}"
}

# Interactive Compose requires a real stdin TTY (and a direct console stdout).
# A controlling terminal can be available even when this shell's stdin is piped.
run_compose_interactive() {
    local base="$1"
    shift
    if [ -t 0 ] && [ -t 1 ]; then
        run_compose "$base" "$@"
    elif ( : <>/dev/tty ) 2>/dev/null; then
        run_compose "$base" "$@" </dev/tty >/dev/tty
    else
        printf '[ERROR] %s\n' "${L_TERM_REQUIRED}" >&2
        return 1
    fi
}

run_container() {
    "${CONTAINER_CMD[@]}" "$@"
}

# Bound discovery independently of any later build-time queue watchdog.
runtime_probe_command() {
    local -a guard=()
    if command -v timeout >/dev/null 2>&1; then
        # Keep timeout's default isolated group: TERM/KILL reaches Docker as
        # well as the Bash shim. No shared launcher group is signalled.
        guard=(timeout --kill-after=2s 10s)
    fi
    "${guard[@]}" bash -c '"$@" </dev/null; exit $?' routerfw-runtime-probe "$@"
}

configure_windows_podman_provider() {
    local version
    WINDOWS_PODMAN_QUEUE_PROVIDER=0
    PODMAN_WINDOWS_DOCKERFILE_FIX=0
    [[ "$CONTAINER_RUNTIME" == podman && "$DOCKER_WINDOWS_BRIDGE" == 1 ]] || return 0
    # podman.exe compose сам не является провайдером: Docker Compose через API
    # не присваивает метки podman-compose, необходимые для изолированной очистки.
    # Проверяем реальный ответ провайдера; строку версии самого podman не принимаем.
    if [[ "${COMPOSE_CMD[0]}" != podman-compose.exe ]] &&
       [[ "${COMPOSE_CMD[0]}" != podman.exe || "${COMPOSE_CMD[1]:-}" != compose ]]; then
        return 0
    fi
    if version=$(runtime_probe_command "${COMPOSE_CMD[@]}" --version 2>/dev/null) &&
       version=$(printf '%s\n' "$version" | tr -d '\r' |
                 grep -E '^podman-compose version [0-9]+\.[0-9]+\.[0-9]+([+.-][[:alnum:].+-]+)?$'); then
        # Несколько разных строк означают, что провайдер нельзя определить однозначно.
        if [[ "$version" != *$'\n'* ]]; then
            WINDOWS_PODMAN_QUEUE_PROVIDER=1
            if [[ "$version" == 'podman-compose version 1.6.0' ]]; then
                PODMAN_WINDOWS_DOCKERFILE_FIX=1
            fi
        fi
    fi
    return 0
}

runtime_probe() {
    runtime_probe_command "$@" >/dev/null 2>&1
}

# Keep Docker's original context store and TLS paths available while suppressing
# registry credentials in the Linux client configuration. Docker only reads
# these context/plugin stores for the build commands used by this launcher.
prepare_docker_config() {
    local original_config="${DOCKER_CONFIG:-$HOME/.docker}" name
    # docker.exe reads a Windows configuration; a /tmp path cannot stand in for
    # it. In this case leave the Windows client's selected configuration alone.
    [[ "${DOCKER_WINDOWS_BRIDGE:-0}" == 0 ]] || return 0
    if [[ -d "$original_config" ]]; then
        original_config=$(cd -- "$original_config" && pwd -P) || return 1
    else
        original_config=""
    fi
    DOCKER_CONFIG_DIR=$(mktemp -d "${TMPDIR:-/tmp}/routerfw-docker.XXXXXX") || return 1
    DOCKER_CONFIG_CREATED=1
    chmod 700 "$DOCKER_CONFIG_DIR" || return 1
    if [[ -n "$original_config" ]]; then
        for name in contexts cli-plugins; do
            if [[ -d "$original_config/$name" ]]; then
                ln -s -- "$original_config/$name" "$DOCKER_CONFIG_DIR/$name" || return 1
            fi
        done
        # Direct TLS (DOCKER_HOST/DOCKER_TLS_VERIFY) can use these default
        # names without DOCKER_CERT_PATH. Keep that lookup, not a key copy.
        if [[ -z "${DOCKER_CERT_PATH:-}" ]]; then
            for name in ca.pem cert.pem key.pem; do
                if [[ -f "$original_config/$name" ]]; then
                    ln -s -- "$original_config/$name" "$DOCKER_CONFIG_DIR/$name" || return 1
                fi
            done
        fi
    fi
    if [[ -n "$original_config" && -f "$original_config/config.json" ]]; then
        # Failing closed avoids changing the current context on parse failure.
        command -v python3 >/dev/null 2>&1 || return 1
        python3 -B - "$original_config/config.json" > "$DOCKER_CONFIG_DIR/config.json" 2>/dev/null <<'PYCFG' || return 1
import json
import sys
with open(sys.argv[1], encoding="utf-8-sig") as source:
    config = json.load(source)
if not isinstance(config, dict):
    sys.exit(1)
print(json.dumps({key: value for key, value in config.items()
                  if key.casefold() not in {"auths", "credsstore", "credhelpers"}}))
PYCFG
    else
        printf '{}\n' > "$DOCKER_CONFIG_DIR/config.json" || return 1
    fi
    chmod 600 "$DOCKER_CONFIG_DIR/config.json" || return 1
    export DOCKER_CONFIG="$DOCKER_CONFIG_DIR"
}

docker_daemon_id() {
    local id
    id=$(runtime_probe_command "${CONTAINER_CMD[@]}" info --format '{{.ID}}' 2>/dev/null) || return 1
    id=${id%$'\r'}
    [[ "$id" =~ ^[A-Za-z0-9][A-Za-z0-9:-]{4,127}$ ]] || return 1
    printf '%s\n' "$id"
}

configure_selected_docker() {
    local before after selector=active-context client=docker
    before=$(docker_daemon_id) || before=unavailable
    prepare_docker_config || { printf '%s\n' '[ROUTERFW_RUNTIME] error=docker-config' >&2; return 1; }
    runtime_probe "${CONTAINER_CMD[@]}" info ||
        { printf '%s\n' '[ROUTERFW_RUNTIME] error=docker-endpoint-unreachable' >&2; return 1; }
    after=$(docker_daemon_id) || after=unavailable
    if [[ "$before" != unavailable && "$before" != "$after" ]]; then
        printf '%s\n' '[ROUTERFW_RUNTIME] error=docker-daemon-changed' >&2
        return 1
    fi
    if [[ "${DOCKER_WINDOWS_BRIDGE:-0}" == 1 ]]; then
        client=docker.exe
        selector=windows-client
    elif [[ -n "${DOCKER_CONTEXT:-}" ]]; then selector=DOCKER_CONTEXT
    elif [[ -n "${DOCKER_HOST:-}" ]]; then selector=DOCKER_HOST
    fi
    ROUTERFW_RUNTIME_RECORD="[ROUTERFW_RUNTIME] engine=docker client=$client daemon_id=$after selector=$selector"
    printf '%s\n' "$ROUTERFW_RUNTIME_RECORD"
}


try_runtime_candidate() {
    local candidate="$1"
    RUNTIME_ERROR_MESSAGE_1=""
    RUNTIME_ERROR_MESSAGE_2=""
    RUNTIME_ERROR_MESSAGE_3=""
    case "$candidate" in
        docker)
            RUNTIME_ERROR_MESSAGE_1="$L_ERR_DOCKER"
            RUNTIME_ERROR_MESSAGE_2="$L_ERR_DOCKER_MSG"
            DOCKER_WINDOWS_BRIDGE=0
            if command -v docker >/dev/null 2>&1 && runtime_probe docker info; then
                CONTAINER_CMD=(docker)
                if runtime_probe docker compose version; then
                    COMPOSE_CMD=(docker compose)
                    COMPOSE_LABEL="docker compose"
                elif command -v docker-compose >/dev/null 2>&1 && runtime_probe docker-compose version; then
                    COMPOSE_CMD=(docker-compose)
                    COMPOSE_LABEL="docker-compose"
                else
                    RUNTIME_ERROR_MESSAGE_1="$L_ERR_COMPOSE_PROVIDER_MISSING"
                    RUNTIME_ERROR_MESSAGE_2="$L_ERR_COMPOSE_PROVIDER_MSG"
                    RUNTIME_ERROR_MESSAGE_3="$L_ERR_DOCKER_MSG"
                    return 1
                fi
            elif is_wsl_environment && command -v docker.exe >/dev/null 2>&1 && runtime_probe docker.exe info; then
                CONTAINER_CMD=(docker.exe)
                DOCKER_WINDOWS_BRIDGE=1
                if runtime_probe docker.exe compose version; then
                    COMPOSE_CMD=(docker.exe compose)
                    COMPOSE_LABEL="docker.exe compose"
                else
                    RUNTIME_ERROR_MESSAGE_1="$L_ERR_COMPOSE_PROVIDER_MISSING"
                    RUNTIME_ERROR_MESSAGE_2="$L_ERR_COMPOSE_PROVIDER_MSG"
                    RUNTIME_ERROR_MESSAGE_3="$L_ERR_DOCKER_MSG"
                    return 1
                fi
            else
                return 1
            fi
            CONTAINER_RUNTIME="docker"
            CONTAINER_LABEL="docker"
            return 0
            ;;
        podman)
            RUNTIME_ERROR_MESSAGE_1="$L_ERR_PODMAN"
            RUNTIME_ERROR_MESSAGE_2="$L_ERR_PODMAN_MSG"
            DOCKER_WINDOWS_BRIDGE=0
            local podman_cmd=()
            if command -v podman >/dev/null 2>&1; then
                podman_cmd=(podman)
            elif is_wsl_environment && command -v podman.exe >/dev/null 2>&1; then
                podman_cmd=(podman.exe)
                DOCKER_WINDOWS_BRIDGE=1
            else
                return 1
            fi
            if ! runtime_probe "${podman_cmd[@]}" info; then
                if command -v "${podman_cmd[0]}-machine" >/dev/null 2>&1; then
                    PODMAN_MACHINE_HINT=$( ( "${podman_cmd[0]}-machine" list </dev/null 2>/dev/null ) 2>/dev/null | tr -d '\r' | grep -i "Currently stopped" | head -1)
                elif runtime_probe "${podman_cmd[@]}" machine list; then
                    PODMAN_MACHINE_HINT=$( ( "${podman_cmd[@]}" machine list </dev/null 2>/dev/null ) 2>/dev/null | tr -d '\r' | grep -i "Currently stopped" | head -1)
                fi
                if [ -n "$PODMAN_MACHINE_HINT" ]; then
                    RUNTIME_ERROR_MESSAGE_1="$L_ERR_PODMAN_MACHINE_STOPPED"
                    RUNTIME_ERROR_MESSAGE_2="$L_ERR_PODMAN_MACHINE_MSG"
                fi
                return 1
            fi
            CONTAINER_RUNTIME="podman"
            CONTAINER_LABEL="podman"
            CONTAINER_CMD=("${podman_cmd[@]}")
            if [ "${podman_cmd[0]}" = "podman.exe" ] && command -v podman-compose.exe >/dev/null 2>&1 &&
                runtime_probe podman-compose.exe --version; then
                # BAT тоже предпочитает standalone: один клиент, теги и правила очистки.
                COMPOSE_CMD=(podman-compose.exe)
                COMPOSE_LABEL="podman-compose.exe"
            elif [ "${podman_cmd[0]}" = "podman.exe" ] && runtime_probe podman.exe compose version; then
                COMPOSE_CMD=(podman.exe compose)
                COMPOSE_LABEL="podman.exe compose"
            elif command -v podman-compose >/dev/null 2>&1 && runtime_probe podman-compose --version; then
                COMPOSE_CMD=(podman-compose)
                COMPOSE_LABEL="podman-compose"
            elif runtime_probe "${podman_cmd[@]}" compose version; then
                COMPOSE_CMD=("${podman_cmd[@]}" compose)
                COMPOSE_LABEL="${podman_cmd[0]} compose"
            else
                RUNTIME_ERROR_MESSAGE_1="$L_ERR_COMPOSE_PROVIDER_MISSING"
                RUNTIME_ERROR_MESSAGE_2="$L_ERR_COMPOSE_PROVIDER_MSG"
                RUNTIME_ERROR_MESSAGE_3="$L_ERR_PODMAN_MSG"
                return 1
            fi
            return 0
            ;;
    esac
    return 1
}

print_runtime_errors() {
    local msg
    if (( $# == 0 )); then
        set -- "$RUNTIME_ERROR_MESSAGE_1" "$RUNTIME_ERROR_MESSAGE_2" "$RUNTIME_ERROR_MESSAGE_3"
    fi
    for msg in "$@"; do
        if [ -n "$msg" ]; then
            echo -e "$msg"
        fi
    done
}

runtime_auto_prompt_allowed() {
    [ "$RUNTIME_EXPLICIT" -eq 0 ] || return 1
    [ -z "${effective_1:-}" ] || return 1
    [ -z "${ROUTERFW_TEST_MODE:-}" ] || return 1
    [ -z "${ROUTERFW_TEST_COMPOSE_BASE:-}" ] || return 1
    return 0
}

prompt_runtime_choice() {
    local choice
    local prompt="${L_RUNTIME_SELECT_PROMPT}"
    RUNTIME_MENU_CHOICE=""
    echo
    echo -e "${L_RUNTIME_SELECT_TITLE}"
    echo -e "  ${C_KEY}[D]${C_RST} ${L_RUNTIME_SELECT_DOCKER}"
    echo -e "  ${C_KEY}[p]${C_RST} ${L_RUNTIME_SELECT_PODMAN}"
    while true; do
        read -r -p "$(printf '%b ' "$prompt")" choice || choice="D"
        case "${choice^^}" in
            ""|D|DOCKER) RUNTIME_MENU_CHOICE="docker"; return 0 ;;
            P|PODMAN) RUNTIME_MENU_CHOICE="podman"; return 0 ;;
            *) echo -e "${L_RUNTIME_SELECT_INVALID}" ;;
        esac
    done
}

resolve_runtime() {
    if [[ -n "${ROUTERFW_TEST_MODE:-}" ]]; then
        case "$ROUTERFW_RUNTIME" in
            auto|docker)
                CONTAINER_RUNTIME="docker"
                CONTAINER_LABEL="docker"
                CONTAINER_CMD=(docker)
                if [[ "${ROUTERFW_TEST_COMPOSE_PROVIDER:-}" == "standalone" ]]; then
                    COMPOSE_CMD=(docker-compose)
                    COMPOSE_LABEL="docker-compose"
                else
                    COMPOSE_CMD=(docker compose)
                    COMPOSE_LABEL="docker compose"
                fi
                return 0
                ;;
            podman)
                CONTAINER_RUNTIME="podman"
                CONTAINER_LABEL="podman"
                CONTAINER_CMD=(podman)
                if [[ "${ROUTERFW_TEST_COMPOSE_PROVIDER:-}" == "plugin" ]]; then
                    COMPOSE_CMD=(podman compose)
                    COMPOSE_LABEL="podman compose"
                else
                    COMPOSE_CMD=(podman-compose)
                    COMPOSE_LABEL="podman-compose"
                fi
                return 0
                ;;
        esac
    fi
    case "$ROUTERFW_RUNTIME" in
        auto)
            local docker_ok=1 podman_ok=1 selected_runtime
            local docker_container_runtime docker_container_label docker_compose_label docker_bridge
            local podman_container_runtime podman_container_label podman_compose_label podman_bridge
            local docker_container_cmd=() docker_compose_cmd=() docker_errors=()
            local podman_container_cmd=() podman_compose_cmd=()

            if try_runtime_candidate docker; then
                docker_ok=0
                docker_container_runtime="$CONTAINER_RUNTIME"
                docker_container_label="$CONTAINER_LABEL"
                docker_compose_label="$COMPOSE_LABEL"
                docker_bridge="$DOCKER_WINDOWS_BRIDGE"
                docker_container_cmd=("${CONTAINER_CMD[@]}")
                docker_compose_cmd=("${COMPOSE_CMD[@]}")
            else
                docker_errors=("$RUNTIME_ERROR_MESSAGE_1" "$RUNTIME_ERROR_MESSAGE_2" "$RUNTIME_ERROR_MESSAGE_3")
            fi
            if try_runtime_candidate podman; then
                podman_ok=0
                podman_container_runtime="$CONTAINER_RUNTIME"
                podman_container_label="$CONTAINER_LABEL"
                podman_compose_label="$COMPOSE_LABEL"
                podman_bridge="$DOCKER_WINDOWS_BRIDGE"
                podman_container_cmd=("${CONTAINER_CMD[@]}")
                podman_compose_cmd=("${COMPOSE_CMD[@]}")
            fi

            if [ "$docker_ok" -eq 0 ] && [ "$podman_ok" -eq 0 ] && runtime_auto_prompt_allowed; then
                prompt_runtime_choice
                selected_runtime="$RUNTIME_MENU_CHOICE"
            elif [ "$docker_ok" -eq 0 ]; then
                selected_runtime="docker"
            elif [ "$podman_ok" -eq 0 ]; then
                selected_runtime="podman"
            fi

            case "$selected_runtime" in
                docker)
                    CONTAINER_RUNTIME="$docker_container_runtime"
                    CONTAINER_LABEL="$docker_container_label"
                    COMPOSE_LABEL="$docker_compose_label"
                    DOCKER_WINDOWS_BRIDGE="$docker_bridge"
                    CONTAINER_CMD=("${docker_container_cmd[@]}")
                    COMPOSE_CMD=("${docker_compose_cmd[@]}")
                    return 0
                    ;;
                podman)
                    CONTAINER_RUNTIME="$podman_container_runtime"
                    CONTAINER_LABEL="$podman_container_label"
                    COMPOSE_LABEL="$podman_compose_label"
                    DOCKER_WINDOWS_BRIDGE="$podman_bridge"
                    CONTAINER_CMD=("${podman_container_cmd[@]}")
                    COMPOSE_CMD=("${podman_compose_cmd[@]}")
                    return 0
                    ;;
            esac
            # Ни один движок не выбран: показываем обе независимые причины.
            echo -e "$L_ERR_RUNTIME_AUTO"
            printf '  Docker:\n'
            print_runtime_errors "${docker_errors[@]}"
            printf '  Podman:\n'
            print_runtime_errors
            exit 1
            ;;
        docker|podman)
            RUNTIME_STRICT_PROBE=1 try_runtime_candidate "$ROUTERFW_RUNTIME" && return 0
            ;;
        *)
            printf '%s\n' "${C_ERR}[CLI] ${L_CLI_ERR_RUNTIME} [${ROUTERFW_RUNTIME}]${C_RST}"
            exit 1
            ;;
    esac
    print_runtime_errors
    echo -e "${C_ERR}[RUNTIME] ${L_RUNTIME_INIT_FAILED} ${ROUTERFW_RUNTIME}${C_RST}"
    exit 1
}

fix_output_ownership() {
    local output_dir="$1"
    local comp_file="${2:-}"
    local proj_name="${3:-}"
    local service="${4:-}"
    local container_output_dir="${5:-/output}"
    local uid
    [ -d "$output_dir" ] || return 0
    [ "${DOCKER_WINDOWS_BRIDGE:-0}" = "1" ] && return 0
    if [ "$CONTAINER_RUNTIME" = "docker" ]; then
        run_compose "$comp_file" -p "$proj_name" run --rm --entrypoint chown "$service" -R "$(id -u):$(id -g)" "$container_output_dir"
    else
        [ -w "$output_dir" ] || return 1
        uid="$(id -u)"
        if find "$output_dir" -type f -print -quit | grep -q .; then
            find "$output_dir" -type f ! -writable -print -quit | grep -q . && return 1
            find "$output_dir" -type f ! -uid "$uid" -print -quit | grep -q . && return 1
        fi
        return 0
    fi
}

_runtime_cmd="$effective_1"
case "${_runtime_cmd^^}" in
    IB|IMAGE|SRC|SOURCE)
        _runtime_cmd="$effective_2"
        ;;
esac
RUNTIME_REQUIRED=1
case "${_runtime_cmd^^}" in
    HELP|-H|--HELP|STATE|S|CHECK-ALL|CHECK-CLEAR|CHECK|EDIT|E|WIZARD|W)
        RUNTIME_REQUIRED=0
        ;;
esac
[ "$RUNTIME_EXPLICIT" -eq 1 ] && RUNTIME_REQUIRED=1
[ -n "${ROUTERFW_TEST_COMPOSE_BASE:-}" ] && RUNTIME_REQUIRED=1

if [ "$RUNTIME_REQUIRED" -eq 1 ]; then
    resolve_runtime
    RUNTIME_READY=1
    configure_windows_podman_provider
    CONTAINER_RUNTIME_BIN="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}"
    export ROUTERFW_CONTAINER_RUNTIME="$CONTAINER_RUNTIME_BIN"

    if [ -n "${ROUTERFW_TEST_COMPOSE_BASE:-}" ]; then
        compose_test_args=()
        if [ -n "${ROUTERFW_TEST_COMPOSE_ARGS:-}" ]; then
            if ! command -v python3 >/dev/null 2>&1; then
                echo -e "${C_ERR}[TEST] python3 is required to parse ROUTERFW_TEST_COMPOSE_ARGS safely.${C_RST}"
                exit 1
            fi
            mapfile -d '' -t compose_test_args < <(
                ROUTERFW_TEST_COMPOSE_ARGS_PAYLOAD="$ROUTERFW_TEST_COMPOSE_ARGS" python3 -B -c '
import os
import shlex
import sys

for arg in shlex.split(os.environ.get("ROUTERFW_TEST_COMPOSE_ARGS_PAYLOAD", "")):
    sys.stdout.write(arg + "\0")
'
            )
        fi
        run_compose "$ROUTERFW_TEST_COMPOSE_BASE" "${compose_test_args[@]}"
        exit $?
    fi

    if [[ -n "${ROUTERFW_TEST_MODE:-}" ]]; then
        echo -e "  ${C_GRY}-${C_RST} ${L_INIT_DOCKER_VER}: ${C_KEY}${CONTAINER_LABEL} (TEST MODE)${C_RST}"
        echo -e "  ${C_GRY}-${C_RST} ${L_INIT_COMPOSE_VER}: ${C_KEY}${COMPOSE_LABEL} (TEST MODE)${C_RST}"
    else
        if [ "$CONTAINER_RUNTIME" = "docker" ]; then
            configure_selected_docker || exit 1
        elif [ "$CONTAINER_RUNTIME" = "podman" ]; then
            # Проверяем выбранный провайдер один раз до запуска воркеров.
            if compose_down_help=$(timeout --foreground 8 "${COMPOSE_CMD[@]}" down --help 2>&1) &&
                [[ "$compose_down_help" == *down* && "$compose_down_help" != *--remove-orphans* ]]; then
                COMPOSE_DOWN_REMOVE_ORPHANS=0
            fi
        fi

        echo -e "${C_LBL}${L_INIT_PULL}${C_RST}"
        D_VER="$("${CONTAINER_CMD[@]}" --version 2>/dev/null | head -1)"
        C_VER="$("${COMPOSE_CMD[@]}" version 2>/dev/null | head -1)"
        [ -z "$C_VER" ] && C_VER="$("${COMPOSE_CMD[@]}" --version 2>/dev/null | head -1)"
        echo -e "  ${C_GRY}-${C_RST} ${L_INIT_DOCKER_VER}: ${C_VAL}${D_VER}${C_RST}"
        echo -e "  ${C_GRY}-${C_RST} ${L_INIT_COMPOSE_VER}: ${C_VAL}${C_VER}${C_RST}"
        echo -e "${L_INIT_USING} ${CONTAINER_LABEL} + ${COMPOSE_LABEL}"
    fi
fi

# Корень
PROJECT_DIR=$(pwd)
echo -e "  ${C_GRY}-${C_RST} ${L_INIT_ROOT}: ${C_VAL}${PROJECT_DIR}${C_RST}"

echo -e "$L_INIT_NET"
echo ""

# === 0. РАСПАКОВКА ===
NEED_UNPACKER=0
[ -n "${ROUTERFW_REPAIR:-}" ] && NEED_UNPACKER=1
[ -n "${ROUTERFW_UNPACK:-}" ] && NEED_UNPACKER=1
[ -f "profiles/personal.flag" ] || NEED_UNPACKER=1
[ -f "system/version.env" ] || NEED_UNPACKER=1
[ -f "system/docker-compose.yaml" ] || NEED_UNPACKER=1
[ -f "system/lang/ru.env" ] || NEED_UNPACKER=1

if [[ -z "${ROUTERFW_TEST_MODE:-}" ]] && [ "$NEED_UNPACKER" -eq 1 ] && [ -f "_unpacker.sh" ]; then
    echo -e "$L_INIT_UNPACK"
    bash _unpacker.sh
    select_language_dictionary
fi
# Do not trigger an old unpacker just to look for a new optional dictionary.
if [[ "$REQUESTED_LANG" =~ ^(FA|ZH)$ && "$SYS_LANG" != "$REQUESTED_LANG" ]]; then
    printf '[WARN] %s\n' "${L_MISSING_LOCALE//\{LANG\}/$REQUESTED_LANG}" >&2
fi

# === 1. ИНИЦИАЛИЗАЦИЯ ПАПОК ===
check_dir() { [ ! -d "$1" ] && mkdir -p "$1"; }
check_dir "profiles"
check_dir "custom_files"
check_dir "firmware_output"
check_dir "custom_packages"
check_dir "src_packages"
check_dir "custom_patches"

# === 2. ФУНКЦИИ СБОРКИ (CORE) ===

# BEGIN SOURCE OUTPUT HELPERS
source_profile_value() {
    LC_ALL=C awk -F= -v key="$1" '
        NR == 1 { sub(/^\357\273\277/, "") }
        $0 !~ /^[[:space:]]*#/ && $1 ~ "^[[:space:]]*(export[[:space:]]+)?" key "[[:space:]]*$" {
            value = substr($0, index($0, "=") + 1)
            sub(/^[[:space:]]*"/, "", value)
            sub(/".*$/, "", value)
            gsub(/\r/, "", value)
            if (key == "SRC_ARCH" || key == "SRC_TARGET" || key == "SRC_SUBTARGET") {
                # Без исполнения профиля: снимаем одинарные кавычки и пояснение за значением.
                sub(/^[[:space:]]*\047?/, "", value)
                sub(/[\047#[:space:]].*$/, "", value)
            }
            result = value
        }
        END { print result }
    ' "$2"
}

source_output_snapshot() {
    local root="$1" file="$2" entry
    [ -d "$root" ] || return 1
    : > "$file" || return 1
    for entry in "$root"/*; do
        if [ -d "$entry" ]; then
            printf '%s\n' "${entry##*/}" >> "$file" || return 1
        fi
    done
}

source_output_new_dir() {
    local root="$1" snapshot="$2" entry found="" count=0
    [ -d "$root" ] && [ -f "$snapshot" ] && [ -r "$snapshot" ] || return 1
    for entry in "$root"/*; do
        [ -d "$entry" ] || continue
        if ! grep -Fqx "${entry##*/}" "$snapshot"; then
            found="$entry"
            count=$((count + 1))
        fi
    done
    [ "$count" -eq 1 ] || return 1
    printf '%s\n' "$found"
}

source_output_ib_enabled() {
    grep -Fxq 'CONFIG_IB=y' "$1"
}

source_output_ib_archive() {
    local archive
    source_output_ib_enabled "$1/build.config" || return 1
    archive=$(find "$1" -type f -name '*imagebuilder*.tar.zst' \
        -exec ls -t {} + 2>/dev/null | head -n 1)
    [ -n "$archive" ] || return 1
    printf '%s\n' "$archive"
}
# END SOURCE OUTPUT HELPERS

ib_batch_windows_podman_down() {
    local project=$1 label listing id
    local -a containers=() networks=()
    local -a podman=(timeout --foreground --kill-after=3 15 "${CONTAINER_CMD[@]}")
    [[ "$project" =~ ^[a-zA-Z0-9][a-zA-Z0-9_.-]*$ ]] || return 2
    label="label=io.podman.compose.project=$project"

    # Podman Compose down вызывает отдельные stop/rm даже для неприменимых
    # сервисов. На Windows это лишние SSH-запросы к машине Podman.
    listing=$("${podman[@]}" ps -a --no-trunc --filter "$label" --format '{{.ID}}') || return "$?"
    while IFS= read -r id; do
        id=${id%$'\r'}
        [[ -n "$id" ]] || continue
        [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || return 2
        containers+=("$id")
    done <<< "$listing"
    listing=$("${podman[@]}" network ls --filter "$label" --format '{{.ID}}') || return "$?"
    while IFS= read -r id; do
        id=${id%$'\r'}
        [[ -n "$id" ]] || continue
        [[ "$id" =~ ^[0-9a-f]{12,64}$ ]] || return 2
        networks+=("$id")
    done <<< "$listing"

    # Только найденные по точной метке ID; сеть не форсируем, тома не удаляем.
    if (( ${#containers[@]} )); then "${podman[@]}" rm --force --ignore "${containers[@]}" || return "$?"; fi
    if (( ${#networks[@]} )); then "${podman[@]}" network rm --ignore "${networks[@]}" || return "$?"; fi
}

ib_batch_compose_down() {
    local compose_call_timeout=30
    local cleanup_status
    local stage=$3
    if [[ -n ${ib_batch_cleanup_lock:-} ]]; then
        # Windows Podman обслуживает один SSH API: не посылаем 22 down одновременно.
        (
            flock -w 120 -E 75 9 || exit "$?"
            ib_batch_windows_podman_down "$2" 9>&-
        ) 9>>"$ib_batch_cleanup_lock"
        cleanup_status=$?
    else
        run_compose "$1" -p "$2" down --remove-orphans
        cleanup_status=$?
    fi
    if (( cleanup_status == 0 )); then return 0; fi
    printf '[ROUTERFW_IB_CLEANUP] phase=%s status=%s project=%s\n' "$stage" "$cleanup_status" "$2" >&2
    printf '[WARN] %s: %s (%s)\n' "$L_IB_BATCH_CLEANUP_FAILED" "$2" "$cleanup_status" >&2
    return "$cleanup_status"
}

ib_batch_finish_compose() {
    local status="$1" cleanup_status=0
    ib_batch_compose_down "$ib_batch_active_base" "$ib_batch_active_project" post || cleanup_status=$?
    ib_batch_active_project=""
    if (( status == 0 && cleanup_status != 0 )); then
        if [[ -n ${ib_batch_cleanup_receipt:-} ]] &&
           printf '%s\n' "$cleanup_status" > "$ib_batch_cleanup_receipt"; then
            # Сборка прошла; статус очистки — отдельный результат очереди.
            return 0
        fi
        status=$cleanup_status
    fi
    return "$status"
}

ib_batch_worker_exit() {
    local status=$?
    trap - EXIT
    trap ':' TERM INT
    if [ -n "${ib_batch_active_project:-}" ]; then
        ib_batch_finish_compose "$status"
        status=$?
    fi
    cleanup_runtime
    exit "$status"
}

build_routine() {
    local conf_file="$1"
    local p_id="${conf_file%.conf}"
    local target_var=""
    
    [[ "$BUILD_MODE" == "IMAGE" ]] && target_var="IMAGEBUILDER_URL" || target_var="SRC_BRANCH"
    
    local target_val
    target_val=$(source_profile_value "$target_var" "profiles/$conf_file")
    [ -z "$target_val" ] && { echo -e "${C_ERR}[SKIP] $target_var ${L_ERR_VAR_NF}${C_RST}"; return 1; }

    ensure_profile_dirs "$p_id" "$BUILD_MODE" || return 1

    # Строгая проверка Legacy, как в BAT файле
    local is_legacy=0
    # 1. Проверка URL (ImageBuilder) - ищем паттерн "/XX."
    if [[ "$target_val" == *"/17."* ]] || [[ "$target_val" == *"/18."* ]] || [[ "$target_val" == *"/19."* ]]; then is_legacy=1; fi
    # 2. Проверка веток (Source) - конкретные версии
    if [[ "$target_val" == *"19.07"* ]] || [[ "$target_val" == *"18.06"* ]]; then is_legacy=1; fi

    # === FIX 1: ИСПОЛЬЗУЕМ АБСОЛЮТНЫЕ ПУТИ ===
    # Это решает проблемы с монтированием в WSL
    # Export Paths
    export SELECTED_CONF="$conf_file"
    export HOST_FILES_DIR="./custom_files/$p_id"
    # [NEW] Поддержка патчей (Sync v4.32)
    export HOST_PATCHES_DIR="./custom_patches/$p_id"
    
    if [ "$BUILD_MODE" == "IMAGE" ]; then
        export HOST_OUTPUT_DIR="./firmware_output/imagebuilder/$p_id"
        export HOST_PKGS_DIR="./custom_packages/$p_id"
        local proj_name="build_$p_id"
        local comp_file="system/docker-compose.yaml"
        local container_output_dir="/output/imagebuilder/$p_id"
        [ $is_legacy -eq 1 ] && local service="builder-oldwrt" || local service="builder-openwrt"
    else
        export HOST_OUTPUT_DIR="./firmware_output/sourcebuilder/$p_id"
        export HOST_PKGS_DIR="./src_packages/$p_id"
        local proj_name="srcbuild_$p_id"
        local comp_file="system/docker-compose-src.yaml"
        local container_output_dir="/output"
        [ $is_legacy -eq 1 ] && local service="builder-src-oldwrt" || local service="builder-src-openwrt"
    fi

    # === FIX 2: Безопасное создание папок ===
    if [ -n "${ROUTERFW_ACCEPTANCE_PROJECT:-}" ]; then
        [[ "$ROUTERFW_ACCEPTANCE_PROJECT" =~ ^routerfw-accept-[0-9a-f]{12}-r[0-9]{2}$ ]] || return 2
        proj_name="$ROUTERFW_ACCEPTANCE_PROJECT"
        echo -e "${C_GRY}[ACCEPTANCE] Compose project: ${proj_name}${C_RST}"
    fi

    echo -e "${C_LBL}[BUILD]${C_RST} ${L_BUILD_TARGET} ${C_VAL}$p_id${C_RST}"

    if [[ -n "${ROUTERFW_TEST_BUILD_STATUS:-}" ]]; then
        local forced_status="${ROUTERFW_TEST_BUILD_STATUS}"
        if [[ ! "$forced_status" =~ ^[0-9]+$ ]]; then
            echo -e "${C_ERR}[TEST] Invalid ROUTERFW_TEST_BUILD_STATUS: ${forced_status}${C_RST}"
            return 1
        fi
        echo -e "${C_GRY}[TEST] Forcing build status: ${forced_status}${C_RST}"
        return "$forced_status"
    fi

    # === APK SCANNER (только IB, только если есть .apk) ===
    if [ "$BUILD_MODE" == "IMAGE" ]; then
        if [ -d "$HOST_PKGS_DIR" ] && ls "$HOST_PKGS_DIR"/*.apk 1>/dev/null 2>&1; then
            echo -e "${C_CYAN}[*] ${L_APK_FOUND}${C_RST}"
            # Извлекаем SRC_ARCH из конфига (как в ручном режиме)
            local pkg_arch
            pkg_arch=$(source_profile_value SRC_ARCH "profiles/$conf_file")
            export APK_SCANNER_LANG="$SYS_LANG"
            if [[ "${ROUTERFW_BATCH_IB:-0}" == 1 ]]; then
                if ! ROUTERFW_CONTAINER_RUNTIME="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}" \
                    bash "system/apk_scanner.sh" "$p_id" "$pkg_arch" --check-only </dev/null; then
                    printf '[ERROR] %s: %s\n' "$p_id" "$L_APK_BATCH_BLOCKED" >&2
                    return 1
                fi
            else
                ROUTERFW_CONTAINER_RUNTIME="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}" bash "system/apk_scanner.sh" "$p_id" "$pkg_arch" || {
                    echo -e "${C_YEL}[!] ${L_APK_ISSUES}: ${C_RST}"
                    read -r scan_choice
                    if [[ "$scan_choice" =~ ^[Nn]$ ]]; then
                        echo -e "${C_YEL}${L_APK_CANCELLED}${C_RST}"
                        return 1
                    fi
                }
            fi
        fi
    fi

    local ib_batch=0
    if [[ "$BUILD_MODE" == IMAGE && "${ROUTERFW_BATCH_IB:-0}" == 1 ]]; then
        ib_batch=1
        ib_batch_compose_down "$comp_file" "$proj_name" pre || return "$?"
        ib_batch_active_base="$comp_file"
        ib_batch_active_project="$proj_name"
        trap ib_batch_worker_exit EXIT
        trap 'exit 143' TERM
        trap 'exit 130' INT
    else
        run_container rm -f "${proj_name}-${service}-1" >/dev/null 2>&1
        run_compose "$comp_file" -p "$proj_name" down --remove-orphans >/dev/null 2>&1
        sleep 2
    fi

    # 4. Запуск (up, как в .bat: контейнер [project]_[service]_1; --build — свежий образ с CA)
    local output_snapshot_file=""
    if [ "$BUILD_MODE" == "SOURCE" ]; then
        output_snapshot_file=$(mktemp) || return 1
        if ! source_output_snapshot "${HOST_OUTPUT_DIR#./}" "$output_snapshot_file"; then
            rm -f "$output_snapshot_file"
            output_snapshot_file=""
        fi
    fi
    local build_status=0 ownership_status=0
    if (( ib_batch )); then
        # Waiting on a child lets the worker handle TERM immediately instead
        # of waiting for a foreground Compose client to return.
        local batch_build_flag=--build
        [[ -z "${batch_compose_override:-}" ]] || batch_build_flag=--no-build
        (
            trap - EXIT TERM INT
            run_compose "$comp_file" -p "$proj_name" up "$batch_build_flag" --force-recreate --remove-orphans \
                --exit-code-from "$service" "$service"
        ) &
        wait "$!" || build_status=$?
    else
        local single_mode=ib
        [[ "$BUILD_MODE" != SOURCE ]] || single_mode=sb
        run_single_build_compose "$p_id" "$single_mode" "$comp_file" -p "$proj_name" \
            up --build --force-recreate --remove-orphans --exit-code-from "$service" "$service" || build_status=$?
    fi

    # === FIX 3: ВОССТАНОВЛЕНИЕ ПРАВ (ext4/Linux) ===
    if [ "$build_status" -eq 0 ] && [ -d "$HOST_OUTPUT_DIR" ]; then
        # Для docker восстанавливаем владельца явно, для podman убеждаемся, что хостовый каталог доступен пользователю.
        if (( ib_batch )); then
            (
                trap - EXIT TERM INT
                fix_output_ownership "$HOST_OUTPUT_DIR" "$comp_file" "$proj_name" "$service" "$container_output_dir"
            ) &
            wait "$!" || ownership_status=$?
        else
            fix_output_ownership "$HOST_OUTPUT_DIR" "$comp_file" "$proj_name" "$service" "$container_output_dir" || ownership_status=$?
        fi
        if [ "$ownership_status" -ne 0 ]; then
            echo -e "${C_ERR}[ERROR] $L_OUTPUT_OWNER ${HOST_OUTPUT_DIR}${C_RST}"
            build_status=$ownership_status
        fi
    fi

    if (( ib_batch )); then
        # Drop only this project's runtime resources, after ownership repair.
        # Keep named caches and preserve any original nonzero build status.
        ib_batch_finish_compose "$build_status"
        return "$?"
    fi

    # 4. [NEW] "Stay in Container" logic (Only for Source Mode)
    if [ "$BUILD_MODE" == "SOURCE" ]; then
        if [ "$build_status" -eq 0 ]; then
            if [ "${CLI_CMD:-}" != "BUILD" ]; then
                echo -e "\n${L_FINISHED}"
            fi

            # === POST-BUILD: поиск *imagebuilder*.tar.zst и обновление IMAGEBUILDER_URL ===
            local ib_archive="" current_output=""
            if [ -n "$output_snapshot_file" ]; then
                current_output=$(source_output_new_dir "${HOST_OUTPUT_DIR#./}" "$output_snapshot_file" 2>/dev/null || true)
            fi
            if [ -n "$current_output" ]; then
                ib_archive=$(source_output_ib_archive "$current_output" 2>/dev/null || true)
            fi
            if [ -n "$ib_archive" ]; then
                # Нормализуем путь: убираем ведущий ./ если есть
                ib_archive="${ib_archive#./}"
                echo ""
                echo -e "${C_KEY}${L_IB_UPDATE_ASK}${C_RST}"
                printf '  %s: %s\n' "${L_IB_UPDATE_ARCHIVE}" "$ib_archive"
                printf '  %s: profiles/%s\n' "${L_IB_UPDATE_PROFILE}" "$conf_file"
                if [ -z "$CLI_CMD" ]; then
                    echo -e "${C_LBL}${L_IB_UPDATE_PROMPT}${C_RST} "
                    read -r ib_upd_choice
                else
                    ib_upd_choice="n"
                fi
                if [[ "$ib_upd_choice" =~ ^[Yy]$ ]]; then
                    local prof_path="profiles/${conf_file}"
                    local new_url_line="IMAGEBUILDER_URL=\"${ib_archive}\""
                    # После согласия перечитываем профиль: нельзя менять URL отдельно
                    # от закреплённой суммы или принимать ошибку чтения за отсутствие pin.
                    local pin_status=0
                    LC_ALL=C grep -Eq $'^(\xef\xbb\xbf)?[[:space:]]*(export[[:space:]]+)?IMAGEBUILDER_SHA256[[:space:]]*=' "$prof_path" || pin_status=$?
                    if (( pin_status == 0 )); then
                        printf '%s\n' "$L_IB_UPDATE_PINNED"
                    elif (( pin_status == 1 )); then
                        if grep -qE '^IMAGEBUILDER_URL=' "$prof_path"; then
                            sed -i -E "s|^(IMAGEBUILDER_URL=.*)$|#\1\n${new_url_line}|" "$prof_path" && echo -e "${L_IB_UPDATE_OK}"
                        else
                            # Без завершающего LF новая строка попала бы в предыдущий комментарий.
                            local last_byte
                            if last_byte=$(tail -c 1 -- "$prof_path"); then
                                [[ -z "$last_byte" ]] || new_url_line=$'\n'"$new_url_line"
                                printf '%s\n' "$new_url_line" >> "$prof_path" && echo -e "${L_IB_UPDATE_OK}"
                            fi
                        fi
                    fi
                fi
            fi
        else
            if [ "${CLI_CMD:-}" != "BUILD" ]; then
                echo -e "\n${L_BUILD_FATAL}"
            fi
        fi

        [ -z "$output_snapshot_file" ] || rm -f "$output_snapshot_file"
        
        if [ -z "$CLI_CMD" ]; then
            echo -e "${C_LBL}[SHELL]${C_RST} ${L_K_STAY}"
            read -r stay_choice
            if [[ "$stay_choice" =~ ^[Yy]$ ]]; then
                echo -e "${L_K_ENTER_SHELL}"
                echo -e "${L_K_SHELL_H3}"
                # Запускаем новый интерактивный контейнер
                run_compose_interactive "$comp_file" -p "$proj_name" run --rm -it "$service" /bin/bash
            fi
        fi
    fi

    # === ВОЗВРАЩАЕМ РЕАЛЬНЫЙ СТАТУС ===
    return $build_status    
}

is_safe_profile_token() {
    local token="$1"
    [[ -n "$token" ]] || return 1
    [[ "$token" =~ ^[A-Za-z0-9._-]+$ ]] || return 1
    [[ "$token" != *..* ]] || return 1
    [[ "$token" != */* ]] || return 1
    [[ "$token" != *\\* ]] || return 1
    return 0
}

validate_selected_conf() {
    local conf_name="$1"
    local selected_id="${conf_name%.conf}"
    selected_id=$(printf '%s' "$selected_id" | tr -d '\r')
    is_safe_profile_token "$selected_id" || {
        echo -e "${L_CLI_ERR_PROFILE} $selected_id${C_RST}"
        return 1
    }
    return 0
}

# Workers get a private process group even when the launcher has no terminal.
batch_worker_group() {
    local pid="$1" group
    [[ "$pid" =~ ^[1-9][0-9]*$ ]] || return 1
    group=$(ps -o pgid= -p "$pid" 2>/dev/null) || return 1
    [[ "${group//[[:space:]]/}" == "$pid" ]]
}

signal_batch_worker() {
    local pid="$1" signal="$2"
    batch_worker_group "$pid" && kill -s "$signal" -- "-$pid" 2>/dev/null
}

cancel_batch_workers() {
    local pid deadline=$((SECONDS + kill_grace)) any
    for pid in "${pids[@]}"; do
        signal_batch_worker "$pid" TERM || true
    done
    while (( SECONDS < deadline )); do
        any=0
        for pid in "${pids[@]}"; do
            kill -0 "$pid" 2>/dev/null && any=1
        done
        (( any )) || break
        sleep 0.25
    done
    for pid in "${pids[@]}"; do
        signal_batch_worker "$pid" KILL || true
    done
}

ensure_batch_summary_labels() {
    # Старые распаковщики могли оставить словарь без новых строк.
    # В этом случае используем запасные подписи языка меню, не английские.
    case "${SYS_LANG:-EN}" in
        RU)
            : "${L_BUILD_JOBS_PROMPT:=Сборок одновременно}"
            : "${L_BUILD_JOBS_BACK:=0 — назад}"
            : "${L_BUILD_JOBS_RETRY:=Введите целое число больше нуля или 0 для возврата.}"
            : "${L_BUILD_QUEUE_TITLE:=Параллельная сборка | Image Builder}"
            : "${L_BUILD_LOG_INDEX:=Список журналов}"
            : "${L_BUILD_SUMMARY_TITLE:=Итоги параллельной сборки}"
            : "${L_BUILD_SUMMARY_PROFILES:=Профили}"
            : "${L_BUILD_SUMMARY_ELAPSED:=Общее время}"
            : "${L_BUILD_SUMMARY_LOGS:=Журналы}"
            : "${L_BUILD_SUMMARY_OK:=Успешно}"
            : "${L_BUILD_SUMMARY_FAIL:=Ошибки}"
            : "${L_BUILD_SUMMARY_INCOMPLETE:=Не завершено}"
            : "${L_BUILD_SUMMARY_EXIT:=Код выхода}"
            ;;
        FA)
            : "${L_BUILD_JOBS_PROMPT:=تعداد ساخت هم‌زمان}"
            : "${L_BUILD_JOBS_BACK:=0 — بازگشت}"
            : "${L_BUILD_JOBS_RETRY:=عدد صحیح مثبت یا 0 برای بازگشت وارد کنید.}"
            : "${L_BUILD_QUEUE_TITLE:=ساخت موازی | Image Builder}"
            : "${L_BUILD_LOG_INDEX:=فهرست گزارش‌ها}"
            : "${L_BUILD_SUMMARY_TITLE:=خلاصهٔ ساخت موازی}"
            : "${L_BUILD_SUMMARY_PROFILES:=پروفایل‌ها}"
            : "${L_BUILD_SUMMARY_ELAPSED:=زمان کل}"
            : "${L_BUILD_SUMMARY_LOGS:=گزارش‌ها}"
            : "${L_BUILD_SUMMARY_OK:=موفق}"
            : "${L_BUILD_SUMMARY_FAIL:=ناموفق}"
            : "${L_BUILD_SUMMARY_INCOMPLETE:=ناتمام}"
            : "${L_BUILD_SUMMARY_EXIT:=کد خروج}"
            ;;
        ZH)
            : "${L_BUILD_JOBS_PROMPT:=并行构建数量}"
            : "${L_BUILD_JOBS_BACK:=0 = 返回}"
            : "${L_BUILD_JOBS_RETRY:=请输入正整数，或输入 0 返回。}"
            : "${L_BUILD_QUEUE_TITLE:=并行构建 | Image Builder}"
            : "${L_BUILD_LOG_INDEX:=日志索引}"
            : "${L_BUILD_SUMMARY_TITLE:=并行构建汇总}"
            : "${L_BUILD_SUMMARY_PROFILES:=配置}"
            : "${L_BUILD_SUMMARY_ELAPSED:=总耗时}"
            : "${L_BUILD_SUMMARY_LOGS:=日志}"
            : "${L_BUILD_SUMMARY_OK:=成功}"
            : "${L_BUILD_SUMMARY_FAIL:=失败}"
            : "${L_BUILD_SUMMARY_INCOMPLETE:=未完成}"
            : "${L_BUILD_SUMMARY_EXIT:=退出代码}"
            ;;
        *)
            : "${L_BUILD_JOBS_PROMPT:=Simultaneous builds}"
            : "${L_BUILD_JOBS_BACK:=0 = back}"
            : "${L_BUILD_JOBS_RETRY:=Enter a positive whole number, or 0 to go back.}"
            : "${L_BUILD_QUEUE_TITLE:=Parallel build | Image Builder}"
            : "${L_BUILD_LOG_INDEX:=Log index}"
            : "${L_BUILD_SUMMARY_TITLE:=Parallel build summary}"
            : "${L_BUILD_SUMMARY_PROFILES:=Profiles}"
            : "${L_BUILD_SUMMARY_ELAPSED:=Elapsed}"
            : "${L_BUILD_SUMMARY_LOGS:=Logs}"
            : "${L_BUILD_SUMMARY_OK:=Succeeded}"
            : "${L_BUILD_SUMMARY_FAIL:=Failed}"
            : "${L_BUILD_SUMMARY_INCOMPLETE:=Not completed}"
            : "${L_BUILD_SUMMARY_EXIT:=Exit code}"
            ;;
    esac
}

print_batch_queue_rule() {
    local columns=${1:-0} n=56 bar color='' reset=''
    if (( columns == 0 )) && [[ -t 1 && -t 2 ]]; then
        local size
        size=$(stty size <&2 2>/dev/null) || size=''
        if [[ "$size" =~ ^[0-9]+\ ([1-9][0-9]{0,4})$ ]]; then columns=${BASH_REMATCH[1]}; fi
    fi
    if (( columns > 3 && columns < 59 )); then n=$((columns - 3)); fi
    printf -v bar '%*s' "$n" ''
    if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
        bar=${bar// /─}
        color=$C_GRY reset=$C_RST
    else
        bar=${bar// /-}
    fi
    printf '  %s%s%s\n' "$color" "$bar" "$reset"
}

clear_batch_queue_panel() {
    (( panel_lines > 0 )) || return 0
    local previous=$panel_lines
    panel_lines=0
    # Не стираем предыдущий блок после изменения размера окна.
    [[ $(stty size <&2 2>/dev/null) == "$panel_size" ]] || return 0
    printf '\033[%dA\r\033[0J' "$previous"
}

build_batch_queue_rows() {
    local label=$1 limit=$2 row='' candidate name
    shift 2
    panel_rows=("  $label ($#)")
    for name in "$@"; do
        if [[ -n "$row" ]]; then candidate="$row, $name"; else candidate="    $name"; fi
        if [[ -n "$row" && ${#candidate} -ge $limit ]]; then
            panel_rows+=("$row")
            row="    $name"
        else
            row=$candidate
        fi
    done
    [[ -z "$row" ]] || panel_rows+=("$row")
}

show_batch_queue_panel() {
    clear_batch_queue_panel
    local width=96 height=0 size='' i row row_count can_erase=0
    local panel_rows=() running_rows=() waiting_rows=()
    if (( panel_live )); then
        size=$(stty size <&2 2>/dev/null) || size=''
        if [[ "$size" =~ ^([1-9][0-9]{0,4})\ ([1-9][0-9]{0,4})$ ]]; then
            height=${BASH_REMATCH[1]} width=${BASH_REMATCH[2]}
        fi
    fi
    build_batch_queue_rows "${L_QUEUE_ACTIVE:-Building}" "$width" "${active_names[@]}"
    running_rows=("${panel_rows[@]}")
    build_batch_queue_rows "${L_QUEUE_PENDING:-Waiting to start}" "$width" "${pending_names[@]}"
    waiting_rows=("${panel_rows[@]}")
    row_count=$(( ${#running_rows[@]} + ${#waiting_rows[@]} + 2 ))
    if (( row_count < height - 1 && 2*${#running_rows[0]} < width && 2*${#waiting_rows[0]} < width )); then
        can_erase=1
        for row in "${running_rows[@]:1}" "${waiting_rows[@]:1}"; do
            if (( ${#row} >= width )); then can_erase=0; break; fi
        done
    fi
    if (( can_erase )); then
        if (( ${#active_names[@]} + ${#pending_names[@]} == 0 )); then return; fi
        # Резервируем место пустыми строками до отрисовки, чтобы терминал
        # прокручивал историю результатов, а не строки живого блока.
        local blanks
        printf -v blanks '%*s' "$row_count" ''
        printf '%s\033[%dA\r' "${blanks// /$'\n'}" "$row_count"
    fi
    printf '\n'
    print_batch_queue_rule "$width"
    printf '%s%s%s\n' "$active_color" "${running_rows[0]}" "$queue_reset"
    for ((i=1; i<${#running_rows[@]}; i++)); do printf '%s\n' "${running_rows[i]}"; done
    printf '%s%s%s\n' "$pending_color" "${waiting_rows[0]}" "$queue_reset"
    for ((i=1; i<${#waiting_rows[@]}; i++)); do printf '%s%s%s\n' "$meta_gray" "${waiting_rows[i]}" "$queue_reset"; done
    if (( can_erase )); then panel_size=$size; panel_lines=$row_count; fi
}

format_batch_build_time() {
    local seconds=$1
    printf '%02d:%02d:%02d' "$((seconds / 3600))" "$((seconds / 60 % 60))" "$((seconds % 60))"
}

print_batch_build_result() {
    local profile=$1 status=$2 duration=$3 show_log=$4 progress=${5:-} marker tone detail=''
    case "$status" in
        0) marker=OK; tone="$result_ok" ;;
        timeout) marker=TIMEOUT; tone="$result_fail" ;;
        cleanup:*) marker=WARN; tone="$result_warn" ;;
        aborted) marker=ABORTED; tone="$result_warn" ;;
        skipped) marker=SKIP; tone="$result_warn" ;;
        *) marker=FAIL; tone="$result_fail" ;;
    esac
    local duration_color='' code_color="$tone" code_reset="$result_reset" exit_code=''
    if [[ "$show_log" == 1 ]]; then duration_color=$meta_gray; fi
    if [[ "$status" == aborted || "$status" == skipped ]]; then
        detail=" | $code_color$L_BUILD_SUMMARY_INCOMPLETE$code_reset"
    elif [[ "$status" == cleanup:* ]]; then
        detail=" | ${L_BUILD_SUMMARY_CLEANUP:-Build succeeded; cleanup incomplete}: $code_color${status#cleanup:}$code_reset"
    else
        if [[ "$status" == timeout ]]; then exit_code=124; else exit_code=$status; fi
        if (( exit_code != 0 )); then
            detail=" | $L_BUILD_SUMMARY_EXIT: $code_color$exit_code$code_reset"
        fi
    fi
    local padded=''
    printf -v padded '%*s' "$((8 - ${#marker}))" ''
    printf '  %s%s[%s]%s%s%s%s%s  %s%s\n' "$progress" "$tone" "$marker" "$result_reset" "$padded" \
        "$duration_color" "$duration" "$code_reset" "$profile" "$detail"
    if [[ "$show_log" == 1 && -f "$LOG_DIR/$profile.log" ]]; then
        printf '    %s%s%s\n' "$meta_gray" "$profile.log" "$result_reset"
    fi
}

read_batch_build_limit() {
    local answer
    while true; do
        printf '  %s (%s) %s[%s]%s: ' "$L_BUILD_JOBS_PROMPT" "$L_BUILD_JOBS_BACK" "$C_KEY" "$requested_jobs" "$C_RST"
        read -r answer || return 1
        if [[ -z "$answer" ]]; then return 0; fi
        if [[ "$answer" == 0 ]]; then return 1; fi
        if [[ "$answer" =~ ^[1-9][0-9]*$ ]]; then
            requested_jobs=$answer
            return 0
        fi
        printf '  %s%s%s\n' "$C_KEY" "$L_BUILD_JOBS_RETRY" "$C_RST"
    done
}

prepare_batch_images() {
    local context="$LOG_DIR/image-context" kind profile url file name service image log
    local ssl_sha file_sha key context_arg file_arg status
    local -A needed=()
    local -a build_flags=() config=('services:')
    for profile in "${profiles[@]}"; do
        url=$(source_profile_value IMAGEBUILDER_URL "profiles/$profile")
        [[ -n "$url" ]] || continue
        case "$url" in
            */17.*|*/18.*|*/19.*|*19.07*|*18.06*) kind=legacy ;;
            *) kind=modern ;;
        esac
        needed[$kind]=1
        batch_prepare_kind[$profile]=$kind
    done
    (( ${#needed[@]} )) || return 0
    mkdir -p -- "$context/system" && cp -- system/openssl.cnf "$context/system/" || return 1
    ssl_sha=$(sha256sum < "$context/system/openssl.cnf") || return 1
    context_arg="$PWD/$context"
    if [[ "${DOCKER_WINDOWS_BRIDGE:-0}" == 1 ]]; then
        context_arg=$(wslpath -w "$context_arg") || return 1
    fi
    [[ "${CONTAINER_RUNTIME:-}" != podman ]] || build_flags=(--layers)
    for kind in modern legacy; do
        [[ -v needed[$kind] ]] || continue
        file=system/dockerfile; service=builder-openwrt
        if [[ "$kind" == legacy ]]; then file=system/dockerfile.legacy; service=builder-oldwrt; fi
        log="$LOG_DIR/prepare-$kind.txt"
        # Ошибка одного рецепта не должна лишать очереди второго готового образа.
        if ! { cp -- "$file" "$context/$file" &&
               file_sha=$(sha256sum < "$context/$file"); } > "$log" 2>&1; then
            batch_prepare_failure[$kind]=1
            printf '[ERROR] IB_IMAGE_PREPARE_FAILED (1): %s\n' "$log" >&2
            continue
        fi
        key=$(printf '%s%s' "${file_sha%% *}" "${ssl_sha%% *}" | sha256sum) || return 1
        image="localhost/routerfw-ib-$kind:${key%% *}"
        log="$LOG_DIR/prepare-$kind.txt"
        if timeout --foreground 15 "${CONTAINER_CMD[@]}" image inspect "$image" >/dev/null 2>&1; then
            printf 'CACHE %s\n' "$image" > "$log"
            printf '  %s[CACHE] %s | %s%s\n' "$meta_gray" "$service" "${log##*/}" "$result_reset"
        else
            file_arg="$PWD/$context/$file"
            if [[ "${DOCKER_WINDOWS_BRIDGE:-0}" == 1 ]]; then file_arg=$(wslpath -w "$file_arg") || return 1; fi
            printf '  %s[BUILD] %s | %s%s\n' "$meta_gray" "$service" "${log##*/}" "$result_reset"
            status=0
            timeout --foreground --kill-after=5 "$job_timeout" "${CONTAINER_CMD[@]}" build \
                "${build_flags[@]}" -t "$image" -f "$file_arg" "$context_arg" > "$log" 2>&1 || status=$?
            if (( status != 0 )); then
                printf '[ERROR] IB_IMAGE_PREPARE_FAILED (%s): %s\n' "$status" "$log" >&2
                batch_prepare_failure[$kind]=$status
                continue
            fi
        fi
        config+=("  $service:" "    image: $image")
    done
    (( ${#config[@]} > 1 )) || return 0
    name="$LOG_DIR/prepared-images.yaml"
    printf '%s\n' "${config[@]}" > "$name" || return 1
    batch_compose_override=$name
    printf '\n'
}

run_build_all() {
    local interactive_mode="${1:-0}"
    local overall_status=0

    if (( ${#profiles[@]} == 0 )); then
        printf '[ERROR] %s: %s\n' "$L_PROFILES" "$L_EMPTY" >&2
        [ "$interactive_mode" = "1" ] && read -r -p "$L_PRESS_ENTER"
        return 1
    fi
    if [[ -n "${ROUTERFW_TEST_BUILD_STATUS:-}" ]]; then
        local forced_status="${ROUTERFW_TEST_BUILD_STATUS}"
        if [[ "$forced_status" =~ ^[0-9]+$ ]]; then
            echo -e "${C_GRY}[TEST] Forcing build-all status: ${forced_status}${C_RST}"
            return "$forced_status"
        fi
        echo -e "${C_ERR}[TEST] Invalid ROUTERFW_TEST_BUILD_STATUS: ${forced_status}${C_RST}"
        return 1
    fi

    if [ "$BUILD_MODE" == "SOURCE" ]; then
        echo -e "${C_ERR}${L_WARN_MASS}${C_RST}"
        [ "$interactive_mode" = "1" ] && read -p "$L_PRESS_ENTER"
        return 1
    fi

    # Docker Compose через совместимый API Windows Podman цепляет чужие
    # контейнеры с тем же именем сервиса; для очереди нужен родной провайдер.
    if [[ "${CONTAINER_RUNTIME:-}" == podman && "${DOCKER_WINDOWS_BRIDGE:-0}" == 1 &&
          "${WINDOWS_PODMAN_QUEUE_PROVIDER:-0}" != 1 ]]; then
        printf '[ERROR] %s\n' "${L_IB_WINDOWS_PODMAN_COMPOSE:-Parallel builds with Windows Podman require native podman-compose. Install podman-compose.exe or configure podman.exe compose to use it. Docker Compose is not supported on this route.}" >&2
        [ "$interactive_mode" = 1 ] && read -r -p "$L_PRESS_ENTER"
        return 1
    fi

    local requested_jobs="${ROUTERFW_JOBS:-6}" job_timeout="${ROUTERFW_IB_TIMEOUT_SECONDS:-2700}"
    if ! [[ "$requested_jobs" =~ ^[1-9][0-9]*$ ]]; then
        echo -e "${C_ERR}[ERROR] $L_INVALID_JOBS ${requested_jobs}${C_RST}"
        return 1
    fi
    if ! [[ "$job_timeout" =~ ^[1-9][0-9]{0,4}$ ]] || (( job_timeout > 86400 )); then
        printf '[ERROR] %s: %s\n' "$L_IB_BATCH_INVALID_TIMEOUT" "$job_timeout" >&2
        return 1
    fi
    if ! command -v ps >/dev/null 2>&1; then
        printf '[ERROR] %s\n' "$L_IB_BATCH_NO_PROCESS_GROUP" >&2
        return 1
    fi
    if [[ -n "${ROUTERFW_ACCEPTANCE_PROJECT:-}" ]]; then
        printf '[ERROR] %s\n' "$L_IB_BATCH_ACCEPTANCE_CONFLICT" >&2
        return 1
    fi
    ensure_batch_summary_labels
    if (( interactive_mode )); then
        print_menu_frame "$L_BUILD_QUEUE_TITLE"
        if [[ -t 0 ]]; then read_batch_build_limit || return 0; fi
    fi
    # Ввод не ограничиваем; реально больше воркеров, чем профилей, не нужно.
    # Число длиннее счётчика профилей не преобразуем в машинное целое.
    local max_jobs=${#profiles[@]}
    if (( ${#requested_jobs} <= ${#max_jobs} && requested_jobs < max_jobs )); then
        max_jobs=$requested_jobs
    fi
    local log_root="firmware_output/.build_logs"
    mkdir -p -- "$log_root" || return 1
    LOG_DIR=$(mktemp -d "$log_root/$(date +%Y%m%d-%H%M%S)-sh-XXXXXXXX") || return 1
    local ib_batch_cleanup_lock=''
    if [[ ${CONTAINER_RUNTIME:-} == podman && ${DOCKER_WINDOWS_BRIDGE:-0} == 1 ]]; then
        ib_batch_cleanup_lock="$log_root/.podman-windows-cleanup.lock"
    fi

    local pids=() batch_active=1 kill_grace=75 monitor_was_set=0
    local -A pid_map=() start_time_map=() timed_out=() kill_sent=()
    local -A results=() durations=()
    # SECONDS отсчитывает время очереди целиком; время профиля начинается при запуске воркера.
    local batch_start=$SECONDS
    local result_ok='' result_fail='' result_warn='' result_reset='' section_color='' meta_gray=''
    if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
        result_ok="$C_OK" result_fail="$C_ERR" result_warn="$C_KEY" result_reset="$C_RST" section_color="$C_LBL" meta_gray="$C_GRY"
    fi
    local batch_watchdog_failed=0 verbose_queue=0 log_index=profiles.tsv
    local pid p p_id log_file active_color="" pending_color="" queue_reset=""
    local completed=0 total=${#profiles[@]} progress panel_live=0 panel_lines=0 panel_size=''
    local width=${#total}
    [[ "${ROUTERFW_QUEUE_VERBOSE:-}" != 1 ]] || verbose_queue=1
    # Полные пути доступны ещё до старта воркеров, но не растягивают прогресс.
    if ! {
        printf '%s\t%s\n' 'profile' 'log'
        for p in "${profiles[@]}"; do
            p_id="${p%.conf}"
            p_id="${p_id%$'\r'}"
            printf '%s\t%s\n' "$p_id" "$PWD/$LOG_DIR/$p_id.log"
        done
    } > "$LOG_DIR/$log_index"; then
        log_index=''
        verbose_queue=1
    fi
    if [[ -t 1 && -t 2 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]] && (( ! verbose_queue )); then
        panel_live=1
    fi
    if (( interactive_mode )); then
        printf '\n'
    else
        printf '\n%s=== %s ===%s\n' "$section_color" "$L_BUILD_QUEUE_TITLE" "$result_reset"
    fi
    printf '  %s: %s%d%s | %s %s%s%s\n' "$L_BUILD_SUMMARY_PROFILES" "$section_color" "$total" "$result_reset" \
        "${L_JOBS_LIMIT:-Parallel build limit:}" "$result_warn" "$requested_jobs" "$result_reset"
    printf '  %s: %s%s%s\n' "$L_BUILD_SUMMARY_LOGS" "$meta_gray" "$LOG_DIR" "$result_reset"
    [[ -z "$log_index" ]] || printf '  %s: %s%s%s\n' "$L_BUILD_LOG_INDEX" "$section_color" "$log_index" "$result_reset"
    print_batch_queue_rule
    printf '\n'
    # Машиночитаемую строку CLI оставляем, а подробности для меню доступны в run-info.txt.
    local run_info="[ROUTERFW_IB_BATCH] runtime=${CONTAINER_RUNTIME:-unknown} client=${CONTAINER_CMD[0]:-unknown} compose=${COMPOSE_LABEL:-unknown} timeout_seconds=$job_timeout"
    if ! printf '%s\n' "$run_info" > "$LOG_DIR/run-info.txt" || (( ! interactive_mode || verbose_queue )); then
        printf '%s\n' "$run_info"
    fi
    local batch_compose_override=''
    local -A batch_prepare_kind=() batch_prepare_failure=()
    local prepare_kind prepare_status
    if [[ -n "${CONTAINER_CMD[0]:-}" && -z "${ROUTERFW_TEST_MODE:-}" ]]; then
        prepare_batch_images || return "$?"
    fi
    [[ "$-" != *m* ]] || monitor_was_set=1
    set -m

    reap_finished_builds() {
        local keep=()
        local pid status profile cleanup_code
        for pid in "${pids[@]}"; do
            if kill -0 "$pid" 2>/dev/null; then
                if [[ -v kill_sent[$pid] ]]; then
                    if (( SECONDS - kill_sent[$pid] >= 5 )); then
                        clear_batch_queue_panel
                        printf '[ERROR] %s: %s\n' "$L_IB_BATCH_WORKER_UNRESPONSIVE" "${pid_map[$pid]}" >&2
                        batch_watchdog_failed=1
                    fi
                elif [[ -v timed_out[$pid] ]]; then
                    if (( SECONDS - timed_out[$pid] >= kill_grace )); then
                        signal_batch_worker "$pid" KILL || true
                        kill_sent[$pid]=$SECONDS
                    fi
                elif (( SECONDS - start_time_map[$pid] >= job_timeout )); then
                    timed_out[$pid]=$SECONDS
                    signal_batch_worker "$pid" TERM || true
                    printf '[ROUTERFW_IB_TIMEOUT] profile=%s deadline_seconds=%s\n' "${pid_map[$pid]}" "$job_timeout" >> "$LOG_DIR/${pid_map[$pid]}.log"
                fi
                keep+=("$pid")
                continue
            fi

            status=0
            wait "$pid" || status=$?
            profile="${pid_map[$pid]}"
            if [[ -v timed_out[$pid] ]]; then
                status=timeout
            elif [[ "$status" == 0 && -f "$LOG_DIR/$profile.cleanup" ]] &&
                 IFS= read -r cleanup_code < "$LOG_DIR/$profile.cleanup" &&
                 [[ "$cleanup_code" =~ ^[1-9][0-9]{0,2}$ ]]; then
                status="cleanup:$cleanup_code"
            fi
            results[$profile]=$status
            durations[$profile]=$(format_batch_build_time "$((SECONDS - start_time_map[$pid]))")
            clear_batch_queue_panel
            ((++completed))
            printf -v progress '[%*d/%d] ' "$width" "$completed" "$total"
            print_batch_build_result "$profile" "$status" "${durations[$profile]}" 0 "$progress"
            case "$status" in 0|cleanup:*) ;; *) overall_status=1 ;; esac
        done
        pids=("${keep[@]}")
    }

    # Menu numbering starts at 1; take the values into a dense, zero-based queue.
    local queued_profiles=("${profiles[@]}")
    local next=0 previous_next=-1 previous_active=-1
    local active_names=() pending_names=() index
    if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]]; then
        active_color="$C_LBL"
        pending_color="$C_KEY"
        queue_reset="$C_RST"
    fi

    while (( next < ${#queued_profiles[@]} || ${#pids[@]} )); do
        reap_finished_builds
        (( ! batch_watchdog_failed )) || break

        while (( next < ${#queued_profiles[@]} && ${#pids[@]} < max_jobs )); do
            p="${queued_profiles[next]}"
            p_id="${p%.conf}"
            p_id="${p_id%$'\r'}"
            log_file="$LOG_DIR/${p_id}.log"
            prepare_kind=${batch_prepare_kind[$p]:-}
            prepare_status=0
            [[ -z "$prepare_kind" ]] || prepare_status=${batch_prepare_failure[$prepare_kind]:-0}
            if (( prepare_status )); then
                clear_batch_queue_panel
                printf '[ERROR] IB_IMAGE_PREPARE_FAILED (%s): %s\n' "$prepare_status" \
                    "$LOG_DIR/prepare-$prepare_kind.txt" > "$log_file"
                results[$p_id]=$prepare_status
                durations[$p_id]=$(format_batch_build_time 0)
                ((++completed))
                printf -v progress '[%*d/%d] ' "$width" "$completed" "$total"
                print_batch_build_result "$p_id" "$prepare_status" "${durations[$p_id]}" 0 "$progress"
                overall_status=1
                ((++next))
                continue
            fi
            if (( verbose_queue )); then
                printf '  %s[RUN]%s %s\n    %s%s%s\n' "$section_color" "$result_reset" "$p_id" "$meta_gray" "$log_file" "$result_reset"
            fi
            (
                set +m
                if ! batch_worker_group "$BASHPID"; then
                    printf '[ERROR] %s\n' "$L_IB_BATCH_NO_PROCESS_GROUP" >&2
                    exit 1
                fi
                # Shared runtime config is owned and removed only by the scheduler.
                DOCKER_CONFIG_CREATED=0
                export ROUTERFW_BATCH_IB=1
                ib_batch_cleanup_receipt="$LOG_DIR/$p_id.cleanup"
                if [[ -n "${ROUTERFW_RUNTIME_RECORD:-}" ]]; then
                    printf '%s\n' "$ROUTERFW_RUNTIME_RECORD"
                fi
                build_routine "$p"
            ) </dev/null > "$log_file" 2>&1 &
            pid=$!
            pids+=("$pid")
            pid_map[$pid]="$p_id"
            start_time_map[$pid]=$SECONDS
            next=$((next + 1))
        done

        if (( next != previous_next || ${#pids[@]} != previous_active )); then
            active_names=()
            pending_names=()
            for pid in "${pids[@]}"; do
                active_names+=("${pid_map[$pid]}")
            done
            for (( index=next; index<${#queued_profiles[@]}; index++ )); do
                p="${queued_profiles[index]}"
                p_id="${p%.conf}"
                pending_names+=("${p_id%$'\r'}")
            done
            show_batch_queue_panel
            previous_next=$next
            previous_active=${#pids[@]}
        fi

        if (( ${#pids[@]} )); then
            sleep 0.5
        fi
    done

    clear_batch_queue_panel
    if (( batch_watchdog_failed )); then
        cancel_batch_workers
        overall_status=1
        for pid in "${pids[@]}"; do
            p_id="${pid_map[$pid]}"
            results[$p_id]=aborted
            if [[ -v timed_out[$pid] ]]; then results[$p_id]=timeout; fi
            durations[$p_id]=$(format_batch_build_time "$((SECONDS - start_time_map[$pid]))")
        done
    fi
    batch_active=0
    (( monitor_was_set )) || set +m
    local batch_elapsed ok=0 failed=0 incomplete=0 cleanup_warnings=0 status
    batch_elapsed=$(format_batch_build_time "$((SECONDS - batch_start))")
    # Порядок исходной очереди сохраняется внутри групп; ошибки видны первыми.
    for p in "${queued_profiles[@]}"; do
        p_id="${p%.conf}"
        p_id="${p_id%$'\r'}"
        case "${results[$p_id]:-skipped}" in
            0) ((++ok)) ;;
            cleanup:*) ((++ok)); ((++cleanup_warnings)) ;;
            aborted|skipped) ((++incomplete)) ;;
            *) ((++failed)) ;;
        esac
    done
    printf '\n%s=== %s ===%s\n' "$section_color" "$L_BUILD_SUMMARY_TITLE" "$result_reset"
    local ok_color="$meta_gray" fail_color="$meta_gray"
    if (( ok > 0 )); then ok_color=$result_ok; fi
    if (( failed > 0 )); then fail_color=$result_fail; fi
    printf '  %s: %s%d%s | %s: %s%d%s | %s: %s%d%s' \
        "$L_BUILD_SUMMARY_PROFILES" "$section_color" "${#queued_profiles[@]}" "$result_reset" \
        "$L_BUILD_SUMMARY_OK" "$ok_color" "$ok" "$result_reset" "$L_BUILD_SUMMARY_FAIL" "$fail_color" "$failed" "$result_reset"
    if (( incomplete > 0 )); then
        printf ' | %s: %s%d%s' "$L_BUILD_SUMMARY_INCOMPLETE" "$result_warn" "$incomplete" "$result_reset"
    fi
    printf '\n  %s: %s%s%s\n  %s: %s%s%s\n' "$L_BUILD_SUMMARY_ELAPSED" "$section_color" "$batch_elapsed" "$result_reset" \
        "$L_BUILD_SUMMARY_LOGS" "$meta_gray" "$LOG_DIR" "$result_reset"
    if (( cleanup_warnings > 0 )); then
        printf '  %s%s: %d%s\n' "$result_warn" "${L_BUILD_SUMMARY_CLEANUP:-Build succeeded; cleanup incomplete}" "$cleanup_warnings" "$result_reset"
    fi
    if (( failed + incomplete + cleanup_warnings > 0 )); then printf '\n'; fi
    # Успешные профили не дублируем: их время уже есть в прогрессе.
    for p in "${queued_profiles[@]}"; do
        p_id="${p%.conf}"
        p_id="${p_id%$'\r'}"
        status="${results[$p_id]:-skipped}"
        [[ "$status" != 0 ]] || continue
        print_batch_build_result "$p_id" "$status" "${durations[$p_id]:---}" 1
    done

    if (( overall_status != 0 )); then
        printf '%s %s %s1%s\n' "$L_BUILD_FATAL" "$L_EXIT_CODE_LABEL" "$result_fail" "$result_reset"
    elif (( cleanup_warnings > 0 )); then
        # Потребители CLI не должны путать предупреждение с чистым прогоном.
        overall_status=2
    fi
    [ "$interactive_mode" = "1" ] && read -p "$L_DONE_MENU"
    return "$overall_status"
}

# --- Checksum (MD5) — формат как в unpacker ---
checksum_comment_prefix() {
    local path="$1"
    local ext="${path##*.}"
    [[ "$ext" == "bat" || "$ext" == "cmd" ]] && echo "::" || echo "#"
}

# mktemp is 0600; preserve e.g. +x of a launcher before publishing.
replace_checksum_file() {
    local staged=$1 target=$2
    [[ -f "$target" && ! -L "$target" ]] &&
        chmod --reference="$target" -- "$staged" &&
        mv -fT -- "$staged" "$target"
}

add_checksum_to_file() {
    local file="$1"
    [ ! -f "$file" ] && { echo -e "${C_ERR}[SKIP] ${L_CHKSUM_ERR_FILE} $file${C_RST}"; return 1; }
    
    WAS_CHANGED=0
    
    # 1. Пытаемся извлечь старый хэш (если есть)
    local old_hash
    old_hash=$(grep -oE "checksum:MD5=[0-9a-fA-F]{32}" "$file" 2>/dev/null | tail -1 | cut -d= -f2)
    old_hash="${old_hash,,}" # приводим к нижнему регистру

    local staged
    staged=$(mktemp -- "$file.routerfw-checksum.XXXXXXXX") || return 1
    
    # Точная копия логики из _packer.sh и .bat (PowerShell) с помощью awk.
    # Гарантирует правильные окончания строк и решает проблему "прилипания".
    if ! awk '
    BEGIN { has_cr = 0 }
    {
        if (NR == 1 && /\r$/) has_cr = 1;
        sub(/\r$/, "");
        lines[NR] = $0;
    }
    END {
        last = NR;
        while (last > 0) {
            if (lines[last] ~ /^[ \t]*$/) {
                last--;
            } else if (lines[last] ~ /^[ \t]*(::|#)?[ \t]*checksum:MD5=[0-9a-fA-F]+[ \t]*$/ && match(lines[last], /=[0-9a-fA-F]+/) && RLENGTH == 33) {
                last--;
            } else {
                break;
            }
        }
        eol = has_cr ? "\r\n" : "\n";
        for (i = 1; i <= last; i++) {
            printf "%s%s", lines[i], eol;
        }
    }' "$file" > "$staged"; then
        rm -f -- "$staged"
        return 1
    fi

    local hash
    if ! hash=$(md5sum < "$staged"); then
        rm -f -- "$staged"
        return 1
    fi
    hash=${hash%% *}
    hash="${hash,,}"

    # 2. Сравнение
    local status_msg=""
    if [ "$old_hash" != "$hash" ]; then
        status_msg=" ${C_VAL}(CHANGED)${C_RST}"
        WAS_CHANGED=1
    fi

    local prefix
    prefix=$(checksum_comment_prefix "$file")    
    
    # Файл теперь гарантированно заканчивается переносом строки (EOL),
    # поэтому printf безопасно начнет запись с новой строки.
    if ! printf '%s checksum:MD5=%s' "$prefix" "$hash" >> "$staged" ||
       ! replace_checksum_file "$staged" "$file"; then
        rm -f -- "$staged"
        return 1
    fi
    echo -e "  ${C_GRY}-${C_RST} File: ${C_VAL}${file}${C_RST} ${C_GRY}MD5=${C_KEY}${hash}${C_RST}${status_msg}"
}

extract_files_from_unpacker() {
    local unpacker=""
    [ -f "_unpacker.sh" ] && unpacker="_unpacker.sh"
    [ -z "$unpacker" ] && return 1
    # Распаковщик сверяет MD5 лицензии отдельно, её содержимое не меняем.
    awk '/^# BEGIN_B64_ / { sub(/^# BEGIN_B64_ /, ""); sub(/\r$/, ""); if ($0 != "LICENSE" && $0 != "LICENSE.en") print }' "$unpacker" 2>/dev/null
}

do_checksum_all() {
    local unpacker=""
    [ -f "_unpacker.sh" ] && unpacker="_unpacker.sh"
    if [ -z "$unpacker" ]; then
        echo -e "${C_ERR}$L_CHKSUM_ERR_NO_UNPACKER${C_RST}"
        return 1
    fi
    local files
    files=($(extract_files_from_unpacker))
    [ ${#files[@]} -eq 0 ] && { echo -e "${C_ERR}$L_CHKSUM_ERR_EMPTY${C_RST}"; return 1; }
    echo -e "${C_LBL}[CHECKSUM]${C_RST} ${L_CHKSUM_ALL_START}"
    local n=0
    local c=0
    for f in "${files[@]}"; do
        if [ -f "$f" ]; then
            add_checksum_to_file "$f" || return 1
            ((++n))
            if [ "$WAS_CHANGED" == "1" ]; then ((++c)); fi
        fi
    done
    echo -e "${C_OK}$L_CHKSUM_DONE $n${C_RST} ${C_LBL}Changed: $c${C_RST}"
}

do_checksum_profile() {
    local conf_file="$1"
    local p_id="${conf_file%.conf}"
    local target="profiles/$conf_file"
    [ ! -f "$target" ] && { echo -e "${C_ERR}$L_CHKSUM_ERR_FILE $target${C_RST}"; return 1; }
    add_checksum_to_file "$target" || return 1
    local hash
    hash=$(grep "checksum:MD5=" "$target" | tail -1 | sed 's/.*checksum:MD5=//' | tr -d '\r')
    echo -e "${C_OK}$L_CHKSUM_PROFILE_OK${C_RST} ${C_VAL}$target${C_RST} ${C_GRY}MD5=$hash${C_RST}"
}

remove_checksum_from_file() {
    local file="$1"
    [ ! -f "$file" ] && { echo -e "${C_ERR}[SKIP] ${L_CHKSUM_ERR_FILE} $file${C_RST}"; return 1; }
    local staged
    staged=$(mktemp -- "$file.routerfw-checksum.XXXXXXXX") || return 1
    
    # Тот же AWK скрипт, что и при добавлении, который отрезает хеш и пустые строки с конца
    if ! awk '
    BEGIN { has_cr = 0 }
    {
        if (NR == 1 && /\r$/) has_cr = 1;
        sub(/\r$/, "");
        lines[NR] = $0;
    }
    END {
        last = NR;
        while (last > 0) {
            if (lines[last] ~ /^[ \t]*$/) {
                last--;
            } else if (lines[last] ~ /^[ \t]*(::|#)?[ \t]*checksum:MD5=[0-9a-fA-F]+[ \t]*$/ && match(lines[last], /=[0-9a-fA-F]+/) && RLENGTH == 33) {
                last--;
            } else {
                break;
            }
        }
        eol = has_cr ? "\r\n" : "\n";
        for (i = 1; i <= last; i++) {
            printf "%s%s", lines[i], eol;
        }
    }' "$file" > "$staged" || ! replace_checksum_file "$staged" "$file"; then
        rm -f -- "$staged"
        return 1
    fi
    echo -e "  ${C_GRY}-${C_RST} Cleared: ${C_VAL}${file}${C_RST}"
}

do_checksum_clear() {
    local arg="$1"
    
    # Если аргумент "all" или пустой — очищаем всё (включая распаковщик)
    if [ -z "$arg" ] || [ "${arg,,}" = "all" ]; then
        local unpacker=""
        [ -f "_unpacker.sh" ] && unpacker="_unpacker.sh"
        if [ -z "$unpacker" ]; then
            echo -e "${C_ERR}$L_CHKSUM_ERR_NO_UNPACKER${C_RST}"
            return 1
        fi

        echo -e "${C_LBL}[CHECKSUM CLEAR]${C_RST} ${L_CHKSUM_CLEAR_START}"
        local n=0
        
        # 1. Очищаем сам распаковщик, если он есть
        if [ -n "$unpacker" ]; then
            remove_checksum_from_file "$unpacker" || return 1
            ((++n))
        fi
        
        # 2. Очищаем все файлы из списка распаковщика
        local files
        files=($(extract_files_from_unpacker))
        for f in "${files[@]}"; do
            if [ -f "$f" ]; then
                remove_checksum_from_file "$f" || return 1
                ((++n))
            fi
        done
        
        echo -e "${C_OK}${L_CHKSUM_CLEAR_DONE} $n${C_RST}"
        return 0
    fi

    # Если указан конкретный ID — очищаем только его профиль
    resolve_profile_by_id "$arg" || return 1
    local target="profiles/$SELECTED_CONF"
    if [ ! -f "$target" ]; then
        echo -e "${C_ERR}$L_CHKSUM_ERR_FILE $target${C_RST}"
        return 1
    fi
    
    remove_checksum_from_file "$target" || return 1
    echo -e "${C_OK}[CLEARED]${C_RST} ${C_VAL}$target${C_RST}"
}

confirm_saved_menuconfig() {
    local profile="${1%.conf}"
    local existing="./firmware_output/sourcebuilder/$profile/manual_config"
    clear_menu_screen
    [ -f "$existing" ] || return 0
    local answer
    # CLI сохраняет прежний вывод; главное меню показывает диалог в общей рамке.
    if [[ -z "${CLI_CMD:-}" ]]; then
        print_menu_frame "$L_K_TITLE" "" "${C_LBL}${H_PROF}:${C_RST} ${C_VAL}${profile}${C_RST}"
        printf '\n    %s%s%s %s%s%s\n' "$C_KEY" "$L_K_WARN_EX" "$C_RST" "$C_VAL" "$existing" "$C_RST"
        printf '    %s\n    %s\n\n' "$L_K_WARN_L1" "$L_K_WARN_L2"
        printf '    %s%s%s ' "$C_LBL" "$L_K_CONT" "$C_RST"
    else
        printf '%s %s\n' "${L_K_WARN_EX}" "$existing"
        printf '  %s\n  %s\n' "$L_K_WARN_L1" "$L_K_WARN_L2"
        printf '%s ' "${L_K_CONT}"
    fi
    read -r answer || answer=
    if [[ "${answer^^}" != Y ]]; then
        printf '%s\n' "${L_K_CANCELLED}"
        return 1
    fi
}

# Поддерживаем только отдельное присваивание, не исполняем профиль.
# Временная копия рядом с профилем: до rename старый файл не затрагивается.
save_menuconfig_profile() {
    perl - "$1" "$2" <<'PERL'
use strict;
use warnings;
use File::Temp qw(tempfile);
use File::Basename qw(dirname);
my ($path, $manual) = @ARGV;
sub read_text {
    my ($file) = @_;
    die "$file\n" unless -f $file && !-l $file;
    open my $fh, '<:raw', $file or die "$file: $!\n";
    local $/;
    my $text = <$fh>;
    die "$file\n" unless defined($text) && length($text) == -s $fh && $text !~ /\x00/;
    close $fh or die "$file: $!\n";
    return $text;
}
my $old = read_text($path);
my $value = read_text($manual);
$value =~ s/\r//g;
$value =~ s/\n+\z//;
die "$manual\n" unless $value =~ /\S/;
$value =~ s/\x27/\x27\\\x27\x27/g;
my $block = "SRC_EXTRA_CONFIG='$value'";
my @keys = $old =~ /^[^#\r\n]*\bSRC_EXTRA_CONFIG[ \t]*=/gm;
if (@keys) {
    die "$path: SRC_EXTRA_CONFIG\n" unless @keys == 1 &&
        $old =~ s/^([ \t]*(?:export[ \t]+)?)SRC_EXTRA_CONFIG=(?:\x27(?:[^\x27]|\x27\\\x27\x27)*\x27|\x22(?:[^\x22\\]|\\[\s\S])*\x22|[a-zA-Z0-9_.:+-]*)(?=[ \t]*(?:\#[^\r\n]*)?\r?$)/$1$block/m;
} else {
    $old .= "\n$block\n";
}
my ($out, $tmp) = tempfile('.routerfw-config-XXXXXXXX', DIR => dirname($path), UNLINK => 1);
binmode $out;
print {$out} $old or die "$tmp: $!\n";
close $out or die "$tmp: $!\n";
chmod((stat($path))[2] & 0777, $tmp) or die "$tmp: $!\n";
rename $tmp, $path or die "$path: $!\n";
PERL
}
run_menuconfig() {
    local conf_file="$1"
    local p_id="${conf_file%.conf}"
    local out_path="./firmware_output/sourcebuilder/$p_id"
    mkdir -p "$out_path"

    echo -e "${C_LBL}${L_K_LAUNCH}${C_RST}"

    # 1. Определяем версию (Legacy или New)
    local target_val
    target_val=$(source_profile_value SRC_BRANCH "profiles/$conf_file")
    # Строгая проверка Legacy, как в BAT файле
    local is_legacy=0    
    # 1. Проверка URL (ImageBuilder) - ищем паттерн "/XX."
    if [[ "$target_val" == *"/17."* ]] || [[ "$target_val" == *"/18."* ]] || [[ "$target_val" == *"/19."* ]]; then is_legacy=1; fi
    # 2. Проверка веток (Source) - конкретные версии
    if [[ "$target_val" == *"19.07"* ]] || [[ "$target_val" == *"18.06"* ]]; then is_legacy=1; fi
    [ $is_legacy -eq 1 ] && local service="builder-src-oldwrt" || local service="builder-src-openwrt"

    # 2. Экспорт переменных
    export SELECTED_CONF="$conf_file"
    export HOST_FILES_DIR="./custom_files/$p_id"
    export HOST_OUTPUT_DIR="$out_path"
    export HOST_PKGS_DIR="./src_packages/$p_id"
    export HOST_PATCHES_DIR="./custom_patches/$p_id"

    # Quote localized strings as shell data before writing the runner.
    local text_key
    for text_key in L_K_SAVE L_K_SAVED L_K_STR L_K_EMPTY_DIFF L_K_FINAL L_K_STAY L_K_SHELL_H1 L_K_SHELL_H2 L_K_SHELL_H3 L_MC_READ_PROFILE L_MC_INIT_GIT L_MC_CUSTOM_PACKAGES L_MC_PREPARE L_MC_RESTORE L_MC_FROM_PROFILE L_MC_EXPLICIT_DEVICE L_MC_CCACHE_FAILED L_MC_LAUNCH; do
        declare "q_$text_key"
        printf -v "q_$text_key" '%q' "${!text_key}"
    done
    # 3. Создаем скрипт-раннер
    cat <<EOF > "$out_path/_menuconfig_runner.sh"
#!/bin/bash
set -e
export HOME=/home/build
cd /home/build/openwrt
# BEGIN MENUCONFIG WORKDIR
source /routerfw-lang/helper.sh
hui_init "\$SYS_LANG" build
exec 9<.
flock -n 9 || { echo "[SOURCE ERROR] \$(hui Sb_InUse)" >&2; exit 1; }
[ -f Makefile ] || {
    other=\$(find . -mindepth 1 -maxdepth 1 -not -name dl -print -quit) || exit 1
    if [ -n "\$other" ]; then
        echo "[SOURCE SAFETY] \$(hui Sb_OriginHint)" >&2
        exit 1
    fi
}
# END MENUCONFIG WORKDIR

# Menuconfig is a transaction: a rejected edit must never change the persistent
# build worktree's .config (and the next Source Builder's incremental state).
ORIGINAL_CONFIG_TMP=\$(mktemp /tmp/routerfw-menuconfig-config.XXXXXX)
HAD_ORIGINAL_CONFIG=0
if [ -f .config ]; then
    cp -p .config "\$ORIGINAL_CONFIG_TMP"
    HAD_ORIGINAL_CONFIG=1
fi
restore_menuconfig_config() {
    if [ "\$HAD_ORIGINAL_CONFIG" -eq 1 ]; then
        cp -p "\$ORIGINAL_CONFIG_TMP" .config
    else
        rm -f .config
    fi
    rm -f "\$ORIGINAL_CONFIG_TMP"
}
trap restore_menuconfig_config EXIT

# --- 1. Load Environment ---
printf '[INIT] %s %s\n' $q_L_MC_READ_PROFILE "\$CONF_FILE"
cat "/profiles/\$CONF_FILE" | sed '1s/^\xEF\xBB\xBF//' | tr -d '\r' > /tmp/env.sh
source /tmp/env.sh

# --- 2. Check Git State ---
if [ ! -f "Makefile" ]; then
    printf '[GIT] %s\n' $q_L_MC_INIT_GIT
    git init
    git remote add origin "\$SRC_REPO"
    git fetch origin "\$SRC_BRANCH"
    git checkout -f FETCH_HEAD
    git reset --hard FETCH_HEAD
    ./scripts/feeds update -a
    ./scripts/feeds install -a
fi

# --- 2.5 Inject Custom Packages ---
if [ -d "/input_packages" ] && [ -n "\$(ls -A /input_packages 2>/dev/null)" ]; then
    printf '[PKG] %s\n' $q_L_MC_CUSTOM_PACKAGES
    mkdir -p package/custom-imports
    cp -rf /input_packages/* package/custom-imports/
    rm -rf tmp/.packageinfo tmp/.targetinfo
    ./scripts/feeds install -a
fi

# --- 3. Prepare Configuration ---
printf '[CONFIG] %s\n' $q_L_MC_PREPARE
rm -f .config
if [ -f "/output/manual_config" ]; then
    printf '[CONFIG] %s\n' $q_L_MC_RESTORE
    cp /output/manual_config .config
else
    printf '[CONFIG] %s\n' $q_L_MC_FROM_PROFILE
    echo "CONFIG_TARGET_\${SRC_TARGET}=y" > .config
    echo "CONFIG_TARGET_\${SRC_TARGET}_\${SRC_SUBTARGET}=y" >> .config
    
    # [NEW] Smart Device Detection (Sync with Bat v4.32)
    # Check if DEVICE is already set in SRC_EXTRA_CONFIG to avoid conflict
    if printf '%b\n' "\$SRC_EXTRA_CONFIG" | tr -d '\r' | grep -Eq '^CONFIG_TARGET_[^=[:space:]]+_DEVICE_[^=[:space:]]+=y$'; then
        printf '[CONFIG] %s\n' $q_L_MC_EXPLICIT_DEVICE
    else
        # Use TARGET_PROFILE as-is: OpenWrt Kconfig device IDs use hyphens (e.g. tplink_tl-wr1043nd-v2)
        echo "CONFIG_TARGET_\${SRC_TARGET}_\${SRC_SUBTARGET}_DEVICE_\$TARGET_PROFILE=y" >> .config
    fi
    for pkg in \$SRC_PACKAGES; do
        if [[ "\$pkg" == -* ]]; then
            clean_pkg="\${pkg#-}"
            echo "# CONFIG_PACKAGE_\$clean_pkg is not set" >> .config
        else
            echo "CONFIG_PACKAGE_\$pkg=y" >> .config
        fi
    done
    [ -n "\$ROOTFS_SIZE" ] && echo "CONFIG_TARGET_ROOTFS_PARTSIZE=\$ROOTFS_SIZE" >> .config
    [ -n "\$KERNEL_SIZE" ] && echo "CONFIG_TARGET_KERNEL_PARTSIZE=\$KERNEL_SIZE" >> .config    
    
    if [ -n "\$SRC_EXTRA_CONFIG" ]; then
        printf "%b\n" "\$SRC_EXTRA_CONFIG" | tr -d '\r' | while IFS= read -r line; do
            if [ -n "\$line" ]; then printf '%s\n' "\$line" >> .config; fi
        done
    fi
fi

# Keep the interactive configuration consistent with normal Source Builder.
sed -i -e '/^CONFIG_DEVEL=/d' -e '/^# CONFIG_DEVEL is not set$/d' -e '/^CONFIG_CCACHE=/d' -e '/^# CONFIG_CCACHE is not set$/d' -e '/^CONFIG_CCACHE_DIR=/d' -e '/^# CONFIG_CCACHE_DIR is not set$/d' .config
# BEGIN MENUCONFIG CCACHE
# На старых ветках путь к CCache задают оба make-файла, а не Kconfig.
# Исключение допустимо лишь при двух известных привязках и отсутствии символа.
MC_CCACHE_LEGACY=0
if [ -f config/Config-devel.in ] &&
    awk '\$1 == "config" && \$2 == "CCACHE_DIR" { exit 1 }' config/Config-devel.in &&
    grep -Fq ': export CCACHE_DIR:=\$(STAGING_DIR)/ccache)' include/package.mk &&
    grep -Fq ': export CCACHE_DIR:=\$(STAGING_DIR_HOST)/ccache)' include/host-build.mk; then
    MC_CCACHE_LEGACY=1
fi
printf '%s\n' 'CONFIG_DEVEL=y' 'CONFIG_CCACHE=y' >> .config
if [ "\$MC_CCACHE_LEGACY" = 0 ]; then printf '%s\n' 'CONFIG_CCACHE_DIR="/ccache"' >> .config; fi
make defconfig
if grep -qx 'CONFIG_DEVEL=y' .config && grep -qx 'CONFIG_CCACHE=y' .config &&
    { [ "\$MC_CCACHE_LEGACY" = 1 ] || grep -qx 'CONFIG_CCACHE_DIR="/ccache"' .config; }; then
    :
else
    printf '[CONFIG ERROR] %s\n' $q_L_MC_CCACHE_FAILED >&2
    exit 1
fi
# END MENUCONFIG CCACHE

# --- 4. Menuconfig ---
printf '[START] %s\n' $q_L_MC_LAUNCH
make menuconfig

# --- 5. Save ---
printf '%s\n' $q_L_K_SAVE
make defconfig > /dev/null
./scripts/diffconfig.sh > /tmp/compact_config
if [ -s /tmp/compact_config ]; then
    cp /tmp/compact_config /output/manual_config
    L_COUNT=\$(cat /output/manual_config | wc -l)
    printf '\033[92m[SUCCESS]\033[0m %s: \033[93m%s\033[0m %s.\n' $q_L_K_SAVED "\$L_COUNT" $q_L_K_STR
else
    printf '\033[91m[WARNING]\033[0m %s\n' $q_L_K_EMPTY_DIFF
    cp .config /output/manual_config
fi
chmod 666 /output/manual_config
touch /output/manual_config

# --- 6. Interactive Shell Option ---
printf '\n\033[92m[SUCCESS]\033[0m %s \n' $q_L_K_FINAL
read -r -p $q_L_K_STAY" " stay
if [[ "\$stay" =~ ^[Yy]$ ]]; then
    printf '\n\033[92m%s: %s\033[0m\n' $q_L_K_SHELL_H1 "\$(pwd)"
    echo -e "----------------------------------------------------------"
    printf '%s\n' $q_L_K_SHELL_H2 $q_L_K_SHELL_H3
    echo -e "----------------------------------------------------------\n"
    /bin/bash
fi
EOF
    
    # Даем права на скрипт (важно для Linux/WSL)
    chmod 666 "$out_path/_menuconfig_runner.sh"

    # 4. ФАКТИЧЕСКИЙ ЗАПУСК КОНТЕЙНЕРА
    local run_cmd="chown -R build:build /home/build/openwrt && chown build:build /output && tr -d '\r' < /output/_menuconfig_runner.sh > /tmp/r.sh && chmod +x /tmp/r.sh && sudo -E -u build bash /tmp/r.sh"
    
    local menuconfig_status=0
    run_compose_interactive "system/docker-compose-src.yaml" -p "srcbuild_$p_id" run --rm -it "$service" /bin/bash -c "$run_cmd" || menuconfig_status=$?
    if [ "$menuconfig_status" -ne 0 ]; then
        rm -f -- "$out_path/_menuconfig_runner.sh"
        echo "[ERROR] $L_MENUCONFIG_EXIT $menuconfig_status" >&2
        return "$menuconfig_status"
    fi
    
    rm -f -- "$out_path/_menuconfig_runner.sh"
    # --- БЛОК ПОСТ-ОБРАБОТКИ КОНФИГУРАЦИИ ---
    if [ -f "$out_path/manual_config" ]; then
        # Метку времени фиксируем до ответа пользователя, как и в BAT.
        ts=$(date +"%Y%m%d_%H%M%S")
        if [[ -z "${CLI_CMD:-}" ]]; then
            clear_menu_screen
            printf '\n'
            print_menu_frame "$L_K_TITLE" "" "${C_LBL}${H_PROF}:${C_RST} ${C_VAL}profiles/${conf_file}${C_RST}"
            printf '\n    %s %s%s%s\n\n' "$L_K_ARCHIVE_BOTH" "$C_VAL" "$out_path" "$C_RST"
            printf '    %s%s%s ' "$C_LBL" "$L_K_MOVE_ASK" "$C_RST"
        else
            echo -e "\n${C_KEY}${L_SEPARATOR}${C_RST}"
            echo -e "${H_PROF}: ${C_VAL}${conf_file}${C_RST}"
            printf '%s %s\n' "${L_K_ARCHIVE_BOTH}" "$out_path"
            printf '%s ' "$L_K_MOVE_ASK"
        fi
        read -r m_apply || m_apply=
        
        local archive="$out_path/discarded_config_${ts}.bak"
        if [[ "$m_apply" =~ ^[Yy]$ ]]; then
            archive="$out_path/applied_config_${ts}.bak"
        fi
        if [[ -e "$archive" || -L "$archive" ]]; then
            printf '%s %s\n' "$L_R_ERR" "$archive" >&2
            return 1
        fi
        if [[ "$m_apply" =~ ^[Yy]$ ]]; then
            echo -e "${L_K_UPDATING_PROFILE} profiles/$conf_file..."
            if ! save_menuconfig_profile "profiles/$conf_file" "$out_path/manual_config"; then
                printf '%s SRC_EXTRA_CONFIG: %s\n' "$L_R_ERR" "profiles/$conf_file" >&2
                return 1
            fi
        fi
        if ! mv -n -- "$out_path/manual_config" "$archive" || [[ -e "$out_path/manual_config" || ! -f "$archive" ]]; then
            printf '%s %s\n' "$L_R_ERR" "$archive" >&2
            return 1
        fi
        [[ "$m_apply" =~ ^[Yy]$ ]] && echo -e "$L_K_MOVE_OK"
        printf '[INFO] %s %s\n' "$L_ARCHIVED_TO" "$archive"
        echo -e "${C_KEY}${L_SEPARATOR}${C_RST}"
    fi

    # Пауза нужна только в интерактивном меню, не в CLI Menuconfig.
    echo ""
    if [ -z "${CLI_CMD:-}" ]; then
        read -p "$L_PRESS_ENTER" || true
    fi
    return 0
}

# === GRANULAR CLEANUP SYSTEM ===
cleanup_projects() {
    local target="$1" prefix conf id
    case "$BUILD_MODE" in
        SOURCE) prefix=srcbuild_ ;;
        IMAGE) prefix=build_ ;;
        *) return 1 ;;
    esac
    if [[ "$target" == ALL ]]; then
        for conf in "${profiles[@]}"; do
            id="${conf%.conf}"
            is_safe_profile_token "$id" && [[ "${id^^}" != ALL ]] || continue
            printf '%s%s\n' "$prefix" "$id"
        done
    else
        is_safe_profile_token "$target" && [[ "${target^^}" != ALL ]] || return 1
        printf '%s%s\n' "$prefix" "$target"
    fi
}

cleanup_project_labels() {
    printf '%s\n' com.docker.compose.project
    if [[ "$CONTAINER_LABEL" == podman ]]; then
        printf '%s\n' io.podman.compose.project
    fi
}

cleanup_runtime_failed() {
    printf '[ERROR] %s\n' "$L_CLEAN_RUNTIME_FAILED" >&2
    return 1
}

release_locks() {
    local projects project label ids id
    local -A selected=()
    projects=$(cleanup_projects "$1") || return 1
    while IFS= read -r project; do
        [[ -n "$project" ]] || continue
        while IFS= read -r label; do
            ids=$(run_container ps -aq --filter "label=$label=$project") || return 1
            while IFS= read -r id; do
                id="${id%$'\r'}"
                [[ -n "$id" ]] || continue
                [[ "$id" =~ ^[[:xdigit:]]{12,64}$ ]] || return 1
                selected["$id"]=1
            done <<< "$ids"
        done < <(cleanup_project_labels)
    done <<< "$projects"
    printf '  %s %s\n' "$L_LOCK_REL" "$1"
    for id in "${!selected[@]}"; do
        run_container rm -f "$id" || return 1
    done
}

cleanup_logic() {
    local type="$1" target="$2" projects project volumes name expected label labeled
    local -A available=()
    local -a selected=()
    case "$BUILD_MODE:$type" in
        SOURCE:src-workdir|SOURCE:src-dl-cache|SOURCE:src-ccache|IMAGE:imagebuilder-cache|IMAGE:ipk-cache) ;;
        *) return 1 ;;
    esac
    projects=$(cleanup_projects "$target") || return 1
    volumes=$(run_container volume ls -q) || return 1
    while IFS= read -r name; do
        name="${name%$'\r'}"
        [[ -n "$name" ]] || continue
        available["$name"]=1
    done <<< "$volumes"
    while IFS= read -r project; do
        [[ -n "$project" ]] || continue
        expected="${project}_${type}"
        [[ -n "${available[$expected]:-}" ]] || continue
        labeled=0
        while IFS= read -r label; do
            volumes=$(run_container volume ls -q --filter "label=$label=$project") || return 1
            if grep -Fxq -- "$expected" <<< "${volumes//$'\r'/}"; then
                labeled=1
                break
            fi
        done < <(cleanup_project_labels)
        if (( ! labeled )); then
            printf '[ERROR] %s: %s\n' "$L_CLEAN_UNOWNED_VOLUME" "$expected" >&2
            return 1
        fi
        selected+=("$expected")
    done <<< "$projects"
    printf '  %s %s\n' "$L_VOL_SEARCH_PROF" "$target"
    if (( ! ${#selected[@]} )); then
        printf '  %s\n' "$L_R_NOTHING"
    fi
    for name in "${selected[@]}"; do
        run_container volume rm "$name" || return 1
        printf '  %s %s\n' "$L_VOL_DEL" "$name"
    done
}

# Validate the selected output and its parents before touching containers/volumes.
# A symlink in the selection is refused instead of following it outside this tree.
validate_full_reset_output() {
    local output_root="firmware_output/$1" target="$2" item
    [[ "$1" == sourcebuilder || "$1" == imagebuilder ]] || return 1
    if [[ "$target" != ALL ]]; then
        is_safe_profile_token "$target" && [[ "$target" != . && "$target" != *. ]] || return 1
    fi
    for item in firmware_output "$output_root"; do
        [[ ! -L "$item" ]] || return 1
        [[ ! -e "$item" || -d "$item" ]] || return 1
    done
    local -a entries=()
    if [[ "$target" == ALL ]]; then
        for item in "$output_root"/*; do
            [[ -e "$item" || -L "$item" ]] && entries+=("$item")
        done
    else
        item="$output_root/$target"
        [[ ! -L "$item" && ( ! -e "$item" || -d "$item" ) ]] || return 1
        [[ ! -d "$item" ]] || entries+=("$item")
    fi
    for item in "${entries[@]}"; do
        local link
        link=$(find -P "$item" -type l -print -quit) || return 1
        [[ -z "$link" ]] || return 1
    done
    return 0
}

remove_full_reset_output() {
    local mode="$1" target="$2" output_root="firmware_output/$1"
    if ! validate_full_reset_output "$mode" "$target"; then
        printf '%s: %s/%s\n' "$L_CLEAN_OUTPUT_FAILED" "$output_root" "$target" >&2
        return 1
    fi
    if [[ "$target" == ALL ]]; then
        rm -rf -- "$output_root"/* && return 0
    else
        rm -rf -- "$output_root/$target" && return 0
    fi
    printf '%s: %s/%s\n' "$L_CLEAN_OUTPUT_FAILED" "$output_root" "$target" >&2
    return 1
}

# Общая логика очистки по типу и цели (используется и интерактивным меню, и CLI).
# Возвращает 0 при успехе, 1 если тип недопустим или для SOURCE 1/5 при target_id=ALL.
do_cleanup_by_type() {
    local c_choice="$1"
    local target_id="$2"
    if [ "$BUILD_MODE" == "SOURCE" ]; then
        # Compose добавляет ../ сам: привязки задаются от корня проекта.
        if [[ "$c_choice" == 1 || "$c_choice" == 5 ]]; then
            if [ "$target_id" == "ALL" ]; then echo -e "${L_CLEAN_SOFT_ALL_ERR}"; return 1; fi
            echo "$L_CLEAN_START_CONTAINER"
            export SELECTED_CONF="$target_id.conf"
            export HOST_FILES_DIR="./custom_files/$target_id"
            export HOST_OUTPUT_DIR="./firmware_output/sourcebuilder/$target_id"
            export HOST_PKGS_DIR="./src_packages/$target_id"
            export HOST_PATCHES_DIR="./custom_patches/$target_id"
        fi
        case $c_choice in
            1)
                run_compose "system/docker-compose-src.yaml" -p "srcbuild_$target_id" run --rm builder-src-openwrt /bin/bash -c 'cd /home/build/openwrt || exit 1; if [ -f Makefile ]; then make clean; else printf "%s\n" "$1" >&2; exit 1; fi' sh "$L_CLEAN_MAKEFILE_MISSING" || return 1
                ;;
            2) cleanup_logic "src-workdir" "$target_id" || return 1 ;;
            3) cleanup_logic "src-dl-cache" "$target_id" || return 1 ;;
            4) cleanup_logic "src-ccache" "$target_id" || return 1 ;;
            5)
                run_compose "system/docker-compose-src.yaml" -p "srcbuild_$target_id" run --rm builder-src-openwrt /bin/bash -c 'cd /home/build/openwrt && rm -rf tmp/' || return 1
                ;;
            6)
                cleanup_logic "src-workdir" "$target_id" || return 1
                cleanup_logic "src-dl-cache" "$target_id" || return 1
                cleanup_logic "src-ccache" "$target_id" || return 1
                remove_full_reset_output sourcebuilder "$target_id" || return 1
                echo -e "${L_CLEAN_FULL_DONE}"
                ;;
            *) return 1 ;;
        esac
    else
        case $c_choice in
            1) cleanup_logic "imagebuilder-cache" "$target_id" || return 1 ;;
            2) cleanup_logic "ipk-cache" "$target_id" || return 1 ;;
            3)
                cleanup_logic "imagebuilder-cache" "$target_id" || return 1
                cleanup_logic "ipk-cache" "$target_id" || return 1
                remove_full_reset_output imagebuilder "$target_id" || return 1
                echo -e "${L_CLEAN_FULL_DONE}"
                ;;
            *) return 1 ;;
        esac
    fi
    return 0
}

# CLI: очистка без интерактива (тип, цель). Тип 9 = prune без цели.
cleanup_wizard_cli() {
    local c_choice="$1"
    local t_choice="$2"
    if [ "$c_choice" == "9" ]; then
        echo -e "\n${C_ERR}[CLI] $L_GLOBAL_PRUNE_CLI${C_RST}"
        return 1
    fi
    local target_id="ALL"
    if [ -n "$t_choice" ] && [[ "${t_choice^^}" != "A" ]]; then
        resolve_profile_by_id "$t_choice" || return 1
        target_id="${SELECTED_CONF%.conf}"
        target_id="${target_id//$'\r'/}"
    fi
    local reset_mode=""
    if [ "$BUILD_MODE" == "SOURCE" ]; then
        case $c_choice in
            6) reset_mode=sourcebuilder ;;
            1|5)
                # Отклонить до release_locks: запрет не должен прерывать сборки.
                if [[ "$target_id" == ALL ]]; then
                    printf '%s\n%s\n' "$L_CLEAN_SOFT_ALL_ERR" "$L_CLEAN_SOFT_ALL_HINT" >&2
                    return 1
                fi ;;
            2|3|4) ;;
            *) echo -e "${L_CLI_ERR_INVALID_CLEAN_TYPE}${c_choice}${C_RST}${L_CLI_ERR_CLEAN_TYPE_HINT}"; return 1 ;;
        esac
    else
        case $c_choice in
            3) reset_mode=imagebuilder ;;
            1|2) ;;
            *) echo -e "${L_CLI_ERR_INVALID_CLEAN_TYPE}${c_choice}${C_RST}${L_CLI_ERR_CLEAN_TYPE_HINT}"; return 1 ;;
        esac
    fi
    if [[ "$target_id" == ALL && -n "$t_choice" && "${t_choice^^}" != A ]]; then
        printf '%s: %s\n' "$L_ERR_PROF_IDX" "$target_id" >&2
        return 1
    fi
    if [[ -n "$reset_mode" ]]; then
        local output_target="$target_id"
        [[ "$output_target" != ALL ]] || output_target='*'
        printf '%s: firmware_output/%s/%s\n' "$L_CLEAN_OUTPUT" "$reset_mode" "$output_target"
        if ! validate_full_reset_output "$reset_mode" "$target_id"; then
            printf '%s\n' "$L_CLEAN_OUTPUT_FAILED" >&2
            return 1
        fi
    fi
    release_locks "$target_id" || { cleanup_runtime_failed; return 1; }
    do_cleanup_by_type "$c_choice" "$target_id" || { cleanup_runtime_failed; return 1; }
}

cleanup_wizard() {
    local c_choice t_choice target_id target_label answer selected output_root
    local full_reset=0
    local -a options
clear_menu_screen
    print_menu_frame "$L_CLEAN_TITLE"
    printf '    %s%s:%s\n\n' "$C_LBL" "$L_CLEAN_TYPE" "$C_RST"
    if [ "$BUILD_MODE" == "SOURCE" ]; then
        options=("" "$L_CLEAN_SRC_SOFT" "$L_CLEAN_SRC_HARD" "$L_CLEAN_SRC_DL" "$L_CLEAN_SRC_CC" "$L_CLEAN_SRC_TMP" "$L_CLEAN_FULL")
        output_root="firmware_output/sourcebuilder"
    else
        options=("" "$L_CLEAN_IMG_SDK" "$L_CLEAN_IMG_IPK" "$L_CLEAN_FULL")
        output_root="firmware_output/imagebuilder"
    fi
    local i
    for ((i=1; i<${#options[@]}; i++)); do
        printf '    %s[%s%d%s] %s%s\n' "$C_LBL" "$C_KEY" "$i" "$C_LBL" "${options[$i]}" "$C_RST"
    done
    # Пункт 9 оставляем для привычной навигации, но не изображаем его как действие удаления.
    printf '\n    %s[9] %s%s\n' "$C_GRY" "$L_GLOBAL_PRUNE_SAFE" "$C_RST"
    printf '    %s[%s0%s] %s%s\n\n' "$C_LBL" "$C_KEY" "$C_LBL" "$L_BACK" "$C_RST"
    read -r -p "    ${C_LBL}${L_CHOICE}:${C_VAL} ⚡ ${C_RST}" c_choice || return 0
    case "$c_choice" in
        ''|0) return 0 ;;
        9)
            echo -e "\n${C_ERR}[WARN] $L_GLOBAL_PRUNE_SAFE${C_RST}"
            read -r -p "$L_PRESS_ENTER" || true
            return 0 ;;
        [1-6]) [ "$c_choice" -lt "${#options[@]}" ] || return 0 ;;
        *) return 0 ;;
    esac
    selected="${options[$c_choice]}"
    [ "$c_choice" -ne "$(("${#options[@]}" - 1))" ] || full_reset=1

    local allow_all=1
    # Для make clean и очистки tmp не предлагаем недоступный выбор «все».
    if [[ "$BUILD_MODE" == SOURCE && ( "$c_choice" == 1 || "$c_choice" == 5 ) ]]; then
        allow_all=0
    fi
    show_profile_picker CLEAN "$selected" "$allow_all"
    read -r -p "    ${C_LBL}${L_PROFILE_NUMBER}: ${C_RST}" t_choice || return 0
    case "${t_choice^^}" in
        ''|0) return 0 ;;
        A)
            if [ "$BUILD_MODE" == "SOURCE" ] && [[ "$c_choice" == 1 || "$c_choice" == 5 ]]; then
                printf '%s\n%s\n' "$L_CLEAN_SOFT_ALL_ERR" "$L_CLEAN_SOFT_ALL_HINT"
                read -r -p "$L_PRESS_ENTER" || true
                return 0
            fi
            target_id=ALL
            target_label="$L_CLEAN_ALL_PROF" ;;
        *)
            # Never pass unchecked input to a Bash indexed-array subscript.
            if [[ ! "$t_choice" =~ ^[1-9][0-9]{0,5}$ ]] || [ -z "${profiles[$t_choice]:-}" ]; then
                printf '%s\n' "$L_ERR_PROF_IDX"
                return 0
            fi
            target_id="${profiles[$t_choice]%.conf}"
            target_id="${target_id//$'\r'/}"
            if [[ "$target_id" == ALL ]]; then
                printf '%s: %s\n' "$L_ERR_PROF_IDX" "$target_id" >&2
                return 0
            fi
            target_label="$target_id" ;;
    esac

    clear_menu_screen
    print_menu_frame "$L_CLEAN_HEADER"
    printf '\n%s: %s\n%s: %s\n' "$L_CLEAN_CONFIRM_SEL" "$selected" "$L_P_TARGET" "$target_label"
    if (( full_reset )); then
        if [ "$BUILD_MODE" == "SOURCE" ]; then
            printf '%s: %s\n' "$L_CLEAN_VOLUMES" 'src-workdir, src-dl-cache, src-ccache'
        else
            printf '%s: %s\n' "$L_CLEAN_VOLUMES" 'imagebuilder-cache, ipk-cache'
        fi
        local output_target="$target_id"
        [ "$output_target" != ALL ] || output_target='*'
        printf '%s: %s/%s\n' "$L_CLEAN_OUTPUT" "$output_root" "$output_target"
        if [[ "$BUILD_MODE" == SOURCE ]]; then
            printf '%s\n' "$L_CLEAN_OUTPUT_SOURCE_NOTE"
        fi
    fi
    printf '%s\n' "$L_CLEAN_PRESERVED"
    if [ "$target_id" == ALL ]; then
        printf '%s\n' "$L_CLEAN_CONFIRM_WARN"
    fi
    # Даже для одного профиля очистка может остановить контейнеры и удалить том.
    # Как в BAT, до явного YES ничего не трогаем. У полного вызова CLI свой путь.
    printf '%s: ' "$L_CONFIRM_YES"
    read -r answer || answer=
    if [[ "${answer^^}" != YES ]]; then
        printf '%s\n' "$L_CLEAN_CANCELLED"
        read -r -p "$L_PRESS_ENTER" || true
        return 0
    fi
    # Confirm and validate before stopping containers or deleting artifacts.
    if (( full_reset )) && ! validate_full_reset_output "${output_root##*/}" "$target_id"; then
        printf '%s\n' "$L_CLEAN_OUTPUT_FAILED" >&2
        read -r -p "$L_PRESS_ENTER" || true
        return 0
    fi
    if ! release_locks "$target_id" || ! do_cleanup_by_type "$c_choice" "$target_id"; then
        cleanup_runtime_failed
    fi
    echo
    read -r -p "$L_PRESS_ENTER" || true
}

# === Вспомогательные функции ===
# В меню готовим каталоги для обоих режимов. Сборку не блокируем
# из-за путей другого режима и никогда не удаляем конфликтующие файлы.
ensure_profile_dirs() {
    local profile_id=$1 mode=$2 path
    local -a paths=("custom_files/$profile_id/etc/uci-defaults")
    case "$mode" in IMAGE|SOURCE|ALL) ;; *) return 1 ;; esac
    if [[ "$mode" == IMAGE || "$mode" == ALL ]]; then
        paths+=("custom_packages/$profile_id" "firmware_output/imagebuilder/$profile_id")
    fi
    if [[ "$mode" == SOURCE || "$mode" == ALL ]]; then
        paths+=("src_packages/$profile_id" "custom_patches/$profile_id"
                "firmware_output/sourcebuilder/$profile_id")
    fi
    for path in "${paths[@]}"; do
        if ! mkdir -p -- "$path"; then
            printf '[ERROR] %s %s\n' "$L_CAPTURE_CREATE_DIR" "$path" >&2
            return 1
        fi
    done
    if ! create_perms_script "$profile_id"; then
        printf '[ERROR] %s %s\n' "$L_CAPTURE_CREATE_DIR" "custom_files/$profile_id/etc/uci-defaults" >&2
        return 1
    fi
}

create_perms_script() {
    local p_id=$1
    local dir="custom_files/${p_id}/etc/uci-defaults"
    local target="${dir}/99-permissions.sh"
    
    # Keep any existing customization; reject a directory or dangling link.
    if [[ -e "$target" || -L "$target" ]]; then
        [[ -f "$target" ]]
        return $?
    fi
    
    # Пишем файл
    cat <<EOF > "$target" || return 1
#!/bin/sh
# Fix SSH permissions
[ -d /etc/dropbear ] && chmod 700 /etc/dropbear
[ -f /etc/dropbear/authorized_keys ] && chmod 600 /etc/dropbear/authorized_keys
# Fix Shadow
[ -f /etc/shadow ] && chmod 600 /etc/shadow
# Fix root SSH keys
[ -d /root/.ssh ] && chmod 700 /root/.ssh
[ -f /root/.ssh/id_rsa ] && chmod 600 /root/.ssh/id_rsa
exit 0
EOF
    chmod +x "$target" 2>/dev/null
}

# === PROFILE VARIABLE MIGRATION (идемпотентная миграция устаревших имён) ===
# Переименовывает PKGS -> IMAGE_PKGS и EXTRA_IMAGE_NAME -> IMAGE_EXTRA_NAME
# Запускается один раз при старте; безопасна для повторного запуска.
migrate_profile_vars() {
    for p in profiles/*.conf; do
        [ -e "$p" ] || continue
        local content
        content=$(cat "$p")
        local changed=0

        # PKGS= -> IMAGE_PKGS= (только если IMAGE_PKGS ещё не существует)
        if echo "$content" | grep -qE '^#?PKGS=' && ! echo "$content" | grep -qE '^#?IMAGE_PKGS='; then
            sed -i \
                -e 's/^PKGS=/IMAGE_PKGS=/' \
                -e 's/^#PKGS=/#IMAGE_PKGS=/' \
                -e 's/\$PKGS\b/$IMAGE_PKGS/g' \
                "$p"
            changed=1
        fi

        # EXTRA_IMAGE_NAME= -> IMAGE_EXTRA_NAME= (только если IMAGE_EXTRA_NAME ещё не существует)
        if echo "$content" | grep -qE '^#?EXTRA_IMAGE_NAME=' && ! echo "$content" | grep -qE '^#?IMAGE_EXTRA_NAME='; then
            sed -i \
                -e 's/^EXTRA_IMAGE_NAME=/IMAGE_EXTRA_NAME=/' \
                -e 's/^#EXTRA_IMAGE_NAME=/#IMAGE_EXTRA_NAME=/' \
                "$p"
            changed=1
        fi

        if [ $changed -eq 1 ]; then
            echo -e "  ${C_VAL}${L_INIT_PATCHED}${C_RST} $(basename "$p") — IMAGE_PKGS / IMAGE_EXTRA_NAME"
        fi
    done
}

# === ADVANCED ARCHITECTURE MAPPING (v3.0) ===
patch_architectures() {
    echo -e "${C_LBL}${L_INIT_MAP}${C_RST}"
    for p in profiles/*.conf; do
        [ -e "$p" ] || continue
        if [[ -z "$(source_profile_value SRC_ARCH "$p")" ]]; then
            local target sub url
            target=$(source_profile_value SRC_TARGET "$p")
            sub=$(source_profile_value SRC_SUBTARGET "$p")
            url=$(source_profile_value IMAGEBUILDER_URL "$p")
            if [[ "$url" =~ /targets/([^/]+)/([^/]+)/ ]]; then
                target=${target:-${BASH_REMATCH[1]}}
                sub=${sub:-${BASH_REMATCH[2]}}
            fi

            local arch=""
            case "$target" in
                ramips) arch="mipsel_24kc" ;;
                ath79|ar71xx|lantiq|realtek) arch="mips_24kc" ;;
                x86) [[ "$sub" == "64" ]] && arch="x86_64" || arch="i386_pentium4" ;;
                mediatek)
                    # Добавляем filogic в проверку - это просто расширит список моделей
                    if [[ "$sub" =~ mt798|mt7622|filogic ]]; then arch="aarch64_cortex-a53"
                    elif [[ "$sub" == "mt7623" ]]; then arch="arm_cortex-a7_neon-vfpv4"
                    else arch="mipsel_24kc"; fi ;;
                mvebu)
                    if [[ "$sub" == "cortexa72" ]]; then arch="aarch64_cortex-a72"; else arch="arm_cortex-a9_vfpv3-d16"; fi ;;
                ipq40xx) arch="arm_cortex-a7_neon-vfpv4" ;;
                ipq806x) arch="arm_cortex-a15_neon-vfpv4" ;;
                rockchip) arch="aarch64_generic" ;;
                bcm27xx)
                    if [[ "$sub" == "bcm2711" ]]; then arch="aarch64_cortex-a72"
                    elif [[ "$sub" == "bcm2710" ]]; then arch="aarch64_cortex-a53"
                    else arch="arm_arm1176jzf-s_vfp"; fi ;;
                sunxi) arch="arm_cortex-a7_neon-vfpv4" ;;
                layerscape) [[ "$sub" == "64b" ]] && arch="aarch64_generic" || arch="arm_cortex-a7_neon-vfpv4" ;;
                *64*) arch="aarch64_generic" ;;
            esac
            
            if [ -n "$arch" ]; then
                local last_byte
                last_byte=$(tail -c 1 -- "$p") || continue
                { [[ -z "$last_byte" ]] || printf '\n'; printf 'SRC_ARCH="%s"\n' "$arch"; } >> "$p" ||
                    continue
                echo -e "  ${C_OK}${L_INIT_PATCHED}${C_RST} $(basename "$p") -> $arch"
            fi
        fi
    done
}

patch_architectures
migrate_profile_vars

# === CLI: эффективный список аргументов (без ключа языка), префикс режима (ib/src), команда; до 9 позиций, паритет с bat ===
CLI_CMD=""
CLI_ARG1=""
CLI_ARG2=""
p1="$effective_1"
p2="$effective_2"
p3="$effective_3"
p4="$effective_4"
p5="$effective_5"
p6="$effective_6"
p7="$effective_7"
p8="$effective_8"
p9="$effective_9"
if [ -n "$p1" ]; then
    mode_shift=0
    case "${p1^^}" in
        IB|IMAGE)   BUILD_MODE="IMAGE";  mode_shift=1 ;;
        SRC|SOURCE) BUILD_MODE="SOURCE"; mode_shift=1 ;;
    esac
    if [ "$mode_shift" -eq 1 ]; then
        c1="$p2"; c2="$p3"; c3="$p4"
    else
        c1="$p1"; c2="$p2"; c3="$p3"
    fi
    _cmd="${c1^^}"
    case "$_cmd" in
        BUILD|B)          CLI_CMD="BUILD";     CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        BUILD-ALL|BUILD_ALL|ALL|A) CLI_CMD="BUILD_ALL"; CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        EDIT|E)          CLI_CMD="EDIT";      CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        MENUCONFIG|K)    CLI_CMD="MENUCONFIG"; CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        IMPORT|I)        CLI_CMD="IMPORT";    CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        WIZARD|W)        CLI_CMD="WIZARD";   CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        CLEAN|C)         CLI_CMD="CLEAN";     CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        STATE|S)         CLI_CMD="STATE";    CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        CHECK-ALL)       CLI_CMD="CHECKSUM_ALL"; CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        CHECK-CLEAR)     CLI_CMD="CHECKSUM_CLEAR"; CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        CHECK)           CLI_CMD="CHECKSUM"; CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        HELP|-H|--HELP)  CLI_CMD="HELP";     CLI_ARG1="$c2"; CLI_ARG2="$c3" ;;
        *)               CLI_CMD="BUILD";     CLI_ARG1="$c1"; CLI_ARG2="$c2" ;;  # позиционный вызов
    esac
fi

# В Bash индекс массива — арифметическое выражение. Номер из меню/CLI
# проверяем до индексации и нормализуем в десятичный: 010 означает 10.
profile_index() {
    [[ "$1" =~ ^[0-9]{1,6}$ ]] || return 1
    local index=$((10#$1))
    (( index >= 1 && index <= count )) || return 1
    printf '%d\n' "$index"
}
# === CLI: разрешение профиля по id (номер или имя) ===
resolve_profile_by_id() {
    SELECTED_CONF=""
    local arg="$1"
    local arg_trim
    arg_trim=$(printf '%s' "$arg" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
    if [ -z "$arg_trim" ]; then
        echo -e "$L_CLI_ERR_PROFILE_REQUIRED"
        return 1
    fi
    local index
    if index=$(profile_index "$arg_trim"); then
        SELECTED_CONF="${profiles[$index]}"
        validate_selected_conf "$SELECTED_CONF" || {
            SELECTED_CONF=""
            return 1
        }
        return 0
    fi
    if ! is_safe_profile_token "$arg_trim"; then
        echo -e "${L_CLI_ERR_PROFILE} $arg${C_RST}"
        return 1
    fi
    local i
    for ((i=1; i<=count; i++)); do
        local pbase="${profiles[$i]%.conf}"
        pbase=$(echo "$pbase" | tr -d '\r')
        if [[ "${pbase^^}" == "${arg_trim^^}" ]]; then
            SELECTED_CONF="${profiles[$i]}"
            validate_selected_conf "$SELECTED_CONF" || {
                SELECTED_CONF=""
                return 1
            }
            return 0
        fi
    done
    echo -e "${L_CLI_ERR_PROFILE} $arg${C_RST}"
    return 1
}

# === CLI: диспетчер команд ===
dispatch_cli() {
    local script_name="${0##*/}"
    case "$CLI_CMD" in
        HELP)
            echo ""
            echo -e "${C_LBL}${L_CLI_HELP_VER}${VER_NUM} ${L_CLI_HELP_HEAD/"_Builder.bat"/"$script_name"}${C_RST}"
            echo ""
            echo -e "${C_GRY}${L_CLI_LANG_KEY}${C_RST}"
            echo -e "${C_GRY}${L_CLI_RUNTIME_KEY}${C_RST}"
            echo -e "${C_GRY}${L_CLI_MODE_PREFIX}${C_RST}"
            echo ""
            printf "  %-29s %-22s %s\n" "build, b" "<id>" "$L_CLI_DESC_BUILD"
            printf "  %-29s %-22s %s\n" "build-all, a, all, build_all" "" "$L_CLI_DESC_BUILD_ALL"
            printf "  %-29s %-22s %s\n" "edit, e" "[id]" "$L_CLI_DESC_EDIT"
            printf "  %-29s %-22s %s\n" "menuconfig, k" "<id>" "$L_CLI_DESC_MENUCONFIG"
            printf "  %-29s %-22s %s\n" "import, i" "<id>" "$L_CLI_DESC_IMPORT"
            printf "  %-29s %-22s %s\n" "wizard, w" "" "$L_CLI_DESC_WIZARD"
            printf "  %-29s %-22s %s\n" "clean, c" "[1-6/1-3] [id/All]" "$L_CLI_DESC_CLEAN"
            printf "  %-29s %-22s %s\n" "state, s" "" "$L_CLI_DESC_STATE"
            printf "  %-29s %-22s %s\n" "check-all" "" "$L_CLI_DESC_CHKSUM_ALL"
            printf "  %-29s %-22s %s\n" "check-clear" "[id/All]" "$L_CLI_DESC_CHKSUM_CLEAR"
            printf "  %-29s %-22s %s\n" "check" "<id>" "$L_CLI_DESC_CHKSUM"
            printf "  %-29s %-22s %s\n" "help, -h, --help" "" "$L_CLI_DESC_HELP"
            echo ""
            echo -e "${C_GRY}${L_CLI_HELP_FOOT/"_Builder.bat"/"$script_name"}${C_RST}"
            echo -e "${C_GRY}${L_CLI_USAGE_HEAD}${C_RST}"
            echo -e "${L_CLI_USAGE_1/_Builder.bat/$script_name}"
            echo -e "${L_CLI_USAGE_2/_Builder.bat/$script_name}"
            echo -e "${L_CLI_USAGE_3/_Builder.bat/$script_name}"
            echo -e "${L_CLI_USAGE_4/_Builder.bat/$script_name}"
            echo -e "${L_CLI_USAGE_5/_Builder.bat/$script_name}"
            echo -e "${L_CLI_IB_SRC_HEAD/_Builder.bat/$script_name}"
            echo "  ${L_CLI_IB_SRC_1/_Builder.bat/$script_name}"
            echo "  ${L_CLI_IB_SRC_2/_Builder.bat/$script_name}"
            echo "  ${L_CLI_IB_SRC_3/_Builder.bat/$script_name}"
            echo "  ${L_CLI_IB_SRC_4/_Builder.bat/$script_name}"
            echo ""
            exit 0
            ;;
        STATE)
            local st_f st_p st_s st_m st_h st_pt st_oi st_os
            # Optional phase profiling; keep normal state output unchanged.
            state_now_us() {
                if [[ -n "${EPOCHREALTIME:-}" ]]; then
                    printf '%s' "${EPOCHREALTIME/./}"
                else
                    date +%s%6N
                fi
            }
            echo ""
            echo -e "${C_LBL}${L_ANALYSIS}${C_RST}"
            echo ""
            state_profile_enabled=0
            [[ "${ROUTERFW_STATE_PROFILE:-0}" == "1" ]] && state_profile_enabled=1
            if ((state_profile_enabled)); then state_all_start=$(state_now_us); fi
            for ((i=1; i<=count; i++)); do
                if ((state_profile_enabled)); then state_row_start=$(state_now_us); fi
                p_id="${profiles[$i]%.conf}"
                p_id=$(echo "$p_id" | tr -d '\r')
                f="profiles/${profiles[$i]}"
                this_arch=$(source_profile_value SRC_ARCH "$f")
                [ -z "$this_arch" ] && this_arch="--------"
                if ((state_profile_enabled)); then state_arch_end=$(state_now_us); fi
                read_profile_input_marks "$p_id"
                if ((state_profile_enabled)); then state_input_end=$(state_now_us); fi
                read_profile_output_marks "$p_id"
                if ((state_profile_enabled)); then
                    state_output_end=$(state_now_us)
                    printf '[STATE-PROFILE] %s arch=%dms inputs=%dms outputs=%dms total=%dms\n' \
                        "$p_id" "$(((state_arch_end-state_row_start)/1000))" \
                        "$(((state_input_end-state_arch_end)/1000))" \
                        "$(((state_output_end-state_input_end)/1000))" \
                        "$(((state_output_end-state_row_start)/1000))" >&2
                fi
                printf "    ${C_GRY}[${C_KEY}%2d${C_GRY}]${C_RST} %-45s ${C_LBL}%-20s${C_RST} ${C_GRY}[%s%s%s%s%s%s | %s %s]${C_RST}\n" \
                       "$i" "$p_id" "$this_arch" "$st_f" "$st_p" "$st_s" "$st_m" "$st_h" "$st_pt" "$st_oi" "$st_os"
            done
            if ((state_profile_enabled)); then
                state_all_end=$(state_now_us)
                printf '[STATE-PROFILE] scan-total=%dms profiles=%d\n' \
                    "$(((state_all_end-state_all_start)/1000))" "$count" >&2
            fi
            echo -e "    ${C_GRY}────────────────────────────────────────────────────────────────────────────────────────────────────────────${C_RST}"
            echo -e "    ${L_LEGEND_IND}"
            echo -e "    ${C_GRY}${L_LEGEND_TEXT}${C_RST}"
            echo ""
            exit 0
            ;;
        WIZARD)
            if [[ ! -f system/create_profile.sh ]]; then
                printf '%s\n' "$L_ERR_WIZ" >&2
                exit 1
            fi
            bash system/create_profile.sh
            exit $?
            ;;
        CHECKSUM_ALL)
            do_checksum_all
            exit $?
            ;;
        CHECKSUM_CLEAR)
            # Передаем CLI_ARG1 в функцию (может быть пустым, "all" или ID)
            do_checksum_clear "$CLI_ARG1"
            exit $?
            ;;
        CHECKSUM)
            resolve_profile_by_id "$CLI_ARG1" || exit 1
            do_checksum_profile "$SELECTED_CONF"
            exit $?
            ;;
        BUILD)
            trim1=$(printf '%s' "$CLI_ARG1" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')
            if [ -z "$trim1" ]; then
                echo -e "$L_CLI_ERR_BUILD_NO_ID"
                exit 1
            fi
            resolve_profile_by_id "$CLI_ARG1" || exit 1
            build_routine "$SELECTED_CONF"
            build_status=$?
            if [ "$build_status" -eq 0 ]; then
                echo -e "$L_FINISHED"
            else
                echo -e "${L_BUILD_FATAL} ${L_EXIT_CODE_LABEL} $build_status"
            fi
            exit "$build_status"
            ;;
        EDIT)
            if [ -z "$CLI_ARG1" ]; then
                show_profile_picker EDIT
                if ! read -r -p "    ${C_LBL}${L_PROFILE_NUMBER}: ${C_RST}" e_choice; then
                    echo -e "$L_CLI_ERR_PROFILE_REQUIRED"
                    exit 1
                fi
                e_choice="${e_choice%$'\r'}"
                # CLI without an ID deliberately offers the same profile picker as the menu.
                [ "$e_choice" = "0" ] && exit 0
                if ! e_index=$(profile_index "$e_choice"); then
                    echo -e "${L_CLI_ERR_PROFILE} $e_choice"
                    exit 1
                fi
                if [ "$e_index" -gt 0 ]; then
                    sel_conf="${profiles[$e_index]}"
                    sel_id="${sel_conf%.conf}"
                    echo -e "${C_VAL}[${L_ANALYSIS}]${C_RST} ${C_KEY}${sel_id}${C_RST}"
                    echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
                    if [ -d "custom_files/$sel_id" ] && [ "$(ls -A "custom_files/$sel_id" 2>/dev/null)" ]; then stat_files="${L_FOUND} ${L_ST_SUFFIX_FILES}"; else stat_files="${L_MISSING}"; fi
                    if [ -d "custom_packages/$sel_id" ] && [ "$(ls -A "custom_packages/$sel_id" 2>/dev/null)" ]; then stat_pkgs="${L_FOUND} ${L_ST_SUFFIX_IPK}"; else stat_pkgs="${L_MISSING}"; fi
                    if [ -d "src_packages/$sel_id" ] && [ "$(ls -A "src_packages/$sel_id" 2>/dev/null)" ]; then stat_srcs="${L_FOUND} ${L_ST_SUFFIX_SRC}"; else stat_srcs="${L_MISSING}"; fi
                    if [ -d "firmware_output/sourcebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/sourcebuilder/$sel_id" 2>/dev/null)" ]; then stat_out_s="${L_FOUND} ${L_ST_SUFFIX_OUT_S}"; else stat_out_s="${L_EMPTY}"; fi
                    if [ -d "firmware_output/imagebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/imagebuilder/$sel_id" 2>/dev/null)" ]; then stat_out_i="${L_FOUND} ${L_ST_SUFFIX_OUT_I}"; else stat_out_i="${L_EMPTY}"; fi
                    echo -e "  - ${L_ST_CONF}: ${C_VAL}profiles/$sel_conf${C_RST}"
                    echo -e "  - ${L_ST_OVER}: $stat_files"
                    echo -e "  - ${L_ST_IPK}:  $stat_pkgs"
                    echo -e "  - ${L_ST_SRC}:  $stat_srcs"
                    echo -e "  - ${L_ST_OUTS}: $stat_out_s"
                    echo -e "  - ${L_ST_OUTI}: $stat_out_i"
                    echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
                    echo ""
                    echo -e "${C_VAL}[${L_ACTION}]${C_RST} ${C_VAL}profiles/$sel_conf${C_RST} ${L_IN_EDITOR}"
                    "${EDITOR:-nano}" "profiles/$sel_conf"
                fi
                exit 0
            fi
            resolve_profile_by_id "$CLI_ARG1" || exit 1
            sel_conf="$SELECTED_CONF"
            sel_id="${sel_conf%.conf}"
            # Переход к блоку «открыть редактор» без вывода списка
            echo -e "${C_VAL}[${L_ANALYSIS}]${C_RST} ${C_KEY}${sel_id}${C_RST}"
            echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
            if [ -d "custom_files/$sel_id" ] && [ "$(ls -A "custom_files/$sel_id" 2>/dev/null)" ]; then stat_files="${L_FOUND} ${L_ST_SUFFIX_FILES}"; else stat_files="${L_MISSING}"; fi
            if [ -d "custom_packages/$sel_id" ] && [ "$(ls -A "custom_packages/$sel_id" 2>/dev/null)" ]; then stat_pkgs="${L_FOUND} ${L_ST_SUFFIX_IPK}"; else stat_pkgs="${L_MISSING}"; fi
            if [ -d "src_packages/$sel_id" ] && [ "$(ls -A "src_packages/$sel_id" 2>/dev/null)" ]; then stat_srcs="${L_FOUND} ${L_ST_SUFFIX_SRC}"; else stat_srcs="${L_MISSING}"; fi
            if [ -d "firmware_output/sourcebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/sourcebuilder/$sel_id" 2>/dev/null)" ]; then stat_out_s="${L_FOUND} ${L_ST_SUFFIX_OUT_S}"; else stat_out_s="${L_EMPTY}"; fi
            if [ -d "firmware_output/imagebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/imagebuilder/$sel_id" 2>/dev/null)" ]; then stat_out_i="${L_FOUND} ${L_ST_SUFFIX_OUT_I}"; else stat_out_i="${L_EMPTY}"; fi
            echo -e "  - ${L_ST_CONF}: ${C_VAL}profiles/$sel_conf${C_RST}"
            echo -e "  - ${L_ST_OVER}: $stat_files"
            echo -e "  - ${L_ST_IPK}:  $stat_pkgs"
            echo -e "  - ${L_ST_SRC}:  $stat_srcs"
            echo -e "  - ${L_ST_OUTS}: $stat_out_s"
            echo -e "  - ${L_ST_OUTI}: $stat_out_i"
            echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
            echo ""
            echo -e "${C_VAL}[${L_ACTION}]${C_RST} ${C_VAL}profiles/$sel_conf${C_RST} ${L_IN_EDITOR}"
            "${EDITOR:-nano}" "profiles/$sel_conf"
            exit 0
            ;;
        MENUCONFIG)
            if [ "$BUILD_MODE" != "SOURCE" ]; then
                echo -e "$L_CLI_ERR_SOURCE_ONLY"
                exit 1
            fi
            resolve_profile_by_id "$CLI_ARG1" || exit 1
            confirm_saved_menuconfig "$SELECTED_CONF" || exit 1
            run_menuconfig "$SELECTED_CONF"
            exit $?
            ;;
        IMPORT)
            if [ "$BUILD_MODE" != "SOURCE" ]; then
                echo -e "$L_CLI_ERR_SOURCE_ONLY"
                exit 1
            fi
            resolve_profile_by_id "$CLI_ARG1" || exit 1
            local p_id="${SELECTED_CONF%.conf}"
            p_id=$(echo "$p_id" | tr -d '\r')
            local p_arch=$(source_profile_value SRC_ARCH "profiles/$SELECTED_CONF")
            ROUTERFW_CONTAINER_RUNTIME="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}" bash system/import_ipk.sh "$p_id" "$p_arch"
            exit $?
            ;;
        CLEAN)
            if [ -z "$CLI_ARG1" ] && [ -z "$CLI_ARG2" ]; then
                cleanup_wizard
                exit 0
            fi
            # Тип 9 = prune без цели; при недостатке аргументов (тип без цели) — интерактивное меню (паритет с bat).
            if [ "$CLI_ARG1" = "9" ]; then
                cleanup_wizard_cli "9" "" && exit 0 || exit 1
            fi
            if [ -z "$CLI_ARG2" ]; then
                cleanup_wizard
                exit 0
            fi
            cleanup_wizard_cli "$CLI_ARG1" "$CLI_ARG2" && exit 0 || exit 1
            ;;
        *)
            echo -e "${L_CLI_ERR_UNKNOWN_CMD}${CLI_CMD}${C_RST}"
            exit 1
            ;;
    esac
}
# Возвращаем индикаторы в локальные st_* вызывающей функции. Разделяем фазы для замеров CLI state.
read_profile_input_marks() {
    local p_id=$1
    st_f="${C_GRY}·${C_RST}"; state_file_present "custom_files/$p_id" && st_f="${C_GRY}F${C_RST}"
    st_p="${C_GRY}·${C_RST}"; state_file_present "custom_packages/$p_id" && st_p="${C_KEY}P${C_RST}"
    st_s="${C_GRY}·${C_RST}"; state_file_present "src_packages/$p_id" && st_s="${C_VAL}S${C_RST}"
    st_m="${C_GRY}·${C_RST}"; [ -f "firmware_output/sourcebuilder/$p_id/manual_config" ] && st_m="${C_ERR}M${C_RST}"
    st_h="${C_GRY}·${C_RST}"; [ -f "custom_files/$p_id/hooks.sh" ] && st_h="${C_LBL}H${C_RST}"
    st_pt="${C_GRY}·${C_RST}"; state_file_present "custom_patches/$p_id" && st_pt="${C_GRY}X${C_RST}"
    return 0
}

read_profile_output_marks() {
    local p_id=$1
    st_oi="${C_GRY}··${C_RST}"; state_file_present "firmware_output/imagebuilder/$p_id" && st_oi="${C_VAL}OI${C_RST}"
    st_os="${C_GRY}··${C_RST}"; state_file_present "firmware_output/sourcebuilder/$p_id" && st_os="${C_VAL}OS${C_RST}"
    return 0
}

state_file_present() {
    [[ -d "$1" && -n "$(find "$1" -type f -print -quit 2>/dev/null)" ]]
}

print_profile_columns() {
    # Ширина полей совпадает с форматом строки. В заголовках ZH каждый иероглиф занимает две ячейки.
    local cell=1
    [[ "$SYS_LANG" != ZH ]] || cell=2
    printf '\n    %s ID  %s%*s%s%*s%s%s\n' "$C_GRY" "$H_PROF" "$((51 - ${#H_PROF} * cell))" '' \
        "$H_ARCH" "$((29 - ${#H_ARCH} * cell))" '' "$H_RES" "$C_RST"
    echo -e "    ${C_GRY}────────────────────────────────────────────────────────────────────────────────────────────────────────────${C_RST}"
}

print_profile_legend() {
    echo -e "    ${C_GRY}────────────────────────────────────────────────────────────────────────────────────────────────────────────${C_RST}"
    echo -e "    ${L_LEGEND_IND}"
    echo -e "    ${C_GRY}${L_LEGEND_TEXT}${C_RST}\n"
}

print_menu_frame() {
    # Общая рамка и строка режима у главного экрана и всех подменю.
    local engine=''
    if [[ -n "$CONTAINER_LABEL" ]]; then
        engine=" ${L_BY} ${C_VAL}${CONTAINER_LABEL}${C_RST}"
    fi
    echo -e "${C_GRY}┌────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐${C_RST}"
    printf '  %s%s%s [%s%s%s]%s\n' "$C_VAL" "$1" "$C_RST" "$C_VAL" "$SYS_LANG" "$C_RST" "${2-}"
    printf '  %s: [%s%s]\n' "$L_CUR_MODE" "$MODE_TITLE" "$engine"
    [[ -z "${3-}" ]] || printf '  %s\n' "$3"
    echo -e "${C_GRY}└────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┘${C_RST}"
}

show_profile_picker() {
    # Только вывод. Берём уже проверенный список, чтобы номера совпадали с главным меню.
    # CLI edit не требует запуска движка: не показываем неподтверждённое имя среды.
    local title hint='' info='' i
    case "$1" in APK|IMPORT) package_summary_labels ;; esac
    clear_menu_screen
    case "$1" in
        EDIT)       title=$L_EDIT_TITLE; hint=$L_SEL_PROF ;;
        APK)        title=$L_APK_SELECT_PROFILE ;;
        IMPORT)     title=$L_IMPORT_IPK_TITLE; hint=$L_SEL_IMPORT ;;
        MENUCONFIG) title=$L_K_TITLE; hint=$L_K_SEL
            info="${L_K_DESC}: ${C_LBL}firmware_output/sourcebuilder/${C_VAL}[PROFILE_ID]${C_RST}" ;;
        CLEAN)      title=$L_CLEAN_HEADER; hint=$L_CLEAN_PROF_SEL; info=$2 ;;
        *) return 1 ;;
    esac
    print_menu_frame "$title" "" "$info"
    [[ -z "$hint" ]] || printf '    %s%s:%s\n' "$C_LBL" "$hint" "$C_RST"
    print_profile_columns
    for ((i=1; i<=count; i++)); do
        if [[ -n "$CLI_CMD" ]]; then
            # У CLI-селектора нет главного экрана: читаем метаданные на месте.
            print_menu_profile_row "$i" "${profiles[$i]%.conf}"
        else
            printf '%s\n' "${profile_rows[$i]}"
        fi
    done
    ((count)) || printf '    %s\n' "$L_EMPTY"
    print_profile_legend
    if [[ "$1" == CLEAN && ${3:-0} == 1 ]]; then
        printf '    %s[%sA%s] %s%s\n' "$C_LBL" "$C_KEY" "$C_LBL" "$L_CLEAN_ALL_PROF" "$C_RST"
    elif [[ "$1" == APK ]] && ((count > 0)); then
        printf '    %s[%sA%s] %s%s\n' "$C_LBL" "$C_KEY" "$C_LBL" "$L_APK_SCAN_ALL" "$C_RST"
    elif [[ "$1" == IMPORT ]] && ((count > 0)); then
        printf '    %s[%sA%s] %s%s\n' "$C_LBL" "$C_KEY" "$C_LBL" "$L_IMPORT_ALL" "$C_RST"
    fi
    printf '    %s[%s0%s] %s%s\n\n' "$C_LBL" "$C_KEY" "$C_LBL" "$L_BACK" "$C_RST"
}

package_summary_labels() {
    # Смешанная версия распаковки: если новых ключей нет, не теряем подписи.
    if [[ "$SYS_LANG" == RU ]]; then
        : "${L_APK_SCAN_ALL:=Сканировать все профили (без изменений)}"
        : "${L_IMPORT_ALL:=Импортировать пакеты для всех профилей}"
        : "${L_APK_SCAN_ISSUES:=Профилей с предупреждениями или ошибками}"
        : "${L_PKG_SUMMARY:=Итоги работы с пакетами}"
        : "${L_PKG_EMPTY:=Профилей без пакетов}"
        : "${L_PKG_MISSING:=Профилей без отчёта}"
        : "${L_PKG_FOUND:=Найдено пакетов}"
        : "${L_PKG_CHECKED:=Проверено}"
        : "${L_PKG_IMPORTED:=Импортировано}"
        : "${L_PKG_SKIPPED:=Пропущено}"
        : "${L_PKG_PENDING:=Не обработано}"
        : "${L_PKG_WARNINGS:=Предупреждений}"
        : "${L_PKG_ERRORS:=Ошибок пакетов}"
        : "${L_PKG_PROFILES:=Профили}"
        : "${L_PKG_PACKAGES:=Пакеты}"
        : "${L_PKG_DETAILS:=По профилям}"
    else
        : "${L_APK_SCAN_ALL:=Scan all profiles (read-only)}"
        : "${L_IMPORT_ALL:=Import packages for all profiles}"
        : "${L_APK_SCAN_ISSUES:=Profiles with warnings or errors}"
        : "${L_PKG_SUMMARY:=Package operation summary}"
        : "${L_PKG_EMPTY:=Profiles without packages}"
        : "${L_PKG_MISSING:=Profiles without a report}"
        : "${L_PKG_FOUND:=Packages found}"
        : "${L_PKG_CHECKED:=Checked}"
        : "${L_PKG_IMPORTED:=Imported}"
        : "${L_PKG_SKIPPED:=Skipped}"
        : "${L_PKG_PENDING:=Not processed}"
        : "${L_PKG_WARNINGS:=Warnings}"
        : "${L_PKG_ERRORS:=Package errors}"
        : "${L_PKG_PROFILES:=Profiles}"
        : "${L_PKG_PACKAGES:=Packages}"
        : "${L_PKG_DETAILS:=By profile}"
    fi
}

run_package_profiles() {
    # Берём тот же список, что показан на экране. У каждого профиля своя
    # архитектура и свой импорт: согласие на замену не переходит к соседу.
    package_summary_labels
    local conf arch failures=0 tone="$C_GRY" title="$L_APK_SCAN_ALL" helper=system/apk_scanner.sh
    local missing_tone="$C_GRY" issues_tone="$C_GRY" pending_tone="$C_GRY"
    local runtime="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}"
    local dir file row rc done_label="$L_PKG_CHECKED" issues_label="$L_PKG_WARNINGS"
    local total_found=0 total_done=0 total_skipped=0 total_issues=0 total_pending=0 empty=0 missing=0
    local found done skipped issues index=0 detail_count=0
    local -a problem_profiles=()
    if [[ "$1" == IMPORT ]]; then
        title=$L_IMPORT_ALL
        helper=system/import_ipk.sh
        done_label=$L_PKG_IMPORTED
        issues_label=$L_PKG_ERRORS
    fi
    clear_menu_screen
    print_menu_frame "$title"
    if [[ ! -f "$helper" ]]; then
        printf '%s %s\n' "$L_R_ERR" "$helper" >&2
        read -r -p "$L_PRESS_ENTER" || true
        return 1
    fi
    if ! mkdir -p -- tmp || ! dir=$(mktemp -d "$PWD/tmp/package-summary.XXXXXXXX"); then
        printf '%s: tmp\n' "$L_R_ERR" >&2
        read -r -p "$L_PRESS_ENTER" || true
        return 1
    fi
    for conf in "${profiles[@]}"; do
        file="$dir/$((++index)).txt"
        arch=$(source_profile_value SRC_ARCH "profiles/$conf")
        [[ "$arch" != unknown ]] || arch=
        rc=0
        if [[ "$1" == IMPORT ]]; then
            ROUTERFW_PACKAGE_STATS="$file" ROUTERFW_IMPORT_MENU_WAITS=1 ROUTERFW_CONTAINER_RUNTIME="$runtime" \
                bash "$helper" "${conf%.conf}" "$arch" || rc=$?
        else
            ROUTERFW_PACKAGE_STATS="$file" APK_SCANNER_LANG="$SYS_LANG" ROUTERFW_CONTAINER_RUNTIME="$runtime" \
                bash "$helper" "${conf%.conf}" "$arch" --check-only </dev/null || rc=$?
        fi
        if ((rc != 0)); then
            ((++failures))
            problem_profiles+=("${conf%.conf}")
        fi
        row=
        [[ ! -f "$file" ]] || row=$(<"$file")
        rm -f -- "$file"
        # Нет отчёта или строка повреждена: не считаем такой профиль пустым.
        if [[ ! "$row" =~ ^(0|[1-9][0-9]{0,7})\ (0|[1-9][0-9]{0,7})\ (0|[1-9][0-9]{0,7})\ (0|[1-9][0-9]{0,7})$ ]]; then
            ((++missing))
            continue
        fi
        found=${BASH_REMATCH[1]} done=${BASH_REMATCH[2]} skipped=${BASH_REMATCH[3]} issues=${BASH_REMATCH[4]}
        local pending=$((found - done - skipped))
        [[ "$1" != IMPORT ]] || ((pending-=issues))
        if ((pending < 0)); then
            ((++missing))
            continue
        fi
        ((total_found+=found, total_done+=done, total_skipped+=skipped, total_issues+=issues, total_pending+=pending))
        if ((found == 0 && rc == 0)); then ((++empty)); fi
    done
    ((failures == 0)) || tone="$C_KEY"
    ((missing == 0)) || missing_tone="$C_KEY"
    ((total_issues == 0)) || issues_tone="$C_KEY"
    ((total_pending == 0)) || pending_tone="$C_KEY"
    # Сводка сканера продолжает журнал проверки, а не заменяет его на экране.
    if [[ "$1" == IMPORT ]]; then clear_menu_screen; fi
    printf '\n'
    print_menu_frame "$L_PKG_SUMMARY" "" "$title"
    printf '\n    %s%s%s\n' "$C_LBL" "$L_PKG_PROFILES" "$C_RST"
    printf '      %s: %s%d/%d%s\n' "$L_APK_SCAN_ISSUES" "$tone" "$failures" "$count" "$C_RST"
    [[ ${#problem_profiles[@]} == 0 ]] || printf '        %s%s%s\n' "$C_KEY" "${problem_profiles[*]}" "$C_RST"
    printf '      %s: %s%d%s    %s: %s%d%s\n' "$L_PKG_EMPTY" "$C_GRY" "$empty" "$C_RST" "$L_PKG_MISSING" "$missing_tone" "$missing" "$C_RST"
    printf '\n    %s%s%s\n' "$C_LBL" "$L_PKG_PACKAGES" "$C_RST"
    printf '      %s: %d    %s: %s%d%s\n' "$L_PKG_FOUND" "$total_found" "$done_label" "$C_OK" "$total_done" "$C_RST"
    [[ "$1" != IMPORT ]] || printf '      %s: %s%d%s\n' "$L_PKG_SKIPPED" "$C_GRY" "$total_skipped" "$C_RST"
    printf '      %s: %s%d%s    %s: %s%d%s\n\n' "$issues_label" "$issues_tone" "$total_issues" "$C_RST" "$L_PKG_PENDING" "$pending_tone" "$total_pending" "$C_RST"
    index=0
    for conf in "${profiles[@]}"; do
        file="$dir/$((++index)).txt.details"
        if [[ -s "$file" ]]; then
            ((detail_count > 0)) || printf '    %s%s%s\n' "$C_LBL" "$L_PKG_DETAILS" "$C_RST"
            ((++detail_count))
            printf '      %s%s%s\n' "$C_VAL" "${conf%.conf}" "$C_RST"
            cat -- "$file"
            printf '\n'
        fi
        rm -f -- "$file"
    done
    rmdir -- "$dir"
    read -r -p "   ${C_LBL}${L_PRESS_ENTER} ${C_RST}" || true
}

# Paint the entire menu row, including the spaces between columns. Reset only
# the foreground inside a stripe, then reset all attributes at the row boundary.
print_menu_profile_row() {
    local row_bg='' row_fg="$C_RST" row cache_row=0 i
    # Как в state, пустая подпапка ещё не означает наличие файла.
    if (( $# == 2 )); then
        [[ -n "${CLI_CMD:-}" ]] || cache_row=1
        local p_id=$2 arch st_f st_p st_s st_m st_h st_pt st_oi st_os
        arch=$(source_profile_value SRC_ARCH "profiles/$p_id.conf")
        [[ -n "$arch" ]] || arch="--------"
        read_profile_input_marks "$p_id"
        read_profile_output_marks "$p_id"
        set -- "$1" "$p_id" "$arch" "$st_f" "$st_p" "$st_s" "$st_m" "$st_h" "$st_pt" "$st_oi" "$st_os"
    fi
    local -a marks=("${@:4}")
    if [[ -t 1 && ${TERM:-dumb} != dumb && -z ${NO_COLOR:-} ]] && (( $1 % 2 == 0 )); then
        row_bg="${ESC}[48;5;235m"
        row_fg="${ESC}[39m"
        for i in "${!marks[@]}"; do
            marks[i]=${marks[i]//"$C_RST"/"$row_fg"}
        done
    fi
    printf -v row '%s    %s[%s%2d%s]%s %-50s %s%-28s%s %s[%s%s%s%s%s%s | %s %s]%s' \
        "$row_bg" "$C_GRY" "$C_KEY" "$1" "$C_GRY" "$row_fg" "$2" "$C_LBL" "$3" "$row_fg" \
        "$C_GRY" "${marks[@]}" "$C_RST"
    # Снимок живёт до следующего показа главного экрана, как в BAT.
    ((cache_row == 0)) || profile_rows[$1]=$row
    printf '%s\n' "$row"
}

# === ГЛАВНОЕ МЕНЮ ===
while true; do
    clear_menu_screen output-tty
    if [ "$BUILD_MODE" == "IMAGE" ]; then
        MODE_TITLE="$L_MODE_IMG"
        OPPOSITE_MODE="SOURCE"
        TARGET_VAR="IMAGEBUILDER_URL"
        MODE_COLOR="${ESC}[36m" # Cyan
    else
        MODE_TITLE="$L_MODE_SRC"
        OPPOSITE_MODE="IMAGE"
        TARGET_VAR="SRC_BRANCH"
        MODE_COLOR="${ESC}[35m" # Magenta
    fi

    profiles=()
    profile_rows=()
    count=0

    if [ -z "$CLI_CMD" ]; then
        header_tail="    ${C_LBL}https://github.com/iqubik/routerFW${C_RST}"
        if [[ -n $UPDATE_CACHE ]]; then
            update_label="$C_GRY$L_UPDATE_CHECK$C_RST"
            if [[ -f $UPDATE_CACHE ]]; then
                update_label="$C_GRY$L_UPDATE_UNKNOWN$C_RST"
                if IFS= read -r update_record < "$UPDATE_CACHE"; then
                    case $update_record in
                        "$VER_NUM current") update_label="$C_GRY$L_UPDATE_CURRENT$C_RST" ;;
                        "$VER_NUM new "*|"$VER_NUM ahead "*)
                            update_tag=${update_record#"$VER_NUM "}
                            update_tag=${update_tag#* }
                            if [[ $update_tag =~ ^[0-9]{1,6}\.[0-9]{1,6}(\.[0-9]{1,6})?$ ]]; then
                                if [[ $update_record == "$VER_NUM ahead "* ]]; then
                                    update_label="$C_KEY$L_UPDATE_AHEAD$C_RST $C_GRY|$C_RST $L_UPDATE_LATEST $update_tag"
                                else
                                    update_label="$C_OK$L_UPDATE_AVAILABLE $update_tag$C_RST"
                                fi
                            fi ;;
                    esac
                fi
            fi
            header_tail+="  $update_label"
        fi
        print_menu_frame "OpenWrt FW Linux Builder ${VER_NUM}" "$header_tail"
        echo -e "    ${C_LBL}${L_PROFILES}:${C_RST}"
        print_profile_columns
    fi

    while IFS= read -r f; do
        [ -e "$f" ] || continue
        p_name=$(basename "$f")
        # Очищаем имя от возможных невидимых символов Windows (\r)
        p_id=$(echo "${p_name%.conf}" | tr -d '\r')
        if ! is_safe_profile_token "$p_id"; then
            echo -e "${C_ERR}[WARN] $L_UNSAFE_PROFILE ${p_name}${C_RST}"
            continue
        fi
        ((count++))
        profiles[$count]=$p_name
        
        # Build workers initialize only the profile that will actually run.
        # Help/state do not rewrite the per-profile inputs just to list them.
        case "$CLI_CMD" in
            HELP|STATE|BUILD|BUILD_ALL) ;;
            *) ensure_profile_dirs "$p_id" ALL || : ;;
        esac

        [[ -z "$CLI_CMD" ]] || continue

        print_menu_profile_row "$count" "$p_id"
    done < <(printf '%s\n' profiles/*.conf | LC_ALL=C sort)

    # === CLI: диспетчеризация (после построения списка профилей) ===
    if [ -n "$CLI_CMD" ]; then
        if [ "$CLI_CMD" = "BUILD_ALL" ]; then
            run_build_all 0
            exit $?
        fi
        dispatch_cli
    fi

    print_profile_legend
    
# Убрали %-18s и %-22s. 
    # После "Собрать ВСЕ" стоит 2 пробела, а после "Обслуживание" — 1. Это выровняет [M] и [W].
    # %-10s для $OPPOSITE_MODE (SOURCE) оставляем, так как английские слова printf считает правильно.
    
    printf "    ${C_LBL}[${C_KEY}A${C_LBL}] %s     ${C_LBL}[${C_KEY}M${C_LBL}] %s ${C_VAL}%s${C_RST}  ${C_LBL}[${C_KEY}E${C_LBL}] %s${C_RST}\n" \
           "$L_BTN_ALL" "$L_BTN_SWITCH" "$OPPOSITE_MODE" "$L_BTN_EDIT"

    # Добавлен еще один (третий) пробел перед скобкой [0]
    printf "    ${C_LBL}[${C_KEY}C${C_LBL}] %s    ${C_LBL}[${C_KEY}W${C_LBL}] %s   ${C_LBL}[${C_KEY}0${C_LBL}] %s${C_RST}\n" \
           "$L_BTN_CLEAN" "$L_BTN_WIZ" "$L_BTN_EXIT"

    if [ "$BUILD_MODE" == "SOURCE" ]; then
        printf "    ${C_LBL}[${C_KEY}K${C_LBL}] %s   ${C_LBL}[${C_KEY}I${C_LBL}] %s${C_RST}\n" "${L_BTN_MENUCONFIG}" "${L_BTN_IPK}"
    fi
    if [ "$BUILD_MODE" != "SOURCE" ]; then
        printf "    ${C_LBL}[${C_KEY}S${C_LBL}] %s${C_RST}\n" "${L_APK_MENU}"
    fi
    echo ""

    read -p "${C_LBL}${L_CHOICE}${C_VAL} ⚡ ${C_RST}" choice
    choice="${choice^^}"

    case "$choice" in
        0) 
            echo -ne "${C_ERR}${L_EXIT_CONFIRM}${C_RST}"
            read -r exit_confirm
            if [[ -z "$exit_confirm" || "$exit_confirm" =~ ^[Yy]$ ]]; then
                echo -e "${C_OK}${L_EXIT_BYE}${C_RST}"
                read -r -n 1 -s -t 3 || true
                exit 0
            fi 
            continue ;;
        M)
            [[ "$BUILD_MODE" == "IMAGE" ]] && BUILD_MODE="SOURCE" || BUILD_MODE="IMAGE" ;;
        S)
            if [ "$BUILD_MODE" == "SOURCE" ]; then continue; fi
            show_profile_picker APK
            read -r -p "    ${C_LBL}${L_APK_PROFILE_ID}: ${C_RST}" s_choice
            if [[ "${s_choice^^}" == A ]] && ((count > 0)); then
                run_package_profiles SCAN
            elif s_choice=$(profile_index "$s_choice"); then
                sel_conf="${profiles[$s_choice]}"
                sel_id="${sel_conf%.conf}"
                # Извлекаем SRC_ARCH из профиля
                sel_arch=$(source_profile_value SRC_ARCH "profiles/$sel_conf")
                echo ""
                clear_menu_screen
                export APK_SCANNER_LANG="$SYS_LANG"
                ROUTERFW_APK_MENU_WAITS=1 ROUTERFW_CONTAINER_RUNTIME="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}" bash "system/apk_scanner.sh" "$sel_id" "$sel_arch" || true
                read -r -p "$L_PRESS_ENTER" || true
            fi
            continue ;;
        E)
            show_profile_picker EDIT
            read -r -p "    ${C_LBL}${L_PROFILE_NUMBER}: ${C_RST}" e_choice
            
            if e_choice=$(profile_index "$e_choice"); then
                sel_conf="${profiles[$e_choice]}"
                sel_id="${sel_conf%.conf}"
                
                clear_menu_screen
                print_menu_frame "$L_EDIT_TITLE"
                echo -e "${C_VAL}[${L_ANALYSIS}]${C_RST} ${C_KEY}${sel_id}${C_RST}"
                echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
                
                # Определяем статусы (как в BAT)
                # 1. Custom Files
                if [ -d "custom_files/$sel_id" ] && [ "$(ls -A "custom_files/$sel_id" 2>/dev/null)" ]; then
                    stat_files="${L_FOUND} ${L_ST_SUFFIX_FILES}"
                else
                    stat_files="${L_MISSING}"
                fi
                
                # 2. Custom Packages (IPK)
                if [ -d "custom_packages/$sel_id" ] && [ "$(ls -A "custom_packages/$sel_id" 2>/dev/null)" ]; then
                    stat_pkgs="${L_FOUND} ${L_ST_SUFFIX_IPK}"
                else
                    stat_pkgs="${L_MISSING}"
                fi

                # 3. Source Packages (Src)
                if [ -d "src_packages/$sel_id" ] && [ "$(ls -A "src_packages/$sel_id" 2>/dev/null)" ]; then
                    stat_srcs="${L_FOUND} ${L_ST_SUFFIX_SRC}"
                else
                    stat_srcs="${L_MISSING}"
                fi

                # 4. Outputs
                if [ -d "firmware_output/sourcebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/sourcebuilder/$sel_id" 2>/dev/null)" ]; then
                    stat_out_s="${L_FOUND} ${L_ST_SUFFIX_OUT_S}"
                else
                    stat_out_s="${L_EMPTY}"
                fi
                
                if [ -d "firmware_output/imagebuilder/$sel_id" ] && [ "$(ls -A "firmware_output/imagebuilder/$sel_id" 2>/dev/null)" ]; then
                    stat_out_i="${L_FOUND} ${L_ST_SUFFIX_OUT_I}"
                else
                    stat_out_i="${L_EMPTY}"
                fi

                # Вывод отчета
                echo -e "  - ${L_ST_CONF}: ${C_VAL}profiles/$sel_conf${C_RST}"
                echo -e "  - ${L_ST_OVER}: $stat_files"
                echo -e "  - ${L_ST_IPK}:  $stat_pkgs"
                echo -e "  - ${L_ST_SRC}:  $stat_srcs"
                echo -e "  - ${L_ST_OUTS}: $stat_out_s"
                echo -e "  - ${L_ST_OUTI}: $stat_out_i"
                echo -e "${C_GRY}${L_SEPARATOR}${C_RST}"
                echo ""
                
                echo -e "${C_VAL}[${L_ACTION}]${C_RST} ${C_VAL}profiles/$sel_conf${C_RST} ${L_IN_EDITOR}"
                echo -e "${C_LBL}[INFO]${C_RST} $L_NANO_EXIT"
                sleep 1
                
                "${EDITOR:-nano}" "profiles/$sel_conf"
            fi 
            ;;
        A)
            clear_menu_screen
            run_build_all 1
            ;;
        K)
            if [ "$BUILD_MODE" == "SOURCE" ]; then
                show_profile_picker MENUCONFIG
                read -r -p "    ${C_LBL}${L_PROFILE_NUMBER}: ${C_RST}" k_id
                # Проверка ввода и запуск (если 0 или пусто - ничего не делаем)
                if k_id=$(profile_index "$k_id"); then
                    if confirm_saved_menuconfig "${profiles[$k_id]}"; then
                        run_menuconfig "${profiles[$k_id]}"
                    else
                        read -r -p "$L_PRESS_ENTER"
                    fi
                fi
            fi ;;
        F)
            clear_menu_screen output-tty
            do_checksum_all
            echo ""
            read -p "$L_PRESS_ENTER"
            ;;
        P)
            if [ -f "_packer.sh" ]; then
                clear_menu_screen
                bash "_packer.sh"
                if [[ -t 0 && -t 1 ]]; then read -r -p "$L_PRESS_ENTER" || true; fi
            fi
            ;;
        Z)
            # В поставке нет проверяльщика: скрытая клавиша ведёт себя как неверный ввод.
            if [[ ! -f ./scripts/firmware-check.sh ]]; then
                echo -e "${C_ERR}${L_ERR_INPUT}${C_RST}"
                sleep 1
                continue
            fi
            clear_menu_screen
            SYS_LANG="$SYS_LANG" bash ./scripts/firmware-check.sh --lang "$SYS_LANG" || true
            ;;
        T)
            # Штатный Windows TestGate доступен из WSL только в рабочем дереве
            # на Windows-диске. Для Linux не подменяем его другим набором тестов.
            if [[ -f ./scripts/testgate.sh ]]; then
                testgate_cmd=(bash ./scripts/testgate.sh)
            elif [[ -f ./scripts/testgate.bat ]] && is_wsl_environment &&
                 command -v cmd.exe >/dev/null 2>&1 &&
                 [[ "$(wslpath -w "$PROJECT_DIR" 2>/dev/null)" == [A-Za-z]:\\* ]]; then
                testgate_color=auto
                if [[ -t 1 && "${TERM:-dumb}" != dumb && -z "${NO_COLOR:-}" ]]; then
                    testgate_color=always
                fi
                testgate_cmd=(cmd.exe /d /c call 'scripts\testgate.bat' --lang "$SYS_LANG" --color "$testgate_color" --no-header)
                [[ ${ROUTERFW_TESTGATE_CI:-0} != 1 ]] || testgate_cmd+=(--ci)
            else
                echo -e "${C_ERR}${L_ERR_INPUT}${C_RST}"
                sleep 1
                continue
            fi
            # Шапку рисует меню, а не дочерний процесс: в WSL cmd.exe может
            # не считать вывод терминалом. Дочерний ввод остаётся закрытым.
            clear_menu_screen output-tty
            print_menu_frame "TestGate"
            if [[ ${testgate_cmd[0]} == cmd.exe ]]; then
                # Ведём вывод через WSL, чтобы Windows-процесс не перерисовал
                # консоль поверх только что очищенного экрана.
                SYS_LANG="$SYS_LANG" "${testgate_cmd[@]}" </dev/null 2>&1 | cat
            else
                SYS_LANG="$SYS_LANG" "${testgate_cmd[@]}" </dev/null
            fi
            read -r -p "$L_PRESS_ENTER" || true
            ;;
        C)
            cleanup_wizard ;;
        I)
            if [ "$BUILD_MODE" == "SOURCE" ]; then
                show_profile_picker IMPORT
                read -r -p "    ${C_LBL}${L_PROFILE_NUMBER}: ${C_RST}" i_id
                if [[ "${i_id^^}" == A ]] && ((count > 0)); then
                    run_package_profiles IMPORT
                elif i_id=$(profile_index "$i_id"); then
                    p_id="${profiles[$i_id]%.conf}"
                    # FIX: Добавили tr -d '\r' для защиты от Windows-символов
                    p_arch=$(source_profile_value SRC_ARCH "profiles/${profiles[$i_id]}")
                    clear_menu_screen
                    ROUTERFW_IMPORT_MENU_WAITS=1 ROUTERFW_CONTAINER_RUNTIME="${CONTAINER_CMD[0]:-$CONTAINER_RUNTIME}" bash system/import_ipk.sh "$p_id" "$p_arch"
                    if [[ -t 0 && -t 1 ]]; then read -r -p "$L_PRESS_ENTER" || true; fi
                fi
            fi ;;
        W)
            clear_menu_screen
            [ -f "system/create_profile.sh" ] && bash "system/create_profile.sh" || echo "$L_ERR_WIZ"
            read -p "$L_PRESS_ENTER" ;;
        *)
            if choice_index=$(profile_index "$choice"); then
                clear_menu_screen
                # Фактический вызов функции сборки
                build_routine "${profiles[$choice_index]}"
                read -p "$L_DONE_MENU"
            else
                # Важно: здесь тоже должны быть пробелы!
                [ -n "$choice" ] && echo -e "${C_ERR}${L_ERR_INPUT}${C_RST}" && sleep 1
            fi 
            ;;
    esac
done
# checksum:MD5=e6ec21529ae3007c7cdfaff8b57d1075