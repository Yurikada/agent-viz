"use strict";

(() => {
  const elements = Object.fromEntries([
    "main", "controls", "issue", "lookup", "edition", "theme", "status", "record",
    "record-identity", "observation-time", "permalink", "record-json",
    "summary", "previous-edition", "observations", "held-facts",
    "next-condition", "decisions", "candidates", "candidate-authority", "candidate-list", "evidence-list", "evidence-detail",
    "close-evidence", "detail-status", "detail-body",
  ].map(id => [id, document.getElementById(id)]));

  const themeStorageKey = "agentviz-research-resume-theme";
  const factsKinds = {
    observation: "観測",
    inference: "解釈",
    unconfirmed: "未確認",
    decision: "判断",
  };

  let recordRequest;
  let evidenceRequest;
  let currentRecord;
  let activeEvidence;
  let evidenceActivator;
  let knownIssues = [];
  let issuesError = "";

  function node(tag, value, className) {
    const element = document.createElement(tag);
    if (value !== undefined && value !== null) element.textContent = String(value);
    if (className) element.className = className;
    return element;
  }

  function button(text, action, className) {
    const element = node("button", text, className);
    element.type = "button";
    element.addEventListener("click", action);
    return element;
  }

  function theme(value) {
    if (value === "light" || value === "dark") {
      document.documentElement.dataset.theme = value;
    } else {
      delete document.documentElement.dataset.theme;
      value = "system";
    }
    elements.theme.value = value;
    return value;
  }

  try {
    theme(localStorage.getItem(themeStorageKey));
  } catch {
    theme("system");
  }
  elements.theme.addEventListener("change", () => {
    const selection = theme(elements.theme.value);
    try {
      localStorage.setItem(themeStorageKey, selection);
    } catch {
      // The selected theme remains active in this document.
    }
  });

  function parameters() {
    const search = new URL(window.location.href).searchParams;
    return { issue: search.get("issue") || knownIssues[0] || "", edition: search.get("edition") || "" };
  }

  function apiURL(route, issue, edition, key) {
    const query = new URLSearchParams({ issue });
    if (edition) query.set("edition", edition);
    if (key) query.set("key", key);
    return "/api/" + route + "?" + query;
  }

  function resumeURL(issue, edition) {
    const url = new URL(window.location.href);
    url.search = new URLSearchParams({ issue });
    if (edition) url.searchParams.set("edition", edition);
    url.hash = "";
    return url;
  }

  function chooseOption(select, value, label = value) {
    if (![...select.options].some(option => option.value === value)) {
      const option = node("option", label);
      option.value = value;
      select.append(option);
    }
    select.value = value;
  }

  function validEdition(value) {
    return Number.isSafeInteger(value) && value > 0;
  }

  function optionsForIssues(issue) {
    elements.issue.replaceChildren();
    for (const key of knownIssues) chooseOption(elements.issue, key);
    chooseOption(elements.issue, issue, issue || "参照できる課題なし");
    elements.issue.disabled = !issue;
    elements.lookup.disabled = !issue;
  }

  function optionsForEditions(editions, specifiedEdition) {
    elements.edition.replaceChildren();
    chooseOption(elements.edition, "", "最新の保存版");
    for (const item of editions) {
      if (validEdition(item?.edition)) {
        chooseOption(elements.edition, String(item.edition));
      }
    }
    chooseOption(elements.edition, specifiedEdition);
  }

  function setStatus(message, state) {
    elements.status.textContent = message;
    elements.status.dataset.state = state;
    elements.status.hidden = !message;
  }

  function reasonOf(data, fallback) {
    const message = data?.reason?.message || data?.message;
    return typeof message === "string" && message ? message : fallback;
  }

  async function readAPI(url, signal) {
    const response = await fetch(url, { signal, headers: { Accept: "application/json" } });
    const data = await response.json();
    if (data?.status === "held") return data;
    if (!response.ok) {
      throw new Error(reasonOf(data, "固定資料を取得できませんでした（HTTP " + response.status + "）。"));
    }
    if (data?.status !== "ok") throw new Error("固定資料の応答形式を確認できませんでした。");
    return data;
  }

  function timestamp(value) {
    const representation = node("time", value);
    if (!value) return representation;
    const date = new Date(value);
    if (!Number.isNaN(date.valueOf())) {
      representation.dateTime = value;
      representation.textContent = new Intl.DateTimeFormat("ja-JP", {
        timeZone: "Asia/Tokyo", dateStyle: "medium", timeStyle: "medium",
      }).format(date) + " JST";
    }
    return representation;
  }

  function renderedFactType(fact) {
    if (fact.status === "held") return "判定保留";
    if (fact.status !== "verified") return "未確認";
    return Object.hasOwn(factsKinds, fact.kind) ? factsKinds[fact.kind] : "記録";
  }

  function factRow(fact, pins) {
    const li = node("li");
    const pending = fact.status !== "verified" || fact.kind === "unconfirmed";
    const badge = node("span", renderedFactType(fact), pending ? "fact-type pending" : "fact-type");
    li.append(badge, node("p", fact.text, "fact-content"));
    const keys = Array.isArray(fact.evidence) ? [...new Set(fact.evidence)] : [];
    if (keys.length) {
      const chips = node("ul", null, "facts-pins");
      chips.setAttribute("aria-label", "この記録の固定根拠");
      for (const key of keys) {
        if (typeof key !== "string") continue;
        const chip = node("li");
        if (Object.hasOwn(pins, key)) {
          chip.append(button(key, event => openEvidence(key, event.currentTarget), "pin-key"));
        } else {
          chip.append(node("span", key + "（参照未確認）", "pin-state"));
        }
        chips.append(chip);
      }
      li.append(chips);
    }
    return li;
  }

  function renderFactList(list, facts, pins, emptyText) {
    list.replaceChildren(...facts.map(fact => factRow(fact, pins)));
    if (!facts.length && emptyText) list.append(node("li", emptyText, "empty"));
  }

  function clearEvidence(returnFocus = false) {
    evidenceRequest?.abort();
    evidenceRequest = undefined;
    activeEvidence?.removeAttribute("aria-current");
    activeEvidence = undefined;
    elements["evidence-detail"].hidden = true;
    elements["evidence-detail"].removeAttribute("aria-busy");
    elements["detail-body"].replaceChildren();
    elements["detail-status"].textContent = "";
    if (returnFocus && evidenceActivator?.isConnected) evidenceActivator.focus();
    evidenceActivator = undefined;
  }

  function renderPins(pins) {
    const items = Object.entries(pins);
    elements["evidence-list"].replaceChildren();
    if (!items.length) {
      elements["evidence-list"].append(node("li", "この版で参照できる根拠はありません。", "empty"));
      return;
    }
    for (const [key, pin] of items) {
      const li = node("li");
      const entry = button(key, event => openEvidence(key, event.currentTarget), "evidence-item");
      entry.setAttribute("aria-controls", "evidence-detail");
      entry.dataset.key = key;
      if (pin?.status === "held") {
        const status = node("span", "参照保留", "pin-state");
        status.dataset.state = "held";
        entry.append(status);
      }
      li.append(entry);
      elements["evidence-list"].append(li);
    }
  }

  function renderCandidates(candidates) {
    const items = (Array.isArray(candidates?.items) ? candidates.items : [])
      .filter(item => typeof item?.title === "string" && item.title);
    elements.candidates.hidden = !items.length;
    elements["candidate-authority"].hidden = candidates?.execution_authorized !== false;
    elements["candidate-authority"].textContent = "候補の実行許可なし";
    elements["candidate-list"].replaceChildren(...items.map(item => {
      const li = node("li");
      li.append(node("strong", item.title));
      if (typeof item.status === "string" && item.status) {
        li.append(node("span", item.status, "pin-state"));
      }
      if (typeof item.decision_rule === "string" && item.decision_rule) {
        li.append(node("p", item.decision_rule, "candidate-rule"));
      }
      if (item.evidence_key && currentRecord?.evidence[item.evidence_key]?.status === "ok") {
        li.append(button("判定条件の固定根拠", event => openEvidence(item.evidence_key, event.currentTarget), "evidence-pin"));
      }
      return li;
    }));
  }

  function renderRecord(data, requested) {
    const editions = Array.isArray(data.editions) ? data.editions : [];
    optionsForEditions(editions, requested.edition);
    const facts = (Array.isArray(data.facts) ? data.facts : []).filter(fact => typeof fact?.text === "string");
    const pins = data.evidence && typeof data.evidence === "object" && !Array.isArray(data.evidence)
      ? data.evidence
      : Object.create(null);
    const confirmedEdition = validEdition(data.edition)
      && editions.some(item => item?.edition === data.edition);
    currentRecord = {
      issue: data.issue || requested.issue,
      edition: confirmedEdition ? data.edition : "",
      evidence: pins,
    };
    const hasRecord = Boolean(confirmedEdition || data.summary || facts.length || Object.keys(pins).length);
    elements.record.hidden = !hasRecord;
    setStatus(data.status === "held" ? reasonOf(data, "この参照版の読み取りを保留しています。") : "", data.status);
    if (!hasRecord) return;

    const identity = elements["record-identity"];
    const issueTag = /^[\x20-\x7e]+$/.test(currentRecord.issue) ? "code" : "span";
    identity.replaceChildren(node(issueTag, currentRecord.issue, "issue-code"));
    if (currentRecord.edition) identity.append(node("span", "表示版 " + currentRecord.edition, "edition-code"));
    if (currentRecord.edition && editions.some(item => validEdition(item?.edition) && item.edition > currentRecord.edition)) {
      identity.append(node("span", "履歴", "pin-state"));
    }

    const time = elements["observation-time"];
    time.replaceChildren();
    if (data.observed_at) time.append("資料の観測時刻 ", timestamp(data.observed_at));
    time.hidden = !data.observed_at;
    elements.permalink.hidden = !confirmedEdition;
    elements["record-json"].hidden = !confirmedEdition;
    if (confirmedEdition) {
      elements.permalink.href = resumeURL(currentRecord.issue, currentRecord.edition);
      elements["record-json"].href = apiURL("resume", currentRecord.issue, currentRecord.edition);
    }

    elements.summary.textContent = typeof data.summary === "string" && data.summary
      ? data.summary
      : "この版では、改訂理由を確認できません。";
    const previous = elements["previous-edition"];
    previous.hidden = !validEdition(data.previous_edition);
    previous.textContent = previous.hidden ? "" : "前の版 " + data.previous_edition + " を参照";
    previous.onclick = previous.hidden ? null : () => navigate(currentRecord.issue, String(data.previous_edition));

    const resolved = facts.filter(fact => fact.status === "verified" && fact.kind !== "unconfirmed");
    const pending = facts.filter(fact => fact.status !== "verified" || fact.kind === "unconfirmed");
    const decisions = resolved.filter(fact => fact.kind === "decision");
    renderFactList(elements.observations, resolved.filter(fact => fact.kind !== "decision"), pins,
      "この版では、確認済みの観測と解釈を表示できません。");
    renderFactList(elements["held-facts"], pending, pins, "この版に判定保留や未確認の記録はありません。");
    elements["next-condition"].textContent = typeof data.next_condition === "string" && data.next_condition
      ? data.next_condition
      : "判断を変えるための条件は、この版で確認できません。";
    elements.decisions.hidden = !decisions.length;
    renderFactList(elements.decisions, decisions, pins);
    renderCandidates(data.candidates);
    renderPins(pins);
  }

  async function navigate(issue, edition, updateHistory = true) {
    recordRequest?.abort();
    recordRequest = undefined;
    clearEvidence();
    currentRecord = undefined;
    optionsForIssues(issue);
    elements.record.hidden = true;
    if (!issue) {
      optionsForEditions([], "");
      elements.main.setAttribute("aria-busy", "false");
      setStatus(issuesError || "参照できる課題がありません。", issuesError ? "held" : "");
      return;
    }
    const controller = new AbortController();
    recordRequest = controller;
    if (updateHistory) {
      const target = resumeURL(issue, edition);
      if (target.href !== window.location.href) window.history.pushState(null, "", target);
    }
    optionsForEditions([], edition);
    elements.main.setAttribute("aria-busy", "true");
    setStatus("固定資料を読み込んでいます。", "loading");
    try {
      const data = await readAPI(apiURL("resume", issue, edition), controller.signal);
      if (recordRequest === controller) renderRecord(data, { issue, edition });
    } catch (error) {
      if (recordRequest === controller && error.name !== "AbortError") setStatus(error.message, "held");
    } finally {
      if (recordRequest === controller) elements.main.setAttribute("aria-busy", "false");
    }
  }

  function addMetadata(list, label, value, code = false) {
    if (value === null || value === undefined || value === "") return;
    const dd = node("dd");
    dd.append(node(code && /^[\x20-\x7e]+$/.test(String(value)) ? "code" : "span", value));
    list.append(node("dt", label), dd);
  }

  function renderEvidence(detail) {
    const body = elements["detail-body"];
    const source = detail.source ?? {};
    const meta = node("dl", null, "metadata");
    addMetadata(meta, "資料の所属", source.project, true);
    addMetadata(meta, "資料ID", source.resource_id, true);
    addMetadata(meta, "資料の版", source.version, true);
    if (source.version_verification === "matched") {
      addMetadata(meta, "版の確認", "保存した版と一致");
    } else if (source.version_verification === "immutable_id_digest_only") {
      addMetadata(meta, "版の確認", "資料IDとSHA-256を照合。版番号は未確認。");
    }
    addMetadata(meta, "資料SHA-256", source.digest, true);
    addMetadata(meta, "文書SHA-256", source.document_sha256, true);
    addMetadata(meta, "参照箇所", detail.pointer, true);
    if (detail.relationship) {
      const relationship = detail.relationship;
      if (relationship.from && relationship.to) {
        addMetadata(meta, "関係の向き", relationship.from + " → " + relationship.to);
      }
      addMetadata(meta, "関係ID", relationship.id, true);
      addMetadata(meta, "関係の型", relationship.relation, true);
      addMetadata(meta, "関係の説明", relationship.label);
      addMetadata(meta, "関係の参照箇所", relationship.pointer, true);
      addMetadata(meta, "関係の理由", relationship.rationale);
    }
    if (meta.childNodes.length) body.append(meta);

    if (detail.status === "ok" && Object.hasOwn(detail, "value")) {
      const value = typeof detail.value === "string" ? detail.value : JSON.stringify(detail.value, null, 2);
      body.append(node("pre", value, "raw-value"));
    }
    if (detail.edition) {
      const link = node("a", source.document_sha256 ? "固定アーカイブの該当箇所" : "この根拠の固定版JSON");
      link.href = apiURL("evidence", currentRecord.issue, detail.edition, detail.evidence_key);
      const footer = node("p", null, "detail-links");
      footer.append(link);
      body.append(footer);
    }
    elements["detail-status"].textContent = detail.status === "held"
      ? reasonOf(detail, "この根拠は確認を保留しています。")
      : "";
  }

  async function openEvidence(key, activator) {
    if (!currentRecord || !Object.hasOwn(currentRecord.evidence, key) || !currentRecord.edition) return;
    clearEvidence();
    evidenceActivator = activator;
    activeEvidence = [...elements["evidence-list"].querySelectorAll("button")].find(entry => entry.dataset.key === key);
    activeEvidence?.setAttribute("aria-current", "true");
    const controller = new AbortController();
    evidenceRequest = controller;
    const detail = elements["evidence-detail"];
    detail.hidden = false;
    detail.setAttribute("aria-busy", "true");
    elements["detail-status"].textContent = "根拠の参照箇所を読み込んでいます。";
    detail.focus();
    try {
      const response = await readAPI(apiURL("evidence", currentRecord.issue, currentRecord.edition, key), controller.signal);
      if (evidenceRequest === controller) renderEvidence(response);
    } catch (error) {
      if (evidenceRequest === controller && error.name !== "AbortError") {
        elements["detail-status"].textContent = error.message;
      }
    } finally {
      if (evidenceRequest === controller) detail.setAttribute("aria-busy", "false");
    }
  }

  elements["close-evidence"].addEventListener("click", () => clearEvidence(true));
  elements["evidence-detail"].addEventListener("keydown", event => {
    if (event.key === "Escape") clearEvidence(true);
  });
  elements.issue.addEventListener("change", () => optionsForEditions([], ""));
  elements.controls.addEventListener("submit", event => {
    event.preventDefault();
    navigate(elements.issue.value, elements.edition.value);
  });
  function navigateFromLocation() {
    const { issue, edition } = parameters();
    navigate(issue, edition, false);
  }

  async function loadIssues() {
    try {
      const data = await readAPI("/api/issues");
      if (data.status !== "ok" || !Array.isArray(data.issues)) {
        throw new Error(reasonOf(data, "課題一覧を取得できませんでした。"));
      }
      knownIssues = [...new Set(data.issues.filter(key => typeof key === "string" && key))];
    } catch (error) {
      issuesError = error.message;
    }
    navigateFromLocation();
  }

  window.addEventListener("popstate", navigateFromLocation);
  loadIssues();
})();
