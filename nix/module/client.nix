# The user-side half of a Neuman appliance: the client.
#
# Importing this in a home-manager configuration installs the client — the
# executor, which serves the UI and runs the tools, and the browser host that
# backs `browse` — and runs both as user services. It complements
# `services.neuman` on the server: that half decides, this half executes and
# browses.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.programs.neuman-client;

  # What the tools dial for `browse`, and where this file's browser bridge
  # listens. One value, passed to both services, so they cannot drift.
  socket = "%t/neuman-browse.sock";

  browserArguments = [
    "--port"
    (toString cfg.browserPort)
    "--socket"
    cfg.socket
    "--profile"
    cfg.profile
    "--user-data-dir"
    cfg.userDataDir
  ];

  clientExec = "${cfg.package}/bin/neuman-client run --server ${cfg.server} --ui-port ${toString cfg.uiPort} --browse-socket ${cfg.socket}${lib.optionalString cfg.headless " --no-ui"}";
  browserExec = "${cfg.package}/bin/neuman-browser ${lib.escapeShellArgs browserArguments}";

  # A file's presence is not a server's readiness: a leftover `ui-url` from a
  # previous run names a URL nothing is listening on, and opening it never
  # completes the token bootstrap (N183). The check lives in the client rather
  # than in a script here, so the NixOS module and the .deb run one
  # implementation of it (D108).
in
{
  options.programs.neuman-client = {
    enable = lib.mkEnableOption "the Neuman client: the executor, the UI and the browser";

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.callPackage ../../neuman-client {
        neuman-registry = pkgs.runCommand "neuman-registry" { } ''
          mkdir -p $out
          cp -r ${../../tools}/. $out/
        '';
        neuman-tools = pkgs.callPackage ../../tools { inherit (pkgs) git; };
      };
      defaultText = lib.literalExpression "pkgs.neuman-client";
      description = "The client package to install.";
    };

    server = lib.mkOption {
      type = lib.types.str;
      example = "https://appliance.example:8443";
      description = ''
        The core to connect to. The client logs in there once and holds the
        session; the browser only ever sees the client.
      '';
    };

    caCertificate = lib.mkOption {
      type = lib.types.nullOr lib.types.path;
      default = null;
      example = "/etc/neuman/ca.pem";
      description = ''
        A CA certificate — or a self-signed appliance certificate — to trust
        before the first login.

        The login card can add the appliance's certificate itself, by showing
        its fingerprint for a person to compare (D115). This option is for the
        deployment that would rather the trust exist first: a private CA, or an
        MDM-style install where nobody is at the machine to press **Trust**.

        The bundle is the public roots plus this certificate, because
        `SSL_CERT_FILE` replaces them rather than adding to them: a bundle with
        only the appliance in it would break every tool process that inherited
        it. The cost of pre-seeding is that trust no longer involves a person
        checking a fingerprint; the deployment's author is asserting it.
      '';
    };

    uiPort = lib.mkOption {
      type = lib.types.port;
      default = 8642;
      description = "The loopback port the client serves the chat UI on.";
    };

    browserPort = lib.mkOption {
      type = lib.types.port;
      default = 9222;
      description = "The loopback port Chromium's DevTools endpoint listens on.";
    };

    socket = lib.mkOption {
      type = lib.types.str;
      default = socket;
      description = ''
        Where the browser bridge listens, and what the `browse` tool dials.
        Both services are handed this one value, so it only needs changing if a
        deployment moves the bridge somewhere else.

        `%t` is the session's runtime directory — `0700`, cleared at logout —
        because the socket's own mode is the access control.
      '';
    };

    profile = lib.mkOption {
      type = lib.types.enum [
        "own"
        "copy"
      ];
      default = "own";
      description = ''
        Which cookies the browser holds.

        `own` (the default) is a profile belonging to Neuman: a page that
        injects the model acts with none of the user's logins. `copy` rsyncs
        their real profile in at startup, so Neuman can reach pages they are
        signed into — and a page that injects the model then acts with their
        identity. The dangerous one is opt-in for that reason.
      '';
    };

    userDataDir = lib.mkOption {
      type = lib.types.str;
      default = "~/.local/share/neuman/browser";
      description = "The Chromium profile directory, with `~` expanded by the client.";
    };

    autostart = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Start the browser at login rather than waiting for the launcher. An
        appliance that is always browsed is easier to use when its browser is
        already up.
      '';
    };

    headless = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Run the executor without the window.

        For a machine that is a *place work happens* rather than somewhere a
        person sits: a lab server, a GPU box, a build host. It connects and
        executes exactly as any client does — a machine is a named place
        dispatches run (D112) — and serves no UI, so a session on it is watched
        from the computer its owner is sitting at.

        The unit is not tied to a graphical session in this mode, which is what
        lets it keep running with nobody logged in at a screen; a machine that
        went offline at logout would be an always-on computer that is only
        sometimes on. It still needs `loginctl enable-linger <user>`, which this
        module cannot set for you — it is a property of the account, not of the
        client.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    home.packages = [ cfg.package ];

    xdg.desktopEntries.neuman = lib.mkIf (!cfg.headless) {
      name = "Neuman";
      comment = "Neuman appliance";
      exec = "${pkgs.systemd}/bin/systemctl --user start neuman-browser.service";
      icon = "web-browser";
      terminal = false;
      categories = [
        "Network"
        "WebBrowser"
      ];
    };

    systemd.user.services.neuman-client = {
      Unit = {
        Description = "Neuman client";
      }
      // lib.optionalAttrs (!cfg.headless) {
        # A window-driven client belongs to the graphical session: it starts
        # with it and stops with it. A headless executor must not, or the
        # machine that is supposed to be always on goes offline when nobody is
        # logged in at a screen — and on a DGX there is no screen at all (D112).
        After = [ "graphical-session.target" ];
        PartOf = [ "graphical-session.target" ];
      };
      Service = {
        ExecStart = clientExec;
        Restart = "on-failure";
        RestartSec = 2;
        # Exit 2 is `login` not having run yet, which retrying cannot fix; the
        # package's unit says the same thing at greater length (N184).
        RestartPreventExitStatus = 2;
      }
      // lib.optionalAttrs (cfg.caCertificate != null) {
        # One bundle, built once, for the client and every tool it spawns: the
        # tools inherit the environment, and a tool that fetched a URL would
        # otherwise fail verification against a file that replaced the roots
        # instead of extending them.
        Environment = [
          "SSL_CERT_FILE=${
            pkgs.runCommand "neuman-ca-bundle.pem" { } ''
              cat ${pkgs.cacert}/etc/ssl/certs/ca-bundle.crt ${cfg.caCertificate} > $out
            ''
          }"
        ];
      };
      Install.WantedBy = [ "default.target" ];
    };

    systemd.user.services.neuman-browser = lib.mkIf (!cfg.headless) {
      Unit = {
        Description = "Neuman browser";
        After = [
          "graphical-session.target"
          "neuman-client.service"
        ];
        PartOf = [ "graphical-session.target" ];
        # A browser that cannot start will not start on the fifth attempt
        # either; the package's unit says the same thing at greater length
        # (N184).
        StartLimitIntervalSec = 30;
        StartLimitBurst = 5;
      };
      Service = {
        # The daemon writes the UI's URL — token included — once its port is
        # bound, and the browser reads it. Waiting for the file to exist is not
        # enough: a leftover from the last run sends the browser to a dead URL
        # and its token bootstrap never runs (N183). Wait for the URL to answer
        # with the 303 that only the live token bootstrap returns, so a present
        # file and a listening server mean the same thing.
        ExecStartPre = "${cfg.package}/bin/neuman-client wait-for-ui";
        ExecStart = browserExec;
        Restart = "on-failure";
        RestartSec = 2;
      };
      Install.WantedBy = lib.optional cfg.autostart "graphical-session.target";
    };
  };
}
