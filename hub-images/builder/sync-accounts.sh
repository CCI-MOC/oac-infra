#!/bin/bash
# Put the accounts in hub-images/builder/operators onto a FIPS build host
# that is already running. The kickstart applies only at install time, so
# without this a name added to `operators` means nothing until the host is
# next rebuilt - which could be never.
#
#   ./sync-accounts.sh                 # show what it would do, change nothing
#   ./sync-accounts.sh --apply         # do it
#   BUILD_HOST=builder@10.2.0.99 ./sync-accounts.sh --apply
#
# It creates and updates; it never deletes. An account in wheel that is not
# listed in `operators` is reported and left alone, because removing someone
# is a deliberate act and a typo should not lock anybody out.
#
# Reads the same key list as the kickstart (accounts.py), so the installed
# host and a running one cannot drift apart on who has access. Needs SSH to
# the host as a user with sudo.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=$(cd "$here/../.." && pwd)
host=${BUILD_HOST:-builder@10.2.0.99}

apply=0
case "${1:-}" in
  "")       ;;
  --apply)  apply=1 ;;
  *)        echo "usage: sync-accounts.sh [--apply]" >&2; exit 1 ;;
esac
[ $# -le 1 ] || { echo "usage: sync-accounts.sh [--apply]" >&2; exit 1; }

python3 "$here/accounts.py" "$root" json | python3 -c '
import json, sys
d = json.load(sys.stdin)
print("accounts in operators: %s" % (", ".join(sorted(d)) or "(none)"))
for n in sorted(d):
    print("  %-14s %d usable key(s)" % (n, len(d[n])))
'

remote=$(python3 "$here/accounts.py" "$root" remote)

if [ "$apply" = 0 ]; then
  echo
  echo "--- would run on $host; re-run with --apply ---"
  printf '%s\n' "$remote"
  exit 0
fi

echo
echo "--- applying on $host ---"
printf '%s\n' "$remote" | ssh "$host" bash -s
