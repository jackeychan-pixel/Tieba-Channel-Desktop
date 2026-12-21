/* 贴吧吧频 Desktop — 前端核心逻辑 */
(() => {
  // 百度贴吧手机端同款高清客户端表情（tb2.bdstatic.com/tb/editor/images/client/image_emoticon{N}.png）
  const TIEBA_MOBILE_FACE_BASE = "https://tb2.bdstatic.com/tb/editor/images/client/image_emoticon";
  const TIEBA_LEGACY_FACE_BASE = "https://tb2.bdstatic.com/tb/editor/images/face/i_f";

  const TIEBA_EMOJIS = [
    { num: 25, code: "#(滑稽)", label: "滑稽" },
    { num: 28, code: "#(乖)", label: "乖" },
    { num: 16, code: "#(阴险)", label: "阴险" },
    { num: 22, code: "#(笑眼)", label: "笑眼" },
    { num: 24, code: "#(太开心)", label: "太开心" },
    { num: 1, code: "#(呵呵)", label: "呵呵" },
    { num: 2, code: "#(哈哈)", label: "哈哈" },
    { num: 3, code: "#(吐舌)", label: "吐舌" },
    { num: 4, code: "#(啊)", label: "啊" },
    { num: 5, code: "#(酷)", label: "酷" },
    { num: 6, code: "#(怒)", label: "怒" },
    { num: 7, code: "#(开心)", label: "开心" },
    { num: 8, code: "#(汗)", label: "汗" },
    { num: 9, code: "#(泪)", label: "泪" },
    { num: 10, code: "#(黑线)", label: "黑线" },
    { num: 11, code: "#(鄙视)", label: "鄙视" },
    { num: 12, code: "#(不高兴)", label: "不高兴" },
    { num: 13, code: "#(真棒)", label: "真棒" },
    { num: 14, code: "#(钱)", label: "钱" },
    { num: 15, code: "#(疑问)", label: "疑问" },
    { num: 17, code: "#(吐)", label: "吐" },
    { num: 18, code: "#(咦)", label: "咦" },
    { num: 19, code: "#(委屈)", label: "委屈" },
    { num: 20, code: "#(花心)", label: "花心" },
    { num: 21, code: "#(呼~)", label: "呼~" },
    { num: 23, code: "#(冷)", label: "冷" },
    { num: 26, code: "#(勉强)", label: "勉强" },
    { num: 27, code: "#(狂汗)", label: "狂汗" },
    { num: 29, code: "#(睡觉)", label: "睡觉" },
    { num: 30, code: "#(惊哭)", label: "惊哭" },
    { num: 31, code: "#(生气)", label: "生气" },
    { num: 32, code: "#(惊讶)", label: "惊讶" },
    { num: 33, code: "#(喷)", label: "喷" },
    { num: 34, code: "#(爱心)", label: "爱心" },
    { num: 35, code: "#(心碎)", label: "心碎" },
    { num: 36, code: "#(玫瑰)", label: "玫瑰" },
    { num: 37, code: "#(礼物)", label: "礼物" },
    { num: 46, code: "#(haha)", label: "haha" },
    { num: 47, code: "#(胜利)", label: "胜利" },
    { num: 48, code: "#(大拇指)", label: "大拇指" },
    { num: 49, code: "#(弱)", label: "弱" },
    { num: 50, code: "#(OK)", label: "OK" },
    { num: 68, code: "#(你懂的)", label: "你懂的" },
    { id: "poop", code: "#(便便)", label: "大便", aliases: ["大便", "便便"], localUrl: "/static/poop.svg" },
  ];

  const EMOJI_CODE_MAP = {};
  const EMOJI_LABEL_MAP = {};
  for (const e of TIEBA_EMOJIS) {
    EMOJI_CODE_MAP[e.code] = e;
    EMOJI_LABEL_MAP[e.label] = e;
    if (e.aliases) {
      for (const a of e.aliases) {
        EMOJI_LABEL_MAP[a] = e;
        EMOJI_CODE_MAP[`#(${a})`] = e;
      }
    }
  }

  function tiebaFaceUrl(faceItem) {
    if (!faceItem) return "";
    if (faceItem.localUrl) return faceItem.localUrl;
    if (faceItem.num) return proxyImg(`${TIEBA_MOBILE_FACE_BASE}${faceItem.num}.png`);
    return "";
  }

  function tiebaFaceFallbackAttr(faceItem) {
    if (!faceItem || !faceItem.num || faceItem.num > 50) return "";
    const padded = String(faceItem.num).padStart(2, "0");
    const fallback = proxyImg(`${TIEBA_LEGACY_FACE_BASE}${padded}.png`);
    return `onerror="if(!this.dataset.fb){this.dataset.fb='1';this.src='${fallback}';}"`;
  }

  function renderReactionVisual(emojiKey) {
    const item = EMOJI_CODE_MAP[emojiKey] || EMOJI_LABEL_MAP[emojiKey];
    if (item) {
      return `<img class="reaction-img" src="${tiebaFaceUrl(item)}" ${tiebaFaceFallbackAttr(item)} alt="${escapeHtml(item.label)}" title="${escapeHtml(item.code)}" />`;
    }
    return `<span>${escapeHtml(emojiKey)}</span>`;
  }

  const state = {
    loggedIn: false,
    supportsNativeLogin: true,
    selfInfo: null,
    theme: "dark",
    pinnedForums: [],
    recentRooms: [],
    favoriteStickers: [],
    followForums: [],
    currentForum: null, // { fid, fname }
    rooms: [],
    currentRoom: null, // detail dict
    messages: [],
    msgIdSet: new Set(),
    hasMoreOlder: true,
    loadingOlder: false,
    atTargets: [], // [{ user_id, nick_name }]
    robotSkill: null, // { botUserId, botName, skillType, skillName }
    replyTarget: null, // { msg_id, user_name, preview }
    pendingImageFile: null, // File object
    pendingImageObjectUrl: "",
    pendingBlockUser: null, // { user_id, nick_name }
    punishMode: "channel", // "channel" | "forum"
    pendingWithdraw: null, // { mode: 'single'|'batch', msgIds: [], label: '', preview: '' }
    contextImgUrl: "",
    lightboxRawUrl: "",
    filterOpen: false,
    filterMemberKey: "", // "uid:123" or "name:xxx"
    filterMemberText: "",
    filterKeyword: "",
    filterTimeStart: 0, // unix seconds
    filterTimeEnd: 0,
    ws: null,
    wsReconnectTimer: null,
  };

  function formatRichText(text) {
    const safe = escapeHtml(text);
    return safe.replace(/#\(([^()\s]{1,10})\)/g, (match, name) => {
      const item = EMOJI_CODE_MAP[match] || EMOJI_LABEL_MAP[name];
      if (item) {
        return `<img class="tb-emote-img" src="${tiebaFaceUrl(item)}" ${tiebaFaceFallbackAttr(item)} alt="${escapeHtml(match)}" title="${escapeHtml(match)}" />`;
      }
      return `<span class="tb-emote-tag">${match}</span>`;
    });
  }

  function renderReactionsHtml(m) {
    const list = m.reactions || [];
    if (list.length) {
      return list
        .map(
          (r) =>
            `<span class="reaction-pill" title="${escapeHtml(r.emoji)}">${renderReactionVisual(r.emoji)} <span>${
              r.count || 1
            }</span></span>`
        )
        .join("");
    }
    if (m.has_reaction) {
      return `<span class="reaction-hint-badge" title="百度贴吧服务端标记该发言已被贴表情（具体表情仅在官方App内拉取）">✨ 有人贴了表情</span>`;
    }
    return "";
  }

  const $ = (id) => document.getElementById(id);

  function proxyImg(url) {
    if (!url) return "";
    return `/api/proxy/image?url=${encodeURIComponent(url)}`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatDateKey(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function formatDateLabel(dateKey) {
    if (!dateKey) return "";
    const nowKey = formatDateKey(Math.floor(Date.now() / 1000));
    const [y, m, d] = dateKey.split("-");
    const text = `${y}年${Number(m)}月${Number(d)}日`;
    return dateKey === nowKey ? `${text} · 今天` : text;
  }

  function formatTime(ts) {
    if (!ts) return "";
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(
      d.getMinutes()
    )}:${pad(d.getSeconds())}`;
  }

  function showToast(msg, type = "info") {
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = msg;
    $("toastContainer").appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 2800);
  }

  async function api(path, options = {}) {
    const resp = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const json = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (!resp.ok || !json.ok) {
      throw new Error(json.error || `请求失败 (${resp.status})`);
    }
    return json.data;
  }

  /* ---------- 主题与模态框 ---------- */
  function applyTheme(theme) {
    state.theme = theme === "light" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", state.theme);
  }

  function openModal(id) {
    $(id).classList.remove("hidden");
  }
  function closeModal(id) {
    $(id).classList.add("hidden");
  }

  /* ---------- WebSocket 实时连接 ---------- */
  function connectWS() {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      return;
    }
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const ws = new WebSocket(`${proto}//${location.host}/ws`);
    state.ws = ws;

    ws.onmessage = (ev) => {
      if (ev.data === "pong") return;
      let payload;
      try {
        payload = JSON.parse(ev.data);
      } catch {
        return;
      }

      if (payload.type === "status") {
        handleStatusUpdate(payload.data);
      } else if (payload.type === "baidu_login_result") {
        $("baiduLoginWaiting").classList.add("hidden");
        $("btnOpenBaiduLogin").disabled = false;
        $("btnOpenBaiduLogin").textContent = "打开百度账号登录窗口";
        if (payload.ok) {
          closeModal("modalLogin");
          showToast("百度账号登录成功！", "success");
          loadInitialStatus();
        } else if (payload.cancelled) {
          showToast("已取消百度账号登录");
        } else if (payload.error) {
          $("loginError").textContent = payload.error;
          $("loginError").classList.remove("hidden");
        }
      } else if (payload.type === "new_messages") {
        if (state.currentRoom && payload.room_id === state.currentRoom.room_id) {
          appendMessages(payload.messages || []);
        }
      } else if (payload.type === "message_withdrawn") {
        if (state.currentRoom && payload.room_id === state.currentRoom.room_id) {
          markMessageWithdrawn(payload.msg_id);
        }
      }
    };

    ws.onclose = () => {
      clearTimeout(state.wsReconnectTimer);
      state.wsReconnectTimer = setTimeout(connectWS, 2500);
    };
  }

  /* ---------- 状态初始化 ---------- */
  async function loadInitialStatus() {
    try {
      const data = await api("/api/status");
      const cfg = data.config || {};
      applyTheme(cfg.theme || "dark");
      state.pinnedForums = cfg.pinned_forums || [];
      state.recentRooms = cfg.recent_rooms || [];
      state.favoriteStickers = cfg.favorite_stickers || [];
      $("chkAutoPoll").checked = cfg.auto_poll !== false;
      $("inputPollInterval").value = cfg.poll_interval ?? 3.5;

      renderPinnedForums();
      renderRecentRooms();
      renderFavoriteStickers();
      handleStatusUpdate(data);
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  function handleStatusUpdate(data) {
    const wasLoggedIn = state.loggedIn;
    if (typeof data.supports_native_login === "boolean") {
      state.supportsNativeLogin = data.supports_native_login;
    }
    state.loggedIn = Boolean(data.logged_in);
    state.selfInfo = data.self_info || null;

    if (state.loggedIn && state.selfInfo) {
      $("selfName").textContent = state.selfInfo.nick_name || state.selfInfo.user_name || "已登录";
      $("statusDot").className = "status-dot online";
      $("statusText").textContent = data.blcp_connected ? "BLCP 已连接" : "在线";
      if (state.selfInfo.avatar_url) {
        $("selfAvatar").src = proxyImg(state.selfInfo.avatar_url);
        $("selfAvatar").style.display = "block";
        $("selfAvatarPlaceholder").style.display = "none";
      }
      if (!wasLoggedIn) {
        loadFollowForums();
      }
    } else if (data.auto_logging_in) {
      $("selfName").textContent = "自动登录中...";
      $("statusDot").className = "status-dot offline";
      $("statusText").textContent = "正在连接贴吧";
      $("listFollowForums").innerHTML = '<div class="empty-hint">正在自动登录并加载关注贴吧...</div>';
    } else {
      $("selfName").textContent = "未登录";
      $("statusDot").className = "status-dot offline";
      $("statusText").textContent = "点击登录";
      $("selfAvatar").style.display = "none";
      $("selfAvatarPlaceholder").style.display = "flex";
      $("listFollowForums").innerHTML = '<div class="empty-hint">请先登录百度贴吧账号</div>';
    }

    if (state.currentRoom) {
      $("syncBadgeText").textContent = data.blcp_connected ? "BLCP 实时连接" : "增量同步中";
    }
  }

  /* ---------- 贴吧列表 ---------- */
  async function loadFollowForums() {
    $("listFollowForums").innerHTML = '<div class="empty-hint">正在加载关注贴吧...</div>';
    try {
      const forums = await api("/api/forums/follow");
      state.followForums = forums || [];
      renderFollowForums();
    } catch (err) {
      $("listFollowForums").innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  function renderFollowForums() {
    const kw = $("inputFilterForums").value.trim().toLowerCase();
    const list = state.followForums.filter((f) => !kw || f.fname.toLowerCase().includes(kw));
    if (!list.length) {
      $("listFollowForums").innerHTML = '<div class="empty-hint">没有匹配的贴吧</div>';
      return;
    }
    $("listFollowForums").innerHTML = list
      .map((f) => {
        const active = state.currentForum && state.currentForum.fid === f.fid ? "active" : "";
        return `
          <div class="nav-item ${active}" data-fid="${f.fid}" data-fname="${escapeHtml(f.fname)}">
            <span class="nav-item-name">${escapeHtml(f.fname)}吧</span>
            <span class="level-pill">Lv.${f.level}</span>
          </div>
        `;
      })
      .join("");
  }

  function renderPinnedForums() {
    const sec = $("sectionPinned");
    if (!state.pinnedForums.length) {
      sec.style.display = "none";
      return;
    }
    sec.style.display = "block";
    $("listPinnedForums").innerHTML = state.pinnedForums
      .map((f) => {
        const active = state.currentForum && state.currentForum.fid === f.fid ? "active" : "";
        return `
          <div class="nav-item ${active}" data-fid="${f.fid}" data-fname="${escapeHtml(f.fname)}">
            <span class="nav-item-name">★ ${escapeHtml(f.fname)}吧</span>
          </div>
        `;
      })
      .join("");
  }

  function renderRecentRooms() {
    const sec = $("sectionRecent");
    if (!state.recentRooms.length) {
      sec.style.display = "none";
      return;
    }
    sec.style.display = "block";
    $("listRecentRooms").innerHTML = state.recentRooms
      .slice(0, 6)
      .map((r) => {
        const active = state.currentRoom && state.currentRoom.room_id === r.room_id ? "active" : "";
        return `
          <div class="nav-item ${active}" data-recent-room="${r.room_id}" data-recent-fid="${r.fid}" data-recent-fname="${escapeHtml(r.fname || "")}">
            <span class="nav-item-name"># ${escapeHtml(r.name)}</span>
          </div>
        `;
      })
      .join("");
  }

  function formatHot(num) {
    const n = Number(num || 0);
    if (n >= 10000) return `${(n / 10000).toFixed(1)}万`;
    return String(n);
  }

  function setRoomsSidebarOpen(open) {
    $("sidebarRooms").classList.toggle("collapsed", !open);
  }

  async function selectForum(fid, fname) {
    if (!state.loggedIn) {
      openModal("modalLogin");
      return;
    }
    state.currentForum = { fid, fname };
    renderFollowForums();
    renderPinnedForums();
    setRoomsSidebarOpen(true);

    $("currentForumName").textContent = `${fname}吧`;
    $("currentForumSub").textContent = `fid: ${fid} · 加载吧频中...`;
    $("btnPinForum").style.display = "inline-flex";
    $("btnRefreshRooms").style.display = "inline-flex";
    updatePinButton();

    $("listRooms").innerHTML = '<div class="empty-hint">正在拉取吧频列表...</div>';
    try {
      const rooms = await api(`/api/forums/${fid}/rooms?fname=${encodeURIComponent(fname)}`);
      state.rooms = rooms || [];
      $("currentForumSub").textContent = `共 ${state.rooms.length} 个吧频`;
      renderRooms();
    } catch (err) {
      $("currentForumSub").textContent = "加载失败";
      $("listRooms").innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  function updatePinButton() {
    if (!state.currentForum) return;
    const isPinned = state.pinnedForums.some((f) => f.fid === state.currentForum.fid);
    $("btnPinForum").textContent = isPinned ? "★" : "☆";
    $("btnPinForum").title = isPinned ? "取消收藏" : "收藏当前贴吧";
  }

  function renderRooms() {
    if (!state.rooms.length) {
      $("listRooms").innerHTML = `
        <div class="empty-state-sm">
          <div class="empty-icon">∅</div>
          <div>该贴吧暂未开通吧频<br />或当前没有公开频道</div>
        </div>
      `;
      return;
    }
    $("listRooms").innerHTML = state.rooms
      .map((r) => {
        const active = state.currentRoom && state.currentRoom.room_id === r.room_id ? "active" : "";
        const initial = escapeHtml((r.name || "#").slice(0, 1));
        const avatarHtml = r.avatar
          ? `<img class="avatar" src="${proxyImg(r.avatar)}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';" /><div class="avatar avatar-placeholder" style="display:none;">${initial}</div>`
          : `<div class="avatar avatar-placeholder">${initial}</div>`;
        const hotHtml = r.hot_num ? `<span class="room-hot-pill" title="吧频热度">🔥 ${formatHot(r.hot_num)}</span>` : "";
        const sub = r.announce ? r.announce : `${r.member_num || 0} 人参与`;
        return `
          <div class="room-item ${active}" data-room-id="${r.room_id}" data-fid="${r.fid}">
            ${avatarHtml}
            <div class="room-info">
              <div class="room-name-row">
                <div class="room-name">${escapeHtml(r.name)}</div>
                ${hotHtml}
              </div>
              <div class="room-sub">${escapeHtml(sub)}</div>
            </div>
          </div>
        `;
      })
      .join("");
  }

  /* ---------- 进入吧频与消息渲染 ---------- */
  async function enterRoom(roomId, fid = 0) {
    if (!state.loggedIn) {
      openModal("modalLogin");
      return;
    }
    $("chatMessages").innerHTML = '<div class="empty-hint" style="margin:auto;">正在加入吧频并加载历史消息...</div>';
    try {
      const res = await api(`/api/rooms/${roomId}/enter`, {
        method: "POST",
        body: JSON.stringify({ fid }),
      });
      const detail = res.detail;
      state.currentRoom = detail;
      state.messages = [];
      state.msgIdSet.clear();
      state.hasMoreOlder = true;
      state.loadingOlder = false;
      state.atTargets = [];
      state.robotSkill = null;
      clearReplyTarget();
      state.filterMemberKey = "";
      state.filterMemberText = "";
      state.filterKeyword = "";
      state.filterTimeStart = 0;
      state.filterTimeEnd = 0;
      state.filterOpen = false;
      $("msgFilterBar").classList.add("hidden");
      $("adminMemberActions").classList.add("hidden");
      $("btnToggleFilter").classList.remove("active-toggle");
      $("selectFilterMember").value = "";
      $("inputFilterMemberText").value = "";
      $("inputFilterKeyword").value = "";
      $("inputTimeStart").value = "";
      $("inputTimeEnd").value = "";
      renderComposerTags();

      // 更新头部与吧频头像
      $("chatRoomName").textContent = detail.name || `吧频 #${roomId}`;
      if (detail.avatar) {
        $("chatRoomAvatar").src = proxyImg(detail.avatar);
        $("chatRoomAvatar").style.display = "block";
        $("chatRoomHash").style.display = "none";
      } else {
        $("chatRoomAvatar").style.display = "none";
        $("chatRoomHash").style.display = "inline";
      }
      // 同步回写左侧列表里的吧频名称和头像，保证一致
      const roomInList = state.rooms.find((r) => r.room_id === detail.room_id);
      if (roomInList) {
        if (detail.name) roomInList.name = detail.name;
        if (detail.avatar) roomInList.avatar = detail.avatar;
        if (detail.member_num) roomInList.member_num = detail.member_num;
        if (detail.announce) roomInList.announce = detail.announce;
      }
      $("chatForumBadge").textContent = detail.fname ? `${detail.fname}吧` : "";
      $("chatForumBadge").style.display = detail.fname ? "inline-block" : "none";
      const hotText = detail.hot_num ? `🔥 热度 ${formatHot(detail.hot_num)} · ` : "";
      const banText = detail.is_talk_banned ? " · 全体禁言中" : "";
      $("chatRoomMeta").textContent = `${hotText}成员 ${detail.member_num || 0} · 发言门槛 Lv.${detail.chat_threshold || 0}${banText}`;
      $("syncBadge").style.display = "flex";
      $("btnToggleFilter").style.display = "inline-flex";
      $("btnRefreshMsgs").style.display = "inline-flex";
      $("btnToggleDrawer").style.display = "inline-flex";
      $("chatComposer").style.display = "block";

      // 渲染置顶公告横幅与多条公告列表
      renderAnnouncements(detail.announcements || [], detail.announce || "");

      // 更新右侧抽屉
      $("drawerHotNum").textContent = detail.hot_num ? `🔥 ${formatHot(detail.hot_num)}` : "-";
      $("drawerRoomId").textContent = String(detail.room_id);
      $("drawerMemberNum").textContent = String(detail.member_num || 0);
      $("drawerThreshold").textContent = `Lv.${detail.chat_threshold || 0}`;
      renderAdmins(detail.admins || []);
      renderRobots(detail.robots || []);
      $("drawerBlocksList").innerHTML = '<div class="empty-hint">点击刷新加载频道禁言用户</div>';
      loadLoopBlocks();

      // 渲染消息
      $("chatMessages").innerHTML = "";
      appendMessages(res.messages || [], true);

      if (!res.join_ok && res.join_err) {
        showToast(`加入长连接提示：${res.join_err}（已切换为增量同步）`, "info");
      }

      // 更新最近访问
      const statusData = await api("/api/status");
      state.recentRooms = statusData.config?.recent_rooms || [];
      renderRecentRooms();
      renderRooms();
    } catch (err) {
      $("chatMessages").innerHTML = `<div class="empty-hint" style="margin:auto;">进入吧频失败：${escapeHtml(err.message)}</div>`;
      showToast(err.message, "error");
    }
  }

  function renderAnnouncements(list, fallbackText) {
    const items = Array.isArray(list) && list.length
      ? list
      : fallbackText && fallbackText.trim()
      ? [{ content: fallbackText.trim(), is_top: true, op_time: 0, author: "" }]
      : [];

    const bar = $("pinnedAnnounceBar");
    const txtEl = $("pinnedAnnounceText");
    const cntEl = $("pinnedAnnounceCount");

    if (!items.length) {
      bar.classList.add("hidden");
      $("drawerAnnounceCount").textContent = "";
      $("drawerAnnounceList").innerHTML = '<div class="empty-hint">暂无公告</div>';
      return;
    }

    const topItem = items.find((x) => x.is_top) || items[0];
    txtEl.textContent = topItem.content;
    txtEl.classList.remove("expanded");
    bar.classList.remove("hidden");
    if (items.length > 1) {
      cntEl.textContent = `共 ${items.length} 条`;
      cntEl.classList.remove("hidden");
    } else {
      cntEl.classList.add("hidden");
    }

    $("drawerAnnounceCount").textContent = `共 ${items.length} 条`;
    $("drawerAnnounceList").innerHTML = items
      .map((a) => {
        const topBadge = a.is_top ? '<span class="announce-top-badge">📌 置顶</span>' : "<span>历史公告</span>";
        const timeStr = a.op_time ? formatTime(a.op_time) : "";
        return `
          <div class="announce-item ${a.is_top ? "is-top" : ""}">
            <div class="announce-item-head">
              ${topBadge}
              <span>${escapeHtml(a.author ? `${a.author} · ${timeStr}` : timeStr)}</span>
            </div>
            <div class="announce-item-body">${escapeHtml(a.content)}</div>
          </div>
        `;
      })
      .join("");
  }

  function renderAdmins(admins) {
    const card = $("drawerAdminsCard");
    if (!admins || !admins.length) {
      card.style.display = "none";
      return;
    }
    card.style.display = "block";
    $("drawerAdminsCount").textContent = `${admins.length} 人`;
    $("drawerAdminsList").innerHTML = admins
      .map((a) => {
        const nick = a.nick_name || `吧友 ${a.user_id}`;
        const initial = escapeHtml(nick.slice(0, 1));
        const avatarHtml = a.avatar_url
          ? `<img class="avatar avatar-sm" src="${proxyImg(a.avatar_url)}" alt="" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';" /><div class="avatar avatar-sm avatar-placeholder" style="display:none;">${initial}</div>`
          : `<div class="avatar avatar-sm avatar-placeholder">${initial}</div>`;
        const isOwner = a.role === "频道主" || a.role === "大吧主";
        return `
          <div class="admin-item" data-admin-uid="${a.user_id || 0}" data-admin-name="${escapeHtml(nick)}" title="点击筛选该管理员的历史发言">
            ${avatarHtml}
            <div class="admin-info">
              <div class="admin-name">${escapeHtml(nick)}</div>
            </div>
            <span class="admin-role-badge ${isOwner ? "owner" : ""}">${escapeHtml(a.role || "管理员")}</span>
          </div>
        `;
      })
      .join("");
  }

  function renderRobots(robots) {
    if (!robots || !robots.length) {
      $("drawerRobotsCard").style.display = "none";
      return;
    }
    $("drawerRobotsCard").style.display = "block";
    $("drawerRobotsList").innerHTML = robots
      .map((bot) => {
        const skillsHtml = (bot.skills || [])
          .map(
            (s) => `
              <button class="skill-chip"
                data-bot-uid="${bot.user_id}"
                data-bot-name="${escapeHtml(bot.name_show)}"
                data-skill-type="${s.type}"
                data-skill-name="${escapeHtml(s.name)}"
                title="${escapeHtml(s.desc || s.name)}">
                ${escapeHtml(s.name)}
              </button>
            `
          )
          .join("");
        return `
          <div class="robot-item">
            <div class="robot-name">🤖 ${escapeHtml(bot.name_show)}</div>
            <div class="skill-chips">${skillsHtml || '<span class="empty-hint">无可用技能</span>'}</div>
          </div>
        `;
      })
      .join("");
  }

  function buildMessageElement(m) {
    if (m.is_system) {
      const div = document.createElement("div");
      div.className = "msg-system";
      div.dataset.msgId = String(m.msg_id);
      div.textContent = `${m.text} · ${formatTime(m.create_time)}`;
      return div;
    }

    const row = document.createElement("div");
    row.className = `msg-row ${m.is_self ? "is-self" : ""}`;
    row.dataset.msgId = String(m.msg_id);

    const sender = m.sender || {};
    const nick = sender.nick_name || (m.user_id ? `吧友 ${m.user_id}` : "未知用户");
    const initial = escapeHtml(nick.slice(0, 1));
    const avatarHtml = sender.avatar_url
      ? `<img class="avatar" src="${proxyImg(sender.avatar_url)}" alt="" data-at-uid="${m.user_id}" data-at-name="${escapeHtml(nick)}" title="点击 @TA" style="cursor:pointer;" onerror="this.style.display='none';this.nextElementSibling.style.display='flex';" /><div class="avatar avatar-placeholder" data-at-uid="${m.user_id}" data-at-name="${escapeHtml(nick)}" style="display:none;cursor:pointer;">${initial}</div>`
      : `<div class="avatar avatar-placeholder" data-at-uid="${m.user_id}" data-at-name="${escapeHtml(nick)}" style="cursor:pointer;">${initial}</div>`;

    const vipHtml = sender.is_vip ? `<span class="msg-vip-tag">VIP</span>` : "";
    const levelHtml = sender.level ? `<span class="msg-level">Lv.${sender.level}</span>` : "";
    const imagesHtml =
      m.images && m.images.length
        ? `<div class="msg-images">${m.images
            .map(
              (u) =>
                `<img src="${proxyImg(u)}" data-raw-img="${escapeHtml(u)}" data-lightbox-src="${proxyImg(
                  u
                )}" alt="图片" loading="lazy" title="左键放大预览，右键收藏或下载" />`
            )
            .join("")}</div>`
        : "";

    const reactionsInner = renderReactionsHtml(m);
    const reactionsHtml = reactionsInner ? `<div class="msg-reactions">${reactionsInner}</div>` : "";

    const actions = [];
    if (!m.is_withdrawn) {
      actions.push(
        `<button class="msg-action-btn" data-action="reply" data-msg-id="${m.msg_id}" title="引用回复这条消息">↩ 回复</button>`
      );
    }
    if (m.user_id) {
      actions.push(
        `<button class="msg-action-btn" data-action="at" data-uid="${m.user_id}" data-name="${escapeHtml(nick)}">@TA</button>`
      );
    }
    if (m.user_id || nick) {
      actions.push(
        `<button class="msg-action-btn" data-action="filter-user" data-uid="${m.user_id || 0}" data-name="${escapeHtml(nick)}" title="只看该成员的历史发言">只看TA</button>`
      );
    }
    if (m.can_withdraw) {
      actions.push(`<button class="msg-action-btn" data-action="withdraw" data-msg-id="${m.msg_id}">撤回</button>`);
    }
    if (m.user_id && !m.is_self) {
      actions.push(
        `<button class="msg-action-btn danger" data-action="block" data-uid="${m.user_id}" data-name="${escapeHtml(nick)}" title="频道禁言或贴吧封禁">禁言/封禁</button>`
      );
    }
    actions.push(
      `<button class="msg-action-btn" data-action="raw" data-msg-id="${m.msg_id}" title="查看原始消息 JSON">详情</button>`
    );

    const hasText = Boolean(m.text && m.text.trim());
    const hasCard = Boolean(m.share_card && m.share_card.url);
    const hasQuote = Boolean(m.quote && (m.quote.text || m.quote.msg_id));
    const imageOnlyClass = !hasText && !hasCard && !hasQuote && m.images && m.images.length ? "image-only" : "";
    const textHtml = hasText ? formatRichText(m.text) : "";

    let quoteHtml = "";
    if (hasQuote) {
      const q = m.quote;
      const qAuthor = q.user_name ? `<span class="msg-quote-author">回复 ${escapeHtml(q.user_name)}：</span>` : `<span class="msg-quote-author">引用回复：</span>`;
      const qTxt = q.text ? formatRichText(q.text) : (q.msg_id ? `原消息 #${q.msg_id}` : "");
      quoteHtml = `<div class="msg-quote" data-jump-msg-id="${q.msg_id || 0}" title="点击定位到被引用的消息"><div class="msg-quote-text">${qAuthor}${qTxt}</div></div>`;
    }

    let cardHtml = "";
    if (hasCard) {
      const c = m.share_card;
      const badgeText = c.forum_name
        ? `${escapeHtml(c.forum_name)}吧`
        : c.kind === "tieba_thread"
        ? "贴吧帖子"
        : "分享链接";
      const coverHtml = c.cover
        ? `<img class="share-card-cover" src="${proxyImg(c.cover)}" alt="" onerror="this.remove();" />`
        : "";
      const descHtml = c.abstract ? `<div class="share-card-desc">${escapeHtml(c.abstract)}</div>` : "";
      cardHtml = `
        <div class="share-card" data-open-url="${escapeHtml(c.url)}" title="点击在浏览器中打开">
          <div class="share-card-top">
            <span class="share-card-badge">${badgeText}</span>
            <span>点击浏览器打开原帖</span>
          </div>
          <div class="share-card-body">
            <div class="share-card-text">
              <div class="share-card-title">${escapeHtml(c.title)}</div>
              ${descHtml}
            </div>
            ${coverHtml}
          </div>
          <div class="share-card-link">${escapeHtml(c.url)}</div>
        </div>
      `;
    }

    row.innerHTML = `
      ${avatarHtml}
      <div class="msg-body">
        <div class="msg-meta">
          <span class="msg-sender" data-at-uid="${m.user_id}" data-at-name="${escapeHtml(nick)}">${escapeHtml(nick)}</span>
          ${vipHtml}
          ${levelHtml}
          <span class="msg-time" title="${formatTime(m.create_time)}">${formatTime(m.create_time)}</span>
        </div>
        ${hasCard && !hasText && !hasQuote ? cardHtml : `<div class="msg-bubble ${imageOnlyClass}">${quoteHtml}${textHtml}${imagesHtml}${cardHtml}</div>`}
        ${reactionsHtml}
      </div>
      <div class="msg-actions">${actions.join("")}</div>
    `;
    return row;
  }

  function ensureLoadOlderBar() {
    const container = $("chatMessages");
    let bar = container.querySelector(".load-older-bar");
    if (!bar) {
      bar = document.createElement("div");
      bar.className = "load-older-bar";
      bar.innerHTML = `<button class="btn-load-older" id="btnLoadOlder">↑ 加载更早的历史消息</button>`;
      container.prepend(bar);
    }
    const btn = bar.querySelector("button");
    if (btn) {
      btn.disabled = state.loadingOlder || !state.hasMoreOlder;
      btn.textContent = state.loadingOlder
        ? "正在加载更早消息..."
        : state.hasMoreOlder
        ? "↑ 加载更早的历史消息"
        : "已加载全部可获取的历史消息";
    }
  }

  function isFilterActive() {
    return Boolean(
      state.filterMemberKey ||
        state.filterMemberText.trim() ||
        state.filterKeyword.trim() ||
        state.filterTimeStart ||
        state.filterTimeEnd
    );
  }

  function getMemberKey(m) {
    if (m.user_id) return `uid:${m.user_id}`;
    const nick = (m.sender?.nick_name || "").trim();
    return nick ? `name:${nick}` : "";
  }

  function refreshFilterMemberOptions() {
    const counts = new Map();
    for (const m of state.messages) {
      if (m.is_system) continue;
      const key = getMemberKey(m);
      if (!key) continue;
      const nick = (m.sender?.nick_name || `吧友 ${m.user_id}`).trim();
      const prev = counts.get(key);
      if (prev) {
        prev.count += 1;
        if (nick && prev.nick.startsWith("吧友 ")) prev.nick = nick;
      } else {
        counts.set(key, { key, nick, uid: m.user_id || 0, count: 1 });
      }
    }
    const sorted = Array.from(counts.values()).sort((a, b) => b.count - a.count);
    const select = $("selectFilterMember");
    const curVal = state.filterMemberKey;
    select.innerHTML =
      `<option value="">全部成员（共 ${sorted.length} 人）</option>` +
      sorted
        .map(
          (item) =>
            `<option value="${escapeHtml(item.key)}">${escapeHtml(item.nick)} (${item.count}条)</option>`
        )
        .join("");
    if (curVal && sorted.some((x) => x.key === curVal)) {
      select.value = curVal;
    }
  }

  function getFilteredMessages() {
    if (!isFilterActive()) return state.messages;
    const memberKey = state.filterMemberKey;
    const memberTxt = state.filterMemberText.trim().toLowerCase();
    const kw = state.filterKeyword.trim().toLowerCase();
    const tStart = state.filterTimeStart || 0;
    const tEnd = state.filterTimeEnd || 0;

    return state.messages.filter((m) => {
      if (m.is_system) return false;
      if (memberKey && getMemberKey(m) !== memberKey) return false;
      if (memberTxt) {
        const nick = (m.sender?.nick_name || "").toLowerCase();
        const uname = (m.sender?.user_name || "").toLowerCase();
        const uidStr = String(m.user_id || "");
        if (!nick.includes(memberTxt) && !uname.includes(memberTxt) && !uidStr.includes(memberTxt)) {
          return false;
        }
      }
      if (kw) {
        const txt = (m.text || "").toLowerCase();
        const cardTitle = (m.share_card?.title || "").toLowerCase();
        const cardAbs = (m.share_card?.abstract || "").toLowerCase();
        const quoteTxt = (m.quote?.text || "").toLowerCase();
        if (!txt.includes(kw) && !cardTitle.includes(kw) && !cardAbs.includes(kw) && !quoteTxt.includes(kw)) {
          return false;
        }
      }
      if (tStart && (m.create_time || 0) < tStart) return false;
      if (tEnd && (m.create_time || 0) > tEnd) return false;
      return true;
    });
  }

  function updateAdminMemberBar(filteredList) {
    const bar = $("adminMemberActions");
    if (!state.filterMemberKey || !state.filterMemberKey.startsWith("uid:")) {
      bar.classList.add("hidden");
      return;
    }
    const uid = Number(state.filterMemberKey.slice(4));
    if (!uid) {
      bar.classList.add("hidden");
      return;
    }
    const sample = filteredList.find((m) => m.user_id === uid) || state.messages.find((m) => m.user_id === uid);
    const nick = sample?.sender?.nick_name || `吧友 ${uid}`;
    const withdrawableCount = filteredList.filter((m) => m.can_withdraw && !m.is_withdrawn).length;
    $("adminMemberTargetLabel").textContent = `${nick}（当前筛选可撤回 ${withdrawableCount} 条）`;
    $("btnBatchWithdrawMember").disabled = withdrawableCount === 0;
    bar.classList.remove("hidden");
  }

  function updateFilterSummary(matchedCount) {
    const sumEl = $("filterSummary");
    if (!isFilterActive()) {
      sumEl.textContent = `当前频道共已加载 ${state.messages.length} 条历史发言，可按成员、关键词或时间段筛选`;
      return;
    }
    sumEl.textContent = `筛选命中 ${matchedCount} 条发言（当前共已加载 ${state.messages.length} 条历史，点击「加载更早」可继续向前检索）`;
  }

  function scrollToAndHighlightMessage(msgId) {
    const el = $("chatMessages").querySelector(`.msg-row[data-msg-id="${msgId}"]`);
    if (!el) return false;
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.remove("msg-highlight");
    void el.offsetWidth;
    el.classList.add("msg-highlight");
    return true;
  }

  async function jumpToTimePoint(targetTs) {
    if (!state.currentRoom || !targetTs) return;
    const btn = $("btnJumpToTime");
    btn.disabled = true;
    btn.textContent = "定位中...";
    try {
      // 如果目标时间早于当前最早已加载消息，自动向前拉取历史（最多 20 页）
      for (let i = 0; i < 20; i++) {
        if (!state.messages.length || !state.hasMoreOlder) break;
        const earliestTs = state.messages[0].create_time || 0;
        if (earliestTs <= targetTs) break;
        const oldestMsgId = state.messages[0].msg_id;
        const data = await api(
          `/api/rooms/${state.currentRoom.room_id}/messages/older?before_msg_id=${oldestMsgId}&count=60`
        );
        const older = data.messages || [];
        state.hasMoreOlder = Boolean(data.has_more);
        let added = 0;
        for (const m of older) {
          if (!state.msgIdSet.has(m.msg_id)) {
            state.msgIdSet.add(m.msg_id);
            state.messages.push(m);
            added++;
          }
        }
        if (added === 0) {
          state.hasMoreOlder = false;
          break;
        }
        state.messages.sort((a, b) => (a.create_time - b.create_time) || (a.msg_id - b.msg_id));
      }

      renderAllMessages(false);
      const list = getFilteredMessages();
      if (!list.length) {
        showToast("该时间段内暂无消息");
        return;
      }
      // 找最接近 targetTs 的消息
      let best = list[0];
      let bestDiff = Math.abs((best.create_time || 0) - targetTs);
      for (const m of list) {
        const d = Math.abs((m.create_time || 0) - targetTs);
        if (d < bestDiff) {
          best = m;
          bestDiff = d;
        }
      }
      scrollToAndHighlightMessage(best.msg_id);
      showToast(`已定位到 ${formatTime(best.create_time)} 附近的消息`, "success");
    } catch (err) {
      showToast(`跳转失败：${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "跳到该时间";
    }
  }

  function renderAllMessages(forceScroll = false) {
    const container = $("chatMessages");
    const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 120;
    container.innerHTML = "";

    refreshFilterMemberOptions();

    if (!state.messages.length) {
      container.innerHTML = '<div class="empty-hint" style="margin:auto;">暂无历史消息，发送第一条消息吧</div>';
      updateFilterSummary(0);
      return;
    }

    const list = getFilteredMessages();
    updateFilterSummary(list.length);
    updateAdminMemberBar(list);
    ensureLoadOlderBar();

    if (!list.length) {
      const empty = document.createElement("div");
      empty.className = "empty-hint";
      empty.style.margin = "auto";
      empty.textContent = "在当前已加载的历史消息中未找到符合条件的发言，可点击上方「加载更早」继续向前检索";
      container.appendChild(empty);
      return;
    }

    let lastDateKey = "";
    const frag = document.createDocumentFragment();
    for (const m of list) {
      const dk = formatDateKey(m.create_time);
      if (dk && dk !== lastDateKey) {
        lastDateKey = dk;
        const div = document.createElement("div");
        div.className = "date-divider";
        div.dataset.dateKey = dk;
        div.textContent = formatDateLabel(dk);
        frag.appendChild(div);
      }
      frag.appendChild(buildMessageElement(m));
    }
    container.appendChild(frag);

    if (forceScroll || nearBottom) {
      container.scrollTop = container.scrollHeight;
    }
  }

  function appendMessages(msgs, forceScroll = false) {
    const container = $("chatMessages");
    const nearBottom = container.scrollHeight - container.scrollTop - container.clientHeight < 120;

    let added = 0;
    for (const m of msgs) {
      if (state.msgIdSet.has(m.msg_id)) continue;
      state.msgIdSet.add(m.msg_id);
      state.messages.push(m);
      added++;
    }

    if (state.messages.length === 0) {
      container.innerHTML = '<div class="empty-hint" style="margin:auto;">暂无历史消息，发送第一条消息吧</div>';
      return;
    }

    if (added > 0 || forceScroll) {
      state.messages.sort((a, b) => (a.create_time - b.create_time) || (a.msg_id - b.msg_id));
      renderAllMessages(forceScroll || nearBottom);
    }
  }

  async function loadOlderMessages() {
    if (!state.currentRoom || state.loadingOlder || !state.hasMoreOlder || !state.messages.length) return;
    const oldestMsgId = state.messages[0].msg_id;
    state.loadingOlder = true;
    ensureLoadOlderBar();

    const container = $("chatMessages");
    const prevHeight = container.scrollHeight;
    const prevTop = container.scrollTop;

    try {
      const data = await api(
        `/api/rooms/${state.currentRoom.room_id}/messages/older?before_msg_id=${oldestMsgId}&count=60`
      );
      const older = data.messages || [];
      state.hasMoreOlder = Boolean(data.has_more);
      let added = 0;
      for (const m of older) {
        if (!state.msgIdSet.has(m.msg_id)) {
          state.msgIdSet.add(m.msg_id);
          state.messages.push(m);
          added++;
        }
      }
      if (added > 0) {
        state.messages.sort((a, b) => (a.create_time - b.create_time) || (a.msg_id - b.msg_id));
        renderAllMessages(false);
        // 保持滚动位置不跳动
        const newHeight = container.scrollHeight;
        container.scrollTop = prevTop + (newHeight - prevHeight);
        showToast(`已加载 ${added} 条更早的历史消息`);
      } else {
        state.hasMoreOlder = false;
        ensureLoadOlderBar();
        showToast("没有更早的历史消息了");
      }
    } catch (err) {
      showToast(`加载历史消息失败：${err.message}`, "error");
    } finally {
      state.loadingOlder = false;
      ensureLoadOlderBar();
    }
  }

  function markMessageWithdrawn(msgId) {
    const el = $("chatMessages").querySelector(`[data-msg-id="${msgId}"]`);
    if (el) {
      el.className = "msg-system";
      el.innerHTML = "一条消息已被撤回";
    }
  }

  /* ---------- @ 与机器人技能标签 ---------- */
  function addAtTarget(userId, nickName) {
    if (!userId) return;
    if (!state.atTargets.some((t) => t.user_id === userId)) {
      state.atTargets.push({ user_id: userId, nick_name: nickName });
      renderComposerTags();
    }
    $("inputMessage").focus();
  }

  function renderComposerTags() {
    const box = $("composerTags");
    const chips = [];
    for (const t of state.atTargets) {
      chips.push(
        `<span class="tag-chip">@${escapeHtml(t.nick_name)} <button data-remove-at="${t.user_id}">✕</button></span>`
      );
    }
    if (state.robotSkill) {
      chips.push(
        `<span class="tag-chip">🤖 ${escapeHtml(state.robotSkill.botName)} · ${escapeHtml(
          state.robotSkill.skillName
        )} <button data-remove-skill="1">✕</button></span>`
      );
    }
    if (!chips.length) {
      box.style.display = "none";
      box.innerHTML = "";
    } else {
      box.style.display = "flex";
      box.innerHTML = chips.join("");
    }
  }

  /* ---------- 引用回复目标管理 ---------- */
  function setReplyTarget(msgObj) {
    if (!msgObj) return;
    const nick = msgObj.sender?.nick_name || (msgObj.user_id ? `吧友 ${msgObj.user_id}` : "用户");
    const preview =
      (msgObj.text && msgObj.text.trim()) ||
      (msgObj.images && msgObj.images.length ? "[图片]" : "") ||
      (msgObj.share_card ? `[贴子]${msgObj.share_card.title || ""}` : "[消息]");
    state.replyTarget = {
      msg_id: msgObj.msg_id,
      user_name: nick,
      preview: preview.replace(/\s+/g, " ").slice(0, 60),
    };
    $("pendingReplyText").textContent = `回复 ${nick}：${state.replyTarget.preview}`;
    $("pendingReplyBar").classList.remove("hidden");
    $("inputMessage").focus();
  }

  function clearReplyTarget() {
    state.replyTarget = null;
    $("pendingReplyText").textContent = "";
    $("pendingReplyBar").classList.add("hidden");
  }

  /* ---------- 表情收藏夹与图片下载 ---------- */
  function renderFavoriteStickers() {
    const list = state.favoriteStickers || [];
    $("favStickerCount").textContent = String(list.length);
    const grid = $("favStickerGrid");
    if (!list.length) {
      grid.innerHTML = '<div class="empty-hint" style="grid-column:1/-1;">还没有收藏的表情包，在聊天图片上右键即可收藏</div>';
      return;
    }
    grid.innerHTML = list
      .map(
        (s) => `
          <div class="fav-sticker-item" data-send-sticker-url="${escapeHtml(s.url)}" title="点击立即发送到当前吧频">
            <img src="${proxyImg(s.url)}" alt="${escapeHtml(s.name || "收藏表情")}" loading="lazy" />
            <button class="fav-sticker-del" data-del-sticker-id="${escapeHtml(s.id)}" title="取消收藏">✕</button>
          </div>
        `
      )
      .join("");
  }

  async function collectSticker(rawUrl) {
    if (!rawUrl) return;
    try {
      const updated = await api("/api/stickers", {
        method: "POST",
        body: JSON.stringify({ url: rawUrl }),
      });
      state.favoriteStickers = updated || [];
      renderFavoriteStickers();
      showToast("已收藏到表情包！可在「表情 / 收藏」中快捷发送", "success");
    } catch (err) {
      showToast(`收藏失败：${err.message}`, "error");
    }
  }

  function downloadImage(rawUrl) {
    if (!rawUrl) return;
    const dlUrl = `/api/proxy/image?url=${encodeURIComponent(rawUrl)}&download=1`;
    const a = document.createElement("a");
    a.href = dlUrl;
    a.download = "tieba_image";
    document.body.appendChild(a);
    a.click();
    a.remove();
    showToast("正在下载原图...");
  }

  async function sendFavoriteSticker(rawUrl) {
    if (!state.currentRoom || !rawUrl) return;
    $("emojiPickerPopover").classList.add("hidden");
    showToast("正在发送收藏表情...");
    try {
      await api(`/api/rooms/${state.currentRoom.room_id}/send_image_url`, {
        method: "POST",
        body: JSON.stringify({
          fid: state.currentRoom.fid,
          url: rawUrl,
        }),
      });
      showToast("表情发送成功", "success");
    } catch (err) {
      showToast(`发送失败：${err.message}`, "error");
    }
  }

  /* ---------- 图片选择与发送消息 ---------- */
  function setPendingImage(file) {
    if (!file || !file.type.startsWith("image/")) {
      showToast("请选择有效的图片文件", "error");
      return;
    }
    if (file.size > 10 * 1024 * 1024) {
      showToast("图片大小不能超过 10MB", "error");
      return;
    }
    clearPendingImage();
    state.pendingImageFile = file;
    state.pendingImageObjectUrl = URL.createObjectURL(file);
    $("pendingImagePreview").src = state.pendingImageObjectUrl;
    $("pendingImageName").textContent = `${file.name || "剪贴板图片.png"} (${(file.size / 1024).toFixed(0)} KB)`;
    $("pendingImageBar").classList.remove("hidden");
    $("inputMessage").focus();
  }

  function clearPendingImage() {
    if (state.pendingImageObjectUrl) {
      URL.revokeObjectURL(state.pendingImageObjectUrl);
    }
    state.pendingImageFile = null;
    state.pendingImageObjectUrl = "";
    $("pendingImagePreview").src = "";
    $("pendingImageBar").classList.add("hidden");
    $("inputImageFile").value = "";
  }

  async function uploadAndSendImage(file) {
    if (!state.currentRoom) return;
    const formData = new FormData();
    formData.append("fid", String(state.currentRoom.fid || 0));
    formData.append("file", file, file.name || "image.png");
    const resp = await fetch(`/api/rooms/${state.currentRoom.room_id}/send_image`, {
      method: "POST",
      body: formData,
    });
    const json = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (!resp.ok || !json.ok) {
      throw new Error(json.error || `发送图片失败 (${resp.status})`);
    }
    return json.data;
  }

  async function sendMessage() {
    if (!state.currentRoom) return;
    const textarea = $("inputMessage");
    const text = textarea.value.trim();
    const imgFile = state.pendingImageFile;
    if (!text && !imgFile) return;

    const btn = $("btnSendMsg");
    btn.disabled = true;
    btn.textContent = imgFile ? "上传中..." : "发送中...";
    try {
      if (imgFile) {
        await uploadAndSendImage(imgFile);
        clearPendingImage();
        showToast("图片发送成功", "success");
      }

      if (text) {
        const atUserIds = state.atTargets.map((t) => t.user_id);
        let robot = -1;
        if (state.robotSkill) {
          robot = state.robotSkill.skillType;
          if (!atUserIds.includes(state.robotSkill.botUserId)) {
            atUserIds.unshift(state.robotSkill.botUserId);
          }
        }

        await api(`/api/rooms/${state.currentRoom.room_id}/send`, {
          method: "POST",
          body: JSON.stringify({
            fid: state.currentRoom.fid,
            text,
            at_user_ids: atUserIds,
            robot,
            reply_to_msg_id: state.replyTarget ? state.replyTarget.msg_id : 0,
          }),
        });
        textarea.value = "";
        textarea.style.height = "auto";
        state.atTargets = [];
        state.robotSkill = null;
        clearReplyTarget();
        renderComposerTags();
      }
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "发送";
      textarea.focus();
    }
  }

  /* ---------- 频道禁言列表 & 贴吧10天循环封禁列表 ---------- */
  async function loadLoopBlocks() {
    if (!state.currentRoom || !state.currentRoom.fid) return;
    try {
      const items = await api(`/api/forums/${state.currentRoom.fid}/loop_blocks`);
      if (!items || !items.length) {
        $("drawerLoopBlocksList").innerHTML = '<div class="empty-hint">当前无贴吧10天循环封禁任务</div>';
        return;
      }
      $("drawerLoopBlocksList").innerHTML = items
        .map((it) => {
          const nextStr = it.next_block_time ? formatTime(it.next_block_time) : "-";
          const errHtml = it.last_error
            ? `<div class="block-time" style="color:var(--danger);">上次失败：${escapeHtml(it.last_error)}</div>`
            : "";
          return `
            <div class="block-item">
              <div style="min-width:0;flex:1;">
                <div>${escapeHtml(it.nick_name || `UID ${it.user_id}`)} <span class="badge">已封 ${it.run_count || 1} 次</span></div>
                <div class="block-time">下次自动续封：${escapeHtml(nextStr)}</div>
                ${errHtml}
              </div>
              <div style="display:flex;gap:4px;flex-shrink:0;">
                <button class="btn-ghost btn-xs" data-run-loop-id="${escapeHtml(it.id)}" title="立即执行一次10天贴吧封禁">续封</button>
                <button class="btn-danger btn-xs" data-del-loop-id="${escapeHtml(it.id)}" title="停止循环封禁">停止</button>
              </div>
            </div>
          `;
        })
        .join("");
    } catch (err) {
      $("drawerLoopBlocksList").innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadBlocks() {
    if (!state.currentRoom) return;
    $("drawerBlocksList").innerHTML = '<div class="empty-hint">加载中...</div>';
    try {
      const data = await api(`/api/rooms/${state.currentRoom.room_id}/blocks`);
      const items = data.items || [];
      if (!items.length) {
        $("drawerBlocksList").innerHTML = '<div class="empty-hint">当前无禁言用户</div>';
        return;
      }
      $("drawerBlocksList").innerHTML = items
        .map(
          (b) => `
            <div class="block-item">
              <div>
                <div>${escapeHtml(b.nick_name)}</div>
                <div class="block-time">解禁：${escapeHtml(b.approx_end_dt)}</div>
              </div>
              <button class="btn-ghost btn-xs" data-unblock-portrait="${escapeHtml(b.portrait)}">解禁</button>
            </div>
          `
        )
        .join("");
    } catch (err) {
      $("drawerBlocksList").innerHTML = `<div class="empty-hint">${escapeHtml(err.message)}</div>`;
    }
  }

  /* ---------- 事件绑定 ---------- */
  function bindEvents() {
    // 主题切换
    $("btnTheme").addEventListener("click", async () => {
      const next = state.theme === "dark" ? "light" : "dark";
      applyTheme(next);
      try {
        await api("/api/settings", { method: "POST", body: JSON.stringify({ theme: next }) });
      } catch {}
    });

    // 关闭模态框
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });

    // 切换登录方式 Tab
    const switchLoginTab = (tab) => {
      $("loginError").classList.add("hidden");
      const isBaidu = tab === "baidu";
      $("tabBaiduLogin").classList.toggle("active", isBaidu);
      $("tabCookieLogin").classList.toggle("active", !isBaidu);
      $("panelBaiduLogin").classList.toggle("hidden", !isBaidu);
      $("panelCookieLogin").classList.toggle("hidden", isBaidu);
      $("btnDoLogin").classList.toggle("hidden", isBaidu);
    };
    $("tabBaiduLogin").addEventListener("click", () => switchLoginTab("baidu"));
    $("tabCookieLogin").addEventListener("click", () => switchLoginTab("cookie"));

    // 打开登录
    const openLogin = () => {
      $("loginError").classList.add("hidden");
      $("baiduLoginWaiting").classList.add("hidden");
      $("btnOpenBaiduLogin").disabled = false;
      $("btnOpenBaiduLogin").textContent = "打开百度账号登录窗口";
      switchLoginTab(state.supportsNativeLogin ? "baidu" : "cookie");
      openModal("modalLogin");
    };
    $("userCard").addEventListener("click", openLogin);
    $("btnAuthAction").addEventListener("click", openLogin);
    $("btnWelcomeLogin").addEventListener("click", openLogin);

    // 触发内置百度账号一键登录窗口
    $("btnOpenBaiduLogin").addEventListener("click", async () => {
      $("loginError").classList.add("hidden");
      $("btnOpenBaiduLogin").disabled = true;
      $("btnOpenBaiduLogin").textContent = "已打开百度登录窗口...";
      $("baiduLoginWaiting").classList.remove("hidden");
      try {
        await api("/api/auth/baidu_login", {
          method: "POST",
          body: JSON.stringify({
            remember: $("chkRememberBaidu").checked,
            clear_cookies: $("chkClearCookies").checked,
          }),
        });
      } catch (err) {
        $("btnOpenBaiduLogin").disabled = false;
        $("btnOpenBaiduLogin").textContent = "打开百度账号登录窗口";
        $("baiduLoginWaiting").classList.add("hidden");
        $("loginError").textContent = err.message;
        $("loginError").classList.remove("hidden");
      }
    });

    // 执行登录
    $("btnDoLogin").addEventListener("click", async () => {
      const bduss = $("inputBduss").value.trim();
      const stoken = $("inputStoken").value.trim();
      const remember = $("chkRemember").checked;
      $("loginError").classList.add("hidden");
      $("btnDoLogin").disabled = true;
      $("btnDoLogin").textContent = "登录中...";
      try {
        await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ bduss, stoken, remember }),
        });
        closeModal("modalLogin");
        $("inputBduss").value = "";
        $("inputStoken").value = "";
        showToast("登录成功！", "success");
        await loadInitialStatus();
      } catch (err) {
        $("loginError").textContent = err.message;
        $("loginError").classList.remove("hidden");
      } finally {
        $("btnDoLogin").disabled = false;
        $("btnDoLogin").textContent = "登录并连接";
      }
    });

    // 设置弹窗
    $("btnSettings").addEventListener("click", () => openModal("modalSettings"));
    $("btnSaveSettings").addEventListener("click", async () => {
      try {
        await api("/api/settings", {
          method: "POST",
          body: JSON.stringify({
            auto_poll: $("chkAutoPoll").checked,
            poll_interval: parseFloat($("inputPollInterval").value) || 3.5,
          }),
        });
        closeModal("modalSettings");
        showToast("设置已保存", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // 退出登录
    $("btnLogout").addEventListener("click", async () => {
      try {
        await api("/api/auth/logout", { method: "POST", body: JSON.stringify({ clear_saved: true }) });
        closeModal("modalSettings");
        state.currentRoom = null;
        state.currentForum = null;
        state.followForums = [];
        $("chatComposer").style.display = "none";
        showToast("已退出登录");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // 直达贴吧
    const jumpForum = async () => {
      const fname = $("inputJumpForum").value.trim();
      if (!fname) return;
      if (!state.loggedIn) {
        openModal("modalLogin");
        return;
      }
      try {
        const forum = await api(`/api/forums/search?fname=${encodeURIComponent(fname)}`);
        $("inputJumpForum").value = "";
        await selectForum(forum.fid, forum.fname);
      } catch (err) {
        showToast(err.message, "error");
      }
    };
    $("btnJumpForum").addEventListener("click", jumpForum);
    $("inputJumpForum").addEventListener("keydown", (e) => {
      if (e.key === "Enter") jumpForum();
    });

    // 过滤与刷新关注贴吧
    $("inputFilterForums").addEventListener("input", renderFollowForums);
    $("btnRefreshForums").addEventListener("click", () => {
      if (state.loggedIn) loadFollowForums();
    });

    // 点击贴吧列表（关注/收藏）
    const onForumClick = (e) => {
      const item = e.target.closest(".nav-item");
      if (!item || !item.dataset.fid) return;
      selectForum(Number(item.dataset.fid), item.dataset.fname);
    };
    $("listFollowForums").addEventListener("click", onForumClick);
    $("listPinnedForums").addEventListener("click", onForumClick);

    // 点击最近访问吧频
    $("listRecentRooms").addEventListener("click", (e) => {
      const item = e.target.closest(".nav-item");
      if (!item || !item.dataset.recentRoom) return;
      enterRoom(Number(item.dataset.recentRoom), Number(item.dataset.recentFid || 0));
    });

    // 收藏/刷新当前贴吧
    $("btnPinForum").addEventListener("click", async () => {
      if (!state.currentForum) return;
      const { fid, fname } = state.currentForum;
      const isPinned = state.pinnedForums.some((f) => f.fid === fid);
      try {
        if (isPinned) {
          state.pinnedForums = await api(`/api/forums/pin/${fid}`, { method: "DELETE" });
          showToast(`已取消收藏「${fname}吧」`);
        } else {
          state.pinnedForums = await api("/api/forums/pin", {
            method: "POST",
            body: JSON.stringify({ fid, fname }),
          });
          showToast(`已收藏「${fname}吧」`, "success");
        }
        renderPinnedForums();
        updatePinButton();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("btnRefreshRooms").addEventListener("click", () => {
      if (state.currentForum) selectForum(state.currentForum.fid, state.currentForum.fname);
    });
    $("btnCollapseRooms").addEventListener("click", () => {
      setRoomsSidebarOpen(false);
    });

    // 置顶公告横幅交互
    $("pinnedAnnounceText").addEventListener("click", () => {
      $("pinnedAnnounceText").classList.toggle("expanded");
    });
    $("btnOpenAllAnnounces").addEventListener("click", () => {
      $("infoDrawer").classList.remove("collapsed");
    });
    $("btnHidePinnedAnnounce").addEventListener("click", () => {
      $("pinnedAnnounceBar").classList.add("hidden");
    });

    // 点击管理员列表项筛选该管理员发言
    $("drawerAdminsList").addEventListener("click", (e) => {
      const item = e.target.closest(".admin-item");
      if (!item || !state.currentRoom) return;
      const uid = Number(item.dataset.adminUid || 0);
      const name = item.dataset.adminName || "";
      state.filterOpen = true;
      state.filterMemberKey = uid ? `uid:${uid}` : name ? `name:${name}` : "";
      state.filterMemberText = "";
      $("inputFilterMemberText").value = "";
      $("msgFilterBar").classList.remove("hidden");
      $("btnToggleFilter").classList.add("active-toggle");
      refreshFilterMemberOptions();
      $("selectFilterMember").value = state.filterMemberKey;
      renderAllMessages(true);
      showToast(`正在筛选管理员「${name || uid}」的历史发言`);
    });

    // 点击进入吧频
    $("listRooms").addEventListener("click", (e) => {
      const item = e.target.closest(".room-item");
      if (!item) return;
      enterRoom(Number(item.dataset.roomId), Number(item.dataset.fid || 0));
    });

    // 聊天区工具栏
    $("btnToggleFilter").addEventListener("click", () => {
      state.filterOpen = !state.filterOpen;
      $("msgFilterBar").classList.toggle("hidden", !state.filterOpen);
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      if (state.filterOpen) {
        refreshFilterMemberOptions();
        $("inputFilterMemberText").focus();
      }
    });

    $("selectFilterMember").addEventListener("change", (e) => {
      state.filterMemberKey = e.target.value || "";
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      renderAllMessages(true);
    });

    $("inputFilterMemberText").addEventListener("input", (e) => {
      state.filterMemberText = e.target.value;
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      renderAllMessages(true);
    });

    $("inputFilterKeyword").addEventListener("input", (e) => {
      state.filterKeyword = e.target.value;
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      renderAllMessages(true);
    });

    $("btnFilterLoadMore").addEventListener("click", () => {
      loadOlderMessages();
    });

    $("btnClearFilter").addEventListener("click", () => {
      state.filterMemberKey = "";
      state.filterMemberText = "";
      state.filterKeyword = "";
      state.filterTimeStart = 0;
      state.filterTimeEnd = 0;
      $("selectFilterMember").value = "";
      $("inputFilterMemberText").value = "";
      $("inputFilterKeyword").value = "";
      $("inputTimeStart").value = "";
      $("inputTimeEnd").value = "";
      $("adminMemberActions").classList.add("hidden");
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen);
      renderAllMessages(true);
    });

    // 时间段筛选与跳转
    const parseDateTimeInput = (val) => {
      if (!val) return 0;
      const ms = Date.parse(val);
      return Number.isFinite(ms) ? Math.floor(ms / 1000) : 0;
    };
    $("inputTimeStart").addEventListener("change", (e) => {
      state.filterTimeStart = parseDateTimeInput(e.target.value);
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      renderAllMessages(false);
    });
    $("inputTimeEnd").addEventListener("change", (e) => {
      state.filterTimeEnd = parseDateTimeInput(e.target.value);
      $("btnToggleFilter").classList.toggle("active-toggle", state.filterOpen || isFilterActive());
      renderAllMessages(false);
    });
    $("btnJumpToTime").addEventListener("click", () => {
      const ts = parseDateTimeInput($("inputTimeStart").value);
      if (!ts) {
        showToast("请先选择「开始时间」再点击跳转");
        return;
      }
      jumpToTimePoint(ts);
    });

    // 管理员快捷批量撤回 & 快捷封禁（1天 / 长期30天）
    $("btnBatchWithdrawMember").addEventListener("click", () => {
      if (!state.currentRoom || !state.filterMemberKey.startsWith("uid:")) return;
      const list = getFilteredMessages().filter((m) => m.can_withdraw && !m.is_withdrawn);
      if (!list.length) {
        showToast("当前筛选结果中没有可撤回的消息");
        return;
      }
      const nick = list[0]?.sender?.nick_name || state.filterMemberKey;
      state.pendingWithdraw = {
        mode: "batch",
        msgIds: list.map((m) => m.msg_id),
        label: nick,
      };
      $("withdrawModalTitle").textContent = "确认批量撤回消息";
      $("withdrawConfirmText").textContent = `确定要批量撤回「${nick}」的 ${list.length} 条发言吗？撤回后无法恢复。`;
      $("withdrawPreviewBox").textContent = list
        .slice(0, 5)
        .map((m) => `• [${formatTime(m.create_time)}] ${m.text || "[图片/富媒体]"}`)
        .join("\n") + (list.length > 5 ? `\n... 等共 ${list.length} 条` : "");
      $("withdrawPreviewBox").classList.remove("hidden");
      openModal("modalConfirmWithdraw");
    });

    const switchPunishTab = (mode) => {
      state.punishMode = mode === "forum" ? "forum" : "channel";
      const isForum = state.punishMode === "forum";
      $("tabPunishChannel").classList.toggle("active", !isForum);
      $("tabPunishForum").classList.toggle("active", isForum);
      $("panelPunishChannel").classList.toggle("hidden", isForum);
      $("panelPunishForum").classList.toggle("hidden", !isForum);
      $("btnConfirmBlock").textContent = isForum ? "确认贴吧封禁" : "确认频道禁言";
      $("loopBlockHint").classList.toggle("hidden", $("selectForumBlockMode").value !== "loop10");
    };
    $("tabPunishChannel").addEventListener("click", () => switchPunishTab("channel"));
    $("tabPunishForum").addEventListener("click", () => switchPunishTab("forum"));
    $("selectForumBlockMode").addEventListener("change", (e) => {
      $("loopBlockHint").classList.toggle("hidden", e.target.value !== "loop10");
    });

    const openPunishModal = (uid, nick, mode = "channel", presetVal = "") => {
      state.pendingBlockUser = { user_id: uid, nick_name: nick };
      $("blockTargetName").textContent = nick;
      $("inputForumBlockReason").value = "";
      if (mode === "forum") {
        $("selectForumBlockMode").value = presetVal || "1";
        switchPunishTab("forum");
      } else {
        $("selectBlockDuration").value = presetVal || "1d";
        switchPunishTab("channel");
      }
      openModal("modalBlock");
    };

    const getFilteredUidAndNick = () => {
      if (!state.currentRoom || !state.filterMemberKey.startsWith("uid:")) return null;
      const uid = Number(state.filterMemberKey.slice(4));
      const sample = state.messages.find((m) => m.user_id === uid);
      return { uid, nick: sample?.sender?.nick_name || `吧友 ${uid}` };
    };
    $("btnQuickChannelMute").addEventListener("click", () => {
      const t = getFilteredUidAndNick();
      if (t) openPunishModal(t.uid, t.nick, "channel", "1d");
    });
    $("btnQuickForumBan1d").addEventListener("click", () => {
      const t = getFilteredUidAndNick();
      if (t) openPunishModal(t.uid, t.nick, "forum", "1");
    });
    $("btnQuickForumBanLoop").addEventListener("click", () => {
      const t = getFilteredUidAndNick();
      if (t) openPunishModal(t.uid, t.nick, "forum", "loop10");
    });

    $("btnRefreshMsgs").addEventListener("click", async () => {
      if (!state.currentRoom) return;
      try {
        const msgs = await api(`/api/rooms/${state.currentRoom.room_id}/messages`);
        appendMessages(msgs || []);
        showToast("已刷新消息");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("btnToggleDrawer").addEventListener("click", () => {
      $("infoDrawer").classList.toggle("collapsed");
    });
    $("btnCloseDrawer").addEventListener("click", () => {
      $("infoDrawer").classList.add("collapsed");
    });

    // 消息区委托点击（加载更早历史、打开分享链接、@、图片预览、贴表情、撤回、禁言）
    $("chatMessages").addEventListener("click", async (e) => {
      if (e.target.closest("#btnLoadOlder")) {
        loadOlderMessages();
        return;
      }

      const openCard = e.target.closest("[data-open-url]");
      if (openCard) {
        const url = openCard.dataset.openUrl;
        if (url) {
          try {
            await api("/api/open_url", { method: "POST", body: JSON.stringify({ url }) });
          } catch {
            window.open(url, "_blank");
          }
        }
        return;
      }

      const quoteEl = e.target.closest("[data-jump-msg-id]");
      if (quoteEl) {
        const targetMid = Number(quoteEl.dataset.jumpMsgId || 0);
        if (targetMid && !scrollToAndHighlightMessage(targetMid)) {
          showToast("被引用的原消息不在当前已加载范围内，可点击顶部「加载更早」");
        }
        return;
      }

      const img = e.target.closest("[data-lightbox-src]");
      if (img) {
        state.lightboxRawUrl = img.dataset.rawImg || "";
        $("lightboxImg").src = img.dataset.lightboxSrc;
        $("imageLightbox").classList.remove("hidden");
        return;
      }

      const atEl = e.target.closest("[data-at-uid]");
      if (atEl) {
        addAtTarget(Number(atEl.dataset.atUid), atEl.dataset.atName);
        return;
      }

      const btn = e.target.closest("[data-action]");
      if (!btn || !state.currentRoom) return;
      const action = btn.dataset.action;
      if (action === "reply") {
        const mid = Number(btn.dataset.msgId);
        const msgObj = state.messages.find((m) => m.msg_id === mid);
        if (msgObj) setReplyTarget(msgObj);
      } else if (action === "at") {
        addAtTarget(Number(btn.dataset.uid), btn.dataset.name);
      } else if (action === "filter-user") {
        const uid = Number(btn.dataset.uid || 0);
        const name = btn.dataset.name || "";
        state.filterOpen = true;
        state.filterMemberKey = uid ? `uid:${uid}` : name ? `name:${name}` : "";
        state.filterMemberText = "";
        $("inputFilterMemberText").value = "";
        $("msgFilterBar").classList.remove("hidden");
        $("btnToggleFilter").classList.add("active-toggle");
        refreshFilterMemberOptions();
        $("selectFilterMember").value = state.filterMemberKey;
        renderAllMessages(true);
        showToast(`正在筛选「${name || uid}」的历史发言`);
      } else if (action === "withdraw") {
        const mid = Number(btn.dataset.msgId);
        const msgObj = state.messages.find((m) => m.msg_id === mid);
        const senderName = msgObj?.sender?.nick_name || "该用户";
        const previewText = msgObj?.text || (msgObj?.images?.length ? "[图片消息]" : "[富媒体消息]");
        state.pendingWithdraw = { mode: "single", msgIds: [mid], label: senderName };
        $("withdrawModalTitle").textContent = "确认撤回消息";
        $("withdrawConfirmText").textContent = `确定要撤回「${senderName}」的这条消息吗？撤回后无法恢复。`;
        $("withdrawPreviewBox").textContent = previewText.slice(0, 120);
        $("withdrawPreviewBox").classList.remove("hidden");
        openModal("modalConfirmWithdraw");
      } else if (action === "block") {
        openPunishModal(Number(btn.dataset.uid), btn.dataset.name, "channel", "1d");
      } else if (action === "raw") {
        try {
          const data = await api(`/api/rooms/${state.currentRoom.room_id}/messages/${btn.dataset.msgId}/raw`);
          $("rawMsgContent").textContent = JSON.stringify(data, null, 2);
          openModal("modalRawMsg");
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });

    $("btnCopyRawMsg").addEventListener("click", async () => {
      const txt = $("rawMsgContent").textContent || "";
      try {
        await navigator.clipboard.writeText(txt);
        showToast("已复制到剪贴板", "success");
      } catch {
        showToast("复制失败，请手动选中复制", "error");
      }
    });

    // 确认撤回（单条 / 批量）
    $("btnConfirmWithdraw").addEventListener("click", async () => {
      if (!state.currentRoom || !state.pendingWithdraw) return;
      const pw = state.pendingWithdraw;
      const btn = $("btnConfirmWithdraw");
      btn.disabled = true;
      btn.textContent = pw.mode === "batch" ? "批量撤回中..." : "撤回中...";
      try {
        if (pw.mode === "single") {
          await api(`/api/rooms/${state.currentRoom.room_id}/withdraw`, {
            method: "POST",
            body: JSON.stringify({ fid: state.currentRoom.fid, msg_id: pw.msgIds[0] }),
          });
          showToast("消息已撤回", "success");
        } else {
          const res = await api(`/api/rooms/${state.currentRoom.room_id}/withdraw_batch`, {
            method: "POST",
            body: JSON.stringify({ fid: state.currentRoom.fid, msg_ids: pw.msgIds }),
          });
          showToast(
            `批量撤回完成：成功 ${res.success} 条` + (res.failed ? `，失败 ${res.failed} 条` : ""),
            res.failed ? "info" : "success"
          );
        }
        closeModal("modalConfirmWithdraw");
        state.pendingWithdraw = null;
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "确认撤回";
      }
    });

    // 确认频道禁言 / 贴吧封禁 / 贴吧10天循环封禁
    $("btnConfirmBlock").addEventListener("click", async () => {
      if (!state.currentRoom || !state.pendingBlockUser) return;
      const target = state.pendingBlockUser;
      const btn = $("btnConfirmBlock");
      btn.disabled = true;
      try {
        if (state.punishMode === "channel") {
          await api(`/api/rooms/${state.currentRoom.room_id}/block`, {
            method: "POST",
            body: JSON.stringify({
              fid: state.currentRoom.fid,
              user_id: target.user_id,
              duration: $("selectBlockDuration").value,
            }),
          });
          closeModal("modalBlock");
          showToast(`已在当前吧频禁言 ${target.nick_name}`, "success");
        } else {
          const modeVal = $("selectForumBlockMode").value;
          const reason = $("inputForumBlockReason").value.trim();
          if (modeVal === "loop10") {
            await api(`/api/forums/${state.currentRoom.fid}/loop_blocks`, {
              method: "POST",
              body: JSON.stringify({
                user_id: target.user_id,
                nick_name: target.nick_name,
                fname: state.currentRoom.fname || "",
                reason,
              }),
            });
            closeModal("modalBlock");
            showToast(`已对 ${target.nick_name} 执行贴吧10天封禁并开启循环自动续封`, "success");
            loadLoopBlocks();
          } else {
            await api(`/api/forums/${state.currentRoom.fid}/block`, {
              method: "POST",
              body: JSON.stringify({
                user_id: target.user_id,
                day: Number(modeVal) || 1,
                reason,
              }),
            });
            closeModal("modalBlock");
            showToast(`已对 ${target.nick_name} 执行贴吧封禁 ${modeVal} 天`, "success");
          }
        }
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });

    // 标签移除
    $("composerTags").addEventListener("click", (e) => {
      const rmAt = e.target.closest("[data-remove-at]");
      if (rmAt) {
        const uid = Number(rmAt.dataset.removeAt);
        state.atTargets = state.atTargets.filter((t) => t.user_id !== uid);
        renderComposerTags();
        return;
      }
      if (e.target.closest("[data-remove-skill]")) {
        state.robotSkill = null;
        renderComposerTags();
      }
    });

    // 机器人技能点击
    $("drawerRobotsList").addEventListener("click", (e) => {
      const chip = e.target.closest(".skill-chip");
      if (!chip) return;
      state.robotSkill = {
        botUserId: Number(chip.dataset.botUid),
        botName: chip.dataset.botName,
        skillType: Number(chip.dataset.skillType),
        skillName: chip.dataset.skillName,
      };
      renderComposerTags();
      $("inputMessage").focus();
      showToast(`已选择机器人技能：${chip.dataset.skillName}`);
    });

    // 贴吧 10 天循环封禁管理
    $("btnLoadLoopBlocks").addEventListener("click", loadLoopBlocks);
    $("drawerLoopBlocksList").addEventListener("click", async (e) => {
      if (!state.currentRoom) return;
      const runBtn = e.target.closest("[data-run-loop-id]");
      if (runBtn) {
        try {
          await api(`/api/forums/${state.currentRoom.fid}/loop_blocks/${encodeURIComponent(runBtn.dataset.runLoopId)}/run`, {
            method: "POST",
          });
          showToast("已手动续封 10 天", "success");
          loadLoopBlocks();
        } catch (err) {
          showToast(err.message, "error");
        }
        return;
      }
      const delBtn = e.target.closest("[data-del-loop-id]");
      if (delBtn) {
        try {
          await api(`/api/forums/loop_blocks/${encodeURIComponent(delBtn.dataset.delLoopId)}`, {
            method: "DELETE",
          });
          showToast("已停止该用户的循环封禁");
          loadLoopBlocks();
        } catch (err) {
          showToast(err.message, "error");
        }
      }
    });

    // 禁言列表刷新与解禁
    $("btnLoadBlocks").addEventListener("click", loadBlocks);
    $("drawerBlocksList").addEventListener("click", async (e) => {
      const btn = e.target.closest("[data-unblock-portrait]");
      if (!btn || !state.currentRoom) return;
      try {
        await api(`/api/rooms/${state.currentRoom.room_id}/unblock`, {
          method: "POST",
          body: JSON.stringify({
            fid: state.currentRoom.fid,
            portrait: btn.dataset.unblockPortrait,
          }),
        });
        showToast("已解除禁言", "success");
        loadBlocks();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    // 输入框自动增高 & Enter 发送
    const inputMsg = $("inputMessage");
    inputMsg.addEventListener("input", () => {
      inputMsg.style.height = "auto";
      inputMsg.style.height = Math.min(inputMsg.scrollHeight, 120) + "px";
    });
    inputMsg.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
      }
    });
    $("btnSendMsg").addEventListener("click", sendMessage);

    // 贴吧手机端同款高清表情面板初始化与交互
    $("emojiPickerGrid").innerHTML = TIEBA_EMOJIS.map(
      (e) =>
        `<button class="emoji-cell" data-insert-emoji="${escapeHtml(e.code)}" title="${escapeHtml(e.code)}">
          <img class="emoji-cell-img" src="${tiebaFaceUrl(e)}" ${tiebaFaceFallbackAttr(e)} alt="${escapeHtml(e.label)}" loading="lazy" />
          <span class="emoji-cell-label">${e.label}</span>
        </button>`
    ).join("");

    // 选图 / 粘贴截图 / 拖拽图片发送
    $("btnPickImage").addEventListener("click", () => {
      if (!state.currentRoom) return;
      $("inputImageFile").click();
    });
    $("inputImageFile").addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) setPendingImage(file);
    });
    $("btnClearPendingImage").addEventListener("click", clearPendingImage);
    $("btnClearPendingReply").addEventListener("click", clearReplyTarget);

    inputMsg.addEventListener("paste", (e) => {
      const items = e.clipboardData?.items;
      if (!items) return;
      for (const item of items) {
        if (item.type.startsWith("image/")) {
          const file = item.getAsFile();
          if (file) {
            e.preventDefault();
            setPendingImage(file);
            break;
          }
        }
      }
    });

    const chatMain = document.querySelector(".chat-main");
    chatMain.addEventListener("dragover", (e) => {
      if (!state.currentRoom) return;
      e.preventDefault();
      chatMain.classList.add("drag-over");
    });
    chatMain.addEventListener("dragleave", () => {
      chatMain.classList.remove("drag-over");
    });
    chatMain.addEventListener("drop", (e) => {
      chatMain.classList.remove("drag-over");
      if (!state.currentRoom) return;
      e.preventDefault();
      const file = e.dataTransfer?.files?.[0];
      if (file && file.type.startsWith("image/")) {
        setPendingImage(file);
      }
    });

    $("btnEmojiPicker").addEventListener("click", (e) => {
      e.stopPropagation();
      $("emojiPickerPopover").classList.toggle("hidden");
    });

    $("emojiPickerGrid").addEventListener("click", (e) => {
      const cell = e.target.closest("[data-insert-emoji]");
      if (!cell) return;
      const code = cell.dataset.insertEmoji;
      const ta = $("inputMessage");
      const start = ta.selectionStart ?? ta.value.length;
      const end = ta.selectionEnd ?? ta.value.length;
      ta.value = ta.value.slice(0, start) + code + ta.value.slice(end);
      ta.focus();
      ta.selectionStart = ta.selectionEnd = start + code.length;
      ta.dispatchEvent(new Event("input"));
      $("emojiPickerPopover").classList.add("hidden");
    });

    // 聊天图片右键菜单（收藏 / 下载 / 放大）
    $("chatMessages").addEventListener("contextmenu", (e) => {
      const img = e.target.closest("[data-raw-img]");
      if (!img) return;
      e.preventDefault();
      state.contextImgUrl = img.dataset.rawImg || "";
      const menu = $("imgContextMenu");
      menu.classList.remove("hidden");
      const left = Math.min(window.innerWidth - menu.offsetWidth - 10, e.clientX);
      const top = Math.min(window.innerHeight - menu.offsetHeight - 10, e.clientY);
      menu.style.left = `${Math.max(8, left)}px`;
      menu.style.top = `${Math.max(8, top)}px`;
    });

    $("ctxCollectImg").addEventListener("click", () => {
      $("imgContextMenu").classList.add("hidden");
      collectSticker(state.contextImgUrl);
    });
    $("ctxDownloadImg").addEventListener("click", () => {
      $("imgContextMenu").classList.add("hidden");
      downloadImage(state.contextImgUrl);
    });

    // 表情面板双标签切换（贴吧表情 / 表情收藏）
    const switchEmojiTab = (tab) => {
      const isFav = tab === "favorites";
      $("tabTiebaEmojis").classList.toggle("active", !isFav);
      $("tabFavoriteStickers").classList.toggle("active", isFav);
      $("panelTiebaEmojis").classList.toggle("hidden", isFav);
      $("panelFavoriteStickers").classList.toggle("hidden", !isFav);
    };
    $("tabTiebaEmojis").addEventListener("click", () => switchEmojiTab("tieba"));
    $("tabFavoriteStickers").addEventListener("click", () => switchEmojiTab("favorites"));

    $("favStickerGrid").addEventListener("click", async (e) => {
      const delBtn = e.target.closest("[data-del-sticker-id]");
      if (delBtn) {
        e.stopPropagation();
        try {
          const updated = await api(`/api/stickers/${encodeURIComponent(delBtn.dataset.delStickerId)}`, {
            method: "DELETE",
          });
          state.favoriteStickers = updated || [];
          renderFavoriteStickers();
          showToast("已取消收藏");
        } catch (err) {
          showToast(err.message, "error");
        }
        return;
      }
      const item = e.target.closest("[data-send-sticker-url]");
      if (item) {
        sendFavoriteSticker(item.dataset.sendStickerUrl);
      }
    });

    // 点击空白处关闭表情浮层与右键菜单
    document.addEventListener("click", (e) => {
      if (!e.target.closest("#emojiPickerPopover") && !e.target.closest("#btnEmojiPicker")) {
        $("emojiPickerPopover").classList.add("hidden");
      }
      if (!e.target.closest("#imgContextMenu")) {
        $("imgContextMenu").classList.add("hidden");
      }
    });

    // 灯箱关闭与快捷收藏/下载
    $("imageLightbox").addEventListener("click", (e) => {
      if (e.target === $("imageLightbox") || e.target === $("lightboxImg")) {
        $("imageLightbox").classList.add("hidden");
      }
    });
    $("btnLightboxCollect").addEventListener("click", () => {
      collectSticker(state.lightboxRawUrl);
    });
    $("btnLightboxDownload").addEventListener("click", () => {
      downloadImage(state.lightboxRawUrl);
    });
  }

  /* ---------- 启动 ---------- */
  bindEvents();
  connectWS();
  loadInitialStatus();
})();
