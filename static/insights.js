import {openPriceComparison, updatePriceChanges} from './price-changes.js';
import {
  categories, emptyState, inPeriod, itemRows, label, loadCategories, metric, money, periodBounds, purchaseDate,
  renderBars, request, showView, totalsBy,
} from './app.js';
import {manualMergeGroups, scheduleMergeSuggestions} from './merge-review.js';
import {openReceipt} from './receipt-review.js';

let purchases = [];

function setPurchases(value) { purchases = value; }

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
    updatePriceChanges(purchases);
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
  let comparisonLink = document.querySelector('#open-price-comparison');
  if (!comparisonLink) {
    comparisonLink = document.createElement('button');
    comparisonLink.id = 'open-price-comparison';
    comparisonLink.className = 'plain-link';
    comparisonLink.textContent = 'Expected prices by branch →';
    document.querySelector('#product-view .review-heading').append(comparisonLink);
  }
  comparisonLink.onclick = () => { showView('insights'); openPriceComparison(group.name); };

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

document.querySelector('#insights-period').addEventListener('change', loadInsights);
document.querySelector('#product-search').addEventListener('input', renderProductList);

export {
  allProductItems, loadInsights, openProduct, productGroups, purchases,
  renderProductList, saveInsightItems, setPurchases, unitDescription,
};
