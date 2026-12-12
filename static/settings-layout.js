const settingsRoot = document.querySelector('#settings-view');
const sections = [
  {key: 'preferences', group: 'Preferences', title: 'Appearance and display', description: 'Theme and home spending period', selector: '.settings-preferences'},
  {key: 'rules', group: 'Receipt organization', title: 'Rules', description: 'Saved rules, remembered names and categories', selector: '#rules-view'},
  {key: 'categories', group: 'Receipt organization', title: 'Categories', description: 'Manage and restore item categories', selector: '#category-settings'},
  {key: 'tracker', group: 'Tracker', title: 'Members and invitations', description: 'Tracker name, members and access', selector: '#tracker-settings'},
  {key: 'ai', group: 'Processing', title: 'AI assistance', description: 'Receipt checks, merge suggestions and provider connection', selector: '#settings-ai'},
];
const directory = document.createElement('div'); directory.id = 'settings-directory';
const layout = document.createElement('div'); layout.className = 'settings-layout';
const nav = document.createElement('nav'); nav.className = 'settings-navigation'; nav.setAttribute('aria-label', 'Settings sections');
const content = document.createElement('div'); content.className = 'settings-content';
const back = document.createElement('a'); back.href = '#settings'; back.textContent = '← Settings'; back.className = 'plain-link settings-back'; content.append(back);
const home = document.createElement('a'); home.href = '#settings'; home.textContent = 'All settings'; nav.append(home);
for (const group of [...new Set(sections.map(section => section.group))]) {
  const heading = document.createElement('h2'); heading.textContent = group; directory.append(heading);
  const navHeading = document.createElement('h3'); navHeading.textContent = group; nav.append(navHeading);
  for (const section of sections.filter(value => value.group === group)) {
    const link = document.createElement('a'); link.href = `#settings-${section.key}`; link.className = 'settings-directory-row';
    const title = document.createElement('strong'); title.textContent = section.title;
    const description = document.createElement('small'); description.textContent = section.description;
    const arrow = document.createElement('span'); arrow.textContent = '→'; arrow.setAttribute('aria-hidden', 'true');
    const text = document.createElement('span'); text.append(title, description); link.append(text, arrow); directory.append(link);
    const navLink = document.createElement('a'); navLink.href = link.href; navLink.textContent = section.title; navLink.dataset.settingsKey = section.key; nav.append(navLink);
    section.panel = document.querySelector(section.selector); section.panel.dataset.settingsPanel = section.key; content.append(section.panel);
  }
}
layout.append(nav, content); settingsRoot.append(directory, layout);
export function renderSettingsLayout(page = 'settings', admin = false) {
  const key = page.replace('settings-', ''); const selected = sections.find(section => section.key === key);
  directory.hidden = !!selected; layout.hidden = !selected;
  const picker = document.querySelector('#tracker-picker'); picker.hidden = !!selected;
  for (const section of sections) {
    section.panel.classList.toggle('settings-current', section === selected);
    if (section.key === 'rules') section.panel.hidden = section !== selected;
    const restricted = ['categories', 'tracker', 'ai'].includes(section.key) && !admin;
    for (const link of settingsRoot.querySelectorAll(`a[href="#settings-${section.key}"]`)) link.hidden = restricted;
  }
  for (const link of nav.querySelectorAll('[data-settings-key]')) {
    if (link.dataset.settingsKey === selected?.key) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  return selected?.title || 'Settings';
}
