# `baseline` role

Applies OS hygiene to a managed Ubuntu host. Ported from `/work/Obsidian/Linux.md` with Samba/winbind/NetBIOS removed and UFW skipped (the homelab runs on Ubuntu's default firewall posture).

## What it does

- Sets the timezone to `homelab_timezone` (`Europe/Amsterdam`, in `playbooks/group_vars/all.yml`; per-host override: `baseline_timezone`).
- Refreshes the apt cache; optionally runs `apt dist-upgrade` when `baseline_apt_dist_upgrade: true` (off by default — see "Updates" below for the longer story).
- Installs `qemu-guest-agent` and enables the service.
- Installs and enables `prometheus-node-exporter` on every managed host **except k8s nodes** — those already run `node_exporter` as an in-cluster DaemonSet bound to `:9100`, so the Debian package's service would collide on the port; they set `baseline_node_exporter: false` and the package is removed there instead. Pointing Prometheus at new targets is a change to PlatformAddOnsDeploy's `prometheus/` (`extraScrapeConfigs` in `prometheus/config/prd/values.yaml`), separate from this role.
- **Applies the host's OS update class** (per `baseline_os_update_class`; default `cluster`):
  - `cluster` — k8s/ceph nodes. Purges `unattended-upgrades`; the `update.yml` playbook owns drain+upgrade+reboot.
  - `standalone` — `srviac`, the OpenBao hosts and the test VM `srvk3stest`. Installs `unattended-upgrades` and drops `/etc/apt/apt.conf.d/99-unattended-upgrades-iac` to auto-reboot in a quiet window per `baseline_unattended_reboot_time` (default `03:00`; stagger across standalone hosts).
- **Pins Ubuntu's two apt timers** where a host sets their times: `baseline_apt_update_time` for the package lists (`apt-daily.timer`) and `baseline_apt_upgrade_time` for the install (`apt-daily-upgrade.timer`). Each gets a drop-in, `/etc/systemd/system/<timer>.timer.d/20-baseline.conf`, that runs it at that time alone and leaves a missed run to the next day. It is for a host whose work can't have apt locked, or a service restarted under it, at any hour. Both are empty by default, which leaves the timers as Ubuntu has them. Setting or moving a time starts that timer's service there and then, if the time has passed since the service last ran. An install that is still going at `baseline_unattended_reboot_time` has its reboot a day later, so leave room between the two.
- Installs per-host extras via `baseline_extra_packages` (empty by default). Override in `host_vars/<host>.yml` or `group_vars/<group>.yml`:
  ```yaml
  baseline_extra_packages:
    - htop
    - tmux
    - jq
  ```
- Strips the execute bit from the noisy MOTD scripts (`10-help-text`, `50-motd-news`, `85-fwupd`, `90-updates-available`, `97-overlayroot`).
- Drops the same `.vimrc` into `/root` and `/home/pvginkel` (dark background, 4-space tabs).
- **Installs the homelab CA root certificate** from this role's `files/homelab-root.crt` into `/usr/local/share/ca-certificates/homelab-root.crt` and runs `update-ca-certificates -f` on every converge, so every managed host trusts step-ca-issued internal TLS leaves. The `-f` is load-bearing: Debian's ca-certificates package rebuilds `/etc/ssl/certs/ca-certificates.crt` on its own triggers (apt upgrades, openssl post-install hooks) and a previously-installed homelab root can quietly disappear from the bundle. The forced refresh re-asserts it idempotently. The same cert file is the artefact the `step-ca-bootstrap` runbook reads for CA rotation and verification. See `/work/AnsibleSpecs/slices/internal-tls-step-ca.md` §C.
- **Re-asserts `/etc/netplan/50-cloud-init.yaml`** when any `network_devices[*]` declares `addresses`. Mirrors the netplan that `terraform/prd/cloud-init.yaml.tftpl` writes on first boot, so a static-IP change in the host_var (which `vms.tf` also reads) lands on the running host without a rebuild. `-e baseline_netplan_apply=false` writes the render without applying it, for a change that moves the address Ansible is connected on; reboot afterwards. `docs/runbooks/static-address.md` moves an address through cloud-init instead. See `/work/AnsibleSpecs/decisions.md` "Cloud-init is a first-boot artefact".
- **Does not switch cloud-init's network stage off**, although that would stop the re-render described in `docs/runbooks/static-address.md`. The same stage renames the primary NIC to `eth0` on every boot, keepalived and Calico on the k8s nodes are bound to that name, and with the stage disabled the NIC comes back as `enp6s18`.
- **Puts a DHCP host on the resolvers it declares.** On a host whose NICs are all DHCP, `network_devices[0].nameservers` lands as a systemd-networkd drop-in, `/etc/systemd/network/10-netplan-eth0.network.d/nameservers.conf`. Those become the link's only resolvers, in the place of every resolver and search domain that DHCP, DHCPv6, router advertisements or the netplan hand it; the address stays DHCP's. Cloud-init writes the same file on first boot (`terraform/prd/cloud-init.yaml.tftpl`), and the two renders are the same bytes, so that a new instance-id isn't drift: change them together. On a host that also has a static NIC, a DHCP NIC's `nameservers` are not rendered. Tagged `netplan`.
- **Pairs `.home` routing with public DNS.** When any `network_devices[*].nameservers` is defined, on a static NIC or a DHCP one, the role drops `/etc/systemd/resolved.conf.d/home-routing.conf` with `DNS=10.2.1.2 10.2.1.3` and `Domains=home`. Per-link DNS (8.8.8.8/8.8.4.4) stays the default route; `*.home` and single-label names go to the in-cluster dnsmasq LBs. Tagged `netplan` together with the renders. `baseline_home_dns_routing: false` beside the `nameservers` leaves it out, for a host that resolves through public DNS alone and knows only the homelab names in its `baseline_etc_hosts_entries`; `srvk3stest` is the one. Hosts without explicit `nameservers` (DHCP-from-dnsmasq boxes like `wrkdev*`) get neither and resolve `.home` through the LAN dnsmasq natively. A handler restarts `systemd-resolved`, which briefly drops the local stub resolver. See `/work/AnsibleSpecs/slices/completed/home-dns-routing.md`.

## Updates

Baseline does not configure or run package upgrades on its own. The dedicated `update.yml` playbook (forthcoming) owns `apt update`/`full-upgrade`/conditional reboot, with `serial: 1` + drain/uncordon for k8s and Ceph nodes once those phases land. Until then, `baseline_apt_dist_upgrade: true` is the operator's manual hatch — set it on a host (or via `-e`) to force a one-time dist-upgrade through baseline. See `/work/AnsibleSpecs/decisions.md` "OS updates".

## Depends on

`bootstrap` — `pvginkel` must exist before we can drop a `.vimrc` into their home.

## Not in scope

- UFW / firewalling — left at Ubuntu defaults.
- Samba / winbind / NetBIOS name resolution — dropped; DNS handles name resolution.
- Jenkins pipeline SSH key on `~pvginkel/.ssh/authorized_keys` — deferred to Phase 4 (only k8s nodes need it).
