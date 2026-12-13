import {emptyState, label, money, periodBounds, purchaseDate, totalsBy} from './app.js';
import {millisecondsPerDay} from './purchase-forecast.js';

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

export function renderSpendingChart(purchases) {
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
      ? purchase.items.filter(item => !item.excluded_from_spending).map(item => ({day, group: item.category || 'Uncategorized', cents: item.price_cents}))
      : [{day, group: purchase.merchant || 'Unknown store', cents: purchase.spending_cents}];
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
