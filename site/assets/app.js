(() => {
  "use strict";

  const elements = {
    editionDate: document.querySelector("#edition-date"),
    editionNumber: document.querySelector("#edition-number"),
    freshness: document.querySelector("#freshness"),
    generatedTime: document.querySelector("#generated-time"),
    topics: document.querySelector("#stat-topics"),
    sources: document.querySelector("#stat-sources"),
    newTopics: document.querySelector("#stat-new"),
    ongoingTopics: document.querySelector("#stat-ongoing"),
    explanationMode: document.querySelector("#explanation-mode"),
    modelNote: document.querySelector("#model-note"),
    search: document.querySelector("#topic-search"),
    category: document.querySelector("#category-filter"),
    reset: document.querySelector("#reset-filters"),
    sourceFilters: document.querySelector("#source-filters"),
    resultsSummary: document.querySelector("#results-summary"),
    sourceHealth: document.querySelector("#source-health"),
    archive: document.querySelector("#archive-list"),
    topicList: document.querySelector("#topic-list"),
    loading: document.querySelector("#loading-state"),
    error: document.querySelector("#error-state"),
    empty: document.querySelector("#empty-state"),
    retry: document.querySelector("#retry-button"),
  };

  const state = {
    snapshot: null,
    requestedDate: null,
    search: "",
    source: "all",
    category: "all",
  };

  const dateTimeFormatter = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Singapore",
    year: "numeric",
    month: "long",
    day: "numeric",
    weekday: "long",
  });

  const shortDateFormatter = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Singapore",
    month: "short",
    day: "numeric",
  });

  const timeFormatter = new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Singapore",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });

  function createElement(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function parseDate(value) {
    if (!value) return null;
    const parsed = new Date(value);
    return Number.isNaN(parsed.getTime()) ? null : parsed;
  }

  function selectSnapshotPath() {
    const requestedDate = new URLSearchParams(window.location.search).get("date");
    if (!requestedDate || !/^\d{4}-\d{2}-\d{2}$/.test(requestedDate)) {
      return { path: "data.json", requestedDate: null };
    }
    return {
      path: `history/${requestedDate}.json`,
      requestedDate,
    };
  }

  async function loadSnapshot() {
    showLoading();
    const { path, requestedDate } = selectSnapshotPath();
    try {
      const response = await fetch(path, { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const snapshot = await response.json();
      validateSnapshot(snapshot);
      state.snapshot = snapshot;
      state.requestedDate = requestedDate;
      state.source = "all";
      state.category = "all";
      state.search = "";
      elements.search.value = "";
      renderSnapshot();
      if (requestedDate) {
        document.title = `${snapshot.edition} 热词日报｜每日网络热词`;
      }
      loadArchive();
    } catch (error) {
      console.error("Unable to load daily snapshot", error);
      showError();
    }
  }

  function validateSnapshot(snapshot) {
    if (
      !snapshot ||
      !snapshot.edition ||
      !Array.isArray(snapshot.topics) ||
      !Array.isArray(snapshot.sources)
    ) {
      throw new Error("Invalid snapshot schema");
    }
  }

  function renderSnapshot() {
    const { snapshot } = state;
    hideLoading();
    elements.error.hidden = true;

    const editionDate = parseDate(`${snapshot.edition}T08:00:00+08:00`);
    const generatedAt = parseDate(snapshot.generatedAt);
    const nextUpdate = parseDate(snapshot.nextUpdateAt);
    elements.editionDate.textContent = editionDate
      ? dateTimeFormatter.format(editionDate)
      : snapshot.edition;
    elements.editionNumber.textContent = snapshot.edition.split("-")[2] || "--";
    elements.freshness.textContent = nextUpdate
      ? `下一期 ${shortDateFormatter.format(nextUpdate)} ${timeFormatter.format(nextUpdate)} SGT`
      : "自动更新";
    elements.generatedTime.textContent = generatedAt
      ? `生成于 ${timeFormatter.format(generatedAt)} SGT`
      : "更新时间未记录";

    elements.topics.textContent = snapshot.summary?.topicCount ?? snapshot.topics.length;
    elements.sources.textContent = snapshot.summary?.sourceCount ?? snapshot.sources.length;
    elements.newTopics.textContent = snapshot.summary?.newCount ?? 0;
    elements.ongoingTopics.textContent = snapshot.summary?.ongoingCount ?? 0;

    const isAi = snapshot.explanation?.mode === "ai";
    elements.explanationMode.textContent = isAi ? "AI 辅助整理" : "来源摘要整理";
    elements.explanationMode.classList.toggle("is-source", !isAi);
    elements.modelNote.textContent =
      snapshot.explanation?.note || "解释依据公开榜单摘要与来源交叉验证";

    if (snapshot.isDemo) {
      elements.freshness.textContent = "离线演示 · 等待首次自动更新";
    }

    renderSourceFilters(snapshot.topics);
    renderCategoryOptions(snapshot.topics);
    renderSourceHealth(snapshot.sources);
    renderTopicList();
  }

  function renderSourceFilters(topics) {
    elements.sourceFilters.replaceChildren();
    const sources = new Map();
    topics.forEach((topic) => {
      topic.sources.forEach((source) => {
        sources.set(source.id, source.name);
      });
    });
    elements.sourceFilters.append(createFilterChip("全部来源", "all"));
    sources.forEach((name, id) => {
      elements.sourceFilters.append(createFilterChip(name, id));
    });
  }

  function createFilterChip(label, value) {
    const button = createElement("button", "filter-chip", label);
    button.type = "button";
    button.dataset.source = value;
    button.setAttribute("aria-pressed", String(state.source === value));
    button.addEventListener("click", () => {
      state.source = value;
      elements.sourceFilters.querySelectorAll(".filter-chip").forEach((chip) => {
        chip.setAttribute("aria-pressed", String(chip.dataset.source === value));
      });
      renderTopicList();
    });
    return button;
  }

  function renderCategoryOptions(topics) {
    const selected = state.category;
    const categories = [...new Set(topics.map((topic) => topic.category).filter(Boolean))];
    const options = [new Option("全部类别", "all")];
    categories.forEach((category) => options.push(new Option(category, category)));
    elements.category.replaceChildren(...options);
    elements.category.value = options.some((option) => option.value === selected)
      ? selected
      : "all";
    state.category = elements.category.value;
  }

  function renderSourceHealth(sources) {
    elements.sourceHealth.replaceChildren();
    sources.forEach((source) => {
      const item = createElement("li");
      const dot = createElement("span", `health-dot ${source.status || ""}`);
      dot.setAttribute("aria-hidden", "true");

      const name = createElement("span", "health-name", source.name);
      const statusText = {
        ok: "正常",
        cached: "缓存数据",
        empty: "暂无条目",
        error: "抓取失败",
        disabled: "已停用",
      }[source.status] || source.status;
      const cachedAt = source.status === "cached" && source.cacheFetchedAt
        ? ` · 缓存于 ${source.cacheFetchedAt.slice(0, 10)}`
        : "";
      const detail = createElement(
        "small",
        "",
        `${statusText}${cachedAt} · ${source.description || ""}`,
      );
      name.append(detail);

      const count = createElement(
        "span",
        "health-count",
        source.itemCount ? `${source.itemCount} 条` : "—",
      );
      item.append(dot, name, count);
      if (source.error) item.title = source.error;
      elements.sourceHealth.append(item);
    });
  }

  function filteredTopics() {
    const needle = state.search.trim().toLocaleLowerCase("zh-CN");
    return state.snapshot.topics.filter((topic) => {
      if (state.category !== "all" && topic.category !== state.category) return false;
      if (
        state.source !== "all" &&
        !topic.sources.some((source) => source.id === state.source)
      ) {
        return false;
      }
      if (!needle) return true;
      const haystack = [
        topic.term,
        topic.explanation,
        topic.whyTrending,
        topic.category,
        ...topic.sources.flatMap((source) => [source.name, source.title, source.excerpt]),
      ]
        .join(" ")
        .toLocaleLowerCase("zh-CN");
      return haystack.includes(needle);
    });
  }

  function renderTopicList() {
    if (!state.snapshot) return;
    const topics = filteredTopics();
    elements.topicList.replaceChildren(...topics.map(renderTopic));
    elements.empty.hidden = topics.length > 0;
    const filterActive =
      Boolean(state.search.trim()) || state.source !== "all" || state.category !== "all";
    elements.resultsSummary.textContent = filterActive
      ? `找到 ${topics.length} 个匹配热词，共 ${state.snapshot.topics.length} 个`
      : `今日收录 ${topics.length} 个热词`;
  }

  function renderTopic(topic) {
    const item = createElement("li", "topic-row");
    item.id = `topic-${topic.id}`;

    const rank = createElement("div", "topic-rank");
    rank.append(document.createTextNode(String(topic.rank).padStart(2, "0")));
    const delta = renderRankDelta(topic);
    rank.append(delta);

    const main = createElement("div", "topic-main");
    const titleRow = createElement("div", "topic-title-row");
    const title = createElement("h3", "topic-title");
    const primarySource = preferredSource(topic.sources);
    if (primarySource?.url) {
      const link = createElement("a", "", topic.term);
      link.href = primarySource.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      title.append(link);
    } else {
      title.textContent = topic.term;
    }
    titleRow.append(title);

    const status = renderStatusBadge(topic.status);
    if (status) titleRow.append(status);
    main.append(titleRow);

    const explanation = createElement("p", "topic-explanation", topic.explanation);
    main.append(explanation);

    const meta = createElement("div", "topic-meta");
    meta.append(createElement("span", "category-label", topic.category || "其他"));
    topic.sources.forEach((source) => {
      meta.append(createElement("span", "source-label", source.name));
    });
    meta.append(
      createElement(
        "span",
        `source-label ${topic.explanationBasis === "ai" ? "ai" : "source"}`,
        topic.explanationBasis === "ai" ? "AI 辅助解释" : "来源摘要解释",
      ),
    );
    main.append(meta);
    main.append(renderDetails(topic));

    const signal = createElement("aside", "topic-signal");
    signal.setAttribute("aria-label", `热度与在榜记录：${topic.term}`);
    signal.append(createElement("span", "signal-label", "公开热度"));
    signal.append(createElement("p", "signal-value", topic.heatLabel || "榜单排名"));
    signal.append(renderHistory(topic));

    item.append(rank, main, signal);
    return item;
  }

  function preferredSource(sources) {
    return sources.find((source) => source.id === "baidu") || sources[0];
  }

  function renderRankDelta(topic) {
    const delta = createElement("span", "rank-delta");
    if (topic.status === "new" || topic.rankDelta === null || topic.rankDelta === undefined) {
      delta.textContent = topic.status === "new" ? "新上榜" : "—";
      return delta;
    }
    if (topic.rankDelta > 0) {
      delta.textContent = `↑ ${topic.rankDelta}`;
      delta.classList.add("up");
    } else if (topic.rankDelta < 0) {
      delta.textContent = `↓ ${Math.abs(topic.rankDelta)}`;
    } else {
      delta.textContent = "持平";
    }
    return delta;
  }

  function renderStatusBadge(status) {
    const labels = {
      new: "今日新上榜",
      ongoing: "持续在榜",
      returning: "再次上榜",
    };
    if (!labels[status]) return null;
    return createElement("span", `status-badge ${status}`, labels[status]);
  }

  function renderDetails(topic) {
    const details = createElement("details", "topic-details");
    const summary = createElement(
      "summary",
      "",
      `为什么上榜 · ${topic.sources.length} 个原文来源`,
    );
    const body = createElement("div", "details-body");
    body.append(createElement("p", "", topic.whyTrending || "依据公开热榜排名整理。"));

    const links = createElement("ul", "source-links");
    topic.sources.forEach((source) => {
      const row = createElement("li");
      const link = createElement("a", "", source.title || topic.term);
      link.href = source.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const label = createElement(
        "span",
        "",
        `${source.name} · 第 ${source.rank} 名`,
      );
      row.append(label, link);
      links.append(row);
    });
    body.append(links);
    details.append(summary, body);
    return details;
  }

  function renderHistory(topic) {
    const wrapper = document.createElement("div");
    const dots = createElement("div", "history-dots");
    const activeDates = new Set(topic.history || []);
    for (let offset = 6; offset >= 0; offset -= 1) {
      const isoDate = shiftIsoDate(state.snapshot.edition, -offset);
      const dot = createElement("span", `history-dot ${activeDates.has(isoDate) ? "active" : ""}`);
      dot.title = `${isoDate}${activeDates.has(isoDate) ? " 在榜" : " 未记录"}`;
      dots.append(dot);
    }
    dots.setAttribute(
      "aria-label",
      `最近 7 日记录，共在榜 ${topic.appearanceCount || 1} 次`,
    );
    wrapper.append(dots);
    wrapper.append(
      createElement(
        "div",
        "history-caption",
        `近 7 日记录 · 累计 ${topic.appearanceCount || 1} 次`,
      ),
    );
    return wrapper;
  }

  function shiftIsoDate(isoDate, dayOffset) {
    const [year, month, day] = isoDate.split("-").map(Number);
    const shifted = new Date(Date.UTC(year, month - 1, day + dayOffset));
    return shifted.toISOString().slice(0, 10);
  }

  async function loadArchive() {
    try {
      const response = await fetch("history/index.json", { cache: "no-store" });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const archive = await response.json();
      renderArchive(archive.editions || []);
    } catch (error) {
      console.warn("Archive index unavailable", error);
      elements.archive.replaceChildren(
        createElement("li", "muted-copy", "归档将在下一次自动更新后出现"),
      );
    }
  }

  function renderArchive(editions) {
    elements.archive.replaceChildren();
    if (!editions.length) {
      elements.archive.append(createElement("li", "muted-copy", "暂无往期归档"));
      return;
    }

    editions.slice(0, 10).forEach((edition) => {
      const item = document.createElement("li");
      const link = document.createElement("a");
      const isLatest =
        edition.date === state.snapshot.edition && !state.requestedDate;
      const isSelected = edition.date === state.requestedDate;
      const isCurrent = isLatest || isSelected;
      link.href =
        edition.date === state.snapshot.edition
          ? "./"
          : `?date=${encodeURIComponent(edition.date)}`;
      link.append(document.createTextNode(edition.date));
      if (isCurrent) {
        link.setAttribute("aria-current", "page");
        link.append(
          createElement("span", "archive-current", isLatest ? "当前" : "查看中"),
        );
      } else {
        link.append(createElement("span", "", `${edition.topicCount} 条`));
      }
      item.append(link);
      elements.archive.append(item);
    });
  }

  function showLoading() {
    elements.loading.hidden = false;
    elements.error.hidden = true;
    elements.empty.hidden = true;
    elements.topicList.replaceChildren();
  }

  function hideLoading() {
    elements.loading.hidden = true;
  }

  function showError() {
    hideLoading();
    elements.error.hidden = false;
    elements.empty.hidden = true;
    elements.topicList.replaceChildren();
    elements.resultsSummary.textContent = "数据读取失败";
  }

  function resetFilters() {
    state.search = "";
    state.source = "all";
    state.category = "all";
    elements.search.value = "";
    elements.category.value = "all";
    elements.sourceFilters.querySelectorAll(".filter-chip").forEach((chip) => {
      chip.setAttribute("aria-pressed", String(chip.dataset.source === "all"));
    });
    renderTopicList();
    elements.search.focus();
  }

  function bindEvents() {
    elements.search.addEventListener("input", (event) => {
      state.search = event.target.value;
      renderTopicList();
    });
    elements.category.addEventListener("change", (event) => {
      state.category = event.target.value;
      renderTopicList();
    });
    elements.reset.addEventListener("click", resetFilters);
    elements.retry.addEventListener("click", loadSnapshot);
    window.addEventListener("resize", scheduleLayoutCheck);
  }

  function recordLayoutMetrics() {
    const root = document.documentElement;
    root.dataset.viewportWidth = String(root.clientWidth);
    root.dataset.scrollWidth = String(root.scrollWidth);
    root.dataset.hasHorizontalOverflow = String(root.scrollWidth > root.clientWidth);
    if (new URLSearchParams(window.location.search).has("layout-debug")) {
      const overflow = [...document.querySelectorAll("body *")]
        .filter((element) => {
          const rect = element.getBoundingClientRect();
          return rect.right > root.clientWidth + 1 || rect.left < -1;
        })
        .slice(0, 8)
        .map((element) => `${element.tagName.toLowerCase()}.${element.className || "—"}`);
      let panel = document.querySelector("#layout-debug");
      if (!panel) {
        panel = createElement("pre");
        panel.id = "layout-debug";
        panel.style.cssText =
          "position:fixed;left:8px;right:8px;bottom:8px;z-index:99;padding:8px;" +
          "background:#fff;color:#111;border:2px solid #cf432b;font:11px monospace;" +
          "white-space:pre-wrap";
        document.body.append(panel);
      }
      panel.textContent = [
        `viewport=${root.clientWidth} scroll=${root.scrollWidth}`,
        ...overflow,
      ].join("\n");
    }
  }

  function scheduleLayoutCheck() {
    window.requestAnimationFrame(() => window.requestAnimationFrame(recordLayoutMetrics));
  }

  bindEvents();
  loadSnapshot().finally(scheduleLayoutCheck);
})();
