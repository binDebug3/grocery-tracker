import {cancelMergeRefresh, resetMergeSuggestions} from './merge-review.js';
import {loadInsights, openProduct, purchases, setPurchases} from './insights.js';
import {requestJson} from './api.js';
import {currentReceipt, leaveReceiptReview, openReceipt, receiptOpenVersion, reviewFormDirty, saveDraft} from './receipt-review.js';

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
  if (name !== 'insights') cancelMergeRefresh();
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
    const [loadedReceipts, loadedPurchases] = await Promise.all([request('/api/receipts'), request('/api/insights')]);
    receipts = loadedReceipts;
    setPurchases(loadedPurchases);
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
      resetMergeSuggestions();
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
  try { await request('/api/rules', {method: 'POST', body: JSON.stringify(payload)}); form.reset(); resetMergeSuggestions(); document.querySelector('#rule-message').textContent = 'Rule saved.'; loadRules(); }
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
    resetMergeSuggestions(true);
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

export {emptyState, inPeriod, itemRows, metric, purchaseDate, renderBars, totalsBy, activeAccount, activeTracker, archivedCategories, categories, cents, ensureCategory, label, loadCategories, money, nextBatchReceipt, openReceiptImage, receiptBatch, receipts, request, showView, views};
