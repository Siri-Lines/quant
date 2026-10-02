"""逐条对比两个 junit XML：测试名单 + 通过/失败状态必须完全一致。

用法: python cmp_junit.py <before.xml> <after.xml>
"""
import sys
import xml.etree.ElementTree as ET
from collections import Counter


def load(path):
    r = ET.parse(path).getroot()
    out = {}
    for tc in r.iter("testcase"):
        key = f"{tc.get('classname')}::{tc.get('name')}"
        s = tc.find("skipped")
        fl = tc.find("failure")
        er = tc.find("error")
        st = "skipped" if s is not None else ("failed" if (fl is not None or er is not None) else "passed")
        out[key] = st
    return out


def main():
    before = load(sys.argv[1])
    after = load(sys.argv[2])
    cb, ca = Counter(before.values()), Counter(after.values())
    print(f"BEFORE: {dict(cb)}  (total {len(before)})")
    print(f"AFTER : {dict(ca)}  (total {len(after)})")
    only_b = sorted(set(before) - set(after))
    only_a = sorted(set(after) - set(before))
    changed = sorted(k for k in set(before) & set(after) if before[k] != after[k])
    print(f"\n仅在 BEFORE 出现 (被删除/改名): {len(only_b)}")
    for k in only_b:
        print("   -", k, before[k])
    print(f"仅在 AFTER 出现 (新增/改名): {len(only_a)}")
    for k in only_a:
        print("   +", k, after[k])
    print(f"\n状态发生变化的测试: {len(changed)}")
    for k in changed:
        print(f"   ! {k}: {before[k]} -> {after[k]}")
    ok = (not only_b) and (not only_a) and (not changed)
    print("\nRESULT:", "IDENTICAL" if ok else "DIFFERS")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
