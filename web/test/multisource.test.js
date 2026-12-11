/* Several log sources (#9): a source switch is not a restart. Run with: node test/multisource.test.js */
'use strict';
var assert = require('assert');
var H = require('./harness.js');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');

function line(t, pid, msg) {
  return '2026-07-01 00:00:' + t + '  INFO ' + pid + ' --- [main] x.Y : ' + msg + '\n';
}

function storeOf(parts) {
  var store = new P.Store();
  parts.forEach(function (p, k) {
    var bytes = new Uint8Array(Buffer.from(p.text, 'utf8'));
    store.files.push({ name: 'f' + k + '.log', bytes: bytes, source: p.source });
    P.parseFile(store, k, bytes);
  });
  return store;
}

H.test('restarts are counted per source', function () {
  var api = line('01.000', 100, 'a') + line('02.000', 100, 'b') + line('05.000', 101, 'api restarted');
  var batch = line('01.500', 200, 'c') + line('03.000', 200, 'd');
  var two = A.analyze(storeOf([{ text: api, source: 0 }, { text: batch, source: 1 }]));
  var restarts = two.lifecycle.filter(function (e) { return e.type === 'restart'; });
  assert.deepStrictEqual(restarts.map(function (e) { return [e.source, e.prevPid, e.pid]; }), [[0, 100, 101]]);
  // the same files as one source: the pid change between them counts
  var one = A.analyze(storeOf([{ text: api, source: 0 }, { text: batch, source: 0 }]));
  assert.strictEqual(one.lifecycle.filter(function (e) { return e.type === 'restart'; }).length, 2);
});

H.done();
