/* Presentation-only cues for confirmed live data. No transport or control logic. */
(() => {
  "use strict";
  const active = new Set();
  const last = new Map();
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  function cue(kind) {
    const lane = document.querySelector(".conveyor-effects");
    const now = performance.now();
    if (!lane || reduced.matches || document.hidden || active.has(kind) ||
        now - (last.get(kind) ?? -Infinity) < 500 || typeof lane.animate !== "function") return;
    const sweet = document.createElement("span");
    sweet.className = "conveyor-sweet " + kind;
    lane.append(sweet);
    active.add(kind);
    last.set(kind, now);
    const animation = sweet.animate([
      { transform: "translateX(0)", opacity: 0 },
      { opacity: 1, offset: .15 },
      { opacity: 1, offset: .8 },
      { transform: "translateX(" + Math.max(0, lane.clientWidth - 30) + "px)", opacity: 0 }
    ], { duration: 650, easing: "ease-out" });
    const clean = () => { sweet.remove(); active.delete(kind); };
    animation.finished.then(clean, clean);
    const stop = () => animation.cancel();
    reduced.addEventListener("change", stop, { once: true });
    animation.finished.then(() => reduced.removeEventListener("change", stop),
      () => reduced.removeEventListener("change", stop));
  }
  function live(snapshot) {
    return snapshot?.mock === false && snapshot.software_only !== true &&
      snapshot.operating_mode === "PRODUCTION";
  }
  window.CandyConveyor = Object.freeze({
    snapshot(previous, current, wasFresh) {
      if (!wasFresh || !live(previous) || !live(current) ||
          !Number.isSafeInteger(current.batch_id) || current.batch_id < 1 ||
          previous.batch_id !== current.batch_id || previous.session_id !== current.session_id ||
          previous.config_version !== current.config_version ||
          current.state !== "RUNNING") return;
      if (Number.isSafeInteger(previous.produced_total) && previous.produced_total >= 0 &&
          Number.isSafeInteger(current.produced_total) && current.produced_total > previous.produced_total) cue("production");
    },
    inspection(snapshot, result, fresh) {
      if (fresh && live(snapshot) && result.batch_id === snapshot.batch_id &&
          Number.isSafeInteger(result.job_id) && result.job_id > 0 &&
          Number.isSafeInteger(result.part_id) && result.part_id > 0 &&
          ["PASS", "FAIL"].includes(result.result ?? result.verdict)) cue("inspection");
    }
  });
})();
