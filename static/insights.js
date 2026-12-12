import {openPriceComparison, updatePriceChanges} from './price-changes.js';
import {
  categories, emptyState, inPeriod, itemRows, label, loadCategories, metric, money, periodBounds, purchaseDate,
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

function unitDescription(unit) {
  return unit.toLowerCase() === 'each' ? 'each' : `per ${unit}`;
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
  const bounds = periodBounds(period, now);
  const calendarDay = date => Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) / millisecondsPerDay;
  const end = bounds.end ? calendarDay(bounds.end) - 1 : calendarDay(now);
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
    : calendarDay(bounds.start);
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
  const x = day => end === start ? 300 : (day - start) * 600 / (end - start);
  const y = cents => 150 - cents * 145 / highest;
  const base = points.map(() => 0);
  names.forEach((name, band) => {
    const lower = points.map((point, i) => `${x(point.day)},${y(base[i])}`);
    const upper = points.map((point, i) => {
      base[i] += point.values[band];
      return `${x(point.day)},${y(base[i])}`;
    });
    const area = document.createElementNS(ns, end === start ? 'rect' : 'polygon');
    if (end === start) {
      area.setAttribute('x', '0');
      area.setAttribute('width', '600');
      area.setAttribute('y', y(base[0]));
      area.setAttribute('height', points[0].values[band] * 145 / highest);
    } else {
      area.setAttribute('points', [...upper, ...lower.reverse()].join(' '));
    }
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

function historyIdentity(variant) {
  return [variant.name.trim().toLowerCase(), variant.unit];
}

function historyKey([name, unit]) {
  return `${name}|${unit}`;
}

function linkedPurchaseGroups(variants, links) {
  const remaining = new Map(variants.map(variant => [variant.key, variant]));
  const grouped = [];
  for (const members of Object.values(links)) {
    const available = members.map(member => remaining.get(historyKey(member))).filter(Boolean);
    if (!available.length) continue;
    grouped.push({
      ...available[0],
      variants: available,
      observations: available.flatMap(variant => variant.observations),
    });
    for (const variant of available) remaining.delete(variant.key);
  }
  return [...grouped, ...remaining.values()];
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
    const totals = selected.reduce((sum, purchase) => sum + (purchase.total_cents || 0), 0);
    document.querySelector('#insights-coverage').textContent = `${dated} dated of ${selected.length} confirmed receipts`;
    document.querySelector('#insight-metrics').replaceChildren(
      metric('Purchase total', money(totals)),
      metric('Items', String(categorized.length)),
      metric('Receipt count', String(selected.length)),
      metric('Stores visited', String(new Set(selected.map(purchase => purchase.merchant).filter(Boolean)).size)),
    );
    updatePriceChanges(purchases);
    renderInsightCategories();
    renderBars(document.querySelector('#store-chart'), totalsBy(selected, purchase => purchase.merchant || 'Unknown store', purchase => purchase.total_cents || 0), 'Confirm store and total details to compare trips.');
    renderSpendingChart();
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

function drawPriceChart(target, observations) {
  target.replaceChildren();
  const dated = observations.map(item => ({...item, time: Date.parse(item.purchased_at)}))
    .filter(item => /^\d{4}-\d{2}-\d{2}$/.test(item.purchased_at || '')
      && Number.isFinite(item.time)
      && new Date(item.time).toISOString().slice(0, 10) === item.purchased_at)
    .sort((a, b) => a.time - b.time);
  if (!dated.length) {
    target.append(emptyState('No dated unit prices.', 'Purchases need a date and a valid quantity to appear here.'));
    return;
  }

  const top = 16;
  const bottom = 126;
  const first = dated[0];
  const last = dated.at(-1);
  const values = dated.map(item => item.unit_cents);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const step = Math.max(1, Math.ceil((high - low) / 3));
  const minimum = low === high ? Math.max(0, Math.floor(low) - 1) : Math.floor(low);
  const maximum = Math.max(minimum + step * 3, high);
  const width = Math.max(270, target.clientWidth || 600);
  const left = Math.max(60, money(maximum).length * 9 + 10);
  const right = width - 10;
  const x = time => first.time === last.time ? (left + right) / 2
    : left + (time - first.time) / (last.time - first.time) * (right - left);
  const y = price => bottom - (price - minimum) / (maximum - minimum) * (bottom - top);
  const node = (tag, attributes, text) => {
    const element = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const svg = node('svg', {
    viewBox: `0 0 ${width} 158`, role: 'group', class: 'price-svg',
    'aria-label': `Unit price by store from ${first.purchased_at} to ${last.purchased_at}`,
  });
  for (let i = 0; i <= 3; i++) {
    const price = minimum + (maximum - minimum) * i / 3;
    const tick = y(price);
    svg.append(
      node('line', {x1: left, x2: right, y1: tick, y2: tick, class: 'chart-axis'}),
      node('text', {x: left - 8, y: tick + 5, 'text-anchor': 'end'}, money(price)),
    );
  }
  for (const item of first.time === last.time ? [first] : [first, last]) {
    svg.append(node('text', {x: x(item.time), y: 149,
      'text-anchor': first.time === last.time ? 'middle' : item === first ? 'start' : 'end',
    }, item.purchased_at));
  }
  const stores = new Map();
  for (const item of dated) {
    const name = item.merchant || 'Unknown store';
    if (!stores.has(name)) stores.set(name, []);
    stores.get(name).push(item);
  }
  const legend = document.createElement('ul');
  legend.className = 'price-legend';
  let index = 0;
  for (const [store, items] of [...stores].sort(([a], [b]) => a.localeCompare(b))) {
    const color = (143 + index * 137.508) % 360;
    const series = node('g', {class: 'price-series', style: `--series-hue: ${color}`});
    if (items.length > 1) {
      series.append(node('polyline', {
        points: items.map(item => `${x(item.time)},${y(item.unit_cents)}`).join(' '),
      }));
    }
    for (const item of items) {
      const description = `Open receipt · ${store} · ${item.purchased_at} · ${money(item.unit_cents)}`;
      const point = node('g', {class: 'price-point', role: 'button', tabindex: '0', 'aria-label': description});
      const position = {cx: x(item.time), cy: y(item.unit_cents)};
      point.append(
        node('title', {}, description),
        node('circle', {...position, r: 12, class: 'price-point-hit'}),
        node('circle', {...position, r: 4, class: 'price-point-dot'}),
      );
      const open = () => openReceipt(item.receipt_id, false, item.id);
      point.addEventListener('click', open);
      point.addEventListener('keydown', event => {
        if (event.key !== 'Enter' && event.key !== ' ') return;
        event.preventDefault();
        if (!event.repeat) open();
      });
      series.append(point);
    }
    svg.append(series);
    const entry = document.createElement('li');
    const swatch = node('svg', {viewBox: '0 0 24 10', class: 'price-series', 'aria-hidden': 'true',
      style: `--series-hue: ${color}`});
    swatch.append(node('polyline', {points: '0,5 24,5'}));
    entry.append(swatch, document.createTextNode(store));
    legend.append(entry);
    index++;
  }
  target.append(svg, legend);
}

function membersFor(key) {
  return Object.values(historyLinks).find(members => members.some(member => historyKey(member) === key));
}

function renderHistoryLinkSuggestions(choices) {
  const section = document.querySelector('#history-link-suggestions');
  const container = section.querySelector('div');
  container.replaceChildren();
  const others = new Map();
  for (const variant of choices) {
    const name = variant.name.toLowerCase();
    if (!others.has(name)) others.set(name, []);
    others.get(name).push(variant);
  }
  for (const matches of others.values()) {
    const [source, ...rest] = matches;
    const members = membersFor(source.key);
    const target = rest.find(variant => !members?.some(member => historyKey(member) === variant.key));
    if (!target) continue;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'plain-link';
    button.textContent = `${source.name} · ${unitDescription(source.unit)} / ${unitDescription(target.unit)}`;
    button.addEventListener('click', () => {
      historySource.value = source.key;
      setHistorySource(source, target.key);
      historySave.focus();
    });
    container.append(button);
  }
  section.hidden = !container.childElementCount;
}

const historyDialog = document.querySelector('#history-links');
const historyLinkForm = historyDialog.querySelector('form');
const historySearch = document.querySelector('#history-link-search');
const historySource = document.querySelector('#history-link-source');
const historyOpen = document.querySelector('#open-history-links');
const historyTarget = document.querySelector('#history-link-target');
const historyPreview = document.querySelector('#history-link-preview');
const historySave = document.querySelector('#save-history-link');
const historyRemove = document.querySelector('#remove-history-link');
const historyRemoveTarget = document.querySelector('#history-unlink-target');
const historyStatus = document.querySelector('#history-link-status');
const priceVariant = document.querySelector('#history-variant');
const historyEdit = document.querySelector('#edit-history-links');
let historyEditor;
let activeProduct;

function variantLabel(variant) {
  return `${variant.name} · ${unitDescription(variant.unit)}`;
}

function historyMemberLabel(member) {
  const {variants} = historyEditor;
  const variant = variants.get(historyKey(member)) || {name: member[0], unit: member[1]};
  return variantLabel(variant);
}

function linkPreview(target) {
  const {source} = historyEditor;
  return [
    ...(membersFor(source.key) || [historyIdentity(source)]),
    ...(membersFor(target.key) || [historyIdentity(target)]),
  ];
}

function updateHistoryLinkPreview() {
  const target = historyEditor.variants.get(historyTarget.value);
  historySave.disabled = !target;
  historyPreview.textContent = target
    ? `Link ${linkPreview(target).map(historyMemberLabel).join(', ')}. Their purchases will count together for predictions. Price histories stay separate for each variant.`
    : 'Linked variants count together for predictions. Each variant keeps its own price history.';
}

function filterHistoryVariants(preferred = historyTarget.value) {
  const {source, variants} = historyEditor;
  const members = membersFor(source.key);
  const query = historySearch.value.trim().toLowerCase();
  const choices = [...variants.values()].filter(variant => variant.key !== source.key
    && !members?.some(member => historyKey(member) === variant.key)
    && variantLabel(variant).toLowerCase().includes(query));
  const placeholder = new Option(choices.length ? 'Choose a variant' : 'No matching variants', '');
  historyTarget.replaceChildren(placeholder, ...choices.map(variant => new Option(variantLabel(variant), variant.key)));
  if (choices.some(variant => variant.key === preferred)) historyTarget.value = preferred;
  updateHistoryLinkPreview();
}

function setHistorySource(source, preferred) {
  historyEditor.source = source;
  const members = membersFor(source.key) || [];
  document.querySelector('#history-link-members').hidden = !members.length;
  historyRemoveTarget.replaceChildren(...members.map(member => new Option(historyMemberLabel(member), historyKey(member))));
  historyRemoveTarget.value = source.key;
  historyStatus.textContent = '';
  historySearch.value = '';
  filterHistoryVariants(preferred);
}

function openHistoryLinks(source, trigger, preferred = '') {
  const choices = manualMergeGroups();
  const variants = new Map(choices.map(variant => [variant.key, variant]));
  const selected = source || choices[0];
  if (!selected) return;
  historyEditor = {source: selected, trigger, variants, tracker: activeTracker.id, saving: false};
  document.querySelector('#history-link-source-field').hidden = !!source;
  historySource.replaceChildren(...choices.map(variant => new Option(variantLabel(variant), variant.key)));
  historySource.value = selected.key;
  setHistorySource(selected, preferred);
  renderHistoryLinkSuggestions(source ? [] : choices);
  historyDialog.showModal();
  (source ? historySearch : historySource).focus();
}

async function changeHistoryLink(action) {
  const editor = historyEditor;
  const {source, variants, tracker} = editor;
  if (editor.saving) return;
  const link = action === 'link';
  const target = variants.get(historyTarget.value);
  const current = membersFor(source.key);
  const selected = link ? target && historyIdentity(target)
    : current?.find(member => historyKey(member) === historyRemoveTarget.value);
  if (!selected) return;
  editor.saving = true;
  for (const element of historyLinkForm.elements) element.disabled = true;
  historyStatus.textContent = link ? 'Linking purchase history…' : 'Unlinking variant…';
  try {
    const links = await request('/api/insights/history-links', {
      method: 'POST',
      body: JSON.stringify({
        action, source: historyIdentity(source), target: selected,
        members: link ? linkPreview(target) : current,
      }),
    });
    if (tracker !== activeTracker?.id) return;
    historyLinks = links;
    renderProductList();
    renderComingUp();
    if (activeProduct && !document.querySelector('#product-view').hidden) {
      const {key, allTime} = activeProduct;
      openProduct(key, true, allTime);
    }
    historyDialog.close();
  } catch (error) {
    historyStatus.textContent = error.message;
  } finally {
    editor.saving = false;
    for (const element of historyLinkForm.elements) element.disabled = false;
    updateHistoryLinkPreview();
  }
}

historySearch.addEventListener('input', () => filterHistoryVariants());
historySearch.addEventListener('keydown', event => {
  if (event.key === 'Enter') event.preventDefault();
});
historyTarget.addEventListener('change', updateHistoryLinkPreview);
historySource.addEventListener('change', () => setHistorySource(historyEditor.variants.get(historySource.value), ''));
historyOpen.addEventListener('click', () => openHistoryLinks(null, historyOpen, ''));

historyLinkForm.addEventListener('submit', event => {
  event.preventDefault();
  changeHistoryLink('link');
});
historyRemove.addEventListener('click', () => changeHistoryLink('unlink'));
document.querySelector('#close-history-links').addEventListener('click', () => historyDialog.close());
historyDialog.addEventListener('cancel', event => {
  if (historyEditor?.saving) event.preventDefault();
});
historyDialog.addEventListener('close', () => {
  if (historyEditor?.trigger.isConnected) historyEditor.trigger.focus({preventScroll: true});
  else document.querySelector('#product-search').focus({preventScroll: true});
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

function newestPurchase(variant) {
  return variant.observations.reduce((latest, item) =>
    item.purchased_at > latest.purchased_at ? item : latest
  );
}

function renderProductPrices(group) {
  document.querySelector('#product-unit').textContent = unitDescription(group.unit);
  let comparisonLink = document.querySelector('#open-price-comparison');
  if (!comparisonLink) {
    comparisonLink = document.createElement('button');
    comparisonLink.id = 'open-price-comparison';
    comparisonLink.className = 'plain-link';
    comparisonLink.textContent = 'Expected prices by branch →';
    document.querySelector('#product-view .review-heading').append(comparisonLink);
  }
  comparisonLink.onclick = () => { showView('prices'); openPriceComparison(group.name); };

  const observations = group.observations.filter(item => Number.isFinite(item.unit_cents));
  const prices = observations.map(item => item.unit_cents);
  const latest = observations.length ? newestPurchase({observations}) : null;
  const count = observations.length;
  document.querySelector('#product-metrics').replaceChildren(
    metric('Latest unit price', money(latest?.unit_cents), latest && (latest.purchased_at || 'Undated purchase')),
    metric('Lowest observed', money(count ? Math.min(...prices) : null), `${count} comparable purchase${count === 1 ? '' : 's'}`),
    metric('Stores', String(new Set(group.observations.map(item => item.merchant).filter(Boolean)).size), 'Same saved item and unit'),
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
  if (!stores.size) {
    storeTarget.append(emptyState('No unit prices.', 'Add a valid purchase quantity to compare prices.'));
    return;
  }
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
}

function renderProductPurchases(variants, linked) {
  const history = document.querySelector('#product-purchases');
  history.replaceChildren();
  const rows = variants.flatMap(variant => variant.observations.map(item => ({variant, item})));
  rows.sort((a, b) => (b.item.purchased_at || '').localeCompare(a.item.purchased_at || ''));
  document.querySelector('#product-purchase-count').textContent = `${rows.length} entries`;
  for (const {variant, item} of rows) {
    const row = document.createElement('button');
    row.className = 'product-row';
    row.type = 'button';
    const details = document.createElement('div');
    const store = document.createElement('strong');
    store.textContent = item.merchant || 'Unknown store';
    const date = document.createElement('small');
    date.textContent = `${item.purchased_at || 'Undated'} · ${item.quantity} ${item.unit}`;
    details.append(store);
    if (linked) {
      const name = document.createElement('small');
      name.textContent = variantLabel(variant);
      details.append(name);
    }
    details.append(date);
    const price = item.unit_cents == null ? `${money(item.price_cents)} line total`
      : `${money(item.unit_cents)} ${unitDescription(variant.unit)}`;
    row.append(details, label(price, 'product-range'));
    row.addEventListener('click', () => openReceipt(item.receipt_id, false, item.id));
    history.append(row);
  }
}

document.querySelector('#insights-period').addEventListener('change', loadInsights);
document.querySelector('#product-search').addEventListener('input', renderProductList);

export {
  allProductItems, loadInsights, openProduct, productGroups, purchases,
  renderProductList, saveInsightItems, setPurchases, unitDescription,
};
