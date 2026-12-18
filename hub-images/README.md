# Hub Cluster Image Building

Ansible playbook and role for generating OpenShift agent-based installer boot media (ISO or PXE) for OAC hub clusters.

## Prerequisites

- `openshift-install` (or `openshift-install-fips`) binary in your `$PATH`
- `ansible` with `ansible.utils` collection (for `ipaddr` filter)
- SSH keypair in `credentials/<cluster-name>/`
- Pull secret in `group_vars/<cluster-name>/secrets.yml`

## Adding a worker to a running hub

Adding a worker to `group_vars/<hub>/vars.yml` does not change the cluster:
its LVM disk stays blank until `98-worker-lvms-disk` is rendered and applied
again. `KUBECONFIG=<hub> ./render-lvms-disk-mc.py <hub>` shows the diff
against the live MachineConfig, and `--apply` applies it. Applying reboots
every worker, one at a time.

## On the FIPS build host (FIPS hubs)

FIPS clusters' boot media can only be made on a host in FIPS mode:
`openshift-install-fips` refuses otherwise. The FIPS build host does it in
one command:

```bash
ssh -A <you>@10.2.0.99                                # -A matters; see below
aws sso login --use-device-code --profile <profile>   # your own session; the host stores no AWS keys
AWS_PROFILE=<profile> ./build.sh compliant-dev-infra
```

**Connect with `ssh -A`.** The last step rsyncs the ISO from the build host to
the bastion, which is a second hop outward, authenticated as you. Operator
accounts here hold an `authorized_keys` and no private key, by design, so
without a forwarded agent the build runs all the way through and then fails on
the upload, which reads as a build failure rather than an SSH one. The bastion
already has the accounts: anyone in `builder/operators` should be in `wheel`
there too, because `/srv/boot` is group-writable by `wheel`.

`sudo -iu builder` would also get the ISO across, since that account has a
dedicated key for exactly this hop. Prefer `-A`: `build.sh` fetches the pull
secret and the hub's SSH key under *your* AWS SSO session, and running as
`builder` would put those fetches under a shared identity instead. Use
`NO_UPLOAD=1` and move the ISO yourself if you have no agent to forward.

It checks the host is in FIPS mode, runs the playbook in a pinned toolchain
image (`builder/`, built on first use for the release in `builder/release`),
fetches the pull secret and the hub's SSH public key from Secrets Manager for
the run only, stores the kubeconfig as `cluster/<name>/kubeadmin`, and copies
the ISO to the bastion's `/srv/boot/<name>-agent.x86_64.iso`. See the comments
in `build.sh` for its settings.

A test run, which changes nothing outside the build host:

```bash
NO_STORE=1 NO_UPLOAD=1 AWS_PROFILE=<profile> ./build.sh compliant-dev-infra
```

Without `NO_STORE=1`, a run replaces the hub's `cluster/<name>/kubeadmin`
with the new, not-yet-installed cluster's kubeconfig; without `NO_UPLOAD=1`,
it replaces the ISO on the bastion.

- **The host:** RHEL 9 installed in FIPS mode from `builder/fips-builder.ks`,
  rendered by `builder/render-ks.sh` with the registration from Secrets
  Manager `hub-images/rhsm` and the keys for the `builder` account.
  It does not depend on any OpenShift cluster, so it can rebuild a hub when
  none is running.
- **Who can log in:** `builder/operators`, one username per line, with the
  keys read from `people/<name>/ssh-keys/`. The access list is reviewable
  here rather than being whatever was passed on the command line the day the
  host was installed. Accounts are in `wheel` with a locked password, so
  key-only login and passwordless sudo - a locked password makes sudo
  unusable otherwise. FIPS rejects Ed25519, so those key lines are skipped
  with a warning; a person with no ECDSA or RSA key is an error rather than
  a login nobody can use.

  `operators` is read at install time by the kickstart, so adding a name does
  nothing to a host already running. For that:

  ```bash
  ./builder/sync-accounts.sh            # show what it would do
  ./builder/sync-accounts.sh --apply    # do it
  ```

  It creates and updates and never deletes: an account in `wheel` that is not
  listed is reported for you to remove deliberately, so a typo cannot lock
  anybody out. It also installs `/etc/sudoers.d/wheel-nopasswd`, the same
  file the kickstart writes, because the accounts have locked passwords and
  without it a member of `wheel` falls through to the stock
  `%wheel ALL=(ALL) ALL` and sudo asks for a password nobody has. The file is
  checked with `visudo` before it is moved into place.

  `/etc/sudoers.d/builder` is left alone on a host installed before this: it
  is redundant once the wheel file is there, and removing a sudoers file by
  script on a host whose passwords are all locked is not worth the risk.
- **A new OpenShift release:** change `builder/release`; the next run builds
  the image for it.
- **Secrets Manager:** `hub-images/pull-secret` (the pull secret) and
  `cluster/<name>/sshkey` (JSON with `publicKey` and `privateKey`; ECDSA or RSA,
  as FIPS rejects Ed25519).

Without FIPS, or by hand, use the playbook directly:

## Usage

```bash
ansible-playbook -i inventory.yml create_agent_install_media.yaml \
  -e cluster_name=oac-dev-infra
```

To generate PXE boot files instead of an ISO:

```bash
ansible-playbook -i inventory.yml create_agent_install_media.yaml \
  -e cluster_name=oac-dev-infra -e boot_method=pxe
```

## Output

Generated artifacts are written to `output/<cluster-name>/`:

- `work/` - working directory with generated ISO/PXE files and kubeconfig
- `backup/` - backup of manifests before ISO generation consumes them
- `rendered_manifests/` - copy of rendered templates for inspection

## Adding a new cluster

1. Add the cluster to `inventory.yml`
2. Create `group_vars/<cluster-name>/vars.yml` with cluster-specific variables (see `group_vars/examples/vars.yaml.example`)
3. Create `group_vars/<cluster-name>/secrets.yml` (see `group_vars/examples/secrets.yaml.example`)
4. Place SSH keys and pull secret in `credentials/<cluster-name>/`; this directory will be gitignore'd
