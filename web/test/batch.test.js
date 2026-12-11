/*
 * START/END spans (#8): LogUtil functions and batch strategy runs.
 * Run with: node test/batch.test.js [service-batch log directory]
 */
'use strict';
var assert = require('assert');
var fs = require('fs');
var path = require('path');
var zlib = require('zlib');
var H = require('./harness.js');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');
var test = H.test;

function storeOf(text) {
  var store = new P.Store();
  var bytes = new Uint8Array(Buffer.from(text, 'utf8'));
  store.files.push({ name: 'fixture.log', bytes: bytes });
  P.parseFile(store, 0, bytes);
  return store;
}

function line(t, lv, th, cls, msg) {
  return '2026-07-01 00:00:' + t + '  ' + lv + ' 4242 --- [' + th + '] ' + cls + ' : ' + msg + '\n';
}
var U = 'jp.ensemble.servicebatch.util.LogUtil   ';
var S10 = 'j.e.s.strategy.impl.StrategyB010         ';

var fixture =
  line('01.000', ' INFO', 'scheduling-1', U, 'TSO - TSO_03 ==========>START-executeTSO03<==========') +
  line('01.100', ' INFO', 'scheduling-2', S10, '*** Start execute') +
  line('01.200', ' INFO', 'scheduling-1', U, 'TSO - TSO_03 ==========>START-saveLogFile<==========') + // nested
  line('01.300', 'ERROR', 'scheduling-1', 'j.e.s.common.client.tso.TsoClient', 'RestClient error calling TSO API') +
  line('01.400', 'ERROR', 'scheduling-3', 'j.e.s.Other', 'error on another thread, not counted') +
  line('01.500', ' INFO', 'scheduling-1', U, 'TSO - TSO_03 ==========>END-saveLogFile<==========') +
  line('02.000', ' INFO', 'scheduling-1', U, 'TSO - TSO_03 ==========>END-executeTSO03<==========') +
  line('02.500', ' INFO', 'scheduling-2', S10, '*** End execute') +
  line('03.000', ' INFO', 'scheduling-1', U, 'RIKEN - RIKEN_01 ==========>START-executeRiken01<==========') + // never ends
  line('03.100', ' INFO', 'scheduling-4', U, 'RIKEN - RIKEN_01 ==========>END-executeRiken01<==========') + // other thread
  line('04.000', ' INFO', 'qtp-1', U, 'DREAM - 11111111-2222-4333-8444-555555555555 ==========>START-validate<==========') +
  line('04.080', ' INFO', 'qtp-1', U, 'DREAM - 11111111-2222-4333-8444-555555555555 ==========>END-validate<==========');

test('START/END pairs on the same thread become spans; nesting, other threads and open runs', function () {
  var st = storeOf(fixture);
  var res = A.analyze(st);
  var by = {};
  res.spans.forEach(function (s) { by[s.group + '/' + s.fn] = s; });
  assert.deepStrictEqual(Object.keys(by).sort(),
    ['DREAM/validate', 'RIKEN/executeRiken01', 'StrategyB010/execute', 'TSO/executeTSO03', 'TSO/saveLogFile']);
  assert.strictEqual(by['TSO/executeTSO03'].dur, 1000);
  assert.strictEqual(by['TSO/executeTSO03'].nErr, 1, 'only the error of its own thread');
  assert.strictEqual(by['TSO/executeTSO03'].status, 'error');
  assert.strictEqual(by['TSO/saveLogFile'].dur, 300);
  assert.strictEqual(by['TSO/saveLogFile'].key, 'TSO_03');
  assert.strictEqual(by['StrategyB010/execute'].status, 'ok');
  assert.strictEqual(by['StrategyB010/execute'].dur, 1400);
  assert.strictEqual(by['RIKEN/executeRiken01'].status, 'open', 'END on another thread does not close it');
  assert.strictEqual(by['DREAM/validate'].dur, 80);
});

test('custom patterns, invalid lines reported', function () {
  var st = storeOf(line('01.000', ' INFO', 'a', 'X', 'begin job7') + line('02.000', ' INFO', 'a', 'X', 'finish job7'));
  var res = A.analyze(st, { spans: '# comment\n^begin (\\w+)$ => ^finish (\\w+)$\nno arrow here\n( => x' });
  assert.strictEqual(res.spans.length, 1);
  assert.strictEqual(res.spans[0].fn, 'job7');
  assert.strictEqual(res.spans[0].group, 'X');
  assert.strictEqual(res.spanErrors.length, 2);
});

var apiLog = 'D:/project/ensemble/logs/spring.log';
if (fs.existsSync(apiLog)) {
  test('open LogUtil steps of an API request: distinct, not duplicated by a second result()', function () {
    var b = fs.readFileSync(apiLog);
    var st = new P.Store();
    var bytes = new Uint8Array(b.buffer, b.byteOffset, b.length);
    st.files.push({ name: 'spring.log', bytes: bytes });
    P.parseFile(st, 0, bytes);
    var an = new A.Analyzer(st, {});
    an.process(0, st.n);
    an.result();
    var res = an.result();
    // every request: its open steps are distinct and open (no id of the real log is written in this file)
    var withOpen = res.requests.filter(function (q) { return q.openSteps && q.openSteps.length; });
    assert.ok(withOpen.length, 'a request with open steps');
    withOpen.forEach(function (r) {
      var ids = r.steps.concat(r.openSteps);
      assert.strictEqual(new Set(ids).size, ids.length, 'no step twice');
      r.openSteps.forEach(function (id) { assert.strictEqual(res.spans[id].status, 'open'); });
    });
    res.spans.forEach(function (sp, k) { assert.strictEqual(sp.id, k); });
  });
}

var dir = process.argv[2] || 'D:/project/ensemble/service-batch/logs';
if (fs.existsSync(dir)) {
  console.log('real batch logs in ' + dir);
  var real = new P.Store();
  fs.readdirSync(dir)
    .filter(function (f) { return /\.log(\.|$)|\.gz$/.test(f); })
    .map(function (f) {
      var b = fs.readFileSync(path.join(dir, f));
      if (b[0] === 0x1f && b[1] === 0x8b) b = zlib.gunzipSync(b);
      return { name: f, bytes: new Uint8Array(b.buffer, b.byteOffset, b.length) };
    })
    .sort(function (a, b) { return P.firstTimestamp(a.bytes) - P.firstTimestamp(b.bytes); })
    .forEach(function (f) {
      real.files.push(f);
      P.parseFile(real, real.files.length - 1, f.bytes);
    });
  var t0 = Date.now();
  var res = A.analyze(real);
  console.log('  ' + real.n + ' entries, ' + res.spans.length + ' spans, analyzed in ' + (Date.now() - t0) + ' ms');
  test('real batch log has TSO and RIKEN runs with sane durations', function () {
    var groups = {};
    res.spans.forEach(function (s) {
      groups[s.group] = (groups[s.group] || 0) + 1;
      if (s.status !== 'open') assert.ok(s.dur >= 0, 'negative duration ' + JSON.stringify(s));
    });
    assert.ok(groups.TSO > 100, JSON.stringify(groups));
    assert.ok(groups.RIKEN > 100, JSON.stringify(groups));
    console.log('       ' + JSON.stringify(groups));
  });
}

H.done();
