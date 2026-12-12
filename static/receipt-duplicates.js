import {label, money, request} from './app.js';
import {activeTracker} from './settings.js';

export function createDuplicateReview({getReceipt, openReceipt}) {
  const duplicateReview = document.querySelector('#duplicate-review');
  const duplicateComparison = document.querySelector('#duplicate-comparison');
  const duplicateMatch = document.querySelector('#duplicate-match');
  const duplicateReviewReason = document.querySelector('#duplicate-review-reason');
  const duplicateComparisonStatus = document.querySelector('#duplicate-comparison-status');
  const keepDuplicateInline = document.querySelector('#keep-duplicate-inline');
  const keptReceiptPairs = new Set();

  function duplicatePairKey(first, second) {
    return [first, second].sort().join(':');
  }

  function currentDuplicateMatches() {
    return (getReceipt()?.duplicate_matches || []).filter(
      match => !keptReceiptPairs.has(duplicatePairKey(getReceipt().id, match.id))
    );
  }

  function duplicateDescription(receipt) {
    return [receipt.merchant || 'Store unknown', receipt.purchased_at || 'Date unknown', money(receipt.total_cents)].join(' · ');
  }

  function renderDuplicateSides() {
    const match = currentDuplicateMatches().find(receipt => receipt.id === duplicateMatch.value);
    if (!match) return;
    const details = getReceipt().status === 'confirmed' ? getReceipt() : getReceipt().suggestions;
    const target = document.querySelector('#duplicate-sides');
    target.replaceChildren();
    for (const [caption, receipt, photo] of [
      ['Receipt in review', details, getReceipt().receipt_image],
      ['Matching receipt', match, match.receipt_image],
    ]) {
      const figure = document.createElement('figure');
      const heading = document.createElement('figcaption');
      heading.append(label(caption), label(duplicateDescription(receipt), 'fine-print'));
      figure.append(heading);
      if (photo) {
        const image = document.createElement('img');
        image.alt = caption;
        image.src = `/${photo}?tracker=${encodeURIComponent(activeTracker.id)}`;
        figure.append(image);
      } else {
        figure.append(label('Entered manually', 'fine-print'));
      }
      target.append(figure);
    }
  }

  function renderDuplicateReview() {
    const matches = currentDuplicateMatches();
    duplicateReview.hidden = !matches.length;
    keepDuplicateInline.hidden = matches.length !== 1;
    duplicateReviewReason.textContent = matches.length === 1
      ? 'Another receipt has the same store, date, and total.'
      : `${matches.length} receipts have the same store, date, and total.`;
    if (duplicateComparison.open) {
      if (matches.length) populateDuplicateComparison(matches);
      else duplicateComparison.close();
    }
  }

  function populateDuplicateComparison(matches) {
    const selected = duplicateMatch.value;
    duplicateMatch.replaceChildren(...matches.map((match, index) =>
      new Option(`Receipt ${index + 1} · ${duplicateDescription(match)}`, match.id)
    ));
    if (matches.some(match => match.id === selected)) duplicateMatch.value = selected;
    document.querySelector('#duplicate-match-picker').hidden = matches.length < 2;
    renderDuplicateSides();
  }

  async function keepDuplicate(matchId, button, message) {
    const id = getReceipt()?.id;
    if (!id || !matchId || button.disabled) return;
    button.disabled = true;
    message.textContent = '';
    try {
      await request(`/api/receipts/${id}/keep-duplicate`, {
        method: 'POST', body: JSON.stringify({receipt_id: matchId}),
      });
      keptReceiptPairs.add(duplicatePairKey(id, matchId));
      if (getReceipt()?.id === id) renderDuplicateReview();
    } catch (error) {
      message.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  }

  document.querySelector('#open-duplicate-comparison').addEventListener('click', () => {
    const matches = currentDuplicateMatches();
    if (!matches.length) return;
    populateDuplicateComparison(matches);
    duplicateComparisonStatus.textContent = '';
    duplicateComparison.showModal();
  });
  document.querySelector('#close-duplicate-comparison').addEventListener('click', () => duplicateComparison.close());
  duplicateMatch.addEventListener('change', renderDuplicateSides);
  document.querySelector('#open-matching-receipt').addEventListener('click', () => {
    duplicateComparison.close();
    if (duplicateMatch.value) openReceipt(duplicateMatch.value);
  });
  keepDuplicateInline.addEventListener('click', event =>
    keepDuplicate(currentDuplicateMatches()[0]?.id, event.currentTarget, duplicateReviewReason)
  );
  document.querySelector('#keep-duplicate-comparison').addEventListener('click', event =>
    keepDuplicate(duplicateMatch.value, event.currentTarget, duplicateComparisonStatus)
  );

  function closeDuplicateReview() { if (duplicateComparison.open) duplicateComparison.close(); }
  return {closeDuplicateReview, renderDuplicateReview};
}
