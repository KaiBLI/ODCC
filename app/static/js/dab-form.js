// Offers only the codec, bitrate, sample-rate and protection choices that
// ODR-AudioEnc and ODR-DabMux accept. Used by the service and encoder forms;
// the server checks the same rules again on save.
(function () {
  var rules = window.ODCC_FORM_RULES || { uep: {}, sampleRates: {}, bitrates: {} };
  var form = document.querySelector("form[data-dab-form]");
  if (!form) return;

  function select(name) { return form.querySelector("select[name=" + name + "]"); }
  var modeSel = select("broadcast_mode");   // service forms
  var codecSel = select("codec");           // encoder form
  var bitrateSel = select("bitrate");
  var sampleSel = select("sample_rate");    // encoder form only
  var channelsSel = select("channels");     // encoder form only
  var stereoSel = select("stereo_mode");    // encoder form only
  var profileSel = select("protection_profile");
  var levelSel = select("protection");
  var formatHint = form.querySelector("[data-format-hint]");
  var protectionHint = form.querySelector("[data-protection-hint]");
  var channelHint = form.querySelector("[data-channel-hint]");
  var limits = rules.mp2ModeLimits || { sampleRate: 48000, monoOnly: [], stereoOnly: [] };
  var lastMode = null;

  function defaultStereoMode(m, channels) {
    if (channels === 1) return "mono";
    return m === "dab" ? "joint" : "stereo";
  }

  // Like restrict(), for options with text values.
  function restrictValues(sel, allowed, fallback) {
    Array.prototype.forEach.call(sel.options, function (o) {
      var ok = allowed.indexOf(o.value) !== -1;
      o.disabled = !ok;
      o.hidden = !ok;
    });
    if (sel.selectedOptions[0].disabled) sel.value = fallback;
  }

  function closest(allowed, current) {
    return allowed.reduce(function (best, v) {
      return Math.abs(v - current) < Math.abs(best - current) ? v : best;
    }, allowed[0]);
  }

  // Show only the numeric options in `allowed`; if the selection is no longer allowed, pick the nearest one.
  function restrict(sel, allowed) {
    if (!sel || !allowed || !allowed.length) return;
    Array.prototype.forEach.call(sel.options, function (o) {
      var ok = allowed.indexOf(parseInt(o.value, 10)) !== -1;
      o.disabled = !ok;
      o.hidden = !ok;
    });
    if (sel.selectedOptions[0].disabled) {
      sel.value = String(closest(allowed, parseInt(sel.value, 10)));
    }
  }

  function mode() {
    if (modeSel) return modeSel.value;
    if (codecSel) return codecSel.value === "mp2" ? "dab" : "dabplus";
    return "dabplus";
  }

  function update() {
    var m = mode();
    var notes = [];

    // Sample rate. The service forms don't show it: the server switches to 48 kHz if the mode needs it.
    var validRates = rules.sampleRates[m] || [48000];
    var rate;
    if (sampleSel) {
      restrict(sampleSel, validRates);
      rate = parseInt(sampleSel.value, 10);
    } else {
      rate = parseInt(form.dataset.sampleRate || "48000", 10);
      if (validRates.indexOf(rate) === -1) {
        notes.push("The encoder's " + rate + " Hz sample rate isn't valid for " +
                   (m === "dab" ? "MP2" : "DAB+") + "; it will be set to 48000 Hz.");
        rate = 48000;
      }
    }

    // Channel mode. MP2 maps it to --dabmode; DAB+ has no such setting, so it follows the channel count.
    var channelMode;
    if (channelsSel && stereoSel) {
      var channels = parseInt(channelsSel.value, 10);
      var origin = lastMode === null ? form.dataset.originalMode : lastMode;
      if (origin && origin !== m) {
        // Codec family changed: the old channel mode was no choice for the new one, so use the encoder default.
        stereoSel.value = defaultStereoMode(m, channels);
      }
      var modes = channels === 1 ? ["mono"] : (m === "dab" ? ["stereo", "joint", "dual"] : ["stereo"]);
      restrictValues(stereoSel, modes, defaultStereoMode(m, channels));
      channelMode = stereoSel.value;
      if (channelHint) {
        channelHint.textContent = m === "dab"
          ? "Sent to odr-audioenc as --dabmode=" + { stereo: "s", joint: "j", dual: "d", mono: "m" }[channelMode] + "."
          : "DAB+ has no channel-mode setting; it follows the channel count.";
      }
    } else {
      channelMode = form.dataset.mp2StereoMode ||
        defaultStereoMode(m, parseInt(form.dataset.channels || "2", 10));
    }
    lastMode = m;

    // Bitrate depends on codec and, for MP2, on sample rate and (at 48 kHz) mono versus stereo.
    var bitrates = m === "dab" ? (rules.bitrates.dab || {})[String(rate)] || [] : rules.bitrates.dabplus || [];
    if (m === "dab" && rate === limits.sampleRate) {
      var excluded = channelMode === "mono" ? limits.stereoOnly : limits.monoOnly;
      bitrates = bitrates.filter(function (b) { return excluded.indexOf(b) === -1; });
      notes.push(channelMode === "mono"
        ? "MP2 mono at 48 kHz goes up to 192 kbps."
        : "At 48 kHz, " + limits.monoOnly.join(", ") + " kbps are mono-only for MP2.");
    }
    var lockedUep = !profileSel && m === "dab" && form.dataset.protectionProfile === "UEP";
    if (lockedUep) {
      // Encoder form: the service uses UEP at a fixed level, so only bitrates with a UEP row at that level work.
      var lvl = parseInt(form.dataset.protectionLevel, 10);
      bitrates = bitrates.filter(function (b) { return (rules.uep[String(b)] || []).indexOf(lvl) !== -1; });
      notes.push("This service uses UEP level " + lvl + ", so only bitrates with a UEP level " + lvl +
                 " profile are offered. Change protection on the service page for others.");
    }
    restrict(bitrateSel, bitrates);
    if (m === "dab" && !lockedUep) {
      notes.push("MP2 at " + rate / 1000 + " kHz supports " + bitrates.join(", ") + " kbps.");
    }

    // Protection (service forms only).
    if (profileSel && levelSel) {
      var kbps = parseInt(bitrateSel.value, 10);
      var uepLevels = rules.uep[String(kbps)] || [];
      profileSel.querySelector("option[value=UEP]").disabled = m !== "dab" || uepLevels.length === 0;
      profileSel.querySelector("option[value=EEP_B]").disabled = kbps % 32 !== 0;
      if (profileSel.selectedOptions[0].disabled) profileSel.value = "EEP_A";

      var levels = profileSel.value === "UEP" ? uepLevels : [1, 2, 3, 4];
      Array.prototype.forEach.call(levelSel.options, function (o) {
        o.disabled = levels.indexOf(parseInt(o.value, 10)) === -1;
      });
      if (levelSel.selectedOptions[0].disabled && levels.length) {
        levelSel.value = String(closest(levels, parseInt(levelSel.value, 10)));
      }

      if (protectionHint) {
        if (m !== "dab") {
          protectionHint.textContent = "DAB+ uses EEP. UEP is only available for MP2.";
        } else if (uepLevels.length === 0) {
          protectionHint.textContent = "MP2 at " + kbps + " kbps has no UEP profile; use EEP.";
        } else if (profileSel.value === "UEP") {
          protectionHint.textContent = "UEP levels at " + kbps + " kbps: " + uepLevels.join(", ") + " (1 = strongest).";
        } else {
          protectionHint.textContent = "";
        }
      }
    }

    if (formatHint) formatHint.textContent = notes.join(" ");
  }

  [modeSel, codecSel, bitrateSel, sampleSel, channelsSel, stereoSel, profileSel].forEach(function (el) {
    if (el) el.addEventListener("change", update);
  });
  update();
})();
