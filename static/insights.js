import {createHistoryLinks} from './history-links.js';
import {forecastDayRange, historyKey, linkedPurchaseGroups, millisecondsPerDay, purchaseForecasts} from './purchase-forecast.js';
import {newestPurchase, renderProductPrices, renderProductPurchases, unitDescription, variantLabel} from './product-history.js';
import {renderSpendingChart} from './spending-charts.js';
import {updatePriceChanges} from './price-changes.js';
import {
  categories, emptyState, inPeriod, itemRows, label, loadCategories, metric, money, purchaseDate,
  renderBars, request, showView, totalsBy,
} from './app.js';
import {manualMergeGroups, scheduleMergeSuggestions} from './merge-review.js';
import {openReceipt} from './receipt-review.js';
import {activeTracker} from './settings.js';

let purchases = [];
let historyLinks = {};
let insightsLoadVersion = 0;

function setPurchases(value) { purchases = value; }

function productGroups(source) {
  const groups = new Map();
  for (const item of itemRows(source)) {
    const name = item.name?.trim();
    const unit = item.comparison_unit;
    if (!name || !unit) continue;
    const quantity = item.comparison_quantity;
    const comparable = Number.isFinite(quantity) && quantity > 0 && Number.isInteger(item.price_cents);
    const unitCents = comparable ? item.price_cents / quantity : null;
    const key = `${name.toLowerCase()}|${unit}`;
    if (!groups.has(key)) groups.set(key, {key, name, unit, observations: []});
    groups.get(key).observations.push({...item, unit_cents: Number.isFinite(unitCents) ? unitCents : null});
  }
  return [...groups.values()].sort((a, b) => b.observations.length - a.observations.length || a.name.localeCompare(b.name));
}

async function saveInsightItems(field, items, value) {
  const ids = new Set(items.map(item => item.id));
  const result = await request('/api/insights/items', {
    method: 'PUT', body: JSON.stringify({field, item_ids: [...ids], value}),
  });
  for (const purchase of purchases) {
    for (const item of purchase.items) {
      if (ids.has(item.id)) item[field] = value;
    }
  }
  if (result.history_links) historyLinks = result.history_links;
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
  const items = itemRows(purchases.filter(purchase => inPeriod(purchase, document.querySelector('#insights-period').value)))
    .filter(item => !item.excluded_from_spending);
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
        if (document.querySelector('#spending-group').value === 'category') renderSpendingChart(purchases);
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
  input.focus();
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
      const name = [...document.querySelectorAll('.product-name')].find(label => label.textContent === value);
      (name?.closest('button') || document.querySelector('#product-search')).focus({preventScroll: true});
    } catch (error) {
      message.textContent = error.message;
      save.disabled = false;
      cancelButton.disabled = false;
      input.readOnly = false;
      input.focus();
    }
  });
}

function renderProductList() {
  const list = document.querySelector('#product-list'); list.replaceChildren();
  const mergeable = manualMergeGroups();
  document.querySelector('#open-merge').hidden = mergeable.length < 2;
  document.querySelector('#open-history-links').hidden = mergeable.length < 2;
  const period = document.querySelector('#insights-period').value;
  const query = document.querySelector('#product-search').value.trim().toLowerCase();
  const products = productGroups(purchases.filter(purchase => inPeriod(purchase, period)));
  const filtered = linkedPurchaseGroups(products, historyLinks)
    .filter(group => group.observations.length >= 2 && (group.variants || [group])
      .some(variant => variant.name.toLowerCase().includes(query)))
    .sort((a, b) => b.observations.length - a.observations.length || a.name.localeCompare(b.name));
  document.querySelector('#product-count').textContent = `${filtered.length} items`;
  if (!filtered.length) {
    list.append(emptyState('No repeat items found.', query ? 'Try another item name.' : 'Confirm more receipts or choose a longer period.'));
    return;
  }
  for (const group of filtered) {
    const entry = document.createElement('div'); entry.className = 'repeat-purchase';
    const info = document.createElement('button');
    info.className = 'repeat-purchase-info';
    info.type = 'button';
    info.addEventListener('click', () => openProduct(group.key, false, true));
    const name = label(group.name, 'product-name');
    const membership = membersFor(group.key);
    const variantDetail = membership ? `${membership.length} linked variants` : unitDescription(group.unit);
    const detail = label(`${group.observations.length} purchases · ${variantDetail}`, 'insight-item-date');
    info.append(name, detail);
    const rename = document.createElement('button');
    rename.type = 'button';
    rename.className = 'plain-link rename-product';
    rename.textContent = 'Rename';
    rename.setAttribute('aria-label', `Rename ${group.name}${membership ? ` · ${unitDescription(group.unit)}` : ''}`);
    rename.addEventListener('click', () => renameRepeatPurchase(rename, group));
    entry.append(info, rename); list.append(entry);
  }
}

document.querySelector('#spending-group').addEventListener('change', () => renderSpendingChart(purchases));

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
  const forecasts = purchaseForecasts(linkedPurchaseGroups(productGroups(purchases), historyLinks), today);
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
  const version = ++insightsLoadVersion;
  const tracker = activeTracker.id;
  try {
    const [loaded, links] = await Promise.all([
      request('/api/insights'), request('/api/insights/history-links'), loadCategories(),
    ]);
    if (version !== insightsLoadVersion || tracker !== activeTracker?.id) return;
    purchases = loaded;
    historyLinks = links;
    const selected = purchases.filter(purchase => inPeriod(purchase, document.querySelector('#insights-period').value));
    const dated = selected.filter(purchaseDate).length;
    const categorized = itemRows(selected);
    const totals = selected.reduce((sum, purchase) => sum + purchase.spending_cents, 0);
    document.querySelector('#insights-coverage').textContent = `${dated} dated of ${selected.length} confirmed receipts`;
    document.querySelector('#insight-metrics').replaceChildren(
      metric('Purchase total', money(totals)),
      metric('Items', String(categorized.length)),
      metric('Receipt count', String(selected.length)),
      metric('Stores visited', String(new Set(selected.map(purchase => purchase.merchant).filter(Boolean)).size)),
    );
    updatePriceChanges(purchases);
    renderInsightCategories();
    renderBars(document.querySelector('#store-chart'), totalsBy(selected, purchase => purchase.merchant || 'Unknown store', purchase => purchase.spending_cents), 'Confirm store and total details to compare trips.');
    renderSpendingChart(purchases);
    renderProductList();
    renderComingUp();
    scheduleMergeSuggestions();
  } catch (error) {
    if (version !== insightsLoadVersion || tracker !== activeTracker?.id) return;
    document.querySelector('#insight-metrics').textContent = error.message;
    if (!document.querySelector('#coming-up-items').childElementCount) {
      document.querySelector('#coming-up-empty').textContent = 'Could not load purchase history.';
    }
  }
}

const priceVariant = document.querySelector('#history-variant');
const historyEdit = document.querySelector('#edit-history-links');
let activeProduct;

const {membersFor, openHistoryLinks} = createHistoryLinks({
  getLinks: () => historyLinks,
  onLinksChanged(links) {
    historyLinks = links;
    renderProductList();
    renderComingUp();
    if (activeProduct && !document.querySelector('#product-view').hidden) {
      const {key, allTime} = activeProduct;
      openProduct(key, true, allTime);
    }
  },
});

historyEdit.addEventListener('click', () => {
  if (activeProduct) openHistoryLinks(activeProduct.source, historyEdit);
});
priceVariant.addEventListener('change', () => {
  if (activeProduct) {
    renderProductPrices(activeProduct.variants.find(variant => variant.key === priceVariant.value));
  }
});

function openProduct(key, fromHistory = false, allTime = false) {
  const period = allTime ? 'all' : document.querySelector('#insights-period').value;
  const selected = purchases.filter(purchase => inPeriod(purchase, period));
  const products = new Map(productGroups(selected).map(variant => [variant.key, variant]));
  const source = productGroups(purchases).find(variant => variant.key === key);
  const members = membersFor(key);
  const variants = members
    ? members.map(member => products.get(historyKey(member))).filter(Boolean)
    : [products.get(key)].filter(Boolean);
  if (!variants.length || !source) { if (fromHistory) showView('insights', null, true); return; }
  const defaultVariant = variants.reduce((latest, variant) =>
    newestPurchase(variant).purchased_at > newestPurchase(latest).purchased_at ? variant : latest
  );
  activeProduct = {key, allTime, source, variants};
  const primary = members && manualMergeGroups().find(variant => variant.key === historyKey(members[0]));
  document.querySelector('#product-title').textContent = primary?.name || source.name;
  document.querySelector('#history-variant-field').hidden = variants.length < 2;
  priceVariant.replaceChildren(...variants.map(variant => new Option(variantLabel(variant), variant.key)));
  priceVariant.value = defaultVariant.key;
  historyEdit.textContent = members ? 'Manage linked variants' : 'Link purchase history';
  showView('product', key, fromHistory, allTime);
  renderProductPrices(defaultVariant);
  renderProductPurchases(variants, !!members);
}

document.querySelector('#insights-period').addEventListener('change', loadInsights);
document.querySelector('#product-search').addEventListener('input', renderProductList);

export {
  allProductItems, loadInsights, openProduct, productGroups, purchases,
  renderProductList, saveInsightItems, setPurchases, unitDescription,
};
