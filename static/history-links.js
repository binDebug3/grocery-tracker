import {request} from './app.js';
import {manualMergeGroups} from './merge-review.js';
import {activeTracker} from './settings.js';
import {historyIdentity, historyKey} from './purchase-forecast.js';
import {unitDescription, variantLabel} from './product-history.js';

export function createHistoryLinks({getLinks, onLinksChanged}) {
  function membersFor(key) {
    return Object.values(getLinks()).find(members => members.some(member => historyKey(member) === key));
  }

  function renderHistoryLinkSuggestions(choices) {
    const section = document.querySelector('#history-link-suggestions');
    const container = section.querySelector('div');
    container.replaceChildren();
    const others = new Map();
    for (const variant of choices) {
      const name = variant.name.toLowerCase();
      if (!others.has(name)) others.set(name, []);
      others.get(name).push(variant);
    }
    for (const matches of others.values()) {
      const [source, ...rest] = matches;
      const members = membersFor(source.key);
      const target = rest.find(variant => !members?.some(member => historyKey(member) === variant.key));
      if (!target) continue;
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'plain-link';
      button.textContent = `${source.name} · ${unitDescription(source.unit)} / ${unitDescription(target.unit)}`;
      button.addEventListener('click', () => {
        historySource.value = source.key;
        setHistorySource(source, target.key);
        historySave.focus();
      });
      container.append(button);
    }
    section.hidden = !container.childElementCount;
  }

  const historyDialog = document.querySelector('#history-links');
  const historyLinkForm = historyDialog.querySelector('form');
  const historySearch = document.querySelector('#history-link-search');
  const historySource = document.querySelector('#history-link-source');
  const historyOpen = document.querySelector('#open-history-links');
  const historyTarget = document.querySelector('#history-link-target');
  const historyPreview = document.querySelector('#history-link-preview');
  const historySave = document.querySelector('#save-history-link');
  const historyRemove = document.querySelector('#remove-history-link');
  const historyRemoveTarget = document.querySelector('#history-unlink-target');
  const historyStatus = document.querySelector('#history-link-status');
  let historyEditor;

  function historyMemberLabel(member) {
    const {variants} = historyEditor;
    const variant = variants.get(historyKey(member)) || {name: member[0], unit: member[1]};
    return variantLabel(variant);
  }

  function linkPreview(target) {
    const {source} = historyEditor;
    return [
      ...(membersFor(source.key) || [historyIdentity(source)]),
      ...(membersFor(target.key) || [historyIdentity(target)]),
    ];
  }

  function updateHistoryLinkPreview() {
    const target = historyEditor.variants.get(historyTarget.value);
    historySave.disabled = !target;
    historyPreview.textContent = target
      ? `Link ${linkPreview(target).map(historyMemberLabel).join(', ')}. Their purchases will count together for predictions. Price histories stay separate for each variant.`
      : 'Linked variants count together for predictions. Each variant keeps its own price history.';
  }

  function filterHistoryVariants(preferred = historyTarget.value) {
    const {source, variants} = historyEditor;
    const members = membersFor(source.key);
    const query = historySearch.value.trim().toLowerCase();
    const choices = [...variants.values()].filter(variant => variant.key !== source.key
      && !members?.some(member => historyKey(member) === variant.key)
      && variantLabel(variant).toLowerCase().includes(query));
    const placeholder = new Option(choices.length ? 'Choose a variant' : 'No matching variants', '');
    historyTarget.replaceChildren(placeholder, ...choices.map(variant => new Option(variantLabel(variant), variant.key)));
    if (choices.some(variant => variant.key === preferred)) historyTarget.value = preferred;
    updateHistoryLinkPreview();
  }

  function setHistorySource(source, preferred) {
    historyEditor.source = source;
    const members = membersFor(source.key) || [];
    document.querySelector('#history-link-members').hidden = !members.length;
    historyRemoveTarget.replaceChildren(...members.map(member => new Option(historyMemberLabel(member), historyKey(member))));
    historyRemoveTarget.value = source.key;
    historyStatus.textContent = '';
    historySearch.value = '';
    filterHistoryVariants(preferred);
  }

  function openHistoryLinks(source, trigger, preferred = '') {
    const choices = manualMergeGroups();
    const variants = new Map(choices.map(variant => [variant.key, variant]));
    const selected = source || choices[0];
    if (!selected) return;
    historyEditor = {source: selected, trigger, variants, tracker: activeTracker.id, saving: false};
    document.querySelector('#history-link-source-field').hidden = !!source;
    historySource.replaceChildren(...choices.map(variant => new Option(variantLabel(variant), variant.key)));
    historySource.value = selected.key;
    setHistorySource(selected, preferred);
    renderHistoryLinkSuggestions(source ? [] : choices);
    historyDialog.showModal();
    (source ? historySearch : historySource).focus();
  }

  async function changeHistoryLink(action) {
    const editor = historyEditor;
    const {source, variants, tracker} = editor;
    if (editor.saving) return;
    const link = action === 'link';
    const target = variants.get(historyTarget.value);
    const current = membersFor(source.key);
    const selected = link ? target && historyIdentity(target)
      : current?.find(member => historyKey(member) === historyRemoveTarget.value);
    if (!selected) return;
    editor.saving = true;
    for (const element of historyLinkForm.elements) element.disabled = true;
    historyStatus.textContent = link ? 'Linking purchase history…' : 'Unlinking variant…';
    try {
      const links = await request('/api/insights/history-links', {
        method: 'POST',
        body: JSON.stringify({
          action, source: historyIdentity(source), target: selected,
          members: link ? linkPreview(target) : current,
        }),
      });
      if (tracker !== activeTracker?.id) return;
      onLinksChanged(links);
      historyDialog.close();
    } catch (error) {
      historyStatus.textContent = error.message;
    } finally {
      editor.saving = false;
      for (const element of historyLinkForm.elements) element.disabled = false;
      updateHistoryLinkPreview();
    }
  }

  historySearch.addEventListener('input', () => filterHistoryVariants());
  historySearch.addEventListener('keydown', event => {
    if (event.key === 'Enter') event.preventDefault();
  });
  historyTarget.addEventListener('change', updateHistoryLinkPreview);
  historySource.addEventListener('change', () => setHistorySource(historyEditor.variants.get(historySource.value), ''));
  historyOpen.addEventListener('click', () => openHistoryLinks(null, historyOpen, ''));

  historyLinkForm.addEventListener('submit', event => {
    event.preventDefault();
    changeHistoryLink('link');
  });
  historyRemove.addEventListener('click', () => changeHistoryLink('unlink'));
  document.querySelector('#close-history-links').addEventListener('click', () => historyDialog.close());
  historyDialog.addEventListener('cancel', event => {
    if (historyEditor?.saving) event.preventDefault();
  });
  historyDialog.addEventListener('close', () => {
    if (historyEditor?.trigger.isConnected) historyEditor.trigger.focus({preventScroll: true});
    else document.querySelector('#product-search').focus({preventScroll: true});
  });
  return {membersFor, openHistoryLinks};
}
