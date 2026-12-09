#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
if [[ -d dist/集成终端控制台 ]]; then
  printf 'Move the old dist/集成终端控制台 directory before building the single file.\n' >&2
  exit 1
fi
"${PYTHON_BIN:-python3}" -m PyInstaller --noconfirm packaging/integrated-term.spec
binary="dist/集成终端控制台"
if [[ -n "${CODESIGN_IDENTITY:-}" ]]; then
  codesign --force --sign "$CODESIGN_IDENTITY" "$binary"
fi
codesign --verify --strict "$binary"
