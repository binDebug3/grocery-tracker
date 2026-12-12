import {request, money, inPeriod} from './app.js';
import {openReceipt} from './receipt-review.js';

import {normalize, priceObservation, previousPurchases, expectedPrice, matchesProduct} from './price-comparison.js';
let source = [];
const root = document.createElement('section');
root.className = 'surface';
root.hidden = true;
document.querySelector('#prices-view').append(root);
root.hidden = false;
function node(tag, text, className = '') { const element = document.createElement(tag); element.textContent = text; element.className = className; return element; }
function action(text, callback) { const button = node('button', text, 'plain-link'); button.onclick = callback; return button; }
function observations() {
  return source.flatMap(receipt => receipt.items.map(item => priceObservation(receipt, item)));
}
const baseline = expectedPrice;
function edit(item) {
  root.replaceChildren(action('← Back to price changes', render), node('h2', `Comparison details · ${item.name}`), node('p', 'Correct the product or quantity when needed. County is optional.'));
  const form = document.createElement('form'); const fields = {};
  for (const [key, title, value] of [['variant', 'Product variant (brand, grade and package size)', item.details.variant || item.item_code || item.raw_name], ['quantity', 'Comparable quantity', item.details.quantity || item.comparison_quantity || ''], ['unit', 'Unit (lb, oz, gallon, dozen, each)', item.details.unit || item.comparison_unit], ['county', 'County', item.details.county || '']]) {
    const label = node('label', title); const input = document.createElement('input'); input.value = value; input.required = key !== 'county';
    if (key === 'quantity') { input.type = 'number'; input.min = '0.0001'; input.step = 'any'; }
    label.append(input); form.append(label); fields[key] = input;
  }
  const confirm = document.createElement('input'); confirm.type = 'checkbox'; confirm.required = true;
  const label = node('label', 'Quantity, variant and price are comparable, including recorded discounts'); label.prepend(confirm); form.append(label);
  const save = node('button', 'Save details'); save.type = 'submit'; form.append(save); const status = node('p', ''); form.append(status);
  form.onsubmit = async event => {
    event.preventDefault(); save.disabled = true;
    try {
      const details = Object.fromEntries(Object.entries(fields).map(([key, input]) => [key, input.value.trim()])); details.confirmed = true;
      await request('/api/insights/price-details', {method: 'PUT', body: JSON.stringify({item_id: item.id, details})});
      item.price_details = details;
      for (const receipt of source) for (const saved of receipt.items) if (saved.id === item.id) saved.price_details = details;
      render();
    } catch (error) { status.textContent = error.message; save.disabled = false; }
  };
  root.append(form, action('Open receipt to correct branch address or price', () => openReceipt(item.receipt.id)));
}
function detail(item, all) {
  root.replaceChildren(action('← Back to price changes', render), node('h2', item.name), node('p', `${item.matchBasis} · ${item.unit}`), action('Edit comparison details', () => edit(item)));
  const peers = all.filter(other => other.comparable && other.branch === item.branch && matchesProduct(other, item) && other.date === item.date && other.receipt.id !== item.receipt.id && other.price !== item.price);
  if (peers.length) root.append(node('p', 'Another receipt on this date records a different price. Open the receipts below to compare.', 'fine-print'));
  const history = all.filter(other => matchesProduct(other, item) && other.comparable);
  const groups = new Map();
  for (const other of history) { if (!groups.has(other.branch)) groups.set(other.branch, []); groups.get(other.branch).push(other); }
  for (const items of groups.values()) {
    items.sort((a, b) => b.date.localeCompare(a.date)); const latest = items[0]; const previous = previousPurchases(latest, all)[0]; const expected = baseline(latest, all); const fallback = expected ? null : baseline(latest, all, true);
    root.append(node('h3', `${latest.receipt.merchant} · ${latest.receipt.street} · ${latest.county || 'County unknown'}`));
    root.append(node('p', `Latest ${money(latest.price)} / ${latest.unit} · ${expected ? `Expected ${money(expected.price)} from ${expected.count} prior dates` : fallback ? `Other branches in this county ${money(fallback.price)}` : previous ? `Last paid ${money(previous.price)} on ${previous.date}` : 'First comparable purchase at this branch'}`));
    const chart = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    chart.setAttribute('viewBox', '0 0 650 180'); chart.setAttribute('role', 'img');
    chart.setAttribute('aria-label', 'Paid prices over purchase dates. Exact values are listed below.');
    chart.style.cssText = 'width:100%;height:180px';
    const chronological = [...items].reverse();
    const maximum = Math.max(...items.map(value => value.price), expected?.price || 0, 1);
    const svgNode = (tag, attributes) => { const element = document.createElementNS('http://www.w3.org/2000/svg', tag); for (const [key, value] of Object.entries(attributes)) element.setAttribute(key, value); return element; };
    const points = chronological.map((value, index) => [30 + index * 590 / Math.max(chronological.length - 1, 1), 140 - value.price / maximum * 110]);
    chart.append(svgNode('polyline', {points: points.map(point => point.join(',')).join(' '), fill: 'none', stroke: '#719a55', 'stroke-width': '2'}));
    if (expected) chart.append(svgNode('line', {x1: '30', x2: '620', y1: 140 - expected.price / maximum * 110, y2: 140 - expected.price / maximum * 110, stroke: '#8c9c7f', 'stroke-dasharray': '5 5'}));
    points.forEach(([x, y], index) => { chart.append(svgNode('circle', {cx: x, cy: y, r: '4', fill: '#719a55'})); const label = svgNode('text', {x, y: '170', fill: 'currentColor', 'font-size': '11', 'text-anchor': 'middle'}); label.textContent = chronological[index].date; if (index === 0 || index === points.length - 1) chart.append(label); });
    root.append(chart, node('p', expected ? 'Dots show paid prices. The dashed line shows the expectation for the latest purchase.' : 'Dots show paid prices. An expected price needs 3 prior purchase dates.', 'fine-print'));
    for (const purchase of items) root.append(action(`${purchase.date} · ${money(purchase.price)} / ${purchase.unit} · Open receipt`, () => openReceipt(purchase.receipt.id)));
  }
}
let countyFilter = ''; let branchFilter = ''; let searchText = '';
let requestedItem = null;
function comparisonImpact(row, all) {
  const reference = row.expected?.price ?? previousPurchases(row.item, all)[0]?.price ?? row.item.price;
  return Math.abs((row.item.price - reference) * row.item.quantity) || 0;
}
function render() {
  const all = observations(); const selected = all.filter(item => inPeriod(item.receipt, document.querySelector('#insights-period').value));
  root.replaceChildren(node('h2', 'Price changes'));
  const toolbar = node('div', '', 'toolbar');
  const periodLabel = node('label', 'Time period'); const periodSelect = document.createElement('select');
  for (const option of document.querySelector('#insights-period').options) periodSelect.append(option.cloneNode(true));
  periodSelect.value = document.querySelector('#insights-period').value;
  periodSelect.onchange = () => { document.querySelector('#insights-period').value = periodSelect.value; render(); }; periodLabel.append(periodSelect); toolbar.append(periodLabel);
  const filters = document.createElement('details'); filters.append(node('summary', 'Filters'));
  for (const [key, title, value] of [['county', 'County', countyFilter], ['branch', 'Branch', branchFilter]]) {
    const label = node('label', title); const select = document.createElement('select');
    select.append(new Option(`All ${title.toLowerCase()}s`, ''));
    const options = [...new Set(all.map(item => key === 'county' ? item.county : item.branch))].filter(Boolean).sort();
    for (const option of options) select.append(new Option(option.replaceAll('|', ' · '), option));
    select.value = value; select.onchange = () => { if (key === 'county') countyFilter = select.value; else branchFilter = select.value; render(); }; label.append(select); filters.append(label);
  }
  const searchLabel = node('label', 'Find an item'); const search = document.createElement('input'); search.type = 'search'; search.value = searchText; search.placeholder = 'Eggs, milk, bread…';
  search.oninput = () => { const position = search.selectionStart; searchText = search.value; render(); const input = root.querySelector('input[type=search]'); input.focus(); input.setSelectionRange(position, position); }; searchLabel.append(search);
  toolbar.append(searchLabel, filters); root.append(toolbar);
  const usable = selected.filter(item => item.comparable);
  const expectedCount = usable.filter(item => baseline(item, all)).length;
  const priorCount = usable.filter(item => !baseline(item, all) && previousPurchases(item, all).length).length;
  root.append(node('p', `${usable.length} of ${selected.length} purchases have usable product, quantity and branch details. ${expectedCount} have an expected price; ${priorCount} have earlier prices to compare.`, 'fine-print'));
  const missing = selected.filter(item => !item.comparable);
  if (missing.length) root.append(action(`${missing.length} purchases need details`, () => {
    root.replaceChildren(action('← Back to price changes', render), node('h2', 'Complete purchase details'));
    for (const item of selected.filter(item => !item.comparable)) root.append(action(`${item.name} · ${item.date} · ${item.reasons.join(' · ')}`, () => edit(item)));
  }));
  const table = document.createElement('table'); table.className = 'price-change-table';
  const header = document.createElement('tr'); for (const title of ['Item / branch', 'Earlier → paid', 'Change', 'Purchase impact']) header.append(node('th', title)); table.append(header);
  const ranked = selected.filter(item => normalize(item.name).includes(normalize(searchText)) && (!countyFilter || item.county === countyFilter) && (!branchFilter || item.branch === branchFilter)).map(item => ({item, expected: item.comparable ? baseline(item, all) : null})).sort((a, b) => comparisonImpact(b, all) - comparisonImpact(a, all));
  for (const {item, expected} of ranked) {
    const row = document.createElement('tr'); const name = document.createElement('td'); name.append(action(item.name, () => item.comparable ? detail(item, all) : edit(item)), node('small', `${item.receipt.merchant} · ${item.receipt.street || 'Branch unknown'} · ${item.date}`));
    const fallback = !expected && item.comparable ? baseline(item, all, true) : null;
    const prior = item.comparable ? previousPurchases(item, all)[0] : null;
    const reference = expected?.price ?? prior?.price;
    const prices = node('td', reference !== undefined ? `${money(reference)} → ${money(item.price)}` : money(item.comparable ? item.price : item.price_cents));
    prices.append(node('small', item.comparable ? `per ${item.unit}` : 'Purchase total'));
    if (expected) prices.append(node('small', `Expected · ${expected.count} prior purchase dates`));
    else if (prior) prices.append(node('small', `Last paid ${prior.date} · ${item.matchBasis}`));
    else prices.append(node('small', fallback ? `${money(fallback.price)} at other branches in county` : item.comparable ? 'First comparable purchase at this branch' : item.reasons.join(' · ')));
    const percent = reference > 0 ? `${item.price >= reference ? '+' : ''}${Math.round((item.price / reference - 1) * 100)}%` : '—';
    const delta = reference !== undefined ? (item.price - reference) * item.quantity : null;
    const impact = node('td', delta === null ? '—' : `${delta >= 0 ? '+' : '−'}${money(Math.abs(delta))}`);
    impact.className = delta > 0 ? 'price-increase' : delta < 0 ? 'price-decrease' : '';
    row.append(name, prices, node('td', percent), impact); table.append(row);
  }
  if (!ranked.length) root.append(node('p', 'No purchases match this period and these filters.'));
  root.append(table);
}
export function updatePriceChanges(purchases) { source = purchases; render(); if (requestedItem) { const name = requestedItem; requestedItem = null; openPriceComparison(name); } }

export function openPriceComparison(name) {
  requestedItem = name;

  const all = observations();
  const item = all.find(value => normalize(value.name) === normalize(name));
  if (item) { if (item.comparable) detail(item, all); else edit(item); }
}
