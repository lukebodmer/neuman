/*
 * The app bundle's Mach-O entry point.
 *
 * A .pkg has to hand Gatekeeper and TCC a code-signed executable with a stable
 * identity. A shell script as CFBundleExecutable is not that, so this tiny
 * launcher resolves its own bundle and execs the Python payload inside it.
 * `NEUMAN_TARGET` is compiled in: `Neuman` runs the client, `neuman-browser`
 * runs the browser host.
 *
 * With no arguments, `Neuman` is what a person double-clicks. That means "show
 * me Neuman": it asks launchd for the two agents, and the browser agent opens
 * the UI in Neuman's own Chrome. It is also how the browser comes back after
 * the person quits Chrome, since the agent exits 0 with it and `KeepAlive`
 * deliberately does not reopen a window somebody closed. If launchd is not
 * there (a development run from a checkout), the app falls back to starting
 * the client itself, or to opening the UI URL it finds.
 */

#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#ifndef NEUMAN_TARGET
#error "compile with -DNEUMAN_TARGET=\"neuman-client\" or \"neuman-browser\""
#endif

#define PATH_MAX_SAFE 4096

static void adopt_ca_bundle(void) {
    /* The bundled Python uses OpenSSL's trust store, not the macOS Keychain;
       `security add-trusted-cert` therefore does not reach it. A deployment
       with a self-signed appliance puts the appliance certificate in a PEM
       bundle beside the client's state, and this makes every Python process
       the bundle starts — the daemon, doctor, tools, web_fetch — read it.

       `SSL_CERT_FILE` replaces the default store, so the file must contain the
       public roots as well as the deployment's certificate. An explicit
       SSL_CERT_FILE in the environment wins. */
    const char *home = getenv("HOME");
    if (home == NULL || getenv("SSL_CERT_FILE") != NULL) {
        return;
    }

    char path[PATH_MAX_SAFE];
    int written = snprintf(
        path, sizeof(path), "%s/Library/Application Support/Neuman/client/ca.pem", home
    );
    if (written < 0 || (size_t)written >= sizeof(path)) {
        return;
    }
    if (access(path, R_OK) == 0) {
        setenv("SSL_CERT_FILE", path, 1);
    }
}


static int kickstart(const char *label) {
    char target[256];
    int written = snprintf(target, sizeof(target), "gui/%d/%s", getuid(), label);
    if (written < 0 || (size_t)written >= sizeof(target)) {
        return 0;
    }

    pid_t pid = fork();
    if (pid == 0) {
        execl("/bin/launchctl", "launchctl", "kickstart", target, (char *)NULL);
        _exit(127);
    }
    if (pid < 0) {
        return 0;
    }
    int status = 0;
    if (waitpid(pid, &status, 0) < 0) {
        return 0;
    }
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
}


static int open_existing_ui(void) {
    const char *home = getenv("HOME");
    if (home == NULL) {
        return 0;
    }

    char path[PATH_MAX_SAFE];
    int written = snprintf(
        path, sizeof(path), "%s/Library/Application Support/Neuman/client/ui-url", home
    );
    if (written < 0 || (size_t)written >= sizeof(path)) {
        return 0;
    }

    FILE *file = fopen(path, "r");
    if (file == NULL) {
        return 0;
    }
    char url[PATH_MAX_SAFE];
    char *line = fgets(url, sizeof(url), file);
    fclose(file);
    if (line == NULL) {
        return 0;
    }
    url[strcspn(url, "\r\n")] = '\0';
    if (url[0] == '\0') {
        return 0;
    }

    execl("/usr/bin/open", "open", url, (char *)NULL);
    return 0;
}

int main(int argc, char **argv) {
    char executable[PATH_MAX_SAFE];
    uint32_t size = sizeof(executable);
    if (_NSGetExecutablePath(executable, &size) != 0) {
        fprintf(stderr, "Neuman: cannot resolve its own bundle path\n");
        return 127;
    }

    char *macos = dirname(executable);
    char target[PATH_MAX_SAFE];
    int written = snprintf(
        target, sizeof(target), "%s/../Resources/bin/%s", macos, NEUMAN_TARGET
    );
    if (written < 0 || (size_t)written >= sizeof(target)) {
        fprintf(stderr, "Neuman: bundle path is too long\n");
        return 127;
    }

    if (argc == 1 && strcmp(NEUMAN_TARGET, "neuman-client") == 0) {
        /* The executor first: the browser agent waits for its UI. A kickstart
           of an already-running job reports failure, which is the signal to
           fall back to an existing window rather than to start a second one. */
        kickstart("dev.neuman.client");
        if (kickstart("dev.neuman.client.browser")) {
            return 0;
        }
        open_existing_ui();
    }

    adopt_ca_bundle();
    argv[0] = target;
    execv(target, argv);
    perror("Neuman");
    return 127;
}
