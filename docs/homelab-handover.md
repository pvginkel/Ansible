# Homelab handover — hardware and platform

Physical and platform-level description of the homelab: what the hardware is, how it is
wired, what runs where, and the failure characteristics a new operator needs to know before
touching anything.

**Provenance.** The hardware facts here were read from the live machines on **2026-08-09**, and
`pve`'s memory on **2027-01-01**, before srvk3stest, whose 6 GiB §6 adds to it. They are
deliberately *not* derived from the repo, because the repo does not record them: there are no CPU,
RAM, or physical-disk facts for `pve`/`pve1`/`pve2` anywhere in `Ansible` or `AnsibleSpecs`, and
`host_vars/pve1.yml` and `host_vars/pve2.yml` do not exist. This document is the only written
record of the physical layer. Re-verify it after any hardware change — nothing regenerates it.

The logical layer (networks, VM shapes, MAC scheme, affinity classes) *is* repo-derived and
is cited to its source, so those sections stay true as long as the code does.

---

## 1. Physical nodes

One Proxmox cluster named `home`: three physical nodes, corosync/knet transport, 3/3
quorate. PVE 8.4.1, kernel 6.8.12-11-pve on all three.

| | **pve** | **pve1** | **pve2** |
|---|---|---|---|
| Chassis | MSI MS-7D43 (custom build) | Dell OptiPlex 7050 | Dell OptiPlex 7050 |
| CPU | Intel i5-14500 — 14C/20T (6 P-core + 8 E-core) | Intel i5-7500 — 4C/4T @ 3.4 GHz | Intel i5-7500 — 4C/4T |
| RAM | 128 GB (125 GiB visible) | 32 GB (31 GiB visible) | 32 GB (31 GiB visible) |
| LAN address | 10.1.0.20 | 10.1.0.21 | 10.1.0.22 |
| Backplane address | 192.168.188.20 | 192.168.188.21 | 192.168.188.22 |

Cluster totals: ~22 physical cores / 28 threads, ~192 GB RAM.

**The cluster is deliberately asymmetric.** `pve` carries the great majority of the
workload; `pve1` and `pve2` are small office SFFs whose main job is to provide a third
physical failure domain so Ceph, the microk8s dqlite quorum, and the OpenBao Raft quorum
each have three independent hosts. Do not reason about the cluster as if the nodes are
interchangeable — they are not, and capacity planning that assumes they are will be wrong
(see §6).

## 2. Storage

Every node follows the same pattern: **one NVMe carries the hypervisor and all virtual
disks; one 2 TB SATA SSD is passed straight through to that node's Ceph OSD VM.** `pve` adds
a second SATA SSD for the virtual disks of the guests that don't need the NVMe.

| Node | Hypervisor NVMe | Ceph OSD disk (passthrough) | Additional |
|---|---|---|---|
| pve | Samsung 980 PRO 1 TB → `local` (98 GiB dir) + `local-lvm` (790 GiB LVM-thin) | Samsung 870 EVO 2 TB, serial `…128911L` → **srvceph3** | Samsung 980 500 GB → passthrough to **srvk8s1** (backs `zpool2`); Seagate ST2000LM015 2 TB **HDD** → `local-backup`; Samsung 870 EVO 2 TB at `/dev/sda`, serial `…128897F` → `local-lvm-ssd` (1.8 TiB LVM-thin) |
| pve1 | Samsung 980 500 GB → `local` (98 GiB) + `local-lvm` (334 GiB thin) | Samsung 870 EVO 2 TB, serial `…128906Y` → **srvceph1** | `local-backup` declared but disabled |
| pve2 | Samsung 980 500 GB → same split | Samsung 870 EVO 2 TB, serial `…128908E` → **srvceph2** | `local-backup` declared but disabled |

`/dev/sda` on `pve` was the uncommitted spare until 2026-11-15, when it became
`local-lvm-ssd` to take load off `local-lvm`, which was at 85% and overcommitted. It carries the
data disks of srvhomeassistant, wrkdev, wrkmariska and srvk8sdev; their EFI, TPM and cloud-init
volumes stay on `local-lvm`. It was created by hand (`pvesh create /nodes/pve/disks/lvmthin`) and
no role manages it, as no role manages any PVE storage; `ansible/inventories/prd/host_vars/pve.yml`
records it. It is a single disk, like `local-lvm`: losing it loses those four guests' disks, with
vzdump's copies on `local-backup` as the way back.

**Ceph** is therefore 3 × 2 TB SSD OSDs, one per physical host, at 3× replication — one full
copy of the data per physical machine. The passthrough disks use `cache=writeback` (host RAM
absorbs BlueStore commits; the replication factor is what makes that acceptable) and are
always excluded from vzdump.

**Datastores:** `local` (ISO/cloud-image/snippets), `local-lvm` (VM disks and EFI disks),
`local-lvm-ssd` (the quiet guests' data disks, exists on `pve` only), `local-backup` (vzdump
target, exists on `pve` only).

## 3. Network

Three logical fabrics across two physical NICs per node.

| Fabric | Subnet | Speed | Purpose |
|---|---|---|---|
| `vmbr0` untagged | 10.1.0.0/16, gw 10.1.0.1 | 1 GbE | House LAN. Default route, DNS, DHCP. Internet-facing. |
| `vmbr0` VLAN tag 2 | 10.2.0.0/16 | same physical wire | Kubernetes workload network. MetalLB L2 pool `10.2.1.1-10.2.1.199`. |
| `vmbr1` | 192.168.188.0/24 | **2.5 GbE** | Ceph and inter-node backplane. Not routable from the house LAN. |

Physical NIC assignment differs by node:

- **pve** — `enp4s0` (1 GbE) → `vmbr0`; `enp3s0` (2.5 GbE, onboard) → `vmbr1`.
- **pve1 / pve2** — `enp0s31f6` (onboard Intel, 1 GbE) → `vmbr0`; `enx107c61…` (**USB 2.5 GbE
  adapter**) → `vmbr1`. Both also have Wi-Fi (`wlp2s0`), administratively down.

The USB backplane NICs on the two Dells are a load-bearing detail: the Ceph replication path
on those nodes runs over a USB adapter. Treat it as a suspect whenever storage latency or
flapping is being investigated.

Bridge configuration is **out of band** — no Ansible role manages `/etc/network/interfaces`,
so a rebuilt PVE node needs its bridges configured by hand.

### Addressing and naming

- DNS search domain is `.home`. DNS and DHCP are served by **dnsmasq running in-cluster**
  (DnsmasqDeploy): DNS by a 2-replica StatefulSet on MetalLB `10.2.1.2` / `10.2.1.3`, DHCP by
  the single-replica `dhcp` Deployment on MetalLB `10.2.1.10`, which the UDM relays to (see
  below). Consequence: bootstrap-critical hosts must neither take their address from it nor
  resolve through it. They carry static addresses and external resolvers instead. This is the
  single most important circular-dependency rule in the estate; see `AnsibleSpecs/decisions.md`,
  "DNS and hostnames".
  - srvk8s1–3, the OpenBao nodes and srviac: static netplan from their host_vars. srviac
    took its vmbr0 address from a dnsmasq reservation until the 2026-09-25 outage, when it had
    none for 2h45m.
  - **srvk8s4 is the exception.** Its vmbr0 address still comes from a reservation, so it
    drops off the LAN whenever the in-cluster DHCP is down, as it did on 2026-09-25. Making it
    static needs a worker re-join, because its kubelet serving cert names the old address
    (`runbooks/static-address.md`).
  - **srvk3stest takes its address from a reservation and its DNS from elsewhere.** It resolves
    through public DNS alone, without `.home`, because it stands in for a machine outside the
    homelab ([`runbooks/test-vm.md`](runbooks/test-vm.md)).
  - Ceph nodes: static too, but set by hand in the guest. Their host_vars carry no addresses,
    because the Ceph fleet isn't Ansible-managed yet (§4).
  - Every static host's name lives in DnsmasqDeploy's static-hosts
    (`chart/templates/stage-manifests.yaml`). Only the other VMs go through the reservation API.
- **MAC scheme**: rebuilt VMs get deterministic locally-administered MACs, `02:A7:F3:<vmid
  hi>:<vmid lo>:<nic index>`. Legacy pre-rebuild VMs (the three Ceph nodes) keep their
  Proxmox-generated `BC:24:11:…` MACs verbatim.
- **Keepalived VIPs** on the LAN (`ansible/inventories/prd/group_vars/all/vips.yml`):

  | Name | Hostname | Address | VRRP router ID |
  |---|---|---|---|
  | kubernetes_api | `kubernetes-api.home` | 10.1.0.37 | 51 |
  | ceph | `ceph.home` | 10.1.0.38 | 52 |
  | openbao | `secrets.home` | 10.1.0.39 | 53 |

### The edge: UDM Pro

The router is a **UniFi Dream Machine Pro**, UniFi OS 6.0.19 (read 2026-12-30), ARM64, 4 GB RAM, at
`router.home` / 10.1.0.1. It is *not* managed by this estate — no Ansible role, no Terraform,
no config export in git — but it is reachable over SSH as `root` with the
`id_ed25519_pve` key, and everything below was read from it live.

**WAN.** Two configured, one in use:

| | Type | Interface | Detail |
|---|---|---|---|
| Internet 1 | PPPoE over **VLAN 6** | `eth8` (1 Gb RJ45) | active; public address 45.81.170.227, peer 185.93.175.232, upstream DNS 8.8.8.8 / 8.8.4.4 |
| Internet 2 | DHCP | `eth9` | configured failover-only; **link is down, nothing plugged in** |

**Networks defined on the router** — note the DHCP column, which is the important one:

| Name | VLAN | Subnet | Gateway | DHCP on UDM | IPv6 |
|---|---|---|---|---|---|
| Intranet | untagged (1) | 10.1.0.0/16 | 10.1.0.1 | **relay → 10.2.1.10** | RA only |
| Kubernetes | 2 | 10.2.0.0/16 | 10.2.0.1 | none | RA only |
| IoT | 3 | 10.3.0.0/16 | 10.3.0.1 | **relay → 10.2.1.10** | none |
| Guest | 4 | 10.4.0.0/16 | 10.4.0.1 | **relay → 10.2.1.10** | none |
| One-Click VPN | — | 192.168.12.0/24 | 192.168.12.1 (`wgsrv1`) | WireGuard remote access | |

**DHCP is relayed, not served.** Read live on 2026-09-25 from `/run/dnsmasq.dhcp.conf.d/`:
UniFi's own dnsmasq runs with `dhcp-relay=<gateway>,10.2.1.10` on `br0` (Intranet), `br3`
(IoT) and `br4` (Guest), and no `dhcp-range` for IPv4 anywhere. The in-cluster dnsmasq
picks the range from the relay's gateway address. IoT has had DHCP clients since 2026-12-30;
Guest is relayed but had none when this was read. IPv6 is SLAAC from router
advertisements, with no DHCPv6. The router's stored DHCP settings for Intranet and IoT name
resolvers **10.2.1.2 and 10.2.1.3**, the two dnsmasq replicas' MetalLB addresses. See §6 for
why the missing fallback matters.

**The IoT network** (set up 2026-12-30, read live that day). The SSID `Thing-Fish IoT` puts its
clients on VLAN 3; `Thing-Fish` puts them on Intranet. IoT sits in the router's Internal zone with
its internet access switched off, and two firewall policies of our own go before the built-in ones:

- `IoT NTP` allows UDP 123 to the internet. Firmware built with `CONFIG_NETWORK_ENABLE_SNTP` (the
  paper clock, the calendar and the infra statistics display) reports no network until
  `pool.ntp.org` has answered, so without this policy it hangs at startup.
- `IoT to Intranet` blocks **new** connections from IoT to 10.1.0.0/16. Replies pass, and the
  Kubernetes network, which holds DNS, MQTT and the ingress, stays open.

VLAN 3 reaches the access points only because the EdgeSwitch tags it, on its port 9 and on the
access points' ports. That is set by hand in the switch's web UI. A client that joins the SSID and
gets no address points there first.

**Physical topology.** The UDM Pro is the only switch in the estate that this documentation
can see, plus one downstream switch it cannot:

- `eth0`–`eth7` — the UDM's internal 8-port 1 GbE switch. **All eight links are up.** `eth0`
  is the operator desktop (`PC-PIETER`, by LLDP). The three PVE hosts attach here — `pve` and
  `pve2` confirmed by MAC on the untagged VLAN; `pve1` had aged out of the table when this
  was read.
- **VLAN 2 exists only on this internal switch.** The forwarding table carries exactly four
  MACs on VLAN 2 — `02:a7:f3:03:8e:01`, `8f:01`, `90:01`, `94:01`, i.e. the second NIC of
  `srvk8s1` through `srvk8s4` and nothing else. The Kubernetes workload network never leaves
  the router chassis.
- `eth10` — the SFP+ LAN port, **negotiated at 1 Gb**, trunked with VLANs 2/3/4. LLDP reports
  its neighbour as chassis `f4:e2:c6:b4:65:3a` port `0/9` — a **Ubiquiti EdgeSwitch**, which
  carries 33 learned MACs (the rest of the house) on VLAN 1, and VLAN 3 to the access points.

**Adopted UniFi devices**: the UDM Pro and four access points — three U6 Pro
(`10.1.1.50`, `10.1.1.158`, `10.1.1.72`) and one U6 Mesh (`10.1.1.13`), all on 6.8.2. No
custom switch port profiles are defined.

> **The EdgeSwitch on `eth10` is not adopted into the UniFi controller** and has no
> configuration record anywhere. `decisions.md` lists "UDM Pro + managed switch" as deferred;
> in practice the managed switch never arrived, the UDM's own eight ports are the managed
> fabric, and the EdgeSwitch is a standalone device configured through its own web UI.

## 4. What runs on the hardware

Terraform manages 13 production VMs (`terraform/prd`) plus 2 disposable scratch nodes
(`terraform/scratch`, currently not provisioned). Several legacy guests exist in Proxmox only.

### Terraform-managed production VMs

| VM | vmid | Node | vCPU | RAM | Disks | Role |
|---|---|---|---|---|---|---|
| srvk8s1 | 910 | pve | 8 | 24 GiB | 20G + 80G, NVMe passthrough (`zpool2`) | microk8s node |
| srvk8s2 | 911 | pve1 | 3 | 16 GiB | 20G + 80G + 40G (`zpool3`) | microk8s node |
| srvk8s3 | 912 | pve2 | 3 | 16 GiB | 20G + 80G + 40G (`zpool4`) | microk8s node |
| srvk8s4 | 916 | pve | 8 | 32 GiB | 20G + 80G + 240G (`zpool5`) | microk8s node, the only `interactive` VM |
| srvk8sdev | 919 | pve | 4 | 8 GiB | 60G + 20G + 20G, on `local-lvm-ssd` | single-node dev k8s + dev Ceph (off by default) |
| srvceph1 | 113 | pve1 | 3 | 10 GiB | 32G + 100G, 2 TB SSD passthrough | Ceph OSD/mon |
| srvceph2 | 114 | pve2 | 3 | 10 GiB | 32G + 100G, 2 TB SSD passthrough | Ceph OSD/mon |
| srvceph3 | 115 | pve | 3 | 10 GiB | 32G + 100G, 2 TB SSD passthrough | Ceph OSD/mon |
| srvvault1 | 913 | pve | 2 | 1 GiB | 24G | OpenBao Raft peer |
| srvvault2 | 914 | pve1 | 2 | 1 GiB | 24G | OpenBao Raft peer |
| srvvault3 | 915 | pve2 | 2 | 1 GiB | 24G | OpenBao Raft peer |
| srviac | 920 | pve | 2 | 3 GiB | 32G | Jenkins agent / Terraform+Ansible runner / DHCP probe |
| srvk3stest | 921 | pve | 4 | 6 GiB | 40G, on `local-lvm-ssd` | test VM: Jenkins agent on which KubeCoder's install documentation is run ([test-vm.md](runbooks/test-vm.md)) |

Kubernetes is microk8s **v1.35.6** on Ubuntu 24.04.4, containerd 2.1.6, Calico in VXLAN mode.
The three Ceph VMs are configured as `1 core × 3 sockets` rather than `3 × 1` — three vCPUs
either way; the shape is an artifact of adoption, not a deliberate topology choice.

The Ceph production fleet is **not yet Ansible-managed** — `playbooks/site-ceph.yml` targets
`ceph_dev` only. The prd OSD disk identities live solely in `terraform/prd/vms.tf`.

### Proxmox-only guests (not in Terraform, not Ansible-managed)

On `pve`: `srvhomeassistant` (running, 6 GiB), `wrkdev` (operator workstation VM, running,
6 GiB — Ansible-managed baseline but Terraform-unmanaged), `wrkdevwin` (Windows, running,
18 GiB), plus stopped `srvhassiodev`, `wrktql`, `wrktql10`, `wrkmariska`. The data disks of
srvhomeassistant, wrkdev and wrkmariska are on `local-lvm-ssd`; wrkdevwin stays on `local-lvm`,
the NVMe, because it is in daily interactive use.

### CPU affinity

Two classes, applied **on `pve` only** because it is the only node with a core layout worth
zoning. Defined in `terraform/prd/vms.tf`, declared per VM as `workload_class` in host_vars.

| Class | Cores | Maps to |
|---|---|---|
| `interactive` | `0-11` | the i5-14500's 6 P-cores with hyperthreading |
| `background` | `12-19` | the 8 E-cores |

`srvk8s4` is the only `interactive` VM. VMs on `pve1`/`pve2` are unpinned — those CPUs have
no performance/efficiency split to exploit.

## 5. Access

- **SSH to managed hosts** uses `~/.ssh/id_ed25519_ansible` (user `ansible`) and
  `~/.ssh/id_ed25519_pve` (user `root` on the PVE nodes), provisioned by
  `scripts/kubecoder-keys.sh` via `kc project setup`. Hosts present an **SSH CA certificate**,
  not a plain host key; the CA is `ansible/files/known_hosts.d/homelab`, which is why SSH
  commands are run from the `ansible/` directory with the option pile mirroring
  `ansible.cfg`'s `ssh_args`.
- **Kubernetes**: `~/.kube/config-prd-write` is bound to `cluster-admin` on the prd cluster
  (since 2026-09-04), so `cordon`, `drain` and every other cluster-scoped write work from the
  dev pod given an explicit `--kubeconfig`. The default `~/.kube/config` is a separate read
  identity: everything on both clusters but Secrets and the `exec`, `attach`, `portforward` and
  `proxy` subresources — nodes, PersistentVolumes and cluster RBAC included — plus `edit` in prd's
  `development` namespace ([live-infra-access.md](live-infra-access.md)). `sudo microk8s kubectl`
  over SSH stays the path for node-*host* work (the microk8s snap, dqlite recovery) and for
  break-glass.
- **OpenBao** is at `secrets.home:8200`. Reachable, but no token is provisioned in the dev
  environment by default.
- **Terraform** works from the dev pod — state reads, `plan` and `apply` — because the Proxmox
  credentials reach it as `TF_VAR_*`. The `IaC/*` Jenkins pipelines run the same thing on
  `srviac`, which stays up when Kubernetes is down.
- **The UDM Pro** accepts the `id_ed25519_pve` key as `root` at `router.home`; how it keeps that
  key is in [operator-workstation.md](runbooks/operator-workstation.md). Its UniFi
  controller configuration lives in a local MongoDB on port 27117 (database `ace`), which is
  where the network, device and port definitions in §3 were read from. Treat this access as
  read-only: nothing in this estate reconciles the router, so any change made there is
  invisible to every other tool and survives only in the device itself.

## 6. Failure characteristics — read this before planning capacity

Four facts that together define what this cluster can and cannot survive.

**No Proxmox HA, no replication.** `ha-manager` has no resources configured and `pvesr` has
no jobs. Nothing migrates or restarts automatically. A node loss means its guests are down
until a human intervenes.

**Every node is 85–87% RAM-committed, with ballooning disabled fleet-wide**
(`memory_floating_mb` is unset on every VM, so allocations are fixed):

| Node | Allocated to running VMs | Physical | Committed |
|---|---|---|---|
| pve | 106 GiB | 125 GiB | ~85% |
| pve1 | 27 GiB | 31 GiB | ~87% |
| pve2 | 27 GiB | 31 GiB | ~87% |

The consequence is the important part: **there is nowhere to fail a node over to.** If `pve1`
dies, its 27 GiB of guests do not fit on `pve` (19 GiB headroom) or on `pve2` (4 GiB). The
design absorbs a node loss through *service-level* redundancy — Ceph 3× replication, the k8s
dqlite quorum, the OpenBao Raft quorum — not through VM mobility. Recovery from a dead node
is "repair or rebuild that node", never "move its VMs".

**VMs on `pve1` and `pve2` are not backed up at all.** The single vzdump job
(`backup-774ec731-f7bd`, daily 04:00, snapshot mode, zstd, keep-last=3) is pinned to node
`pve` and targets `local-backup`, which only exists there. So `srvceph1`, `srvceph2`,
`srvk8s2`, `srvk8s3`, `srvvault2`, `srvvault3` have no vzdump artifact. This is consistent
with the code — the `managed-vm` module sets `backup=true` only when the VM's node declares
`pve_node_backup_datastore` — and defensible, since all six are quorum members rebuildable
from their peers. It is not obvious from the outside, so it belongs in any handover.

`srvvault1` is on `pve` but is **force-excluded** from backup (`exclude_from_backup=true`),
deliberately, so the OpenBao seal key never lands in the same vzdump artifact as the Raft
data. Do not "fix" this.

**Backups land on the one spinning disk in the estate.** `local-backup` is the Seagate 2 TB
HDD on `pve`. It is a single disk with no redundancy, and it is the reason `proxmox_host`
tunes `vm.dirty_bytes`/`vm.dirty_background_bytes` down — dumping to a slow target was
pushing the host into swap.

**The whole house's DHCP and DNS live inside the Kubernetes cluster, with no fallback on the
router.** The UDM Pro serves no DHCP; it relays every LAN's requests to the in-cluster `dhcp`
Service on `10.2.1.10` (§3). DNS is the dnsmasq pair on `10.2.1.2` / `10.2.1.3`. The repo
treats this as a hazard for *bootstrap-critical hosts*: the Ceph, k8s and OpenBao nodes and
srviac carry static addresses and external resolvers, with srvk8s4 still the exception (§3). What that does **not** cover is
everything else. With the cluster down, or with only the `dhcp` pod not-Ready (MetalLB then
withdraws `10.2.1.10`), no laptop, phone, AP or IoT device can obtain or renew a lease.
Existing leases (1 day, renewed at 12 h) carry the estate for their remaining lifetime, so the
failure is delayed rather than immediate.

What raises it: srviac sends the `dhcp` Service a relay-style DISCOVER every 3 minutes (role
`dhcp_probe`), and Prometheus pages `DHCPNotAnswering` after 12 minutes without an OFFER, beside
`LoadBalancerNotAnnounced` for the withdrawn address and `OIDCDiscoveryFailing` for a Keycloak
that is down (PlatformAddOnsDeploy `prometheus/config/prd/values.yaml`). With the whole cluster
down Prometheus itself is silent; its heartbeat to healthchecks.io then stops, and healthchecks.io
notifies over Telegram.

That happened on 2026-09-25. After a power cut, the `dhcp` pod stayed not-Ready and there was no
DHCP for 2h45m (AnsibleSpecs `handovers/dhcp-outage-2026-09-25/`). A DHCP floor outside the
cluster was considered after it and ruled out (2026-09-25), so there is still no fallback. The
recovery checks and break-glass are in [`runbooks/cold-boot.md`](runbooks/cold-boot.md).

### Current headroom warnings

- `pve` `local-lvm` is at **59.6%** (494 of 829 GB) since the quiet guests moved to
  `local-lvm-ssd` on 2026-11-15, down from 85.9%. It is still the number to watch: LVM-thin
  pools behave badly at 100%, and srvk8s4's 240G zpool5 disk takes about 100 GB more of it as
  KubeCoder fills the room it was given, which brings the pool to about 72%.
- `pve` `local-lvm-ssd` is at **12.4%** (238 GB of 1.92 TB).
- `pve` `local-backup` is at **54.0%** (1.04 of 1.92 TB).
- `pve1`/`pve2` `local-lvm` are at 60% and 54% — comfortable.

## 7. Known documentation drift

- **`AnsibleSpecs/decisions.md` describes `vmbr1` as a "10 Gb backplane". It is 2.5 GbE**, on
  all three nodes, and on the two Dells it runs over a USB adapter. The same document carries
  a standing "audit that vmbr1 actually carries the traffic it's meant to" item, so the
  figure is most likely aspirational rather than regressed — but anything sized against
  10 Gb is sized wrong.
- `ansible/inventories/prd/hosts.yml` says the `pve_vms` group is "read by the `proxmox_host`
  role … for affinity reconciliation". It is not — affinity is written by Terraform via the
  `bpg/proxmox` provider. The group's real consumer is `terraform/prd/vms.tf`.
- `decisions.md` lists "UDM Pro + managed switch" under **Deferred**, which reads as "neither
  exists yet". In fact the UDM Pro has been the estate's managed fabric all along — VLAN 2
  lives on its internal 8-port switch and nowhere else — and the separate managed switch never
  arrived; a standalone Ubiquiti EdgeSwitch carries the rest of the house instead. The
  deferred item is really "adopt the EdgeSwitch (or replace it) and bring the edge under
  management", not "buy a router".

## 8. Out of scope / no visibility

- **The network edge is documented but not managed.** §3 records the UDM Pro's WAN, VLANs,
  port topology and adopted devices, read live from the device. None of it is reconciled by
  Ansible or Terraform, and no UniFi config export exists in git — so that section is a
  snapshot that drifts the moment someone touches the UniFi UI. Re-read it rather than trust
  it if the network behaves unexpectedly.
- **The EdgeSwitch behind `eth10` is not visible to anything.** It is not adopted into the
  UniFi controller, has no config record, and is reachable only through its own web UI.
  Thirty-three devices sit behind it.
- Home Assistant, Windows VMs, end-user devices and IoT are out of scope per
  `decisions.md` "Scope".
- Ceph cluster health and capacity utilisation are **not captured here** — the Ceph VMs were
  not reachable over SSH from the environment this document was written in. Get them from
  `microceph.ceph -s` / `ceph osd df` on a Ceph node.
- No rack, power, UPS, or physical-site information is recorded anywhere.
