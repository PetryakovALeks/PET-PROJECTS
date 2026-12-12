/* Мелкие улучшения интерфейса. Без JavaScript всё работает, просто проще выглядит.
   1. «обновлено N минут назад» пересчитывается раз в 30 секунд, пока страница открыта. */
(function () {
  "use strict";

  /* ---------- 1. метки свежести данных (правила склонения те же, что в bank/insights.py) */
  function plural(n, one, few, many) {
    n = Math.abs(n) % 100;
    var n1 = n % 10;
    if (n1 === 1 && n !== 11) return one;
    if (n1 >= 2 && n1 <= 4 && (n < 12 || n > 14)) return few;
    return many;
  }
  function ago(sec) {
    sec = Math.max(0, Math.floor(sec));
    if (sec < 60) return "только что";
    var m = Math.floor(sec / 60);
    if (m < 60) return m + " " + plural(m, "минуту", "минуты", "минут") + " назад";
    var h = Math.floor(m / 60);
    if (h < 24) return h + " " + plural(h, "час", "часа", "часов") + " назад";
    var d = Math.floor(h / 24);
    return d + " " + plural(d, "день", "дня", "дней") + " назад";
  }
  function tick() {
    document.querySelectorAll("time.ago[datetime]").forEach(function (t) {
      var at = Date.parse(t.getAttribute("datetime"));
      if (!isNaN(at)) t.textContent = (t.dataset.label || "обновлено") + " " + ago((Date.now() - at) / 1000);
    });
  }
  tick();
  setInterval(tick, 30000);
  window.bankUi = { ago: ago, refreshStamps: tick };
})();

/* 2. Заглушки при переходе на другую страницу. Если сервер отвечает дольше 150 мс
      (тяжёлый прогноз, модели), карточки сразу превращаются в «кости» из app.css
      (.content.loading), чтобы было видно, что страница грузится, а не зависла. */
(function () {
  "use strict";
  var timer = null;
  function soon() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var c = document.querySelector(".content");
      if (c) c.classList.add("loading");
    }, 150);
  }
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest("a[href]");
    if (!a || a.target || a.hasAttribute("download")) return;
    var url = new URL(a.href, location.href);
    if (url.origin !== location.origin || /\.(xlsx|docx|pdf|csv)$/i.test(url.pathname)) return;
    if (url.pathname === location.pathname && url.search === location.search) return;   // якорь на этой же странице
    if (url.pathname.indexOf("/admin/") === 0 || url.pathname.indexOf("/api/") === 0) return;
    soon();
  });
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (e.defaultPrevented || f.hasAttribute("data-auto") || (f.method || "get").toLowerCase() !== "get") return;
    soon();
  });
  // возврат кнопкой «Назад» показывает страницу из кэша браузера: снимаем заглушки
  window.addEventListener("pageshow", function () {
    clearTimeout(timer);
    var c = document.querySelector(".content");
    if (c) c.classList.remove("loading");
  });
})();

/* 3. Меню пользователя (details.usermenu): закрывается щелчком мимо и клавишей Esc. */
(function () {
  "use strict";
  document.addEventListener("click", function (e) {
    document.querySelectorAll("details.usermenu[open]").forEach(function (d) {
      if (!d.contains(e.target)) d.open = false;
    });
  });
  document.addEventListener("keydown", function (e) {
    if (e.key !== "Escape") return;
    document.querySelectorAll("details.usermenu[open]").forEach(function (d) {
      d.open = false;
      d.querySelector("summary").focus();
    });
  });
})();

/* 4. Подтверждение долгих действий. Кнопка (или форма) с атрибутом data-confirm перед
      отправкой показывает окно с этим текстом; data-confirm-ok - надпись на кнопке согласия.
      Без JavaScript форма отправляется сразу, как раньше. */
(function () {
  "use strict";
  var dlg = null, pending = null;
  function build() {
    dlg = document.createElement("dialog");
    dlg.className = "modal glass-pop";
    dlg.setAttribute("aria-labelledby", "modal-title");
    dlg.innerHTML = '<form method="dialog"><h2 id="modal-title">Подтвердите действие</h2><p class="modal-text"></p>' +
      '<div class="modal-actions"><button class="btn light" value="cancel">Отмена</button>' +
      '<button class="btn" value="ok">Продолжить</button></div></form>';
    document.body.appendChild(dlg);
    dlg.addEventListener("close", function () {
      var p = pending; pending = null;
      if (dlg.returnValue !== "ok" || !p) return;
      p.form.dataset.confirmed = "1";
      if (p.form.requestSubmit) p.form.requestSubmit(p.submitter || undefined); else p.form.submit();
    });
    dlg.addEventListener("click", function (e) { if (e.target === dlg) dlg.close("cancel"); });  // щелчок по фону
  }
  document.addEventListener("submit", function (e) {
    var form = e.target, btn = e.submitter;
    var text = (btn && btn.dataset.confirm) || form.dataset.confirm;
    if (!text || !window.HTMLDialogElement) return;
    if (form.dataset.confirmed) { delete form.dataset.confirmed; return; }
    e.preventDefault();
    if (!dlg) build();
    pending = { form: form, submitter: btn };
    dlg.querySelector(".modal-text").textContent = text;
    dlg.querySelector('[value="ok"]').textContent = (btn && btn.dataset.confirmOk) || form.dataset.confirmOk || "Продолжить";
    dlg.returnValue = "";
    dlg.showModal();
    dlg.querySelector('[value="ok"]').focus();
  }, true);
})();
