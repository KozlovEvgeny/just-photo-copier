#!/usr/bin/env bash
set -euo pipefail

APPS_DIR="${HOME}/.local/share/applications"
TARGET_DESKTOP="${APPS_DIR}/just-photo-copier.desktop"

if [[ -e "${TARGET_DESKTOP}" || -L "${TARGET_DESKTOP}" ]]; then
    rm -f "${TARGET_DESKTOP}"
    echo "Removed desktop entry: ${TARGET_DESKTOP}"
else
    echo "Desktop entry not found (already uninstalled): ${TARGET_DESKTOP}"
fi

if [[ -d "${APPS_DIR}" ]] && command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database "${APPS_DIR}" >/dev/null 2>&1 || true
fi
