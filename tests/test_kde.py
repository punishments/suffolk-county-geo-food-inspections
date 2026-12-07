"""Mass conservation of the browser KDE implementation (dashboard/js/kde.js), checked in Node if available."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

KDE = Path(__file__).resolve().parents[1] / "dashboard" / "js" / "kde.js"
NODE = shutil.which("node")

# Runs the browser module in a window stub; prints the integrated mass in events.
SCRIPT = r"""
const fs = require('fs'); const vm = require('vm');
const src = fs.readFileSync(process.argv[1], 'utf8');
const ctx = { window: {} }; vm.createContext(ctx); vm.runInContext(src, ctx);
const K = ctx.window.SuffolkKDE;
const grid = { cell_m: 25, nx: 800, ny: 800 };
const w = new Float64Array(grid.nx * grid.ny); w[400 * grid.nx + 400] = 1;
const d = K.kde(w, grid, 500);
let s = 0; for (const v of d) s += v;
console.log(JSON.stringify({ events: s * Math.pow(grid.cell_m / 1000, 2) }));
"""


@pytest.mark.skipif(NODE is None, reason="node not installed")
def test_single_event_integrates_to_one():
    out = subprocess.run([NODE, "-e", SCRIPT, str(KDE)], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    total = json.loads(out.stdout.strip().splitlines()[-1])["events"]
    assert total == pytest.approx(1.0, rel=0.02)
