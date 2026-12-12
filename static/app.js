import {renderSettingsLayout} from './settings-layout.js';
import {
  loadReceipts, placeReceiptUpload, receiptRow, receipts, setReceipts,
} from './receipt-list.js';
import {loadRules} from './rules.js';
import {activeTracker, initializeSettings, loadSettings} from './settings.js';
import {cancelMergeRefresh} from './merge-review.js';
import {loadInsights, openProduct, purchases, setPurchases} from './insights.js';
import {requestJson} from './api.js';
import {leaveReceiptReview, openReceipt} from './receipt-review.js';

const views = {
  prices: document.querySelector('#prices-view'),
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

let currentPage = null;
const backView = document.querySelector('#back-view');
const insightsPeriod = document.querySelector('#insights-period');

function showView(name, item = null, fromHistory = false, allTime = false, period = insightsPeriod.value, receiptLine = null) {
  if (!activeTracker) return;
  if (name === 'rules') name = 'settings-rules';
  const settingsPage = name === 'settings' || name.startsWith('settings-');
  const insightRangeChanged = name === 'insights' && currentPage?.period !== period;
  if (!fromHistory && (currentPage?.name !== name || currentPage?.item !== item || currentPage?.allTime !== allTime || insightRangeChanged || currentPage?.receiptLine !== receiptLine)) {
    const page = {name, item, allTime, receiptLine, hasPrevious: !!currentPage};
    if (name === 'insights') page.period = period;
    if (currentPage) history.pushState(page, '', '#' + name);
    else history.replaceState(page, '', '#' + name);
    currentPage = page;
  }
  backView.hidden = !currentPage?.hasPrevious;
  if (name !== 'review') leaveReceiptReview();
  if (name !== 'insights') cancelMergeRefresh();
  for (const [key, element] of Object.entries(views)) element.hidden = key !== (settingsPage ? 'settings' : name);
  const titles = {home: 'Home', receipts: 'Receipts', review: 'Receipt review', insights: 'Insights', product: 'Item history', rules: 'Rules', settings: 'Settings'};
  document.querySelector('#page-title').textContent = settingsPage ? renderSettingsLayout(name, ['admin', 'owner'].includes(activeTracker.role)) : name === 'prices' ? 'Prices' : titles[name];
  const onHome = name === 'home';
  placeReceiptUpload(onHome);
  const upload = document.querySelector('#open-upload');
  upload.hidden = name === 'home';
  upload.textContent = name === 'review' ? '＋ New receipt' : '＋ Add receipt';
  const selected = name === 'review' ? 'receipts' : name === 'product' ? 'insights' : settingsPage ? 'settings' : name;
  document.querySelectorAll('nav [data-view]').forEach(button => {
    const active = button.dataset.view === selected;
    button.classList.toggle('active', active);
    if (active) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  });
  if (name === 'home') loadHome();
  if (name === 'receipts') loadReceipts();
  if (name === 'insights') {
    insightsPeriod.value = currentPage.period || period;
    loadInsights();
  }
  if (name === 'prices') loadInsights();
  if (name === 'settings-rules') loadRules();
  if (settingsPage) loadSettings();
  if (!receiptLine) window.scrollTo({top: 0, behavior: 'smooth'});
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

function periodBounds(period, today = new Date()) {
  const year = today.getFullYear();
  const month = today.getMonth();
  const day = today.getDate();
  const end = new Date(year, month, day + 1);
  if (period === 'all') return {start: null, end: null};
  if (period === 'month') return {start: new Date(year, month, 1), end};
  if (period === 'last-month') {
    return {start: new Date(year, month - 1, 1), end: new Date(year, month, 1)};
  }
  if (period === 'weeks') return {start: new Date(year, month, day - 27), end};
  const start = new Date(year, month - Number(period), 1);
  const lastDay = new Date(year, month - Number(period) + 1, 0).getDate();
  start.setDate(Math.min(day, lastDay));
  return {start, end};
}

function inPeriod(purchase, period) {
  if (period === 'all') return true;
  const date = purchaseDate(purchase);
  const {start, end} = periodBounds(period);
  return date && date >= start && date < end;
}

function metric(title, value, detail, action) {
  const card = document.createElement('div'); card.className = 'metric';
  const top = document.createElement('div'); top.className = 'metric-top'; top.append(label(title, 'metric-label'));
  const number = document.createElement('strong'); number.textContent = value; top.append(number); card.append(top);
  if (detail) card.append(label(detail, 'metric-detail'));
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
    setReceipts(loadedReceipts);
    setPurchases(loadedPurchases);
    const period = homePeriod.value;
    const periodLabel = homePeriod.selectedOptions[0].textContent;
    const periodPurchases = homePeriodPurchases(purchases, period);
    document.querySelector('#home-category-period').textContent = periodLabel;
    const activeReceipts = receipts.filter(receipt => !receipt.deleted_at);
    const needingReview = activeReceipts.filter(receipt => receipt.status !== 'confirmed').length;
    const spending = periodPurchases.reduce((sum, purchase) => sum + (purchase.total_cents || 0), 0);
    const trips = `${periodPurchases.length} confirmed ${periodPurchases.length === 1 ? 'trip' : 'trips'}`;
    const spendingCard = metric(period === 'month' ? 'Spent this month' : `Spent · ${periodLabel}`, money(spending), trips,
      () => showView('insights', null, false, false, period));
    spendingCard.classList.add('home-spending');
    const metrics = document.querySelector('#home-metrics'); metrics.replaceChildren(
      spendingCard,
      metric('Needs review', String(needingReview), needingReview ? 'Open next receipt →' : 'All caught up', needingReview ? () => openReceipt(activeReceipts.find(receipt => receipt.status !== 'confirmed').id) : null),
    );
    const recent = document.querySelector('#home-receipts'); recent.replaceChildren();
    if (!activeReceipts.length) recent.append(emptyState('Your first receipt goes here.', 'Use Add receipt to start your archive.'));
    else activeReceipts.slice(0, 3).forEach(receipt => recent.append(receiptRow(receipt)));
    renderBars(document.querySelector('#home-categories'), totalsBy(itemRows(periodPurchases), item => item.category, item => item.price_cents), 'Confirm item details to see category spending.');
  } catch (error) { document.querySelector('#home-metrics').textContent = error.message; }
}

document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
insightsPeriod.addEventListener('change', () => {
  if (currentPage?.name !== 'insights') return;
  currentPage = {...currentPage, period: insightsPeriod.value};
  history.replaceState(currentPage, '');
});

const mobileTabs = [...document.querySelectorAll('.bottom-nav [data-view]')];
const mobileViewport = window.matchMedia('(max-width: 850px)');
let tabTouch = null;
document.addEventListener('touchstart', event => {
  tabTouch = null;
  if (!mobileViewport.matches || event.touches.length !== 1 || !currentPage
      || currentPage.name === 'review' || document.querySelector('dialog[open]')
      || event.target.closest('input, select, textarea, [contenteditable]')) return;
  const {identifier, clientX, clientY} = event.touches[0];
  tabTouch = {identifier, clientX, clientY, page: currentPage};
}, {passive: true});
document.addEventListener('touchmove', event => {
  if (tabTouch && Math.abs(event.touches[0].clientY - tabTouch.clientY) > 45) tabTouch = null;
}, {passive: true});
document.addEventListener('touchcancel', () => { tabTouch = null; }, {passive: true});
document.addEventListener('touchend', event => {
  const start = tabTouch;
  tabTouch = null;
  if (!start || start.page !== currentPage || document.querySelector('dialog[open]')) return;
  const end = [...event.changedTouches].find(touch => touch.identifier === start.identifier);
  if (!end) return;
  const distance = end.clientX - start.clientX;
  if (Math.abs(distance) < 65 || Math.abs(distance) < 2 * Math.abs(end.clientY - start.clientY)) return;
  const index = mobileTabs.findIndex(tab => tab.getAttribute('aria-current') === 'page');
  if (index < 0) return;
  const nextTab = mobileTabs[index + (distance < 0 ? 1 : -1)];
  if (nextTab) showView(nextTab.dataset.view);
}, {passive: true});

backView.addEventListener('click', () => history.back());
const sidebar = document.querySelector('#desktop-sidebar');
const sidebarToggle = document.querySelector('#sidebar-toggle');
sidebarToggle.addEventListener('click', () => {
  sidebar.hidden = !sidebar.hidden;
  sidebarToggle.setAttribute('aria-expanded', String(!sidebar.hidden));
  sidebarToggle.setAttribute('aria-label', sidebar.hidden ? 'Show sidebar' : 'Hide sidebar');
});
window.addEventListener('popstate', event => {
  if (!activeTracker || !(views[event.state?.name] || event.state?.name?.startsWith('settings-'))) return;
  currentPage = event.state;
  const {name, item} = currentPage;
  if (name === 'review') openReceipt(item, true, currentPage.receiptLine);
  else if (name === 'product') openProduct(item, true, currentPage.allTime);
  else showView(name, null, true);
});

window.addEventListener('hashchange', () => {
  const name = location.hash.slice(1);
  if (currentPage?.name === name) return;
  if (views[name] || ['settings-preferences', 'settings-rules', 'settings-categories', 'settings-tracker', 'settings-ai'].includes(name)) showView(name);
});
initializeSettings();

export {
  archivedCategories, categories, cents, currentPage, emptyState, ensureCategory,
  inPeriod, itemRows, label, loadCategories, loadHome, metric, money, periodBounds, purchaseDate,
  renderBars, request, showView, totalsBy, views,
};
