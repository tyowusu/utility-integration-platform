#!/usr/bin/env bash
# Schedule `fos daily` (fetch leads + write the brief) every weekday morning.
# Linux/macOS: adds a crontab line. Windows: use the Task Scheduler line printed below.
set -euo pipefail

TIME="${1:-07:45}"            # HH:MM, local time
HOUR="${TIME%%:*}"; MIN="${TIME##*:}"
FOS_BIN="$(command -v fos || true)"
if [[ -z "$FOS_BIN" ]]; then
  echo "fos is not on PATH. Install first: pip install -e '.[ai]'" >&2
  exit 1
fi
HOME_DIR="${FOS_HOME:-$HOME/FreelanceOS}"
LINE="$MIN $HOUR * * 1-5 FOS_HOME=\"$HOME_DIR\" \"$FOS_BIN\" daily >> \"$HOME_DIR/briefs/cron.log\" 2>&1 # freelance-os"

( crontab -l 2>/dev/null | grep -v '# freelance-os' ; echo "$LINE" ) | crontab -
echo "Scheduled: $LINE"
echo "Remove with: crontab -l | grep -v '# freelance-os' | crontab -"
echo
echo "Windows equivalent (PowerShell):"
echo "  schtasks /Create /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST $TIME /TN FreelanceOS /TR \"fos daily\""
