/* Minimal test runner shared by the test files. */
'use strict';
var passed = 0;
var failed = 0;
function test(name, fn) {
  try {
    fn();
    passed++;
    console.log('  ok  ' + name);
  } catch (e) {
    failed++;
    console.log('  FAIL ' + name + '\n' + e.stack);
    process.exitCode = 1;
  }
}
function done() {
  console.log(passed + ' passed' + (failed ? ', ' + failed + ' failed' : ''));
}
module.exports = { test: test, done: done };
