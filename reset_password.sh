#!/bin/bash
# Re-run under bash if started with sh/dash (e.g. `sh reset_password.sh`).
[ -z "$BASH_VERSION" ] && exec bash "$0" "$@"
# Password recovery for AthenaCognis (Linux & macOS).
# Replaces the app password with a random one and prints it. The app must be running.

BACKEND_CONTAINER="back"

pause_exit() {
  read -rp "Press Enter to close..." _
  exit "$1"
}

echo "=== AthenaCognis password recovery ==="
echo

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "Docker is not installed or not running. Start AthenaCognis first."
  pause_exit 1
fi

if ! docker exec -it "$BACKEND_CONTAINER" python /app/reset_password.py; then
  echo
  echo "Password not reset. Is AthenaCognis running (start.sh)?"
  pause_exit 1
fi
echo
pause_exit 0
