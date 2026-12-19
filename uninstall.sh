#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APPS_DIR="${HOME}/.local/share/applications"
TARGET_DESKTOP="${APPS_DIR}/just-photo-copier.desktop"
MAC_APP_DIR="${HOME}/Applications/Just Photo Copier.app"
OS_NAME="$(uname -s)"

case "${OS_NAME}" in
    MINGW*|MSYS*|CYGWIN*)
        if command -v powershell.exe >/dev/null 2>&1; then
            ps_script="${ROOT_DIR}/uninstall.ps1"
            if command -v cygpath >/dev/null 2>&1; then
                ps_script="$(cygpath -w "${ps_script}")"
            fi
            exec powershell.exe -ExecutionPolicy Bypass -File "${ps_script}"
        fi
        echo "Error: PowerShell is required on Windows. Please run uninstall.bat or uninstall.ps1." >&2
        exit 1
        ;;
    Darwin*)
        if [[ -d "${MAC_APP_DIR}" ]]; then
            rm -rf "${MAC_APP_DIR}"
            echo "Removed macOS app bundle: ${MAC_APP_DIR}"
        else
            echo "macOS app bundle not found (already uninstalled): ${MAC_APP_DIR}"
        fi
        ;;
    *)
        if [[ -e "${TARGET_DESKTOP}" || -L "${TARGET_DESKTOP}" ]]; then
            rm -f "${TARGET_DESKTOP}"
            echo "Removed desktop entry: ${TARGET_DESKTOP}"
        else
            echo "Desktop entry not found (already uninstalled): ${TARGET_DESKTOP}"
        fi

        if [[ -d "${APPS_DIR}" ]] && command -v update-desktop-database >/dev/null 2>&1; then
            update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
        fi
        ;;
esac
