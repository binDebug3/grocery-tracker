import {archivedCategories, categories, cents, ensureCategory, label} from './app.js';
import {markPredictedCategory, setCatalogCandidate, updateItemNamePreview} from './receipt-item-fields.js';

import {showSpendingExclusion} from './receipt-exclusions.js';

export function createReceiptItems({markDirty, queueDraftSave, updateConfidenceSummary, updateReceiptCheck, updateConfirmButton}) {
  const itemControl = 'button, input, select, textarea, label, a';

  function itemPriceCents(value) {
    const text = value.trim();
    const amount = /^\d+$/.test(text) ? Number(text) : cents(text);
    return Number.isSafeInteger(amount) ? amount : null;
  }

  function formatItemPriceInput(input, event, compact) {
    if (event.isComposing || input.selectionEnd !== input.value.length) return false;
    const value = input.value.trim();
    if (compact && event.data === '.' && /^\d+\.\d{2}\.$/.test(value)) {
      input.value = `${itemPriceCents(value.slice(0, -1))}.`;
      return false;
    }
    const continuing = compact && (
      (event.inputType === 'insertText' && /^\d+$/.test(event.data ?? '')) ||
      event.inputType === 'deleteContentBackward'
    );
    if (!/^\d+$/.test(value) && !continuing) return false;
    const amount = itemPriceCents(value.replace('.', ''));
    if (amount === null) return false;
    input.value = amount === 0 && continuing && event.inputType === 'deleteContentBackward'
      ? '' : (amount / 100).toFixed(2);
    return input.value !== '';
  }

  function itemField(name, value, fieldClass, type = 'text') {
    const wrapper = document.createElement('label'); wrapper.className = fieldClass; wrapper.append(label(name, 'item-field-label'));
    const input = document.createElement('input'); input.type = type; if (fieldClass === 'item-price') input.inputMode = 'decimal'; input.value = value ?? ''; wrapper.append(input); return wrapper;
  }

  function itemDragHandle(editor) {
    const handle = document.createElement('button');
    handle.type = 'button';
    handle.className = 'item-grip';
    handle.textContent = '☰';
    handle.title = 'Drag to reorder, or use the Up and Down arrow keys';
    let suppressClick = false;
    editor.addEventListener('click', event => {
      if (!suppressClick) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      suppressClick = false;
    }, true);
    function saveOrder() {
      markDirty();
      updateItems();
      queueDraftSave();
    }
    handle.addEventListener('keydown', event => {
      if (!['ArrowUp', 'ArrowDown'].includes(event.key)) return;
      event.preventDefault();
      const up = event.key === 'ArrowUp';
      const neighbor = up ? editor.previousElementSibling : editor.nextElementSibling;
      if (!neighbor) return;
      if (up) neighbor.before(editor);
      else neighbor.after(editor);
      saveOrder();
      handle.focus({preventScroll: true});
    });
    editor.addEventListener('pointerdown', event => {
      if (handle.disabled || !event.isPrimary || event.button !== 0) return;
      const fromHandle = handle.contains(event.target);
      const control = event.target.closest(itemControl);
      if (!fromHandle && control && !control.matches('.item-name-preview')) return;
      const list = editor.parentElement;
      const pointer = event.pointerId;
      const listeners = new AbortController();
      const options = {signal: listeners.signal};
      const original = editor.getBoundingClientRect();
      const origin = editor.nextElementSibling;
      const placeholder = document.createElement('div');
      placeholder.className = 'item-drop-placeholder';
      placeholder.setAttribute('aria-hidden', 'true');
      placeholder.style.height = `${original.height}px`;
      const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
      let point = event;
      let frame;
      let dragging = false;
      let cancelled = false;
      let edgeSince = null;
      let direction = 0;
      let previousTime;
      let armed = fromHandle;
      let timer;

      function movePlaceholder() {
        const center = point.clientY - event.clientY + original.top + original.height / 2;
        const rows = [...list.children].filter(row => row !== editor && row !== placeholder);
        const listTop = list.getBoundingClientRect().top;
        const next = rows.find(row => center < listTop + row.offsetTop + row.offsetHeight / 2) || null;
        if ((placeholder.nextElementSibling === editor ? editor.nextElementSibling : placeholder.nextElementSibling) === next) return;
        const before = rows.map(row => row.getBoundingClientRect().top);
        list.insertBefore(placeholder, next);
        if (reducedMotion) return;
        rows.forEach((row, index) => {
          row.getAnimations().forEach(animation => animation.cancel());
          const shift = before[index] - row.getBoundingClientRect().top;
          if (Math.abs(shift) > 1) row.animate(
            [{transform: `translateY(${shift}px)`}, {transform: 'none'}],
            {duration: 150, easing: 'ease-out'},
          );
        });
      }

      function followPointer(time) {
        const bottom = Math.min(window.innerHeight, window.visualViewport?.height || window.innerHeight)
          - (document.querySelector('.bottom-nav').offsetHeight || 0);
        const zone = 70;
        const topDepth = Math.max(0, zone - point.clientY);
        const bottomDepth = Math.max(0, point.clientY - (bottom - zone));
        const edgeDirection = topDepth ? -1 : bottomDepth ? 1 : 0;
        if (edgeDirection !== direction) { direction = edgeDirection; edgeSince = time; }
        if (direction && time - edgeSince > 130 && previousTime !== undefined) {
          const depth = Math.min(1, Math.max(topDepth, bottomDepth) / zone);
          const speed = 100 + 420 * depth * depth;
          window.scrollBy(0, direction * speed * Math.min(32, time - previousTime) / 1000);
        }
        previousTime = time;
        editor.style.transform = `translate(${point.clientX - event.clientX}px, ${point.clientY - event.clientY}px)${reducedMotion ? '' : ' rotate(-0.7deg)'}`;
        movePlaceholder();
        frame = requestAnimationFrame(followPointer);
      }

      function capture() {
        list.setPointerCapture(pointer);
        document.documentElement.classList.add('receipt-reordering');
      }

      function stopWaiting(event) {
        if (event.pointerId !== pointer || list.hasPointerCapture(pointer)) return;
        clearTimeout(timer);
        listeners.abort();
      }

      if (fromHandle) {
        event.preventDefault();
        if (event.pointerType === 'mouse') handle.focus({preventScroll: true});
        capture();
      } else {
        timer = setTimeout(() => { armed = true; }, 350);
        editor.addEventListener('touchmove', movement => {
          if (armed && movement.cancelable && movement.touches.length === 1) movement.preventDefault();
        }, {...options, passive: false});
        editor.addEventListener('contextmenu', menu => {
          if (armed) menu.preventDefault();
        }, options);
        document.addEventListener('pointerup', stopWaiting, options);
        document.addEventListener('pointercancel', stopWaiting, options);
      }
      document.addEventListener('pointermove', movement => {
        if (movement.pointerId !== pointer) return;
        point = movement;
        if (!armed) {
          if (Math.hypot(point.clientX - event.clientX, point.clientY - event.clientY) >= 6) stopWaiting(movement);
          return;
        }
        if (dragging || Math.abs(point.clientY - event.clientY) < 6) return;
        if (!fromHandle) capture();
        dragging = true;
        editor.before(placeholder);
        editor.classList.add('item-dragging');
        Object.assign(editor.style, {top: `${original.top}px`, left: `${original.left}px`, width: `${original.width}px`});
        frame = requestAnimationFrame(followPointer);
      }, options);
      document.addEventListener('pointercancel', movement => {
        if (movement.pointerId === pointer) cancelled = true;
      }, options);
      list.addEventListener('lostpointercapture', lost => {
        if (lost.target !== list || lost.pointerId !== pointer) return;
        clearTimeout(timer);
        listeners.abort();
        document.documentElement.classList.remove('receipt-reordering');
        if (!dragging) return;
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 0);
        cancelAnimationFrame(frame);
        const held = editor.getBoundingClientRect();
        const moved = !cancelled && (placeholder.nextElementSibling === editor
          ? editor.nextElementSibling !== origin : placeholder.nextElementSibling !== origin);
        if (!cancelled) placeholder.replaceWith(editor);
        else placeholder.remove();
        editor.classList.remove('item-dragging');
        for (const property of ['top', 'left', 'width', 'transform']) editor.style.removeProperty(property);
        if (!reducedMotion) {
          const dropped = editor.getBoundingClientRect();
          editor.animate(
            [{transform: `translate(${held.left - dropped.left}px, ${held.top - dropped.top}px)`}, {transform: 'none'}],
            {duration: 140, easing: 'ease-out'},
          );
        }
        if (moved) saveOrder();
      }, options);
    });
    return handle;
  }

  let removedReviewItem = null;
  let reviewItemSequence = 0;

  function setItemExpanded(editor, expanded) {
    editor.classList.toggle('item-expanded', expanded);
    const toggle = editor.querySelector('.item-disclosure');
    toggle.setAttribute('aria-expanded', String(expanded));
    toggle.setAttribute('aria-label', expanded ? 'Collapse item details' : 'Expand item details');
  }

  function updateItemDisclosureControls(editors = [...document.querySelectorAll('.item-editor')]) {
    const hasCollapsed = editors.some(editor => !editor.classList.contains('item-expanded'));
    const hasExpanded = editors.some(editor => editor.classList.contains('item-expanded'));
    for (const button of document.querySelectorAll('[data-expand-items]')) button.disabled = !hasCollapsed;
    for (const button of document.querySelectorAll('[data-collapse-items]')) button.disabled = !hasExpanded;
  }

  function clearReviewItems() {
    document.querySelector('#item-list').replaceChildren();
    document.querySelector('#item-removal').hidden = true;
    removedReviewItem = null;
  }

  function removeReviewItem(editor) {
    const next = editor.nextElementSibling;
    const previous = editor.previousElementSibling;
    removedReviewItem = {editor, next, previous};
    editor.remove();
    document.querySelector('#item-removal').hidden = false;
    markDirty();
    updateItems();
    queueDraftSave();
    document.querySelector('#undo-item-removal').focus({preventScroll: true});
  }

  function addItem(item = {}, placement = 'bottom') {
    const editor = buildItemEditor(item);
    if (placement === 'top') document.querySelector('#item-list').prepend(editor);
    else document.querySelector('#item-list').append(editor);
    updateItems();
    return editor;
  }

  function buildItemEditor(item) {
    const editor = document.createElement('div'); editor.className = 'item-editor';
    if (item.id) editor.dataset.lineId = item.id;
    const discount = item.kind === 'discount';
    editor.dataset.kind = discount ? 'discount' : 'purchase';
    if (item.name && item.price_cents == null) editor.classList.add('needs-price');
    const main = document.createElement('div'); main.className = 'item-main';
    const order = document.createElement('div'); order.className = 'item-order';
    order.append(label('', 'item-number'), itemDragHandle(editor));
    main.append(order);
    if (item.ocr_confidence != null) {
      const level = item.ocr_confidence >= 0.9 ? 'clear' : 'check';
      const cue = label('●', 'confidence-cue'); cue.dataset.level = level; cue.title = `OCR text score ${Math.round(item.ocr_confidence * 100)}%`; cue.setAttribute('aria-label', cue.title); main.append(cue);
      editor.dataset.confidence = level;
    }
    const nameField = document.createElement('div');
    nameField.className = 'item-name';
    const nameLabel = itemField(discount ? 'Discount' : 'Item', item.name || '', 'item-name-label');
    const nameInput = nameLabel.querySelector('input');
    nameInput.addEventListener('input', () => {
      exclude.setAttribute('aria-label', `Exclude ${nameInput.value || 'item'} from spending`);
    });
    const namePreview = document.createElement('button');
    namePreview.type = 'button'; namePreview.className = 'item-name-preview';
    namePreview.addEventListener('click', () => {
      nameField.classList.add('item-name-editing');
      nameInput.focus({preventScroll: true});
    });
    nameInput.addEventListener('blur', () => {
      nameField.classList.remove('item-name-editing');
      updateItemNamePreview(editor);
    });
    const exclusion = document.createElement('label');
    exclusion.className = 'item-exclusion';
    const exclude = document.createElement('input');
    exclude.type = 'checkbox';
    exclude.setAttribute('aria-label', `Exclude ${nameInput.value || 'item'} from spending`);
    exclude.checked = !!item.excluded_from_spending;
    for (const type of ['input', 'change']) exclude.addEventListener(type, event => event.stopPropagation());
    exclusion.append(exclude);
    order.append(exclusion);
    const excludedStatus = label('Excluded from spending', 'item-exclusion-status');
    nameField.append(nameLabel, namePreview, excludedStatus);

    main.append(nameField);
    editor.append(main);
    showSpendingExclusion(editor, !!item.excluded_from_spending);
    updateItemNamePreview(editor);
    const amount = item.price_cents == null ? '' : (Math.abs(item.price_cents) / 100).toFixed(2);
    const price = itemField(discount ? 'Discount amount' : 'Price', amount, 'item-price');
    const priceInput = price.querySelector('input');
    for (const input of [nameInput, priceInput]) {
      input.addEventListener('keydown', event => {
        if (event.key === 'Enter' && !event.isComposing && matchMedia('(max-width: 650px)').matches) {
          event.preventDefault();
          input.blur();
          if (input === nameInput) namePreview.focus({preventScroll: true});
        }
      });
    }
    priceInput.placeholder = '—';
    price.insertBefore(label(discount ? '−$' : '$', 'money-prefix'), priceInput);
    main.append(price);
    let compactPrice = false;
    priceInput.addEventListener('input', event => {
      compactPrice = formatItemPriceInput(priceInput, event, compactPrice);
      editor.classList.toggle('needs-price', !!nameInput.value.trim() && !priceInput.value);
    });
    priceInput.addEventListener('blur', () => {
      compactPrice = false;
      const amount = itemPriceCents(priceInput.value);
      if (amount === null) return;
      const formatted = (amount / 100).toFixed(2);
      if (priceInput.value === formatted) return;
      priceInput.value = formatted;
      priceInput.dispatchEvent(new Event('input', {bubbles: true}));
    });
    const toggle = document.createElement('button');
    toggle.type = 'button'; toggle.className = 'item-disclosure';
    toggle.append(label('', 'item-chevron'));
    toggle.setAttribute('aria-controls', `review-item-fields-${++reviewItemSequence}`);
    toggle.addEventListener('click', () => {
      setItemExpanded(editor, !editor.classList.contains('item-expanded'));
      updateItemDisclosureControls();
    });
    editor.addEventListener('click', event => {
      if (event.target.closest(itemControl) || editor.classList.contains('item-expanded')) return;
      setItemExpanded(editor, true);
      updateItemDisclosureControls();
    });
    main.append(toggle);
    const remove = document.createElement('button');
    remove.type = 'button'; remove.className = 'remove-item';
    remove.setAttribute('aria-label', discount ? 'Remove discount' : 'Remove item');
    remove.append(label('×', 'item-remove-icon'), label('Remove', 'item-remove-text'));
    remove.addEventListener('click', () => removeReviewItem(editor));
    setItemExpanded(editor, false);
    const meta = document.createElement('div'); meta.className = 'item-meta';
    const fields = document.createElement('div'); fields.className = 'item-quantity-fields';
    fields.id = toggle.getAttribute('aria-controls');
    if (discount) {
      fields.append(remove);
      meta.append(fields);
      editor.append(meta, label('Discount amount needed', 'price-hint'));
      nameInput.addEventListener('input', () => updateItemNamePreview(editor));
      return editor;
    }
    const quantityField = itemField('Qty', item.quantity ?? '1', 'item-qty');
    if (item.quantity === '') {
      const input = quantityField.querySelector('input');
      input.placeholder = 'Check';
      input.title = 'Check the printed weight. Blank weights are excluded from price comparisons.';
    }
    const unitField = itemField('Unit', item.unit || 'each', 'item-unit');
    fields.append(quantityField, unitField, remove);
    meta.append(fields);
    const category = document.createElement('div'); category.className = 'item-category';
    const select = document.createElement('select');
    select.setAttribute('aria-label', 'Category');
    for (const value of categories) select.add(new Option(value, value));
    const savedCategory = item.category || 'Uncategorized';
    if (!categories.includes(savedCategory)) select.add(new Option(savedCategory, savedCategory));
    select.value = savedCategory;
    category.append(select);
    const aiNote = label('AI · Unverified', 'ai-category-note');
    aiNote.setAttribute('aria-hidden', 'true');
    category.append(aiNote);
    markPredictedCategory(select, item.category_predicted === true && savedCategory !== 'Uncategorized');
    const newOption = document.createElement('option'); newOption.value = '__new__'; newOption.textContent = '＋ New category'; select.append(newOption);
    const newCategory = document.createElement('input'); newCategory.type = 'text'; newCategory.maxLength = 80; newCategory.setAttribute('aria-label', 'New category name'); newCategory.hidden = true; category.append(newCategory);
    select.addEventListener('change', () => {
      markPredictedCategory(select, false);
      if (select.value === '__new__') { newCategory.hidden = false; newCategory.focus(); }
    });
    function finishCategory() {
      if (newCategory.hidden) return;
      const name = newCategory.value.trim(); newCategory.hidden = true; newCategory.value = '';
      const retired = archivedCategories.some(category => category.toLowerCase() === name.toLowerCase());
      select.value = name && !retired ? ensureCategory(name) : 'Uncategorized';
      if (retired) document.querySelector('#save-message').textContent = 'Restore this category in Settings before using it again.';
      markDirty(); updateConfirmButton();
    }
    newCategory.addEventListener('blur', finishCategory);
    newCategory.addEventListener('keydown', event => { if (event.key === 'Enter') { event.preventDefault(); finishCategory(); } });
    const measured = label('', 'item-measured');
    function updateMeasured() {
      const quantity = quantityField.querySelector('input').value;
      const unit = unitField.querySelector('input').value.trim();
      measured.textContent = quantity === '1' && unit.toLowerCase() === 'each'
        ? '' : [quantity, unit].filter(Boolean).join(' ');
    }
    fields.addEventListener('input', updateMeasured);
    updateMeasured();
    meta.append(category, measured); editor.append(meta);
    const priceHint = label('Price needed—check the receipt', 'price-hint'); editor.append(priceHint);
    const remember = document.createElement('label'); remember.className = 'item-remember'; remember.hidden = true;
    const rememberBox = document.createElement('input'); rememberBox.type = 'checkbox'; remember.append(rememberBox, label('Remember this name for next time'));
    editor.append(remember);
    editor.dataset.rawName = item.raw_name || item.name || '';
    editor.dataset.itemCode = item.item_code || '';
    editor.dataset.initialName = item.name || '';
    editor.dataset.manualItem = String(item.manual_item === true);
    const candidateButton = document.createElement('button'); candidateButton.type = 'button'; candidateButton.className = 'catalog-candidate';
    candidateButton.addEventListener('click', () => { nameInput.value = candidateButton.dataset.name; nameInput.dispatchEvent(new Event('input', {bubbles: true})); rememberBox.checked = true; candidateButton.hidden = true; });
    editor.append(candidateButton); setCatalogCandidate(editor, item);
    nameInput.addEventListener('input', () => {
      updateItemNamePreview(editor);
      editor.classList.toggle('needs-price', !!nameInput.value.trim() && !price.querySelector('input').value);
      remember.hidden = nameInput.value.trim() === editor.dataset.initialName;
      if (remember.hidden) { rememberBox.checked = false; delete remember.dataset.choice; }
      else if (remember.dataset.choice !== 'manual') rememberBox.checked = editor.dataset.manualItem !== 'true';
    });
    rememberBox.addEventListener('change', () => { remember.dataset.choice = 'manual'; });
    function markEdited() { if (editor.dataset.confidence && editor.dataset.confidence !== 'edited') { editor.dataset.confidence = 'edited'; const cue = editor.querySelector('.confidence-cue'); cue.dataset.level = 'edited'; cue.title = 'Edited after OCR'; cue.setAttribute('aria-label', cue.title); updateConfidenceSummary(); } }
    editor.addEventListener('input', markEdited);
    editor.addEventListener('change', markEdited);
    return editor;
  }

  function updateItems() {
    const editors = [...document.querySelectorAll('.item-editor')];
    document.querySelector('#item-count').textContent = `(${editors.length})`;
    editors.forEach((editor, index) => {
      editor.querySelector('.item-number').textContent = String(index + 1);
      const handle = editor.querySelector('.item-grip');
      handle.disabled = editors.length < 2;
      handle.setAttribute('aria-label', `Reorder item ${index + 1}`);
    });
    for (const count of document.querySelectorAll('[data-item-total]')) {
      count.textContent = `${editors.length} ${editors.length === 1 ? 'item' : 'items'}`;
    }
    updateItemDisclosureControls(editors);
    updateConfidenceSummary();
    updateReceiptCheck();
    updateConfirmButton();
  }

  function linePriceCents(editor) {
    const amount = itemPriceCents(editor.querySelector('.item-price input').value);
    if (editor.dataset.kind === 'discount') return amount !== null && amount > 0 ? -amount : null;
    return amount;
  }

  function addReviewItem(placement) {
    markDirty();
    const editor = addItem({manual_item: true}, placement);
    queueDraftSave();
    editor.scrollIntoView({block: 'center', behavior: 'smooth'});
    editor.querySelector('.item-name').classList.add('item-name-editing');
    editor.querySelector('.item-name input').focus({preventScroll: true});
  }
  for (const button of document.querySelectorAll('[data-expand-items], [data-collapse-items]')) {
    button.addEventListener('click', () => {
      const expand = button.hasAttribute('data-expand-items');
      for (const editor of document.querySelectorAll('.item-editor')) setItemExpanded(editor, expand);
      updateItemDisclosureControls();
      button.parentElement.querySelector(expand ? '[data-collapse-items]' : '[data-expand-items]').focus({preventScroll: true});
    });
  }
  document.querySelector('#undo-item-removal').addEventListener('click', () => {
    if (!removedReviewItem) return;
    const {editor, next, previous} = removedReviewItem;
    const list = document.querySelector('#item-list');
    if (next?.parentElement === list) next.before(editor);
    else if (previous?.parentElement === list) previous.after(editor);
    else list.append(editor);
    removedReviewItem = null;
    document.querySelector('#item-removal').hidden = true;
    markDirty();
    updateItems();
    queueDraftSave();
    const toggle = editor.querySelector('.item-disclosure');
    (toggle.offsetWidth ? toggle : editor.querySelector('.item-name input')).focus({preventScroll: true});
  });

  document.querySelector('#add-item').addEventListener('click', () => addReviewItem('top'));
  document.querySelector('#add-item-bottom').addEventListener('click', () => addReviewItem('bottom'));
  document.querySelector('#add-discount').addEventListener('click', () => {
    markDirty();
    const editor = addItem({kind: 'discount', name: 'Discount'});
    queueDraftSave();
    editor.scrollIntoView({block: 'nearest'});
    editor.querySelector('.item-price input').focus({preventScroll: true});
  });
  return {addItem, clearReviewItems, linePriceCents, updateItems};
}
