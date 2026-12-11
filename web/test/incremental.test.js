/*
 * Streaming parse and incremental analysis ("Theo dõi") must give the same result as a one-shot parse + analyze.
 * Run with: node test/incremental.test.js [log directory]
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

var dir = process.argv[2] || 'D:/project/ensemble/logs';
if (!fs.existsSync(dir)) {
  console.log('skipped: ' + dir + ' not found');
  H.done();
  return;
}

var files = fs.readdirSync(dir)
  .filter(function (f) { return /\.log(\.|$)|\.gz$/.test(f); })
  .map(function (f) {
    var b = fs.readFileSync(path.join(dir, f));
    if (b[0] === 0x1f && b[1] === 0x8b) b = zlib.gunzipSync(b);
    return { name: f, bytes: new Uint8Array(b.buffer, b.byteOffset, b.length) };
  })
  .sort(function (a, b) { return P.firstTimestamp(a.bytes) - P.firstTimestamp(b.bytes); });

function oneShot() {
  var st = new P.Store();
  files.forEach(function (f) {
    st.files.push({ name: f.name, bytes: f.bytes });
    P.parseFile(st, st.files.length - 1, f.bytes);
  });
  return { store: st, res: A.analyze(st) };
}

// deterministic pseudo random
var seed = 12345;
function rnd(n) {
  seed = (seed * 1103515245 + 12345) & 0x7fffffff;
  return seed % n;
}

function fingerprint(st, res) {
  return {
    n: st.n,
    levels: res.levelCounts,
    requests: res.requests.map(function (r) { return [r.id, r.status, r.dur, r.lines.length, r.nErr, r.user, r.path].join('|'); }).sort(),
    groups: res.groups.map(function (g) { return [g.key, g.count, g.lines, g.reqs].join('|'); }).sort(),
    lifecycle: res.lifecycle.map(function (e) { return [e.type, e.ts, e.pid, e.newErrors].join('|'); }),
    apis: res.apis.map(function (a) { return [a.key, a.count, a.p95, a.errors].join('|'); }).sort(),
    spans: res.spans.map(function (s) { return [s.group, s.key, s.fn, s.start, s.dur, s.status, s.nErr].join('|'); }).sort(),
    missing: Array.from(res.missing.values()).map(function (m) { return m.key + ':' + m.count; }).sort(),
  };
}

/** Offset of the next header line at or after p (end of the bytes when none). */
function nextEntryStart(b, p) {
  while (p < b.length) {
    var nl = b.indexOf(10, p);
    if (nl < 0) return b.length;
    p = nl + 1;
    if (b[p] >= 48 && b[p] <= 57 && b[p + 4] === 45) return p;
  }
  return b.length;
}

var base = oneShot();
var want = fingerprint(base.store, base.res);

test('streaming parse in random chunks gives the same entries', function () {
  var st = new P.Store();
  files.forEach(function (f) {
    st.files.push({ name: f.name, bytes: f.bytes });
    var fp = P.createFileParser(st, st.files.length - 1);
    var avail = 0;
    while (avail < f.bytes.length) {
      avail = Math.min(f.bytes.length, avail + 1 + rnd(70000));
      fp.feed(f.bytes, avail, false);
    }
    fp.feed(f.bytes, f.bytes.length, true);
  });
  assert.strictEqual(st.n, base.store.n);
  for (var i = 0; i < st.n; i++) {
    if (st.start[i] !== base.store.start[i] || st.end[i] !== base.store.end[i] || st.ts[i] !== base.store.ts[i] ||
        st.line[i] !== base.store.line[i]) {
      assert.fail('entry ' + i + ' differs');
    }
  }
  assert.deepStrictEqual(fingerprint(st, A.analyze(st)), want);
});

test('tailing the newest file (append + incremental analysis) matches a full analysis', function () {
  var last = files[files.length - 1];
  [0.2, 0.5, 0.83].forEach(function (frac) {
    var st = new P.Store();
    var parsers = [];
    files.forEach(function (f, k) {
      st.files.push({ name: f.name, bytes: f.bytes });
      var fp = P.createFileParser(st, k);
      parsers.push(fp);
      if (k < files.length - 1) fp.feed(f.bytes, f.bytes.length, true);
    });
    // the newest file is read up to an arbitrary byte (often in the middle of a line), like a log being written
    var cut = Math.floor(last.bytes.length * frac);
    var fp = parsers[parsers.length - 1];
    fp.feed(last.bytes, cut, true);
    var an = new A.Analyzer(st).process(0, st.n);
    var full = 0, incremental = 0;
    var avail = cut;
    while (avail < last.bytes.length) {
      avail = Math.min(last.bytes.length, avail + 1 + rnd(20000));
      // loggers write whole entries: most appends end after a complete entry, some in the middle of a line
      if (rnd(10) < 8) avail = nextEntryStart(last.bytes, avail);
      var oldN = st.n;
      var oldEnd = oldN ? st.end[oldN - 1] : 0;
      fp.feed(last.bytes, avail, true);
      var r = A.continueAnalysis(an, oldN, oldEnd);
      an = r.analyzer;
      if (r.full) full++;
      else incremental++;
    }
    assert.deepStrictEqual(fingerprint(st, an.result()), want, 'cut at ' + frac);
    assert.ok(incremental > 0, 'some appends were incremental');
    console.log('       cut ' + frac + ': ' + incremental + ' incremental, ' + full + ' full re-analyses');
  });
});

H.done();
