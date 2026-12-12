import {emptyState, label, metric, money, showView} from './app.js';
import {openPriceComparison} from './price-changes.js';
import {openReceipt} from './receipt-review.js';

export function unitDescription(unit) {
  return unit.toLowerCase() === 'each' ? 'each' : `per ${unit}`;
}

export function variantLabel(variant) {
  return `${variant.name} · ${unitDescription(variant.unit)}`;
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

export function newestPurchase(variant) {
  return variant.observations.reduce((latest, item) =>
    item.purchased_at > latest.purchased_at ? item : latest
  );
}

export function renderProductPrices(group) {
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

export function renderProductPurchases(variants, linked) {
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
