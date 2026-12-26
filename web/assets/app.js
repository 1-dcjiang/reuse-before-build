(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };
  var current = null;
  var STALE_DAYS = 180;

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function isStaleDate(isoDate) {
    if (!isoDate) return false;
    var parsed = Date.parse(isoDate + "T00:00:00Z");
    if (isNaN(parsed)) return false;
    return (Date.now() - parsed) / 86400000 > STALE_DAYS;
  }

  /* ── 左侧列表 ── */
  function renderList(keyword) {
    var kw = (keyword || "").trim().toLowerCase();
    var list = HOSTS.filter(function (h) {
      if (!kw) return true;
      return (h.name + " " + h.slug + " " + h.class + " " + h.variant).toLowerCase().indexOf(kw) !== -1;
    });

    var ul = el("host-list");
    if (!list.length) {
      ul.innerHTML = '<li class="empty">没有匹配的宿主</li>';
      return;
    }

    ul.innerHTML = list.map(function (h) {
      var active = current && current.slug === h.slug ? " active" : "";
      var stale = isStaleDate(h.verified_at) ? ' <span class="tag warn">待复核</span>' : "";
      return '<li class="host-item' + active + '" data-slug="' + esc(h.slug) + '">' +
               '<span class="nm">' + esc(h.name) + stale + '</span>' +
               '<span class="meta">' + esc(h.class) + ' 类 · ' + esc(h.target) + '</span>' +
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
      var p = (h.paths && h.paths[o.key]) || h.target;
      return '<div class="path-row">' +
               '<span class="path-os">' + o.label + '</span>' +
               '<span class="path-val">' + esc(p) + '</span>' +
               '<button class="btn" data-copy="' + esc(p) + '">复制</button>' +
             '</div>';
    }).join("");

    var artifactPath = h.path || ("dist/" + h.slug + "/");
    var cmd = h.variant === "skill_dir"
      ? "cp -r dist/" + h.slug + "/skill " + h.target
      : (h.class === "C" || h.class === "D"
        ? "cat " + artifactPath
        : "cp " + artifactPath + " " + h.target);

    var staleBadge = isStaleDate(h.verified_at)
      ? ' · <span class="tag warn">超过 180 天待复核</span>'
      : "";

    el("install-card").innerHTML =
      rows +
      '<div class="path-row" style="margin-top:12px">' +
        '<span class="path-os">命令</span>' +
        '<span class="path-val">' + esc(cmd) + '</span>' +
        '<button class="btn" data-copy="' + esc(cmd) + '">复制</button>' +
      '</div>' +
      '<p style="margin:10px 0 0;font-size:11px;color:var(--muted)">' +
        '核对日期 ' + esc(h.verified_at) + staleBadge + ' · ' +
        '<a href="' + esc(h.source_url) + '" target="_blank" rel="noopener" style="color:var(--accent)">官方文档</a>' +
      '</p>';
  }

  /* ── 内容预览（修复 #18：按 budget.field 区分字段级 vs 全文级红标） ── */
  function renderContent(h) {
    var lines = PREVIEW_LINES[h.slug] || ["（暂无预览）"];
    var fullText = lines.join("\n");
    var limit = h.budget.limit;
    var field = h.budget.field;
    var count = 0;

    var html = lines.map(function (line, i) {
      var isOver = false;
      if (field === "description") {
        if (line.indexOf("description:") === 0) {
          isOver = line.slice("description:".length).trim().length > limit;
        }
      } else {
        count += line.length + 1;
        isOver = count > limit;
      }
      return '<div class="ln' + (isOver ? " over" : "") + '">' +
               '<span class="no">' + (i + 1) + '</span>' +
               '<span>' + esc(line) + '</span>' +
             '</div>';
    }).join("");

    var trimmedHtml = "";
    if (h.trimmed && h.trimmed.length) {
      var originals = (typeof TRIMMED_ORIGINALS !== "undefined") ? TRIMMED_ORIGINALS : {};
      var detailBlocks = h.trimmed.map(function (key) {
        var orig = originals[key];
        return orig
          ? '<pre class="code" style="margin-top:8px"><div class="ln"><span>' + esc(orig) + '</span></div></pre>'
          : '<p style="margin:6px 0">已裁剪段：' + esc(key) + '</p>';
      }).join("");
      trimmedHtml = '<details class="trimmed"><summary>为满足预算（' + esc(h.budget.limit) + ' ' + esc(h.budget.unit) +
        '），编译器自动裁剪：' + esc(h.trimmed.join(", ")) + '（点击展开查看原文）</summary>' +
        '<p style="margin:6px 0">仅裁剪示例/次要备注，六条核心不变式（RBB:INVARIANTS）与硬约束逐字节保留。</p>' +
        detailBlocks + '</details>';
    }

    var dlName = (h.path || (h.slug + ".md")).split("/").pop();
    el("content-card").innerHTML =
      '<div style="display:flex;justify-content:flex-end;gap:8px;margin-bottom:8px">' +
        '<button class="btn" data-copy="' + esc(fullText) + '">复制完整产物</button>' +
        '<button class="btn" data-download="' + esc(dlName) + '">下载产物</button>' +
      '</div>' +
      '<pre class="code">' + html + '</pre>' + trimmedHtml;
  }

  /* ── 自检块（真实编译数据） ── */
  function renderVerify(h) {
    var used = h.budget.used;
    var limit = h.budget.limit;
    var pct = Math.min(100, Math.round(used / limit * 100));
    var over = used > limit;
    var sha = h.sha256 || "unavailable";
    var bytes = typeof h.bytes === "number" ? h.bytes : 0;
    var fmLabel = h.frontmatter_valid === true
      ? "name / description / 合法"
      : (h.frontmatter_valid === false ? "frontmatter 不合法" : "无需 frontmatter（纯 Markdown/Prompt）");
    var fmClass = h.frontmatter_valid === false ? "warn" : "ok";

    el("verify-panel").innerHTML =
      '<div class="verify-row">' +
        '<span class="k">字节数</span>' +
        '<span class="v">' + esc(bytes) + '</span>' +
        '<span class="tag ok">✓</span>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">sha256</span>' +
        '<span class="v">' + esc(sha) + '</span>' +
        '<button class="btn" data-copy="' + esc(sha) + '">复制</button>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">invariants</span>' +
        '<span class="v">' + esc(h.invariants_digest || "—") + '</span>' +
        '<span class="tag ok">逐字节一致</span>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">' + esc(h.budget.field) + '</span>' +
        '<span class="bar"><i class="' + (over ? "over" : "") + '" style="width:' + pct + '%"></i></span>' +
        '<span class="v">' + used + ' / ' + limit + ' ' + esc(h.budget.unit) + '</span>' +
        '<span class="tag ' + (over ? "warn" : "ok") + '">' + (over ? "超预算" : "✓") + '</span>' +
      '</div>' +
      '<div class="verify-row">' +
        '<span class="k">frontmatter</span>' +
        '<span class="v">' + esc(fmLabel) + '</span>' +
        '<span class="tag ' + fmClass + '">' + (h.frontmatter_valid === false ? "!" : "✓") + '</span>' +
      '</div>';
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
    if (btn) { copyText(btn.getAttribute("data-copy"), btn); return; }

    var dl = e.target.closest ? e.target.closest("[data-download]") : null;
    if (dl && current) {
      var content = (PREVIEW_LINES[current.slug] || []).join("\n") + "\n";
      var blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = dl.getAttribute("data-download") || (current.slug + ".md");
      a.click();
    }
  });

  el("search").addEventListener("input", function (e) {
    renderList(e.target.value);
  });

  var quickBtn = el("quick-paste-btn");
  var quickDrawer = el("quick-paste-drawer");
  if (quickBtn && quickDrawer) {
    quickBtn.addEventListener("click", function () {
      quickDrawer.style.display = quickDrawer.style.display === "none" ? "block" : "none";
    });
  }
  if (typeof QUICK_PROMPTS !== "undefined") {
    var btnZh = el("copy-quick-zh");
    var btnEn = el("copy-quick-en");
    if (btnZh) btnZh.addEventListener("click", function () { copyText(QUICK_PROMPTS.zh, btnZh); });
    if (btnEn) btnEn.addEventListener("click", function () { copyText(QUICK_PROMPTS.en, btnEn); });
  }

  /* ── 初始化 ── */
  renderList("");
  if (HOSTS.length) select(HOSTS[0].slug);
})();
