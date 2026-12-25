"""Sign a release of SongToMIDI, on the owner's computer (standard library only).

One time:
    python tools/release.py keygen --out <a file OUTSIDE this folder, for example on a USB stick>
    Put the public key that it shows into PUBLIC_KEYS in src/songtomidi/update.py, then commit and push.

Each release is signed on GitHub (.github/workflows/sign-release.yml and tools/sign-release.sh) when a new version
reaches main and the secret SONGTOMIDI_RELEASE_KEY is set (SECURITY.md 7). To sign by hand instead, after the version
in src/songtomidi/__init__.py is the new one and is committed:
    git tag v<version>
    python tools/release.py sign --key <the private key file>
    git add release && git commit -m "Release v<version>"
    git push origin main v<version>

"sign" makes release/latest.json (every file of the tag with its SHA-256) and release/latest.sig (the Ed25519
signature of that file). The window installs an update only when the signature agrees with a key in PUBLIC_KEYS and
every downloaded file agrees with the list. Keep the private key secret and make a copy of it: without it, no copy of
SongToMIDI accepts a new update; with it, anybody can make one that they accept.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from songtomidi import sign as S  # noqa: E402
from songtomidi.update import parse_version, version_in  # noqa: E402


def git(*args: str) -> bytes:
    # The same bytes as GitHub's archive: no line-end changes from this computer's settings
    # and no attribute files of this computer (GitHub reads only the .gitattributes files in the repository)
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.eol=lf", "-c",
                           f"core.attributesFile={os.devnull}", *args], cwd=ROOT, check=True,
                          capture_output=True).stdout


def keygen(out: Path) -> int:
    out = out.expanduser().resolve()
    if out.is_relative_to(ROOT):
        print("Put the private key outside the SongToMIDI folder, so that it never goes into git.")
        return 2
    if out.exists():
        print(f"{out} exists already. Choose another file name; an old key must not be lost.")
        return 2
    seed = secrets.token_bytes(32)
    out.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as f:
        f.write(S.b64(seed) + "\n")
    print(f"The private key is in {out}. Keep it secret and make a copy of it in a safe place.")
    print("Put this public key into PUBLIC_KEYS in src/songtomidi/update.py:")
    print(f'    "{S.b64(S.public_key(seed))}",')
    return 0


def keys_at(tag: str) -> list[str]:
    text = git("show", f"{tag}:src/songtomidi/update.py").decode("utf-8")
    m = re.search(r"PUBLIC_KEYS[^=]*=\s*\((.*?)\)", text, re.S)
    return re.findall(r'"([A-Za-z0-9+/=]{44})"', m.group(1)) if m else []


def version_at(commit: str) -> str:
    return version_in(git("show", f"{commit}:src/songtomidi/__init__.py").decode("utf-8"))


def tag_files(tag: str) -> dict[str, str]:
    """{path: SHA-256} of every file that GitHub puts in the archive of the tag."""
    data = git("archive", "--format=tar", "--prefix=r/", tag)
    out = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as t:
        for m in t.getmembers():
            if m.issym() or m.islnk():
                raise SystemExit(f"{m.name} is a link. A release must not have links.")
            if m.isfile():
                out[m.name[2:]] = hashlib.sha256(t.extractfile(m).read()).hexdigest()
    return out


def sign(key_file: Path, tag: str | None) -> int:
    if (ROOT / ".git" / "info" / "attributes").is_file():
        print(".git/info/attributes changes the files of the archive, and GitHub does not read it. Remove it first.")
        return 2
    seed = S.unb64(key_file.expanduser().read_text(encoding="ascii"))
    public = S.b64(S.public_key(seed))
    tag = tag or "v" + version_in((ROOT / "src" / "songtomidi" / "__init__.py").read_text(encoding="utf-8"))
    try:
        git("rev-parse", "--verify", f"{tag}^{{commit}}")
    except subprocess.CalledProcessError:
        print(f"There is no tag {tag}. Make it first: git tag {tag}")
        return 2
    tagged = version_at(tag)
    if f"v{tagged}" != tag:
        print(f"The tag {tag} has version {tagged}. The tag and the version must be the same.")
        return 2
    if public not in keys_at(tag):
        print("The public key of this private key is not in PUBLIC_KEYS of this version. Copies of this version "
              "could not check their next update. Add the key, commit, and move the tag first.")
        return 2
    info = {"app": S.APP, "version": tagged, "tag": tag, "files": tag_files(tag)}
    manifest = (json.dumps(info, indent=1, sort_keys=True) + "\n").encode("utf-8")
    signature = S.sign(seed, manifest)
    S.check_signature(manifest, S.b64(signature), [public])            # the window does the same check
    folder = ROOT / "release"
    folder.mkdir(exist_ok=True)
    (folder / "latest.json").write_bytes(manifest)
    (folder / "latest.sig").write_text(S.b64(signature) + "\n", encoding="ascii")
    print(f"Signed {tag}: {len(info['files'])} files. Now:")
    print("    git add release")
    print(f'    git commit -m "Release {tag}"')
    print(f"    git push origin main {tag}")
    return 0


NOTHING_TO_SIGN = 3        # not 1: Python gives 1 for each error, and an error must stop the GitHub workflow


def pending(commit: str, release_at: str) -> int:
    """Print the version of `commit` when it is newer than the signed version in release/ of `release_at`.
    -> 0 when it needs a signature, NOTHING_TO_SIGN when not (for the GitHub workflow)."""
    version = version_at(commit)
    if not parse_version(version):
        print(f"There is no version in src/songtomidi/__init__.py of {commit}.", file=sys.stderr)
        return 1
    try:
        signed = json.loads(git("show", f"{release_at}:release/latest.json"))["version"]
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError):
        signed = "0"
    if parse_version(version) > parse_version(str(signed)):
        print(version)
        return 0
    return NOTHING_TO_SIGN


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Sign a release of SongToMIDI.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen", help="make a new key pair (one time)")
    k.add_argument("--out", required=True, type=Path, help="the private key file, outside this folder")
    s = sub.add_parser("sign", help="sign the tag of the current version")
    s.add_argument("--key", required=True, type=Path, help="the private key file")
    s.add_argument("--tag", help="the tag (default: v<the version in __init__.py>)")
    p = sub.add_parser("pending", help="print the version that needs a signature (for the GitHub workflow)")
    p.add_argument("commit", help="the commit with the version")
    p.add_argument("release_at", nargs="?", default="HEAD", help="the commit with release/ (default HEAD)")
    a = ap.parse_args(argv)
    if a.cmd == "pending":
        return pending(a.commit, a.release_at)
    return keygen(a.out) if a.cmd == "keygen" else sign(a.key, a.tag)


if __name__ == "__main__":
    sys.exit(main())
