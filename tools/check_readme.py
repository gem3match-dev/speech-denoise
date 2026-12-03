#!/usr/bin/env python3
"""Verify that the README summary matches tools/full24.json.

Run:  python tools/check_readme.py
Fails (exit 1) if the README summary line disagrees with the raw data.

This exists because the published page once said "0 worse" for a month
while the data had 5 regressions. Never hand-copy a summary again.
"""
import json, sys, os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "full24.json")
README = os.path.join(ROOT, "README.md")

d = json.load(open(DATA, encoding="utf-8"))
vals = [x["stoi_1.0"] for x in d]
improved = sum(1 for v in vals if v > 0)
worse = sum(1 for v in vals if v < 0)
worst = min(vals)
best = max(vals)
mean = sum(vals) / len(vals)
expected = f"{improved} improved / {worse} worse"

ok = True
readme = open(README, encoding="utf-8").read()
if expected not in readme:
    print(f"FAIL: README does not contain {expected!r}")
    ok = False
# Accept both ASCII hyphen and Unicode minus (U+2212), as READMEs vary.
if f"{abs(worst):.4f}" not in readme.replace(chr(0x2212), "-"):
    print(f"FAIL: README does not contain worst case magnitude {abs(worst):.4f}")
    ok = False

print(f"data:   {expected}, worst {worst:+.4f}, best {best:+.4f}, mean {mean:+.4f}")
print("OK" if ok else "README and data disagree - do not publish")
sys.exit(0 if ok else 1)
