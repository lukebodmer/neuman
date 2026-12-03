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

# The sampler's unit has ConditionPathExists=/dev/nvidia0: an appliance with no
# NVIDIA device is an ordinary appliance, and the service is skipped rather than
# failing. A missing sample on such a host is the design, not a fault; only a
# host with the device is expected to have written one (D30, N79).
if [ -e /dev/nvidia0 ]; then
    if [ -f /run/neuman/gpu/state.json ]; then
        pass "GPU sample present"
    else
        bad "no GPU sample yet (the timer runs 30s after boot, then every 15s)"
    fi
else
    printf 'info no NVIDIA device; the GPU sampler is skipped\n'
fi

# Local models are optional. No llama package is a complete appliance with
# hosted providers only; a llama package installed but not enabled is a setup
# step the operator has not finished, which is what the check should say.
llama_package=$(dpkg-query -W -f='${Package}\n' 'neuman-llama-*' 2>/dev/null | head -1)
if [ -n "$llama_package" ]; then
    variant=${llama_package#neuman-llama-}
    if [ -r "/usr/share/neuman/llama-$variant.json" ]; then
        pass "$llama_package manifest"
    else
        bad "$llama_package installed but /usr/share/neuman/llama-$variant.json is missing"
    fi
    if systemctl is-enabled --quiet neuman-runtime.service 2>/dev/null; then
        pass "neuman-runtime enabled"
    else
        bad "$llama_package installed but neuman-runtime is not enabled (run: sudo neuman-setup --local-models)"
    fi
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
    printf 'info no llama package; hosted providers only\n'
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
