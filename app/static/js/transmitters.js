// Live status of EasyDABv2 transmitters: the Transmission page (every transmitter) and the
// Transmitters panel on the Multiplex page (this ensemble's). Reads /api/transmitters/status.
(function () {
  "use strict";
  var script = document.currentScript;
  var root = document.querySelector("[data-tx-scope]");
  if (!root) return;
  var scope = root.getAttribute("data-tx-scope");
  var mux = script && script.getAttribute("data-mux");
  var POLL_MS = 20000;
  var timer = null;
  var last = {};

  function url(fresh) {
    var q = [];
    if (scope === "mux") q.push("scope=mux");
    if (mux) q.push("mux=" + encodeURIComponent(mux));
    if (fresh) q.push("fresh=1");
    return "/api/transmitters/status" + (q.length ? "?" + q.join("&") : "");
  }

  function mhz(hz) {
    return hz == null ? "—" : (hz / 1e6).toFixed(3) + " MHz";
  }

  function set(el, name, text, title) {
    var node = el.querySelector('[data-live="' + name + '"]');
    if (!node) return;
    node.textContent = text;
    if (title !== undefined) node.title = title || "";
  }

  // Status always as icon + label, never colour alone.
  function state(el, kind, label, title) {
    var node = el.querySelector('[data-live="state"]');
    if (!node) return;
    var icons = { good: "●", warning: "▲", critical: "✕", muted: "○" };
    node.className = "odtx-state odtx-" + kind;
    node.textContent = "";
    var i = document.createElement("span");
    i.setAttribute("aria-hidden", "true");
    i.textContent = icons[kind] + " ";
    node.appendChild(i);
    node.appendChild(document.createTextNode(label));
    node.title = title || "";
  }

  function diff(el, name, differs) {
    var node = el.querySelector('[data-diff="' + name + '"]');
    if (node) node.hidden = !differs;
  }

  function inputValue(form, name) {
    var input = form.querySelector('[name="' + name + '"]');
    if (!input) return null;
    if (input.type === "checkbox") return input.checked;
    return input.value === "" ? null : Number(input.value);
  }

  function fillOnce(form, s) {
    if (!form || form.getAttribute("data-unset") !== "1") return;
    form.setAttribute("data-unset", "filled");
    form.querySelectorAll("[data-fill]").forEach(function (input) {
      var v = s[input.getAttribute("data-fill")];
      if (input.type === "checkbox") input.checked = !!v;
      else if (input.value === "") input.value = v;
    });
  }

  function show(el, s) {
    if (!s) return;
    if (!s.ok) {
      state(el, "critical", "Unreachable", s.error);
      ["eti", "frequency", "amplitude", "dac_current", "tii"].forEach(function (n) { set(el, n, "—"); });
      ["frequency", "source", "amplitude", "dac_current", "tii"].forEach(function (n) { diff(el, n, false); });
      set(el, "source", "—");
      return;
    }
    var problems = [];
    if (s.ifft_overflow === "active") problems.push("IFFT overflow");
    if (s.fir_clipped === "active") problems.push("FIR clipping");
    if (s.broadcasting) {
      state(el, problems.length ? "warning" : "good", problems.length ? "On air · " + problems.join(", ") : "On air",
            "RF front end " + s.rf_frontend + ", buffer " + s.buffer_pct + "%");
    } else if (s.rf_frontend === "off") {
      state(el, "muted", "RF off", "The RF front end is switched off.");
    } else {
      state(el, "warning", "Not broadcasting", "RF front end " + s.rf_frontend + ", ETI " + s.eti);
    }
    set(el, "eti", s.eti + (s.eti === "connected" ? " · buffer " + s.buffer_pct + "%" : ""), "From " + s.eti_remote + " (" + s.connection_mode + ")");
    set(el, "frequency", mhz(s.frequency_hz) + (s.block ? " · " + s.block : ""));
    set(el, "amplitude", String(s.amplitude));
    set(el, "dac_current", String(s.dac_current));
    set(el, "tii", s.tii_enabled ? "Main " + s.tii_main + " · Sub " + s.tii_sub : "Off");

    var form = el.querySelector("form.odtx-form");
    if (!form) return;
    fillOnce(form, s);
    var expected = Number(el.getAttribute("data-expected-hz"));
    diff(el, "frequency", expected > 0 && Math.abs(expected - s.frequency_hz) >= 1000);
    set(el, "source", s.eti_remote + " · " + s.connection_mode);
    var source = el.getAttribute("data-expected-source");
    diff(el, "source", !!source && (source !== s.eti_remote || s.connection_mode !== "client"));
    diff(el, "amplitude", inputValue(form, "amplitude") !== s.amplitude);
    diff(el, "dac_current", inputValue(form, "dac_current") !== s.dac_current);
    var on = inputValue(form, "tii_enabled");
    diff(el, "tii", on !== s.tii_enabled ||
         (on && (inputValue(form, "tii_main") !== s.tii_main || inputValue(form, "tii_sub") !== s.tii_sub)));
  }

  function load(fresh) {
    clearTimeout(timer);
    return fetch(url(fresh), { headers: { Accept: "application/json" } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (all) {
        last = all;
        root.querySelectorAll("[data-tx]").forEach(function (el) {
          show(el, all[el.getAttribute("data-tx")]);
        });
      })
      .catch(function () {
        root.querySelectorAll("[data-tx]").forEach(function (el) {
          state(el, "muted", "Status unavailable", "ODCC could not be asked for the status.");
        });
      })
      .then(function () { timer = setTimeout(load, POLL_MS); });
  }

  // Assigning a transmitter to a (different) ensemble writes to it and reboots it: confirm first.
  document.querySelectorAll("select[data-assigned]").forEach(function (sel) {
    sel.form.addEventListener("submit", function (e) {
      if (!sel.value || sel.value === sel.getAttribute("data-assigned")) return;
      var label = sel.options[sel.selectedIndex].text;
      if (!confirm("Assign this transmitter to " + label + "? It takes on the ensemble's settings and reboots: " +
                   "off air for a few seconds.")) e.preventDefault();
    });
  });

  // A new channel on the Multiplex page is written to the ensemble's transmitters: confirm first.
  var warning = document.getElementById("channel-tx-warning");
  var channel = document.getElementById("channel-pack");
  if (warning && channel && channel.form) {
    channel.form.addEventListener("submit", function (e) {
      var was = Array.prototype.find.call(channel.options, function (o) { return o.defaultSelected; });
      var port = channel.form.querySelector('[name="port_output"]');
      var changes = [];
      if (was && was.value !== channel.value) changes.push("channel to " + channel.options[channel.selectedIndex].text);
      if (port && port.value !== port.defaultValue) changes.push("ZMQ output port to " + port.value);
      if (!changes.length) return;
      var n = warning.getAttribute("data-tx-count");
      if (!confirm("Change the " + changes.join(" and the ") + "? It is written to this ensemble's " + n +
                   " transmitter(s) at once, and they reboot: off air for a few seconds.")) {
        e.preventDefault();
      }
    });
  }

  var refresh = root.querySelector("[data-refresh]");
  if (refresh) refresh.addEventListener("click", function () { load(true); });

  // Re-check the "differs" marks as the fields are edited.
  root.addEventListener("input", function (e) {
    var el = e.target.closest("[data-tx]");
    if (el) show(el, last[el.getAttribute("data-tx")]);
  });

  if (root.querySelector("[data-tx]")) load(false);
})();
