// The homepage's showcase: sections that rise into view, the stats counted up, the terminals
// typed out, the pictures picked by chips and the bench's jobs read out on hover. With reduced motion,
// everything is shown in place at once; without the script, the page is complete as it is.
(() => {
  "use strict";

  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
  const out = (k) => 1 - (1 - k) ** 3;
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const num = (n) => Math.round(n).toLocaleString("en-US");

  // Things to do as an element comes into view (once)
  const watch = (el, enter, options = { threshold: 0.2 }) => {
    if (!("IntersectionObserver" in window)) {
      enter();
      return;
    }
    const io = new IntersectionObserver((entries) => {
      if (entries[entries.length - 1].isIntersecting) {
        io.disconnect();
        enter();
      }
    }, options);
    io.observe(el);
  };

  function copy(button, text) {
    if (!navigator.clipboard) return;
    navigator.clipboard.writeText(text).then(() => {
      const icon = button.querySelector("i");
      if (icon) icon.className = "bi bi-clipboard-check";
      button.classList.add("gt-copied");
      setTimeout(() => {
        if (icon) icon.className = "bi bi-clipboard";
        button.classList.remove("gt-copied");
      }, 1600);
    });
  }

  /* ── Sections ─────────────────────────────────────────────────────────────────────────────── */

  // Each section's eyebrow: its number, a hill with its trig point, and its subject
  function eyebrows() {
    let n = 0;
    for (const section of document.querySelectorAll("section.gt-heading")) {
      const heading = section.querySelector(":scope > h2");
      if (!heading) continue;
      n += 1;
      const brow = document.createElement("div");
      brow.className = "gt-eyebrow";
      brow.setAttribute("aria-hidden", "true");
      brow.innerHTML =
        `<span class="gt-eyebrow-num">${String(n).padStart(2, "0")}</span>` +
        '<svg viewBox="0 0 46 14"><path d="M1 12.5C8 12.5 13 5 22 5S36 12.5 45 12.5"/>' +
        '<circle cx="22" cy="3" r="2.4"/></svg><span></span>';
      brow.lastChild.textContent = section.dataset.eyebrow || "";
      section.insertBefore(brow, heading);
    }
  }

  // Rising into place: the lead, the calls to action and the stats first, then each section's
  // parts (and each card) as they come into view
  function rise() {
    if (still || !("IntersectionObserver" in window)) return;
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          entry.target.classList.add("gt-in");
          io.unobserve(entry.target);
        }
      },
      { rootMargin: "0px 0px -8% 0px", threshold: 0.08 },
    );
    const arm = (el, delay) => {
      el.classList.add("gt-rise");
      el.style.setProperty("--gt-delay", String(delay));
      io.observe(el);
    };
    const content = document.getElementById("quarto-document-content");
    const lead = content && content.querySelector(":scope > p");
    const first = [lead, document.querySelector(".gt-cta"), document.querySelector(".gt-stats")];
    first.forEach((el, i) => {
      if (el) arm(el, 250 + i * 110);
    });
    for (const section of document.querySelectorAll("section.gt-heading")) {
      section.classList.add("gt-armed");
      let k = 0;
      for (const child of section.children) {
        const grid = child.matches(".gt-cards, .gt-proofs, .gt-formats")
          ? child
          : child.querySelector(":scope > .gt-cards, :scope > .gt-proofs, :scope > .gt-formats");
        if (grid) {
          const cols = grid.classList.contains("gt-formats") ? 5 : 3;
          Array.from(grid.children).forEach((card, j) => arm(card, (j % cols) * 70));
        } else {
          arm(child, Math.min(k, 4) * 80);
          k += 1;
        }
      }
    }
    // (And whatever else asks to: the hero's map)
    for (const el of document.querySelectorAll("[data-gt-rise]")) arm(el, 150);
    window.addEventListener("beforeprint", () => {
      for (const el of document.querySelectorAll(".gt-rise")) el.classList.add("gt-in");
    });
  }

  /* ── The stats ────────────────────────────────────────────────────────────────────────────── */

  function stats() {
    const bar = document.querySelector(".gt-stats");
    if (!bar || still) return;
    const nums = Array.from(bar.querySelectorAll(".gt-stat-num[data-count]")).map((el) => ({
      el,
      to: Number(el.dataset.count),
      prefix: el.dataset.prefix || "",
      suffix: el.dataset.suffix || "",
    }));
    const show = (n, v) => {
      n.el.textContent = n.prefix + num(v) + n.suffix;
    };
    for (const n of nums) show(n, 0);
    bar.style.setProperty("--gt-drawn", "0");
    watch(bar, () => {
      bar.style.setProperty("--gt-drawn", "1");
      const t0 = performance.now() + 450;
      const tick = (now) => {
        const k = clamp((now - t0) / 1600, 0, 1);
        for (const n of nums) show(n, n.to * out(k));
        if (k < 1) requestAnimationFrame(tick);
      };
      requestAnimationFrame(tick);
    });
  }

  /* ── The terminals ────────────────────────────────────────────────────────────────────────── */

  // The commands typed, and what they print shown a line at a time
  function terminals() {
    if (still) return;
    for (const term of document.querySelectorAll(".gt-term")) {
      const lines = Array.from(term.querySelectorAll(".gt-line")).map((el) => ({
        el,
        html: el.innerHTML,
        text: el.textContent,
        typed: el.classList.contains("gt-line-cmd"),
      }));
      if (!lines.length) continue;
      // (Each line keeps its height, wrapped or not, so the panel doesn't grow as it's typed)
      for (const line of lines) line.el.style.visibility = "hidden";
      const caret = document.createElement("span");
      caret.className = "gt-caret";
      watch(
        term,
        async () => {
          await sleep(250);
          for (const line of lines) {
            line.el.style.visibility = "";
            if (!line.typed) {
              await sleep(line.text.trim() ? 55 : 20);
              continue;
            }
            line.el.style.minHeight = `${line.el.getBoundingClientRect().height}px`;
            const dollar = line.el.querySelector(".gt-dollar");
            const typed = document.createTextNode("");
            line.el.replaceChildren(...(dollar ? [dollar] : []), typed, caret);
            await sleep(320);
            for (const ch of line.text.replace(/^\$ /, "")) {
              typed.data += ch;
              await sleep(12 + Math.random() * 24);
            }
            await sleep(260);
            line.el.innerHTML = line.html;
            line.el.style.minHeight = "";
          }
          lines[lines.length - 1].el.append(caret);
        },
        { threshold: 0.45 },
      );
    }
  }

  /* ── The app ──────────────────────────────────────────────────────────────────────────────── */

  // The hero's pictures, and the app's, one at a time, picked by the chips over them
  function shots() {
    for (const box of document.querySelectorAll(".gt-shots")) {
      const app = box.closest(".gt-app");
      const toggle = app && app.querySelector(".gt-shot-toggle");
      const figures = Array.from(box.querySelectorAll("figure"));
      if (!toggle || figures.length < 2) continue;
      const buttons = Array.from(toggle.querySelectorAll("button"));
      const pick = (i) => {
        figures.forEach((f, j) => f.classList.toggle("gt-shown", i === j));
        buttons.forEach((b, j) => b.setAttribute("aria-pressed", String(i === j)));
      };
      buttons.forEach((b, i) => b.addEventListener("click", () => pick(i)));
      toggle.hidden = false;
      box.classList.add("gt-tabbed");
      pick(0);
    }
  }

  /* ── The bench ────────────────────────────────────────────────────────────────────────────── */

  // Each job, read out as it's pointed at
  function bench() {
    for (const plot of document.querySelectorAll(".gt-bench")) {
      const readout = plot.querySelector(".gt-bench-hover");
      if (!readout) continue;
      const idle = readout.textContent;
      for (const dot of plot.querySelectorAll(".gt-dot")) {
        dot.addEventListener("mouseenter", () => {
          readout.textContent = dot.getAttribute("title");
        });
        dot.addEventListener("mouseleave", () => {
          readout.textContent = idle;
        });
      }
    }
  }

  /* ── Setting it all up ────────────────────────────────────────────────────────────────────── */

  for (const button of document.querySelectorAll("[data-copy]")) {
    button.addEventListener("click", () => copy(button, button.dataset.copy));
  }
  eyebrows();
  rise();
  stats();
  terminals();
  shots();
  bench();
})();
