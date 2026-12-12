import {activeTracker} from './settings.js';

const dialog = document.querySelector('#receipt-export');
const form = dialog.querySelector('form');
const scope = form.elements.scope;
const photos = form.elements.photos;
const submit = form.querySelector('#start-receipt-export');
const status = form.querySelector('#receipt-export-status');
let settings;
let pending;
let selectAfterClose = false;
const selectButton = form.querySelector('#export-select-receipts');

function updateDownload() {
  if (pending) return;
  const count = scope.value === 'selected' ? settings.ids.length : settings.confirmedCount;
  const format = settings.csv ? 'CSV' : settings.single && !photos.checked ? 'JSON' : 'ZIP';
  submit.textContent = settings.single ? `Download comparison (${format})`
    : settings.csv ? 'Download purchase history (CSV)'
    : `Download ${count} ${count === 1 ? 'comparison' : 'comparisons'} (${format})`;
}

export function openReceiptExport(trigger, {ids, confirmedCount, single = false, csv = false, selectReceipts}) {
  pending?.abort();
  pending = null;
  selectAfterClose = false;
  settings = {trigger, selectReceipts, ids, confirmedCount, single, csv, tracker: activeTracker.id};
  form.querySelector('#receipt-export-title').textContent = single
    ? 'Download comparison' : csv ? 'Export purchase CSV' : 'Export comparisons';
  photos.closest('label').hidden = csv;
  form.querySelector('#receipt-export-scope').hidden = single;
  form.querySelector('#export-selected-label').textContent = `Selected receipts (${ids.length})`;
  form.querySelector('#export-all-label').textContent = `All confirmed receipts (${confirmedCount})`;
  selectButton.hidden = !selectReceipts || !!ids.length;
  scope[0].disabled = !ids.length;
  scope[1].disabled = photos.disabled = submit.disabled = false;
  scope.value = ids.length ? 'selected' : 'all';
  photos.checked = false;
  status.textContent = '';
  updateDownload();
  dialog.showModal();
  (single ? photos : scope.value === 'selected' ? scope[0] : scope[1]).focus();
}

selectButton.addEventListener('click', () => {
  selectAfterClose = true;
  dialog.close();
});
form.addEventListener('change', updateDownload);
form.querySelector('[data-close-export]').addEventListener('click', () => dialog.close());
dialog.addEventListener('close', () => {
  if (dialog.open) return;
  pending?.abort();
  if (selectAfterClose) settings.selectReceipts();
  else settings.trigger.focus({preventScroll: true});
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  if (pending) return;
  const {ids, single, csv, tracker} = settings;
  const includePhotos = photos.checked;
  const receiptIds = single || scope.value === 'selected' ? ids : null;
  const controller = new AbortController();
  pending = controller;
  submit.disabled = photos.disabled = scope[0].disabled = scope[1].disabled = true;
  submit.textContent = 'Downloading…';
  status.textContent = 'Preparing download…';
  try {
    const endpoint = csv ? 'purchase-history' : 'receipt-comparisons';
    const response = await fetch(`/api/${endpoint}?tracker=${encodeURIComponent(tracker)}`, {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      signal: controller.signal,
      body: JSON.stringify({
        receipt_ids: receiptIds,
        include_photos: includePhotos,
        single,
      }),
    });
    if (!response.ok) {
      const result = await response.json().catch(() => ({}));
      throw new Error(result.error || `Download failed (HTTP ${response.status}). Try again.`);
    }
    const file = await response.blob();
    if (!dialog.open || controller.signal.aborted) return;
    const url = URL.createObjectURL(file);
    const link = document.createElement('a');
    link.href = url;
    link.download = csv ? 'purchase-history.csv' : single && !includePhotos ? 'receipt-comparison.json' : 'receipt-comparisons.zip';
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    status.textContent = 'Download started.';
  } catch (error) {
    if (!controller.signal.aborted) status.textContent = error.message;
  } finally {
    if (pending === controller) {
      pending = null;
      submit.disabled = photos.disabled = scope[1].disabled = false;
      scope[0].disabled = !ids.length;
      updateDownload();
    }
  }
});
