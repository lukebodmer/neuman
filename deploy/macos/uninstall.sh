#!/bin/sh
# Remove the macOS client. Run with sudo: the app, the agents and the CLI shims
# are system files. State and logs stay unless --purge is named, because a
# reinstall that kept the session is usually what someone wants.
set -eu

[ "$(uname -s)" = "Darwin" ] || { echo "uninstall.sh runs on macOS" >&2; exit 2; }
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 2; }

purge=0
[ "${1:-}" = "--purge" ] && purge=1

uid=$(/usr/bin/stat -f '%u' /dev/console 2>/dev/null || true)
if [ -n "$uid" ] && [ "$uid" != "0" ]; then
    for label in dev.neuman.client dev.neuman.client.browser dev.neuman.client.updater; do
        /bin/launchctl asuser "$uid" /bin/launchctl bootout "gui/$uid/$label" >/dev/null 2>&1 || true
    done
fi

rm -rf /Applications/Neuman.app
rm -f /Library/LaunchAgents/dev.neuman.client.plist
rm -f /Library/LaunchAgents/dev.neuman.client.browser.plist
rm -f /Library/LaunchAgents/dev.neuman.client.updater.plist
rm -f /usr/local/bin/neuman-client /usr/local/bin/neuman-browser
/usr/sbin/pkgutil --forget dev.neuman.client >/dev/null 2>&1 || true

if [ "$purge" -eq 1 ]; then
    console_user=$(/usr/bin/stat -f '%Su' /dev/console 2>/dev/null || true)
    if [ -n "$console_user" ] && [ "$console_user" != "root" ]; then
        home=$(/usr/bin/dscl . -read "/Users/$console_user" NFSHomeDirectory 2>/dev/null | awk '{print $2}')
        if [ -n "$home" ]; then
            rm -rf "$home/Library/Application Support/Neuman"
            rm -rf "$home/Library/Logs/Neuman"
        fi
    fi
fi

echo "Neuman removed. State and logs were kept; rerun with --purge to delete them."
