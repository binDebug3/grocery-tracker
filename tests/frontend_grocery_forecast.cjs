/** Offline forecasts with fixed purchase dates. Run with node tests/frontend_grocery_forecast.cjs. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const assets = path.resolve(__dirname, '../static');
const read = name => fs.readFileSync(path.join(assets, name), 'utf8');
const source = read('insights.js');
const forecastSource = source.slice(
  source.indexOf('function median('), source.indexOf('function forecastDayRange(')
);
const forecasts = vm.runInNewContext(
  'const millisecondsPerDay = 86_400_000;\n' + forecastSource + '\npurchaseForecasts'
);
const day = date => Date.parse(date) / 86_400_000;
const group = (name, dates) => ({
  name, key: name, unit: 'each',
  observations: dates.map(purchased_at => ({purchased_at})),
});
const weekly = group('Milk', [
  '2026-10-14', '2026-10-14', '2026-10-21', '2026-11-19', '2026-11-26',
  '2026-12-15', '2026-11-31',
]);
const [milk] = forecasts([weekly], day('2026-12-02'));
assert.equal(milk.elapsed, 6);
assert.equal(milk.lower, 7);
assert.equal(milk.upper, 7);
assert.equal(milk.earliest, 1);
assert.equal(milk.latest, 1);
assert.equal(forecasts([weekly], day('2026-12-05'))[0].latest, 0);
assert.equal(forecasts([weekly], day('2026-12-13')).length, 0);

const variable = group('Bananas', ['2026-11-05', '2026-11-11', '2026-11-18', '2026-11-26']);
const [bananas] = forecasts([variable], day('2026-12-02'));
assert.equal(bananas.lower, 6);
assert.equal(bananas.upper, 8);
assert.equal(bananas.earliest, 0);
assert.equal(bananas.latest, 2);
assert.equal(forecasts([weekly, variable], day('2026-12-02'))[0].name, 'Bananas');

const sparse = group('Tea', ['2026-11-15', '2026-11-22', '2026-11-22', '2026-11-29']);
const outside = group('Rice', ['2026-08-30', '2026-09-30', '2026-10-30', '2026-11-30']);
const erratic = group('Salsa', ['2026-10-28', '2026-10-29', '2026-11-04', '2026-11-29']);
assert.equal(forecasts([sparse, outside, erratic], day('2026-12-02')).length, 0);

const wide = group('Yogurt', ['2026-09-22', '2026-10-06', '2026-10-28', '2026-11-27']);
assert.equal(forecasts([wide], day('2026-12-12')).length, 0);
assert.equal(forecasts([wide], day('2026-12-13'))[0].latest, 14);

const linkedGroups = vm.runInNewContext(
  'const millisecondsPerDay = 86_400_000;\n' + forecastSource + '\nlinkedPurchaseGroups'
);
const eachZucchini = {
  ...group('Zucchini', ['2026-11-05', '2026-11-12', '2026-11-19']),
  key: 'zucchini|each',
};
const weightedZucchini = {
  ...group('Green squash', ['2026-11-19', '2026-11-26']),
  key: 'green squash|lb', unit: 'lb',
};
const variants = [eachZucchini, weightedZucchini];
assert.equal(forecasts(linkedGroups(variants, {}), day('2026-12-02')).length, 0);
const linked = linkedGroups(variants, {example: [['zucchini', 'each'], ['green squash', 'lb']]});
const [zucchini] = forecasts(linked, day('2026-12-02'));
assert.equal(linked.length, 1);
assert.equal(zucchini.key, 'zucchini|each');
assert.equal(zucchini.lower, 7);

const modules = ['app.js', 'merge-review.js', 'receipt-review.js', 'receipt-list.js'].map(read);
const extract = (start, end) => {
  const owner = modules.find(module => module.includes(start));
  assert.ok(owner?.includes(end), `Could not read ${start} through ${end}`);
  return owner.slice(owner.indexOf(start), owner.indexOf(end, owner.indexOf(start)));
};
const distanceSource = extract('function mergeNameDistance(', 'function alphabeticalMergeOrder(');
const distance = vm.runInNewContext(distanceSource + '\nmergeNameDistance');
assert.equal(distance('Oat-Milk', 'oat milk'), 0);
assert.ok(distance('Oat milk', 'Oat mlk') < distance('Oat milk', 'Apples'));

const mergeGroups = [
  {key: 'broccoli|each', name: 'Broccoli', unit: 'each'},
  {key: 'wt broccoli|lb', name: 'WT BROCCOLI', unit: 'lb'},
  {key: 'brocoli|each', name: 'Brocoli', unit: 'each'},
  {key: 'carrot|each', name: 'Carrot', unit: 'each'},
];
const mergeContext = vm.createContext({mergeGroups});
vm.runInContext(
  extract('function mergeNameDistance(', 'function mergePicker(') +
  extract('function mergeUnitWarning(', 'const mergeSubmit'),
  mergeContext,
);
const destinations = vm.runInContext('mergeDestinations(mergeGroups[0])', mergeContext);
assert.deepEqual(Array.from(destinations, group => group.key), [
  'brocoli|each', 'carrot|each', 'wt broccoli|lb',
]);
assert.equal(vm.runInContext('mergeUnitWarning(mergeGroups[0], mergeGroups[1])', mergeContext),
  'Different units · lb vs each');
assert.equal(vm.runInContext('mergeUnitWarning(mergeGroups[0], mergeGroups[2])', mergeContext), '');

const homePurchases = vm.runInNewContext(
  extract('function purchaseDate(', 'const homePeriod') +
  extract('function homePeriodPurchases(', 'function inPeriod(') + '\nhomePeriodPurchases'
);
const dates = ['2026-11-06', '2026-11-07', '2026-12-04', '2026-12-05', ''];
const purchases = dates.map(purchased_at => ({purchased_at}));
const today = new Date(2026, 11, 4);
assert.deepEqual(homePurchases(purchases, 'month', today).map(row => row.purchased_at), ['2026-12-04']);
assert.deepEqual(homePurchases(purchases, 'weeks', today).map(row => row.purchased_at), ['2026-11-07', '2026-12-04']);
assert.equal(homePurchases(purchases, 'all', today).length, dates.length);

const previewName = {value: 'Printed apple'};
const previewButton = {setAttribute(key, value) { this[key] = value; }};
const previewRow = {
  dataset: {},
  querySelector: selector => selector === '.item-name input' ? previewName : previewButton,
};
const fields = Object.fromEntries(
  ['merchant', 'purchased_at', 'street', 'city', 'state', 'zip_code', 'total', 'tax'].map(
    name => [name, {value: ''}]
  )
);
const previewContext = vm.createContext({
  previewRow, reviewFormDirty: false,
  document: {
    querySelector: selector => selector === '#review-form' ? {elements: fields} : {},
    querySelectorAll: () => [previewRow],
  },
  setCatalogCandidate() {}, updateLocationSummary() {}, updateFieldAttention() {},
  updateReceiptCheck() {}, updateConfirmButton() {},
});
vm.runInContext(
  extract('function updateItemNamePreview(', 'function setItemExpanded(') +
  extract('function applySuggestions(', 'async function startCatalogLookup(') +
  "\napplySuggestions({status: 'needs_review', suggestions: {items: [{name: 'Honeycrisp Apples'}]}});",
  previewContext,
);
assert.equal(previewName.value, 'Honeycrisp Apples');
assert.equal(previewButton.textContent, 'Honeycrisp Apples');
assert.equal(previewButton['aria-label'], 'Edit Honeycrisp Apples');

async function checkReceiptBatch() {
  const events = [];
  const opened = [];
  const control = {disabled: false};
  const duplicate = new Error('Already uploaded');
  duplicate.details = {code: 'duplicate_photo', receipt_id: 'one'};
  let finishSecond;
  let startedSecond;
  const secondInFlight = new Promise(resolve => { startedSecond = resolve; });
  const secondResponse = new Promise(resolve => { finishSecond = resolve; });
  const context = vm.createContext({
    maxPhotoSize: 10,
    currentPage: {name: 'home'},
    receiptOpenVersion: 0,
    dialog: {open: false},
    document: {querySelector: () => control},
    uploadForm: {querySelectorAll: () => []},
    views: {home: {hidden: true}, receipts: {hidden: true}},
    openReceipt: async id => { opened.push(id); },
    renderReceiptBatch: () => {},
    readFile: async file => file.name,
    request: async (url, options) => {
      assert.equal(url, '/api/receipts');
      assert.equal(options.method, 'POST');
      const payload = JSON.parse(options.body);
      assert.deepEqual(Object.keys(payload), ['receipt_image']);
      switch (payload.receipt_image) {
        case 'first': return {id: 'one'};
        case 'second': startedSecond(); return secondResponse;
        case 'duplicate': throw duplicate;
        default: throw new Error('Offline');
      }
    },
  });
  vm.runInContext(
    extract('async function uploadReceiptBatchEntries(', 'batchNext.addEventListener('),
    context,
  );
  const entries = ['first', 'second', 'duplicate', 'offline', 'oversize'].map(name => ({
    file: {name, size: name === 'oversize' ? 11 : 1},
    state: 'waiting',
  }));
  const uploadEntries = context.uploadReceiptBatchEntries;
  context.uploadReceiptBatchEntries = (photos, update) => uploadEntries(photos, entry => {
    events.push([entry.file.name, entry.state]);
    update(entry);
  });
  const complete = context.runReceiptBatch(entries, true);
  await secondInFlight;
  try {
    assert.deepEqual(events, [['first', 'uploading'], ['first', 'new'], ['second', 'uploading']]);
    assert.equal(entries[0].id, 'one');
    assert.equal(entries[1].id, undefined);
    assert.deepEqual(opened, ['one']);
    assert.equal(control.disabled, true);
  } finally {
    finishSecond({id: 'two', warning: 'Saved; processing is unavailable'});
  }
  await complete;
  assert.deepEqual(entries.map(entry => entry.state), ['new', 'new', 'duplicate', 'failed', 'failed']);
  assert.equal(entries[1].warning, 'Saved; processing is unavailable');
  assert.equal(entries[2].id, 'one');
  assert.equal(entries[3].warning, 'Offline');
  assert.equal(entries[4].warning, 'Image is over 15 MB.');
  assert.deepEqual(opened, ['one']);
  assert.equal(control.disabled, false);
}

module.exports = checkReceiptBatch().then(() => {
  console.log('Grocery frontend forecast, merge, Home period, and batch checks passed.');
});
