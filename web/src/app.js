/*
 * Log Lens page: tabs, virtual tables, charts and file loading. All parsing and querying happens in the worker.
 */
(function () {
  'use strict';

  var SH = LLShared;
  var pad = SH.pad, fmtTs = SH.fmtTs, fmtShort = SH.fmtShort, fmtNum = SH.fmtNum, fmtBytes = SH.fmtBytes, fmtDur = SH.fmtDur, esc = SH.esc, csvCell = SH.csvCell, toCsv = SH.toCsv, toMd = SH.toMd, indentJsonLoose = SH.indentJsonLoose, jsonEnd = SH.jsonEnd, splitJson = SH.splitJson, blockSection = SH.blockSection, headerList = SH.headerList, CURL_SKIP_HEADERS = SH.CURL_SKIP_HEADERS, shellQuote = SH.shellQuote, buildCurl = SH.buildCurl;

  var $ = function (sel, el) { return (el || document).querySelector(sel); };
  var $$ = function (sel, el) { return Array.prototype.slice.call((el || document).querySelectorAll(sel)); };
  var LEVELS = ['TRACE', 'DEBUG', 'INFO', 'WARN', 'ERROR'];
  var DAY = 86400000;
  var ROW_H = 24;
  var PAGE = 200;
  var DEFAULT_NOISE = [
    '# Batch B008 chạy mỗi phút',
    'Batch008Schedule :: ^(Batch B008 Schedule start check|>> Start <<)',
    '# Spring ghi trước/sau mỗi request (đã có LOGGING REQUEST/RESPONSE)',
    'CommonsRequestLoggingFilter',
    '# Socket.IO chat: kết nối, phòng, session',
    'SocketIOController',
    'SocketIOConfig :: ^(new user connected|user disconnected)',
  ].join('\n');

  // ------------------------------------------------------------ worker RPC

  var worker = new Worker(URL.createObjectURL(new Blob([$('#worker-src').textContent], { type: 'text/javascript' })));
  var rpcId = 0;
  var pending = new Map();
  worker.onmessage = function (e) {
    var m = e.data;
    if (m.type === 'progress') return showProgress(m.text, m.pct);
    var p = pending.get(m.id);
    if (!p) return;
    pending.delete(m.id);
    if (m.ok) p.resolve(m.data);
    else p.reject(new Error(m.error));
  };
  worker.onerror = function (e) { toast('Worker lỗi: ' + e.message, true); };

  function call(type, args, transfer) {
    return new Promise(function (resolve, reject) {
      var id = ++rpcId;
      pending.set(id, { resolve: resolve, reject: reject });
      worker.postMessage(Object.assign({}, args || {}, { id: id, type: type }), transfer || []); // RPC id/type win over args
    });
  }

  var gens = {};
  /**
   * Calls the worker for the newest query of a kind ("logs", "requests"): an older one still running in the worker
   * stops early, and the promise resolves to null when a newer call was made meanwhile.
   */
  function callLatest(kind, type, args) {
    var gen = (gens[kind] || 0) + 1;
    gens[kind] = gen;
    return call(type, Object.assign({ gen: gen, kind: kind }, args)).then(function (res) {
      return (res && res.cancelled) || gens[kind] !== gen ? null : res;
    });
  }

  // ------------------------------------------------------------ state

  var S = {
    summary: null,
    tab: 'overview',
    range: null, // { from, to } selected on a chart, applied to every tab
    source: null, // { kind: 'dir' | 'files' | 'url', ... } where the logs came from
    known: null, // name -> { size, lastModified } of the files read last time (for "Theo dõi")
    dirty: {},
    tailBusy: false,
    beautify: localStorage.getItem('ll.beautify') !== '0', // format JSON in detail panels
  };

  // ------------------------------------------------------------ formatting

  function statusClass(st) { return st ? 'st st' + Math.min(5, Math.floor(st / 100)) : 'st c-faint'; }

  /** Escapes text and wraps the matches of re (global) in <mark>. */
  function highlight(text, re) {
    if (!re) return esc(text);
    var out = '';
    var last = 0;
    var m;
    re.lastIndex = 0;
    var guard = 0;
    while ((m = re.exec(text)) && guard++ < 200) {
      if (!m[0].length) { re.lastIndex++; continue; }
      out += esc(text.slice(last, m.index)) + '<mark>' + esc(m[0]) + '</mark>';
      last = m.index + m[0].length;
    }
    return out + esc(text.slice(last));
  }

  function levelColors() {
    var cs = getComputedStyle(document.documentElement);
    return ['--trace', '--debug', '--info', '--warn', '--err'].map(function (v) { return cs.getPropertyValue(v).trim(); });
  }

  // ------------------------------------------------------------ UI helpers

  var toastTimer = null;
  function toast(msg, isError) {
    var el = $('#toast');
    el.textContent = msg;
    el.className = 'toast' + (isError ? ' error' : '');
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.hidden = true; }, Math.max(isError ? 6000 : 2600, msg.length * 55));
  }
  function showProgress(text, pct) {
    var el = $('#progress');
    el.hidden = false;
    $('span', el).textContent = text;
    $('i', el).style.width = Math.max(2, Math.min(100, pct || 0)) + '%';
  }
  function hideProgress() { $('#progress').hidden = true; }
  function fail(err) {
    hideProgress();
    console.error(err);
    toast(err && err.message ? err.message : String(err), true);
  }
  function download(name, text, mime) {
    var blob = new Blob([text], { type: mime || 'text/plain;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
  }
  /** Copies text; falls back to execCommand when the Clipboard API is refused (no permission, page not focused). */
  function copyText(text) {
    var fallback = function () {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.cssText = 'position:fixed;top:0;left:0;opacity:0;';
      document.body.appendChild(ta);
      ta.select();
      var ok = false;
      try {
        ok = document.execCommand('copy');
      } catch (e) {
        ok = false;
      }
      ta.remove();
      return ok ? Promise.resolve() : Promise.reject(new Error('copy failed'));
    };
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text).catch(fallback);
    return fallback();
  }
  function copy(text) {
    copyText(text).then(function () { toast('Đã copy'); }, function () { toast('Không copy được', true); });
  }
  function debounce(fn, ms) {
    var t = null;
    return function () {
      var args = arguments;
      clearTimeout(t);
      t = setTimeout(function () { fn.apply(null, args); }, ms);
    };
  }
  function stamp() {
    var d = new Date();
    return d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes());
  }

  // ------------------------------------------------------------ virtual table

  /**
   * opts: columns [{ label, width, cls, render(row) -> html, sort(row) -> value, num, desc }], rowClass(row),
   * onSelect(pos, row), fetch(from, to) -> Promise<rows> (when rows live in the worker), empty (text).
   */
  function VTable(el, opts) {
    this.el = el;
    this.o = opts;
    this.n = 0;
    this.rows = null;
    this.cache = new Map();
    this.sel = -1;
    this.gen = 0;
    this.sortCol = opts.sortCol == null ? -1 : opts.sortCol;
    this.sortDesc = !!opts.sortDesc;
    this.tpl = opts.columns.map(function (c) { return c.width; }).join(' ');
    el.innerHTML = '<div class="vt-headwrap"><div class="vt-head"></div></div><div class="vt-body" tabindex="-1"><div class="vt-spacer"></div></div>';
    this.head = $('.vt-head', el);
    this.headWrap = $('.vt-headwrap', el);
    this.body = $('.vt-body', el);
    this.spacer = $('.vt-spacer', el);
    this.head.style.gridTemplateColumns = this.tpl;
    // Narrow panes scroll sideways instead of squeezing the flexible column to nothing
    var minWidth = opts.columns.reduce(function (sum, c) {
      var m = /(\d+)px/.exec(c.width);
      return sum + (m ? +m[1] : 0);
    }, 0);
    this.head.style.minWidth = minWidth + 'px';
    this.spacer.style.minWidth = minWidth + 'px';
    this.renderHead();
    var self = this;
    var raf = 0;
    this.schedule = function () {
      if (!raf) raf = requestAnimationFrame(function () { raf = 0; self.render(); });
    };
    this.geom = SH.scrollGeometry(0, ROW_H, 0);
    this.pin = null;
    this.body.addEventListener('scroll', function () {
      self.headWrap.scrollLeft = self.body.scrollLeft;
      self.schedule();
    });
    // With millions of rows the scrollbar is scaled; keep the wheel and paging moving by real rows
    this.body.addEventListener('wheel', function (e) {
      if (self.geom.scale <= 1 || e.ctrlKey || !e.deltaY || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      e.preventDefault();
      var unit = e.deltaMode === 1 ? ROW_H : e.deltaMode === 2 ? self.body.clientHeight : 1;
      self.setVTop(self.vtop() + e.deltaY * unit);
    }, { passive: false });
    this.body.addEventListener('keydown', function (e) {
      if (self.geom.scale <= 1) return;
      var h = self.body.clientHeight;
      var d = { PageDown: h, PageUp: -h, Home: -Infinity, End: Infinity }[e.key];
      if (d === undefined || e.target !== self.body) return;
      e.preventDefault();
      self.setVTop(isFinite(d) ? self.vtop() + d : d > 0 ? self.geom.total : 0);
    });
    new ResizeObserver(this.schedule).observe(this.body);
    this.body.addEventListener('click', function (e) {
      var r = e.target.closest('.vt-row');
      if (r && !e.target.closest('a,button')) self.select(+r.dataset.pos);
    });
    this.head.addEventListener('click', function (e) {
      var h = e.target.closest('[data-col]');
      if (!h) return;
      var c = +h.dataset.col;
      if (!self.o.columns[c].sort || !self.rows) return;
      if (self.sortCol === c) self.sortDesc = !self.sortDesc;
      else {
        self.sortCol = c;
        self.sortDesc = !!self.o.columns[c].desc;
      }
      var selRow = self.sel >= 0 ? self.rows[self.sel] : null;
      self.renderHead();
      self.applySort();
      self.sel = selRow ? self.rows.indexOf(selRow) : -1; // the same row stays selected in its new place
      if (self.sel >= 0) self.ensureVisible(self.sel, true);
      self.render();
    });
  }
  VTable.prototype.renderHead = function () {
    var self = this;
    this.head.innerHTML = this.o.columns.map(function (c, k) {
      var cls = (c.sort ? 'sortable ' : '') + (k === self.sortCol ? 'sorted ' : '') + (c.num ? 'num' : '');
      var arrow = k === self.sortCol ? (self.sortDesc ? ' ↓' : ' ↑') : '';
      return '<div data-col="' + k + '" class="' + cls + '" title="' + esc(c.title || c.label) + '">' + esc(c.label) + arrow + '</div>';
    }).join('');
  };
  VTable.prototype.applySort = function () {
    if (this.sortCol < 0 || !this.rows) return;
    var key = this.o.columns[this.sortCol].sort;
    var dir = this.sortDesc ? -1 : 1;
    this.rows.sort(function (a, b) {
      var x = key(a), y = key(b);
      if (x == null) x = -Infinity;
      if (y == null) y = -Infinity;
      return x < y ? -dir : x > y ? dir : 0;
    });
  };
  VTable.prototype.setRows = function (rows, keepScroll) {
    this.rows = rows;
    this.n = rows.length;
    this.applySort();
    this.sel = -1;
    this.pendingSel = null; // a selection waiting for a page of the previous rows
    this.updateGeom();
    if (!keepScroll) this.body.scrollTop = 0;
    this.render();
  };
  /** Recomputes the (possibly scaled) scroll geometry for the row count and viewport height. */
  VTable.prototype.updateGeom = function () {
    this.geomH = this.body.clientHeight;
    this.geom = SH.scrollGeometry(this.n, ROW_H, this.geomH);
    this.spacer.style.height = this.geom.spacer + 'px';
    this.pin = null;
  };
  /** Top of the viewport in row pixels (pos * ROW_H space). */
  VTable.prototype.vtop = function () {
    var st = this.body.scrollTop;
    if (this.pin && this.pin.st === st) return this.pin.v;
    return SH.virtualTop(st, this.geom);
  };
  /** Scrolls so that row-pixel position v is at the top; keeps v exactly even when scrollTop gets rounded. */
  VTable.prototype.setVTop = function (v) {
    var h = this.body.clientHeight;
    v = Math.max(0, Math.min(v, this.geom.total - h));
    this.body.scrollTop = SH.scrollForVirtual(v, this.geom);
    this.pin = this.geom.scale === 1 ? null : { st: this.body.scrollTop, v: v };
    this.schedule();
  };
  VTable.prototype.setCount = function (n, keepScroll) {
    this.rows = null;
    this.n = n;
    this.cache.clear();
    this.gen++;
    this.sel = -1;
    this.pendingSel = null; // a selection waiting for a page of the previous rows
    this.updateGeom();
    if (!keepScroll) this.body.scrollTop = 0;
    this.render();
  };
  VTable.prototype.rowAt = function (pos) {
    if (this.rows) return this.rows[pos];
    var page = Math.floor(pos / PAGE);
    var p = this.cache.get(page);
    if (p && p.rows) return p.rows[pos - page * PAGE];
    if (!p) this.load(page);
    return null;
  };
  VTable.prototype.load = function (page) {
    var self = this;
    var gen = this.gen;
    this.cache.set(page, { loading: true });
    this.o.fetch(page * PAGE, Math.min(this.n, (page + 1) * PAGE)).then(function (rows) {
      if (gen !== self.gen) return;
      self.cache.set(page, { rows: rows });
      self.schedule();
      if (self.pendingSel != null && Math.floor(self.pendingSel / PAGE) === page) {
        var ps = self.pendingSel;
        self.pendingSel = null;
        self.select(ps);
      }
    }, function (err) {
      self.cache.delete(page);
      fail(err);
    });
  };
  VTable.prototype.render = function () {
    var h = this.body.clientHeight;
    if (h !== this.geomH) {
      // the viewport height changed (detail panel opened, window resized): keep the same rows on screen,
      // and the selected row if it was on screen
      var keep = this.vtop();
      var oldH = this.geomH;
      var selTop = this.sel * ROW_H;
      var selShown = this.sel >= 0 && selTop >= keep && selTop < keep + oldH;
      if (this.geom.scale !== 1 || SH.scrollGeometry(this.n, ROW_H, h).scale !== 1) {
        this.updateGeom();
        this.setVTop(keep);
      } else {
        this.geomH = h;
      }
      if (selShown) this.ensureVisible(this.sel);
    }
    var st = this.body.scrollTop;
    var top = this.vtop();
    var shift = st - top; // rows are placed relative to the real scrollTop when the scrollbar is scaled
    var a = Math.max(0, Math.floor(top / ROW_H) - 8);
    var b = Math.min(this.n, Math.ceil((top + h) / ROW_H) + 8);
    var cols = this.o.columns;
    var html = '';
    for (var pos = a; pos < b; pos++) {
      var row = this.rowAt(pos);
      var style = 'top:' + (pos * ROW_H + shift) + 'px;grid-template-columns:' + this.tpl;
      if (!row) {
        html += '<div class="vt-row loading" data-pos="' + pos + '" style="' + style + '"><div>…</div></div>';
        continue;
      }
      var cls = 'vt-row ' + (this.o.rowClass ? this.o.rowClass(row) : '') + (pos === this.sel ? ' sel' : '');
      html += '<div class="' + cls + '" data-pos="' + pos + '" style="' + style + '">';
      for (var c = 0; c < cols.length; c++) {
        html += '<div class="' + (cols[c].cls || '') + (cols[c].num ? ' num' : '') + '">' + cols[c].render(row) + '</div>';
      }
      html += '</div>';
    }
    if (!this.n) html = '<div class="vt-empty">' + esc(this.o.empty || 'Không có dữ liệu') + '</div>';
    this.spacer.innerHTML = html;
    var sbw = this.body.offsetWidth - this.body.clientWidth;
    this.el.style.setProperty('--sbw', sbw + 'px');
  };
  VTable.prototype.select = function (pos, center) {
    if (pos < 0 || pos >= this.n) return;
    this.sel = pos;
    this.ensureVisible(pos, center);
    this.render();
    var row = this.rowAt(pos);
    if (row) {
      this.pendingSel = null;
      if (this.o.onSelect) this.o.onSelect(pos, row);
    } else {
      this.pendingSel = pos;
    }
  };
  /** Marks a row as selected without scrolling to it or calling onSelect (refresh of the same data). */
  VTable.prototype.mark = function (pos) {
    this.sel = pos >= 0 && pos < this.n ? pos : -1;
    this.render();
  };
  /** setRows for a refresh of the same list (tail mode): keeps the scroll position. */
  VTable.prototype.refreshRows = function (rows) {
    var v = this.vtop();
    this.setRows(rows, true);
    this.setVTop(v);
  };
  VTable.prototype.ensureVisible = function (pos, center) {
    var top = pos * ROW_H;
    var h = this.body.clientHeight;
    var v = this.vtop();
    if (center) this.setVTop(top - h / 2 + ROW_H);
    else if (top < v) this.setVTop(top);
    else if (top + ROW_H > v + h) this.setVTop(top + ROW_H - h);
  };
  VTable.prototype.move = function (delta) {
    if (!this.n) return;
    // nothing selected: start from the first (down) or last (up) visible row, not from the top of the log
    var pos = this.sel < 0
      ? (delta > 0 ? Math.floor(this.vtop() / ROW_H) : Math.floor((this.vtop() + this.body.clientHeight) / ROW_H) - 1)
      : this.sel + delta;
    this.keySelect(Math.max(0, Math.min(this.n - 1, pos)));
  };
  /** select() from the keyboard: onSelect sees `keyMove` and may only highlight (API tab). */
  VTable.prototype.keySelect = function (pos, center) {
    this.keyMove = true;
    try { this.select(pos, center); } finally { this.keyMove = false; }
  };
  VTable.prototype.atBottom = function () {
    return this.vtop() + this.body.clientHeight >= this.geom.total - ROW_H * 2;
  };
  VTable.prototype.scrollToBottom = function () { this.setVTop(this.geom.total); };
  VTable.prototype.selectedRow = function () { return this.sel >= 0 ? this.rowAt(this.sel) : null; };

  // ------------------------------------------------------------ histogram chart

  /**
   * Draws a stacked histogram of log levels. opt: { compact, markers: [{ts, type}], onBrush(from, to), onClick(ts) }
   * The full chart adds a separately scaled WARN/ERROR band so problems stay visible next to the INFO volume.
   */
  function drawHist(el, hist, opt) {
    el._h = { hist: hist, opt: opt || {} };
    if (!el._ro) {
      el._ro = new ResizeObserver(function () { renderHist(el); });
      el._ro.observe(el);
      bindHist(el);
    }
    renderHist(el);
  }

  function renderHist(el) {
    var st = el._h;
    var W = el.clientWidth;
    var H = el.clientHeight;
    if (!st || !st.hist || !W || !H) {
      if (!st || !st.hist) el._g = null; // no drag on an empty chart with the previous chart's scale
      el.innerHTML = st && !st.hist ? '<div class="empty-note">Không có dữ liệu</div>' : '';
      return;
    }
    var hist = st.hist;
    var opt = st.opt;
    var compact = !!opt.compact;
    var padL = compact ? 4 : 44, padR = compact ? 4 : 10, padT = compact ? 4 : 8;
    var axisH = compact ? 0 : 18;
    var bandH = compact ? 0 : 28;
    var gap = compact ? 0 : 8;
    var plotH = H - padT - axisH - bandH - gap;
    var n = hist.count;
    var bw = (W - padL - padR) / n;
    var counts = hist.counts;
    var max = 1, pmax = 1;
    for (var b = 0; b < n; b++) {
      var t = 0;
      for (var l = 0; l < 5; l++) t += counts[b * 5 + l];
      if (t > max) max = t;
      var p = counts[b * 5 + 3] + counts[b * 5 + 4];
      if (p > pmax) pmax = p;
    }
    var colors = levelColors();
    var s = '';
    if (!compact) {
      [0, 0.5, 1].forEach(function (f) {
        var y = padT + plotH - f * plotH;
        s += '<g class="axis"><line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + y + '" y2="' + y + '" stroke-dasharray="' + (f ? '2 3' : '') + '"/>' +
          '<text x="' + (padL - 6) + '" y="' + (y + 3) + '" text-anchor="end">' + shortNum(Math.round(max * f)) + '</text></g>';
      });
    }
    var w = Math.max(1, bw - (bw > 4 ? 1 : 0));
    for (b = 0; b < n; b++) {
      var x = padL + b * bw;
      var y0 = padT + plotH;
      for (l = 0; l < 5; l++) {
        var c = counts[b * 5 + l];
        if (!c) continue;
        var hh = (c / max) * plotH;
        if (l >= 3) hh = Math.max(hh, 1.5);
        y0 -= hh;
        s += '<rect x="' + x.toFixed(1) + '" y="' + y0.toFixed(1) + '" width="' + w.toFixed(1) + '" height="' + hh.toFixed(1) + '" fill="' + colors[l] + '"/>';
      }
      if (bandH) {
        var e = counts[b * 5 + 4], wn = counts[b * 5 + 3];
        var by = padT + plotH + gap + bandH;
        if (wn) {
          var hw = Math.max(2, (wn / pmax) * bandH);
          by -= hw;
          s += '<rect x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + w.toFixed(1) + '" height="' + hw.toFixed(1) + '" fill="' + colors[3] + '"/>';
        }
        if (e) {
          var he = Math.max(2, (e / pmax) * bandH);
          by -= he;
          s += '<rect x="' + x.toFixed(1) + '" y="' + by.toFixed(1) + '" width="' + w.toFixed(1) + '" height="' + he.toFixed(1) + '" fill="' + colors[4] + '"/>';
        }
      }
    }
    if (bandH) {
      var yb = padT + plotH + gap;
      s += '<g class="axis"><line x1="' + padL + '" x2="' + (W - padR) + '" y1="' + (yb + bandH) + '" y2="' + (yb + bandH) + '"/>' +
        '<text x="' + (padL - 6) + '" y="' + (yb + bandH / 2 + 3) + '" text-anchor="end">W/E</text></g>';
    }
    (opt.markers || []).forEach(function (m) {
      var mx = padL + ((m.ts - hist.from) / hist.step) * bw;
      if (mx < padL || mx > W - padR) return;
      var col = m.type === 'failed' ? colors[4] : m.type === 'restart' ? colors[3] : 'var(--ok)';
      s += '<line x1="' + mx + '" x2="' + mx + '" y1="' + padT + '" y2="' + (padT + plotH + gap + bandH) + '" stroke="' + col + '" stroke-width="1.5" stroke-dasharray="' + (m.type === 'started' ? '2 3' : '5 3') + '" opacity="0.85"/>';
    });
    if (!compact) {
      var ticks = Math.max(2, Math.floor((W - padL - padR) / 110));
      var every = Math.max(1, Math.ceil(n / ticks));
      var spanDays = (n * hist.step) / DAY;
      for (b = 0; b < n; b += every) {
        var tx = padL + b * bw;
        var ts = hist.from + b * hist.step;
        var label = hist.step >= DAY ? fmtShort(ts).slice(0, 5) : spanDays > 1 ? fmtShort(ts) : fmtShort(ts).slice(6);
        s += '<g class="axis"><text x="' + tx + '" y="' + (H - 4) + '">' + label + '</text></g>';
      }
    }
    s += '<rect class="brush" x="0" y="' + padT + '" width="0" height="' + (plotH + gap + bandH) + '" visibility="hidden"/>';
    el.innerHTML = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '">' + s + '</svg>';
    el._g = { padL: padL, padR: padR, bw: bw, n: n, from: hist.from, step: hist.step, W: W };
  }

  function shortNum(v) {
    if (v >= 1e6) return (v / 1e6).toFixed(1) + 'M';
    if (v >= 1e4) return Math.round(v / 1e3) + 'k';
    if (v >= 1e3) return (v / 1e3).toFixed(1) + 'k';
    return String(v);
  }

  function bindHist(el) {
    var tip = $('#tooltip');
    var drag = null;
    function xOf(e) { return e.clientX - el.getBoundingClientRect().left; }
    function bucketOf(x) {
      var g = el._g;
      if (!g) return -1;
      var b = Math.floor((x - g.padL) / g.bw);
      return b >= 0 && b < g.n ? b : -1;
    }
    function tsOf(x) {
      var g = el._g;
      var f = Math.max(0, Math.min(g.n, (x - g.padL) / g.bw));
      return Math.round(g.from + f * g.step);
    }
    el.addEventListener('mousemove', function (e) {
      if (drag) return;
      var b = bucketOf(xOf(e));
      if (b < 0 || !el._h || !el._h.hist) { tip.hidden = true; return; }
      var h = el._h.hist;
      var colors = levelColors();
      var html = '<div><b>' + fmtShort(h.from + b * h.step) + ' → ' + fmtShort(h.from + (b + 1) * h.step) + '</b></div>';
      var total = 0;
      for (var l = 4; l >= 0; l--) {
        var c = h.counts[b * 5 + l];
        total += c;
        if (c) html += '<div class="row"><span><i class="sw" style="background:' + colors[l] + '"></i>' + LEVELS[l] + '</span><b>' + fmtNum(c) + '</b></div>';
      }
      if (!total) html += '<div class="c-faint">Không có dòng nào</div>';
      tip.innerHTML = html;
      tip.hidden = false;
      tip.style.left = Math.min(window.innerWidth - 220, e.clientX + 14) + 'px';
      tip.style.top = e.clientY + 14 + 'px';
    });
    el.addEventListener('mouseleave', function () { tip.hidden = true; });
    el.addEventListener('mousedown', function (e) {
      if (e.button !== 0 || !el._g) return;
      e.preventDefault();
      tip.hidden = true;
      drag = { x0: xOf(e) };
      function move(ev) {
        drag.x1 = xOf(ev);
        var r = $('.brush', el);
        if (!r) return;
        var a = Math.max(el._g.padL, Math.min(drag.x0, drag.x1));
        var b = Math.min(el._g.W - el._g.padR, Math.max(drag.x0, drag.x1));
        r.setAttribute('x', a);
        r.setAttribute('width', Math.max(0, b - a));
        r.setAttribute('visibility', 'visible');
      }
      function up(ev) {
        window.removeEventListener('mousemove', move);
        window.removeEventListener('mouseup', up);
        var d = drag;
        drag = null;
        var x1 = xOf(ev);
        var opt = el._h.opt;
        if (Math.abs(x1 - d.x0) > 5 && opt.onBrush) {
          opt.onBrush(tsOf(Math.min(d.x0, x1)), tsOf(Math.max(d.x0, x1)));
        } else if (opt.onClick) {
          opt.onClick(tsOf(x1));
        }
        var r = $('.brush', el);
        if (r) r.setAttribute('visibility', 'hidden');
      }
      window.addEventListener('mousemove', move);
      window.addEventListener('mouseup', up);
    });
  }

  function sparkline(days, level) {
    var sum = S.summary;
    if (!sum || !days.length) return '';
    var d0 = Math.floor(sum.minTs / DAY);
    var d1 = Math.floor(sum.maxTs / DAY);
    var n = Math.max(1, d1 - d0 + 1);
    var w = 120, h = 18;
    var bw = w / n;
    var max = 1;
    days.forEach(function (d) { if (d[1] > max) max = d[1]; });
    var s = '';
    days.forEach(function (d) {
      var k = d[0] - d0;
      if (k < 0 || k >= n) return;
      var bh = Math.max(2, (d[1] / max) * h);
      s += '<rect x="' + (k * bw).toFixed(1) + '" y="' + (h - bh).toFixed(1) + '" width="' + Math.max(1, bw - 1).toFixed(1) + '" height="' + bh.toFixed(1) + '"><title>' + fmtShort(d[0] * DAY).slice(0, 5) + ': ' + d[1] + '</title></rect>';
    });
    return '<svg class="spark' + (level === 3 ? ' warn' : '') + '" width="' + w + '" height="' + h + '">' + s + '</svg>';
  }

  /** Stack trace with frames dimmed, own code and causes highlighted. */
  function renderTrace(text, re) {
    return text.split('\n').map(function (line) {
      var h = highlight(line, re);
      if (/^\s*Caused by:/.test(line)) return '<span class="cause">' + h + '</span>';
      if (/^\s*at [\w$.]+\(/.test(line) || /^\s*\.\.\. \d+ (more|common)/.test(line)) {
        if (!/jp\.ensemble/.test(line)) return '<span class="at">' + h + '</span>';
        var link = SH.sourceLink(line, settings().roots, settings().editor);
        return link
          ? '<a class="own src" href="' + esc(link.url) + '" title="Mở ' + esc(link.path) + ':' + link.line + '">' + h + '</a>'
          : '<span class="own">' + h + '</span>';
      }
      return h;
    }).join('\n');
  }

  /** Syntax-colours already indented JSON text. */
  function colorJson(json) {
    return '<span class="json">' + esc(json).replace(
      /(&quot;(?:[^&\\]|\\.|&(?!quot;))*?&quot;)(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g,
      function (m, str, colon, lit, num) {
        if (str) return colon ? '<span class="k">' + str + '</span>' + colon : '<span class="s">' + str + '</span>';
        if (lit) return '<span class="b">' + lit + '</span>';
        return '<span class="n">' + num + '</span>';
      }) + '</span>';
  }




  function hasJson(text) {
    return splitJson(text).some(function (p) { return p.json; });
  }

  // Texts behind the Copy buttons of JSON blocks, by id (cleared now and then, panels are re-rendered often)
  var jsonTexts = new Map();
  var jsonTextId = 0;

  function jsonBlock(p) {
    if (jsonTexts.size > 300) jsonTexts.clear();
    var id = ++jsonTextId;
    jsonTexts.set(id, p.pretty);
    return '<span class="json-wrap"><button type="button" class="json-copy" data-json-copy="' + id + '" title="Copy JSON đã định dạng">⧉ Copy</button>' +
      '<span class="json-block">' + colorJson(p.pretty) +
      (p.cut ? '\n<span class="c-faint">… (JSON bị cắt bớt trong log)</span>' : '') + '</span></span>';
  }

  /** Log text with its JSON parts indented and coloured (when Beautify is on) and the rest as a stack trace. */
  function renderLogText(text, re) {
    if (!S.beautify) return renderTrace(text, re);
    return splitJson(text).map(function (p) {
      return p.json ? jsonBlock(p) : renderTrace(p.text, re);
    }).join('');
  }

  function beautifyButton() {
    return '<button class="btn tiny toggle-btn' + (S.beautify ? ' on' : '') + '" data-act="beautify" title="Định dạng JSON cho dễ đọc (b)">{ } Beautify</button>';
  }

  function toggleBeautify() {
    S.beautify = !S.beautify;
    localStorage.setItem('ll.beautify', S.beautify ? '1' : '0');
    if (LG.detailI >= 0 && !$('#lg-detail').hidden) showEntry(LG.detailI);
    if (RQ.selR >= 0 && !$('#rq-detail').hidden) showRequest(RQ.selR);
    if (ER.selKey && !$('#er-detail').hidden) {
      var g = (ER.groups || []).find(function (x) { return x.key === ER.selKey; });
      if (g) showGroup(g);
    }
  }

  /** Request/response body: pretty JSON in a scrollable block when Beautify is on, raw text otherwise. */
  function prettyJson(raw) {
    var t = (raw || '').trim();
    if (!t) return '<span class="c-faint">(trống)</span>';
    if (!S.beautify) return esc(t);
    var parts = splitJson(t);
    if (parts.length === 1 && parts[0].json) return jsonBlock(parts[0]);
    return parts.map(function (p) { return p.json ? jsonBlock(p) : esc(p.text); }).join('');
  }

  function miniRows(rows, re) {
    if (!rows.length) return '<div class="empty-note">Không có</div>';
    return '<div class="mini-rows">' + rows.map(function (r) {
      return '<div class="mini-row lv' + r.lv + '" data-entry="' + r.i + '"><div class="mono c-muted">' + fmtTs(r.ts).slice(5, 19) +
        '</div><div class="lv lv' + r.lv + '">' + LEVELS[r.lv] + '</div><div title="' + esc(r.cls) + '">' + highlight(r.msg, re) + '</div></div>';
    }).join('') + '</div>';
  }

  // ------------------------------------------------------------ loading files

  function isLogName(name) {
    return /\.(log|gz|txt|out)$/i.test(name) || /\.log\.[\w.-]+$/i.test(name);
  }

  async function filesFromDir(handle) {
    var out = [];
    for await (var entry of handle.values()) {
      if (entry.kind === 'file' && isLogName(entry.name)) out.push(entry);
    }
    return out;
  }

  // ---- recently opened directories (#10): handles kept in IndexedDB, permission asked again on click

  var Recent = {
    dbp: null,
    db: function () {
      if (!this.dbp) {
        this.dbp = new Promise(function (resolve, reject) {
          if (!window.indexedDB) return reject(new Error('no IndexedDB'));
          var r = indexedDB.open('log-lens', 1);
          r.onupgradeneeded = function () { r.result.createObjectStore('recent', { keyPath: 'key' }); };
          r.onsuccess = function () { resolve(r.result); };
          r.onerror = function () { reject(r.error); };
        });
      }
      return this.dbp;
    },
    tx: async function (mode, fn) {
      var db = await this.db();
      return new Promise(function (resolve, reject) {
        var t = db.transaction('recent', mode);
        var out = fn(t.objectStore('recent'));
        t.oncomplete = function () { resolve(out && 'result' in out ? out.result : undefined); };
        t.onerror = function () { reject(t.error); };
      });
    },
    list: async function () {
      try {
        var all = await this.tx('readonly', function (st) { return st.getAll(); });
        return (all || []).sort(function (a, b) { return b.at - a.at; });
      } catch (e) {
        return [];
      }
    },
    /** Remembers a set of directory handles (one per source); the same set opened again moves to the top. */
    add: async function (handles) {
      if (!handles.length || !handles.every(function (h) { return h && h.kind === 'directory'; })) return;
      try {
        var list = await this.list();
        for (var k = 0; k < list.length; k++) {
          var r = list[k];
          if (r.handles.length !== handles.length) continue;
          var same = true;
          for (var j = 0; j < handles.length && same; j++) same = await r.handles[j].isSameEntry(handles[j]);
          if (same) await this.tx('readwrite', function (st) { st.delete(r.key); });
        }
        var rec = {
          key: Date.now() + '-' + Math.random().toString(36).slice(2, 7),
          labels: handles.map(function (h) { return h.name; }),
          handles: handles,
          at: Date.now(),
        };
        await this.tx('readwrite', function (st) { st.put(rec); });
        list = await this.list();
        for (k = 5; k < list.length; k++) {
          var old = list[k].key;
          await this.tx('readwrite', function (st) { st.delete(old); });
        }
        renderRecent();
      } catch (e) {
        console.warn('recent dirs', e);
      }
    },
    remove: async function (key) {
      await this.tx('readwrite', function (st) { st.delete(key); });
      renderRecent();
    },
  };

  async function renderRecent() {
    var list = await Recent.list();
    var html = list.map(function (r) {
      return '<div class="recent-item" data-recent="' + esc(r.key) + '" title="Mở lại (trình duyệt sẽ hỏi quyền đọc)">' +
        '<span class="mono">' + esc(r.labels.join(' + ')) + '</span><span class="c-faint">' + esc(fmtAgo(r.at)) + '</span>' +
        '<button class="btn link" data-recent-del="' + esc(r.key) + '" title="Xóa khỏi danh sách">×</button></div>';
    }).join('');
    $('#recent-list').innerHTML = list.length ? '<div class="recent-title">Mở lại gần đây</div>' + html : '';
    $('#recent-menu').innerHTML = list.length ? html : '<div class="recent-empty c-faint">Chưa có thư mục nào</div>';
    $('#btn-recent').hidden = !window.showDirectoryPicker;
  }

  function fmtAgo(ms) {
    var m = Math.round((Date.now() - ms) / 60000);
    if (m < 1) return 'vừa xong';
    if (m < 60) return m + ' phút trước';
    if (m < 1440) return Math.round(m / 60) + ' giờ trước';
    return Math.round(m / 1440) + ' ngày trước';
  }

  async function openRecent(key) {
    $('#recent-menu').hidden = true;
    var rec = (await Recent.list()).find(function (r) { return r.key === key; });
    if (!rec) return;
    try {
      for (var k = 0; k < rec.handles.length; k++) {
        var h = rec.handles[k];
        var state = await h.queryPermission({ mode: 'read' });
        if (state !== 'granted') state = await h.requestPermission({ mode: 'read' });
        if (state !== 'granted') {
          toast('Chưa được cấp quyền đọc thư mục ' + h.name, true);
          return;
        }
      }
    } catch (e) {
      toast('Không mở lại được (thư mục đã bị xóa hoặc đổi tên?): ' + e.message, true);
      return;
    }
    $('#tail').checked = false;
    setSources(rec.handles.map(function (h) { return { kind: 'dir', handle: h }; }));
    Recent.add(rec.handles);
    await loadSource();
  }

  async function openDir() {
    if (!window.showDirectoryPicker) {
      toast('Trình duyệt này không chọn được thư mục. Hãy dùng Edge/Chrome, hoặc kéo thả thư mục vào trang.', true);
      return;
    }
    var handle;
    try {
      handle = await window.showDirectoryPicker({ id: 'log-lens', mode: 'read' });
    } catch (e) {
      return; // cancelled
    }
    setSources([{ kind: 'dir', handle: handle }]);
    Recent.add([handle]);
    await loadSource();
  }

  // ---- log sources (#9): one or more directories / file sets, merged by time

  var SRC_COLORS = ['#4c8dff', '#e3a33b', '#3fb950', '#c58cff', '#ff7b72', '#39c5cf'];
  function srcColor(k) { return SRC_COLORS[k % SRC_COLORS.length]; }

  function sourceLabel(src) {
    if (src.label) return src.label;
    if (src.kind === 'dir') return src.handle.name;
    if (src.kind === 'url') return decodeURIComponent(src.base.replace(/\/+$/, '').split('/').pop() || src.base);
    var files = src.kind === 'handles' ? src.handles : src.files || [];
    return files.length === 1 ? files[0].name : files.length + ' file';
  }

  function setSources(list) {
    S.sources = list;
    S.source = list[0];
    list.forEach(function (src) { src.label = sourceLabel(src); });
    LG.srcOn = list.map(function () { return true; });
  }

  function canTail() {
    return S.sources && S.sources.length && S.sources.every(function (src) { return src.kind === 'dir' || src.kind === 'url'; });
  }

  async function addDir() {
    if (!window.showDirectoryPicker) return toast('Trình duyệt này không chọn được thư mục', true);
    var handle;
    try {
      handle = await window.showDirectoryPicker({ id: 'log-lens-add', mode: 'read' });
    } catch (e) {
      return;
    }
    for (var k = 0; k < S.sources.length; k++) {
      if (S.sources[k].kind === 'dir' && (await S.sources[k].handle.isSameEntry(handle))) return toast('Thư mục này đã được nạp');
    }
    setSources(S.sources.concat([{ kind: 'dir', handle: handle }]));
    if (S.sources.every(function (src) { return src.kind === 'dir'; })) Recent.add(S.sources.map(function (src) { return src.handle; }));
    await loadSource();
  }

  async function filesOfSource(src) {
    if (src.kind === 'dir') return Promise.all((await filesFromDir(src.handle)).map(function (h) { return h.getFile(); }));
    if (src.kind === 'handles') return Promise.all(src.handles.map(function (h) { return h.getFile(); }));
    if (src.kind === 'url') return filesFromUrl(src.base); // tools/log-lens-open.ps1, tests
    return src.files;
  }

  function renderSourceChips() {
    var el = $('#lg-sources');
    var multi = S.summary && S.summary.multiSource;
    el.hidden = !multi;
    if (!multi) return;
    el.innerHTML = S.sources.map(function (src, k) {
      return '<button class="src-chip' + (LG.srcOn[k] === false ? ' off' : '') + '" data-src="' + k + '"><span class="src-dot" style="background:' +
        srcColor(k) + '"></span>' + esc(src.label) + '</button>';
    }).join('');
  }

  /** Reads every file of the current source and hands them to the worker. */
  async function loadSource() {
    if (!S.sources || !S.sources.length) return;
    var gen = (S.loadGen = (S.loadGen || 0) + 1); // a newer load (another folder, Reload) makes this one stale
    S.loading = true; // tailTick waits
    try {
      showProgress('Đọc file…', 1);
      var files = [];
      var srcIdx = [];
      S.known = {};
      for (var k = 0; k < S.sources.length; k++) {
        var list = await filesOfSource(S.sources[k]);
        list.forEach(function (f) {
          files.push(f);
          srcIdx.push(k);
          S.known[k + '/' + f.name] = { size: f.size, lastModified: f.lastModified };
        });
      }
      if (!files.length) throw new Error('Không tìm thấy file log (.log, .gz)');
      // File objects go to the worker as they are: it streams them, so the page never holds the bytes
      var sum = await call('load', { files: files, sources: srcIdx, spans: settings().spansText });
      if (gen !== S.loadGen || sum.cancelled) return;
      hideProgress();
      applySummary(sum, false);
      toast('Đã nạp ' + fmtNum(sum.n) + ' dòng log từ ' + sum.files.length + ' file (' + (sum.timing.parseMs + sum.timing.analyzeMs) + ' ms)');
    } catch (e) {
      if (gen === S.loadGen) fail(e);
    } finally {
      if (gen === S.loadGen) S.loading = false;
    }
  }

  var urlCache = new Map(); // url -> File already downloaded (tools/log-lens-open.ps1 listings)

  async function filesFromUrl(base) {
    if (!/\/$/.test(base)) base += '/';
    var listing = await fetch(base, { cache: 'no-store' });
    if (/json/.test(listing.headers.get('Content-Type') || '')) return filesFromJsonListing(base, await listing.json());
    var html = await listing.text();
    var names = [];
    html.replace(/href="([^"?#]+)"/g, function (m, href) {
      var name = decodeURIComponent(href.split('/').pop());
      if (name && isLogName(name) && names.indexOf(name) < 0) names.push(name);
      return m;
    });
    var out = [];
    for (var k = 0; k < names.length; k++) {
      var resp = await fetch(base + encodeURIComponent(names[k]));
      var blob = await resp.blob();
      out.push(new File([blob], names[k], { lastModified: Date.parse(resp.headers.get('Last-Modified')) || 0 }));
    }
    return out;
  }

  /**
   * Files of a JSON listing [{name, size, mtime}] (tools/log-lens-open.ps1). A file seen before is reused when
   * unchanged, and only its new bytes are downloaded (HTTP Range) when it grew: "Theo dõi" polls every 2 s.
   */
  async function filesFromJsonListing(base, list) {
    var out = [];
    var keep = new Set();
    for (var k = 0; k < list.length; k++) {
      var e = list[k];
      if (!isLogName(e.name)) continue;
      var url = base + encodeURIComponent(e.name);
      keep.add(url);
      var old = urlCache.get(url);
      var file;
      if (old && old.size === e.size && old.lastModified === e.mtime) {
        file = old;
      } else if (old && e.size > old.size) {
        var part = await fetch(url, { headers: { Range: 'bytes=' + old.size + '-' }, cache: 'no-store' });
        file = part.status === 206
          ? new File([old, await part.blob()], e.name, { lastModified: e.mtime })
          : new File([await part.blob()], e.name, { lastModified: e.mtime }); // the server sent everything
      } else {
        var resp = await fetch(url, { cache: 'no-store' });
        if (!resp.ok) throw new Error('Không đọc được ' + e.name + ' (' + resp.status + ')');
        file = new File([await resp.blob()], e.name, { lastModified: e.mtime });
      }
      urlCache.set(url, file);
      out.push(file);
    }
    urlCache.forEach(function (f, url) { if (url.indexOf(base) === 0 && !keep.has(url)) urlCache.delete(url); });
    return out;
  }

  /** "Theo dõi": re-reads the newest file when it grew, or everything when files were added or rotated. */
  async function tailTick() {
    if (!$('#tail').checked || !S.summary || S.tailBusy || S.loading || !canTail()) return;
    S.tailBusy = true;
    var gen = S.loadGen;
    // a load the user started while this tick awaited wins: the tick drops what it has
    function stale() { return gen !== S.loadGen || S.loading; }
    try {
      var files = [];
      for (var s = 0; s < S.sources.length; s++) {
        (await filesOfSource(S.sources[s])).forEach(function (f) { files.push({ key: s + '/' + f.name, src: s, f: f }); });
      }
      if (stale()) return;
      var names = files.map(function (x) { return x.key; }).sort().join('|');
      var known = Object.keys(S.known).sort().join('|');
      if (names !== known) {
        await loadSource();
        return;
      }
      // the worker stores files source by source, oldest first: only the last one can be continued
      var lastFile = S.summary.files[S.summary.files.length - 1];
      var newest = lastFile.source + '/' + lastFile.name;
      var changed = files.filter(function (x) {
        var k = S.known[x.key];
        return k.size !== x.f.size || k.lastModified !== x.f.lastModified;
      });
      if (!changed.length) return;
      if (changed.length > 1 || changed[0].key !== newest) {
        await loadSource();
        return;
      }
      var f = changed[0].f;
      var before = S.known[changed[0].key].size;
      if (f.size <= before) {
        await loadSource(); // truncated or rewritten
        return;
      }
      // only the new bytes go to the worker, which parses and analyzes just those (P4)
      var sum = await call('append', {
        name: f.name, source: changed[0].src, from: before, size: f.size, lastModified: f.lastModified, blob: f.slice(before),
        head: f.slice(Math.max(0, before - 4096), before), // the old bytes must still be there (4 KB: repeated lines are identical, timestamps are not)
      });
      if (stale()) return;
      if (sum.needFull) {
        await loadSource();
        return;
      }
      S.known[changed[0].key] = { size: f.size, lastModified: f.lastModified };
      applySummary(sum, true);
    } catch (e) {
      $('#tail').checked = false;
      fail(e);
    } finally {
      S.tailBusy = false;
    }
  }
  setInterval(tailTick, 2000);

  function setupDrop() {
    var overlay = $('#drop-overlay');
    var depth = 0;
    window.addEventListener('dragenter', function (e) {
      if (!e.dataTransfer || e.dataTransfer.types.indexOf('Files') < 0) return;
      depth++;
      overlay.hidden = false;
    });
    window.addEventListener('dragleave', function () {
      depth = Math.max(0, depth - 1);
      if (!depth) overlay.hidden = true;
    });
    window.addEventListener('dragover', function (e) { e.preventDefault(); });
    window.addEventListener('drop', async function (e) {
      e.preventDefault();
      depth = 0;
      overlay.hidden = true;
      var dt = e.dataTransfer;
      var items = Array.prototype.slice.call(dt.items || []).filter(function (it) { return it.kind === 'file'; });
      // Handles must be requested before the first await, while the drop data is still readable
      var handlePromises = items[0] && items[0].getAsFileSystemHandle
        ? items.map(function (it) { return it.getAsFileSystemHandle(); })
        : null;
      var entries = !handlePromises && items[0] && items[0].webkitGetAsEntry
        ? items.map(function (it) { return it.webkitGetAsEntry(); })
        : null;
      var plain = Array.prototype.slice.call(dt.files || []);
      if (handlePromises) {
        var handles = (await Promise.all(handlePromises)).filter(Boolean);
        var dir = handles.find(function (h) { return h.kind === 'directory'; });
        if (dir) {
          setSources([{ kind: 'dir', handle: dir }]);
          Recent.add([dir]);
        }
        else setSources([{ kind: 'handles', handles: handles.filter(function (h) { return isLogName(h.name); }) }]);
      } else if (entries && entries.some(function (en) { return en && en.isDirectory; })) {
        var files = await filesFromEntries(entries);
        setSources([{ kind: 'files', files: files }]);
      } else {
        setSources([{ kind: 'files', files: plain.filter(function (f) { return isLogName(f.name); }) }]);
      }
      $('#tail').checked = false;
      await loadSource();
    });
  }

  function filesFromEntries(entries) {
    var out = [];
    function walk(en) {
      if (!en) return Promise.resolve();
      if (en.isFile) {
        return new Promise(function (res) {
          en.file(function (f) { if (isLogName(f.name)) out.push(f); res(); }, function () { res(); });
        });
      }
      // readEntries returns at most ~100 entries per call: read until it returns none
      var reader = en.createReader();
      return new Promise(function (res) {
        var all = [];
        (function more() {
          reader.readEntries(function (list) {
            if (!list.length) return Promise.all(all.map(walk)).then(res);
            all = all.concat(list);
            more();
          }, function () { Promise.all(all.map(walk)).then(res); });
        })();
      });
    }
    return Promise.all(entries.map(walk)).then(function () { return out; });
  }

  // ------------------------------------------------------------ dataset & tabs

  function applySummary(sum, incremental) {
    var hadData = !!S.summary;
    S.summary = sum;
    $('#empty').hidden = true;
    $('#btn-reload').disabled = false;
    var size = sum.files.reduce(function (s, f) { return s + f.size; }, 0);
    $('#dataset').innerHTML = '<b>' + sum.files.length + '</b> file · <b>' + fmtNum(sum.n) + '</b> dòng · ' + fmtBytes(size) +
      (sum.n ? ' · ' + fmtShort(sum.minTs) + ' → ' + fmtShort(sum.maxTs) : '');
    $('#dataset').title = sum.files.map(function (f) { return f.name; }).join('\n');
    var errGroups = sum.groups.filter(function (g) { return g.level === 4; }).length;
    var tabBtn = $('#tabs [data-tab="errors"]');
    var badge = $('.badge', tabBtn);
    if (!badge) {
      badge = document.createElement('span');
      badge.className = 'badge';
      tabBtn.insertBefore(badge, $('kbd', tabBtn));
    }
    badge.textContent = errGroups;
    badge.hidden = !errGroups;
    if (!incremental || !hadData) {
      if (!hadData) {
        S.range = S.pendingRange || null;
        S.pendingRange = null;
      }
      renderRange();
    }
    $('#btn-report').disabled = !sum.n;
    $('#btn-add-dir').hidden = !window.showDirectoryPicker;
    if (!incremental) LG.group = null; // group keys belong to the previous logs
    if (!incremental && hadData) {
      // indices and keys below point into the previous logs (the first load keeps what the URL asked for)
      LG.context = null;
      LG.detailI = -1;
      RQ.selR = -1;
      RQ.api = null;
      ER.selKey = null;
      BT.selId = -1;
      BT.job = null;
      ['#lg-detail', '#rq-detail', '#er-detail', '#bt-detail'].forEach(function (sel) { $(sel).hidden = true; });
    }
    if (!LG.srcOn || LG.srcOn.length !== S.sources.length) LG.srcOn = S.sources.map(function () { return true; });
    if (LG.srcOnPending && LG.srcOnPending.length === LG.srcOn.length) LG.srcOn = LG.srcOnPending;
    LG.srcOnPending = null;
    renderSourceChips();
    var hasSpans = sum.spanStats.total + sum.spanStats.steps > 0;
    $('#tabs [data-tab="batch"]').hidden = !hasSpans;
    if (!hasSpans && S.tab === 'batch') S.tab = 'overview';
    if (sum.spanErrors && sum.spanErrors.length) toast('Mẫu job không hợp lệ (bỏ qua): ' + sum.spanErrors.join(' | '), true);
    call('topUsers').then(function (r) {
      $('#rq-users').innerHTML = r.users.map(function (u) { return '<option value="' + esc(u[0]) + '">' + u[1] + ' request</option>'; }).join('');
    }, function () {});
    Object.keys(VIEWS).forEach(function (t) { S.dirty[t] = true; });
    showTab(S.tab, incremental);
  }

  function setTab(tab) {
    showTab(tab);
    syncHash();
  }

  // ---- filters in the URL (#7): the hash holds the current tab's filters, so a link or bookmark reopens them

  function ensureOption(sel, value) {
    if (!value) return;
    var has = Array.prototype.some.call(sel.options, function (o) { return o.value === value; });
    if (!has) {
      var o = document.createElement('option');
      o.value = o.textContent = value;
      sel.appendChild(o);
    }
  }

  function captureState(tab) {
    var st = {};
    switch (tab) {
      case 'logs':
        st.lv = LG.levels.map(function (b) { return b ? '1' : '0'; }).join('');
        if (st.lv === '01111') st.lv = '';
        st.q = $('#lg-text').value.trim();
        st.rx = LG.regex ? '1' : '';
        st.cls = $('#lg-cls').value.trim();
        st.th = $('#lg-thread').value.trim();
        st.req = $('#lg-req').value.trim();
        st.noise = $('#lg-noise').checked ? '' : '0';
        st.only = $('#lg-onlyreq').checked ? '1' : '';
        st.src = LG.srcOn && LG.srcOn.some(function (b) { return b === false; })
          ? LG.srcOn.map(function (b) { return b === false ? '0' : '1'; }).join('') : '';
        break;
      case 'requests':
        st.q = $('#rq-text').value.trim();
        st.m = $('#rq-method').value;
        st.st = $('#rq-status').value;
        st.p = $('#rq-path').value.trim();
        st.u = $('#rq-user').value.trim();
        st.d = $('#rq-dur').value;
        st.api = RQ.api || '';
        break;
      case 'errors':
        st.lv = ER.level === '4' ? '' : ER.level === '' ? 'all' : ER.level;
        st.q = $('#er-text').value.trim();
        st.since = ER.since === null ? 'none' : ER.since === undefined ? '' : String(ER.since);
        st.new = ER.onlyNew ? '1' : '';
        break;
      case 'apis':
        st.q = $('#ap-text').value.trim();
        st.bad = $('#ap-bad').checked ? '1' : '';
        break;
      case 'batch':
        if (typeof captureBatchState === 'function') captureBatchState(st);
        break;
    }
    if (S.range) {
      st.from = String(Math.round(S.range.from));
      st.to = String(Math.round(S.range.to));
    }
    return st;
  }

  function applyState(tab, st) {
    switch (tab) {
      case 'logs':
        LG.levels = (st.lv && /^[01]{5}$/.test(st.lv) ? st.lv : '01111').split('').map(function (c) { return c === '1'; });
        $('#lg-text').value = st.q || '';
        LG.regex = st.rx === '1';
        $('#lg-regex').classList.toggle('on', LG.regex);
        $('#lg-cls').value = st.cls || '';
        $('#lg-thread').value = st.th || '';
        $('#lg-req').value = st.req || '';
        $('#lg-noise').checked = st.noise !== '0';
        $('#lg-onlyreq').checked = st.only === '1';
        LG.group = null; // not part of the URL
        var srcOn = st.src && /^[01]+$/.test(st.src) ? st.src.split('').map(function (c) { return c === '1'; }) : null;
        if (S.summary && S.sources) {
          LG.srcOn = srcOn && srcOn.length === S.sources.length ? srcOn : S.sources.map(function () { return true; });
          renderSourceChips();
        } else {
          LG.srcOnPending = srcOn;
        }
        LG.context = null;
        break;
      case 'requests':
        $('#rq-text').value = st.q || '';
        ensureOption($('#rq-method'), st.m);
        $('#rq-method').value = st.m || '';
        $('#rq-status').value = st.st || '';
        $('#rq-path').value = st.p || '';
        $('#rq-user').value = st.u || '';
        $('#rq-dur').value = st.d || '';
        RQ.api = st.api || null;
        break;
      case 'errors':
        ER.level = st.lv === 'all' ? '' : st.lv || '4';
        syncSeg();
        $('#er-text').value = st.q || '';
        ER.since = st.since === 'none' ? null : st.since ? +st.since : undefined;
        ER.onlyNew = st.new === '1';
        $('#er-new').checked = ER.onlyNew;
        break;
      case 'apis':
        $('#ap-text').value = st.q || '';
        $('#ap-bad').checked = st.bad === '1';
        break;
      case 'batch':
        if (typeof applyBatchState === 'function') applyBatchState(st);
        break;
    }
    var rf = +st.from, rt = +st.to;
    var range = st.from && st.to && isFinite(rf) && isFinite(rt) ? { from: Math.min(rf, rt), to: Math.max(rf, rt) } : null;
    if (S.summary) {
      S.range = range;
      renderRange();
    } else {
      S.pendingRange = range;
    }
    Object.keys(VIEWS).forEach(function (t) { S.dirty[t] = true; });
  }

  var syncHash = debounce(function () {
    if (!S.summary) return;
    var h = '#' + SH.encodeState(S.tab, captureState(S.tab));
    if (location.hash !== h) history.replaceState(null, '', h);
  }, 200);

  function onHashChange() {
    var d = SH.decodeState(location.hash);
    if (!VIEWS[d.tab]) d.tab = 'overview';
    if (d.state) applyState(d.tab, d.state);
    showTab(d.tab);
  }

  // ---- saved filters: name -> hash, in localStorage

  function savedFilters() {
    try {
      return JSON.parse(localStorage.getItem('ll.saved') || '[]');
    } catch (e) {
      return [];
    }
  }
  var TAB_NAMES = { overview: 'Tổng quan', logs: 'Logs', requests: 'Requests', errors: 'Lỗi', apis: 'API', batch: 'Batch' };
  function renderSaved() {
    var list = savedFilters();
    $('#saved-list').innerHTML = list.length ? list.map(function (f, k) {
      var tab = SH.decodeState(f.hash).tab;
      return '<div class="recent-item saved-item" data-saved="' + k + '" title="' + esc(f.hash) + '"><span class="mono">' + esc(f.name) +
        '</span><span class="tab">' + esc(TAB_NAMES[tab] || tab) + '</span><button class="btn link" data-saved-del="' + k + '" title="Xóa">×</button></div>';
    }).join('') : '<div class="recent-empty c-faint">Chưa có bộ lọc nào</div>';
  }
  function saveCurrentFilter() {
    var name = $('#saved-name').value.trim();
    if (!name) {
      $('#saved-name').focus();
      return;
    }
    var list = savedFilters().filter(function (f) { return f.name !== name; });
    list.unshift({ name: name, hash: '#' + SH.encodeState(S.tab, captureState(S.tab)), at: Date.now() });
    localStorage.setItem('ll.saved', JSON.stringify(list.slice(0, 50)));
    $('#saved-name').value = '';
    renderSaved();
    toast('Đã lưu bộ lọc "' + name + '"');
  }
  function openSaved(k) {
    var f = savedFilters()[k];
    if (!f) return;
    $('#saved-menu').hidden = true;
    if (location.hash === f.hash) onHashChange();
    else location.hash = f.hash;
  }

  function showTab(tab, incremental) {
    if (!VIEWS[tab]) tab = 'overview';
    if (tab === 'batch' && S.summary && $('#tabs [data-tab="batch"]').hidden) tab = 'overview'; // no spans in these logs
    S.tab = tab;
    $$('#tabs button').forEach(function (b) { b.classList.toggle('active', b.dataset.tab === tab); });
    if (!S.summary) return;
    $$('.view').forEach(function (v) { v.hidden = v.id !== 'view-' + tab; });
    if (S.dirty[tab]) {
      S.dirty[tab] = false;
      VIEWS[tab].refresh(incremental);
    }
  }

  function setRange(from, to) {
    S.range = from == null ? null : { from: Math.min(from, to), to: Math.max(from, to) };
    renderRange();
    Object.keys(VIEWS).forEach(function (t) { S.dirty[t] = true; });
    showTab(S.tab);
    syncHash();
  }

  function renderRange() {
    var chip = $('#range-chip');
    if (!S.range) {
      chip.hidden = true;
      return;
    }
    chip.hidden = false;
    chip.innerHTML = '⏱ ' + fmtTs(S.range.from, false) + ' → ' + fmtTs(S.range.to, false) +
      ' <button title="Bỏ chọn khoảng thời gian">×</button>';
    $('button', chip).onclick = function () { setRange(null); };
  }

  function rangeArgs() {
    return S.range ? { from: S.range.from, to: S.range.to } : {};
  }

  function lifecycleMarkers() {
    return (S.summary.lifecycle || []).map(function (e) { return { ts: e.ts, type: e.type }; });
  }

  // ------------------------------------------------------------ overview

  var Overview = {
    refresh: function () {
      var sum = S.summary;
      var rs = sum.reqStats;
      var life = sum.lifecycle;
      var restarts = life.filter(function (e) { return e.type === 'restart'; }).length;
      var failed = life.filter(function (e) { return e.type === 'failed'; }).length;
      var errGroups = sum.groups.filter(function (g) { return g.level === 4; });
      var warnGroups = sum.groups.filter(function (g) { return g.level === 3; });
      var days = sum.n ? Math.max(1, Math.round((sum.maxTs - sum.minTs) / DAY)) : 0;
      var kpi = function (label, value, sub, cls, action) {
        return '<div class="kpi ' + (cls || '') + (action ? ' click' : '') + '"' + (action ? ' data-action="' + action + '"' : '') +
          '><div class="label">' + label + '</div><div class="value">' + value + '</div><div class="sub">' + (sub || '&nbsp;') + '</div></div>';
      };
      $('#kpis').innerHTML =
        kpi('Dòng log', fmtNum(sum.n), sum.files.length + ' file · ~' + days + ' ngày', '', 'logs') +
        kpi('ERROR', fmtNum(sum.levelCounts[4]), errGroups.length + ' nhóm lỗi', sum.levelCounts[4] ? 'err' : 'ok', 'errors') +
        kpi('WARN', fmtNum(sum.levelCounts[3]), warnGroups.length + ' nhóm cảnh báo', sum.levelCounts[3] ? 'warn' : '', 'warns') +
        kpi('Requests', fmtNum(rs.total), fmtNum(rs.withErr) + ' có dòng ERROR', '', 'requests') +
        kpi('4xx', fmtNum(rs.s4), 'lỗi phía client', rs.s4 ? 'warn' : 'ok', 'r4xx') +
        kpi('5xx', fmtNum(rs.s5), fmtNum(rs.noResp) + ' không có response', rs.s5 ? 'err' : 'ok', 'r5xx') +
        kpi('Chậm ≥ 3s', fmtNum(rs.slow), 'request', rs.slow ? 'warn' : 'ok', 'slow') +
        kpi('Restart', fmtNum(restarts), failed + ' lần khởi động lỗi', failed ? 'err' : '', null);

      var drawMain = function (hist) {
        drawHist($('#ov-hist'), hist, {
          markers: lifecycleMarkers(),
          onBrush: function (a, b) { setRange(a, b); },
        });
      };
      if (S.range) call('histogram', { from: S.range.from, to: S.range.to, buckets: 240 }).then(drawMain, fail);
      else drawMain(sum.hist);

      // Lifecycle
      var lifeHtml = life.length ? life.slice().reverse().map(function (e) {
        var title, sub;
        if (e.type === 'failed') {
          title = 'Khởi động lỗi';
          sub = e.cause;
        } else if (e.type === 'restart') {
          title = 'Restart (PID ' + e.prevPid + ' → ' + e.pid + ')';
          sub = 'Tiến trình mới bắt đầu ghi log';
        } else {
          title = 'Khởi động xong sau ' + e.seconds + ' s';
          sub = e.app + ' · PID ' + e.pid;
          if (e.bootTs != null && e.newErrors + e.newWarns) {
            return '<div class="li" data-entry="' + e.i + '"><span class="ev ' + e.type + '"></span><div><div class="t">' + esc(title) +
              ' <a class="newlink" data-since="' + e.bootTs + '" title="Nhóm lỗi/cảnh báo xuất hiện lần đầu sau lần khởi động này (trước lần kế tiếp)">' +
              (e.newErrors ? '+' + e.newErrors + ' lỗi mới' : '') + (e.newErrors && e.newWarns ? ', ' : '') +
              (e.newWarns ? '+' + e.newWarns + ' cảnh báo mới' : '') + '</a></div><div class="s" title="' + esc(sub) + '">' + esc(sub) +
              '</div></div><div class="n mono">' + fmtShort(e.ts) + '</div></div>';
          }
        }
        return '<div class="li" data-entry="' + e.i + '"><span class="ev ' + e.type + '"></span><div><div class="t">' + esc(title) +
          '</div><div class="s" title="' + esc(sub) + '">' + esc(sub) + '</div></div><div class="n mono">' + fmtShort(e.ts) + '</div></div>';
      }).join('') : '<div class="empty-note">Không có restart nào trong khoảng log này</div>';
      $('#ov-life').innerHTML = lifeHtml;

      // Top problems
      var top = sum.groups.slice().sort(function (a, b) { return b.level - a.level || b.count - a.count; }).slice(0, 10);
      $('#ov-errors').innerHTML = top.length ? top.map(function (g) {
        return '<div class="li" data-group="' + esc(g.key) + '"><span class="lv lv' + g.level + '">' + LEVELS[g.level] + '</span><div><div class="t" title="' +
          esc(g.title) + '">' + esc(g.title) + '</div><div class="s">' + esc(g.cls) + (g.root ? ' · ' + esc(g.root) : '') +
          '</div></div><div class="n">' + fmtNum(g.count) + ' lần</div></div>';
      }).join('') : '<div class="empty-note">Không có lỗi hay cảnh báo nào 🎉</div>';

      // Slowest endpoints
      var slow = sum.apis.filter(function (a) { return a.p95 != null; }).sort(function (a, b) { return b.p95 - a.p95; }).slice(0, 10);
      $('#ov-slow').innerHTML = slow.length ? slow.map(function (a) {
        return '<div class="li" data-api="' + esc(a.key) + '"><span class="method">' + esc(a.method) + '</span><div><div class="t mono" title="' + esc(a.path) +
          '">' + esc(a.path) + '</div><div class="s">' + fmtNum(a.count) + ' lần gọi · p50 ' + fmtDur(a.p50) + ' · max ' + fmtDur(a.max) +
          '</div></div><div class="n"><b>' + fmtDur(a.p95) + '</b></div></div>';
      }).join('') : '<div class="empty-note">Không có request nào</div>';

      // Noisiest classes
      var maxC = sum.topClasses.length ? sum.topClasses[0].count : 1;
      $('#ov-i18n').innerHTML = sum.missing.length ? sum.missing.map(function (m) {
        return '<div class="li" data-open="i18n"><span class="ev failed"></span><div><div class="t mono">' + esc(m.key) + '</div><div class="s" title="' +
          esc(m.codes.map(function (c) { return c[0] + ' ×' + c[1]; }).join(', ')) + '">' +
          esc(m.codes.map(function (c) { return c[0]; }).join(', ') || 'không rõ mã lỗi') + '</div></div><div class="n">' + fmtNum(m.count) + '</div></div>';
      }).join('') : '<div class="empty-note">Không có dòng "Can not found message with code"</div>';

      $('#ov-classes').innerHTML = sum.topClasses.slice(0, 12).map(function (c) {
        var pct = (c.count / Math.max(1, sum.n)) * 100;
        return '<div class="bar-row"><div class="t" title="' + esc(c.cls) + '">' + esc(c.cls || '(không có class)') + '</div><div class="meter"><i style="width:' +
          ((c.count / maxC) * 100).toFixed(1) + '%"></i></div><div class="num c-muted">' + pct.toFixed(1) + '%</div>' +
          '<button class="btn tiny" data-noise="' + esc(c.cls) + '" title="Thêm class này vào quy tắc nhiễu">+ nhiễu</button></div>';
      }).join('');

      // Files
      var multi = sum.multiSource;
      $('#ov-files').innerHTML = '<table class="files"><tr>' + (multi ? '<th>Nguồn</th>' : '') + '<th>File</th><th class="num">Dung lượng</th><th class="num">Giải nén</th><th class="num">Dòng</th><th class="num">Entry</th><th>Từ</th><th>Đến</th></tr>' +
        sum.files.map(function (f) {
          return '<tr>' + (multi ? '<td><span class="src-dot" style="background:' + srcColor(f.source) + '"></span>' +
            esc(S.sources[f.source] ? S.sources[f.source].label : f.source) + '</td>' : '') +
            '<td class="mono">' + esc(f.name) + '</td><td class="num">' + fmtBytes(f.size) + '</td><td class="num">' + (f.gz ? fmtBytes(f.bytes) : '–') +
            '</td><td class="num">' + fmtNum(f.lines) + '</td><td class="num">' + fmtNum(f.entries) + '</td><td class="mono">' + (f.first ? fmtTs(f.first, false) : '–') +
            '</td><td class="mono">' + (f.last ? fmtTs(f.last, false) : '–') + '</td></tr>';
        }).join('') + '</table>';
      $('#ov-timing').textContent = 'Đọc ' + sum.timing.parseMs + ' ms · phân tích ' + sum.timing.analyzeMs + ' ms';
    },
  };

  // ------------------------------------------------------------ logs tab

  var LG = {
    qid: null,
    total: 0,
    levels: JSON.parse(localStorage.getItem('ll.levels') || 'null') || [false, true, true, true, true],
    regex: false,
    context: null, // { i } while showing the lines around an entry
    detailI: -1,
    re: null,
  };

  var settingsCache = null;
  /** Editor, source roots and span patterns, read from localStorage once (reset when the dialog saves). */
  function settings() {
    if (!settingsCache) {
      settingsCache = {
        editor: localStorage.getItem('ll.editor') || 'idea',
        rootsText: localStorage.getItem('ll.roots') || SH.DEFAULT_SOURCE_ROOTS,
        spansText: localStorage.getItem('ll.spans') || SH.DEFAULT_SPANS,
      };
      settingsCache.roots = SH.parseSourceRoots(settingsCache.rootsText);
    }
    return settingsCache;
  }

  function noiseRules() {
    var v = localStorage.getItem('ll.noise');
    return v == null ? DEFAULT_NOISE : v;
  }

  function logFilter() {
    var f = {
      levels: LG.levels,
      text: $('#lg-text').value.trim(),
      regex: LG.regex,
      cls: $('#lg-cls').value.trim(),
      thread: $('#lg-thread').value.trim(),
      reqId: $('#lg-req').value.trim(),
      noise: $('#lg-noise').checked,
      rules: noiseRules(),
      onlyReq: $('#lg-onlyreq').checked,
      group: LG.group ? LG.group.key : null,
    };
    if (S.summary && S.summary.multiSource) f.sources = LG.srcOn.map(function (b) { return b !== false; });
    if (S.range) {
      f.from = S.range.from;
      f.to = S.range.to;
    }
    return f;
  }

  function searchRegex(text, isRegex) {
    if (!text) return null;
    try {
      return new RegExp(isRegex ? text : text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), isRegex ? 'gim' : 'gi'); // the worker searches with "m" too
    } catch (e) {
      return null;
    }
  }

  var logTable = new VTable($('#lg-table'), {
    columns: [
      {
        label: 'Thời gian', width: '178px', cls: 'mono c-muted', render: function (r) {
          return (S.summary && S.summary.multiSource ? '<span class="src-dot" style="background:' + srcColor(r.src) + '" title="' +
            esc(S.sources[r.src] ? S.sources[r.src].label : '') + '"></span>' : '') + fmtTs(r.ts);
        },
      },
      { label: 'Level', width: '56px', render: function (r) { return '<span class="lv lv' + r.lv + '">' + LEVELS[r.lv] + '</span>'; } },
      { label: 'Thread', width: '150px', cls: 'mono c-muted', render: function (r) { return '<span title="' + esc(r.th) + '">' + esc(r.th) + '</span>'; } },
      { label: 'Class', width: '240px', cls: 'mono', render: function (r) { return '<span title="' + esc(r.cls) + '">' + esc(r.cls) + '</span>'; } },
      {
        label: 'Message', width: 'minmax(320px, 1fr)', cls: 'mono', render: function (r) {
          return (r.kind ? '<span class="reqlink">' : '') + highlight(r.msg, LG.re) + (r.kind ? '</span>' : '') +
            (r.multi && !r.kind ? '<span class="multi">⋯</span>' : '');
        },
      },
    ],
    rowClass: function (r) { return r.lv >= 3 ? 'lv' + r.lv : ''; },
    fetch: function (from, to) {
      return call('rows', { qid: LG.qid, from: from, to: to }).then(function (res) {
        if (res.stale) {
          runLogs(true);
          return [];
        }
        return res.rows;
      });
    },
    onSelect: function (pos, row) { showEntry(row.i); },
    empty: 'Không có dòng nào khớp bộ lọc',
  });

  function renderLevelChips(counts) {
    var colors = ['--trace', '--debug', '--info', '--warn', '--err'];
    $('#lg-levels').innerHTML = LEVELS.map(function (l, k) {
      var c = counts && LG.levels[k] ? '<i>' + shortNum(counts[k]) + '</i>' : '';
      return '<button class="lvchip' + (LG.levels[k] ? ' on' : '') + '" data-lv="' + k + '" style="--c:var(' + colors[k] + ')">' + l + c + '</button>';
    }).join('');
  }

  async function runLogs(keepScroll) {
    if (!S.summary) return;
    var follow = keepScroll && logTable.atBottom();
    var keepI = keepScroll && LG.detailI >= 0 ? LG.detailI : -1;
    var vtop = logTable.vtop();
    try {
      var res;
      if (LG.context) {
        res = await callLatest('logs', 'context', { i: LG.context.i, before: 50, after: 50 });
      } else {
        var f = logFilter();
        LG.re = searchRegex(f.text, f.regex);
        res = await callLatest('logs', 'query', { filter: f });
      }
      if (!res) return; // a newer filter replaced this one
      LG.qid = res.qid;
      LG.total = res.total;
      renderGroupChip();
      logTable.setCount(res.total, true);
      $('#lg-count').textContent = fmtNum(res.total) + ' / ' + fmtNum(S.summary.n) + ' dòng';
      renderLevelChips(res.levelCounts);
      $('#lg-hist').hidden = !!LG.context;
      if (!LG.context) {
        drawHist($('#lg-hist'), res.hist, {
          compact: true,
          markers: lifecycleMarkers(),
          onBrush: function (a, b) { setRange(a, b); },
          onClick: function (ts) {
            call('positionAt', { qid: LG.qid, ts: ts }).then(function (p) { if (p.pos >= 0) logTable.select(p.pos, true); }, fail);
          },
        });
      }
      if (LG.context) {
        logTable.select(res.pos, true);
      } else if (follow) {
        logTable.scrollToBottom();
      } else if (keepI >= 0) {
        var qidNow = LG.qid;
        var p = await call('position', { qid: qidNow, i: keepI });
        if (qidNow !== LG.qid) return; // another query replaced this list meanwhile
        logTable.setVTop(vtop);
        // highlight only: no scroll back to the row, no reload of the detail panel on every append
        if (p.exact) logTable.mark(p.pos);
      } else if (!keepScroll) {
        logTable.body.scrollTop = 0;
        closeEntry();
      } else {
        logTable.setVTop(vtop);
      }
      syncHash();
    } catch (e) {
      fail(e);
    }
  }
  var runLogsDebounced = debounce(function () { runLogs(false); }, 250);

  function renderGroupChip() {
    var chip = $('#lg-group');
    chip.hidden = !LG.group;
    if (!LG.group) return;
    chip.innerHTML = 'Nhóm ' + LEVELS[LG.group.level] + ': <span class="mono">' + esc(LG.group.title.slice(0, 60)) +
      '</span> <button title="Bỏ lọc theo nhóm lỗi">×</button>';
    chip.title = LG.group.title;
    $('button', chip).onclick = function () {
      LG.group = null;
      LG.context = null;
      renderBanner();
      runLogs(false);
    };
  }

  function renderBanner() {
    var b = $('#lg-banner');
    if (!LG.context) {
      b.hidden = true;
      return;
    }
    b.hidden = false;
    b.innerHTML = 'Đang xem ±50 dòng quanh dòng đã chọn (bỏ qua mọi bộ lọc) <button class="btn tiny">Thoát ngữ cảnh (Esc)</button>';
    $('button', b).onclick = exitContext;
  }

  function enterContext(i) {
    LG.context = { i: i };
    renderBanner();
    runLogs(false);
  }

  async function exitContext() {
    if (!LG.context) return;
    var i = LG.detailI >= 0 ? LG.detailI : LG.context.i;
    LG.context = null;
    renderBanner();
    await runLogs(false);
    var p = await call('position', { qid: LG.qid, i: i });
    if (p.pos >= 0) logTable.select(p.pos, true);
  }

  async function showEntry(i) {
    LG.detailI = i;
    var d = await call('entry', { i: i }).catch(fail);
    if (!d || LG.detailI !== i) return;
    var el = $('#lg-detail');
    el.hidden = false;
    el.innerHTML =
      '<div class="d-head"><span class="lv lv' + d.lv + '">' + LEVELS[d.lv] + '</span><span class="title mono">' + esc(d.cls) + '</span>' +
      '<button class="btn tiny" data-act="ctx" title="c">Ngữ cảnh ±50</button>' +
      (d.req ? '<button class="btn tiny" data-act="req">Mở request ' + esc(d.req.method + ' ' + d.req.path) + '</button>' : '') +
      '<button class="btn tiny" data-act="thread">Lọc thread này</button>' +
      (hasJson(d.text) ? beautifyButton() : '') +
      '<button class="btn tiny" data-act="copy">Copy</button>' +
      '<button class="btn tiny" data-act="close" title="Esc">✕</button></div>' +
      '<div class="d-body"><div class="meta"><span>Thời gian <b class="mono">' + fmtTs(d.ts) + '</b></span><span>Thread <b class="mono">' + esc(d.th) +
      '</b></span><span>PID <b>' + d.pid + '</b></span><span>File <b class="mono">' + esc(d.file) + ':' + d.line + '</b></span>' +
      (d.req ? '<span>Request <b class="mono">' + esc(d.req.id) + '</b></span>' : '') + '</div>' +
      '<pre class="code">' + renderLogText(d.text, LG.re) + (d.truncated ? '\n… (đã cắt bớt)' : '') + '</pre></div>';
    el.onclick = function (e) {
      var act = e.target.closest('[data-act]');
      if (!act) return;
      switch (act.dataset.act) {
        case 'ctx': enterContext(i); break;
        case 'req': openRequest(d.req.r); break;
        case 'thread':
          $('#lg-thread').value = '/^' + d.th.replace(/[.*+?^${}()|[\]\\\/]/g, '\\$&') + '$/'; // exact: not exec-1 matching exec-10
          LG.context = null;
          renderBanner();
          runLogs(false);
          break;
        case 'copy': copy(d.text); break;
        case 'beautify': toggleBeautify(); break;
        case 'close': closeEntry(); break;
      }
    };
  }

  function closeEntry() {
    LG.detailI = -1;
    $('#lg-detail').hidden = true;
  }

  /** Shows entry i in the Logs tab: in the current result when it is there, else with its context. */
  async function goToEntry(i) {
    // run the pending Logs refresh here and wait for it: the old result's positions mean nothing in the new one
    var refresh = S.dirty.logs || !LG.qid;
    S.dirty.logs = false;
    setTab('logs');
    if (refresh) {
      renderBanner();
      await runLogs(false);
    }
    var p = await call('position', { qid: LG.qid, i: i }).catch(fail);
    if (p && p.exact) logTable.select(p.pos, true);
    else enterContext(i);
  }

  async function nextProblem(dir, minLevel) {
    if (!LG.qid) return;
    var pos = logTable.sel >= 0 ? logTable.sel : dir > 0 ? Math.floor(logTable.vtop() / ROW_H) - 1 : LG.total;
    var r = await call('nextLevel', { qid: LG.qid, pos: pos, dir: dir, minLevel: minLevel }).catch(fail);
    if (r && r.pos >= 0) logTable.select(r.pos, true);
    else toast(dir > 0 ? 'Không còn dòng nào phía sau' : 'Không còn dòng nào phía trước');
  }

  var Logs = {
    refresh: function (incremental) {
      renderBanner();
      runLogs(!!incremental);
    },
  };

  // ------------------------------------------------------------ requests tab

  var RQ = { api: null, rows: [], re: null, selR: -1 };

  var reqTable = new VTable($('#rq-table'), {
    columns: [
      { label: 'Thời gian', width: '160px', cls: 'mono c-muted', render: function (r) { return fmtTs(r.tReq).slice(0, 19); }, sort: function (r) { return r.tReq; } },
      { label: 'Method', width: '64px', render: function (r) { return '<span class="method">' + esc(r.method || '–') + '</span>'; }, sort: function (r) { return r.method; } },
      { label: 'Path', width: 'minmax(220px, 1fr)', cls: 'mono', render: function (r) { return '<span title="' + esc(r.path) + '">' + highlight(r.path || '(không rõ)', RQ.re) + '</span>'; }, sort: function (r) { return r.path; } },
      { label: 'Status', width: '64px', render: function (r) { return '<span class="' + statusClass(r.status) + '">' + (r.hasResp ? r.status || '?' : '–') + '</span>'; }, sort: function (r) { return r.status; }, desc: true },
      { label: 'Xử lý', width: '84px', num: true, cls: 'mono', render: function (r) { return fmtDur(r.dur); }, sort: function (r) { return r.dur; }, desc: true },
      { label: 'User', width: '70px', cls: 'mono c-muted', render: function (r) { return esc(r.user); }, sort: function (r) { return +r.user || 0; } },
      { label: 'ERR', width: '48px', num: true, title: 'Số dòng ERROR của request', render: function (r) { return r.nErr ? '<span class="lv4 lv">' + r.nErr + '</span>' : ''; }, sort: function (r) { return r.nErr; }, desc: true },
      { label: 'Dòng', width: '52px', num: true, cls: 'c-muted', render: function (r) { return r.nLines; }, sort: function (r) { return r.nLines; }, desc: true },
      { label: 'REQUEST-ID', width: '96px', cls: 'mono c-faint', render: function (r) { return '<span title="' + esc(r.id) + '">' + esc(r.id.slice(0, 8)) + '</span>'; }, sort: function (r) { return r.id; } },
    ],
    sortCol: 0,
    rowClass: function (r) { return r.status >= 500 || r.nErr ? 'lv4' : r.status >= 400 || !r.hasResp ? 'lv3' : ''; },
    onSelect: function (pos, row) { showRequest(row.r); },
    empty: 'Không có request nào khớp bộ lọc',
  });

  function reqFilter() {
    var f = {
      text: $('#rq-text').value.trim(),
      method: $('#rq-method').value,
      status: $('#rq-status').value,
      path: $('#rq-path').value.trim(),
      user: $('#rq-user').value.trim(),
      minDur: $('#rq-dur').value,
      api: RQ.api,
    };
    return Object.assign(f, rangeArgs());
  }

  async function runRequests(keepScroll) {
    if (!S.summary) return;
    try {
      var f = reqFilter();
      RQ.re = searchRegex(f.path || f.text, false);
      var res = await callLatest('requests', 'reqQuery', { filter: f });
      if (!res) return;
      var sel = $('#rq-method');
      var cur = sel.value;
      sel.innerHTML = '<option value="">Mọi method</option>' + res.methods.map(function (m) { return '<option>' + esc(m) + '</option>'; }).join('');
      sel.value = cur;
      RQ.rows = res.rows;
      reqTable.setRows(res.rows, keepScroll);
      $('#rq-count').textContent = fmtNum(res.rows.length) + ' / ' + fmtNum(S.summary.requests) + ' request';
      var chip = $('#rq-api');
      chip.hidden = !RQ.api;
      if (RQ.api) {
        chip.innerHTML = 'API: <span class="mono">' + esc(RQ.api) + '</span> <button title="Bỏ lọc API">×</button>';
        $('button', chip).onclick = function () { RQ.api = null; runRequests(false); };
      }
      if (RQ.selR >= 0) {
        var pos = reqTable.rows.findIndex(function (r) { return r.r === RQ.selR; });
        if (pos >= 0) {
          reqTable.sel = pos;
          reqTable.ensureVisible(pos, !keepScroll);
          reqTable.render();
        }
      }
      renderUserCard(f.user);
      syncHash();
    } catch (e) {
      fail(e);
    }
  }
  var runRequestsDebounced = debounce(function () { runRequests(false); }, 250);

  /** Summary and timeline of one user's requests (#2), shown above the table when the User ID filter is set. */
  async function renderUserCard(user) {
    var card = $('#rq-user-card');
    if (!user) {
      card.hidden = true;
      return;
    }
    var u = await call('userSummary', Object.assign({ user: user }, rangeArgs())).catch(fail);
    if (!u || $('#rq-user').value.trim() !== user) return;
    card.hidden = false;
    if (!u.count) {
      card.innerHTML = '<div class="u-head">User <b>' + esc(user) + '</b> không có request nào' + (S.range ? ' trong khoảng đang chọn' : '') + '</div>';
      return;
    }
    card.innerHTML =
      '<div class="u-head"><span>User <b class="mono">' + esc(u.user) + '</b></span><span><b>' + fmtNum(u.count) + '</b> request · ' + u.nApis + ' API</span>' +
      '<span class="mono">' + fmtTs(u.first, false) + ' → ' + fmtTs(u.last, false) + '</span>' +
      '<span class="' + (u.s4 ? 'c-warn' : '') + '">4xx <b>' + u.s4 + '</b></span><span class="' + (u.s5 ? 'c-err' : '') + '">5xx <b>' + u.s5 + '</b></span>' +
      '<span>có ERROR <b>' + u.err + '</b></span><span>không response <b>' + u.noResp + '</b></span><span>chậm ≥ 3s <b>' + u.slow + '</b></span></div>' +
      '<div class="u-hist"></div>' +
      '<div class="u-apis">' + u.apis.map(function (a) {
        return '<span class="u-api' + (a.bad ? ' bad' : '') + '" data-api="' + esc(a.api) + '" title="' + a.bad + ' request lỗi/4xx. Bấm để lọc">' + esc(a.api) + ' · ' + a.count + '</span>';
      }).join('') + '</div>';
    drawHist($('.u-hist', card), u.hist, {
      compact: true,
      markers: lifecycleMarkers(),
      onBrush: function (a, b) { setRange(a, b); },
    });
    card.onclick = function (e) {
      var a = e.target.closest('[data-api]');
      if (!a) return;
      RQ.api = a.dataset.api;
      runRequests(false);
    };
  }

  /** Every Logs filter off (levels, text, class, thread, request, regex, noise, only-request, sources, group, context). */
  function clearLogFilters() {
    ['#lg-text', '#lg-cls', '#lg-thread', '#lg-req'].forEach(function (id) { $(id).value = ''; });
    LG.regex = false;
    $('#lg-regex').classList.remove('on');
    LG.levels = [true, true, true, true, true];
    $('#lg-noise').checked = false; // the noise rules may hide ERROR lines of noisy classes
    $('#lg-onlyreq').checked = false;
    if (LG.srcOn) LG.srcOn = LG.srcOn.map(function () { return true; });
    if (S.summary && S.summary.multiSource) renderSourceChips();
    LG.group = null;
    LG.context = null;
  }

  function showUser(user) {
    if (!user) return;
    clearRequestFilters();
    $('#rq-user').value = user;
    S.dirty.requests = true;
    if (S.tab === 'requests') runRequests(false);
    else setTab('requests');
  }






  async function showRequest(r) {
    RQ.selR = r;
    var d = await call('reqDetail', { r: r }).catch(fail);
    if (!d || RQ.selR !== r) return;
    var q = d.req;
    var el = $('#rq-detail');
    el.hidden = false;
    var body = blockSection(d.payload, 'BODY REQUEST');
    var resp = blockSection(d.response, 'BODY RESPONSE');
    var headers = headerList(d.request);
    el.innerHTML =
      '<div class="d-head"><span class="method">' + esc(q.method || '?') + '</span><span class="title mono" title="' + esc(q.path) + '">' + esc(q.path || '(không rõ)') +
      '</span><span class="' + statusClass(q.status) + '">' + (q.hasResp ? q.status : 'chưa có response') + '</span><span class="c-muted">' + fmtDur(q.dur) + '</span>' +
      '<button class="btn tiny" data-act="logs">Xem trong Logs</button>' + beautifyButton() +
      (d.request ? '<button class="btn tiny" data-act="curl" title="Copy lệnh cURL, import được vào Postman (Import → Raw text)">⧉ Copy cURL</button>' : '') +
      '<button class="btn tiny" data-act="copy">Copy ID</button>' +
      '<button class="btn tiny" data-act="close" title="Esc">✕</button></div>' +
      '<div class="d-body"><div class="meta"><span>ID <b class="mono">' + esc(q.id) + '</b></span><span>User ' + (q.user ? '<a href="#" data-act="user" class="mono" title="Dòng thời gian của user này">' + esc(q.user) + '</a>' : '<b>–</b>') + '</span><span>Thời gian <b class="mono">' +
      fmtTs(q.tReq) + '</b></span><span>Thread <b class="mono">' + esc(q.thread || '–') + '</b></span>' +
      (q.api ? '<span>API <a href="#" data-act="api" class="mono">' + esc(q.api) + '</a></span>' : '') + '</div>' +
      (q.query ? '<div class="sec">Query</div><pre class="code">' + esc(q.query) + '</pre>' : '') +
      '<div class="sec">Body request' + (d.payload == null ? ' <span class="hint">không có LOGGING PAYLOAD</span>' : '') + '</div>' +
      (d.payload == null ? '' : '<pre class="code">' + prettyJson(body) + '</pre>') +
      '<div class="sec">Body response' + (d.response == null ? ' <span class="hint">không có LOGGING RESPONSE</span>' : '') + '</div>' +
      (d.response == null ? '' : '<pre class="code">' + prettyJson(resp) + '</pre>') +
      stepsHtml(d.steps, q.dur, q.hasResp) +
      '<div class="sec">Log của request <span class="hint">' + d.lines.length + ' dòng, cùng thread, giữa REQUEST và RESPONSE</span></div>' + miniRows(d.lines, null) +
      (headers.length ? '<details class="hdrs"><summary class="sec">Headers (' + headers.length + ')</summary><pre class="code">' +
        headers.map(function (h) { return '<b>' + esc(h[0]) + '</b>: ' + esc(h[1]); }).join('\n') + '</pre></details>' : '') +
      '</div>';
    el.onclick = function (e) {
      var row = e.target.closest('[data-entry]');
      if (row) return goToEntry(+row.dataset.entry);
      var act = e.target.closest('[data-act]');
      if (!act) return;
      e.preventDefault();
      switch (act.dataset.act) {
        case 'logs':
          clearLogFilters(); // every line of the request, whatever was filtered in Logs before
          $('#lg-req').value = q.id;
          S.dirty.logs = true;
          setTab('logs');
          break;
        case 'copy': copy(q.id); break;
        case 'curl': {
          var c = buildCurl(q, d.request, d.payload);
          copyText(c.text).then(function () {
            toast('Đã copy cURL. Log không có header Authorization: thay {{token}} bằng token thật' +
              (c.multipart ? '; body multipart không được ghi log, hãy chọn lại file ở trường "file"' : '') + '.');
          }, function () { toast('Không copy được', true); });
          break;
        }
        case 'beautify': toggleBeautify(); break;
        case 'api': RQ.api = q.api; runRequests(false); break;
        case 'user': showUser(q.user); break;
        case 'close': RQ.selR = -1; reqTable.sel = -1; reqTable.render(); el.hidden = true; break;
      }
    };
  }

  /** "Các bước xử lý": LogUtil START/END pairs of the request, with a bar relative to the whole request. */
  function stepsHtml(steps, total, answered) {
    if (!steps || !steps.length) return '';
    var max = Math.max(total > 0 ? total : 0, steps.reduce(function (m, s) { return Math.max(m, s.dur); }, 0)) || 1;
    return '<div class="sec">Các bước xử lý <span class="hint">cặp START/END của LogUtil, theo thời gian</span></div><table class="steps">' +
      steps.slice().sort(function (a, b) { return a.start - b.start; }).map(function (s) {
        return '<tr><td class="mono">' + esc(s.fn) + '</td><td class="mono num" style="width:80px">' + (s.dur >= 0 ? fmtDur(s.dur) : '–') + '</td><td style="width:40%">' +
          '<div class="bar" style="width:' + Math.max(1, Math.round(((s.dur > 0 ? s.dur : 0) / max) * 100)) + '%"></div></td><td style="width:90px">' +
          (s.status === 'open' && answered ? '<span class="span-st open" title="Không có dòng END dù request đã trả response: hàm thoát bằng exception">KHÔNG END</span>' : spanStatus(s.status)) +
          '</td></tr>';
      }).join('') + '</table>';
  }

  /** Every Requests filter off, before a shortcut sets the one it needs. */
  function clearRequestFilters() {
    ['#rq-text', '#rq-status', '#rq-method', '#rq-path', '#rq-user', '#rq-dur'].forEach(function (id) { $(id).value = ''; });
    RQ.api = null;
    RQ.selR = -1;
    $('#rq-detail').hidden = true;
  }

  function openRequest(r) {
    clearRequestFilters();
    RQ.selR = r;
    S.dirty.requests = true;
    setTab('requests');
    showRequest(r);
  }

  function exportRequests(md) {
    var header = ['Thời gian', 'Method', 'Path', 'Status', 'Xử lý (ms)', 'User', 'Số dòng ERROR', 'Số dòng', 'REQUEST-ID'];
    var rows = reqTable.rows.map(function (r) {
      return [fmtTs(r.tReq), r.method, r.path, r.hasResp ? r.status : '', r.dur >= 0 ? r.dur : '', r.user, r.nErr, r.nLines, r.id];
    });
    if (md) download('requests-' + stamp() + '.md', toMd('Requests', header, rows), 'text/markdown;charset=utf-8');
    else download('requests-' + stamp() + '.csv', toCsv(header, rows), 'text/csv;charset=utf-8');
  }

  var Requests = { refresh: function (incremental) { runRequests(!!incremental); } };

  // ------------------------------------------------------------ errors tab

  var ER = { level: '4', groups: [], selKey: null, since: undefined, onlyNew: false };

  /** Boots that can be compared with ("new after deploy"), newest first. */
  function bootOptions() {
    return (S.summary.lifecycle || []).filter(function (e) { return e.type === 'started' && e.bootTs != null; }).reverse();
  }
  /** The boot after `since`: groups first seen after it belong to that later boot (as its "+N lỗi" says). */
  function untilOf(since) {
    if (since == null) return null;
    var later = bootOptions().filter(function (b) { return b.bootTs > since; });
    return later.length ? later[later.length - 1].bootTs : null;
  }
  function isNewGroup(g) {
    var f = g.firstEver != null ? g.firstEver : g.first;
    return ER.since != null && f >= ER.since && (ER.until == null || f < ER.until);
  }
  function clearErrorFilters() {
    ER.onlyNew = $('#er-new').checked = false;
    $('#er-text').value = '';
    ER.until = null;
  }

  function renderSince() {
    var boots = bootOptions();
    var sel = $('#er-since');
    if (ER.since === undefined || (ER.since != null && !boots.some(function (b) { return b.bootTs === ER.since; }))) {
      ER.since = boots.length ? boots[0].bootTs : null;
    }
    sel.innerHTML = '<option value="">— không so sánh —</option>' + boots.map(function (b) {
      return '<option value="' + b.bootTs + '">' + fmtTs(b.bootTs, false) + ' · PID ' + b.pid + ' (+' + b.newErrors + ' lỗi, +' + b.newWarns + ' cảnh báo)</option>';
    }).join('');
    sel.value = ER.since == null ? '' : String(ER.since);
    sel.disabled = !boots.length;
    if (ER.since == null) ER.onlyNew = $('#er-new').checked = false; // "only new" without a boot would hide everything
    $('#er-new').disabled = ER.since == null;
    ER.until = untilOf(ER.since);
  }

  var errTable = new VTable($('#er-table'), {
    columns: [
      { label: 'Level', width: '58px', render: function (g) { return '<span class="lv lv' + g.level + '">' + LEVELS[g.level] + '</span>'; }, sort: function (g) { return g.level; }, desc: true },
      {
        label: 'Mới', width: '50px', title: 'Xuất hiện lần đầu sau lần khởi động đang so sánh',
        render: function (g) { return isNewGroup(g) ? '<span class="badge-new">MỚI</span>' : ''; },
        sort: function (g) { return isNewGroup(g) ? 1 : 0; }, desc: true,
      },
      { label: 'Số lần', width: '70px', num: true, render: function (g) { return '<b>' + fmtNum(g.count) + '</b>'; }, sort: function (g) { return g.count; }, desc: true, title: 'Số lần xảy ra (các dòng ERROR ghi liền nhau trên cùng thread tính là một lần)' },
      { label: 'Theo ngày', width: '136px', render: function (g) { return sparkline(g.days, g.level); } },
      { label: 'Class', width: '230px', cls: 'mono c-muted', render: function (g) { return '<span title="' + esc(g.cls) + '">' + esc(g.cls) + '</span>'; }, sort: function (g) { return g.cls; } },
      {
        label: 'Thông điệp ← nguyên nhân gốc', width: 'minmax(320px, 1fr)', cls: 'mono', render: function (g) {
          return '<span title="' + esc(g.title + (g.root ? '\n← ' + g.root : '')) + '">' + esc(g.title) + (g.root ? ' <span class="c-faint">← ' + esc(g.root) + '</span>' : '') + '</span>';
        },
      },
      { label: 'Lần cuối', width: '150px', cls: 'mono c-muted', render: function (g) { return fmtTs(g.last, false); }, sort: function (g) { return g.last; }, desc: true },
      { label: 'Req', width: '52px', num: true, cls: 'c-muted', title: 'Số request bị ảnh hưởng', render: function (g) { return g.reqs || ''; }, sort: function (g) { return g.reqs; }, desc: true },
    ],
    sortCol: 2,
    sortDesc: true,
    rowClass: function () { return ''; },
    onSelect: function (pos, g) { showGroup(g); },
    empty: 'Không có lỗi hay cảnh báo nào khớp bộ lọc',
  });

  async function runErrors(incremental) {
    if (!S.summary) return;
    renderSince();
    var list = S.summary.groups;
    // callLatest: a slower answer for an older range must not replace a newer one
    var res = await callLatest('errors', 'groups', S.range ? rangeArgs() : { all: true }).catch(fail);
    if (!res) return;
    if (S.range) list = res.groups;
    ER.groups = list;
    filterErrors(incremental);
  }

  /** keep: refresh of the same view (tail mode), so the scroll position and the open group stay as they are. */
  function filterErrors(keep) {
    var text = $('#er-text').value.trim().toLowerCase();
    var rows = ER.groups.filter(function (g) {
      if (ER.level && g.level !== +ER.level) return false;
      if (ER.onlyNew && !isNewGroup(g)) return false;
      if (text && (g.cls + '\n' + g.title + '\n' + g.root).toLowerCase().indexOf(text) < 0) return false;
      return true;
    });
    if (keep === true) errTable.refreshRows(rows);
    else errTable.setRows(rows);
    var occ = rows.reduce(function (s, g) { return s + g.count; }, 0);
    var nNew = rows.filter(isNewGroup).length;
    $('#er-count').textContent = fmtNum(rows.length) + ' nhóm · ' + fmtNum(occ) + ' lần' + (ER.since != null && !ER.onlyNew ? ' · ' + nNew + ' mới' : '');
    if (ER.selKey) {
      var pos = errTable.rows.findIndex(function (g) { return g.key === ER.selKey; });
      if (keep === true) errTable.mark(pos);
      else if (pos >= 0) errTable.select(pos, true);
    }
    syncHash();
  }

  async function showGroup(g) {
    ER.selKey = g.key;
    var d = await call('groupDetail', Object.assign({ key: g.key }, rangeArgs())).catch(fail);
    if (!d || ER.selKey !== g.key) return;
    var el = $('#er-detail');
    el.hidden = false;
    el.innerHTML =
      '<div class="d-head"><span class="lv lv' + g.level + '">' + LEVELS[g.level] + '</span><span class="title">' + fmtNum(g.count) + ' lần · ' + esc(g.cls) + '</span>' +
      '<button class="btn tiny" data-act="logs">Xem trong Logs</button>' + (hasJson(d.sample.text) ? beautifyButton() : '') + '<button class="btn tiny" data-act="copy">Copy mẫu</button>' +
      '<button class="btn tiny" data-act="close" title="Esc">✕</button></div>' +
      '<div class="d-body"><div class="meta"><span>Lần đầu <b class="mono">' + fmtTs(g.first, false) + '</b></span><span>Lần cuối <b class="mono">' + fmtTs(g.last, false) +
      '</b></span><span>Dòng log <b>' + fmtNum(g.lines) + '</b></span><span>Request bị ảnh hưởng <b>' + fmtNum(g.reqs) + '</b></span></div>' +
      (g.root ? '<div class="sec">Nguyên nhân gốc</div><pre class="code"><span class="cause">' + esc(g.root) + '</span></pre>' : '') +
      '<div class="sec">Mẫu <span class="hint mono">' + fmtTs(d.sample.ts) + ' · ' + esc(d.sample.file) + ':' + d.sample.line + '</span></div>' +
      '<pre class="code">' + renderLogText(d.sample.text, null) + '</pre>' +
      '<div class="sec">Các lần xảy ra <span class="hint">' + fmtNum(d.total) + (d.total > d.rows.length ? ', hiện ' + d.rows.length + ' lần đầu' : '') + '. Bấm để xem trong Logs</span></div>' +
      '<div class="mini-rows">' + d.rows.map(function (r) {
        return '<div class="mini-row lv' + r.lv + '" data-entry="' + r.i + '"><div class="mono c-muted">' + fmtTs(r.ts).slice(5, 19) + '</div><div class="mono c-faint">' +
          esc(r.th.slice(-6)) + '</div><div>' + (r.rid ? '<span class="reqlink mono" data-req="' + r.req + '">' + esc(r.rid.slice(0, 8)) + '</span> ' : '') + esc(r.msg) + '</div></div>';
      }).join('') + '</div></div>';
    el.onclick = function (e) {
      var rq = e.target.closest('[data-req]');
      if (rq) return openRequest(+rq.dataset.req);
      var row = e.target.closest('[data-entry]');
      if (row) return goToEntry(+row.dataset.entry);
      var act = e.target.closest('[data-act]');
      if (!act) return;
      switch (act.dataset.act) {
        case 'logs':
          // exactly the lines of this group (each occurrence and the ERROR lines logged with it), not a text search
          clearLogFilters();
          LG.group = { key: g.key, title: g.title, level: g.level };
          S.dirty.logs = true;
          setTab('logs');
          break;
        case 'copy': copy(d.sample.text); break;
        case 'beautify': toggleBeautify(); break;
        case 'close': ER.selKey = null; errTable.sel = -1; errTable.render(); el.hidden = true; break;
      }
    };
  }

  function exportErrors(md) {
    var header = ['Level', 'Mới', 'Số lần', 'Số dòng', 'Class', 'Thông điệp', 'Nguyên nhân gốc', 'Lần đầu', 'Lần cuối', 'Request bị ảnh hưởng'];
    var rows = errTable.rows.map(function (g) {
      return [LEVELS[g.level], isNewGroup(g) ? 'MỚI' : '', g.count, g.lines, g.cls, g.title, g.root, fmtTs(g.first, false), fmtTs(g.last, false), g.reqs];
    });
    if (md) download('errors-' + stamp() + '.md', toMd('Lỗi & cảnh báo', header, rows), 'text/markdown;charset=utf-8');
    else download('errors-' + stamp() + '.csv', toCsv(header, rows), 'text/csv;charset=utf-8');
  }

  var Errors = { refresh: function (incremental) { runErrors(!!incremental); } };

  // ---- missing message keys (#4)

  var I18N = { rows: [] };
  async function openI18n() {
    var r = await call('missing', rangeArgs()).catch(fail);
    if (!r) return;
    I18N.rows = r.missing;
    $('#i18n-body').innerHTML = r.missing.length ? '<table class="grid"><tr><th>Key</th><th class="num">Số lần</th><th>Mã lỗi</th><th>API</th><th>Message mẫu</th><th>Lần cuối</th></tr>' +
      r.missing.map(function (m) {
        return '<tr><td class="mono"><b>' + esc(m.key) + '</b></td><td class="num">' + m.count + '</td><td class="mono">' +
          m.codes.map(function (c) { return esc(c[0]) + ' <span class="c-faint">×' + c[1] + '</span>'; }).join('<br>') + '</td><td class="mono">' +
          m.apis.map(function (a) { return esc(a[0]) + ' <span class="c-faint">×' + a[1] + '</span>'; }).join('<br>') + '</td><td>' +
          m.messages.map(esc).join('<br>') + '</td><td class="mono c-muted">' + fmtTs(m.last, false) + '</td></tr>';
      }).join('') + '</table>' : '<div class="empty-note">Không có key nào bị thiếu' + (S.range ? ' trong khoảng đang chọn' : '') + '</div>';
    $('#dlg-i18n').showModal();
  }
  function exportI18n(md) {
    var header = ['Key', 'Số lần', 'Mã lỗi', 'API', 'Message mẫu', 'Lần đầu', 'Lần cuối'];
    var rows = I18N.rows.map(function (m) {
      return [m.key, m.count, m.codes.map(function (c) { return c[0] + ' x' + c[1]; }).join(', '),
        m.apis.map(function (a) { return a[0] + ' x' + a[1]; }).join(', '), m.messages.join(' / '), fmtTs(m.first, false), fmtTs(m.last, false)];
    });
    if (md) download('i18n-missing-' + stamp() + '.md', toMd('Thiếu message i18n', header, rows), 'text/markdown;charset=utf-8');
    else download('i18n-missing-' + stamp() + '.csv', toCsv(header, rows), 'text/csv;charset=utf-8');
  }

  // ---- report (#6)

  var REP = { md: '', name: '' };
  async function openReport() {
    var r = await call('days').catch(fail);
    if (!r) return;
    var opts = [];
    if (S.range) opts.push(['range', 'Khoảng đang chọn: ' + fmtShort(S.range.from) + ' → ' + fmtShort(S.range.to)]);
    r.days.slice().reverse().forEach(function (d) {
      opts.push([String(d[0]), 'Ngày ' + fmtTs(d[0] * DAY, false).slice(0, 10) + ' (' + fmtNum(d[1]) + ' dòng)']);
    });
    opts.push(['all', 'Toàn bộ log']);
    $('#rep-range').innerHTML = opts.map(function (o) { return '<option value="' + o[0] + '">' + esc(o[1]) + '</option>'; }).join('');
    $('#dlg-report').showModal();
    await buildReport();
  }
  async function buildReport() {
    var v = $('#rep-range').value;
    var from, to;
    if (v === 'range' && S.range) {
      from = S.range.from;
      to = S.range.to;
    } else if (v === 'all') {
      from = S.summary.minTs;
      to = S.summary.maxTs;
    } else {
      from = +v * DAY;
      to = from + DAY - 1;
    }
    $('#rep-preview').textContent = 'Đang tạo…';
    var gen = REP.gen = (REP.gen || 0) + 1;
    REP.md = '';
    var d = await call('report', { from: from, to: to }).catch(fail);
    if (!d || gen !== REP.gen) return; // another day or range was picked meanwhile
    REP.md = SH.reportMarkdown(d);
    REP.name = 'log-report-' + fmtTs(from, false).slice(0, 10) + (v === 'all' || v === 'range' ? '-' + stamp() : '') + '.md';
    $('#rep-preview').textContent = REP.md;
  }

  // ------------------------------------------------------------ API tab

  var AP = { apis: [] };
  var apiTable = new VTable($('#ap-table'), {
    columns: [
      { label: 'Method', width: '64px', render: function (a) { return '<span class="method">' + esc(a.method) + '</span>'; }, sort: function (a) { return a.method; } },
      { label: 'Path (đã gộp id)', width: 'minmax(220px, 1fr)', cls: 'mono', render: function (a) { return '<span title="' + esc(a.path) + '">' + esc(a.path) + '</span>'; }, sort: function (a) { return a.path; } },
      { label: 'Lượt gọi', width: '80px', num: true, render: function (a) { return fmtNum(a.count); }, sort: function (a) { return a.count; }, desc: true },
      { label: '4xx', width: '56px', num: true, render: function (a) { return a.s4 ? '<span class="st4 st">' + a.s4 + '</span>' : ''; }, sort: function (a) { return a.s4; }, desc: true },
      { label: '5xx', width: '56px', num: true, render: function (a) { return a.s5 ? '<span class="st5 st">' + a.s5 + '</span>' : ''; }, sort: function (a) { return a.s5; }, desc: true },
      { label: 'Có ERROR', width: '76px', num: true, title: 'Số request có dòng ERROR', render: function (a) { return a.errors ? '<span class="lv4 lv">' + a.errors + '</span>' : ''; }, sort: function (a) { return a.errors; }, desc: true },
      { label: 'p50', width: '76px', num: true, cls: 'mono', render: function (a) { return fmtDur(a.p50); }, sort: function (a) { return a.p50; }, desc: true },
      { label: 'p95', width: '76px', num: true, cls: 'mono', render: function (a) { return a.p95 >= 3000 ? '<span class="st4 st">' + fmtDur(a.p95) + '</span>' : fmtDur(a.p95); }, sort: function (a) { return a.p95; }, desc: true },
      { label: 'Max', width: '76px', num: true, cls: 'mono', render: function (a) { return fmtDur(a.max); }, sort: function (a) { return a.max; }, desc: true },
      { label: 'Users', width: '60px', num: true, cls: 'c-muted', render: function (a) { return a.users; }, sort: function (a) { return a.users; }, desc: true },
      { label: 'Gần nhất', width: '150px', cls: 'mono c-muted', render: function (a) { return fmtTs(a.last, false); }, sort: function (a) { return a.last; }, desc: true },
    ],
    sortCol: 2,
    sortDesc: true,
    rowClass: function (a) { return a.s5 || a.errors ? 'lv4' : a.s4 ? 'lv3' : ''; },
    onSelect: function (pos, a) { if (!apiTable.keyMove) openApi(a.key); }, // keys only move; Enter opens
    empty: 'Không có API nào',
  });

  async function runApis(incremental) {
    if (!S.summary) return;
    var res = await callLatest('apis', 'apis', S.range ? rangeArgs() : {}).catch(fail);
    if (!res) return;
    AP.apis = res.apis;
    filterApis(incremental);
  }

  function filterApis(keep) {
    var text = $('#ap-text').value.trim().toLowerCase();
    var bad = $('#ap-bad').checked;
    var rows = AP.apis.filter(function (a) {
      if (text && a.key.toLowerCase().indexOf(text) < 0) return false;
      if (bad && !(a.s4 || a.s5 || a.errors)) return false;
      return true;
    });
    if (keep === true) apiTable.refreshRows(rows);
    else apiTable.setRows(rows);
    $('#ap-count').textContent = fmtNum(rows.length) + ' endpoint';
    syncHash();
  }

  function openApi(key) {
    clearRequestFilters();
    RQ.api = key;
    S.dirty.requests = true;
    setTab('requests');
  }

  function exportApis(md) {
    var header = ['Method', 'Path', 'Lượt gọi', '4xx', '5xx', 'Request có ERROR', 'p50 (ms)', 'p95 (ms)', 'Max (ms)', 'TB (ms)', 'Users', 'Gần nhất'];
    var rows = apiTable.rows.map(function (a) {
      return [a.method, a.path, a.count, a.s4, a.s5, a.errors, a.p50, a.p95, a.max, a.avg, a.users, fmtTs(a.last, false)];
    });
    if (md) download('api-' + stamp() + '.md', toMd('Thống kê API', header, rows), 'text/markdown;charset=utf-8');
    else download('api-' + stamp() + '.csv', toCsv(header, rows), 'text/csv;charset=utf-8');
  }

  var Apis = { refresh: function (incremental) { runApis(!!incremental); } };

  // ------------------------------------------------------------ batch tab (#8)

  var BT = { job: null, rows: [], selId: -1 };
  var SPAN_ST = { ok: 'OK', error: 'LỖI', open: 'CHƯA XONG' };
  function spanStatus(st) { return '<span class="span-st ' + st + '">' + SPAN_ST[st] + '</span>'; }

  var jobTable = new VTable($('#bt-jobs'), {
    columns: [
      { label: 'Job', width: 'minmax(220px, 1fr)', cls: 'mono', render: function (j) { return '<span title="' + esc(j.job) + '">' + esc(j.job) + '</span>'; }, sort: function (j) { return j.job; } },
      { label: 'Số lần', width: '70px', num: true, render: function (j) { return fmtNum(j.count); }, sort: function (j) { return j.count; }, desc: true },
      { label: 'Lỗi', width: '56px', num: true, render: function (j) { return j.error ? '<span class="lv lv4">' + j.error + '</span>' : ''; }, sort: function (j) { return j.error; }, desc: true },
      { label: 'Chưa xong', width: '76px', num: true, render: function (j) { return j.open ? '<span class="lv lv3">' + j.open + '</span>' : ''; }, sort: function (j) { return j.open; }, desc: true },
      { label: 'p50', width: '76px', num: true, cls: 'mono', render: function (j) { return fmtDur(j.p50); }, sort: function (j) { return j.p50; }, desc: true },
      { label: 'p95', width: '76px', num: true, cls: 'mono', render: function (j) { return fmtDur(j.p95); }, sort: function (j) { return j.p95; }, desc: true },
      { label: 'Max', width: '76px', num: true, cls: 'mono', render: function (j) { return fmtDur(j.max); }, sort: function (j) { return j.max; }, desc: true },
      { label: 'Lần cuối', width: '210px', cls: 'mono c-muted', render: function (j) { return fmtTs(j.last, false) + ' ' + spanStatus(j.lastStatus); }, sort: function (j) { return j.last; }, desc: true },
    ],
    rowClass: function (j) { return j.job === BT.job ? 'sel' : ''; },
    onSelect: function (pos, j) {
      BT.job = BT.job === j.job ? null : j.job;
      runBatch(true);
    },
    empty: 'Không có job nào',
  });

  var spanTable = new VTable($('#bt-table'), {
    columns: [
      { label: 'Bắt đầu', width: '170px', cls: 'mono c-muted', render: function (r) { return fmtTs(r.start); }, sort: function (r) { return r.start; }, desc: true },
      { label: 'Job', width: 'minmax(200px, 1fr)', cls: 'mono', render: function (r) { return '<span title="' + esc(r.cls) + '">' + esc(r.job) + '</span>'; }, sort: function (r) { return r.job; } },
      { label: 'Key', width: '150px', cls: 'mono c-muted', render: function (r) { return esc(r.key); }, sort: function (r) { return r.key; } },
      { label: 'Thời gian', width: '86px', num: true, cls: 'mono', render: function (r) { return r.dur >= 0 ? fmtDur(r.dur) : '–'; }, sort: function (r) { return r.dur; }, desc: true },
      { label: 'Trạng thái', width: '86px', render: function (r) { return spanStatus(r.status); }, sort: function (r) { return r.status; } },
      { label: 'ERROR', width: '64px', num: true, render: function (r) { return r.nErr ? '<span class="lv lv4">' + r.nErr + '</span>' : ''; }, sort: function (r) { return r.nErr; }, desc: true },
      { label: 'Thread', width: '120px', cls: 'mono c-faint', render: function (r) { return esc(r.thread); } },
    ],
    sortCol: 0,
    sortDesc: true,
    rowClass: function (r) { return r.status === 'error' ? 'lv4' : r.status === 'open' ? 'lv3' : ''; },
    onSelect: function (pos, r) { showSpan(r.id); },
    empty: 'Không có lần chạy nào khớp bộ lọc',
  });

  function batchFilter() {
    return Object.assign({
      text: $('#bt-text').value.trim(),
      status: $('#bt-status').value,
      steps: $('#bt-steps').checked,
      job: BT.job,
    }, rangeArgs());
  }

  async function runBatch(keepJobsScroll, incremental) {
    if (!S.summary) return;
    if (!S.summary.spanStats.total) $('#bt-steps').checked = true; // only request steps in these logs
    var res = await callLatest('batch', 'spanQuery', { filter: batchFilter() }).catch(fail);
    if (!res) return;
    BT.rows = res.rows;
    var jt = jobTable.vtop();
    jobTable.setRows(res.jobs, true);
    if (keepJobsScroll) jobTable.setVTop(jt);
    if (incremental) spanTable.refreshRows(res.rows);
    else spanTable.setRows(res.rows);
    $('#bt-count').textContent = fmtNum(res.rows.length) + ' lần chạy · ' + res.jobs.length + ' job';
    var chip = $('#bt-job');
    chip.hidden = !BT.job;
    if (BT.job) {
      chip.innerHTML = 'Job: <span class="mono">' + esc(BT.job) + '</span> <button title="Bỏ lọc job">×</button>';
      $('button', chip).onclick = function () { BT.job = null; runBatch(true); };
    }
    if (BT.selId >= 0) {
      var pos = spanTable.rows.findIndex(function (r) { return r.id === BT.selId; });
      if (incremental) spanTable.mark(pos);
      else if (pos >= 0) {
        spanTable.sel = pos;
        spanTable.ensureVisible(pos, true);
        spanTable.render();
      }
    }
    syncHash();
  }

  function showSpan(id) {
    renderSpan(id).catch(fail);
  }
  async function renderSpan(id) {
    BT.selId = id;
    var d = await call('spanDetail', { span: id }).catch(fail);
    if (!d || BT.selId !== id) return;
    var sp = d.span;
    var el = $('#bt-detail');
    el.hidden = false;
    el.innerHTML =
      '<div class="d-head">' + spanStatus(sp.status) + '<span class="title mono">' + esc(sp.job) + (sp.key ? ' · ' + esc(sp.key) : '') + '</span>' +
      '<span class="c-muted">' + (sp.dur >= 0 ? fmtDur(sp.dur) : 'chưa kết thúc') + '</span>' +
      '<button class="btn tiny" data-act="logs" title="Xem quanh dòng START trong Logs">Xem trong Logs</button>' +
      (sp.req >= 0 ? '<button class="btn tiny" data-act="req">Mở request</button>' : '') +
      '<button class="btn tiny" data-act="close" title="Esc">✕</button></div>' +
      '<div class="d-body"><div class="meta"><span>Bắt đầu <b class="mono">' + fmtTs(sp.start) + '</b></span>' +
      (sp.end != null ? '<span>Kết thúc <b class="mono">' + fmtTs(sp.end) + '</b></span>' : '') +
      '<span>Thread <b class="mono">' + esc(sp.thread) + '</b></span><span>PID <b class="mono">' + sp.pid + '</b></span>' +
      '<span>ERROR <b>' + sp.nErr + '</b></span><span>WARN <b>' + sp.nWarn + '</b></span><span>Class <b class="mono">' + esc(sp.cls) + '</b></span></div>' +
      '<div class="sec">Log của lần chạy <span class="hint">' + d.lines.length + ' dòng cùng thread' + (d.more ? ', còn ' + fmtNum(d.more) + ' dòng nữa' : '') +
      (sp.status === 'open' ? ', đến khi gặp dòng END hoặc hết log' : ' giữa START và END') + '</span></div>' + miniRows(d.lines, null) + '</div>';
    el.onclick = function (e) {
      var row = e.target.closest('[data-entry]');
      if (row) return goToEntry(+row.dataset.entry);
      var act = e.target.closest('[data-act]');
      if (!act) return;
      switch (act.dataset.act) {
        case 'logs': goToEntry(d.iStart); break;
        case 'req': openRequest(sp.req); break;
        case 'close': BT.selId = -1; spanTable.sel = -1; spanTable.render(); el.hidden = true; break;
      }
    };
  }

  function exportBatch() {
    var header = ['Bắt đầu', 'Kết thúc', 'Job', 'Key', 'Thời gian (ms)', 'Trạng thái', 'ERROR', 'WARN', 'Thread', 'PID', 'Class'];
    var rows = spanTable.rows.map(function (r) {
      return [fmtTs(r.start), r.end != null ? fmtTs(r.end) : '', r.job, r.key, r.dur >= 0 ? r.dur : '', SPAN_ST[r.status], r.nErr, r.nWarn, r.thread, r.pid, r.cls];
    });
    download('batch-' + stamp() + '.csv', toCsv(header, rows), 'text/csv;charset=utf-8');
  }

  function captureBatchState(st) {
    st.q = $('#bt-text').value.trim();
    st.st = $('#bt-status').value;
    st.job = BT.job || '';
    st.steps = $('#bt-steps').checked ? '1' : '';
  }
  function applyBatchState(st) {
    $('#bt-text').value = st.q || '';
    $('#bt-status').value = st.st || '';
    BT.job = st.job || null;
    $('#bt-steps').checked = st.steps === '1';
  }

  var Batch = { refresh: function (incremental) { runBatch(!!incremental, !!incremental); } };

  var VIEWS = { overview: Overview, logs: Logs, requests: Requests, errors: Errors, apis: Apis, batch: Batch };

  // ------------------------------------------------------------ wiring

  function showSettingsPane(p) {
    $$('#set-tabs button').forEach(function (b) { b.classList.toggle('active', b.dataset.p === p); });
    $$('#dlg-settings .set-pane').forEach(function (el) { el.hidden = el.dataset.p !== p; });
  }
  function openSettings(pane) {
    $('#dlg-settings').returnValue = ''; // Esc keeps the previous value: without this it would save after one "Lưu"
    var st = settings();
    $('#noise-rules').value = noiseRules();
    $('#set-editor').value = st.editor;
    $('#set-roots').value = st.rootsText;
    $('#set-spans').value = st.spansText;
    showSettingsPane(pane || 'code');
    $('#dlg-settings').showModal();
  }

  function bind() {
    $('#btn-open-dir').onclick = openDir;
    $('#btn-recent').onclick = function (e) {
      e.stopPropagation();
      var m = $('#recent-menu');
      m.hidden = !m.hidden;
    };
    document.addEventListener('click', function (e) {
      var del = e.target.closest('[data-recent-del]');
      if (del) {
        e.stopPropagation();
        Recent.remove(del.dataset.recentDel);
        return;
      }
      var item = e.target.closest('[data-recent]');
      if (item) {
        openRecent(item.dataset.recent);
        return;
      }
      if (!e.target.closest('#recent-menu')) $('#recent-menu').hidden = true;
    });
    renderRecent();
    renderSaved();
    $('#btn-saved').onclick = function (e) {
      e.stopPropagation();
      var m = $('#saved-menu');
      m.hidden = !m.hidden;
      if (!m.hidden) $('#saved-name').focus();
    };
    $('#saved-menu').addEventListener('click', function (e) {
      e.stopPropagation();
      var del = e.target.closest('[data-saved-del]');
      if (del) {
        var list = savedFilters();
        list.splice(+del.dataset.savedDel, 1);
        localStorage.setItem('ll.saved', JSON.stringify(list));
        renderSaved();
        return;
      }
      var it = e.target.closest('[data-saved]');
      if (it) openSaved(+it.dataset.saved);
    });
    document.addEventListener('click', function (e) {
      if (!e.target.closest('#saved-menu')) $('#saved-menu').hidden = true;
    });
    $('#saved-save').onclick = saveCurrentFilter;
    $('#saved-name').addEventListener('keydown', function (e) {
      e.stopPropagation();
      if (e.key === 'Enter') saveCurrentFilter();
    });
    $('#saved-link').onclick = function () {
      var url = location.href.split('#')[0] + '#' + SH.encodeState(S.tab, captureState(S.tab));
      copyText(url).then(function () { toast('Đã copy link. Người nhận cần mở cùng bộ log thì bộ lọc mới có nghĩa.'); }, function () { toast('Không copy được', true); });
    };
    $('#btn-report').onclick = openReport;
    $('#rep-range').onchange = buildReport;
    $('#rep-copy').onclick = function () {
      if (!REP.md) return toast('Báo cáo đang được tạo', true);
      copyText(REP.md).then(function () { toast('Đã copy báo cáo Markdown'); }, function () { toast('Không copy được', true); });
    };
    $('#rep-download').onclick = function () {
      if (!REP.md) return toast('Báo cáo đang được tạo', true);
      download(REP.name, REP.md, 'text/markdown;charset=utf-8');
    };
    $('#er-i18n').onclick = openI18n;
    $('#bt-text').addEventListener('input', debounce(function () { runBatch(true); }, 200));
    $('#bt-status').onchange = function () { runBatch(true); };
    $('#bt-steps').onchange = function () { runBatch(true); };
    $('#bt-export').onclick = exportBatch;
    $('#i18n-csv').onclick = function () { exportI18n(false); };
    $('#i18n-md').onclick = function () { exportI18n(true); };
    $('#view-overview').addEventListener('click', function (e) {
      if (e.target.closest('[data-open="i18n"]')) {
        e.stopPropagation();
        openI18n();
      }
    }, true);
    $('#btn-open-files').onclick = function () { $('#file-input').click(); };
    $('#file-input').onchange = function (e) {
      var files = Array.prototype.slice.call(e.target.files || []);
      e.target.value = '';
      if (!files.length) return;
      setSources([{ kind: 'files', files: files }]);
      $('#tail').checked = false;
      loadSource();
    };
    $('#btn-reload').onclick = loadSource;
    $('#btn-add-dir').onclick = addDir;
    $('#lg-sources').onclick = function (e) {
      var b = e.target.closest('[data-src]');
      if (!b) return;
      var k = +b.dataset.src;
      LG.srcOn[k] = LG.srcOn[k] === false;
      if (!LG.srcOn.some(Boolean)) LG.srcOn[k] = true; // keep at least one
      renderSourceChips();
      LG.context = null;
      renderBanner();
      runLogs(false);
    };
    $('#tail').onchange = function (e) {
      if (e.target.checked && !canTail()) {
        e.target.checked = false;
        toast('"Theo dõi" cần mở log bằng nút "Mở thư mục" (hoặc kéo thả thư mục) để đọc lại file từ ổ đĩa', true);
      } else if (e.target.checked) {
        toast('Đang theo dõi thư mục, kiểm tra mỗi 2 giây');
      }
    };
    $$('[data-action]', $('#empty')).forEach(function (b) {
      b.onclick = b.dataset.action === 'open-dir' ? openDir : function () { $('#file-input').click(); };
    });
    $('#btn-theme').onclick = function () {
      var light = document.documentElement.classList.toggle('light');
      localStorage.setItem('ll.theme', light ? 'light' : 'dark');
      // only the charts read colours from CSS: redraw them, keep every view (scroll, open detail) as it is
      $$('.hist, #ov-hist, #lg-hist, .u-hist').forEach(function (el) { if (el._h) renderHist(el); });
    };
    $('#btn-help').onclick = function () { $('#dlg-help').showModal(); };
    $('#tabs').onclick = function (e) {
      var b = e.target.closest('[data-tab]');
      if (b) setTab(b.dataset.tab);
    };
    window.addEventListener('hashchange', onHashChange);

    // Overview interactions
    $('#view-overview').addEventListener('click', function (e) {
      var noise = e.target.closest('[data-noise]');
      if (noise) {
        var rules = noiseRules();
        var line = noise.dataset.noise.replace(/^.*\./, '');
        if (rules.split('\n').indexOf(line) < 0) {
          localStorage.setItem('ll.noise', rules.replace(/\s*$/, '\n') + line);
          S.dirty.logs = true;
          toast('Đã thêm "' + line + '" vào quy tắc nhiễu');
        }
        return;
      }
      var k = e.target.closest('[data-action]');
      if (k) {
        switch (k.dataset.action) {
          case 'logs': setTab('logs'); break;
          case 'errors': clearErrorFilters(); ER.level = '4'; syncSeg(); S.dirty.errors = true; setTab('errors'); break;
          case 'warns': clearErrorFilters(); ER.level = '3'; syncSeg(); S.dirty.errors = true; setTab('errors'); break;
          case 'requests': case 'r4xx': case 'r5xx': case 'slow':
            clearRequestFilters();
            $('#rq-status').value = { requests: '', r4xx: '4xx', r5xx: '5xx', slow: '' }[k.dataset.action];
            $('#rq-dur').value = k.dataset.action === 'slow' ? 3000 : '';
            S.dirty.requests = true;
            setTab('requests');
            break;
        }
        return;
      }
      var en = e.target.closest('[data-entry]');
      if (en) return goToEntry(+en.dataset.entry);
      var gr = e.target.closest('[data-group]');
      if (gr) {
        clearErrorFilters(); // the group must not be hidden by "only new" or a text filter
        ER.selKey = gr.dataset.group;
        var g = S.summary.groups.find(function (x) { return x.key === ER.selKey; });
        ER.level = g ? String(g.level) : '';
        syncSeg();
        S.dirty.errors = true;
        return setTab('errors');
      }
      var api = e.target.closest('[data-api]');
      if (api) return openApi(api.dataset.api);
    });

    // Logs filters
    $('#lg-levels').onclick = function (e) {
      var c = e.target.closest('[data-lv]');
      if (!c) return;
      var k = +c.dataset.lv;
      if (e.ctrlKey || e.metaKey) LG.levels = LG.levels.map(function (_, j) { return j === k; });
      else LG.levels[k] = !LG.levels[k];
      localStorage.setItem('ll.levels', JSON.stringify(LG.levels));
      LG.context = null;
      renderBanner();
      runLogs(false);
    };
    ['#lg-text', '#lg-cls', '#lg-thread', '#lg-req'].forEach(function (id) {
      $(id).addEventListener('input', function () {
        LG.context = null;
        renderBanner();
        runLogsDebounced();
      });
    });
    ['#lg-noise', '#lg-onlyreq'].forEach(function (id) {
      $(id).onchange = function () { LG.context = null; renderBanner(); runLogs(false); };
    });
    $('#lg-regex').onclick = function () {
      LG.regex = !LG.regex;
      this.classList.toggle('on', LG.regex);
      LG.context = null;
      renderBanner();
      runLogs(false);
    };
    $('#lg-noise-edit').onclick = function () { openSettings('noise'); };
    $('#btn-settings').onclick = function () { openSettings('code'); };
    $('#set-tabs').onclick = function (e) {
      var b = e.target.closest('button');
      if (b) showSettingsPane(b.dataset.p);
    };
    $('#set-reset').onclick = function () {
      var p = $('#set-tabs .active').dataset.p;
      if (p === 'noise') $('#noise-rules').value = DEFAULT_NOISE;
      if (p === 'code') $('#set-roots').value = SH.DEFAULT_SOURCE_ROOTS;
      if (p === 'spans') $('#set-spans').value = SH.DEFAULT_SPANS;
    };
    $('#dlg-settings').addEventListener('close', function () {
      if (this.returnValue !== 'ok') return;
      var before = settings();
      var noiseChanged = $('#noise-rules').value !== noiseRules();
      localStorage.setItem('ll.noise', $('#noise-rules').value);
      localStorage.setItem('ll.editor', $('#set-editor').value);
      localStorage.setItem('ll.roots', $('#set-roots').value);
      localStorage.setItem('ll.spans', $('#set-spans').value);
      settingsCache = null;
      if (noiseChanged) {
        $('#lg-noise').checked = true;
        runLogs(true);
      }
      if (before.spansText !== settings().spansText && S.summary) {
        toast('Mẫu job đã đổi, bấm "Tải lại" để phân tích lại');
      }
    });
    $('#lg-export').onclick = async function () {
      if (!LG.qid) return;
      var r = await call('exportLogs', { qid: LG.qid, max: 500000 }).catch(fail);
      if (!r) return;
      download('logs-' + stamp() + '.log', r.text);
      if (r.count < r.total) toast('Chỉ xuất ' + fmtNum(r.count) + ' / ' + fmtNum(r.total) + ' dòng đầu');
    };

    // Requests filters
    ['#rq-text', '#rq-path', '#rq-user', '#rq-dur'].forEach(function (id) { $(id).addEventListener('input', runRequestsDebounced); });
    ['#rq-method', '#rq-status'].forEach(function (id) { $(id).onchange = function () { runRequests(false); }; });
    $('#rq-export').onclick = function () { exportRequests(false); };
    $('#rq-export-md').onclick = function () { exportRequests(true); };

    // Errors filters
    $('#er-level').onclick = function (e) {
      var b = e.target.closest('[data-v]');
      if (!b) return;
      ER.level = b.dataset.v;
      syncSeg();
      filterErrors();
    };
    $('#er-text').addEventListener('input', debounce(filterErrors, 150));
    $('#er-since').onchange = function () {
      ER.since = this.value === '' ? null : +this.value;
      ER.until = untilOf(ER.since);
      if (ER.since == null) ER.onlyNew = $('#er-new').checked = false;
      $('#er-new').disabled = ER.since == null;
      filterErrors();
    };
    $('#er-new').onchange = function () {
      ER.onlyNew = this.checked;
      filterErrors();
    };
    $('#ov-life').addEventListener('click', function (e) {
      var a = e.target.closest('[data-since]');
      if (!a) return;
      e.stopPropagation();
      clearErrorFilters();
      ER.since = +a.dataset.since;
      ER.until = untilOf(ER.since);
      ER.onlyNew = $('#er-new').checked = true;
      ER.level = '';
      syncSeg();
      S.dirty.errors = true;
      setTab('errors');
    }, true);
    $('#er-export').onclick = function () { exportErrors(false); };
    $('#er-export-md').onclick = function () { exportErrors(true); };

    // API filters
    $('#ap-text').addEventListener('input', debounce(filterApis, 150));
    $('#ap-bad').onchange = filterApis;
    $('#ap-export').onclick = function () { exportApis(false); };
    $('#ap-export-md').onclick = function () { exportApis(true); };

    document.addEventListener('keydown', onKey);
    document.addEventListener('click', function (e) {
      var b = e.target.closest('[data-json-copy]');
      if (!b) return;
      e.stopPropagation();
      var text = jsonTexts.get(+b.dataset.jsonCopy);
      if (text == null) return toast('Không còn nội dung để copy, hãy mở lại dòng log', true);
      copyText(text).then(function () {
        b.textContent = '✓ Đã copy';
        b.classList.add('done');
        setTimeout(function () { b.textContent = '⧉ Copy'; b.classList.remove('done'); }, 1500);
      }, function () { toast('Không copy được', true); });
    }, true);
  }

  function syncSeg() {
    $$('#er-level button').forEach(function (b) { b.classList.toggle('active', b.dataset.v === ER.level); });
  }

  function currentTable() {
    return { logs: logTable, requests: reqTable, errors: errTable, apis: apiTable, batch: spanTable }[S.tab];
  }

  function onKey(e) {
    var t = e.target;
    var typing = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT');
    if (document.querySelector('dialog[open]')) return;
    if (e.key === 'Escape') {
      if (typing) { t.blur(); return; }
      if (S.tab === 'logs') {
        if (LG.context) exitContext();
        else closeEntry();
      } else if (S.tab === 'requests') {
        $('#rq-detail').hidden = true;
        RQ.selR = -1;
        reqTable.mark(-1);
      } else if (S.tab === 'errors') {
        $('#er-detail').hidden = true;
        ER.selKey = null;
        errTable.mark(-1);
      } else if (S.tab === 'batch') {
        $('#bt-detail').hidden = true;
        BT.selId = -1;
        spanTable.mark(-1);
      }
      return;
    }
    if (typing || e.ctrlKey || e.metaKey || e.altKey || !S.summary) return;
    var table = currentTable();
    switch (e.key) {
      case '1': case '2': case '3': case '4': case '5': case '6':
        var tabs = ['overview', 'logs', 'requests', 'errors', 'apis', 'batch'];
        if (e.key === '6' && $('#tabs [data-tab="batch"]').hidden) break;
        setTab(tabs[+e.key - 1]);
        break;
      case '/': {
        var input = { logs: '#lg-text', requests: '#rq-text', errors: '#er-text', apis: '#ap-text', batch: '#bt-text' }[S.tab];
        if (input) { e.preventDefault(); $(input).focus(); $(input).select(); }
        break;
      }
      case 'j': case 'ArrowDown':
        if (table) { e.preventDefault(); table.move(1); }
        break;
      case 'k': case 'ArrowUp':
        if (table) { e.preventDefault(); table.move(-1); }
        break;
      case 'PageDown':
        if (table) { e.preventDefault(); table.move(Math.floor(table.body.clientHeight / ROW_H) - 1); }
        break;
      case 'PageUp':
        if (table) { e.preventDefault(); table.move(-Math.floor(table.body.clientHeight / ROW_H) + 1); }
        break;
      case 'g': case 'Home':
        if (table) table.keySelect(0, true);
        break;
      case 'G': case 'End':
        if (table) table.keySelect(table.n - 1, true);
        break;
      case 'n': if (S.tab === 'logs') nextProblem(1, 4); break;
      case 'N': if (S.tab === 'logs') nextProblem(-1, 4); break;
      case 'w': if (S.tab === 'logs') nextProblem(1, 3); break;
      case 'W': if (S.tab === 'logs') nextProblem(-1, 3); break;
      case 'c': if (S.tab === 'logs' && LG.detailI >= 0) enterContext(LG.detailI); break;
      case 'b': toggleBeautify(); toast('Beautify JSON: ' + (S.beautify ? 'bật' : 'tắt')); break;
      case 'Enter': {
        var ar = S.tab === 'apis' ? apiTable.selectedRow() : null;
        if (ar) openApi(ar.key);
        break;
      }
    }
  }

  function init() {
    if (localStorage.getItem('ll.theme') === 'light') document.documentElement.classList.add('light');
    renderLevelChips(null);
    bind();
    setupDrop();
    var d = SH.decodeState(location.hash);
    if (VIEWS[d.tab]) {
      S.tab = d.tab;
      if (d.state) applyState(d.tab, d.state);
    }
    $$('#tabs button').forEach(function (b) { b.classList.toggle('active', b.dataset.tab === S.tab); });
    // ?src=<url of a listing> loads every log file listed there (several ?src= = several sources, #9):
    // "Mở bằng Log Lens" in the Explorer menu (tools/log-lens-open.ps1) and the tests
    var srcs = new URLSearchParams(location.search).getAll('src');
    if (srcs.length) {
      setSources(srcs.map(function (b) { return { kind: 'url', base: b }; }));
      loadSource();
    }
  }

  init();
})();
