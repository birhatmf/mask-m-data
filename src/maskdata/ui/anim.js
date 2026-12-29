"use strict";
/* Başlıktaki "data": karakter yağmuru süzgeçten geçer, harfler tek tek açılır. */
(() => {
  const word = document.getElementById("data-word");
  if (!word) return;
  const letters = [...word.querySelectorAll("b")], canvas = word.querySelector("canvas"), g = canvas.getContext("2d");
  const still = matchMedia("(prefers-reduced-motion:reduce)");
  const CHARS = "0123456789@#%/.-TCŞĞİ";
  let frame = 0, next = 0;
  window.rain = () => {
    if (frame || still.matches) return;
    clearTimeout(next);
    const box = canvas.getBoundingClientRect(), base = word.getBoundingClientRect(), dpr = devicePixelRatio || 1;
    if (!box.width) return;
    canvas.width = box.width * dpr; canvas.height = box.height * dpr; g.scale(dpr, dpr);
    const floor = base.top - box.top + base.height * .2;  // süzgeç: harflerin hemen üstü
    const drops = [], done = [];
    letters.forEach((l, i) => {
      l.classList.add("veiled");
      const r = l.getBoundingClientRect(), x = r.left - box.left + r.width / 2;
      let last = 0;
      for (let n = 0; n < 7; n++) {
        const at = i * 190 + n * 85 + Math.random() * 60, fall = 360 + Math.random() * 140;
        drops.push({ x: x + (Math.random() - .5) * r.width * .8, at, fall, c: CHARS[Math.random() * CHARS.length | 0] });
        last = Math.max(last, at + fall);
      }
      done[i] = last;
    });
    const end = Math.max(...done) + 250, start = performance.now();
    const tick = (now) => {
      const t = now - start;
      g.clearRect(0, 0, box.width, box.height);
      g.font = "700 11px AH, system-ui"; g.textAlign = "center";
      for (const d of drops) {
        const p = (t - d.at) / d.fall;
        if (p < 0) continue;
        if (p < 1) { g.globalAlpha = .35 + .65 * p; g.fillStyle = "#0f5148"; g.fillText(d.c, d.x, p * p * floor); }
        else if (p < 1.4) { g.globalAlpha = (1.4 - p) / .4; g.fillStyle = "#14231f"; const s = (p - 1) * 14; g.fillRect(d.x - s - 1, floor - 2, 2, 2); g.fillRect(d.x + s - 1, floor - 2, 2, 2); }
      }
      g.globalAlpha = Math.min(1, t / 150, (end - t) / 250);
      g.fillStyle = "#ffe04a"; g.fillRect(0, floor, box.width, 3);
      letters.forEach((l, i) => { if (t >= done[i]) l.classList.remove("veiled"); });
      if (t < end) frame = requestAnimationFrame(tick);
      else { g.clearRect(0, 0, box.width, box.height); frame = 0; next = setTimeout(window.rain, 1400); }   // kısa bir aradan sonra yeniden
    };
    frame = requestAnimationFrame(tick);
  };
  word.closest("h1").addEventListener("mouseenter", () => window.rain());
  document.fonts.ready.then(() => window.rain());
})();
