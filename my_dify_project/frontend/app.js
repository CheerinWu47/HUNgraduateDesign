/**
 * 广州巴士集团调度中心 — Gemini 风格壳层、左侧会话列表、Dify 流式与对话代理
 */
(function () {
  const AUTH_KEY = "copilot_auth_v1";
  const USER_KEY = "copilot_user_id";
  const CONV_KEY = "copilot_conversation_id";

  const els = {
    appShell: document.querySelector(".app-shell"),
    appSidebar: document.getElementById("app-sidebar"),
    btnSidebarToggle: document.getElementById("btn-sidebar-toggle"),
    convList: document.getElementById("conv-list"),
    convLoadMore: document.getElementById("conv-load-more"),
    convLoginHint: document.getElementById("conv-login-hint"),
    stageTitle: document.getElementById("stage-title"),
    canvasWelcome: document.getElementById("canvas-welcome"),
    centerPending: document.getElementById("center-pending"),
    landingPrompt: document.getElementById("landing-prompt"),
    landingSend: document.getElementById("landing-send"),
    landingChips: document.getElementById("landing-chips"),
    authTitle: document.getElementById("auth-title"),
    authLead: document.getElementById("auth-lead"),
    authSubmit: document.getElementById("auth-submit"),
    canvasPlaceholder: document.getElementById("canvas-placeholder"),
    canvasHistory: document.getElementById("canvas-history"),
    canvasLoading: document.getElementById("canvas-loading"),
    canvasStream: document.getElementById("canvas-stream"),
    canvasRaw: document.getElementById("canvas-raw"),
    chatCurrent: document.getElementById("chat-current"),
    currentUserText: document.getElementById("current-user-text"),
    threadSystem: document.getElementById("thread-system"),
    railThinking: document.getElementById("rail-thinking"),
    btnNewChat: document.getElementById("btn-new-chat"),
    wsStatusText: document.getElementById("ws-status-text"),
    wsStatusDot: document.getElementById("ws-status-dot"),
    hdrStatusWrap: document.getElementById("hdr-status-wrap"),
    btnCodeToggle: document.getElementById("btn-code-toggle"),
    btnInvite: document.getElementById("btn-invite"),
    dockAttach: document.getElementById("dock-attach"),
    dockMode: document.getElementById("dock-mode"),
    fileAttach: document.getElementById("file-attach"),
  };

  let conversationId = sessionStorage.getItem(CONV_KEY) || "";
  let codePanelOpen = false;
  let rawStreamLog = "";
  /** @type {{ user: string; assistant: string }[]} */
  let historyItems = [];
  /** @type {any[]} */
  let convRows = [];
  let convLastId = "";
  let convHasMore = false;
  /** @type {HTMLElement | null} */
  let convContextMenuEl = null;
  /** @type {{ id: string; name: string } | null} */
  let convContextTarget = null;
  let toolbarPhase = "build";
  let refreshConvTimer = 0;

  function historyStorageKey(cid) {
    const x = String(cid || "").trim();
    if (!x.length) return "copilot_hist__draft";
    return `copilot_hist_${x}`;
  }

  function isAuthed() {
    return sessionStorage.getItem(AUTH_KEY) === "1";
  }

  function setAuthed() {
    sessionStorage.setItem(AUTH_KEY, "1");
    if (!sessionStorage.getItem(USER_KEY)) {
      sessionStorage.setItem(USER_KEY, "cheerin");
    }
  }

  function getUser() {
    return sessionStorage.getItem(USER_KEY) || "web-user";
  }

  function updateAuthChrome() {
    const a = isAuthed();
    els.btnNewChat?.classList.toggle("hide", !a);
    els.hdrStatusWrap?.classList.toggle("hide", !a);
    els.btnInvite?.classList.toggle("hide", !a);
    els.btnCodeToggle?.classList.toggle("hide", !a);
    els.convLoginHint?.classList.toggle("hide", a);
    document.querySelectorAll("[data-guest-only]").forEach((el) => {
      el.classList.toggle("hide", a);
    });
  }

  const VIEW_IDS = /** @type {const} */ (["landing", "auth", "events"]);

  /** 每次现查 DOM，避免过时引用；用 add/remove 避免 toggle 边角问题 */
  function showView(name) {
    const map = {
      landing: "view-landing",
      auth: "view-auth",
      events: "view-events",
    };
    for (const key of VIEW_IDS) {
      const id = map[key];
      const el = id ? document.getElementById(id) : null;
      if (!el) continue;
      if (key === name) el.classList.add("view--active");
      else el.classList.remove("view--active");
    }
  }

  function go(name, opts) {
    if (name === "auth" && opts && opts.mode === "signup") {
      if (els.authTitle) els.authTitle.textContent = "创建账号";
      if (els.authLead) els.authLead.textContent = "演示环境：任意按钮即可进入系统。";
    } else if (name === "auth") {
      if (els.authTitle) els.authTitle.textContent = "欢迎回来";
      if (els.authLead) els.authLead.textContent = "使用任意方式进入系统（演示环境，无真实鉴权）。";
    }
    showView(name);
    if (name === "events") {
      void loadEventsPanel();
      return;
    }
    if (name === "landing") {
      updateAuthChrome();
      els.landingPrompt?.focus();
      if (isAuthed()) {
        scheduleRefreshConversations(true);
      }
    }
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderMd(text) {
    const t = String(text || "").trim();
    if (!t) return "";
    if (typeof marked !== "undefined" && marked.parse) {
      return marked.parse(t, { breaks: true });
    }
    return `<p>${escapeHtml(t).replace(/\n/g, "<br/>")}</p>`;
  }

  function appendThreadSystem(text) {
    const p = document.createElement("p");
    p.className = "thread-system__msg";
    p.textContent = text;
    els.threadSystem?.appendChild(p);
  }

  function parseHttpErrorText(raw, fallback) {
    try {
      const j = JSON.parse(raw);
      if (typeof j.detail === "string") return j.detail;
      if (j.detail != null) return JSON.stringify(j.detail);
      if (j.message) return String(j.message);
      return raw || fallback;
    } catch {
      return raw || fallback;
    }
  }

  /**
   * Dify /messages 返回「最新在前」，转为时间正序（旧→新）展示。
   * @param {any} data
   */
  function mapMessagesResponse(data) {
    const raw = Array.isArray(data.data) ? data.data : [];
    const chronological = [...raw].reverse();
    return {
      items: chronological.map((m) => ({
        user: String(m.query ?? ""),
        assistant: String(m.answer ?? ""),
      })),
    };
  }

  /**
   * 与历史列表一致：user + 列表项的 id 作为 conversation_id。
   * @param {string} cid 来自 GET /conversations 的 data[].id
   */
  async function fetchMessagesFromDify(cid) {
    const params = new URLSearchParams({
      user: getUser(),
      conversation_id: cid,
      limit: "20",
    });
    const res = await fetch(`/api/dify/messages?${params.toString()}`);
    const rawText = await res.text();
    if (!res.ok) {
      const text = parseHttpErrorText(rawText, `HTTP ${res.status}`);
      const err = new Error(text);
      err.status = res.status;
      throw err;
    }
    let data;
    try {
      data = JSON.parse(rawText);
    } catch {
      throw new Error("历史消息响应不是 JSON");
    }
    return mapMessagesResponse(data);
  }

  function setStatus(text, busy) {
    if (els.wsStatusText) els.wsStatusText.textContent = text;
    if (els.wsStatusDot) {
      els.wsStatusDot.style.background = busy ? "#f59e0b" : "#22c55e";
      els.wsStatusDot.style.boxShadow = busy ? "0 0 8px #f59e0b" : "0 0 8px #22c55e";
    }
  }

  function setRailThinking(on) {
    els.railThinking?.classList.toggle("hide", !on);
  }

  function hideCenterPending() {
    if (!els.centerPending) return;
    els.centerPending.classList.add("hide");
    els.centerPending.innerHTML = "";
  }

  function loadHistoryFromStorage() {
    try {
      const raw = sessionStorage.getItem(historyStorageKey(conversationId));
      const parsed = raw ? JSON.parse(raw) : [];
      historyItems = Array.isArray(parsed) ? parsed : [];
    } catch {
      historyItems = [];
    }
  }

  function saveHistoryToStorage() {
    try {
      sessionStorage.setItem(historyStorageKey(conversationId), JSON.stringify(historyItems));
    } catch {
      /* ignore */
    }
  }

  function mergeStreamingAnswer(prev, chunk) {
    if (chunk == null || typeof chunk !== "string") return prev;
    if (chunk.length === 0) return prev;
    if (!prev) return chunk;
    if (chunk.startsWith(prev)) return chunk;
    if (prev.startsWith(chunk)) return prev;
    return prev + chunk;
  }

  function updateCanvasWelcome() {
    const hasHistory = historyItems.length > 0;
    const pending = els.centerPending && !els.centerPending.classList.contains("hide");
    const currentOpen = !!(els.chatCurrent && !els.chatCurrent.classList.contains("hide"));
    els.canvasWelcome?.classList.toggle("hide", hasHistory || pending || currentOpen);
  }

  /** @param {"idle"|"loading"|"streaming"} phase */
  function syncCanvasChrome(phase) {
    const hasHistory = historyItems.length > 0;
    const currentOpen = !!(els.chatCurrent && !els.chatCurrent.classList.contains("hide"));
    const pending = els.centerPending && !els.centerPending.classList.contains("hide");
    const streamFilled = !!(els.canvasStream && els.canvasStream.innerHTML.trim().length);
    const showPlaceholder = !hasHistory && !currentOpen && !pending && phase === "idle" && !streamFilled;
    els.canvasPlaceholder?.classList.toggle("hide", !showPlaceholder);
    els.canvasLoading?.classList.toggle("hide", phase !== "loading");
    const showStream = phase === "streaming" || (phase === "idle" && streamFilled);
    els.canvasStream?.classList.toggle("hide", !showStream);
    updateCanvasWelcome();
  }

  function renderCanvasHistory() {
    if (!els.canvasHistory) return;
    els.canvasHistory.innerHTML = "";
    for (const item of historyItems) {
      const article = document.createElement("article");
      article.className = "canvas-block";
      const uLabel = document.createElement("div");
      uLabel.className = "canvas-block__label";
      uLabel.textContent = "你";
      const uBody = document.createElement("div");
      uBody.className = "canvas-block__user";
      uBody.textContent = item.user;
      const aLabel = document.createElement("div");
      aLabel.className = "canvas-block__label";
      aLabel.textContent = "助手";
      const aBody = document.createElement("div");
      aBody.className = "canvas-block__answer markdown-body";
      aBody.innerHTML = renderMd(item.assistant);
      article.append(uLabel, uBody, aLabel, aBody);
      els.canvasHistory.appendChild(article);
    }
    els.canvasHistory.classList.toggle("hide", historyItems.length === 0);
    const th = document.getElementById("chat-thread");
    if (th) th.scrollTop = th.scrollHeight;
    updateCanvasWelcome();
  }

  function updateStageTitle(name) {
    if (els.stageTitle) els.stageTitle.textContent = name || "新对话";
  }

  function titleForCurrentConv() {
    const id = conversationId;
    if (!id) return "新对话";
    const row = convRows.find((r) => r && r.id === id);
    return (row && row.name) || "对话";
  }

  async function fetchConversations(append) {
    if (!isAuthed()) return;
    const params = new URLSearchParams({
      user: getUser(),
      limit: "20",
      sort_by: "-updated_at",
    });
    if (append && convLastId) params.set("last_id", convLastId);

    try {
      const res = await fetch(`/api/dify/conversations?${params.toString()}`);
      if (!res.ok) {
        const t = await res.text().catch(() => "");
        throw new Error(t || `HTTP ${res.status}`);
      }
      const data = await res.json();
      const chunk = Array.isArray(data.data) ? data.data : [];
      convHasMore = !!data.has_more;
      if (append) {
        convRows = convRows.concat(chunk);
      } else {
        convRows = chunk;
        convLastId = "";
      }
      if (chunk.length) convLastId = chunk[chunk.length - 1].id;
      renderConvList();
      els.convLoadMore?.classList.toggle("hide", !convHasMore);
      updateStageTitle(titleForCurrentConv());
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      appendThreadSystem(`会话列表加载失败：${msg}`);
    }
  }

  function scheduleRefreshConversations(reset) {
    clearTimeout(refreshConvTimer);
    refreshConvTimer = window.setTimeout(() => {
      fetchConversations(false);
    }, reset ? 0 : 500);
  }

  function hideConvContextMenu() {
    convContextTarget = null;
    if (convContextMenuEl) convContextMenuEl.classList.add("hide");
  }

  function ensureConvContextMenu() {
    if (convContextMenuEl) return convContextMenuEl;
    const wrap = document.createElement("div");
    wrap.className = "conv-context-menu hide";
    wrap.setAttribute("role", "menu");
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "conv-context-menu__btn";
    delBtn.setAttribute("role", "menuitem");
    delBtn.textContent = "删除当前会话";
    delBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const t = convContextTarget;
      hideConvContextMenu();
      if (t && t.id) void deleteConversationById(t.id);
    });
    wrap.appendChild(delBtn);
    document.body.appendChild(wrap);
    convContextMenuEl = wrap;
    return wrap;
  }

  function showConvContextMenuAt(clientX, clientY, row) {
    if (!row || !row.id) return;
    const menu = ensureConvContextMenu();
    convContextTarget = { id: row.id, name: row.name || "" };
    menu.classList.remove("hide");
    const pad = 8;
    let left = clientX;
    let top = clientY;
    menu.style.left = `${left}px`;
    menu.style.top = `${top}px`;
    requestAnimationFrame(() => {
      const r = menu.getBoundingClientRect();
      const vw = window.innerWidth;
      const vh = window.innerHeight;
      if (r.right > vw - pad) left = Math.max(pad, vw - r.width - pad);
      if (r.bottom > vh - pad) top = Math.max(pad, vh - r.height - pad);
      menu.style.left = `${left}px`;
      menu.style.top = `${top}px`;
    });
  }

  async function deleteConversationById(id) {
    if (!id || !isAuthed()) return;
    if (!window.confirm("确定删除该会话？云端记录将一并删除，且不可恢复。")) {
      return;
    }
    setStatus("删除中…", true);
    try {
      const res = await fetch(`/api/dify/conversations/${encodeURIComponent(id)}`, {
        method: "DELETE",
        headers: {
          "Content-Type": "application/json",
          Accept: "application/json",
        },
        body: JSON.stringify({ user: getUser() }),
      });
      const rawText = await res.text();
      if (!res.ok) {
        throw new Error(parseHttpErrorText(rawText, `HTTP ${res.status}`));
      }
      convRows = convRows.filter((r) => r && r.id !== id);
      try {
        sessionStorage.removeItem(historyStorageKey(id));
      } catch {
        /* */
      }
      if (conversationId === id) {
        resetConversation();
      } else {
        renderConvList();
        scheduleRefreshConversations(true);
      }
      appendThreadSystem("会话已从云端删除。");
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      appendThreadSystem(`删除会话失败：${msg}`);
    } finally {
      setStatus("就绪", false);
    }
  }

  function renderConvList() {
    if (!els.convList) return;
    els.convList.innerHTML = "";
    convRows.forEach((row) => {
      if (!row || !row.id) return;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "conv-item";
      btn.dataset.convId = row.id;
      if (row.id === conversationId) btn.classList.add("conv-item--active");
      const title = document.createElement("span");
      title.className = "conv-item__title";
      title.textContent = row.name || "未命名对话";
      btn.appendChild(title);
      btn.addEventListener("click", () => {
        void selectConversation(row.id, row.name || "对话");
      });
      btn.addEventListener("contextmenu", (ev) => {
        if (!isAuthed()) return;
        ev.preventDefault();
        showConvContextMenuAt(ev.clientX, ev.clientY, row);
      });
      els.convList.appendChild(btn);
    });
  }

  function clearInvalidStoredConversation() {
    conversationId = "";
    sessionStorage.removeItem(CONV_KEY);
    historyItems = [];
    renderConvList();
    updateStageTitle("新对话");
    renderCanvasHistory();
  }

  async function selectConversation(id, name) {
    saveHistoryToStorage();
    conversationId = id;
    sessionStorage.setItem(CONV_KEY, conversationId);
    historyItems = [];
    hideCenterPending();
    closeCurrentTurn();
    if (els.threadSystem) els.threadSystem.innerHTML = "";
    syncCanvasChrome("idle");
    updateStageTitle(name || titleForCurrentConv());
    renderConvList();

    setStatus("加载历史…", true);
    setRailThinking(true);
    try {
      const { items } = await fetchMessagesFromDify(id);
      historyItems = items;
      saveHistoryToStorage();
    } catch (e) {
      const st = e && typeof e.status === "number" ? e.status : 0;
      if (st === 404) {
        clearInvalidStoredConversation();
        appendThreadSystem(
          "该会话在服务端不存在或与当前用户不匹配。请从左侧列表重新选择（历史记录使用列表返回的 id 作为 conversation_id）。"
        );
      } else {
        const msg = e instanceof Error ? e.message : String(e);
        appendThreadSystem(`历史消息加载失败：${msg}`);
        loadHistoryFromStorage();
      }
    } finally {
      setStatus("就绪", false);
      setRailThinking(false);
    }
    renderCanvasHistory();
    syncCanvasChrome("idle");
    const th = document.getElementById("chat-thread");
    if (th) th.scrollTop = th.scrollHeight;
  }

  function resetConversation() {
    saveHistoryToStorage();
    conversationId = "";
    sessionStorage.removeItem(CONV_KEY);
    try {
      sessionStorage.removeItem("copilot_hist__draft");
    } catch {
      /* */
    }
    historyItems = [];
    rawStreamLog = "";
    if (els.canvasRaw) {
      els.canvasRaw.textContent = "";
      els.canvasRaw.classList.add("hide");
    }
    if (els.threadSystem) els.threadSystem.innerHTML = "";
    if (els.canvasStream) els.canvasStream.innerHTML = "";
    if (els.currentUserText) els.currentUserText.textContent = "";
    els.chatCurrent?.classList.add("hide");
    codePanelOpen = false;
    els.btnCodeToggle?.classList.remove("btn--primary");
    hideCenterPending();
    renderCanvasHistory();
    syncCanvasChrome("idle");
    updateStageTitle("新对话");
    saveHistoryToStorage();
    scheduleRefreshConversations(true);
  }

  function openCurrentTurn(userText) {
    if (els.currentUserText) els.currentUserText.textContent = userText;
    els.chatCurrent?.classList.remove("hide");
  }

  function closeCurrentTurn() {
    if (els.canvasStream) els.canvasStream.innerHTML = "";
    if (els.currentUserText) els.currentUserText.textContent = "";
    els.chatCurrent?.classList.add("hide");
  }

  function autosizeDockInput() {
    const ta = els.landingPrompt;
    if (!ta) return;
    ta.style.height = "auto";
    const max = 160;
    ta.style.height = `${Math.min(ta.scrollHeight, max)}px`;
  }

  async function streamChat(query) {
    const q = String(query || "").trim();
    if (!q) return;

    if (els.threadSystem) els.threadSystem.innerHTML = "";
    openCurrentTurn(q);
    if (els.canvasStream) els.canvasStream.innerHTML = "";
    syncCanvasChrome("loading");
    setRailThinking(true);
    setStatus("生成中…", true);

    const payload = {
      query: q,
      conversation_id: conversationId || "",
      inputs: {},
      user: getUser(),
    };

    let answer = "";
    let buffer = "";
    /** @type {"loading"|"streaming"} */
    let uiPhase = "loading";
    rawStreamLog = "";

    const ingestSsePayload = (data) => {
      if (data.event === "error" || data.status === "error") {
        const msg = data.message || data.msg || JSON.stringify(data);
        throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
      }

      if (data.event === "message_end" && data.conversation_id) {
        const newId = data.conversation_id;
        if (!conversationId && newId) {
          try {
            sessionStorage.removeItem("copilot_hist__draft");
          } catch {
            /* */
          }
        }
        conversationId = newId;
        sessionStorage.setItem(CONV_KEY, conversationId);
      }

      if (typeof data.answer !== "string") return;

      const merged = mergeStreamingAnswer(answer, data.answer);
      if (merged === answer) return;
      answer = merged;
      if (els.canvasStream) els.canvasStream.innerHTML = renderMd(answer);
      uiPhase = "streaming";
      syncCanvasChrome(uiPhase);
    };

    const processSseLine = (trimmed) => {
      if (!trimmed.startsWith("data:")) return;
      const raw = trimmed.replace(/^data:\s*/, "");
      if (raw === "[DONE]") return;
      rawStreamLog += raw + "\n";
      if (codePanelOpen && els.canvasRaw) {
        els.canvasRaw.textContent = rawStreamLog.slice(-8000);
      }
      let data;
      try {
        data = JSON.parse(raw);
      } catch {
        return;
      }
      ingestSsePayload(data);
    };

    try {
      const res = await fetch("/api/dify/chat-messages", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.ok || !res.body) {
        const errText = await res.text().catch(() => "");
        throw new Error(errText || `HTTP ${res.status}`);
      }

      const reader = res.body.getReader();
      const decoder = new TextDecoder();

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const parts = buffer.split("\n");
        buffer = parts.pop() || "";

        for (const line of parts) {
          processSseLine(line.trim());
        }
      }

      if (buffer.trim()) {
        for (const line of buffer.split("\n")) {
          if (line.trim()) processSseLine(line.trim());
        }
        buffer = "";
      }
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      appendThreadSystem(`请求失败：${msg}`);
      if (answer && els.canvasStream) els.canvasStream.innerHTML = renderMd(answer);
      syncCanvasChrome(answer ? "streaming" : "idle");
    } finally {
      setStatus("就绪", false);
      setRailThinking(false);

      let finalText = answer.trim();
      const streamHtml = els.canvasStream?.innerHTML?.trim() || "";
      if (!finalText && streamHtml) {
        finalText = els.canvasStream?.textContent?.trim() || "";
      }

      if (finalText) {
        historyItems.push({ user: q, assistant: finalText });
        saveHistoryToStorage();
        renderCanvasHistory();
      }

      hideCenterPending();
      closeCurrentTurn();
      syncCanvasChrome("idle");
      const th = document.getElementById("chat-thread");
      if (th) th.scrollTop = th.scrollHeight;
      updateStageTitle(titleForCurrentConv());
      scheduleRefreshConversations(false);
    }
  }

  let eventsCache = [];
  const VENUE_CAPACITY_MAP = {
    "宝能广州国际体育演艺中心": "约 18,000 人",
    "广州中山纪念堂": "约 3,200 人",
    "广州天河体育中心体育场": "约 55,000 人",
    "广州天河体育中心体育馆": "约 8,500 人",
    "广东省奥林匹克体育中心体育场": "约 80,000 人",
    "广州大学城体育中心体育场": "约 39,000 人",
    "广州亚运城综合体育馆": "约 6,000 人",
    "广州体育馆1号馆": "约 10,000 人",
    "大麦66LIVEHOUSE广州": "约 1,500 人",
    "音乐唐人馆": "约 1,000 人",
    "MAO Livehouse广州(太古仓店)": "约 1,200 人",
    "MAO Livehouse广州中大店(一号馆/二号馆)": "约 1,000 人",
    "MAO Livehouse广州(永庆坊店)": "约 900 人",
  };

  function formatVenueExtras(vt) {
    if (!vt || typeof vt !== "object") return "（暂无接驳摘要）";
    const metro = vt["推荐地铁站"];
    const bus = vt["附近公交线路"];
    const parts = [];
    if (metro) parts.push(`地铁 ${metro}`);
    if (bus) parts.push(`公交 ${bus}`);
    return parts.length ? parts.join(" · ") : "（暂无接驳摘要）";
  }

  function resolveVenueCapacity(venueName) {
    const venue = String(venueName || "").trim();
    if (!venue) return "待补充";
    if (VENUE_CAPACITY_MAP[venue]) return VENUE_CAPACITY_MAP[venue];
    const key = Object.keys(VENUE_CAPACITY_MAP).find((k) => venue.includes(k) || k.includes(venue));
    return key ? VENUE_CAPACITY_MAP[key] : "待补充";
  }

  function renderEventsStats(items) {
    const wrap = document.getElementById("events-stats");
    if (!wrap) return;
    const venueSet = new Set();
    let withTransport = 0;
    for (const row of items) {
      const venue = String(row.venue || "").trim();
      if (venue) venueSet.add(venue);
      if (row.venue_transport && typeof row.venue_transport === "object") withTransport += 1;
    }
    const chips = [
      { k: "活动数", v: items.length },
      { k: "涉及场馆", v: venueSet.size },
      { k: "含接驳信息", v: withTransport },
    ];
    wrap.innerHTML = chips
      .map((x) => `<span class="events-stat"><strong>${x.v}</strong>${x.k}</span>`)
      .join("");
  }

  function renderEventsList(items, keyword) {
    const list = document.getElementById("events-list");
    const meta = document.getElementById("events-meta");
    if (!list || !meta) return;

    const key = String(keyword || "").trim().toLowerCase();
    const filtered = key
      ? items.filter((row) => {
          const hay = `${row.name || ""} ${row.venue || ""} ${row.cityname || ""} ${row.showtime || ""}`.toLowerCase();
          return hay.includes(key);
        })
      : items;

    meta.textContent = `共 ${items.length} 条活动，当前展示 ${filtered.length} 条`;
    list.innerHTML = "";
    if (!filtered.length) {
      const empty = document.createElement("p");
      empty.className = "events-meta";
      empty.textContent = "未命中结果，请尝试其他关键词。";
      list.appendChild(empty);
      return;
    }

    for (const row of filtered) {
      const div = document.createElement("article");
      div.className = "events-row";
      const name = escapeHtml(row.name || "（未命名）");
      const when = escapeHtml(row.showtime || "—");
      const venueRaw = row.venue || "";
      const cityRaw = row.cityname || row.venuecity || "";
      const locStr = venueRaw ? `${venueRaw}${cityRaw ? " · " + cityRaw : ""}` : cityRaw || "—";
      const loc = escapeHtml(locStr);
      const actors = escapeHtml(row.actors || "未知艺人");
      const price = escapeHtml(row.price_str || "票价待公布");
      const vtPlain = formatVenueExtras(row.venue_transport);
      const capacity = resolveVenueCapacity(venueRaw);
      div.innerHTML = `
        <div class="events-row__head">
          <h3 class="events-row__title">${name}</h3>
          <span class="events-badge">实时爬取</span>
        </div>
        <div class="events-row__tags">
          <span class="events-tag">${when}</span>
          <span class="events-tag events-tag--soft">${loc}</span>
        </div>
        <p class="events-row__line"><strong>演出信息：</strong>${actors} · 票价 ${price}</p>
        <p class="events-row__line events-row__capacity"><strong>场馆容量：</strong>${escapeHtml(capacity)}</p>
        <p class="events-row__venue"><strong>场馆接驳：</strong>${escapeHtml(vtPlain)}</p>`;
      list.appendChild(div);
    }
  }

  async function loadEventsPanel() {
    const list = document.getElementById("events-list");
    const meta = document.getElementById("events-meta");
    if (!list || !meta) return;
    list.textContent = "";
    const loading = document.createElement("p");
    loading.className = "events-meta";
    loading.textContent = "加载中…";
    list.appendChild(loading);
    meta.textContent = "";
    try {
      const res = await fetch("/api/v1/shows?limit=500");
      const rawText = await res.text();
      list.innerHTML = "";
      if (!res.ok) {
        meta.textContent = parseHttpErrorText(rawText, `HTTP ${res.status}`);
        return;
      }
      const data = JSON.parse(rawText);
      eventsCache = Array.isArray(data.items) ? data.items : [];
      renderEventsStats(eventsCache);
      const keyword = document.getElementById("events-search")?.value || "";
      renderEventsList(eventsCache, keyword);
    } catch (e) {
      meta.textContent = e && e.message ? String(e.message) : String(e);
      list.innerHTML = "";
    }
  }

  async function refreshEventsDataset() {
    const btn = document.getElementById("btn-events-refresh");
    const meta = document.getElementById("events-meta");
    if (btn) btn.disabled = true;
    if (meta) meta.textContent = "正在爬取并更新 JSON…";
    try {
      const res = await fetch("/api/v1/crawler/refresh", { method: "POST" });
      const rawText = await res.text();
      if (!res.ok) {
        if (meta) meta.textContent = parseHttpErrorText(rawText, `HTTP ${res.status}`);
        return;
      }
      const j = JSON.parse(rawText);
      if (meta) {
        const n = j.shows_count != null ? j.shows_count : "—";
        meta.textContent = `${j.message || "已完成"}（活动 ${n} 条）`;
      }
      await loadEventsPanel();
    } catch (e) {
      if (meta) meta.textContent = e && e.message ? String(e.message) : String(e);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function wireEventsPage() {
    document.getElementById("btn-events-refresh")?.addEventListener("click", () => {
      void refreshEventsDataset();
    });
    document.getElementById("events-search")?.addEventListener("input", (ev) => {
      const keyword = ev.target && ev.target.value ? String(ev.target.value) : "";
      renderEventsList(eventsCache, keyword);
    });
  }

  function wireNav() {
    document.body.addEventListener("click", (ev) => {
      const btn = ev.target && ev.target.closest && ev.target.closest("[data-go]");
      if (!btn) return;
      const target = btn.getAttribute("data-go");
      if (!target) return;
      if (target === "auth") {
        const mode = btn.getAttribute("data-auth-mode") || "login";
        go("auth", { mode: mode === "signup" ? "signup" : "login" });
      } else if (target === "landing") {
        go("landing");
      } else if (target === "events") {
        go("events");
      }
    });
  }

  function fakeLogin() {
    setAuthed();
    go("landing");
    const pending = sessionStorage.getItem("copilot_pending_query");
    if (pending) {
      sessionStorage.removeItem("copilot_pending_query");
      streamChat(pending);
    }
  }

  function wireAuth() {
    document.querySelectorAll("[data-fake-login]").forEach((b) =>
      b.addEventListener("click", fakeLogin)
    );
    els.authSubmit?.addEventListener("click", fakeLogin);
  }

  function wireMain() {
    document.querySelectorAll("[data-chip]").forEach((chip) => {
      chip.addEventListener("click", () => {
        const t = chip.textContent?.trim() || "";
        if (els.landingPrompt) els.landingPrompt.value = t;
        els.landingPrompt?.focus();
        autosizeDockInput();
      });
    });

    els.landingSend?.addEventListener("click", () => {
      const q = els.landingPrompt?.value || "";
      if (!isAuthed()) {
        sessionStorage.setItem("copilot_pending_query", q);
        go("auth", { mode: "login" });
        return;
      }
      streamChat(q);
      if (els.landingPrompt) els.landingPrompt.value = "";
      autosizeDockInput();
    });

    els.landingPrompt?.addEventListener("keydown", (ev) => {
      if (ev.key === "Enter" && !ev.shiftKey) {
        ev.preventDefault();
        els.landingSend?.click();
      }
    });

    els.landingPrompt?.addEventListener("input", autosizeDockInput);

    document.getElementById("btn-hot-events")?.addEventListener("click", (ev) => {
      ev.preventDefault();
      go("events");
    });

    els.btnNewChat?.addEventListener("click", () => {
      resetConversation();
    });

    els.convLoadMore?.addEventListener("click", () => {
      if (convHasMore) fetchConversations(true);
    });

    document.addEventListener("click", (ev) => {
      if (!convContextMenuEl || convContextMenuEl.classList.contains("hide")) return;
      if (convContextMenuEl.contains(ev.target)) return;
      hideConvContextMenu();
    });
    document.addEventListener("keydown", (ev) => {
      if (ev.key === "Escape") hideConvContextMenu();
    });

    els.btnSidebarToggle?.addEventListener("click", () => {
      els.appShell?.classList.toggle("app-shell--collapsed");
      const collapsed = els.appShell?.classList.contains("app-shell--collapsed");
      els.btnSidebarToggle?.setAttribute("aria-expanded", collapsed ? "false" : "true");
    });

    els.dockAttach?.addEventListener("click", () => {
      els.fileAttach?.click();
    });

    els.fileAttach?.addEventListener("change", () => {
      appendThreadSystem("附件：当前演示未将文件上传至模型。");
      if (els.fileAttach) els.fileAttach.value = "";
    });

    els.dockMode?.addEventListener("click", () => {
      toolbarPhase = toolbarPhase === "build" ? "debug" : "build";
      const debug = toolbarPhase === "debug";
      if (els.dockMode) els.dockMode.textContent = debug ? "调试" : "开发";
      els.dockMode?.classList.toggle("dock-mode--debug", debug);
      appendThreadSystem(debug ? "已切换：调试模式（侧重日志与排错）。" : "已切换：开发模式（侧重需求描述）。");
    });

    els.btnInvite?.addEventListener("click", () => {
      appendThreadSystem("协作：演示环境未接入。");
    });

    els.btnCodeToggle?.addEventListener("click", () => {
      codePanelOpen = !codePanelOpen;
      els.btnCodeToggle?.classList.toggle("btn--primary", codePanelOpen);
      els.canvasRaw?.classList.toggle("hide", !codePanelOpen);
      if (codePanelOpen && els.canvasRaw) els.canvasRaw.textContent = rawStreamLog.slice(-8000);
    });
  }

  async function boot() {
    wireNav();
    wireAuth();
    wireEventsPage();
    wireMain();

    if (isAuthed()) {
      conversationId = sessionStorage.getItem(CONV_KEY) || "";
      await fetchConversations(false);
      if (conversationId) {
        setStatus("加载历史…", true);
        setRailThinking(true);
        try {
          const { items } = await fetchMessagesFromDify(conversationId);
          historyItems = items;
          saveHistoryToStorage();
        } catch (e) {
          const st = e && typeof e.status === "number" ? e.status : 0;
          if (st === 404) {
            clearInvalidStoredConversation();
          } else {
            loadHistoryFromStorage();
          }
        } finally {
          setStatus("就绪", false);
          setRailThinking(false);
        }
      } else {
        loadHistoryFromStorage();
      }
      renderCanvasHistory();
      syncCanvasChrome("idle");
      // 不要用 go("landing") 收尾：若用户在会话列表加载期间点了「热点事件监测」，
      // 异步结束后再 go("landing") 会覆盖当前视图，看起来像按钮无响应。
      updateAuthChrome();
      if (isAuthed()) scheduleRefreshConversations(false);
      els.landingPrompt?.focus();
      const pending = sessionStorage.getItem("copilot_pending_query");
      if (pending) {
        sessionStorage.removeItem("copilot_pending_query");
        streamChat(pending);
      }
    } else {
      conversationId = "";
      historyItems = [];
      updateAuthChrome();
    }
    autosizeDockInput();
  }

  // 在 boot 的 await 之前就已存在，内联 onclick 可立即生效
  window.__GZ_BUS_NAV__ = function (target, opts) {
    try {
      go(String(target || "landing"), opts);
    } catch (e) {
      console.error("[GZ_BUS_NAV]", e);
    }
  };

  void boot();
})();
