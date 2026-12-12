export function mergeNameDistance(left, right) {
  const normalize = name => name.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
  left = normalize(left);
  right = normalize(right);
  let previous = Array.from({length: right.length + 1}, (_, index) => index);
  for (let row = 1; row <= left.length; row++) {
    const current = [row];
    for (let column = 1; column <= right.length; column++) {
      current.push(Math.min(
        previous[column] + 1, current[column - 1] + 1,
        previous[column - 1] + Number(left[row - 1] !== right[column - 1]),
      ));
    }
    previous = current;
  }
  return previous[right.length] / Math.max(1, left.length, right.length);
}

export function alphabeticalMergeOrder(left, right) {
  return left.name.localeCompare(right.name) || left.unit.localeCompare(right.unit);
}

export function mergeDestinations(source, mergeGroups) {
  if (!source) return [];
  const candidates = mergeGroups.filter(group => group.key !== source.key);
  return candidates
    .map(group => ({group, distance: mergeNameDistance(source.name, group.name)}))
    .sort((left, right) =>
      Number(right.group.unit === source.unit) - Number(left.group.unit === source.unit)
      || left.distance - right.distance || alphabeticalMergeOrder(left.group, right.group)
    )
    .map(({group}) => group);
}

export function mergeUnitWarning(source, destination) {
  return source && destination && source.unit !== destination.unit
    ? `Different units · ${destination.unit} vs ${source.unit}`
    : '';
}
