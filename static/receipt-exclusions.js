export function showSpendingExclusion(editor, excluded) {
  editor.classList.toggle('spending-excluded', excluded);
  const status = editor.querySelector('.item-exclusion-status');
  status.hidden = !excluded;
}

export function createReceiptExclusions({getReceipt, request, saveDraft, markDirty, updateConfirmButton}) {
  const button = document.querySelector('#exclude-items');
  const list = document.querySelector('#item-list');
  const message = document.querySelector('#save-message');
  let pending = false;
  const selecting = () => list.classList.contains('selecting-exclusions');

  function update() {
    button.disabled = pending || !getReceipt() || !!getReceipt().deleted_at || !list.childElementCount;
    button.textContent = pending ? 'Applying…' : selecting() ? 'Apply Exclusion' : 'Exclude Items';
  }

  function reset() {
    list.classList.remove('selecting-exclusions');
    update();
  }

  button.addEventListener('click', async () => {
    if (!selecting()) {
      list.classList.add('selecting-exclusions');
      for (const editor of list.children) {
        editor.querySelector('.item-exclusion input').checked = editor.classList.contains('spending-excluded');
      }
      updateConfirmButton();
      return;
    }
    const receipt = getReceipt();
    const changed = [...list.children].filter(editor =>
      editor.querySelector('.item-exclusion input').checked !== editor.classList.contains('spending-excluded'));
    const state = editor => editor.querySelector('.item-exclusion input').checked;
    const savedChanges = Object.fromEntries(changed.filter(editor => editor.dataset.lineId)
      .map(editor => [editor.dataset.lineId, state(editor)]));
    const confirmed = receipt.status === 'confirmed';
    const draft = confirmed ? changed.filter(editor => !editor.dataset.lineId) : changed;
    pending = true;
    update();
    updateConfirmButton();
    message.textContent = '';
    const checkboxes = list.querySelectorAll('.item-exclusion input');
    for (const checkbox of checkboxes) checkbox.disabled = true;
    try {
      if (confirmed && Object.keys(savedChanges).length) {
        const {revision} = await request(`/api/receipts/${receipt.id}/spending-exclusions`, {
          method: 'PUT', body: JSON.stringify({revision: receipt.revision, changes: savedChanges}),
        });
        receipt.revision = revision;
        for (const item of receipt.items) {
          if (Object.hasOwn(savedChanges, item.id)) item.excluded_from_spending = savedChanges[item.id];
        }
      }
      if (getReceipt() !== receipt) return;
      for (const editor of changed) showSpendingExclusion(editor, state(editor));
      reset();
      if (draft.length) {
        markDirty();
        if (confirmed) message.textContent = 'Save changes to keep exclusions for new items.';
        else await saveDraft();
      }
    } catch (error) {
      if (getReceipt() === receipt) message.textContent = error.message;
    } finally {
      for (const checkbox of checkboxes) checkbox.disabled = false;
      pending = false;
      update();
      updateConfirmButton();
    }
  });

  button.closest('form').addEventListener('keydown', event => {
    if (event.key === 'Escape' && selecting() && !pending) {
      event.preventDefault();
      reset();
      updateConfirmButton();
      button.focus();
    }
  });

  return {reset, update, blocksReceiptSave: () => pending || selecting()};
}
