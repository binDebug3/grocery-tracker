import {request} from './app.js';
import {activeAccount, activeTracker} from './settings.js';

export function createReceiptDrafts({getReceipt, isDirty, markDirty, clearReviewItems, addItem, updateItems}) {
  let draftSaveTimer = null;
  let draftSaveVersion = 0;

  function draftPayload() {
    const form = document.querySelector('#review-form');
    const fields = {};
    for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code', 'total', 'tax']) fields[name] = form.elements[name].value;
    const items = [...document.querySelectorAll('.item-editor')].map(editor => {
      const kind = editor.dataset.kind;
      const name = editor.querySelector('.item-name input').value;
      const price_text = editor.querySelector('.item-price input').value;
      const excluded_from_spending = editor.classList.contains('spending-excluded');
      if (kind === 'discount') return {kind, name, price_text, excluded_from_spending};
      return {
        kind, name, price_text, excluded_from_spending,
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
    const currentReceipt = getReceipt();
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
    const currentReceipt = getReceipt();
    if (!currentReceipt || currentReceipt.status === 'confirmed' || currentReceipt.deleted_at || !isDirty()) return;
    const id = currentReceipt.id; const version = draftSaveVersion; const payload = draftPayload();
    try {
      await request(`/api/receipts/${id}/draft`, {method: 'PUT', body: JSON.stringify(payload), keepalive});
      if (getReceipt()?.id === id && getReceipt().status !== 'confirmed' && version === draftSaveVersion) {
        try { localStorage.removeItem(draftKey(id)); } catch (_) { /* Server copy is saved. */ }
        document.querySelector('#draft-status').textContent = 'Draft saved';
      }
    } catch (_) { if (getReceipt()?.id === id) document.querySelector('#draft-status').textContent = 'Saved on this device; tap Save draft to retry'; }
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
    markDirty();
    updateItems();
    document.querySelector('#draft-status').textContent = 'Draft restored';
    return true;
  }

  function cancelDraftSave() { clearTimeout(draftSaveTimer); }
  return {cancelDraftSave, draftKey, queueDraftSave, restoreDraft, saveDraft};
}
