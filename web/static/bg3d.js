// 3D background: a slowly turning sphere of points above a rolling wave of points,
// drawn with a small perspective projection on a 2D canvas (no libraries).
(function () {
  const cv = document.getElementById("bg3d");
  if (!cv) return;
  const ctx = cv.getContext("2d");
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let W = 0, H = 0, DPR = 1, mx = 0, my = 0, tmx = 0, tmy = 0;

  // sphere points (Fibonacci lattice)
  const N = 900, sphere = [];
  for (let i = 0; i < N; i++) {
    const y = 1 - (i / (N - 1)) * 2, r = Math.sqrt(1 - y * y), th = i * 2.399963;
    sphere.push([Math.cos(th) * r, y, Math.sin(th) * r]);
  }
  // wave grid
  const GX = 64, GZ = 26, wave = [];
  for (let i = 0; i < GX; i++) for (let j = 0; j < GZ; j++) wave.push([(i / (GX - 1) - 0.5) * 9, (j / (GZ - 1)) * 6 - 1]);

  function resize() {
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    W = cv.clientWidth; H = cv.clientHeight;
    cv.width = W * DPR; cv.height = H * DPR;
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  }
  window.addEventListener("resize", resize);
  window.addEventListener("pointermove", (e) => { tmx = e.clientX / W - 0.5; tmy = e.clientY / H - 0.5; });
  resize();

  function proj(x, y, z, f) {
    const s = f / (f + z);
    return [W / 2 + x * s * Math.min(W, H) * 0.42, H / 2 + y * s * Math.min(W, H) * 0.42, s];
  }

  function frame(t) {
    t = t / 1000;
    mx += (tmx - mx) * 0.04; my += (tmy - my) * 0.04;
    ctx.clearRect(0, 0, W, H);
    const dim = document.body.classList.contains("in-app") ? 0.45 : 1;

    // sphere, offset to the right on wide screens
    const ay = t * 0.12 + mx * 0.8, ax = 0.35 + my * 0.5;
    const cy = Math.cos(ay), sy = Math.sin(ay), cx = Math.cos(ax), sx = Math.sin(ax);
    const ox = W > 900 ? 0.95 : 0, oy = -0.15, R = 0.62 + Math.sin(t * 0.6) * 0.015;
    for (const p of sphere) {
      let x = p[0] * cy - p[2] * sy, z = p[0] * sy + p[2] * cy, y = p[1];
      const y2 = y * cx - z * sx; z = y * sx + z * cx; y = y2;
      const [px, py, s] = proj(x * R + ox, y * R + oy, z * R, 2.6);
      const a = (0.3 + (1 - (z + 1) / 2) * 0.7) * dim;
      const hue = 160 + (p[1] + 1) * 40;  // green to blue
      ctx.fillStyle = `hsla(${hue},80%,62%,${a})`;
      ctx.fillRect(px, py, 2.1 * s, 2.1 * s);
    }

    // wave floor
    for (const [gx, gz] of wave) {
      const yv = 1.05 + Math.sin(gx * 0.9 + t * 0.8) * 0.08 + Math.cos(gz * 1.3 + t * 0.6) * 0.08;
      const x = gx + mx * 0.6, z = gz + 1.2;
      const [px, py, s] = proj(x * 0.42, yv, z, 2.2);
      if (px < -10 || px > W + 10 || py > H + 10) continue;
      const a = Math.max(0, 0.5 - gz * 0.07) * dim;
      ctx.fillStyle = `hsla(${200 + gx * 6},85%,65%,${a})`;
      ctx.fillRect(px, py, 1.5 * s, 1.5 * s);
    }
    if (!reduce) requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);
})();
