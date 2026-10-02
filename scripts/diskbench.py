"""Quick disk benchmark: small-file throughput vs sequential throughput.

Used to explain why `pip install` of ~60 scientific packages (tens of thousands
of tiny files) takes tens of minutes on this machine.
"""

import os
import shutil
import tempfile
import time

N_SMALL = 1500
PAYLOAD = b"x" * 4096
BIG_MB = 200


def bench_small(root: str) -> tuple[float, float]:
    d = os.path.join(root, "small")
    os.makedirs(d, exist_ok=True)
    t0 = time.perf_counter()
    for i in range(N_SMALL):
        with open(os.path.join(d, f"f{i}.bin"), "wb") as fh:
            fh.write(PAYLOAD)
    dt = time.perf_counter() - t0
    files_per_s = N_SMALL / dt if dt else float("inf")
    return dt, files_per_s


def bench_big(root: str) -> tuple[float, float]:
    p = os.path.join(root, "big.bin")
    chunk = b"y" * (1 << 20)
    t0 = time.perf_counter()
    with open(p, "wb") as fh:
        for _ in range(BIG_MB):
            fh.write(chunk)
        fh.flush()
        os.fsync(fh.fileno())
    dt = time.perf_counter() - t0
    mb_per_s = BIG_MB / dt if dt else float("inf")
    return dt, mb_per_s


def bench_delete(root: str) -> float:
    d = os.path.join(root, "small")
    t0 = time.perf_counter()
    shutil.rmtree(d, ignore_errors=True)
    return time.perf_counter() - t0


def main() -> int:
    targets = [r"D:\Project\quant\logs\bench", tempfile.gettempdir()]
    for root in targets:
        os.makedirs(root, exist_ok=True)
        try:
            dt_s, fps = bench_small(root)
            dt_b, mbs = bench_big(root)
            dt_d = bench_delete(root)
            os.remove(os.path.join(root, "big.bin"))
        except OSError as exc:
            print(f"[{root}] skipped: {exc}")
            continue
        print(f"[{root}]")
        print(f"  {N_SMALL} x 4KB files : {dt_s:6.2f}s  ({fps:8.1f} files/s)")
        print(f"  {BIG_MB}MB sequential : {dt_b:6.2f}s  ({mbs:8.1f} MB/s)")
        print(f"  delete {N_SMALL} files : {dt_d:6.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
