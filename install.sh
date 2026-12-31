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
        echo "$(msg_ru_en "Ошибка: для Windows требуется PowerShell. Запустите install.bat или install.ps1." "Error: PowerShell is required on Windows. Please run install.bat or install.ps1.")" >&2
        exit 1
        ;;
esac

for required in "${RUN_SCRIPT}" "${ICON_FILE}"; do
    if [[ ! -f "${required}" ]]; then
        echo "$(msg_ru_en "Ошибка: не найден обязательный файл: ${required}" "Error: required file not found: ${required}")" >&2
        exit 1
    fi
done

if [[ "${OS_NAME}" == Linux* && ! -f "${DESKTOP_FILE}" ]]; then
    echo "$(msg_ru_en "Ошибка: не найден обязательный файл: ${DESKTOP_FILE}" "Error: required file not found: ${DESKTOP_FILE}")" >&2
    exit 1
fi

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
        if [[ "${#ORIG_ARGS[@]}" -gt 0 ]]; then
            exec bash "${ROOT_DIR}/install.sh" "${ORIG_ARGS[@]}" --skip-update-check --skip-location-confirm
        else
            exec bash "${ROOT_DIR}/install.sh" --skip-update-check --skip-location-confirm
        fi
    fi
    return 0
}

main() {
    confirm_install_location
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
