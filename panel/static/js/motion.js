/* MemCard Motion Engine — Obsidian Alive (zero dependencies) */
(function () {
  "use strict";

  function prefersReducedMotion() {
    if (document.documentElement.dataset.reducedMotion === "true") return true;
    return (
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    );
  }

  function animateShow(el, options) {
    if (!el) return Promise.resolve();
    el.hidden = false;
    el.classList.remove("is-exiting");
    if (prefersReducedMotion() || typeof el.animate !== "function") {
      return Promise.resolve();
    }
    const opts = options || {};
    const anim = el.animate(
      opts.keyframes || [
        { opacity: 0, transform: "translateY(-4px) scale(0.99)" },
        { opacity: 1, transform: "translateY(0) scale(1)" },
      ],
      {
        duration: opts.duration || 220,
        easing: opts.easing || "cubic-bezier(0.16, 1, 0.3, 1)",
        fill: "none",
      },
    );
    return anim.finished.catch(function () {});
  }

  function animateHide(el, onDone, options) {
    if (!el) {
      if (onDone) onDone();
      return Promise.resolve();
    }
    if (el.hidden) {
      if (onDone) onDone();
      return Promise.resolve();
    }
    if (prefersReducedMotion() || typeof el.animate !== "function") {
      el.hidden = true;
      el.classList.remove("is-exiting");
      if (onDone) onDone();
      return Promise.resolve();
    }
    const opts = options || {};
    el.classList.add("is-exiting");
    const anim = el.animate(
      opts.keyframes || [
        { opacity: 1, transform: "translateY(0) scale(1)" },
        { opacity: 0, transform: "translateY(-4px) scale(0.99)" },
      ],
      {
        duration: opts.duration || 160,
        easing: opts.easing || "cubic-bezier(0.4, 0, 1, 1)",
        fill: "forwards",
      },
    );
    return anim.finished
      .catch(function () {})
      .then(function () {
        el.hidden = true;
        el.classList.remove("is-exiting");
        if (typeof anim.cancel === "function") anim.cancel();
        if (onDone) onDone();
      });
  }

  function setVisible(el, show, options) {
    if (!el) return Promise.resolve();
    if (show) return animateShow(el, options);
    return animateHide(el, null, options);
  }

  window.MemCardMotion = {
    prefersReducedMotion: prefersReducedMotion,
    animateShow: animateShow,
    animateHide: animateHide,
    setVisible: setVisible,
  };
})();
