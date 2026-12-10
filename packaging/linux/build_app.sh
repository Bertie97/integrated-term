#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/../.."
if [[ -d dist/集成终端控制台 ]]; then
  printf 'Move the old dist/集成终端控制台 directory before building the single file.\n' >&2
  exit 1
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"
PYTHON_LIB_DIR="$("$PYTHON_BIN" -c 'import os, sys; p = os.path.join(sys.base_prefix, "lib"); print(p if os.path.isdir(p) else "")')"
if [[ -n "$PYTHON_LIB_DIR" ]]; then
  export LD_LIBRARY_PATH="${PYTHON_LIB_DIR}${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

has_xcb_cursor=0
if command -v ldconfig >/dev/null 2>&1 && ldconfig -p 2>/dev/null | grep -q 'libxcb-cursor\.so\.0'; then
  has_xcb_cursor=1
elif [[ -n "${LD_LIBRARY_PATH:-}" ]]; then
  IFS=':' read -r -a _lib_dirs <<< "$LD_LIBRARY_PATH"
  for _dir in "${_lib_dirs[@]}"; do
    if [[ -e "$_dir/libxcb-cursor.so.0" ]]; then
      has_xcb_cursor=1
      break
    fi
  done
fi
if [[ "$has_xcb_cursor" -ne 1 ]]; then
  printf 'Missing libxcb-cursor.so.0 (required by Qt xcb plugin). Install libxcb-cursor0 (e.g. sudo apt-get install libxcb-cursor0) or add its directory to LD_LIBRARY_PATH.\n' >&2
  exit 1
fi

"$PYTHON_BIN" -m PyInstaller --noconfirm packaging/integrated-term.spec
