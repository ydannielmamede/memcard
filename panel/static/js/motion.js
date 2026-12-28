/* MemCard Motion Engine — Obsidian Alive (zero dependencies) */
(function () {
  "use strict";

  const EASE_OUT_EXPO = "cubic-bezier(0.16, 1, 0.3, 1)";
  const EASE_EXIT = "cubic-bezier(0.4, 0, 1, 1)";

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
        { opacity: 0, transform: "translateY(-6px) scale(0.99)" },
        { opacity: 1, transform: "translateY(0) scale(1)" },
      ],
      {
        duration: opts.duration || 220,
        easing: opts.easing || EASE_OUT_EXPO,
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
        { opacity: 0, transform: "translateY(-4px) scale(0.985)" },
      ],
      {
        duration: opts.duration || 150,
        easing: opts.easing || EASE_EXIT,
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

  function collapseAndRemove(el, duration) {
    if (!el || !el.isConnected) return;
    if (prefersReducedMotion() || typeof el.animate !== "function") {
      el.remove();
      return;
    }
    const rect = el.getBoundingClientRect();
    const cs = window.getComputedStyle(el);
    el.style.overflow = "hidden";
    el.style.pointerEvents = "none";
    const anim = el.animate(
      [
        {
          opacity: 1,
          transform: "translateX(0) scale(1)",
          height: rect.height + "px",
          paddingTop: cs.paddingTop,
          paddingBottom: cs.paddingBottom,
          marginBottom: cs.marginBottom,
        },
        {
          opacity: 0,
          transform: "translateX(14px) scale(0.96)",
          height: "0px",
          paddingTop: "0px",
          paddingBottom: "0px",
          marginBottom: "0px",
        },
      ],
      {
        duration: duration || 190,
        easing: EASE_EXIT,
        fill: "forwards",
      },
    );
    anim.finished
      .catch(function () {})
      .then(function () {
        el.remove();
      });
  }

  // Aprimoramento automático de <details> (exceto menus flutuantes .action-menu)
  function enhanceDetailsElement(details) {
    if (!details || details.dataset.mcEnhanced === "true") return;
    if (details.classList.contains("action-menu")) return;
    const summary = details.querySelector(":scope > summary");
    if (!summary) return;
    details.dataset.mcEnhanced = "true";

    let currentAnim = null;

    summary.addEventListener("click", function (ev) {
      if (prefersReducedMotion() || typeof details.animate !== "function") return;
      ev.preventDefault();

      if (currentAnim) {
        currentAnim.cancel();
        currentAnim = null;
      }

      const isOpen = details.open;
      details.style.overflow = "hidden";

      if (!isOpen) {
        const startHeight = details.offsetHeight;
        details.open = true;
        const endHeight = details.scrollHeight;
        details.dataset.mcState = "opening";
        currentAnim = details.animate(
          { height: [startHeight + "px", endHeight + "px"] },
          { duration: 240, easing: EASE_OUT_EXPO },
        );
        currentAnim.onfinish = function () {
          details.style.overflow = "";
          details.style.height = "";
          delete details.dataset.mcState;
          currentAnim = null;
        };
        currentAnim.oncancel = function () {
          details.style.overflow = "";
          details.style.height = "";
          delete details.dataset.mcState;
        };
      } else {
        const startHeight = details.offsetHeight;
        const summaryStyle = window.getComputedStyle(summary);
        const endHeight =
          summary.offsetHeight +
          parseFloat(summaryStyle.marginTop || "0") +
          parseFloat(summaryStyle.marginBottom || "0") +
          2;
        details.dataset.mcState = "closing";
        currentAnim = details.animate(
          { height: [startHeight + "px", endHeight + "px"] },
          { duration: 180, easing: EASE_OUT_EXPO },
        );
        currentAnim.onfinish = function () {
          details.open = false;
          details.style.overflow = "";
          details.style.height = "";
          delete details.dataset.mcState;
          currentAnim = null;
        };
        currentAnim.oncancel = function () {
          details.style.overflow = "";
          details.style.height = "";
          delete details.dataset.mcState;
        };
      }
    });
  }

  function enhanceAllDetails() {
    document.querySelectorAll("details").forEach(enhanceDetailsElement);
  }

  // Toast API compartilhada com a estética do app Desktop
  const TOAST_ICONS = {
    success: "✓",
    warning: "△",
    error: "✕",
    info: "ℹ",
  };

  function getToastStack() {
    let stack = document.getElementById("toast-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.id = "toast-stack";
      stack.className = "toast-stack";
      stack.setAttribute("aria-live", "polite");
      stack.setAttribute("aria-label", "Notificações");
      document.body.appendChild(stack);
    }
    return stack;
  }

  function pushToast(tone, message, durationMs) {
    const raw = String(message || "").trim();
    if (!raw) return null;
    const safeTone = TOAST_ICONS[tone] ? tone : "info";
    const ttl =
      typeof durationMs === "number"
        ? durationMs
        : safeTone === "error" || safeTone === "warning"
          ? 7000
          : 4500;
    const stack = getToastStack();

    while (stack.children.length >= 4) {
      stack.firstElementChild.remove();
    }

    const item = document.createElement("div");
    item.className = "toast-item toast-" + safeTone;
    item.setAttribute("role", safeTone === "error" ? "alert" : "status");

    const icon = document.createElement("span");
    icon.className = "toast-icon";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = TOAST_ICONS[safeTone];

    const text = document.createElement("span");
    text.className = "toast-message";
    text.textContent = raw.length > 220 ? raw.slice(0, 217).trimEnd() + "…" : raw;

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Fechar notificação");
    closeBtn.textContent = "×";

    item.appendChild(icon);
    item.appendChild(text);
    item.appendChild(closeBtn);

    let progressBar = null;
    let remaining = ttl;
    let startedAt = Date.now();
    let timer = null;
    let dismissed = false;

    function dismiss() {
      if (dismissed) return;
      dismissed = true;
      if (timer) clearTimeout(timer);
      collapseAndRemove(item, 190);
    }

    closeBtn.addEventListener("click", dismiss);

    if (ttl > 0) {
      progressBar = document.createElement("span");
      progressBar.className = "toast-progress";
      progressBar.setAttribute("aria-hidden", "true");
      progressBar.style.animationDuration = ttl + "ms";
      item.appendChild(progressBar);

      timer = setTimeout(dismiss, ttl);

      item.addEventListener("mouseenter", function () {
        if (timer) {
          clearTimeout(timer);
          timer = null;
          remaining = Math.max(0, remaining - (Date.now() - startedAt));
        }
        item.classList.add("is-paused");
      });

      item.addEventListener("mouseleave", function () {
        item.classList.remove("is-paused");
        if (!dismissed && remaining > 0) {
          startedAt = Date.now();
          timer = setTimeout(dismiss, remaining);
        }
      });
    }

    stack.appendChild(item);
    return { element: item, dismiss: dismiss };
  }

  function enhanceCardsStagger() {
    const cards = document.querySelectorAll("#games-grid .game-card");
    cards.forEach(function (card, idx) {
      card.style.setProperty("--stagger-idx", String(Math.min(idx, 12)));
    });
  }

  function init() {
    enhanceAllDetails();
    enhanceCardsStagger();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  window.MemCardMotion = {
    prefersReducedMotion: prefersReducedMotion,
    animateShow: animateShow,
    animateHide: animateHide,
    setVisible: setVisible,
    collapseAndRemove: collapseAndRemove,
    enhanceDetails: enhanceAllDetails,
  };

  window.MemCardToast = {
    push: pushToast,
    success: function (msg, ttl) { return pushToast("success", msg, ttl); },
    warning: function (msg, ttl) { return pushToast("warning", msg, ttl); },
    error: function (msg, ttl) { return pushToast("error", msg, ttl); },
    info: function (msg, ttl) { return pushToast("info", msg, ttl); },
  };
})();
