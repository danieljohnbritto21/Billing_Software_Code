(function () {
  window.showToast = function (message, type = "info") {
    let container = document.getElementById("toast-container");
    if (!container) {
      container = document.createElement("div");
      container.id = "toast-container";
      container.className = "toast-container";
      document.body.appendChild(container);
    }
    const toast = document.createElement("div");
    toast.className = `toast toast-${type}`;
    toast.textContent = message;
    container.appendChild(toast);
    setTimeout(() => {
      toast.remove();
    }, 3500);
  };

  const menuBtn = document.getElementById("mobile-menu-btn");
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  const collapseBtn = document.getElementById("sidebar-collapse-btn");

  function closeMobileSidebar() {
    if (sidebar) sidebar.classList.remove("open");
    if (backdrop) backdrop.classList.remove("open");
  }

  if (menuBtn && sidebar) {
    menuBtn.addEventListener("click", () => {
      sidebar.classList.toggle("open");
      if (backdrop) backdrop.classList.toggle("open", sidebar.classList.contains("open"));
    });
  }

  if (backdrop) {
    backdrop.addEventListener("click", closeMobileSidebar);
  }

  if (collapseBtn && sidebar) {
    if (localStorage.getItem("sidebar_collapsed") === "1") {
      sidebar.classList.add("collapsed");
    }
    collapseBtn.addEventListener("click", () => {
      sidebar.classList.toggle("collapsed");
      localStorage.setItem("sidebar_collapsed", sidebar.classList.contains("collapsed") ? "1" : "0");
    });
  }

  // Keep hidden csrfmiddlewaretoken inputs in sync with the live billing_csrftoken cookie
  // (prevents 403 when another tab rotates the CSRF cookie on login/logout).
  document.addEventListener(
    "submit",
    function (e) {
      const form = e.target;
      if (!form || !form.method || form.method.toLowerCase() !== "post") return;
      const match = document.cookie.match(/(?:^|;\s*)billing_csrftoken=([^;]+)/);
      if (match) {
        const cookieToken = decodeURIComponent(match[1]);
        const tokenInput = form.querySelector('input[name="csrfmiddlewaretoken"]');
        if (tokenInput) {
          tokenInput.value = cookieToken;
        }
      }
    },
    true
  );

  document.addEventListener("submit", function (e) {
    const form = e.target;
    const msg = form.getAttribute("data-confirm");
    if (msg && !window.confirm(msg)) {
      e.preventDefault();
    }
  });

  // Global Reusable Custom Dropdown & Calendar Enhancer
  function initGlobalDropdownsAndCalendars() {
    const MONTHS = [
      "January", "February", "March", "April", "May", "June",
      "July", "August", "September", "October", "November", "December"
    ];
    const WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];

    function pad2(n) { return n < 10 ? "0" + n : String(n); }
    function toIso(y, m, d) { return `${y}-${pad2(m + 1)}-${pad2(d)}`; }
    function todayIso() {
      const n = new Date();
      return toIso(n.getFullYear(), n.getMonth(), n.getDate());
    }
    function formatDmy(iso) {
      if (!iso || !/^\d{4}-\d{2}-\d{2}$/.test(iso)) return iso || "";
      const [y, m, d] = iso.split("-");
      return `${d}-${m}-${y}`;
    }

    function closeAllCustom(except) {
      document.querySelectorAll(".c-select.open, .c-date.open").forEach((el) => {
        if (el !== except) {
          el.classList.remove("open");
          const trig = el.querySelector(".c-select-trigger, .c-date-trigger");
          if (trig) trig.setAttribute("aria-expanded", "false");
        }
      });
    }

    // 1. Enhance all native <select.form-control> not already enhanced
    document.querySelectorAll("select.form-control").forEach((sel) => {
      if (sel.closest(".c-select") || sel.dataset.enhanced === "1") return;
      sel.dataset.enhanced = "1";

      const wrap = document.createElement("div");
      wrap.className = "c-select c-select-auto";
      if (sel.closest(".filter-bar")) wrap.classList.add("c-in-filterbar");

      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "c-select-trigger";
      trigger.setAttribute("aria-haspopup", "listbox");
      trigger.setAttribute("aria-expanded", "false");
      if (sel.style.minHeight) trigger.style.minHeight = sel.style.minHeight;

      const valueSpan = document.createElement("span");
      valueSpan.className = "c-select-value";

      const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      chevron.setAttribute("class", "icon c-chevron");
      chevron.setAttribute("viewBox", "0 0 24 24");
      chevron.innerHTML = '<polyline points="6 9 12 15 18 9"/>';

      trigger.appendChild(valueSpan);
      trigger.appendChild(chevron);

      const menu = document.createElement("div");
      menu.className = "c-select-menu";
      menu.setAttribute("role", "listbox");

      function syncFromSelect() {
        const selectedOpt = sel.options[sel.selectedIndex];
        valueSpan.textContent = selectedOpt ? selectedOpt.textContent.trim() : "";
        valueSpan.classList.toggle("is-placeholder", !sel.value);
        menu.querySelectorAll(".c-select-option").forEach((btn) => {
          const isSel = btn.dataset.value === sel.value;
          btn.classList.toggle("selected", isSel);
          btn.setAttribute("aria-selected", isSel ? "true" : "false");
        });
      }

      Array.from(sel.options).forEach((opt) => {
        const optBtn = document.createElement("button");
        optBtn.type = "button";
        optBtn.className = "c-select-option";
        optBtn.dataset.value = opt.value;
        optBtn.setAttribute("role", "option");

        const lbl = document.createElement("span");
        lbl.textContent = opt.textContent.trim();
        const chk = document.createElementNS("http://www.w3.org/2000/svg", "svg");
        chk.setAttribute("class", "icon c-check");
        chk.setAttribute("viewBox", "0 0 24 24");
        chk.innerHTML = '<polyline points="20 6 9 17 4 12"/>';

        optBtn.appendChild(lbl);
        optBtn.appendChild(chk);
        optBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          sel.value = opt.value;
          sel.dispatchEvent(new Event("change", { bubbles: true }));
          syncFromSelect();
          closeAllCustom();
          trigger.focus();
        });
        menu.appendChild(optBtn);
      });

      sel.parentNode.insertBefore(wrap, sel);
      wrap.appendChild(sel);
      sel.classList.add("c-native-hidden");
      wrap.appendChild(trigger);
      wrap.appendChild(menu);

      syncFromSelect();
      sel.addEventListener("change", syncFromSelect);

      trigger.addEventListener("click", (e) => {
        e.stopPropagation();
        const willOpen = !wrap.classList.contains("open");
        closeAllCustom(wrap);
        wrap.classList.toggle("open", willOpen);
        trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
      });

      trigger.addEventListener("keydown", (e) => {
        if (e.key === "Escape") closeAllCustom();
        else if (e.key === "ArrowDown" || e.key === "Enter" || e.key === " ") {
          if (!wrap.classList.contains("open")) {
            e.preventDefault();
            closeAllCustom(wrap);
            wrap.classList.add("open");
            trigger.setAttribute("aria-expanded", "true");
          }
        }
      });
    });

    // 2. Enhance all native <input type="date".form-control> not already enhanced
    document.querySelectorAll('input[type="date"].form-control').forEach((inp) => {
      if (inp.closest(".c-date") || inp.dataset.enhanced === "1") return;
      inp.dataset.enhanced = "1";

      const wrap = document.createElement("div");
      wrap.className = "c-date c-date-auto";
      if (inp.closest(".filter-bar")) wrap.classList.add("c-in-filterbar");

      const trigger = document.createElement("button");
      trigger.type = "button";
      trigger.className = "c-date-trigger";
      trigger.setAttribute("aria-haspopup", "dialog");
      trigger.setAttribute("aria-expanded", "false");

      const valSpan = document.createElement("span");
      valSpan.className = "c-date-value";

      const calIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      calIcon.setAttribute("class", "icon c-field-icon");
      calIcon.setAttribute("viewBox", "0 0 24 24");
      calIcon.innerHTML = '<rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/>';

      trigger.appendChild(valSpan);
      trigger.appendChild(calIcon);

      const popup = document.createElement("div");
      popup.className = "c-cal-popup";
      popup.setAttribute("role", "dialog");

      let viewYear, viewMonth;
      function initMonth() {
        if (inp.value && /^\d{4}-\d{2}-\d{2}$/.test(inp.value)) {
          const [y, m] = inp.value.split("-").map(Number);
          viewYear = y;
          viewMonth = m - 1;
        } else {
          const now = new Date();
          viewYear = now.getFullYear();
          viewMonth = now.getMonth();
        }
      }

      function updateDisplay() {
        const placeholder = inp.getAttribute("title") || "dd-mm-yyyy";
        if (inp.value) {
          valSpan.textContent = formatDmy(inp.value);
          valSpan.classList.remove("is-placeholder");
        } else {
          valSpan.textContent = placeholder;
          valSpan.classList.add("is-placeholder");
        }
      }

      function renderCal() {
        const firstDay = new Date(viewYear, viewMonth, 1).getDay();
        const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
        const daysInPrev = new Date(viewYear, viewMonth, 0).getDate();
        const tIso = todayIso();
        let cells = "";
        for (let i = firstDay - 1; i >= 0; i--) {
          cells += `<span class="c-cal-day is-outside">${daysInPrev - i}</span>`;
        }
        for (let d = 1; d <= daysInMonth; d++) {
          const iso = toIso(viewYear, viewMonth, d);
          const cls = [
            "c-cal-day",
            iso === tIso ? "is-today" : "",
            iso === inp.value ? "is-selected" : "",
          ].filter(Boolean).join(" ");
          cells += `<button type="button" class="${cls}" data-iso="${iso}">${d}</button>`;
        }
        const trailing = (7 - ((firstDay + daysInMonth) % 7)) % 7;
        for (let d = 1; d <= trailing; d++) {
          cells += `<span class="c-cal-day is-outside">${d}</span>`;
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
          <div class="c-cal-grid">${cells}</div>
          <div class="c-cal-footer">
            <button type="button" class="c-cal-foot-btn" data-cal-act="clear">Clear</button>
            <button type="button" class="c-cal-foot-btn is-today-btn" data-cal-act="today">Today</button>
          </div>
        `;
      }

      inp.parentNode.insertBefore(wrap, inp);
      wrap.appendChild(inp);
      inp.classList.add("c-native-hidden");
      wrap.appendChild(trigger);
      wrap.appendChild(popup);

      initMonth();
      updateDisplay();

      trigger.addEventListener("click", (e) => {
        e.stopPropagation();
        const willOpen = !wrap.classList.contains("open");
        closeAllCustom(wrap);
        if (willOpen) {
          initMonth();
          renderCal();
        }
        wrap.classList.toggle("open", willOpen);
        trigger.setAttribute("aria-expanded", willOpen ? "true" : "false");
      });

      popup.addEventListener("click", (e) => {
        e.stopPropagation();
        const nav = e.target.closest("[data-cal-nav]");
        if (nav) {
          if (nav.dataset.calNav === "prev") {
            viewMonth -= 1;
            if (viewMonth < 0) { viewMonth = 11; viewYear -= 1; }
          } else {
            viewMonth += 1;
            if (viewMonth > 11) { viewMonth = 0; viewYear += 1; }
          }
          renderCal();
          return;
        }
        const dayBtn = e.target.closest(".c-cal-day[data-iso]");
        if (dayBtn) {
          inp.value = dayBtn.dataset.iso;
          inp.dispatchEvent(new Event("change", { bubbles: true }));
          updateDisplay();
          closeAllCustom();
          trigger.focus();
          return;
        }
        const act = e.target.closest("[data-cal-act]");
        if (act) {
          inp.value = act.dataset.calAct === "today" ? todayIso() : "";
          inp.dispatchEvent(new Event("change", { bubbles: true }));
          updateDisplay();
          closeAllCustom();
          trigger.focus();
        }
      });
    });

    document.addEventListener("click", () => closeAllCustom());
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeAllCustom();
    });
  }

  initGlobalDropdownsAndCalendars();
})();
