/* worker.js in a Node vm (test/worker-harness.js): fixes from the code review. Run with: node test/worker.test.js */
'use strict';
var assert = require('assert');
var H = require('./harness.js');
var W = require('./worker-harness.js');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');

var RID = '11111111-2222-4333-8444-555555555555';
var LS = 'j.e.apiserver.config.LoggingService';
var U = 'j.e.common.LogUtil';

function append(w, name, before, text, extra) {
  var all = Buffer.byteLength(before);
  return w.run('append')(Object.assign({
    name: name, from: all, size: all + Buffer.byteLength(text), lastModified: 1, blob: w.blob(text),
  }, extra || {}));
}

var cases = [];
function test(name, fn) { cases.push([name, fn]); }

test('append after a line that lacked its newline equals a one-shot analysis', async function () {
  var part1 = W.line(1, 'INFO', 'qtp-1', LS, '') + '\nLOGGING REQUEST---\n[REQUEST-ID]: ' + RID + '\n[METHOD]: GET\n[PATH]: /x\n' +
    W.line(2, 'ERROR', 'qtp-1', U, 'DREAM - ' + RID + ' failed');
  var part2 = '\n' + W.line(3, 'INFO', 'qtp-1', LS, '') + '\nLOGGING RESPONSE---\n[REQUEST-ID]: ' + RID + '\n[STATUS]: 500\n';
  var w = W.make();
  w.fakeLoad([{ name: 'app.log', text: part1 }]);
  await append(w, 'app.log', part1, part2);
  var r = w.run('result.requests[0]');
  var st = new P.Store();
  var b = new TextEncoder().encode(part1 + part2);
  st.files.push({ name: 'app.log', bytes: b });
  P.parseFile(st, 0, b);
  var full = A.analyze(st).requests[0];
  assert.deepStrictEqual(r.lines, full.lines);
  assert.strictEqual(r.nErr, full.nErr);
});

test('append refuses bytes when the file was rewritten before "from"', async function () {
  var t1 = W.line(1, 'INFO', 'm', 'X', 'aaaa') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 'a.log', text: t1 }]);
  var other = W.line(1, 'INFO', 'm', 'X', 'bbbb') + '\n';
  var res = await append(w, 'a.log', t1, 'more\n', { head: w.blob(other.slice(-20)) });
  assert.strictEqual(res.needFull, true);
  var ok = await append(w, 'a.log', t1, W.line(2, 'INFO', 'm', 'X', 'c') + '\n', { head: w.blob(t1.slice(-20)) });
  assert.ok(!ok.needFull);
  assert.strictEqual(ok.n, 2);
});

test('span ids stay the same when an append closes another span', async function () {
  var t1 = W.line(1, 'INFO', 's-1', U, 'TSO - K1 ==========>START-jobA<==========') + '\n' +
    W.line(2, 'INFO', 's-2', U, 'TSO - K2 ==========>START-jobB<==========') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 'b.log', text: t1 }]);
  var sel = w.run('spanQuery')({ filter: {} }).rows.find(function (r) { return r.fn === 'jobA'; });
  await append(w, 'b.log', t1, W.line(3, 'INFO', 's-2', U, 'TSO - K2 ==========>END-jobB<==========') + '\n');
  assert.strictEqual(w.run('spanDetail')({ span: sel.id }).span.fn, 'jobA');
});

test('class filter /x/g matches like /x/', async function () {
  var text = ['AService', 'BService', 'CService', 'DService'].map(function (c, k) { return W.line(k, 'INFO', 'm', 'p.' + c, 'x'); }).join('\n') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 'c.log', text: text }]);
  var q = w.run('query');
  var all = [true, true, true, true, true];
  assert.strictEqual((await q({ filter: { levels: all, cls: '/Service/g' } })).total, 4);
});

test('error groups: range counts and the group filter see every occurrence, not the first 5000', async function () {
  var lines = [];
  for (var k = 0; k < 6000; k++) lines.push(W.line(k, 'WARN', 't' + (k % 7), 'X', 'disk almost full'));
  lines.push(W.line(90000, 'WARN', 't1', 'X', 'disk almost full'));
  var w = W.make();
  w.fakeLoad([{ name: 'd.log', text: lines.join('\n') + '\n' }]);
  var lateFrom = Date.UTC(2026, 0, 1) + 80000 * 1000;
  var g = w.run('groupsIn')(lateFrom, Infinity);
  assert.strictEqual(g.length, 1);
  assert.strictEqual(g[0].count, 1);
  var res = await w.run('query')({ filter: { levels: [true, true, true, true, true], group: g[0].key } });
  assert.strictEqual(res.total, 6001);
});

test('regex finds a match far inside a long entry with few or many candidates alike', async function () {
  var big = W.line(1, 'ERROR', 'm', 'X', 'start') + '\n' + new Array(20000).join('filler line of a long stack trace\n') + 'NEEDLE\n';
  var w = W.make();
  w.fakeLoad([{ name: 'e.log', text: big + W.line(2, 'INFO', 'm', 'X', 'other') + '\n' }]);
  var q = w.run('query');
  assert.strictEqual((await q({ filter: { levels: [true, true, true, true, true], text: 'NEEDLE', regex: true } })).total, 1);
  assert.strictEqual((await q({ filter: { levels: [false, false, false, false, true], text: 'NEEDLE', regex: true } })).total, 1);
});

test('entry() of an index from older data is refused', function () {
  var w = W.make();
  w.fakeLoad([{ name: 'f.log', text: W.line(1, 'INFO', 'm', 'X', 'a') + '\n' }]);
  assert.throws(function () { w.run('entry')({ i: 5 }); }, /nạp lại/);
});


function lineP(sec, lv, pid, th, cls, msg) { return W.line(sec, lv, th, cls, msg).replace(' 100 --- ', ' ' + pid + ' --- '); }

test('two processes writing in turn during a handover are one restart, not one per switch', function () {
  var t = [lineP(1, 'INFO', 11, 'main', 'X', 'a'), lineP(2, 'INFO', 22, 'main', 'X', 'b'), lineP(3, 'INFO', 11, 'main', 'X', 'c'),
    lineP(4, 'INFO', 22, 'main', 'X', 'd'), lineP(5, 'INFO', 11, 'main', 'X', 'e')].join('\n') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 'r.log', text: t }]);
  assert.strictEqual(w.run('result.lifecycle').filter(function (e) { return e.type === 'restart'; }).length, 1);
});

test('a span is not marked error by an ERROR of another process on a thread of the same name', function () {
  var t = [lineP(1, 'INFO', 11, 'scheduling-1', U, 'TSO - K ==========>START-jobA<=========='),
    lineP(2, 'ERROR', 22, 'scheduling-1', 'X', 'boom in the new process'),
    lineP(3, 'INFO', 11, 'scheduling-1', U, 'TSO - K ==========>END-jobA<==========')].join('\n') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 's.log', text: t }]);
  assert.strictEqual(w.run('result.spans[0].status'), 'ok');
});

test('ERROR lines of different classes logged together on one thread are one incident', function () {
  var t = [W.line(1, 'ERROR', 'job', 'p.TsoClient', 'call failed'), W.line(1, 'ERROR', 'job', 'p.StrategyTSO03', 'step failed'),
    W.line(9, 'ERROR', 'job', 'p.StrategyTSO03', 'step failed')].join('\n') + '\n';
  var w = W.make();
  w.fakeLoad([{ name: 'i.log', text: t }]);
  var g = w.run('groupsIn')(0, 0);
  var byCls = {};
  g.forEach(function (x) { byCls[x.cls] = x; });
  assert.strictEqual(byCls['p.TsoClient'].count, 1);
  assert.strictEqual(byCls['p.TsoClient'].lines, 2);
  assert.strictEqual(byCls['p.StrategyTSO03'].count, 1); // the later one stands alone
});

test('histogram of a range counts only the entries inside it', function () {
  var lines = [];
  for (var k = 0; k < 600; k++) lines.push(W.line(k * 10, 'INFO', 'm', 'X', 'x'));
  var w = W.make();
  w.fakeLoad([{ name: 'h.log', text: lines.join('\n') + '\n' }]);
  var base = Date.UTC(2026, 0, 1);
  var from = base + 1234 * 1000, to = base + 4321 * 1000;
  var h = w.run('A.histogram')(w.run('store'), null, from, to, 240);
  var tot = 0;
  for (var q = 0; q < h.counts.length; q++) tot += h.counts[q];
  var inRange = 0;
  for (k = 0; k < 600; k++) if (base + k * 10000 >= from && base + k * 10000 <= to) inRange++;
  assert.strictEqual(tot, inRange);
});

test('error group row of a time range: lines, days and requests are those of the range', function () {
  var t = [];
  for (var k = 0; k < 3; k++) t.push(W.line(k * 100, 'WARN', 't' + k, 'X', 'disk full'));
  t.push(W.line(90000, 'WARN', 't9', 'X', 'disk full'));
  var w = W.make();
  w.fakeLoad([{ name: 'g.log', text: t.join('\n') + '\n' }]);
  var base = Date.UTC(2026, 0, 1);
  var g = w.run('groupsIn')(base + 80000e3, base + 100000e3)[0];
  assert.strictEqual(g.count, 1);
  assert.strictEqual(g.lines, 1);
  assert.strictEqual(JSON.stringify(g.days.map(function (d) { return d[1]; })), '[1]');
});

(async function () {
  for (var k = 0; k < cases.length; k++) {
    var err = null;
    try { await cases[k][1](); } catch (e) { err = e; }
    H.test(cases[k][0], function () { if (err) throw err; });
  }
  H.done();
})();
