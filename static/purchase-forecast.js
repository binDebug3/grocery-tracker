export const millisecondsPerDay = 86_400_000;

function median(values) {
  const sorted = [...values].sort((left, right) => left - right);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

export function purchaseForecasts(groups, today) {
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

export function historyIdentity(variant) {
  return [variant.name.trim().toLowerCase(), variant.unit];
}

export function historyKey([name, unit]) {
  return `${name}|${unit}`;
}

export function linkedPurchaseGroups(variants, links) {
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

export function forecastDayRange(start, end) {
  if (start === end) return `${end} ${end === 1 ? 'day' : 'days'}`;
  return `${start}–${end} days`;
}
