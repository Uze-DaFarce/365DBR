(function () {
  "use strict";

  var THEME_KEY = "si-workbench-theme";
  var TAB_IDS = ["tier1", "tier2", "tier3", "tier4"];
  var PASS_STATES = { pass: true, supported_by_tier1: true };

  document.addEventListener("DOMContentLoaded", init);

  function init() {
    bindTheme();
    bindTabs();
    byId("evaluate-form").addEventListener("submit", onEvaluate);
    byId("classify-form").addEventListener("submit", onClassify);
    loadHealth();
  }

  function byId(id) {
    var node = document.getElementById(id);
    if (!node) {
      throw new Error("Missing #" + id);
    }
    return node;
  }

  function h(tag, options) {
    var node = document.createElement(tag);
    var opts = options || {};
    if (opts.className) {
      node.className = opts.className;
    }
    if (opts.text != null) {
      node.textContent = String(opts.text);
    }
    var attrs = opts.attrs || {};
    Object.keys(attrs).forEach(function (key) {
      var value = attrs[key];
      if (value == null || value === false) {
        return;
      }
      node.setAttribute(key, value === true ? "" : String(value));
    });
    (opts.children || []).forEach(function (child) {
      if (child) {
        node.appendChild(child);
      }
    });
    return node;
  }

  function clear(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function fetchJson(url) {
    return fetch(url, { headers: { Accept: "application/json" }, cache: "no-store" }).then(function (response) {
      return response.text().then(function (text) {
        var body = null;
        if (text) {
          try {
            body = JSON.parse(text);
          } catch (err) {
            body = null;
          }
        }
        return { status: response.status, body: body };
      });
    });
  }

  function currentTheme() {
    var set = document.documentElement.getAttribute("data-theme");
    if (set === "light" || set === "dark") {
      return set;
    }
    return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function applyTheme(theme) {
    document.documentElement.setAttribute("data-theme", theme);
    byId("theme-toggle").textContent = theme === "dark" ? "Use light theme" : "Use dark theme";
  }

  function bindTheme() {
    var stored = null;
    try {
      stored = localStorage.getItem(THEME_KEY);
    } catch (err) {
      stored = null;
    }
    if (stored === "light" || stored === "dark") {
      applyTheme(stored);
    } else {
      byId("theme-toggle").textContent = currentTheme() === "dark" ? "Use light theme" : "Use dark theme";
    }
    byId("theme-toggle").addEventListener("click", function () {
      var next = currentTheme() === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        localStorage.setItem(THEME_KEY, next);
      } catch (err) {
        /* Private mode can refuse storage. The theme still applies for this page. */
      }
    });
  }

  function bindTabs() {
    var list = document.querySelector(".tabs");
    if (!list) {
      return;
    }
    list.addEventListener("click", function (event) {
      var target = event.target;
      if (!target || !target.closest) {
        return;
      }
      var button = target.closest("button[role='tab']");
      if (!button) {
        return;
      }
      selectTab(button.id.replace("tab-", ""));
      button.focus();
    });
    list.addEventListener("keydown", function (event) {
      var current = document.activeElement;
      if (!current || current.getAttribute("role") !== "tab") {
        return;
      }
      var index = TAB_IDS.indexOf(current.id.replace("tab-", ""));
      if (index < 0) {
        return;
      }
      var next = index;
      if (event.key === "ArrowRight") {
        next = (index + 1) % TAB_IDS.length;
      } else if (event.key === "ArrowLeft") {
        next = (index - 1 + TAB_IDS.length) % TAB_IDS.length;
      } else if (event.key === "Home") {
        next = 0;
      } else if (event.key === "End") {
        next = TAB_IDS.length - 1;
      } else {
        return;
      }
      event.preventDefault();
      selectTab(TAB_IDS[next]);
      byId("tab-" + TAB_IDS[next]).focus();
    });
  }

  function selectTab(id) {
    TAB_IDS.forEach(function (item) {
      var selected = item === id;
      var tab = byId("tab-" + item);
      var panel = byId("panel-" + item);
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
    });
  }

  function loadHealth() {
    fetchJson("/api/v1/health")
      .then(function (result) {
        var body = result.body;
        if (result.status !== 200 || !body || body.ok !== true) {
          byId("health-status").textContent = "Vault health did not answer.";
          return;
        }
        setCount("count-tier1", body.tier1_verses);
        setCount("count-tier2", body.tier2_observable_reality);
        setCount("count-tier3", body.tier3_verified_wisdom);
        setCount("count-tier4", body.tier4_cached_sources);
        byId("health-status").textContent = "Live counts from the local vault.";
      })
      .catch(function () {
        byId("health-status").textContent = "Vault health did not answer.";
      });
  }

  function setCount(id, value) {
    byId(id).textContent = typeof value === "number" && Number.isFinite(value) ? value.toLocaleString("en-US") : "—";
  }

  function onEvaluate(event) {
    event.preventDefault();
    var claim = byId("claim").value.trim();
    var source = byId("source-url").value.trim();
    var button = byId("evaluate-submit");
    var status = byId("evaluate-status");
    hideEvaluation();
    if (!claim) {
      status.textContent = "Enter a claim.";
      return;
    }
    button.disabled = true;
    status.textContent = "Evaluating against the local vault…";
    var params = new URLSearchParams();
    params.set("q", claim);
    if (source) {
      params.set("url", source);
    }
    fetchJson("/api/v1/evaluate?" + params.toString())
      .then(function (result) {
        button.disabled = false;
        var body = result.body;
        if (!body || body.ok !== true) {
          status.textContent = body && body.error ? String(body.error) : "The vault did not evaluate that claim.";
          return;
        }
        status.textContent = summary(body);
        renderEvaluation(body);
      })
      .catch(function () {
        button.disabled = false;
        status.textContent = "The vault did not answer.";
      });
  }

  function hideEvaluation() {
    byId("refuted").hidden = true;
    byId("bleed").hidden = true;
    byId("checks").hidden = true;
    byId("filters").hidden = true;
    byId("silence").hidden = true;
    byId("results").hidden = true;
  }

  function isRefuted(payload) {
    var report = payload.seven_checks || {};
    return payload.status === "contradicts_tier1" || report.status === "refuted_by_tier1";
  }

  function summary(payload) {
    var audit = payload.audit || {};
    var counts = [
      "Tier 1 " + num(audit.tier1_count),
      "Tier 2 " + num(audit.tier2_count),
      "Tier 3 " + num(audit.tier3_count),
      "Tier 4 " + num(audit.tier4_count),
    ].join(" · ");
    if (isRefuted(payload)) {
      return "Refuted by Tier 1 (Scripture). " + counts + ".";
    }
    if (payload.status === "tier1_silent") {
      return "Tier 1 is silent. Lower tiers are provenance. " + counts + ".";
    }
    if (payload.bleed_blocked === true) {
      return "Bleed blocked this claim. " + counts + ".";
    }
    return "Tier 1 has spoken. " + counts + ".";
  }

  function num(value) {
    return typeof value === "number" ? String(value) : "0";
  }

  function renderEvaluation(payload) {
    renderRefutation(payload);
    renderBleed();
    renderChecks(payload);
    renderTiers(payload);
    renderSilence(payload);
    renderFilters(payload);
  }

  function renderRefutation(payload) {
    var banner = byId("refuted");
    clear(banner);
    if (!isRefuted(payload)) {
      banner.hidden = true;
      return;
    }
    banner.hidden = false;
    banner.appendChild(h("p", { className: "kicker", text: "Tier 1" }));
    banner.appendChild(h("p", { className: "refuted-title", text: "Refuted by Tier 1 (Scripture)" }));
    banner.appendChild(
      h("p", {
        text: typeof payload.reason === "string" && payload.reason
          ? payload.reason
          : "This claim contradicts Tier 1 Scripture.",
      }),
    );
    var verses = refutingVerses(payload);
    if (!verses.length) {
      return;
    }
    var list = h("ul", { className: "refuted-list" });
    verses.forEach(function (row) {
      var id = row && row.verse_id ? String(row.verse_id) : String(row || "");
      var text = row && row.text ? " — " + String(row.text) : "";
      list.appendChild(h("li", { text: id + text }));
    });
    banner.appendChild(list);
  }

  function refutingVerses(payload) {
    if (Array.isArray(payload.refuting_verses) && payload.refuting_verses.length) {
      return payload.refuting_verses;
    }
    var report = payload.seven_checks || {};
    if (!Array.isArray(report.refuting_verses)) {
      return [];
    }
    return report.refuting_verses.map(function (verseId) {
      return { verse_id: verseId };
    });
  }

  function renderBleed() {
    var banner = byId("bleed");
    clear(banner);
    banner.hidden = true;
  }

  function renderSilence(payload) {
    var banner = byId("silence");
    clear(banner);
    if (isRefuted(payload) || payload.status !== "tier1_silent") {
      banner.hidden = true;
      return;
    }
    banner.hidden = false;
    banner.appendChild(h("p", { className: "kicker", text: "Tier 1 silence" }));
    banner.appendChild(h("p", { className: "silence-title", text: "Tier 1 is silent" }));
    banner.appendChild(
      h("p", {
        text: typeof payload.reason === "string" && payload.reason
          ? payload.reason
          : "Tier 1 is silent. Lower tiers are not Scriptural authority.",
      }),
    );
    banner.appendChild(
      h("p", {
        text: "Matching Tier 2, Tier 3, and Tier 4 rows below are labeled provenance. They are not Scriptural authority.",
      }),
    );
  }

  function renderFilters(payload) {
    var strip = byId("filters");
    clear(strip);
    var badges = filterBadges(payload.parsed_query);
    if (!badges.length) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    badges.forEach(function (label) {
      strip.appendChild(h("span", { className: "badge", text: label }));
    });
  }

  function filterBadges(parsed) {
    if (!parsed || typeof parsed !== "object") {
      return [];
    }
    var badges = [];
    listOf(parsed.phrases).forEach(function (item) {
      badges.push('"' + item + '"');
    });
    listOf(parsed.required).forEach(function (item) {
      badges.push("+" + item);
    });
    listOf(parsed.excluded).forEach(function (item) {
      badges.push("-" + item);
    });
    var filters = parsed.filters && typeof parsed.filters === "object" ? parsed.filters : {};
    Object.keys(filters).forEach(function (key) {
      var value = filters[key];
      var text = Array.isArray(value) ? value.join(",") : String(value);
      if (text !== "") {
        badges.push(key + ":" + text);
      }
    });
    return badges;
  }

  function listOf(value) {
    if (!Array.isArray(value)) {
      return [];
    }
    return value.filter(function (item) {
      return typeof item === "string" && item !== "";
    });
  }

  function renderChecks(payload) {
    var box = byId("checks");
    var report = payload.seven_checks || {};
    var checks = Array.isArray(report.checks) ? report.checks : [];
    var tokens = assumptionTokens(report, payload.tier2);
    clear(box);
    box.hidden = false;
    box.appendChild(h("h3", { text: "Patricia Engler's 7 checks" }));
    var head = h("div", { className: "check-head" });
    head.appendChild(h("span", { className: markClass(report.status), text: markLabel(report.status) }));
    head.appendChild(h("span", { text: report.status ? String(report.status) : "no status" }));
    box.appendChild(head);
    var strip = h("p", { className: "note" });
    if (tokens.length) {
      strip.appendChild(document.createTextNode("Assumptions flagged: "));
      tokens.forEach(function (token) {
        strip.appendChild(h("span", { className: "token", text: token }));
      });
    } else {
      strip.textContent = "No assumption tokens were surfaced.";
    }
    box.appendChild(strip);
    var list = h("ol", { className: "check-list" });
    checks.forEach(function (check) {
      list.appendChild(renderCheck(check));
    });
    box.appendChild(list);
  }

  function renderCheck(check) {
    var item = h("li", { className: "check card" });
    var head = h("div", { className: "check-head" });
    var status = check && check.status;
    head.appendChild(h("span", { className: markClass(status), text: markLabel(status) }));
    var number = check && check.number ? String(check.number) : "?";
    var name = check && check.name ? String(check.name) : "Check";
    head.appendChild(h("strong", { text: "Check " + number + " · " + name }));
    item.appendChild(head);
    item.appendChild(h("p", { text: check && check.detail ? String(check.detail) : "" }));
    var flags = check && Array.isArray(check.flags) ? check.flags : [];
    flags.forEach(function (flag) {
      if (!flag) {
        return;
      }
      var code = flag.code ? String(flag.code) : "flag";
      var detail = flag.detail ? String(flag.detail) : "";
      item.appendChild(h("p", { className: "flag-line", text: code + (detail ? ": " + detail : "") }));
    });
    return item;
  }

  function markLabel(status) {
    return PASS_STATES[status] ? "Pass" : "Flag";
  }

  function markClass(status) {
    return PASS_STATES[status] ? "badge pass" : "badge flag";
  }

  function assumptionTokens(report, tier2) {
    var found = [];
    var seen = {};
    function add(token) {
      if (typeof token !== "string" || token === "" || seen[token]) {
        return;
      }
      seen[token] = true;
      found.push(token);
    }
    var checks = report && Array.isArray(report.checks) ? report.checks : [];
    checks.forEach(function (check) {
      var data = check && check.data;
      if (data && Array.isArray(data.assumptions_flagged)) {
        data.assumptions_flagged.forEach(add);
      }
      var flags = check && Array.isArray(check.flags) ? check.flags : [];
      flags.forEach(function (flag) {
        if (flag && flag.code === "assumptions_flagged") {
          add(flag.detail);
        }
      });
    });
    rows(tier2).forEach(function (row) {
      if (Array.isArray(row.assumptions_flagged)) {
        row.assumptions_flagged.forEach(add);
      }
    });
    return found;
  }

  function renderTiers(payload) {
    var halted = isRefuted(payload);
    var silent = payload.status === "tier1_silent";
    var tier1 = payload.tier1 && Array.isArray(payload.tier1.hits) ? payload.tier1.hits : [];
    var tier2 = halted ? [] : rows(payload.tier2);
    var tier3 = halted ? [] : rows(payload.tier3);
    var tier4 = halted ? [] : rows(payload.tier4);
    byId("tab-tier1").textContent = "Tier 1 Scripture (" + tier1.length + ")";
    byId("tab-tier2").textContent = "Tier 2 Observable Reality (" + tier2.length + ")";
    byId("tab-tier3").textContent = "Tier 3 Verified Wisdom (" + tier3.length + ")";
    byId("tab-tier4").textContent = "Tier 4 Frozen Cache (" + tier4.length + ")";
    fillPanel("panel-tier1", tier1Panel(tier1, silent));
    fillPanel("panel-tier2", tier2Panel(tier2, halted, silent));
    fillPanel("panel-tier3", tier3Panel(tier3, halted, silent));
    fillPanel("panel-tier4", tier4Panel(tier4, halted, silent));
    byId("results").hidden = false;
    selectTab("tier1");
  }

  function fillPanel(id, nodes) {
    var panel = byId(id);
    clear(panel);
    nodes.forEach(function (node) {
      panel.appendChild(node);
    });
  }

  function rows(value) {
    return Array.isArray(value) ? value.filter(function (row) { return row && typeof row === "object"; }) : [];
  }

  function tier1Panel(hits, silent) {
    var nodes = [
      h("p", {
        className: "note",
        text: "The result means the word is written. It does not mean God said it.",
      }),
    ];
    if (!hits.length) {
      nodes.push(h("p", { text: silent ? "Tier 1 is silent on this claim." : "No Tier 1 row matched this claim." }));
      return nodes;
    }
    var list = h("ul", { className: "card-list" });
    hits.forEach(function (hit) {
      var card = h("li", { className: "card" });
      var head = h("div", { className: "card-head" });
      head.appendChild(h("strong", { text: textOf(hit.verse_id) }));
      if (hit.translation) {
        head.appendChild(h("span", { className: "badge pass", text: textOf(hit.translation) }));
      }
      if (hit.speaker_status) {
        head.appendChild(h("span", { text: "Speaker: " + textOf(hit.speaker_status) }));
      }
      if (hit.refuted_speaker === true) {
        head.appendChild(h("span", { className: "badge flag", text: "Refuted speaker" }));
      } else if (hit.non_divine_speaker === true) {
        head.appendChild(h("span", { className: "badge flag", text: "Not a divine endorsement" }));
      }
      if (hit.speaker_veracity) {
        head.appendChild(h("span", { text: "Veracity: " + textOf(hit.speaker_veracity) }));
      }
      card.appendChild(head);
      card.appendChild(h("p", { className: "verse", text: textOf(hit.text) }));
      var facts = h("dl", { className: "facts" });
      addFact(facts, "Pass", hit.pass_id);
      addFact(facts, "Veracity warning", hit.veracity_warning);
      card.appendChild(facts);
      list.appendChild(card);
    });
    nodes.push(list);
    return nodes;
  }

  function tier2Panel(hits, halted, silent) {
    var nodes = [
      h("p", {
        className: "note",
        text: halted
          ? "Refuted by Tier 1. Tier 2 is halted."
          : silent
            ? "Tier 1 is silent. These rows are Tier 2 provenance. They are not Scriptural authority."
            : "Observable reality sits beside Scripture only when Tier 1 has spoken. Assumptions stay visible.",
      }),
    ];
    if (!hits.length) {
      nodes.push(h("p", { text: halted ? "No Tier 2 row is shown." : "No Tier 2 row matched this claim." }));
      return nodes;
    }
    nodes.push(cardList(hits, function (row) {
      var card = h("li", { className: "card" });
      card.appendChild(h("h3", { text: textOf(row.title) }));
      if (silent) {
        card.appendChild(provenanceBadge(row, 2));
      }
      card.appendChild(h("p", { text: textOf(row.summary) }));
      var badges = h("div", { className: "badge-row" });
      var flags = Array.isArray(row.assumptions_flagged) ? row.assumptions_flagged : [];
      if (!flags.length) {
        badges.appendChild(h("span", { className: "badge pass", text: "No assumptions flagged" }));
      }
      flags.forEach(function (token) {
        badges.appendChild(h("span", { className: "token", text: textOf(token) }));
      });
      card.appendChild(badges);
      var facts = h("dl", { className: "facts" });
      addFact(facts, "Primary source", row.primary_source);
      addFact(facts, "Category", row.category);
      addFact(facts, "Verification", row.verification_status);
      addFact(facts, "Location", row.location);
      addFact(facts, "Corroborated verses", joinList(row.corroborated_verses));
      card.appendChild(facts);
      return card;
    }));
    return nodes;
  }

  function tier3Panel(hits, halted, silent) {
    var nodes = [
      h("p", {
        className: "note",
        text: halted
          ? "Refuted by Tier 1. Tier 3 is halted."
          : silent
            ? "Tier 1 is silent. These rows are Tier 3 provenance. They are not Scriptural authority."
            : "Verified wisdom is metadata. It is not a Tier 1 answer.",
      }),
    ];
    if (!hits.length) {
      nodes.push(h("p", { text: halted ? "No Tier 3 row is shown." : "No Tier 3 row matched this claim." }));
      return nodes;
    }
    nodes.push(cardList(hits, function (row) {
      var card = h("li", { className: "card" });
      var head = h("div", { className: "card-head" });
      head.appendChild(h("h3", { text: textOf(row.title) }));
      if (silent) {
        head.appendChild(provenanceBadge(row, 3));
      }
      if (row.source_org) {
        head.appendChild(h("span", { className: "badge pass", text: textOf(row.source_org) }));
      }
      card.appendChild(head);
      card.appendChild(h("p", { text: textOf(row.summary_meta) }));
      var facts = h("dl", { className: "facts" });
      addFact(facts, "Kind", row.kind);
      addFact(facts, "Author", row.author);
      addFact(facts, "Published", row.publish_date);
      addFact(facts, "URL", row.url);
      addFact(facts, "Topics", joinList(row.topic_tags));
      addFact(facts, "Referenced verses", joinList(row.referenced_verses));
      addFact(facts, "Verification", row.verification_status);
      card.appendChild(facts);
      return card;
    }));
    return nodes;
  }

  function tier4Panel(hits, halted, silent) {
    var nodes = [
      h("p", {
        className: "note",
        text: halted
          ? "Refuted by Tier 1. Tier 4 is halted."
          : silent
            ? "Tier 1 is silent. These rows are frozen Tier 4 provenance. They are not Scriptural authority."
            : "Frozen local cache. The live URL is not requested.",
      }),
    ];
    if (!hits.length) {
      nodes.push(h("p", { text: halted ? "No Tier 4 row is shown." : "No frozen cache row matched this claim." }));
      return nodes;
    }
    nodes.push(cardList(hits, function (row) {
      var card = h("li", { className: "card" });
      var head = h("div", { className: "card-head" });
      head.appendChild(h("h3", { text: textOf(row.title) }));
      head.appendChild(h("span", { className: "badge pass", text: "Frozen cache" }));
      if (silent) {
        head.appendChild(provenanceBadge(row, 4));
      }
      card.appendChild(head);
      card.appendChild(h("p", { text: textOf(row.summary_meta) }));
      var facts = h("dl", { className: "facts" });
      addFact(facts, "Organization", row.source_org);
      addFact(facts, "Source type", row.source_type);
      addFact(facts, "Caption quality", row.caption_quality);
      addFact(facts, "URL", row.url);
      addFact(facts, "Canonical source", row.canonical_source);
      addFact(facts, "Local snapshot", row.local_relpath);
      addFact(facts, "SHA-256", row.content_sha256);
      addFact(facts, "Referenced verses", joinList(row.referenced_verses));
      addFact(facts, "Verification", row.verification_status);
      card.appendChild(facts);
      return card;
    }));
    return nodes;
  }

  function provenanceBadge(row, tier) {
    var number = row && typeof row.tier === "number" ? row.tier : tier;
    return h("span", { className: "badge flag", text: "Tier " + number + " · Not Scriptural authority" });
  }

  function cardList(items, build) {
    var list = h("ul", { className: "card-list" });
    items.forEach(function (row) {
      list.appendChild(build(row));
    });
    return list;
  }

  function addFact(list, label, value) {
    if (value == null || value === "") {
      return;
    }
    list.appendChild(h("dt", { text: label }));
    list.appendChild(h("dd", { text: textOf(value) }));
  }

  function joinList(value) {
    if (!Array.isArray(value) || !value.length) {
      return "";
    }
    return value.map(textOf).filter(Boolean).join(", ");
  }

  function textOf(value) {
    if (value == null) {
      return "";
    }
    return String(value);
  }

  function onClassify(event) {
    event.preventDefault();
    var source = byId("classify-url").value.trim();
    var button = byId("classify-submit");
    var status = byId("classify-status");
    var result = byId("classify-result");
    result.hidden = true;
    clear(result);
    if (!source) {
      status.textContent = "Paste a URL.";
      return;
    }
    button.disabled = true;
    status.textContent = "Classifying against the local allowlist…";
    var params = new URLSearchParams();
    params.set("url", source);
    fetchJson("/api/v1/classify-source?" + params.toString())
      .then(function (response) {
        button.disabled = false;
        var body = response.body;
        if (!body || body.ok !== true) {
          status.textContent = body && body.error ? String(body.error) : "The vault did not classify that URL.";
          return;
        }
        status.textContent = body.label === "beyond_vault_scope" ? "Outside Tiers 1–4." : "Allowlisted Tier 4 source.";
        renderClassification(body);
      })
      .catch(function () {
        button.disabled = false;
        status.textContent = "The vault did not answer.";
      });
  }

  function renderClassification(body) {
    var host = byId("classify-result");
    var beyond = body.label === "beyond_vault_scope" || body.tier == null;
    clear(host);
    host.hidden = false;
    var card = h("div", { className: "classify-card" });
    card.appendChild(
      h("p", {
        className: beyond ? "badge flag" : "badge pass",
        text: beyond ? "beyond_vault_scope" : "Tier 4 allowlist",
      }),
    );
    var facts = h("dl", { className: "facts" });
    addFact(facts, "URL", body.url);
    addFact(facts, "Host", body.host);
    addFact(facts, "Tier", body.tier == null ? "null" : body.tier);
    addFact(facts, "Label", body.label);
    addFact(facts, "Matched domain", body.matched_domain);
    addFact(facts, "Matched channel", body.matched_channel);
    addFact(facts, "Organization", body.org_name);
    addFact(facts, "Scope", body.scope);
    addFact(facts, "Message", body.message);
    card.appendChild(facts);
    host.appendChild(card);
  }
})();
