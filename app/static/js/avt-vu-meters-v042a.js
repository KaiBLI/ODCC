
(function(){
"use strict";

/*
  ODCC v0.42a
  Detects the existing LED segment containers in the service/encoder area
  and only changes their presentation. It does NOT calculate audio levels
  and does NOT replace the existing VU update logic.
*/

function visible(el) {
    if (!el || !el.getBoundingClientRect) return false;
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
}

function looksLikeMeter(el) {
    if (!visible(el)) return false;

    const kids = Array.from(el.children);
    if (kids.length < 8 || kids.length > 80) return false;

    const r = el.getBoundingClientRect();

    // Typical current ODCC segmented LED bars are wide and shallow.
    if (r.width < 65 || r.width > 500) return false;
    if (r.height < 2 || r.height > 28) return false;

    let small = 0;
    for (const k of kids) {
        const kr = k.getBoundingClientRect();
        if (kr.width <= 16 && kr.height <= 18) small++;
    }
    if (small < Math.max(6, Math.floor(kids.length * 0.65))) return false;

    // Restrict detection to encoder/service/dashboard areas.
    const scopeText = (
        (el.closest("tr, .service-row, .encoder, .encoder-box, .panel, section, div") || el)
        .innerText || ""
    ).slice(0, 700);

    if (!/(Encoder|AUDIO|READY|kbps|dB)/i.test(scopeText)) return false;

    return true;
}

function markMeter(el) {
    if (el.classList.contains("od42a-avt-meter")) return;

    el.classList.add("od42a-avt-meter");

    // Mark probable row wrapper.
    let row = el.parentElement;
    if (row && row.getBoundingClientRect().height <= 35) {
        row.classList.add("od42a-meter-row");

        // Mark probable dB element (usually text such as -2.9 dB)
        for (const ch of Array.from(row.children)) {
            if (ch === el) continue;
            const t = (ch.textContent || "").trim();
            if (/^-?\d+(?:\.\d+)?\s*dB$/i.test(t) || /dB/i.test(t)) {
                ch.classList.add("od42a-meter-db");
            }
        }
    }

    // Mark nearest compact encoder container.
    let p = el.parentElement;
    for (let i=0; p && i<5; i++, p=p.parentElement) {
        const txt = (p.innerText || "").slice(0,250);
        const pr = p.getBoundingClientRect();
        if (/Encoder\s*\d+/i.test(txt) && pr.height < 140 && pr.width < 700) {
            p.classList.add("od42a-encoder-box");
            break;
        }
    }
}

function scan() {
    // Search only reasonable containers; avoid touching the whole page indiscriminately.
    const candidates = document.querySelectorAll(
        "tr div, tr span, .service-row div, .service-row span, " +
        "[class*='encoder'] div, [class*='encoder'] span, " +
        "[class*='meter'] div, [class*='meter'] span, " +
        "[class*='vu'] div, [class*='vu'] span"
    );

    for (const el of candidates) {
        try {
            if (looksLikeMeter(el)) markMeter(el);
        } catch (_) {}
    }
}

function init() {
    scan();
    [100, 300, 750, 1500, 3000].forEach(ms => setTimeout(scan, ms));

    let pending = false;
    new MutationObserver(() => {
        if (pending) return;
        pending = true;
        requestAnimationFrame(() => {
            pending = false;
            scan();
        });
    }).observe(document.body, {childList:true, subtree:true, attributes:false});
}

if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, {once:true});
} else {
    init();
}
})();
