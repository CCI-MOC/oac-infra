# Guide: the registry allowlist and the VM golden images

> **Compliant builds only.** This covers a compliant hub or cluster: FIPS,
> root disks encrypted over Tang, storage over TLS only, node hardening, and
> the compliance stack with its scans and `verify.sh`. It does not cover a
> standard hub or cluster.

Use this when:

- `verify.sh` fails T-32 on a hosted cluster.
- `openshift-samples` goes Degraded after the allowlist is narrowed.
- OpenShift Virtualization's golden-image importers never finish.

No automation, and no need for the other step documents. The read-only checks
(Steps 1 and 6, the T-32 run) were run on `se-prod-workload0` on 2026-12-21.
The values changes (Steps 2 to 4) and the DataVolume deletion (Step 7) have not
been run. Each step has **Where**, **Do** and **Done when**. Reasons are in
[HUB-AND-CLUSTER-RUNBOOK.md](HUB-AND-CLUSTER-RUNBOOK.md) (5.2 and the
troubleshooting table). This guide fits at runbook 6.5 (a cluster's values) and
6.6 (scan and verify); return to 6.6 when done.

## Quick fix: a cluster like se-prod-workload0

For a hosted cluster with a bare `quay.io` and `nvcr.io` in its allowlist, a
failing T-32, and stuck golden-image importers.

**1. One oac-apps PR, two files.**

- `hosted-clusters/se-prod-hub/values.yaml`,
  `imageConfig.registrySources.allowedRegistries`:
  - Replace `quay.io` with `quay.io/openshift-release-dev` and
    `quay.io/redhat-cop`.
  - Replace `nvcr.io` with `nvcr.io/nvidia`.
  - Leave the other entries and `allowedRegistriesForImport` alone.
  - Do not add `quay.io/containerdisks` yet (Step 8).
  - `se-staging-workload0` shares this file. Run Step 1 there first and add
    anything it runs.
- `values/se-prod-hub/se-prod-workload0/platform-hardening.yaml`: under
  `imageConfig:`, keep `enabled: false` and add
  `samplesRegistry: registry.redhat.io`. Do the same in
  `se-staging-workload0`'s file. compliant-dev-workload0's file is the model.

Nothing is needed in `image-fips-accepted.txt`: each entry above is a Red Hat
registry or already has a line.

**2. After it merges and syncs, check.**

```
oc get co openshift-samples                      # Available, not Degraded
cd $OAT/oac-apps/compliance/tests
HUB_KUBECONFIG=$HUB KUBECONFIG=$W0 ./verify.sh -t t32     # no FAIL
```

`docker.io/haproxy ... no running pod uses it` is a false alarm (Step 5).

**3. Unstick the golden images.** All six importers sit at `Init:0/1` because
their PVCs were created `Block`. Confirm the profile, then delete the
DataVolumes that are not `Succeeded`:

```
oc get storageprofile pure-fb-nfsv4 -o jsonpath='{.status.claimPropertySets}{"\n"}'   # Filesystem
NS=openshift-virtualization-os-images
for d in $(oc get dv -n $NS --no-headers | awk '$2!="Succeeded"{print $1}'); do oc delete dv $d -n $NS; done
oc get pvc -n $NS          # if one stays Terminating, delete its importer pod
```

**4. Expect.** rhel8, rhel9 and rhel10 reach `Succeeded`. Fedora and CentOS
stay in `ImagePullBackOff` until the team decides on `quay.io/containerdisks`
(Step 8). That is not a fault.

**5. Do not** put a bare `quay.io` back, add a bare registry to
`image-fips-accepted.txt`, or delete a `Succeeded` DataVolume.

## Symptoms

| You see | Cause | Go to |
|---|---|---|
| T-32 `FAIL quay.io is allowed but has no recorded FIPS decision` (or `nvcr.io`, `docker.io`, `ghcr.io`) | The allowlist names a whole registry | Part 1 |
| T-32 `WARN <registry> is allowed but no running pod uses it` | An unused entry (fine if it has a reason), or the false warning | Step 5 |
| `openshift-samples` Degraded after narrowing | `samplesRegistry` is empty | Step 3 |
| Importers at `Init:0/1` for days; event `FailedMapVolume ... MapBlockVolume failed` | The golden-image PVCs were made `Block` | Step 7 |
| `poller-fedora-image-cron-*` or `poller-centos-stream*` in `ImagePullBackOff` | `quay.io/containerdisks` is not allowed | Step 8 |

## What T-32 checks

T-32 reads the cluster's `allowedRegistries`. Each entry must be either:

- a Red Hat registry (no line needed): `registry.redhat.io`,
  `registry.access.redhat.com`, `registry.connect.redhat.com`,
  `quay.io/openshift-release-dev` or `quay.io/openshift`; or
- covered by a prefix line in `compliance/tests/image-fips-accepted.txt` in
  oac-apps. The line is the recorded decision for why the image is allowed on a
  FIPS cluster.

A bare `quay.io` or `nvcr.io` has no line and cannot have one: a decision about
"all of quay.io" is not a decision about any image.

## Rules

1. The allowlist names repositories, never a whole registry. Write
   `quay.io/openshift-release-dev`, `nvcr.io/nvidia`, `ghcr.io/cci-moc`, not
   `quay.io`, `nvcr.io`, `docker.io` or `ghcr.io`.
2. Every entry that is not a Red Hat registry has a line, with a reason, in
   `image-fips-accepted.txt`.
3. Do not widen the allowlist to make a check or an operator pass. Find the
   setting that needs it (Step 3 is the one case that looked like a reason).
4. Do not add a bare registry to `image-fips-accepted.txt`. It would pass T-32
   for every image on that registry.
5. Copy compliant-dev-infra's list, not se-prod-hub's.
   `hosted-clusters/se-prod-hub/values.yaml` still has a bare `quay.io` and
   `nvcr.io`.

## Part 1. Narrow the allowlist

### Step 1. List what runs from outside Red Hat

**Where:** your shell, on the cluster being fixed. Repeat on every cluster that
reads the same `hosted-clusters/<hub>/values.yaml` (se-prod-hub has
`se-prod-workload0` and `se-staging-workload0`).

**Do:**

```
export KUBECONFIG=<the cluster>
oc get pods -A -o jsonpath='{range .items[*]}{range .spec.containers[*]}{.image}{"\n"}{end}{range .spec.initContainers[*]}{.image}{"\n"}{end}{end}' \
 | grep -vE '^(registry\.redhat\.io|registry\.access\.redhat\.com|registry\.connect\.redhat\.com|quay\.io/openshift-release-dev|quay\.io/openshift/)' \
 | sed 's/[@:][^/]*$//' | sort | uniq -c | sort -rn
```

Pods that fail to pull are included, which is what you want: they show what the
allowlist blocks.

**Done when:** you have each repository and how many pods use it. On
`se-prod-workload0` (2026-12-21) it was `registry.k8s.io/sig-storage/*`,
`docker.io/portworx/*`, `docker.io/haproxy`, `ghcr.io/cci-moc/*`,
`quay.io/redhat-cop/patch-operator` and
`quay.io/containerdisks/{fedora,centos-stream}`. Nothing came from `nvcr.io`.

### Step 2. Write the list

**Where:** oac-apps, `hosted-clusters/<hub>/values.yaml`,
`imageConfig.registrySources.allowedRegistries`. Model it on
`hosted-clusters/compliant-dev-infra/values.yaml`, comments included.

**Do:** keep the three Red Hat registries, then add one entry per repository
from Step 1 and any the cluster will need:

| Entry | Needed by | Line in `image-fips-accepted.txt` |
|---|---|---|
| `registry.redhat.io`, `registry.access.redhat.com`, `registry.connect.redhat.com` | Red Hat images | None |
| `quay.io/openshift-release-dev` | The release payload (OVN, CSI drivers, the platform) | None |
| `quay.io/redhat-cop` | patch-operator, until MOC-issues #831 replaces it | Yes: under review |
| `quay.io/prometheus` | The AI UAT Harness's pushgateway | Yes: harness only |
| `nvcr.io/nvidia` | The GPU Operator (clusters with GPUs only) | Yes: subscription gap |
| `registry.k8s.io/sig-storage`, `docker.io/portworx` | Portworx's CSI sidecars and driver | Yes: vendor gaps |
| `docker.io/library/haproxy` | object-storage-proxy | Yes: open gap |
| `ghcr.io/cci-moc` | pure-cosi and tlshd | Yes: `ok:` |
| `ghcr.io/llm-d` | The harness's GPU test images | Yes: harness only |
| `quay.io/containerdisks` | Fedora and CentOS golden images | Decide first (Step 8) |

Leave out anything the cluster does not use. Replace a bare `quay.io` or
`nvcr.io` with the entries above, not "for now".

**Done when:** the only bare registries in the list are the three Red Hat ones.
`allowedRegistriesForImport` is a separate list that T-32 does not read. Leave
it as in compliant-dev-infra unless a scan rule says otherwise.

### Step 3. Set the samples registry

**Where:** the cluster's `values/<hub>/<cluster>/platform-hardening.yaml`.

**Do:** set `imageConfig.samplesRegistry: registry.redhat.io`. Keep
`imageConfig.enabled: false`: on a hosted cluster the allowlist comes from the
hub's HostedCluster config, and this key only sets the samples operator's
registry.

Why: with `samplesRegistry` empty, the samples operator needs a bare `quay.io`
on the allowlist, and goes Degraded ("global openshift image configuration
prevents the creation of imagestreams") without it. Setting the registry removes
the reason to widen the list. `se-prod-workload0` has it empty today.

**Done when:** after the sync, `oc get co openshift-samples` is Available.

### Step 4. Record the decisions

**Where:** oac-apps, `compliance/tests/image-fips-accepted.txt`.

**Do:** give every Step 2 entry that needs a line one. A line is a prefix,
spaces, then the reason.

- A reason starting `ok:` is a recorded decision with no follow-up. It passes.
- Any other reason is a gap. It WARNs, needs a decision, and if kept needs a
  POA&M item.

Add the missing lines. Do not edit another cluster's reasons.

**Done when:** each non-Red-Hat entry has a line, and no bare registry does.

### Step 5. Merge and check

**Where:** your shell, after the PR merges and Argo syncs.

**Do:**

```
cd $OAT/oac-apps/compliance/tests
HUB_KUBECONFIG=$HUB KUBECONFIG=$W0 ./verify.sh -t t32
```

Run the same for `t31` and `t33`. Also check that nothing you did not mean to
block is stuck: `oc get pods -A | grep -E 'ImagePull|ErrImage'`.

**Done when:** T-32 has no FAIL. A WARN is fine if the file gives a reason.

One WARN is a false alarm today: `docker.io/haproxy is allowed but no running pod
uses it`, while four pods use `docker.io/haproxy:lts-alpine`. T-32 matches a
tagged image to an entry only under a `/`, so a repository entry never matches
`repo:tag`. Ignore it until `verify.sh` is fixed.

Not checked: whether a changed image configuration on a hosted cluster reboots
its nodes. Watch `oc get nodes` after the sync.

## Part 2. The VM golden images (virtualization clusters only)

OpenShift Virtualization keeps a golden copy of each guest OS in
`openshift-virtualization-os-images`. One DataImportCron per OS (`centos-stream9`,
`centos-stream10`, `fedora`, `rhel8`, `rhel9`, `rhel10`) imports it into a PVC,
and a DataSource points VMs at it.

### Step 6. Check them

**Where:** your shell, on the virtualization cluster.

**Do:**

```
oc get dv,datasource -n openshift-virtualization-os-images
oc get pvc -n openshift-virtualization-os-images -o custom-columns=NAME:.metadata.name,MODE:.spec.volumeMode
oc get storageprofile pure-fb-nfsv4 -o jsonpath='{.status.claimPropertySets}{"\n"}'
```

**Done when:** every DataVolume is `Succeeded`, every PVC is `Filesystem`, and
the profile reads `ReadWriteMany` and `Filesystem`. If so, skip to Step 8.

### Step 7. If the importers are stuck: the PVCs are `Block`

What happened on `se-prod-workload0`: the `pure-fb-nfsv4` StorageProfile and the
six golden-image PVCs were created at the same time (2026-12-17T18:14:06Z). The
openshift-virtualization chart (Argo) then patched the profile to `Filesystem`.
A PVC's volume mode cannot change, so the six PVCs stayed `Block`, and an
importer cannot map a block device on NFS. They sat at `Init:0/1` for about 3
days and 20 hours.

**Do:** only if the profile (Step 6) already says `Filesystem`, and only for
DataVolumes that are not `Succeeded` (VMs may clone a `Succeeded` one):

```
oc delete dv <name> -n openshift-virtualization-os-images
```

Its PVC should go with it. Check with `oc get pvc` and delete the PVC if it
stays. The DataImportCron makes a new one as `Filesystem`.

**Done when:** within a few minutes the new DataVolumes run and reach
`Succeeded`. Not checked: how soon the cron recreates them. If nothing is back
after its next scheduled run (`oc get dataimportcron -n
openshift-virtualization-os-images`), ask before forcing it.

### Step 8. Decide on Fedora and CentOS

Fedora and CentOS Stream come from `quay.io/containerdisks`, which a narrowed
allowlist does not include, so their importers and pollers go into
`ImagePullBackOff`. The RHEL images come from `registry.redhat.io` and are not
affected.

On compliant-dev-workload0 all six DataVolumes are `Succeeded`. By their dates
the Fedora and CentOS ones were imported before the allowlist was narrowed (the
accepted file records the pollers as blocked on 2026-12-16). Only the three
pollers fail now, and nothing there can refresh a community image.

**Decision (open, 2026-12-21):**

| Option | Do | Cost |
|---|---|---|
| **A. Allow them** | Add `quay.io/containerdisks` to the allowlist and a line to `image-fips-accepted.txt`, for example `quay.io/containerdisks   ok: guest OS disk images; the image only hands a disk file to the importer, and the guest's FIPS state is the tenant's` | Community images are allowed on a compliant cluster |
| **B. RHEL only** | Leave it off. Fedora and CentOS do not import | The two crons keep failing. How to silence them is not documented (not checked) |

Until the team decides, build with B and say so in the cluster's PR. Do not fall
back to a bare `quay.io`.

**Done when:** the choice is written in the cluster's PR and, under A, the line
is in the file.

### Step 9. Last check

**Do:**

```
oc get dv,datasource -n openshift-virtualization-os-images
oc get pods -n openshift-virtualization-os-images
```

**Done when:** the RHEL DataVolumes are `Succeeded` and no importer is stuck.
Under A, Fedora and CentOS are too. Under B, only their pollers fail.

## If something else goes wrong

| You see | Look at |
|---|---|
| A needed pod is `ImagePullBackOff` on `quay.io/...` after narrowing | Step 1 again. Find the repository and add it, with a line in the file, not the whole registry |
| `openshift-samples` still Degraded after Step 3 | Did the setting sync? `oc get configs.samples.operator.openshift.io cluster -o jsonpath='{.spec.samplesRegistry}'` |
| T-32 still FAILs after the merge | Did it sync? T-32 reads `oc get image.config.openshift.io cluster -o jsonpath='{.spec.registrySources.allowedRegistries}'` |
| The change shows on one cluster only | `hosted-clusters/<hub>/values.yaml` is hub-wide, but a cluster's own `hosted-clusters/<hub>/<cluster>/values.yaml` can override it |
