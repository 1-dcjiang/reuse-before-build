(function () {
  "use strict";

  var el = function (id) { return document.getElementById(id); };
  var lastVerdict = null;

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function statusTag(status) {
    if (status === "pass") return '<span class="tag ok">PASS</span>';
    if (status === "fail") return '<span class="tag warn">FAIL</span>';
    return '<span class="tag">UNVERIFIED</span>';
  }

  function renderDetails(details) {
    if (!details || typeof details !== "object") return "";
    var keys = Object.keys(details);
    if (!keys.length) return "";
    return keys.map(function (k) {
      var val = details[k];
      var str = typeof val === "object" && val !== null ? JSON.stringify(val) : String(val);
      return '<div class="verify-row"><span class="k">' + esc(k) + '</span><span class="v">' + esc(str) + '</span></div>';
    }).join("");
  }

  function renderStaticEvidence(data) {
    if (!data || typeof data !== "object") {
      el("checks").innerHTML = '<p class="empty">未加载到 EVIDENCE 数据。</p>';
      return;
    }

    el("generated-at").textContent = data.generated_at || "—";
    el("sample-banner").style.display = data.sample ? "block" : "none";

    var repo = data.repo || {};
    var vc = repo.version_consistency || {};
    el("repo-version").innerHTML =
      esc(repo.version || "—") +
      " (" + esc(repo.tag || "—") + " · " + esc((repo.commit || "").slice(0, 12)) + ") " +
      statusTag(vc.status || "unverified");

    var checks = data.checks || [];
    el("checks").innerHTML = checks.map(function (c) {
      return '<div class="card check-card" data-check-id="' + esc(c.id) + '">' +
        '<div class="verify-row">' +
          '<span class="k">' + esc(c.label) + '</span>' +
          statusTag(c.status) +
          '<span class="v check-summary">' + esc(c.summary) + '</span>' +
        '</div>' +
        '<div class="verify-row">' +
          '<span class="k">命令</span>' +
          '<span class="v check-cmd">' + esc(c.command) + '</span>' +
        '</div>' +
        renderDetails(c.details) +
      '</div>';
    }).join("");

    var prompts = data.prompts || [];
    if (!prompts.length) {
      el("prompts-table").innerHTML = '<p class="empty">暂无提示词指纹数据。</p>';
    } else {
      el("prompts-table").innerHTML = prompts.map(function (p) {
        var tag = p.match === true
          ? '<span class="tag ok">MATCH</span>'
          : (p.match === false ? '<span class="tag warn">MISMATCH</span>' : '<span class="tag">UNVERIFIED</span>');
        return '<div class="verify-row">' +
          '<span class="k">' + esc(p.id) + ' (' + esc(p.version) + ')</span>' +
          tag +
          '<span class="v">' + esc(p.sha256) + '</span>' +
          '<span class="tag">' + esc(p.chars) + ' chars</span>' +
        '</div>';
      }).join("");
    }
  }

  /* ── 可选本机联调（仅用户点击时发同源请求，file:// 绝不发起网络请求） ── */
  function postJson(url, body) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body)
    }).then(function (r) { return r.json(); });
  }

  function bindWorkbench() {
    var btnDiscover = el("btn-discover");
    var btnExport = el("btn-export-md");
    var btnRecheck = el("btn-recheck");
    if (!btnDiscover) return;

    btnDiscover.addEventListener("click", function () {
      var need = (el("need-input").value || "").trim();
      if (!need) return;
      if (window.location.protocol === "file:") {
        el("workbench-status").textContent = "当前为 file:// 离线打开；请运行 python -m server.app 后访问 http://127.0.0.1:8787/evidence.html";
        return;
      }
      el("workbench-status").textContent = "三轮调研与六维打分中…";
      var latestResearch = null;
      postJson("/api/research", { need: need, limit: 6 }).then(function (disc) {
        latestResearch = disc;
        return postJson("/api/verdict", {
          candidates: disc.candidates || [],
          need: need,
          queries: disc.queries || []
        });
      }).then(function (res) {
        lastVerdict = res;
        btnExport.disabled = !res.markdown;
        el("workbench-status").textContent = "三轮调研与裁决完成：" + (res.verdict || "—");
        var rounds = (latestResearch && latestResearch.rounds) || {};
        var r2 = rounds.round2_ecosystem || {};
        var r3 = rounds.round3_people || {};
        var ecoCount = (r2.npm || []).length + (r2.crates || []).length + (r2.pypi || []).length;
        var peopleCount = (r3.github_issues || []).length + (r3.discussions || []).length;
        el("workbench-output").innerHTML =
          '<div class="verify-row"><span class="k">裁决</span><span class="tag ok">' + esc(res.verdict) + '</span><span class="v">' + esc(res.reason) + '</span></div>' +
          '<div class="verify-row"><span class="k">三轮覆盖</span><span class="v">轮1 GitHub: ' + esc((rounds.round1_github || {}).count || 0) + ' · 轮2 包生态: ' + esc(ecoCount) + ' · 轮3 Issue/HN: ' + esc(peopleCount) + '</span></div>' +
          '<div class="verify-row"><span class="k">首动作</span><span class="v">' + esc((res.next_action || {}).text || "") + '</span></div>';
      }).catch(function (err) {
        el("workbench-status").textContent = "调用失败：" + String(err);
      });
    });

    btnExport.addEventListener("click", function () {
      if (!lastVerdict || !lastVerdict.markdown) return;
      var blob = new Blob([lastVerdict.markdown], { type: "text/markdown;charset=utf-8" });
      var a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "verdict.md";
      a.click();
    });

    var btnAudit = el("btn-audit");
    if (btnAudit) {
      btnAudit.addEventListener("click", function () {
        var target = (el("audit-repo-input").value || "").trim();
        if (!target) return;
        if (window.location.protocol === "file:") {
          el("audit-output").textContent = "请通过本机 http://127.0.0.1:8787/evidence.html 执行深度审计。";
          return;
        }
        var body = /^[A-Za-z0-9_.-]+\/[A-Za-z0-9_.-]+$/.test(target) ? { repo: target } : { path: target };
        el("audit-output").textContent = "深度审计中…";
        postJson("/api/audit", body).then(function (res) {
          var cls = res.gate === "green" ? "ok" : (res.gate === "red" ? "warn" : "");
          var flags = (res.red_flags || []).length;
          var sigs = ((res.local && res.local.signals) || []).length;
          el("audit-output").innerHTML =
            '<div class="verify-row"><span class="k">可改性闸</span><span class="tag ' + cls + '">' + esc(res.gate) + '</span>' +
            '<span class="v">红旗: ' + esc(flags) + ' · 信号: ' + esc(sigs) + '</span></div>' +
            '<pre class="code"><div class="ln"><span>' + esc(JSON.stringify(res, null, 2)) + '</span></div></pre>';
        }).catch(function (err) {
          el("audit-output").textContent = "审计失败：" + String(err);
        });
      });
    }

    btnRecheck.addEventListener("click", function () {
      var md = (el("recheck-input").value || "").trim();
      if (!md) return;
      if (window.location.protocol === "file:") {
        el("recheck-output").textContent = "请通过本机 http://127.0.0.1:8787/evidence.html 执行回填复核。";
        return;
      }
      postJson("/api/recheck", { markdown: md }).then(function (res) {
        el("recheck-output").innerHTML =
          '<span class="tag ' + (res.stale ? "warn" : "ok") + '">' + (res.stale ? "已过期" : "仍为最新") + '</span> ' +
          esc(JSON.stringify(res.candidates || []));
      }).catch(function (err) {
        el("recheck-output").textContent = "复核失败：" + String(err);
      });
    });
  }

  if (typeof EVIDENCE !== "undefined") {
    renderStaticEvidence(EVIDENCE);
  }
  bindWorkbench();
})();
