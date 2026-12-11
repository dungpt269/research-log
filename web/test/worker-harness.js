/* Worker harness for tests: evaluates src/worker.js in a vm context with stubbed browser globals. */
'use strict';
var vm = require('vm');
var fs = require('fs');
var SRC = require('path').join(__dirname, '..', 'src') + '/';
var P = require(SRC + 'parser.js');
var A = require(SRC + 'analyze.js');
var perf = require('perf_hooks').performance;
function FakeChannel() {
  var p1 = { onmessage: null };
  var p2 = { postMessage: function () { setImmediate(function () { p1.onmessage && p1.onmessage({}); }); } };
  this.port1 = p1; this.port2 = p2;
}
function make() {
  var posted = [];
  var ctx = {
    LogParser: P, LogAnalyzer: A, MessageChannel: FakeChannel, performance: perf,
    TextEncoder: TextEncoder, TextDecoder: TextDecoder, console: console, Promise: Promise,
    self: { postMessage: function (m) { posted.push(m); } }, setImmediate: setImmediate,
  };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(SRC + 'worker.js', 'utf8'), ctx, { filename: 'worker.js' });
  ctx.posted = posted;
  // mimic load() without streams: files = [{name, text, source}]
  ctx.fakeLoad = function (files, spans) {
    var st = new P.Store();
    var fp = null;
    files.forEach(function (f, k) {
      var bytes = new TextEncoder().encode(f.text);
      st.files.push({ name: f.name, size: bytes.length, lastModified: 0, gz: false, first: P.firstTimestamp(bytes), bytes: bytes, buf: bytes, source: f.source || 0 });
      fp = P.createFileParser(st, k);
      fp.feed(bytes, bytes.length, true);
    });
    vm.runInContext('(function(st, fp, spans){ analyzeOpts = {spans: spans}; tailParser = fp; store = st;' +
      'analyzer = new A.Analyzer(store, analyzeOpts).process(0, store.n); result = analyzer.result(); resetCaches(); buildOrder(); return summary({}); })', ctx)(st, fp, spans);
  };
  ctx.blob = function (text) { var b = new TextEncoder().encode(text); return { arrayBuffer: function () { return Promise.resolve(b.buffer.slice(b.byteOffset, b.byteOffset + b.length)); } }; };
  ctx.run = function (code) { return vm.runInContext(code, ctx); };
  return ctx;
}
function ts(sec) { var d = new Date(Date.UTC(2026, 0, 1) + sec * 1000); return d.toISOString().replace('T', ' ').replace('Z', ''); }
function line(sec, lv, th, cls, msg) { return ts(sec) + '  ' + (lv.length === 4 ? lv + ' ' : lv) + ' 100 --- [' + th + '] ' + cls + ' : ' + msg; }
module.exports = { make: make, line: line, ts: ts };
