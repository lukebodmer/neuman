# `services.neuman.*` — the appliance.
#
# One machine: Postgres and the decision core. The
# client — the executor, the browser and the UI — runs on the machine of the
# human it acts for, configured by `nix/module/client.nix`. This is the first
# place the server's parts are composed rather than tested in isolation, and
# the composition is most of what the appliance *is*: the units below encode
# the trust tiers `docs/security-model.md` describes, and getting one of them
# wrong is how a boundary quietly stops existing.
#
# What this module deliberately does **not** do: configure Neuman. Accounts,
# roles, providers, models, the prompt and the folders a `$HOME` grant expands
# to live in Postgres and are made in the administration page or with
# `neuman-admin` (D16, D68, D104); a fresh appliance starts empty. The module
# owns what a restart changes — packages, paths, ports, TLS, the units and
# their sandboxes — and one host job: the OS `neuman` group, which decides who
# may open the admin socket and therefore who can create the first
# administrator.
{
  config,
  lib,
  pkgs,
  ...
}:

let
  cfg = config.services.neuman;

  # The generated certificate lives in the server's state directory, not the
  # Nix store: a private key in the store is world-readable by construction, and
  # a path in the store cannot be regenerated when a name changes. The unit's
  # `StateDirectory` already owns the parent, so the generator writes as
  # `neuman` and the key never leaves 0600 (D131).
  tlsDir = "/var/lib/neuman/tls";
  tlsCertPath = "${tlsDir}/cert.pem";
  tlsKeyPath = "${tlsDir}/key.pem";

  # `openssl` refuses `DNS:192.168.1.244` for a client that dials the address,
  # and the certificate is checked against the name the client used. A SAN has
  # to say which kind it is, and this is the only place that knows.
  sanKind =
    name:
    if builtins.match "[0-9]+(\\.[0-9]+){3}" name != null then
      "IP"
    else if lib.hasInfix ":" name then
      "IP"
    else
      "DNS";
  sanEntries = map (name: "${sanKind name}:${name}") (cfg.tls.selfSigned.names or [ ]);

  # Regenerate when the declared names differ, not only when the files are
  # missing: a host renamed from `nemo` to `nemo.lan` that kept its old SANs
  # would fail verification at every client that dials the new name, and the
  # failure would look like a TLS bug rather than a stale certificate.
  selfSignedScript = pkgs.writeShellApplication {
    name = "neuman-self-signed";
    runtimeInputs = [
      pkgs.coreutils
      pkgs.openssl
    ];
    text = ''
      set -eu
      cert=${lib.escapeShellArg tlsCertPath}
      key=${lib.escapeShellArg tlsKeyPath}
      names=${lib.escapeShellArg (lib.concatStringsSep "," sanEntries)}
      stamp="$(dirname "$cert")/names"

      if [ -s "$cert" ] && [ -s "$key" ] && [ -f "$stamp" ] \
          && [ "$(cat "$stamp")" = "$names" ]; then
        exit 0
      fi

      install -d -m 0750 "$(dirname "$cert")"
      umask 077
      new_key="$key.new"
      new_cert="$cert.new"
      trap 'rm -f "$new_key" "$new_cert"' EXIT
      openssl req -x509 -newkey rsa:3072 -nodes -days 825 \
        -keyout "$new_key" -out "$new_cert" \
        -subj ${lib.escapeShellArg "/CN=${builtins.head cfg.tls.selfSigned.names}"} \
        -addext "subjectAltName=$names"
      chmod 0600 "$new_key"
      chmod 0644 "$new_cert"
      mv "$new_key" "$key"
      mv "$new_cert" "$cert"
      trap - EXIT
      printf '%s' "$names" > "$stamp"
      chmod 0644 "$stamp"
    '';
  };
in
{
  # The model runtimes and the weights fetcher, kept in their own file: they
  # are separate units with their own sandboxes (D78, D79).
  imports = [
    ./runtime.nix
  ];

  options.services.neuman = {
    enable = lib.mkEnableOption "the Neuman appliance";

    # No defaults here: this file does not know which flake it came from. The
    # flake's `nixosModules.neuman` sets all three to its own packages, so a
    # deployment importing it names none of them.
    package = lib.mkOption {
      type = lib.types.package;
      description = "The decision core.";
    };

    adminPackage = lib.mkOption {
      type = lib.types.package;
      description = "The operator CLI (`neuman-admin`).";
    };

    maxTokens = lib.mkOption {
      type = lib.types.ints.positive;
      default = 4096;
      example = 8192;
      description = ''
        The fallback for how much a model may generate in one step of a turn,
        used only by a model that declares no `maxTokens` of its own.

        **Prefer the per-model value.** How long a reply may run is a property
        of the model and its hardware, not of the appliance: a 65k local model
        and a 1M hosted one differ by a factor of sixteen in the window a reply
        is carved out of, so one number cannot be right for both. Every model in
        Neuman's catalog states its own, and this is what an unlisted one gets.
        It is a *fallback*, not a cap — a model stating 131072 gets 131072
        whatever this says.

        Not a budget either: spending is bounded by `policy.tokens_daily` and
        the window by the model's own `contextTokens`. This is the room one
        reply gets, and too little is how a model ends up cut off mid-thought —
        a reasoning model routinely spends thousands of tokens before its first
        visible word, and at the 4096 default that was five truncations in six
        hours on a local 27B (gotchas N90). A truncated reply is recovered from
        rather than fatal, so this decides how often that recovery is needed,
        not whether work is lost.

        Whichever value applies shares the context window with the prompt: the
        server reserves the reply's ceiling plus a margin and trims history
        against the remainder, so a larger reply means less conversation. On a
        32k window, 8192 leaves roughly 21k for history.

        Read by the server as `NEUMAN_MAX_TOKENS`.
      '';
    };

    adminSocketAccess = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      example = [ "you" ];
      description = ''
        OS accounts that may *reach* the admin socket, added to the `neuman`
        group. Usually just the person who installs the appliance.

        This is reachability only. **Authority is membership in `neuman-admin`
        in Neuman's own account store**, which `neuman-admin bootstrap` creates
        over this socket. An account listed here without that row can open the
        socket and is refused by `require_admin` on every request.

        Note that group membership is fixed at login, so a rebuild that grants
        this needs a fresh session before `neuman-admin` can connect (N41).
      '';
    };

    registry = lib.mkOption {
      type = lib.types.package;
      description = ''
        The tool manifests. The server and every client read the *same* store
        path, which is what makes D3's two installations two readings of one
        contract rather than two contracts.
      '';
    };

    extensionCatalog = lib.mkOption {
      type = lib.types.package;
      description = ''
        The signed extension bundles the release offers on the administration
        page's Extensions tab (D153). Read-only release content; an installed
        copy lives under the server's state directory.
      '';
    };

    port = lib.mkOption {
      type = lib.types.port;
      default = 8443;
      description = "Where the session surface listens.";
    };

    bind = lib.mkOption {
      type = lib.types.str;
      default = "127.0.0.1";
      description = ''
        The listen address. Defaults to loopback: the session surface is the
        untrusted network surface (D1), and exposing it should be a decision
        an operator makes rather than a default they inherit.

        `0.0.0.0` serves every IPv4 address and `::` every IPv6 one; on a host
        with a dual-stack kernel `::` also answers IPv4. A name with both A and
        AAAA records needs the family the client will try, which is why `::` is
        the honest default for a LAN appliance whose name has AAAA.
      '';
    };

    publicName = lib.mkOption {
      type = lib.types.str;
      default = "";
      example = "nemo.lan";
      description = ''
        The host name clients dial, or empty when the deployment has not
        decided. It is a host name, not a URL: the scheme comes from TLS and
        the port is `services.neuman.port`.

        The administration page recommends this URL above the addresses it
        finds, and reports an error when the certificate does not carry it —
        the one reachability fact the page can prove (D130). Setting it does
        not change the listener: the name has to resolve to one of this
        machine's addresses and the firewall has to pass the port.
      '';
    };

    tls = {
      certificate = lib.mkOption {
        type = lib.types.nullOr lib.types.path;
        default = null;
        description = ''
          TLS certificate. Without it the server still starts — a reverse
          proxy may terminate TLS — but it warns, because session cookies are
          `Secure`, so a client on another machine will not present one over
          plain HTTP.
        '';
      };
      key = lib.mkOption {
        type = lib.types.nullOr lib.types.path;
        default = null;
        description = "TLS private key. Must be set with the certificate.";
      };
      selfSigned = lib.mkOption {
        type = lib.types.nullOr (
          lib.types.submodule {
            options.names = lib.mkOption {
              type = lib.types.listOf lib.types.str;
              example = [
                "nemo.lan"
                "nemo"
                "127.0.0.1"
                "192.168.1.244"
              ];
              description = ''
                Every name and address a client may dial, as certificate
                subject alternative names. The generator decides `DNS:` or
                `IP:` from the shape, so an address is not sent as a name.

                Include `127.0.0.1` when a client runs on this same host; a
                certificate that omits it fails verification for a login that
                never leaves the machine.
              '';
            };
          }
        );
        default = null;
        description = ''
          Generate a self-signed certificate on the appliance, in
          `/var/lib/neuman/tls`, and regenerate it when this list changes.

          This is for an appliance with no public DNS name and no private CA —
          the common LAN deployment. Clients trust it from the login card, by
          comparing the fingerprint the administrator publishes (D115), or an
          administrator pre-seeds the client's bundle. It is not a substitute
          for a real certificate on a host reachable from the internet: it
          authenticates nothing to anyone who has not been told the
          fingerprint.

          Excludes `certificate` and `key`: set those instead when a CA or
          `security.acme` already issues one. The key is generated on the
          machine and never enters the Nix store (D131).
        '';
      };
    };

    firewall = {
      enable = lib.mkEnableOption "opening the session surface in this host's firewall";
      allowedSources = lib.mkOption {
        type = lib.types.listOf lib.types.str;
        default = [ ];
        example = [
          "192.168.1.0/24"
          "fd00::/8"
        ];
        description = ''
          Source addresses or networks allowed to reach the session port. Empty
          means every source (`allowedTCPPorts`), which is the right answer only
          for an appliance that is meant to be reachable from anywhere.

          IPv4 and IPv6 sources are classified by shape, so one list covers
          both. This module emits the backend the host runs — `extraInputRules`
          for nftables, `extraCommands` for iptables — because an
          `extraInputRules` on an iptables host is silently ignored and closes
          the port (N203's neighbour). The cost: the module now has an opinion
          about the host's firewall, which is why it is opt-in and source-first.
        '';
      };
    };

    retention = {
      sessionDays = lib.mkOption {
        type = lib.types.int;
        default = 0;
        description = "0 keeps sessions forever, which is the default.";
      };
      auditDays = lib.mkOption {
        type = lib.types.int;
        default = 0;
        description = ''
          0 keeps the audit chain forever. Purging is from the front only, and
          the JSONL mirror keeps the full history regardless — the purge bounds
          the database, not the record.
        '';
      };
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = (cfg.tls.certificate == null) == (cfg.tls.key == null);
        message = "services.neuman.tls: set certificate and key together, or neither.";
      }
      {
        assertion = cfg.tls.selfSigned == null || (cfg.tls.certificate == null && cfg.tls.key == null);
        message =
          "services.neuman.tls: selfSigned generates the certificate, so it cannot be "
          + "combined with certificate/key. Set one or the other.";
      }
      {
        assertion = cfg.tls.selfSigned == null || (cfg.tls.selfSigned.names or [ ]) != [ ];
        message = "services.neuman.tls.selfSigned.names: name at least one host or address.";
      }
      {
        # The list reaches an openssl `-addext` and a `-subj`; a comma, a slash
        # or a space there is a second SAN or a broken subject, not a name.
        assertion =
          cfg.tls.selfSigned == null
          || lib.all (name: builtins.match "[A-Za-z0-9._:-]+" name != null) (cfg.tls.selfSigned.names or [ ]);
        message =
          "services.neuman.tls.selfSigned.names: each entry is a host name or an IP "
          + "address (letters, digits, '.', '_', '-' and ':' only).";
      }
      {
        assertion =
          !(lib.hasInfix "://" cfg.publicName)
          && !(lib.hasInfix "/" cfg.publicName)
          && !(lib.hasInfix " " cfg.publicName)
          && !(lib.hasInfix "#" cfg.publicName);
        message =
          "services.neuman.publicName is a host name, not a URL: the scheme comes from "
          + "TLS and the port is services.neuman.port.";
      }
    ];

    # -- identity ------------------------------------------------------------

    # Group *existence* is declared here, in one place.
    #
    users.groups.neuman = { };

    users.users.neuman = {
      isSystemUser = true;
      group = "neuman";
      description = "Neuman decision core";
    };

    # -- storage (D18) -------------------------------------------------------
    #
    # One database, reached over the local socket with peer authentication, so
    # there is no password anywhere in the configuration and exactly one role
    # can write the core's state.
    services.postgresql = {
      enable = true;
      ensureDatabases = [ "neuman" ];
      ensureUsers = [
        {
          name = "neuman";
          ensureDBOwnership = true;
        }
      ];
    };

    systemd.tmpfiles.rules = [
      # The server's own directories are not here: `StateDirectory`,
      # `LogsDirectory` and `RuntimeDirectory` on the unit make them every time
      # it starts. Rules here run at boot and when they change, so a directory
      # deleted in between — starting over — was a unit that could not set up
      # its sandbox until the next reboot (N167).
      #
      # Backups land here by default. The server runs under
      # ProtectSystem=strict, so it can only write inside its state directory —
      # a backup to an arbitrary path fails with EROFS, which reads as a
      # permissions problem and is actually a namespace one (N29).
      #
      # 0700: a backup contains the whole database, including the audit
      # chain. It is the most sensitive artifact the appliance produces and
      # the one most likely to be copied somewhere careless.
      "d /var/lib/neuman/backups 0700 neuman neuman -"
      "d /run/neuman 0755 root root -"
      # The GPU sample lives in its own directory for the same reason the admin
      # socket does: `/run/neuman` is root-owned, and a directory `neuman` can
      # write to is a directory in which it could replace the socket.
      # `ReadWritePaths` cannot help — that lifts systemd's protection, not the
      # mode bits — which is why the first version of the sampler failed with
      # `Permission denied` on `/run/neuman/gpu.json.new` (N73).
      #
      # 0755 rather than 0750: the file is a status report an operator may want to
      # read with `cat`, and it contains how full the GPU is and which process names
      # hold memory — not a secret. The *directory* being writable only by `neuman`
      # is the part that matters.
      "d /run/neuman/gpu 0755 neuman neuman -"
    ];

    # -- the decision core ---------------------------------------------------

    systemd.services.neuman-server = {
      description = "Neuman decision core";
      wantedBy = [ "multi-user.target" ];
      # After the setup unit, not only the server: `ensureDatabases` and
      # `ensureUsers` run in `postgresql-setup`, so ordering on `postgresql`
      # alone started this against a database that might not exist yet.
      after = [
        "network.target"
        "postgresql-setup.service"
      ];
      requires = [ "postgresql-setup.service" ];

      environment = {
        NEUMAN_REGISTRY_DIR = "${cfg.registry}";
        NEUMAN_EXTENSION_CATALOG_DIR = "${cfg.extensionCatalog}";
        NEUMAN_STATE_DIR = "/var/lib/neuman/state";
        NEUMAN_AUDIT_MIRROR = "/var/log/neuman/audit.jsonl";
        NEUMAN_ADMIN_SOCKET = "/run/neuman/admin/admin.sock";
        NEUMAN_MAX_TOKENS = toString cfg.maxTokens;
        NEUMAN_MODELS_DIR = cfg.modelsDir;
        NEUMAN_BIND = cfg.bind;
        NEUMAN_PORT = toString cfg.port;
        NEUMAN_PUBLIC_NAME = cfg.publicName;
        NEUMAN_SESSION_RETENTION_DAYS = toString cfg.retention.sessionDays;
        NEUMAN_AUDIT_RETENTION_DAYS = toString cfg.retention.auditDays;
        # The server's own store path, stamped into every turn's log. A content
        # hash, so two turns carrying the same value provably ran the same code
        # — which is what makes "did this behaviour change, or was the earlier
        # report wrong?" answerable rather than inferable. Nothing else on this
        # appliance identifies a build at runtime: the store path is the one
        # identifier that already exists and cannot drift from what is running.
        NEUMAN_BUILD_ID = "${cfg.package}";
      }
      // lib.optionalAttrs (cfg.tls.certificate != null) {
        NEUMAN_TLS_CERT = toString cfg.tls.certificate;
        NEUMAN_TLS_KEY = toString cfg.tls.key;
      }
      // lib.optionalAttrs (cfg.tls.selfSigned != null) {
        NEUMAN_TLS_CERT = tlsCertPath;
        NEUMAN_TLS_KEY = tlsKeyPath;
      };

      serviceConfig = {
        ExecStart = "${cfg.package}/bin/neuman-server";
        # Generate the certificate before the server reads it, and only when the
        # declared names changed: a restart must not rotate the appliance's
        # identity, because every client that trusted the old fingerprint would
        # be asked again without anyone having decided to (D131).
        ExecStartPre = lib.optional (
          cfg.tls.selfSigned != null
        ) "${selfSignedScript}/bin/neuman-self-signed";
        # `pg_dump` and `pg_restore` are invoked by the backup and restore
        # routes. They are not a Python dependency, so nothing else would put
        # them on the unit's PATH.
        Environment = [ "PATH=${lib.makeBinPath [ config.services.postgresql.package ]}" ];
        User = "neuman";
        Group = "neuman";
        Restart = "on-failure";
        # A configuration error is not worth retrying: it will fail the same
        # way every time and the restart loop hides the message.
        RestartPreventExitStatus = "78";

        # Never root. What it has is the database socket, its own state, and
        # the admin socket — nothing more.
        NoNewPrivileges = true;
        PrivateTmp = true;
        PrivateDevices = true;
        ProtectSystem = "strict";
        ProtectHome = true;
        ProtectKernelTunables = true;
        ProtectKernelModules = true;
        ProtectControlGroups = true;
        RestrictRealtime = true;
        RestrictAddressFamilies = [
          "AF_UNIX"
          "AF_INET"
          "AF_INET6"
        ];
        MemoryDenyWriteExecute = true;

        # The server's writable places, made by systemd on every start and
        # owned by `neuman`, rather than by tmpfiles at boot: a directory that
        # is missing is created, not a sandbox that fails with 226/NAMESPACE
        # (N167). Writable inside `ProtectSystem=strict` because systemd made
        # them; nothing else is.
        #
        # `/var/lib/neuman` holds `state/` — which the server makes, with the
        # overlays and the `0700` key directory under it — `backups/` and the
        # weights. `/run/neuman/admin` is the socket's directory: `/run/neuman`
        # itself stays root-owned, so a directory the server could replace
        # wholesale is never the boundary, and 0750 restricts traversal to the
        # `neuman` group (the socket's own 0660 is the check that matters).
        StateDirectory = "neuman";
        StateDirectoryMode = "0750";
        LogsDirectory = "neuman";
        LogsDirectoryMode = "0750";
        RuntimeDirectory = "neuman/admin";
        RuntimeDirectoryMode = "0750";
        # The runtime host's and the fetcher's sockets, which the server only
        # connects into. Optional (`-`), so a `/run` being rebuilt is not a
        # unit that refuses to start.
        ReadWritePaths = [ "-/run/neuman" ];
        # The weights are under the state directory and are not the server's
        # to write: the fetcher puts them there and verifies them (D79), and a
        # server that could replace one could choose what the GPU runs.
        ReadOnlyPaths = [ "-${cfg.modelsDir}" ];
      };
    };

    environment.systemPackages = [
      cfg.package
      # An appliance an operator cannot administer is not one they can fix, so
      # the CLI is installed rather than left to be fetched.
      cfg.adminPackage
    ];

    # Opening the session port is opt-in, and a source list rather than a bare
    # port because the surface is the untrusted one (D1). The two backends are
    # different spellings: an `extraInputRules` on an iptables host is silently
    # ignored, which closes the port while looking configured. Getting that
    # wrong is the trap this option exists to absorb.
    networking.firewall = lib.mkIf cfg.firewall.enable (
      if cfg.firewall.allowedSources == [ ] then
        { allowedTCPPorts = [ cfg.port ]; }
      else if config.networking.nftables.enable then
        {
          extraInputRules =
            lib.concatMapStringsSep "\n" (
              source:
              "${if lib.hasInfix ":" source then "ip6" else "ip"} saddr ${source} "
              + "tcp dport ${toString cfg.port} accept"
            ) cfg.firewall.allowedSources
            + "\n";
        }
      else
        {
          extraCommands =
            lib.concatMapStringsSep "\n" (
              source:
              "${if lib.hasInfix ":" source then "ip6tables" else "iptables"} -w "
              + "-A nixos-fw -p tcp --dport ${toString cfg.port} -s ${source} -j nixos-fw-accept"
            ) cfg.firewall.allowedSources
            + "\n";
        }
    );

    # Reaching the admin socket requires being in the `neuman` group. The
    # socket's mode (0660, set by the server before it listens) is what makes
    # this meaningful: without it the group would be decoration, since anyone
    # could connect and the only check would be the one inside the core.
    #
    # Reachability only. Authority is the database's `neuman-admin` group, so
    # being in this OS group lets you open the socket and nothing more.
    users.groups.neuman.members = cfg.adminSocketAccess;

    warnings =
      lib.optional (cfg.adminSocketAccess == [ ]) ''
        services.neuman.adminSocketAccess is empty, so no OS account can reach
        /run/neuman/admin/admin.sock. Nobody can run `neuman-admin bootstrap` on
        this machine until one is named. Set it to the account that installs the
        appliance:

          services.neuman.adminSocketAccess = [ "you" ];
      ''
      ++ lib.optional (cfg.firewall.allowedSources != [ ] && !cfg.firewall.enable) ''
        services.neuman.firewall.allowedSources is set but firewall.enable is
        false, so nothing was opened. Set firewall.enable = true, or remove the
        source list and open the port in the host's own firewall.
      ''
      ++
        lib.optional
          (cfg.firewall.enable && (cfg.bind == "127.0.0.1" || cfg.bind == "::1" || cfg.bind == "localhost"))
          ''
            services.neuman.firewall is enabled while bind is loopback, so the
            opened port reaches a listener no other machine can use. The HTTP
            server is refusing the connection before the firewall matters.
          '';
  };
}
