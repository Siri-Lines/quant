"""Download the official Freqtrade source archive from GitHub.

The sandbox proxy refuses CONNECT to github.com, but allows codeload.github.com
(the endpoint GitHub itself serves archives from). curl cannot write to disk in
this environment (CURLE_WRITE_ERROR 23), so urllib is used instead.

Usage:
    python fetch_freqtrade.py [--ref stable] [--dest DIR]
"""

import argparse
import os
import sys
import tarfile
import urllib.request

DEFAULT_REF = "stable"
DEFAULT_DEST = r"D:\Project\quant"


def build_url(ref: str) -> str:
    if ref.startswith("http"):
        return ref
    return (
        "https://codeload.github.com/freqtrade/freqtrade/tar.gz/refs/heads/"
        + ref
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ref", default=DEFAULT_REF)
    parser.add_argument("--dest", default=DEFAULT_DEST)
    parser.add_argument("--keep-archive", action="store_true")
    args = parser.parse_args()

    url = build_url(args.ref)
    os.makedirs(args.dest, exist_ok=True)
    archive_path = os.path.join(args.dest, "freqtrade-src.tar.gz")

    print(f"[fetch] url   : {url}")
    print(f"[fetch] dest  : {archive_path}")

    opener = urllib.request.build_opener()
    req = urllib.request.Request(url, headers={"User-Agent": "quant-setup"})

    total = 0
    with opener.open(req, timeout=300) as resp, open(archive_path, "wb") as fh:
        status = getattr(resp, "status", None) or resp.getcode()
        size = int(resp.headers.get("Content-Length") or 0)
        print(f"[fetch] status: {status}  size: {size} bytes")
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            fh.write(chunk)
            total += len(chunk)
    print(f"[fetch] downloaded: {total} bytes")

    print(f"[tar]  extracting -> {args.dest}")
    with tarfile.open(archive_path, "r:gz") as tf:
        names = tf.getnames()
        top = os.path.commonprefix(names).split("/")[0] or "freqtrade"
        tf.extractall(args.dest, filter="data")

    extracted = os.path.join(args.dest, top)
    print(f"[tar]  top dir: {extracted}")
    print(f"[tar]  entries: {len(names)}")

    if not args.keep_archive:
        os.remove(archive_path)
        print(f"[tar]  removed archive")

    print(f"[done] {extracted}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
