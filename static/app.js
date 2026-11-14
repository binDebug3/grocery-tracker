const views = {receipts: document.querySelector('#receipts-view'), review: document.querySelector('#review-view'), rules: document.querySelector('#rules-view')};
const categories = ['Fruit', 'Vegetables', 'Meat', 'Dairy', 'Grains', 'Snacks & sweets', 'Beverages', 'Pantry', 'Frozen food', 'Household', 'Other', 'Uncategorized'];
let currentReceipt = null;

function showView(name) {
  for (const [key, element] of Object.entries(views)) element.hidden = key !== name;
  document.querySelector('#page-title').textContent = name === 'review' ? 'Receipt review' : name === 'rules' ? 'Rules' : 'Receipts';
  document.querySelectorAll('[data-view]').forEach(button => button.classList.toggle('active', button.dataset.view === name));
  if (name === 'receipts') loadReceipts();
  if (name === 'rules') loadRules();
  window.scrollTo({top: 0, behavior: 'smooth'});
}

async function request(path, options = {}) {
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || `Request failed (${response.status})`);
  return result;
}

function money(cents) { return cents == null ? '—' : `$${(cents / 100).toFixed(2)}`; }
function cents(value) { const parsed = Number(value); return Number.isFinite(parsed) && parsed >= 0 ? Math.round(parsed * 100) : null; }
function label(text, className) { const node = document.createElement('span'); node.textContent = text; if (className) node.className = className; return node; }

async function loadReceipts() {
  const list = document.querySelector('#receipt-list');
  list.replaceChildren();
  try {
    const receipts = await request('/api/receipts');
    document.querySelector('#receipt-count').textContent = `${receipts.length} receipt${receipts.length === 1 ? '' : 's'}`;
    if (!receipts.length) {
      const empty = document.createElement('div'); empty.className = 'empty';
      empty.append(label('Your grocery history starts here.'));
      const detail = document.createElement('div'); detail.textContent = 'Add a receipt to begin your private archive.'; empty.append(detail); list.append(empty); return;
    }
    for (const receipt of receipts) {
      const row = document.createElement('button'); row.className = 'receipt-row'; row.type = 'button'; row.addEventListener('click', () => openReceipt(receipt.id));
      row.append(label('▤', 'receipt-icon'));
      const middle = document.createElement('div'); const name = document.createElement('strong'); name.textContent = receipt.merchant || 'New receipt'; middle.append(name);
      const date = document.createElement('small'); date.textContent = receipt.purchased_at || `Uploaded ${receipt.uploaded_at.slice(0, 10)}`; middle.append(date); row.append(middle);
      const right = document.createElement('div'); right.className = 'row-right'; const amount = document.createElement('b'); amount.textContent = money(receipt.total_cents); right.append(amount); right.append(label(receipt.status.replaceAll('_', ' '), 'status')); row.append(right); list.append(row);
    }
  } catch (error) { list.textContent = error.message; }
}

function itemField(name, value, fieldClass, type = 'text') {
  const wrapper = document.createElement('label'); wrapper.className = fieldClass; wrapper.textContent = name;
  const input = document.createElement('input'); input.type = type; input.value = value ?? ''; wrapper.append(input); return wrapper;
}

function addItem(item = {}) {
  const editor = document.createElement('div'); editor.className = 'item-editor';
  editor.append(itemField('Item', item.name || '', 'item-name'));
  const category = document.createElement('label'); category.className = 'item-category'; category.textContent = 'Category';
  const select = document.createElement('select'); for (const value of categories) { const option = document.createElement('option'); option.textContent = value; select.append(option); } select.value = item.category || 'Uncategorized'; category.append(select); editor.append(category);
  editor.append(itemField('Qty', item.quantity || '1', 'item-qty'));
  editor.append(itemField('Unit', item.unit || 'each', 'item-unit'));
  editor.append(itemField('Price', item.price_cents == null ? '' : (item.price_cents / 100).toFixed(2), 'item-price', 'number'));
  const remove = document.createElement('button'); remove.type = 'button'; remove.className = 'remove-item'; remove.setAttribute('aria-label', 'Remove item'); remove.textContent = '×'; remove.addEventListener('click', () => editor.remove()); editor.append(remove);
  editor.dataset.rawName = item.raw_name || item.name || ''; document.querySelector('#item-list').append(editor);
}

async function openReceipt(id) {
  try {
    currentReceipt = await request(`/api/receipts/${id}`);
    const receipt = currentReceipt;
    document.querySelector('#review-title').textContent = receipt.merchant || 'New receipt';
    document.querySelector('#review-status').textContent = receipt.status.replaceAll('_', ' ');
    const form = document.querySelector('#review-form');
    for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) form.elements[name].value = receipt[name] || '';
    form.elements.total.value = receipt.total_cents == null ? '' : (receipt.total_cents / 100).toFixed(2);
    const receiptUrl = `/${receipt.receipt_image}`; document.querySelector('#receipt-image').src = receiptUrl; document.querySelector('#receipt-image-link').href = receiptUrl;
    const groceries = document.querySelector('#groceries-photo-wrap'); groceries.hidden = !receipt.groceries_image;
    if (receipt.groceries_image) { const url = `/${receipt.groceries_image}`; document.querySelector('#groceries-image').src = url; document.querySelector('#groceries-image-link').href = url; }
    document.querySelector('#item-list').replaceChildren(); receipt.items.forEach(addItem);
    document.querySelector('#save-message').textContent = ''; showView('review');
  } catch (error) { alert(error.message); }
}

async function loadRules() {
  const list = document.querySelector('#rule-list'); list.replaceChildren();
  try {
    const rules = await request('/api/rules'); document.querySelector('#rule-count').textContent = `${rules.length} rule${rules.length === 1 ? '' : 's'}`;
    if (!rules.length) { const empty = document.createElement('div'); empty.className = 'empty'; empty.textContent = 'Your saved rules will appear here.'; list.append(empty); return; }
    for (const rule of rules) {
      const card = document.createElement('div'); card.className = 'rule-card'; const content = document.createElement('div');
      const name = document.createElement('strong'); name.textContent = `${rule.match_text} → ${rule.name}`; content.append(name);
      const detail = document.createElement('small'); detail.textContent = rule.merchant || 'Any store'; content.append(detail); card.append(content); card.append(label(rule.category, 'status')); list.append(card);
    }
  } catch (error) { list.textContent = error.message; }
}

function readFile(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader(); reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.onerror = () => reject(new Error('Could not read image')); reader.readAsDataURL(file);
  });
}

document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));
document.querySelector('#back-to-receipts').addEventListener('click', () => showView('receipts'));
document.querySelector('#add-item').addEventListener('click', () => addItem());
const dialog = document.querySelector('#upload-dialog');
document.querySelector('#open-upload').addEventListener('click', () => dialog.showModal());
document.querySelector('#close-upload').addEventListener('click', () => dialog.close());
document.querySelector('#upload-form').addEventListener('submit', async event => {
  event.preventDefault(); const message = document.querySelector('#upload-message'); const button = event.currentTarget.querySelector('[type=submit]');
  const receipt = document.querySelector('#receipt-file').files[0]; const groceries = document.querySelector('#groceries-file').files[0];
  if (!receipt) return; if (receipt.size > 15 * 1024 * 1024 || (groceries && groceries.size > 15 * 1024 * 1024)) { message.textContent = 'Each image must be under 15 MB.'; return; }
  button.disabled = true; message.textContent = 'Saving your photos…';
  try { const result = await request('/api/receipts', {method: 'POST', body: JSON.stringify({receipt_image: await readFile(receipt), groceries_image: groceries ? await readFile(groceries) : null})}); dialog.close(); event.currentTarget.reset(); await loadReceipts(); await openReceipt(result.id); }
  catch (error) { message.textContent = error.message; }
  finally { button.disabled = false; }
});
document.querySelector('#review-form').addEventListener('submit', async event => {
  event.preventDefault(); if (!currentReceipt) return; const form = event.currentTarget; const message = document.querySelector('#save-message');
  const total = form.elements.total.value ? cents(form.elements.total.value) : null;
  if (form.elements.total.value && total === null) { message.textContent = 'Enter a valid total.'; return; }
  const items = [...document.querySelectorAll('.item-editor')].map(editor => ({raw_name: editor.dataset.rawName || editor.querySelector('.item-name input').value, name: editor.querySelector('.item-name input').value, category: editor.querySelector('.item-category select').value, quantity: editor.querySelector('.item-qty input').value, unit: editor.querySelector('.item-unit input').value, price_cents: cents(editor.querySelector('.item-price input').value)}));
  if (items.some(item => item.price_cents === null)) { message.textContent = 'Enter valid item prices.'; return; }
  const payload = {items, total_cents: total}; for (const name of ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code']) payload[name] = form.elements[name].value;
  try { await request(`/api/receipts/${currentReceipt.id}`, {method: 'PUT', body: JSON.stringify(payload)}); message.textContent = 'Purchase confirmed.'; currentReceipt = await request(`/api/receipts/${currentReceipt.id}`); document.querySelector('#review-status').textContent = 'confirmed'; }
  catch (error) { message.textContent = error.message; }
});
document.querySelector('#rule-form').addEventListener('submit', async event => {
  event.preventDefault(); const form = event.currentTarget; const payload = Object.fromEntries(new FormData(form));
  try { await request('/api/rules', {method: 'POST', body: JSON.stringify(payload)}); form.reset(); document.querySelector('#rule-message').textContent = 'Rule saved.'; loadRules(); }
  catch (error) { document.querySelector('#rule-message').textContent = error.message; }
});
loadReceipts();
