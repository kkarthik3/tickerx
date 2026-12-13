/* Platform data bridge for tredye-noti's order-block view (Phase 10). Takes the place of tredye-noti's
   live-feed.js with the same window.OBF_FEED interface (data, filter, ready, load, onUpdate, onStatus, status),
   so the view's own code runs unchanged. Differences:
   - data comes from the platform's /api/v1/orderflow/funnel (the same payload: a parity-tested port of
     tredye-noti's getOrderBlockFunnelSnapshot), fetched by the host page with the signed-in user's token;
   - reloads follow the platform's "orderflow:state" push (one per poll), in place of tredye-noti's SSE;
   - ?blocks=tredye|lab|both and ?agree=1 pick whose order block the charts draw and the agreement filter;
   - the platform's Animations setting also counts as "reduce motion" for the view. */
(function () {
  "use strict";
  var host = null;
  try { host = window.parent !== window && window.parent.__utpOrderFlow ? window.parent.__utpOrderFlow : null; } catch (e) { host = null; }
  var qs = new URLSearchParams(location.search);
  var blocks = /^(tredye|lab|both)$/.test(qs.get("blocks") || "") ? qs.get("blocks") : "tredye";
  var agreeOnly = qs.get("agree") === "1";

  // the platform's Animations: Off is "reduce motion" for the view's own checks
  if (window.matchMedia && host && host.motion) {
    var mm = window.matchMedia.bind(window);
    window.matchMedia = function (q) {
      if (/prefers-reduced-motion:\s*reduce/.test(q)) {
        var on = host.motion() === "reduced";
        return { matches: on, media: q, onchange: null, addEventListener: function () {}, removeEventListener: function () {},
                 addListener: function () {}, removeListener: function () {}, dispatchEvent: function () { return false; } };
      }
      return mm(q);
    };
  }

  var feed = window.OBF_FEED = {
    data: null, etag: "", onUpdate: null, onStatus: null,
    status: { state: "LIVE", mode: "rest" },
    filter: { sector: "ALL", side: "ALL", sort: "MAX_GAINS" },
    blocks: blocks, agreeOnly: agreeOnly
  };
  window.OBF_LOGOS = { v: "", m: {} };
  window.OB_PEEK = false;
  window.OB_LOCKED = 0;
  var ready;
  feed.ready = new Promise(function (r) { ready = r; });
  feed.chart = function () { return Promise.resolve(null); };

  function note(parts) {
    var el = document.getElementById("utpNote");
    if (!el) return;
    var txt = parts.filter(Boolean).join(" · ");
    el.hidden = !txt;
    el.innerHTML = txt;
  }

  function explain(d) {
    var m = (d && d.meta) || {}, u = m.universe || {}, b = m.blocks || {}, parts = [];
    if (m.sourceMode === "DEMO_REPLAY") parts.push("<b>Demo replay</b> data");
    if (d && d.stocks && d.stocks.length && !u.real_charts)
      parts.push("Charts are the view's <b>illustration</b>: real 5-minute candles and blocks need a live broker feed (Settings → Data Sources)");
    else if (blocks === "lab" && b.compared)
      parts.push("Drawing <b>market-lab</b>'s blocks" + (b.compared - b.labFound > 0 ? "; it found none on " + (b.compared - b.labFound) + " of " + b.compared + " charts, which keep Tredye's (marked)" : ""));
    else if (blocks === "both" && b.compared)
      parts.push("Tredye's block solid, <b>market-lab</b>'s dashed violet · both agree on " + (b.agree || 0) + " of " + b.compared);
    if (agreeOnly && d && d.stocks && !d.stocks.length) parts.push("No stock where Tredye and market-lab agree right now");
    note(parts);
  }

  var busy = false;
  function load(opts) {
    if (!host) {
      note(["Open this view from <b>Order Flow</b> in the platform"]);
      return Promise.resolve();
    }
    if (opts) {
      if (opts.sector !== undefined) feed.filter.sector = opts.sector;
      if (opts.side !== undefined) feed.filter.side = opts.side;
      if (opts.sort !== undefined) feed.filter.sort = opts.sort;
    }
    if (busy && !opts) return Promise.resolve();
    busy = true;
    var p = { sector: feed.filter.sector, side: feed.filter.side, sort: feed.filter.sort, blocks: blocks };
    if (agreeOnly) p.agree = "true";
    return host.funnel(p)
      .then(function (d) {
        feed.at = Date.now();
        explain(d);
        if (d && d.meta) {
          feed.status = { state: d.meta.sourceMode === "DEMO_REPLAY" ? "DEMO" : "LIVE", mode: "rest" };
          if (typeof feed.onStatus === "function") feed.onStatus(feed.status);
        }
        if (!d || !d.stocks || !d.stocks.length) return;
        if (!feed.data) { feed.data = d; ready(); }
        else if (feed.onUpdate) { feed.data = d; feed.onUpdate(d); }
      })
      .catch(function (err) {
        console.warn("OBF_FEED load error:", err);
        note(["Could not load order flow: " + String((err && err.message) || err).replace(/[<>&]/g, "")]);
      })
      .then(function () { busy = false; });
  }
  feed.load = load;
  load();

  // one reload per poll, as tredye-noti's SSE did (at most every 2.5 s; held while the tab is hidden)
  if (host && host.subscribe) {
    var lastReloadAt = 0, staleWhileHidden = false;
    host.subscribe(function () {
      var now = Date.now();
      if (now - lastReloadAt < 2500) return;
      if (document.hidden) { staleWhileHidden = true; return; }
      lastReloadAt = now;
      load();
    });
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && staleWhileHidden) { staleWhileHidden = false; lastReloadAt = Date.now(); load(); }
    });
  }
  setInterval(function () { if (!document.hidden) load(); }, 60000);
})();
