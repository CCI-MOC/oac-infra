# What the compliant builds need

> **Compliant builds only.** This covers a compliant hub or cluster: FIPS,
> root disks encrypted over Tang, storage over TLS only, node hardening, and
> the compliance stack with its scans and `verify.sh`. It does not cover a
> standard hub or cluster. Following these steps turns the compliance parts
> on.

For [BUILD-CHECKLIST.md](BUILD-CHECKLIST.md) and
[BUILD-WITH-AUTOMATION.md](BUILD-WITH-AUTOMATION.md).

- Part 1: what a person doing a build needs.
- Part 2: what the builds depend on in this directory.
- Part 3: what is tied to one machine or person.
- Part 4: what is still open.

Facts were read from the repos and the build host on 2026-12-18. Where it says
"proposal", it is a suggestion, not a decision.

## 1. What a builder needs

### Access

- [ ] GitHub: read access to `oac-apps`, `oac-infra` and `ansible-switches`,
  enough to open a PR. The people who approve need push access.
- [ ] Commit messages: `oac-apps` runs commitlint, so every commit needs a
  body. CI enforces a 60-character subject and 75-column body lines.
  `CONTRIBUTING.md` asks you to write your own messages and PR text, and to
  run `pre-commit install -t pre-commit -t commit-msg`.
- [ ] AWS SSO profile that can read and write the hub's Secrets Manager
  entries (`SM` in the checklist).
- [ ] AWS SSO profile for the cluster operator role (`CO`, used by
  `setup-oidc.sh`).
- [ ] AWS SSO profile that `build.sh` uses on the build host.
- [ ] Secrets Manager entries the build uses:
  - `hub-images/pull-secret`
  - `cluster/<hub>/sshkey` (`publicKey` and `privateKey`; ECDSA or RSA, not
    Ed25519, because of FIPS)
  - `cluster/<hub>/kubeadmin`
- [ ] BMC passwords. Today they are in a file (`BMCPW`): one `label: password`
  line per BMC network. Never print or commit it. They should move to Secrets
  Manager (Part 4).
- [ ] SSH to the FIPS build host (`BUILD_HOST`) with agent forwarding.
  - Get access with a PR to `oac-infra` adding your keys under
    `people/<you>/ssh-keys` and `wireguard-keys` (`README.access.md`).
  - The login list is `builder/operators`, applied by
    `builder/sync-accounts.sh`.
  - Internal addresses are reached over the MOC WireGuard VPN.
- [ ] The boot server (`BOOT_URL`), reachable only through the build host.
  `build.sh` copies the ISO to its `/srv/boot` (group-writable by `wheel`),
  and the BMCs pull ISOs from there. It is the "bastion".
- [ ] A network path to every BMC network, the nodes and the hub APIs.
- [ ] A Red Hat pull secret whose account has the ACM and ACS entitlements,
  not only OpenShift's (runbook 4.11).
- [ ] Who to ask for the requests no tool makes: DNS and AWS roles (moc-aws),
  Keycloak clients (moc-keycloak), a FlashBlade realm (everpure-moc), switch
  ports (ansible-switches). The list is in runbook section 2.

### Software on the machine running the build

- [ ] `oc`, `jq`, `helm`, `aws` (v2, with SSO), `curl`, `openssl`.
- [ ] `python3` with `PyYAML` (`check-node-lists.py`,
  `render-lvms-disk-mc.py`) and `Jinja2` (`render-lvms-disk-mc.py`).
- [ ] `ssh`, `scp`, and `dig` for the runbook's DNS checks.
- [ ] In the node's live environment: `coreos-installer`, `lsblk`, `wipefs`
  and `blkdiscard`. Not checked: whether each is in the image's package list.

### Software on the build host

From `hub-images/build.sh` and `hub-images/builder/Containerfile`.

- [ ] On the host:
  - FIPS mode on (`/proc/sys/crypto/fips_enabled` is 1, or the script
    refuses)
  - `podman` on a subscribed RHEL 9 system (the image build runs `dnf`
    against the full RHEL repos)
  - the AWS CLI with an SSO session
  - `rsync`, `ssh` (to copy the ISO, using your forwarded agent), `mktemp`
  - network to `mirror.openshift.com`, `quay.io`,
    `registry.access.redhat.com`, Secrets Manager and the boot server
- [ ] Inside the builder image, not on the host: `openshift-install-fips` and
  `oc` (at the release in `builder/release`), `ansible-core`,
  `ansible.utils` 5.1.2, `netaddr`, `nmstate`, `jq`, `openssl`, `rsync`,
  `boto3`.
- [ ] Not covered by `build.sh`: `openshift-install agent wait-for
  install-complete` (step 13 of STEPS-HUB-BUILD.md). The build host has no
  `openshift-install`, `oc`, `ansible-playbook` or `nmstatectl` of its own, so
  run it from the builder image, `localhost/hub-image-builder:4.22.22`.
- [ ] The checkout is `~/oac-infra` (`/home/builder/oac-infra` for the
  `builder` account), at the 2026-12-15 commit and behind main. Pull before a
  build.

### Repos, checked out side by side

- [ ] `$OAT/oac-apps` and `$OAT/oac-infra`. The scripts and tests are in
  `oac-infra` under `compliance/`. "Set up once" in the checklist sets `OAT`.

### Information needed before a build

- [ ] Each node's BMC address and serial, install-disk and LVM-disk WWNs,
  switch ports and MAC. Today this is the hardware table in the docs and
  `vars.yml`; `check-node-lists.py` checks the three lists agree.
- [ ] The published wipe ISO on the boot server, and a fresh discovery ISO per
  hub (its download URL carries a token).

## 2. What the builds depend on

| What | Files | Calls | Note |
|---|---|---|---|
| Node and BMC tools | `oac-infra/scripts/`: `bmc-node.sh`, `approve-node-csrs.sh`, `retire-workers.sh`; `oac-apps/compliance/tools/aide-reinit.sh` | `oc`, `jq`, `curl` | Self-contained |
| List check | `oac-infra/scripts/check-node-lists.py` | reads oac-infra and oac-apps | `--infra` and `--apps` are required; the build docs pass the paths |
| Acceptance checks | `oac-apps/compliance/tests/verify.sh`, `oac-infra/scripts/hub-preflight.sh` | `oac-apps/compliance/lib/` (`tls-probe.py`, `gpu-claims.py`), `oac-apps/scripts/vms/` | `verify.sh` finds `lib/` and the lists through `VERIFY_LIB_DIR` and `VERIFY_DATA_DIR`; the defaults match this layout |
| Accepted-exception lists | `oac-apps/compliance/tests/*-accepted.txt`, `baseline-*.txt` | read by `verify.sh` | Evidence, not code: they record what is "known and accepted" |
| The procedure | `oac-infra/compliance/docs/`: `HUB-AND-CLUSTER-RUNBOOK.md`, `BUILD.md`, `RUNBOOK-AUTOMATION.md` | none | Some runbook links point at documents not included; they are plain text |

Already in CCI-MOC, so nothing to move:

- `oac-infra`: `hub-images/` (including `build.sh` and
  `render-lvms-disk-mc.py`), `wipe/`, `infra/update-agents.yaml`
- `oac-apps`: `bootstrap/` (`setup-gitops.sh`, `setup-oidc.sh`,
  `setup-acs.sh`, `verify-compliance-hub.sh`) and `scripts/`
  (`pause-app-sync.sh`, `resume-app-sync.sh`)

### Where things may move later

Everything starts in `oac-infra` under `compliance/`. These are candidates for
`oac-apps`, as a suggestion:

| Candidate | Why |
|---|---|
| `aide-reinit.sh` | AIDE is an `oac-apps` compliance component |
| The procedure documents | `oac-apps` already has `docs/hub-cluster-deployment.md` and `workload-cluster-deployment.md`; merge the runbook with them, not beside them |
| `verify.sh` and its siblings | The AI UAT harness (CCI-MOC/ai-uat-harness) is meant to replace `verify.sh`, and every check fix goes to both until then. Move it only if the harness is not ready first |

## 3. Tied to one machine or person

- [ ] `verify.sh` has a comment pointing at `~/kubeadmin-<name>`.
- [ ] The three build documents hold no addresses: the build host, boot server
  and BMC networks are variables or placeholders. The runbook and plans still
  name some. They are MOC-internal, so check whether the target repo should
  carry them. `oac-apps` `docs/` has `firewall-rules.md` and
  `hardware-inventory-and-configuration.md` as precedent.
- [ ] A pattern search of the build documents, runbook, `scripts/`,
  `verify.sh` and `hub-preflight.sh` for passwords, tokens and keys found
  nothing on 2026-12-18. It is not a review: have someone read them before
  they go in a shared repo.

## 4. To decide

1. **Where the procedure documents end up.** They start in `oac-infra`.
   `oac-apps` `docs/` has `hub-cluster-deployment.md` and
   `workload-cluster-deployment.md`, which are out of date and overlap:
   replace them, or keep both with one pointing at the other.
2. **BMC passwords.** Move them from the `BMCPW` file to Secrets Manager. Until
   then, who holds the file, and how a new builder gets it and the AWS roles.
3. **`verify.sh` or the harness.** Move `verify.sh` with its siblings, wait
   for the harness, or both.
4. **Review.** The runbook is about 2,300 lines. Split a PR by section, or by
   hub, cluster and worker.
5. **Whether to wait** for the three steps nobody has run for real
   (`setup-acs.sh`, `update-agents.yaml`, `render-lvms-disk-mc.py --apply`)
   before presenting the documents as verified.
