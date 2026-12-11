/* P5: the windowed regex scan marks exactly the entries a one-entry-at-a-time test finds. */
'use strict';
var assert = require('assert');
var fs = require('fs');
var path = require('path');
var zlib = require('zlib');
var H = require('./harness.js');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');

function storeOf(buf) {
  var st = new P.Store();
  var bytes = new Uint8Array(buf.buffer, buf.byteOffset, buf.length);
  st.files.push({ name: 'x.log', bytes: bytes });
  P.parseFile(st, 0, bytes);
  return st;
}

function compare(st, patterns, window) {
  patterns.forEach(function (q) {
    var one = new RegExp(q, 'im');
    var expect = [];
    for (var i = 0; i < st.n; i++) if (one.test(st.text(i))) expect.push(i);
    var marks = new Uint8Array(st.n);
    var re = new RegExp(q, 'gim');
    for (var a = 0; a < st.n; a += window) A.regexWindow(st, re, a, Math.min(st.n, a + window), marks);
    var got = [];
    for (i = 0; i < st.n; i++) if (marks[i]) got.push(i);
    assert.deepStrictEqual(got, expect, q);
  });
}

function line(t, msg) { return '2026-07-01 00:00:0' + t + '.000  INFO 1 --- [m] x.Y : ' + msg + '\n'; }

H.test('fixture with multi-byte text, line anchors and matches across entries', function () {
  var text = '\ufeff' + line(1, '患者 😀 名前 test=abc') + line(2, 'after 😀😀 患者 tail\n  at jp.ensemble.X.y(X.java:1)') +
    line(3, 'abc') + line(4, 'xyz 😀');
  var st = storeOf(Buffer.from(text, 'utf8'));
  [1, 2, 3].forEach(function (w) {
    compare(st, ['患者', '😀 \\S+ test', 'tail$', '^\\s*at jp', 'abc[\\s\\S]*xyz', '^2026', 'X\\.java:\\d\\)$', 'z 😀$', '(?:)'], w);
  });
});

H.test('trailing spaces and lookbehind: windowed scan equals the one-entry search', function () {
  var text = line(1, 'request failed: Timeout   ') + line(2, 'ok\r') + line(3, 'Timeout') + line(4, 'after');
  var st = storeOf(Buffer.from(text, 'utf8'));
  [1, 2, 4].forEach(function (w) { compare(st, ['Timeout$', 'ok$', '(?<=\\n)2026', '(?<!x)after$'], w); });
});

var dir = 'D:/project/ensemble/logs';
if (fs.existsSync(dir)) {
  H.test('real API logs', function () {
    var f = fs.readdirSync(dir).filter(function (n) { return /\.gz$/.test(n); })[0];
    var st = storeOf(zlib.gunzipSync(fs.readFileSync(path.join(dir, f))));
    compare(st, ['PATIENT_E\\d+', '^\\[REQUEST-ID\\]', 'E\\d{4}', '\\}$', 'Exception: .*not'], 500);
  });
}

H.done();
