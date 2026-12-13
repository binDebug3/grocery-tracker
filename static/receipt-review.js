import {createReceiptExclusions} from './receipt-exclusions.js';
import {createReceiptItems} from './receipt-items.js';
import {applyReceiptSuggestions} from './receipt-suggestions.js';
import {createReceiptDrafts} from './receipt-drafts.js';
import {createReceiptAIReview} from './receipt-ai-review.js';
import {createDuplicateReview} from './receipt-duplicates.js';
import {openReceiptExport} from './receipt-export.js';
import {markBatchReceiptReviewed, receipts} from './receipt-list.js';
import {activeTracker} from './settings.js';
import {purchases} from './insights.js';
import {
  cents, label, loadCategories, money,
  request, showView, views,
} from './app.js';

let currentReceipt = null;
const comparisonDownload = document.querySelector('#download-receipt-comparison');
let reviewPollTimer = null;
let reviewFormDirty = false;
let manualReview = false;

const catalogRequests = new Set();

let receiptOpenVersion = 0;

const getReceipt = () => currentReceipt;
const isDirty = () => reviewFormDirty;
const markDirty = () => { reviewFormDirty = true; };
const {addItem, clearReviewItems, linePriceCents, updateItems} = createReceiptItems({
  markDirty, queueDraftSave: () => queueDraftSave(), updateConfidenceSummary,
  updateReceiptCheck, updateConfirmButton,
});
const {cancelDraftSave, draftKey, queueDraftSave, restoreDraft, saveDraft} = createReceiptDrafts({
  getReceipt, isDirty, markDirty, clearReviewItems, addItem, updateItems,
});
const exclusions = createReceiptExclusions({
  getReceipt, request, markDirty, updateConfirmButton,
  saveDraft: () => { queueDraftSave(); return saveDraft(); },
});
const {checkReceiptWithAI, previewAI, renderReceiptAI, resetReceiptAI} = createReceiptAIReview({
  getReceipt, isDirty,
});
const {closeDuplicateReview, renderDuplicateReview} = createDuplicateReview({
  getReceipt, openReceipt,
});

function reviewPayload() {
  const form = document.querySelector('#review-form');
  const total = form.elements.total.value ? cents(form.elements.total.value) : null;
  const tax = form.elements.tax.value ? cents(form.elements.tax.value) : null;
  if ((form.elements.total.value && total === null) || (form.elements.tax.value && tax === null)) return null;
  const items = [...document.querySelectorAll('.item-editor')].map(editor => {
    const name = editor.querySelector('.item-name input').value.trim();
    const kind = editor.dataset.kind;
    const price_cents = linePriceCents(editor);
    const excluded_from_spending = editor.classList.contains('spending-excluded');
    if (kind === 'discount') return {kind, name, price_cents, excluded_from_spending};
    return {kind, raw_name: editor.dataset.rawName || name, item_code: editor.dataset.itemCode || '', name, remember_name: editor.querySelector('.item-remember input').checked, category: editor.querySelector('.item-category select').value, quantity: editor.querySelector('.item-qty input').value, unit: editor.querySelector('.item-unit input').value, price_cents, excluded_from_spending};
  });
  if (items.some(item => !item.name || item.price_cents === null || item.category === '__new__')) return null;
  const payload = {items, total_cents: total, tax_cents: tax};
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) payload[name] = form.elements[name].value;
  return payload;
}

function savedReviewPayload(receipt) {
  const items = receipt.items.map(item => {
    const {name, price_cents} = item;
    const excluded_from_spending = !!item.excluded_from_spending;
    if (item.kind === 'discount') return {kind: 'discount', name, price_cents, excluded_from_spending};
    return {
      kind: 'purchase', raw_name: item.raw_name, item_code: item.item_code || '', name,
      remember_name: false, category: item.category, quantity: item.quantity,
      unit: item.unit, price_cents, excluded_from_spending,
    };
  });
  const payload = {items, total_cents: receipt.total_cents, tax_cents: receipt.tax_cents};
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) payload[name] = receipt[name] || '';
  return payload;
}

function updateConfirmButton() {
  const button = document.querySelector('#review-form [type=submit]');
  exclusions.update();
  if (exclusions.blocksReceiptSave()) { button.disabled = true; return; }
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
  applyReceiptSuggestions(receipt, {
    reviewFormDirty, addItem, updateLocationSummary, updateFieldAttention,
    updateReceiptCheck, updateConfirmButton,
  });
}

async function startCatalogLookup(receipt) {
  if (receipt.deleted_at || receipt.status !== 'needs_review' || !receipt.suggestions || (receipt.catalog_status && receipt.catalog_status !== 'failed') || catalogRequests.has(receipt.id)) return;
  if (!receipt.suggestions.items.some(item => item.item_code)) return;
  catalogRequests.add(receipt.id);
  document.querySelector('#save-message').textContent = 'Looking up product names…';
  try { await request(`/api/receipts/${receipt.id}/catalog`, {method: 'POST', body: '{}'}); }
  catch (error) { catalogRequests.delete(receipt.id); document.querySelector('#save-message').textContent = error.message; }
}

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
    exclusions.reset();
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
    resetReceiptAI();
    checkReceiptWithAI(receipt);
    startCatalogLookup(receipt);
    if (['uploaded', 'processing'].includes(receipt.status) || (receipt.status === 'needs_review' && (receipt.catalog_status === 'processing' || catalogRequests.has(id)))) reviewPollTimer = setTimeout(() => pollReceipt(id), 3000);
  } catch (error) { alert(error.message); }
}


comparisonDownload.addEventListener('click', () => openReceiptExport(comparisonDownload, {
  ids: [currentReceipt.id], confirmedCount: 1, single: true,
}));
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
  try { await request(`/api/receipts/${id}`, {method: 'DELETE'}); cancelDraftSave(); reviewFormDirty = false; showView('receipts'); }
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
    cancelDraftSave();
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
  exclusions.reset();
  receiptOpenVersion += 1;
  if (!views.review.hidden && reviewFormDirty) saveDraft(true);
  clearTimeout(reviewPollTimer);
  clearTimeout(addressLookupTimer);
  resetReceiptAI();
  closeDuplicateReview();
}

export {
  currentReceipt, leaveReceiptReview, openReceipt, previewAI, receiptOpenVersion,
  reviewFormDirty, saveDraft,
};
