/* Динамическое обновление страниц с фильтрами.
   Формы с атрибутом data-auto отправляются сами при изменении любого поля
   (текстовые поля - через 0,4 с после окончания ввода). Страница не перезагружается:
   запрашивается та же страница с новыми параметрами и заменяется всё, что вокруг формы,
   поэтому курсор в поле поиска и открытый «Расширенный фильтр» остаются на месте.
   Без JavaScript формы работают как обычно, по кнопке. */
(function () {
  "use strict";
  let timer = null, seq = 0;

  function topChild(container, el) {
    while (el && el.parentElement !== container) el = el.parentElement;
    return el;
  }

  async function refresh(form) {
    const params = new URLSearchParams(new FormData(form));
    // пустые поля убираем из адреса (он короче), кроме форм, где пустое значение - это ошибка ввода
    if (!form.hasAttribute("data-keep-empty"))
      for (const [k, v] of [...params]) if (v === "") params.delete(k);
    params.delete("page");
    const url = location.pathname + (params.toString() ? "?" + params : "");
    const my = ++seq;
    const content = document.querySelector(".content");
    content.classList.add("loading");
    try {
      const resp = await fetch(url, { headers: { "X-Requested-With": "fetch" } });
      if (my !== seq) return;                         // пришёл ответ на устаревший запрос
      const doc = new DOMParser().parseFromString(await resp.text(), "text/html");
      const fresh = doc.querySelector(".content");
      if (!resp.ok || !fresh) { location.href = url; return; }
      const forms = [...content.querySelectorAll("form[data-auto]")];
      const idx = forms.indexOf(form);
      const newForm = fresh.querySelectorAll("form[data-auto]")[idx];
      const oldTop = topChild(content, form), newTop = newForm && topChild(fresh, newForm);
      if (!oldTop || !newTop) { location.href = url; return; }
      // всё до и после формы заменяем новым содержимым
      [...content.children].forEach(ch => { if (ch !== oldTop) ch.remove(); });
      let before = [], after = [], seen = false;
      [...fresh.children].forEach(ch => { if (ch === newTop) seen = true; else (seen ? after : before).push(ch); });
      oldTop.before(...before);
      oldTop.after(...after);
      // внутри формы обновляем только помеченные элементы (например, ссылку на выгрузку)
      const oldSync = form.querySelectorAll("[data-sync]"), newSync = newForm.querySelectorAll("[data-sync]");
      oldSync.forEach((el, i) => newSync[i] && el.replaceWith(newSync[i]));
      const count = form.querySelector(".adv summary"), newCount = newForm.querySelector(".adv summary");
      if (count && newCount) count.innerHTML = newCount.innerHTML;
      history.replaceState(null, "", url);
    } catch (e) {
      location.href = url;
    } finally {
      if (my === seq) content.classList.remove("loading");
    }
  }

  document.addEventListener("change", e => {
    const form = e.target.closest("form[data-auto]");
    if (!form || e.target.type === "text" || e.target.type === "number" || e.target.type === "search") return;
    clearTimeout(timer);
    refresh(form);
  });
  document.addEventListener("input", e => {
    const form = e.target.closest("form[data-auto]");
    if (!form || !["text", "number", "search"].includes(e.target.type)) return;
    clearTimeout(timer);
    timer = setTimeout(() => refresh(form), 400);
  });
  document.addEventListener("submit", e => {
    const form = e.target.closest("form[data-auto]");
    if (!form) return;
    e.preventDefault();
    clearTimeout(timer);
    refresh(form);
  });
  // сворачивание групп в таблице по щелчку на заголовке группы
  document.addEventListener("click", e => {
    const head = e.target.closest("tr.group-head");
    if (head) head.parentElement.classList.toggle("collapsed");
  });
  document.documentElement.classList.add("js");
})();
