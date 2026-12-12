/* Переключение светлой и тёмной темы. Начальная тема ставится встроенным скриптом
   в <head> ещё до отрисовки, здесь только обработка кнопки. */
(function () {
  var root = document.documentElement;
  function apply(t) {
    root.classList.add("theme-switching");
    root.setAttribute("data-theme", t);
    try { localStorage.setItem("theme", t); } catch (e) {}
    document.querySelectorAll(".theme-toggle").forEach(function (b) {
      b.setAttribute("aria-label", t === "dark" ? "Включить светлую тему" : "Включить тёмную тему");
      b.title = b.getAttribute("aria-label");
    });
    setTimeout(function () { root.classList.remove("theme-switching"); }, 400);
  }
  document.addEventListener("click", function (e) {
    var b = e.target.closest(".theme-toggle");
    if (b) apply(root.getAttribute("data-theme") === "dark" ? "light" : "dark");
  });
  if (window.matchMedia) {
    window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", function (m) {
      var saved = null; try { saved = localStorage.getItem("theme"); } catch (e) {}
      if (!saved) root.setAttribute("data-theme", m.matches ? "dark" : "light");
    });
  }
})();

/* Оформление без влияния на работу системы: «набегание» чисел в плитках показателей
   и тонкая полоса прогресса прокрутки. */
(function () {
  var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;

  function countUp(el) {
    var node = el.firstChild;
    if (!node || node.nodeType !== 3) return;
    var text = node.nodeValue, m = text.match(/\d[\d\u00a0\u202f ]*(?:,\d+)?/);
    if (!m) return;
    var raw = m[0].trim(), dec = (raw.split(",")[1] || "").length;
    var target = parseFloat(raw.replace(/[\s\u00a0\u202f]/g, "").replace(",", "."));
    if (!isFinite(target) || target === 0) return;
    var sep = /\u00a0/.test(raw) ? "\u00a0" : (/\u202f/.test(raw) ? "\u202f" : " ");
    function fmt(v) {
      var parts = v.toFixed(dec).split(".");
      parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, sep);
      return parts.join(",");
    }
    var start = performance.now(), dur = 900;
    function step(t) {
      var k = Math.min(1, (t - start) / dur), e = 1 - Math.pow(1 - k, 3);
      node.nodeValue = text.replace(m[0].trim(), k < 1 ? fmt(target * e) : raw);
      if (k < 1) requestAnimationFrame(step);
    }
    requestAnimationFrame(step);
  }
  document.addEventListener("DOMContentLoaded", function () {
    if (!reduce) document.querySelectorAll(".kpi .value").forEach(countUp);
    var bar = document.createElement("div"); bar.className = "scroll-progress"; document.body.appendChild(bar);
    function sp() {
      var h = document.documentElement.scrollHeight - innerHeight;
      bar.style.setProperty("--sp", h > 0 ? scrollY / h : 0);
    }
    addEventListener("scroll", sp, { passive: true }); sp();
  });
})();

/* Подсказки на графиках: значение под курсором в стеклянной плашке. Данные для
   подсказки сервер кладёт в атрибут data-tip элементов графика (bank/charts.py). */
(function () {
  var tip, dot, cur = null;
  function ensure() {
    if (tip) return;
    tip = document.createElement("div"); tip.className = "chart-tip"; tip.setAttribute("role", "tooltip");
    dot = document.createElement("div"); dot.className = "chart-dot";
    document.body.append(tip, dot);
  }
  function place(el, x, y) {
    var r = el.getBoundingClientRect(), isPt = el.classList.contains("pt");
    var cx = isPt ? r.left + r.width / 2 : x, cy = isPt ? r.top + r.height / 2 : Math.min(y, r.top + 4);
    if (!isPt && r.height < r.width) cy = r.top + r.height / 2 - 4;   // горизонтальная полоса
    var w = tip.offsetWidth / 2 + 8;
    tip.style.left = Math.max(w, Math.min(innerWidth - w, cx)) + "px";
    tip.style.top = Math.max(tip.offsetHeight + 16, cy) + "px";
    if (isPt) { dot.style.left = cx + "px"; dot.style.top = cy + "px"; }
  }
  document.addEventListener("pointerover", function (e) {
    var el = e.target.closest && e.target.closest(".chart .tip");
    if (!el || el === cur) return;
    ensure(); cur = el;
    tip.textContent = el.getAttribute("data-tip");
    tip.classList.add("on");
    dot.classList.toggle("on", el.classList.contains("pt"));
    place(el, e.clientX, e.clientY);
  });
  document.addEventListener("pointermove", function (e) {
    if (cur && cur.classList.contains("bar") && !cur.contains(e.target)) return;
    if (cur) place(cur, e.clientX, e.clientY);
  }, { passive: true });
  document.addEventListener("pointerout", function (e) {
    if (!cur || cur.contains(e.relatedTarget)) return;
    var next = e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest(".chart .tip");
    if (next) return;
    cur = null; tip.classList.remove("on"); dot.classList.remove("on");
  });
  addEventListener("scroll", function () {
    if (cur) { cur = null; tip.classList.remove("on"); dot.classList.remove("on"); }
  }, { passive: true });
})();
