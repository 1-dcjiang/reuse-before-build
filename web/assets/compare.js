(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };

  function esc(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function findHost(slug) {
    return HOSTS.filter(function (x) { return x.slug === slug; })[0];
  }

  function partsOf(h) {
    return PREVIEWS[h.slug] || { wrap: ["（暂无预览）"], rules: [], tail: [] };
  }

  /* ── 下拉框 ── */
  function fillSelects() {
    var opts = HOSTS.map(function (h) {
      return '<option value="' + h.slug + '">' + esc(h.name) + '（' + h.class + ' 类）</option>';
    }).join("");

    var l = el("select-left");
    var r = el("select-right");
    l.innerHTML = opts;
    r.innerHTML = opts;
    l.value = HOSTS[0] ? HOSTS[0].slug : "";
    r.value = HOSTS[HOSTS.length - 1] ? HOSTS[HOSTS.length - 1].slug : "";
  }

  /* ── 头信息 ── */
  function renderHead(target, h, side) {
    var rows = [
      ["宿主", h.name],
      ["类别", h.class + " 类"],
      ["变体", h.variant],
      ["目标", h.target]
    ];
    el(target).innerHTML =
      '<span class="tag">' + side + '</span>' +
      rows.map(function (kv) {
        return '<div class="verify-row"><span class="k">' + kv[0] + '</span>' +
               '<span class="v">' + esc(kv[1]) + '</span></div>';
      }).join("");
  }

  /* ── 构造一栏的 HTML ──
     wrap / tail：逐行对比，不同则高亮
     rules：逐条对比，不同则高亮，并计差异 */
  function buildColumn(me, other) {
    var lines = [];
    var diff = 0;

    /* 1. 包装段：逐行比（只比前 min 长度，超出部分视为新增） */
    var wMax = Math.max(me.wrap.length, other.wrap.length);
    for (var i = 0; i < wMax; i++) {
      var a = me.wrap[i];
      var b = other.wrap[i];
      var sameW = (a === b);
      if (!sameW) diff++;
      lines.push({ text: a === undefined ? "" : a, diff: !sameW });
    }

    /* 2. 规则段：逐条比 */
    var rMax = Math.max(me.rules.length, other.rules.length);
    for (var j = 0; j < rMax; j++) {
      var c = me.rules[j];
      var d = other.rules[j];
      var sameR = (c === d);
      if (!sameR) diff++;
      lines.push({ text: c === undefined ? "" : c, diff: !sameR, rule: true });
    }

    /* 3. 尾部段 */
    var tMax = Math.max(me.tail.length, other.tail.length);
    for (var k = 0; k < tMax; k++) {
      var e = me.tail[k];
      var f = other.tail[k];
      var sameT = (e === f);
      if (!sameT) diff++;
      lines.push({ text: e === undefined ? "" : e, diff: !sameT });
    }

    var html = lines.map(function (ln, idx) {
      return '<div class="ln' + (ln.diff ? " diff" : "") + (ln.rule ? " rule" : "") + '">' +
               '<span class="no">' + (idx + 1) + '</span>' +
               '<span>' + esc(ln.text) + '</span>' +
             '</div>';
    }).join("");

    return { html: '<pre class="code">' + html + '</pre>', diff: diff };
  }

  /* ── 渲染 ── */
  function renderBody() {
    var lh = findHost(el("select-left").value);
    var rh = findHost(el("select-right").value);
    if (!lh || !rh) return;

    renderHead("head-left", lh, "左");
    renderHead("head-right", rh, "右");

    var lp = partsOf(lh);
    var rp = partsOf(rh);

    var left = buildColumn(lp, rp);
    var right = buildColumn(rp, lp);

    el("body-left").innerHTML = left.html;
    el("body-right").innerHTML = right.html;

    /* 规则段是否完全一致 —— 这是产品要说的话 */
    var rulesSame = lp.rules.length === rp.rules.length &&
                    lp.rules.every(function (x, i) { return x === rp.rules[i]; });

    var tag = el("diff-summary");
    var txt = left.diff + " 行包装不同";
    if (!rulesSame) {
      txt = "⚠ 规则正文不一致（越界）";
      tag.className = "tag warn";
    } else {
      txt = "规则正文完全一致 · 包装 " + left.diff + " 行不同";
      tag.className = "tag ok";
    }
    tag.textContent = txt;
  }

  el("select-left").addEventListener("change", renderBody);
  el("select-right").addEventListener("change", renderBody);

  fillSelects();
  renderBody();
})();