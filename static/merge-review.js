import {itemRows, label, request, views} from './app.js';
import {
  allProductItems, productGroups, purchases, renderProductList, saveInsightItems,
  unitDescription,
} from './insights.js';
import {previewAI} from './receipt-review.js';

const mergeDialog = document.querySelector('#merge-items');
const mergeForm = mergeDialog.querySelector('form');
const mergeSource = mergeForm.elements.source;
const mergeDestination = mergeForm.elements.destination;
const mergeMessage = document.querySelector('#merge-message');
let mergeGroups = [];
let suggestedMerge = false;
let mergeSaving = false;

function mergeNameDistance(left, right) {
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

function alphabeticalMergeOrder(left, right) {
  return left.name.localeCompare(right.name) || left.unit.localeCompare(right.unit);
}

function mergeDestinations(source) {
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

function mergePicker(field, choices, warning, onChange) {
  const picker = document.querySelector(`#merge-${field}-fields`);
  const input = mergeForm.elements[`${field}Search`];
  const selection = mergeForm.elements[field];
  const list = document.querySelector(`#merge-${field}-options`);
  const toggle = picker.querySelector('button');
  let options = [];
  let active = -1;

  function close() {
    list.hidden = true;
    input.setAttribute('aria-expanded', 'false');
    input.removeAttribute('aria-activedescendant');
    active = -1;
  }

  function select(group) {
    selection.value = group.key;
    input.value = group.name;
    close();
    onChange();
  }

  function show(query) {
    list.replaceChildren();
    active = -1;
    input.removeAttribute('aria-activedescendant');
    const normalized = query.trim().toLowerCase();
    options = choices().filter(group => group.name.toLowerCase().includes(normalized));
    for (const [index, group] of options.entries()) {
      const row = document.createElement('div');
      row.id = `merge-${field}-option-${index}`;
      row.setAttribute('role', 'option');
      row.setAttribute('aria-selected', String(group.key === selection.value));
      row.append(label(group.name), label(warning(group) || unitDescription(group.unit), 'merge-option-detail'));
      row.addEventListener('click', () => { input.focus(); select(group); });
      list.append(row);
    }
    if (!options.length) list.append(label('No matching items', 'merge-option-detail'));
    list.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  input.addEventListener('input', () => {
    selection.value = '';
    onChange();
    show(input.value);
  });
  toggle.addEventListener('click', () => {
    input.focus();
    if (list.hidden) show('');
    else close();
  });
  picker.addEventListener('focusout', event => {
    if (!picker.contains(event.relatedTarget)) close();
  });
  list.addEventListener('mousedown', event => event.preventDefault());
  input.addEventListener('keydown', event => {
    if (event.key === 'Escape' && !list.hidden) {
      event.preventDefault();
      event.stopPropagation();
      close();
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) show('');
      if (!options.length) return;
      const step = event.key === 'ArrowDown' ? 1 : -1;
      active = active === -1 && step < 0 ? options.length - 1 : (active + step + options.length) % options.length;
      const row = list.children[active];
      input.setAttribute('aria-activedescendant', row.id);
      for (const option of list.children) option.classList.toggle('active', option === row);
      row.scrollIntoView({block: 'nearest'});
    } else if (event.key === 'Enter' && !list.hidden) {
      event.preventDefault();
      if (active !== -1) select(options[active]);
    }
  });

  return {
    close,
    select,
    reset() { selection.value = ''; input.value = ''; close(); },
    enable(enabled) { input.disabled = !enabled; toggle.disabled = !enabled; },
  };
}

function manualMergeGroups() {
  const groups = new Map();
  for (const item of itemRows(purchases)) {
    const name = item.name.trim();
    const unit = item.comparison_unit;
    if (!name || !unit) continue;
    const key = `${name.toLowerCase()}|${unit}`;
    if (!groups.has(key)) groups.set(key, {key, name, unit});
  }
  return [...groups.values()].sort(alphabeticalMergeOrder);
}

function selectedMergeSource() {
  return mergeGroups.find(group => group.key === mergeSource.value);
}

function selectedMergeDestination() {
  return mergeGroups.find(group => group.key === mergeDestination.value);
}

function mergeUnitWarning(source, destination) {
  return source && destination && source.unit !== destination.unit
    ? `Different units · ${destination.unit} vs ${source.unit}`
    : '';
}

const mergeSubmit = mergeForm.querySelector('[type="submit"]');
function updateMergeSelection() {
  const source = selectedMergeSource();
  const destination = selectedMergeDestination();
  const warning = mergeUnitWarning(source, destination);
  mergeMessage.textContent = warning ? `${warning}. These items cannot be merged yet.` : '';
  mergeSubmit.disabled = mergeSaving || !destination || (!suggestedMerge && (!source || !!warning));
  destinationPicker.enable(suggestedMerge || !!source);
}

const sourcePicker = mergePicker('source', () => mergeGroups, () => '', () => {
  destinationPicker.reset();
  updateMergeSelection();
});
const destinationPicker = mergePicker(
  'destination',
  () => suggestedMerge ? mergeGroups : mergeDestinations(selectedMergeSource()),
  group => mergeUnitWarning(selectedMergeSource(), group),
  updateMergeSelection,
);

function openMergePicker(groups, suggested) {
  if (mergeSaving) return;
  suggestedMerge = suggested;
  mergeGroups = groups;
  sourcePicker.reset();
  destinationPicker.reset();
  document.querySelector('#merge-source-fields').hidden = suggested;
  const summary = document.querySelector('#merge-pair-summary');
  summary.hidden = !suggested;
  summary.textContent = suggested ? groups.map(group => group.name).join(' + ') : '';
  updateMergeSelection();
  if (suggested) destinationPicker.select(preferredMergeDestination(groups));
  mergeDialog.showModal();
}

function preferredMergeDestination(pair) {
  return [...pair].sort((left, right) =>
    allProductItems(right).length - allProductItems(left).length || alphabeticalMergeOrder(left, right)
  )[0];
}

async function saveMerge(source, destination, message) {
  if (mergeSaving) return false;
  mergeSaving = true;
  message.textContent = 'Merging…';
  message.hidden = false;
  renderMergeSuggestions();
  try {
    await saveInsightItems('name', [...allProductItems(source), ...allProductItems(destination)], destination.name);
  } catch (error) {
    message.textContent = error.message;
    return false;
  } finally {
    mergeSaving = false;
    renderMergeSuggestions();
  }
  message.textContent = '';
  renderProductList();
  return true;
}

document.querySelector('#open-merge').addEventListener('click', () => openMergePicker(manualMergeGroups(), false));
document.querySelector('#cancel-merge').addEventListener('click', () => mergeDialog.close());
document.querySelector('#close-merge-items').addEventListener('click', () => mergeDialog.close());
mergeDialog.addEventListener('close', () => {
  sourcePicker.close();
  destinationPicker.close();
  if (suggestedMerge && mergeSuggestionsDialog.open && !mergeSuggestionsDialog.contains(document.activeElement)) {
    focusMergeSuggestions();
  }
});
mergeForm.addEventListener('submit', async event => {
  event.preventDefault();
  const destination = mergeGroups.find(group => group.key === mergeDestination.value);
  const source = suggestedMerge
    ? mergeGroups.find(group => group !== destination)
    : mergeGroups.find(group => group.key === mergeSource.value);
  if (!source || !destination || source.key === destination.key || source.unit !== destination.unit) return;
  if (mergeSubmit.disabled) return;
  mergeSubmit.disabled = true;
  if (await saveMerge(source, destination, mergeMessage)) mergeDialog.close();
  mergeSubmit.disabled = false;
});

const mergeSuggestionsButton = document.querySelector('#open-merge-suggestions');
const mergeCheckStatus = document.querySelector('#merge-check-status');
const mergeSuggestionsDialog = document.querySelector('#merge-suggestions');
const mergeSuggestionList = document.querySelector('#merge-suggestion-list');
const mergeSuggestionStatus = document.querySelector('#merge-suggestion-status');
const dismissedMergePairs = new Set();
let mergeSuggestions = [];
let mergeRevision = null;
let mergeResultStatus = 'skipped';
let mergeChecking = false;
let mergeRefreshTimer;
let mergeRefreshVersion = 0;

function mergePairKey(suggestion) {
  return JSON.stringify([suggestion.unit, ...suggestion.items.map(name => name.toLowerCase()).sort()]);
}

function focusMergeSuggestions() {
  (mergeSuggestionList.querySelector('button:not(:disabled)') || document.querySelector('#close-merge-suggestions')).focus();
}

function renderMergeSuggestions() {
  const groups = new Map(productGroups(purchases).map(group => [group.key, group]));
  const visible = mergeSuggestions.flatMap(suggestion => {
    if (dismissedMergePairs.has(mergePairKey(suggestion))) return [];
    const pair = suggestion.items.map(name => groups.get(`${name.toLowerCase()}|${suggestion.unit}`));
    return pair.every(Boolean) ? [{suggestion, pair}] : [];
  });
  const failed = !mergeChecking && mergeResultStatus === 'unavailable';
  const hasMatches = !mergeChecking && mergeResultStatus === 'checked' && visible.length > 0;
  mergeSuggestionsButton.hidden = !failed && !hasMatches;
  mergeSuggestionsButton.textContent = failed ? 'Retry merge check' : `View possible merges (${visible.length})`;
  mergeCheckStatus.textContent = mergeChecking ? 'Checking for possible merges…'
    : failed ? 'Could not check for possible merges.'
    : mergeResultStatus === 'checked' && !hasMatches ? 'No possible merges found.'
    : '';
  mergeSuggestionList.replaceChildren();
  if (!visible.length) mergeSuggestionList.append(label('No possible merges to review.'));
  for (const {suggestion, pair} of visible) {
    const row = document.createElement('li');
    const title = document.createElement('strong');
    title.textContent = pair.map(group => group.name).join(' / ');
    const destination = preferredMergeDestination(pair);
    const detail = label(`${unitDescription(suggestion.unit)} · ${suggestion.reason}`, 'fine-print');
    const keep = label(`Keep ${destination.name}`, 'fine-print');
    const actions = document.createElement('div');
    actions.className = 'merge-actions';
    const accept = document.createElement('button');
    accept.type = 'button'; accept.className = 'primary-button'; accept.textContent = 'Accept';
    accept.disabled = mergeSaving;
    accept.addEventListener('click', async () => {
      await saveMerge(pair.find(group => group !== destination), destination, mergeSuggestionStatus);
      if (!mergeSuggestionStatus.textContent) mergeSuggestionStatus.hidden = true;
      if (mergeSuggestionsDialog.open && !mergeDialog.open) focusMergeSuggestions();
    });
    const review = document.createElement('button');
    review.type = 'button'; review.className = 'secondary-button'; review.textContent = 'Review';
    review.disabled = mergeSaving;
    review.addEventListener('click', () => openMergePicker(pair, true));
    const dismiss = document.createElement('button');
    dismiss.type = 'button'; dismiss.className = 'secondary-button'; dismiss.textContent = 'Dismiss';
    dismiss.disabled = mergeSaving;
    dismiss.addEventListener('click', () => {
      dismissedMergePairs.add(mergePairKey(suggestion));
      renderMergeSuggestions();
      focusMergeSuggestions();
    });
    actions.append(accept, review, dismiss);
    row.append(title, detail, keep, actions);
    mergeSuggestionList.append(row);
  }
}

async function refreshMergeSuggestions(version) {
  const active = () => !views.insights.hidden && version === mergeRefreshVersion;
  if (!active()) return;
  const path = '/api/insights/merge-suggestions';
  try {
    let result = await request(path, {method: 'POST', body: JSON.stringify({known: mergeRevision})});
    if (!active() || result.status === 'unchanged') return;
    while (result.status === 'preview' && active()) {
      if (!await previewAI(result)) {
        if (active()) {
          mergeRevision = result.approval;
          mergeSuggestions = [];
          mergeResultStatus = 'skipped';
        }
        return;
      }
      if (!active()) return;
      result = await request(path, {method: 'POST', body: JSON.stringify({approval: result.approval})});
    }
    if (!active()) return;
    mergeRevision = result.revision || null;
    mergeResultStatus = result.status;
    mergeSuggestions = result.suggestions || [];
  } catch (_) {
    if (!active()) return;
    mergeRevision = null;
    mergeSuggestions = [];
    mergeResultStatus = 'unavailable';
  } finally {
    if (active()) {
      mergeChecking = false;
      renderMergeSuggestions();
    }
  }
}

function scheduleMergeSuggestions() {
  if (views.insights.hidden) return;
  clearTimeout(mergeRefreshTimer);
  const version = ++mergeRefreshVersion;
  mergeChecking = true;
  renderMergeSuggestions();
  mergeRefreshTimer = setTimeout(() => refreshMergeSuggestions(version), 250);
}

mergeSuggestionsButton.addEventListener('click', () => {
  if (mergeResultStatus === 'unavailable') scheduleMergeSuggestions();
  else mergeSuggestionsDialog.showModal();
});
document.querySelector('#close-merge-suggestions').addEventListener('click', () => mergeSuggestionsDialog.close());
for (const dialog of [mergeDialog, mergeSuggestionsDialog]) {
  dialog.addEventListener('click', event => {
    if (event.target === dialog) dialog.close();
  });
}

function cancelMergeRefresh() {
  clearTimeout(mergeRefreshTimer);
  mergeRefreshVersion += 1;
}

function resetMergeSuggestions(clear = false) {
  mergeRevision = null;
  if (clear) mergeSuggestions = [];
}

export {cancelMergeRefresh, manualMergeGroups, resetMergeSuggestions, scheduleMergeSuggestions};
