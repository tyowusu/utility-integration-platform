#!/usr/bin/env bash
# Run `fos daily` (fetch leads + write the brief) automatically every morning.
#
#   ./scripts/install-schedule.sh 08:30              every day at 08:30
#   ./scripts/install-schedule.sh 08:30 --weekdays   Monday to Friday only
#   ./scripts/install-schedule.sh --remove           stop it
#
# macOS: installs a launchd agent. If the Mac is asleep at that time, the job runs as
#        soon as it wakes, and a notification says the brief is ready.
# Linux: adds a crontab line.  Windows: prints the Task Scheduler command.
# FOS_DRY_RUN=1 prints what would be installed without changing anything.
set -euo pipefail

TIME="07:45"; WEEKDAYS=0; REMOVE=0
for arg in "$@"; do
  case "$arg" in
    --weekdays) WEEKDAYS=1 ;;
    --remove) REMOVE=1 ;;
    [0-9]*:[0-9]*) TIME="$arg" ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done
HOUR=$((10#${TIME%%:*})); MIN=$((10#${TIME##*:}))
if (( HOUR > 23 || MIN > 59 )); then echo "Invalid time: $TIME" >&2; exit 2; fi

LABEL="com.freelanceos.daily"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
OS="${FOS_OS:-$(uname -s)}"
DRY="${FOS_DRY_RUN:-0}"

if [[ "$REMOVE" == 1 ]]; then
  if [[ "$OS" == Darwin ]]; then
    launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
  else
    crontab -l 2>/dev/null | grep -v '# freelance-os' | crontab - || true
  fi
  echo "FreelanceOS schedule removed."
  exit 0
fi

FOS_BIN="$(command -v fos || true)"
if [[ -z "$FOS_BIN" ]]; then
  echo "fos is not on PATH. Activate its virtual environment first, e.g.:" >&2
  echo "  source ~/utility-integration-platform/freelance-os/.venv/bin/activate" >&2
  exit 1
fi
HOME_DIR="${FOS_HOME:-$HOME/FreelanceOS}"
LOG="$HOME_DIR/briefs/schedule.log"
WHEN=$([[ "$WEEKDAYS" == 1 ]] && echo "weekdays" || echo "every day")

if [[ "$OS" == Darwin ]]; then
  # launchd starts jobs with a bare environment: pass the absolute fos path and FOS_HOME.
  if [[ "$WEEKDAYS" == 1 ]]; then
    INTERVALS=""
    for d in 1 2 3 4 5; do
      INTERVALS+="    <dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MIN</integer></dict>"$'\n'
    done
    CAL="  <key>StartCalendarInterval</key>
  <array>
$INTERVALS  </array>"
  else
    CAL="  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$HOUR</integer><key>Minute</key><integer>$MIN</integer></dict>"
  fi
  # Absolute paths are written inside single quotes for sh; escape any for XML.
  xml() { local s="$1"; s="${s//&/&amp;}"; s="${s//</&lt;}"; echo "${s//>/&gt;}"; }
  CMD="'$FOS_BIN' daily && /usr/bin/osascript -e 'display notification \"Leads, follow-ups, projects and money are in today’s brief.\" with title \"FreelanceOS\" subtitle \"Your daily brief is ready\"'"
  CONTENT="<?xml version=\"1.0\" encoding=\"UTF-8\"?>
<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">
<plist version=\"1.0\">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string><string>-c</string>
    <string>$(xml "$CMD")</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict><key>FOS_HOME</key><string>$(xml "$HOME_DIR")</string></dict>
$CAL
  <key>StandardOutPath</key><string>$(xml "$LOG")</string>
  <key>StandardErrorPath</key><string>$(xml "$LOG")</string>
</dict>
</plist>"
  if [[ "$DRY" == 1 ]]; then echo "$CONTENT"; exit 0; fi
  mkdir -p "$HOME/Library/LaunchAgents" "$HOME_DIR/briefs"
  launchctl bootout "gui/$(id -u)" "$PLIST" 2>/dev/null || true
  printf '%s\n' "$CONTENT" > "$PLIST"
  plutil -lint "$PLIST" >/dev/null
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  printf 'Scheduled: fos daily %s at %02d:%02d (runs on wake if the Mac was asleep).\n' "$WHEN" "$HOUR" "$MIN"
  echo "Briefs: $HOME_DIR/briefs/   Log: $LOG"
  echo "Run it now to test:  launchctl kickstart gui/$(id -u)/$LABEL"
  echo "Stop it:             $0 --remove"
  exit 0
fi

DOW=$([[ "$WEEKDAYS" == 1 ]] && echo "1-5" || echo "*")
LINE="$MIN $HOUR * * $DOW FOS_HOME=\"$HOME_DIR\" \"$FOS_BIN\" daily >> \"$LOG\" 2>&1 # freelance-os"
if [[ "$DRY" == 1 ]]; then echo "$LINE"; exit 0; fi
mkdir -p "$HOME_DIR/briefs"
( crontab -l 2>/dev/null | grep -v '# freelance-os' || true ; echo "$LINE" ) | crontab -
echo "Scheduled ($WHEN): $LINE"
echo "Stop it: $0 --remove"
echo
DAYS=$([[ "$WEEKDAYS" == 1 ]] && echo "/SC WEEKLY /D MON,TUE,WED,THU,FRI" || echo "/SC DAILY")
printf 'Windows equivalent (PowerShell):\n  schtasks /Create %s /ST %02d:%02d /TN FreelanceOS /TR "fos daily"\n' "$DAYS" "$HOUR" "$MIN"
