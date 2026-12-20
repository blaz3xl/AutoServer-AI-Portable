/* AutoServer AI · Panel local (SPA bilingüe, sin dependencias). */
(function () {
  "use strict";

  var I18N = window.AS_I18N || { es: {}, en: {} };
  var $ = function (id) { return document.getElementById(id); };
  var view = $("view");

  var TOKEN = "";
  var S = {
    state: null,
    lang: "es",
    tab: "home",
    fp: "",
    poll: null,
    refreshing: false,
    booted: false,
    notifiedJob: null,
    pending: false,
    key: null,
    keyShown: false,
    models: null,
    modelsError: null,
    modelsLoading: false,
    advisor: null,
    advisorLoading: false,
    search: null,
    searching: false,
    searchQuery: "",
    hf: null,
    clientsUi: {},
    detectBusy: false,
    logs: { name: "daemon", lines: "250", auto: false, data: [], error: null, loading: false },
    modalOpen: false
  };

  // ------------------------------------------------------------------ utilidades
  function esc(s) {
    return String(s === null || s === undefined ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function t(key, vars) {
    var dict = I18N[S.lang] || I18N.es || {};
    var s = dict[key];
    if (s === undefined) s = (I18N.es || {})[key];
    if (s === undefined) return key;
    if (vars) {
      s = s.replace(/\{(\w+)\}/g, function (m, k) {
        return Object.prototype.hasOwnProperty.call(vars, k) ? esc(vars[k]) : m;
      });
    }
    return s;
  }

  function hasKey(key) {
    var dict = I18N[S.lang] || {};
    return Object.prototype.hasOwnProperty.call(dict, key);
  }

  function engineName(e) { return e === "llamacpp" ? "llama.cpp" : (e === "basalt" ? "Basalt" : String(e || "")); }

  function num(n) {
    try { return Number(n).toLocaleString(S.lang === "es" ? "es-ES" : "en-US"); } catch (e) { return String(n); }
  }

  function fmtBytes(n) {
    n = Number(n);
    if (!isFinite(n) || n <= 0) return "0 B";
    var u = ["B", "KB", "MB", "GB", "TB"];
    var i = 0;
    while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
    return (i === 0 ? Math.round(n) : (n >= 100 ? n.toFixed(0) : n.toFixed(1))) + " " + u[i];
  }

  function fmtDuration(s) {
    s = Math.max(0, Math.round(Number(s) || 0));
    if (s < 60) return s + " s";
    if (s < 3600) return Math.floor(s / 60) + " min " + (s % 60) + " s";
    if (s < 86400) return Math.floor(s / 3600) + " h " + Math.floor((s % 3600) / 60) + " min";
    return Math.floor(s / 86400) + " d " + Math.floor((s % 86400) / 3600) + " h";
  }

  function ctxText(n) {
    if (!n) return "—";
    return num(n) + " tokens";
  }

  function toast(msg, type, ms) {
    if (!msg) return;
    var el = $("toast");
    el.textContent = msg;
    el.className = "toast " + (type || "info");
    el.hidden = false;
    clearTimeout(toast._tm);
    toast._tm = setTimeout(function () { el.hidden = true; }, ms || (type === "error" ? 7500 : 4500));
  }

  function errText(e) {
    if (!e) return "";
    var msg = e.message || String(e);
    if (e.key && e.key.indexOf(".") > 0 && !msg) msg = e.key;
    if (e.detail && msg && msg.indexOf(e.detail) === -1) msg += " (" + e.detail + ")";
    return msg;
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () { return fallbackCopy(text); });
    }
    return fallbackCopy(text);
  }
  function fallbackCopy(text) {
    return new Promise(function (resolve) {
      var ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); } catch (e) {}
      document.body.removeChild(ta); resolve();
    });
  }

  // ------------------------------------------------------------------ API
  function api(op, args) {
    return fetch("/api/" + op, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Panel-Token": TOKEN },
      body: JSON.stringify(args || {}),
      cache: "no-store"
    }).then(function (res) {
      var ct = res.headers.get("Content-Type") || "";
      if (ct.indexOf("application/json") === -1) {
        return res.text().then(function () {
          var e = new Error("HTTP " + res.status);
          e.status = res.status;
          throw e;
        });
      }
      return res.json().then(function (data) {
        if (!res.ok || !data || data.ok === false) {
          var e = new Error((data && (data.error || data.error_key)) || ("HTTP " + res.status));
          e.key = data && data.error_key;
          e.detail = data && data.detail;
          e.status = res.status;
          throw e;
        }
        return data;
      });
    });
  }

  // ------------------------------------------------------------------ autenticación / arranque
  function showAuth(key, rawText) {
    var scr = $("authScreen");
    $("authTitle").textContent = t("app.title");
    $("authText").textContent = rawText || t(key || "auth.noToken");
    scr.hidden = false;
    var hasToken = !!TOKEN;
    $("authText").textContent += hasToken && key === "auth.invalid" ? "" : "";
  }

  function hideAuth() { $("authScreen").hidden = true; }

  function readToken() {
    var m = /[#&]t=([^&]+)/.exec(location.hash || "");
    if (m) {
      TOKEN = decodeURIComponent(m[1]);
      try { sessionStorage.setItem("as_panel_token", TOKEN); } catch (e) {}
      try { history.replaceState(null, "", location.pathname + location.search); } catch (e) {}
      return;
    }
    try { TOKEN = sessionStorage.getItem("as_panel_token") || ""; } catch (e) { TOKEN = ""; }
  }

  var bootAttempts = 0;
  function boot() {
    readToken();
    if (!TOKEN) { showAuth("auth.noToken"); return; }
    api("state", {}).then(function (data) {
      hideAuth();
      applyState(data.state, true);
      applyChromeLang();
      startPoll();
      startLive();
      render();
    }).catch(function (e) {
      if (e && e.status === 401) { showAuth("auth.invalid"); return; }
      bootAttempts++;
      if (bootAttempts > 40) { showAuth(null, t("auth.invalid") + (e && e.message ? " (" + e.message + ")" : "")); return; }
      showAuth(null, t("auth.waiting"));
      setTimeout(boot, 700);
    });
  }

  function applyState(st, first) {
    if (!st) return;
    var prevLang = S.lang;
    S.state = st;
    S.lang = st.lang === "en" ? "en" : "es";
    var job = st.job;
    if (job && (job.status === "done" || job.status === "error")) {
      if (first || !S.booted) {
        S.notifiedJob = job.id;
      } else if (S.notifiedJob !== job.id) {
        S.notifiedJob = job.id;
        if (job.status === "done") {
          toast(t("job.done"), "ok");
          onJobFinished(true);
        } else {
          toast(job.error_text || t("job.error"), "error", 9000);
          onJobFinished(false);
        }
      }
    }
    if (first) S.booted = true;
    if (prevLang !== S.lang) {
      S.models = null; S.modelsError = null; S.advisor = null; S.search = null; S.notifiedJob = null;
    }
  }

  function onJobFinished(ok) {
    if (S.tab === "models" || S.models !== null) loadModels(true);
    if (S.tab === "clients" && ok) { /* la detección se refresca al pulsar o al volver a la pestaña */ }
    refreshState(true, true);
  }

  function startPoll() {
    if (S.poll) clearInterval(S.poll);
    S.poll = setInterval(function () {
      if (document.hidden) return;
      refreshState(false, true);
      if (S.tab === "logs" && S.logs.auto && !document.hidden) loadLogs(true);
    }, 1600);
  }

  // ------------------------------------------------------- métricas en vivo
  function liveStat(label, value, sub, pct, title) {
    var h = '<div class="live-stat"' + (title ? ' title="' + esc(title) + '"' : "") + '>';
    h += '<div class="k">' + esc(label) + '</div><div class="v">' + esc(value) + "</div>";
    if (sub) h += '<div class="s">' + esc(sub) + "</div>";
    if (pct != null) {
      var w = Math.max(0, Math.min(100, pct));
      h += '<div class="live-meter"><i style="width:' + w.toFixed(0) + '%"></i></div>';
    }
    return h + "</div>";
  }

  function renderLive(m) {
    var bar = $("liveBar");
    if (!bar) return;
    var parts = [];
    var gpus = m.gpus || [];
    for (var i = 0; i < gpus.length; i++) {
      var g = gpus[i];
      var sub = [];
      if (g.mem_used_mb != null && g.mem_total_mb) {
        sub.push("VRAM " + (g.mem_used_mb / 1024).toFixed(1) + "/" + Math.round(g.mem_total_mb / 1024) + " GB");
      }
      if (g.temp_c != null) sub.push(Math.round(g.temp_c) + " °C");
      if (g.power_w != null) sub.push(Math.round(g.power_w) + " W");
      var title = g.clock_mhz != null ? Math.round(g.clock_mhz) + " MHz" : "";
      var label = t("live.gpu") + (gpus.length > 1 ? " " + (i + 1) : "");
      parts.push(liveStat(label, g.util_pct != null ? Math.round(g.util_pct) + " %" : "—", sub.join(" · "), g.util_pct, title));
    }
    if (m.cpu_pct != null) parts.push(liveStat(t("live.cpu"), Math.round(m.cpu_pct) + " %", "", m.cpu_pct));
    if (m.mem) {
      parts.push(liveStat(t("live.ram"), Math.round(m.mem.used_pct) + " %",
        m.mem.avail_gb + " GB " + t("live.free") + " · " + m.mem.total_gb + " GB", m.mem.used_pct));
    }
    if (m.disk) parts.push(liveStat(t("live.disk"), m.disk.free_gb + " GB " + t("live.free"), "", m.disk.used_pct));
    if (m.gen_tps != null) {
      var sub2 = m.prefill_tps != null ? t("live.prefill") + " " + m.prefill_tps + " tok/s" : "";
      parts.push(liveStat(t("live.gen"), m.gen_tps + " tok/s", sub2, null));
    }
    if (!parts.length) { bar.hidden = true; return; }
    bar.innerHTML = parts.join("");
    bar.hidden = false;
  }

  function pollLive() {
    api("metrics.live", {}).then(function (data) {
      renderLive(data.metrics || {});
    }).catch(function () { /* el panel se está reiniciando: mantener el último valor */ });
  }

  function startLive() {
    pollLive();
    if (S.liveTimer) clearInterval(S.liveTimer);
    S.liveTimer = setInterval(function () {
      if (document.hidden) return;
      pollLive();
    }, 2000);
  }

  function refreshState(force, silent) {
    if (S.refreshing || !S.state) return;
    S.refreshing = true;
    api("state", {}).then(function (data) {
      applyState(data.state, false);
      applyChromeLang();
      updateChrome();
      updateJobBar();
      if (S.tab === "logs") { S.fp = fingerprint(); return; }
      var fp = fingerprint();
      if ((force || fp !== S.fp) && canAutoRender()) render();
    }).catch(function (e) {
      if (e && e.status === 401) showAuth("auth.invalid");
    }).then(function () { S.refreshing = false; });
  }

  function fingerprint() {
    var st = S.state;
    if (!st) return "";
    var o;
    if (S.tab === "home") {
      o = { l: S.lang, s: st.server, a: st.active, ch: st.chat, t: { s: st.tunnel.status, u: st.tunnel.url, e: st.tunnel.error_key }, ln: st.lan, u: st.urls, en: st.engines, j: st.job && [st.job.id, st.job.status], k: S.keyShown && !!S.key };
    } else if (S.tab === "models") {
      o = { l: S.lang, a: st.active, ps: st.server.status, pid: st.server.pack_id, pr: st.settings.profile, cx: st.settings.context, en: st.engines, j: st.job && [st.job.id, st.job.status], sup: st.hardware.supports, m: S.models ? 1 : 0 };
    } else if (S.tab === "clients") {
      o = { l: S.lang, c: st.clients, ss: st.server.status, au: st.settings.clients, lan: st.lan.enabled, os: st.app.os };
    } else if (S.tab === "share") {
      o = { l: S.lang, ch: st.settings.chat, enc: st.chat.enabled, ur: st.urls, tu: st.tunnel, ln: st.lan, ss: st.server.status, tj: st.tools, j: st.job && [st.job.id, st.job.status] };
    } else if (S.tab === "settings") {
      o = { l: S.lang, se: st.settings, en: st.engines, ln: st.lan, a: st.app, ap: st.active, pr: st.profiles, sup: st.hardware.supports, ss: st.server.status, j: st.job && [st.job.id, st.job.status] };
    } else {
      o = { l: S.lang };
    }
    return JSON.stringify(o);
  }

  function canAutoRender() {
    if (!$("modal").hidden) return false;
    var ae = document.activeElement;
    if (!ae || !view.contains(ae)) return true;
    if (ae.tagName === "TEXTAREA") return false;
    if (ae.tagName === "SELECT") return false;
    if (ae.tagName === "INPUT") {
      var ty = (ae.type || "text").toLowerCase();
      return !(ty === "text" || ty === "number" || ty === "search" || ty === "url" || ty === "password");
    }
    return true;
  }

  // ------------------------------------------------------------------ chrome
  function applyChromeLang() {
    document.documentElement.lang = S.lang;
    document.title = t("app.title");
    var nodes = document.querySelectorAll("[data-i18n]");
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = t(nodes[i].getAttribute("data-i18n"));
    $("langBtn").textContent = t("lang.switch");
    $("jobCancel").textContent = t("job.cancel");
    var st = S.state;
    if (st) $("brandSub").textContent = "v" + st.app.version + " · " + st.app.os;
  }

  function updateChrome() {
    var st = S.state;
    if (!st) return;
    var status = st.server.status;
    var dot = $("sideDot");
    dot.className = "dot " + (status === "ready" ? "ready" : status === "starting" ? "starting" : status === "error" ? "error" : "off");
    var label = status === "ready" ? t("status.ready") : status === "starting" ? t("status.starting") : status === "error" ? t("status.error") : status === "stopping" ? t("status.stopping") : t("status.stopped");
    $("sideStatus").textContent = label;
    $("platformTag").textContent = st.app.platform;
    var hw = st.hardware || {};
    var gpus = hw.gpus || [];
    var chip = "";
    if (gpus.length) {
      var g = gpus[0];
      chip = (g.name || "GPU") + (g.vram_gb ? " · " + g.vram_gb + " GB" : "");
    } else if (hw.cpu) {
      chip = hw.cpu + (hw.ram_total_gb ? " · " + hw.ram_total_gb + " GB" : "");
    }
    $("hwChip").textContent = chip;
    $("hwChip").title = hw.summary || "";
    $("hwChip").hidden = !chip;
  }

  function jobActive() {
    var job = S.state && S.state.job;
    return !!(job && (job.status === "queued" || job.status === "running"));
  }

  function jobDis() { return jobActive() ? "disabled" : ""; }

  function updateJobBar() {
    var st = S.state;
    var bar = $("jobBar");
    var job = st && st.job;
    if (!job || !(job.status === "queued" || job.status === "running")) { bar.hidden = true; return; }
    bar.hidden = false;
    var p = st.progress || {};
    var opKey = "job." + job.op;
    var title = hasKey(opKey) ? t(opKey) : t("job.generic");
    if (p.label) title += " · " + p.label;
    $("jobTitle").textContent = title;
    var parts = [];
    if (p.file) parts.push(p.file);
    if (p.files) parts.push(t("job.file", { i: p.file_index || 1, n: p.files }));
    if (p.done && p.total) parts.push(fmtBytes(p.done) + " / " + fmtBytes(p.total));
    else if (p.total) parts.push(fmtBytes(p.total));
    if (p.speed_bps) parts.push(t("job.speed", { s: fmtBytes(p.speed_bps) }));
    if (p.eta_s !== undefined && p.eta_s !== null) parts.push(t("job.eta", { s: fmtDuration(p.eta_s) }));
    if (job.status === "queued" && !parts.length) parts.push(t("job.queued"));
    if (job.status === "running" && !parts.length) parts.push(t("job.running"));
    $("jobDetail").textContent = parts.join(" · ");
    var pct = (typeof p.percent === "number") ? Math.max(0, Math.min(100, p.percent)) : null;
    $("jobPct").textContent = pct !== null ? Math.round(pct) + "%" : "";
    var fill = $("jobFill");
    if (pct !== null) { fill.classList.remove("indeterminate"); fill.style.width = pct + "%"; }
    else { fill.classList.add("indeterminate"); fill.style.width = ""; }
  }

  // ------------------------------------------------------------------ render raíz
  function render() {
    if (!S.state) return;
    var tab = S.tab;
    $("pageTitle").textContent = t("page." + tab + ".title");
    $("pageSub").textContent = t("page." + tab + ".sub");
    var navs = document.querySelectorAll(".nav-btn");
    for (var i = 0; i < navs.length; i++) navs[i].classList.toggle("active", navs[i].getAttribute("data-tab") === tab);
    updateChrome();
    updateJobBar();
    var html = "";
    if (tab === "home") html = viewHome();
    else if (tab === "models") html = viewModels();
    else if (tab === "clients") html = viewClients();
    else if (tab === "share") html = viewShare();
    else if (tab === "settings") html = viewSettings();
    else html = viewLogs();
    view.innerHTML = html;
    if (tab === "logs") renderLogPre();
    S.fp = fingerprint();
  }

  // ------------------------------------------------------------------ vistas: piezas comunes
  function copyRow(text, extraBtn) {
    if (!text) return "";
    return '<div class="copy-row"><span class="val" title="' + esc(text) + '">' + esc(text) + "</span>" +
      '<button type="button" class="btn ghost small" data-act="copy" data-copy="' + esc(text) + '">' + esc(t("common.copy")) + "</button>" +
      (extraBtn || "") + "</div>";
  }

  function openBtn(url, label) {
    if (!url) return "";
    return '<button type="button" class="btn small" data-act="open-url" data-url="' + esc(url) + '">' + esc(label || t("common.open")) + "</button>";
  }

  function statusPill(status) {
    if (status === "ready") return '<span class="pill ok">' + esc(t("status.ready")) + "</span>";
    if (status === "starting") return '<span class="pill warn">' + esc(t("status.starting")) + "</span>";
    if (status === "error") return '<span class="pill err">' + esc(t("status.error")) + "</span>";
    if (status === "stopping") return '<span class="pill warn">' + esc(t("status.stopping")) + "</span>";
    return '<span class="pill soft">' + esc(t("status.stopped")) + "</span>";
  }

  function engineStrip(compact) {
    var st = S.state;
    var sup = st.hardware.supports || {};
    var out = ['<div class="engine-strip">'];
    var list = [
      { id: "basalt", name: "Basalt", sub: t("models.engines.basaltSub"), supported: !!sup.basalt, why: t("models.engines.needsBlackwell") },
      { id: "llamacpp", name: "llama.cpp", sub: t("models.engines.llamacppSub"), supported: sup.llamacpp !== false, why: t("models.engines.notSupported") }
    ];
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      var info = st.engines[e.id] || {};
      var installed = !!info.installed;
      var pill, actions = "";
      if (installed) {
        pill = '<span class="pill ok">' + esc(t("models.engines.installed")) + "</span>";
        var ver = e.id === "basalt" ? (info.version || "") : ((info.tag || "") + (info.variant ? " · " + info.variant : ""));
        actions = '<span class="pill soft">' + esc(ver || t("models.engines.installed")) + "</span>" +
          '<button type="button" class="btn ghost small" data-act="engine-install" data-engine="' + e.id + '" ' + jobDis() + ' title="' + esc(t("models.engines.reinstallHint")) + '">↻ ' + esc(t("models.engines.reinstall")) + "</button>";
        if (info.update_available) {
          actions += '<button type="button" class="btn primary small" data-act="engine-update" data-engine="' + e.id + '" ' + jobDis() + ">⬆ " + esc(t("models.engines.update", { tag: info.latest_tag || "" })) + "</button>";
        }
      } else if (!e.supported) {
        pill = '<span class="pill soft" title="' + esc(e.why) + '">' + esc(t("models.engines.notSupported")) + "</span>";
      } else {
        pill = '<span class="pill warn">' + esc(t("models.engines.missing")) + "</span>";
        actions = '<button type="button" class="btn primary small" data-act="engine-install" data-engine="' + e.id + '" ' + jobDis() + ">" + esc(t("common.install")) + " " + esc(e.name) + "</button>";
      }
      out.push('<div class="engine-card"><div class="grow">' +
        '<div class="name"><span class="pill engine ' + (e.id === "llamacpp" ? "llama" : "") + '">' + esc(e.name) + "</span>" + pill + "</div>" +
        '<div class="desc">' + esc(e.sub) + "</div>" +
        (actions ? '<div class="actions">' + actions + "</div>" : "") +
        "</div></div>");
    }
    out.push('<div class="row mt-sm"><button type="button" class="btn ghost small" data-act="engine-check-updates">' + esc(t("models.engines.checkUpdates")) + "</button></div>");
    out.push("</div>");
    return out.join("");
  }

  function lanCard() {
    var st = S.state;
    var lan = st.lan;
    var urls = st.urls;
    var h = '<div class="card"><div class="card-head"><div><h2>' + esc(t("home.net.title")) + "</h2></div>" +
      '<label class="switch" title="' + esc(t("home.net.share")) + '"><input type="checkbox" data-act="lan-toggle" ' + (lan.enabled ? "checked " : "") + jobDis() + '><span class="slider"></span></label></div>' +
      '<div class="row between"><span>' + esc(t("home.net.share")) + "</span></div>" +
      '<p class="small muted mt-sm">' + esc(t("home.net.hint")) + "</p>";
    if (lan.enabled) {
      if (urls.lan_v1) {
        h += '<div class="field mt"><span class="label">' + esc(t("home.net.lanUrl")) + "</span>" + copyRow(urls.lan_v1) + "</div>";
      }
      if (lan.front_active) h += '<p class="small mt-sm" style="color:var(--accent)">● ' + esc(t("status.ready")) + " · " + esc(lan.address || "") + ":" + esc(lan.port) + "</p>";
      else h += '<p class="small mt-sm muted">' + esc(t("status.starting")) + "</p>";
      if (lan.ca_exists) {
        h += '<div class="field mt"><span class="label">' + esc(t("home.net.ca")) + '</span><div class="copy-row"><span class="val" title="' + esc(lan.ca_file) + '">' + esc(lan.ca_file) + '</span><button type="button" class="btn ghost small" data-act="copy" data-copy="' + esc(lan.ca_file) + '">' + esc(t("common.copy")) + "</button></div></div>";
      }
      var fw = lan.firewall || {};
      h += '<p class="small muted mt-sm">' + esc(t("home.net.firewall")) + ": " + (fw.rule ? esc(fw.rule + " · " + (fw.subnet || "")) : esc(t("home.net.firewallNone"))) + "</p>";
    } else {
      h += '<p class="small muted mt-sm">' + esc(t("home.net.off")) + "</p>";
    }
    if (st.server.lan_error_text) h += '<div class="alert error mt-sm">' + esc(st.server.lan_error_text) + "</div>";
    h += "</div>";
    return h;
  }

  // ------------------------------------------------------------------ vista: inicio
  function viewHome() {
    var st = S.state;
    var srv = st.server;
    var act = st.active;
    var urls = st.urls;
    var h = "";
    var engine = act.engine || "basalt";
    var engInfo = st.engines[engine] || {};
    var engInst = !!engInfo.installed;
    var modelInst = !!act.installed;
    var busy = jobActive();

    if ((!modelInst || !engInst) && !busy) {
      var missing = [];
      if (!engInst) missing.push(t("home.setup.engine", { engine: engineName(engine) }));
      if (!modelInst) missing.push(t("home.setup.model", { name: act.name || act.pack_id || "" }));
      h += '<div class="card" style="border-color:#2c5a54;background:#102229">' +
        '<div class="card-head"><div class="grow"><h2>' + esc(t("home.setup.title")) + "</h2>" +
        '<p class="card-desc">' + esc(t("home.setup.text", { list: missing.join(" · ") })) + "</p></div>" +
        '<button type="button" class="btn primary big" data-act="setup-start">' + esc(t("home.setup.button")) + "</button></div>" +
        '<p class="small muted">' + esc(t("home.setup.note")) + "</p></div>";
    }

    // --- servidor
    var status = srv.status;
    var alive = !!srv.alive;
    var heroTitle = status === "ready" ? t("status.ready") : status === "starting" ? t("status.starting") : status === "error" ? t("status.error") : status === "stopping" ? t("status.stopping") : t("status.stopped");
    var modelLine = "";
    if (act.name) modelLine += act.name;
    if (engine) modelLine += (modelLine ? " · " : "") + engineName(engine);
    if (srv.context || act.context) modelLine += " · " + ctxText(srv.context || act.context);
    var actions = "";
    if (!alive) {
      actions += '<button type="button" class="btn primary" data-act="start-server" ' + jobDis() + ">" + esc(t("home.server.start")) + "</button>";
    } else {
      if (status === "ready") actions += '<button type="button" class="btn ghost" data-act="restart-server" ' + jobDis() + ">" + esc(t("home.server.restart")) + "</button>";
      actions += '<button type="button" class="btn danger" data-act="stop-server">' + esc(t("home.server.stop")) + "</button>";
    }
    h += '<div class="card">' +
      '<div class="hero"><span class="state-dot ' + esc(status) + '"></span>' +
      '<div class="grow"><div class="hero-title">' + esc(heroTitle) + '</div><div class="hero-sub">' + esc(modelLine || t("common.none")) + "</div></div>" +
      '<div class="hero-actions">' + actions + "</div></div>";

    if (status === "stopped") h += '<p class="small muted mt">' + esc(t("home.server.hintStopped")) + "</p>";
    else if (status === "starting") h += '<p class="small muted mt">' + esc(t("home.server.hintStarting")) + "</p>";
    else if (status === "error") {
      h += '<div class="alert error mt"><div class="grow">' + esc(srv.error_text || srv.error || t("job.error")) + "</div>" +
        '<button type="button" class="btn ghost small" data-act="goto-log" data-log="engine">' + esc(t("home.server.viewLogs")) + "</button></div>";
    }
    if (alive) {
      var stats = srv.stats || {};
      var last = stats.last || {};
      var tps = null;
      if (typeof last.predicted_per_second === "number" && last.predicted_per_second > 0) tps = Math.round(last.predicted_per_second) + " " + t("home.server.tokens");
      else if (last.output && last.seconds) tps = Math.round(last.output / last.seconds) + " " + t("home.server.tokens");
      h += '<div class="stats">' +
        '<div class="stat"><div class="k">' + esc(t("home.server.model")) + '</div><div class="v sm" title="' + esc(act.name || "") + '">' + esc(act.name || "—") + "</div></div>" +
        '<div class="stat"><div class="k">' + esc(t("home.server.context")) + '</div><div class="v sm">' + esc(ctxText(srv.context || act.context)) + "</div></div>" +
        '<div class="stat"><div class="k">' + esc(t("home.server.requests")) + '</div><div class="v">' + esc(num(stats.total || 0)) + "</div></div>" +
        '<div class="stat"><div class="k">' + esc(t("home.server.speed")) + '</div><div class="v sm">' + esc(tps || "—") + "</div></div>" +
        "</div>";
      if (srv.uptime) h += '<p class="small muted mt-sm">' + esc(t("home.server.uptime")) + " " + esc(fmtDuration(srv.uptime)) + " · " + esc(t("home.server.active")) + ": " + esc(num(stats.active || 0)) + "</p>";
    }
    h += "</div>";

    // --- cierre: cerrar la pestaña NO apaga el servidor; "Apagar todo" sí
    h += '<div class="row mt-sm" style="justify-content:space-between;align-items:center;gap:10px">' +
      '<span class="small dim grow">' + esc(t("home.server.tabNote")) + "</span>" +
      '<button type="button" class="btn danger small" data-act="quit-panel">' + esc(t("home.server.quitAll")) + "</button></div>";

    // --- API
    var keyVal = (S.keyShown && S.key) ? S.key : t("home.api.keyHidden");
    var apiCard = '<div class="card"><div class="card-head"><h2>' + esc(t("home.api.title")) + "</h2></div>" +
      '<div class="field"><span class="label">' + esc(t("home.api.url")) + "</span>" + copyRow(urls.local_v1) + "</div>" +
      '<div class="field mt"><span class="label">' + esc(t("home.api.alias")) + "</span>" + copyRow(srv.alias || st.settings.alias) + "</div>" +
      '<div class="field mt"><span class="label">' + esc(t("home.api.key")) + '</span><div class="copy-row">' +
      '<span class="val secret" id="keyVal">' + esc(keyVal) + "</span>" +
      '<button type="button" class="btn ghost small" data-act="key-toggle">' + esc(S.keyShown ? t("home.api.hide") : t("home.api.show")) + "</button>" +
      '<button type="button" class="btn ghost small" data-act="key-copy">' + esc(t("common.copy")) + "</button></div></div>" +
      '<div class="row mt"><button type="button" class="btn ghost small" data-act="key-rotate">' + esc(t("home.api.rotate")) + "</button></div>" +
      '<p class="small muted mt">' + esc(t("home.api.keyNote")) + "</p></div>";

    // --- chat
    var chatEnabled = st.chat.enabled !== false;
    var ready = status === "ready";
    var chatLocal = urls.chat_local;
    var shareUrl = null;
    if (st.tunnel.status === "running" && st.tunnel.url) shareUrl = st.tunnel.url;
    else if (st.lan.enabled && st.lan.front_active && urls.chat_lan) shareUrl = urls.chat_lan;
    else if (st.tunnel.status !== "running") shareUrl = urls.chat_local;
    var chatCard = '<div class="card"><div class="card-head"><h2>' + esc(t("home.chat.title")) + "</h2>" + (chatEnabled ? "" : '<span class="pill warn">' + esc(t("status.stopped")) + "</span>") + "</div>";
    if (!chatEnabled) {
      chatCard += '<div class="alert info">' + esc(t("home.chat.disabled")) + "</div>";
    } else {
      if (st.tunnel.status === "running" && st.tunnel.url) {
        chatCard += '<div class="alert ok mt-sm"><div class="grow">' + esc(t("home.chat.tunnelOn")) + "</div></div>";
      } else {
        chatCard += '<p class="small muted">' + esc(t("home.chat.tunnelOff")) + "</p>";
      }
      if (shareUrl) chatCard += '<div class="field mt">' + copyRow(shareUrl, '<button type="button" class="btn small" data-act="open-url" data-url="' + esc(chatLocal || shareUrl) + '">' + esc(t("home.chat.open")) + "</button>") + "</div>";
      if (!ready) {
        var why = t("home.chat.startServer");
        if (!modelInst) why = t("home.chat.needModel");
        else if (!engInst) why = t("home.chat.needEngine");
        else if (status === "error") why = t("home.chat.serverError");
        chatCard += '<div class="alert warn mt-sm"><div class="grow">' + esc(why) + "</div>" +
          (status === "error" ? '<button type="button" class="btn ghost small" data-act="goto-log" data-log="daemon">' + esc(t("home.server.viewLogs")) + "</button>" : "") + "</div>";
      }
    }
    chatCard += "</div>";

    h += '<div class="grid2">' + apiCard + '<div class="stack">' + lanCard() + chatCard + "</div></div>";
    return h;
  }

  // ------------------------------------------------------------------ vista: modelos
  function loadModels(force) {
    if (S.modelsLoading) return;
    S.modelsLoading = true;
    S.modelsError = null;
    if (S.tab === "models") render();
    api("models.list", {}).then(function (res) {
      S.models = res;
    }).catch(function (e) {
      if (e && e.status === 401) { showAuth("auth.invalid"); return; }
      S.modelsError = errText(e);
    }).then(function () {
      S.modelsLoading = false;
      if (S.tab === "models") render();
    });
  }

  function profileSelect() {
    var st = S.state;
    var cur = (st.settings && st.settings.profile) || "auto";
    var opts = '<option value="auto"' + (cur === "auto" ? " selected" : "") + ">" + esc(t("models.active.profileAuto")) + "</option>";
    opts += (st.profiles || []).map(function (p) {
      return '<option value="' + esc(p.key) + '"' + (p.key === cur ? " selected" : "") + ">" + esc(p.name) + " · " + esc(ctxText(p.context)) + "</option>";
    }).join("");
    return '<select class="input" id="profileSel" style="max-width:280px">' + opts + "</select>" +
      '<button type="button" class="btn small" data-act="profile-apply">' + esc(t("common.apply")) + "</button>";
  }

  function packButtons(p, source) {
    var btns = "";
    var dis = jobDis();
    if (p.active) return '<span class="pill ok">' + esc(t("models.catalog.active")) + "</span>";
    if (p.installed) {
      btns += '<button type="button" class="btn primary small" data-act="pack-activate" data-pack="' + esc(p.id) + '" ' + dis + ">" + esc(t("common.activate")) + "</button>";
      btns += '<button type="button" class="btn ghost small" data-act="pack-remove" data-pack="' + esc(p.id) + '" data-name="' + esc(p.line || p.label) + '" ' + dis + ">" + esc(t("common.remove")) + "</button>";
    } else {
      btns += '<button type="button" class="btn small" data-act="pack-install" data-pack="' + esc(p.id) + '" ' + dis + ">" + esc(t("common.install")) + "</button>";
    }
    return btns;
  }

  function viewModels() {
    var st = S.state;
    var act = st.active;
    var h = "";

    // --- modelo activo
    var engine = act.engine || "basalt";
    var engInst = !!(st.engines[engine] && st.engines[engine].installed);
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("models.active.title")) + "</h2>" +
      '<div class="model-name mt-sm">' + esc(act.name || "—") + ' <span class="pill engine ' + (engine === "llamacpp" ? "llama" : "") + '">' + esc(engineName(engine)) + "</span>" +
      (act.installed ? ' <span class="pill ok">' + esc(t("models.catalog.installed")) + "</span>" : ' <span class="pill warn">' + esc(t("models.engines.missing")) + "</span>") + "</div>" +
      (act.requirements ? '<div class="model-meta">(' + esc(act.requirements) + ")</div>" : "") +
      "</div>" +
      '<div class="field"><label>' + esc(t("models.active.profile")) + '</label><div class="row gap-sm">' + profileSelect() + "</div>" +
      (act.profile_resolved ? '<div class="small dim mt-sm">' + esc(t("models.active.profileResolved", { name: act.profile_resolved.name, ctx: ctxText(act.profile_resolved.context) })) + "</div>" : "") +
      "</div></div>" +
      '<p class="small muted">' + esc(t("models.active.profileHint")) + " " + esc(t("models.active.restart")) + "</p>";
    if (!engInst) {
      h += '<div class="alert warn mt"><div class="grow">' + esc(t("models.active.engineMissing", { engine: engineName(engine) })) + "</div>" +
        '<button type="button" class="btn primary small" data-act="engine-install" data-engine="' + esc(engine) + '" ' + jobDis() + ">" + esc(t("models.active.installEngine", { engine: engineName(engine) })) + "</button></div>";
    }
    h += "</div>";

    // --- motores
    h += '<div class="card"><div class="card-head"><h2>' + esc(t("models.engines.title")) + "</h2></div>" + engineStrip() + "</div>";

    // --- asesor
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("models.advisor.title")) + "</h2>" +
      '<p class="card-desc">' + esc(t("models.advisor.tip")) + "</p></div>" +
      '<button type="button" class="btn primary" data-act="advisor-run" ' + (S.advisorLoading ? "disabled" : "") + ">" + esc(S.advisorLoading ? t("models.advisor.loading") : t("models.advisor.button")) + "</button></div>";
    if (S.advisor) h += renderAdvisor(S.advisor);
    h += "</div>";

    // --- catálogo
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("models.catalog.title")) + "</h2>" +
      (S.models ? '<p class="card-desc">' + esc(t("models.catalog.count", { n: S.models.models.length, p: S.models.total_packs, i: S.models.installed_packs })) + "</p>" : "") +
      "</div></div>";
    if (S.modelsError) {
      h += '<div class="alert error"><div class="grow">' + esc(S.modelsError) + '</div><button type="button" class="btn ghost small" data-act="models-reload">' + esc(t("common.retry")) + "</button></div>";
    } else if (!S.models) {
      h += '<div class="row"><span class="spinner"></span><span class="muted">' + esc(t("common.loading")) + "</span></div>";
    } else {
      h += renderCatalog(S.models);
    }
    h += "</div>";

    // --- búsqueda en Internet
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("models.search.title")) + "</h2>" +
      '<p class="card-desc">' + esc(t("models.search.desc")) + "</p></div></div>" +
      '<div class="search-box"><input class="input" id="searchInput" type="search" maxlength="80" placeholder="' + esc(t("models.search.placeholder")) + '" value="' + esc(S.searchQuery) + '">' +
      '<button type="button" class="btn primary" data-act="search-run" ' + (S.searching ? "disabled" : "") + ">" + esc(S.searching ? t("models.search.searching") : t("models.search.button")) + "</button></div>" +
      '<div class="source-checks">' +
      '<label class="check"><input type="checkbox" id="srcHf" checked> ' + esc(t("models.search.hf")) + "</label>" +
      '<label class="check"><input type="checkbox" id="srcGh" checked> ' + esc(t("models.search.github")) + "</label>" +
      '<label class="check"><input type="checkbox" id="srcGo" checked> ' + esc(t("models.search.google")) + "</label>" +
      "</div>";
    if (S.search) h += renderSearch(S.search);
    h += "</div>";
    return h;
  }

  function renderAdvisor(rec) {
    var items = rec.items || [];
    var cur = [], better = [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].active) cur.push(items[i]);
      else if (items[i].fit) better.push(items[i]);
    }
    better = better.slice(0, 6);
    var h = '<p class="small muted">' + esc(rec.hardware_summary || "") + "</p>";
    function row(it) {
      var fitKey = it.fit ? (it.gpu_fit ? (it.recommended || it.score >= 70 ? "great" : "good") : "good") : (it.platform_ok ? "no" : "no");
      var fitLabel = t("models.advisor.fit." + fitKey);
      var pillCls = fitKey === "great" ? "ok" : fitKey === "good" ? "info" : fitKey === "risky" ? "warn" : "soft";
      var btns = "";
      if (!it.active) {
        if (it.installed) btns += '<button type="button" class="btn primary small" data-act="pack-activate" data-pack="' + esc(it.pack_id) + '" ' + jobDis() + ">" + esc(t("models.advisor.activate")) + "</button>";
        else btns += '<button type="button" class="btn primary small" data-act="pack-install" data-pack="' + esc(it.pack_id) + '" ' + jobDis() + ">" + esc(t("models.advisor.install")) + "</button>";
      }
      var q = (it.name || "").split(" · ")[0];
      btns += '<button type="button" class="btn ghost small" data-act="advisor-web" data-q="' + esc(q) + '">' + esc(t("models.advisor.web")) + "</button>";
      return '<div class="rec-item' + (it.active ? " current" : "") + '"><div class="rec-main">' +
        '<div class="rec-title">' + esc(it.name) + ' <span class="pill ' + pillCls + '"><span class="fit-dot ' + fitKey + '"></span>' + esc(fitLabel) + "</span>" +
        (it.recommended ? ' <span class="pill ok">' + esc(t("models.catalog.recommended")) + "</span>" : "") +
        (it.active ? ' <span class="pill ok">' + esc(t("models.catalog.active")) + "</span>" : "") + "</div>" +
        '<div class="rec-req">' + esc(it.requirements) + "</div>" +
        "</div><div class=\"pack-actions\">" + btns + "</div></div>";
    }
    h += '<div class="rec-list">';
    if (cur.length) {
      h += '<div class="label">' + esc(t("models.advisor.current")) + "</div>";
      for (var c = 0; c < cur.length; c++) h += row(cur[c]);
    }
    if (better.length) {
      h += '<div class="label mt-sm">' + esc(t("models.advisor.better")) + "</div>";
      for (var b = 0; b < better.length; b++) h += row(better[b]);
    } else {
      h += '<p class="small muted">' + esc(t("models.advisor.none")) + "</p>";
    }
    h += "</div>";
    return h;
  }

  function renderCatalog(data) {
    var st = S.state;
    var h = '<div class="stack">';
    var models = data.models || [];
    for (var i = 0; i < models.length; i++) {
      var m = models[i];
      h += '<div class="model-card"><div class="model-head"><div class="grow">' +
        '<div class="model-name">' + esc(m.family || m.id) +
        (m.has_active ? ' <span class="pill ok">' + esc(t("models.catalog.active")) + "</span>" : "") +
        (m.custom ? ' <span class="pill info">' + esc(t("models.catalog.custom")) + "</span>" : "") +
        "</div>" +
        '<div class="model-meta">' + esc([m.vendor, m.params_b ? m.params_b + "B" + (m.active_b ? " (" + m.active_b + "B)" : "") : "", m.license].filter(Boolean).join(" · ")) + "</div>" +
        (m.notes ? '<div class="model-notes">' + esc(m.notes) + "</div>" : "") +
        "</div>";
      var links = m.links || {};
      var linkBtns = "";
      if (links.huggingface) linkBtns += '<a class="btn ghost small" href="' + esc(links.huggingface) + '" target="_blank" rel="noopener noreferrer">Hugging Face</a>';
      if (links.github) linkBtns += '<a class="btn ghost small" href="' + esc(links.github) + '" target="_blank" rel="noopener noreferrer">GitHub</a>';
      h += '<div class="row gap-sm">' + linkBtns + "</div></div>";
      h += '<div class="pack-list">';
      var packs = m.packs || [];
      for (var j = 0; j < packs.length; j++) {
        var p = packs[j];
        var fit = p.fit || {};
        var fitKey = fit.fits ? "great" : (!fit.platform_ok ? "no" : "risky");
        var cls = "pack-row" + (p.active ? " active" : "") + (p.installed ? " installed" : "");
        var badges = "";
        if (p.default) badges += '<span class="pill ok">' + esc(t("models.catalog.default")) + "</span>";
        if (p.recommended) badges += '<span class="pill info">' + esc(t("models.catalog.recommended")) + "</span>";
        if (p.installed && !p.active) badges += '<span class="pill">' + esc(t("models.catalog.installed")) + "</span>";
        badges += '<span class="pill engine ' + (p.engine === "llamacpp" ? "llama" : "") + '">' + esc(engineName(p.engine)) + "</span>";
        var engineMissing = !(st.engines[p.engine] && st.engines[p.engine].installed);
        var size = p.download_bytes ? fmtBytes(p.download_bytes) : "";
        h += '<div class="' + cls + '"><div class="pack-main">' +
          '<div class="pack-line"><span class="fit-dot ' + fitKey + '" title="' + esc(t("models.advisor.fit." + (fitKey === "great" ? "great" : fitKey === "risky" ? "risky" : "no"))) + '"></span>' + esc(p.line) + "</div>" +
          '<div class="pack-sub">' + badges + (size ? '<span class="pack-size">' + esc(size) + "</span>" : "") +
          (engineMissing && !p.active ? '<span class="small" style="color:var(--warn)">' + esc(t("models.catalog.noEngine", { engine: engineName(p.engine) })) + "</span>" : "") +
          "</div></div>" +
          '<div class="pack-actions">' + packButtons(p) + "</div></div>";
      }
      h += "</div></div>";
    }
    h += "</div>";
    return h;
  }

  function renderSearch(res) {
    var h = '<div class="results">';
    // catálogo local
    h += '<div class="result-col"><h3>' + esc(t("models.search.local")) + " · " + esc((res.local || []).length) + "</h3>";
    if (res.local && res.local.length) {
      for (var i = 0; i < res.local.length && i < 8; i++) {
        var it = res.local[i];
        h += '<div class="result-item"><div class="t">' + esc(it.name) + '</div><div class="d">(' + esc(it.requirements) + ")</div>" +
          '<div class="a"><span class="pill engine ' + (it.engine === "llamacpp" ? "llama" : "") + '">' + esc(engineName(it.engine)) + "</span>" +
          (it.installed ? '<span class="pill ok">' + esc(t("models.catalog.installed")) + "</span>" : "")
          + "</div></div>";
      }
    } else h += '<p class="small muted">' + esc(t("models.search.none")) + "</p>";
    h += "</div>";

    // Hugging Face
    h += '<div class="result-col"><h3>' + esc(t("models.search.hf")) + " · " + esc((res.huggingface || []).length) + "</h3>";
    if (res.errors && res.errors.huggingface) h += '<p class="small" style="color:var(--danger)">' + esc(t("models.search.sourceError")) + "</p>";
    if (res.huggingface && res.huggingface.length) {
      for (var a = 0; a < res.huggingface.length && a < 10; a++) {
        var hf = res.huggingface[a];
        var meta = [];
        if (hf.downloads) meta.push(num(hf.downloads) + " " + t("models.search.downloads"));
        if (hf.likes) meta.push(num(hf.likes) + " " + t("models.search.likes"));
        if (hf.is_gguf) meta.push("GGUF");
        if (hf.is_basalt) meta.push("Basalt");
        h += '<div class="result-item"><div class="t">' + esc(hf.name) + '</div><div class="d">' + esc(meta.join(" · ")) + "</div>" +
          '<div class="a"><button type="button" class="btn primary tiny" data-act="search-quants" data-repo="' + esc(hf.id) + '">' + esc(t("models.search.quants")) + "</button>" +
          '<a class="btn ghost tiny" href="' + esc(hf.url) + '" target="_blank" rel="noopener noreferrer">' + esc(t("models.search.open")) + "</a></div></div>";
      }
    } else if (!(res.errors && res.errors.huggingface)) h += '<p class="small muted">' + esc(t("models.search.none")) + "</p>";
    h += "</div>";

    // GitHub + Google
    h += '<div class="result-col"><h3>' + esc(t("models.search.github")) + " · " + esc((res.github || []).length) + "</h3>";
    if (res.errors && res.errors.github) h += '<p class="small" style="color:var(--danger)">' + esc(t("models.search.sourceError")) + "</p>";
    if (res.github && res.github.length) {
      for (var g = 0; g < res.github.length && g < 6; g++) {
        var gh = res.github[g];
        h += '<div class="result-item"><div class="t">' + esc(gh.name) + '</div><div class="d">' + esc(gh.description || "") + (gh.stars ? " · ★ " + num(gh.stars) : "") + "</div>" +
          '<div class="a"><a class="btn ghost tiny" href="' + esc(gh.url) + '" target="_blank" rel="noopener noreferrer">' + esc(t("models.search.open")) + "</a></div></div>";
      }
    } else if (!(res.errors && res.errors.github)) h += '<p class="small muted">' + esc(t("models.search.none")) + "</p>";
    h += '<h3 class="mt">' + esc(t("models.search.google")) + "</h3>";
    if (res.errors && res.errors.google) h += '<p class="small" style="color:var(--danger)">' + esc(t("models.search.sourceError")) + "</p>";
    if (res.google && res.google.length) {
      for (var go = 0; go < res.google.length && go < 6; go++) {
        var gg = res.google[go];
        h += '<div class="result-item"><div class="t">' + esc(gg.name) + '</div><div class="d">' + esc(gg.description || "") + "</div>" +
          '<div class="a"><a class="btn ghost tiny" href="' + esc(gg.url) + '" target="_blank" rel="noopener noreferrer">' + esc(gg.link_only ? t("models.search.direct") : t("models.search.open")) + "</a></div></div>";
      }
    } else if (!(res.errors && res.errors.google)) h += '<p class="small muted">' + esc(t("models.search.none")) + "</p>";
    h += "</div></div>";
    return h;
  }

  // ------------------------------------------------------------------ vista: clientes
  function clientUi(name) {
    var st = S.state;
    var info = st.clients.items[name] || { options: [], portable: {}, detected: [] };
    var opts = info.options || [];
    var ui = S.clientsUi[name];
    if (!ui) {
      ui = S.clientsUi[name] = { optionId: null, projectMode: "new", project: "", newName: "", perm: "ask", effort: "default" };
    }
    if (ui.perm === undefined) ui.perm = "ask";
    if (ui.effort === undefined) ui.effort = "default";
    var exists = false;
    for (var i = 0; i < opts.length; i++) if (opts[i].id === ui.optionId) exists = true;
    if (!exists) {
      var pick = null;
      for (var p = 0; p < opts.length; p++) if (opts[p].mode === "portable") { pick = opts[p]; break; }
      if (!pick && opts.length) pick = opts[0];
      ui.optionId = pick ? pick.id : null;
    }
    return ui;
  }

  function viewClients() {
    var st = S.state;
    var items = (st.clients && st.clients.items) || {};
    var names = ["opencode", "claude", "codex"];
    var letters = { opencode: "OC", claude: "CC", codex: "CX" };
    var h = '<div class="row between"><p class="small muted grow">' + esc(t("clients.notInstalledNote")) + "</p>" +
      '<button type="button" class="btn ghost small" data-act="clients-detect" ' + (S.detectBusy ? "disabled" : "") + ">" + esc(S.detectBusy ? t("clients.detecting") : t("clients.detect")) + "</button></div>";
    for (var i = 0; i < names.length; i++) {
      var name = names[i];
      var info = items[name] || { name: name, portable: {}, detected: [], options: [] };
      var ui = clientUi(name);
      var options = info.options || [];
      var portable = info.portable || {};
      var h2 = '<div class="card"><div class="client-head">' +
        '<div class="client-icon">' + esc(letters[name]) + "</div>" +
        '<div class="client-info"><div class="client-name">' + esc(info.name || name) +
        (portable.installed ? ' <span class="pill ok">' + esc(t("clients.installedVersion", { v: portable.version || "portable" })) + "</span>" : "") + "</div>" +
        '<div class="client-desc">' + esc(t("clients.desc." + name)) + "</div></div>" +
        '<div class="pack-actions">' +
        (portable.installed
          ? (portable.update_available
            ? '<button type="button" class="btn ghost small" data-act="client-update" data-client="' + name + '" ' + jobDis() + ">" + esc(portable.latest ? t("clients.updateTo", { v: portable.latest }) : t("clients.update")) + "</button>"
            : "")
          : '<button type="button" class="btn primary small" data-act="client-install" data-client="' + name + '" ' + jobDis() + ">" + esc(t("clients.installPortable")) + "</button>") +
        "</div></div>";

      h2 += '<div class="field-title">' + esc(t("clients.howOpen")) + "</div>";
      if (options.length) {
        h2 += '<div class="option-group">';
        for (var o = 0; o < options.length; o++) {
          var opt = options[o];
          var sel = opt.id === ui.optionId;
          h2 += '<label class="radio-row' + (sel ? " sel" : "") + '"><input type="radio" name="opt-' + name + '" value="' + esc(opt.id) + '" data-act="client-opt" data-client="' + name + '"' + (sel ? " checked" : "") + ">" +
            '<span><span class="opt-label">' + esc(opt.label) + '</span><span class="opt-sub">' + (opt.mode === "portable" ? " · " + esc(t("clients.portable")) : opt.mode === "wsl" ? " · WSL" : " · " + esc(t("clients.detected"))) + "</span></span></label>";
        }
        h2 += "</div>";
        var selOpt = null;
        for (var s2 = 0; s2 < options.length; s2++) if (options[s2].id === ui.optionId) selOpt = options[s2];
        if (selOpt && selOpt.mode === "wsl") h2 += '<p class="small mt-sm" style="color:var(--warn)">' + esc(t("clients.wslNote")) + "</p>";
        h2 += '<p class="small mt-sm muted">' + esc(t("clients.isolatedNote")) + "</p>";
      } else {
        h2 += '<p class="small muted">' + esc(t("clients.noOptions")) + "</p>";
      }

      h2 += '<div class="field-title">' + esc(t("clients.projectTitle")) + "</div>";
      h2 += '<div class="option-group">' +
        '<label class="radio-row' + (ui.projectMode === "new" ? " sel" : "") + '"><input type="radio" name="pmode-' + name + '" value="new" data-act="client-pmode" data-client="' + name + '"' + (ui.projectMode === "new" ? " checked" : "") + '><span><span class="opt-label">' + esc(t("clients.projectNew")) + '</span><span class="opt-sub"> · ' + esc(t("clients.projectNewHint", { dir: st.projects_dir })) + "</span></span></label>" +
        '<label class="radio-row' + (ui.projectMode === "existing" ? " sel" : "") + '"><input type="radio" name="pmode-' + name + '" value="existing" data-act="client-pmode" data-client="' + name + '"' + (ui.projectMode === "existing" ? " checked" : "") + '><span><span class="opt-label">' + esc(t("clients.projectExisting")) + "</span></span></label>" +
        "</div>";
      if (ui.projectMode === "new") {
        h2 += '<div class="field mt-sm"><label>' + esc(t("clients.projectNewName")) + '</label><input class="input" type="text" maxlength="80" data-field="newName" data-client="' + name + '" placeholder="' + esc(t("clients.projectNewPh")) + '" value="' + esc(ui.newName) + '"></div>';
      } else {
        var browse = "";
        if (st.app.os === "windows") browse = '<button type="button" class="btn ghost small" data-act="client-browse" data-client="' + name + '">' + esc(t("clients.projectPick")) + "</button>";
        h2 += '<div class="field mt-sm"><label>' + esc(t("clients.projectPath")) + '</label><div class="input-group"><input class="input" type="text" maxlength="400" data-field="project" data-client="' + name + '" placeholder="' + esc(t("clients.projectPh")) + '" value="' + esc(ui.project) + '">' + browse + "</div>" +
          (st.app.os === "windows" ? "" : '<span class="small dim">' + esc(t("clients.projectPickUnsupported")) + "</span>") + "</div>";
      }

      // Opciones de apertura: permisos (YOLO/bypass/auto-aprobar) y esfuerzo de razonamiento
      h2 += '<div class="field-title">' + esc(t("clients.launchOptions")) + "</div>";
      h2 += '<div class="row mt-sm">';
      var permOpts = name === "claude"
        ? [["ask", t("clients.perm.ask")], ["bypass", t("clients.perm.bypass")]]
        : name === "codex"
          ? [["ask", t("clients.perm.ask")], ["yolo", t("clients.perm.yolo")]]
          : [["ask", t("clients.perm.ask")], ["auto", t("clients.perm.auto")]];
      h2 += '<div class="field grow"><label>' + esc(t("clients.perm")) + '</label><select class="input" data-act="client-perm" data-client="' + name + '">';
      for (var pi = 0; pi < permOpts.length; pi++) {
        h2 += '<option value="' + esc(permOpts[pi][0]) + '"' + (ui.perm === permOpts[pi][0] ? " selected" : "") + ">" + esc(permOpts[pi][1]) + "</option>";
      }
      h2 += "</select></div>";
      if (name !== "claude") {
        var effOpts = name === "opencode" ? ["low", "high"] : ["low", "medium", "high"];
        h2 += '<div class="field grow"><label>' + esc(t("clients.effort")) + '</label><select class="input" data-act="client-effort" data-client="' + name + '">';
        h2 += '<option value="default"' + (ui.effort === "default" ? " selected" : "") + ">" + esc(t("clients.effort.default")) + "</option>";
        for (var ei = 0; ei < effOpts.length; ei++) {
          h2 += '<option value="' + effOpts[ei] + '"' + (ui.effort === effOpts[ei] ? " selected" : "") + ">" + esc(t("clients.effort." + effOpts[ei])) + "</option>";
        }
        h2 += "</select></div>";
      }
      h2 += "</div>";

      var srvReady = st.server.alive && st.server.status === "ready";
      h2 += '<div class="row mt-lg between"><div class="grow">' +
        (srvReady ? "" : '<span class="small" style="color:var(--warn)">' + esc(t("clients.needServer")) + "</span>") +
        '</div><button type="button" class="btn primary" data-act="client-launch" data-client="' + name + '" ' + (srvReady && options.length && !jobActive() ? "" : "disabled") + ">" + esc(t("clients.launch", { client: info.name || name })) + "</button></div>" +
        "</div>";
      h += h2;
    }
    h += '<div class="card flat"><label class="check"><input type="checkbox" data-act="client-autoupdate"' + (st.settings.clients && st.settings.clients.auto_update !== false ? " checked" : "") + "> " + esc(t("clients.autoUpdate")) + "</label></div>";
    return h;
  }

  // ------------------------------------------------------------------ vista: compartir
  function viewShare() {
    var st = S.state;
    var chat = st.settings.chat || {};
    var urls = st.urls;
    var tun = st.tunnel;
    var h = "";

    var ready = st.server.status === "ready";
    // --- chat
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("share.chat.title")) + "</h2>" +
      '<p class="card-desc">' + esc(t("share.chat.desc")) + "</p></div>" +
      '<label class="switch" title="' + esc(t("share.chat.enabled")) + '"><input type="checkbox" data-act="chat-enabled"' + (st.chat.enabled !== false ? " checked" : "") + '><span class="slider"></span></label></div>';
    h += '<div class="field"><span class="label">' + esc(t("share.chat.local")) + "</span>" + (urls.chat_local && ready ? copyRow(urls.chat_local, openBtn(urls.chat_local, t("share.chat.open"))) : '<span class="small muted">' + esc(t("share.chat.linkUnavailable")) + "</span>") + "</div>";
    if (st.lan.enabled && urls.chat_lan) {
      h += '<div class="field mt"><span class="label">' + esc(t("share.chat.lan")) + "</span>" + (ready ? copyRow(urls.chat_lan, openBtn(urls.chat_lan, t("share.chat.open"))) : '<span class="small muted">' + esc(t("share.chat.linkUnavailable")) + "</span>") + "</div>";
    }
    if (tun.status === "running" && tun.url) {
      h += '<div class="field mt"><span class="label">' + esc(t("share.chat.tunnel")) + "</span>" + copyRow(tun.url, openBtn(tun.url, t("share.chat.open"))) + "</div>";
    }
    h += '<div class="row mt"><button type="button" class="btn ghost small" data-act="chat-rotate">' + esc(t("share.chat.rotate")) + "</button></div>";
    h += '<hr class="hr">';
    h += '<div class="field"><label>' + esc(t("share.chat.promptTitle")) + '</label><textarea class="input" id="chatPrompt" maxlength="8000" rows="3" placeholder="' + esc(t("share.chat.promptPh")) + '">' + esc(chat.system_prompt || "") + "</textarea></div>";
    h += '<div class="row mt between"><div class="field" style="max-width:260px"><label>' + esc(t("share.chat.maxTokens")) + '</label><input class="input" id="chatMaxTokens" type="number" min="64" max="4096" step="64" value="' + esc(chat.max_tokens || 1024) + '"></div>' +
      '<button type="button" class="btn primary" data-act="chat-save" style="align-self:flex-end">' + esc(t("share.chat.save")) + "</button></div>";
    h += '<p class="small muted mt-sm">' + esc(t("share.chat.limits")) + "</p></div>";

    // --- túnel
    var statusLabel, pillCls;
    if (tun.status === "running") { statusLabel = t("status.ready"); pillCls = "ok"; }
    else if (tun.status === "starting" || tun.status === "pending" || tun.status === "stopping") { statusLabel = t("share.tunnel.preparing"); pillCls = "warn"; }
    else if (tun.status === "error") { statusLabel = t("status.error"); pillCls = "err"; }
    else { statusLabel = t("status.stopped"); pillCls = "soft"; }
    h += '<div class="card"><div class="card-head"><div class="grow"><h2>' + esc(t("share.tunnel.title")) + "</h2>" +
      '<p class="card-desc">' + esc(t("share.tunnel.desc")) + "</p></div>" +
      '<span class="pill ' + pillCls + '">' + esc(statusLabel) + "</span></div>";
    if (!tun.installed) {
      h += '<div class="row between"><span class="small muted">' + esc(t("share.tunnel.needServer").replace(/^.*$/, "")) + "</span>" +
        '<button type="button" class="btn primary" data-act="tunnel-install" ' + jobDis() + ">" + esc(t("share.tunnel.install")) + "</button></div>";
    } else {
      var tunnelOn = !!chat.tunnel;
      h += '<div class="row between"><label class="check"><input type="checkbox" data-act="tunnel-toggle"' + (tunnelOn ? " checked" : "") + "> " + esc(t("share.tunnel.enable")) + "</label>" +
        '<span class="small muted">' + esc(t("share.tunnel.installed")) + "</span></div>";
      if (!ready && !tunnelOn) h += '<p class="small muted mt-sm">' + esc(t("share.tunnel.needServer")) + "</p>";
      else if (!ready && tunnelOn) h += '<p class="small muted mt-sm">' + esc(t("share.tunnel.waiting")) + "</p>";
      if (tun.status === "running" && tun.url) {
        h += '<div class="field mt"><span class="label">' + esc(t("share.chat.tunnel")) + "</span>" + copyRow(tun.url, openBtn(tun.url, t("share.chat.open"))) + "</div>";
      }
      if (tun.status === "error") {
        h += '<div class="alert error mt"><div class="grow">' + esc(tun.error_text || tun.error || t("status.error")) +
          (tun.error_key === "missing" ? '<div class="small mt-sm">' + esc(t("share.tunnel.install")) + "</div>" : "") + "</div>" +
          (tun.error_key === "missing"
            ? '<button type="button" class="btn primary small" data-act="tunnel-install" ' + jobDis() + ">" + esc(t("share.tunnel.install")) + "</button>"
            : '<button type="button" class="btn ghost small" data-act="tunnel-retry" ' + jobDis() + ">" + esc(t("common.retry")) + "</button>") + "</div>";
      }
      if (tun.status === "starting" || tun.status === "pending") {
        h += '<div class="row mt-sm"><span class="spinner"></span><span class="small muted">' + esc(t("share.tunnel.preparing")) + "</span></div>";
      }
    }
    h += '<p class="small muted mt">' + esc(t("share.tunnel.note")) + "</p></div>";

    // --- LAN
    h += "<h2>" + esc(t("share.lan.title")) + "</h2>" + lanCard();
    return h;
  }

  // ------------------------------------------------------------------ vista: ajustes
  function viewSettings() {
    var st = S.state;
    var cfg = st.settings;
    var h = "";
    h += '<div class="grid2">';
    // idioma
    h += '<div class="card"><div class="card-head"><div><h2>' + esc(t("settings.lang.title")) + "</h2>" +
      '<p class="card-desc">' + esc(t("settings.lang.note")) + "</p></div></div>" +
      '<div class="row">' +
      '<button type="button" class="btn ' + (S.lang === "es" ? "primary" : "ghost") + '" data-act="set-lang" data-lang="es">Español</button>' +
      '<button type="button" class="btn ' + (S.lang === "en" ? "primary" : "ghost") + '" data-act="set-lang" data-lang="en">English</button>' +
      "</div></div>";
    // servidor
    var prof = cfg.profile || "auto";
    var reasoning = cfg.reasoning === "low" ? "low" : "high";
    var visionVal = ["off", "dynamic", "cpu"].indexOf(String(cfg.vision === undefined || cfg.vision === null ? "off" : cfg.vision)) >= 0
      ? String(cfg.vision === undefined || cfg.vision === null ? "off" : cfg.vision) : "off";
    var profSel = '<option value="auto"' + (prof === "auto" ? " selected" : "") + ">" + esc(t("models.active.profileAuto")) + "</option>" +
      (st.profiles || []).map(function (p) {
        return '<option value="' + esc(p.key) + '"' + (p.key === prof ? " selected" : "") + ">" + esc(p.name) + " · " + esc(ctxText(p.context)) + "</option>";
      }).join("");
    h += '<div class="card"><div class="card-head"><div><h2>' + esc(t("settings.server.title")) + "</h2></div></div>" +
      '<div class="field"><label>' + esc(t("settings.server.profile")) + '</label><select class="input" id="setProfile">' + profSel + "</select></div>" +
      '<div class="field mt"><label>' + esc(t("settings.server.reasoning")) + '</label><select class="input" id="setReasoning">' +
      '<option value="high"' + (reasoning === "high" ? " selected" : "") + ">" + esc(t("settings.server.reasoningHigh")) + "</option>" +
      '<option value="low"' + (reasoning === "low" ? " selected" : "") + ">" + esc(t("settings.server.reasoningLow")) + "</option>" +
      '</select><span class="small dim">' + esc(t("settings.server.reasoningHint")) + "</span></div>" +
      '<div class="field mt"><label>' + esc(t("settings.server.vision")) + '</label><select class="input" id="setVision">' +
      '<option value="off"' + (visionVal === "off" ? " selected" : "") + ">" + esc(t("settings.server.visionOff")) + "</option>" +
      '<option value="dynamic"' + (visionVal === "dynamic" ? " selected" : "") + ">" + esc(t("settings.server.visionDynamic")) + "</option>" +
      '<option value="cpu"' + (visionVal === "cpu" ? " selected" : "") + ">" + esc(t("settings.server.visionCpu")) + "</option>" +
      '</select><span class="small dim">' + esc(t("settings.server.visionHint")) + "</span></div>" +
      '<div class="field mt"><label>' + esc(t("settings.server.alias")) + '</label><input class="input" id="setAlias" type="text" maxlength="40" value="' + esc(cfg.alias || "") + '"><span class="small dim">' + esc(t("settings.server.aliasHint")) + "</span></div>" +
      '<div class="field mt"><label>' + esc(t("settings.server.context")) + '</label><input class="input" id="setContext" type="number" min="4096" max="1048576" step="1024" value="' + esc(cfg.context || "") + '" placeholder="' + esc(t("common.auto") + " · " + ctxText(st.active.context)) + '"><span class="small dim">' + esc(t("settings.server.contextHint")) + "</span></div>" +
      '<div class="field mt"><label>' + esc(t("settings.server.port")) + '</label><input class="input" id="setPort" type="number" min="1024" max="65535" step="1" value="' + esc(cfg.port || 8080) + '"><span class="small dim">' + esc(t("settings.server.portHint")) + "</span></div>" +
      '<div class="row mt"><button type="button" class="btn primary" data-act="settings-save-server">' + esc(t("settings.server.save")) + "</button></div></div>";
    h += "</div>";

    // clientes
    h += '<div class="card"><div class="card-head"><h2>' + esc(t("tab.clients")) + "</h2></div>" +
      '<label class="check"><input type="checkbox" data-act="client-autoupdate"' + (cfg.clients && cfg.clients.auto_update !== false ? " checked" : "") + "> " + esc(t("clients.autoUpdate")) + "</label></div>";

    // motores
    h += '<div class="card"><div class="card-head"><h2>' + esc(t("models.engines.title")) + "</h2></div>" + engineStrip() +
      '<div class="field mt-sm"><label class="check"><input type="checkbox" data-act="engine-autoupdate"' + (cfg.engines && cfg.engines.auto_update ? " checked" : "") + "> " + esc(t("settings.engines.autoUpdate")) + "</label>" +
      '<span class="small dim">' + esc(t("settings.engines.autoUpdateHint")) + "</span></div></div>";

    // seguridad
    var fw = st.lan.firewall || {};
    h += '<div class="card"><div class="card-head"><h2>' + esc(t("settings.security.title")) + "</h2></div>" +
      '<div class="field"><span class="label">' + esc(t("settings.security.firewall")) + "</span>" +
      '<div class="row between"><span class="mono small">' + esc(fw.rule ? fw.rule + " · " + (fw.subnet || "") : t("home.net.firewallNone")) + "</span>" +
      (fw.rule ? '<button type="button" class="btn danger small" data-act="firewall-remove">' + esc(t("settings.security.firewallRemove")) + "</button>" : "") +
      "</div></div>" +
      '<div class="field mt"><span class="label">' + esc(t("settings.security.ca")) + "</span>" +
      (st.lan.ca_exists ? copyRow(st.lan.ca_file) : '<span class="small muted">—</span>') + "</div>" +
      '<div class="field mt"><span class="label">' + esc(t("settings.security.root")) + "</span>" + copyRow(st.app.root) + "</div>" +
      '<p class="small muted mt">' + esc(t("settings.security.portable")) + "</p>" +
      '<div class="row mt"><button type="button" class="btn danger" data-act="quit-panel">' + esc(t("settings.security.quit")) + "</button>" +
      '<span class="small dim">' + esc(t("settings.security.quitNote")) + "</span></div></div>";

    // acerca de
    var hw = st.hardware || {};
    h += '<div class="card"><div class="card-head"><h2>' + esc(t("settings.about.title")) + "</h2></div>" +
      '<div class="stats" style="margin-top:0">' +
      '<div class="stat"><div class="k">' + esc(t("settings.about.version")) + '</div><div class="v sm">' + esc(st.app.version) + "</div></div>" +
      '<div class="stat"><div class="k">' + esc(t("settings.about.platform")) + '</div><div class="v sm">' + esc(st.app.platform) + "</div></div>" +
      '<div class="stat"><div class="k">' + esc(t("settings.about.wsl")) + '</div><div class="v sm">' + esc(st.app.wsl ? t("settings.about.wslYes") : t("settings.about.wslNo")) + "</div></div>" +
      '<div class="stat"><div class="k">' + esc(t("settings.about.hardware")) + '</div><div class="v sm">' + esc((hw.gpus && hw.gpus.length) ? hw.gpus[0].name : hw.cpu || "—") + "</div></div>" +
      "</div>" +
      '<p class="small muted mt">' + esc(hw.summary || "") + "</p></div>";
    return h;
  }

  // ------------------------------------------------------------------ vista: registro
  function viewLogs() {
    var L = S.logs;
    var opts = ["daemon", "engine", "gateway", "tunnel", "worker", "panel", "daemon.out", "worker.out"];
    var optHtml = opts.map(function (o) {
      return '<option value="' + o + '"' + (o === L.name ? " selected" : "") + ">" + esc(t("logs." + o)) + "</option>";
    }).join("");
    var linesHtml = ["100", "250", "500", "1000"].map(function (n) {
      return '<option value="' + n + '"' + (n === L.lines ? " selected" : "") + ">" + n + "</option>";
    }).join("");
    return '<div class="card"><div class="log-toolbar">' +
      '<div class="field"><label>' + esc(t("logs.log")) + '</label><select class="input" id="logName" style="min-width:230px">' + optHtml + "</select></div>" +
      '<div class="field"><label>' + esc(t("logs.lines")) + '</label><select class="input" id="logLines">' + linesHtml + "</select></div>" +
      '<label class="check" style="padding-bottom:9px"><input type="checkbox" id="logAuto"' + (L.auto ? " checked" : "") + "> " + esc(t("logs.auto")) + "</label>" +
      '<button type="button" class="btn" data-act="log-refresh">' + esc(t("logs.refresh")) + "</button>" +
      '<button type="button" class="btn ghost" data-act="log-copy">' + esc(t("logs.copy")) + "</button>" +
      "</div>" +
      '<pre class="log-pre mt" id="logPre"></pre></div>';
  }

  function renderLogPre() {
    var pre = $("logPre");
    if (!pre) return;
    var L = S.logs;
    if (L.error) pre.textContent = L.error;
    else if (L.data && L.data.length) pre.textContent = L.data.join("\n");
    else pre.textContent = L.loading ? t("common.loading") : t("logs.empty");
    pre.scrollTop = pre.scrollHeight;
  }

  function loadLogs(silent) {
    var L = S.logs;
    if (L.loading) return;
    L.loading = true;
    if (!silent) renderLogPre();
    api("logs", { name: L.name, lines: parseInt(L.lines, 10) || 250 }).then(function (res) {
      L.data = res.lines || [];
      L.error = null;
    }).catch(function (e) {
      L.error = errText(e);
    }).then(function () {
      L.loading = false;
      if (S.tab === "logs") renderLogPre();
    });
  }

  // ------------------------------------------------------------------ modal
  function showModal(title, bodyHtml) {
    $("modalTitle").textContent = title;
    $("modalBody").innerHTML = bodyHtml;
    $("modal").hidden = false;
    S.modalOpen = true;
  }
  function closeModal() {
    $("modal").hidden = true;
    S.modalOpen = false;
    S.hf = null;
  }

  function openQuantsModal(repo) {
    S.hf = { repo: repo, loading: true, data: null, error: null };
    showModal(t("models.search.quantsTitle"), '<div class="row"><span class="spinner"></span><span class="muted">' + esc(t("common.loading")) + "</span></div>");
    api("model.hf_quants", { repo: repo }).then(function (res) {
      if (!S.hf || S.hf.repo !== repo) return;
      S.hf = { repo: repo, loading: false, data: res, error: null };
      renderQuantsModal();
    }).catch(function (e) {
      if (!S.hf || S.hf.repo !== repo) return;
      S.hf = { repo: repo, loading: false, data: null, error: errText(e) };
      renderQuantsModal();
    });
  }

  function renderQuantsModal() {
    if (!S.hf || !S.modalOpen) return;
    var H = S.hf;
    var body = $("modalBody");
    if (H.loading) { body.innerHTML = '<div class="row"><span class="spinner"></span><span class="muted">' + esc(t("common.loading")) + "</span></div>"; return; }
    if (H.error) { body.innerHTML = '<div class="alert error">' + esc(H.error) + "</div>"; return; }
    var d = H.data;
    var quants = d.quants || [];
    var html = '<div class="row between"><span class="mono small">' + esc(d.repo) + " · " + esc(d.model_type) + '</span><a class="btn ghost small" href="' + esc(d.url) + '" target="_blank" rel="noopener noreferrer">Hugging Face ↗</a></div>';
    if (!quants.length) {
      html += '<p class="muted mt">' + esc(t("models.search.none")) + "</p>";
    } else {
      html += '<div class="rec-list">';
      for (var i = 0; i < quants.length; i++) {
        var q = quants[i];
        html += '<div class="rec-item"><div class="rec-main"><div class="rec-title">' + esc(q.label) +
          (q.installed ? ' <span class="pill ok">' + esc(t("models.search.installed")) + "</span>" : "") +
          (q.registered && !q.installed ? ' <span class="pill info">' + esc(t("models.search.custom")) + "</span>" : "") +
          "</div>" +
          '<div class="rec-req">' + esc(q.requirements_text) + "</div>" +
          '<div class="rec-req">' + esc(fmtBytes(q.download_bytes) + " · " + t("job.file", { i: 1, n: q.file_count }).replace("1", "").replace("de", "").replace("of", "").trim()) + "</div></div>" +
          '<div class="pack-actions">' + (q.installed ? "" : '<button type="button" class="btn primary small" data-act="hf-install" data-repo="' + esc(d.repo) + '" data-quant="' + esc(q.id) + '" ' + jobDis() + ">" + esc(t("models.search.install")) + "</button>") + "</div></div>";
      }
      html += "</div>";
    }
    body.innerHTML = html;
  }

  // ------------------------------------------------------------------ acciones
  function withPending(fn) {
    return function () {
      if (S.pending) return;
      S.pending = true;
      Promise.resolve().then(fn).catch(function (e) {
        if (e && e.status === 401) showAuth("auth.invalid");
        else toast(errText(e), "error");
      }).then(function () { S.pending = false; });
    };
  }

  function doAction(act, el) {
    var d = el.dataset;
    switch (act) {
      case "copy": {
        var text = d.copy || "";
        copyText(text).then(function () {
          var old = el.textContent;
          el.textContent = t("common.copied");
          setTimeout(function () { el.textContent = old; }, 1300);
        });
        return;
      }
      case "open-url": {
        if (d.url) window.open(d.url, "_blank", "noopener,noreferrer");
        return;
      }
      case "gotolog": return;
      case "goto-log": {
        S.tab = "logs";
        if (d.log) S.logs.name = d.log;
        render();
        loadLogs();
        return;
      }
      case "start-server": return withPending(function () {
        return api("server.start", {}).then(function (res) { toast(res.text || t("ok.started") || t("job.running"), "ok"); return refreshState(true, true); });
      })();
      case "stop-server": return withPending(function () {
        return api("server.stop", {}).then(function (res) { toast(res.text || t("job.done"), "info"); return refreshState(true, true); });
      })();
      case "restart-server": return withPending(function () {
        return api("server.restart", {}).then(function (res) { toast(res.text || t("job.running"), "info"); return refreshState(true, true); });
      })();
      case "setup-start": return withPending(function () {
        return api("setup.start", {}).then(function (res) {
          if (res.job) toast(t("job.setup") + "…", "info");
          else toast(res.text || t("job.running"), "ok");
          return refreshState(true, true);
        });
      })();
      case "key-toggle": {
        if (S.keyShown) { S.keyShown = false; render(); return; }
        return withPending(function () {
          return api("key.get", {}).then(function (res) { S.key = res.key; S.keyShown = true; render(); });
        })();
      }
      case "key-copy": return withPending(function () {
        var p = S.key ? Promise.resolve(S.key) : api("key.get", {}).then(function (res) { S.key = res.key; return S.key; });
        return p.then(function (k) {
          return copyText(k).then(function () {
            var old = el.textContent; el.textContent = t("common.copied");
            setTimeout(function () { el.textContent = old; }, 1300);
          });
        });
      })();
      case "key-rotate": {
        if (!window.confirm(t("confirm.rotateKey"))) return;
        return withPending(function () {
          return api("key.rotate", {}).then(function (res) {
            S.key = null; S.keyShown = false;
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "profile-apply": {
        var sel = $("profileSel");
        if (!sel) return;
        var val = sel.value;
        if (val === (S.state.settings.profile || "auto")) { toast(t("job.done"), "info", 1600); return; }
        if (S.state.server.alive && !window.confirm(t("confirm.restartProfile"))) { render(); return; }
        return withPending(function () {
          return api("settings.set", { profile: val }).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "engine-install": {
        var eng = d.engine;
        if (!window.confirm(t("confirm.engineInstall", { engine: engineName(eng) }))) return;
        return withPending(function () {
          return api("engines.install", { engine: eng }).then(function (res) {
            if (res.job) toast(t("job." + "install_engine") + "…", "info");
            return refreshState(true, true);
          });
        })();
      }
      case "engine-check-updates": {
        return withPending(function () {
          return api("engines.updates", { force: true }).then(function (res) {
            var u = res.updates || {}, names = [];
            for (var k in u) {
              if (u[k] && u[k].update) names.push(engineName(k) + (u[k].latest_tag ? " " + u[k].latest_tag : ""));
            }
            toast(names.length ? t("models.engines.updatesFound", { list: names.join(", ") }) : t("models.engines.updatesNone"), "ok", 7000);
            return refreshState(true, true);
          });
        })();
      }
      case "engine-update": {
        var engU = d.engine;
        if (!window.confirm(t("confirm.engineUpdate", { engine: engineName(engU) }))) return;
        return withPending(function () {
          return api("engines.update", { engine: engU }).then(function (res) {
            if (res.job) toast(t("job.update_engine") + "…", "info");
            return refreshState(true, true);
          });
        })();
      }
      case "advisor-run": {
        if (S.advisorLoading) return;
        S.advisorLoading = true; render();
        api("advisor.recommend", { refresh: true }).then(function (res) {
          S.advisor = res; S.advisorLoading = false;
          if (S.tab === "models") render();
        }).catch(function (e) {
          S.advisorLoading = false; if (S.tab === "models") render();
          toast(errText(e), "error");
        });
        return;
      }
      case "pack-install": {
        return withPending(function () {
          return api("model.install", { pack_id: d.pack }).then(function (res) {
            toast(t("job.install_pack") + "…", "info");
            S.models = null;
            return refreshState(true, true);
          });
        })();
      }
      case "pack-activate": {
        if (!window.confirm(t("confirm.changeModel", { name: d.name || d.pack }))) return;
        return withPending(function () {
          return api("model.activate", { pack_id: d.pack }).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            S.models = null; S.advisor = null;
            if (S.tab === "models") loadModels(true);
            return refreshState(true, true);
          });
        })();
      }
      case "pack-remove": {
        if (!window.confirm(t("confirm.removePack", { name: d.name || d.pack }))) return;
        return withPending(function () {
          return api("model.remove", { pack_id: d.pack }).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            S.models = null; S.advisor = null;
            if (S.tab === "models") loadModels(true);
            return refreshState(true, true);
          });
        })();
      }
      case "models-reload": loadModels(true); return;
      case "advisor-web": {
        var q = d.q || "";
        S.searchQuery = q;
        runSearch(q);
        return;
      }
      case "search-run": {
        var inp = $("searchInput");
        var qq = inp ? inp.value.trim() : "";
        if (qq.length < 2) { toast(t("err.invalid") || t("common.error"), "error"); return; }
        S.searchQuery = qq;
        runSearch(qq);
        return;
      }
      case "search-quants": openQuantsModal(d.repo); return;
      case "hf-install": {
        if (!window.confirm(t("confirm.installHf"))) return;
        var repo = d.repo, quant = d.quant;
        closeModal();
        return withPending(function () {
          return api("model.install_hf", { repo: repo, quant_id: quant }).then(function (res) {
            toast(t("job.install_hf_quant") + "…", "info");
            S.models = null;
            return refreshState(true, true);
          });
        })();
      }
      case "client-install": {
        var cname = d.client;
        var label = (S.state.clients.items[cname] && S.state.clients.items[cname].name) || cname;
        if (!window.confirm(t("confirm.clientInstall", { client: label }))) return;
        return withPending(function () {
          return api("clients.install", { client: cname }).then(function () {
            toast(t("job.install_client") + "…", "info");
            return refreshState(true, true);
          });
        })();
      }
      case "client-update": {
        return withPending(function () {
          return api("clients.update", { client: d.client }).then(function () {
            toast(t("job.update_client") + "…", "info");
            return refreshState(true, true);
          });
        })();
      }
      case "clients-detect": {
        if (S.detectBusy) return;
        S.detectBusy = true; render();
        api("clients.detect", {}).then(function (res) {
          if (S.state && res.clients) S.state.clients = res.clients;
          S.detectBusy = false;
          if (S.tab === "clients") render();
        }).catch(function (e) {
          S.detectBusy = false; if (S.tab === "clients") render();
          toast(errText(e), "error");
        });
        return;
      }
      case "client-browse": {
        if (S.pending) { toast(t("clients.waitPrev"), "info"); return; }
        var ui = clientUi(d.client);
        return withPending(function () {
          return api("clients.pick_folder", { initial: ui.project || S.state.projects_dir }).then(function (res) {
            if (res.path) { ui.project = res.path; ui.projectMode = "existing"; if (S.tab === "clients") render(); }
            else toast(t("clients.projectPickCancelled"), "info");
          });
        })();
      }
      case "client-launch": {
        if (S.pending) { toast(t("clients.waitPrev"), "info"); return; }
        var name = d.client;
        var info = (S.state.clients.items || {})[name] || {};
        var cui = clientUi(name);
        var opts = info.options || [];
        var opt = null;
        for (var i = 0; i < opts.length; i++) if (opts[i].id === cui.optionId) opt = opts[i];
        if (!opt) { toast(t("clients.noOptions"), "error"); return; }
        var args = { client: name, mode: opt.mode, perm: cui.perm || "ask", effort: cui.effort || "default" };
        if (opt.mode === "wsl") args.distro = opt.distro;
        if (cui.projectMode === "new") {
          args.create_name = (cui.newName || "").trim() || (S.lang === "es" ? "mi-proyecto" : "my-project");
        } else {
          args.project = (cui.project || "").trim();
          if (!args.project) { toast(t("err.project") !== "err.project" ? t("err.project") : t("clients.projectPath"), "error"); return; }
        }
        return withPending(function () {
          return api("clients.launch", args).then(function (res) {
            toast(res.text || t("job.done"), "ok", 7000);
          });
        })();
      }
      case "chat-rotate": {
        if (!window.confirm(t("share.chat.rotateConfirm"))) return;
        return withPending(function () {
          return api("chat.rotate", {}).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "chat-save": {
        var promptEl = $("chatPrompt"), maxEl = $("chatMaxTokens");
        var sp = promptEl ? promptEl.value : "";
        var mt = maxEl ? parseInt(maxEl.value, 10) : 1024;
        if (!(mt >= 64 && mt <= 4096)) mt = 1024;
        return withPending(function () {
          return api("settings.set", { chat: { system_prompt: sp, max_tokens: mt } }).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "tunnel-install": {
        return withPending(function () {
          return api("tool.install", { tool: "cloudflared" }).then(function () {
            toast(t("job.install_tool") + "…", "info");
            return refreshState(true, true);
          });
        })();
      }
      case "tunnel-retry": {
        return withPending(function () {
          return api("tunnel.set", { enabled: true }).then(function (res) {
            toast(res.text || t("ok.tunnel_starting") || t("job.running"), "info");
            return refreshState(true, true);
          });
        })();
      }
      case "set-lang": {
        var lang = d.lang;
        if (lang === S.lang) return;
        return withPending(function () {
          return api("settings.set", { language: lang }).then(function (res) {
            S.lang = lang;
            S.models = null; S.advisor = null; S.search = null;
            applyChromeLang();
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "settings-save-server": {
        var aliasEl = $("setAlias"), ctxEl = $("setContext"), profEl = $("setProfile"), reasEl = $("setReasoning");
        var alias = aliasEl ? aliasEl.value.trim() : "";
        if (!/^[A-Za-z0-9._-]{1,40}$/.test(alias)) { toast(t("settings.server.invalidAlias"), "error"); return; }
        var ctxRaw = ctxEl ? ctxEl.value.trim() : "";
        var ctx = null;
        if (ctxRaw !== "") {
          ctx = parseInt(ctxRaw, 10);
          if (!(ctx >= 4096 && ctx <= 1048576)) { toast(t("settings.server.invalidContext"), "error"); return; }
        }
        var profVal = profEl ? profEl.value : (S.state.settings.profile || "auto");
        var reasVal = reasEl ? reasEl.value : "high";
        var visEl = $("setVision");
        var visVal = visEl ? visEl.value : String(S.state.settings.vision || "off");
        var portEl = $("setPort");
        var portVal = portEl ? parseInt(portEl.value, 10) : (S.state.settings.port || 8080);
        if (!(portVal >= 1024 && portVal <= 65535)) { toast(t("settings.server.invalidPort"), "error"); return; }
        var cfg = S.state.settings;
        var willRestart = S.state.server.alive && (alias !== cfg.alias || ctx !== (cfg.context === undefined ? null : cfg.context) ||
          profVal !== (cfg.profile || "auto") || reasVal !== (cfg.reasoning || "high") ||
          visVal !== String(cfg.vision || "off") || portVal !== (cfg.port || 8080));
        if (willRestart && !window.confirm(t("confirm.restartProfile"))) return;
        return withPending(function () {
          return api("settings.set", { alias: alias, context: ctx, profile: profVal, reasoning: reasVal, vision: visVal, port: portVal }).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            S.models = null; S.advisor = null;
            return refreshState(true, true);
          });
        })();
      }
      case "firewall-remove": {
        return withPending(function () {
          return api("firewall.remove", {}).then(function (res) {
            toast(res.text || t("job.done"), "ok");
            return refreshState(true, true);
          });
        })();
      }
      case "quit-panel": {
        if (!window.confirm(t("confirm.quit"))) return;
        return withPending(function () {
          return api("panel.quit", {}).then(function (res) {
            if (S.poll) clearInterval(S.poll);
            showAuth(null, res.text || t("confirm.quit"));
          });
        })();
      }
      case "log-refresh": loadLogs(); return;
      case "log-copy": {
        var text2 = (S.logs.data || []).join("\n");
        copyText(text2).then(function () { toast(t("common.copied"), "ok", 1400); });
        return;
      }
      default: return;
    }
  }

  function runSearch(query) {
    if (S.searching) return;
    var sources = [];
    var hf = $("srcHf"), gh = $("srcGh"), go = $("srcGo");
    if (!hf || hf.checked) sources.push("huggingface");
    if (!gh || gh.checked) sources.push("github");
    if (!go || go.checked) sources.push("google");
    if (!sources.length) sources = ["huggingface", "github", "google"];
    S.searching = true;
    if (S.tab === "models") render();
    api("model.search", { query: query, sources: sources }).then(function (res) {
      S.search = res; S.searching = false;
      if (S.tab === "models") render();
    }).catch(function (e) {
      S.searching = false;
      if (S.tab === "models") render();
      toast(errText(e), "error");
    });
  }

  // ------------------------------------------------------------------ eventos
  view.addEventListener("click", function (ev) {
    var el = ev.target.closest ? ev.target.closest("[data-act]") : null;
    if (!el || !view.contains(el)) return;
    if (el.tagName === "A") return;
    var act = el.getAttribute("data-act");
    if (act === "client-opt" || act === "client-pmode") return;
    ev.preventDefault();
    doAction(act, el);
  });

  view.addEventListener("change", function (ev) {
    var el = ev.target;
    if (!el || !el.dataset) return;
    var act = el.dataset.act;
    if (act === "lan-toggle") {
      var enabled = !!el.checked;
      el.disabled = true;
      api("lan.set", { enabled: enabled }).then(function (res) {
        toast(res.text || t("job.done"), "ok");
        return refreshState(true, true);
      }).catch(function (e) {
        toast(errText(e), "error", 8500);
        el.checked = !enabled;
        el.disabled = false;
      });
      return;
    }
    if (act === "client-autoupdate") {
      var au = !!el.checked;
      api("settings.set", { clients: { auto_update: au } }).then(function (res) {
        toast(res.text || t("job.done"), "ok");
        return refreshState(true, true);
      }).catch(function (e) { toast(errText(e), "error"); el.checked = !au; });
      return;
    }
    if (act === "engine-autoupdate") {
      var eau = !!el.checked;
      api("settings.set", { engines: { auto_update: eau } }).then(function (res) {
        toast(res.text || t("job.done"), "ok");
        return refreshState(true, true);
      }).catch(function (e) { toast(errText(e), "error"); el.checked = !eau; });
      return;
    }
    if (act === "client-perm" || act === "client-effort") {
      var cu = clientUi(el.dataset.client);
      if (act === "client-perm") cu.perm = el.value;
      else cu.effort = el.value;
      return;
    }
    if (act === "client-opt") {
      var cname = el.dataset.client;
      var ui = clientUi(cname);
      ui.optionId = el.value;
      if (S.tab === "clients") render();
      return;
    }
    if (act === "client-pmode") {
      var c2 = el.dataset.client;
      var ui2 = clientUi(c2);
      ui2.projectMode = el.value;
      if (S.tab === "clients") render();
      return;
    }
    if (act === "chat-enabled") {
      var on = !!el.checked;
      api("settings.set", { chat: { enabled: on } }).then(function (res) {
        toast(res.text || t("job.done"), "ok");
        return refreshState(true, true);
      }).catch(function (e) { toast(errText(e), "error"); el.checked = !on; });
      return;
    }
    if (act === "tunnel-toggle") {
      var ton = !!el.checked;
      el.disabled = true;
      api("tunnel.set", { enabled: ton }).then(function (res) {
        toast(res.text || t("job.done"), "info");
        return refreshState(true, true);
      }).catch(function (e) {
        el.checked = !ton; el.disabled = false;
        toast(errText(e), "error", 8000);
      });
      return;
    }
    if (el.id === "logName") { S.logs.name = el.value; loadLogs(); return; }
    if (el.id === "logLines") { S.logs.lines = el.value; loadLogs(); return; }
    if (el.id === "logAuto") { S.logs.auto = !!el.checked; if (S.logs.auto) loadLogs(true); return; }
  });

  view.addEventListener("input", function (ev) {
    var el = ev.target;
    if (!el) return;
    if (el.id === "searchInput") { S.searchQuery = el.value; return; }
    if (!el.dataset || !el.dataset.field) return;
    var cname = el.dataset.client;
    var ui = clientUi(cname);
    if (el.dataset.field === "project") ui.project = el.value;
    else if (el.dataset.field === "newName") ui.newName = el.value;
    else if (el.id === "searchInput") S.searchQuery = el.value;
  });

  view.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && ev.target && ev.target.id === "searchInput") {
      ev.preventDefault();
      var q = ev.target.value.trim();
      if (q.length >= 2) { S.searchQuery = q; runSearch(q); }
    }
  });

  $("nav").addEventListener("click", function (ev) {
    var btn = ev.target.closest ? ev.target.closest(".nav-btn") : null;
    if (!btn) return;
    var tab = btn.getAttribute("data-tab");
    if (!tab) return;
    switchTab(tab);
  });

  function switchTab(tab) {
    S.tab = tab;
    window.scrollTo(0, 0);
    render();
    if (tab === "models") {
      if (!S.models && !S.modelsLoading) loadModels();
    } else if (tab === "logs") {
      loadLogs();
    }
  }

  $("langBtn").addEventListener("click", function () {
    var other = t("lang.other");
    if (other !== "es" && other !== "en") other = S.lang === "es" ? "en" : "es";
    if (S.pending) return;
    S.pending = true;
    api("settings.set", { language: other }).then(function (res) {
      S.lang = other;
      S.models = null; S.advisor = null; S.search = null;
      applyChromeLang();
      toast(res.text || t("job.done"), "ok");
      return refreshState(true, true);
    }).catch(function (e) {
      if (e && e.status === 401) showAuth("auth.invalid");
      else toast(errText(e), "error");
    }).then(function () { S.pending = false; });
  });

  $("jobCancel").addEventListener("click", function () {
    if (S.pending) return;
    S.pending = true;
    api("job.cancel", {}).then(function (res) {
      toast(res.text || t("job.done"), "info");
      return refreshState(true, true);
    }).catch(function (e) { toast(errText(e), "error"); }).then(function () { S.pending = false; });
  });

  $("modalClose").addEventListener("click", closeModal);
  $("modal").addEventListener("click", function (ev) { if (ev.target === $("modal")) closeModal(); });
  $("modalBody").addEventListener("click", function (ev) {
    var el = ev.target.closest ? ev.target.closest("[data-act]") : null;
    if (!el) return;
    var act = el.getAttribute("data-act");
    if (act === "hf-install") doAction(act, el);
  });
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "Escape" && S.modalOpen) closeModal();
  });

  // ------------------------------------------------------------------ inicio
  boot();
})();
