export function purchaseDate(purchase) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(purchase.purchased_at || '')) return null;
  const date = new Date(`${purchase.purchased_at}T12:00:00`);
  return Number.isNaN(date.getTime()) ? null : date;
}

export function homePeriodPurchases(source, period, today = new Date()) {
  if (period === 'all') return source;
  const cutoff = new Date(today.getFullYear(), today.getMonth(), period === 'month' ? 1 : today.getDate() - 27);
  const end = new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  return source.filter(purchase => {
    const date = purchaseDate(purchase);
    return date && date >= cutoff && date < end;
  });
}

export function periodBounds(period, today = new Date()) {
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

export function inPeriod(purchase, period) {
  if (period === 'all') return true;
  const date = purchaseDate(purchase);
  const {start, end} = periodBounds(period);
  return date && date >= start && date < end;
}
