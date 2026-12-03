#!/usr/bin/env python3
"""Verify that the README and BENCHMARK summaries match tools/full24.json.

Run:  python tools/check_readme.py
Fails (exit 1) if any hand-maintained summary disagrees with the raw data.

This exists because the published page once said "0 worse" for a month
while the data had 5 regressions, and BENCHMARK.txt later drifted too
("17 of 24 improved" / "0 of 24 worse" against a real 18 and 1).
Never hand-copy a summary again.
"""
import json, sys, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "full24.json")
README = os.path.join(ROOT, "README.md")
BENCH = os.path.join(ROOT, "BENCHMARK.txt")

d = json.load(open(DATA, encoding="utf-8"))
vals = [x["stoi_1.0"] for x in d]
improved = sum(1 for v in vals if v > 0)
worse = sum(1 for v in vals if v < 0)
worst = min(vals)
best = max(vals)
mean = sum(vals) / len(vals)
expected = f"{improved} improved / {worse} worse"

def norm(s):
    return s.replace(chr(0x2212), "-")  # accept Unicode minus too

ok = True
readme = norm(open(README, encoding="utf-8").read())
if expected not in readme:
    print(f"FAIL: README does not contain {expected!r}")
    ok = False
if f"{abs(worst):.4f}" not in readme:
    print(f"FAIL: README does not contain worst case magnitude {abs(worst):.4f}")
    ok = False

# BENCHMARK.txt: check its threshold-based summary block if present
if os.path.exists(BENCH):
    bench = norm(open(BENCH, encoding="utf-8").read())
    m_imp = re.search(r"Improved\s*\(dSTOI > \+0\.005\)\s*(\d+) of 24", bench)
    m_wor = re.search(r"Worse\s*\(dSTOI < -0\.005\)\s*(\d+) of 24", bench)
    sig_imp = sum(1 for v in vals if v > 0.005)
    sig_wor = sum(1 for v in vals if v < -0.005)
    if m_imp and int(m_imp.group(1)) != sig_imp:
        print(f"FAIL: BENCHMARK improved {m_imp.group(1)} of 24, data says {sig_imp}")
        ok = False
    if m_wor and int(m_wor.group(1)) != sig_wor:
        print(f"FAIL: BENCHMARK worse {m_wor.group(1)} of 24, data says {sig_wor}")
        ok = False
    # worst run magnitude must appear in the BENCHMARK detail table
    if f"{abs(worst):.4f}" not in bench:
        print(f"FAIL: BENCHMARK does not contain worst magnitude {abs(worst):.4f}")
        ok = False

print(f"data:   {expected}, worst {worst:+.4f}, best {best:+.4f}, mean {mean:+.4f}")
print("OK" if ok else "summary files and data disagree - do not publish")
sys.exit(0 if ok else 1)
