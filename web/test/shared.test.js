/* Tests for the page helpers in src/shared.js. Run with: node test/shared.test.js */
'use strict';
var assert = require('assert');
var H = require('./harness.js');
var S = require('../src/shared.js');
var test = H.test;

test('splitJson finds embedded JSON and keeps the text around it', function () {
  var parts = S.splitJson('[BODY]: {"a":1,"b":[1,2]} tail');
  var json = parts.filter(function (p) { return p.json; });
  assert.strictEqual(json.length, 1);
  assert.ok(parts.map(function (p) { return p.text; }).join('').indexOf('tail') >= 0);
});

test('indentJsonLoose indents truncated JSON without throwing', function () {
  var out = S.indentJsonLoose('{"a":{"b":"x, y","c":[1,2');
  assert.ok(out.indexOf('\n') > 0);
  assert.ok(out.indexOf('"x, y"') > 0, 'commas inside strings are kept');
});

test('shellQuote escapes single quotes for bash', function () {
  assert.strictEqual(S.shellQuote("it's"), "'it'\\''s'");
});

test('buildCurl builds a Postman-importable command', function () {
  var req = '[HEADERS]:\n---host : api.local:8080\n---content-type : application/json\n---x-forwarded-proto : https\n---x-forwarded-host : ensemble.example.jp\n---user-agent : x';
  var c = S.buildCurl({ method: 'POST', path: '/api/a', query: 'x=1' }, req, '[BODY REQUEST]: {"name":"O\'Neil"}').text;
  assert.ok(c.indexOf("curl --location --request POST 'https://ensemble.example.jp/api/a?x=1'") === 0, c);
  assert.ok(c.indexOf("content-type: application/json") > 0);
  assert.ok(c.indexOf('user-agent') < 0, 'noise headers are dropped');
  assert.ok(c.indexOf("Authorization: Bearer {{token}}") > 0);
  assert.ok(c.indexOf("--data-raw '{\"name\":\"O'\\''Neil\"}'") > 0, c);
});

test('buildCurl uses --form for multipart', function () {
  var req = '[HEADERS]:\n---host : h\n---content-type : multipart/form-data; boundary=x';
  var r = S.buildCurl({ method: 'POST', path: '/up' }, req, '[BODY REQUEST]: ---');
  assert.ok(r.multipart);
  assert.ok(r.text.indexOf('--form') > 0 && r.text.indexOf('content-type') < 0);
});

test('scroll geometry is exact below the cap and maps both ends above it', function () {
  var g = S.scrollGeometry(1000, 24, 600);
  assert.strictEqual(g.scale, 1);
  assert.strictEqual(g.spacer, 24000);
  var n = 3000000;
  var big = S.scrollGeometry(n, 24, 600);
  assert.strictEqual(big.spacer, S.MAX_SCROLL_PX);
  var maxScroll = big.spacer - 600;
  // the bottom of the scrollbar shows the last rows
  assert.ok(Math.abs(S.virtualTop(maxScroll, big) - (n * 24 - 600)) < 1e-3);
  // round trip
  var v = 12345678;
  assert.ok(Math.abs(S.virtualTop(S.scrollForVirtual(v, big), big) - v) < 1e-3);
  // a row lands on screen at (pos * rowH - virtualTop)
  var st = 4000000;
  var pos = Math.floor(S.virtualTop(st, big) / 24) + 3;
  assert.ok(Math.abs(S.rowTop(pos, 24, st, big) - st - (pos * 24 - S.virtualTop(st, big))) < 1e-6);
});

test('sourceLink maps own frames to IntelliJ and VS Code links', function () {
  var roots = S.parseSourceRoots(S.DEFAULT_SOURCE_ROOTS + '\n# comment\njp.ensemble.apiserver.special = C:\\\\x\\\\src\\\\');
  var frame = '\tat jp.ensemble.apiserver.service.impl.PatientServiceImpl$Inner.lambda$find$0(PatientServiceImpl.java:321) ~[classes!/:na]';
  var idea = S.sourceLink(frame, roots, 'idea');
  assert.strictEqual(idea.path, 'D:/project/ensemble/clone/service-api/src/main/java/jp/ensemble/apiserver/service/impl/PatientServiceImpl.java');
  assert.strictEqual(idea.line, 321);
  assert.ok(idea.url.indexOf('idea://open?file=D%3A%2F') === 0 && /&line=321$/.test(idea.url));
  var vs = S.sourceLink(frame, roots, 'vscode');
  assert.strictEqual(vs.url, 'vscode://file/' + idea.path + ':321');
  var batch = S.sourceLink('    at jp.ensemble.servicebatch.strategy.impl.StrategyTSO03.run(StrategyTSO03.java:9)', roots, 'idea');
  assert.ok(batch.path.indexOf('service-batch/src/main/java/jp/ensemble/servicebatch/strategy/impl/') > 0);
  // longest prefix wins; backslashes and trailing slash are normalised
  var sp = S.sourceLink('at jp.ensemble.apiserver.special.A.m(A.java:1)', roots, 'idea');
  assert.strictEqual(sp.path, 'C:/x/src/jp/ensemble/apiserver/special/A.java');
  assert.strictEqual(S.sourceLink('\tat org.springframework.X.m(X.java:1)', roots, 'idea'), null);
  assert.strictEqual(S.sourceLink('\tat jp.ensemble.apiserver.X.m(Native Method)', roots, 'idea'), null);
});

test('encodeState / decodeState round trip, empty values dropped', function () {
  var st = { lv: '01111', q: 'a&b =c/日本', rx: '1', cls: '', th: null, noise: '0', from: '1796813262537' };
  var h = S.encodeState('logs', st);
  assert.ok(h.indexOf('logs?') === 0 && h.indexOf('cls') < 0 && h.indexOf('th=') < 0, h);
  var d = S.decodeState('#' + h);
  assert.strictEqual(d.tab, 'logs');
  assert.deepStrictEqual(d.state, { lv: '01111', q: 'a&b =c/日本', rx: '1', noise: '0', from: '1796813262537' });
  assert.deepStrictEqual(S.decodeState('#errors'), { tab: 'errors', state: null });
  assert.strictEqual(S.encodeState('apis', { zzz: 'x' }), 'apis');
});

test('reportMarkdown renders every section and escapes table cells', function () {
  var d = {
    from: Date.UTC(2026, 11, 9), to: Date.UTC(2026, 11, 9, 23, 59, 59, 999), files: ['a.log'],
    n: 1234, levelCounts: [0, 1, 1000, 200, 33],
    requests: { total: 50, s2: 40, s3: 0, s4: 6, s5: 2, noResp: 2, withErr: 3, slow: 1, users: 7 },
    slowest: [{ tReq: Date.UTC(2026, 11, 9, 1), method: 'GET', path: '/x', status: 200, dur: 4500, user: 'u1', id: 'abc' }],
    lifecycle: [{ type: 'failed', ts: Date.UTC(2026, 11, 9, 2), cause: 'BindException: port | in use' },
      { type: 'started', ts: Date.UTC(2026, 11, 9, 3), seconds: 30, pid: 9, bootTs: 1, newErrors: 2, newWarns: 0 }],
    groups: [{ level: 4, cls: 'X', title: 'boom', root: '', count: 3, reqs: 2, isNew: true }],
    newGroups: 1, totalGroups: 1,
    badApis: [{ key: 'GET /x', count: 5, s4: 1, s5: 2, errors: 1, p95: 900 }],
    slowApis: [{ key: 'GET /x', count: 5, p50: 100, p95: 900, max: 4500 }],
    missing: [{ key: 'invalid_argument', count: 4, codes: [['PATIENT_E0010', 3]], apis: [['POST /a', 4]], messages: ['m'] }],
    spans: [],
  };
  var md = S.reportMarkdown(d);
  assert.ok(md.indexOf('# Báo cáo log ngày 2026-12-09') === 0, md.slice(0, 60));
  ['## Tóm tắt', '## Vòng đời ứng dụng', '## Lỗi và cảnh báo nổi bật', '## API có lỗi', '## API chậm nhất (p95)',
    '## Request chậm nhất', '## Thiếu message i18n', '**MỚI**', '`invalid_argument` × 4', 'PATIENT_E0010 ×3'].forEach(function (x) {
    assert.ok(md.indexOf(x) >= 0, 'missing ' + x);
  });
  assert.ok(md.indexOf('port \\| in use') > 0, 'pipes are escaped');
});

H.done();
