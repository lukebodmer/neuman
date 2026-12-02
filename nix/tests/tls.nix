# A self-signed session surface, generated on the appliance.
#
# The unit that generates the certificate runs before the server reads it, the
# key never enters the Nix store, and the certificate carries the names the
# deployment declared. A restart must keep the same identity: every client that
# trusted the fingerprint would otherwise be asked again without anyone having
# decided to (D131).
#
# The page's half is asserted through the admin socket: the declared name is
# the first candidate and it is marked preferred (D130). That is the fact the
# operator was missing — five SANs drawn as equal candidates, and no way to say
# which one clients should dial.
{ self, pkgs }:

pkgs.testers.nixosTest {
  name = "neuman-tls";

  nodes.machine =
    { ... }:
    {
      imports = [ self.nixosModules.neuman ];

      users.users.alice.isNormalUser = true;

      services.neuman = {
        enable = true;
        # A VM has no GPU, and the CUDA build is unfree and gigabytes.
        gpu = "none";
        adminSocketAccess = [ "alice" ];

        publicName = "nemo.test";
        bind = "0.0.0.0";
        tls.selfSigned.names = [
          "nemo.test"
          "127.0.0.1"
        ];

        # The iptables backend explicitly, so the emitted `extraCommands` are
        # the ones this test reads. `extraInputRules` on an iptables host is
        # silently ignored — the trap the option exists to absorb.
        firewall.enable = true;
        firewall.allowedSources = [ "127.0.0.0/8" ];
      };

      networking.nftables.enable = false;

      environment.systemPackages = [
        pkgs.curl
        pkgs.openssl
      ];

      virtualisation.memorySize = 2048;
    };

  testScript = ''
    import json

    machine.wait_for_unit("multi-user.target")
    machine.wait_for_unit("neuman-server.service")
    machine.wait_for_open_port(8443)

    with subtest("the generator ran before the server read the certificate"):
        machine.succeed("test -s /var/lib/neuman/tls/cert.pem")
        owner, mode = machine.succeed("stat -c '%U %a' /var/lib/neuman/tls/key.pem").split()
        assert (owner, mode) == ("neuman", "600"), (owner, mode)
        # The key is the appliance's, not a store path: a private key in the
        # store is world-readable by construction.
        machine.fail("test -e /nix/store/*-neuman-self-signed*/key.pem")

    with subtest("the certificate carries the names the deployment declared"):
        sans = machine.succeed(
            "openssl x509 -in /var/lib/neuman/tls/cert.pem -noout -ext subjectAltName"
        )
        assert "DNS:nemo.test" in sans, sans
        assert "IP Address:127.0.0.1" in sans, sans

    with subtest("a verifying client trusts it at the declared name"):
        # --resolve so the name does not need DNS; --cacert so verification is
        # real rather than disabled. Both failures look the same otherwise.
        machine.succeed(
            "curl -sS --fail --cacert /var/lib/neuman/tls/cert.pem "
            "--resolve nemo.test:8443:127.0.0.1 https://nemo.test:8443/versions"
        )

    with subtest("the page reports the declared name as the one to use"):
        # Reachability is the OS group; authority is the database's
        # `neuman-admin`, which bootstrap grants. Without this the route is a
        # correct 403 rather than a missing feature.
        machine.succeed(
            "printf %s 'correct horse battery' > /tmp/pw && "
            "chown alice /tmp/pw && chmod 600 /tmp/pw"
        )
        machine.succeed(
            "runuser -u alice -- neuman-admin bootstrap --name alice --password-file /tmp/pw"
        )
        machine.succeed(
            "runuser -u alice -- curl -sS --fail-with-body --unix-socket "
            "/run/neuman/admin/admin.sock http://admin/admin/network > /tmp/network.json"
        )
        body = json.loads(machine.succeed("cat /tmp/network.json"))
        assert body["public_name"] == "nemo.test", body
        assert body["urls"][0] == {
            "url": "https://nemo.test:8443",
            "interface": None,
            "certificate": True,
            "preferred": True,
        }, body["urls"]
        # No error-level finding: the certificate covers the published name and
        # is not expiring.
        assert not [item for item in body["problems"] if item["level"] == "error"], body[
            "problems"
        ]

    with subtest("a restart keeps the identity clients pinned"):
        before = machine.succeed(
            "openssl x509 -in /var/lib/neuman/tls/cert.pem -noout -fingerprint -sha256"
        )
        machine.succeed("systemctl restart neuman-server")
        machine.wait_for_unit("neuman-server.service")
        machine.wait_for_open_port(8443)
        after = machine.succeed(
            "openssl x509 -in /var/lib/neuman/tls/cert.pem -noout -fingerprint -sha256"
        )
        assert before == after, (before, after)

    with subtest("the firewall opens the port to the declared source only"):
        rules = machine.succeed("iptables-save")
        assert "--dport 8443" in rules and "127.0.0.0/8" in rules, rules
  '';
}
