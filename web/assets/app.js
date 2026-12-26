(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };
  var current = null;

  function esc(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  /* ── 左侧列表 ── */
  function renderList(keyword) {
    var kw = (keyword || "").trim().toLowerCase();
    var list = HOSTS.filter(function (h) {
      if (!kw) return true;
      return (h.name + " " + h.slug + " " + h.class).toLowerCase().indexOf(kw) !== -1;
    });

    var ul = el("host-list");
    if (!list.length) {
      ul.innerHTML = '<li class="empty">没有匹配的宿主</li>';
      return;
    }

    ul.innerHTML = list.map(function (h) {
      var active = current && current.slug === h.slug ? " active" : "";
      return '<li class="host-item' + active + '" data-slug="' + h.slug + '">' +
               '<span class="nm">' + esc(h.name) + '</span>' +
               '<span class="meta">' + h.class + ' 类 · ' + esc(h.target) + '</span>' +
             '</li>';
    }).join("");
  }

  /* ── 装法块 ── */
  function renderInstall(h) {
    var os = [
      { key: "win", label: "Windows" },
      { key: "mac", label: "macOS" },
      { key: "linux", label: "Linux" }
    ];

    var rows = os.map(function (o) {
      var p = h.paths[o.key];
      return '<div class="path-row">' +
               '<span class="path-os">' + o.label + '</span>' +
               '<span class="path-val">' + esc(p) + '</span>' +
               '<button class="btn" data-copy="' + esc(p) + '">复制</button>' +
             '</div>';
    }).join("");

    var cmd = h.variant === "skill_dir"
      ? "cp -r dist/" + h.slug + "/skill " + h.target
      : "cp dist/" + h.slug + "/" + h.slug + ".md " + h.target;

    el("install-card").innerHTML =
      rows +
      '<div class="path-row" style="margin-top:12px">' +
        '<span class="path-os">命令</span>' +
        '<span class="path-val">' + esc(cmd) + '</span>' +
        '<button class="btn" data-copy="' + esc(cmd) + '">复制</button>' +
      '</div>' +
      '<p style="margin:10px 0 0;font-size:11px;color:var(--muted)">' +
        '核对日期 ' + esc(h.verified_at) + ' · ' +
        '<a href="' + esc(h.source_url) + '" target="_blank" rel="noopener" style="color:var(--accent)">官方文档</a>' +
      '</p>';
  }

  /* ── 内容预览 ── */
  function renderContent(h) {
    var lines = (PREVIEW_LINES[h.slug] || ["（暂无预览）"]);
    var limit = h.budget.limit;
    var count = 0;

    var html = lines.map(function (line, i) {
      count += line.length;
      var over = count > limit ? " over" : "";
      return '<div class="ln' + over + '">' +
               '<span class="no">' + (i + 1) + '</span>' +
               '<span>' + esc(line) + '</span>' +
             '</div>';
    }).join("");

    var trimmed = "";
    if (h.budget.used > h.budget.limit) {
      trimmed = '<details class="trimmed"><summary>此处超出预算，被裁剪：worked-examples 长案例</summary>' +
                '（正式产物会由 budgets.py 裁剪，manifest 的 trimmed[] 记录被裁项）</details>';
    }

    el("content-card").innerHTML =
      '<pre class="code">' + html + '</pre>' + trimmed;
  }

  /* ── 自检块 ── */
  function renderVerify(h) {
    var used = h.budget.used;
    var limit = h.budget.limit;
    var pct = Math.min(100, Math.round(used / limit * 100));
    var over = used > limit;

    /* 假 sha256：由 slug 稳定生成，纯演示用 */
    var fakeHash = "";
    for (var i = 0; i < 8; i++) {
      fakeHash += ("0" + (h.slug.charCodeAt(i % h.slug.length) * (i + 7) % 255).toString(16)).slice(-2);
    }

    el("verify-panel").innerHTML =
      '<div class="verify-row">' +
        '<span class="k">字节数</span>' +
        '<span class="v">' + (h.budget.used * 4) + '</span>' +
        '<span class="tag ok">✓</span>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">sha256</span>' +
        '<span class="v">' + fakeHash + '…</span>' +
        '<button class="btn" data-copy="' + fakeHash + '">复制</button>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">' + esc(h.budget.field) + '</span>' +
        '<span class="bar"><i class="' + (over ? "over" : "") + '" style="width:' + pct + '%"></i></span>' +
        '<span class="v">' + used + ' / ' + limit + '</span>' +
        '<span class="tag ' + (over ? "warn" : "ok") + '">' + (over ? "超预算" : "✓") + '</span>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">frontmatter</span>' +
        '<span class="v">name / description / 合法</span>' +
        '<span class="tag ok">✓</span>' +
      '</div>' +
      '<p style="margin:10px 0 0;font-size:11px;color:var(--muted)">' +
        '演示数据：正式版应与 compile.py 输出逐字一致</p>';
  }

  /* ── 选中一个宿主 ── */
  function select(slug) {
    var h = HOSTS.filter(function (x) { return x.slug === slug; })[0];
    if (!h) return;
    current = h;
    renderList(el("search").value);
    renderInstall(h);
    renderContent(h);
    renderVerify(h);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  /* ── 复制（三层兜底，file:// 下也要能用） ── */
  function copyText(text, btn) {
    var label = btn.getAttribute("data-label") || btn.textContent;
    btn.setAttribute("data-label", label);

    function ok(msg) {
      btn.textContent = msg || "已复制";
      btn.classList.add("copied");
      setTimeout(function () {
        btn.textContent = label;
        btn.classList.remove("copied");
      }, 1400);
    }

    /* 层 3：手动选中，让用户自己 Ctrl+C */
    function manual() {
      var cell = btn.parentNode.querySelector(".path-val");
      if (cell) {
        var r = document.createRange();
        r.selectNodeContents(cell);
        var sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(r);
        btn.textContent = "已选中，按 Ctrl+C";
        setTimeout(function () { btn.textContent = label; }, 2600);
        return;
      }
      btn.textContent = "复制失败";
      setTimeout(function () { btn.textContent = label; }, 1400);
    }

    /* 层 2：execCommand 兜底 */
    function legacy() {
      var ok2 = false;
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.setAttribute("readonly", "");
        ta.style.cssText = "position:fixed;top:0;left:0;opacity:0;pointer-events:none";
        document.body.appendChild(ta);
        ta.select();
        ta.setSelectionRange(0, text.length);
        ok2 = document.execCommand("copy");
        document.body.removeChild(ta);
      } catch (e) {
        ok2 = false;
      }
      if (ok2) { ok(); } else { manual(); }
    }

    /* 层 1：现代 API */
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () {
        ok();
      }).catch(legacy);
    } else {
      legacy();
    }
  }

  /* ── 事件绑定 ── */
  document.addEventListener("click", function (e) {
    var item = e.target.closest ? e.target.closest(".host-item") : null;
    if (item) { select(item.getAttribute("data-slug")); return; }

    var btn = e.target.closest ? e.target.closest("[data-copy]") : null;
    if (btn) { copyText(btn.getAttribute("data-copy"), btn); }
  });

  el("search").addEventListener("input", function (e) {
    renderList(e.target.value);
  });

  /* ── 初始化 ── */
  renderList("");
  if (HOSTS.length) select(HOSTS[0].slug);
})();