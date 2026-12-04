// Offers only the protection choices ODR-DabMux accepts for the current
// broadcast mode and bitrate. The server checks the same rules again on save.
(function () {
  var rules = window.ODCC_PROTECTION || { uep: {} };
  var form = document.querySelector("form[data-protection-form]");
  if (!form) return;

  var mode = form.querySelector("select[name=broadcast_mode]");
  var bitrate = form.querySelector("select[name=bitrate]");
  var profile = form.querySelector("select[name=protection_profile]");
  var level = form.querySelector("select[name=protection]");
  var hint = form.querySelector("[data-protection-hint]");
  if (!mode || !bitrate || !profile || !level) return;

  function closest(allowed, current) {
    return allowed.reduce(function (best, v) {
      return Math.abs(v - current) < Math.abs(best - current) ? v : best;
    }, allowed[0]);
  }

  function update() {
    var isMp2 = mode.value === "dab";
    var kbps = parseInt(bitrate.value, 10);
    var uepLevels = rules.uep[String(kbps)] || [];

    profile.querySelector("option[value=UEP]").disabled = !isMp2 || uepLevels.length === 0;
    profile.querySelector("option[value=EEP_B]").disabled = kbps % 32 !== 0;
    if (profile.selectedOptions[0].disabled) profile.value = "EEP_A";

    var allowed = profile.value === "UEP" ? uepLevels : [1, 2, 3, 4];
    Array.prototype.forEach.call(level.options, function (o) {
      o.disabled = allowed.indexOf(parseInt(o.value, 10)) === -1;
    });
    if (level.selectedOptions[0].disabled && allowed.length) {
      level.value = String(closest(allowed, parseInt(level.value, 10)));
    }

    if (hint) {
      if (!isMp2) {
        hint.textContent = "DAB+ uses EEP. UEP is only available for MP2.";
      } else if (uepLevels.length === 0) {
        hint.textContent = "MP2 at " + kbps + " kbps has no UEP profile; use EEP.";
      } else if (profile.value === "UEP") {
        hint.textContent = "UEP levels at " + kbps + " kbps: " + uepLevels.join(", ") + " (1 = strongest).";
      } else {
        hint.textContent = "";
      }
    }
  }

  [mode, bitrate, profile].forEach(function (el) { el.addEventListener("change", update); });
  update();
})();
