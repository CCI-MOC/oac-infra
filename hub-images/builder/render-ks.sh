#!/bin/bash
# Render fips-builder.ks for one install of the FIPS build host.
#   AWS_PROFILE=<profile> ./render-ks.sh ~/.ssh/id_ecdsa.pub [more.pub ...] \
#       > /path/outside/git/fips-builder.ks
# Reads the RHEL registration from Secrets Manager `hub-images/rhsm`
# (JSON: org, activation_key). The output holds the activation key: serve
# it only while the host installs, then delete it.
#
# The arguments are keys for the `builder` service account, which is what the
# image build runs as. Human logins are not passed here: they come from
# hub-images/builder/operators and people/<name>/ssh-keys/ (see accounts.py),
# so the host's access list is reviewable in this repo rather than being
# whatever happened to be on the command line the day it was installed.
set -euo pipefail
[ $# -ge 1 ] || { echo "usage: render-ks.sh <ssh public key file> [more ...]" >&2; exit 1; }
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)

# FIPS rejects Ed25519. Fail on it here, rather than skipping it as
# accounts.py does for people, because these keys are the only way into the
# account the build runs as: a silent skip could render a host nobody can log
# in to.
for pub in "$@"; do
  [ -f "$pub" ] || { echo "$pub: no such file" >&2; exit 1; }
  while read -r line; do
    case "$line" in
      ""|"#"*) continue ;;
      ecdsa-sha2-*|"ssh-rsa "*) ;;
      *) echo "$pub: holds a key FIPS will not accept (Ed25519?)" >&2; exit 1 ;;
    esac
  done < "$pub"
done

tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT

# The builder account, then the human ones, as one block: a kickstart needs
# the user created before its sshkey lines, and keeping them together means
# the rendered file reads as the access list it is.
{
  echo 'user --name=builder --groups=wheel --lock'
  grep -hE '^(ecdsa-sha2-|ssh-rsa )' "$@" | while read -r key; do
    printf 'sshkey --username=builder "%s"\n' "$key"
  done
  python3 "$here/accounts.py" "$root" kickstart
} > "$tmp"

aws secretsmanager get-secret-value --secret-id hub-images/rhsm \
    --query SecretString --output text |
python3 -c '
import json, sys
rhsm = json.load(sys.stdin)
ks = open(sys.argv[1]).read()
accounts = open(sys.argv[2]).read().rstrip("\n")
for k, v in (("@RHSM_ORG@", rhsm["org"]),
             ("@RHSM_KEY@", rhsm["activation_key"]),
             ("@ACCOUNTS@", accounts)):
    assert k in ks, k
    ks = ks.replace(k, v)
sys.stdout.write(ks)
' "$here/fips-builder.ks" "$tmp"
