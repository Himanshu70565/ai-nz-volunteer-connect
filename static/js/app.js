// Progressive enhancements. Every page works without JavaScript; this makes it nicer.
(function () {
  "use strict";
  var csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || (document.querySelector("[name=csrfmiddlewaretoken]") || {}).value;

  function post(url, data) {
    return fetch(url, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
      body: JSON.stringify(data),
    }).then(function (r) { return r.json().then(function (j) { j._status = r.status; return j; }); });
  }

  // --- Mobile menu ----------------------------------------------------------
  var menuBtn = document.querySelector("[data-menu]");
  if (menuBtn) menuBtn.addEventListener("click", function () {
    var nav = document.getElementById("mobile-nav");
    var open = nav.classList.toggle("open");
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
  });

  // --- Confirmations ---------------------------------------------------------
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-confirm]");
    if (b && !window.confirm(b.getAttribute("data-confirm"))) e.preventDefault();
  });

  // --- Find opportunities: picking a cause or a dropdown option searches straight away
  var panel = document.querySelector(".search-panel");
  if (panel) panel.addEventListener("change", function (e) {
    var t = e.target;
    if (t.name === "category") {
      var boxes = panel.querySelectorAll("input[name=category]");
      if (t.hasAttribute("data-chip-all")) boxes.forEach(function (b) { b.checked = b === t; });
      else {
        var all = panel.querySelector("[data-chip-all]"), any = false;
        boxes.forEach(function (b) { if (b !== all && b.checked) any = true; });
        all.checked = !any;
      }
    }
    if (t.name === "category" || t.tagName === "SELECT" || t.type === "checkbox") panel.submit();
  });

  // --- Location: ask only when the visitor chooses to; never track -----------
  var dlg = document.getElementById("loc-dialog");
  function msg(text) { var m = dlg && dlg.querySelector("[data-loc-msg]"); if (m) m.textContent = text || ""; }
  function afterLocation() {
    // Re-run the current page with the new location (drop any typed place so the saved one is used).
    var url = new URL(window.location.href);
    url.searchParams.delete("place"); url.searchParams.delete("lat"); url.searchParams.delete("lng"); url.searchParams.delete("page");
    if (url.pathname.indexOf("/opportunities") === 0) url.searchParams.set("sort", "nearest");
    if (url.pathname.indexOf("/search") === 0 && window.__lastAiPrompt) { sendAi(window.__lastAiPrompt); if (dlg) dlg.close(); return; }
    window.location.href = url.toString();
  }
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-loc-open]") && dlg) { msg(""); dlg.showModal(); }
    if (e.target.closest("[data-loc-close]") && dlg) dlg.close();
    if (e.target.closest("[data-loc-clear]")) post("/location/", { clear: true }).then(function () { window.location.reload(); });
    if (e.target.closest("[data-loc-geo]")) {
      if (!("geolocation" in navigator)) { msg("Your browser can't share location. Type a place instead."); return; }
      msg("Asking your browser…");
      navigator.geolocation.getCurrentPosition(function (pos) {
        post("/location/", { lat: pos.coords.latitude, lng: pos.coords.longitude }).then(function (r) {
          if (r.ok) afterLocation(); else msg(r.error || "Something went wrong. Try typing a place.");
        });
      }, function (err) {
        msg(err.code === 1 ? "No problem! Location is off. Type a suburb, town or city instead." : "We couldn't get your location. Type a place instead.");
        var input = document.getElementById("loc-place"); if (input) input.focus();
      }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 600000 });
    }
  });
  var locForm = document.querySelector("[data-loc-form]");
  if (locForm) locForm.addEventListener("submit", function (e) {
    e.preventDefault();
    var place = document.getElementById("loc-place").value;
    post("/location/", { place: place }).then(function (r) { if (r.ok) afterLocation(); else msg(r.error); });
  });

  // --- AI search -------------------------------------------------------------
  var thread = document.getElementById("ai-thread");
  var live = document.querySelector("[data-ai-live]");

  function bubble(cls, text) {
    var d = document.createElement("div"); d.className = "bubble " + cls; d.textContent = text; thread.appendChild(d); return d;
  }
  function sendAi(text, fresh) {
    text = (text || "").trim(); if (!text) return;
    window.__lastAiPrompt = text;
    var hello = thread.querySelector(".bubble.ai:only-child"); if (hello && !thread.dataset.started) hello.remove();
    thread.dataset.started = "1";
    bubble("user", text);
    var wait = document.createElement("div"); wait.className = "bubble ai";
    wait.innerHTML = '<span class="typing" aria-label="Searching"><i></i><i></i><i></i></span> <span class="tiny">Looking through live opportunities…</span>';
    thread.appendChild(wait);
    wait.scrollIntoView({ behavior: "smooth", block: "center" });
    var btn = live.querySelector("button"); btn.disabled = true;
    post("/api/ai/search", { message: text, new: !!fresh }).then(function (r) {
      var box = document.createElement("div"); box.className = "ai-thread";
      box.innerHTML = r.html || ('<div class="bubble ai">' + (r.error || "Sorry, something went wrong. Please try again.") + "</div>");
      wait.replaceWith(box);
      box.scrollIntoView({ behavior: "smooth", block: "start" });
    }).catch(function () {
      wait.textContent = "We couldn't reach the search just now. Check your connection and try again.";
    }).finally(function () { btn.disabled = false; live.querySelector("textarea").focus(); });
  }
  if (live && thread) {
    live.addEventListener("submit", function (e) {
      e.preventDefault();
      var ta = live.querySelector("textarea"); sendAi(ta.value); ta.value = "";
    });
    var q = new URLSearchParams(window.location.search);
    if (q.get("q") && !thread.querySelector(".bubble.user")) sendAi(q.get("q"), q.get("new"));
  }
  document.addEventListener("click", function (e) {
    var p = e.target.closest("[data-ai-prompt]");
    if (p) {
      if (live && thread) sendAi(p.getAttribute("data-ai-prompt"));
      else window.location.href = "/search/?q=" + encodeURIComponent(p.getAttribute("data-ai-prompt"));
    }
    if (e.target.closest("[data-ai-new]")) window.location.href = "/search/";
  });
  // Enter submits, Shift+Enter adds a line
  document.querySelectorAll("[data-ai-form] textarea").forEach(function (ta) {
    ta.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ta.form.requestSubmit(); }
    });
  });

  // --- Shift editor ------------------------------------------------------------
  var rows = document.getElementById("shift-rows");
  var total = document.getElementById("id_shifts-TOTAL_FORMS");
  var mins = function (v) { var p = (v || "").split(":"); return p.length === 2 ? +p[0] * 60 + +p[1] : null; };

  function showDuration(row) {
    var out = row.querySelector("[data-duration]");
    if (!out) return;
    var s = mins(row.querySelector("[data-time=start]").value), e = mins(row.querySelector("[data-time=end]").value);
    if (s === null || e === null) { out.textContent = ""; return; }
    var d = e > s ? e - s : e + 1440 - s, h = Math.floor(d / 60), m = d % 60;
    out.textContent = "(" + (h ? h + " h" : "") + (h && m ? " " : "") + (m ? m + " min" : "") + (e <= s ? ", overnight" : "") + ")";
  }

  function renumber() {  // keep form indexes 0..n-1 after a new row is removed
    Array.prototype.forEach.call(rows.children, function (row, i) {
      row.querySelectorAll("[name],[id],[for]").forEach(function (el) {
        ["name", "id", "for"].forEach(function (a) {
          if (el.hasAttribute(a)) el.setAttribute(a, el.getAttribute(a).replace(/shifts-\d+-/, "shifts-" + i + "-"));
        });
      });
    });
    total.value = rows.children.length;
  }

  if (rows) {
    rows.querySelectorAll(".shift-row").forEach(showDuration);
    rows.addEventListener("change", function (e) {
      var row = e.target.closest(".shift-row");
      if (!row) return;
      if (e.target.matches("[data-time=start]")) {
        // Pick a sensible end time (2 hours later) if none is set yet, or it's now before the start.
        var end = row.querySelector("[data-time=end]"), s = mins(e.target.value), en = mins(end.value);
        if (s !== null && (en === null || en <= s)) {
          var t = Math.min(s + 120, 23 * 60 + 45), v = ("0" + Math.floor(t / 60)).slice(-2) + ":" + ("0" + t % 60).slice(-2);
          if (end.querySelector("option[value='" + v + "']")) end.value = v;
        }
      }
      showDuration(row);
    });
    rows.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-remove-shift]");
      if (!btn) return;
      var row = btn.closest(".shift-row");
      if (rows.children.length === 1) {  // always keep one row: just clear it
        row.querySelectorAll("input:not([type=hidden]), select").forEach(function (el) { el.value = ""; });
        showDuration(row);
        return;
      }
      row.remove();
      renumber();
    });
  }

  var add = document.querySelector("[data-add-shift]");
  if (add) add.addEventListener("click", function () {
    var n = parseInt(total.value, 10);
    rows.insertAdjacentHTML("beforeend", document.getElementById("shift-template").innerHTML.replace(/__prefix__/g, n));
    total.value = n + 1;
    // Copy the previous row's times and volunteer count to save typing.
    var prev = rows.children[rows.children.length - 2], row = rows.lastElementChild;
    if (prev) ["start", "end", "required_volunteers"].forEach(function (f) {
      var a = prev.querySelector("[name$='-" + f + "']"), b = row.querySelector("[name$='-" + f + "']");
      if (a && b) b.value = a.value;
    });
    showDuration(row);
    row.querySelector("input[type=date]").focus();
  });
})();
