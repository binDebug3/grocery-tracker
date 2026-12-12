export function setCatalogCandidate(editor, item) {
  const button = editor.querySelector('.catalog-candidate');
  const candidate = item.catalog_candidate;
  button.hidden = !candidate || candidate.name === editor.querySelector('.item-name input').value;
  if (button.hidden) return;
  button.dataset.name = candidate.name;
  button.textContent = `Use ${candidate.name} · catalog suggestion`;
  button.title = `${candidate.source.replaceAll('_', ' ')} · ${Math.round(candidate.score * 100)}% text match; check against receipt`;
}

export function updateItemNamePreview(editor) {
  const name = editor.querySelector('.item-name input').value;
  const preview = editor.querySelector('.item-name-preview');
  preview.textContent = name || 'Item name';
  preview.setAttribute('aria-label', name ? `Edit ${name}` : 'Enter item name');
}

export function markPredictedCategory(select, predicted) {
  const category = select.closest('.item-category');
  category.classList.toggle('ai-category-unverified', predicted);
  category.querySelector('.ai-category-note').hidden = !predicted;
  if (predicted) select.setAttribute('aria-description', 'AI prediction, unverified');
  else select.removeAttribute('aria-description');
}
