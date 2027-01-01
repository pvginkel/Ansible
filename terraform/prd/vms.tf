locals {
  # Workload-class → CPU core range for VMs hosted on `pve`. Single source
  # of truth; the module call site below resolves each VM's affinity from
  # this map keyed on its `workload_class`. `pve1`/`pve2` are not
  # core-zoned, so VMs there pass `cpu_affinity = null`. See decisions.md
  # "Proxmox VM CPU affinity".
  workload_affinity_cores = {
    interactive = "0-11"
    background  = "12-19"
  }

  # Per-VM base config. `network_devices` is deliberately not here — it
  # is the single source of truth in each VM's Ansible host_var
  # (inventories/prd/host_vars/<name>.yml), merged in by the `vms` local
  # below. See AnsibleSpecs slice network-devices-host-vars-sot.
  vms_base = {
    srvk8s2 = {
      vm_id          = 911
      pve_node       = "pve1"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "microk8s node 2 of 3. OS managed by Ansible (k8s_prd group)."
      tags           = ["ansible-managed", "terraform", "k8s"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 3
      cpu_sockets = 1
      memory_mb   = 16 * 1024

      managed_disks = [
        { interface = "scsi0", size = 20 },
        { interface = "scsi1", size = 80 },
        { interface = "scsi2", size = 40 },
      ]

      # NICs: inventories/prd/host_vars/srvk8s2.yml
    }

    srvk8s3 = {
      vm_id          = 912
      pve_node       = "pve2"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "microk8s node 3 of 3. OS managed by Ansible (k8s_prd group)."
      tags           = ["ansible-managed", "terraform", "k8s"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 3
      cpu_sockets = 1
      memory_mb   = 16 * 1024

      managed_disks = [
        { interface = "scsi0", size = 20 },
        { interface = "scsi1", size = 80 },
        { interface = "scsi2", size = 40 },
      ]

      # NICs: inventories/prd/host_vars/srvk8s3.yml
    }

    srvk8s4 = {
      vm_id    = 916
      pve_node = "pve"
      # P-cores (interactive pool 0-11): this is the homelab's
      # high-performance node — it takes over the `performance: high`
      # role from srvk8s1 and hosts the KubeCoder controller + env pods.
      workload_class = "interactive"
      from_scratch   = true
      # Still DHCP on the vmbr0 primary (no static_ip): the dnsmasq
      # reservation registers srvk8s4.home. It belongs static like
      # srvk8s1/2/3; every prd k8s node is bring-up tier, whether or
      # not it hosts bring-up pods, and on 2026-09-25 srvk8s4 stayed off
      # the LAN for 2h45m while the in-cluster DHCP was down. Moving it
      # needs a worker re-join (host_vars/srvk8s4.yml).
      description = "microk8s worker node — KubeCoder high-performance node, carries zpool5. Worker-only: outside the dqlite control-plane quorum. OS managed by Ansible (k8s_prd group)."
      tags        = ["ansible-managed", "terraform", "k8s"]
      bios        = "ovmf"
      machine     = "q35"

      cpu_cores   = 8
      cpu_sockets = 1
      memory_mb   = 32 * 1024

      managed_disks = [
        { interface = "scsi0", size = 20 },
        { interface = "scsi1", size = 80 },
        # Backs zpool5, KubeCoder's env storage (host_vars/srvk8s4.yml).
        # Grown 140 -> 240 on 2026-11-15 with the room that moving the
        # quiet VMs to local-lvm-ssd freed on local-lvm. The pool grows
        # in the guest by hand (docs/runbooks/disk-resize.md).
        { interface = "scsi2", size = 240 },
      ]

      # NICs: inventories/prd/host_vars/srvk8s4.yml
    }

    srvk8sdev = {
      vm_id          = 919
      pve_node       = "pve"
      workload_class = "background"
      from_scratch   = true
      # Dev canary for the next Ubuntu LTS. The `testing` image
      # channel maps to resolute (26.04); other from-scratch VMs
      # default to `stable` (noble / 24.04). See main.tf
      # `os_image_channels`.
      image_channel = "testing"
      description   = "microk8s dev single-node cluster (k8s_dev group). HelmCharts iteration target."
      tags          = ["ansible-managed", "terraform", "k8s"]
      bios          = "ovmf"
      machine       = "q35"

      # Off unless someone starts it by hand to iterate on it: nothing
      # depends on it being up. Terraform ignores `started`, so this only
      # decides whether it comes back with pve.
      on_boot = false

      cpu_cores   = 4
      cpu_sockets = 1
      # 8 GiB (cut from 12 on 2026-09-10): shares the box with the
      # microk8s control plane + dev workloads AND a co-located
      # single-node microceph (group_vars/ceph_dev.yml). Tuned tight —
      # dev carries no persistent load.
      memory_mb = 8 * 1024

      # On local-lvm-ssd, pve's SATA SSD: an idle dev VM doesn't need
      # the NVMe, which goes to the latency-sensitive guests. The EFI
      # and cloud-init volumes stay on local-lvm.
      managed_disks = [
        { interface = "scsi0", size = 60, datastore_id = "local-lvm-ssd" },
        # Raw OSD disk for the co-located microceph. Deliberately absent
        # from managed_filesystems_volumes so it stays unformatted for
        # BlueStore; the microceph role resolves it by this scsi index.
        { interface = "scsi1", size = 20, datastore_id = "local-lvm-ssd" },
        # Backs the empty ZFS pool zpool1 (mounted /zpool1). Created by
        # the zfs role from `zfs_pools` in host_vars, not by
        # managed_filesystems. Virtual disk on local-lvm-ssd, so a dev VM
        # rebuild reformats it and the role recreates the pool (no
        # import) — contrast srvk8s1's passthrough zpool2.
        { interface = "scsi2", size = 20, datastore_id = "local-lvm-ssd" },
      ]

      # NICs: inventories/prd/host_vars/srvk8sdev.yml
    }

    srviac = {
      vm_id          = 920
      pve_node       = "pve"
      workload_class = "background"
      from_scratch   = true
      # Static: the break-glass runner must hold its address while the
      # in-cluster DHCP is down. decisions.md "MAC addressing".
      static_ip   = true
      description = "IaC orchestrator VM — runs Terraform + Ansible against the homelab. Phase 1 (iac-agent). OS managed by Ansible (iac_agent group)."
      tags        = ["ansible-managed", "terraform", "iac"]
      bios        = "ovmf"
      machine     = "q35"

      cpu_cores   = 2
      cpu_sockets = 1
      memory_mb   = 3 * 1024

      managed_disks = [
        { interface = "scsi0", size = 32 },
      ]

      # NICs: inventories/prd/host_vars/srviac.yml
    }

    srvk3stest = {
      vm_id          = 921
      pve_node       = "pve"
      workload_class = "background"
      from_scratch   = true
      # DHCP on vmbr0 by the dnsmasq reservation, but not its DNS: the
      # host_var's nameservers reach the first boot through cloud-init.
      description = "Test VM — Jenkins agent on which KubeCoder's own install documentation is run on a clean k3s. OS managed by Ansible (jenkins_agent group); k3s and what runs on it are not. Rebuild: docs/runbooks/test-vm.md."
      tags        = ["ansible-managed", "terraform", "jenkins"]
      bios        = "ovmf"
      machine     = "q35"

      cpu_cores   = 4
      cpu_sockets = 1
      memory_mb   = 6 * 1024

      # On local-lvm-ssd like srvk8sdev's: nothing here needs the NVMe.
      managed_disks = [
        { interface = "scsi0", size = 40, datastore_id = "local-lvm-ssd" },
      ]

      # NICs: inventories/prd/host_vars/srvk3stest.yml
    }

    srvk8s1 = {
      vm_id          = 910
      pve_node       = "pve"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "microk8s node 1 of 3 (carries zpool2 via NVMe passthrough). OS managed by Ansible (k8s_prd group)."
      tags           = ["ansible-managed", "terraform", "k8s"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 8
      cpu_sockets = 1
      # 24 GiB (up from 16 on 2026-12-05): srvk8s1 is the Jenkins node and
      # the trio's overflow, and the only one of the three that can grow —
      # pve1/pve2 are full 32 GB boards. PilotApp's validation agent asks
      # ~6.3 GiB, more than was left. pve is at its 128 GB board ceiling:
      # with this and srvk3stest, starting both wrkmariska and srvk8sdev
      # leaves it ~1.5 GiB, with its swap full. The operator shuts
      # srvk3stest down before starting wrkmariska.
      memory_mb = 24 * 1024

      managed_disks = [
        { interface = "scsi0", size = 20 },
        { interface = "scsi1", size = 80 },
      ]

      # NVMe backs zpool2 (decisions.md "k8s node capability labels");
      # imported into the rebuilt VM at scsi2 in the same TF apply, then
      # `zpool import zpool2` runs from `rebuild-k8s.yml`.
      passthrough_disks = [
        { interface = "scsi2", path_in_datastore = "/dev/disk/by-id/nvme-Samsung_SSD_980_500GB_S64DNX0RC21332X" },
      ]

      # NICs: inventories/prd/host_vars/srvk8s1.yml
    }

    srvceph1 = {
      vm_id          = 113
      pve_node       = "pve1"
      workload_class = "background"
      description    = "microceph node 1 of 3. OS managed by Ansible (ceph_prd group)."
      tags           = ["ansible-managed", "terraform", "ceph"]
      smbios_uuid    = "4941d812-2dae-4b15-8ba5-9455ca853e52"
      bios           = "ovmf"
      static_ip      = true

      cpu_cores   = 1
      cpu_sockets = 3
      memory_mb   = 10 * 1024

      managed_disks = [
        { interface = "scsi0", size = 32 },
        { interface = "scsi1", size = 100 },
      ]

      passthrough_disks = [
        {
          interface         = "scsi2"
          path_in_datastore = "/dev/disk/by-id/ata-Samsung_SSD_870_EVO_2TB_S754NS0X128906Y"
          # writeback: host RAM absorbs BlueStore commits. The volatile
          # window (host crash loses un-flushed writes) is covered by the
          # size=3 replication across the three PVE hosts. Do NOT copy this
          # to a single-disk ZFS vdev.
          cache = "writeback"
        },
      ]

      # NICs: inventories/prd/host_vars/srvceph1.yml
    }

    srvceph2 = {
      vm_id          = 114
      pve_node       = "pve2"
      workload_class = "background"
      description    = "microceph node 2 of 3. OS managed by Ansible (ceph_prd group)."
      tags           = ["ansible-managed", "terraform", "ceph"]
      smbios_uuid    = "8fa7841f-a1d5-4347-85f7-c3c725e3e721"
      bios           = "ovmf"
      static_ip      = true

      cpu_cores   = 1
      cpu_sockets = 3
      memory_mb   = 10 * 1024

      managed_disks = [
        { interface = "scsi0", size = 32 },
        { interface = "scsi1", size = 100 },
      ]

      passthrough_disks = [
        {
          interface         = "scsi2"
          path_in_datastore = "/dev/disk/by-id/ata-Samsung_SSD_870_EVO_2TB_S754NS0X128908E"
          cache             = "writeback" # see srvceph1
        },
      ]

      # NICs: inventories/prd/host_vars/srvceph2.yml
    }

    srvceph3 = {
      vm_id          = 115
      pve_node       = "pve"
      workload_class = "background"
      description    = "microceph node 3 of 3. OS managed by Ansible (ceph_prd group)."
      tags           = ["ansible-managed", "terraform", "ceph"]
      smbios_uuid    = "bc789ae7-120d-4722-b854-56202ff2fb74"
      bios           = "ovmf"
      static_ip      = true

      cpu_cores   = 1
      cpu_sockets = 3
      memory_mb   = 10 * 1024

      managed_disks = [
        { interface = "scsi0", size = 32 },
        { interface = "scsi1", size = 100 },
      ]

      passthrough_disks = [
        {
          interface         = "scsi2"
          path_in_datastore = "/dev/disk/by-id/ata-Samsung_SSD_870_EVO_2TB_S754NS0X128911L"
          cache             = "writeback" # see srvceph1
        },
      ]

      # NICs: inventories/prd/host_vars/srvceph3.yml
    }

    # OpenBao 3-node Raft cluster (Phase 2). One srvvault per PVE host
    # so a host loss takes one node. Static IPs because srvvaultN are
    # bootstrap-critical and must serve before the dnsmasq pod is
    # reachable (`decisions.md` "Bootstrap-critical hosts do not
    # resolve through the dnsmasq pod"). Raft data and the static seal
    # key both live on the rootfs — no passthrough or data disk.
    srvvault1 = {
      vm_id          = 913
      pve_node       = "pve"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "OpenBao node 1 of 3. OS managed by Ansible (openbao group)."
      tags           = ["ansible-managed", "terraform", "openbao"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 2
      cpu_sockets = 1
      memory_mb   = 1024

      managed_disks = [
        { interface = "scsi0", size = 24 },
      ]

      # `pve` declares pve_node_backup_datastore so its VMs land in
      # the cluster vzdump job by default. srvvault1 must opt out:
      # `decisions.md` "OpenBao backup / DR" forbids a PVE backup that
      # would co-locate the static seal key with the Raft data on the
      # same artefact. srvvault2/3 are on pve1/pve2 (no backup
      # datastore) and leave this default.
      exclude_from_backup = true

      # NICs: inventories/prd/host_vars/srvvault1.yml
    }

    srvvault2 = {
      vm_id          = 914
      pve_node       = "pve1"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "OpenBao node 2 of 3. OS managed by Ansible (openbao group)."
      tags           = ["ansible-managed", "terraform", "openbao"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 2
      cpu_sockets = 1
      memory_mb   = 1024

      managed_disks = [
        { interface = "scsi0", size = 24 },
      ]

      # NICs: inventories/prd/host_vars/srvvault2.yml
    }

    srvvault3 = {
      vm_id          = 915
      pve_node       = "pve2"
      workload_class = "background"
      from_scratch   = true
      static_ip      = true
      description    = "OpenBao node 3 of 3. OS managed by Ansible (openbao group)."
      tags           = ["ansible-managed", "terraform", "openbao"]
      bios           = "ovmf"
      machine        = "q35"

      cpu_cores   = 2
      cpu_sockets = 1
      memory_mb   = 1024

      managed_disks = [
        { interface = "scsi0", size = 24 },
      ]

      # NICs: inventories/prd/host_vars/srvvault3.yml
    }
  }
}

locals {
  # Merge each VM's network_devices in from its Ansible host_var, so
  # module.vm and the cloud-init render keep seeing
  # each.value.network_devices unchanged. A missing host_var file or a
  # missing network_devices key fails `terraform plan` loudly —
  # intended: a TF-managed VM must have its host_var first.
  vms = {
    for name, vm in local.vms_base :
    name => merge(vm, {
      network_devices = yamldecode(
        file("${path.module}/../../ansible/inventories/prd/host_vars/${name}.yml")
      ).network_devices
    })
  }
}
