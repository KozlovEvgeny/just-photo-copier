#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_FILE="${ROOT_DIR}/just-photo-copier.desktop"
RUN_SCRIPT="${ROOT_DIR}/run.sh"
ICON_FILE="${ROOT_DIR}/src/just_photo_copier/ui/camera-photo.png"
VENV_DIR="${ROOT_DIR}/.venv"

APPS_DIR="${HOME}/.local/share/applications"
TARGET_DESKTOP="${APPS_DIR}/just-photo-copier.desktop"
MAC_APP_DIR="${HOME}/Applications/Just Photo Copier.app"

AUTO_YES=false
SKIP_DEPS=false
SKIP_UPDATE_CHECK=false
SKIP_LOCATION_CONFIRM=false
UPDATE_CHECKED=false
OS_NAME="$(uname -s)"
ORIG_ARGS=("$@")

is_ru_locale() {
    local loc="${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}"
    case "${loc}" in
        ru*|RU*) return 0 ;;
        *) return 1 ;;
    esac
}

msg_ru_en() {
    if is_ru_locale; then
        printf '%s' "$1"
    else
        printf '%s' "$2"
    fi
}

if [[ "${JPC_SKIP_UPDATE_CHECK:-}" == "1" ]]; then
    SKIP_UPDATE_CHECK=true
fi

for arg in "$@"; do
    case "${arg}" in
        -y|--yes)
            AUTO_YES=true
            ;;
        --skip-deps)
            SKIP_DEPS=true
            ;;
        --skip-update-check)
            SKIP_UPDATE_CHECK=true
            ;;
        --skip-location-confirm)
            SKIP_LOCATION_CONFIRM=true
            ;;
        -h|--help)
            cat <<'EOF'
Usage: ./install.sh [OPTIONS]

Cross-platform installer for Linux, macOS, and Windows (Git Bash):
  - Confirms registering the app to run from its current directory
  - Checks GitHub Releases when online and offers to download & install the latest version
  - Checks/installs minimum required components (Python 3, Tkinter, ExifTool, Pillow>=10)
  - Configures .venv automatically when needed
  - Registers desktop integration:
      * Linux: updates Exec=/Icon= in just-photo-copier.desktop and installs to ~/.local/share/applications/
      * macOS: creates ~/Applications/Just Photo Copier.app bundle with icon
      * Windows (Git Bash): delegates to install.ps1 to create Start Menu integration

Options:
  -y, --yes                 Accept prompts and install missing packages/updates automatically
  --skip-deps               Skip checking/installing system and Python dependencies
  --skip-update-check       Skip checking GitHub for a newer release
  --skip-location-confirm   Skip interactive confirmation of the current install path
  -h, --help                Show this help message
EOF
            exit 0
            ;;
        *)
            echo "$(msg_ru_en "Неизвестный параметр: ${arg}" "Unknown option: ${arg}")" >&2
            exit 1
            ;;
    esac
done

case "${OS_NAME}" in
    MINGW*|MSYS*|CYGWIN*)
        if command -v powershell.exe >/dev/null 2>&1; then
            if [[ -f "${ROOT_DIR}/install.ps1" ]]; then
                ps_script="${ROOT_DIR}/install.ps1"
                if command -v cygpath >/dev/null 2>&1; then
                    ps_script="$(cygpath -w "${ps_script}")"
                fi
                ps_args=(-ExecutionPolicy Bypass -File "${ps_script}")
                [[ "${AUTO_YES}" == true ]] && ps_args+=(-Yes)
                [[ "${SKIP_DEPS}" == true ]] && ps_args+=(-SkipDeps)
                [[ "${SKIP_UPDATE_CHECK}" == true ]] && ps_args+=(-SkipUpdateCheck)
                [[ "${SKIP_LOCATION_CONFIRM}" == true ]] && ps_args+=(-SkipLocationConfirm)
                exec powershell.exe "${ps_args[@]}"
            fi
        else
            echo "$(msg_ru_en "Ошибка: для Windows требуется PowerShell. Запустите install.bat или install.ps1." "Error: PowerShell is required on Windows. Please run install.bat or install.ps1.")" >&2
            exit 1
        fi
        ;;
esac

run_as_root() {
    if [[ "${EUID}" -eq 0 ]]; then
        "$@"
    elif command -v sudo >/dev/null 2>&1; then
        sudo "$@"
    else
        echo "$(msg_ru_en "Ошибка: требуются права root (или sudo) для выполнения: $*" "Error: root privileges (or sudo) are required to run: $*")" >&2
        return 1
    fi
}

check_pillow() {
    local py_cmd="$1"
    "${py_cmd}" - <<'PY' >/dev/null 2>&1
import PIL
from PIL import Image
major = int(str(getattr(PIL, "__version__", "0")).split(".", 1)[0])
if major < 10:
    raise SystemExit(1)
PY
}

confirm_or_abort() {
    local prompt_text="$1"
    local manual_hint="$2"
    if [[ "${AUTO_YES}" == true ]]; then
        return 0
    fi
    if [[ -t 0 ]]; then
        read -r -p "${prompt_text} [Y/n] " reply
        if [[ -z "${reply}" || "${reply}" =~ ^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$ ]]; then
            return 0
        fi
        echo "$(msg_ru_en "Установка отменена: отсутствуют обязательные зависимости." "Installation cancelled: required dependencies are missing.")" >&2
        return 1
    fi
    echo "$(msg_ru_en "Запустите с флагом --yes для автоматической установки или выполните:" "Run with --yes to install automatically, or execute:")" >&2
    echo "  ${manual_hint}" >&2
    return 1
}

ensure_dependencies_linux() {
    local missing_sys=()
    local need_venv=false

    if ! command -v python3 >/dev/null 2>&1; then
        missing_sys+=("python3")
    elif ! python3 -c "import tkinter" >/dev/null 2>&1; then
        missing_sys+=("tkinter")
    fi

    if ! command -v exiftool >/dev/null 2>&1; then
        missing_sys+=("exiftool")
    fi

    if [[ -x "${VENV_DIR}/bin/python3" ]] && check_pillow "${VENV_DIR}/bin/python3"; then
        need_venv=false
    elif command -v python3 >/dev/null 2>&1 && check_pillow "python3"; then
        need_venv=false
    else
        need_venv=true
        if command -v python3 >/dev/null 2>&1; then
            if ! python3 -m venv --help >/dev/null 2>&1 || ! python3 -c "import ensurepip" >/dev/null 2>&1; then
                missing_sys+=("python3-venv")
            fi
        fi
    fi

    if [[ "${#missing_sys[@]}" -gt 0 ]]; then
        echo "$(msg_ru_en "Отсутствуют обязательные системные компоненты: ${missing_sys[*]}" "Missing required system component(s): ${missing_sys[*]}")"
        local pkg_mgr=""
        local install_cmd=()

        if command -v apt-get >/dev/null 2>&1; then
            pkg_mgr="apt-get"
            local apt_pkgs=()
            for item in "${missing_sys[@]}"; do
                case "${item}" in
                    python3) apt_pkgs+=("python3") ;;
                    python3-venv) apt_pkgs+=("python3-venv") ;;
                    tkinter) apt_pkgs+=("python3-tk") ;;
                    exiftool) apt_pkgs+=("libimage-exiftool-perl") ;;
                esac
            done
            install_cmd=(apt-get install -y "${apt_pkgs[@]}")
        elif command -v dnf >/dev/null 2>&1; then
            pkg_mgr="dnf"
            local dnf_pkgs=()
            for item in "${missing_sys[@]}"; do
                case "${item}" in
                    python3|python3-venv) dnf_pkgs+=("python3") ;;
                    tkinter) dnf_pkgs+=("python3-tkinter") ;;
                    exiftool) dnf_pkgs+=("perl-Image-ExifTool") ;;
                esac
            done
            install_cmd=(dnf install -y "${dnf_pkgs[@]}")
        elif command -v pacman >/dev/null 2>&1; then
            pkg_mgr="pacman"
            local pac_pkgs=()
            for item in "${missing_sys[@]}"; do
                case "${item}" in
                    python3|python3-venv) pac_pkgs+=("python") ;;
                    tkinter) pac_pkgs+=("tk") ;;
                    exiftool) pac_pkgs+=("perl-image-exiftool") ;;
                esac
            done
            install_cmd=(pacman -S --needed --noconfirm "${pac_pkgs[@]}")
        elif command -v zypper >/dev/null 2>&1; then
            pkg_mgr="zypper"
            local zyp_pkgs=()
            for item in "${missing_sys[@]}"; do
                case "${item}" in
                    python3|python3-venv) zyp_pkgs+=("python3") ;;
                    tkinter) zyp_pkgs+=("python3-tk") ;;
                    exiftool) zyp_pkgs+=("exiftool") ;;
                esac
            done
            install_cmd=(zypper install -y "${zyp_pkgs[@]}")
        fi

        if [[ -z "${pkg_mgr}" ]]; then
            echo "$(msg_ru_en "Ошибка: неподдерживаемый пакетный менеджер. Установите вручную: ${missing_sys[*]}" "Error: unsupported package manager. Please install: ${missing_sys[*]}")" >&2
            exit 1
        fi

        local hint="sudo ${install_cmd[*]}"
        if [[ "${pkg_mgr}" == "apt-get" ]]; then
            hint="sudo apt-get update && sudo ${install_cmd[*]}"
        fi
        confirm_or_abort "$(msg_ru_en "Установить недостающие системные пакеты через ${pkg_mgr}?" "Install missing system packages using ${pkg_mgr}?")" "${hint}" || exit 1

        if [[ "${pkg_mgr}" == "apt-get" ]]; then
            run_as_root apt-get update
        fi
        run_as_root "${install_cmd[@]}"
    fi

    if [[ "${need_venv}" == true ]]; then
        echo "$(msg_ru_en "Создание виртуального окружения Python (.venv) и установка Pillow>=10.0..." "Setting up Python virtual environment (.venv) and installing Pillow>=10.0...")"
        python3 -m venv "${VENV_DIR}"
        "${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null 2>&1 || true
        "${VENV_DIR}/bin/pip" install "Pillow>=10.0"
    fi

    local missing_opt=()
    for opt in udisksctl gphoto2 ffmpegthumbnailer; do
        if ! command -v "${opt}" >/dev/null 2>&1; then
            missing_opt+=("${opt}")
        fi
    done
    if [[ "${#missing_opt[@]}" -gt 0 ]]; then
        echo "$(msg_ru_en "Необязательные рекомендуемые утилиты не найдены: ${missing_opt[*]} (см. INSTALL.md)" "Optional recommended tools not found: ${missing_opt[*]} (see INSTALL.md)")"
    fi
}

ensure_dependencies_macos() {
    local missing_sys=()
    local need_venv=false

    if ! command -v python3 >/dev/null 2>&1; then
        missing_sys+=("python")
    elif ! python3 -c "import tkinter" >/dev/null 2>&1; then
        local py_ver
        py_ver="$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
        missing_sys+=("python-tk@${py_ver}")
    fi

    if ! command -v exiftool >/dev/null 2>&1; then
        missing_sys+=("exiftool")
    fi

    if [[ "${#missing_sys[@]}" -gt 0 ]]; then
        echo "$(msg_ru_en "Отсутствуют обязательные системные компоненты: ${missing_sys[*]}" "Missing required system component(s): ${missing_sys[*]}")"
        if ! command -v brew >/dev/null 2>&1; then
            echo "$(msg_ru_en "Homebrew не найден. Установите Homebrew с https://brew.sh и выполните:" "Homebrew not found. Install Homebrew from https://brew.sh and run:")" >&2
            echo "  brew install ${missing_sys[*]}" >&2
            exit 1
        fi
        confirm_or_abort "$(msg_ru_en "Установить недостающие пакеты через Homebrew (${missing_sys[*]})?" "Install missing packages using Homebrew (${missing_sys[*]})?")" "brew install ${missing_sys[*]}" || exit 1
        brew install "${missing_sys[@]}"
    fi

    if [[ -x "${VENV_DIR}/bin/python3" ]] && check_pillow "${VENV_DIR}/bin/python3"; then
        need_venv=false
    elif check_pillow "python3"; then
        need_venv=false
    else
        need_venv=true
    fi

    if [[ "${need_venv}" == true ]]; then
        echo "$(msg_ru_en "Создание виртуального окружения Python (.venv) и установка Pillow>=10.0..." "Setting up Python virtual environment (.venv) and installing Pillow>=10.0...")"
        python3 -m venv "${VENV_DIR}"
        "${VENV_DIR}/bin/pip" install --upgrade pip >/dev/null 2>&1 || true
        "${VENV_DIR}/bin/pip" install "Pillow>=10.0"
    fi

    local missing_opt=()
    for opt in gphoto2 ffmpegthumbnailer ffmpeg; do
        if ! command -v "${opt}" >/dev/null 2>&1; then
            missing_opt+=("${opt}")
        fi
    done
    if [[ "${#missing_opt[@]}" -gt 0 ]]; then
        echo "$(msg_ru_en "Необязательные рекомендуемые утилиты не найдены: ${missing_opt[*]} (установите через Homebrew при необходимости)" "Optional recommended tools not found: ${missing_opt[*]} (install via Homebrew if needed)")"
    fi
}

register_linux_desktop() {
    python3 - "${DESKTOP_FILE}" "${RUN_SCRIPT}" "${ICON_FILE}" <<'PY'
import sys
from pathlib import Path

desktop_path = Path(sys.argv[1])
run_script = sys.argv[2]
icon_file = sys.argv[3]

exec_cmd = f'"{run_script}" %f' if any(ch.isspace() for ch in run_script) else f"{run_script} %f"
new_exec = f"Exec={exec_cmd}"
new_icon = f"Icon={icon_file}"

lines = desktop_path.read_text(encoding="utf-8").splitlines()
out_lines: list[str] = []
replaced_exec = False
replaced_icon = False

for line in lines:
    if line.startswith("Exec="):
        if not replaced_exec:
            out_lines.append(new_exec)
            replaced_exec = True
    elif line.startswith("Icon="):
        if not replaced_icon:
            out_lines.append(new_icon)
            replaced_icon = True
    else:
        out_lines.append(line)

if not replaced_exec:
    out_lines.append(new_exec)
if not replaced_icon:
    out_lines.append(new_icon)

desktop_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
PY

    chmod +x "${DESKTOP_FILE}"
    mkdir -p "${APPS_DIR}"
    cp -f "${DESKTOP_FILE}" "${TARGET_DESKTOP}"
    chmod +x "${TARGET_DESKTOP}"

    if command -v update-desktop-database >/dev/null 2>&1; then
        update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
    fi

    echo "$(msg_ru_en "Установлен ярлык приложения: ${TARGET_DESKTOP}" "Installed desktop entry: ${TARGET_DESKTOP}")"
    echo "  Exec=${RUN_SCRIPT} %f"
    echo "  Icon=${ICON_FILE}"
}

register_macos_app() {
    local contents="${MAC_APP_DIR}/Contents"
    local macos_bin="${contents}/MacOS"
    local res_dir="${contents}/Resources"

    rm -rf "${MAC_APP_DIR}"
    mkdir -p "${macos_bin}" "${res_dir}"

    local version="0.13.0"
    if [[ -f "${ROOT_DIR}/src/just_photo_copier/__init__.py" ]]; then
        version="$(python3 - "${ROOT_DIR}/src/just_photo_copier/__init__.py" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding="utf-8")
m = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
print(m.group(1) if m else "0.13.0")
PY
)"
    fi

    local icon_name="camera-photo.png"
    cp -f "${ICON_FILE}" "${res_dir}/camera-photo.png"
    if command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
        local iconset_dir
        iconset_dir="$(mktemp -d)/app.iconset"
        mkdir -p "${iconset_dir}"
        for sz in 16 32 64 128 256 512; do
            sips -z "${sz}" "${sz}" "${ICON_FILE}" --out "${iconset_dir}/icon_${sz}x${sz}.png" >/dev/null 2>&1 || true
        done
        if iconutil -c icns "${iconset_dir}" -o "${res_dir}/app.icns" >/dev/null 2>&1; then
            icon_name="app.icns"
        fi
        rm -rf "$(dirname "${iconset_dir}")"
    fi

    cat > "${macos_bin}/just-photo-copier" <<EOF
#!/usr/bin/env bash
exec "${RUN_SCRIPT}" "\$@"
EOF
    chmod +x "${macos_bin}/just-photo-copier"

    cat > "${contents}/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>just-photo-copier</string>
  <key>CFBundleIconFile</key>
  <string>${icon_name}</string>
  <key>CFBundleIdentifier</key>
  <string>io.github.justphotocopier.App</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Just Photo Copier</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${version}</string>
  <key>LSMinimumSystemVersion</key>
  <string>11.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
EOF

    echo "$(msg_ru_en "Установлено приложение macOS: ${MAC_APP_DIR}" "Installed macOS app bundle: ${MAC_APP_DIR}")"
}

confirm_install_location() {
    local notice_msg prompt_msg move_msg press_msg
    if is_ru_locale; then
        notice_msg="Сейчас будет произведена регистрация Just Photo Copier в системе для запуска из текущего расположения:"
        prompt_msg="Продолжить установку из этого расположения? [Y/n] "
        move_msg="Переместите файлы в желаемое расположение и запустите установку оттуда."
        press_msg="Нажмите любую клавишу для завершения..."
    else
        notice_msg="Just Photo Copier will be registered in the system to run from the current location:"
        prompt_msg="Continue installation from this location? [Y/n] "
        move_msg="Move the files to your desired location and run the installer from there."
        press_msg="Press any key to exit..."
    fi

    if [[ "${SKIP_LOCATION_CONFIRM}" == true ]]; then
        return 0
    fi

    echo "${notice_msg}"
    echo "  ${ROOT_DIR}"
    echo

    if [[ "${AUTO_YES}" == true ]]; then
        return 0
    fi

    local reply=""
    if [[ -t 0 ]]; then
        read -r -p "${prompt_msg}" reply || reply="n"
        if [[ -z "${reply}" || "${reply}" =~ ^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$ ]]; then
            return 0
        fi
    else
        if ! read -r reply; then
            # Non-interactive stdin with immediate EOF (e.g. automated/unattended run)
            return 0
        fi
        if [[ -z "${reply}" || "${reply}" =~ ^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$ ]]; then
            return 0
        fi
    fi

    echo
    echo "${move_msg}"
    if [[ -t 0 ]]; then
        read -r -n 1 -s -p "${press_msg}" _ || true
        echo
    else
        echo "${press_msg}"
        read -r -n 1 _ || true
    fi
    exit 0
}

has_missing_app_files() {
    local required_files=(
        "${ROOT_DIR}/src/just_photo_copier/__init__.py"
        "${RUN_SCRIPT}"
        "${ICON_FILE}"
    )
    case "${OS_NAME}" in
        Linux*)
            required_files+=("${DESKTOP_FILE}")
            ;;
        MINGW*|MSYS*|CYGWIN*)
            required_files+=("${ROOT_DIR}/install.ps1")
            ;;
    esac
    for req_file in "${required_files[@]}"; do
        if [[ ! -f "${req_file}" ]]; then
            return 0
        fi
    done
    return 1
}

relaunch_updated_installer() {
    case "${OS_NAME}" in
        MINGW*|MSYS*|CYGWIN*)
            if command -v powershell.exe >/dev/null 2>&1 && [[ -f "${ROOT_DIR}/install.ps1" ]]; then
                local ps_script="${ROOT_DIR}/install.ps1"
                if command -v cygpath >/dev/null 2>&1; then
                    ps_script="$(cygpath -w "${ps_script}")"
                fi
                local ps_args=(-ExecutionPolicy Bypass -File "${ps_script}" -SkipUpdateCheck -SkipLocationConfirm)
                [[ "${AUTO_YES}" == true ]] && ps_args+=(-Yes)
                [[ "${SKIP_DEPS}" == true ]] && ps_args+=(-SkipDeps)
                exec powershell.exe "${ps_args[@]}"
            fi
            ;;
    esac
    if [[ "${#ORIG_ARGS[@]}" -gt 0 ]]; then
        exec bash "${ROOT_DIR}/install.sh" "${ORIG_ARGS[@]}" --skip-update-check --skip-location-confirm
    else
        exec bash "${ROOT_DIR}/install.sh" --skip-update-check --skip-location-confirm
    fi
}

bootstrap_web_install_shell_fallback() {
    local dl_tool=""
    if command -v curl >/dev/null 2>&1; then
        dl_tool="curl"
    elif command -v wget >/dev/null 2>&1; then
        dl_tool="wget"
    else
        echo "$(msg_ru_en "Ошибка: для веб-установки требуется python3, curl или wget." "Error: python3, curl, or wget is required for web installation.")" >&2
        return 1
    fi
    if ! command -v unzip >/dev/null 2>&1; then
        echo "$(msg_ru_en "Ошибка: для распаковки архива без python3 требуется утилита unzip." "Error: unzip is required to extract the archive when python3 is unavailable.")" >&2
        return 1
    fi

    local work_dir
    work_dir="$(mktemp -d)"
    local zip_path="${work_dir}/release.zip"
    local ext_dir="${work_dir}/extracted"
    mkdir -p "${ext_dir}"

    local repo_slug="KozlovEvgeny/just-photo-copier"
    local tag=""
    local zip_url=""

    if [[ "${dl_tool}" == "curl" ]]; then
        tag="$(curl -fsSL --max-time 10 "https://github.com/${repo_slug}/releases.atom" 2>/dev/null \
            | grep -oE '/releases/tag/[^"<>]+' | head -n 1 | sed 's|.*/releases/tag/||' || true)"
    else
        tag="$(wget -qO- --timeout=10 "https://github.com/${repo_slug}/releases.atom" 2>/dev/null \
            | grep -oE '/releases/tag/[^"<>]+' | head -n 1 | sed 's|.*/releases/tag/||' || true)"
    fi

    if [[ -n "${tag}" ]]; then
        zip_url="https://github.com/${repo_slug}/archive/refs/tags/${tag}.zip"
    else
        tag="main"
        zip_url="https://github.com/${repo_slug}/archive/refs/heads/main.zip"
    fi

    echo "$(msg_ru_en "Скачивание Just Photo Copier (${tag})..." "Downloading Just Photo Copier (${tag})...")"
    if [[ "${dl_tool}" == "curl" ]]; then
        if ! curl -fsSL --max-time 180 -o "${zip_path}" "${zip_url}"; then
            rm -rf "${work_dir}"
            return 1
        fi
    else
        if ! wget -q --timeout=180 -O "${zip_path}" "${zip_url}"; then
            rm -rf "${work_dir}"
            return 1
        fi
    fi

    if ! unzip -q "${zip_path}" -d "${ext_dir}"; then
        rm -rf "${work_dir}"
        return 1
    fi

    local src_root=""
    if [[ -f "${ext_dir}/src/just_photo_copier/__init__.py" ]]; then
        src_root="${ext_dir}"
    else
        local sub
        for sub in "${ext_dir}"/*; do
            if [[ -d "${sub}" && -f "${sub}/src/just_photo_copier/__init__.py" ]]; then
                src_root="${sub}"
                break
            fi
        done
    fi

    if [[ -z "${src_root}" ]]; then
        rm -rf "${work_dir}"
        echo "$(msg_ru_en "Ошибка: в скачанном архиве не найдена папка src/just_photo_copier." "Error: downloaded archive does not contain src/just_photo_copier.")" >&2
        return 1
    fi

    (
        cd "${src_root}"
        for item in ./*; do
            local base
            base="$(basename "${item}")"
            case "${base}" in
                .git|.venv|.pytest_cache|.mypy_cache|.ruff_cache|.idea|.vscode|.DS_Store|__pycache__)
                    continue
                    ;;
            esac
            cp -a "${item}" "${ROOT_DIR}/"
        done
    )
    chmod +x "${ROOT_DIR}/install.sh" "${ROOT_DIR}/run.sh" "${ROOT_DIR}/uninstall.sh" 2>/dev/null || true
    [[ -f "${ROOT_DIR}/just-photo-copier.desktop" ]] && chmod +x "${ROOT_DIR}/just-photo-copier.desktop" 2>/dev/null || true
    rm -rf "${work_dir}"
    echo "$(msg_ru_en "Файлы Just Photo Copier (${tag}) загружены и распакованы. Перезапуск установщика..." "Downloaded and extracted Just Photo Copier (${tag}). Restarting installer...")"
    return 0
}

bootstrap_web_install() {
    if ! has_missing_app_files; then
        return 0
    fi

    echo "$(msg_ru_en "В текущей папке отсутствуют необходимые локальные файлы Just Photo Copier." "Required local Just Photo Copier files were not found in the current directory.")"

    local prompt_msg cancel_msg press_msg
    prompt_msg="$(msg_ru_en "Скачать архив последней версии с GitHub, распаковать в текущую папку и продолжить установку? [Y/n] " "Download the latest release archive from GitHub, extract into the current folder, and continue installation? [Y/n] ")"
    cancel_msg="$(msg_ru_en "Веб-установка отменена." "Web installation cancelled.")"
    press_msg="$(msg_ru_en "Нажмите любую клавишу для завершения..." "Press any key to exit...")"

    local approved=false
    if [[ "${AUTO_YES}" == true ]]; then
        approved=true
    elif [[ -t 0 ]]; then
        local reply=""
        read -r -p "${prompt_msg}" reply || reply="n"
        if [[ -z "${reply}" || "${reply}" =~ ^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$ ]]; then
            approved=true
        fi
    else
        local reply=""
        if read -r reply; then
            if [[ -z "${reply}" || "${reply}" =~ ^([Yy]|[Yy][Ee][Ss]|[Дд]|[Дд][Аа])$ ]]; then
                approved=true
            fi
        fi
    fi

    if [[ "${approved}" != true ]]; then
        echo
        echo "${cancel_msg}"
        if [[ -t 0 ]]; then
            read -r -n 1 -s -p "${press_msg}" _ || true
            echo
        else
            echo "${press_msg}"
            read -r -n 1 _ || true
        fi
        exit 0
    fi

    if command -v python3 >/dev/null 2>&1; then
        python3 - "${ROOT_DIR}" <<'PY'
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

root = Path(sys.argv[1]).resolve()
repo_slug = "KozlovEvgeny/just-photo-copier"
api_override = os.environ.get("JPC_UPDATE_API_URL", "").strip()
is_ru = any(
    os.environ.get(k, "").strip().lower().startswith("ru")
    for k in ("LC_ALL", "LC_MESSAGES", "LANG")
)
msg = lambda ru, en: ru if is_ru else en

preserved_top = {
    ".git",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".idea",
    ".vscode",
    ".DS_Store",
    "__pycache__",
}
exec_names = {"run.sh", "install.sh", "uninstall.sh", "just-photo-copier.desktop"}

def parse_ver(raw: str):
    m = re.match(r"^[vV]?(\d+(?:\.\d+)*)", (raw or "").strip())
    return tuple(int(p) for p in m.group(1).split(".")) if m else None

def pad_ver(v, width):
    return v + (0,) * (width - len(v))

tag = None
zip_urls = []

api_url = api_override or f"https://api.github.com/repos/{repo_slug}/releases?per_page=20"
try:
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "Just-Photo-Copier-Installer/1.0",
        },
    )
    with urllib.request.urlopen(req, timeout=10.0) as resp:
        items = json.loads(resp.read().decode("utf-8", errors="replace"))
    if isinstance(items, dict):
        items = [items]
    cands = []
    if isinstance(items, list):
        for entry in items:
            if not isinstance(entry, dict) or entry.get("draft") or entry.get("prerelease"):
                continue
            t = str(entry.get("tag_name") or "").strip()
            pv = parse_ver(t)
            if pv is None:
                continue
            zb = str(entry.get("zipball_url") or "").strip()
            cands.append((pv, t, zb))
    if cands:
        max_len = max(len(c[0]) for c in cands)
        cands.sort(key=lambda c: pad_ver(c[0], max_len), reverse=True)
        _, tag, zb = cands[0]
        if zb.startswith(("http://127.0.0.1", "http://localhost")):
            zip_urls.append(zb)
        zip_urls.append(f"https://github.com/{repo_slug}/archive/refs/tags/{urllib.parse.quote(tag, safe='')}.zip")
        if zb and zb not in zip_urls:
            zip_urls.append(zb)
except Exception:
    pass

if not zip_urls and not api_override:
    try:
        req = urllib.request.Request(
            f"https://github.com/{repo_slug}/releases.atom",
            headers={"User-Agent": "Just-Photo-Copier-Installer/1.0"},
        )
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            tree = ET.fromstring(resp.read())
        atom_ns = "{http://www.w3.org/2005/Atom}"
        cands = []
        for entry in tree.findall(f"{atom_ns}entry"):
            link_el = entry.find(f"{atom_ns}link")
            href = (link_el.attrib.get("href") or "") if link_el is not None else ""
            m = re.search(r"/releases/tag/([^/?#]+)", href)
            if not m:
                continue
            t = urllib.parse.unquote(m.group(1))
            pv = parse_ver(t)
            if pv is not None:
                cands.append((pv, t))
        if cands:
            max_len = max(len(c[0]) for c in cands)
            cands.sort(key=lambda c: pad_ver(c[0], max_len), reverse=True)
            _, tag = cands[0]
            zip_urls.append(f"https://github.com/{repo_slug}/archive/refs/tags/{urllib.parse.quote(tag, safe='')}.zip")
    except Exception:
        pass

if not zip_urls:
    if api_override:
        print(msg("Ошибка: не удалось получить информацию о релизе с сервера.", "Error: failed to fetch release metadata from server."), file=sys.stderr)
        raise SystemExit(1)
    tag = "main"
    zip_urls.append(f"https://github.com/{repo_slug}/archive/refs/heads/main.zip")

staging = Path(tempfile.mkdtemp(prefix="jpc-webinstall-"))
try:
    zip_path = staging / "release.zip"
    extract_dir = staging / "extracted"
    print(msg(f"Скачивание Just Photo Copier ({tag})...", f"Downloading Just Photo Copier ({tag})..."))
    last_err = None
    for zurl in zip_urls:
        try:
            req = urllib.request.Request(zurl, headers={"User-Agent": "Just-Photo-Copier-Installer/1.0"})
            with urllib.request.urlopen(req, timeout=180.0) as resp, zip_path.open("wb") as out_fh:
                shutil.copyfileobj(resp, out_fh)
            last_err = None
            break
        except Exception as exc:
            last_err = exc
    if last_err is not None:
        raise last_err

    extract_dir.mkdir(parents=True, exist_ok=True)
    extract_resolved = extract_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            raw_name = info.filename.replace("\\", "/")
            if not raw_name or raw_name.startswith("/"):
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
            parts = [p for p in raw_name.split("/") if p]
            if any(p == ".." for p in parts) or (parts and ":" in parts[0]):
                raise ValueError(f"Unsafe archive entry path: {info.filename}")
            target = (extract_resolved / Path(*parts)).resolve() if parts else extract_resolved
            if target != extract_resolved and extract_resolved not in target.parents:
                raise ValueError(f"Archive path escapes staging root: {info.filename}")
        zf.extractall(extract_resolved)

    src_root = None
    if (extract_resolved / "src" / "just_photo_copier" / "__init__.py").is_file():
        src_root = extract_resolved
    else:
        for sub in extract_resolved.iterdir():
            if sub.is_dir() and (sub / "src" / "just_photo_copier" / "__init__.py").is_file():
                src_root = sub
                break
    if src_root is None:
        raise RuntimeError(msg("В скачанном архиве не найдена папка src/just_photo_copier.", "Downloaded archive does not contain src/just_photo_copier."))

    for dirpath, dirnames, filenames in os.walk(src_root):
        cur_dir = Path(dirpath)
        rel_dir = cur_dir.relative_to(src_root)
        dirnames[:] = [d for d in dirnames if d not in preserved_top]
        for fname in filenames:
            if fname in preserved_top:
                continue
            src_file = cur_dir / fname
            dst_file = root / rel_dir / fname
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = dst_file.with_name(f".{dst_file.name}.upd_tmp")
            shutil.copy2(src_file, tmp_file)
            if os.name == "posix" and fname in exec_names:
                tmp_file.chmod(tmp_file.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            os.replace(tmp_file, dst_file)

    print(msg(f"Файлы Just Photo Copier ({tag}) загружены и распакованы. Перезапуск установщика...", f"Downloaded and extracted Just Photo Copier ({tag}). Restarting installer..."))
except Exception as exc:
    print(msg(f"Ошибка веб-установки: {exc}", f"Web installation failed: {exc}"), file=sys.stderr)
    raise SystemExit(1)
finally:
    shutil.rmtree(staging, ignore_errors=True)
PY
    else
        bootstrap_web_install_shell_fallback
    fi

    relaunch_updated_installer
}

check_and_offer_update() {
    if [[ "${SKIP_UPDATE_CHECK}" == true || "${UPDATE_CHECKED}" == true ]]; then
        return 0
    fi
    if [[ ! -f "${ROOT_DIR}/src/just_photo_copier/updates.py" ]]; then
        UPDATE_CHECKED=true
        return 0
    fi
    if ! command -v python3 >/dev/null 2>&1; then
        return 0
    fi

    UPDATE_CHECKED=true
    local py_args=(-m just_photo_copier.updates --installer-check --root "${ROOT_DIR}")
    if [[ "${AUTO_YES}" == true ]]; then
        py_args+=(--yes)
    fi

    local rc=0
    PYTHONPATH="${ROOT_DIR}/src${PYTHONPATH:+:${PYTHONPATH}}" python3 "${py_args[@]}" || rc=$?
    if [[ "${rc}" -eq 10 ]]; then
        relaunch_updated_installer
    fi
    return 0
}

main() {
    confirm_install_location
    bootstrap_web_install
    check_and_offer_update

    if [[ "${SKIP_DEPS}" != true ]]; then
        case "${OS_NAME}" in
            Darwin*)
                ensure_dependencies_macos
                ;;
            *)
                ensure_dependencies_linux
                ;;
        esac
    fi

    # If python3 was installed during ensure_dependencies_*, run update check now.
    check_and_offer_update

    chmod +x "${RUN_SCRIPT}"

    case "${OS_NAME}" in
        Darwin*)
            register_macos_app
            ;;
        *)
            register_linux_desktop
            ;;
    esac
}

main "$@"
