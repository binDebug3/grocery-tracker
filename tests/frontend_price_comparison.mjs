/** Verify existing receipts produce conservative historical comparisons. */
import assert from 'node:assert/strict';
import {priceObservation, previousPurchases, expectedPrice, matchesProduct} from '../static/price-comparison.js';

const receipt = {merchant: 'Store', street: '123 Main', city: 'Provo', state: 'UT'};
const line = {name: 'Eggs', raw_name: 'BRAND A EGGS 12', item_code: '123',
  comparison_quantity: 1, comparison_unit: 'each', price_cents: 400};
const observation = (date, changes = {}, location = {}) => priceObservation(
  {...receipt, purchased_at: date, ...location}, {...line, ...changes},
);
const historical = ['2026-10-18', '2026-11-02', '2026-11-21'].map(date => observation(date));
const current = observation('2026-12-10', {price_cents: 500});
assert.equal(current.comparable, true, 'Existing lines need no new confirmation or county');
assert.equal(expectedPrice(current, historical).price, 400);
assert.equal(expectedPrice(current, historical).count, 3);
assert.equal(previousPurchases(current, historical.slice(0, 1)).length, 1);
assert.equal(expectedPrice(current, historical.slice(0, 1)), null, 'One date supplies a last price only');
assert.equal(expectedPrice(current, [historical[0], historical[0], historical[0]]), null);
assert.equal(expectedPrice(current, [current, observation('2026-12-11')]), null);
assert.equal(expectedPrice(current, historical.map(item => ({...item, branch: 'another'}))), null);
assert.equal(matchesProduct(current, observation('2026-12-01', {item_code: '999'})), false);
assert.equal(matchesProduct(current, observation('2026-12-01', {}, {merchant: 'Other store'})), false);
const printed = observation('2026-12-10', {item_code: ''});
assert.equal(printed.comparable, true);
assert.equal(matchesProduct(printed, observation('2026-12-01', {item_code: '', raw_name: 'BRAND B EGGS 12'})), false);
assert.equal(observation('2026-12-01', {comparison_quantity: null}).comparable, false);
assert.equal(observation('2026-12-01', {}, {street: ''}).comparable, false);
const ounces = observation('2026-12-01', {comparison_quantity: 16, comparison_unit: 'oz'});
const pounds = observation('2026-12-01', {comparison_quantity: 1, comparison_unit: 'lb'});
assert.equal(ounces.price, pounds.price);
assert.equal(matchesProduct(ounces, pounds), true);
assert.equal(observation('2026-12-01', {category: 'Fruit'}).comparable, false, 'Loose produce needs known weight or confirmed package details');
console.log('Price comparison regressions passed');
