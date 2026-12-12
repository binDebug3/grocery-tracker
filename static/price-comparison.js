// Use receipt evidence for existing purchases and explicit corrections when saved.
export function normalize(value) {
  return String(value || '').trim().toLowerCase().replace(/\s+/g, ' ');
}

export function priceObservation(receipt, item) {
  const details = item.price_details || {};
  let quantity = Number(details.quantity ?? item.comparison_quantity);
  let unit = normalize(details.unit || item.comparison_unit);
  const weights = {oz: 1 / 16, kg: 2.2046226218, g: 0.0022046226218, lb: 1};
  if (weights[unit]) {
    quantity *= weights[unit];
    unit = 'lb';
  }
  const merchant = normalize(receipt.merchant);
  const code = normalize(item.item_code);
  const printed = normalize(item.raw_name);
  const variant = details.variant
    ? `confirmed:${normalize(details.variant)}`
    : code ? `code:${code}` : printed ? `printed:${printed}` : '';
  const branch = [receipt.merchant, receipt.street, receipt.city, receipt.state]
    .map(normalize).join('|');
  const reasons = [];
  if (!merchant || !receipt.street) reasons.push('Branch address needed');
  if (!variant) reasons.push('Product identity needed');
  if (!details.confirmed && unit === 'each'
    && ['fruit', 'vegetables', 'meat'].includes(normalize(item.category))) {
    reasons.push('Weight or package size needed');
  }
  if (!unit || !Number.isFinite(quantity) || quantity <= 0) reasons.push('Quantity or unit needed');
  if (!Number.isInteger(item.price_cents) || item.price_cents < 0) reasons.push('Price needed');
  return {
    ...item, receipt, details, quantity, unit, variant, branch, merchant,
    county: normalize(details.county), date: (receipt.purchased_at || '').slice(0, 10),
    price: item.price_cents / quantity, comparable: reasons.length === 0, reasons,
    matchBasis: details.variant ? 'Confirmed variant' : code ? 'Same store item code' : 'Same printed item',
  };
}

export function matchesProduct(left, right) {
  return left.merchant === right.merchant && left.variant === right.variant && left.unit === right.unit;
}

export function previousPurchases(item, all, county = false) {
  const end = Date.parse(item.date);
  if (!item.comparable || !Number.isFinite(end)) return [];
  const start = end - 90 * 86400000;
  return all.filter(previous => {
    const date = Date.parse(previous.date);
    const location = county
      ? item.county && previous.county === item.county
        && normalize(previous.receipt.state) === normalize(item.receipt.state)
        && previous.branch !== item.branch
      : previous.branch === item.branch;
    return previous.comparable && location && matchesProduct(previous, item)
      && date < end && date >= start && Number.isFinite(date);
  }).sort((left, right) => right.date.localeCompare(left.date));
}

export function expectedPrice(item, all, county = false) {
  const days = new Map();
  for (const previous of previousPurchases(item, all, county)) {
    if (!days.has(previous.date)) days.set(previous.date, []);
    days.get(previous.date).push(previous.price);
  }
  const daily = [...days.values()].map(median);
  return daily.length >= 3 ? {price: median(daily), count: daily.length} : null;
}

function median(values) {
  const sorted = [...values].sort((left, right) => left - right);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}
