/*
 * Log Lens worker: owns the parsed logs and answers the page's queries, so the page never blocks.
 * Expects LogParser and LogAnalyzer to be defined before this code (the build concatenates them).
 *
 * Messages in:  { id, type, ...args }      Messages out: { id, ok, data | error } and { type: 'progress', ... }
 */
/* global LogParser, LogAnalyzer */
'use strict';

var P = LogParser;
var A = LogAnalyzer;
var store = null;
var result = null;
var queries = new Map(); // query id -> Uint32Array of entry indices (ascending)
var nextQueryId = 1;
var searchCache = { key: null, marks: null };
var noiseCache = { rules: null, perClass: null, compiled: null };

var epoch = 0; // bumped when the data set is replaced, so running queries stop
var latestGen = {}; // kind -> newest generation the page asked for ("logs", "requests")
var CANCELLED = { cancelled: true };

// Yield to the event loop between slices of a long query, so a newer query can arrive and cancel it.
// A MessageChannel round trip is not clamped like setTimeout.
var yieldQueue = [];
var yieldChannel = new MessageChannel();
yieldChannel.port1.onmessage = function () {
  var resolve = yieldQueue.shift();
  if (resolve) resolve();
};
function yieldNow() {
  return new Promise(function (resolve) {
    yieldQueue.push(resolve);
    yieldChannel.port2.postMessage(0);
  });
}

/** Time slicing for one query: due() is cheap; pause() yields and tells whether the query is stale. */
function Slicer(msg) {
  this.msg = msg || {};
  this.epoch = epoch;
  this.t = performance.now();
}
Slicer.prototype.stale = function () {
  var m = this.msg;
  return this.epoch !== epoch || (m.gen > 0 && m.gen < (latestGen[m.kind] || 0));
};
Slicer.prototype.due = function () {
  return performance.now() - this.t > 30;
};
Slicer.prototype.pause = async function () {
  await yieldNow();
  this.t = performance.now();
  return this.stale();
};

function progress(text, pct) {
  self.postMessage({ type: 'progress', text: text, pct: pct });
}

// ---------------------------------------------------------------- loading

var analyzer = null;
var multiSource = false; // more than one log source loaded (#9)
var order = null; // Uint32Array: display position -> entry, by time across sources; null = store order
var rank = null; // Uint32Array: entry -> display position

/**
 * Entry order for the Logs tab when several sources are loaded (#9). Files are stored source by source, so each
 * source is already in time order: a k-way merge by timestamp (stable on source, then entry) is enough.
 */
function buildOrder() {
  var srcs = new Set(store.files.map(function (f) { return f.source || 0; }));
  multiSource = srcs.size > 1;
  order = null;
  rank = null;
  if (!multiSource) return;
  var n = store.n;
  // runs: [start, end) of consecutive entries of one source
  var runs = [];
  store.files.forEach(function (f) {
    if (!f.entryCount) return;
    var last = runs[runs.length - 1];
    if (last && last.src === (f.source || 0) && last.end === f.firstEntry) last.end += f.entryCount;
    else runs.push({ src: f.source || 0, pos: f.firstEntry, end: f.firstEntry + f.entryCount });
  });
  order = new Uint32Array(n);
  rank = new Uint32Array(n);
  var ts = store.ts;
  for (var p = 0; p < n; p++) {
    var best = -1;
    for (var k = 0; k < runs.length; k++) {
      var r = runs[k];
      if (r.pos < r.end && (best < 0 || ts[r.pos] < ts[runs[best].pos])) best = k;
    }
    var i = runs[best].pos++;
    order[p] = i;
    rank[i] = p;
  }
}

function sourceOf(i) {
  return store.files[store.file[i]].source || 0;
}

var analyzeOpts = {};
var tailParser = null; // parser of the newest file, kept to continue it when the file grows
var MAX_FILE_BYTES = 0xffffffff; // entry offsets are Uint32

function isGzip(head) {
  return head.length > 2 && head[0] === 0x1f && head[1] === 0x8b;
}

/** Decompressed (or raw) byte stream of a File/Blob, and a counter of the compressed bytes read so far. */
async function openStream(file) {
  var head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  var gz = isGzip(head);
  var counter = { read: 0 };
  var stream = file.stream().pipeThrough(new TransformStream({
    transform: function (chunk, ctl) {
      counter.read += chunk.length;
      ctl.enqueue(chunk);
    },
  }));
  if (gz) stream = stream.pipeThrough(new DecompressionStream('gzip'));
  return { gz: gz, reader: stream.getReader(), counter: counter };
}

/** First header timestamp of a file, from its first 64 KB (decompressed), to order rotated files. */
async function peekFirstTimestamp(file) {
  var s = await openStream(file);
  var parts = [];
  var got = 0;
  try {
    while (got < 65536) {
      var r = await s.reader.read();
      if (r.done) break;
      parts.push(r.value);
      got += r.value.length;
    }
  } finally {
    s.reader.cancel().catch(function () {});
  }
  var buf = new Uint8Array(got);
  var off = 0;
  parts.forEach(function (p) { buf.set(p, off); off += p.length; });
  return { first: P.firstTimestamp(buf), gz: s.gz };
}

/**
 * Streams one file into a growing buffer and parses it as it arrives, so a big file is never held twice
 * (compressed + decompressed, or File + ArrayBuffer copy). Returns the parser (kept for the newest file).
 */
async function streamFile(st, fileIndex, file, onProgress) {
  var f = st.files[fileIndex];
  var s = await openStream(file);
  var cap = Math.max(1, file.size);
  if (s.gz) {
    // the gzip trailer holds the uncompressed size (mod 4 GB) of the last member: exact for a normal .gz
    var t = new DataView(await file.slice(Math.max(0, file.size - 4)).arrayBuffer());
    var isize = t.byteLength === 4 ? t.getUint32(0, true) : 0;
    cap = isize >= file.size ? isize + 1 : Math.max(1 << 16, file.size * 8);
    cap = Math.min(MAX_FILE_BYTES, cap);
  }
  var buf = new Uint8Array(cap);
  var len = 0;
  f.bytes = buf.subarray(0, 0);
  var fp = P.createFileParser(st, fileIndex);
  var sinceParse = 0;
  for (;;) {
    var r = await s.reader.read();
    if (r.done) break;
    var chunk = r.value;
    if (len + chunk.length > buf.length) {
      if (len + chunk.length > MAX_FILE_BYTES) throw new Error(f.name + ' lớn hơn 4 GB sau khi giải nén, chưa hỗ trợ');
      var nb = new Uint8Array(Math.min(MAX_FILE_BYTES, Math.max(len + chunk.length, buf.length * 2)));
      nb.set(buf.subarray(0, len));
      buf = nb;
    }
    buf.set(chunk, len);
    len += chunk.length;
    sinceParse += chunk.length;
    if (sinceParse >= 1 << 22) {
      sinceParse = 0;
      f.bytes = buf.subarray(0, len);
      fp.feed(buf, len, false);
      onProgress(s.counter.read);
    }
  }
  // drop the unused capacity unless it is small (the newest file keeps some room to grow when tailing)
  if (buf.length > len * 1.25 + (1 << 20)) buf = buf.slice(0, len);
  f.buf = buf;
  f.bytes = buf.subarray(0, len);
  f.gz = s.gz;
  fp.feed(buf, len, true);
  return fp;
}

var loadSeq = 0;
var loading = false;

async function load(msg) {
  var my = ++loadSeq; // a newer load makes this one stale: it stops and leaves the data alone
  loading = true;
  try {
    return await loadFiles(msg, my);
  } finally {
    if (my === loadSeq) loading = false;
  }
}

async function loadFiles(msg, my) {
  var t0 = performance.now();
  analyzeOpts = { spans: msg.spans };
  var inFiles = msg.files;
  var metas = [];
  var totalSize = 0;
  for (var k = 0; k < inFiles.length; k++) {
    progress('Đọc đầu file ' + inFiles[k].name, (k / inFiles.length) * 5);
    var peek = await peekFirstTimestamp(inFiles[k]);
    metas.push({ file: inFiles[k], first: peek.first, gz: peek.gz, source: msg.sources ? msg.sources[k] : 0 });
    totalSize += inFiles[k].size;
  }
  // Source by source, oldest first, so each source is chronological across its rotated files
  metas.sort(function (a, b) { return a.source - b.source || a.first - b.first || (a.file.name < b.file.name ? -1 : 1); });
  var st = new P.Store();
  var done = 0;
  var fp = null;
  for (k = 0; k < metas.length; k++) {
    var m = metas[k];
    st.files.push({
      name: m.file.name, size: m.file.size, lastModified: m.file.lastModified, gz: m.gz, first: m.first,
      bytes: new Uint8Array(0), source: m.source,
    });
    fp = await streamFile(st, k, m.file, function (read) {
      progress('Đọc ' + m.file.name, 5 + ((done + read) / (totalSize || 1)) * 80);
    });
    done += m.file.size;
    if (my !== loadSeq) return { cancelled: true };
  }
  if (my !== loadSeq) return { cancelled: true };
  tailParser = fp;
  var t1 = performance.now();
  progress('Phân tích', 88);
  store = st;
  analyzer = new A.Analyzer(store, analyzeOpts).process(0, store.n);
  result = analyzer.result();
  resetCaches();
  buildOrder();
  var t2 = performance.now();
  return summary({ parseMs: Math.round(t1 - t0), analyzeMs: Math.round(t2 - t1) });
}

/**
 * "Theo dõi": the newest file grew; msg.blob holds only the new bytes. They are appended to the file's buffer,
 * parsed from where the parser stopped, and analyzed incrementally. Anything else (another file changed, a
 * rotated or compressed file) answers needFull and the page reloads everything.
 */
async function append(msg) {
  var t0 = performance.now();
  // read the bytes first: after an await another load may have replaced store / tailParser
  var add = new Uint8Array(await msg.blob.arrayBuffer());
  var head = msg.head ? new Uint8Array(await msg.head.arrayBuffer()) : null;
  if (loading || !store || !store.files.length || !tailParser) return { needFull: true };
  var fi = store.files.length - 1;
  var last = store.files[fi];
  if (last.name !== msg.name || last.gz || msg.from !== last.size || (multiSource && last.source !== msg.source)) {
    return { needFull: true };
  }
  // the bytes just before `from` must be the ones we have: a file truncated and rewritten past its old size
  // (copytruncate rotation) would otherwise be glued onto the old content
  if (head) {
    var have = last.bytes.subarray(last.bytes.length - head.length);
    for (var h = 0; h < head.length; h++) if (have[h] !== head[h]) return { needFull: true };
  }
  var len = last.bytes.length;
  if (len + add.length > MAX_FILE_BYTES) return { needFull: true };
  var buf = last.buf || last.bytes;
  if (len + add.length > buf.length) {
    var nb = new Uint8Array(Math.min(MAX_FILE_BYTES, Math.max(len + add.length, Math.floor(buf.length * 1.5) + (1 << 20))));
    nb.set(buf.subarray(0, len));
    buf = nb;
  }
  buf.set(add, len);
  last.buf = buf;
  last.bytes = buf.subarray(0, len + add.length);
  last.size = msg.size;
  last.lastModified = msg.lastModified;
  var oldN = store.n;
  // a last line parsed without its newline is parsed again from scratch, which resets what the analyzer stored
  // on it (request, kind): analyze everything again in that case
  var oldLastEnd = tailParser.partial ? -1 : oldN ? store.end[oldN - 1] : 0;
  tailParser.feed(buf, last.bytes.length, true);
  var t1 = performance.now();
  var r = A.continueAnalysis(analyzer, oldN, oldLastEnd, analyzeOpts);
  analyzer = r.analyzer;
  result = analyzer.result();
  resetCaches();
  buildOrder();
  var sum = summary({ parseMs: Math.round(t1 - t0), analyzeMs: Math.round(performance.now() - t1), incremental: !r.full });
  sum.appended = store.n - oldN;
  return sum;
}

function resetCaches() {
  epoch++;
  queries.clear();
  searchCache = { key: null, marks: null };
  regexCache = { key: null, marks: null };
  groupCache = { key: null, marks: null };
  noiseCache = { rules: null, perClass: null, compiled: null };
}

function summary(timing) {
  var files = store.files.map(function (f) {
    var firstTs = f.entryCount ? store.ts[f.firstEntry] : 0;
    var lastTs = f.entryCount ? store.ts[f.firstEntry + f.entryCount - 1] : 0;
    return {
      name: f.name, size: f.size, bytes: f.bytes.length, gz: f.gz, lines: f.lines, entries: f.entryCount,
      first: firstTs, last: lastTs, lastModified: f.lastModified, source: f.source || 0,
    };
  });
  var bytes = files.reduce(function (s, f) { return s + f.bytes; }, 0);
  return {
    timing: timing,
    files: files,
    bytes: bytes,
    n: store.n,
    multiSource: multiSource,
    minTs: result.minTs,
    maxTs: result.maxTs,
    levelCounts: result.levelCounts,
    hist: store.n ? A.histogram(store, null, result.minTs, result.maxTs, 240) : null,
    lifecycle: result.lifecycle,
    topClasses: result.topClasses.slice(0, 40),
    classes: store.classes.list.length,
    threads: store.threads.list.length,
    requests: result.requests.length,
    reqStats: requestStats(),
    groups: groupsIn(null, null),
    apis: result.apis,
    missing: A.missingMessages(store, result, null, null),
    spanStats: spanStats(),
    spanErrors: result.spanErrors,
  };
}

function requestStats() {
  var s = { total: 0, s2: 0, s3: 0, s4: 0, s5: 0, noResp: 0, withErr: 0, slow: 0 };
  result.requests.forEach(function (r) {
    s.total++;
    if (r.eResp < 0) s.noResp++;
    else if (r.status >= 500) s.s5++;
    else if (r.status >= 400) s.s4++;
    else if (r.status >= 300) s.s3++;
    else s.s2++;
    if (r.nErr) s.withErr++;
    if (r.dur >= 3000) s.slow++;
  });
  return s;
}

// ---------------------------------------------------------------- log query

function compileNoise(rulesText) {
  if (noiseCache.rules === rulesText) return noiseCache;
  var compiled = [];
  String(rulesText || '')
    .split(/\r?\n/)
    .forEach(function (line) {
      line = line.trim();
      if (!line || line[0] === '#') return;
      var parts = line.split('::');
      var clsPat = parts[0].trim();
      var msgPat = parts.slice(1).join('::').trim();
      try {
        compiled.push({
          cls: clsPat ? toRegex(clsPat) : null,
          msg: msgPat ? new RegExp(msgPat, 'i') : null,
        });
      } catch (e) {
        throw new Error('Quy tắc nhiễu không hợp lệ: "' + line + '": ' + e.message);
      }
    });
  noiseCache = { rules: rulesText, compiled: compiled, perClass: new Map() };
  return noiseCache;
}

/** "/regex/" is a regular expression, anything else a case-insensitive substring. */
function toRegex(pattern) {
  var m = /^\/(.+)\/([a-z]*)$/.exec(pattern);
  if (m) {
    var flags = m[2].replace(/[gy]/g, ''); // test() with g or y would remember its position between names
    return new RegExp(m[1], flags.indexOf('i') >= 0 ? flags : flags + 'i');
  }
  return new RegExp(pattern.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'i');
}

function isNoise(i, nc) {
  var c = store.cls[i];
  var rules = nc.perClass.get(c);
  if (rules === undefined) {
    var name = store.classes.list[c];
    rules = nc.compiled.filter(function (r) { return !r.cls || r.cls.test(name); });
    nc.perClass.set(c, rules);
  }
  if (!rules.length) return false;
  var first = null;
  for (var k = 0; k < rules.length; k++) {
    if (!rules[k].msg) return true;
    if (first === null) first = store.firstLine(i, 400);
    if (rules[k].msg.test(first)) return true;
  }
  return false;
}

/** Marks the entries whose text contains the needle (ASCII letters compared case-insensitively). */
async function searchMarks(needle, sl) {
  if (searchCache.key === needle) return searchCache.marks;
  var nb = new TextEncoder().encode(needle);
  for (var k = 0; k < nb.length; k++) if (nb[k] >= 65 && nb[k] <= 90) nb[k] += 32;
  var marks = new Uint8Array(store.n);
  var n0 = nb[0];
  var nlen = nb.length;
  for (var fi = 0; fi < store.files.length; fi++) {
    var f = store.files[fi];
    var b = f.bytes;
    var first = f.firstEntry;
    var last = f.firstEntry + f.entryCount - 1;
    if (last < first) continue;
    var limit = b.length - nlen;
    var p = store.start[first];
    var nextCheck = p + (1 << 20);
    while (p <= limit) {
      if (p >= nextCheck) {
        nextCheck = p + (1 << 20);
        if (sl.due() && (await sl.pause())) return null;
      }
      var c = b[p];
      if (c >= 65 && c <= 90) c += 32;
      if (c === n0) {
        var j = 1;
        while (j < nlen) {
          var d = b[p + j];
          if (d >= 65 && d <= 90) d += 32;
          if (d !== nb[j]) break;
          j++;
        }
        if (j === nlen) {
          // Find the entry containing p, mark it and continue after it
          var lo = first, hi = last;
          while (lo < hi) {
            var mid = (lo + hi + 1) >> 1;
            if (store.start[mid] <= p) lo = mid;
            else hi = mid - 1;
          }
          if (p < store.end[lo]) marks[lo] = 1;
          p = lo < last ? Math.max(p + 1, store.start[lo + 1]) : b.length;
          continue;
        }
      }
      p++;
    }
  }
  searchCache = { key: needle, marks: marks };
  return marks;
}

var regexCache = { key: null, marks: null };
var groupCache = { key: null, marks: null };

/** Entries of one error/warning group: the first line of every occurrence and the lines logged with it. */
function groupMarks(key) {
  if (groupCache.key === key) return groupCache.marks;
  var g = result.groups.find(function (x) { return x.key === key; });
  var marks = new Uint8Array(store.n);
  if (g) {
    g.heads.forEach(function (i) { marks[i] = 1; });
    g.more.forEach(function (i) { marks[i] = 1; });
  }
  groupCache = { key: key, marks: marks };
  return marks;
}

/** Marks the entries matching a regex, decoding ~8 MB windows at a time (P5). */
async function regexMarks(pattern, sl) {
  if (regexCache.key === pattern) return regexCache.marks;
  var re = new RegExp(pattern, 'gim');
  var marks = new Uint8Array(store.n);
  for (var fi = 0; fi < store.files.length; fi++) {
    var f = store.files[fi];
    var a = f.firstEntry;
    var end = f.firstEntry + f.entryCount;
    while (a < end) {
      var b = a + 1;
      var lim = store.start[a] + (8 << 20);
      while (b < end && store.end[b] <= lim) b++;
      A.regexWindow(store, re, a, b, marks);
      a = b;
      if (sl.due() && (await sl.pause())) return null;
    }
  }
  regexCache = { key: pattern, marks: marks };
  return marks;
}

/** Returns a predicate for the class/thread filters, evaluated once per distinct id. */
function idFilter(pattern, list) {
  if (!pattern) return null;
  var re = toRegex(pattern);
  var cache = new Int8Array(list.length);
  return function (id) {
    var v = cache[id];
    if (v === 0) {
      v = re.test(list[id]) ? 1 : -1;
      cache[id] = v;
    }
    return v === 1;
  };
}

async function query(msg) {
  var sl = new Slicer(msg);
  var f = msg.filter || {};
  var n = store.n;
  var levels = f.levels || [true, true, true, true, true];
  var from = f.from || -Infinity;
  var to = f.to || Infinity;
  var clsOk = idFilter(f.cls, store.classes.list);
  var threadOk = idFilter(f.thread, store.threads.list);
  var pid = f.pid ? +f.pid : 0;
  var nc = f.noise ? compileNoise(f.rules) : null;
  var reqIndex = -1;
  if (f.reqId) {
    var key = f.reqId.trim().toLowerCase();
    var found = result.requests.find(function (r) { return r.id === key || r.id.indexOf(key) === 0; });
    reqIndex = found ? found.r : -2;
  }
  var marks = null;
  var re = null;
  if (f.text) {
    if (f.regex) {
      try {
        re = new RegExp(f.text, 'im'); // m: ^ and $ match per line, as in the windowed scan
      } catch (e) {
        throw new Error('Regex không hợp lệ: ' + e.message);
      }
    } else {
      marks = await searchMarks(f.text, sl);
      if (!marks) return CANCELLED;
    }
  }
  var out = new Uint32Array(n);
  var count = 0;
  var srcOk = multiSource && f.sources ? f.sources : null; // source index -> shown
  var grp = f.group ? groupMarks(f.group) : null;
  for (var p = 0; p < n; p++) {
    if ((p & 2047) === 0 && sl.due() && (await sl.pause())) return CANCELLED;
    var i = order ? order[p] : p;
    if (!levels[store.level[i]]) continue;
    if (srcOk && !srcOk[sourceOf(i)]) continue;
    if (grp && !grp[i]) continue;
    var ts = store.ts[i];
    if (ts < from || ts > to) continue;
    if (marks && !marks[i]) continue;
    if (pid && store.pid[i] !== pid) continue;
    if (reqIndex !== -1 && store.req[i] !== reqIndex) continue;
    if (f.onlyReq && store.req[i] < 0) continue;
    if (clsOk && !clsOk(store.cls[i])) continue;
    if (threadOk && !threadOk(store.thread[i])) continue;
    if (nc && isNoise(i, nc)) continue;
    out[count++] = i;
  }
  if (re) {
    // P5: few candidates -> test them one by one; many -> scan the text in big windows (cached per pattern)
    var kept = 0;
    if (count <= 20000) {
      for (var c = 0; c < count; c++) {
        if ((c & 255) === 0 && sl.due() && (await sl.pause())) return CANCELLED;
        if (re.test(store.text(out[c]))) out[kept++] = out[c]; // whole entry, like the windowed scan
      }
    } else {
      var rm = await regexMarks(f.text, sl);
      if (!rm) return CANCELLED;
      for (c = 0; c < count; c++) if (rm[out[c]]) out[kept++] = out[c];
    }
    count = kept;
  }
  var idx = out.slice(0, count);
  var qid = nextQueryId++;
  queries.set(qid, idx);
  if (queries.size > 8) queries.delete(queries.keys().next().value);
  var hist = null;
  if (count && result.n) {
    var hFrom = isFinite(from) ? Math.max(from, result.minTs) : result.minTs;
    var hTo = isFinite(to) ? Math.min(to, result.maxTs) : result.maxTs;
    hist = A.histogram(store, idx, hFrom, hTo, 200);
  }
  var levelCounts = [0, 0, 0, 0, 0];
  for (var k = 0; k < count; k++) levelCounts[store.level[idx[k]]]++;
  return { qid: qid, total: count, hist: hist, levelCounts: levelCounts };
}

/** Consecutive entries around entry i, ignoring every filter. */
function context(msg) {
  var before = msg.before || 50;
  var after = msg.after || 50;
  var at = rank ? rank[msg.i] : msg.i;
  var a = Math.max(0, at - before);
  var b = Math.min(store.n, at + after + 1);
  var idx = new Uint32Array(b - a);
  for (var k = 0; k < idx.length; k++) idx[k] = order ? order[a + k] : a + k;
  var qid = nextQueryId++;
  queries.set(qid, idx);
  if (queries.size > 8) queries.delete(queries.keys().next().value);
  return { qid: qid, total: idx.length, pos: at - a, hist: null, levelCounts: null };
}

function summaryText(i) {
  var kind = store.kind[i];
  var r = store.req[i] >= 0 ? result.requests[store.req[i]] : null;
  if (kind && r) {
    if (kind === A.KIND_REQUEST) return '→ ' + r.method + ' ' + r.path + (r.user ? '   user ' + r.user : '');
    if (kind === A.KIND_RESPONSE) {
      return '← ' + (r.status || '?') + ' ' + r.method + ' ' + r.path + (r.dur >= 0 ? '   ' + r.dur + ' ms' : '');
    }
    if (kind === A.KIND_PAYLOAD) {
      var t = store.message(i, 2000);
      var m = /\[BODY REQUEST\]:\s*([\s\S]*)/.exec(t);
      return '· body ' + (m ? m[1].replace(/\s+/g, ' ').slice(0, 300) : '');
    }
  }
  return store.firstLine(i, 600);
}

function row(i) {
  var r = store.req[i];
  return {
    i: i,
    ts: store.ts[i],
    lv: store.level[i],
    th: store.threads.list[store.thread[i]],
    cls: store.classes.list[store.cls[i]],
    msg: summaryText(i),
    multi: store.isMultiLine(i),
    req: r,
    rid: r >= 0 ? result.requests[r].id : null,
    kind: store.kind[i],
    src: sourceOf(i),
  };
}

function rows(msg) {
  var idx = queries.get(msg.qid);
  if (!idx) return { stale: true, rows: [] };
  var out = [];
  var to = Math.min(idx.length, msg.to);
  for (var k = msg.from; k < to; k++) out.push(row(idx[k]));
  return { rows: out };
}

/** First position in a query result (in display order) whose entry is not before entry v. */
function lowerBound(idx, v) {
  var lo = 0, hi = idx.length;
  var key = rank ? rank[v] : v;
  while (lo < hi) {
    var mid = (lo + hi) >> 1;
    if ((rank ? rank[idx[mid]] : idx[mid]) < key) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** Position of entry i in a query result, or of the nearest following entry. */
function position(msg) {
  var idx = queries.get(msg.qid);
  if (!idx) return { pos: -1 };
  var pos = lowerBound(idx, msg.i);
  return { pos: Math.min(pos, idx.length - 1), exact: idx[pos] === msg.i };
}

/** Position in the result of the first entry at or after a time. */
function positionAt(msg) {
  var idx = queries.get(msg.qid);
  if (!idx) return { pos: -1 };
  var lo = 0, hi = idx.length;
  while (lo < hi) {
    var mid = (lo + hi) >> 1;
    if (store.ts[idx[mid]] < msg.ts) lo = mid + 1;
    else hi = mid;
  }
  return { pos: Math.min(lo, idx.length - 1) };
}

/** Next (dir 1) or previous (dir -1) position after pos whose level is at least minLevel. */
function nextLevel(msg) {
  var idx = queries.get(msg.qid);
  if (!idx) return { pos: -1 };
  for (var p = msg.pos + msg.dir; p >= 0 && p < idx.length; p += msg.dir) {
    if (store.level[idx[p]] >= msg.minLevel) return { pos: p };
  }
  return { pos: -1 };
}

function entry(msg) {
  var i = msg.i;
  if (!(i >= 0 && i < store.n)) throw new Error('Dòng log không còn (dữ liệu đã được nạp lại)');
  var f = store.files[store.file[i]];
  var max = 2 << 20;
  var r = store.req[i] >= 0 ? reqRow(result.requests[store.req[i]]) : null;
  return {
    i: i,
    ts: store.ts[i],
    lv: store.level[i],
    th: store.threads.list[store.thread[i]],
    cls: store.classes.list[store.cls[i]],
    pid: store.pid[i],
    file: f.name,
    line: store.line[i],
    text: store.text(i, max),
    truncated: store.end[i] - store.start[i] > max,
    req: r,
  };
}

function exportLogs(msg) {
  var idx = queries.get(msg.qid);
  if (!idx) throw new Error('Kết quả đã cũ, hãy lọc lại');
  var max = Math.min(idx.length, msg.max || 200000);
  var parts = new Array(max);
  for (var k = 0; k < max; k++) parts[k] = store.text(idx[k], 1 << 20);
  return { text: parts.join('\n'), count: max, total: idx.length };
}

// ---------------------------------------------------------------- requests

function reqRow(r) {
  return {
    r: r.r, id: r.id, user: r.user, method: r.method, path: r.path, query: r.query, status: r.status,
    tReq: r.tReq, dur: r.dur, nErr: r.nErr, nWarn: r.nWarn, nLines: r.lines.length, thread: r.thread,
    hasResp: r.eResp >= 0, api: r.method && r.path ? r.method + ' ' + A.normalizePath(r.path) : '',
  };
}

async function reqQuery(msg) {
  var sl = new Slicer(msg);
  var f = msg.filter || {};
  var from = f.from || -Infinity;
  var to = f.to || Infinity;
  var text = (f.text || '').trim().toLowerCase();
  var path = (f.path || '').trim().toLowerCase();
  var user = (f.user || '').trim();
  var minDur = f.minDur ? +f.minDur : 0;
  var out = [];
  var reqs = result.requests;
  for (var k = 0; k < reqs.length; k++) {
    if ((k & 255) === 0 && sl.due() && (await sl.pause())) return CANCELLED;
    if (!reqMatches(reqs[k])) continue;
    out.push(reqRow(reqs[k]));
  }
  var methods = {};
  result.requests.forEach(function (r) { if (r.method) methods[r.method] = 1; });
  return { rows: out, methods: Object.keys(methods).sort() };

  function reqMatches(r) {
    if (r.tReq < from || r.tReq > to) return false;
    if (f.method && r.method !== f.method) return false;
    if (user && r.user !== user) return false;
    if (f.api && r.method + ' ' + A.normalizePath(r.path) !== f.api) return false;
    if (path && r.path.toLowerCase().indexOf(path) < 0) return false;
    if (minDur && !(r.dur >= minDur)) return false;
    switch (f.status) {
      case '2xx': if (!(r.status >= 200 && r.status < 300)) return false; break;
      case '4xx': if (!(r.status >= 400 && r.status < 500)) return false; break;
      case '5xx': if (!(r.status >= 500)) return false; break;
      case 'bad': if (!(r.status >= 400 || r.nErr)) return false; break;
      case 'err': if (!r.nErr) return false; break;
      case 'noresp': if (r.eResp >= 0) return false; break;
    }
    if (text) {
      var hay = r.id + '\n' + r.path + '\n' + r.query;
      if (hay.toLowerCase().indexOf(text) < 0) {
        var bodies = [r.eReq, r.ePay, r.eResp]
          .filter(function (e) { return e >= 0; })
          .map(function (e) { return store.message(e, 1 << 20); })
          .join('\n');
        if (bodies.toLowerCase().indexOf(text) < 0) return false;
      }
    }
    return true;
  }
}

function reqDetail(msg) {
  var r = result.requests[msg.r];
  if (!r) throw new Error('Không tìm thấy request');
  return {
    req: reqRow(r),
    request: r.eReq >= 0 ? store.message(r.eReq, 4 << 20) : null,
    payload: r.ePay >= 0 ? store.message(r.ePay, 4 << 20) : null,
    response: r.eResp >= 0 ? store.message(r.eResp, 4 << 20) : null,
    lines: r.lines.slice(0, 2000).map(row),
    steps: r.steps.concat(r.openSteps || []).map(function (id) { return spanRow(result.spans[id]); }),
  };
}

// ---------------------------------------------------------------- problems and endpoints

function groupsIn(from, to) {
  var all = !from && !to;
  var lo = from || -Infinity;
  var hi = to || Infinity;
  var out = [];
  result.groups.forEach(function (g) {
    var count = g.count;
    var first = g.first;
    var last = g.last;
    var lines = g.lines;
    var reqs = g.reqs;
    var days = [];
    if (all) {
      g.days.forEach(function (c, d) { days.push([d, c]); });
    } else {
      // every figure of the row is limited to the range, not only the count
      count = 0;
      first = Infinity;
      last = -Infinity;
      var dayMap = new Map();
      var reqSet = new Set();
      for (var k = 0; k < g.heads.length; k++) {
        var h = g.heads[k];
        var ts = store.ts[h];
        if (ts >= lo && ts <= hi) {
          count++;
          if (ts < first) first = ts;
          if (ts > last) last = ts;
          var d = Math.floor(ts / 86400000);
          dayMap.set(d, (dayMap.get(d) || 0) + 1);
          if (store.req[h] >= 0) reqSet.add(store.req[h]);
        }
      }
      if (!count) return;
      lines = count;
      for (var q = 0; q < g.more.length; q++) {
        var tq = store.ts[g.more[q]];
        if (tq >= lo && tq <= hi) lines++;
      }
      reqs = reqSet.size;
      dayMap.forEach(function (c, d2) { days.push([d2, c]); });
    }
    out.push({
      key: g.key, level: g.level, cls: g.cls, title: g.title, root: g.root, count: count, lines: lines,
      firstEver: g.first, first: first, last: last, days: days, reqs: reqs, sample: g.sample,
    });
  });
  return out;
}

function groups(msg) {
  return { groups: groupsIn(msg.from, msg.to) };
}

function groupDetail(msg) {
  var g = result.groups.find(function (x) { return x.key === msg.key; });
  if (!g) throw new Error('Không tìm thấy nhóm');
  var lo = msg.from || -Infinity;
  var hi = msg.to || Infinity;
  var heads = g.heads.filter(function (i) { return store.ts[i] >= lo && store.ts[i] <= hi; });
  return {
    sample: entry({ i: heads.length ? heads[0] : g.sample }),
    rows: heads.slice(0, 2000).map(row),
    total: heads.length,
  };
}

function apis(msg) {
  if (!msg.from && !msg.to) return { apis: result.apis };
  var lo = msg.from || -Infinity;
  var hi = msg.to || Infinity;
  var map = new Map();
  result.requests.forEach(function (r) {
    if (!r.method || !r.path || r.tReq < lo || r.tReq > hi) return;
    var key = r.method + ' ' + A.normalizePath(r.path);
    var a = map.get(key);
    if (!a) {
      a = { key: key, method: r.method, path: A.normalizePath(r.path), count: 0, s4: 0, s5: 0, errors: 0, durs: [], users: new Set(), last: 0 };
      map.set(key, a);
    }
    a.count++;
    if (r.status >= 500) a.s5++;
    else if (r.status >= 400) a.s4++;
    if (r.nErr) a.errors++;
    if (r.dur >= 0) a.durs.push(r.dur);
    if (r.user) a.users.add(r.user);
    if (r.tReq > a.last) a.last = r.tReq;
  });
  var out = [];
  map.forEach(function (a) {
    a.durs.sort(function (x, y) { return x - y; });
    var sum = a.durs.reduce(function (s, v) { return s + v; }, 0);
    var pct = function (p) {
      return a.durs.length ? a.durs[Math.min(a.durs.length - 1, Math.max(0, Math.ceil((p / 100) * a.durs.length) - 1))] : null;
    };
    out.push({
      key: a.key, method: a.method, path: a.path, count: a.count, s4: a.s4, s5: a.s5, errors: a.errors,
      p50: pct(50), p95: pct(95), max: a.durs.length ? a.durs[a.durs.length - 1] : null,
      avg: a.durs.length ? Math.round(sum / a.durs.length) : null, users: a.users.size, last: a.last,
    });
  });
  out.sort(function (x, y) { return y.count - x.count; });
  return { apis: out };
}

// ---------------------------------------------------------------- users (#2)

function statusLevel(r) {
  if (r.status >= 500 || r.nErr || r.eResp < 0) return 4;
  if (r.status >= 400) return 3;
  return 2;
}

/** Request activity of one user: counts, endpoints and a histogram (2xx = INFO, 4xx = WARN, 5xx / ERROR = ERROR). */
function userSummary(msg) {
  var user = String(msg.user || '').trim();
  var lo = msg.from || -Infinity;
  var hi = msg.to || Infinity;
  var reqs = result.requests.filter(function (r) { return r.user === user && r.tReq >= lo && r.tReq <= hi; });
  if (!reqs.length) return { user: user, count: 0 };
  reqs.sort(function (a, b) { return a.tReq - b.tReq; });
  var s = { user: user, count: reqs.length, first: reqs[0].tReq, last: reqs[reqs.length - 1].tReq, s4: 0, s5: 0, err: 0, slow: 0, noResp: 0 };
  var apiMap = new Map();
  reqs.forEach(function (r) {
    if (r.status >= 500) s.s5++;
    else if (r.status >= 400) s.s4++;
    if (r.nErr) s.err++;
    if (r.eResp < 0) s.noResp++;
    if (r.dur >= 3000) s.slow++;
    var key = r.method + ' ' + A.normalizePath(r.path);
    var a = apiMap.get(key) || { api: key, count: 0, bad: 0 };
    a.count++;
    if (statusLevel(r) >= 3) a.bad++;
    apiMap.set(key, a);
  });
  s.apis = Array.from(apiMap.values()).sort(function (a, b) { return b.count - a.count; }).slice(0, 10);
  s.nApis = apiMap.size;
  var from = isFinite(lo) ? lo : s.first;
  var to = isFinite(hi) ? hi : s.last;
  s.hist = A.histogramOf(reqs.length, function (k) { return reqs[k].tReq; }, function (k) { return statusLevel(reqs[k]); }, from, Math.max(to, from + 60e3), 160);
  return s;
}

/** Users by number of requests, for the User ID suggestions. */
function topUsers() {
  var m = new Map();
  result.requests.forEach(function (r) { if (r.user) m.set(r.user, (m.get(r.user) || 0) + 1); });
  return { users: Array.from(m.entries()).sort(function (a, b) { return b[1] - a[1]; }).slice(0, 500) };
}

// ---------------------------------------------------------------- missing messages (#4) and report (#6)

function missing(msg) {
  return { missing: A.missingMessages(store, result, msg.from, msg.to) };
}

/** Days (UTC wall clock of the log) that have entries, with line counts. */
function days() {
  var m = new Map();
  for (var i = 0; i < store.n; i++) {
    var d = Math.floor(store.ts[i] / 86400000);
    m.set(d, (m.get(d) || 0) + 1);
  }
  return { days: Array.from(m.entries()).sort(function (a, b) { return a[0] - b[0]; }) };
}

/** Everything the Markdown report (#6) needs for a time range. */
function report(msg) {
  var from = msg.from;
  var to = msg.to;
  var levelCounts = [0, 0, 0, 0, 0];
  var n = 0;
  for (var i = 0; i < store.n; i++) {
    var ts = store.ts[i];
    if (ts < from || ts > to) continue;
    n++;
    levelCounts[store.level[i]]++;
  }
  var rq = { total: 0, s2: 0, s3: 0, s4: 0, s5: 0, noResp: 0, withErr: 0, slow: 0, users: 0 };
  var users = new Set();
  var slowest = [];
  result.requests.forEach(function (r) {
    if (r.tReq < from || r.tReq > to) return;
    rq.total++;
    if (r.eResp < 0) rq.noResp++;
    else if (r.status >= 500) rq.s5++;
    else if (r.status >= 400) rq.s4++;
    else if (r.status >= 300) rq.s3++;
    else rq.s2++;
    if (r.nErr) rq.withErr++;
    if (r.dur >= 3000) rq.slow++;
    if (r.user) users.add(r.user);
    if (r.dur >= 0) slowest.push(r);
  });
  rq.users = users.size;
  slowest.sort(function (a, b) { return b.dur - a.dur; });
  var lifecycle = result.lifecycle.filter(function (e) { return e.ts >= from && e.ts <= to; });
  var groupList = groupsIn(from, to).sort(function (a, b) { return b.level - a.level || b.count - a.count; });
  var apiList = apis({ from: from, to: to }).apis;
  return {
    from: from, to: to, files: store.files.map(function (f) { return f.name; }),
    n: n, levelCounts: levelCounts, requests: rq,
    slowest: slowest.slice(0, 5).map(reqRow),
    lifecycle: lifecycle,
    groups: groupList.slice(0, 15).map(function (g) {
      return { level: g.level, cls: g.cls, title: g.title, root: g.root, count: g.count, reqs: g.reqs, isNew: g.firstEver >= from, first: g.first, last: g.last };
    }),
    newGroups: groupList.filter(function (g) { return g.firstEver >= from; }).length,
    totalGroups: groupList.length,
    badApis: apiList.filter(function (a) { return a.s5 + a.errors > 0; })
      .sort(function (a, b) { return b.s5 + b.errors - (a.s5 + a.errors); }).slice(0, 10),
    slowApis: apiList.filter(function (a) { return a.p95 != null; })
      .sort(function (a, b) { return b.p95 - a.p95; }).slice(0, 5),
    missing: A.missingMessages(store, result, from, to),
    spans: result.spans ? spanFailures(from, to) : [],
  };
}

/** Batch runs that failed or never finished in a range (LogUtil steps of API requests are left out). */
function spanFailures(from, to) {
  return result.spans
    .filter(function (sp) { return sp.group !== 'DREAM' && sp.status !== 'ok' && sp.start >= from && sp.start <= to; })
    .map(spanRow);
}

// ---------------------------------------------------------------- START/END spans (#8)

function spanRow(sp) {
  return {
    // id = the START entry: stable when a later append closes other spans (array positions change then)
    id: sp.iStart, group: sp.group, key: sp.key, fn: sp.fn, cls: sp.cls, thread: sp.thread, pid: sp.pid,
    start: sp.start, end: sp.end, dur: sp.dur, nErr: sp.nErr, nWarn: sp.nWarn, status: sp.status,
    req: sp.req == null ? -1 : sp.req, job: sp.group + ' · ' + sp.fn,
  };
}

function spanStats() {
  var s = { total: 0, jobs: 0, error: 0, open: 0, steps: 0 };
  var jobs = new Set();
  result.spans.forEach(function (sp) {
    if (sp.group === 'DREAM') {
      s.steps++;
      return;
    }
    s.total++;
    jobs.add(sp.group + ' · ' + sp.fn);
    if (sp.status === 'error') s.error++;
    else if (sp.status === 'open') s.open++;
  });
  s.jobs = jobs.size;
  return s;
}

/** Spans for the Batch tab, and statistics per job (group + function). */
function spanQuery(msg) {
  var f = msg.filter || {};
  var lo = f.from || -Infinity;
  var hi = f.to || Infinity;
  var text = (f.text || '').trim().toLowerCase();
  var rows = [];
  var jobs = new Map();
  result.spans.forEach(function (sp) {
    if (sp.start < lo || sp.start > hi) return;
    if (!f.steps && sp.group === 'DREAM') return;
    var job = sp.group + ' · ' + sp.fn;
    var j = jobs.get(job);
    if (!j) {
      j = { job: job, group: sp.group, fn: sp.fn, count: 0, error: 0, open: 0, durs: [], last: 0, lastStatus: '' };
      jobs.set(job, j);
    }
    j.count++;
    if (sp.status === 'error') j.error++;
    if (sp.status === 'open') j.open++;
    if (sp.dur >= 0) j.durs.push(sp.dur);
    if (sp.start >= j.last) {
      j.last = sp.start;
      j.lastStatus = sp.status;
    }
    if (f.job && job !== f.job) return;
    if (f.status === 'bad' && sp.status === 'ok') return;
    if (f.status && f.status !== 'bad' && sp.status !== f.status) return;
    if (text && (job + ' ' + sp.key + ' ' + sp.cls + ' ' + sp.thread).toLowerCase().indexOf(text) < 0) return;
    rows.push(spanRow(sp));
  });
  var jobList = [];
  jobs.forEach(function (j) {
    j.durs.sort(function (a, b) { return a - b; });
    var pct = function (p) {
      return j.durs.length ? j.durs[Math.min(j.durs.length - 1, Math.max(0, Math.ceil((p / 100) * j.durs.length) - 1))] : null;
    };
    jobList.push({
      job: j.job, group: j.group, fn: j.fn, count: j.count, error: j.error, open: j.open,
      p50: pct(50), p95: pct(95), max: j.durs.length ? j.durs[j.durs.length - 1] : null, last: j.last, lastStatus: j.lastStatus,
    });
  });
  jobList.sort(function (a, b) { return b.error + b.open - (a.error + a.open) || b.count - a.count; });
  return { rows: rows, jobs: jobList };
}

/** A span with the lines its thread wrote between START and END. */
function spanDetail(msg) {
  var sp = result.spans.find(function (x) { return x.iStart === msg.span; });
  if (!sp) throw new Error('Không tìm thấy lần chạy');
  var th = store.thread[sp.iStart];
  var stop = sp.iEnd >= 0 ? sp.iEnd : Math.min(store.n - 1, sp.iStart + 50000);
  var lines = [];
  var more = 0;
  for (var j = sp.iStart; j <= stop; j++) {
    if (store.thread[j] !== th || store.pid[j] !== sp.pid) continue;
    if (lines.length < 2000) lines.push(j);
    else more++;
  }
  return { span: spanRow(sp), lines: lines.map(row), more: more, iStart: sp.iStart };
}

function histogramFor(msg) {
  return A.histogram(store, null, msg.from, msg.to, msg.buckets || 240);
}

// ---------------------------------------------------------------- dispatch

var handlers = {
  load: load,
  append: append,
  query: query,
  context: context,
  rows: rows,
  position: position,
  positionAt: positionAt,
  nextLevel: nextLevel,
  entry: entry,
  exportLogs: exportLogs,
  reqQuery: reqQuery,
  reqDetail: reqDetail,
  groups: groups,
  groupDetail: groupDetail,
  apis: apis,
  histogram: histogramFor,
  userSummary: userSummary,
  topUsers: topUsers,
  missing: missing,
  days: days,
  report: report,
  spanQuery: spanQuery,
  spanDetail: spanDetail,
};

self.onmessage = function (e) {
  var msg = e.data;
  if (msg.gen > 0 && msg.kind) latestGen[msg.kind] = Math.max(latestGen[msg.kind] || 0, msg.gen);
  var handler = handlers[msg.type];
  Promise.resolve()
    .then(function () {
      if (!handler) throw new Error('Unknown message ' + msg.type);
      if (msg.type !== 'load' && !store) throw new Error('Chưa có dữ liệu');
      return handler(msg);
    })
    .then(function (data) {
      self.postMessage({ id: msg.id, ok: true, data: data });
    })
    .catch(function (err) {
      self.postMessage({ id: msg.id, ok: false, error: err && err.message ? err.message : String(err) });
    });
};
