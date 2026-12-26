"""Cała seria, kilka plików testów naraz:  .venv/Scripts/python.exe testy/seria.py [ile_naraz] [test_x …]"""
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TU = Path(__file__).resolve().parent


def jeden(m):
    t = time.time()
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", "-W", "ignore", "-m", "unittest", m], cwd=TU, env={**os.environ, "PYTHONUTF8": "1"},
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    s = r.stderr
    print(f"{'PASS' if not r.returncode else 'FAIL'} {m} {time.time() - t:.0f} s | {' | '.join(x for x in s.splitlines() if x.startswith(('Ran ', 'OK', 'FAILED')))}", flush=True)
    if r.returncode:
        print(s[s.find("\n====="):][:6000], flush=True)
    return r.returncode


if __name__ == "__main__":
    a = sys.argv[1:]
    n = int(a.pop(0)) if a and a[0].isdigit() else 3
    lista = a or sorted((p.stem for p in TU.glob("test_*.py")), key=lambda m: -(TU / (m + ".py")).stat().st_size)
    with ThreadPoolExecutor(n) as x:
        sys.exit(max(x.map(jeden, lista)))
