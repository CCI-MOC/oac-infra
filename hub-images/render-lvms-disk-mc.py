#!/usr/bin/env python3
"""Render 98-worker-lvms-disk from a hub's vars.yml and apply it.

  KUBECONFIG=<hub> ./render-lvms-disk-mc.py <hub>            # plan: show the diff
  KUBECONFIG=<hub> ./render-lvms-disk-mc.py <hub> --apply    # apply it

Merging a worker into group_vars/<hub>/vars.yml changes only git. The
MachineConfig that carries lvms-disk.sh is applied by hand, so until it is
rendered and applied again the new worker joins with its LVM disk blank
(nothing reports it). This renders the same templates the install media
uses, diffs the result against the live MachineConfig and applies it.

Applying changes the rendered worker config, so the machine-config operator
reboots every worker, one at a time. --apply therefore refuses unless the
worker pool is settled and every worker is Ready, and unless the cluster is
the one the vars.yml names.

Needs python3 with PyYAML and Jinja2, and oc. Needs no Ansible.
"""
import argparse
import base64
import difflib
import json
import os
import subprocess
import sys
import tempfile

import jinja2
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROLE = os.path.join(HERE, "roles", "create_agent_install_media")
MC = "98-worker-lvms-disk"
SCRIPT = "/usr/local/bin/lvms-disk.sh"


def die(msg):
    sys.exit(f"error: {msg}")


def oc(*args, ok_missing=False):
    r = subprocess.run(["oc", *args], capture_output=True, text=True)
    if r.returncode:
        if ok_missing and "NotFound" in r.stderr:
            return None
        die(f"oc {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def render(v, prefix):
    # Ansible's template module trims the newline after a block tag.
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(os.path.join(ROLE, "templates")),
        keep_trailing_newline=True,
        trim_blocks=True,
    )
    env.filters["b64encode"] = lambda s: base64.b64encode(s.encode()).decode()
    env.filters["to_json"] = json.dumps
    ctx = {
        "workers": v.get("workers", []),
        "tang_servers": v["tang_servers"],
        "lvms_disk_id_prefix": prefix,
    }
    env.globals["lookup"] = lambda kind, name: env.get_template(name).render(**ctx)
    return env.get_template("98-worker-lvms-disk.j2").render(**ctx)


def script_of(mc):
    for f in mc["spec"]["config"]["storage"]["files"]:
        if f["path"] == SCRIPT:
            return base64.b64decode(f["contents"]["source"].split("base64,", 1)[1]).decode()
    die(f"{MC} has no {SCRIPT}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("hub", help="the group_vars directory name, e.g. compliant-dev-infra")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    path = os.path.join(HERE, "group_vars", a.hub, "vars.yml")
    if not os.path.exists(path):
        die(f"no {path}")
    v = yaml.safe_load(open(path))
    defaults = yaml.safe_load(open(os.path.join(ROLE, "defaults", "main.yml")))
    prefix = v.get("lvms_disk_id_prefix", defaults.get("lvms_disk_id_prefix", "wwn"))

    if v.get("diskencryption_mode") != "tang" or not any(
        "lvms_drive_wwn" in w for w in v.get("workers", [])
    ):
        die(f"{a.hub} does not use {MC} (needs diskencryption_mode tang and workers with lvms_drive_wwn)")

    # Never apply one hub's render to another hub.
    want = f"api.{v['cluster_domain_name']}.{v['base_domain']}"
    api = oc("get", "infrastructure", "cluster", "-o", "jsonpath={.status.apiServerURL}")
    if want not in api:
        die(f"KUBECONFIG points at {api}, but {a.hub}'s vars.yml is for {want}")

    new = yaml.safe_load(render(v, prefix))
    new_script = script_of(new)

    live_json = oc("get", "mc", MC, "-o", "json", ok_missing=True)
    live = json.loads(live_json) if live_json else None
    old_script = script_of(live) if live else ""
    units_differ = live is None or live["spec"]["config"].get("systemd") != new["spec"]["config"].get("systemd")

    diff = list(difflib.unified_diff(
        old_script.splitlines(), new_script.splitlines(),
        f"live {MC}", f"rendered from {a.hub}/vars.yml", lineterm="", n=1))
    workers = [w["hostname"] for w in v["workers"] if "lvms_drive_wwn" in w]
    print(f"{a.hub}: {len(workers)} worker(s) in vars.yml: {', '.join(workers)}")
    if live is None:
        print(f"{MC} does not exist; --apply would create it")
    if not diff and not units_differ:
        print(f"{MC} is up to date")
        return
    print("\n".join(diff))
    if units_differ and live is not None:
        print("(the systemd unit differs as well)")

    nodes = json.loads(oc("get", "nodes", "-l", "node-role.kubernetes.io/worker", "-o", "json"))["items"]
    print(f"\nApplying rolls the worker pool: {len(nodes)} worker(s) reboot, one at a time.")
    if not a.apply:
        print("plan only; add --apply")
        return

    pool = json.loads(oc("get", "mcp", "worker", "-o", "json"))
    st = pool["status"]
    degraded = [c for c in st["conditions"] if c["type"] == "Degraded" and c["status"] == "True"]
    if pool["spec"].get("paused") or degraded or st["updatedMachineCount"] < st["machineCount"]:
        die("the worker pool is paused, degraded or still rolling; wait until it is settled")
    notready = [n["metadata"]["name"] for n in nodes
                if not any(c["type"] == "Ready" and c["status"] == "True" for c in n["status"]["conditions"])]
    if notready:
        die(f"worker(s) not Ready: {', '.join(notready)}")

    with tempfile.NamedTemporaryFile("w", suffix=".yaml") as f:
        f.write(render(v, prefix))
        f.flush()
        print(oc("apply", "-f", f.name).strip())
    print("Watch it with: oc get mcp worker -w. A worker whose DHCP lease changed fails CRI-O "
          "once on reboot; restart it and approve its serving CSR (runbook 13.6).")


if __name__ == "__main__":
    main()
