import {requestJson} from './api.js';
import {currentReceipt, leaveReceiptReview, openReceipt, previewAI, receiptOpenVersion, reviewFormDirty, saveDraft} from './receipt-review.js';

let activeTracker = null;
let activeAccount = '';
const views = {
  home: document.querySelector('#home-view'),
  receipts: document.querySelector('#receipts-view'),
  review: document.querySelector('#review-view'),
  insights: document.querySelector('#insights-view'),
  product: document.querySelector('#product-view'),
  rules: document.querySelector('#rules-view'),
  settings: document.querySelector('#settings-view'),
};
let categories = ['Fruit', 'Vegetables', 'Meat', 'Dairy', 'Grains', 'Snacks & sweets', 'Beverages', 'Pantry', 'Frozen food', 'Household', 'Other', 'Uncategorized'];

let archivedCategories = [];

function ensureCategory(name) {
  if (categories.some(category => category.toLowerCase() === name.toLowerCase())) return categories.find(category => category.toLowerCase() === name.toLowerCase());
  categories.push(name);
  document.querySelectorAll('.item-category select, #rule-form [name=category]').forEach(select => {
    const option = document.createElement('option'); option.value = name; option.textContent = name;
    select.add(option, select.querySelector('[value="__new__"]'));
  });
  return name;
}

async function loadCategories() {
  [categories, archivedCategories] = await Promise.all([
    request('/api/categories'), request('/api/archived-categories'),
  ]);
  const select = document.querySelector('#rule-form [name="category"]');
  const current = select.value;
  select.replaceChildren(...categories.map(name => new Option(name, name)));
  if (categories.includes(current)) select.value = current;
}
let receipts = [];
let purchases = [];
let ruleSuggestions = {merchant: [], match_text: [], name: []};
const selectedPhotos = {receipt: [], groceries: []};
const selectedPhotoUrls = {receipt: [], groceries: []};
let receiptBatch = [];
let batchUploading = false;

let currentPage = null;
const backView = document.querySelector('#back-view');

function showView(name, item = null, fromHistory = false, allTime = false) {
  if (!activeTracker) return;
  if (!fromHistory && (currentPage?.name !== name || currentPage?.item !== item || currentPage?.allTime !== allTime)) {
    const page = {name, item, allTime, hasPrevious: !!currentPage};
    if (currentPage) history.pushState(page, '');
    else history.replaceState(page, '');
    currentPage = page;
  }
  backView.hidden = !currentPage?.hasPrevious;
  if (name !== 'review') leaveReceiptReview();
  if (name !== 'insights') {
    clearTimeout(mergeRefreshTimer);
    mergeRefreshVersion += 1;
  }
  for (const [key, element] of Object.entries(views)) element.hidden = key !== name;
  const titles = {home: 'Home', receipts: 'Receipts', review: 'Receipt review', insights: 'Insights', product: 'Item history', rules: 'Rules', settings: 'Settings'};
  document.querySelector('#page-title').textContent = titles[name];
  const onHome = name === 'home';
  homeUpload.hidden = !onHome;
  (onHome ? homeUpload : dialog).append(uploadForm);
  closeUpload.hidden = onHome;
  renderReceiptBatch();
  const upload = document.querySelector('#open-upload');
  upload.hidden = name === 'home';
  upload.textContent = name === 'review' ? '＋ New receipt' : '＋ Add receipt';
  const selected = name === 'review' ? 'receipts' : name === 'product' ? 'insights' : name;
  document.querySelectorAll('nav [data-view]').forEach(button => {
    const active = button.dataset.view === selected;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  if (name === 'home') loadHome();
  if (name === 'receipts') loadReceipts();
  if (name === 'insights') loadInsights();
  if (name === 'rules') loadRules();
  if (name === 'settings') loadSettings();
  window.scrollTo({top: 0, behavior: 'smooth'});
}

function request(path, options = {}) {
  return requestJson(path, options, activeTracker?.id);
}

function money(cents) { return cents == null ? '—' : `$${(cents / 100).toFixed(2)}`; }
function cents(value) { const parsed = Number(value); return value !== '' && Number.isFinite(parsed) && parsed >= 0 ? Math.round(parsed * 100) : null; }
function label(text, className) { const node = document.createElement('span'); node.textContent = text; if (className) node.className = className; return node; }

function emptyState(title, detail) {
  const box = document.createElement('div'); box.className = 'empty';
  const heading = document.createElement('strong'); heading.textContent = title; box.append(heading);
  const text = document.createElement('div'); text.textContent = detail; box.append(text);
  return box;
}

function receiptRow(receipt) {
  const row = document.createElement('button'); row.className = 'receipt-row'; row.type = 'button'; row.addEventListener('click', () => openReceipt(receipt.id));
  row.append(label('▤', 'receipt-icon'));
  const middle = document.createElement('div'); const name = document.createElement('strong'); name.textContent = receipt.merchant || 'New receipt'; middle.append(name);
  const date = document.createElement('small'); date.textContent = [receipt.purchased_at || `Uploaded ${receipt.uploaded_at.slice(0, 10)}`, receipt.city].filter(Boolean).join(' · '); middle.append(date);
  if (!receipt.deleted_at && receipts.some(other => other.id !== receipt.id && !other.deleted_at && other.receipt_image === receipt.receipt_image)) middle.append(label('Duplicate photo', 'duplicate-badge'));
  if (receipt.draft_updated_at && !receipt.deleted_at) middle.append(label('Draft saved', 'duplicate-badge'));
  row.append(middle);
  const right = document.createElement('div'); right.className = 'row-right'; const amount = document.createElement('b'); amount.textContent = money(receipt.total_cents); right.append(amount); right.append(label(receipt.deleted_at ? 'In Trash' : receipt.status.replaceAll('_', ' '), 'status')); row.append(right);
  return row;
}

function renderReceipts() {
  const list = document.querySelector('#receipt-list'); list.replaceChildren();
  const query = document.querySelector('#receipt-search').value.trim().toLowerCase();
  const filter = document.querySelector('#receipt-status-filter').value;
  const shown = receipts.filter(receipt => {
    const matchesText = [receipt.merchant, receipt.city, receipt.state, receipt.purchased_at, receipt.uploaded_at].some(value => String(value || '').toLowerCase().includes(query));
    const matchesStatus = filter === 'trash' ? !!receipt.deleted_at : !receipt.deleted_at && (filter === 'all' || (filter === 'confirmed' ? receipt.status === 'confirmed' : receipt.status !== 'confirmed'));
    return matchesText && matchesStatus;
  });
  const activeCount = receipts.filter(receipt => !receipt.deleted_at).length;
  document.querySelector('#receipt-count').textContent = `${shown.length} of ${filter === 'trash' ? receipts.length - activeCount : activeCount} receipts`;
  if (!shown.length) { list.append(emptyState(activeCount ? 'No matching receipts.' : 'Your grocery history starts here.', activeCount ? 'Try another search or status.' : 'Add a receipt to begin your private archive.')); return; }
  shown.forEach(receipt => list.append(receiptRow(receipt)));
}

async function loadReceipts() {
  try {
    receipts = await request('/api/receipts'); renderReceipts();
  } catch (error) { document.querySelector('#receipt-list').textContent = error.message; }
}

function purchaseDate(purchase) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(purchase.purchased_at || '')) return null;
  const date = new Date(`${purchase.purchased_at}T12:00:00`);
  return Number.isNaN(date.getTime()) ? null : date;
}

const homePeriod = document.querySelector('#home-period');
try {
  const saved = localStorage.getItem('grocery-home-period');
  if ([...homePeriod.options].some(option => option.value === saved)) homePeriod.value = saved;
} catch (_) { /* Use the default period. */ }
homePeriod.addEventListener('change', () => {
  try { localStorage.setItem('grocery-home-period', homePeriod.value); } catch (_) { /* Apply for this visit. */ }
});

function homePeriodPurchases(source, period, today = new Date()) {
  if (period === 'all') return source;
  const cutoff = new Date(today.getFullYear(), today.getMonth(), period === 'month' ? 1 : today.getDate() - 27);
  const end = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  return source.filter(purchase => {
    const date = purchaseDate(purchase);
    return date && date >= cutoff && date < end;
  });
}

function inPeriod(purchase, period) {
  if (period === 'all') return true;
  const date = purchaseDate(purchase);
  if (!date) return false;
  const cutoff = new Date(); cutoff.setHours(0, 0, 0, 0); cutoff.setMonth(cutoff.getMonth() - Number(period));
  return date >= cutoff;
}

function metric(title, value, detail, action) {
  const card = document.createElement('div'); card.className = 'metric';
  const top = document.createElement('div'); top.className = 'metric-top'; top.append(label(title, 'metric-label'));
  const number = document.createElement('strong'); number.textContent = value; top.append(number); card.append(top);
  card.append(label(detail, 'metric-detail'));
  if (action) { card.classList.add('metric-action'); card.tabIndex = 0; card.setAttribute('role', 'button'); card.addEventListener('click', action); card.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); action(); } }); }
  return card;
}

function totalsBy(rows, key, value) {
  const totals = new Map();
  for (const row of rows) {
    const label = key(row) || 'Uncategorized';
    totals.set(label, (totals.get(label) || 0) + value(row));
  }
  return [...totals].map(([name, total]) => ({name, total})).sort((a, b) => b.total - a.total);
}

function itemRows(source) {
  return source.flatMap(purchase => purchase.items.map(item => ({...item, merchant: purchase.merchant, purchased_at: purchase.purchased_at, receipt_id: purchase.id})));
}

function renderBars(target, rows, emptyDetail, onCategory) {
  target.replaceChildren();
  if (!rows.length) { target.append(emptyState('No data yet.', emptyDetail)); return; }
  const maximum = Math.max(...rows.map(row => row.total), 1);
  for (const row of onCategory ? rows : rows.slice(0, 7)) {
    const actionable = !!onCategory;
    const block = document.createElement(actionable ? 'button' : 'div'); block.className = 'bar-block';
    if (actionable) {
      block.type = 'button';
      block.classList.add('category-action');
      block.addEventListener('click', () => onCategory(row.name));
    }
    const text = document.createElement('div'); text.className = 'bar-label';
    const amount = row.count === undefined ? money(row.total)
      : `${money(row.total)} · ${row.count} ${row.count === 1 ? 'item' : 'items'}`;
    text.append(label(row.name), label(amount)); block.append(text);
    const track = document.createElement('div'); track.className = 'bar-track'; const fill = document.createElement('div'); fill.className = 'bar-fill'; fill.style.width = `${Math.max(2, row.total / maximum * 100)}%`; track.append(fill); block.append(track); target.append(block);
  }
}

async function loadHome() {
  try {
    [receipts, purchases] = await Promise.all([request('/api/receipts'), request('/api/insights')]);
    const period = homePeriod.value;
    const periodLabel = homePeriod.selectedOptions[0].textContent;
    const periodPurchases = homePeriodPurchases(purchases, period);
    document.querySelector('#home-category-title').textContent = `Categories · ${periodLabel}`;
    const activeReceipts = receipts.filter(receipt => !receipt.deleted_at);
    const needingReview = activeReceipts.filter(receipt => receipt.status !== 'confirmed').length;
    const metrics = document.querySelector('#home-metrics'); metrics.replaceChildren(
      metric(`Spent · ${periodLabel}`, money(periodPurchases.reduce((sum, purchase) => sum + (purchase.total_cents || 0), 0)), `${periodPurchases.length} confirmed ${periodPurchases.length === 1 ? 'trip' : 'trips'}`),
      metric('Needs review', String(needingReview), needingReview ? 'Open next receipt →' : 'All caught up', needingReview ? () => openReceipt(activeReceipts.find(receipt => receipt.status !== 'confirmed').id) : null),
    );
    const recent = document.querySelector('#home-receipts'); recent.replaceChildren();
    if (!activeReceipts.length) recent.append(emptyState('Your first receipt goes here.', 'Use Add receipt to start your archive.'));
    else activeReceipts.slice(0, 3).forEach(receipt => recent.append(receiptRow(receipt)));
    renderBars(document.querySelector('#home-categories'), totalsBy(itemRows(periodPurchases), item => item.category, item => item.price_cents), 'Confirm item details to see category spending.');
  } catch (error) { document.querySelector('#home-metrics').textContent = error.message; }
}

function productGroups(source) {
  const groups = new Map();
  for (const item of itemRows(source)) {
    const quantity = item.comparison_quantity;
    if (!item.name || !Number.isFinite(quantity) || quantity <= 0 || !Number.isInteger(item.price_cents)) continue;
    const unit = item.comparison_unit;
    const key = `${item.name.trim().toLowerCase()}|${unit}`;
    if (!groups.has(key)) groups.set(key, {key, name: item.name.trim(), unit, observations: []});
    groups.get(key).observations.push({...item, unit_cents: item.price_cents / quantity});
  }
  return [...groups.values()].sort((a, b) => b.observations.length - a.observations.length || a.name.localeCompare(b.name));
}

function unitDescription(unit) {
  return unit.toLowerCase() === 'each' ? 'each' : `per ${unit}`;
}

async function saveInsightItems(field, items, value) {
  const ids = new Set(items.map(item => item.id));
  await request('/api/insights/items', {
    method: 'PUT', body: JSON.stringify({field, item_ids: [...ids], value}),
  });
  for (const purchase of purchases) {
    for (const item of purchase.items) {
      if (ids.has(item.id)) item[field] = value;
    }
  }
  if (field === 'name') renderComingUp();
  scheduleMergeSuggestions();
}

const uncategorizedDialog = document.querySelector('#uncategorized-purchases');
const uncategorizedStatus = document.querySelector('#uncategorized-status');
let selectedInsightCategory = 'Uncategorized';
function openInsightCategory(category) {
  selectedInsightCategory = category;
  document.querySelector('#uncategorized-title').textContent = category;
  renderInsightCategories();
  uncategorizedStatus.textContent = '';
  uncategorizedDialog.showModal();
}

document.querySelector('#close-uncategorized').addEventListener('click', () => uncategorizedDialog.close());

function renderInsightCategories(refreshList = true) {
  const items = itemRows(purchases.filter(purchase => inPeriod(purchase, document.querySelector('#insights-period').value)));
  const counts = new Map();
  for (const item of items) {
    const category = item.category || 'Uncategorized';
    counts.set(category, (counts.get(category) || 0) + 1);
  }
  const totals = totalsBy(items, item => item.category, item => item.price_cents);
  for (const group of totals) group.count = counts.get(group.name);
  renderBars(document.querySelector('#category-chart'), totals, 'Add item lines to confirmed receipts.', openInsightCategory);
  const pending = items
    .filter(item => (item.category || 'Uncategorized') === selectedInsightCategory)
    .sort((left, right) => right.price_cents - left.price_cents || left.name.localeCompare(right.name));
  const count = pending.length;
  document.querySelector('#category-summary').textContent =
    `${count} ${count === 1 ? 'purchase' : 'purchases'} · ${money(pending.reduce((sum, item) => sum + item.price_cents, 0))}`;
  const list = document.querySelector('#uncategorized-list');
  if (!count) list.replaceChildren(label('No purchases in this category for the selected period.'));
  if (!refreshList || !count) return;

  list.replaceChildren();
  for (const item of pending) {
    const row = document.createElement('div'); row.className = 'uncategorized-row';
    const name = document.createElement('div');
    const receipt = document.createElement('button');
    receipt.type = 'button';
    receipt.className = 'plain-link category-receipt-link';
    receipt.textContent = item.name;
    receipt.title = 'Open source receipt';
    receipt.addEventListener('click', () => {
      uncategorizedDialog.close();
      openReceipt(item.receipt_id);
    });
    name.append(receipt, label([item.merchant, item.purchased_at].filter(Boolean).join(' · '), 'insight-item-date'));
    const picker = document.createElement('select');
    picker.setAttribute('aria-label', `Category for ${item.name}`);
    const currentCategory = item.category || 'Uncategorized';
    for (const category of new Set([currentCategory, ...categories])) {
      picker.append(new Option(category));
    }
    picker.value = currentCategory;
    picker.addEventListener('change', async () => {
      if (picker.value === currentCategory) return;
      picker.disabled = true;
      uncategorizedStatus.textContent = '';
      try {
        await saveInsightItems('category', [item], picker.value);
        if (row.isConnected) {
          const next = (row.nextElementSibling || row.previousElementSibling)?.querySelector('select:not(:disabled)');
          row.remove();
          if (uncategorizedDialog.open && !list.contains(document.activeElement)) {
            (next || document.querySelector('#close-uncategorized')).focus({preventScroll: true});
          }
        }
        renderInsightCategories(false);
        if (document.querySelector('#spending-group').value === 'category') renderSpendingChart();
        uncategorizedStatus.textContent = `${item.name} moved to ${picker.value}.`;
      } catch (error) {
        picker.value = currentCategory;
        picker.disabled = false;
        uncategorizedStatus.textContent = error.message;
      }
    });
    row.append(name, label(money(item.price_cents), 'product-range'), picker);
    list.append(row);
  }
}

function allProductItems(group) {
  return itemRows(purchases).filter(item =>
    item.name.trim().toLowerCase() === group.name.toLowerCase() &&
    item.comparison_unit === group.unit
  );
}

function renameRepeatPurchase(button, group) {
  if (document.querySelector('.product-rename')) return;
  const form = document.createElement('form'); form.className = 'product-rename';
  const input = document.createElement('input');
  input.value = group.name;
  input.maxLength = 200;
  input.required = true;
  input.setAttribute('aria-label', `New name for ${group.name}`);
  const save = document.createElement('button');
  save.className = 'secondary-button'; save.type = 'submit'; save.textContent = 'Save';
  const cancelButton = document.createElement('button');
  cancelButton.className = 'plain-link'; cancelButton.type = 'button'; cancelButton.textContent = 'Cancel';
  const message = label('', 'fine-print'); message.setAttribute('role', 'status');
  form.append(input, save, cancelButton, message);
  button.replaceWith(form);
  input.select();
  function cancel() {
    form.replaceWith(button);
    button.focus({preventScroll: true});
  }
  form.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !save.disabled) {
      event.preventDefault();
      cancel();
    }
  });
  cancelButton.addEventListener('click', cancel);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    const value = input.value.trim();
    if (save.disabled || !value) return;
    if (value === group.name) { cancel(); return; }
    save.disabled = true;
    cancelButton.disabled = true;
    input.readOnly = true;
    message.textContent = '';
    try {
      await saveInsightItems('name', allProductItems(group), value);
      renderProductList();
      const name = [...document.querySelectorAll('.product-name')].find(button => button.textContent === value);
      (name || document.querySelector('#product-search')).focus({preventScroll: true});
    } catch (error) {
      message.textContent = error.message;
      save.disabled = false;
      cancelButton.disabled = false;
      input.readOnly = false;
      input.focus();
    }
  });
}

const mergeDialog = document.querySelector('#merge-items');
const mergeForm = mergeDialog.querySelector('form');
const mergeSource = mergeForm.elements.source;
const mergeDestination = mergeForm.elements.destination;
const mergeMessage = document.querySelector('#merge-message');
let mergeGroups = [];
let suggestedMerge = false;
let mergeSaving = false;

function mergeNameDistance(left, right) {
  const normalize = name => name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  left = normalize(left);
  right = normalize(right);
  let previous = Array.from({length: right.length + 1}, (_, index) => index);
  for (let row = 1; row <= left.length; row++) {
    const current = [row];
    for (let column = 1; column <= right.length; column++) {
      current.push(Math.min(
        previous[column] + 1, current[column - 1] + 1,
        previous[column - 1] + Number(left[row - 1] !== right[column - 1]),
      ));
    }
    previous = current;
  }
  return previous[right.length] / Math.max(1, left.length, right.length);
}

function alphabeticalMergeOrder(left, right) {
  return left.name.localeCompare(right.name) || left.unit.localeCompare(right.unit);
}

function mergeDestinations(source) {
  if (!source) return [];
  const candidates = mergeGroups.filter(group => group.key !== source.key);
  return candidates
    .map(group => ({group, distance: mergeNameDistance(source.name, group.name)}))
    .sort((left, right) =>
      Number(right.group.unit === source.unit) - Number(left.group.unit === source.unit)
      || left.distance - right.distance || alphabeticalMergeOrder(left.group, right.group)
    )
    .map(({group}) => group);
}

function mergePicker(field, choices, warning, onChange) {
  const picker = document.querySelector(`#merge-${field}-fields`);
  const input = mergeForm.elements[`${field}Search`];
  const selection = mergeForm.elements[field];
  const list = document.querySelector(`#merge-${field}-options`);
  const toggle = picker.querySelector('button');
  let options = [];
  let active = -1;

  function close() {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    active = -1;
  }

  function select(group) {
    selection.value = group.key;
    input.value = group.name;
    close();
    onChange();
  }

  function show(query) {
    list.replaceChildren();
    active = -1;
    input.removeAttribute('aria-activedescendant');
    const normalized = query.trim().toLowerCase();
    options = choices().filter(group => group.name.toLowerCase().includes(normalized));
    for (const [index, group] of options.entries()) {
      const row = document.createElement('div');
      row.id = `merge-${field}-option-${index}`;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(group.key === selection.value));
      row.append(label(group.name), label(warning(group) || unitDescription(group.unit), 'merge-option-detail'));
      row.addEventListener('click', () => { input.focus(); select(group); });
      list.append(row);
    }
    if (!options.length) list.append(label('No matching items', 'merge-option-detail'));
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  input.addEventListener('input', () => {
    selection.value = '';
    onChange();
    show(input.value);
  });
  toggle.addEventListener('click', () => {
    input.focus();
    if (list.hidden) show('');
    else close();
  });
  picker.addEventListener('focusout', event => {
    if (!picker.contains(event.relatedTarget)) close();
  });
  list.addEventListener('mousedown', event => event.preventDefault());
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !list.hidden) {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) show('');
      if (!options.length) return;
      const step = event.key === 'ArrowDown' ? 1 : -1;
      active = active === -1 && step < 0 ? options.length - 1 : (active + step + options.length) % options.length;
      const row = list.children[active];
      input.setAttribute('aria-activedescendant', row.id);
      for (const option of list.children) option.classList.toggle('active', option === row);
      row.scrollIntoView({block: 'nearest'});
    } else if (event.key === 'Enter' && !list.hidden) {
      event.preventDefault();
      if (active !== -1) select(options[active]);
    }
  });

  return {
    close,
    select,
    reset() { selection.value = ''; input.value = ''; close(); },
    enable(enabled) { input.disabled = !enabled; toggle.disabled = !enabled; },
  };
}

function manualMergeGroups() {
  const groups = new Map();
  for (const item of itemRows(purchases)) {
    const name = item.name.trim();
    const unit = item.comparison_unit;
    if (!name || !unit) continue;
    const key = `${name.toLowerCase()}|${unit}`;
    if (!groups.has(key)) groups.set(key, {key, name, unit});
  }
  return [...groups.values()].sort(alphabeticalMergeOrder);
}

function selectedMergeSource() {
  return mergeGroups.find(group => group.key === mergeSource.value);
}

function selectedMergeDestination() {
  return mergeGroups.find(group => group.key === mergeDestination.value);
}

function mergeUnitWarning(source, destination) {
  return source && destination && source.unit !== destination.unit
    ? `Different units · ${destination.unit} vs ${source.unit}`
    : '';
}

const mergeSubmit = mergeForm.querySelector('[type="submit"]');
function updateMergeSelection() {
  const source = selectedMergeSource();
  const destination = selectedMergeDestination();
  const warning = mergeUnitWarning(source, destination);
  mergeMessage.textContent = warning ? `${warning}. These items cannot be merged yet.` : '';
  mergeSubmit.disabled = mergeSaving || !destination || (!suggestedMerge && (!source || !!warning));
  destinationPicker.enable(suggestedMerge || !!source);
}

const sourcePicker = mergePicker('source', () => mergeGroups, () => '', () => {
  destinationPicker.reset();
  updateMergeSelection();
});
const destinationPicker = mergePicker(
  'destination',
  () => suggestedMerge ? mergeGroups : mergeDestinations(selectedMergeSource()),
  group => mergeUnitWarning(selectedMergeSource(), group),
  updateMergeSelection,
);

function openMergePicker(groups, suggested) {
  if (mergeSaving) return;
  suggestedMerge = suggested;
  mergeGroups = groups;
  sourcePicker.reset();
  destinationPicker.reset();
  document.querySelector('#merge-source-fields').hidden = suggested;
  const summary = document.querySelector('#merge-pair-summary');
  summary.hidden = !suggested;
  summary.textContent = suggested ? groups.map(group => group.name).join(' + ') : '';
  updateMergeSelection();
  if (suggested) destinationPicker.select(preferredMergeDestination(groups));
  mergeDialog.showModal();
}

function preferredMergeDestination(pair) {
  return [...pair].sort((left, right) =>
    allProductItems(right).length - allProductItems(left).length || alphabeticalMergeOrder(left, right)
  )[0];
}

async function saveMerge(source, destination, message) {
  if (mergeSaving) return false;
  mergeSaving = true;
  message.textContent = 'Merging…';
  message.hidden = false;
  renderMergeSuggestions();
  try {
    await saveInsightItems('name', [...allProductItems(source), ...allProductItems(destination)], destination.name);
  } catch (error) {
    message.textContent = error.message;
    return false;
  } finally {
    mergeSaving = false;
    renderMergeSuggestions();
  }
  message.textContent = '';
  renderProductList();
  return true;
}

document.querySelector('#open-merge').addEventListener('click', () => openMergePicker(manualMergeGroups(), false));
document.querySelector('#cancel-merge').addEventListener('click', () => mergeDialog.close());
document.querySelector('#close-merge-items').addEventListener('click', () => mergeDialog.close());
mergeDialog.addEventListener('close', () => {
  sourcePicker.close();
  destinationPicker.close();
  if (suggestedMerge && mergeSuggestionsDialog.open && !mergeSuggestionsDialog.contains(document.activeElement)) {
    focusMergeSuggestions();
  }
});
mergeForm.addEventListener('submit', async event => {
  event.preventDefault();
  const destination = mergeGroups.find(group => group.key === mergeDestination.value);
  const source = suggestedMerge
    ? mergeGroups.find(group => group !== destination)
    : mergeGroups.find(group => group.key === mergeSource.value);
  if (!source || !destination || source.key === destination.key || source.unit !== destination.unit) return;
  if (mergeSubmit.disabled) return;
  mergeSubmit.disabled = true;
  if (await saveMerge(source, destination, mergeMessage)) mergeDialog.close();
  mergeSubmit.disabled = false;
});

const mergeSuggestionsButton = document.querySelector('#open-merge-suggestions');
const mergeCheckStatus = document.querySelector('#merge-check-status');
const mergeSuggestionsDialog = document.querySelector('#merge-suggestions');
const mergeSuggestionList = document.querySelector('#merge-suggestion-list');
const mergeSuggestionStatus = document.querySelector('#merge-suggestion-status');
const dismissedMergePairs = new Set();
let mergeSuggestions = [];
let mergeRevision = null;
let mergeResultStatus = 'skipped';
let mergeChecking = false;
let mergeRefreshTimer;
let mergeRefreshVersion = 0;

function mergePairKey(suggestion) {
  return JSON.stringify([suggestion.unit, ...suggestion.items.map(name => name.toLowerCase()).sort()]);
}

function focusMergeSuggestions() {
  (mergeSuggestionList.querySelector('button:not(:disabled)') || document.querySelector('#close-merge-suggestions')).focus();
}

function renderMergeSuggestions() {
  const groups = new Map(productGroups(purchases).map(group => [group.key, group]));
  const visible = mergeSuggestions.flatMap(suggestion => {
    if (dismissedMergePairs.has(mergePairKey(suggestion))) return [];
    const pair = suggestion.items.map(name => groups.get(`${name.toLowerCase()}|${suggestion.unit}`));
    return pair.every(Boolean) ? [{suggestion, pair}] : [];
  });
  const failed = !mergeChecking && mergeResultStatus === 'unavailable';
  const hasMatches = !mergeChecking && mergeResultStatus === 'checked' && visible.length > 0;
  mergeSuggestionsButton.hidden = !failed && !hasMatches;
  mergeSuggestionsButton.textContent = failed ? 'Retry merge check' : `View possible merges (${visible.length})`;
  mergeCheckStatus.textContent = mergeChecking ? 'Checking for possible merges…'
    : failed ? 'Could not check for possible merges.'
    : mergeResultStatus === 'checked' && !hasMatches ? 'No possible merges found.'
    : '';
  mergeSuggestionList.replaceChildren();
  if (!visible.length) mergeSuggestionList.append(label('No possible merges to review.'));
  for (const {suggestion, pair} of visible) {
    const row = document.createElement('li');
    const title = document.createElement('strong');
    title.textContent = pair.map(group => group.name).join(' / ');
    const destination = preferredMergeDestination(pair);
    const detail = label(`${unitDescription(suggestion.unit)} · ${suggestion.reason}`, 'fine-print');
    const keep = label(`Keep ${destination.name}`, 'fine-print');
    const actions = document.createElement('div');
    actions.className = 'merge-actions';
    const accept = document.createElement('button');
    accept.type = 'button'; accept.className = 'primary-button'; accept.textContent = 'Accept';
    accept.disabled = mergeSaving;
    accept.addEventListener('click', async () => {
      await saveMerge(pair.find(group => group !== destination), destination, mergeSuggestionStatus);
      if (!mergeSuggestionStatus.textContent) mergeSuggestionStatus.hidden = true;
      if (mergeSuggestionsDialog.open && !mergeDialog.open) focusMergeSuggestions();
    });
    const review = document.createElement('button');
    review.type = 'button'; review.className = 'secondary-button'; review.textContent = 'Review';
    review.disabled = mergeSaving;
    review.addEventListener('click', () => openMergePicker(pair, true));
    const dismiss = document.createElement('button');
    dismiss.type = 'button'; dismiss.className = 'secondary-button'; dismiss.textContent = 'Dismiss';
    dismiss.disabled = mergeSaving;
    dismiss.addEventListener('click', () => {
      dismissedMergePairs.add(mergePairKey(suggestion));
      renderMergeSuggestions();
      focusMergeSuggestions();
    });
    actions.append(accept, review, dismiss);
    row.append(title, detail, keep, actions);
    mergeSuggestionList.append(row);
  }
}

async function refreshMergeSuggestions(version) {
  const active = () => !views.insights.hidden && version === mergeRefreshVersion;
  if (!active()) return;
  const path = '/api/insights/merge-suggestions';
  try {
    let result = await request(path, {method: 'POST', body: JSON.stringify({known: mergeRevision})});
    if (!active() || result.status === 'unchanged') return;
    while (result.status === 'preview' && active()) {
      if (!await previewAI(result)) {
        if (active()) {
          mergeRevision = result.approval;
          mergeSuggestions = [];
          mergeResultStatus = 'skipped';
        }
        return;
      }
      if (!active()) return;
      result = await request(path, {method: 'POST', body: JSON.stringify({approval: result.approval})});
    }
    if (!active()) return;
    mergeRevision = result.revision || null;
    mergeResultStatus = result.status;
    mergeSuggestions = result.suggestions || [];
  } catch (_) {
    if (!active()) return;
    mergeRevision = null;
    mergeSuggestions = [];
    mergeResultStatus = 'unavailable';
  } finally {
    if (active()) {
      mergeChecking = false;
      renderMergeSuggestions();
    }
  }
}

function scheduleMergeSuggestions() {
  if (views.insights.hidden) return;
  clearTimeout(mergeRefreshTimer);
  const version = ++mergeRefreshVersion;
  mergeChecking = true;
  renderMergeSuggestions();
  mergeRefreshTimer = setTimeout(() => refreshMergeSuggestions(version), 250);
}

mergeSuggestionsButton.addEventListener('click', () => {
  if (mergeResultStatus === 'unavailable') scheduleMergeSuggestions();
  else mergeSuggestionsDialog.showModal();
});
document.querySelector('#close-merge-suggestions').addEventListener('click', () => mergeSuggestionsDialog.close());
for (const dialog of [mergeDialog, mergeSuggestionsDialog]) {
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
}

function renderProductList() {
  const list = document.querySelector('#product-list'); list.replaceChildren();
  const mergeable = manualMergeGroups();
  document.querySelector('#open-merge').hidden = mergeable.length < 2;
  const filtered = productGroups(purchases.filter(purchase => inPeriod(purchase, document.querySelector('#insights-period').value)))
    .filter(group => group.observations.length >= 2 && group.name.toLowerCase().includes(document.querySelector('#product-search').value.trim().toLowerCase()));
  document.querySelector('#product-count').textContent = `${filtered.length} items`;
  if (!filtered.length) { list.append(emptyState('No repeat items yet.', 'Confirm the same item on two receipts to see its price history.')); return; }
  for (const group of filtered) {
    const entry = document.createElement('div'); entry.className = 'repeat-purchase';
    const info = document.createElement('div'); info.className = 'repeat-purchase-info';
    const name = document.createElement('button'); name.className = 'product-name'; name.type = 'button';
    name.textContent = group.name; name.setAttribute('aria-label', `Rename ${group.name}`);
    name.addEventListener('click', () => renameRepeatPurchase(name, group));
    const detail = label(`${group.observations.length} purchases · ${unitDescription(group.unit)}`, 'insight-item-date');
    info.append(name, detail);
    const prices = group.observations.map(item => item.unit_cents);
    const history = document.createElement('button'); history.type = 'button'; history.className = 'product-history plain-link';
    history.textContent = `${money(Math.min(...prices))}–${money(Math.max(...prices))} →`;
    history.setAttribute('aria-label', `View price history for ${group.name}`);
    history.addEventListener('click', () => openProduct(group.key));
    entry.append(info, history); list.append(entry);
  }
}

const millisecondsPerDay = 86_400_000;
const spendingColors = ['#28634c', '#75a77c', '#d4ae5e', '#7294ad', '#b78371', '#b8bbb0'];

function rollingSpending(events, start, end) {
  const ordered = events.filter(event => event.day >= start - 27 && event.day <= end)
    .sort((a, b) => a.day - b.day);
  const ranked = totalsBy(ordered, event => event.group, event => event.cents);
  const names = ranked.slice(0, 5).map(group => group.name);
  const indexes = new Map(names.map((name, index) => [name, index]));
  if (ranked.length > names.length) names.push('Other groups');

  const days = [];
  for (let day = end; day > start; day -= 7) days.push(day);
  days.push(start);
  days.reverse();

  const values = names.map(() => 0);
  let left = 0;
  let right = 0;
  const points = days.map(day => {
    while (right < ordered.length && ordered[right].day <= day) {
      const event = ordered[right++];
      values[indexes.get(event.group) ?? 5] += event.cents;
    }
    while (left < right && ordered[left].day < day - 27) {
      const event = ordered[left++];
      values[indexes.get(event.group) ?? 5] -= event.cents;
    }
    return {day, values: [...values], total: values.reduce((sum, amount) => sum + amount, 0)};
  });
  return {names, points};
}

function renderSpendingChart() {
  const target = document.querySelector('#spending-chart');
  target.replaceChildren();
  const byCategory = document.querySelector('#spending-group').value === 'category';
  const period = document.querySelector('#insights-period').value;
  const now = new Date();
  const end = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / millisecondsPerDay;
  const cutoff = new Date(now);
  if (period !== 'all') cutoff.setMonth(cutoff.getMonth() - Number(period));
  const events = purchases.flatMap(purchase => {
    const date = purchaseDate(purchase);
    if (!date) return [];
    const day = Date.parse(purchase.purchased_at) / millisecondsPerDay;
    if (day > end) return [];
    return byCategory
      ? purchase.items.map(item => ({day, group: item.category || 'Uncategorized', cents: item.price_cents}))
      : [{day, group: purchase.merchant || 'Unknown store', cents: purchase.total_cents || 0}];
  });
  document.querySelector('#spending-note').textContent =
    `Trailing 28 days, sampled weekly. ${byCategory ? 'Item prices by category.' : 'Receipt totals by store.'}`;
  if (!events.length) {
    target.append(emptyState('No dated spending yet.', 'Confirm a dated receipt to see spending over time.'));
    return;
  }
  const start = period === 'all'
    ? Math.min(end - 7, events.reduce((first, event) => Math.min(first, event.day), end))
    : Date.UTC(cutoff.getFullYear(), cutoff.getMonth(), cutoff.getDate()) / millisecondsPerDay;
  const {names, points} = rollingSpending(events, start, end);
  const highest = points.reduce((maximum, point) => Math.max(maximum, point.total), 0);
  if (!highest) {
    target.append(emptyState('No spending in this period.', 'Choose a longer time period to see earlier purchases.'));
    return;
  }

  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', '0 0 600 150');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  svg.classList.add('spending-svg');
  const x = day => (day - start) * 600 / (end - start);
  const y = cents => 150 - cents * 145 / highest;
  const base = points.map(() => 0);
  names.forEach((name, band) => {
    const lower = points.map((point, i) => `${x(point.day)},${y(base[i])}`);
    const upper = points.map((point, i) => {
      base[i] += point.values[band];
      return `${x(point.day)},${y(base[i])}`;
    });
    const area = document.createElementNS(ns, 'polygon');
    area.setAttribute('points', [...upper, ...lower.reverse()].join(' '));
    area.setAttribute('fill', spendingColors[band]);
    const title = document.createElementNS(ns, 'title'); title.textContent = name; area.append(title);
    svg.append(area);
  });
  const marker = document.createElementNS(ns, 'line');
  marker.setAttribute('y1', '0'); marker.setAttribute('y2', '150');
  marker.classList.add('spending-marker'); svg.append(marker);

  const dateLabel = day => new Date(day * millisecondsPerDay).toLocaleDateString(undefined, {
    month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC',
  });
  const scale = document.createElement('div'); scale.className = 'chart-labels';
  scale.append(label(dateLabel(start)), label(dateLabel(end)));
  const inspection = document.createElement('label'); inspection.textContent = 'Inspect a week';
  const slider = document.createElement('input'); slider.type = 'range';
  slider.min = '0'; slider.max = String(points.length - 1); slider.value = slider.max;
  inspection.append(slider);
  const summary = document.createElement('div'); summary.className = 'spending-summary';
  const legend = document.createElement('ul'); legend.className = 'spending-legend';
  function inspect() {
    const point = points[Number(slider.value)];
    const at = x(point.day);
    marker.setAttribute('x1', at); marker.setAttribute('x2', at);
    summary.textContent = `${dateLabel(point.day - 27)} – ${dateLabel(point.day)} · ${money(point.total)}`;
    slider.setAttribute('aria-valuetext', summary.textContent);
    legend.replaceChildren(...names.map((name, band) => {
      const entry = document.createElement('li');
      const dot = label('', 'spending-swatch'); dot.style.background = spendingColors[band];
      entry.append(dot, label(name), label(money(point.values[band])));
      return entry;
    }));
  }
  slider.addEventListener('input', inspect);
  inspect();
  const layout = document.createElement('div'); layout.className = 'spending-layout';
  const plot = document.createElement('div'); plot.className = 'spending-plot';
  plot.append(svg, scale, inspection, summary);
  layout.append(plot, legend);
  target.append(layout);
}

document.querySelector('#spending-group').addEventListener('change', renderSpendingChart);

function median(values) {
  const sorted = [...values].sort((left, right) => left - right);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

function purchaseForecasts(groups, today) {
  const horizon = 7;
  const forecasts = [];
  for (const group of groups) {
    const days = new Set();
    for (const {purchased_at: date} of group.observations) {
      if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) continue;
      const timestamp = Date.parse(date);
      if (!Number.isFinite(timestamp) || new Date(timestamp).toISOString().slice(0, 10) !== date) continue;
      const day = timestamp / millisecondsPerDay;
      if (day <= today) days.add(day);
    }
    const recent = [...days].sort((left, right) => left - right).slice(-7);
    if (recent.length < 4) continue;

    const gaps = recent.slice(1).map((day, index) => day - recent[index]);
    const cadence = median(gaps);
    const variation = median(gaps.map(gap => Math.abs(gap - cadence)));
    if (variation > cadence / 2) continue;

    const lower = Math.max(1, Math.floor(cadence - variation));
    const upper = Math.ceil(cadence + variation);
    const elapsed = today - recent.at(-1);
    // Allow a short overdue window before dropping a stale recommendation.
    if (upper - elapsed > 14 || lower - elapsed > horizon || elapsed > upper + Math.min(horizon, cadence)) continue;
    forecasts.push({
      key: group.key, name: group.name, unit: group.unit, elapsed, lower, upper,
      earliest: Math.max(0, lower - elapsed), latest: Math.max(0, upper - elapsed),
    });
  }
  return forecasts.sort((left, right) =>
    left.earliest - right.earliest || left.latest - right.latest || left.name.localeCompare(right.name)
  );
}

function forecastDayRange(start, end) {
  if (start === end) return `${end} ${end === 1 ? 'day' : 'days'}`;
  return `${start}–${end} days`;
}

const comingUpToggle = document.querySelector('#coming-up-toggle');
const comingUpClose = document.querySelector('#coming-up-close');
let comingUpExpanded = false;
comingUpToggle.addEventListener('click', () => {
  comingUpExpanded = !comingUpExpanded;
  renderComingUp();
});
comingUpClose.addEventListener('click', () => {
  comingUpExpanded = false;
  renderComingUp();
  comingUpToggle.focus();
});

function renderComingUp() {
  const now = new Date();
  const today = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate()) / millisecondsPerDay;
  const forecasts = purchaseForecasts(productGroups(purchases), today);
  const list = document.querySelector('#coming-up-items');
  const empty = document.querySelector('#coming-up-empty');
  list.replaceChildren();
  document.querySelector('.coming-up-heading').hidden = !forecasts.length;
  empty.hidden = !!forecasts.length;
  empty.textContent = 'No regular purchases expected in the next 7 days. Estimates need at least four purchase dates per item.';
  const names = new Map();
  for (const {name} of forecasts) names.set(name, (names.get(name) || 0) + 1);
  const previewCount = 4;
  comingUpToggle.hidden = forecasts.length <= previewCount;
  if (comingUpToggle.hidden) comingUpExpanded = false;
  comingUpToggle.textContent = comingUpExpanded ? 'See less' : `See all (${forecasts.length})`;
  comingUpToggle.setAttribute('aria-expanded', String(comingUpExpanded));
  comingUpToggle.setAttribute('aria-controls', list.id);
  comingUpClose.hidden = !comingUpExpanded;
  for (const forecast of comingUpExpanded ? forecasts : forecasts.slice(0, previewCount)) {
    const row = document.createElement('li');
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'coming-up-row';
    const name = names.get(forecast.name) > 1
      ? `${forecast.name} · ${unitDescription(forecast.unit)}` : forecast.name;
    const likely = forecast.latest === 0 ? 'Due now'
      : forecast.earliest === 0 ? `Today–${forecastDayRange(forecast.latest, forecast.latest)}`
      : forecastDayRange(forecast.earliest, forecast.latest);
    const last = forecast.elapsed === 0 ? 'Today'
      : `${forecastDayRange(forecast.elapsed, forecast.elapsed)} ago`;
    const usual = forecastDayRange(forecast.lower, forecast.upper);
    button.setAttribute('aria-label', `${name}, likely within: ${likely}, last bought: ${last}, usually every ${usual}. View purchase history.`);
    button.append(label(name, 'coming-up-name'), label(likely, 'coming-up-likely'));
    button.append(label(last, 'coming-up-last'), label(usual, 'coming-up-usual'));
    button.addEventListener('click', () => openProduct(forecast.key, false, true));
    row.append(button);
    list.append(row);
  }
}

async function loadInsights() {
  try {
    [purchases] = await Promise.all([request('/api/insights'), loadCategories()]);
    const selected = purchases.filter(purchase => inPeriod(purchase, document.querySelector('#insights-period').value));
    const dated = selected.filter(purchaseDate).length;
    const categorized = itemRows(selected);
    const totals = selected.reduce((sum, purchase) => sum + (purchase.total_cents || 0), 0);
    document.querySelector('#insights-coverage').textContent = `${dated} dated of ${selected.length} confirmed receipts`;
    document.querySelector('#insight-metrics').replaceChildren(
      metric('Purchase total', money(totals), `${selected.length} confirmed receipts`),
      metric('Items', String(categorized.length), 'Across selected receipts'),
      metric('Categories', String(new Set(categorized.map(item => item.category || 'Uncategorized')).size), 'With purchases'),
      metric('Stores visited', String(new Set(selected.map(purchase => purchase.merchant).filter(Boolean)).size), 'Based on saved store names'),
    );
    renderInsightCategories();
    renderBars(document.querySelector('#store-chart'), totalsBy(selected, purchase => purchase.merchant || 'Unknown store', purchase => purchase.total_cents || 0), 'Confirm store and total details to compare trips.');
    renderSpendingChart();
    renderProductList();
    renderComingUp();
    scheduleMergeSuggestions();
  } catch (error) {
    document.querySelector('#insight-metrics').textContent = error.message;
    if (!document.querySelector('#coming-up-items').childElementCount) {
      document.querySelector('#coming-up-empty').textContent = 'Could not load purchase history.';
    }
  }
}

function drawPriceChart(target, observations) {
  target.replaceChildren();
  const dated = observations.filter(item => /^\d{4}-\d{2}-\d{2}$/.test(item.purchased_at || '')).sort((a, b) => a.purchased_at.localeCompare(b.purchased_at));
  if (dated.length < 2) { target.append(emptyState('More purchases needed.', 'Two dated purchases are needed for a price trend.')); return; }
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg'); svg.setAttribute('viewBox', '0 0 600 180'); svg.setAttribute('role', 'img'); svg.setAttribute('aria-label', `Unit price trend from ${dated[0].purchased_at} to ${dated.at(-1).purchased_at}`); svg.classList.add('price-svg');
  const values = dated.map(item => item.unit_cents); const minimum = Math.min(...values); const maximum = Math.max(...values); const spread = Math.max(maximum - minimum, 1);
  const times = dated.map(item => new Date(`${item.purchased_at}T12:00:00`).getTime());
  const timeSpan = times.at(-1) - times[0];
  const coordinates = dated.map((item, index) => ({x: 28 + (timeSpan ? (times[index] - times[0]) / timeSpan : index / (dated.length - 1)) * 544, y: 132 - (item.unit_cents - minimum) * 95 / spread}));
  const baseline = document.createElementNS(ns, 'line'); baseline.setAttribute('x1', '28'); baseline.setAttribute('x2', '572'); baseline.setAttribute('y1', '132'); baseline.setAttribute('y2', '132'); baseline.setAttribute('class', 'chart-axis'); svg.append(baseline);
  const line = document.createElementNS(ns, 'polyline'); line.setAttribute('points', coordinates.map(point => `${point.x},${point.y}`).join(' ')); line.setAttribute('class', 'chart-line'); svg.append(line);
  for (const point of coordinates) { const circle = document.createElementNS(ns, 'circle'); circle.setAttribute('cx', point.x); circle.setAttribute('cy', point.y); circle.setAttribute('r', '4'); circle.setAttribute('class', 'chart-dot'); svg.append(circle); }
  target.append(svg);
  const labels = document.createElement('div'); labels.className = 'chart-labels'; labels.append(label(`${dated[0].purchased_at} · ${money(values[0])}`)); labels.append(label(`${dated.at(-1).purchased_at} · ${money(values.at(-1))}`)); target.append(labels);
}

function openProduct(key, fromHistory = false, allTime = false) {
  const period = allTime ? 'all' : document.querySelector('#insights-period').value;
  const selected = purchases.filter(purchase => inPeriod(purchase, period));
  const group = productGroups(selected).find(product => product.key === key);
  if (!group) { if (fromHistory) showView('insights', null, true); return; }
  document.querySelector('#product-title').textContent = group.name;
  document.querySelector('#product-unit').textContent = unitDescription(group.unit);
  const observations = group.observations;
  const prices = observations.map(item => item.unit_cents);
  const latest = [...observations].sort((a, b) => b.purchased_at.localeCompare(a.purchased_at))[0];
  document.querySelector('#product-metrics').replaceChildren(
    metric('Latest unit price', money(latest.unit_cents), latest.purchased_at || 'Undated purchase'),
    metric('Lowest observed', money(Math.min(...prices)), `${observations.length} purchase${observations.length === 1 ? '' : 's'}`),
    metric('Stores', String(new Set(observations.map(item => item.merchant).filter(Boolean)).size), 'Same saved item and unit'),
  );
  drawPriceChart(document.querySelector('#price-chart'), observations);
  const stores = new Map();
  for (const item of observations) {
    const merchant = item.merchant || 'Unknown store';
    if (!stores.has(merchant)) stores.set(merchant, []);
    stores.get(merchant).push(item);
  }
  const storeTarget = document.querySelector('#product-stores');
  storeTarget.replaceChildren();
  for (const [merchant, items] of [...stores].sort(([left], [right]) => left.localeCompare(right))) {
    const values = items.map(item => item.unit_cents);
    const recent = items.map(item => item.purchased_at).filter(date => /^\d{4}-\d{2}-\d{2}$/.test(date)).sort().at(-1);
    const low = money(Math.min(...values));
    const high = money(Math.max(...values));
    const row = document.createElement('div');
    row.className = 'comparison-row';
    const text = document.createElement('div');
    const name = document.createElement('strong');
    name.textContent = merchant;
    const count = document.createElement('small');
    count.textContent = `${items.length} observed purchase${items.length === 1 ? '' : 's'}${recent ? ` · Latest ${recent}` : ''}`;
    text.append(name, count);
    row.append(text, label(low === high ? low : `${low}–${high}`, 'comparison-price'));
    storeTarget.append(row);
  }
  const caveat = document.createElement('p');
  caveat.className = 'fine-print';
  caveat.textContent = `Observed prices ${unitDescription(group.unit)}. Varieties, package sizes, and promotions can affect prices.`;
  storeTarget.append(caveat);
  const history = document.querySelector('#product-purchases'); history.replaceChildren();
  document.querySelector('#product-purchase-count').textContent = `${observations.length} entries`;
  [...observations].sort((a, b) => b.purchased_at.localeCompare(a.purchased_at)).forEach(item => { const row = document.createElement('button'); row.className = 'product-row'; row.type = 'button'; const text = document.createElement('div'); const store = document.createElement('strong'); store.textContent = item.merchant || 'Unknown store'; text.append(store); const date = document.createElement('small'); date.textContent = `${item.purchased_at || 'Undated'} · ${item.quantity} ${item.unit}`; text.append(date); row.append(text); row.append(label(`${money(item.unit_cents)} ${unitDescription(group.unit)}`, 'product-range')); row.addEventListener('click', () => openReceipt(item.receipt_id)); history.append(row); });
  showView('product', key, fromHistory, allTime);
}

function ruleActions(card, identity, fields) {
  const actions = document.createElement('div');
  actions.className = 'rule-actions';
  const edit = document.createElement('button');
  edit.type = 'button'; edit.className = 'secondary-button'; edit.textContent = 'Edit';
  const remove = document.createElement('button');
  remove.type = 'button'; remove.className = 'plain-link'; remove.textContent = 'Delete';
  actions.append(edit, remove);
  card.append(actions);
  const message = document.querySelector('#rule-message');

  async function change(action, values, button) {
    button.disabled = true;
    message.textContent = '';
    try {
      await request('/api/rules', {method: 'PUT', body: JSON.stringify({...identity, ...values, action})});
      mergeRevision = null;
      await loadRules();
      message.textContent = action === 'delete' ? 'Rule deleted.' : 'Rule saved.';
    } catch (error) {
      message.textContent = error.message;
      button.disabled = false;
    }
  }

  remove.addEventListener('click', () => change('delete', {}, remove));
  edit.addEventListener('click', () => {
    const form = document.createElement('form');
    form.className = 'rule-inline-edit';
    for (const [key, caption, value] of fields) {
      const field = document.createElement('label');
      field.textContent = caption;
      const category = caption === 'Category';
      const input = document.createElement(category ? 'select' : 'input');
      input.name = key;
      input.required = key !== 'merchant';
      if (category) {
        for (const name of new Set([...categories, value])) input.add(new Option(name));
      }
      input.value = value;
      field.append(input);
      form.append(field);
    }
    const save = document.createElement('button');
    save.type = 'submit'; save.className = 'secondary-button'; save.textContent = 'Save';
    const cancel = document.createElement('button');
    cancel.type = 'button'; cancel.className = 'plain-link'; cancel.textContent = 'Cancel';
    form.append(save, cancel);
    form.addEventListener('submit', event => {
      event.preventDefault();
      change('update', Object.fromEntries(new FormData(form)), save);
    });
    cancel.addEventListener('click', () => { form.replaceWith(card); edit.focus(); });
    card.replaceWith(form);
    form.querySelector('input, select').focus();
  });
}

let ruleLoadVersion = 0;
async function loadRules() {
  const version = ++ruleLoadVersion;
  const list = document.querySelector('#rule-list');
  const remembered = ['#learned-names', '#learned-categories'].map(id => document.querySelector(id));
  document.querySelector('#rule-count').textContent = '';
  list.textContent = 'Loading saved rules…';
  for (const section of remembered) section.textContent = 'Loading remembered rules…';
  const active = () => version === ruleLoadVersion;
  const saved = request('/api/rules').then(rules => {
    if (active()) renderSavedRules(list, rules);
  }).catch(error => {
    if (active()) list.textContent = error.message;
  });
  const learned = request('/api/learned-rules').then(rules => {
    if (active()) renderRememberedRules(rules);
  }).catch(error => {
    if (active()) for (const section of remembered) section.textContent = error.message;
  });
  request('/api/rule-suggestions').then(suggestions => {
    if (active()) ruleSuggestions = suggestions;
  }).catch(() => {});
  loadCategories().catch(error => {
    if (active()) document.querySelector('#rule-message').textContent = error.message;
  });
  await Promise.all([saved, learned]);
}

function renderRememberedRules(learned) {
  for (const [field, id] of [['name', 'learned-names'], ['category', 'learned-categories']]) {
    const section = document.querySelector(`#${id}`);
    section.replaceChildren();
    for (const rule of learned[field]) {
      const row = document.createElement('div'); row.className = 'rule-card';
      const [kind, ...text] = rule.item_key.split(':');
      const details = document.createElement('div');
      const match = document.createElement('strong');
      match.textContent = `${text.join(':')} → ${rule.value}`;
      const store = document.createElement('small');
      store.textContent = `${rule.merchant || 'Any store'} · ${kind === 'code' ? 'Item code' : 'Printed name'}`;
      details.append(match, store);
      row.append(details);
      ruleActions(row, {kind: field, merchant: rule.merchant, item_key: rule.item_key},
        [['value', field === 'name' ? 'Name' : 'Category', rule.value]]);
      section.append(row);
    }
    if (!learned[field].length) section.append(label('No remembered rules yet.', 'fine-print'));
  }
}

function renderSavedRules(list, rules) {
  list.replaceChildren();
  document.querySelector('#rule-count').textContent = `${rules.length} rule${rules.length === 1 ? '' : 's'}`;
  if (!rules.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = 'Your saved rules will appear here.'; list.append(empty); return; }
  for (const rule of rules) {
    const card = document.createElement('div'); card.className = 'rule-card'; const content = document.createElement('div');
    const name = document.createElement('strong'); name.textContent = `${rule.match_text} → ${rule.name}`; content.append(name);
    const detail = document.createElement('small'); detail.textContent = `${rule.merchant || 'Any store'} · ${rule.category}`; content.append(detail); card.append(content);
    ruleActions(card, {kind: 'explicit', id: rule.id}, [
      ['merchant', 'Store (optional)', rule.merchant], ['match_text', 'Printed text or code', rule.match_text],
      ['name', 'Name', rule.name], ['category', 'Category', rule.category],
    ]);
    list.append(card);
  }
}

function showRuleSuggestions(input) {
  const field = input.name;
  const target = document.querySelector(`[data-suggest="${field}"]`);
  const query = input.value.trim().toLowerCase(); target.replaceChildren();
  if (!query) return;
  const matches = (ruleSuggestions[field] || []).filter(value => value.toLowerCase().includes(query) && value.toLowerCase() !== query).slice(0, 6);
  for (const value of matches) {
    const option = document.createElement('button'); option.type = 'button'; option.textContent = value;
    option.addEventListener('click', () => { input.value = value; target.replaceChildren(); input.focus(); });
    target.append(option);
  }
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('Could not read image')); reader.readAsDataURL(file);
  });
}

document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
backView.addEventListener('click', () => history.back());
const sidebar = document.querySelector('#desktop-sidebar');
const sidebarToggle = document.querySelector('#sidebar-toggle');
sidebarToggle.addEventListener('click', () => {
  sidebar.hidden = !sidebar.hidden;
  sidebarToggle.setAttribute('aria-expanded', String(!sidebar.hidden));
  sidebarToggle.setAttribute('aria-label', sidebar.hidden ? 'Show sidebar' : 'Hide sidebar');
});
window.addEventListener('popstate', event => {
  if (!activeTracker || !views[event.state?.name]) return;
  currentPage = event.state;
  const {name, item} = currentPage;
  if (name === 'review') openReceipt(item, true);
  else if (name === 'product') openProduct(item, true, currentPage.allTime);
  else showView(name, null, true);
});
document.querySelector('#receipt-search').addEventListener('input', renderReceipts);
document.querySelector('#receipt-status-filter').addEventListener('change', renderReceipts);
document.querySelector('#insights-period').addEventListener('change', loadInsights);
document.querySelector('#product-search').addEventListener('input', renderProductList);
const dialog = document.querySelector('#upload-dialog');
const uploadForm = document.querySelector('#upload-form');
const homeUpload = document.querySelector('#home-upload');
const closeUpload = document.querySelector('#close-upload');
function resumeUpload() {
  if (uploadForm.parentElement === dialog) dialog.showModal();
}
document.querySelector('#open-upload').addEventListener('click', () => dialog.showModal());
closeUpload.addEventListener('click', () => dialog.close());
const imageDialog = document.querySelector('#image-dialog');
const expandedImage = document.querySelector('#expanded-image');
let viewerScale = 1; let viewerX = 0; let viewerY = 0;
let touchStart = null; let pinchDistance = 0; let pinchScale = 1; let swipeDistance = 0;
function updateViewer() {
  const viewer = expandedImage.parentElement;
  const maxX = Math.max(0, (expandedImage.offsetWidth * viewerScale - viewer.clientWidth) / 2);
  const maxY = Math.max(0, (expandedImage.offsetHeight * viewerScale - viewer.clientHeight) / 2);
  viewerX = Math.max(-maxX, Math.min(maxX, viewerX));
  viewerY = Math.max(-maxY, Math.min(maxY, viewerY));
  viewer.dataset.zoomed = String(viewerScale > 1);
  expandedImage.style.transform = `translate(${viewerX}px, ${viewerY}px) scale(${viewerScale})`; }
let lastReceiptView = null;
let imageReceiptSource = null;
let imageTrigger = null;
function openImage(source, description, receiptTrigger = null) {
  imageTrigger = receiptTrigger;
  imageReceiptSource = receiptTrigger ? source : null;
  const previous = receiptTrigger && lastReceiptView?.source === source ? lastReceiptView : null;
  expandedImage.src = source; expandedImage.alt = description;
  viewerScale = previous?.scale ?? 1;
  viewerX = previous?.x ?? 0;
  viewerY = previous?.y ?? 0;
  swipeDistance = 0;
  touchStart = null;
  pinchDistance = 0;
  imageDialog.showModal();
  if (expandedImage.complete) updateViewer();
}
expandedImage.addEventListener('load', updateViewer);
imageDialog.addEventListener('close', () => {
  if (imageReceiptSource) lastReceiptView = {source: imageReceiptSource, scale: viewerScale, x: viewerX, y: viewerY};
  imageTrigger?.focus({preventScroll: true});
  imageTrigger = null;
});
function openReceiptImage(trigger) {
  openImage(document.querySelector('#receipt-image').src, 'Enlarged receipt', trigger);
}
function touchDistance(touches) { return Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY); }
document.querySelector('#receipt-image-button').addEventListener('click', event => openReceiptImage(event.currentTarget));
document.querySelector('#groceries-image-button').addEventListener('click', () => openImage(document.querySelector('#groceries-image').src, 'Enlarged groceries'));
document.querySelector('#close-image').addEventListener('click', () => imageDialog.close());
imageDialog.addEventListener('click', event => { if (event.target === imageDialog) imageDialog.close(); });
imageDialog.addEventListener('touchstart', event => {
  if (event.touches.length === 2) { pinchDistance = touchDistance(event.touches); pinchScale = viewerScale; touchStart = null; }
  else if (event.touches.length === 1) { touchStart = {x: event.touches[0].clientX, y: event.touches[0].clientY, offsetX: viewerX, offsetY: viewerY}; swipeDistance = 0; }
}, {passive: true});
imageDialog.addEventListener('touchmove', event => {
  if (event.touches.length === 2 && pinchDistance) { event.preventDefault(); viewerScale = Math.max(1, Math.min(4, pinchScale * touchDistance(event.touches) / pinchDistance)); if (viewerScale === 1) { viewerX = 0; viewerY = 0; } updateViewer(); return; }
  if (event.touches.length !== 1 || !touchStart) return;
  const dx = event.touches[0].clientX - touchStart.x; const dy = event.touches[0].clientY - touchStart.y;
  if (viewerScale > 1) { event.preventDefault(); viewerX = touchStart.offsetX + dx; viewerY = touchStart.offsetY + dy; updateViewer(); }
  else if (dy > 0 && Math.abs(dx) < 90) { event.preventDefault(); swipeDistance = dy; expandedImage.style.transform = `translateY(${Math.min(dy, 150)}px)`; }
}, {passive: false});
imageDialog.addEventListener('touchend', event => {
  if (event.touches.length) return;
  if (viewerScale === 1 && swipeDistance > 110) imageDialog.close();
  else updateViewer();
  swipeDistance = 0; touchStart = null; pinchDistance = 0;
});
const imageViewer = document.querySelector('#image-viewer');
function scaleViewer(scale) {
  viewerScale = Math.max(1, Math.min(4, scale));
  if (viewerScale === 1) { viewerX = 0; viewerY = 0; }
  updateViewer();
}
imageViewer.addEventListener('wheel', event => {
  event.preventDefault();
  scaleViewer(viewerScale * Math.exp(-event.deltaY * 0.002));
}, {passive: false});
let mousePan = null;
imageViewer.addEventListener('pointerdown', event => {
  if (event.pointerType !== 'mouse' || event.button || viewerScale === 1) return;
  mousePan = {x: event.clientX - viewerX, y: event.clientY - viewerY};
  imageViewer.setPointerCapture(event.pointerId);
});
imageViewer.addEventListener('pointermove', event => {
  if (!mousePan) return;
  viewerX = event.clientX - mousePan.x;
  viewerY = event.clientY - mousePan.y;
  updateViewer();
});
imageViewer.addEventListener('lostpointercapture', () => { mousePan = null; });
expandedImage.addEventListener('dblclick', () => scaleViewer(viewerScale === 1 ? 1.75 : 1));
imageDialog.addEventListener('keydown', event => {
  if (event.key === '+' || event.key === '=') scaleViewer(viewerScale * 1.25);
  if (event.key === '-') scaleViewer(viewerScale / 1.25);
});
document.addEventListener('paste', event => {
  if ((!dialog.open && homeUpload.hidden) || imageDialog.open || batchUploading) return;
  const image = [...event.clipboardData.files].find(file => file.type.startsWith('image/'));
  if (!image) return;
  event.preventDefault();
  selectedPhotos.receipt = [image];
  renderSelectedPhoto('receipt');
});
function renderSelectedPhoto(target) {
  const preview = document.querySelector(`#${target}-preview`);
  preview.replaceChildren();
  const files = selectedPhotos[target];
  if (target === 'receipt') {
    const submit = uploadForm.querySelector('[type=submit]');
    submit.hidden = !files.length;
    submit.textContent = files.length > 1 ? `Upload & parse ${files.length} receipts` : 'Parse receipt';
    document.querySelector('#receipt-photo-label').textContent = files.length > 1 ? 'Receipt photos' : 'Receipt photo';
    document.querySelector('#groceries-picker').hidden = files.length > 1;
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
    const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'selected-photo-remove'; remove.textContent = '×';
    remove.setAttribute('aria-label', `Remove ${file.name}`);
    remove.addEventListener('click', () => { files.splice(index, 1); renderSelectedPhoto(target); });
    tile.append(open, remove); preview.append(tile);
  }
}

function clearSelectedPhotos() {
  uploadForm.reset();
  document.querySelector('#groceries-picker').open = false;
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
  button.disabled = true; message.textContent = ''; dialog.close();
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
  finally { button.disabled = false; document.querySelector('#upload-progress').hidden = true; document.querySelector('#open-upload').disabled = false; }
});
document.querySelector('#rule-form').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget; const payload = Object.fromEntries(new FormData(form));
  try { await request('/api/rules', {method: 'POST', body: JSON.stringify(payload)}); form.reset(); mergeRevision = null; document.querySelector('#rule-message').textContent = 'Rule saved.'; loadRules(); }
  catch (error) { document.querySelector('#rule-message').textContent = error.message; }
});
for (const field of ['merchant', 'match_text', 'name']) {
  const input = document.querySelector(`#rule-form [name="${field}"]`);
  input.addEventListener('input', () => showRuleSuggestions(input));
}

const trackerSelect = document.querySelector('#tracker-select');
const trackerMessage = document.querySelector('#tracker-message');
const trackerAccessMessage = document.querySelector('#tracker-access-message');
const trackerSettings = document.querySelector('#tracker-settings');
const trackerLink = document.querySelector('#tracker-link');

function trackerAction(action, payload) {
  return request(`/api/trackers/${activeTracker.id}/${action}`, {
    method: 'POST', body: JSON.stringify(payload),
  });
}

function visitTracker(id, view = 'settings') {
  if (reviewFormDirty) saveDraft(true);
  const url = new URL(location.href);
  url.searchParams.set('tracker', id);
  url.hash = view;
  location.assign(url);
}

async function loadTrackerAccess() {
  const access = await request(`/api/trackers/${activeTracker.id}/access`);
  for (const [key, action, labelKey, buttonText] of [
    ['members', 'remove-member', 'label', 'Remove'],
    ['invites', 'revoke-invite', 'email', 'Revoke'],
  ]) {
    const list = document.querySelector(`#tracker-${key}`);
    list.replaceChildren();
    for (const entry of access[key]) {
      const item = document.createElement('li');
      item.textContent = entry[labelKey] + (entry.role ? ` (${entry.role}) ` : ' ');
      if (entry.role !== 'owner') {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = buttonText;
        button.className = 'secondary-button';
        button.addEventListener('click', async () => {
          try {
            await trackerAction(action, {id: entry.id || entry.user_id});
            trackerLink.hidden = true;
            await loadTrackerAccess();
          } catch (error) { trackerAccessMessage.textContent = error.message; }
        });
        item.append(button);
      }
      list.append(item);
    }
  }
}

trackerSelect.addEventListener('change', () => visitTracker(trackerSelect.value));
document.querySelector('#tracker-create').addEventListener('click', async () => {
  const name = prompt('Name your new tracker');
  if (!name?.trim()) return;
  try {
    const tracker = await request('/api/trackers', {
      method: 'POST', body: JSON.stringify({name}),
    });
    visitTracker(tracker.id);
  } catch (error) { trackerMessage.textContent = error.message; }
});
const categoryRemoval = document.querySelector('#category-remove-dialog');

function chooseCategoryRemoval(name, count) {
  document.querySelector('#category-remove-question').textContent =
    `Move all ${count} ${count === 1 ? 'item' : 'items'} in ${name} to Uncategorized?`;
  categoryRemoval.returnValue = 'cancel';
  categoryRemoval.showModal();
  return new Promise(resolve => {
    categoryRemoval.addEventListener('close', () => resolve(categoryRemoval.returnValue), {once: true});
  });
}

async function loadCategorySettings() {
  await loadCategories();
  const message = document.querySelector('#category-settings-message');
  document.querySelector('#archived-category-settings').hidden = !archivedCategories.length;
  for (const [id, names, archived] of [
    ['category-settings-list', categories.filter(name => name !== 'Uncategorized'), false],
    ['archived-category-list', archivedCategories, true],
  ]) {
    const list = document.querySelector(`#${id}`);
    list.replaceChildren();
    for (const name of names) {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary-button';
      button.textContent = archived ? 'Restore' : 'Remove';
      button.setAttribute('aria-label', `${button.textContent} ${name}`);
      button.addEventListener('click', async () => {
        button.disabled = true;
        message.textContent = '';
        try {
          let expected_count;
          if (!archived) {
            const counts = await request(`/api/trackers/${activeTracker.id}/category-counts`);
            const count = Object.hasOwn(counts, name) ? counts[name] : 0;
            const choice = await chooseCategoryRemoval(name, count);
            if (choice === 'cancel') return;
            if (choice === 'move') expected_count = count;
          }
          await trackerAction(archived ? 'restore-category' : 'archive-category', {name, expected_count});
          await loadCategorySettings();
          if (archived) message.textContent = `${name} restored.`;
          else if (expected_count !== undefined) {
            message.textContent = `${name} removed. Moved ${expected_count} ${expected_count === 1 ? 'item' : 'items'} to Uncategorized.`;
          } else message.textContent = `${name} removed from new choices.`;
        } catch (error) {
          message.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
      row.append(label(name), button);
      list.append(row);
    }
  }
}

const aiSettingsForm = document.querySelector('#ai-settings-form');
const aiSettingsStatus = document.querySelector('#ai-settings-status');
const aiTestButton = document.querySelector('#test-ai');

async function loadAISettings() {
  const settings = await request(`/api/trackers/${activeTracker.id}/ai-settings`);
  const {enabled, preview} = aiSettingsForm.elements;
  enabled.checked = settings.enabled;
  preview.checked = settings.preview;
  const configured = !!settings.provider;
  aiSettingsForm.hidden = !configured && !settings.enabled;
  aiTestButton.hidden = !configured;
  document.querySelector('#ai-provider-setup').hidden = configured;
  document.querySelector('#ai-provider').textContent = settings.provider
    ? `${settings.provider.model} · ${settings.provider.url}`
    : 'No AI provider is configured on this server.';
  if (!configured && settings.enabled) {
    aiSettingsStatus.textContent = 'You can turn AI assistance off while the provider is unavailable.';
  }
}

aiSettingsForm.addEventListener('submit', async event => {
  event.preventDefault();
  const {enabled, preview} = aiSettingsForm.elements;
  try {
    await trackerAction('ai-settings', {enabled: enabled.checked, preview: preview.checked});
    if (aiTestButton.hidden) await loadAISettings();
    mergeRevision = null;
    mergeSuggestions = [];
    aiSettingsStatus.textContent = 'AI settings saved.';
  } catch (error) {
    aiSettingsStatus.textContent = error.message;
  }
});
aiTestButton.addEventListener('click', async () => {
  aiTestButton.disabled = true;
  aiSettingsStatus.textContent = 'Testing with a sample message…';
  try {
    await trackerAction('test-ai', {});
    aiSettingsStatus.textContent = 'AI provider connected.';
  } catch (error) {
    aiSettingsStatus.textContent = error instanceof TypeError
      ? 'The browser could not reach Grocery Tracker. Check your connection and try again.'
      : error.message;
  } finally {
    aiTestButton.disabled = false;
  }
});

async function loadSettings() {
  trackerSettings.hidden = !['admin', 'owner'].includes(activeTracker.role);
  const categorySettings = document.querySelector('#category-settings');
  categorySettings.hidden = trackerSettings.hidden;
  document.querySelector('#settings-ai').hidden = trackerSettings.hidden;
  if (trackerSettings.hidden) return;
  loadAISettings().catch(error => { aiSettingsStatus.textContent = error.message; });
  loadCategorySettings().catch(error => {
    document.querySelector('#category-settings-message').textContent = error.message;
  });
  document.querySelector('#tracker-rename [name=name]').value = activeTracker.name;
  try { await loadTrackerAccess(); }
  catch (error) { trackerAccessMessage.textContent = error.message; }
}
document.querySelector('#tracker-rename').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const name = new FormData(event.currentTarget).get('name').trim();
    await trackerAction('rename', {name});
    activeTracker.name = name;
    trackerSelect.selectedOptions[0].textContent = name;
    trackerAccessMessage.textContent = 'Tracker name saved.';
  } catch (error) { trackerAccessMessage.textContent = error.message; }
});
document.querySelector('#tracker-invite').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const {token} = await trackerAction('invite', Object.fromEntries(new FormData(form)));
    const link = trackerLink.querySelector('input');
    link.value = `${location.origin}/#invite=${token}`;
    trackerLink.hidden = false;
    link.select();
    form.reset();
    await loadTrackerAccess();
  } catch (error) { trackerAccessMessage.textContent = error.message; }
});

async function startTrackers() {
  const {trackers, user_id} = await request('/api/trackers');
  activeAccount = user_id;
  const invite = new URLSearchParams(location.hash.slice(1)).get('invite');
  if (invite && confirm('Accept this tracker invitation?')) {
    try {
      const tracker = await request('/api/trackers/accept', {
        method: 'POST', body: JSON.stringify({token: invite}),
      });
      visitTracker(tracker.id, 'home');
      return;
    } catch (error) { trackerMessage.textContent = error.message; }
  }
  for (const tracker of trackers) {
    trackerSelect.add(new Option(tracker.name, tracker.id));
  }
  const requested = new URLSearchParams(location.search).get('tracker');
  activeTracker = trackers.find(tracker => tracker.id === requested) || trackers[0];
  document.querySelector('#open-upload').hidden = true;
  if (!activeTracker) {
    if (!trackerMessage.textContent) {
      trackerMessage.textContent = 'Create a tracker or open an invitation to get started.';
    }
    return;
  }
  trackerSelect.disabled = false;
  trackerSelect.value = activeTracker.id;
  document.querySelector('#tracker-select-label').hidden = false;
  views.settings.prepend(document.querySelector('#tracker-picker'));
  const initialView = location.hash.slice(1);
  showView(['settings', 'insights'].includes(initialView) ? initialView : 'home');
}

const themeSelect = document.querySelector('#theme-select');

function applyTheme(theme) {
  themeSelect.value = theme;
  document.documentElement.dataset.theme = theme;
}

try {
  const savedTheme = localStorage.getItem('grocery-theme');
  applyTheme(['light', 'dark'].includes(savedTheme) ? savedTheme : 'system');
} catch (_) {
  applyTheme('system');
}
themeSelect.addEventListener('change', () => {
  applyTheme(themeSelect.value);
  try { localStorage.setItem('grocery-theme', themeSelect.value); } catch (_) { /* Apply for this visit. */ }
});

startTrackers().catch(error => { trackerMessage.textContent = error.message; });

export {activeAccount, activeTracker, archivedCategories, categories, cents, ensureCategory, label, loadCategories, money, nextBatchReceipt, openReceiptImage, purchases, receiptBatch, receipts, request, showView, views};
