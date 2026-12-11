/*
 * Log Lens shared helpers: pure functions used by the page (formatting, JSON beautify, cURL, virtual scrolling,
 * editor links, URL state, reports). No DOM access, so Node tests can load them too.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.LLShared = api;
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  function pad(v, n) { return String(v).padStart(n || 2, '0'); }
  function fmtTs(ms, millis) {
    if (!ms && ms !== 0) return '';
    var d = new Date(ms);
    var s = d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()) + ' ' +
      pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes()) + ':' + pad(d.getUTCSeconds());
    return millis === false ? s : s + '.' + pad(d.getUTCMilliseconds(), 3);
  }
  function fmtShort(ms) {
    var d = new Date(ms);
    return pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()) + ' ' + pad(d.getUTCHours()) + ':' + pad(d.getUTCMinutes());
  }
  function fmtNum(n) { return n == null ? '–' : Number(n).toLocaleString('vi-VN'); }
  function fmtBytes(b) {
    if (b < 1024) return b + ' B';
    if (b < 1048576) return (b / 1024).toFixed(1) + ' KB';
    return (b / 1048576).toFixed(1) + ' MB';
  }
  function fmtDur(ms) {
    if (ms == null || ms < 0) return '–';
    if (ms < 1000) return ms + ' ms';
    if (ms < 60000) return (ms / 1000).toFixed(ms < 10000 ? 2 : 1) + ' s';
    return Math.floor(ms / 60000) + 'm ' + Math.round((ms % 60000) / 1000) + 's';
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function csvCell(v) {
    if (typeof v === 'number') return String(v);
    v = v == null ? '' : String(v);
    // log text is untrusted: a cell starting like a formula would run in Excel ("=HYPERLINK(...)")
    if (/^[=+\-@\t\r]/.test(v)) v = "'" + v;
    return /[",\n\r]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
  }
  function toCsv(header, rows) {
    return '﻿' + [header].concat(rows).map(function (r) { return r.map(csvCell).join(','); }).join('\r\n');
  }
  function toMd(title, header, rows) {
    var cell = function (v) { return String(v == null ? '' : v).replace(/\|/g, '\\|').replace(/\r?\n/g, ' '); };
    return '# ' + title + '\n\n| ' + header.map(cell).join(' | ') + ' |\n|' + header.map(function () { return ' --- '; }).join('|') +
      '|\n' + rows.map(function (r) { return '| ' + r.map(cell).join(' | ') + ' |'; }).join('\n') + '\n';
  }
  /**
   * Indents JSON without parsing it, so bodies the logger cut off in the middle still come out readable.
   * Whitespace outside strings is dropped and rebuilt.
   */
  function indentJsonLoose(s) {
    var out = '';
    var depth = 0;
    var inStr = false;
    var nl = function () { return '\n' + '  '.repeat(Math.max(0, depth)); };
    for (var k = 0; k < s.length; k++) {
      var c = s[k];
      if (inStr) {
        out += c;
        if (c === '\\' && k + 1 < s.length) out += s[++k];
        else if (c === '"') inStr = false;
        continue;
      }
      if (c === '"') { inStr = true; out += c; continue; }
      if (c === ' ' || c === '\t' || c === '\n' || c === '\r') continue;
      if (c === '{' || c === '[') {
        var close = c === '{' ? '}' : ']';
        var j = k + 1;
        while (j < s.length && /\s/.test(s[j])) j++;
        if (s[j] === close) { out += c + close; k = j; continue; }
        depth++;
        out += c + nl();
      } else if (c === '}' || c === ']') {
        depth--;
        out += nl() + c;
      } else if (c === ',') {
        out += ',' + nl();
      } else if (c === ':') {
        out += ': ';
      } else {
        out += c;
      }
    }
    return out;
  }
  /** End (exclusive) of the bracketed value starting at i, or the end of the text when it is never closed. */
  function jsonEnd(text, i) {
    var depth = 0;
    var inStr = false;
    for (var k = i; k < text.length; k++) {
      var c = text[k];
      if (inStr) {
        if (c === '\\') k++;
        else if (c === '"') inStr = false;
      } else if (c === '"') {
        inStr = true;
      } else if (c === '{' || c === '[') {
        depth++;
      } else if (c === '}' || c === ']') {
        depth--;
        if (!depth) return k + 1;
      }
    }
    return text.length;
  }
  /**
   * Splits text into plain parts and JSON parts: [{ json: false, text }, { json: true, text, pretty, cut }].
   * A JSON part is a {...} or [...] that parses, or one cut off at the end of the text that starts like JSON
   * ({" or [{ or [") — log bodies are often truncated by the logger.
   */
  function splitJson(text) {
    var parts = [];
    var last = 0;
    var i = 0;
    while (i < text.length) {
      var c = text[i];
      if (c !== '{' && c !== '[') { i++; continue; }
      var end = jsonEnd(text, i);
      var cand = text.slice(i, end);
      var pretty = null;
      var cut = false;
      if (cand.indexOf('"') >= 0 && cand.length >= 4) {
        try {
          var v = JSON.parse(cand);
          if (v && typeof v === 'object') pretty = JSON.stringify(v, null, 2);
        } catch (e) {
          if (end === text.length && /^(\{\s*"|\[\s*[{["])/.test(cand) && cand.length >= 20) {
            pretty = indentJsonLoose(cand);
            cut = true;
          }
        }
      }
      if (pretty == null) { i++; continue; }
      if (i > last) parts.push({ json: false, text: text.slice(last, i) });
      parts.push({ json: true, text: cand, pretty: pretty, cut: cut });
      last = i = end;
    }
    if (last < text.length) parts.push({ json: false, text: text.slice(last) });
    return parts;
  }
  function blockSection(text, label) {
    if (text == null) return null;
    var m = new RegExp('\\[' + label + '\\]:\\s*([\\s\\S]*)$').exec(text);
    return m ? m[1] : '';
  }
  function headerList(text) {
    if (!text) return [];
    var i = text.indexOf('[HEADERS]:');
    if (i < 0) return [];
    return text.slice(i).split(/\r?\n/).slice(1)
      .filter(function (l) { return /^---/.test(l); })
      .map(function (l) {
        var s = l.replace(/^---/, '').replace(/\s+$/, '');
        var k = s.indexOf(' : ');
        return k < 0 ? [s, ''] : [s.slice(0, k), s.slice(k + 3)];
      });
  }
  // Headers that describe the original browser/proxy hop rather than the request itself; Postman sets its own
  var CURL_SKIP_HEADERS = /^(host|connection|content-length|accept-encoding|user-agent|origin|referer|pragma|cache-control|priority|postman-token|x-forwarded-.*|x-real-ip|sec-.*)$/i;
  function shellQuote(v) {
    return "'" + String(v).replace(/'/g, "'\\''") + "'";
  }
  /**
   * Rebuilds the request as a cURL command (bash quoting, the format Postman's Import accepts).
   * The log never contains the Authorization header, so a Bearer {{token}} placeholder is added; multipart bodies
   * are not logged either, so a file field placeholder is added for them.
   */
  function buildCurl(q, requestText, payloadText) {
    var headers = headerList(requestText);
    var get = function (name) {
      var h = headers.find(function (x) { return x[0].toLowerCase() === name; });
      return h ? h[1].trim() : '';
    };
    var proto = (get('x-forwarded-proto') || 'https').split(',')[0].trim();
    var host = (get('x-forwarded-host') || get('host') || 'localhost:8080').split(',')[0].trim();
    var port = get('x-forwarded-port');
    if (port && host.indexOf(':') < 0 && !((proto === 'https' && port === '443') || (proto === 'http' && port === '80'))) host += ':' + port;
    var url = proto + '://' + host + (q.path || '/') + (q.query ? '?' + q.query : '');
    var method = q.method || 'GET';
    var contentType = get('content-type');
    var multipart = /multipart\/form-data/i.test(contentType);
    var lines = ['curl --location --request ' + method + ' ' + shellQuote(url)];
    headers.forEach(function (h) {
      if (CURL_SKIP_HEADERS.test(h[0])) return;
      if (multipart && /^content-type$/i.test(h[0])) return; // curl writes its own boundary
      lines.push("--header " + shellQuote(h[0] + ': ' + h[1]));
    });
    lines.push("--header " + shellQuote('Authorization: Bearer {{token}}'));
    var body = payloadText == null ? null : blockSection(payloadText, 'BODY REQUEST').trim();
    if (multipart) lines.push("--form " + shellQuote('file=@"/path/to/file"'));
    else if (body) lines.push('--data-raw ' + shellQuote(body));
    return { text: lines.join(' \\\n'), multipart: multipart };
  }

  // ------------------------------------------------------------ virtual scrolling (P2)

  // Browsers cap the height of an element (~33.5M px in Chrome); above this the table maps a scaled scrollbar to rows
  var MAX_SCROLL_PX = 8000000;

  /**
   * Geometry of a virtual list of n rows. When the rows do not fit in MAX_SCROLL_PX, the spacer is MAX_SCROLL_PX
   * high and scrollTop is multiplied by scale to get the "virtual" top in row pixels.
   */
  function scrollGeometry(n, rowH, viewH) {
    var total = n * rowH;
    if (total <= MAX_SCROLL_PX) return { total: total, spacer: total, scale: 1 };
    var view = Math.max(0, Math.min(viewH, MAX_SCROLL_PX - 1));
    return { total: total, spacer: MAX_SCROLL_PX, scale: (total - view) / (MAX_SCROLL_PX - view) };
  }

  /** Virtual top (in row pixels) for a scrollTop. */
  function virtualTop(scrollTop, g) {
    return scrollTop * g.scale;
  }

  /** scrollTop that puts the virtual position vTop at the top of the viewport. */
  function scrollForVirtual(vTop, g) {
    return Math.max(0, Math.min(g.spacer, vTop / g.scale));
  }

  /** Top of row pos inside the spacer, so that it lands at the right place on screen for the current scrollTop. */
  function rowTop(pos, rowH, scrollTop, g) {
    return scrollTop + pos * rowH - virtualTop(scrollTop, g);
  }

  // ------------------------------------------------------------ open source in an editor (#1)

  var DEFAULT_SOURCE_ROOTS = [
    'jp.ensemble.apiserver = D:/project/ensemble/clone/service-api/src/main/java',
    'jp.ensemble.servicebatch = D:/project/ensemble/service-batch/src/main/java',
  ].join('\n');

  /** Parses "package.prefix = path" lines into [{ prefix, root }], longest prefix first. */
  function parseSourceRoots(text) {
    return String(text || '')
      .split(/\r?\n/)
      .map(function (l) { return l.trim(); })
      .filter(function (l) { return l && l[0] !== '#' && l.indexOf('=') > 0; })
      .map(function (l) {
        var k = l.indexOf('=');
        var raw = l.slice(k + 1).trim();
        var root = raw.replace(/[\\/]+/g, '/').replace(/\/$/, '');
        if (/^[\\/]{2}[^\\/]/.test(raw)) root = '/' + root; // UNC \\host\share keeps its two slashes
        return { prefix: l.slice(0, k).trim(), root: root };
      })
      .filter(function (r) { return r.prefix && r.root; })
      .sort(function (a, b) { return b.prefix.length - a.prefix.length; });
  }

  var FRAME_RE = /^\s*at\s+([\w$.]+)\.([\w$<>]+)\(([\w$]+\.(?:java|kt|groovy|scala)):(\d+)\)/;

  /**
   * Editor link for a stack frame line such as "\tat jp.ensemble.apiserver.service.X.m(X.java:123)", or null when the
   * frame is not under a configured source root. editor: 'idea' (IntelliJ) or 'vscode'.
   */
  function sourceLink(line, roots, editor) {
    var m = FRAME_RE.exec(line);
    if (!m) return null;
    var cls = m[1];
    var root = null;
    for (var k = 0; k < roots.length; k++) {
      if (cls === roots[k].prefix || cls.indexOf(roots[k].prefix + '.') === 0) {
        root = roots[k];
        break;
      }
    }
    if (!root) return null;
    var parts = cls.split('.');
    parts.pop(); // the class itself (may be Outer$Inner); the file name comes from the frame
    var path = root.root + '/' + parts.join('/') + '/' + m[3];
    var lineNo = +m[4];
    var url = editor === 'vscode'
      // "/home/x" must not become "file//home/x" (read as host "home"); a UNC "//host/share" keeps both slashes
      ? 'vscode://file/' + (path[0] === '/' ? path.slice(1) : path).split('/').map(function (seg, k) {
        return k === 0 && /^[A-Za-z]:$/.test(seg) ? seg : encodeURIComponent(seg); // keep "C:" and the slashes
      }).join('/') + ':' + lineNo
      : 'idea://open?file=' + encodeURIComponent(path) + '&line=' + lineNo;
    return { url: url, path: path, line: lineNo };
  }

  // ------------------------------------------------------------ start/end spans (#8)

  // "regex START => regex END" per line; the groups of START must equal the groups of END (same thread)
  var DEFAULT_SPANS = [
    '# LogUtil (service-api, service-batch): "TSO - TSO_03 ==========>START-executeTSO03<=========="',
    '^(\\S+) - (\\S+) =+>START-(\\S+?)<=+$ => ^(\\S+) - (\\S+) =+>END-(\\S+?)<=+$',
    '# Strategy của service-batch: "*** Start execute" / "*** End execute"',
    '^\\*\\*\\* Start (execute)$ => ^\\*\\*\\* End (execute)$',
  ].join('\n');

  // ------------------------------------------------------------ filters in the URL (#7)

  // Keys kept in the hash per tab; "from" and "to" (the selected time range) are kept on every tab
  var STATE_KEYS = {
    overview: [],
    logs: ['lv', 'q', 'rx', 'cls', 'th', 'req', 'noise', 'only', 'src'],
    requests: ['q', 'm', 'st', 'p', 'u', 'd', 'api'],
    errors: ['lv', 'q', 'since', 'new'],
    apis: ['q', 'bad'],
    batch: ['q', 'st', 'job', 'steps'],
  };

  /** "logs?lv=01111&q=abc&from=…" for a tab and a { key: value } state; empty values are left out. */
  function encodeState(tab, state) {
    var keys = (STATE_KEYS[tab] || []).concat(['from', 'to']);
    var parts = [];
    keys.forEach(function (k) {
      var v = state ? state[k] : null;
      if (v === null || v === undefined || v === '' || v === false) return;
      parts.push(k + '=' + encodeURIComponent(String(v)));
    });
    return tab + (parts.length ? '?' + parts.join('&') : '');
  }

  /** Inverse of encodeState: { tab, state } where state is null when the hash has no parameters. */
  function decodeState(hash) {
    hash = String(hash || '').replace(/^#/, '');
    var q = hash.indexOf('?');
    var tab = q < 0 ? hash : hash.slice(0, q);
    if (q < 0) return { tab: tab, state: null };
    var state = {};
    hash.slice(q + 1).split('&').forEach(function (kv) {
      if (!kv) return;
      var e = kv.indexOf('=');
      var k = e < 0 ? kv : kv.slice(0, e);
      var v = e < 0 ? '' : kv.slice(e + 1);
      try {
        state[k] = decodeURIComponent(v);
      } catch (err) {
        state[k] = v;
      }
    });
    return { tab: tab, state: state };
  }

  // ------------------------------------------------------------ daily report (#6)

  var LEVEL_NAMES = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR'];

  function mdCell(v) {
    return String(v == null ? '' : v).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ').slice(0, 300);
  }
  function mdTable(header, rows) {
    if (!rows.length) return '_Không có._\n';
    return '| ' + header.join(' | ') + ' |\n| ' + header.map(function () { return '---'; }).join(' | ') + ' |\n' +
      rows.map(function (r) { return '| ' + r.map(mdCell).join(' | ') + ' |'; }).join('\n') + '\n';
  }

  /** Markdown text of a report built by the worker's "report" handler. */
  function reportMarkdown(d) {
    var day = fmtTs(d.from, false).slice(0, 10);
    var sameDay = fmtTs(d.to, false).slice(0, 10) === day;
    var title = sameDay ? 'Báo cáo log ngày ' + day : 'Báo cáo log ' + fmtTs(d.from, false) + ' → ' + fmtTs(d.to, false);
    var lc = d.levelCounts;
    var rq = d.requests;
    var out = '# ' + title + '\n\n';
    out += '## Tóm tắt\n\n';
    out += '- Dòng log: **' + fmtNum(d.n) + '** (ERROR ' + fmtNum(lc[4]) + ', WARN ' + fmtNum(lc[3]) + ', INFO ' + fmtNum(lc[2]) + ')\n';
    out += '- Request: **' + fmtNum(rq.total) + '** từ ' + fmtNum(rq.users) + ' user · 2xx ' + fmtNum(rq.s2) + ' · 4xx ' + fmtNum(rq.s4) +
      ' · 5xx ' + fmtNum(rq.s5) + ' · không có response ' + fmtNum(rq.noResp) + ' · có dòng ERROR ' + fmtNum(rq.withErr) +
      ' · chậm ≥ 3s ' + fmtNum(rq.slow) + '\n';
    var restarts = d.lifecycle.filter(function (e) { return e.type === 'restart'; }).length;
    var failed = d.lifecycle.filter(function (e) { return e.type === 'failed'; });
    out += '- Restart: ' + restarts + ' · khởi động lỗi: ' + failed.length + '\n';
    out += '- Nhóm lỗi/cảnh báo: ' + d.totalGroups + ' (**' + d.newGroups + ' mới**, lần đầu xuất hiện trong khoảng này)\n';
    if (d.missing.length) {
      out += '- Thiếu message i18n: ' + d.missing.map(function (m) { return '`' + m.key + '` × ' + m.count; }).join(', ') + '\n';
    }
    if (d.spans && d.spans.length) out += '- Job/bước xử lý lỗi hoặc chưa kết thúc: ' + d.spans.length + '\n';
    out += '\n';

    if (d.lifecycle.length) {
      out += '## Vòng đời ứng dụng\n\n';
      out += mdTable(['Thời điểm', 'Sự kiện', 'Chi tiết'], d.lifecycle.map(function (e) {
        if (e.type === 'restart') return [fmtTs(e.ts, false), 'Restart', 'PID ' + e.prevPid + ' → ' + e.pid];
        if (e.type === 'failed') return [fmtTs(e.ts, false), '**Khởi động lỗi**', e.cause];
        return [fmtTs(e.ts, false), 'Khởi động xong', e.seconds + ' s, PID ' + e.pid +
          (e.bootTs != null ? ' · +' + e.newErrors + ' lỗi mới, +' + e.newWarns + ' cảnh báo mới' : '')];
      })) + '\n';
    }

    out += '## Lỗi và cảnh báo nổi bật\n\n';
    out += mdTable(['', 'Level', 'Số lần', 'Class', 'Thông điệp', 'Nguyên nhân gốc', 'Request'], d.groups.map(function (g) {
      return [g.isNew ? '**MỚI**' : '', LEVEL_NAMES[g.level], g.count, g.cls, g.title, g.root, g.reqs || ''];
    })) + '\n';

    if (d.badApis.length) {
      out += '## API có lỗi\n\n';
      out += mdTable(['API', 'Số request', '4xx', '5xx', 'Có ERROR', 'p95'], d.badApis.map(function (a) {
        return ['`' + a.key + '`', a.count, a.s4, a.s5, a.errors, fmtDur(a.p95)];
      })) + '\n';
    }
    if (d.slowApis.length) {
      out += '## API chậm nhất (p95)\n\n';
      out += mdTable(['API', 'Số request', 'p50', 'p95', 'Max'], d.slowApis.map(function (a) {
        return ['`' + a.key + '`', a.count, fmtDur(a.p50), fmtDur(a.p95), fmtDur(a.max)];
      })) + '\n';
    }
    if (d.slowest.length) {
      out += '## Request chậm nhất\n\n';
      out += mdTable(['Thời điểm', 'Request', 'Status', 'Thời gian', 'User', 'REQUEST-ID'], d.slowest.map(function (r) {
        return [fmtTs(r.tReq, false), r.method + ' ' + r.path, r.status || '–', fmtDur(r.dur), r.user, r.id];
      })) + '\n';
    }
    if (d.missing.length) {
      out += '## Thiếu message i18n\n\n';
      out += mdTable(['Key', 'Số lần', 'Mã lỗi', 'API', 'Message mẫu'], d.missing.map(function (m) {
        return ['`' + m.key + '`', m.count, m.codes.map(function (c) { return c[0] + ' ×' + c[1]; }).join(', '),
          m.apis.map(function (a) { return a[0]; }).join(', '), m.messages[0] || ''];
      })) + '\n';
    }
    if (d.spans && d.spans.length) {
      out += '## Job / bước xử lý lỗi hoặc chưa kết thúc\n\n';
      out += mdTable(['Bắt đầu', 'Job', 'Key', 'Function', 'Thời gian', 'Trạng thái', 'ERROR'], d.spans.slice(0, 50).map(function (sp) {
        return [fmtTs(sp.start, false), sp.group, sp.key, sp.fn, sp.dur >= 0 ? fmtDur(sp.dur) : '–', sp.status === 'open' ? 'chưa kết thúc' : 'lỗi', sp.nErr];
      })) + (d.spans.length > 50 ? '\n_… và ' + (d.spans.length - 50) + ' lần khác (xem tab Batch)._\n' : '') + '\n';
    }
    out += '_Tạo bởi Log Lens từ ' + d.files.length + ' file log._\n';
    return out;
  }

  return {
    STATE_KEYS: STATE_KEYS,
    encodeState: encodeState,
    decodeState: decodeState,
    reportMarkdown: reportMarkdown,
    DEFAULT_SPANS: DEFAULT_SPANS,
    pad: pad,
    fmtTs: fmtTs,
    fmtShort: fmtShort,
    fmtNum: fmtNum,
    fmtBytes: fmtBytes,
    fmtDur: fmtDur,
    esc: esc,
    csvCell: csvCell,
    toCsv: toCsv,
    toMd: toMd,
    indentJsonLoose: indentJsonLoose,
    jsonEnd: jsonEnd,
    splitJson: splitJson,
    blockSection: blockSection,
    headerList: headerList,
    CURL_SKIP_HEADERS: CURL_SKIP_HEADERS,
    shellQuote: shellQuote,
    buildCurl: buildCurl,
    MAX_SCROLL_PX: MAX_SCROLL_PX,
    scrollGeometry: scrollGeometry,
    virtualTop: virtualTop,
    scrollForVirtual: scrollForVirtual,
    rowTop: rowTop,
    DEFAULT_SOURCE_ROOTS: DEFAULT_SOURCE_ROOTS,
    parseSourceRoots: parseSourceRoots,
    FRAME_RE: FRAME_RE,
    sourceLink: sourceLink,
  };
});
