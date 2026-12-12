import {openReceiptExport} from './receipt-export.js';
import {markBatchReceiptReviewed, receipts} from './receipt-list.js';
import {activeAccount, activeTracker} from './settings.js';
import {purchases} from './insights.js';
import {
  archivedCategories, categories, cents, ensureCategory, label, loadCategories, money,
  request, showView, views,
} from './app.js';

let currentReceipt = null;
const comparisonDownload = document.querySelector('#download-receipt-comparison');
let reviewPollTimer = null;
let reviewFormDirty = false;
let manualReview = false;
let draftSaveTimer = null;
let draftSaveVersion = 0;

const catalogRequests = new Set();

let receiptOpenVersion = 0;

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

function setCatalogCandidate(editor, item) {
  const button = editor.querySelector('.catalog-candidate');
  const candidate = item.catalog_candidate;
  button.hidden = !candidate || candidate.name === editor.querySelector('.item-name input').value;
  if (button.hidden) return;
  button.dataset.name = candidate.name;
  button.textContent = `Use ${candidate.name} · catalog suggestion`;
  button.title = `${candidate.source.replaceAll('_', ' ')} · ${Math.round(candidate.score * 100)}% text match; check against receipt`;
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
    reviewFormDirty = true;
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

function updateItemNamePreview(editor) {
  const name = editor.querySelector('.item-name input').value;
  const preview = editor.querySelector('.item-name-preview');
  preview.textContent = name || 'Item name';
  preview.setAttribute('aria-label', name ? `Edit ${name}` : 'Enter item name');
}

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
  reviewFormDirty = true;
  updateItems();
  queueDraftSave();
  document.querySelector('#undo-item-removal').focus({preventScroll: true});
}

function markPredictedCategory(select, predicted) {
  const category = select.closest('.item-category');
  category.classList.toggle('ai-category-unverified', predicted);
  category.querySelector('.ai-category-note').hidden = !predicted;
  if (predicted) select.setAttribute('aria-description', 'AI prediction, unverified');
  else select.removeAttribute('aria-description');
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
  nameField.append(nameLabel, namePreview);
  main.append(nameField);
  editor.append(main);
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
    reviewFormDirty = true; updateConfirmButton();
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

function reviewPayload() {
  const form = document.querySelector('#review-form');
  const total = form.elements.total.value ? cents(form.elements.total.value) : null;
  const tax = form.elements.tax.value ? cents(form.elements.tax.value) : null;
  if ((form.elements.total.value && total === null) || (form.elements.tax.value && tax === null)) return null;
  const items = [...document.querySelectorAll('.item-editor')].map(editor => {
    const name = editor.querySelector('.item-name input').value.trim();
    const kind = editor.dataset.kind;
    const price_cents = linePriceCents(editor);
    if (kind === 'discount') return {kind, name, price_cents};
    return {kind, raw_name: editor.dataset.rawName || name, item_code: editor.dataset.itemCode || '', name, remember_name: editor.querySelector('.item-remember input').checked, category: editor.querySelector('.item-category select').value, quantity: editor.querySelector('.item-qty input').value, unit: editor.querySelector('.item-unit input').value, price_cents};
  });
  if (items.some(item => !item.name || item.price_cents === null || item.category === '__new__')) return null;
  const payload = {items, total_cents: total, tax_cents: tax};
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) payload[name] = form.elements[name].value;
  return payload;
}

function draftPayload() {
  const form = document.querySelector('#review-form');
  const fields = {};
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code', 'total', 'tax']) fields[name] = form.elements[name].value;
  const items = [...document.querySelectorAll('.item-editor')].map(editor => {
    const kind = editor.dataset.kind;
    const name = editor.querySelector('.item-name input').value;
    const price_text = editor.querySelector('.item-price input').value;
    if (kind === 'discount') return {kind, name, price_text};
    return {
      kind, name, price_text,
      raw_name: editor.dataset.rawName || '', item_code: editor.dataset.itemCode || '', initial_name: editor.dataset.initialName || '',
      remember_name: editor.querySelector('.item-remember input').checked,
      manual_item: editor.dataset.manualItem === 'true',
      remember_choice: editor.querySelector('.item-remember').dataset.choice || '',
      category: editor.querySelector('.item-category select').value, quantity: editor.querySelector('.item-qty input').value,
      category_predicted: !!editor.querySelector('.ai-category-unverified'),
      unit: editor.querySelector('.item-unit input').value,
    };
  });
  return {fields, items};
}

function draftKey(id) { return `grocery-review-draft-${activeAccount}-${activeTracker.id}-${id}`; }

function queueDraftSave() {
  if (!currentReceipt || currentReceipt.status === 'confirmed' || currentReceipt.deleted_at) return;
  draftSaveVersion += 1;
  const snapshot = {payload: draftPayload(), updated_at: new Date().toISOString()};
  try { localStorage.setItem(draftKey(currentReceipt.id), JSON.stringify(snapshot)); } catch (_) { /* Server save remains available. */ }
  document.querySelector('#draft-status').textContent = 'Saving draft…';
  clearTimeout(draftSaveTimer);
  draftSaveTimer = setTimeout(() => saveDraft(), 800);
}

async function saveDraft(keepalive = false) {
  clearTimeout(draftSaveTimer);
  if (!currentReceipt || currentReceipt.status === 'confirmed' || currentReceipt.deleted_at || !reviewFormDirty) return;
  const id = currentReceipt.id; const version = draftSaveVersion; const payload = draftPayload();
  try {
    await request(`/api/receipts/${id}/draft`, {method: 'PUT', body: JSON.stringify(payload), keepalive});
    if (currentReceipt?.id === id && currentReceipt.status !== 'confirmed' && version === draftSaveVersion) {
      try { localStorage.removeItem(draftKey(id)); } catch (_) { /* Server copy is saved. */ }
      document.querySelector('#draft-status').textContent = 'Draft saved';
    }
  } catch (_) { if (currentReceipt?.id === id) document.querySelector('#draft-status').textContent = 'Saved on this device; tap Save draft to retry'; }
}

function restoreDraft(receipt) {
  if (receipt.status === 'confirmed' || receipt.deleted_at) return false;
  let local = null;
  try { local = JSON.parse(localStorage.getItem(draftKey(receipt.id))); } catch (_) { /* Use server draft. */ }
  const server = receipt.draft;
  const selected = local && (!server || Date.parse(local.updated_at) > Date.parse(server.updated_at)) ? local : server;
  if (!selected?.payload?.fields || !Array.isArray(selected.payload.items)) return false;
  const form = document.querySelector('#review-form');
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code', 'total', 'tax']) form.elements[name].value = selected.payload.fields[name] || '';
  clearReviewItems();
  const draftItems = selected.payload.items.length ? selected.payload.items : (receipt.suggestions?.items || []);
  draftItems.forEach(item => {
    const editor = addItem({...item, price_cents: null});
    editor.querySelector('.item-price input').value = item.price_text || '';
    editor.classList.toggle('needs-price', !!item.name && !item.price_text);
    editor.dataset.initialName = item.initial_name ?? item.name ?? '';
    const remember = editor.querySelector('.item-remember');
    if (!remember) return;
    remember.hidden = item.name === editor.dataset.initialName;
    remember.querySelector('input').checked = !!item.remember_name;
    if (item.remember_choice) remember.dataset.choice = item.remember_choice;
  });
  reviewFormDirty = true;
  updateItems();
  document.querySelector('#draft-status').textContent = 'Draft restored';
  return true;
}

function savedReviewPayload(receipt) {
  const items = receipt.items.map(item => {
    const {name, price_cents} = item;
    if (item.kind === 'discount') return {kind: 'discount', name, price_cents};
    return {
      kind: 'purchase', raw_name: item.raw_name, item_code: item.item_code || '', name,
      remember_name: false, category: item.category, quantity: item.quantity,
      unit: item.unit, price_cents,
    };
  });
  const payload = {items, total_cents: receipt.total_cents, tax_cents: receipt.tax_cents};
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) payload[name] = receipt[name] || '';
  return payload;
}

function updateConfirmButton() {
  const button = document.querySelector('#review-form [type=submit]');
  if (!currentReceipt) { button.disabled = true; button.textContent = 'Add details'; return; }
  if (currentReceipt.deleted_at) { button.disabled = true; button.textContent = 'In Trash'; return; }
  const payload = reviewPayload();
  if (!payload) { button.disabled = true; button.textContent = 'Complete details'; return; }
  if (currentReceipt.status === 'confirmed' && JSON.stringify(payload) === JSON.stringify(savedReviewPayload(currentReceipt))) {
    button.disabled = true; button.textContent = 'Confirmed'; return;
  }
  button.disabled = false;
  button.textContent = currentReceipt.status === 'confirmed' ? 'Save changes' : 'Confirm purchase';
}

function updateConfidenceSummary() {
  const editors = [...document.querySelectorAll('.item-editor')];
  const check = editors.filter(editor => editor.dataset.confidence === 'check').length;
  const clear = editors.filter(editor => editor.dataset.confidence === 'clear').length;
  const edited = editors.filter(editor => editor.dataset.confidence === 'edited').length;
  const parts = [];
  if (clear) parts.push(`${clear} clear OCR read${clear === 1 ? '' : 's'}`);
  if (check) parts.push(`${check} to check`);
  if (edited) parts.push(`${edited} edited`);
  document.querySelector('#confidence-summary').textContent = parts.length ? parts.join(' · ') : 'Check each item against the receipt';
}

function updateReceiptCheck() {
  const form = document.querySelector('#review-form');
  const prices = [...document.querySelectorAll('.item-editor')].map(linePriceCents);
  const total = cents(form.elements.total.value);
  const tax = form.elements.tax.value === '' ? null : cents(form.elements.tax.value);
  const panel = document.querySelector('#receipt-check');
  const summary = document.querySelector('#receipt-check-text');
  const marker = document.querySelector('#receipt-check-marker');
  marker.hidden = true;
  const detail = document.querySelector('#receipt-check-detail');
  if (!prices.length || total === null || prices.includes(null)) { summary.textContent = 'Totals need item prices and a receipt total'; detail.textContent = ''; panel.dataset.state = 'pending'; return; }
  const purchases = prices.reduce((sum, price) => sum + Math.max(0, price), 0);
  const discounts = prices.reduce((sum, price) => sum - Math.min(0, price), 0);
  const subtotal = purchases - discounts;
  const expected = subtotal + (tax || 0);
  const difference = expected - total;
  const taxText = tax === null ? 'tax unknown' : `tax ${money(tax)}`;
  const printedSubtotal = currentReceipt?.suggestions?.subtotal_cents;
  const subtotalDifference = printedSubtotal == null || printedSubtotal === purchases ? 0 : subtotal - printedSubtotal;
  const direction = amount => `${money(Math.abs(amount))} ${amount > 0 ? 'over' : 'under'}`;
  summary.textContent = difference ? `Check totals · ${direction(difference)} receipt total`
    : subtotalDifference ? `Check totals · ${direction(subtotalDifference)} printed subtotal`
    : tax === null ? 'Check tax against receipt' : '✓ Matches receipt total';
  detail.textContent = `Items ${money(purchases)}${discounts ? ` − discounts ${money(discounts)}` : ''} + ${taxText} = ${money(expected)} · Receipt ${money(total)}${difference ? ' · Check discounts or fees' : ''}${subtotalDifference ? ` · Items are ${direction(subtotalDifference)} printed subtotal` : ''}`;
  marker.hidden = tax === null && !difference && !subtotalDifference;
  marker.dataset.direction = Math.sign(difference || subtotalDifference);
  const previousState = panel.dataset.state;
  panel.dataset.state = difference || subtotalDifference ? 'mismatch' : tax === null ? 'pending' : 'match';
  if (panel.dataset.state === 'mismatch') panel.open = true;
  else if (previousState === 'mismatch') panel.open = false;
}

function renderOcr(receipt) {
  const ocrPanel = document.querySelector('#ocr-panel'); ocrPanel.hidden = !receipt.ocr;
  if (!receipt.ocr) return;
  document.querySelector('#ocr-engine').textContent = `${receipt.ocr.engine} ${receipt.ocr.engine_version}`;
  document.querySelector('#ocr-message').textContent = receipt.ocr.status === 'failed' ? 'Text recognition failed. Review the original image.' : 'Machine-read text; verify against the image.';
  document.querySelector('#ocr-lines').textContent = receipt.ocr.lines.map(line => line.text).join('\n');
}

function updateProcessingBanner(receipt) {
  const banner = document.querySelector('#processing-banner');
  const failed = receipt.ocr?.status === 'failed';
  const waiting = !receipt.deleted_at && !receipt.suggestions && !failed
    && ['uploaded', 'processing'].includes(receipt.status);
  const showLoading = waiting && !manualReview && !reviewFormDirty;
  const message = waiting
    ? (receipt.status === 'uploaded' ? 'Waiting to parse receipt…' : 'Parsing receipt…')
    : (failed ? 'Automatic reading failed. You can enter the details manually.' : '');
  banner.hidden = !message;
  banner.dataset.state = failed ? 'error' : 'processing';
  banner.classList.toggle('review-loading', showLoading);
  banner.textContent = message;
  document.querySelector('#review-form').hidden = showLoading;
  for (const id of ['add-item', 'add-item-bottom', 'add-discount']) {
    document.getElementById(id).hidden = showLoading || !!receipt.deleted_at;
  }
  document.querySelector('#manual-review').hidden = !showLoading;
}

const addressFields = ['street', 'city', 'state', 'zip_code'];
const addressSuggestions = document.querySelector('#address-suggestions');
let addressLookupTimer;
let addressLookupKey = '';
let addressLookupVersion = 0;

function scheduleAddressSuggestions() {
  const form = document.querySelector('#review-form');
  const receipt = currentReceipt;
  const tracker = activeTracker.id;
  const openVersion = receiptOpenVersion;
  const fields = Object.fromEntries(['merchant', ...addressFields].map(
    name => [name, form.elements[name].value.trim()],
  ));
  const enabled = receipt && !receipt.deleted_at && !views.review.hidden
    && fields.merchant && !fields.street;
  const key = enabled ? JSON.stringify([tracker, receiptOpenVersion, fields]) : '';
  if (key === addressLookupKey) return;
  addressLookupKey = key;
  const version = ++addressLookupVersion;
  clearTimeout(addressLookupTimer);
  addressSuggestions.replaceChildren();
  addressSuggestions.hidden = true;
  if (!key) return;

  addressLookupTimer = setTimeout(async () => {
    const current = () => version === addressLookupVersion
      && openVersion === receiptOpenVersion && tracker === activeTracker.id
      && receipt.id === currentReceipt?.id && !views.review.hidden;
    if (!current()) return;
    try {
      const addresses = await request(`/api/receipts/${receipt.id}/address-suggestions`, {
        method: 'POST', body: JSON.stringify(fields),
      });
      if (!current()) return;
      for (const address of addresses) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'secondary-button';
        button.textContent = addressFields.map(field => address[field]).filter(Boolean).join(', ');
        button.addEventListener('click', () => {
          if (!current() || form.elements.street.value.trim()) return;
          for (const field of addressFields) {
            const input = form.elements[field];
            if (!input.value.trim() && address[field]) input.value = address[field];
          }
          form.elements.street.focus();
          form.elements.street.dispatchEvent(new Event('input', {bubbles: true}));
        });
        addressSuggestions.append(button);
      }
      addressSuggestions.hidden = !addresses.length;
    } catch {
      if (current()) addressLookupKey = '';
    }
  }, 250);
}

function updateLocationSummary() {
  const form = document.querySelector('#review-form');
  const city = form.elements.city.value.trim(); const state = form.elements.state.value.trim();
  document.querySelector('#location-summary').textContent = [city, state].filter(Boolean).join(', ') || 'Add address';
}

function updateFieldAttention() {
  const form = document.querySelector('#review-form');
  for (const name of ['merchant', 'purchased_at', 'total']) {
    form.elements[name].closest('label').classList.toggle('needs-attention', !form.elements[name].value);
  }
}

function applySuggestions(receipt) {
  if (receipt.status === 'confirmed' || !receipt.suggestions || reviewFormDirty) return;
  const form = document.querySelector('#review-form');
  const suggestions = receipt.suggestions;
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) {
    if (!form.elements[name].value) form.elements[name].value = suggestions[name] || '';
  }
  if (!form.elements.total.value && suggestions.total_cents != null) form.elements.total.value = (suggestions.total_cents / 100).toFixed(2);
  if (!form.elements.tax.value && suggestions.tax_cents != null) form.elements.tax.value = (suggestions.tax_cents / 100).toFixed(2);
  const editors = [...document.querySelectorAll('.item-editor')];
  if (!editors.length) suggestions.items.forEach(addItem);
  else if (editors.length === suggestions.items.length) editors.forEach((editor, index) => {
    const name = suggestions.items[index].name;
    editor.querySelector('.item-name input').value = name;
    updateItemNamePreview(editor);
    editor.dataset.initialName = name;
    setCatalogCandidate(editor, suggestions.items[index]);
  });
  updateLocationSummary();
  updateFieldAttention();
  if (['street', 'city', 'state', 'zip_code'].every(name => form.elements[name].value)) document.querySelector('#location-details').open = false;
  updateReceiptCheck();
  updateConfirmButton();
}

async function startCatalogLookup(receipt) {
  if (receipt.deleted_at || receipt.status !== 'needs_review' || !receipt.suggestions || (receipt.catalog_status && receipt.catalog_status !== 'failed') || catalogRequests.has(receipt.id)) return;
  if (!receipt.suggestions.items.some(item => item.item_code)) return;
  catalogRequests.add(receipt.id);
  document.querySelector('#save-message').textContent = 'Looking up product names…';
  try { await request(`/api/receipts/${receipt.id}/catalog`, {method: 'POST', body: '{}'}); }
  catch (error) { catalogRequests.delete(receipt.id); document.querySelector('#save-message').textContent = error.message; }
}

const aiPreview = document.querySelector('#ai-preview-dialog');
const aiReviewPanel = document.querySelector('#receipt-ai');
const aiReviewStatus = document.querySelector('#receipt-ai-status');
const aiReviewProposals = document.querySelector('#receipt-ai-proposals');
const aiReviewRetry = document.querySelector('#retry-receipt-ai');
let receiptAICheck = null;
const aiFields = {
  merchant: ['Store', 'merchant'], purchased_at: ['Purchase date', 'purchased_at'],
  total_cents: ['Receipt total', 'total'], tax_cents: ['Tax', 'tax'],
  name: ['Item name', '.item-name input'], quantity: ['Quantity', '.item-qty input'],
  unit: ['Unit', '.item-unit input'], price_cents: ['Line price', '.item-price input'],
  category: ['Category', '.item-category select'],
};

function activeReceiptCheck(check) {
  return check && receiptAICheck === check && !views.review.hidden && currentReceipt?.id === check.id
    && currentReceipt.status === 'needs_review';
}

function previewAI(check) {
  document.querySelector('#ai-preview-destination').textContent = check.destination;
  document.querySelector('#ai-preview-body').textContent = JSON.stringify({
    ...check.body,
    messages: check.body.messages.map(message => ({
      ...message,
      content: message.role === 'user' ? JSON.parse(message.content) : message.content,
    })),
  }, null, 2);
  aiPreview.returnValue = 'cancel';
  aiPreview.showModal();
  return new Promise(resolve => {
    aiPreview.addEventListener('close', () => resolve(aiPreview.returnValue === 'send'), {once: true});
  });
}

function applyReceiptAIValue(input, field, value) {
  input.value = field.endsWith('_cents') ? (value / 100).toFixed(2) : value;
  if (field === 'category') markPredictedCategory(input, true);
  input.dispatchEvent(new Event('input', {bubbles: true}));
}

function renderReceiptAI(check) {
  aiReviewPanel.hidden = !check || check.status === 'skipped';
  aiReviewProposals.replaceChildren();
  aiReviewRetry.hidden = check?.status !== 'unavailable';
  if (!check || aiReviewPanel.hidden) return;
  const messages = {
    loading: 'Checking receipt…', preview: 'Review the data before sending.',
    unavailable: 'AI check unavailable. You can continue reviewing this receipt.',
    cancelled: 'AI check skipped.',
    checked: 'Compare suggestions with the original receipt before applying.',
  };
  aiReviewStatus.textContent = check.message || messages[check.status];
  if (check.status !== 'checked') return;

  const prefill = [];
  for (const proposal of check.suggestions) {
    const {row, field, value, original, item_name: itemName, evidence} = proposal;
    const [caption, selector] = aiFields[field];
    const input = row === null
      ? document.querySelector('#review-form').elements[selector]
      : check.editors[row]?.querySelector(selector);
    const item = input?.closest('.item-editor');
    if (!input?.isConnected || (item && item.dataset.rawName !== check.rawNames[row])) continue;
    const moneyField = field.endsWith('_cents');
    const originalValue = original ?? ({quantity: '1', unit: 'each'}[field] || '');
    const matches = () => input.isConnected && (moneyField
      ? (input.value === '' ? null : cents(input.value)) === original
      : input.value === String(originalValue));
    if (!matches() || (item && field !== 'name' && item.querySelector('.item-name input').value !== itemName)) continue;
    if (field === 'category' && ![...input.options].some(option => option.value === value)) continue;
    if (!reviewFormDirty && (field === 'name' || field === 'category')) {
      prefill.push({input, value, proposal});
      continue;
    }
    const rowElement = document.createElement('li');
    const title = document.createElement('strong');
    const shown = moneyField ? money(value) : value;
    title.textContent = `${itemName ? `${itemName} · ` : ''}${caption} → ${shown}`;
    const source = document.createElement('p');
    source.textContent = evidence.join(' · ');
    const apply = document.createElement('button');
    apply.type = 'button'; apply.className = 'secondary-button'; apply.textContent = 'Apply';
    const dismiss = document.createElement('button');
    dismiss.type = 'button'; dismiss.className = 'plain-link'; dismiss.textContent = 'Dismiss';
    function removeProposal() {
      check.suggestions = check.suggestions.filter(candidate => candidate !== proposal);
      rowElement.remove();
      if (!aiReviewProposals.childElementCount) aiReviewStatus.textContent = 'No pending AI suggestions.';
    }
    apply.addEventListener('click', () => {
      if (!activeReceiptCheck(check) || !matches()) {
        aiReviewStatus.textContent = 'This field changed. Review it against the receipt.';
        apply.disabled = true;
        return;
      }
      applyReceiptAIValue(input, field, value);
      removeProposal();
    });
    dismiss.addEventListener('click', removeProposal);
    rowElement.append(title, source, apply, dismiss);
    aiReviewProposals.append(rowElement);
  }
  for (const {input, value, proposal} of prefill) {
    applyReceiptAIValue(input, proposal.field, value);
    check.suggestions = check.suggestions.filter(candidate => candidate !== proposal);
  }
  if (prefill.length) {
    aiReviewStatus.textContent = 'AI filled item names or categories. Review the fields before confirming.';
  } else if (!aiReviewProposals.childElementCount) {
    aiReviewStatus.textContent = 'No applicable AI suggestions.';
  }
}

function receiptAIEditors(items) {
  const editors = [...document.querySelectorAll('.item-editor')];
  return editors.length === items.length && editors.every(
    (editor, index) => editor.dataset.kind === 'purchase' && editor.dataset.rawName === (items[index].raw_name || items[index].name || '') &&
      (editor.dataset.itemCode || '') === (items[index].item_code || ''),
  ) ? editors : [];
}

async function checkReceiptWithAI(receipt) {
  if (receipt.status !== 'needs_review' || receipt.deleted_at || !receipt.suggestions) return;
  if (receiptAICheck?.id === receipt.id) return;
  const parsedItems = receipt.suggestions.items;
  const rawNames = parsedItems.map(item => item.raw_name || item.name || '');
  const check = {id: receipt.id, status: 'loading', editors: receiptAIEditors(parsedItems), rawNames};
  receiptAICheck = check;
  renderReceiptAI(check);
  const path = `/api/receipts/${receipt.id}/ai-review`;
  try {
    let response = await request(path, {method: 'POST', body: '{}'});
    while (response.status === 'preview' && activeReceiptCheck(check)) {
      check.status = 'preview';
      renderReceiptAI(check);
      if (!await previewAI(response) || !activeReceiptCheck(check)) {
        check.status = 'cancelled';
        if (activeReceiptCheck(check)) renderReceiptAI(check);
        return;
      }
      check.status = 'loading';
      renderReceiptAI(check);
      response = await request(path, {method: 'POST', body: JSON.stringify({approval: response.approval})});
    }
    check.status = response.status === 'preview' ? 'cancelled' : response.status;
    if (check.status === 'unavailable') check.message = response.message;
    check.suggestions = response.suggestions || [];
  } catch (error) {
    check.status = 'unavailable';
    check.message = error.message;
  }
  if (activeReceiptCheck(check)) {
    if (!reviewFormDirty) check.editors = receiptAIEditors(parsedItems);
    renderReceiptAI(check);
  }
}

aiReviewRetry.addEventListener('click', () => {
  if (!activeReceiptCheck(receiptAICheck) || receiptAICheck.status !== 'unavailable') return;
  receiptAICheck = null;
  checkReceiptWithAI(currentReceipt);
});

const duplicateReview = document.querySelector('#duplicate-review');
const duplicateComparison = document.querySelector('#duplicate-comparison');
const duplicateMatch = document.querySelector('#duplicate-match');
const duplicateReviewReason = document.querySelector('#duplicate-review-reason');
const duplicateComparisonStatus = document.querySelector('#duplicate-comparison-status');
const keepDuplicateInline = document.querySelector('#keep-duplicate-inline');
const keptReceiptPairs = new Set();

function duplicatePairKey(first, second) {
  return [first, second].sort().join(':');
}

function currentDuplicateMatches() {
  return (currentReceipt?.duplicate_matches || []).filter(
    match => !keptReceiptPairs.has(duplicatePairKey(currentReceipt.id, match.id))
  );
}

function duplicateDescription(receipt) {
  return [receipt.merchant || 'Store unknown', receipt.purchased_at || 'Date unknown', money(receipt.total_cents)].join(' · ');
}

function renderDuplicateSides() {
  const match = currentDuplicateMatches().find(receipt => receipt.id === duplicateMatch.value);
  if (!match) return;
  const details = currentReceipt.status === 'confirmed' ? currentReceipt : currentReceipt.suggestions;
  const target = document.querySelector('#duplicate-sides');
  target.replaceChildren();
  for (const [caption, receipt, photo] of [
    ['Receipt in review', details, currentReceipt.receipt_image],
    ['Matching receipt', match, match.receipt_image],
  ]) {
    const figure = document.createElement('figure');
    const heading = document.createElement('figcaption');
    heading.append(label(caption), label(duplicateDescription(receipt), 'fine-print'));
    figure.append(heading);
    if (photo) {
      const image = document.createElement('img');
      image.alt = caption;
      image.src = `/${photo}?tracker=${encodeURIComponent(activeTracker.id)}`;
      figure.append(image);
    } else {
      figure.append(label('Entered manually', 'fine-print'));
    }
    target.append(figure);
  }
}

function renderDuplicateReview() {
  const matches = currentDuplicateMatches();
  duplicateReview.hidden = !matches.length;
  keepDuplicateInline.hidden = matches.length !== 1;
  duplicateReviewReason.textContent = matches.length === 1
    ? 'Another receipt has the same store, date, and total.'
    : `${matches.length} receipts have the same store, date, and total.`;
  if (duplicateComparison.open) {
    if (matches.length) populateDuplicateComparison(matches);
    else duplicateComparison.close();
  }
}

function populateDuplicateComparison(matches) {
  const selected = duplicateMatch.value;
  duplicateMatch.replaceChildren(...matches.map((match, index) =>
    new Option(`Receipt ${index + 1} · ${duplicateDescription(match)}`, match.id)
  ));
  if (matches.some(match => match.id === selected)) duplicateMatch.value = selected;
  document.querySelector('#duplicate-match-picker').hidden = matches.length < 2;
  renderDuplicateSides();
}

async function keepDuplicate(matchId, button, message) {
  const id = currentReceipt?.id;
  if (!id || !matchId || button.disabled) return;
  button.disabled = true;
  message.textContent = '';
  try {
    await request(`/api/receipts/${id}/keep-duplicate`, {
      method: 'POST', body: JSON.stringify({receipt_id: matchId}),
    });
    keptReceiptPairs.add(duplicatePairKey(id, matchId));
    if (currentReceipt?.id === id) renderDuplicateReview();
  } catch (error) {
    message.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

document.querySelector('#open-duplicate-comparison').addEventListener('click', () => {
  const matches = currentDuplicateMatches();
  if (!matches.length) return;
  populateDuplicateComparison(matches);
  duplicateComparisonStatus.textContent = '';
  duplicateComparison.showModal();
});
document.querySelector('#close-duplicate-comparison').addEventListener('click', () => duplicateComparison.close());
duplicateMatch.addEventListener('change', renderDuplicateSides);
document.querySelector('#open-matching-receipt').addEventListener('click', () => {
  duplicateComparison.close();
  if (duplicateMatch.value) openReceipt(duplicateMatch.value);
});
keepDuplicateInline.addEventListener('click', event =>
  keepDuplicate(currentDuplicateMatches()[0]?.id, event.currentTarget, duplicateReviewReason)
);
document.querySelector('#keep-duplicate-comparison').addEventListener('click', event =>
  keepDuplicate(duplicateMatch.value, event.currentTarget, duplicateComparisonStatus)
);

async function pollReceipt(id) {
  if (views.review.hidden || currentReceipt?.id !== id) return;
  try {
    const updated = await request(`/api/receipts/${id}`);
    if (views.review.hidden || currentReceipt?.id !== id) return;
    if (updated.revision !== currentReceipt.revision) {
      document.querySelector('#save-message').textContent = 'This receipt changed. Reopen it to review the latest version.';
      return;
    }
    currentReceipt = updated;
    renderDuplicateReview();
    if (['complete', 'failed'].includes(updated.catalog_status)) catalogRequests.delete(id);
    renderOcr(updated);
    updateProcessingBanner(updated);
    applySuggestions(updated);
    scheduleAddressSuggestions();
    checkReceiptWithAI(updated);
    if (!updated.catalog_status) startCatalogLookup(updated);
    if (updated.catalog_status === 'complete') document.querySelector('#save-message').textContent = reviewFormDirty ? 'Product names are ready; reopen this receipt to see them without losing edits.' : 'Check product names against the receipt.';
    else if (updated.catalog_status === 'failed') document.querySelector('#save-message').textContent = 'Name lookup failed. Reopen this receipt to retry.';
    else if (updated.status === 'needs_review' && !catalogRequests.has(id)) document.querySelector('#save-message').textContent = 'Receipt suggestions are ready to check against the image.';
    if (['uploaded', 'processing'].includes(updated.status) || (updated.status === 'needs_review' && (updated.catalog_status === 'processing' || catalogRequests.has(id)))) reviewPollTimer = setTimeout(() => pollReceipt(id), 3000);
  } catch (error) {
    reviewPollTimer = setTimeout(() => pollReceipt(id), 10000);
  }
}

async function openReceipt(id, fromHistory = false, lineId = null) {
  const version = ++receiptOpenVersion;
  try {
    if (currentReceipt && currentReceipt.id !== id && reviewFormDirty) await saveDraft();
    clearTimeout(reviewPollTimer);
    await loadCategories();
    const receipt = await request(`/api/receipts/${id}`);
    if (version !== receiptOpenVersion) return;
    currentReceipt = receipt;
    renderDuplicateReview();
    manualReview = false;
    const form = document.querySelector('#review-form');
    for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) form.elements[name].value = receipt[name] || '';
    form.elements.total.value = receipt.total_cents == null ? '' : (receipt.total_cents / 100).toFixed(2);
    form.elements.tax.value = receipt.tax_cents == null ? '' : (receipt.tax_cents / 100).toFixed(2);
    const original = document.querySelector('#receipt-image');
    document.querySelector('#receipt-photos').hidden = !receipt.receipt_image;
    document.querySelector('#receipt-photo-shortcut').hidden = !receipt.receipt_image;
    if (receipt.receipt_image) original.src = `/${receipt.receipt_image}?tracker=${encodeURIComponent(activeTracker.id)}`;
    else original.removeAttribute('src');
    const groceries = document.querySelector('#groceries-photo-wrap'); groceries.hidden = !receipt.groceries_image;
    if (receipt.groceries_image) document.querySelector('#groceries-image').src = `/${receipt.groceries_image}?tracker=${encodeURIComponent(activeTracker.id)}`;
    renderOcr(receipt);
    clearReviewItems(); receipt.items.forEach(addItem); updateItems();
    reviewFormDirty = false;
    applySuggestions(receipt);
    const restored = restoreDraft(receipt);
    updateProcessingBanner(receipt);
    updateLocationSummary();
    updateFieldAttention();
    document.querySelector('#location-details').open = !['street', 'city', 'state', 'zip_code'].every(name => form.elements[name].value);
    updateConfirmButton();
    document.querySelector('#confidence-summary').hidden = !receipt.receipt_image;
    document.querySelector('#save-draft').hidden = receipt.status === 'confirmed' || !!receipt.deleted_at;
    comparisonDownload.hidden = receipt.status !== 'confirmed' || !!receipt.deleted_at;
    document.querySelector('#trash-receipt').hidden = !!receipt.deleted_at;
    document.querySelector('#restore-receipt').hidden = !receipt.deleted_at;
    if (!restored) document.querySelector('#draft-status').textContent = '';
    document.querySelector('#save-message').textContent = receipt.deleted_at
      ? 'This receipt is in Trash. Restore it to edit.'
      : receipt.suggestions && receipt.status !== 'confirmed'
        ? 'Check OCR suggestions against the image before confirming.' : '';
    const target = lineId && [...document.querySelectorAll('#item-list .item-editor')]
      .find(editor => editor.dataset.lineId === lineId);
    showView('review', id, fromHistory, false, undefined, target ? lineId : null);
    if (target) {
      requestAnimationFrame(() => {
        if (version !== receiptOpenVersion || views.review.hidden) return;
        const bounds = target.getBoundingClientRect();
        const center = bounds.top + window.scrollY + bounds.height / 2;
        const space = Math.max(0, window.innerHeight / 2 - center);
        views.review.style.setProperty('--receipt-target-start-space', `${space}px`);
        target.classList.add('receipt-line-target');
        target.scrollIntoView({block: 'center', behavior: 'instant'});
        target.tabIndex = -1;
        target.focus({preventScroll: true});
      });
    }
    scheduleAddressSuggestions();
    renderReceiptAI(null);
    if (aiPreview.open) aiPreview.close('cancel');
    receiptAICheck = null;
    checkReceiptWithAI(receipt);
    startCatalogLookup(receipt);
    if (['uploaded', 'processing'].includes(receipt.status) || (receipt.status === 'needs_review' && (receipt.catalog_status === 'processing' || catalogRequests.has(id)))) reviewPollTimer = setTimeout(() => pollReceipt(id), 3000);
  } catch (error) { alert(error.message); }
}


function addReviewItem(placement) {
  reviewFormDirty = true;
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
  reviewFormDirty = true;
  updateItems();
  queueDraftSave();
  const toggle = editor.querySelector('.item-disclosure');
  (toggle.offsetWidth ? toggle : editor.querySelector('.item-name input')).focus({preventScroll: true});
});
comparisonDownload.addEventListener('click', () => openReceiptExport(comparisonDownload, {
  ids: [currentReceipt.id], confirmedCount: 1, single: true,
}));
document.querySelector('#add-item').addEventListener('click', () => addReviewItem('top'));
document.querySelector('#add-item-bottom').addEventListener('click', () => addReviewItem('bottom'));
document.querySelector('#add-discount').addEventListener('click', () => {
  reviewFormDirty = true;
  const editor = addItem({kind: 'discount', name: 'Discount'});
  queueDraftSave();
  editor.scrollIntoView({block: 'nearest'});
  editor.querySelector('.item-price input').focus({preventScroll: true});
});
document.querySelector('#manual-review').addEventListener('click', () => {
  manualReview = true;
  updateProcessingBanner(currentReceipt);
  document.querySelector('#review-form [name=merchant]').focus();
});
document.querySelector('#save-draft').addEventListener('click', () => { reviewFormDirty = true; queueDraftSave(); saveDraft(); });
document.querySelector('#review-form').addEventListener('input', event => {
  reviewFormDirty = true;
  updateReceiptCheck();
  updateLocationSummary();
  if (['merchant', ...addressFields].includes(event.target.name)) scheduleAddressSuggestions();
  updateFieldAttention();
  updateConfirmButton();
  queueDraftSave();
});
document.querySelector('#review-form').addEventListener('change', () => { reviewFormDirty = true; updateReceiptCheck(); updateConfirmButton(); queueDraftSave(); });
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') saveDraft(true); });
window.addEventListener('pagehide', () => saveDraft(true));
document.querySelector('#trash-receipt').addEventListener('click', async () => {
  if (!currentReceipt || !confirm('Move this receipt to Trash? You can restore it later.')) return;
  const id = currentReceipt.id;
  try { await request(`/api/receipts/${id}`, {method: 'DELETE'}); clearTimeout(draftSaveTimer); reviewFormDirty = false; showView('receipts'); }
  catch (error) { document.querySelector('#save-message').textContent = error.message; }
});
document.querySelector('#restore-receipt').addEventListener('click', async () => {
  if (!currentReceipt) return;
  const id = currentReceipt.id;
  try { await request(`/api/receipts/${id}/restore`, {method: 'POST', body: '{}'}); await openReceipt(id); }
  catch (error) { document.querySelector('#save-message').textContent = error.message; }
});

document.querySelector('#review-form').addEventListener('submit', async event => {
  event.preventDefault(); if (!currentReceipt) return; const message = document.querySelector('#save-message');
  const payload = reviewPayload();
  if (!payload) { message.textContent = 'Complete item names and prices before saving.'; return; }
  if (event.currentTarget.querySelector('[type=submit]').disabled) return;
  const wasConfirmed = currentReceipt.status === 'confirmed';
  const receiptId = currentReceipt.id;
  payload.revision = currentReceipt.revision;
  const button = event.currentTarget.querySelector('[type=submit]');
  button.disabled = true;
  try {
    await request(`/api/receipts/${receiptId}`, {method: 'PUT', body: JSON.stringify(payload)});
    // Back can restore a product page without fetching Insights again.
    const savedPurchase = purchases.find(purchase => purchase.id === receiptId);
    if (savedPurchase) savedPurchase.merchant = payload.merchant;
    const savedReceipt = receipts.find(receipt => receipt.id === receiptId);
    if (savedReceipt) savedReceipt.merchant = payload.merchant;

    try { localStorage.removeItem(draftKey(receiptId)); } catch (_) { /* Server draft was cleared. */ }
    if (currentReceipt?.id !== receiptId) return;
    clearTimeout(draftSaveTimer);
    reviewFormDirty = false;
    if (views.review.hidden) return;
    if (!wasConfirmed) {
      const next = markBatchReceiptReviewed(receiptId);
      if (next) { await openReceipt(next.id); return; }
      currentReceipt = null;
      showView('home');
      return;
    }
    await openReceipt(receiptId);
    message.textContent = 'Changes saved.';
  } catch (error) {
    message.textContent = error.message;
    updateConfirmButton();
  }
});

function leaveReceiptReview() {
  receiptOpenVersion += 1;
  if (!views.review.hidden && reviewFormDirty) saveDraft(true);
  clearTimeout(reviewPollTimer);
  clearTimeout(addressLookupTimer);
  if (aiPreview.open) aiPreview.close('cancel');
  receiptAICheck = null;
  if (duplicateComparison.open) duplicateComparison.close();
}

export {
  currentReceipt, leaveReceiptReview, openReceipt, previewAI, receiptOpenVersion,
  reviewFormDirty, saveDraft,
};
