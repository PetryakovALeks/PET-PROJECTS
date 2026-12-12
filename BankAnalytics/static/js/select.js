/* Выпадающие списки в стиле приложения вместо системных.

   Раскрытый <select> рисует сама операционная система (в Windows - синяя подсветка и прямые
   углы), стилями его не поменять. Поэтому рядом с каждым <select> ставится кнопка, а список
   вариантов показывается своим элементом. Настоящий <select> остаётся в форме (скрытым):
   именно его значение уходит на сервер, и при выборе на нём срабатывает событие change, так что
   автообновление фильтров (filters.js) и обычная отправка форм работают как раньше.

   Клавиатура: Enter, пробел, стрелки - открыть; стрелки, Home/End, первая буква - перейти;
   Enter - выбрать; Esc - закрыть; Tab - закрыть и уйти дальше.
   Пропускаются списки с атрибутом multiple или data-native. Без JavaScript всё как было. */
(function () {
  "use strict";
  var seq = 0, open = null;   // open = {sel, btn, list, items, active}

  function label(select) {
    var o = select.options[select.selectedIndex];
    return o ? o.text : "";
  }

  function enhance(select) {
    if (select.dataset.enhanced || select.multiple || select.hasAttribute("data-native")) return;
    select.dataset.enhanced = "1";
    var id = "sel-" + (++seq);
    var w = select.offsetWidth;   // ширина системного списка: кнопка не должна быть уже
    var wrap = document.createElement("span");
    wrap.className = "sel";
    select.parentNode.insertBefore(wrap, select);
    wrap.appendChild(select);
    select.tabIndex = -1;
    select.setAttribute("aria-hidden", "true");
    var btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sel-btn";
    btn.id = id + "-btn";
    btn.setAttribute("role", "combobox");
    btn.setAttribute("aria-haspopup", "listbox");
    btn.setAttribute("aria-expanded", "false");
    btn.setAttribute("aria-controls", id + "-list");
    // подпись поля: <label> рядом (так устроены фильтры) или name
    var lab = select.id && document.querySelector('label[for="' + select.id + '"]');
    if (!lab && wrap.previousElementSibling && wrap.previousElementSibling.tagName === "LABEL") lab = wrap.previousElementSibling;
    if (lab) { if (!lab.id) lab.id = id + "-label"; btn.setAttribute("aria-labelledby", lab.id + " " + btn.id); }
    btn.innerHTML = '<span class="sel-val"></span><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>';
    btn.querySelector(".sel-val").textContent = label(select);
    if (select.disabled) btn.disabled = true;
    wrap.appendChild(btn);
    if (w && !wrap.classList.contains("block")) btn.style.minWidth = w + "px";
    select._selBtn = btn;
    select._selId = id;
    select.addEventListener("change", function () { btn.querySelector(".sel-val").textContent = label(select); });
    btn.addEventListener("click", function () { open && open.sel === select ? close() : show(select); });
    btn.addEventListener("keydown", function (e) { onKey(e, select); });
  }

  function show(select) {
    close();
    var btn = select._selBtn;
    var list = document.createElement("ul");
    list.className = "sel-list glass-pop";
    list.id = select._selId + "-list";
    list.setAttribute("role", "listbox");
    list.tabIndex = -1;
    var items = [];
    Array.prototype.forEach.call(select.options, function (o, i) {
      var li = document.createElement("li");
      li.id = select._selId + "-opt-" + i;
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", i === select.selectedIndex ? "true" : "false");
      if (o.disabled) li.setAttribute("aria-disabled", "true");
      li.textContent = o.text || " ";
      li.addEventListener("mousedown", function (e) { e.preventDefault(); });   // фокус остаётся на кнопке
      li.addEventListener("click", function () { if (!o.disabled) choose(i); });
      li.addEventListener("mousemove", function () { setActive(i); });
      list.appendChild(li);
      items.push(li);
    });
    document.body.appendChild(list);
    open = { sel: select, btn: btn, list: list, items: items, active: -1 };
    btn.setAttribute("aria-expanded", "true");
    btn.classList.add("on");
    place();
    setActive(Math.max(select.selectedIndex, 0), true);
  }

  // список живёт в <body> (иначе его обрезали бы карточки), поэтому ставим его по кнопке
  function place() {
    if (!open) return;
    var r = open.btn.getBoundingClientRect(), l = open.list;
    l.style.minWidth = r.width + "px";
    l.style.left = Math.max(8, Math.min(r.left, innerWidth - l.offsetWidth - 8)) + "px";
    var below = innerHeight - r.bottom - 12, above = r.top - 12;
    var up = l.offsetHeight > below && above > below;
    l.style.maxHeight = Math.max(160, Math.min(320, up ? above : below)) + "px";
    l.style.top = (up ? r.top - l.offsetHeight - 6 : r.bottom + 6) + "px";
    l.classList.toggle("up", up);
  }

  function setActive(i, scroll) {
    if (!open || i < 0 || i >= open.items.length) return;
    if (open.active >= 0) open.items[open.active].classList.remove("active");
    open.active = i;
    var li = open.items[i];
    li.classList.add("active");
    open.btn.setAttribute("aria-activedescendant", li.id);
    if (scroll) li.scrollIntoView({ block: "nearest" });
  }

  function choose(i) {
    var s = open.sel;
    close();
    s._selBtn.focus();
    if (s.selectedIndex === i) return;
    s.selectedIndex = i;
    s.dispatchEvent(new Event("input", { bubbles: true }));
    s.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function close() {
    if (!open) return;
    open.list.remove();
    open.btn.setAttribute("aria-expanded", "false");
    open.btn.removeAttribute("aria-activedescendant");
    open.btn.classList.remove("on");
    open = null;
  }

  function step(from, dir) {
    var n = open.items.length, i = from;
    for (var k = 0; k < n; k++) {
      i += dir;
      if (i < 0 || i >= n) return from;
      if (!open.sel.options[i].disabled) return i;
    }
    return from;
  }

  function onKey(e, select) {
    var isOpen = open && open.sel === select;
    var k = e.key;
    if (!isOpen) {
      if (k === "Enter" || k === " " || k === "ArrowDown" || k === "ArrowUp" || (k === "ArrowDown" && e.altKey)) {
        e.preventDefault();
        show(select);
      }
      return;
    }
    if (k === "ArrowDown") { e.preventDefault(); setActive(step(open.active, 1), true); }
    else if (k === "ArrowUp") { e.preventDefault(); setActive(step(open.active, -1), true); }
    else if (k === "Home") { e.preventDefault(); setActive(step(-1, 1), true); }
    else if (k === "End") { e.preventDefault(); setActive(step(open.items.length, -1), true); }
    else if (k === "Enter" || k === " ") { e.preventDefault(); choose(open.active); }
    else if (k === "Escape") { e.preventDefault(); close(); }
    else if (k === "Tab") { close(); }
    else if (k.length === 1 && /\S/.test(k)) {
      // переход к следующему варианту на эту букву
      var n = open.items.length, low = k.toLowerCase();
      for (var j = 1; j <= n; j++) {
        var idx = (open.active + j) % n;
        if (open.sel.options[idx].text.trim().toLowerCase().indexOf(low) === 0) { setActive(idx, true); break; }
      }
    }
  }

  document.addEventListener("mousedown", function (e) {
    if (open && !open.list.contains(e.target) && !open.btn.contains(e.target)) close();
  });
  addEventListener("resize", close);
  addEventListener("scroll", function (e) { if (open && !open.list.contains(e.target)) place(); }, true);

  function scan(root) {
    if (root.tagName === "SELECT") enhance(root);
    else if (root.querySelectorAll) root.querySelectorAll("select").forEach(enhance);
  }
  scan(document);
  // фильтры подменяют часть страницы без перезагрузки: новые списки тоже оформляем
  new MutationObserver(function (muts) {
    muts.forEach(function (m) { m.addedNodes.forEach(function (n) { if (n.nodeType === 1) scan(n); }); });
    if (open && !document.body.contains(open.btn)) close();
  }).observe(document.body, { childList: true, subtree: true });
})();
