/* Regressions found in the code review (parser + analyzer). Run with: node test/review.test.js */
'use strict';
var assert = require('assert');
var H = require('./harness.js');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');
var test = H.test;

function storeOf(parts) {
  var store = new P.Store();
  parts.forEach(function (p, k) {
    var bytes = p instanceof Uint8Array ? p : new Uint8Array(Buffer.from(p.text != null ? p.text : p, 'utf8'));
    store.files.push({ name: 'f' + k + '.log', bytes: bytes, source: p.source || 0 });
    P.parseFile(store, k, bytes);
  });
  return store;
}
function line(day, t, lv, pid, th, cls, msg) {
  return '2024-01-0' + day + ' ' + t + '.000 ' + lv + ' ' + pid + ' --- [' + th + '] ' + cls + ' : ' + msg + '\n';
}

test('ERROR lines of LoggingService that are not request blocks become error groups', function () {
  var res = A.analyze(storeOf([line(1, '10:00:00', 'ERROR', 1, 'x', 'c.LoggingService', 'Failed to read request body')]));
  assert.strictEqual(res.groups.length, 1);
});

test('literalOf never returns text the regex does not require', function () {
  ['^foo(?=bar)', '^(abc)?def$', '^\\x41BCD', '(?<grp>x)yz', '(ab)\\1cdef', 'a|bcd'].forEach(function (r) {
    assert.strictEqual(A.literalOf(r), '', r);
  });
  assert.strictEqual(A.literalOf('^(\\S+) - (\\S+) =+>START-(\\S+?)<=+$'), '>START-');
  var st = storeOf([line(1, '10:00:00', 'INFO', 1, 'm', 'X', 'foobar') + line(1, '10:00:01', 'INFO', 1, 'm', 'X', 'foobaz')]);
  assert.strictEqual(A.analyze(st, { spans: '^(foo)(?=bar) => ^(foo)baz$' }).spans.length, 1);
});

test('ISO timestamps with a zone are headers (wall clock kept)', function () {
  var st = storeOf(['2024-01-01T10:00:00.000+09:00  INFO 1 --- [main] c.A : hi\n2024-01-01T10:00:01.000Z  INFO 1 --- [main] c.A : z\n']);
  assert.strictEqual(st.n, 2);
  assert.strictEqual(st.ts[0], Date.UTC(2024, 0, 1, 10, 0, 0));
});

test('BOM: firstTimestamp and a BOM that arrives after an empty final feed', function () {
  var bom = Buffer.concat([Buffer.from([0xef, 0xbb, 0xbf]), Buffer.from(line(1, '10:00:00', 'INFO', 1, 'm', 'X', 'a'))]);
  assert.strictEqual(P.firstTimestamp(new Uint8Array(bom)), Date.UTC(2024, 0, 1, 10, 0, 0));
  var st = new P.Store();
  st.files.push({ name: 'x', bytes: new Uint8Array(0) });
  var fp = P.createFileParser(st, 0);
  fp.feed(new Uint8Array(0), 0, true);
  var buf = new Uint8Array(bom);
  st.files[0].bytes = buf;
  fp.feed(buf, buf.length, true);
  assert.strictEqual(st.n, 1);
});

test('non-ASCII thread names are decoded as UTF-8', function () {
  var st = storeOf([line(1, '10:00:00', 'INFO', 1, 'スレッド-1', 'X', 'a')]);
  assert.strictEqual(st.threads.list[st.thread[0]], 'スレッド-1');
});

test('several sources: group first/last by time, spans and incidents not paired across sources', function () {
  var a = { text: line(2, '10:00:00', 'ERROR', 1, 'main', 'X', 'boom') + line(2, '10:00:00', 'INFO', 1, 'main', 'S', '*** Start execute'), source: 0 };
  var b = { text: line(1, '09:00:00', 'ERROR', 2, 'main', 'X', 'boom') + line(1, '09:00:00', 'INFO', 2, 'main', 'S', '*** End execute'), source: 1 };
  var res = A.analyze(storeOf([a, b]));
  assert.strictEqual(res.groups.length, 1);
  assert.strictEqual(res.groups[0].first, Date.UTC(2024, 0, 1, 9));
  assert.strictEqual(res.groups[0].last, Date.UTC(2024, 0, 2, 10));
  assert.strictEqual(res.groups[0].count, 2, 'two incidents, not one');
  assert.deepStrictEqual(res.spans.map(function (s) { return s.status; }), ['open']);
});

test('regexWindow with invalid UTF-8 matches the one-entry test', function () {
  var bytes = new Uint8Array(Buffer.concat([
    Buffer.from(line(1, '10:00:00', 'INFO', 1, 'm', 'X', 'sjis ')), Buffer.from([0x83, 0x65, 0x83, 0x58, 0x0a]),
    Buffer.from(line(1, '10:00:01', 'INFO', 1, 'm', 'X', 'NEEDLE')),
  ]));
  var st = storeOf([bytes]);
  var marks = new Uint8Array(st.n);
  A.regexWindow(st, /NEEDLE/gim, 0, st.n, marks);
  assert.deepStrictEqual(Array.from(marks), [0, 1]);
});

test('histogram of a reversed range does not throw', function () {
  var h = A.histogramOf(0, null, null, 600000, 0, 200);
  assert.strictEqual(h.count, 1);
});

var SH = require('../src/shared.js');

test('CSV cells that look like formulas are neutralised; numbers stay numbers', function () {
  assert.strictEqual(SH.csvCell('=HYPERLINK("http://x")'), '"\'=HYPERLINK(""http://x"")"');
  assert.strictEqual(SH.csvCell('@SUM(1)'), "'@SUM(1)");
  assert.strictEqual(SH.csvCell(-5), '-5');
  assert.strictEqual(SH.csvCell('plain'), 'plain');
});

test('cURL headers of a CRLF log carry no carriage return', function () {
  var h = SH.headerList('[HEADERS]:\r\n---content-type : application/json\r\n---accept : */*\r\n');
  assert.deepStrictEqual(h, [['content-type', 'application/json'], ['accept', '*/*']]);
});

test('VS Code link encodes # and ? in the path', function () {
  var roots = SH.parseSourceRoots('jp.ensemble.apiserver = C:/work/C#/src');
  var l = SH.sourceLink('\tat jp.ensemble.apiserver.A.b(A.java:12)', roots, 'vscode');
  assert.strictEqual(l.url, 'vscode://file/C:/work/C%23/src/jp/ensemble/apiserver/A.java:12');
});

test('Spring Boot 3.2+ "[app] [thread]" header: the thread is the second bracket', function () {
  var P2 = require('../src/parser.js');
  var t = '2026-01-01T10:00:00.123+09:00  INFO 1234 --- [myapp] [nio-8080-exec-1] c.e.web.Controller : hello\n';
  var st = new P2.Store();
  var u = new TextEncoder().encode(t);
  st.files.push({ name: 'a', bytes: u });
  P2.parseFile(st, 0, u);
  assert.strictEqual(st.threads.list[st.thread[0]], 'nio-8080-exec-1');
  assert.strictEqual(st.classes.list[st.cls[0]], 'c.e.web.Controller');
});

test('literalOf: escaped "]" in a class and "\\\\|" alternation give no wrong literal', function () {
  var A2 = require('../src/analyze.js');
  assert.notStrictEqual(A2.literalOf('[\\]abc]def'), 'abc');
  assert.strictEqual(A2.literalOf('abc\\\\|xyz'), '');
  assert.strictEqual(A2.literalOf('abc\\|xyz'), 'abc|xyz');
});

test('editor links for Linux and UNC roots', function () {
  function url(r) { return SH.sourceLink('\tat jp.x.A.b(A.java:12)', SH.parseSourceRoots(r), 'vscode').url; }
  assert.strictEqual(url('jp.x = /home/dev/src'), 'vscode://file/home/dev/src/jp/x/A.java:12');
  assert.strictEqual(url('jp.x = \\\\fs01\\share\\src'), 'vscode://file//fs01/share/src/jp/x/A.java:12');
});

H.done();
