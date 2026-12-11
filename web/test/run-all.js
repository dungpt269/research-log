/* Runs every test file; exit code 1 when any fails. Usage: node test/run-all.js */
'use strict';
var cp = require('child_process');
var fs = require('fs');
var path = require('path');
var failed = 0;
fs.readdirSync(__dirname).filter(function (f) { return /\.test\.js$/.test(f); }).sort().forEach(function (f) {
  console.log('\n# ' + f);
  var r = cp.spawnSync(process.execPath, [path.join(__dirname, f)], { stdio: 'inherit' });
  if (r.status !== 0) failed++;
});
console.log(failed ? '\n' + failed + ' test file(s) failed' : '\nall test files passed');
process.exitCode = failed ? 1 : 0;
