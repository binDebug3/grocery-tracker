import {setCatalogCandidate, updateItemNamePreview} from './receipt-item-fields.js';

export function applyReceiptSuggestions(receipt, {
  reviewFormDirty, addItem, updateLocationSummary, updateFieldAttention,
  updateReceiptCheck, updateConfirmButton,
}, root = document) {
  if (receipt.status === 'confirmed' || !receipt.suggestions || reviewFormDirty) return;
  const form = root.querySelector('#review-form');
  const suggestions = receipt.suggestions;
  for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) {
    if (!form.elements[name].value) form.elements[name].value = suggestions[name] || '';
  }
  if (!form.elements.total.value && suggestions.total_cents != null) form.elements.total.value = (suggestions.total_cents / 100).toFixed(2);
  if (!form.elements.tax.value && suggestions.tax_cents != null) form.elements.tax.value = (suggestions.tax_cents / 100).toFixed(2);
  const editors = [...root.querySelectorAll('.item-editor')];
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
  if (['street', 'city', 'state', 'zip_code'].every(name => form.elements[name].value)) root.querySelector('#location-details').open = false;
  updateReceiptCheck();
  updateConfirmButton();
}
