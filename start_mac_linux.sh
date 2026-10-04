#!/usr/bin/env sh
cd "$(dirname "$0")"
(
  sleep 1
  if command -v open >/dev/null 2>&1; then open http://127.0.0.1:8765 >/dev/null 2>&1
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open http://127.0.0.1:8765 >/dev/null 2>&1
  fi
) &
python3 runtime.py