/* ConvertirDoc — page script: the conversion tool, the advertising choice, small helpers.
   No library, no tracking: everything the page sends is an upload you asked for,
   the questions "where is my conversion?" and the signal that you left. */
(function () {
  "use strict";

  var HEAD = { "X-Requested-With": "convertirdoc", "Accept": "application/json" };
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }
  function sizeLabel(n) {
    if (n == null) return "";
    if (n < 1000) return n + " octets";
    var units = ["Ko", "Mo", "Go"], v = n, i = -1;
    do { v /= 1024; i++; } while (v >= 1000 && i < units.length - 1);
    return (v < 10 ? v.toFixed(1).replace(".", ",") : Math.round(v)) + " " + units[i];
  }
  function delayLabel(seconds) {
    if (seconds < 60) return "moins d'une minute";
    var m = Math.round(seconds / 60);
    if (m < 120) return m + " min";
    var h = Math.round(m / 60);
    if (h < 48) return h + " h";
    return Math.round(h / 24) + " jours";
  }

  /* ---------------------------------------------------------------- small helpers */
  $all("[data-width]").forEach(function (node) { node.style.width = node.getAttribute("data-width") + "%"; });
  $all("[data-confirm]").forEach(function (node) {
    node.addEventListener("click", function (e) {
      if (!window.confirm(node.getAttribute("data-confirm"))) e.preventDefault();
    });
  });
  $all("ins.adsbygoogle").forEach(function () {
    (window.adsbygoogle = window.adsbygoogle || []).push({});
  });

  /* ---------------------------------------------------------------- advertising choice */
  var busy = function () { return false; };
  (function consent() {
    var mode = document.body.getAttribute("data-consent");
    if (!mode) return;
    if (mode === "external") {
      // the advertising network brings its own consent window: reopen it on request
      $all("[data-cookie-settings]").forEach(function (b) {
        b.addEventListener("click", function () {
          var fc = window.googlefc;
          if (fc && fc.callbackQueue && fc.showRevocationMessage) fc.callbackQueue.push(fc.showRevocationMessage);
          else if (location.pathname !== "/cookies") location.href = "/cookies";
        });
      });
      return;
    }
    var box = $("#consent");
    if (!box) return;
    function current() {
      var m = document.cookie.match(/(?:^|; )cd_consent=([01])/);
      return m ? m[1] : null;
    }
    function store(v) {
      document.cookie = "cd_consent=" + v + "; Max-Age=15552000; Path=/; SameSite=Lax" + (location.protocol === "https:" ? "; Secure" : "");
    }
    function open() {
      box.hidden = false;
      var first = $("button", box);
      if (first) first.focus();
    }
    if (current() === null) box.hidden = false;
    box.addEventListener("click", function (e) {
      var b = e.target.closest ? e.target.closest("[data-consent-choice]") : null;
      if (!b) return;
      var before = current(), choice = b.getAttribute("data-consent-choice");
      store(choice);
      box.hidden = true;
      // advertising appears (or disappears) on the next page; reload now unless a file is being sent
      if (choice !== before && (choice === "1" || before === "1") && !busy()) location.reload();
    });
    $all("[data-cookie-settings]").forEach(function (b) { b.addEventListener("click", open); });
  })();

  /* ---------------------------------------------------------------- audience measurement (Google Analytics) */
  (function measure() {
    var id = document.body.getAttribute("data-ga"), mode = document.body.getAttribute("data-consent");
    if (!id) return;
    var agreed = /(?:^|; )cd_consent=1/.test(document.cookie);
    if (mode === "builtin" && !agreed) return;          // nothing is loaded before the visitor agrees
    window.dataLayer = window.dataLayer || [];
    window.gtag = function () { window.dataLayer.push(arguments); };
    // with a network's own consent window, everything starts refused and that window lifts it
    var state = mode === "builtin" ? "granted" : "denied";
    window.gtag("consent", "default", { ad_storage: "denied", ad_user_data: "denied", ad_personalization: "denied", analytics_storage: state });
    window.gtag("js", new Date());
    window.gtag("config", id);
    var tag = document.createElement("script");
    tag.async = true;
    tag.src = "https://www.googletagmanager.com/gtag/js?id=" + encodeURIComponent(id);
    document.head.appendChild(tag);
  })();

  /* ---------------------------------------------------------------- the tool */
  var root = $("[data-tool]");
  var configNode = $("#config");
  if (!root || !configNode) return;
  var cfg = JSON.parse(configNode.textContent);
  var input = $("#fichier"), list = $("[data-lines]", root), actions = $("[data-actions]", root);
  var convertBtn = $("[data-convert]", root), langBox = $("[data-language]", root), langSel = $("#langue");
  var items = [], seq = 0, sending = 0;
  busy = function () { return sending > 0; };

  function remember(on) {
    try {
      if (on) localStorage.setItem("cd_conversions", "1");
      else localStorage.removeItem("cd_conversions");
    } catch (e) { /* private browsing: the page simply cannot restore after a reload */ }
  }
  function remembered() {
    try { return localStorage.getItem("cd_conversions") === "1"; } catch (e) { return false; }
  }
  function extOf(name) {
    var m = /\.[^.\\/]+$/.exec(String(name).toLowerCase());
    return m ? m[0] : "";
  }
  function isLive(item) {
    return !!item.job && (item.state === "queued" || item.state === "running" || (item.state === "done" && !!item.job.file));
  }
  function liveTemporary() {
    return items.some(function (i) { return isLive(i) && !i.job.kept; });
  }

  /* ---- one line per file */
  function build(item) {
    var li = el("li", "line");
    var name = el("span", "line__name", item.name);
    name.title = item.name;
    var leader = el("span", "leader");
    leader.setAttribute("aria-hidden", "true");
    var side = el("span", "line__side");
    var meta = el("span", "line__meta");
    li.appendChild(name); li.appendChild(leader); li.appendChild(side); li.appendChild(meta);
    item.node = li;
    item.refs = { leader: leader, side: side, meta: meta };
    list.appendChild(li);
    paint(item);
  }

  function button(text, cls, onClick, label) {
    var b = el("button", cls, text);
    b.type = "button";
    if (label) b.setAttribute("aria-label", label);
    b.addEventListener("click", onClick);
    return b;
  }

  function paint(item) {
    var refs = item.refs, side = refs.side, meta = refs.meta;
    var layout = item.state + "|" + (item.job && item.job.file ? "f" : "") + "|" + (item.file ? "s" : "");
    item.node.setAttribute("data-state", item.state);
    refs.leader.style.setProperty("--p", item.state === "done" ? 1 : (item.progress || 0));

    if (item.layout !== layout) {       // rebuild the controls only when the situation changes
      item.layout = layout;
      side.textContent = "";
      if (item.state === "ready") {
        var label = el("label", "visually-hidden", "Convertir " + item.name + " en");
        var select = el("select", "select");
        select.id = "format-" + item.key;
        label.htmlFor = select.id;
        cfg.targets[item.source].forEach(function (t) {
          var o = el("option", null, cfg.labels[t]);
          o.value = t;
          if (t === item.target) o.selected = true;
          select.appendChild(o);
        });
        select.addEventListener("change", function () { item.target = select.value; refresh(); });
        side.appendChild(label);
        side.appendChild(select);
        side.appendChild(button("×", "icon-btn", function () { discard(item); }, "Retirer " + item.name));
      } else if (item.state === "waiting" || item.state === "sending" || item.state === "queued" || item.state === "running") {
        refs.status = el("span", "line__status");
        refs.status.setAttribute("role", "status");
        side.appendChild(refs.status);
        if (item.job) side.appendChild(button("Annuler", "btn btn--quiet btn--small", function () { removeJob(item); }, "Annuler la conversion de " + item.name));
      } else if (item.state === "done" && item.job && item.job.file) {
        var a = el("a", "btn btn--primary btn--small", "Télécharger");
        a.href = item.job.file.url;
        a.setAttribute("download", item.job.file.name);
        a.setAttribute("aria-label", "Télécharger " + item.job.file.name);
        side.appendChild(a);
        side.appendChild(button("Supprimer", "btn btn--quiet btn--small", function () { removeJob(item); }, "Supprimer " + item.job.file.name));
      } else if (item.state === "error") {
        if (item.file && item.source) side.appendChild(button("Réessayer", "btn btn--small", function () { retry(item); }));
        side.appendChild(button("×", "icon-btn", function () { discard(item); }, "Retirer " + item.name));
      } else if (item.state === "done") {
        side.appendChild(button("×", "icon-btn", function () { discard(item); }, "Retirer " + item.name));
      }
    }

    if (refs.status && (item.state === "waiting" || item.state === "sending" || item.state === "queued" || item.state === "running")) {
      refs.status.textContent =
        item.state === "waiting" ? "En attente" :
        item.state === "sending" ? "Envoi " + Math.round((item.sent || 0) * 100) + " %" :
        item.state === "queued" ? "En attente" :
        "Conversion " + Math.round(((item.job && item.job.progress) || 0) * 100) + " %";
    }

    var text = "";
    if (item.state === "ready") text = cfg.labels[item.source] + ", " + sizeLabel(item.size);
    else if (item.state === "sending" || item.state === "waiting") text = "vers " + cfg.labels[item.target];
    else if (item.state === "queued" || item.state === "running") text = item.message || "";
    else if (item.state === "error") text = item.message;
    else if (item.state === "deleted") text = "Supprimé.";
    else if (item.state === "done") {
      if (item.job && item.job.file) {
        text = item.job.target_label + ", " + sizeLabel(item.job.file.size) + ". ";
        if (item.job.kept) text += "Conservé dans votre historique.";
        else if (item.expiresAt) text += "Supprimé automatiquement dans " + delayLabel(Math.max(0, (item.expiresAt - Date.now()) / 1000)) + ".";
        if (item.message) text += " " + item.message;
      } else text = "Fichier supprimé.";
    }
    meta.textContent = text;
  }

  function refresh() {
    var ready = items.filter(function (i) { return i.state === "ready"; });
    root.classList.toggle("has-lines", items.length > 0);
    actions.hidden = ready.length === 0;
    convertBtn.textContent = ready.length > 1 ? "Convertir les " + ready.length + " fichiers" : "Convertir";
    if (langBox) {
      var needsReading = ready.some(function (i) { return cfg.ocr.indexOf(i.source) !== -1 && ["docx", "odt", "rtf", "txt", "xlsx", "pdfocr"].indexOf(i.target) !== -1; });
      langBox.hidden = !needsReading || !langSel || langSel.options.length < 2;
    }
    remember(items.some(isLive));
  }

  function discard(item) {
    clearTimeout(item.timer);
    if (item.node && item.node.parentNode) item.node.parentNode.removeChild(item.node);
    items.splice(items.indexOf(item), 1);
    refresh();
  }

  function fail(item, message) {
    item.state = "error";
    item.message = message;
    item.progress = 0;
    paint(item);
    refresh();
  }

  /* ---- choosing files */
  function addFiles(files) {
    Array.prototype.forEach.call(files, function (file) {
      var item = { key: ++seq, file: file, name: file.name, size: file.size, state: "ready", progress: 0, message: "" };
      var source = cfg.ext[extOf(file.name)];
      if (!source) { item.state = "error"; item.message = "Ce type de fichier n'est pas pris en charge."; }
      else if (file.size === 0) { item.state = "error"; item.message = "Ce fichier est vide."; }
      else if (file.size > cfg.maxBytes) { item.state = "error"; item.message = "Ce fichier dépasse la taille maximale de " + cfg.maxMb + " Mo."; }
      else {
        item.source = source;
        var targets = cfg.targets[source];
        item.target = cfg.preset && targets.indexOf(cfg.preset) !== -1 ? cfg.preset : targets[0];
      }
      items.push(item);
      build(item);
    });
    refresh();
    if (actions.hidden === false) convertBtn.focus({ preventScroll: true });
  }

  input.addEventListener("change", function () {
    if (input.files && input.files.length) addFiles(input.files);
    input.value = "";
  });
  var depth = 0;
  root.addEventListener("dragenter", function (e) { e.preventDefault(); depth++; root.classList.add("is-over"); });
  root.addEventListener("dragleave", function () { depth = Math.max(0, depth - 1); if (!depth) root.classList.remove("is-over"); });
  document.addEventListener("dragover", function (e) { e.preventDefault(); });
  document.addEventListener("drop", function (e) {
    e.preventDefault();
    depth = 0;
    root.classList.remove("is-over");
    if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) addFiles(e.dataTransfer.files);
  });

  /* ---- sending and following */
  convertBtn.addEventListener("click", function () {
    items.forEach(function (i) { if (i.state === "ready") { i.state = "waiting"; paint(i); } });
    pump();
  });

  function retry(item) {
    item.state = "waiting";
    item.message = "";
    item.job = null;
    paint(item);
    pump();
  }

  function pump() {
    var next;
    while (sending < 2 && (next = items.filter(function (i) { return i.state === "waiting"; })[0])) send(next);
    refresh();
  }

  function send(item) {
    sending++;
    item.state = "sending";
    item.sent = 0;
    paint(item);
    var form = new FormData();
    form.append("target", item.target);
    form.append("lang", langSel ? langSel.value : "fra");
    form.append("file", item.file, item.name);
    var xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.setRequestHeader("X-Requested-With", "convertirdoc");
    xhr.setRequestHeader("Accept", "application/json");
    xhr.upload.onprogress = function (e) {
      if (!e.lengthComputable) return;
      item.sent = e.loaded / e.total;
      item.progress = 0.3 * item.sent;
      paint(item);
    };
    xhr.onload = function () {
      sending--;
      var data = null;
      try { data = JSON.parse(xhr.responseText); } catch (e) { data = null; }
      if (xhr.status === 201 && data && data.job) {
        apply(item, data.job);
        watch(item);
      } else if (xhr.status === 413) {
        fail(item, "Ce fichier dépasse la taille maximale de " + cfg.maxMb + " Mo.");
      } else {
        fail(item, (data && data.error) || "L'envoi a échoué. Réessayez.");
      }
      pump();
    };
    xhr.onerror = function () {
      sending--;
      fail(item, "La connexion a été interrompue pendant l'envoi. Réessayez.");
      pump();
    };
    xhr.send(form);
  }

  /* ---- rating the conversion */
  var review = $("[data-review]", root);
  function offerReview() {
    if (!review || review.getAttribute("data-sent")) return;
    var last = 0;
    try { last = Number(localStorage.getItem("cd_avis")) || 0; } catch (e) { last = 0; }
    if (Date.now() - last > 86400000) review.hidden = false;
  }
  if (review) {
    var stars = $("[data-stars]", review), told = $("[data-review-done]", review);
    stars.addEventListener("change", function (e) { if (e.target && e.target.name === "rating") stars.setAttribute("data-value", e.target.value); });
    review.addEventListener("submit", function (e) {
      e.preventDefault();
      var picked = $("input[name=rating]:checked", review);
      told.hidden = false;
      if (!picked) { told.textContent = "Choisissez d'abord une note, de 1 à 5 étoiles."; return; }
      fetch("/api/avis", {
        method: "POST", credentials: "same-origin",
        headers: { "X-Requested-With": "convertirdoc", "Accept": "application/json", "Content-Type": "application/json" },
        body: JSON.stringify({ rating: Number(picked.value), comment: $("textarea", review).value })
      }).then(function (r) { return r.json().then(function (data) { return { ok: r.status === 201, data: data }; }); }).then(function (res) {
        if (!res.ok) { told.textContent = (res.data && res.data.error) || "L'avis n'a pas pu être envoyé. Réessayez."; return; }
        review.setAttribute("data-sent", "1");
        try { localStorage.setItem("cd_avis", String(Date.now())); } catch (e) { /* nothing to remember */ }
        $all("fieldset, label, textarea, .form__hint, button", review).forEach(function (n) { n.hidden = true; });
        told.textContent = res.data.waiting ? "Merci. Votre note est comptée ; votre commentaire sera publié après relecture." : "Merci pour votre note.";
      }).catch(function () { told.textContent = "L'avis n'a pas pu être envoyé (connexion interrompue). Réessayez."; });
    });
  }

  function apply(item, job) {
    item.job = job;
    item.state = job.state;
    item.message = job.message || "";
    item.progress = job.state === "done" ? 1 : 0.3 + 0.7 * (job.progress || 0);
    item.expiresAt = job.state === "done" && job.expires_in != null ? Date.now() + job.expires_in * 1000 : null;
    paint(item);
    refresh();
    if (job.state === "done" && job.file) offerReview();
  }

  function gone(item) {
    clearTimeout(item.timer);
    if (item.state === "queued" || item.state === "running") {
      fail(item, "Cette conversion a été interrompue : le fichier a été supprimé.");
      return;
    }
    item.state = "done";
    if (item.job) item.job.file = null;
    paint(item);
    refresh();
  }

  function check(item) {
    return fetch("/api/jobs/" + item.job.id, { headers: HEAD, cache: "no-store", credentials: "same-origin" }).then(function (r) {
      if (r.status === 404) { gone(item); return null; }
      return r.json().then(function (data) { if (data && data.job) apply(item, data.job); return data; });
    });
  }

  function watch(item) {
    function tick() {
      if (!item.job || items.indexOf(item) === -1) return;
      check(item).catch(function () { /* a network hiccup: ask again */ }).then(function () {
        if (item.state === "queued" || item.state === "running") item.timer = setTimeout(tick, 700);
      });
    }
    item.timer = setTimeout(tick, 350);
  }

  function removeJob(item) {
    clearTimeout(item.timer);
    var done = function () {
      item.state = "deleted";
      item.job = null;
      paint(item);
      refresh();
      setTimeout(function () { if (items.indexOf(item) !== -1) discard(item); }, 2200);
    };
    if (!item.job) { done(); return; }
    fetch("/api/jobs/" + item.job.id, { method: "DELETE", headers: HEAD, credentials: "same-origin" }).then(function (r) {
      if (!r.ok) throw new Error("refused");
      done();
    }).catch(function () {
      item.message = "La suppression n'a pas pu être confirmée (connexion interrompue). Réessayez ; sinon le fichier sera supprimé automatiquement.";
      paint(item);
    });
  }

  /* ---- coming back, leaving */
  function restore() {
    fetch("/api/jobs", { headers: HEAD, cache: "no-store", credentials: "same-origin" }).then(function (r) { return r.json(); }).then(function (data) {
      (data.jobs || []).forEach(function (job) {
        if (items.some(function (i) { return i.job && i.job.id === job.id; })) return;
        if (job.state === "error") return;
        var item = { key: ++seq, file: null, name: job.name, size: null, source: job.source, target: job.target, state: job.state, progress: 0, message: "" };
        items.push(item);
        build(item);
        apply(item, job);
        if (job.state === "queued" || job.state === "running") watch(item);
      });
      refresh();
    }).catch(function () { /* offline: nothing to restore */ });
  }
  if (remembered()) restore();

  function resync() {
    items.forEach(function (item) {
      if (item.job && item.state === "done" && item.job.file) check(item).catch(function () {});
    });
  }
  function ping() {
    fetch("/api/session/ping", { method: "POST", headers: HEAD, credentials: "same-origin", keepalive: true }).catch(function () {});
  }
  window.addEventListener("pagehide", function () {
    // tell the server we are leaving: converted files that are not kept are deleted shortly after
    if (liveTemporary() && navigator.sendBeacon) navigator.sendBeacon("/api/session/fin");
  });
  window.addEventListener("pageshow", function (e) { if (e.persisted) { ping(); resync(); } });
  document.addEventListener("visibilitychange", function () { if (!document.hidden) resync(); });
  setInterval(function () { if (liveTemporary()) ping(); }, 30000);
  setInterval(function () {
    items.forEach(function (item) {
      if (item.state !== "done" || !item.job || !item.job.file || !item.expiresAt) return;
      if (Date.now() > item.expiresAt + 4000) check(item).catch(function () {});
      else paint(item);
    });
  }, 20000);
})();
