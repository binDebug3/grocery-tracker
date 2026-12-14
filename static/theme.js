(() => {
  const {dataset} = document.documentElement;
  const preferences = [
    {field: 'palette', key: 'grocery-palette', input: 'theme-palette',
      values: ['green', 'blue', 'purple', 'gray']},
    {field: 'theme', key: 'grocery-theme', input: 'theme-mode',
      values: ['system', 'light', 'dark']},
  ];

  // Restore before the stylesheet loads so the first paint uses the saved theme.
  for (const {field, key, values} of preferences) {
    try {
      const saved = localStorage.getItem(key);
      if (values.includes(saved)) dataset[field] = saved;
    } catch (_) {
      // The HTML defaults cover storage-restricted browsers.
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    for (const {field, key, input} of preferences) {
      for (const radio of document.querySelectorAll(`input[name="${input}"]`)) {
        radio.checked = radio.value === dataset[field];
        radio.addEventListener('change', () => {
          if (!radio.checked) return;
          dataset[field] = radio.value;
          try {
            localStorage.setItem(key, radio.value);
          } catch (_) {
            // The selection still applies to this visit.
          }
        });
      }
    }
  });
})();
