(function () {
  const root = document.getElementById("pos-root");
  if (!root) return;

  const products = JSON.parse(document.getElementById("products-data").textContent);
  const currency = root.dataset.currency || "₹";
  const enableGst = root.dataset.enableGst === "true";
  const shopState = (root.dataset.shopState || "").trim().toLowerCase();
  const canDiscount = root.dataset.canDiscount === "true";
  const placeholderUrl = root.dataset.placeholderUrl || "/static/images/product-placeholder.svg";
  const checkoutUrl = root.dataset.checkoutUrl;
  function getCsrfToken() {
    const match = document.cookie.match(/(?:^|;\s*)billing_csrftoken=([^;]+)/);
    if (match) {
      return decodeURIComponent(match[1]);
    }
    const input = document.querySelector("[name=csrfmiddlewaretoken]");
    return input ? input.value : "";
  }

  let selectedCategoryIds = new Set(); // Empty = show all products
  let searchQuery = "";
  let selectedPaymentMethod = ""; // Never silently selected by default
  let cart = [];
  let currentIdempotencyKey = generateKey();

  function generateKey() {
    if (window.crypto && window.crypto.randomUUID) {
      return window.crypto.randomUUID();
    }
    return "pos-" + Date.now() + "-" + Math.random().toString(36).slice(2, 10);
  }

  function round2(n) {
    return Math.round((n + Number.EPSILON) * 100) / 100;
  }

  function fmt(n) {
    return currency + round2(n).toFixed(2);
  }

  const productGrid = document.getElementById("products-grid");
  const searchInput = document.getElementById("product-search");
  const catOpenBtn = document.getElementById("cat-filter-open-btn");
  const catSelectedBadge = document.getElementById("cat-selected-badge");
  const catActiveChips = document.getElementById("cat-active-chips");
  const catModal = document.getElementById("category-modal");
  const catModalCloseX = document.getElementById("cat-modal-close-x");
  const catModalSearch = document.getElementById("cat-modal-search");
  const catDraftCount = document.getElementById("cat-draft-count");
  const catSelectAllBtn = document.getElementById("cat-select-all-btn");
  const catClearAllBtn = document.getElementById("cat-clear-all-btn");
  const catCancelBtn = document.getElementById("cat-cancel-btn");
  const catApplyBtn = document.getElementById("cat-apply-btn");
  const catCheckboxes = Array.from(document.querySelectorAll(".cat-checkbox"));
  const cartItemsEl = document.getElementById("cart-items");
  const orderTypeEl = document.getElementById("order-type");
  const tableGroupEl = document.getElementById("table-number-group");
  const tableNumberEl = document.getElementById("table-number");
  const discountTypeEl = document.getElementById("discount-type");
  const discountValueEl = document.getElementById("discount-value");
  const customerStateEl = document.getElementById("customer-state");
  const paymentGridEl = document.getElementById("payment-method-grid");
  const paymentBtns = document.querySelectorAll(".payment-card-btn");
  const paymentRefEl = document.getElementById("payment-reference");
  const kitchenNotesEl = document.getElementById("kitchen-notes");
  const checkoutBtn = document.getElementById("checkout-btn");
  const clearCartBtn = document.getElementById("clear-cart-btn");

  const subtotalEl = document.getElementById("summary-subtotal");
  const discountRowEl = document.getElementById("summary-discount-row");
  const discountAmtEl = document.getElementById("summary-discount");
  const taxableEl = document.getElementById("summary-taxable");
  const cgstRowEl = document.getElementById("summary-cgst-row");
  const cgstEl = document.getElementById("summary-cgst");
  const sgstRowEl = document.getElementById("summary-sgst-row");
  const sgstEl = document.getElementById("summary-sgst");
  const igstRowEl = document.getElementById("summary-igst-row");
  const igstEl = document.getElementById("summary-igst");
  const grandTotalEl = document.getElementById("summary-grand-total");

  const floatingCartBtn = document.getElementById("floating-cart-btn");
  const floatingCartCount = document.getElementById("floating-cart-count");
  const floatingCartTotal = document.getElementById("floating-cart-total");
  const cartPanel = document.getElementById("pos-cart-panel");
  const cartBackdrop = document.getElementById("cart-drawer-backdrop");
  const closeCartDrawerBtn = document.getElementById("close-cart-drawer-btn");

  const successModal = document.getElementById("bill-success-modal");
  const modalBillNo = document.getElementById("modal-bill-number");
  const modalKotNo = document.getElementById("modal-kot-number");
  const modalBillTotal = document.getElementById("modal-bill-total");
  const modalPrintLink = document.getElementById("modal-print-link");
  const modalKotPrintLink = document.getElementById("modal-kot-print-link");
  const modalDetailLink = document.getElementById("modal-detail-link");
  const modalCloseBtn = document.getElementById("modal-close-btn");

  function openCartDrawer() {
    if (cartPanel) cartPanel.classList.add("open");
    if (cartBackdrop) cartBackdrop.classList.add("open");
  }

  function closeCartDrawer() {
    if (cartPanel) cartPanel.classList.remove("open");
    if (cartBackdrop) cartBackdrop.classList.remove("open");
  }

  function escapeHtml(str) {
    const div = document.createElement("div");
    div.textContent = str;
    return div.innerHTML;
  }

  function getDiscountBadgeText(p) {
    const discAmt = parseFloat(p.discount_amount || "0");
    if (discAmt <= 0) return "";
    if (p.discount_type === "percent") {
      return `${parseFloat(p.discount_value)}% OFF`;
    }
    return `${currency}${discAmt.toFixed(0)} OFF`;
  }

  function renderProducts() {
    const q = searchQuery.toLowerCase();
    const filtered = products.filter((p) => {
      const catMatch = selectedCategoryIds.size === 0 || selectedCategoryIds.has(String(p.category_id));
      const textMatch = !q || p.name.toLowerCase().includes(q) || p.category_name.toLowerCase().includes(q);
      return catMatch && textMatch;
    });

    if (filtered.length === 0) {
      productGrid.innerHTML = '<div class="text-muted" style="padding:16px 4px;">No products match the selected categories or search query.</div>';
      return;
    }

    productGrid.innerHTML = filtered
      .map((p) => {
        const orig = parseFloat(p.original_price);
        const disc = parseFloat(p.discounted_price);
        const hasDisc = parseFloat(p.discount_amount) > 0;
        const badgeText = getDiscountBadgeText(p);
        const gstTag = p.gst_inclusive ? `GST ${p.gst_percentage}% Incl.` : `GST ${p.gst_percentage}%`;

        const qtyInCart = (cart.find((c) => c.id === p.id) || {}).quantity || 0;
        const actionHtml = qtyInCart > 0
          ? `<div class="product-qty-pill">
               <button type="button" data-card-action="dec" data-id="${p.id}" aria-label="Decrease quantity">−</button>
               <span>${qtyInCart}</span>
               <button type="button" data-card-action="inc" data-id="${p.id}" aria-label="Increase quantity">+</button>
             </div>`
          : `<button type="button" class="product-tile-add" data-card-action="add" data-id="${p.id}">+ Add</button>`;

        return `
      <div class="product-tile" data-product-id="${p.id}">
        <div class="product-tile-img-wrap">
          <img
            src="${escapeHtml(p.image_url || placeholderUrl)}"
            alt="${escapeHtml(p.name)}"
            class="product-tile-img"
            loading="lazy"
            onerror="this.onerror=null;this.src='${escapeHtml(placeholderUrl)}';"
          >
          ${badgeText ? `<span class="product-discount-badge">${escapeHtml(badgeText)}</span>` : ""}
        </div>
        <div class="product-tile-content">
          <div class="product-tile-body">
            <div class="product-tile-name">${escapeHtml(p.name)}</div>
            <div class="product-tile-cat">${escapeHtml(p.category_name)} • ${gstTag}</div>
          </div>
          <div class="product-tile-footer">
            <div class="product-price-stack">
              ${hasDisc ? `<span class="product-price-orig">${currency}${orig.toFixed(2)}</span>` : ""}
              <span class="product-tile-price">${currency}${disc.toFixed(2)}</span>
            </div>
            ${actionHtml}
          </div>
        </div>
      </div>
    `;
      })
      .join("");
  }

  function addToCart(productId) {
    const prod = products.find((p) => p.id === productId);
    if (!prod) return;
    const existing = cart.find((c) => c.id === productId);
    if (existing) {
      existing.quantity += 1;
    } else {
      cart.push({
        id: prod.id,
        name: prod.name,
        original_price: parseFloat(prod.original_price),
        discount_per_unit: parseFloat(prod.discount_amount),
        discounted_price: parseFloat(prod.discounted_price),
        gst_percentage: parseFloat(prod.gst_percentage),
        gst_inclusive: Boolean(prod.gst_inclusive),
        image_url: prod.image_url || placeholderUrl,
        quantity: 1,
      });
    }
    renderCart();
  }

  function updateQty(productId, delta) {
    const idx = cart.findIndex((c) => c.id === productId);
    if (idx === -1) return;
    cart[idx].quantity += delta;
    if (cart[idx].quantity <= 0) {
      cart.splice(idx, 1);
    }
    renderCart();
  }

  function removeItem(productId) {
    cart = cart.filter((c) => c.id !== productId);
    renderCart();
  }

  function computePreviewTotals() {
    let grossSubtotal = 0;
    let prodDiscountTotal = 0;
    let afterProdTotal = 0;
    let totalCount = 0;

    cart.forEach((item) => {
      const lineGross = round2(item.original_price * item.quantity);
      const lineProdDisc = round2(item.discount_per_unit * item.quantity);
      const lineAfter = round2(lineGross - lineProdDisc);
      grossSubtotal += lineGross;
      prodDiscountTotal += lineProdDisc;
      afterProdTotal += lineAfter;
      totalCount += item.quantity;
    });
    grossSubtotal = round2(grossSubtotal);
    prodDiscountTotal = round2(prodDiscountTotal);
    afterProdTotal = round2(afterProdTotal);

    let extraBillDiscount = 0;
    if (canDiscount && discountTypeEl) {
      const dType = discountTypeEl.value;
      const dVal = parseFloat(discountValueEl.value || "0") || 0;
      if (dType === "percent" && dVal > 0) {
        extraBillDiscount = round2((afterProdTotal * Math.min(dVal, 100)) / 100);
      } else if (dType === "amount" && dVal > 0) {
        extraBillDiscount = round2(Math.min(dVal, afterProdTotal));
      }
    }

    const totalDiscount = round2(prodDiscountTotal + extraBillDiscount);
    const custState = customerStateEl ? customerStateEl.value.trim().toLowerCase() : "";
    const isInterstate = enableGst && custState && custState !== shopState;

    let taxableTotal = 0;
    let totalCgst = 0;
    let totalSgst = 0;
    let totalIgst = 0;

    cart.forEach((item) => {
      const lineGross = round2(item.original_price * item.quantity);
      const lineProdDisc = round2(item.discount_per_unit * item.quantity);
      const lineAfter = round2(lineGross - lineProdDisc);
      const extraShare = (extraBillDiscount > 0 && afterProdTotal > 0)
        ? round2((lineAfter / afterProdTotal) * extraBillDiscount)
        : 0;
      const netLine = round2(lineAfter - extraShare);

      let itemTaxable = netLine;
      let itemGst = 0;
      if (enableGst && item.gst_percentage > 0) {
        if (item.gst_inclusive) {
          itemTaxable = round2(netLine / (1 + item.gst_percentage / 100));
          itemGst = round2(netLine - itemTaxable);
        } else {
          itemTaxable = netLine;
          itemGst = round2((itemTaxable * item.gst_percentage) / 100);
        }
      }

      taxableTotal += itemTaxable;
      if (isInterstate) {
        totalIgst += itemGst;
      } else {
        const cg = round2(itemGst / 2);
        totalCgst += cg;
        totalSgst += round2(itemGst - cg);
      }
    });

    taxableTotal = round2(taxableTotal);
    totalCgst = round2(totalCgst);
    totalSgst = round2(totalSgst);
    totalIgst = round2(totalIgst);
    const grandTotal = round2(taxableTotal + totalCgst + totalSgst + totalIgst);

    return {
      grossSubtotal,
      totalDiscount,
      taxableTotal,
      totalCgst,
      totalSgst,
      totalIgst,
      isInterstate,
      grandTotal,
      totalCount,
    };
  }

  function renderCart() {
    if (cart.length === 0) {
      cartItemsEl.innerHTML = '<div class="text-muted text-center" style="padding:20px 0;">Cart is empty. Tap a product to add.</div>';
    } else {
      cartItemsEl.innerHTML = cart
        .map((item) => {
          const hasDisc = item.discount_per_unit > 0;
          const lineNet = round2(item.discounted_price * item.quantity);
          return `
        <div class="cart-item">
          <img
            src="${escapeHtml(item.image_url || placeholderUrl)}"
            alt="${escapeHtml(item.name)}"
            class="cart-item-thumb"
            loading="lazy"
            onerror="this.onerror=null;this.src='${escapeHtml(placeholderUrl)}';"
          >
          <div class="cart-item-info">
            <div class="cart-item-name">${escapeHtml(item.name)}</div>
            <div class="cart-item-meta">
              ${hasDisc ? `<span style="text-decoration:line-through;">${fmt(item.original_price)}</span> ` : ""}
              ${fmt(item.discounted_price)} × ${item.quantity} = <strong>${fmt(lineNet)}</strong>
              <span style="display:block; font-size:10px;">GST ${item.gst_percentage}%${item.gst_inclusive ? " (Incl.)" : ""}</span>
            </div>
          </div>
          <div class="qty-controls">
            <button type="button" class="qty-btn" data-action="dec" data-id="${item.id}" aria-label="Decrease quantity">-</button>
            <span class="qty-val">${item.quantity}</span>
            <button type="button" class="qty-btn" data-action="inc" data-id="${item.id}" aria-label="Increase quantity">+</button>
            <button type="button" class="qty-btn" data-action="rem" data-id="${item.id}" aria-label="Remove item" style="color:#b91c1c;">×</button>
          </div>
        </div>
      `;
        })
        .join("");
    }

    const t = computePreviewTotals();
    subtotalEl.textContent = fmt(t.grossSubtotal);
    if (t.totalDiscount > 0) {
      discountRowEl.style.display = "flex";
      discountAmtEl.textContent = "-" + fmt(t.totalDiscount);
    } else {
      discountRowEl.style.display = "none";
    }
    taxableEl.textContent = fmt(t.taxableTotal);

    if (t.isInterstate) {
      cgstRowEl.style.display = "none";
      sgstRowEl.style.display = "none";
      igstRowEl.style.display = "flex";
      igstEl.textContent = fmt(t.totalIgst);
    } else {
      cgstRowEl.style.display = "flex";
      sgstRowEl.style.display = "flex";
      igstRowEl.style.display = "none";
      cgstEl.textContent = fmt(t.totalCgst);
      sgstEl.textContent = fmt(t.totalSgst);
    }
    grandTotalEl.textContent = fmt(t.grandTotal);

    if (floatingCartCount && floatingCartTotal) {
      const label = t.totalCount === 1 ? "item" : "items";
      floatingCartCount.textContent = `View Cart (${t.totalCount} ${label})`;
      floatingCartTotal.textContent = fmt(t.grandTotal);
    }

    renderProducts();
  }

  function updateDraftUI() {
    let count = 0;
    catCheckboxes.forEach((cb) => {
      const row = cb.closest(".cat-check-row");
      if (row) row.classList.toggle("is-checked", cb.checked);
      if (cb.checked) count += 1;
    });
    if (catDraftCount) {
      catDraftCount.textContent = count === 0
        ? "0 selected (showing all)"
        : `${count} ${count === 1 ? "category" : "categories"} selected`;
    }
    if (catApplyBtn) {
      catApplyBtn.textContent = count > 0 ? `Apply Filters (${count})` : "Apply Filters";
    }
  }

  function renderActiveCategoryChips() {
    const count = selectedCategoryIds.size;
    if (catSelectedBadge) {
      catSelectedBadge.textContent = count === 0 ? "All" : `${count} Selected`;
    }
    if (!catActiveChips) return;
    if (count === 0) {
      catActiveChips.innerHTML = "";
      return;
    }
    const chipsHtml = catCheckboxes
      .filter((cb) => selectedCategoryIds.has(cb.value))
      .map(
        (cb) => `
      <span class="cat-active-chip">
        <span>${escapeHtml(cb.dataset.name || "")}</span>
        <button type="button" class="cat-chip-remove" data-remove-cat="${cb.value}" aria-label="Remove ${escapeHtml(cb.dataset.name || '')}">×</button>
      </span>
    `
      )
      .join("");
    catActiveChips.innerHTML = chipsHtml;
  }

  function openCategoryModal() {
    if (!catModal) return;
    catCheckboxes.forEach((cb) => {
      cb.checked = selectedCategoryIds.has(cb.value);
    });
    updateDraftUI();
    catModal.classList.add("open");
    document.body.classList.add("modal-open");
    if (catModalSearch) {
      catModalSearch.value = "";
      catCheckboxes.forEach((cb) => {
        const row = cb.closest(".cat-check-row");
        if (row) row.style.display = "";
      });
    }
  }

  function closeCategoryModal() {
    if (!catModal) return;
    catModal.classList.remove("open");
    document.body.classList.remove("modal-open");
  }

  if (catOpenBtn) catOpenBtn.addEventListener("click", openCategoryModal);
  if (catModalCloseX) catModalCloseX.addEventListener("click", closeCategoryModal);
  if (catCancelBtn) catCancelBtn.addEventListener("click", closeCategoryModal);
  if (catModal) {
    catModal.addEventListener("click", (e) => {
      if (e.target === catModal) closeCategoryModal();
    });
  }

  catCheckboxes.forEach((cb) => {
    cb.addEventListener("change", updateDraftUI);
  });

  if (catSelectAllBtn) {
    catSelectAllBtn.addEventListener("click", () => {
      catCheckboxes.forEach((cb) => { cb.checked = true; });
      updateDraftUI();
    });
  }

  if (catClearAllBtn) {
    catClearAllBtn.addEventListener("click", () => {
      catCheckboxes.forEach((cb) => { cb.checked = false; });
      updateDraftUI();
    });
  }

  if (catApplyBtn) {
    catApplyBtn.addEventListener("click", () => {
      selectedCategoryIds = new Set(
        catCheckboxes.filter((cb) => cb.checked).map((cb) => cb.value)
      );
      renderActiveCategoryChips();
      renderProducts();
      closeCategoryModal();
    });
  }

  if (catActiveChips) {
    catActiveChips.addEventListener("click", (e) => {
      const rem = e.target.closest("[data-remove-cat]");
      if (!rem) return;
      selectedCategoryIds.delete(rem.dataset.removeCat);
      renderActiveCategoryChips();
      renderProducts();
    });
  }

  if (catModalSearch) {
    catModalSearch.addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      catCheckboxes.forEach((cb) => {
        const row = cb.closest(".cat-check-row");
        if (row) {
          const name = row.dataset.catName || "";
          row.style.display = !q || name.includes(q) ? "" : "none";
        }
      });
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && catModal && catModal.classList.contains("open")) {
      closeCategoryModal();
    }
  });

  searchInput.addEventListener("input", (e) => {
    searchQuery = e.target.value.trim();
    renderProducts();
  });

  productGrid.addEventListener("click", (e) => {
    const actionBtn = e.target.closest("[data-card-action]");
    if (actionBtn) {
      e.stopPropagation();
      const id = parseInt(actionBtn.dataset.id, 10);
      const act = actionBtn.dataset.cardAction;
      if (act === "add" || act === "inc") addToCart(id);
      else if (act === "dec") updateQty(id, -1);
      return;
    }
    const tile = e.target.closest(".product-tile");
    if (!tile) return;
    addToCart(parseInt(tile.dataset.productId, 10));
  });

  cartItemsEl.addEventListener("click", (e) => {
    const btn = e.target.closest(".qty-btn");
    if (!btn) return;
    const id = parseInt(btn.dataset.id, 10);
    const action = btn.dataset.action;
    if (action === "inc") updateQty(id, 1);
    else if (action === "dec") updateQty(id, -1);
    else if (action === "rem") removeItem(id);
  });

  paymentBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      paymentBtns.forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-checked", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-checked", "true");
      selectedPaymentMethod = btn.dataset.payment;
      if (paymentGridEl) paymentGridEl.classList.remove("payment-error");
    });
  });

  if (floatingCartBtn) floatingCartBtn.addEventListener("click", openCartDrawer);
  if (closeCartDrawerBtn) closeCartDrawerBtn.addEventListener("click", closeCartDrawer);
  if (cartBackdrop) cartBackdrop.addEventListener("click", closeCartDrawer);

  orderTypeEl.addEventListener("change", () => {
    tableGroupEl.style.display = orderTypeEl.value === "dine_in" ? "block" : "none";
  });

  if (customerStateEl) {
    customerStateEl.addEventListener("input", renderCart);
  }

  if (discountTypeEl) {
    discountTypeEl.addEventListener("change", () => {
      discountValueEl.disabled = discountTypeEl.value === "none";
      if (discountTypeEl.value === "none") discountValueEl.value = "0";
      renderCart();
    });
    discountValueEl.addEventListener("input", renderCart);
  }

  clearCartBtn.addEventListener("click", () => {
    if (cart.length === 0) return;
    cart = [];
    currentIdempotencyKey = generateKey();
    renderCart();
  });

  checkoutBtn.addEventListener("click", async () => {
    if (cart.length === 0) {
      window.showToast("Please add at least one product to the cart.", "error");
      return;
    }

    const orderType = orderTypeEl.value;
    const tableNumber = tableNumberEl.value.trim();
    if (orderType === "dine_in" && !tableNumber) {
      window.showToast("Please enter a table number for dine-in orders.", "error");
      tableNumberEl.focus();
      return;
    }

    if (!selectedPaymentMethod) {
      if (paymentGridEl) paymentGridEl.classList.add("payment-error");
      window.showToast("Please select a payment method (Cash, UPI, Card, or Bank Transfer).", "error");
      return;
    }

    const payload = {
      items: cart.map((c) => ({ product_id: c.id, quantity: c.quantity })),
      order_type: orderType,
      table_number: tableNumber,
      payment_method: selectedPaymentMethod,
      payment_reference: paymentRefEl ? paymentRefEl.value.trim() : "",
      notes: kitchenNotesEl ? kitchenNotesEl.value.trim() : "",
      discount_type: discountTypeEl ? discountTypeEl.value : "none",
      discount_value: discountValueEl ? discountValueEl.value || "0" : "0",
      customer_state: customerStateEl ? customerStateEl.value.trim() : "",
      idempotency_key: currentIdempotencyKey,
    };

    checkoutBtn.disabled = true;
    checkoutBtn.textContent = "Printing KOT and customer receipt...";

    try {
      const resp = await fetch(checkoutUrl, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
          "X-Requested-With": "XMLHttpRequest",
        },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        window.showToast(data.error || "Failed to generate bill.", "error");
        return;
      }

      cart = [];
      selectedPaymentMethod = "";
      paymentBtns.forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-checked", "false");
      });
      tableNumberEl.value = "1";
      tableNumberEl.dispatchEvent(new Event("change"));
      if (paymentRefEl) paymentRefEl.value = "";
      if (kitchenNotesEl) kitchenNotesEl.value = "";
      if (discountTypeEl) {
        discountTypeEl.value = "none";
        discountValueEl.value = "0";
        discountValueEl.disabled = true;
      }
      currentIdempotencyKey = generateKey();
      renderCart();
      closeCartDrawer();

      const combinedPrintUrl = data.receipt_url + "?autoprint=1";
      modalBillNo.textContent = data.bill_number;
      if (modalKotNo) modalKotNo.textContent = data.kot_number || "-";
      modalBillTotal.textContent = currency + parseFloat(data.grand_total).toFixed(2);
      modalPrintLink.href = combinedPrintUrl;
      modalDetailLink.href = data.detail_url;

      const printStatusEl = document.getElementById("modal-print-status");
      const printWin = window.open(combinedPrintUrl, "_blank");
      if (printWin) {
        if (printStatusEl) {
          printStatusEl.textContent = "Print job #" + (data.print_job_id || "-") + " opened (KOT + Customer Receipt).";
        }
        window.showToast(`Bill ${data.bill_number} & KOT ${data.kot_number || ""} sent to print!`, "success");
      } else {
        if (printStatusEl) {
          printStatusEl.textContent = "Popup blocked by browser. Click 'Print Bill' below to print KOT + Customer Receipt.";
        }
        window.showToast(`Bill ${data.bill_number} generated! Click Print Bill if popup was blocked.`, "info");
      }
      successModal.classList.add("open");
    } catch (err) {
      window.showToast("Network error while generating bill.", "error");
    } finally {
      checkoutBtn.disabled = false;
      checkoutBtn.textContent = "Print Bill";
    }
  });

  if (modalCloseBtn) {
    modalCloseBtn.addEventListener("click", () => {
      successModal.classList.remove("open");
    });
  }

  renderActiveCategoryChips();
  renderProducts();
  renderCart();
})();
