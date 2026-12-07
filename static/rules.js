import {label, loadCategories, request} from './app.js';
import {resetMergeSuggestions} from './merge-review.js';

let ruleSuggestions = {merchant: [], match_text: [], name: []};

function ruleActions(card, identity, fields) {
  const actions = document.createElement('div');
  actions.className = 'rule-actions';
  const edit = document.createElement('button');
  edit.type = 'button'; edit.className = 'secondary-button'; edit.textContent = 'Edit';
  const remove = document.createElement('button');
  remove.type = 'button'; remove.className = 'plain-link'; remove.textContent = 'Delete';
  actions.append(edit, remove);
  card.append(actions);
  const message = document.querySelector('#rule-message');

  async function change(action, values, button) {
    button.disabled = true;
    message.textContent = '';
    try {
      await request('/api/rules', {method: 'PUT', body: JSON.stringify({...identity, ...values, action})});
      resetMergeSuggestions();
      await loadRules();
      message.textContent = action === 'delete' ? 'Rule deleted.' : 'Rule saved.';
    } catch (error) {
      message.textContent = error.message;
      button.disabled = false;
    }
  }

  remove.addEventListener('click', () => change('delete', {}, remove));
  edit.addEventListener('click', () => {
    const form = document.createElement('form');
    form.className = 'rule-inline-edit';
    for (const [key, caption, value] of fields) {
      const field = document.createElement('label');
      field.textContent = caption;
      const category = caption === 'Category';
      const input = document.createElement(category ? 'select' : 'input');
      input.name = key;
      input.required = key !== 'merchant';
      if (category) {
        for (const name of new Set([...categories, value])) input.add(new Option(name));
      }
      input.value = value;
      field.append(input);
      form.append(field);
    }
    const save = document.createElement('button');
    save.type = 'submit'; save.className = 'secondary-button'; save.textContent = 'Save';
    const cancel = document.createElement('button');
    cancel.type = 'button'; cancel.className = 'plain-link'; cancel.textContent = 'Cancel';
    form.append(save, cancel);
    form.addEventListener('submit', event => {
      event.preventDefault();
      change('update', Object.fromEntries(new FormData(form)), save);
    });
    cancel.addEventListener('click', () => { form.replaceWith(card); edit.focus(); });
    card.replaceWith(form);
    form.querySelector('input, select').focus();
  });
}

let ruleLoadVersion = 0;
async function loadRules() {
  const version = ++ruleLoadVersion;
  const list = document.querySelector('#rule-list');
  const remembered = ['#learned-names', '#learned-categories'].map(id => document.querySelector(id));
  document.querySelector('#rule-count').textContent = '';
  list.textContent = 'Loading saved rules…';
  for (const section of remembered) section.textContent = 'Loading remembered rules…';
  const active = () => version === ruleLoadVersion;
  const saved = request('/api/rules').then(rules => {
    if (active()) renderSavedRules(list, rules);
  }).catch(error => {
    if (active()) list.textContent = error.message;
  });
  const learned = request('/api/learned-rules').then(rules => {
    if (active()) renderRememberedRules(rules);
  }).catch(error => {
    if (active()) for (const section of remembered) section.textContent = error.message;
  });
  request('/api/rule-suggestions').then(suggestions => {
    if (active()) ruleSuggestions = suggestions;
  }).catch(() => {});
  loadCategories().catch(error => {
    if (active()) document.querySelector('#rule-message').textContent = error.message;
  });
  await Promise.all([saved, learned]);
}

function renderRememberedRules(learned) {
  for (const [field, id] of [['name', 'learned-names'], ['category', 'learned-categories']]) {
    const section = document.querySelector(`#${id}`);
    section.replaceChildren();
    for (const rule of learned[field]) {
      const row = document.createElement('div'); row.className = 'rule-card';
      const [kind, ...text] = rule.item_key.split(':');
      const details = document.createElement('div');
      const match = document.createElement('strong');
      match.textContent = `${text.join(':')} → ${rule.value}`;
      const store = document.createElement('small');
      store.textContent = `${rule.merchant || 'Any store'} · ${kind === 'code' ? 'Item code' : 'Printed name'}`;
      details.append(match, store);
      row.append(details);
      ruleActions(row, {kind: field, merchant: rule.merchant, item_key: rule.item_key},
        [['value', field === 'name' ? 'Name' : 'Category', rule.value]]);
      section.append(row);
    }
    if (!learned[field].length) section.append(label('No remembered rules yet.', 'fine-print'));
  }
}

function renderSavedRules(list, rules) {
  list.replaceChildren();
  document.querySelector('#rule-count').textContent = `${rules.length} rule${rules.length === 1 ? '' : 's'}`;
  if (!rules.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = 'Your saved rules will appear here.'; list.append(empty); return; }
  for (const rule of rules) {
    const card = document.createElement('div'); card.className = 'rule-card'; const content = document.createElement('div');
    const name = document.createElement('strong'); name.textContent = `${rule.match_text} → ${rule.name}`; content.append(name);
    const detail = document.createElement('small'); detail.textContent = `${rule.merchant || 'Any store'} · ${rule.category}`; content.append(detail); card.append(content);
    ruleActions(card, {kind: 'explicit', id: rule.id}, [
      ['merchant', 'Store (optional)', rule.merchant], ['match_text', 'Printed text or code', rule.match_text],
      ['name', 'Name', rule.name], ['category', 'Category', rule.category],
    ]);
    list.append(card);
  }
}

function showRuleSuggestions(input) {
  const field = input.name;
  const target = document.querySelector(`[data-suggest="${field}"]`);
  const query = input.value.trim().toLowerCase(); target.replaceChildren();
  if (!query) return;
  const matches = (ruleSuggestions[field] || []).filter(value => value.toLowerCase().includes(query) && value.toLowerCase() !== query).slice(0, 6);
  for (const value of matches) {
    const option = document.createElement('button'); option.type = 'button'; option.textContent = value;
    option.addEventListener('click', () => { input.value = value; target.replaceChildren(); input.focus(); });
    target.append(option);
  }
}


document.querySelector('#rule-form').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget; const payload = Object.fromEntries(new FormData(form));
  try { await request('/api/rules', {method: 'POST', body: JSON.stringify(payload)}); form.reset(); resetMergeSuggestions(); document.querySelector('#rule-message').textContent = 'Rule saved.'; loadRules(); }
  catch (error) { document.querySelector('#rule-message').textContent = error.message; }
});
for (const field of ['merchant', 'match_text', 'name']) {
  const input = document.querySelector(`#rule-form [name="${field}"]`);
  input.addEventListener('input', () => showRuleSuggestions(input));
}

export {loadRules};
