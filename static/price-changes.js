import {request, money, inPeriod} from './app.js';
import {openReceipt} from './receipt-review.js';

const normalize = value => String(value || '').trim().toLowerCase().replace(/\s+/g, ' ');
const median = values => { const sorted = [...values].sort((a, b) => a - b); const middle = Math.floor(sorted.length / 2); return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2; };
let source = [];
const root = document.createElement('section');
root.className = 'surface';
root.hidden = true;
const spending = [...document.querySelector('#insights-view').children];
const tabs = document.createElement('nav');
tabs.className = 'price-tabs';
const spendButton = document.createElement('button'); spendButton.textContent = 'Spending';
const priceButton = document.createElement('button'); priceButton.textContent = 'Price changes';
tabs.append(spendButton, priceButton);
document.querySelector('#insights-view').prepend(tabs);
document.querySelector('#insights-view').append(root);
function switchTab(prices) {
  for (const element of spending) {
    if (element.querySelector('#insights-period')) continue;
    element.hidden = prices;
    element.style.display = prices ? 'none' : '';
  }
  root.hidden = !prices;
  spendButton.classList.toggle('active', !prices);
  priceButton.classList.toggle('active', prices);
}
spendButton.onclick = () => switchTab(false);
priceButton.onclick = () => switchTab(true);
switchTab(false);
function node(tag, text, className = '') { const element = document.createElement(tag); element.textContent = text; element.className = className; return element; }
function action(text, callback) { const button = node('button', text, 'plain-link'); button.onclick = callback; return button; }
function observations() {
  return source.flatMap(receipt => receipt.items.map(item => {
    const details = item.price_details || {};
    let quantity = Number(details.quantity || item.comparison_quantity);
    let unit = normalize(details.unit || item.comparison_unit);
    const weights = {oz: 1 / 16, kg: 2.2046226218, g: 0.0022046226218, lb: 1};
    if (weights[unit]) { quantity *= weights[unit]; unit = 'lb'; }
    const variant = normalize(details.variant || item.item_code);
    const branch = [receipt.merchant, receipt.street, receipt.city, receipt.state].map(normalize).join('|');
    return {...item, receipt, details, quantity, unit, variant, branch,
      county: normalize(details.county), date: receipt.purchased_at.slice(0, 10),
      price: item.price_cents / quantity,
      comparable: !!variant && !!receipt.street && !!details.confirmed && quantity > 0 && Number.isFinite(quantity)};
  }));
}
function baseline(item, all, county = false) {
  const end = Date.parse(item.date); if (!Number.isFinite(end)) return null; const start = end - 90 * 86400000;
  const days = new Map();
  for (const previous of all) {
    const date = Date.parse(previous.date);
    const location = county ? item.county && previous.county === item.county && normalize(previous.receipt.state) === normalize(item.receipt.state) && normalize(previous.receipt.merchant) === normalize(item.receipt.merchant) && previous.branch !== item.branch : previous.branch === item.branch;
    if (!previous.comparable || !location || normalize(previous.receipt.merchant) !== normalize(item.receipt.merchant) || previous.name.trim().toLowerCase() !== item.name.trim().toLowerCase() || previous.variant !== item.variant || previous.unit !== item.unit || date >= end || date < start || !Number.isFinite(date)) continue;
    if (!days.has(previous.date)) days.set(previous.date, []);
    days.get(previous.date).push(previous.price);
  }
  const daily = [...days.values()].map(median);
  return daily.length >= 3 ? {price: median(daily), count: daily.length} : null;
}
function edit(item) {
  root.replaceChildren(action('← Back to price changes', render), node('h2', `Comparison details · ${item.name}`), node('p', 'Confirm a product variant, quantity and branch county to compare purchases.'));
  const form = document.createElement('form'); const fields = {};
  for (const [key, title, value] of [['variant', 'Product variant (brand, grade and package size)', item.details.variant || item.item_code], ['quantity', 'Comparable quantity', item.details.quantity || item.comparison_quantity || ''], ['unit', 'Unit (lb, oz, gallon, dozen, each)', item.details.unit || item.comparison_unit], ['county', 'County', item.details.county || '']]) {
    const label = node('label', title); const input = document.createElement('input'); input.value = value; input.required = true;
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
  root.replaceChildren(action('← Back to price changes', render), node('h2', item.name), node('p', `${item.variant} · ${item.unit}`), action('Edit comparison details', () => edit(item))); 
  const history = all.filter(other => other.variant === item.variant && other.unit === item.unit && other.comparable);
  const groups = new Map();
  for (const other of history) { if (!groups.has(other.branch)) groups.set(other.branch, []); groups.get(other.branch).push(other); }
  for (const items of groups.values()) {
    items.sort((a, b) => b.date.localeCompare(a.date)); const latest = items[0]; const expected = baseline(latest, all); const fallback = expected ? null : baseline(latest, all, true);
    root.append(node('h3', `${latest.receipt.merchant} · ${latest.receipt.street} · ${latest.county || 'County unknown'}`));
    root.append(node('p', `Latest ${money(latest.price)} / ${latest.unit} · ${expected ? `Expected ${money(expected.price)} from ${expected.count} prior dates` : fallback ? `Other branches in this county ${money(fallback.price)}` : 'More prior purchase dates needed'}`));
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
    root.append(chart, node('p', 'Dots show paid prices. The dashed line shows the expectation for the latest purchase.', 'fine-print'));
    for (const purchase of items) root.append(action(`${purchase.date} · ${money(purchase.price)} / ${purchase.unit} · Open receipt`, () => openReceipt(purchase.receipt.id)));
  }
}
let countyFilter = ''; let branchFilter = '';
function render() {
  const all = observations(); const selected = all.filter(item => inPeriod(item.receipt, document.querySelector('#insights-period').value));
  root.replaceChildren(node('h2', 'Price changes'));
  const toolbar = node('div', '', 'toolbar');
  const filters = document.createElement('details'); filters.append(node('summary', 'Filters'));
  for (const [key, title, value] of [['county', 'County', countyFilter], ['branch', 'Branch', branchFilter]]) {
    const label = node('label', title); const select = document.createElement('select');
    select.append(new Option(`All ${title.toLowerCase()}s`, ''));
    const options = [...new Set(all.map(item => key === 'county' ? item.county : item.branch))].filter(Boolean).sort();
    for (const option of options) select.append(new Option(option.replaceAll('|', ' · '), option));
    select.value = value; select.onchange = () => { if (key === 'county') countyFilter = select.value; else branchFilter = select.value; render(); }; label.append(select); filters.append(label);
  }
  toolbar.append(filters); root.append(toolbar);
  const usable = selected.filter(item => item.comparable && baseline(item, all));
  root.append(node('p', `${usable.length} of ${selected.length} purchases have enough comparable branch history.`, 'fine-print'));
  root.append(action(`${selected.filter(item => !item.comparable).length} purchases need details`, () => {
    root.replaceChildren(action('← Back to price changes', render), node('h2', 'Complete purchase details'));
    for (const item of selected.filter(item => !item.comparable)) root.append(action(`${item.name} · ${item.date} · ${money(item.price_cents)}`, () => edit(item)));
  }));
  const table = document.createElement('table'); table.className = 'price-change-table';
  const header = document.createElement('tr'); for (const title of ['Item / purchase', 'Expected', 'Paid', 'Purchase impact']) header.append(node('th', title)); table.append(header);
  const ranked = selected.filter(item => (!countyFilter || item.county === countyFilter) && (!branchFilter || item.branch === branchFilter)).map(item => ({item, expected: item.comparable ? baseline(item, all) : null})).sort((a, b) => Math.abs((b.item.price - (b.expected?.price ?? b.item.price)) * b.item.quantity) - Math.abs((a.item.price - (a.expected?.price ?? a.item.price)) * a.item.quantity));
  for (const {item, expected} of ranked) {
    const row = document.createElement('tr'); const name = document.createElement('td'); name.append(action(item.name, () => item.comparable ? detail(item, all) : edit(item)), node('small', `${item.receipt.merchant} · ${item.receipt.street || 'Branch unknown'} · ${item.date}`));
    const peers = item.comparable ? all.filter(other => other.comparable && other.branch === item.branch && other.variant === item.variant && other.unit === item.unit && other.date === item.date && other.receipt.id !== item.receipt.id && other.price !== item.price) : [];
    if (peers.length) name.append(action('Different price on the same day →', () => {
      root.replaceChildren(action('← Back to price changes', render), node('h2', item.name), node('p', 'Recorded prices differ. The cause is unknown.'));
      for (const purchase of [item, ...peers]) root.append(action(`${purchase.receipt.purchased_at} · ${money(purchase.price)} / ${purchase.unit} · Open receipt`, () => openReceipt(purchase.receipt.id)));
    }));
    const fallback = !expected && item.comparable ? baseline(item, all, true) : null;
    row.append(name, node('td', expected ? `${money(expected.price)} / ${item.unit}` : fallback ? `${money(fallback.price)} · Other branches in county` : 'More details or history needed'), node('td', item.comparable ? `${money(item.price)} / ${item.unit}` : money(item.price_cents)));
    const delta = expected ? (item.price - expected.price) * item.quantity : null;
    row.append(node('td', delta === null ? '—' : `${delta >= 0 ? '+' : '−'}${money(Math.abs(delta))} (${expected.price > 0 ? Math.round((item.price / expected.price - 1) * 100) + '%' : 'previously free'})`)); table.append(row);
  }
  if (!ranked.length) root.append(node('p', 'No purchases match this period and these filters.'));
  root.append(table);
}
export function updatePriceChanges(purchases) { source = purchases; render(); }

export function openPriceComparison(name) {
  switchTab(true);
  const all = observations();
  const item = all.find(value => normalize(value.name) === normalize(name));
  if (item) { if (item.comparable) detail(item, all); else edit(item); }
}
