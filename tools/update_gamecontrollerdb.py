"""Regenerate runtime/gamecontrollerdb.txt from an upstream SDL_GameControllerDB file.

Keeps only the unmodified Windows mapping lines and records the upstream Git
blob id, so the subset can be checked against upstream history.

Usage: python tools/update_gamecontrollerdb.py path/to/upstream/gamecontrollerdb.txt

SPDX-License-Identifier: MPL-2.0
"""
import argparse
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "runtime/gamecontrollerdb.txt"
SOURCE_URL = "https://github.com/mdqinc/SDL_GameControllerDB"


def git_blob_id(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def windows_subset(data, blob):
    lines = [line for line in data.decode("utf-8").splitlines()
             if not line.startswith("#") and line.endswith("platform:Windows,")]
    if not lines:
        raise ValueError("No Windows mappings found; is this the upstream gamecontrollerdb.txt?")
    for line in lines:
        guid = line.split(",", 1)[0]
        # SDL also accepts the literal "xinput" as a catch-all GUID.
        if guid != "xinput" and (len(guid) != 32 or any(c not in "0123456789abcdef" for c in guid)):
            raise ValueError("Unexpected mapping GUID: " + guid)
    header = ["# Windows-only subset of SDL_GameControllerDB (unmodified mapping entries).",
              "# Source: " + SOURCE_URL,
              "# Upstream blob: " + blob,
              "# License: LICENSE.GameControllerDB.txt"]
    return ("\n".join(header + lines) + "\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("upstream", type=Path, help="upstream gamecontrollerdb.txt, as downloaded")
    args = parser.parse_args()
    data = args.upstream.read_bytes()
    blob = git_blob_id(data)
    output = windows_subset(data, blob)
    old = TARGET.read_bytes() if TARGET.exists() else b""
    TARGET.write_bytes(output)
    count = output.count(b"\n") - 4
    print(f"{TARGET.relative_to(ROOT).as_posix()}: {count} Windows mappings from upstream blob {blob}"
          + (" (unchanged)" if old == output else ""))


if __name__ == "__main__":
    main()
