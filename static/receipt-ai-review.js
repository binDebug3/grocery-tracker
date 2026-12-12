import {cents, money, request, views} from './app.js';
import {markPredictedCategory} from './receipt-item-fields.js';

export function createReceiptAIReview({getReceipt, isDirty}) {
  const aiPreview = document.querySelector('#ai-preview-dialog');
  const aiReviewPanel = document.querySelector('#receipt-ai');
  const aiReviewStatus = document.querySelector('#receipt-ai-status');
  const aiReviewProposals = document.querySelector('#receipt-ai-proposals');
  const aiReviewRetry = document.querySelector('#retry-receipt-ai');
  let receiptAICheck = null;
  const aiFields = {
    merchant: ['Store', 'merchant'], purchased_at: ['Purchase date', 'purchased_at'],
    total_cents: ['Receipt total', 'total'], tax_cents: ['Tax', 'tax'],
    name: ['Item name', '.item-name input'], quantity: ['Quantity', '.item-qty input'],
    unit: ['Unit', '.item-unit input'], price_cents: ['Line price', '.item-price input'],
    category: ['Category', '.item-category select'],
  };

  function activeReceiptCheck(check) {
    return check && receiptAICheck === check && !views.review.hidden && getReceipt()?.id === check.id
      && getReceipt().status === 'needs_review';
  }

  function previewAI(check) {
    document.querySelector('#ai-preview-destination').textContent = check.destination;
    document.querySelector('#ai-preview-body').textContent = JSON.stringify({
      ...check.body,
      messages: check.body.messages.map(message => ({
        ...message,
        content: message.role === 'user' ? JSON.parse(message.content) : message.content,
      })),
    }, null, 2);
    aiPreview.returnValue = 'cancel';
    aiPreview.showModal();
    return new Promise(resolve => {
      aiPreview.addEventListener('close', () => resolve(aiPreview.returnValue === 'send'), {once: true});
    });
  }

  function applyReceiptAIValue(input, field, value) {
    input.value = field.endsWith('_cents') ? (value / 100).toFixed(2) : value;
    if (field === 'category') markPredictedCategory(input, true);
    input.dispatchEvent(new Event('input', {bubbles: true}));
  }

  function renderReceiptAI(check) {
    aiReviewPanel.hidden = !check || check.status === 'skipped';
    aiReviewProposals.replaceChildren();
    aiReviewRetry.hidden = check?.status !== 'unavailable';
    if (!check || aiReviewPanel.hidden) return;
    const messages = {
      loading: 'Checking receipt…', preview: 'Review the data before sending.',
      unavailable: 'AI check unavailable. You can continue reviewing this receipt.',
      cancelled: 'AI check skipped.',
      checked: 'Compare suggestions with the original receipt before applying.',
    };
    aiReviewStatus.textContent = check.message || messages[check.status];
    if (check.status !== 'checked') return;

    const prefill = [];
    for (const proposal of check.suggestions) {
      const {row, field, value, original, item_name: itemName, evidence} = proposal;
      const [caption, selector] = aiFields[field];
      const input = row === null
        ? document.querySelector('#review-form').elements[selector]
        : check.editors[row]?.querySelector(selector);
      const item = input?.closest('.item-editor');
      if (!input?.isConnected || (item && item.dataset.rawName !== check.rawNames[row])) continue;
      const moneyField = field.endsWith('_cents');
      const originalValue = original ?? ({quantity: '1', unit: 'each'}[field] || '');
      const matches = () => input.isConnected && (moneyField
        ? (input.value === '' ? null : cents(input.value)) === original
        : input.value === String(originalValue));
      if (!matches() || (item && field !== 'name' && item.querySelector('.item-name input').value !== itemName)) continue;
      if (field === 'category' && ![...input.options].some(option => option.value === value)) continue;
      if (!isDirty() && (field === 'name' || field === 'category')) {
        prefill.push({input, value, proposal});
        continue;
      }
      const rowElement = document.createElement('li');
      const title = document.createElement('strong');
      const shown = moneyField ? money(value) : value;
      title.textContent = `${itemName ? `${itemName} · ` : ''}${caption} → ${shown}`;
      const source = document.createElement('p');
      source.textContent = evidence.join(' · ');
      const apply = document.createElement('button');
      apply.type = 'button'; apply.className = 'secondary-button'; apply.textContent = 'Apply';
      const dismiss = document.createElement('button');
      dismiss.type = 'button'; dismiss.className = 'plain-link'; dismiss.textContent = 'Dismiss';
      function removeProposal() {
        check.suggestions = check.suggestions.filter(candidate => candidate !== proposal);
        rowElement.remove();
        if (!aiReviewProposals.childElementCount) aiReviewStatus.textContent = 'No pending AI suggestions.';
      }
      apply.addEventListener('click', () => {
        if (!activeReceiptCheck(check) || !matches()) {
          aiReviewStatus.textContent = 'This field changed. Review it against the receipt.';
          apply.disabled = true;
          return;
        }
        applyReceiptAIValue(input, field, value);
        removeProposal();
      });
      dismiss.addEventListener('click', removeProposal);
      rowElement.append(title, source, apply, dismiss);
      aiReviewProposals.append(rowElement);
    }
    for (const {input, value, proposal} of prefill) {
      applyReceiptAIValue(input, proposal.field, value);
      check.suggestions = check.suggestions.filter(candidate => candidate !== proposal);
    }
    if (prefill.length) {
      aiReviewStatus.textContent = 'AI filled item names or categories. Review the fields before confirming.';
    } else if (!aiReviewProposals.childElementCount) {
      aiReviewStatus.textContent = 'No applicable AI suggestions.';
    }
  }

  function receiptAIEditors(items) {
    const editors = [...document.querySelectorAll('.item-editor')];
    return editors.length === items.length && editors.every(
      (editor, index) => editor.dataset.kind === 'purchase' && editor.dataset.rawName === (items[index].raw_name || items[index].name || '') &&
        (editor.dataset.itemCode || '') === (items[index].item_code || ''),
    ) ? editors : [];
  }

  async function checkReceiptWithAI(receipt) {
    if (receipt.status !== 'needs_review' || receipt.deleted_at || !receipt.suggestions) return;
    if (receiptAICheck?.id === receipt.id) return;
    const parsedItems = receipt.suggestions.items;
    const rawNames = parsedItems.map(item => item.raw_name || item.name || '');
    const check = {id: receipt.id, status: 'loading', editors: receiptAIEditors(parsedItems), rawNames};
    receiptAICheck = check;
    renderReceiptAI(check);
    const path = `/api/receipts/${receipt.id}/ai-review`;
    try {
      let response = await request(path, {method: 'POST', body: '{}'});
      while (response.status === 'preview' && activeReceiptCheck(check)) {
        check.status = 'preview';
        renderReceiptAI(check);
        if (!await previewAI(response) || !activeReceiptCheck(check)) {
          check.status = 'cancelled';
          if (activeReceiptCheck(check)) renderReceiptAI(check);
          return;
        }
        check.status = 'loading';
        renderReceiptAI(check);
        response = await request(path, {method: 'POST', body: JSON.stringify({approval: response.approval})});
      }
      check.status = response.status === 'preview' ? 'cancelled' : response.status;
      if (check.status === 'unavailable') check.message = response.message;
      check.suggestions = response.suggestions || [];
    } catch (error) {
      check.status = 'unavailable';
      check.message = error.message;
    }
    if (activeReceiptCheck(check)) {
      if (!isDirty()) check.editors = receiptAIEditors(parsedItems);
      renderReceiptAI(check);
    }
  }

  aiReviewRetry.addEventListener('click', () => {
    if (!activeReceiptCheck(receiptAICheck) || receiptAICheck.status !== 'unavailable') return;
    receiptAICheck = null;
    checkReceiptWithAI(getReceipt());
  });

  function resetReceiptAI() {
    if (aiPreview.open) aiPreview.close('cancel');
    receiptAICheck = null;
  }
  return {checkReceiptWithAI, previewAI, renderReceiptAI, resetReceiptAI};
}
