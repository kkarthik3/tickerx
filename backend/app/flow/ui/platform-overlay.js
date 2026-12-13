/* Platform overlay for tredye-noti's order-block view (Phase 10). Loaded inside the view's own scope, after
   its modules, so it can wrap drawChartCanvas without editing tredye-noti's code: the original draws the
   chart, then this adds
   - in "Both" mode, market-lab's block as a dashed violet box from its candle to now, labelled LAB;
   - a tag naming whose block is drawn when it is market-lab's (LAB BLOCK), or Tredye's because market-lab
     found none on that side (NO LAB BLOCK · TREDYE);
   - an "✓ AGREE" tag when Tredye's and market-lab's blocks overlap.
   Tags sit on the side away from the view's legend. Nothing here changes levels, scores or alerts. */
(function () {
  const LAB = '167,139,250', AGREE = '45,212,191';
  const draw = drawChartCanvas;
  drawChartCanvas = function (ctx, s, g, opt) {
    draw(ctx, s, g, opt);
    try { platformMarks(ctx, s, g, opt || {}); } catch (e) { console.warn('platform overlay failed', e); }
  };

  function tag(ctx, x, y, txt, rgb, fs) {
    const w = ctx.measureText(txt).width + 8, h = fs + 5;
    ctx.fillStyle = 'rgba(4,7,11,.62)'; ctx.fillRect(x, y, w, h);
    ctx.strokeStyle = `rgba(${rgb},.7)`; ctx.lineWidth = 1; ctx.strokeRect(x + .5, y + .5, w - 1, h - 1);
    ctx.fillStyle = `rgba(${rgb},1)`; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText(txt, x + 4, y + 3);
    return w;
  }

  function platformMarks(ctx, s, g, opt) {
    const C = g.C, x = s.x;
    if (!C || !C.real || !x) return;
    const K = opt.k || 1, T = opt.T || 1, px = 1 / K, fs = opt.stack ? 9 : 6 * T;
    ctx.save();
    ctx.font = `700 ${fs}px ${FONT_NUM}`;
    if (x.lab && OBF_FEED.blocks === 'both') {
      const kb = x.lab.b + C.off, xa = Math.max(g.x0, g.xl(kb)), ya = g.y(x.lab.z[1]), yb = g.y(x.lab.z[0]);
      const h = Math.max(2, yb - ya), w = g.nowX - xa;
      if (w > 1) {
        ctx.save();
        ctx.beginPath(); ctx.rect(g.x0, g.yT - 2, g.nowX - g.x0, g.yB - g.yT + 4); ctx.clip();
        ctx.fillStyle = `rgba(${LAB},.10)`; ctx.fillRect(xa, ya, w, h);
        ctx.setLineDash([4, 3]); ctx.strokeStyle = `rgba(${LAB},.95)`; ctx.lineWidth = Math.max(px, 1.2);
        ctx.strokeRect(xa + px / 2, ya + px / 2, w - px, h - px); ctx.setLineDash([]);
        // a small "LAB" label on the box's left edge, above it when there is room
        const ly = ya - fs - 2 >= g.yT ? ya - fs - 2 : yb + 2;
        ctx.fillStyle = `rgba(${LAB},1)`; ctx.textAlign = 'left'; ctx.textBaseline = 'top'; ctx.fillText('LAB', xa + 2, ly);
        ctx.restore();
      }
    }
    const marks = [];
    if (x.src === 'lab') marks.push(['LAB BLOCK', LAB]);
    else if (x.src === 'tredye-fallback') marks.push(['NO LAB BLOCK · TREDYE', LAB]);
    if (s.agree) marks.push(['✓ AGREE', AGREE]);
    let tx = g.x0 + 3;
    const ty = s.side > 0 ? g.yB - fs - 8 : g.yT + 3;
    marks.forEach(([t, rgb]) => { tx += tag(ctx, tx, ty, t, rgb, fs) + 4; });
    ctx.restore();
  }
})();
