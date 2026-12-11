/*
 * Log Lens analyzer: builds requests, error groups, API statistics and lifecycle events from a parsed store.
 * Incremental: process() continues where the last call stopped, so "Theo dõi" only analyzes appended lines. It only
 * decodes the entries it needs (LoggingService blocks, WARN/ERROR, request-id markers, startup and START/END lines).
 */
(function (root, factory) {
  var api = factory(typeof module === 'object' && module.exports ? require('./parser.js') : root.LogParser);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.LogAnalyzer = api;
})(typeof self !== 'undefined' ? self : this, function (P) {
  'use strict';

  var KIND_NONE = 0, KIND_REQUEST = 1, KIND_PAYLOAD = 2, KIND_RESPONSE = 3;
  var BLOCK_RE = /^\s*LOGGING (REQUEST|PAYLOAD|RESPONSE)/;
  var REQ_ID_RE = /\[REQUEST-ID\]:\s*([0-9a-fA-F-]{8,})/;
  var DREAM_RE = /DREAM\s+-\s+([0-9a-fA-F-]{36})/;
  var USER_RE = /\[USER-ID\]:\s*(\S+)/;
  var METHOD_RE = /\[METHOD\]:\s*(\w+)/;
  var PATH_RE = /\[PATH\]:\s*(\S+)/;
  var QUERY_RE = /\[QUERIES\]:\s*(.*)/;
  var STATUS_RE = /\[STATUS\]:\s*(\d+)/;
  var STARTED_RE = /^Started (\S+) in ([\d.]+) seconds/;
  var CAUSED_RE = /^\s*Caused by:\s*(.+)$/gm;
  var EXCEPTION_LINE_RE = /^\s*([\w$.]+(?:Exception|Error)\b[^\n]*)$/m;
  var MAX_ATTACH_SPAN = 20000; // entries scanned between a request and its response
  var INCIDENT_GAP_MS = 50; // ERROR lines on one thread this close together are one incident
  var PID_REUSE_MS = 10 * 60e3; // a pid seen again within this time is two processes interleaving, not a restart
  var DAY = 86400000;

  var BASIC_EXC_RE = /BasicException\(code=(\w+), message=(.*?)(?:, data=.*)?, errors=\[([^\]]*)\]\)\s*$/;
  var MISSING_MSG_RE = /^Can not found message with code (\S+)/;

  /** Replaces the variable parts of a message so similar errors share one fingerprint. */
  function normalize(s) {
    return s
      .replace(/[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}/g, '<uuid>')
      .replace(/\b0x[0-9a-fA-F]+\b/g, '<hex>')
      .replace(/@[0-9a-fA-F]{4,}\b/g, '@<hex>')
      .replace(/\d+(\.\d+)?/g, '<n>')
      .replace(/\s+/g, ' ')
      .trim()
      .slice(0, 240);
  }

  /** Replaces id-like path segments with {id} so calls to the same endpoint are counted together. */
  function normalizePath(path) {
    var q = path.indexOf('?');
    if (q >= 0) path = path.slice(0, q);
    return path
      .split('/')
      .map(function (seg) {
        if (!seg) return seg;
        if (/^\d+$/.test(seg)) return '{id}';
        if (/^[0-9a-fA-F-]{16,}$/.test(seg)) return '{id}';
        // Codes such as H11010301 are ids; screen codes such as LA3600 or AM211 are part of the endpoint
        if (seg.length >= 8 && /\d/.test(seg) && seg.match(/\d/g).length / seg.length > 0.6) return '{id}';
        return seg;
      })
      .join('/');
  }

  function percentile(sorted, p) {
    if (!sorted.length) return null;
    var idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil((p / 100) * sorted.length) - 1));
    return sorted[idx];
  }

  /** Root cause of an entry: the last "Caused by:" line, else the first exception line of a stack trace. */
  function rootCause(text) {
    var last = null;
    var m;
    CAUSED_RE.lastIndex = 0;
    while ((m = CAUSED_RE.exec(text))) last = m[1];
    if (last) return last.trim();
    var nl = text.indexOf('\n');
    if (nl < 0) return null;
    var e = EXCEPTION_LINE_RE.exec(text.slice(nl + 1, nl + 1 + 4000));
    return e ? e[1].trim() : null;
  }

  // ---------------------------------------------------------------- start/end spans (#8)

  var DEFAULT_SPANS = [
    '^(\\S+) - (\\S+) =+>START-(\\S+?)<=+$ => ^(\\S+) - (\\S+) =+>END-(\\S+?)<=+$',
    '^\\*\\*\\* Start (execute)$ => ^\\*\\*\\* End (execute)$',
  ].join('\n');
  var MAX_SPAN_SCAN = 50000; // entries scanned to count the errors inside a span

  /** Longest literal run of a regex source (for a cheap byte pre-check), or '' when none is long enough. */
  function literalOf(src) {
    // with alternatives no literal is required (a "|" counts unless an odd number of backslashes escapes it)
    if (/(^|[^\\])(\\\\)*\|/.test(src)) return '';
    // lookarounds, named groups, escapes that stand for other characters, back references, optional groups:
    // a literal read off the source would not be required, so no pre-check
    if (/\(\?|\\[xucpkP0-9]|\)[?*{]/.test(src)) return '';
    var best = '';
    var cur = '';
    for (var k = 0; k < src.length; k++) {
      var c = src[k];
      if (c === '\\') {
        var nx = src[k + 1];
        k++;
        if (nx && /[^\w\s]/.test(nx)) { cur += nx; continue; }
        if (cur.length > best.length) best = cur;
        cur = '';
        continue;
      }
      if ('^$.*+?()[]{}|'.indexOf(c) >= 0) {
        // "?", "*" and "{" may drop the previous character, so it is not part of the literal ("+" keeps one)
        if ('*?{'.indexOf(c) >= 0) cur = cur.slice(0, -1);
        if (cur.length > best.length) best = cur;
        cur = '';
        if (c === '[' || c === '{') {
          // skip the class / count
          var closeCh = c === '[' ? ']' : '}';
          var q = k + 1;
          if (c === '[' && src[q] === '^') q++;
          if (c === '[' && src[q] === ']') q++; // "[]...]": the first "]" is a member
          while (q < src.length && src[q] !== closeCh) q += src[q] === '\\' ? 2 : 1; // "\]" inside does not close
          if (q >= src.length) return ''; // unclosed: unclear, no pre-check
          k = q;
        }
        continue;
      }
      cur += c;
    }
    if (cur.length > best.length) best = cur;
    return best.length >= 3 ? best : '';
  }

  /** Parses "regex START => regex END" lines. Invalid lines are skipped (reported in .errors). */
  function compileSpans(text) {
    var out = [];
    out.errors = [];
    String(text == null ? DEFAULT_SPANS : text).split(/\r?\n/).forEach(function (line) {
      line = line.trim();
      if (!line || line[0] === '#') return;
      var k = line.indexOf(' => ');
      if (k < 0) {
        out.errors.push(line);
        return;
      }
      try {
        var start = new RegExp(line.slice(0, k).trim());
        var end = new RegExp(line.slice(k + 4).trim());
        var lit = function (re) {
          var l = literalOf(re.source);
          return l ? new TextEncoder().encode(l) : null;
        };
        out.push({ start: start, end: end, startLit: lit(start), endLit: lit(end) });
      } catch (e) {
        out.errors.push(line);
      }
    });
    return out;
  }

  /** True when the first line of entry i (up to 400 bytes) contains the byte string lit. */
  function firstLineHas(store, i, lit) {
    var b = store.bytesOf(i);
    var s = store.msg[i];
    var e = Math.min(store.end[i], s + 400);
    var n0 = lit[0];
    var len = lit.length;
    for (var p = s; p <= e - len; p++) {
      var c = b[p];
      if (c === 10 && p > s + 1) return false; // first line done (the message may start with a newline)
      if (c !== n0) continue;
      var j = 1;
      while (j < len && b[p + j] === lit[j]) j++;
      if (j === len) return true;
    }
    return false;
  }

  // ---------------------------------------------------------------- analyzer

  /**
   * Incremental analyzer. process(from, to) handles the entries in [from, to) in order; result() returns the
   * derived lists (error groups, endpoints, spans) for everything processed so far.
   */
  function Analyzer(store, opts) {
    opts = opts || {};
    this.store = store;
    this.done = 0;
    this.spanDefs = compileSpans(opts.spans);
    this.levelCounts = [0, 0, 0, 0, 0];
    this.classCounts = new Map();
    this.requests = [];
    this.reqById = new Map();
    this.lifecycle = [];
    this.groups = new Map();
    this.incidentByThread = new Map(); // thread id -> { group, lastIdx, lastTs, cls, level }
    this.lastBasicByThread = new Map(); // thread id -> the last BasicException line on it
    this.missing = new Map(); // message key -> aggregate (#4)
    this.spans = [];
    this.openSpans = new Map(); // thread + groups -> stack of open START entries
    this.lastPid = []; // per source (#9): a source switch is not a restart
    this.pidLastTs = []; // per source: pid -> time of its last line, when another pid took over
    this.minTs = Infinity;
    this.maxTs = -Infinity;
    this.flags = []; // per class id: 1 LoggingService, 2 LogUtil
  }

  Analyzer.prototype.classFlag = function (c) {
    var f = this.flags[c];
    if (f === undefined) {
      var name = this.store.classes.list[c];
      f = /LoggingService$/.test(name) ? 1 : /LogUtil$/.test(name) ? 2 : 0;
      this.flags[c] = f;
    }
    return f;
  };

  Analyzer.prototype.getRequest = function (id) {
    var r = this.reqById.get(id);
    if (r === undefined) {
      r = {
        r: this.requests.length, id: id, user: '', method: '', path: '', query: '', status: 0,
        tReq: 0, tResp: 0, dur: -1, eReq: -1, ePay: -1, eResp: -1, eFirst: -1,
        thread: '', nErr: 0, nWarn: 0, lines: [], steps: [],
      };
      this.requests.push(r);
      this.reqById.set(id, r);
    }
    return r;
  };

  Analyzer.prototype.attach = function (i, r) {
    var store = this.store;
    if (store.req[i] === r.r) return;
    store.req[i] = r.r;
    r.lines.push(i);
    if (r.eFirst < 0 || i < r.eFirst) r.eFirst = i;
    var l = store.level[i];
    if (l === P.LV_ERROR) r.nErr++;
    else if (l === P.LV_WARN) r.nWarn++;
  };

  Analyzer.prototype.process = function (from, to) {
    var store = this.store;
    var threads = store.threads.list;
    if (from !== this.done) throw new Error('Analyzer.process must continue at ' + this.done);
    for (var i = from; i < to; i++) {
      var ts = store.ts[i];
      if (ts < this.minTs) this.minTs = ts;
      if (ts > this.maxTs) this.maxTs = ts;
      var lv = store.level[i];
      this.levelCounts[lv]++;
      var c = store.cls[i];
      this.classCounts.set(c, (this.classCounts.get(c) || 0) + 1);
      store.kind[i] = KIND_NONE;
      store.req[i] = -1;

      // Restarts: the process id changed
      var pid = store.pid[i];
      var src = store.files[store.file[i]].source || 0;
      var prev = this.lastPid[src];
      if (pid !== prev) {
        // while one process stops and the next starts both write to the log: switching back to a pid that was
        // writing a moment ago is not a restart
        var seen = this.pidLastTs[src] || (this.pidLastTs[src] = new Map());
        if (prev !== undefined) seen.set(prev, this.lastPidTs);
        var back = seen.get(pid);
        if (prev !== undefined && !(back !== undefined && ts - back < PID_REUSE_MS)) {
          this.lifecycle.push({ type: 'restart', ts: ts, i: i, pid: pid, prevPid: prev, source: src });
        }
        this.lastPid[src] = pid;
      }
      this.lastPidTs = ts;

      var flag = this.classFlag(c);
      // LOGGING REQUEST / PAYLOAD / RESPONSE blocks
      if (flag === 1 && this.requestBlock(i, ts)) continue; // other LoggingService lines are analyzed as usual

      var first = null;
      // "DREAM - <request id>" markers written by LogUtil
      if (flag === 2) {
        first = store.firstLine(i, 400); // the same text spanLine would read
        var dm = DREAM_RE.exec(first);
        if (dm) this.attach(i, this.getRequest(dm[1].toLowerCase()));
      }

      if (this.spanDefs.length) this.spanLine(i, ts, first);

      // Startup finished
      if (lv === P.LV_INFO && threads[store.thread[i]] === 'main') {
        var sm = STARTED_RE.exec(store.firstLine(i, 300));
        if (sm) this.lifecycle.push({ type: 'started', ts: ts, i: i, pid: pid, app: sm[1], seconds: +sm[2] });
      }

      if (lv >= P.LV_WARN) this.addProblem(i, ts, lv, c);
    }
    this.done = to;
    return this;
  };

  Analyzer.prototype.requestBlock = function (i, ts) {
    var store = this.store;
    var text = store.message(i, 1 << 16);
    var bm = BLOCK_RE.exec(text);
    if (!bm) return false;
    var idm = REQ_ID_RE.exec(text);
    if (!idm) return false;
    var r = this.getRequest(idm[1].toLowerCase());
    var m;
    if (bm[1] === 'REQUEST') {
      store.kind[i] = KIND_REQUEST;
      r.eReq = i;
      r.tReq = ts;
      r.thread = store.threads.list[store.thread[i]];
      if ((m = USER_RE.exec(text))) r.user = m[1];
      if ((m = METHOD_RE.exec(text))) r.method = m[1].toUpperCase();
      if ((m = PATH_RE.exec(text))) r.path = m[1];
      if ((m = QUERY_RE.exec(text))) r.query = m[1].trim() === 'null' ? '' : m[1].trim();
    } else if (bm[1] === 'PAYLOAD') {
      store.kind[i] = KIND_PAYLOAD;
      r.ePay = i;
    } else {
      store.kind[i] = KIND_RESPONSE;
      r.eResp = i;
      r.tResp = ts;
      if ((m = STATUS_RE.exec(text))) r.status = +m[1];
    }
    this.attach(i, r);
    if (bm[1] === 'RESPONSE' && r.eReq >= 0 && r.eResp > r.eReq) {
      // the lines written on the request's thread between its REQUEST and RESPONSE blocks belong to it
      r.dur = r.tResp - r.tReq;
      var th = store.thread[r.eReq];
      var pidOf = store.pid[r.eReq];
      var fileOf = store.file[r.eReq];
      var stop = Math.min(r.eResp, r.eReq + MAX_ATTACH_SPAN);
      for (var j = r.eReq + 1; j < stop; j++) {
        if (store.thread[j] === th && store.pid[j] === pidOf && store.req[j] < 0 && store.file[j] === fileOf) this.attach(j, r);
      }
      r.lines.sort(function (a, b) { return a - b; });
    }
    return true;
  };

  /** START/END pairs (#8): LogUtil functions, batch strategies. */
  Analyzer.prototype.spanLine = function (i, ts, first) {
    var store = this.store;
    var defs = this.spanDefs;
    for (var d = 0; d < defs.length; d++) {
      var def = defs[d];
      var isStart = !def.startLit || firstLineHas(store, i, def.startLit);
      var isEnd = !def.endLit || firstLineHas(store, i, def.endLit);
      if (!isStart && !isEnd) continue;
      if (first === null) first = store.firstLine(i, 400);
      var m;
      // thread names repeat across processes and sources ("main", "scheduling-1"): pair START/END within one
      var th = (store.files[store.file[i]].source || 0) + '|' + store.pid[i] + '|' + store.thread[i];
      if (isStart && (m = def.start.exec(first))) {
        var k = d + '|' + th + '|' + m.slice(1).join('|');
        var stack = this.openSpans.get(k);
        if (!stack) this.openSpans.set(k, (stack = []));
        stack.push({ i: i, ts: ts, groups: m.slice(1), def: d });
        return;
      }
      if (isEnd && (m = def.end.exec(first))) {
        var key = d + '|' + th + '|' + m.slice(1).join('|');
        var st = this.openSpans.get(key);
        if (!st || !st.length) return;
        var open = st.pop();
        if (!st.length) this.openSpans.delete(key);
        this.spans.push(this.makeSpan(open, i, ts, this.spans.length));
        return;
      }
    }
  };

  /** A span from its START; iEnd -1 = still open (built anew by every result(), so it must not touch lasting state). */
  Analyzer.prototype.makeSpan = function (open, iEnd, tEnd, id) {
    var store = this.store;
    var g = open.groups;
    var cls = store.classes.list[store.cls[open.i]];
    var sp = {
      id: id,
      group: g.length >= 2 ? g[0] : cls.replace(/^.*\./, ''),
      key: g.length >= 3 ? g[1] : '',
      fn: g.length ? g[g.length - 1] : '',
      cls: cls,
      thread: store.threads.list[store.thread[open.i]],
      pid: store.pid[open.i],
      iStart: open.i,
      iEnd: iEnd,
      start: open.ts,
      end: iEnd >= 0 ? tEnd : null,
      dur: iEnd >= 0 ? tEnd - open.ts : -1,
      nErr: 0,
      nWarn: 0,
      status: 'open',
    };
    if (iEnd >= 0) {
      var th = store.thread[open.i];
      var pidOf = store.pid[open.i];
      var stop = Math.min(iEnd, open.i + MAX_SPAN_SCAN);
      for (var j = open.i + 1; j < stop; j++) {
        if (store.thread[j] !== th || store.pid[j] !== pidOf) continue; // a new process may reuse the thread name
        if (store.level[j] === P.LV_ERROR) sp.nErr++;
        else if (store.level[j] === P.LV_WARN) sp.nWarn++;
      }
      sp.status = sp.nErr ? 'error' : 'ok';
    }
    // LogUtil steps inside an API request: "DREAM - <request id> ==>START-fn<=="
    if (sp.group === 'DREAM' && /^[0-9a-fA-F-]{36}$/.test(sp.key)) {
      var r = this.reqById.get(sp.key.toLowerCase());
      if (r) (iEnd >= 0 ? r.steps : r.openSteps || (r.openSteps = [])).push(sp.id);
      sp.req = r ? r.r : -1;
    }
    return sp;
  };

  /** True when the pid + thread of entry b wrote no line strictly between entries a and b. */
  Analyzer.prototype.threadQuiet = function (a, b) {
    var store = this.store;
    var th = store.thread[b], pid = store.pid[b];
    if (b - a > 5000) return false;
    for (var j = a + 1; j < b; j++) if (store.thread[j] === th && store.pid[j] === pid) return false;
    return true;
  };

  Analyzer.prototype.addProblem = function (i, ts, lv, c) {
    var store = this.store;
    var classes = store.classes.list;
    var first = store.firstLine(i, 600);
    if (lv === P.LV_ERROR) this.noteMessageKey(i, ts, first);
    var multi = store.isMultiLine(i);
    var full = multi ? store.message(i, 1 << 18) : first;
    var root = multi ? rootCause(full) : null;

    if (lv === P.LV_ERROR && /^Application run failed/.test(first)) {
      this.lifecycle.push({ type: 'failed', ts: ts, i: i, pid: store.pid[i], cause: root || first });
    }

    // Several ERROR lines written together on one thread (ExceptionInterceptor writes three per exception)
    // count as one incident of the group of the first line.
    var th = store.pid[i] + '|' + store.thread[i];
    var inc = this.incidentByThread.get(th);
    // the class may differ (a client logs the failure, then its caller does); the thread must not have written
    // anything else in between
    if (inc && inc.level === lv && ts - inc.lastTs <= INCIDENT_GAP_MS && this.threadQuiet(inc.lastIdx, i)) {
      inc.lastTs = ts;
      inc.lastIdx = i;
      inc.group.lines++;
      inc.group.more.push(i); // every line: range counts and the Logs group filter need them all
      return;
    }

    var fp = normalize(first);
    if (root && normalize(root) !== fp) fp += ' ← ' + normalize(root);
    var key = lv + '|' + classes[c] + '|' + fp;
    var g = this.groups.get(key);
    if (!g) {
      g = {
        key: key, level: lv, cls: classes[c], title: first.slice(0, 400), root: root ? root.slice(0, 400) : '',
        count: 0, lines: 0, first: ts, last: ts, sample: i, days: new Map(), heads: [], more: [], reqs: 0,
      };
      this.groups.set(key, g);
    }
    g.count++;
    g.lines++;
    // several sources are stored one after another, so the order of processing is not the order of time
    if (ts < g.first) g.first = ts;
    if (ts > g.last) g.last = ts;
    var day = Math.floor(ts / DAY);
    g.days.set(day, (g.days.get(day) || 0) + 1);
    g.heads.push(i);
    this.incidentByThread.set(th, { group: g, lastIdx: i, lastTs: ts, cls: c, level: lv });
  };

  /** "Can not found message with code x" refers to the BasicException logged just before on the same thread. */
  Analyzer.prototype.noteMessageKey = function (i, ts, first) {
    var th = this.store.pid[i] + '|' + this.store.thread[i];
    var bm = BASIC_EXC_RE.exec(first);
    if (bm) {
      this.lastBasicByThread.set(th, { i: i, ts: ts, code: bm[1], message: bm[2], errors: bm[3] || '' });
      return;
    }
    var mm = MISSING_MSG_RE.exec(first);
    if (!mm) return;
    var key = mm[1];
    var m = this.missing.get(key);
    if (!m) {
      m = { key: key, count: 0, first: ts, last: ts, codes: new Map(), messages: [], heads: [] };
      this.missing.set(key, m);
    }
    m.count++;
    if (ts < m.first) m.first = ts;
    if (ts > m.last) m.last = ts;
    m.heads.push(i);
    var b = this.lastBasicByThread.get(th);
    if (b && ts - b.ts <= 1000 && i - b.i <= 5) {
      var codes = b.errors ? b.errors.split(/,\s*/) : [b.code];
      codes.forEach(function (code) { if (code) m.codes.set(code, (m.codes.get(code) || 0) + 1); });
      if (m.messages.length < 5 && m.messages.indexOf(b.message) < 0) m.messages.push(b.message);
    }
  };

  /** Derived lists for everything processed so far. Cheap enough to call after every incremental step. */
  Analyzer.prototype.result = function () {
    var store = this.store;
    var classes = store.classes.list;
    var requests = this.requests;
    requests.forEach(function (rq) {
      if (rq.tReq === 0 && rq.eFirst >= 0) rq.tReq = store.ts[rq.eFirst];
    });

    // Requests affected by each error group
    this.groups.forEach(function (g) {
      var seen = new Set();
      for (var h = 0; h < g.heads.length; h++) {
        var rr = store.req[g.heads[h]];
        if (rr >= 0) seen.add(rr);
      }
      g.reqs = seen.size;
    });

    // Statistics per endpoint
    var apis = new Map();
    requests.forEach(function (rq) {
      if (!rq.method || !rq.path) return;
      var key = rq.method + ' ' + normalizePath(rq.path);
      var a = apis.get(key);
      if (!a) {
        a = { key: key, method: rq.method, path: normalizePath(rq.path), count: 0, s4: 0, s5: 0, errors: 0, durs: [], users: new Set(), last: 0 };
        apis.set(key, a);
      }
      a.count++;
      if (rq.status >= 500) a.s5++;
      else if (rq.status >= 400) a.s4++;
      if (rq.nErr) a.errors++;
      if (rq.dur >= 0) a.durs.push(rq.dur);
      if (rq.user) a.users.add(rq.user);
      if (rq.tReq > a.last) a.last = rq.tReq;
    });
    var apiList = [];
    apis.forEach(function (a) {
      a.durs.sort(function (x, y) { return x - y; });
      var sum = 0;
      for (var q = 0; q < a.durs.length; q++) sum += a.durs[q];
      apiList.push({
        key: a.key, method: a.method, path: a.path, count: a.count, s4: a.s4, s5: a.s5, errors: a.errors,
        p50: percentile(a.durs, 50), p95: percentile(a.durs, 95), max: a.durs.length ? a.durs[a.durs.length - 1] : null,
        avg: a.durs.length ? Math.round(sum / a.durs.length) : null, users: a.users.size, last: a.last,
      });
    });
    apiList.sort(function (x, y) { return y.count - x.count; });

    var groupList = Array.from(this.groups.values()).sort(function (x, y) {
      return y.level - x.level || y.count - x.count;
    });

    var topClasses = Array.from(this.classCounts.entries())
      .map(function (e) { return { cls: classes[e[0]], count: e[1] }; })
      .sort(function (x, y) { return y.count - x.count; });

    var lifecycle = this.lifecycle.slice().sort(function (x, y) { return x.ts - y.ts || x.i - y.i; });
    markNewGroups(groupList, lifecycle);

    // Spans still open (START without END), e.g. a batch run cut by a restart
    var self = this;
    var open = [];
    (this.openStepReqs || []).forEach(function (r) { r.openSteps = null; });
    this.openSpans.forEach(function (stack) {
      stack.forEach(function (o) { open.push(self.makeSpan(o, -1, 0, self.spans.length + open.length)); });
    });
    this.openStepReqs = this.requests.length && open.length
      ? open.filter(function (sp) { return sp.req >= 0; }).map(function (sp) { return self.requests[sp.req]; })
      : [];

    var n = this.done;
    return {
      n: n,
      minTs: n ? this.minTs : 0,
      maxTs: n ? this.maxTs : 0,
      levelCounts: this.levelCounts.slice(),
      requests: requests,
      groups: groupList,
      apis: apiList,
      lifecycle: lifecycle,
      topClasses: topClasses,
      missing: this.missing,
      spans: this.spans.concat(open),
      spanErrors: this.spanDefs.errors,
    };
  };

  /**
   * After the parser added bytes to the newest file: when the entries analyzed so far are unchanged (only new
   * entries were appended), the analyzer just continues; when the last one grew (more stack trace lines) or a
   * partial line was parsed again, it starts over. oldLastEnd: store.end[oldN - 1] before the append.
   */
  function continueAnalysis(analyzer, oldN, oldLastEnd, opts) {
    var store = analyzer.store;
    if (analyzer.done === oldN && store.n >= oldN && (oldN === 0 || store.end[oldN - 1] === oldLastEnd)) {
      analyzer.process(oldN, store.n);
      return { analyzer: analyzer, full: false };
    }
    return { analyzer: new Analyzer(store, opts).process(0, store.n), full: true };
  }

  /** One-shot analysis of every entry of the store. */
  function analyze(store, opts) {
    return new Analyzer(store, opts).process(0, store.n).result();
  }

  /**
   * Missing message keys (#4) in a time range: key, count, error codes, sample messages, APIs (through requests).
   */
  function missingMessages(store, result, from, to) {
    var lo = from || -Infinity;
    var hi = to || Infinity;
    var out = [];
    result.missing.forEach(function (m) {
      var count = 0, first = Infinity, last = -Infinity;
      var apis = new Map();
      for (var k = 0; k < m.heads.length; k++) {
        var i = m.heads[k];
        var ts = store.ts[i];
        if (ts < lo || ts > hi) continue;
        count++;
        if (ts < first) first = ts;
        if (ts > last) last = ts;
        var r = store.req[i] >= 0 ? result.requests[store.req[i]] : null;
        if (r && r.method) {
          var api = r.method + ' ' + normalizePath(r.path);
          apis.set(api, (apis.get(api) || 0) + 1);
        }
      }
      if (!count) return;
      var sorted = function (map) {
        return Array.from(map.entries()).sort(function (a, b) { return b[1] - a[1]; });
      };
      out.push({
        key: m.key, count: count, first: first, last: last, codes: sorted(m.codes), messages: m.messages.slice(),
        apis: sorted(apis), sample: m.heads[0],
      });
    });
    out.sort(function (a, b) { return b.count - a.count; });
    return out;
  }

  /**
   * "New after deploy" (#3): each successful start gets bootTs (first line of its process, i.e. the restart) and the
   * number of ERROR / WARN groups first seen between that boot and the next one. The first boot in the data has
   * nothing to compare with, so it gets bootTs null. A group is new after boot b when group.first >= b.bootTs.
   */
  function markNewGroups(groupList, lifecycle) {
    var lastRestartByPid = new Map();
    var boots = [];
    lifecycle.forEach(function (e) {
      if (e.type === 'restart') lastRestartByPid.set(e.pid, e.ts);
      if (e.type === 'started') {
        var b = lastRestartByPid.get(e.pid);
        e.bootTs = b == null ? null : b;
        e.newErrors = 0;
        e.newWarns = 0;
        if (b != null) boots.push(e);
      }
    });
    if (!boots.length) return;
    groupList.forEach(function (g) {
      // the newest boot at or before the group's first occurrence
      var lo = 0, hi = boots.length - 1, k = -1;
      while (lo <= hi) {
        var mid = (lo + hi) >> 1;
        if (boots[mid].bootTs <= g.first) { k = mid; lo = mid + 1; }
        else hi = mid - 1;
      }
      if (k < 0) return;
      if (g.level === P.LV_ERROR) boots[k].newErrors++;
      else boots[k].newWarns++;
    });
  }

  /**
   * Counts entries per time bucket and level. idx: the entries to count (all when null).
   * Returns { from, step, buckets: [[trace, debug, info, warn, error], ...] }.
   */
  function histogram(store, idx, from, to, maxBuckets) {
    var len = idx ? idx.length : store.n;
    return histogramOf(len, function (k) { return store.ts[idx ? idx[k] : k]; },
      function (k) { return store.level[idx ? idx[k] : k]; }, from, to, maxBuckets);
  }

  /** Histogram of len items given their time (tsOf(k)) and level (levelOf(k)), in round time steps. */
  function histogramOf(len, tsOf, levelOf, from, to, maxBuckets) {
    var steps = [60e3, 5 * 60e3, 15 * 60e3, 30 * 60e3, 3600e3, 3 * 3600e3, 6 * 3600e3, 12 * 3600e3, DAY, 7 * DAY];
    if (!(to >= from)) to = from; // empty or reversed range: one bucket
    var span = Math.max(1, to - from);
    var step = steps[steps.length - 1];
    for (var s = 0; s < steps.length; s++) {
      if (span / steps[s] <= (maxBuckets || 240)) {
        step = steps[s];
        break;
      }
    }
    var start = Math.floor(from / step) * step;
    var count = Math.max(1, Math.ceil((to - start + 1) / step)); // `to` is inclusive
    var counts = new Uint32Array(count * 5);
    for (var k = 0; k < len; k++) {
      var t = tsOf(k);
      if (t < from || t > to) continue; // the first and last buckets reach outside the range
      var b = Math.floor((t - start) / step);
      if (b >= 0 && b < count) counts[b * 5 + levelOf(k)]++;
    }
    return { from: start, step: step, count: count, counts: counts };
  }


  // ---------------------------------------------------------------- regex search over windows (P5)

  // fatal: the UTF-16 offsets below are counted from the bytes, which only matches the decoder on valid UTF-8
  var winDecoder = new TextDecoder('utf-8', { ignoreBOM: true, fatal: true });

  /** Number of UTF-16 code units the UTF-8 bytes [from, to) decode to (a 4-byte sequence is a surrogate pair). */
  function utf16Length(b, from, to) {
    var n = 0;
    for (var p = from; p < to; p++) {
      var c = b[p];
      if ((c & 0xc0) !== 0x80) n += c >= 0xf0 ? 2 : 1;
    }
    return n;
  }

  /**
   * Marks the entries [a, b) (all in one file) whose text matches re, decoding them as one string instead of one
   * string per entry. re must have the g flag (and m, so ^ and $ work per line as in the one-entry test); every
   * match is mapped back to its entry by its position, and the scan jumps to the next entry once an entry matched.
   * A match that runs past its entry's end is checked again on that entry alone.
   */
  function regexWindow(store, re, a, b, marks) {
    var n = b - a;
    if (n <= 0) return;
    var bytes = store.bytesOf(a);
    var s0 = store.start[a];
    var single = new RegExp(re.source, re.flags.replace('g', ''));
    var text;
    try {
      text = winDecoder.decode(bytes.subarray(s0, store.end[b - 1]));
    } catch (e) {
      // invalid UTF-8 (e.g. a Shift_JIS line): test the entries one by one, as the one-entry search does
      for (var q = a; q < b; q++) if (single.test(store.text(q))) marks[q] = 1;
      return;
    }
    var cs = new Uint32Array(n);
    var ce = new Uint32Array(n);
    var ch = 0;
    var p = s0;
    for (var k = 0; k < n; k++) {
      var st = store.start[a + k];
      var en = store.end[a + k];
      ch += utf16Length(bytes, p, st);
      cs[k] = ch;
      ch += utf16Length(bytes, st, en);
      ce[k] = ch;
      p = en;
    }
    // Each entry exactly as store.text() gives it, joined by one '\n': the bytes between two entries (trailing
    // spaces, '\r') would make `X$` fail here while the one-entry search finds it.
    var parts = new Array(n);
    for (k = 0; k < n; k++) parts[k] = text.slice(cs[k], ce[k]);
    text = parts.join('\n');
    ch = 0;
    for (k = 0; k < n; k++) {
      cs[k] = ch;
      ch += parts[k].length;
      ce[k] = ch;
      ch++;
    }
    parts = null;
    var behind = re.source.indexOf('(?<') >= 0; // a lookbehind may see the previous entry: confirm on the entry alone
    re.lastIndex = 0;
    k = 0;
    var m;
    while ((m = re.exec(text)) !== null) {
      var at = m.index;
      while (k < n && ce[k] < at) k++;
      if (k >= n) break;
      if (at < cs[k]) {
        re.lastIndex = cs[k]; // started between two entries
        continue;
      }
      if (behind ? single.test(text.slice(cs[k], ce[k])) : at + m[0].length <= ce[k] || single.test(text.slice(cs[k], ce[k]))) marks[a + k] = 1;
      k++;
      if (k >= n) break;
      re.lastIndex = cs[k];
    }
  }

  return {
    KIND_NONE: KIND_NONE,
    KIND_REQUEST: KIND_REQUEST,
    KIND_PAYLOAD: KIND_PAYLOAD,
    KIND_RESPONSE: KIND_RESPONSE,
    analyze: analyze,
    Analyzer: Analyzer,
    continueAnalysis: continueAnalysis,
    compileSpans: compileSpans,
    literalOf: literalOf,
    DEFAULT_SPANS: DEFAULT_SPANS,
    histogram: histogram,
    histogramOf: histogramOf,
    regexWindow: regexWindow,
    missingMessages: missingMessages,
    normalize: normalize,
    normalizePath: normalizePath,
    markNewGroups: markNewGroups,
    rootCause: rootCause,
  };
});
