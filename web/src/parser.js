/*
 * Log Lens parser: turns the raw bytes of Spring Boot log files into a columnar store.
 *
 * The text of each file is kept once, as UTF-8 bytes. Every log entry (a header line plus its continuation lines:
 * stack traces, multi-line messages, LOGGING REQUEST/RESPONSE blocks) is one row of typed arrays holding byte
 * offsets into that file, so memory stays close to the size of the logs themselves.
 *
 * Header format: "YYYY-MM-DD HH:MM:SS.mmm  LEVEL PID --- [thread] class : message".
 * Times are wall-clock times of the server; they are stored as if they were UTC so they display unchanged.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.LogParser = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var LEVELS = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR'];
  var LV_TRACE = 0, LV_DEBUG = 1, LV_INFO = 2, LV_WARN = 3, LV_ERROR = 4;

  var decoder = new TextDecoder('utf-8');

  /** Maps strings to small integer ids so each entry stores an id instead of a string. */
  function Interner() {
    this.map = new Map();
    this.list = [];
  }
  Interner.prototype.id = function (s) {
    var id = this.map.get(s);
    if (id === undefined) {
      id = this.list.length;
      this.list.push(s);
      this.map.set(s, id);
    }
    return id;
  };

  var COLUMNS = {
    file: Uint16Array, // index into store.files
    start: Uint32Array, // byte offset of the header line
    end: Uint32Array, // byte offset just past the last non-blank byte of the entry
    msg: Uint32Array, // byte offset where the message starts on the header line
    ts: Float64Array, // epoch milliseconds (wall clock stored as UTC)
    level: Uint8Array,
    pid: Uint32Array,
    thread: Uint32Array, // id in store.threads
    cls: Uint32Array, // id in store.classes
    line: Uint32Array, // 1-based line number of the header line in its file
    kind: Uint8Array, // set by the analyzer: 0 normal, 1 REQUEST, 2 PAYLOAD, 3 RESPONSE
    req: Int32Array, // set by the analyzer: index of the request this entry belongs to, or -1
  };

  function Store() {
    this.n = 0;
    this.cap = 0;
    this.files = []; // { name, size, bytes, firstEntry, entryCount, lines, gz }
    this.threads = new Interner();
    this.classes = new Interner();
    this.grow(1 << 14);
  }

  Store.prototype.grow = function (cap) {
    for (var name in COLUMNS) {
      var arr = new COLUMNS[name](cap);
      if (this[name]) arr.set(this[name].subarray(0, this.n));
      this[name] = arr;
    }
    this.cap = cap;
  };

  /** Drops every entry from index n on (used to re-parse the last file when it grows). */
  Store.prototype.truncate = function (n) {
    this.n = n;
  };

  Store.prototype.bytesOf = function (i) {
    return this.files[this.file[i]].bytes;
  };

  /** Text of the whole entry, cut at maxBytes when given. */
  Store.prototype.text = function (i, maxBytes) {
    var start = this.start[i];
    var end = this.end[i];
    if (maxBytes && end - start > maxBytes) end = start + maxBytes;
    return decoder.decode(this.bytesOf(i).subarray(start, end));
  };

  /** Text from the message start, cut at maxBytes when given. */
  Store.prototype.message = function (i, maxBytes) {
    var start = this.msg[i];
    var end = this.end[i];
    if (maxBytes && end - start > maxBytes) end = start + maxBytes;
    return decoder.decode(this.bytesOf(i).subarray(start, end));
  };

  /**
   * First non-blank line of the message (the header line, or the line after it when the header line ends right
   * after the class, as in "LoggingService : \nLOGGING REQUEST---").
   */
  Store.prototype.firstLine = function (i, maxBytes) {
    var b = this.bytesOf(i);
    var p = this.msg[i];
    var end = this.end[i];
    var limit = maxBytes || 1000;
    while (p < end) {
      var nl = b.indexOf(10, p);
      if (nl < 0 || nl > end) nl = end;
      var q = nl;
      while (q > p && (b[q - 1] === 13 || b[q - 1] === 32 || b[q - 1] === 9)) q--;
      var s = p;
      while (s < q && (b[s] === 32 || b[s] === 9)) s++;
      if (q > s) {
        if (q - s > limit) q = s + limit;
        return decoder.decode(b.subarray(s, q));
      }
      p = nl + 1;
    }
    return '';
  };

  /** True when the entry has more than one non-blank line. */
  Store.prototype.isMultiLine = function (i) {
    var b = this.bytesOf(i);
    var nl = b.indexOf(10, this.msg[i]);
    return nl >= 0 && nl < this.end[i];
  };

  /** Thread / class name: plain loop for ASCII (the usual case), UTF-8 decoding otherwise. */
  function asciiString(b, s, e) {
    var out = '';
    for (var k = s; k < e; k++) {
      if (b[k] >= 0x80) return decoder.decode(b.subarray(s, e));
      out += String.fromCharCode(b[k]);
    }
    return out;
  }

  function isDigit(c) {
    return c >= 48 && c <= 57;
  }

  function num(b, s, len) {
    var v = 0;
    for (var k = 0; k < len; k++) v = v * 10 + (b[s + k] - 48);
    return v;
  }

  // Scratch object filled by parseHeader, to avoid allocating one per line
  var H = { ts: 0, level: 0, pid: 0, thread: '', cls: '', msg: 0 };

  /** Parses a header line between byte offsets s and e. Returns false when the line is not a header. */
  function parseHeader(b, s, e) {
    if (e - s < 30) return false;
    // YYYY-MM-DD HH:MM:SS.mmm
    if (
      !isDigit(b[s]) || !isDigit(b[s + 3]) || b[s + 4] !== 45 || b[s + 7] !== 45 ||
      (b[s + 10] !== 32 && b[s + 10] !== 84) || b[s + 13] !== 58 || b[s + 16] !== 58 ||
      (b[s + 19] !== 46 && b[s + 19] !== 44)
    ) {
      return false;
    }
    var positions = [0, 1, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18, 20, 21, 22];
    for (var k = 0; k < positions.length; k++) if (!isDigit(b[s + positions[k]])) return false;
    var ts = Date.UTC(
      num(b, s, 4), num(b, s + 5, 2) - 1, num(b, s + 8, 2),
      num(b, s + 11, 2), num(b, s + 14, 2), num(b, s + 17, 2), num(b, s + 20, 3)
    );
    var i = s + 23;
    // ISO 8601 zone (Spring Boot 3 default "2024-01-01T10:00:00.000+09:00"): skipped, times stay wall clock
    if (b[i] === 90) i++;
    else if ((b[i] === 43 || b[i] === 45) && isDigit(b[i + 1]) && isDigit(b[i + 2])) {
      i += 3;
      if (b[i] === 58) i++;
      while (i < e && isDigit(b[i])) i++;
    }
    while (i < e && b[i] === 32) i++;
    // LEVEL
    var ls = i;
    while (i < e && b[i] >= 65 && b[i] <= 90) i++;
    var level = levelCode(b, ls, i);
    if (level < 0 || b[i] !== 32) return false;
    while (i < e && b[i] === 32) i++;
    // PID
    var ps = i;
    while (i < e && isDigit(b[i])) i++;
    if (i === ps) return false;
    var pid = num(b, ps, Math.min(i - ps, 9));
    while (i < e && b[i] === 32) i++;
    if (b[i] !== 45 || b[i + 1] !== 45 || b[i + 2] !== 45) return false;
    i += 3;
    while (i < e && b[i] === 32) i++;
    if (b[i] !== 91) return false;
    // [thread]
    var ts0 = i + 1;
    var close = b.indexOf(93, ts0);
    if (close < 0 || close >= e) return false;
    i = close + 1;
    while (i < e && b[i] === 32) i++;
    if (b[i] === 91) {
      // Spring Boot 3.2+ with spring.application.name: "--- [app] [thread] logger : msg"
      var close2 = b.indexOf(93, i + 1);
      if (close2 > 0 && close2 < e) {
        ts0 = i + 1;
        close = close2;
        i = close2 + 1;
        while (i < e && b[i] === 32) i++;
      }
    }
    var thread = asciiString(b, ts0, close).trim();
    // class : message (the class is absent in some lines)
    var cs = i;
    while (i < e && b[i] !== 32 && b[i] !== 58) i++;
    var ce = i;
    while (i < e && b[i] === 32) i++;
    var cls = '';
    var msg = cs;
    if (b[i] === 58 && ce > cs) {
      cls = asciiString(b, cs, ce);
      msg = i + 1;
      if (b[msg] === 32) msg++;
    }
    H.ts = ts;
    H.level = level;
    H.pid = pid;
    H.thread = thread;
    H.cls = cls;
    H.msg = msg;
    return true;
  }

  function levelCode(b, s, e) {
    switch (e - s) {
      case 4:
        if (b[s] === 73) return LV_INFO; // INFO
        if (b[s] === 87) return LV_WARN; // WARN
        return -1;
      case 5:
        if (b[s] === 68) return LV_DEBUG; // DEBUG
        if (b[s] === 69) return LV_ERROR; // ERROR
        if (b[s] === 84) return LV_TRACE; // TRACE
        if (b[s] === 70) return LV_ERROR; // FATAL
        return -1;
      case 7:
        return b[s] === 87 ? LV_WARN : -1; // WARNING
      default:
        return -1;
    }
  }

  function trimEnd(b, s, e) {
    while (e > s && (b[e - 1] === 10 || b[e - 1] === 13 || b[e - 1] === 32 || b[e - 1] === 9)) e--;
    return e;
  }

  /** Timestamp of the first header line in the bytes, or Infinity (used to order files chronologically). */
  function firstTimestamp(bytes) {
    var p = bytes[0] === 0xef && bytes[1] === 0xbb && bytes[2] === 0xbf ? 3 : 0;
    var len = Math.min(bytes.length, 1 << 20);
    while (p < len) {
      var nl = bytes.indexOf(10, p);
      if (nl < 0) nl = bytes.length;
      if (parseHeader(bytes, p, nl)) return H.ts;
      p = nl + 1;
    }
    return Infinity;
  }

  /**
   * Incremental parser of one file: feed() it the bytes read so far (a buffer whose first `avail` bytes are valid;
   * the buffer may be replaced by a bigger one holding the same prefix) and it appends the entries of every complete
   * line. With final = true the last line is parsed even without a trailing newline; if more bytes arrive later
   * (the file grew), that partial line is parsed again from its start.
   */
  function FileParser(store, fileIndex) {
    this.store = store;
    this.fi = fileIndex;
    this.p = 0;
    this.lineNo = 0;
    this.cur = -1;
    this.bomChecked = false;
    this.partial = null; // state before a partial last line was parsed by a final feed
    var file = store.files[fileIndex];
    file.firstEntry = store.n;
    file.entryCount = 0;
    file.lines = 0;
  }

  FileParser.prototype.feed = function (bytes, avail, final) {
    var store = this.store;
    var file = store.files[this.fi];
    if (this.partial) {
      var sn = this.partial;
      this.partial = null;
      this.p = sn.p;
      this.lineNo = sn.lineNo;
      this.cur = sn.cur;
      store.n = sn.n;
      if (sn.cur >= 0) store.end[sn.cur] = sn.curEnd;
    }
    var v = bytes.subarray(0, avail); // indexOf must not run into the unused tail of the buffer
    // a final feed of 1-2 bytes that may start a BOM waits: the rest can arrive when the file grows
    if (!this.bomChecked && (avail >= 3 || (final && (avail === 0 ? false : v[0] !== 0xef)))) {
      this.bomChecked = true;
      if (this.p === 0 && v[0] === 0xef && v[1] === 0xbb && v[2] === 0xbf) this.p = 3;
    }
    if (!this.bomChecked) return;
    var p = this.p;
    var lineNo = this.lineNo;
    var cur = this.cur;
    var fi = this.fi;
    while (p < avail) {
      var nl = v.indexOf(10, p);
      if (nl < 0) {
        if (!final) break;
        this.partial = { p: p, lineNo: lineNo, cur: cur, n: store.n, curEnd: cur >= 0 ? store.end[cur] : 0 };
        nl = avail;
      }
      lineNo++;
      if (v[p] >= 48 && v[p] <= 57 && parseHeader(v, p, nl)) {
        if (cur >= 0) store.end[cur] = trimEnd(v, store.start[cur], p);
        if (store.n === store.cap) store.grow(store.cap * 2);
        cur = store.n++;
        store.file[cur] = fi;
        store.start[cur] = p;
        store.msg[cur] = H.msg;
        store.ts[cur] = H.ts;
        store.level[cur] = H.level;
        store.pid[cur] = H.pid;
        store.thread[cur] = store.threads.id(H.thread);
        store.cls[cur] = store.classes.id(H.cls);
        store.line[cur] = lineNo;
        store.kind[cur] = 0;
        store.req[cur] = -1;
      }
      p = nl + 1;
    }
    if (p > avail) p = avail;
    if (cur >= 0) store.end[cur] = trimEnd(v, store.start[cur], p);
    this.p = p;
    this.lineNo = lineNo;
    this.cur = cur;
    file.entryCount = store.n - file.firstEntry;
    file.lines = lineNo;
  };

  function createFileParser(store, fileIndex) {
    return new FileParser(store, fileIndex);
  }

  /**
   * Parses one whole file and appends its entries to the store. Lines before the first header are ignored.
   * onProgress(bytesDone) is called now and then.
   */
  function parseFile(store, fileIndex, bytes, onProgress) {
    var fp = new FileParser(store, fileIndex);
    var step = 1 << 22;
    for (var upTo = step; upTo < bytes.length; upTo += step) {
      fp.feed(bytes, upTo, false);
      if (onProgress) onProgress(upTo);
    }
    fp.feed(bytes, bytes.length, true);
    return store.files[fileIndex].entryCount;
  }

  /** Formats an epoch-ms value stored by the parser as "YYYY-MM-DD HH:MM:SS.mmm". */
  function formatTs(ms, withMillis) {
    var d = new Date(ms);
    var s =
      d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()) + ' ' +
      pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()) + ':' + pad(d.getUTCSeconds());
    if (withMillis !== false) s += '.' + String(d.getUTCMilliseconds()).padStart(3, '0');
    return s;
  }

  function pad(v) {
    return v < 10 ? '0' + v : '' + v;
  }

  return {
    LEVELS: LEVELS,
    LV_TRACE: LV_TRACE,
    LV_DEBUG: LV_DEBUG,
    LV_INFO: LV_INFO,
    LV_WARN: LV_WARN,
    LV_ERROR: LV_ERROR,
    Store: Store,
    parseFile: parseFile,
    createFileParser: createFileParser,
    firstTimestamp: firstTimestamp,
    formatTs: formatTs,
    decoder: decoder,
  };
});
