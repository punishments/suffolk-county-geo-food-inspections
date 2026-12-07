/*
 * Kernel density estimation on a projected grid (EPSG:32618, metres).
 * Gaussian kernel with standard deviation = bandwidth (m); separable convolution over a fixed cell size.
 * Density is returned in events per km^2 so that maps and years share one unit.
 */
(function (global) {
  "use strict";

  function gaussian1D(sigmaCells) {
    const r = Math.max(1, Math.ceil(3 * sigmaCells));
    const k = new Float32Array(2 * r + 1);
    let s = 0;
    for (let i = -r; i <= r; i++) {
      const v = Math.exp(-(i * i) / (2 * sigmaCells * sigmaCells));
      k[i + r] = v;
      s += v;
    }
    for (let i = 0; i < k.length; i++) k[i] /= s; // sums to 1 so counts are conserved
    return { k, r };
  }

  // Convolve a (ny x nx) row-major grid with a separable kernel; mode = constant zero outside.
  function convolveSeparable(src, nx, ny, kern) {
    const { k, r } = kern;
    const tmp = new Float32Array(nx * ny);
    const out = new Float32Array(nx * ny);
    for (let y = 0; y < ny; y++) {
      const row = y * nx;
      for (let x = 0; x < nx; x++) {
        let acc = 0;
        const x0 = Math.max(0, x - r), x1 = Math.min(nx - 1, x + r);
        for (let xx = x0; xx <= x1; xx++) acc += src[row + xx] * k[xx - x + r];
        tmp[row + x] = acc;
      }
    }
    for (let y = 0; y < ny; y++) {
      const y0 = Math.max(0, y - r), y1 = Math.min(ny - 1, y + r);
      for (let x = 0; x < nx; x++) {
        let acc = 0;
        for (let yy = y0; yy <= y1; yy++) acc += tmp[yy * nx + x] * k[yy - y + r];
        out[y * nx + x] = acc;
      }
    }
    return out;
  }

  /**
   * weights: Float32Array(nx*ny) of event counts per cell.
   * Returns density in events per km^2 (cell area = (cellM/1000)^2).
   */
  function kde(weights, grid, bandwidthM) {
    const sigmaCells = Math.max(0.4, bandwidthM / grid.cell_m);
    const sm = convolveSeparable(weights, grid.nx, grid.ny, gaussian1D(sigmaCells));
    const areaKm2 = Math.pow(grid.cell_m / 1000, 2);
    for (let i = 0; i < sm.length; i++) sm[i] = sm[i] / areaKm2;
    return sm;
  }

  // Colour ramp: pale (isolated) to deep burgundy (concentrated). Alpha rises with intensity.
  const RAMP = [
    [0.00, 246, 242, 238, 0.00],
    [0.10, 244, 224, 214, 0.55],
    [0.30, 232, 168, 156, 0.75],
    [0.55, 188, 82, 86, 0.85],
    [0.80, 128, 30, 52, 0.92],
    [1.00, 70, 8, 30, 0.96]
  ];

  function rampColor(t) {
    if (t <= 0) return [0, 0, 0, 0];
    for (let i = 1; i < RAMP.length; i++) {
      if (t <= RAMP[i][0]) {
        const a = RAMP[i - 1], b = RAMP[i];
        const f = (t - a[0]) / (b[0] - a[0]);
        return [a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, a[3] + (b[3] - a[3]) * f,
                (a[4] + (b[4] - a[4]) * f) * 255];
      }
    }
    const l = RAMP[RAMP.length - 1];
    return [l[1], l[2], l[3], l[4] * 255];
  }

  /**
   * Paint density onto a canvas (row 0 = north). vmax sets the shared scale.
   * sqrt scaling lifts isolated occurrences so they remain visible but lighter.
   */
  function paint(canvas, density, grid, vmax) {
    canvas.width = grid.nx;
    canvas.height = grid.ny;
    const ctx = canvas.getContext("2d");
    const img = ctx.createImageData(grid.nx, grid.ny);
    const d = img.data;
    const inv = vmax > 0 ? 1 / vmax : 0;
    for (let row = 0; row < grid.ny; row++) {
      const iy = grid.ny - 1 - row;
      for (let x = 0; x < grid.nx; x++) {
        const v = density[iy * grid.nx + x];
        const t = Math.min(1, Math.sqrt(Math.max(0, v) * inv));
        const c = rampColor(t);
        const o = (row * grid.nx + x) * 4;
        d[o] = c[0]; d[o + 1] = c[1]; d[o + 2] = c[2]; d[o + 3] = c[3];
      }
    }
    ctx.putImageData(img, 0, 0);
    return canvas;
  }

  // Scale value: 99th percentile of positive cells (robust to single extreme cells)
  function scaleMax(density) {
    const vals = [];
    for (let i = 0; i < density.length; i++) if (density[i] > 0) vals.push(density[i]);
    if (!vals.length) return 1;
    vals.sort((a, b) => a - b);
    return vals[Math.floor(vals.length * 0.99)] || vals[vals.length - 1];
  }

  global.SuffolkKDE = { kde, paint, scaleMax, rampColor, RAMP, gaussian1D };
})(window);
