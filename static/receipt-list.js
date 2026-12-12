import {imageDialog, openImage} from './receipt-image.js';
import {currentPage, emptyState, inPeriod, label, loadHome, money, request, views} from './app.js';
import {activeTracker} from './settings.js';
import {openReceiptExport} from './receipt-export.js';
import {currentReceipt, openReceipt, receiptOpenVersion} from './receipt-review.js';

let receipts = [];
const receiptSearch = document.querySelector('#receipt-search');
let lineMatches = new Set();
let lineSearchPending = false;
let lineSearchError = '';
let receiptSearchVersion = 0;
let receiptSearchTimer;

function searchReceiptLines() {
  const version = ++receiptSearchVersion;
  clearTimeout(receiptSearchTimer);
  const query = receiptSearch.value.trim();
  const tracker = activeTracker?.id;
  lineMatches = new Set();
  lineSearchError = '';
  lineSearchPending = !!(query && tracker);
  renderReceipts();
  if (!lineSearchPending) return;
  const active = () => version === receiptSearchVersion && tracker === activeTracker?.id;
  receiptSearchTimer = setTimeout(async () => {
    try {
      const matches = await request(`/api/receipt-line-search?q=${encodeURIComponent(query)}`);
      if (active()) lineMatches = new Set(matches);
    } catch (error) {
      if (active()) lineSearchError = error.message;
    } finally {
      if (active()) {
        lineSearchPending = false;
        renderReceipts();
      }
    }
  }, 180);
}

function focusReceiptSelection() {
  let checkbox = document.querySelector('#receipt-list .receipt-export-pick input');
  if (!checkbox) {
    receiptSearch.value = '';
    receiptPeriod.value = 'all';
    for (const filter of receiptFilters) {
      filter.setAttribute('aria-pressed', String(filter.dataset.receiptFilter === 'confirmed'));
    }
    searchReceiptLines();
    checkbox = document.querySelector('#receipt-list .receipt-export-pick input');
  }
  (checkbox || exportButton).focus();
}
const selectedForExport = new Set();
const exportButton = document.querySelector('#export-receipt-comparisons');
const csvButton = document.querySelector('#export-purchase-history');
const canExport = receipt => receipt.status === 'confirmed' && !receipt.deleted_at;

const selectedPhotos = {receipt: [], groceries: []};
const selectedPhotoUrls = {receipt: [], groceries: []};
let receiptBatch = [];
let batchUploading = false;

const receiptFilters = document.querySelectorAll('#receipts-view [data-receipt-filter]');
const receiptPeriod = document.querySelector('#receipt-period');
const receiptSort = document.querySelector('#receipt-sort');
receiptPeriod.replaceChildren(...Array.from(
  document.querySelector('#insights-period').options,
  option => new Option(option.text, option.value, option.value === 'all'),
));
receiptPeriod.value = 'all';

const receiptDateFormat = new Intl.DateTimeFormat(undefined, {
  dateStyle: 'medium', timeZone: 'UTC',
});
const receiptStatusLabels = {
  uploaded: 'Waiting to parse',
  processing: 'Processing',
  needs_review: 'Needs review',
  failed: 'Parsing failed',
};

function receiptDateKey(receipt) {
  return receipt.purchased_at || receipt.uploaded_at?.slice(0, 10) || '';
}

function receiptDate(receipt) {
  const source = receiptDateKey(receipt);
  if (!source) return '';
  const date = new Date(`${source}T00:00:00Z`);
  const formatted = Number.isNaN(date.getTime()) ? source : receiptDateFormat.format(date);
  return receipt.purchased_at ? formatted : `Uploaded ${formatted}`;
}

function receiptRow(receipt, compact = false) {
  const row = document.createElement('button'); row.className = 'receipt-row'; row.type = 'button'; row.addEventListener('click', () => openReceipt(receipt.id));
  if (!compact) row.append(label('▤', 'receipt-icon'));
  const middle = document.createElement('div'); const name = document.createElement('strong'); name.textContent = receipt.merchant || 'New receipt'; middle.append(name);
  const date = document.createElement('small');
  const dateText = compact ? receiptDate(receipt)
    : receipt.purchased_at || `Uploaded ${receipt.uploaded_at.slice(0, 10)}`;
  date.textContent = [dateText, receipt.city].filter(Boolean).join(' · ');
  middle.append(date);
  if (receipt.receipt_image && !receipt.deleted_at && receipts.some(other => other.id !== receipt.id && !other.deleted_at && other.receipt_image === receipt.receipt_image)) middle.append(label('Duplicate photo', 'duplicate-badge'));
  if (receipt.draft_updated_at && !receipt.deleted_at) middle.append(label('Draft saved', 'duplicate-badge'));
  row.append(middle);
  const right = document.createElement('div'); right.className = 'row-right'; const amount = document.createElement('b'); amount.textContent = money(receipt.total_cents); right.append(amount);
  if (!compact) {
    right.append(label(receipt.deleted_at ? 'In Trash' : receipt.status.replaceAll('_', ' '), 'status'));
  } else if (!receipt.deleted_at && receipt.status !== 'confirmed') {
    right.append(label(receiptStatusLabels[receipt.status] || 'Needs review', 'receipt-row-status'));
  }
  row.append(right);
  return row;
}

function renderReceipts() {
  const list = document.querySelector('#receipt-list'); list.replaceChildren();
  list.setAttribute('aria-busy', String(lineSearchPending));
  const query = receiptSearch.value.trim().toLowerCase();
  const filter = document.querySelector(
    '#receipts-view [data-receipt-filter][aria-pressed="true"]',
  ).dataset.receiptFilter;
  const shown = receipts.filter(receipt => {
    const matchesText = !query || lineMatches.has(receipt.id) || [
      receipt.merchant, receipt.city, receipt.state,
      receipt.purchased_at, receipt.uploaded_at, receiptDate(receipt),
      money(receipt.total_cents),
    ].some(value => String(value || '').toLowerCase().includes(query));
    const matchesStatus = filter === 'trash' ? !!receipt.deleted_at : !receipt.deleted_at && (filter === 'all' || (filter === 'confirmed' ? receipt.status === 'confirmed' : receipt.status !== 'confirmed'));
    return matchesText && matchesStatus
      && inPeriod({purchased_at: receiptDateKey(receipt)}, receiptPeriod.value);
  });
  const sort = receiptSort.value;
  if (sort === 'added-asc') shown.reverse();
  if (sort.startsWith('date-')) {
    const direction = sort === 'date-asc' ? 1 : -1;
    shown.sort((a, b) => direction * receiptDateKey(a).localeCompare(receiptDateKey(b)));
  }
  const activeCount = receipts.filter(receipt => !receipt.deleted_at).length;
  const total = filter === 'trash' ? receipts.length - activeCount : activeCount;
  const count = shown.length === total ? String(total) : `${shown.length} of ${total}`;
  const receiptCount = document.querySelector('#receipt-count');
  const countText = `${count} ${total === 1 ? 'receipt' : 'receipts'}`;
  const exportable = receipts.filter(canExport);
  const validIds = new Set(exportable.map(receipt => receipt.id));
  for (const id of selectedForExport) {
    if (!validIds.has(id)) selectedForExport.delete(id);
  }
  function updateSelectedCount() {
    const selected = selectedForExport.size;
    const selection = selected ? ` · ${selected} selected` : '';
    const status = lineSearchPending ? ' · Searching items…'
      : lineSearchError ? ` · ${lineSearchError}` : '';
    receiptCount.textContent = countText + selection + status;
  }
  updateSelectedCount();
  csvButton.disabled = exportButton.disabled = !exportable.length;
  if (!shown.length) {
    if (lineSearchPending) return;
    if (filter === 'trash' && !total) {
      list.append(emptyState('Trash is empty.', 'Receipts you move to Trash appear here.'));
    } else if (activeCount || filter === 'trash') {
      list.append(emptyState('No matching receipts.', 'Try another search, status, or time period.'));
    } else {
      list.append(emptyState('Your grocery history starts here.', 'Add a receipt to begin your private archive.'));
    }
    return;
  }
  for (const receipt of shown) {
    const entry = document.createElement('div');
    entry.className = 'receipt-list-entry';
    if (canExport(receipt)) {
      const pick = document.createElement('label');
      pick.className = 'receipt-export-pick';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.checked = selectedForExport.has(receipt.id);
      box.setAttribute('aria-label', `Select ${receipt.merchant || 'receipt'} · ${receiptDate(receipt)} · ${money(receipt.total_cents)}`);
      box.addEventListener('change', () => {
        if (box.checked) selectedForExport.add(receipt.id);
        else selectedForExport.delete(receipt.id);
        updateSelectedCount();
      });
      pick.append(box);
      entry.append(pick);
    }
    entry.append(receiptRow(receipt, true));
    list.append(entry);
  }
}

async function loadReceipts() {
  try {
    const tracker = activeTracker.id;
    const loaded = await request('/api/receipts');
    if (tracker !== activeTracker?.id) return;
    receipts = loaded;
    searchReceiptLines();
  } catch (error) { document.querySelector('#receipt-list').textContent = error.message; }
}


function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('Could not read image')); reader.readAsDataURL(file);
  });
}


receiptSearch.addEventListener('input', searchReceiptLines);
receiptPeriod.addEventListener('change', renderReceipts);
receiptSort.addEventListener('change', renderReceipts);
exportButton.addEventListener('click', () => openReceiptExport(exportButton, {
  ids: [...selectedForExport],
  confirmedCount: receipts.filter(canExport).length,
  selectReceipts: focusReceiptSelection,
}));
csvButton.addEventListener('click', () => openReceiptExport(csvButton, {
  ids: [...selectedForExport],
  confirmedCount: receipts.filter(canExport).length,
  csv: true,
}));
for (const button of receiptFilters) {
  button.addEventListener('click', () => {
    for (const filter of receiptFilters) {
      filter.setAttribute('aria-pressed', String(filter === button));
    }
    renderReceipts();
  });
}
const dialog = document.querySelector('#upload-dialog');
const uploadForm = document.querySelector('#upload-form');
const homeUpload = document.querySelector('#home-upload');
const closeUpload = document.querySelector('#close-upload');
const receiptLibrary = uploadForm.querySelector('[data-file-input="receipt-library"]');
const receiptSourceActions = uploadForm.querySelector('#receipt-source-actions');
const receiptParseActions = uploadForm.querySelector('#receipt-parse-actions');
const parseReceiptButton = receiptParseActions.querySelector('button');
const groceriesPicker = uploadForm.querySelector('#groceries-picker');
const manualReceiptButton = uploadForm.querySelector('#add-manual-receipt');
function resumeUpload() {
  if (uploadForm.parentElement === dialog) dialog.showModal();
}
document.querySelector('#open-upload').addEventListener('click', () => dialog.showModal());
closeUpload.addEventListener('click', () => dialog.close());

document.addEventListener('paste', event => {
  if ((!dialog.open && homeUpload.hidden) || imageDialog.open || batchUploading) return;
  const image = [...event.clipboardData.files].find(file => file.type.startsWith('image/'));
  if (!image) return;
  event.preventDefault();
  selectedPhotos.receipt = [image];
  renderSelectedPhoto('receipt');
  parseReceiptButton.focus();
});
function renderSelectedPhoto(target) {
  const preview = document.querySelector(`#${target}-preview`);
  preview.replaceChildren();
  const files = selectedPhotos[target];
  if (target === 'receipt') {
    receiptSourceActions.hidden = manualReceiptButton.hidden = files.length > 0;
    receiptParseActions.hidden = parseReceiptButton.hidden = !files.length;
    parseReceiptButton.textContent = files.length > 1 ? `Upload & parse ${files.length} receipts` : 'Parse receipt';
    groceriesPicker.hidden = files.length !== 1;
    if (groceriesPicker.hidden) groceriesPicker.open = false;
  }
  for (const url of selectedPhotoUrls[target]) URL.revokeObjectURL(url);
  selectedPhotoUrls[target] = files.map(file => URL.createObjectURL(file));
  for (const [index, file] of files.entries()) {
    const url = selectedPhotoUrls[target][index];
    const tile = document.createElement('div'); tile.className = 'selected-photo';
    const open = document.createElement('button'); open.type = 'button'; open.className = 'selected-photo-open';
    open.setAttribute('aria-label', `Preview ${file.name}`);
    const image = document.createElement('img'); image.src = url; image.alt = '';
    open.append(image, label(file.name));
    open.addEventListener('click', () => openImage(url, file.name));
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'selected-photo-remove';
    remove.append(label('×', 'selected-photo-remove-icon'), label('Remove', 'selected-photo-remove-text'));
    remove.setAttribute('aria-label', `Remove ${file.name}`);
    remove.addEventListener('click', () => {
      files.splice(index, 1);
      renderSelectedPhoto(target);
      const next = preview.querySelectorAll('.selected-photo-remove')[Math.min(index, files.length - 1)];
      const fallback = target === 'receipt' ? receiptLibrary : groceriesPicker.querySelector('summary');
      (next || fallback).focus();
    });
    tile.append(open, remove); preview.append(tile);
  }
}

function clearSelectedPhotos() {
  uploadForm.reset();
  groceriesPicker.open = false;
  for (const target of Object.keys(selectedPhotos)) {
    selectedPhotos[target] = [];
    renderSelectedPhoto(target);
  }
}

document.querySelectorAll('[data-file-input]').forEach(button => {
  button.addEventListener('click', () => {
    document.getElementById(button.dataset.fileInput).click();
  });
});
document.querySelectorAll('[data-photo-target]').forEach(input => {
  input.addEventListener('change', () => {
    const files = [...input.files];
    if (!files.length || batchUploading) return;
    const target = input.dataset.photoTarget;
    selectedPhotos[target] = files;
    input.value = '';
    renderSelectedPhoto(target);
    if (target === 'receipt') parseReceiptButton.focus();
  });
});
const duplicateUploadDialog = document.querySelector('#duplicate-upload-dialog');

function chooseDuplicateUpload() {
  duplicateUploadDialog.returnValue = 'cancel';
  duplicateUploadDialog.showModal();
  return new Promise(resolve => {
    duplicateUploadDialog.addEventListener('close', () => resolve(duplicateUploadDialog.returnValue), {once: true});
  });
}

const batchPanel = document.querySelector('#batch-upload');
const batchNext = document.querySelector('#batch-next');
const batchResults = document.querySelector('#batch-results');
const maxPhotoSize = 15 * 1024 * 1024;

function nextBatchReceipt(excludeId) {
  const current = receiptBatch.findIndex(entry => entry.id && entry.id === excludeId);
  return receiptBatch.slice(current + 1).find(entry => entry.state === 'new' && !entry.reviewed);
}

function renderReceiptBatch() {
  batchPanel.hidden = !receiptBatch.length || (views.home.hidden && views.review.hidden);
  if (!receiptBatch.length) return;
  const counts = {waiting: 0, uploading: 0, new: 0, duplicate: 0, failed: 0};
  for (const entry of receiptBatch) {
    counts[entry.state]++;
    const status = entry.row.querySelector('.batch-photo-status');
    status.textContent = entry.reviewed ? 'Reviewed' : {
      waiting: 'Waiting', uploading: 'Uploading', new: entry.warning || 'Saved for review',
      duplicate: 'Duplicate photo', failed: entry.warning,
    }[entry.state];
    const retry = entry.row.querySelector('.batch-retry');
    retry.hidden = entry.state !== 'failed' || entry.file.size > maxPhotoSize;
    retry.disabled = batchUploading;
    entry.row.querySelector('.batch-open').hidden = !entry.id;
  }
  const waiting = counts.waiting + counts.uploading;
  const summary = [
    `${receiptBatch.length} selected`, `${counts.new} new`, `${counts.duplicate} duplicates`, `${counts.failed} failed`,
  ];
  if (waiting) summary.push(`${waiting} remaining`);
  document.querySelector('#batch-summary').textContent = summary.join(' · ');
  batchNext.hidden = !nextBatchReceipt(views.review.hidden ? null : currentReceipt?.id);
  batchNext.textContent = views.review.hidden ? 'Review receipts →' : 'Next receipt →';
}

function startReceiptBatch(files) {
  for (const entry of receiptBatch) URL.revokeObjectURL(entry.url);
  receiptBatch = files.map(file => {
    const entry = {file, url: URL.createObjectURL(file), state: 'waiting'};
    const row = document.createElement('li');
    const thumbnail = document.createElement('img');
    thumbnail.src = entry.url;
    thumbnail.alt = '';
    thumbnail.loading = 'lazy';
    const name = document.createElement('div');
    name.append(label(file.name), label('', 'batch-photo-status'));
    const open = document.createElement('button');
    open.type = 'button'; open.className = 'plain-link batch-open'; open.textContent = 'Open receipt';
    open.setAttribute('aria-label', `Open receipt for ${file.name}`);
    open.addEventListener('click', () => openReceipt(entry.id));
    const retry = document.createElement('button');
    retry.type = 'button'; retry.className = 'plain-link batch-retry'; retry.textContent = 'Retry';
    retry.setAttribute('aria-label', `Retry ${file.name}`);
    retry.addEventListener('click', () => { if (!batchUploading) runReceiptBatch([entry]); });
    row.append(thumbnail, name, open, retry);
    entry.row = row;
    return entry;
  });
  batchResults.replaceChildren(...receiptBatch.map(entry => entry.row));
  document.querySelector('#batch-details').open = false;
}

async function uploadReceiptBatchEntries(entries, onChange) {
  for (const entry of entries) {
    entry.state = 'uploading';
    onChange(entry);
    try {
      if (entry.file.size > maxPhotoSize) throw new Error('Image is over 15 MB.');
      const payload = {receipt_image: await readFile(entry.file)};
      const receipt = await request('/api/receipts', {method: 'POST', body: JSON.stringify(payload)});
      Object.assign(entry, {state: 'new', id: receipt.id, warning: receipt.warning});
    } catch (error) {
      if (error.details?.code === 'duplicate_photo' && error.details.receipt_id) {
        Object.assign(entry, {state: 'duplicate', id: error.details.receipt_id, warning: ''});
      } else {
        Object.assign(entry, {state: 'failed', warning: error.message});
      }
    }
    onChange(entry);
  }
}

async function runReceiptBatch(entries, openFirst = false) {
  const origin = currentPage;
  const reviewVersion = receiptOpenVersion;
  const upload = document.querySelector('#open-upload');
  const controls = [upload, ...uploadForm.querySelectorAll('[type=submit], [data-file-input]')];
  batchUploading = true;
  for (const control of controls) control.disabled = true;
  let opened = false;
  try {
    await uploadReceiptBatchEntries(entries, entry => {
      renderReceiptBatch();
      if (openFirst && !opened && entry.state === 'new' && currentPage === origin
          && receiptOpenVersion === reviewVersion && !dialog.open) {
        opened = true;
        void openReceipt(entry.id);
      }
    });
  } finally {
    batchUploading = false;
    for (const control of controls) control.disabled = false;
    renderReceiptBatch();
    if (!views.home.hidden) void loadHome();
    if (!views.receipts.hidden) void loadReceipts();
  }
}

batchNext.addEventListener('click', () => {
  const next = nextBatchReceipt(views.review.hidden ? null : currentReceipt?.id);
  if (next) openReceipt(next.id);
});

manualReceiptButton.addEventListener('click', async event => {
  const button = event.currentTarget;
  const message = document.querySelector('#upload-message');
  const tracker = activeTracker?.id;
  if (!tracker) return;
  button.disabled = true;
  message.textContent = 'Creating receipt…';
  try {
    const result = await request('/api/receipts', {
      method: 'POST',
      body: JSON.stringify({manual: true}),
    });
    if (activeTracker?.id !== tracker) return;
    if (dialog.open) dialog.close();
    await openReceipt(result.id);
    if (currentReceipt?.id === result.id) {
      document.querySelector('#review-form [name=merchant]').focus();
    }
  } catch (error) {
    message.textContent = error.message;
  } finally {
    if (message.textContent === 'Creating receipt…') message.textContent = '';
    button.disabled = false;
  }
});

document.querySelector('#upload-form').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget; const message = document.querySelector('#upload-message'); const button = form.querySelector('[type=submit]');
  if (button.disabled || batchUploading) return;
  const [receipt] = selectedPhotos.receipt; const [groceries] = selectedPhotos.groceries;
  if (selectedPhotos.receipt.length > 1) {
    message.textContent = '';
    startReceiptBatch(selectedPhotos.receipt);
    clearSelectedPhotos();
    dialog.close();
    void runReceiptBatch(receiptBatch, true);
    return;
  }
  if (!receipt) { message.textContent = 'Choose or take a receipt photo.'; return; }
  if (receipt.size > maxPhotoSize || (groceries && groceries.size > maxPhotoSize)) { message.textContent = 'Each image must be under 15 MB.'; return; }
  const onHome = form.parentElement === homeUpload;
  button.disabled = true; message.textContent = onHome ? 'Uploading receipt…' : ''; dialog.close();
  document.querySelector('#upload-progress').hidden = false;
  document.querySelector('#open-upload').disabled = true;

  try {
    const payload = {receipt_image: await readFile(receipt), groceries_image: groceries ? await readFile(groceries) : null};
    let result;
    try {
      result = await request('/api/receipts', {method: 'POST', body: JSON.stringify(payload)});
    } catch (error) {
      if (error.details?.code !== 'duplicate_photo') throw error;
      const choice = await chooseDuplicateUpload();
      if (choice === 'existing') result = {id: error.details.receipt_id};
      else if (choice === 'upload') {
        result = await request('/api/receipts', {method: 'POST', body: JSON.stringify({...payload, allow_duplicate: true})});
      } else {
        resumeUpload();
        return;
      }
    }
    clearSelectedPhotos();
    await openReceipt(result.id);
    if (result.warning && currentReceipt?.id === result.id && currentReceipt.status === 'uploaded') {
      document.querySelector('#processing-banner').textContent = result.warning;
    }
  } catch (error) { message.textContent = error.message; resumeUpload(); }
  finally {
    if (message.textContent === 'Uploading receipt…') message.textContent = '';
    button.disabled = false;
    document.querySelector('#upload-progress').hidden = true;
    document.querySelector('#open-upload').disabled = false;
  }
});

function setReceipts(value) {
  receipts = value;
}

function placeReceiptUpload(onHome) {
  homeUpload.hidden = !onHome;
  (onHome ? homeUpload : dialog).append(uploadForm);
  closeUpload.hidden = onHome;
  renderReceiptBatch();
}

function markBatchReceiptReviewed(receiptId) {
  const entry = receiptBatch.find(photo => photo.state === 'new' && photo.id === receiptId);
  if (!entry) return undefined;
  entry.reviewed = true;
  return nextBatchReceipt(receiptId);
}

export {
  loadReceipts, markBatchReceiptReviewed, placeReceiptUpload, receiptRow, receipts,
  setReceipts,
};
