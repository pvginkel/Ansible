locals {
  # From-scratch VMs (i.e. those marked `from_scratch = true` in
  # vms.tf) build off a downloaded Ubuntu cloud image, render their
  # own cloud-init snippet, and ship a per-VM SSH host keypair into
  # tfstate. Adopted VMs (everything else, today: cephs and the
  # not-yet-rebuilt k8s nodes) are imported into state and need none
  # of this scaffolding. The split is per-VM, not per-environment —
  # phase 4b rebuilds the k8s nodes one at a time, each flipping
  # individually from adopted to from-scratch.
  vms_from_scratch = { for name, vm in local.vms : name => vm if try(vm.from_scratch, false) }

  # The same ansible.pub the bootstrap role drops on every managed
  # host. cloud-init authorises it on the ansible user so the role
  # apply that follows the rebuild can connect.
  ansible_ssh_public_key = trimspace(file("${path.module}/../../ansible/roles/bootstrap/files/ansible.pub"))

  # OS image channels. Promote a release by moving its entry from
  # `testing` to `stable`. VMs default to `stable`; a VM opts into
  # `testing` per-VM via `image_channel = "testing"` in vms.tf —
  # srvk8sdev is the live canary slot.
  os_image_channels = {
    stable = {
      url       = "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"
      file_name = "noble-server-cloudimg-amd64.img"
    }
    testing = {
      url       = "https://cloud-images.ubuntu.com/resolute/current/resolute-server-cloudimg-amd64.img"
      file_name = "resolute-server-cloudimg-amd64.img"
    }
  }

  # (pve_node, channel) tuples actually needed by from-scratch VMs.
  # A channel's image lands on a node only if at least one from-scratch
  # VM on that node selects it; adopted-only nodes need no download.
  from_scratch_image_keys = toset([
    for vm in local.vms_from_scratch :
    "${vm.pve_node}:${try(vm.image_channel, "stable")}"
  ])
}

resource "proxmox_download_file" "ubuntu_cloud_image" {
  for_each = local.from_scratch_image_keys

  content_type = "iso"
  datastore_id = "local"
  node_name    = split(":", each.key)[0]
  url          = local.os_image_channels[split(":", each.key)[1]].url
  file_name    = local.os_image_channels[split(":", each.key)[1]].file_name
  overwrite    = false
  # Scratch's TF can land the same image on a shared PVE node before
  # this state's first apply. Adopt the existing file instead of
  # erroring; the two states reference the same physical artifact.
  overwrite_unmanaged = true
}

# State re-key from the pre-channel shape (for_each over pve_nodes)
# to the post-channel shape (for_each over node:channel tuples).
# All existing from-scratch VMs default to `stable`, so the three
# live keys map cleanly onto their :stable variants. Safe to delete
# these blocks once the first post-refactor apply has run.
moved {
  from = proxmox_download_file.ubuntu_cloud_image["pve"]
  to   = proxmox_download_file.ubuntu_cloud_image["pve:stable"]
}
moved {
  from = proxmox_download_file.ubuntu_cloud_image["pve1"]
  to   = proxmox_download_file.ubuntu_cloud_image["pve1:stable"]
}
moved {
  from = proxmox_download_file.ubuntu_cloud_image["pve2"]
  to   = proxmox_download_file.ubuntu_cloud_image["pve2:stable"]
}

# Per-VM SSH host key. Generated once, persists in tfstate, and
# embedded into cloud-init so the VM boots with a deterministic
# identity. A rebuild without `terraform taint` keeps the same key.
#
# Host-key *verification* no longer rides on this: each VM is signed an
# SSH host certificate by the homelab CA (the ssh_host_cert Ansible
# role), trusted fleet-wide via one committed `@cert-authority` line.
# The `host_pubkeys` output (outputs.tf) is all that leaves Terraform —
# it seeds only the single pre-certificate bootstrap connection. See
# AnsibleSpecs slices/ssh-host-ca.md.
resource "tls_private_key" "host_ed25519" {
  for_each  = local.vms_from_scratch
  algorithm = "ED25519"
}


# The cloud-init snippet rendered per from-scratch VM.
#
# Scope (cloud-init is first-boot only): create the ansible user with its
# pinned pubkey, install the per-VM ed25519 host keypair, install + start
# qemu-guest-agent (the bpg provider blocks `terraform apply` on the agent
# reporting an IP back, so it has to be present and running on first boot
# before the baseline role runs), and — for hosts that declare static
# addresses on any NIC — write `/etc/netplan/50-cloud-init.yaml` over
# cloud-init's auto-generated DHCP file before the final boot's apply.
# An all-DHCP host keeps that generated file; where it declares
# nameservers, a systemd-networkd drop-in puts them over it.
#
# k8s_prd + Ceph nodes are bring-up tier (they host the registry + dnsmasq
# pods themselves), so they cannot use cluster-DHCP — circular dependency
# at cold boot. Static IPs and external nameservers come from vms.tf. See
# decisions.md "Ceph nodes and prd k8s nodes are static infrastructure".
#
# After first boot, Ansible owns drift detection on these surfaces. The
# `managed-vm` module pins `lifecycle.ignore_changes` on
# `initialization[0].user_data_file_id` on the VM resource so a template
# edit re-renders this snippet but does not recreate the VM; the
# baseline role's task "Render /etc/netplan/50-cloud-init.yaml from
# network_devices" re-asserts the netplan from that host_var.
# To pick up a snippet change on first boot, rebuild the VM: destroy it on
# Proxmox (`qm destroy`), then apply.
resource "proxmox_virtual_environment_file" "cloud_init" {
  for_each     = local.vms_from_scratch
  content_type = "snippets"
  datastore_id = "local"
  node_name    = each.value.pve_node

  source_raw {
    data = templatefile("${path.module}/cloud-init.yaml.tftpl", {
      vm_name                = each.key
      ansible_ssh_public_key = local.ansible_ssh_public_key
      # Indented so the template's `|` block reads it as a single literal scalar.
      host_ed25519_private = indent(6, tls_private_key.host_ed25519[each.key].private_key_openssh)
      host_ed25519_public  = trimspace(tls_private_key.host_ed25519[each.key].public_key_openssh)
      # All NICs in declaration order; netplan keys are synthetic ("nic0",
      # "nic1", ...) since match-by-MAC is what selects the kernel device.
      # NICs without `addresses` render as `dhcp4: true; dhcp6: true`,
      # NICs with `addresses` render as static. Hybrid (some-DHCP, some-
      # static) is supported — srvk8sdev is the live case (vmbr0 dynamic
      # via dnsmasq, vmbr1 hand-curated on the 10 Gb backplane).
      nics = [
        for i, n in each.value.network_devices : {
          id          = "nic${i}"
          mac_address = n.mac_address
          addresses   = try(n.addresses, [])
          gateway     = try(n.gateway, null)
          accept_ra   = try(n.accept_ra, true)
          nameservers = try(n.nameservers, [])
          search      = try(n.search, [])
        }
      ]
      # Skip the netplan write entirely when no NIC declares addresses
      # (all-DHCP hosts; cloud-init's auto-generated netplan handles them
      # via the dnsmasq reservation).
      has_static_nic = length([for n in each.value.network_devices : n if length(try(n.addresses, [])) > 0]) > 0
      # The resolvers an all-DHCP host declares on its reservation NIC, in
      # place of those the network hands it. Empty for a host with a static
      # NIC, whose netplan render carries those of its static NICs.
      dhcp_nameservers = anytrue([for n in each.value.network_devices : length(try(n.addresses, [])) > 0]) ? [] : try(each.value.network_devices[0].nameservers, [])
    })
    file_name = "${each.key}-user-data.yaml"
  }
}

module "vm" {
  source   = "../modules/managed-vm"
  for_each = local.vms

  name        = each.key
  vm_id       = each.value.vm_id
  pve_node    = each.value.pve_node
  description = each.value.description
  tags        = each.value.tags
  smbios_uuid = try(each.value.smbios_uuid, null)
  bios        = each.value.bios
  machine     = try(each.value.machine, null)

  cpu_cores          = each.value.cpu_cores
  cpu_sockets        = each.value.cpu_sockets
  cpu_affinity       = each.value.pve_node == "pve" ? local.workload_affinity_cores[each.value.workload_class] : null
  memory_mb          = each.value.memory_mb
  memory_floating_mb = try(each.value.memory_floating_mb, null)

  managed_disks     = each.value.managed_disks
  passthrough_disks = try(each.value.passthrough_disks, [])
  network_devices   = each.value.network_devices

  # Adopted VMs were created with a PVE-installer ide2 cdrom; from-
  # scratch builds boot off the cloud image and don't need it.
  include_cdrom_ide2 = !try(each.value.from_scratch, false)

  cloud_init = try(each.value.from_scratch, false) ? {
    image_file_id     = proxmox_download_file.ubuntu_cloud_image["${each.value.pve_node}:${try(each.value.image_channel, "stable")}"].id
    user_data_file_id = proxmox_virtual_environment_file.cloud_init[each.key].id
  } : null

  static_ip = try(each.value.static_ip, false)

  # Force backup=false on the root disk regardless of the PVE node's
  # backup datastore. Set true on srvvault1 (decisions.md "OpenBao
  # backup / DR"); default false leaves every other VM under the
  # node's normal backup policy.
  exclude_from_backup = try(each.value.exclude_from_backup, false)

  # Autostart on PVE boot. Default true; false only for srvk8sdev,
  # which is off unless someone is actively using it.
  on_boot = try(each.value.on_boot, true)
}
