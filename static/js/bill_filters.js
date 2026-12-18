(function () {
  const form = document.getElementById("bills-filter-form");
  if (!form) return;

  // --- 1. Custom Dropdowns ---
  const selects = Array.from(form.querySelectorAll(".c-select"));

  function closeAllSelects(except) {
    selects.forEach((sel) => {
      if (sel !== except) {
        sel.classList.remove("open");
        const trig = sel.querySelector(".c-select-trigger");
        if (trig) trig.setAttribute("aria-expanded", "false");
      }
    });
  }

  selects.forEach((sel) => {
    const trigger = sel.querySelector(".c-select-trigger");
    const labelEl = sel.querySelector(".c-select-value");
    const hiddenInput = sel.querySelector('input[type="hidden"]');
    const options = Array.from(sel.querySelectorAll(".c-select-option"));

    function selectOption(opt) {
      const val = opt.dataset.value || "";
      const text = opt.dataset.label || opt.textContent.trim();
      hiddenInput.value = val;
      labelEl.textContent = text;
      labelEl.classList.toggle("is-placeholder", val === "");
      options.forEach((o) => {
        const isSel = o === opt;
        o.classList.toggle("selected", isSel);
        o.setAttribute("aria-selected", isSel ? "true" : "false");
      });
      sel.classList.remove("open");
      trigger.setAttribute("aria-expanded", "false");
    }

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = !sel.classList.contains("open");
      closeAllSelects(sel);
      closeAllCalendars();
      sel.classList.toggle("open", willOpen);
      trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
    });

    options.forEach((opt) => {
      opt.addEventListener("click", (e) => {
        e.stopPropagation();
        selectOption(opt);
        trigger.focus();
      });
    });

    trigger.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeAllSelects();
      } else if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
        if (!sel.classList.contains("open")) {
          e.preventDefault();
          closeAllSelects(sel);
          closeAllCalendars();
          sel.classList.add("open");
          trigger.setAttribute("aria-expanded", "true");
        }
      }
    });
  });

  // --- 2. Custom Calendar Pickers ---
  const MONTHS = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
  ];
  const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];

  const dateWraps = Array.from(form.querySelectorAll(".c-date"));
  const dateFromInput = form.querySelector('input[name="date_from"]');
  const dateToInput = form.querySelector('input[name="date_to"]');

  function pad2(n) {
    return n < 10 ? "0" + n : String(n);
  }

  function toIso(y, m, d) {
    return `${y}-${pad2(m + 1)}-${pad2(d)}`;
  }

  function formatDisplay(iso) {
    if (!iso) return "";
    const parts = iso.split("-");
    if (parts.length !== 3) return iso;
    const y = parseInt(parts[0], 10);
    const m = parseInt(parts[1], 10) - 1;
    const d = parseInt(parts[2], 10);
    if (isNaN(y) || isNaN(m) || isNaN(d) || !SHORT_MONTHS[m]) return iso;
    return `${pad2(d)} ${SHORT_MONTHS[m]} ${y}`;
  }

  function todayIso() {
    const now = new Date();
    return toIso(now.getFullYear(), now.getMonth(), now.getDate());
  }

  function closeAllCalendars(except) {
    dateWraps.forEach((wrap) => {
      if (wrap !== except) {
        wrap.classList.remove("open");
        const trig = wrap.querySelector(".c-date-trigger");
        if (trig) trig.setAttribute("aria-expanded", "false");
      }
    });
  }

  dateWraps.forEach((wrap) => {
    const fieldName = wrap.dataset.field;
    const hiddenInput = wrap.querySelector('input[type="hidden"]');
    const trigger = wrap.querySelector(".c-date-trigger");
    const displayEl = wrap.querySelector(".c-date-value");
    const popup = wrap.querySelector(".c-cal-popup");

    let viewYear, viewMonth;

    function initViewMonth() {
      const val = hiddenInput.value;
      if (val && /^\d{4}-\d{2}-\d{2}$/.test(val)) {
        const [y, m] = val.split("-").map(Number);
        viewYear = y;
        viewMonth = m - 1;
      } else {
        const now = new Date();
        viewYear = now.getFullYear();
        viewMonth = now.getMonth();
      }
    }

    function updateDisplay() {
      if (hiddenInput.value) {
        displayEl.textContent = formatDisplay(hiddenInput.value);
        displayEl.classList.remove("is-placeholder");
      } else {
        displayEl.textContent = wrap.dataset.placeholder || "Select date";
        displayEl.classList.add("is-placeholder");
      }
    }

    function isDisabledDate(iso) {
      if (fieldName === "date_to" && dateFromInput && dateFromInput.value) {
        return iso < dateFromInput.value;
      }
      if (fieldName === "date_from" && dateToInput && dateToInput.value) {
        return iso > dateToInput.value;
      }
      return false;
    }

    function renderCalendar() {
      const firstDay = new Date(viewYear, viewMonth, 1).getDay();
      const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
      const daysInPrev = new Date(viewYear, viewMonth, 0).getDate();
      const tIso = todayIso();
      const selectedIso = hiddenInput.value;

      let cellsHtml = "";
      // Previous month trailing days
      for (let i = firstDay - 1; i >= 0; i--) {
        const d = daysInPrev - i;
        cellsHtml += `<span class="c-cal-day is-outside">${d}</span>`;
      }
      // Current month days
      for (let d = 1; d <= daysInMonth; d++) {
        const iso = toIso(viewYear, viewMonth, d);
        const isToday = iso === tIso;
        const isSelected = iso === selectedIso;
        const disabled = isDisabledDate(iso);
        const cls = [
          "c-cal-day",
          isToday ? "is-today" : "",
          isSelected ? "is-selected" : "",
          disabled ? "is-disabled" : "",
        ].filter(Boolean).join(" ");
        cellsHtml += `<button type="button" class="${cls}" data-iso="${iso}" ${disabled ? "disabled" : ""}>${d}</button>`;
      }
      // Next month leading days to complete grid
      const totalCells = firstDay + daysInMonth;
      const trailing = (7 - (totalCells % 7)) % 7;
      for (let d = 1; d <= trailing; d++) {
        cellsHtml += `<span class="c-cal-day is-outside">${d}</span>`;
      }

      popup.innerHTML = `
        <div class="c-cal-header">
          <button type="button" class="c-cal-nav" data-cal-nav="prev" aria-label="Previous month">
            <svg class="icon" style="width:16px;height:16px;" viewBox="0 0 24 24"><polyline points="15 18 9 12 15 6"/></svg>
          </button>
          <span class="c-cal-title">${MONTHS[viewMonth]} ${viewYear}</span>
          <button type="button" class="c-cal-nav" data-cal-nav="next" aria-label="Next month">
            <svg class="icon" style="width:16px;height:16px;" viewBox="0 0 24 24"><polyline points="9 18 15 12 9 6"/></svg>
          </button>
        </div>
        <div class="c-cal-weekdays">${WEEKDAYS.map((w) => `<span>${w}</span>`).join("")}</div>
        <div class="c-cal-grid">${cellsHtml}</div>
        <div class="c-cal-footer">
          <button type="button" class="c-cal-foot-btn" data-cal-act="clear">Clear</button>
          <button type="button" class="c-cal-foot-btn is-today-btn" data-cal-act="today">Today</button>
        </div>
      `;
    }

    initViewMonth();
    updateDisplay();

    trigger.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = !wrap.classList.contains("open");
      closeAllSelects();
      closeAllCalendars(wrap);
      if (willOpen) {
        initViewMonth();
        renderCalendar();
      }
      wrap.classList.toggle("open", willOpen);
      trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
    });

    popup.addEventListener("click", (e) => {
      e.stopPropagation();
      const navBtn = e.target.closest("[data-cal-nav]");
      if (navBtn) {
        if (navBtn.dataset.calNav === "prev") {
          viewMonth -= 1;
          if (viewMonth < 0) { viewMonth = 11; viewYear -= 1; }
        } else {
          viewMonth += 1;
          if (viewMonth > 11) { viewMonth = 0; viewYear += 1; }
        }
        renderCalendar();
        return;
      }

      const dayBtn = e.target.closest(".c-cal-day[data-iso]");
      if (dayBtn && !dayBtn.disabled) {
        hiddenInput.value = dayBtn.dataset.iso;
        updateDisplay();
        closeAllCalendars();
        trigger.focus();
        return;
      }

      const actBtn = e.target.closest("[data-cal-act]");
      if (actBtn) {
        if (actBtn.dataset.calAct === "clear") {
          hiddenInput.value = "";
          updateDisplay();
          closeAllCalendars();
        } else if (actBtn.dataset.calAct === "today") {
          const tIso = todayIso();
          if (isDisabledDate(tIso)) {
            window.showToast("Today is outside the selected date range.", "error");
            return;
          }
          hiddenInput.value = tIso;
          updateDisplay();
          closeAllCalendars();
        }
        trigger.focus();
      }
    });
  });

  document.addEventListener("click", () => {
    closeAllSelects();
    closeAllCalendars();
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeAllSelects();
      closeAllCalendars();
    }
  });
})();
