// TriageDesk demo page. No framework. Every model- or user-derived string is inserted with
// textContent (never as HTML), so nothing a ticket or a model says can run as markup.
(function () {
  "use strict";

  var MAX_BODY = 2000;
  var COPY = {
    subjectRequired: "Subject is required (up to 200 characters).",
    bodyRequired: "Body is required (up to 2,000 characters).",
    requesterRequired: "Choose a requester.",
    loading: "Working on it. This usually takes 10-25 seconds.",
    network: "Could not reach the server. The free host may be waking up; wait about a minute and try again.",
    rateLimit: function (n) { return "Too many requests. Try again in " + n + " seconds."; },
    dailyCap: "The demo's daily budget is used up. It resets at 00:00 UTC. You can watch the recorded demo in the README.",
    timeout: "This took too long. Please try again.",
    internal: "Something went wrong on our side. Please try again.",
    invalid: function (msg) { return "Please check the form: " + msg; }
  };
  var README_URL = "https://github.com/debehera/triagedesk/blob/main/README.md";
  var BADGES = {
    AUTO_RESOLVED: { cls: "badge-auto", icon: "✓", label: "AUTO RESOLVED" },
    PENDING_APPROVAL: { cls: "badge-pending", icon: "◷", label: "PENDING APPROVAL" },
    ESCALATED: { cls: "badge-escalated", icon: "↑", label: "ESCALATED" }
  };

  var form = document.getElementById("ticket-form");
  var sampleSelect = document.getElementById("sample");
  var requesterSelect = document.getElementById("requester");
  var subjectInput = document.getElementById("subject");
  var bodyInput = document.getElementById("body");
  var counter = document.getElementById("body-count");
  var notice = document.getElementById("notice");
  var submitButton = document.getElementById("submit");
  var result = document.getElementById("result");
  var samples = [];
  var busy = false;
  var cooldownTimer = null;
  var previousResult = [];   // what the result panel showed before the current request

  // ---------- small DOM helpers (textContent only) ----------

  function el(tag, options, children) {
    var node = document.createElement(tag);
    options = options || {};
    if (options.cls) { node.className = options.cls; }
    if (options.text !== undefined) { node.textContent = String(options.text); }
    if (options.attrs) {
      Object.keys(options.attrs).forEach(function (key) { node.setAttribute(key, options.attrs[key]); });
    }
    (children || []).forEach(function (child) { if (child) { node.appendChild(child); } });
    return node;
  }

  function clear(node) { node.replaceChildren(); }

  function setFieldError(input, errorNode, message) {
    if (message) {
      errorNode.textContent = message;
      errorNode.hidden = false;
      input.setAttribute("aria-invalid", "true");
    } else {
      errorNode.textContent = "";
      errorNode.hidden = true;
      input.removeAttribute("aria-invalid");
    }
  }

  function clearFieldErrors() {
    setFieldError(subjectInput, document.getElementById("subject-error"), "");
    setFieldError(bodyInput, document.getElementById("body-error"), "");
    setFieldError(requesterSelect, document.getElementById("requester-error"), "");
  }

  function showNotice(message, options) {
    options = options || {};
    clear(notice);
    notice.appendChild(el("p", { text: message }));
    if (options.readmeLink) {
      notice.appendChild(el("p", {}, [el("a", { text: "Open the README", attrs: { href: README_URL } })]));
    }
    if (options.retry) {
      var retry = el("button", { text: "Try again", attrs: { type: "button" } });
      retry.addEventListener("click", submit);
      notice.appendChild(retry);
    }
    notice.hidden = false;
  }

  function hideNotice() { clear(notice); notice.hidden = true; }

  function updateCounter() {
    var n = bodyInput.value.length;
    counter.textContent = n + " / " + MAX_BODY;
    counter.classList.toggle("warn", n >= 1900);
  }

  function setBusy(value) {
    busy = value;
    submitButton.disabled = value || cooldownTimer !== null;
    submitButton.textContent = value ? "Triaging..." : "Triage";
  }

  // ---------- loading the pickers ----------

  function getJson(url) {
    return fetch(url, { headers: { Accept: "application/json" } }).then(function (response) {
      if (!response.ok) { throw new Error("HTTP " + response.status); }
      return response.json();
    });
  }

  function loadPickers() {
    getJson("/api/samples").then(function (data) {
      samples = data.samples || [];
      samples.forEach(function (sample, index) {
        sampleSelect.appendChild(el("option", { text: sample.subject, attrs: { value: String(index) } }));
      });
    }).catch(function () { showNotice(COPY.network); });

    getJson("/api/requesters").then(function (data) {
      (data.requesters || []).forEach(function (user) {
        var label = user.status === "disabled"
          ? user.name + " (disabled account)"
          : user.name + " (" + user.role + ")";
        requesterSelect.appendChild(el("option", { text: label, attrs: { value: user.id } }));
      });
    }).catch(function () { showNotice(COPY.network); });
  }

  sampleSelect.addEventListener("change", function () {
    var sample = samples[Number(sampleSelect.value)];
    if (!sample) { return; }
    subjectInput.value = sample.subject;
    bodyInput.value = sample.body;
    requesterSelect.value = sample.requester_id;
    clearFieldErrors();
    hideNotice();
    updateCounter();
  });
  bodyInput.addEventListener("input", updateCounter);

  // ---------- rendering a result ----------

  function section(title, content) {
    return el("div", { cls: "result-section" }, [el("h3", { text: title }), content]);
  }

  function renderHits(hits) {
    if (!hits || hits.length === 0) { return null; }
    var box = el("div", { cls: "hits" }, [el("h3", { text: "Guardrails that acted" })]);
    hits.forEach(function (hit) {
      var change = hit.from_outcome === hit.to_outcome
        ? "recorded, outcome stays " + hit.from_outcome
        : hit.from_outcome + " → " + hit.to_outcome;
      // Most messages already start with the rule id ("G2: ..."); do not repeat it.
      var named = hit.message.indexOf(hit.rule_id) === 0;
      box.appendChild(el("div", { cls: "hit" }, [
        named ? null : el("strong", { text: hit.rule_id + ": " }),
        el("span", { text: hit.message + " (" + change + ")" })
      ]));
    });
    return box;
  }

  function renderToolTable(calls) {
    var head = el("tr", {}, ["Tool", "Arguments", "OK", "Error", "ms"].map(function (name) {
      return el("th", { text: name, attrs: { scope: "col" } });
    }));
    var body = calls.map(function (call) {
      return el("tr", {}, [
        el("td", { text: call.name }),
        el("td", { cls: "args", text: JSON.stringify(call.args) }),
        el("td", { text: call.ok ? "yes" : "no" }),
        el("td", { text: call.error_code || "" }),
        el("td", { text: call.ms })
      ]);
    });
    return el("div", { cls: "table-wrap" }, [
      el("table", {}, [el("thead", {}, [head]), el("tbody", {}, body)])
    ]);
  }

  function renderStep(step, data) {
    var summary = el("summary", {}, [
      el("span", { text: step.step + " " }),
      el("span", { cls: "step-ms", text: step.ms + " ms" })
    ]);
    var children = [summary];
    var detail = {};
    Object.keys(step.detail || {}).forEach(function (key) {
      if (key !== "tool_calls") { detail[key] = step.detail[key]; }  // shown as a table below
    });
    if (Object.keys(detail).length > 0) {
      children.push(el("p", { cls: "detail-json", text: JSON.stringify(detail) }));
    }
    if (step.step === "diagnose" && data.facts && data.facts.tool_calls && data.facts.tool_calls.length) {
      children.push(renderToolTable(data.facts.tool_calls));
    }
    return el("details", { cls: "step" }, children);
  }

  function formatTotals(data) {
    var usage = data.usage || {};
    var seconds = (data.latency_ms / 1000).toFixed(1);
    return "Totals: " + usage.input_tokens + " in / " + usage.output_tokens + " out tokens | cache read " +
      usage.cache_read_tokens + " | $" + Number(usage.cost_usd).toFixed(4) + " | " + seconds + " s";
  }

  function renderResult(data) {
    clear(result);
    var badge = BADGES[data.final_outcome] || { cls: "badge-escalated", icon: "!", label: data.final_outcome };
    result.appendChild(el("span", { cls: "badge " + badge.cls }, [
      el("span", { text: badge.icon, attrs: { "aria-hidden": "true" } }),
      el("span", { text: badge.label })
    ]));

    var cls = data.classification;
    if (cls) {
      result.appendChild(el("p", {
        cls: "summary-line",
        text: cls.category + " | " + cls.severity + " | confidence " + Number(cls.confidence).toFixed(2)
      }));
      if (cls.affected_system) {
        result.appendChild(el("p", { cls: "affected", text: "Affected: " + cls.affected_system }));
      }
    }

    var resolution = data.resolution;
    if (data.final_outcome === "AUTO_RESOLVED" && resolution) {
      var title = "Message to requester" + (resolution.kb_article_id ? " (from " + resolution.kb_article_id + ")" : "");
      var steps = el("ol", {}, (resolution.requester_steps || []).map(function (text) { return el("li", { text: text }); }));
      result.appendChild(section(title, steps));
    } else {
      var handoff = resolution && resolution.handoff_summary
        ? resolution.handoff_summary
        : "No handoff summary was produced; a person should read the reasons below.";
      result.appendChild(section("Handoff to service desk", el("p", { text: handoff })));
    }

    var reasons = data.reasons || [];
    var items = reasons.map(function (reason) {
      if (reason.indexOf("ERR:") === 0) {
        return el("li", { cls: "reason-error", text: "Internal problem: " + reason.slice(4).trim() });
      }
      return el("li", { text: reason });
    });
    if (items.length === 0) {
      items.push(el("li", { text: data.final_outcome === "AUTO_RESOLVED"
        ? "No guardrail raised the outcome." : "No reason was recorded." }));
    }
    result.appendChild(section("Why this outcome", el("ul", {}, items)));

    var hits = renderHits(data.guardrail_hits);
    if (hits) { result.appendChild(hits); }

    var trace = data.trace || [];
    var traceChildren = [el("summary", { text: "Trace (" + trace.length + " steps)" })];
    trace.forEach(function (step) { traceChildren.push(renderStep(step, data)); });
    traceChildren.push(el("p", { cls: "totals", text: formatTotals(data) }));
    result.appendChild(el("details", { cls: "trace" }, traceChildren));
    result.appendChild(el("p", { cls: "caption", text: "Ticket " + data.ticket_id }));
  }

  function renderLoading() {
    clear(result);
    result.appendChild(el("div", { cls: "loading" }, [
      el("span", { cls: "spinner", attrs: { "aria-hidden": "true" } }),
      el("span", { text: COPY.loading })
    ]));
  }

  function restorePrevious() {
    // After an error keep whatever was on screen before, so a failed run does not wipe a result.
    clear(result);
    if (previousResult.length > 0) {
      previousResult.forEach(function (node) { result.appendChild(node); });
    } else {
      renderIdle();
    }
  }

  function renderIdle() {
    clear(result);
    result.appendChild(el("p", {
      cls: "empty",
      text: "Nothing yet. Pick a sample ticket on the left, or write your own, then press Triage."
    }));
  }

  // ---------- errors and the rate-limit countdown ----------

  function startCooldown(seconds) {
    var remaining = Math.max(1, Number(seconds) || 1);
    if (cooldownTimer !== null) { window.clearInterval(cooldownTimer); }
    submitButton.disabled = true;
    showNotice(COPY.rateLimit(remaining));
    cooldownTimer = window.setInterval(function () {
      remaining -= 1;
      if (remaining <= 0) {
        window.clearInterval(cooldownTimer);
        cooldownTimer = null;
        hideNotice();
        setBusy(false);
      } else {
        showNotice(COPY.rateLimit(remaining));
      }
    }, 1000);
  }

  function handleError(response, payload) {
    var error = (payload && payload.error) || {};
    var code = error.code;
    if (response.status === 429 || code === "RATE_LIMITED") {
      var header = response.headers.get("Retry-After");
      startCooldown(header);
    } else if (response.status === 503 || code === "DAILY_CAP") {
      showNotice(COPY.dailyCap, { readmeLink: true });
    } else if (response.status === 422 || response.status === 413 || code === "INVALID_INPUT") {
      showNotice(COPY.invalid(error.message || "invalid input"));
    } else if (response.status === 504 || code === "TIMEOUT") {
      showNotice(COPY.timeout, { retry: true });
    } else {
      showNotice(COPY.internal, { retry: true });
    }
    restorePrevious();
  }

  // ---------- submitting ----------

  function validate() {
    clearFieldErrors();
    var ok = true;
    if (!subjectInput.value.trim()) {
      setFieldError(subjectInput, document.getElementById("subject-error"), COPY.subjectRequired);
      ok = false;
    }
    if (!bodyInput.value.trim()) {
      setFieldError(bodyInput, document.getElementById("body-error"), COPY.bodyRequired);
      ok = false;
    }
    if (!requesterSelect.value) {
      setFieldError(requesterSelect, document.getElementById("requester-error"), COPY.requesterRequired);
      ok = false;
    }
    return ok;
  }

  function submit() {
    if (busy || cooldownTimer !== null || !validate()) { return; }
    hideNotice();
    setBusy(true);
    previousResult = Array.prototype.slice.call(result.childNodes);
    renderLoading();
    var payload = {
      subject: subjectInput.value.trim(),
      body: bodyInput.value.trim(),
      requester_id: requesterSelect.value
    };
    fetch("/api/triage", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify(payload)
    }).then(function (response) {
      return response.json().catch(function () { return null; }).then(function (data) {
        if (response.ok && data) { renderResult(data); } else { handleError(response, data); }
      });
    }).catch(function () {
      showNotice(COPY.network, { retry: true });
      restorePrevious();
    }).then(function () {
      if (cooldownTimer === null) { setBusy(false); } else { busy = false; submitButton.textContent = "Triage"; }
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    submit();
  });

  updateCounter();
  loadPickers();
})();
