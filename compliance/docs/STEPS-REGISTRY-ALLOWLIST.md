# Guide: the registry allowlist and the VM golden images

> **Scope: compliant builds only.** This is for a compliant hub or cluster:
> FIPS, root disks encrypted over Tang, storage over TLS only, node hardening,
> and the compliance stack with its scans and `verify.sh`. It does not describe a
> standard hub or cluster.

Use this when a hosted cluster's `verify.sh` fails T-32, when `openshift-samples`
goes Degraded after the allowlist is narrowed, or when OpenShift Virtualization's
golden-image importers never finish. It is written from `se-prod-workload0` as
it was on 2026-12-21, and from `compliant-dev-workload0` for comparison. One step
is one action in one place; each says **Where**, **Do** and **Done when**.
Reasons and the longer stories are in
[HUB-AND-CLUSTER-RUNBOOK.md](HUB-AND-CLUSTER-RUNBOOK.md) (5.2 and the
troubleshooting table). It fits into the runbook at 6.5 (a cluster's values) and
6.6 (scan and verify), and you can come back to 6.6 when you are done.

**It uses no automation and does not depend on the other step-by-step documents.**
The read-only checks in it (Steps 1 and 6, the T-32 run, the symptoms) were run on
`se-prod-workload0` on 2026-12-21. The repairs (the values changes in Steps 2 to 4 and the
DataVolume deletion in Step 7) have not been run by us.

## Quick fix: a cluster in the state of se-prod-workload0 (2026-12-21)

For a hosted cluster whose allowlist has a bare `quay.io` and `nvcr.io`, whose
`verify.sh` T-32 fails on them, and whose golden-image importers are stuck. The
steps below are the short path; the parts after it explain each one.

**1. One oac-apps PR, two files.**

- `hosted-clusters/se-prod-hub/values.yaml`, `imageConfig.registrySources.allowedRegistries`:
  replace `quay.io` with `quay.io/openshift-release-dev` and `quay.io/redhat-cop`;
  replace `nvcr.io` with `nvcr.io/nvidia`. Leave the other entries, and leave
  `allowedRegistriesForImport` alone. Do not add `quay.io/containerdisks` yet
  (Step 8). This file is shared by `se-staging-workload0`: run Step 1 there first,
  and add anything it runs.
- `values/se-prod-hub/se-prod-workload0/platform-hardening.yaml`: under
  `imageConfig:`, keep `enabled: false` and add `samplesRegistry: registry.redhat.io`
  (compliant-dev-workload0's file is the model). Do the same in
  `se-staging-workload0`'s.

Nothing needs adding to `image-fips-accepted.txt`: each entry above is a Red Hat
registry or already has a line.

**2. After it merges and syncs, check:**

```
oc get co openshift-samples                      # Available, not Degraded
cd $OAT/oac-apps/compliance/tests
HUB_KUBECONFIG=$HUB KUBECONFIG=$W0 ./verify.sh -t t32     # no FAIL
```

The warning `docker.io/haproxy ... no running pod uses it` is a false alarm (Step 5).

**3. Unstick the golden images.** All six importers sit at `Init:0/1` because
their PVCs were created `Block`. Confirm the profile is right, then delete the
DataVolumes that are not `Succeeded`:

```
oc get storageprofile pure-fb-nfsv4 -o jsonpath='{.status.claimPropertySets}{"\n"}'   # Filesystem
NS=openshift-virtualization-os-images
for d in $(oc get dv -n $NS --no-headers | awk '$2!="Succeeded"{print $1}'); do oc delete dv $d -n $NS; done
oc get pvc -n $NS          # if one stays Terminating, delete its importer pod
```

**4. Expect:** the three RHEL images (rhel8, rhel9, rhel10) reach `Succeeded`.
Fedora and CentOS stay in `ImagePullBackOff` until the team decides whether to
allow `quay.io/containerdisks` (Step 8). That is expected, not a fault.

**5. Do not:** put a bare `quay.io` back, add a bare registry to
`image-fips-accepted.txt`, or delete a DataVolume that is `Succeeded`.

## The symptoms, and where to look

| You see | Cause | Go to |
|---|---|---|
| `verify.sh` T-32: `FAIL quay.io is allowed but has no recorded FIPS decision` (or `nvcr.io`, `docker.io`, `ghcr.io`) | The allowlist names a whole registry | Part 1 |
| T-32: `WARN <registry> is allowed but no running pod uses it` | An entry nothing uses (fine if it has a reason), or the false warning below | Step 5 |
| `openshift-samples` Degraded after narrowing | `samplesRegistry` is empty | Step 3 |
| Importer pods in `openshift-virtualization-os-images` at `Init:0/1` for days; event `FailedMapVolume ... MapBlockVolume failed` | The golden-image PVCs were made as `Block` | Step 7 |
| `poller-fedora-image-cron-*` or `poller-centos-stream*` in `ImagePullBackOff` | `quay.io/containerdisks` is not on the allowlist | Step 8 |

## What T-32 checks

`verify.sh` T-32 reads the cluster's `allowedRegistries`. Each entry must be

- a Red Hat registry: `registry.redhat.io`, `registry.access.redhat.com`,
  `registry.connect.redhat.com`, `quay.io/openshift-release-dev` or
  `quay.io/openshift`. These need no line; or
- covered by a line in `compliance/tests/image-fips-accepted.txt` in oac-apps,
  matched by prefix. The line is the recorded decision: why this image is
  allowed on a FIPS cluster.

A bare `quay.io` or `nvcr.io` has no line, and cannot: a decision about "all of
quay.io" is not a decision about any image. That is the failure.

## The rules

1. **The allowlist names repositories, never a whole registry.** Not `quay.io`,
   `nvcr.io`, `docker.io` or `ghcr.io`. Write `quay.io/openshift-release-dev`,
   `nvcr.io/nvidia`, `ghcr.io/cci-moc`.
2. **Every entry that is not a Red Hat registry has a line** in
   `image-fips-accepted.txt`, with a reason.
3. **Do not widen the allowlist to make a check or an operator pass.** Find the
   setting that needs it (Step 3 is the one case that looked like a reason).
4. **Do not add a bare registry to `image-fips-accepted.txt`.** It would pass T-32
   for every image on that registry.
5. **Copy compliant-dev-infra's list, not se-prod-hub's.** The se-prod-hub file
   (`hosted-clusters/se-prod-hub/values.yaml`) still has bare `quay.io` and `nvcr.io`.

## Part 1. Narrow the allowlist

### Step 1. See what actually runs from outside Red Hat

**Where:** your shell, the cluster being fixed. Do this on every cluster that
reads the same `hosted-clusters/<hub>/values.yaml` (se-prod-hub has
`se-prod-workload0` and `se-staging-workload0`), because the file is shared.

**Do:**

```
export KUBECONFIG=<the cluster>
oc get pods -A -o jsonpath='{range .items[*]}{range .spec.containers[*]}{.image}{"\n"}{end}{range .spec.initContainers[*]}{.image}{"\n"}{end}{end}' \
 | grep -vE '^(registry\.redhat\.io|registry\.access\.redhat\.com|registry\.connect\.redhat\.com|quay\.io/openshift-release-dev|quay\.io/openshift/)' \
 | sed 's/[@:][^/]*$//' | sort | uniq -c | sort -rn
```

It includes pods that are failing to pull, which is what you want: they show
what the allowlist is blocking.

**Done when:** you have a list of repositories and how many pods use each. On
`se-prod-workload0` on 2026-12-21 it was `registry.k8s.io/sig-storage/*`,
`docker.io/portworx/*`, `docker.io/haproxy`, `ghcr.io/cci-moc/*`,
`quay.io/redhat-cop/patch-operator` and `quay.io/containerdisks/{fedora,centos-stream}`.
Nothing came from `nvcr.io`.

### Step 2. Write the list

**Where:** oac-apps, `hosted-clusters/<hub>/values.yaml`, `imageConfig.registrySources.allowedRegistries`.
Model it on `hosted-clusters/compliant-dev-infra/values.yaml`, with its comments.

**Do:** keep the three Red Hat registries, then one entry per repository from
Step 1, and the ones you know the cluster will need:

| Entry | Who needs it | Line in `image-fips-accepted.txt` |
|---|---|---|
| `registry.redhat.io`, `registry.access.redhat.com`, `registry.connect.redhat.com` | Red Hat images | None |
| `quay.io/openshift-release-dev` | The release payload (OVN, CSI drivers, the platform) | None |
| `quay.io/redhat-cop` | patch-operator, until MOC-issues #831 replaces it | Yes: under review |
| `quay.io/prometheus` | The AI UAT Harness's pushgateway | Yes: harness only |
| `nvcr.io/nvidia` | The GPU Operator (only if the cluster has GPUs) | Yes: subscription gap |
| `registry.k8s.io/sig-storage`, `docker.io/portworx` | Portworx's CSI sidecars and driver | Yes: vendor gaps |
| `docker.io/library/haproxy` | object-storage-proxy | Yes: open gap |
| `ghcr.io/cci-moc` | pure-cosi and tlshd | Yes: `ok:` |
| `ghcr.io/llm-d` | The harness's GPU test images | Yes: harness only |
| `quay.io/containerdisks` | Fedora and CentOS golden images | Step 8: decide first |

Leave out anything the cluster does not use. Replace bare `quay.io` and `nvcr.io`
with the entries above; do not keep the bare one "for now".

**Done when:** no entry in the list is a bare registry except the three Red Hat
ones. `allowedRegistriesForImport` is a separate list (where an ImageStream may
import from) that T-32 does not read: leave it as it is in compliant-dev-infra
unless a scan rule says otherwise.

### Step 3. Set the samples registry

**Where:** the cluster's own `platform-hardening.yaml`
(`values/<hub>/<cluster>/platform-hardening.yaml`).

**Do:** set `imageConfig.samplesRegistry: registry.redhat.io`. Keep
`imageConfig.enabled: false` as it is: on a hosted cluster the allowlist itself
comes from the hub's HostedCluster config, and this key only sets the samples
operator's registry.

**Why:** with `samplesRegistry` empty, the samples operator wants a bare `quay.io`
on the allowlist, and goes Degraded ("global openshift image configuration
prevents the creation of imagestreams") when it is not there. Setting the
registry removes the reason to widen the list. `se-prod-workload0` has it empty
today.

**Done when:** after the change syncs, `oc get co openshift-samples` is Available
and not Degraded.

### Step 4. Record the decisions

**Where:** oac-apps, `compliance/tests/image-fips-accepted.txt`.

**Do:** every entry from Step 2 that needs a line has one. The format is a
prefix, spaces, and the reason. A reason that starts `ok:` is a recorded decision
that needs no follow-up and counts as a PASS. Anything else is a gap: it WARNs and
needs a decision and, if kept, a POA&M item. Entries that exist today are in the
file; add the ones that are missing, and do not edit another cluster's reasons.

**Done when:** the file has a line for each non-Red-Hat entry, and none for a
bare registry.

### Step 5. Merge and check

**Where:** your shell, after the oac-apps PR is merged and Argo has synced.

**Do:**

```
cd $OAT/oac-apps/compliance/tests
HUB_KUBECONFIG=$HUB KUBECONFIG=$W0 ./verify.sh -t t32
```

and the same for `t31` and `t33`.

**Done when:** T-32 has no FAIL. A WARN is acceptable if it has a reason in the
file. **One WARN is a false alarm today:** `docker.io/haproxy is allowed but no
running pod uses it`, while four pods use `docker.io/haproxy:lts-alpine`. T-32
matches a tagged image against an entry only under a `/`, so a repository-level
entry never matches `repo:tag`. Ignore it until `verify.sh` is fixed. Also check
that nothing you did not mean to block is in `ImagePullBackOff`:
`oc get pods -A | grep -E 'ImagePull|ErrImage'`.

**Not checked:** whether a changed image configuration on a hosted cluster
reboots its nodes. Watch `oc get nodes` after the sync.

## Part 2. The VM golden images (virtualization clusters only)

OpenShift Virtualization keeps a golden copy of each guest OS in
`openshift-virtualization-os-images`: one DataImportCron per OS (`centos-stream9`,
`centos-stream10`, `fedora`, `rhel8`, `rhel9`, `rhel10`) imports it into a PVC, and
a DataSource points VMs at it.

### Step 6. Check them

**Where:** your shell, the virtualization cluster.

**Do:**

```
oc get dv,datasource -n openshift-virtualization-os-images
oc get pvc -n openshift-virtualization-os-images -o custom-columns=NAME:.metadata.name,MODE:.spec.volumeMode
oc get storageprofile pure-fb-nfsv4 -o jsonpath='{.status.claimPropertySets}{"\n"}'
```

**Done when:** every DataVolume is `Succeeded`, every PVC is `Filesystem`, and the
profile reads `ReadWriteMany` and `Filesystem`. If they are, skip to Step 8.

### Step 7. If the importers are stuck: the PVCs are `Block`

**What happened, as seen on `se-prod-workload0`:** the `pure-fb-nfsv4`
StorageProfile and the six golden-image PVCs have the same creation time
(2026-12-17T18:14:06Z). The openshift-virtualization chart (Argo) patched the
profile to `Filesystem` afterwards. A PVC's volume mode cannot change, so the six
PVCs stayed `Block`, and an importer cannot map a block device on NFS. The
importers sat at `Init:0/1` for about 3 days and 20 hours.

**Do:** only if the profile (Step 6) already says `Filesystem`, and only for
DataVolumes that are **not** `Succeeded` (a `Succeeded` one is a working image that
VMs may clone):

```
oc delete dv <name> -n openshift-virtualization-os-images
```

Its PVC should go with it (check with `oc get pvc`; delete the PVC too if it stays).
The DataImportCron makes a new one, as `Filesystem`.

**Done when:** within a few minutes the new DataVolumes run and reach
`Succeeded`. **Not checked:** how soon the cron recreates them; if nothing is back
after its next scheduled run (`oc get dataimportcron -n openshift-virtualization-os-images`),
ask before forcing it.

### Step 8. Decide on Fedora and CentOS

**What happens:** Fedora and CentOS Stream come from `quay.io/containerdisks`,
which is not on a narrowed allowlist. Their importers and pollers go into
`ImagePullBackOff`. The RHEL images come from `registry.redhat.io` and are not
affected. On compliant-dev-workload0 all six DataVolumes are `Succeeded`: by their
dates the Fedora and CentOS ones were imported before the allowlist was narrowed
(the accepted file records the pollers as blocked on 2026-12-16). Only the three
pollers fail now, and nothing there can refresh a community image.

**Decision (open, as of 2026-12-21):**

| Option | Do | Cost |
|---|---|---|
| **A. Allow them** | Add `quay.io/containerdisks` to the allowlist and a line to `image-fips-accepted.txt`, for example `quay.io/containerdisks   ok: guest OS disk images; the image only hands a disk file to the importer, and the guest's FIPS state is the tenant's` | Community images are allowed on a compliant cluster |
| **B. RHEL only** | Leave it off. Fedora and CentOS do not import | The two crons keep failing. Silencing them is not documented here (not checked) |

Until the team decides, build with **B**, and note it in the cluster's PR. Do not
fall back to a bare `quay.io`.

**Done when:** the choice is written in the cluster's PR, and under A the line is
in the file.

### Step 9. Last check

**Do:**

```
oc get dv,datasource -n openshift-virtualization-os-images
oc get pods -n openshift-virtualization-os-images
```

**Done when:** the RHEL DataVolumes are `Succeeded` and no importer is stuck. Under
A, Fedora and CentOS are too. Under B, only their pollers fail, and you know why.

## If something else goes wrong

| You see | Look at |
|---|---|
| A pod you need is `ImagePullBackOff` on `quay.io/...` after narrowing | Step 1 again: which repository is it? Add that repository, with a line in the file, not the whole registry |
| `openshift-samples` still Degraded after Step 3 | The registry setting synced? `oc get configs.samples.operator.openshift.io cluster -o jsonpath='{.spec.samplesRegistry}'` |
| T-32 still FAILs after the merge | The sync: `oc get image.config.openshift.io cluster -o jsonpath='{.spec.registrySources.allowedRegistries}'` is what T-32 reads |
| The change appears on one cluster only | `hosted-clusters/<hub>/values.yaml` is hub-wide, but a cluster's own `hosted-clusters/<hub>/<cluster>/values.yaml` can override it |

## Why this needed writing down

`hosted-clusters/se-prod-hub/values.yaml` has a bare `quay.io` and `nvcr.io`, and
the samples operator wants a bare `quay.io` unless `samplesRegistry` is set (the
runbook's troubleshooting table says so). STEPS-HOSTED-CLUSTER told the reader to
copy a sibling's values and named `se-prod-workload0` as one source, with no
statement of what the allowlist must look like. Dev narrowed its list and imported
its golden images before doing so, which left the Fedora and CentOS pollers failing.
None of that was recorded as a decision. This guide is the record.
