#!/usr/bin/env bash
# Post-install acceptance check for the Ubuntu server package.
#
# Run this on the appliance as an account in the `neuman` group, after the
# install has settled (the GPU timer fires 30s after boot, then every 15s). It
# reads only: no unit is started, no setting is changed. `neuman-admin status`
# is the one command that needs the admin socket and therefore the group.
set -u

fail=0
pass() { printf 'ok   %s\n' "$*"; }
bad() { printf 'FAIL %s\n' "$*"; fail=1; }

version=$(dpkg-query -W -f='${Version}' neuman 2>/dev/null || true)
if [ -n "$version" ]; then
    pass "package neuman $version"
else
    bad "package neuman is not installed"
fi

for unit in neuman-server.service neuman-fetch.service; do
    if systemctl is-enabled --quiet "$unit" 2>/dev/null; then
        pass "$unit enabled"
    else
        bad "$unit is not enabled (will not start at boot)"
    fi
    if systemctl is-active --quiet "$unit" 2>/dev/null; then
        pass "$unit active"
    else
        bad "$unit is not active"
    fi
done

for socket in /run/neuman/admin/admin.sock /run/neuman/fetch/control.sock; do
    if [ -S "$socket" ]; then
        pass "socket $socket"
    else
        bad "socket missing: $socket"
    fi
done

if [ -d /var/lib/neuman/models ]; then
    pass "models directory /var/lib/neuman/models"
else
    bad "models directory missing: /var/lib/neuman/models"
fi

if systemctl is-enabled --quiet neuman-gpu-sample.timer 2>/dev/null; then
    pass "GPU sampler timer enabled"
else
    bad "GPU sampler timer is not enabled"
fi

if [ -f /run/neuman/gpu/state.json ]; then
    pass "GPU sample present"
else
    bad "no GPU sample yet (the timer runs 30s after boot, then every 15s)"
fi

if systemctl is-enabled --quiet neuman-runtime.service 2>/dev/null; then
    if systemctl is-active --quiet neuman-runtime.service 2>/dev/null; then
        pass "neuman-runtime active"
    else
        bad "neuman-runtime is enabled but not active"
    fi
    server=$(sed -n 's/^NEUMAN_LLAMA_SERVER=//p' /etc/neuman/runtime.env 2>/dev/null | tail -1)
    if [ -n "$server" ] && [ -x "$server" ]; then
        pass "llama-server $server"
    else
        bad "NEUMAN_LLAMA_SERVER is unset or not executable in /etc/neuman/runtime.env"
    fi
else
    printf 'info neuman-runtime not enabled; local models are not configured\n'
fi

if command -v neuman-setup >/dev/null 2>&1; then
    pass "neuman-setup present"
else
    bad "neuman-setup is not on PATH"
fi

if command -v neuman-admin >/dev/null 2>&1; then
    if output=$(neuman-admin status 2>&1); then
        pass "neuman-admin status"
        printf '%s\n' "$output" | sed 's/^/     /'
    else
        bad "neuman-admin status failed: $output"
    fi
else
    bad "neuman-admin is not on PATH"
fi

exit "$fail"
