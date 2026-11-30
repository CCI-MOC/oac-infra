#!/usr/bin/env python3
"""Resolve the FIPS build host's human logins from this repo.

    accounts.py <repo-root> kickstart   # the kickstart's user/sshkey lines
    accounts.py <repo-root> json        # {"<user>": ["<key>", ...]}
    accounts.py <repo-root> remote      # shell to apply them to a live host

The list of people is hub-images/builder/operators; each name's keys come
from people/<name>/ssh-keys/*.pub. One file may hold several keys, one per
line, so lines are read individually rather than files whole.

FIPS rejects Ed25519. Those lines are skipped with a warning on stderr
instead of failing, so one unusable key in a file does not block an install;
a person left with no usable key at all is an error, because silently
creating a login nobody can use is worse than stopping.

Both consumers read this, so the kickstart and a running host cannot drift
apart on who has access.
"""
import json
import os
import sys

# ecdsa-sha2-nistp256/384/521 and ssh-rsa are usable under the FIPS crypto
# policy; ssh-ed25519 is not. Matching on the prefix keeps this honest about
# what it actually checked rather than guessing from the file name.
FIPS_OK = ("ecdsa-sha2-", "ssh-rsa ")


def read_operators(root):
    path = os.path.join(root, "hub-images", "builder", "operators")
    with open(path) as fh:
        names = [l.strip() for l in fh]
    return [n for n in names if n and not n.startswith("#")]


def keys_for(root, name):
    d = os.path.join(root, "people", name, "ssh-keys")
    if not os.path.isdir(d):
        sys.exit("accounts.py: no %s; add the key there first" % d)
    usable, skipped = [], 0
    for fn in sorted(os.listdir(d)):
        if not fn.endswith(".pub"):
            continue
        with open(os.path.join(d, fn)) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith(FIPS_OK):
                    usable.append(line)
                else:
                    skipped += 1
    if skipped:
        print("accounts.py: %s: skipped %d key(s) FIPS will not accept "
              "(Ed25519)" % (name, skipped), file=sys.stderr)
    if not usable:
        sys.exit("accounts.py: %s has no ECDSA or RSA key in %s, so an "
                 "account would be unusable" % (name, d))
    return usable


def remote_script(people):
    """Shell that makes a running host match `people`, idempotently.

    Built here rather than on the host so the whole change is readable
    before it runs, and so the host needs nothing installed. It creates and
    updates; it never deletes. An account in wheel that is not listed is
    reported and left alone, because removing someone is a deliberate act
    and a typo in `operators` should not lock anybody out.
    """
    import shlex
    names = sorted(people)
    out = ["set -eu", "changed=0", "listed=%s" % shlex.quote(" ".join(names))]
    # The accounts have locked passwords, so sudo cannot prompt; without this
    # drop-in a member of wheel falls through to the stock
    # "%wheel ALL=(ALL) ALL" and sudo asks for a password nobody has. The
    # kickstart writes the same file at install, and this is the half that was
    # missing: a host installed from the kickstart was right and a host synced
    # by this script was not, which is the drift this script exists to avoid.
    # Written through a temporary file and checked with visudo before it is
    # moved into place, because a malformed sudoers file locks everyone out of
    # root on a host whose passwords are all locked.
    out += [
        'want="%wheel ALL=(ALL) NOPASSWD: ALL"',
        'if [ "$(sudo cat /etc/sudoers.d/wheel-nopasswd 2>/dev/null)" != "$want" ]; then',
        '  tmp=$(mktemp)',
        '  printf "%s\\n" "$want" > "$tmp"',
        '  if sudo visudo -c -f "$tmp" >/dev/null; then',
        '    sudo install -m 0440 -o root -g root "$tmp" /etc/sudoers.d/wheel-nopasswd',
        '    echo "installed /etc/sudoers.d/wheel-nopasswd"; changed=1',
        '  else',
        '    rm -f "$tmp"; echo "refusing to install a sudoers file visudo rejects" >&2; exit 1',
        '  fi',
        '  rm -f "$tmp"',
        'fi',
    ]
    for name in names:
        q = shlex.quote(name)
        # $(cat) strips trailing newlines, so hold the keys without one
        # and add it when writing; otherwise every run reports a change.
        keys = "\n".join(people[name])
        out += [
            'if ! id -u %s >/dev/null 2>&1; then' % q,
            '  sudo useradd --create-home --groups wheel %s' % q,
            '  sudo passwd --lock %s >/dev/null' % q,
            '  echo "created %s"; changed=1' % name,
            'else',
            '  sudo usermod --append --groups wheel %s' % q,
            'fi',
            'home=$(getent passwd %s | cut -d: -f6)' % q,
            'sudo install -d -m 0700 -o %s -g %s "$home/.ssh"' % (q, q),
            'new=%s' % shlex.quote(keys),
            'old=$(sudo cat "$home/.ssh/authorized_keys" 2>/dev/null || true)',
            'if [ "$old" != "$new" ]; then',
            '  printf "%s\\n" "$new" | sudo tee "$home/.ssh/authorized_keys" >/dev/null',
            '  sudo chown %s:%s "$home/.ssh/authorized_keys"' % (q, q),
            '  sudo chmod 0600 "$home/.ssh/authorized_keys"',
            '  echo "keys updated for %s"; changed=1' % name,
            'fi',
            # A long image build should survive a dropped SSH session.
            'sudo loginctl enable-linger %s || true' % q,
        ]
    out += [
        'for u in $(getent group wheel | cut -d: -f4 | tr , " "); do',
        '  case " builder $listed " in',
        '    *" $u "*) ;;',
        '    *) echo "in wheel but not in operators, left alone: $u" ;;',
        '  esac',
        'done',
        'if [ "$changed" = 0 ]; then echo "no changes needed"; fi',
        'exit 0',
    ]
    return "\n".join(out)


def main():
    if len(sys.argv) != 3 or sys.argv[2] not in ("kickstart", "json", "remote"):
        sys.exit(__doc__)
    root, mode = sys.argv[1], sys.argv[2]
    people = {n: keys_for(root, n) for n in read_operators(root)}
    if mode == "json":
        print(json.dumps(people, indent=2, sort_keys=True))
        return
    if mode == "remote":
        print(remote_script(people))
        return
    out = []
    for name in sorted(people):
        # --lock locks the password, not the account: key login still works,
        # and the wheel sudoers drop-in in %post is what makes sudo usable.
        out.append("user --name=%s --groups=wheel --lock" % name)
        for key in people[name]:
            out.append('sshkey --username=%s "%s"' % (name, key))
    print("\n".join(out))


if __name__ == "__main__":
    main()
