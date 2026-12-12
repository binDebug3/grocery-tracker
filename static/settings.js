import {
  archivedCategories, categories, label, loadCategories, request, showView, views,
} from './app.js';
import {resetMergeSuggestions} from './merge-review.js';
import {reviewFormDirty, saveDraft} from './receipt-review.js';

let activeTracker = null;
let activeAccount = '';

const trackerSelect = document.querySelector('#tracker-select');
const trackerMessage = document.querySelector('#tracker-message');
const trackerAccessMessage = document.querySelector('#tracker-access-message');
const trackerSettings = document.querySelector('#tracker-settings');
const trackerLink = document.querySelector('#tracker-link');

function trackerAction(action, payload) {
  return request(`/api/trackers/${activeTracker.id}/${action}`, {
    method: 'POST', body: JSON.stringify(payload),
  });
}

function visitTracker(id, view = 'settings') {
  if (reviewFormDirty) saveDraft(true);
  const url = new URL(location.href);
  url.searchParams.set('tracker', id);
  url.hash = view;
  location.assign(url);
}

async function loadTrackerAccess() {
  const access = await request(`/api/trackers/${activeTracker.id}/access`);
  for (const [key, action, labelKey, buttonText] of [
    ['members', 'remove-member', 'label', 'Remove'],
    ['invites', 'revoke-invite', 'email', 'Revoke'],
  ]) {
    const list = document.querySelector(`#tracker-${key}`);
    list.replaceChildren();
    for (const entry of access[key]) {
      const item = document.createElement('li');
      item.textContent = entry[labelKey] + (entry.role ? ` (${entry.role}) ` : ' ');
      if (entry.role !== 'owner') {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = buttonText;
        button.className = 'secondary-button';
        button.addEventListener('click', async () => {
          try {
            await trackerAction(action, {id: entry.id || entry.user_id});
            trackerLink.hidden = true;
            await loadTrackerAccess();
          } catch (error) { trackerAccessMessage.textContent = error.message; }
        });
        item.append(button);
      }
      list.append(item);
    }
  }
}

trackerSelect.addEventListener('change', () => visitTracker(trackerSelect.value));
document.querySelector('#tracker-create').addEventListener('click', async () => {
  const name = prompt('Name your new tracker');
  if (!name?.trim()) return;
  try {
    const tracker = await request('/api/trackers', {
      method: 'POST', body: JSON.stringify({name}),
    });
    visitTracker(tracker.id);
  } catch (error) { trackerMessage.textContent = error.message; }
});
const categoryRemoval = document.querySelector('#category-remove-dialog');

function chooseCategoryRemoval(name, count) {
  document.querySelector('#category-remove-question').textContent =
    `Move all ${count} ${count === 1 ? 'item' : 'items'} in ${name} to Uncategorized?`;
  categoryRemoval.returnValue = 'cancel';
  categoryRemoval.showModal();
  return new Promise(resolve => {
    categoryRemoval.addEventListener('close', () => resolve(categoryRemoval.returnValue), {once: true});
  });
}

async function loadCategorySettings() {
  await loadCategories();
  const message = document.querySelector('#category-settings-message');
  document.querySelector('#archived-category-settings').hidden = !archivedCategories.length;
  for (const [id, names, archived] of [
    ['category-settings-list', categories.filter(name => name !== 'Uncategorized'), false],
    ['archived-category-list', archivedCategories, true],
  ]) {
    const list = document.querySelector(`#${id}`);
    list.replaceChildren();
    for (const name of names) {
      const row = document.createElement('li');
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'secondary-button';
      button.textContent = archived ? 'Restore' : 'Remove';
      button.setAttribute('aria-label', `${button.textContent} ${name}`);
      button.addEventListener('click', async () => {
        button.disabled = true;
        message.textContent = '';
        try {
          let expected_count;
          if (!archived) {
            const counts = await request(`/api/trackers/${activeTracker.id}/category-counts`);
            const count = Object.hasOwn(counts, name) ? counts[name] : 0;
            const choice = await chooseCategoryRemoval(name, count);
            if (choice === 'cancel') return;
            if (choice === 'move') expected_count = count;
          }
          await trackerAction(archived ? 'restore-category' : 'archive-category', {name, expected_count});
          await loadCategorySettings();
          if (archived) message.textContent = `${name} restored.`;
          else if (expected_count !== undefined) {
            message.textContent = `${name} removed. Moved ${expected_count} ${expected_count === 1 ? 'item' : 'items'} to Uncategorized.`;
          } else message.textContent = `${name} removed from new choices.`;
        } catch (error) {
          message.textContent = error.message;
        } finally {
          button.disabled = false;
        }
      });
      row.append(label(name), button);
      list.append(row);
    }
  }
}

const aiSettingsForm = document.querySelector('#ai-settings-form');
const aiSettingsStatus = document.querySelector('#ai-settings-status');
const aiTestButton = document.querySelector('#test-ai');

async function loadAISettings() {
  const settings = await request(`/api/trackers/${activeTracker.id}/ai-settings`);
  const {enabled, preview} = aiSettingsForm.elements;
  enabled.checked = settings.enabled;
  preview.checked = settings.preview;
  const configured = !!settings.provider;
  aiSettingsForm.hidden = !configured && !settings.enabled;
  aiTestButton.hidden = !configured;
  document.querySelector('#ai-provider-setup').hidden = configured;
  document.querySelector('#ai-provider').textContent = settings.provider
    ? `${settings.provider.model} · ${settings.provider.url}`
    : 'No AI provider is configured on this server.';
  if (!configured && settings.enabled) {
    aiSettingsStatus.textContent = 'You can turn AI assistance off while the provider is unavailable.';
  }
}

aiSettingsForm.addEventListener('submit', async event => {
  event.preventDefault();
  const {enabled, preview} = aiSettingsForm.elements;
  try {
    await trackerAction('ai-settings', {enabled: enabled.checked, preview: preview.checked});
    if (aiTestButton.hidden) await loadAISettings();
    resetMergeSuggestions(true);
    aiSettingsStatus.textContent = 'AI settings saved.';
  } catch (error) {
    aiSettingsStatus.textContent = error.message;
  }
});
aiTestButton.addEventListener('click', async () => {
  aiTestButton.disabled = true;
  aiSettingsStatus.textContent = 'Testing with a sample message…';
  try {
    await trackerAction('test-ai', {});
    aiSettingsStatus.textContent = 'AI provider connected.';
  } catch (error) {
    aiSettingsStatus.textContent = error instanceof TypeError
      ? 'The browser could not reach Grocery Tracker. Check your connection and try again.'
      : error.message;
  } finally {
    aiTestButton.disabled = false;
  }
});

async function loadSettings() {
  trackerSettings.hidden = !['admin', 'owner'].includes(activeTracker.role);
  const categorySettings = document.querySelector('#category-settings');
  categorySettings.hidden = trackerSettings.hidden;
  document.querySelector('#settings-ai').hidden = trackerSettings.hidden;
  if (trackerSettings.hidden) return;
  loadAISettings().catch(error => { aiSettingsStatus.textContent = error.message; });
  loadCategorySettings().catch(error => {
    document.querySelector('#category-settings-message').textContent = error.message;
  });
  document.querySelector('#tracker-rename [name=name]').value = activeTracker.name;
  try { await loadTrackerAccess(); }
  catch (error) { trackerAccessMessage.textContent = error.message; }
}
document.querySelector('#tracker-rename').addEventListener('submit', async event => {
  event.preventDefault();
  try {
    const name = new FormData(event.currentTarget).get('name').trim();
    await trackerAction('rename', {name});
    activeTracker.name = name;
    trackerSelect.selectedOptions[0].textContent = name;
    trackerAccessMessage.textContent = 'Tracker name saved.';
  } catch (error) { trackerAccessMessage.textContent = error.message; }
});
document.querySelector('#tracker-invite').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  try {
    const {token} = await trackerAction('invite', Object.fromEntries(new FormData(form)));
    const link = trackerLink.querySelector('input');
    link.value = `${location.origin}/#invite=${token}`;
    trackerLink.hidden = false;
    link.select();
    form.reset();
    await loadTrackerAccess();
  } catch (error) { trackerAccessMessage.textContent = error.message; }
});

async function startTrackers() {
  const {trackers, user_id} = await request('/api/trackers');
  activeAccount = user_id;
  const invite = new URLSearchParams(location.hash.slice(1)).get('invite');
  if (invite && confirm('Accept this tracker invitation?')) {
    try {
      const tracker = await request('/api/trackers/accept', {
        method: 'POST', body: JSON.stringify({token: invite}),
      });
      visitTracker(tracker.id, 'home');
      return;
    } catch (error) { trackerMessage.textContent = error.message; }
  }
  for (const tracker of trackers) {
    trackerSelect.add(new Option(tracker.name, tracker.id));
  }
  const requested = new URLSearchParams(location.search).get('tracker');
  activeTracker = trackers.find(tracker => tracker.id === requested) || trackers[0];
  document.querySelector('#open-upload').hidden = true;
  if (!activeTracker) {
    if (!trackerMessage.textContent) {
      trackerMessage.textContent = 'Create a tracker or open an invitation to get started.';
    }
    return;
  }
  trackerSelect.disabled = false;
  trackerSelect.value = activeTracker.id;
  document.querySelector('#tracker-select-label').hidden = false;
  views.settings.prepend(document.querySelector('#tracker-picker'));
  const initialView = location.hash.slice(1);
  showView(['settings', 'insights', 'prices', 'receipts', 'rules', 'settings-preferences', 'settings-rules', 'settings-categories', 'settings-tracker', 'settings-ai'].includes(initialView) ? initialView : 'home');
}

const themeSelect = document.querySelector('#theme-select');

function applyTheme(theme) {
  themeSelect.value = theme;
  document.documentElement.dataset.theme = theme;
}

try {
  const savedTheme = localStorage.getItem('grocery-theme');
  applyTheme(['light', 'dark'].includes(savedTheme) ? savedTheme : 'system');
} catch (_) {
  applyTheme('system');
}
themeSelect.addEventListener('change', () => {
  applyTheme(themeSelect.value);
  try { localStorage.setItem('grocery-theme', themeSelect.value); } catch (_) { /* Apply for this visit. */ }
});

function initializeSettings() {
  startTrackers().catch(error => { trackerMessage.textContent = error.message; });
}

export {activeAccount, activeTracker, initializeSettings, loadSettings};
