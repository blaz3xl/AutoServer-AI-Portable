/* AutoServer AI · chatbot público (ES/EN). Sin dependencias externas. */
(function () {
  "use strict";

  var STR = {
    es: {
      tagline: "Chat con IA local",
      title: "AutoServer AI · Chat",
      newChat: "Nuevo chat",
      welcomeTitle: "¿En qué puedo ayudarte?",
      welcomeText: "Esta conversación se procesa en el equipo de quien comparte el chat. Las respuestas pueden tardar unos segundos.",
      chip1: "Explícame algo de forma sencilla",
      chip2: "Ayúdame a escribir un texto",
      chip3: "Resuelve una duda paso a paso",
      placeholder: "Escribe tu mensaje…",
      hint: "Enter envía · Mayús+Enter nueva línea",
      you: "Tú",
      assistant: "IA",
      copy: "Copiar",
      copied: "Copiado",
      share: "Compartir",
      shareCopied: "Texto copiado: pégalo en WhatsApp o donde quieras.",
      stop: "Detener",
      send: "Enviar",
      thinking: "Pensando…",
      busy: "El servidor está ocupado con otra petición. Inténtalo en unos segundos.",
      notReady: "El modelo aún se está cargando. Espera unos segundos y vuelve a intentarlo.",
      disabled: "El chat compartido está desactivado.",
      invalid: "Este enlace de chat no es válido.",
      error: "No se pudo completar la respuesta.",
      interrupted: "La conexión se interrumpió.",
      tooLong: "El mensaje es demasiado largo (máximo 12 000 caracteres).",
      maxMsgs: "La conversación es demasiado extensa (máximo 40 mensajes). Pulsa «Nuevo chat» para empezar otra.",
      totalChars: "La conversación es demasiado extensa (máximo 60 000 caracteres). Pulsa «Nuevo chat» para empezar otra.",
      limitNote: "Las conversaciones tienen un límite de 40 mensajes. Pulsa «Nuevo chat» para empezar de nuevo.",
      netErr: "Sin conexión con el servidor.",
      offline: "Conexión perdida."
    },
    en: {
      tagline: "Chat with local AI",
      title: "AutoServer AI · Chat",
      newChat: "New chat",
      welcomeTitle: "How can I help you?",
      welcomeText: "This conversation runs on the computer of the person sharing the chat. Replies may take a few seconds.",
      chip1: "Explain something simply",
      chip2: "Help me write a text",
      chip3: "Walk me through a doubt step by step",
      placeholder: "Type your message…",
      hint: "Enter sends · Shift+Enter for a new line",
      you: "You",
      assistant: "AI",
      copy: "Copy",
      copied: "Copied",
      share: "Share",
      shareCopied: "Text copied: paste it into WhatsApp or anywhere else.",
      stop: "Stop",
      send: "Send",
      thinking: "Thinking…",
      busy: "The server is busy with another request. Try again in a few seconds.",
      notReady: "The model is still loading. Wait a few seconds and try again.",
      disabled: "Shared chat is disabled.",
      invalid: "This chat link is not valid.",
      error: "The reply could not be completed.",
      interrupted: "The connection was interrupted.",
      tooLong: "The message is too long (12,000 characters max).",
      maxMsgs: "The conversation is too long (40 messages max). Press “New chat” to start another one.",
      totalChars: "The conversation is too large (60,000 characters max). Press “New chat” to start another one.",
      limitNote: "Conversations are limited to 40 messages. Press “New chat” to start again.",
      netErr: "No connection to the server.",
      offline: "Connection lost."
    }
  };

  var MAX_MSGS = 40, MAX_CHARS = 12000, MAX_TOTAL = 60000;

  var path = location.pathname.replace(/\/+$/, "");
  var token = path.split("/").filter(Boolean).pop() || "";
  var API = "/chat/" + encodeURIComponent(token) + "/api";

  var lang = "es";
  var msgs = []; // {role, content}
  var busy = false;
  var controller = null;
  var currentAssistant = null;

  var $ = function (id) { return document.getElementById(id); };
  var elScroll = $("scroll"), elMsgs = $("messages"), elWelcome = $("welcome"),
      elForm = $("form"), elInput = $("input"), elSend = $("send"), elStop = $("stopIcon"),
      elSendIcon = $("sendIcon"), elBanner = $("banner"), elCounter = $("counter"),
      elNotice = $("notice"), elNew = $("newChat"), elLang = $("langBtn");

  function t(key) { return (STR[lang] && STR[lang][key]) || STR.es[key] || key; }

  function detectLang() {
    var saved = null;
    try { saved = localStorage.getItem("as_chat_lang"); } catch (e) {}
    if (saved === "es" || saved === "en") return saved;
    var nav = (navigator.language || navigator.userLanguage || "es").toLowerCase();
    return nav.indexOf("es") === 0 ? "es" : "en";
  }

  function applyLang() {
    document.documentElement.lang = lang;
    document.title = t("title");
    var nodes = document.querySelectorAll("[data-i18n]");
    for (var i = 0; i < nodes.length; i++) nodes[i].textContent = t(nodes[i].getAttribute("data-i18n"));
    var ph = document.querySelectorAll("[data-i18n-ph]");
    for (var j = 0; j < ph.length; j++) ph[j].setAttribute("placeholder", t(ph[j].getAttribute("data-i18n-ph")));
    elLang.textContent = lang === "es" ? "EN" : "ES";
    elLang.setAttribute("aria-label", lang === "es" ? "Switch to English" : "Cambiar a español");
    elSend.setAttribute("aria-label", busy ? t("stop") : t("send"));
    elSend.title = busy ? t("stop") : t("send");
    // actualizar botones "Copiar"/"Compartir" existentes
    var copyBtns = elMsgs.querySelectorAll("[data-copy]");
    for (var k = 0; k < copyBtns.length; k++) {
      if (!copyBtns[k].dataset.copied) copyBtns[k].textContent = t("copy");
    }
    var shareBtns = elMsgs.querySelectorAll("[data-share]");
    for (var sb = 0; sb < shareBtns.length; sb++) shareBtns[sb].textContent = t("share");
    // etiquetas de los avatares
    var who = elMsgs.querySelectorAll(".who");
    for (var w = 0; w < who.length; w++) {
      who[w].textContent = who[w].parentNode.classList.contains("user") ? t("you") : t("assistant");
    }
    updateCounter();
  }

  function updateCounter() {
    elCounter.textContent = msgs.length + "/" + MAX_MSGS;
    if (msgs.length >= MAX_MSGS - 4 && msgs.length > 0) showNotice(t("limitNote"));
    else hideNotice();
  }

  function showBanner(text, info) {
    if (!text) { elBanner.hidden = true; elBanner.textContent = ""; return; }
    elBanner.textContent = text;
    elBanner.className = "banner" + (info ? " info" : "");
    elBanner.hidden = false;
  }

  function showNotice(text) { elNotice.textContent = text; elNotice.hidden = false; }
  function hideNotice() { elNotice.hidden = true; elNotice.textContent = ""; }

  function scrollToBottom(force) {
    if (!force) {
      var near = elScroll.scrollHeight - elScroll.scrollTop - elScroll.clientHeight < 120;
      if (!near) return;
    }
    elScroll.scrollTop = elScroll.scrollHeight;
  }

  // ------------------------------------------------------------------ markdown mínimo y seguro
  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function inline(s) {
    s = esc(s);
    s = s.replace(/`([^`\n]+)`/g, "<code>$1</code>");
    s = s.replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/__([^_\n]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    return s;
  }

  function renderTextBlock(text) {
    var lines = text.split("\n");
    var out = [], para = [], list = null, listType = null;
    function flushPara() {
      if (para.length) { out.push("<p>" + para.map(inline).join("<br>") + "</p>"); para = []; }
    }
    function flushList() {
      if (list) { out.push("<" + listType + ">" + list.join("") + "</" + listType + ">"); list = null; listType = null; }
    }
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      var h = /^\s{0,3}(#{1,4})\s+(.*)$/.exec(line);
      var ul = /^\s{0,2}[-*+]\s+(.*)$/.exec(line);
      var ol = /^\s{0,2}\d+[.)]\s+(.*)$/.exec(line);
      if (h) {
        flushPara(); flushList();
        var tag = h[1].length <= 2 ? "h3" : "h4";
        out.push("<" + tag + ">" + inline(h[2]) + "</" + tag + ">");
      } else if (ul || ol) {
        flushPara();
        var type = ul ? "ul" : "ol";
        if (listType !== type) { flushList(); list = []; listType = type; }
        list.push("<li>" + inline((ul || ol)[1]) + "</li>");
      } else if (/^\s*$/.test(line)) {
        flushPara(); flushList();
      } else {
        flushList();
        para.push(line);
      }
    }
    flushPara(); flushList();
    return out.join("");
  }

  function mdToHtml(text) {
    var parts = String(text).split(/```/);
    var html = "";
    for (var i = 0; i < parts.length; i++) {
      if (i % 2 === 1) {
        var body = parts[i].replace(/^[^\n]*\n/, "");
        if (parts[i].indexOf("\n") === -1) body = parts[i];
        html += "<pre><code>" + esc(body.replace(/\n$/, "")) + "</code></pre>";
      } else {
        html += renderTextBlock(parts[i]);
      }
    }
    return html;
  }

  // ------------------------------------------------------------------ DOM de mensajes
  function addMessage(role, content, isError) {
    elWelcome.hidden = true;
    var row = document.createElement("div");
    row.className = "msg " + (role === "user" ? "user" : "assistant") + (isError ? " error" : "");
    var who = document.createElement("div");
    who.className = "who";
    who.textContent = role === "user" ? t("you") : t("assistant");
    var col = document.createElement("div");
    col.className = "bubble-col";
    var bubble = document.createElement("div");
    bubble.className = "bubble";
    if (role === "user") bubble.textContent = content;
    else bubble.innerHTML = mdToHtml(content || "");
    col.appendChild(bubble);
    if (role === "assistant" && !isError) {
      var actions = document.createElement("div");
      actions.className = "actions";
      actions.style.display = "none";
      var cp = document.createElement("button");
      cp.type = "button";
      cp.textContent = t("copy");
      cp.setAttribute("data-copy", "1");
      cp.addEventListener("click", function () {
        var txt = bubble.innerText || "";
        copyText(txt).then(function () {
          cp.textContent = t("copied"); cp.dataset.copied = "1";
          setTimeout(function () { delete cp.dataset.copied; cp.textContent = t("copy"); }, 1400);
        });
      });
      actions.appendChild(cp);
      var sh = document.createElement("button");
      sh.type = "button";
      sh.textContent = t("share");
      sh.setAttribute("data-share", "1");
      sh.addEventListener("click", function () {
        shareText(bubble.innerText || "");
      });
      actions.appendChild(sh);
      col.appendChild(actions);
      row._actions = actions;
    }
    row.appendChild(who); row.appendChild(col);
    elMsgs.appendChild(row);
    scrollToBottom(true);
    return row;
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text).catch(function () { return fallbackCopy(text); });
    }
    return fallbackCopy(text);
  }

  // Compartir una respuesta: menú nativo del sistema si existe; si no,
  // WhatsApp Web (wa.me redirige a web.whatsapp.com en escritorio).
  function shareText(text) {
    text = String(text || "").trim();
    if (!text) return;
    if (navigator.share) {
      navigator.share({ text: text }).catch(function () { /* cancelado por el usuario */ });
      return;
    }
    var url = "https://wa.me/?text=" + encodeURIComponent(text.slice(0, 3000));
    var win = null;
    try { win = window.open(url, "_blank", "noopener,noreferrer"); } catch (e) {}
    if (!win) {
      copyText(text).then(function () { showBanner(t("shareCopied"), true); });
    }
  }
  function fallbackCopy(text) {
    return new Promise(function (resolve) {
      var ta = document.createElement("textarea");
      ta.value = text; ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); } catch (e) {}
      document.body.removeChild(ta); resolve();
    });
  }

  function setBusy(v) {
    busy = v;
    elSend.classList.toggle("busy", v);
    elSendIcon.hidden = v;
    elStop.hidden = !v;
    elSend.setAttribute("aria-label", v ? t("stop") : t("send"));
    elSend.title = v ? t("stop") : t("send");
    elInput.disabled = v;
    if (!v) { try { elInput.focus(); } catch (e) {} }
  }

  function autoGrow() {
    elInput.style.height = "auto";
    var h = Math.min(elInput.scrollHeight, 180);
    elInput.style.height = Math.max(24, h) + "px";
  }

  // ------------------------------------------------------------------ envío / streaming
  function resetChat() {
    if (controller) { try { controller.abort(); } catch (e) {} controller = null; }
    msgs = []; currentAssistant = null;
    elMsgs.innerHTML = "";
    elWelcome.hidden = false;
    showBanner("");
    hideNotice();
    setBusy(false);
    elInput.value = "";
    autoGrow();
    updateCounter();
    try { elInput.focus(); } catch (e) {}
  }

  function handleHttpError(status, payload) {
    var msg = payload && payload.error && payload.error.message;
    if (status === 429) return t("busy");
    if (status === 503) return t("notReady");
    if (status === 403) return t("disabled");
    if (status === 404) return t("invalid");
    if (status === 400 && msg) return msg;
    return msg || t("error");
  }

  function send(text) {
    if (busy) return;
    text = text.replace(/\s+$/, "");
    if (!text) return;
    if (text.length > MAX_CHARS) { showBanner(t("tooLong")); return; }
    if (msgs.length >= MAX_MSGS - 1) { showBanner(t("maxMsgs")); return; }
    var total = 0;
    for (var i = 0; i < msgs.length; i++) total += msgs[i].content.length;
    if (total + text.length > MAX_TOTAL) { showBanner(t("totalChars")); return; }
    showBanner("");

    var history = msgs.concat([{ role: "user", content: text }]);
    var userRow = addMessage("user", text);
    elInput.value = ""; autoGrow();

    var aRow = addMessage("assistant", "");
    var aBubble = aRow.querySelector(".bubble");
    aBubble.classList.add("cursor");
    aBubble.innerHTML = '<p style="color:#8fa3bb">' + esc(t("thinking")) + "</p>";
    currentAssistant = { row: aRow, bubble: aBubble, text: "" };

    setBusy(true);
    var ctrl = new AbortController();
    controller = ctrl;

    var finalize = function (ok, errorText) {
      controller = null;
      var ca = currentAssistant;
      currentAssistant = null;
      if (ok && ca) {
        ca.bubble.classList.remove("cursor");
        ca.bubble.innerHTML = mdToHtml(ca.text || "");
        if (ca.text.trim()) {
          msgs = history.concat([{ role: "assistant", content: ca.text }]);
          if (ca.row._actions) ca.row._actions.style.display = "flex";
        } else {
          aRow.parentNode && aRow.parentNode.removeChild(aRow);
          msgs = msgs; // sin cambios
          restoreInput(text);
          userRow.parentNode && userRow.parentNode.removeChild(userRow);
          showBanner(t("error"));
        }
      } else if (ca) {
        aRow.parentNode && aRow.parentNode.removeChild(aRow);
        userRow.parentNode && userRow.parentNode.removeChild(userRow);
        msgs = msgs; // el turno fallido no entra en el historial
        if (errorText !== "__aborted__") {
          restoreInput(text);
          showBanner(errorText || t("error"));
        }
      }
      setBusy(false);
      updateCounter();
      scrollToBottom(true);
    };

    fetch(API, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "text/event-stream" },
      body: JSON.stringify({ messages: history, stream: true }),
      signal: ctrl.signal
    }).then(function (res) {
      if (!res.ok) {
        return res.text().then(function (raw) {
          var payload = null;
          try { payload = JSON.parse(raw); } catch (e) {}
          finalize(false, handleHttpError(res.status, payload));
        });
      }
      if (!res.body || !res.body.getReader) {
        return res.text().then(function (raw) {
          var txt = "";
          raw.split("\n").forEach(function (line) {
            if (line.indexOf("data:") !== 0) return;
            var part = line.slice(5).trim();
            if (!part || part === "[DONE]") return;
            try { var obj = JSON.parse(part); if (obj.delta) txt += obj.delta; } catch (e) {}
          });
          if (currentAssistant) currentAssistant.text = txt;
          finalize(true);
        });
      }
      var reader = res.body.getReader();
      var dec = new TextDecoder("utf-8");
      var buf = "";
      // El servidor avisa del final con {"done":true} y [DONE] y luego cierra.
      // Hay que finalizar en cuanto se ve el aviso: si se espera solo a que el
      // stream cierre (o a un proxy/túnel que lo mantenga abierto), el input
      // queda deshabilitado para siempre ("se queda pegado").
      function pump() {
        return reader.read().then(function (r) {
          if (r.done) {
            finalize(true);
            return;
          }
          buf += dec.decode(r.value, { stream: true });
          var idx;
          while ((idx = buf.indexOf("\n")) >= 0) {
            var line = buf.slice(0, idx).replace(/\r$/, "");
            buf = buf.slice(idx + 1);
            if (line.indexOf("data:") !== 0) continue;
            var part = line.slice(5).trim();
            if (!part) continue;
            if (part === "[DONE]") { finalize(true); return; }
            var obj;
            try { obj = JSON.parse(part); } catch (e) { continue; }
            if (!currentAssistant) continue;
            if (obj.error) { finalize(false, String(obj.error)); return; }
            if (typeof obj.delta === "string" && obj.delta) {
              if (!currentAssistant.text) currentAssistant.bubble.innerHTML = "";
              currentAssistant.text += obj.delta;
              currentAssistant.bubble.innerHTML = mdToHtml(currentAssistant.text);
              currentAssistant.bubble.classList.add("cursor");
              scrollToBottom(false);
            }
            if (obj.done) { finalize(true); return; }
          }
          return pump();
        });
      }
      return pump().then(function () { finalize(true); });
    }).catch(function (err) {
      if (err && err.name === "AbortError") {
        // si ya había texto, conservarlo como respuesta parcial
        var ca = currentAssistant;
        if (ca && ca.text.trim()) {
          var partial = ca.text;
          var h2 = msgs.concat([{ role: "user", content: text }]);
          // finalizar manualmente conservando lo recibido
          currentAssistant = null; controller = null;
          ca.bubble.classList.remove("cursor");
          ca.bubble.innerHTML = mdToHtml(partial);
          if (ca.row._actions) ca.row._actions.style.display = "flex";
          msgs = h2.concat([{ role: "assistant", content: partial }]);
          setBusy(false); updateCounter(); scrollToBottom(true);
        } else if (currentAssistant) {
          finalize(false, "__aborted__");
        } else {
          setBusy(false);
        }
        return;
      }
      finalize(false, t("netErr"));
    });
  }

  function restoreInput(text) {
    if (!elInput.value) { elInput.value = text; autoGrow(); try { elInput.focus(); } catch (e) {} }
  }

  // ------------------------------------------------------------------ eventos
  elForm.addEventListener("submit", function (ev) {
    ev.preventDefault();
    if (busy) {
      if (controller) { try { controller.abort(); } catch (e) {} }
      return;
    }
    send(elInput.value);
  });

  elInput.addEventListener("keydown", function (ev) {
    if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
      ev.preventDefault();
      if (!busy) send(elInput.value);
    }
  });
  elInput.addEventListener("input", function () { autoGrow(); if (elBanner.textContent && !busy) showBanner(""); });

  elNew.addEventListener("click", resetChat);
  elLang.addEventListener("click", function () {
    lang = lang === "es" ? "en" : "es";
    try { localStorage.setItem("as_chat_lang", lang); } catch (e) {}
    applyLang();
  });
  var chips = document.querySelectorAll(".chip");
  for (var c = 0; c < chips.length; c++) {
    chips[c].addEventListener("click", function () {
      var txt = this.textContent || "";
      elInput.value = txt; autoGrow(); send(txt);
    });
  }

  window.addEventListener("online", function () { if (!busy) showBanner(""); });
  window.addEventListener("beforeunload", function () { if (controller) { try { controller.abort(); } catch (e) {} } });

  // ------------------------------------------------------------------ inicio
  lang = detectLang();
  applyLang();
  autoGrow();
  updateCounter();
  try { elInput.focus(); } catch (e) {}
})();
