/*
 * Tests for the parser and analyzer. Run with: node test/parser.test.js [log directory]
 * The fixture tests always run; the real-log checks run when a directory is given (or the default one exists).
 */
'use strict';
var assert = require('assert');
var fs = require('fs');
var path = require('path');
var zlib = require('zlib');
var P = require('../src/parser.js');
var A = require('../src/analyze.js');

var passed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('  ok  ' + name);
  } catch (e) {
    console.log('  FAIL ' + name + '\n' + e.stack);
    process.exitCode = 1;
  }
}

function storeOf(text) {
  var store = new P.Store();
  var bytes = new Uint8Array(Buffer.from(text, 'utf8'));
  store.files.push({ name: 'fixture.log', bytes: bytes });
  P.parseFile(store, 0, bytes);
  return store;
}

var FIXTURE = [
  'garbage before the first header',
  '2026-12-10 04:01:32.817  INFO 1000000 --- [qtp-16] j.e.apiserver.config.LoggingService      : ',
  'LOGGING REQUEST-----------------------------------',
  '[USER-ID]: 1234',
  '[REQUEST-ID]: aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
  '[METHOD]: POST',
  '[PATH]: /AM400/list_examination/12345',
  '[QUERIES]: null',
  '[HEADERS]: ',
  '---Host : api-test',
  '',
  '2026-12-10 04:01:32.820  INFO 1000000 --- [qtp-16] j.e.apiserver.config.LoggingService      : ',
  'LOGGING PAYLOAD-----------------------------------',
  '[REQUEST-ID]: aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
  '[BODY REQUEST]: ',
  '{"patientNo":"患者"}',
  '',
  '2026-12-10 04:01:32.830 DEBUG 1000000 --- [qtp-99] o.s.w.f.CommonsRequestLoggingFilter      : Before request [GET /x]',
  '2026-12-10 04:01:32.900 ERROR 1000000 --- [qtp-16] j.e.a.exception.ExceptionInterceptor     : BasicException(code=NOT_FOUND, message=患者が見つかりませんでした。, data=null, errors=[PATIENT_E0050])',
  '2026-12-10 04:01:32.900 ERROR 1000000 --- [qtp-16] j.e.a.exception.ExceptionInterceptor     : Basic Exception with details: BasicException(code=NOT_FOUND)',
  '2026-12-10 04:01:32.901 ERROR 1000000 --- [qtp-16] j.e.a.exception.ExceptionInterceptor     : Can not found message with code not_found',
  '2026-12-10 04:01:33.038  INFO 1000000 --- [qtp-16] j.e.apiserver.config.LoggingService      : ',
  'LOGGING RESPONSE-----------------------------------',
  '[REQUEST-ID]: aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee',
  '[STATUS]: 404',
  '[BODY RESPONSE]: ',
  '{"success":false}',
  '',
  '2026-12-10 05:00:00.000  INFO 2000 --- [main] j.e.apiserver.ApiServerApplication       : Starting',
  '2026-12-10 05:00:10.000 ERROR 2000 --- [main] o.s.boot.SpringApplication               : Application run failed',
  '',
  'org.springframework.beans.factory.BeanCreationException: Error creating bean with name \'liquibase\'',
  '\tat org.springframework.Foo.bar(Foo.java:1)',
  'Caused by: liquibase.exception.LockException: Could not acquire change log lock.',
  '\tat liquibase.Bar.baz(Bar.java:2)',
  '2026-12-10 05:01:00.000  INFO 2001 --- [main] j.e.apiserver.ApiServerApplication       : Started ApiServerApplication in 26.144 seconds (JVM running for 26.731)',
  '2026-12-10 05:01:01.000  WARN 2001 --- [main] o.h.dialect.function.TemplateRenderer    : HHH000174: Function template anticipated 3 arguments, but 2 arguments encountered',
  '2026-12-10 05:01:02.000  WARN 2001 --- [main] o.h.dialect.function.TemplateRenderer    : HHH000174: Function template anticipated 3 arguments, but 2 arguments encountered',
].join('\r\n');

console.log('fixture');
var store = storeOf(FIXTURE);
var result = A.analyze(store);

test('parses headers and folds continuation lines', function () {
  assert.strictEqual(store.n, 12);
  assert.strictEqual(P.formatTs(store.ts[0]), '2026-12-10 04:01:32.817');
  assert.strictEqual(store.threads.list[store.thread[0]], 'qtp-16');
  assert.strictEqual(store.classes.list[store.cls[0]], 'j.e.apiserver.config.LoggingService');
  assert.strictEqual(store.firstLine(0), 'LOGGING REQUEST-----------------------------------');
  assert.strictEqual(store.line[0], 2);
  assert.ok(store.text(1).indexOf('{"patientNo":"患者"}') > 0);
  assert.ok(!/\s$/.test(store.text(1)), 'trailing blank lines and \\r are trimmed');
});

test('levels', function () {
  assert.deepStrictEqual(result.levelCounts, [0, 1, 5, 2, 4]);
});

test('builds the request from its REQUEST, PAYLOAD and RESPONSE blocks', function () {
  assert.strictEqual(result.requests.length, 1);
  var r = result.requests[0];
  assert.strictEqual(r.method, 'POST');
  assert.strictEqual(r.path, '/AM400/list_examination/12345');
  assert.strictEqual(r.user, '1234');
  assert.strictEqual(r.status, 404);
  assert.strictEqual(r.dur, 221);
  assert.strictEqual(r.nErr, 3, 'errors on the request thread are attached');
  assert.deepStrictEqual(r.lines, [0, 1, 3, 4, 5, 6]);
  assert.strictEqual(store.req[2], -1, 'a line on another thread is not attached');
});

test('groups the three ExceptionInterceptor lines into one incident', function () {
  var g = result.groups.filter(function (x) { return /NOT_FOUND.*PATIENT_E<n>/.test(x.key); });
  assert.strictEqual(g.length, 1);
  assert.strictEqual(g[0].count, 1);
  assert.strictEqual(g[0].lines, 3);
  assert.strictEqual(g[0].reqs, 1);
  assert.ok(!result.groups.some(function (x) { return /Can not found message/.test(x.key); }));
});

test('similar warnings share a group', function () {
  var g = result.groups.filter(function (x) { return x.cls === 'o.h.dialect.function.TemplateRenderer'; });
  assert.strictEqual(g.length, 1);
  assert.strictEqual(g[0].count, 2);
});

test('lifecycle: restart, failed start with root cause, started', function () {
  var types = result.lifecycle.map(function (e) { return e.type; });
  assert.deepStrictEqual(types, ['restart', 'failed', 'restart', 'started']);
  assert.ok(/LockException/.test(result.lifecycle[1].cause));
  assert.strictEqual(result.lifecycle[3].seconds, 26.144);
});

test('API statistics use normalized paths', function () {
  assert.strictEqual(result.apis.length, 1);
  assert.strictEqual(result.apis[0].key, 'POST /AM400/list_examination/{id}');
  assert.strictEqual(result.apis[0].s4, 1);
  assert.strictEqual(result.apis[0].p95, 221);
});

test('normalizePath keeps screen codes and replaces ids', function () {
  assert.strictEqual(A.normalizePath('/LA3600/check_top_page'), '/LA3600/check_top_page');
  assert.strictEqual(A.normalizePath('/AM211/list/12345'), '/AM211/list/{id}');
  assert.strictEqual(A.normalizePath('/x/H11010301?a=1'), '/x/{id}');
  assert.strictEqual(A.normalizePath('/x/aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee'), '/x/{id}');
});

test('histogram buckets', function () {
  var h = A.histogram(store, null, result.minTs, result.maxTs, 240);
  var total = 0;
  for (var k = 0; k < h.counts.length; k++) total += h.counts[k];
  assert.strictEqual(total, store.n);
  assert.strictEqual(h.step, 60e3);
});

// Real logs (numbers checked against an independent Python count)
var dir = process.argv[2] || 'D:/project/ensemble/logs';
if (fs.existsSync(dir)) {
  console.log('real logs in ' + dir);
  var t0 = Date.now();
  var real = new P.Store();
  var files = fs.readdirSync(dir)
    .filter(function (f) { return /\.log(\.|$)|\.gz$/.test(f); })
    .map(function (f) {
      var b = fs.readFileSync(path.join(dir, f));
      if (b[0] === 0x1f && b[1] === 0x8b) b = zlib.gunzipSync(b);
      return { name: f, bytes: new Uint8Array(b.buffer, b.byteOffset, b.length) };
    })
    .sort(function (a, b) { return P.firstTimestamp(a.bytes) - P.firstTimestamp(b.bytes); });
  files.forEach(function (f) {
    real.files.push(f);
    P.parseFile(real, real.files.length - 1, f.bytes);
  });
  var parsed = Date.now();
  var res = A.analyze(real);
  console.log('  parsed ' + real.n + ' entries in ' + (parsed - t0) + ' ms, analyzed in ' + (Date.now() - parsed) + ' ms');

  if (dir === 'D:/project/ensemble/logs') {
    test('entry counts per level match', function () {
      assert.strictEqual(real.n, 46129);
      var last = real.files[real.files.length - 1];
      assert.strictEqual(last.name, 'spring.log');
      var lv = [0, 0, 0, 0, 0];
      for (var i = last.firstEntry; i < real.n; i++) lv[real.level[i]]++;
      assert.deepStrictEqual(lv, [0, 326, 2676, 3, 6]);
    });
    test('failed starts on 12-03 (port in use) and 12-07 (liquibase lock)', function () {
      var failed = res.lifecycle.filter(function (e) { return e.type === 'failed'; });
      var d03 = failed.filter(function (e) { return P.formatTs(e.ts).startsWith('2026-12-03'); });
      var d07 = failed.filter(function (e) { return P.formatTs(e.ts).startsWith('2026-12-07'); });
      assert.strictEqual(d03.length, 4);
      assert.strictEqual(d07.length, 4);
      assert.ok(d03.every(function (e) { return /BindException/.test(e.cause); }), d03[0].cause);
      assert.ok(d07.every(function (e) { return /LockException/.test(e.cause); }), d07[0].cause);
    });
    test('PATIENT_E0050 is one group of 5 incidents', function () {
      var g = res.groups.filter(function (x) { return /NOT_FOUND.*PATIENT_E<n>/.test(x.key); });
      assert.strictEqual(g.length, 1);
      assert.strictEqual(g[0].count, 5);
      assert.strictEqual(g[0].lines, 15);
    });
    test('new groups after the last deploy (12-09 10:47) match a manual count', function () {
      var starts = res.lifecycle.filter(function (e) { return e.type === 'started'; });
      var last = starts[starts.length - 1];
      assert.strictEqual(P.formatTs(last.bootTs).slice(0, 16), '2026-12-09 10:47');
      var manual = res.groups.filter(function (g) { return g.first >= last.bootTs; });
      assert.strictEqual(last.newErrors + last.newWarns, manual.length);
      assert.strictEqual(last.newErrors, manual.filter(function (g) { return g.level === 4; }).length);
      // every group after the first boot is counted exactly once
      var counted = starts.reduce(function (s, e) { return s + (e.bootTs == null ? 0 : e.newErrors + e.newWarns); }, 0);
      var firstBoot = starts.filter(function (e) { return e.bootTs != null; })[0].bootTs;
      assert.strictEqual(counted, res.groups.filter(function (g) { return g.first >= firstBoot; }).length);
    });
    test('missing i18n keys are grouped with their error codes and APIs', function () {
      var m = A.missingMessages(real, res);
      var byKey = {};
      m.forEach(function (x) { byKey[x.key] = x; });
      assert.deepStrictEqual(Object.keys(byKey).sort(), ['bad_request', 'invalid_argument', 'not_found']);
      assert.strictEqual(byKey.invalid_argument.count, 16);
      assert.deepStrictEqual(byKey.not_found.codes, [['PATIENT_E0050', 5]]);
      assert.deepStrictEqual(byKey.not_found.apis, [['GET /common/patient_info', 5]]);
      assert.deepStrictEqual(byKey.bad_request.codes, [['PATIENT_E0051', 3]]);
    });
    test('requests are matched with their responses', function () {
      var withResp = res.requests.filter(function (r) { return r.eReq >= 0 && r.eResp >= 0; }).length;
      assert.ok(withResp > 1000, 'matched ' + withResp);
      console.log('       ' + res.requests.length + ' requests, ' + withResp + ' with both blocks, ' +
        res.groups.length + ' problem groups, ' + res.apis.length + ' endpoints');
    });
  }
}

console.log(passed + ' passed' + (process.exitCode ? ', some FAILED' : ''));
