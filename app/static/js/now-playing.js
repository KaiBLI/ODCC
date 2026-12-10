// Now Playing: every station of the selected ensemble, refreshed every 10 seconds.
(function () {
  "use strict";
  var root = document.querySelector("[data-np]");
  if (!root) return;
  var grid = root.querySelector("[data-grid]");
  var summary = root.querySelector("[data-summary]");
  var updated = root.querySelector("[data-updated]");
  var empty = root.querySelector("[data-empty]");
  var search = root.querySelector("[data-search]");
  var mux = root.getAttribute("data-mux");
  var POLL_MS = 10000;
  var data = JSON.parse(document.getElementById("np-data").textContent);
  var skew = 0;          // server clock minus ours, for "for 3 min"
  var open = {};         // station number -> history expanded

  var STATUS = {
    on_air: { icon: "●", label: "On air" },
    no_metadata: { icon: "▲", label: "No metadata" },
    encoder_stopped: { icon: "✕", label: "Encoder stopped" },
    off_air: { icon: "○", label: "Off air" }
  };

  function esc(x) {
    return String(x == null ? "" : x).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function initials(name) {
    var p = String(name || "").trim().split(/\s+/);
    return (p.slice(0, 2).map(function (w) { return w[0] || ""; }).join("") || "♪").toUpperCase();
  }

  // A stable hue per station for the initials tile, from its number.
  function tileHue(n) { return (n * 47) % 360; }

  function clock(epoch) {
    var d = new Date(epoch * 1000);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function ago(epoch) {
    var s = Math.max(0, Math.round(Date.now() / 1000 + skew - epoch));
    if (s < 60) return "just now";
    var m = Math.round(s / 60);
    if (m < 60) return m + " min";
    var h = Math.floor(m / 60);
    return h + " h " + (m % 60) + " min";
  }

  function backOnAir(iso) {
    if (!iso) return "";
    var d = new Date(iso);
    var today = new Date();
    var sameDay = d.toDateString() === today.toDateString();
    var t = d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return "Back on air " + (sameDay ? "at " + t : d.toLocaleDateString([], { weekday: "short" }) + " " + t);
  }

  function nowLine(s) {
    if (s.status === "off_air") return '<p class="np-idle">' + esc(backOnAir(s.back_on_air) || "Off air") + "</p>";
    if (!s.title && !s.artist) return '<p class="np-idle">Nothing to show yet</p>';
    var out = '<p class="np-title" title="' + esc(s.title) + '">' + esc(s.title || s.artist) + "</p>";
    if (s.artist && s.title) out += '<p class="np-artist" title="' + esc(s.artist) + '">' + esc(s.artist) + "</p>";
    return out;
  }

  function card(s) {
    var st = STATUS[s.status] || STATUS.on_air;
    var logo = s.logo
      ? '<img class="np-logo" src="' + esc(s.logo) + '" alt="" loading="lazy">'
      : '<div class="np-logo np-initials" style="--h:' + tileHue(s.number) + '" aria-hidden="true">' + esc(initials(s.name)) + "</div>";
    var meta = [s.codec, s.bitrate ? s.bitrate + " kbps" : "", s.mode === "MANUAL" ? "Manual" : "Auto"]
      .filter(Boolean).map(esc).join(" · ");
    var song = (s.artist && s.title) ? s.artist + " - " + s.title : (s.title || "");
    var dls = s.dls && s.dls !== song && s.status !== "off_air"
      ? '<p class="np-dls"><span class="np-dls-tag">DLS</span> ' + esc(s.dls) + "</p>" : "";
    var since = s.since && s.status !== "off_air"
      ? '<span class="np-since" data-since="' + s.since + '" title="Since ' + esc(clock(s.since)) + '">' + esc(ago(s.since)) + "</span>" : "";
    var history = "";
    if (s.history && s.history.length) {
      history = '<details class="np-history"' + (open[s.number] ? " open" : "") + ' data-history="' + s.number + '">' +
        "<summary>Recently played <span>" + s.history.length + "</span></summary><ol>" +
        s.history.map(function (h) {
          return '<li><time>' + esc(clock(h.at)) + "</time><span>" +
            esc(h.artist && h.title ? h.artist + " – " + h.title : (h.title || h.artist)) + "</span></li>";
        }).join("") + "</ol></details>";
    }
    var badges = (s.secondary_of ? '<span class="np-badge">Secondary of ' + esc(s.secondary_of) + "</span>" : "") +
      (s.scheduled ? '<span class="np-badge">Scheduled</span>' : "");

    return '<article class="np-card np-' + s.status + '" data-key="' +
      esc((s.name + " " + s.shortlabel + " " + s.artist + " " + s.title + " " + s.dls).toLowerCase()) + '">' +
      '<div class="np-top">' + logo +
        '<div class="np-who"><h2 title="' + esc(s.name) + '">' + esc(s.name) + "</h2>" +
        '<p class="np-meta">' + meta + "</p></div>" +
        '<span class="np-status"><span aria-hidden="true">' + st.icon + "</span> " + st.label + "</span>" +
      "</div>" +
      '<div class="np-now">' + nowLine(s) + "</div>" +
      '<div class="np-foot">' + since + badges + "</div>" + dls + history +
      "</article>";
  }

  function renderSummary(d) {
    var c = d.counts || {};
    var parts = [["on_air", "on air"], ["no_metadata", "no metadata"], ["encoder_stopped", "encoder stopped"], ["off_air", "off air"]]
      .filter(function (p) { return c[p[0]]; })
      .map(function (p) {
        return '<span class="np-chip np-' + p[0] + '"><span aria-hidden="true">' + STATUS[p[0]].icon + "</span> <b>" +
          c[p[0]] + "</b> " + p[1] + "</span>";
      });
    if (!d.supervisor) parts.push('<span class="np-chip np-off_air" title="The PAD helper did not answer: encoder states are unknown.">Encoder states unknown</span>');
    summary.innerHTML = parts.join("");
  }

  function applyFilter() {
    var q = (search.value || "").trim().toLowerCase();
    grid.querySelectorAll(".np-card").forEach(function (el) {
      el.hidden = !!q && el.getAttribute("data-key").indexOf(q) < 0;
    });
  }

  function render(d) {
    data = d;
    skew = d.now - Date.now() / 1000;
    renderSummary(d);
    grid.innerHTML = d.stations.map(card).join("");
    empty.hidden = d.stations.length > 0;
    updated.textContent = "Updated " + new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    applyFilter();
  }

  grid.addEventListener("toggle", function (e) {
    var el = e.target.closest && e.target.closest("[data-history]");
    if (el) open[el.getAttribute("data-history")] = el.open;
  }, true);
  search.addEventListener("input", applyFilter);

  function poll() {
    fetch("/api/now-playing?mux=" + encodeURIComponent(mux), { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(render)
      .catch(function () { updated.textContent = "Could not refresh: retrying"; })
      .then(function () { setTimeout(poll, POLL_MS); });
  }

  // Keep "for N min" current between refreshes.
  setInterval(function () {
    grid.querySelectorAll("[data-since]").forEach(function (el) { el.textContent = ago(+el.getAttribute("data-since")); });
  }, 30000);

  render(data);
  setTimeout(poll, POLL_MS);
})();
