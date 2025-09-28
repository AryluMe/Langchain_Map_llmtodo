(function () {
  const backendBase = (() => {
    const params = new URLSearchParams(window.location.search);
    const fromParam = params.get("backend");
    if (fromParam) {
      return fromParam.replace(/\/$/, "");
    }
    const meta = document.querySelector('meta[name="backend-base"]');
    if (meta && meta.content) {
      return meta.content.replace(/\/$/, "");
    }
    if (window.location.origin && window.location.origin.startsWith("http")) {
      return window.location.origin.replace(/\/$/, "");
    }
    return "http://localhost:5000";
  })();

  let storageKey = "wuhan-saved-places-v2";
  const legacyStorageKeys = ["wuhan-saved-places"];
  function generateSessionId() {
    const cryptoObj = window.crypto || window.msCrypto || null;
    if (cryptoObj && typeof cryptoObj.randomUUID === "function") {
      return cryptoObj.randomUUID();
    }
    if (cryptoObj && typeof cryptoObj.getRandomValues === "function") {
      const bytes = new Uint8Array(16);
      cryptoObj.getRandomValues(bytes);
      bytes[6] = (bytes[6] & 0x0f) | 0x40;
      bytes[8] = (bytes[8] & 0x3f) | 0x80;
      const toHex = (value) => value.toString(16).padStart(2, "0");
      return [
        Array.from(bytes.slice(0, 4), toHex).join(""),
        Array.from(bytes.slice(4, 6), toHex).join(""),
        Array.from(bytes.slice(6, 8), toHex).join(""),
        Array.from(bytes.slice(8, 10), toHex).join(""),
        Array.from(bytes.slice(10), toHex).join(""),
      ].join("-");
    }
    const template = "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx";
    return template.replace(/[xy]/g, (char) => {
      const rand = Math.random() * 16 | 0;
      const value = char === "x" ? rand : (rand & 0x3) | 0x8;
      return value.toString(16);
    });
  }

  const sessionId = (() => {
    const key = "wuhan-transit-session";
    let sid = window.localStorage.getItem(key);
    if (!sid) {
      sid = generateSessionId();
      window.localStorage.setItem(key, sid);
    }
    return sid;
  })();

  let config = {};
  let latestData = null;
  let mapInstance = null;
  let geocoder = null;
  let animatedMarker = null;
  let aiTimers = [];
  let toastTimer = null;
  let activeRouteId = null;

  const mapLayers = {
    markers: new Map(),
    polylines: [],
  };

  let mapScriptPromise = null;

  const statusChip = document.getElementById("status-chip");
  const statusDetail = document.getElementById("status-detail");
  const aiStream = document.getElementById("ai-stream");
  const aiSource = document.getElementById("ai-source");

  function apiUrl(path) {
    if (!path.startsWith("/")) {
      return path;
    }
    return `${backendBase}${path}`;
  }

  function updateStatus(message, tone = "idle") {
    if (!statusChip) return;
    statusChip.textContent = message;
    statusChip.className = `status-chip status-${tone}`;
  }

  function setStatusDetail(text) {
    if (!statusDetail) return;
    statusDetail.textContent = text || "";
  }

  function showToast(message, isError = false) {
    const toast = document.getElementById("toast");
    const mapToast = document.getElementById("map-toast");
    if (toast) {
      toast.textContent = message;
      toast.className = `toast show${isError ? " toast-error" : ""}`;
      clearTimeout(toastTimer);
      toastTimer = window.setTimeout(() => {
        toast.classList.remove("show");
      }, 3200);
    }
    if (mapToast) {
      mapToast.textContent = message;
      mapToast.classList.add("show");
      window.setTimeout(() => mapToast.classList.remove("show"), 2200);
    }
  }

  function setMapHint(text) {
    const hint = document.getElementById("map-hint");
    if (hint) {
      hint.textContent = text || "单击地图快速标记目的地";
    }
  }

  async function fetchConfig() {
    try {
      const response = await fetch(apiUrl("/config_status"));
      const payload = await response.json();
      if (!payload || !payload.config) {
        throw new Error("配置读取失败");
      }
      config = payload.config;
      if (config.favorites_key) {
        const preferredKey = `${config.favorites_key}-v2`;
        if (preferredKey !== storageKey) {
          if (!legacyStorageKeys.includes(storageKey)) {
            legacyStorageKeys.push(storageKey);
          }
          storageKey = preferredKey;
        }
        if (!legacyStorageKeys.includes(config.favorites_key)) {
          legacyStorageKeys.push(config.favorites_key);
        }
      }
      if (config.amap_js_api_key) {
        const meta = document.querySelector('meta[name="amap-js-key"]');
        if (!meta) {
          const m = document.createElement("meta");
          m.name = "amap-js-key";
          m.content = config.amap_js_api_key;
          document.head.appendChild(m);
        }
      }
      if (config.home_address) {
        const originInput = document.getElementById("origin");
        if (originInput && !originInput.value) {
          originInput.placeholder = `默认：${config.home_address}`;
          originInput.value = config.home_address;
        }
      }
      updateStatus("待命", "idle");
      setStatusDetail(payload.ready ? "配置加载完成" : "请检查配置是否完整");
      return payload;
    } catch (error) {
      console.error(error);
      updateStatus("配置异常", "error");
      setStatusDetail(error?.message || "请检查服务器或配置文件");
      throw error;
    }
  }

  function loadAmapScript(apiKey) {
    if (window.AMap) {
      return Promise.resolve();
    }
    if (!apiKey) {
      return Promise.reject(new Error("缺少高德 JS Key"));
    }
    if (!mapScriptPromise) {
      mapScriptPromise = new Promise((resolve, reject) => {
        const script = document.createElement("script");
        script.src = `https://webapi.amap.com/maps?v=2.0&key=${encodeURIComponent(apiKey)}&plugin=AMap.PlaceSearch,AMap.AutoComplete,AMap.Geocoder,AMap.MoveAnimation`;
        script.async = true;
        script.onload = () => {
          if (window.AMap) {
            resolve();
          } else {
            reject(new Error("高德地图脚本初始化失败"));
          }
        };
        script.onerror = () => reject(new Error("高德地图脚本加载失败"));
        document.head.appendChild(script);
      }).catch((error) => {
        mapScriptPromise = null;
        throw error;
      });
    }
    return mapScriptPromise;
  }

  function initMap() {
    if (!window.AMap) {
      updateStatus("地图脚本加载失败", "error");
      return;
    }
    const center = (() => {
      if (config?.home_lnglat) {
        const parts = String(config.home_lnglat)
          .split(",")
          .map((value) => Number(value.trim()));
        if (parts.length === 2 && parts.every((num) => Number.isFinite(num))) {
          return [parts[0], parts[1]];
        }
      }
      return [114.305393, 30.593099];
    })();
    mapInstance = new AMap.Map("map", {
      viewMode: "3D",
      zoom: 12,
      pitch: 45,
      center,
      mapStyle: "amap://styles/macaron",
    });
    AMap.plugin(["AMap.Geocoder", "AMap.ToolBar"], () => {
      geocoder = new AMap.Geocoder({ city: "武汉" });
      mapInstance.addControl(new AMap.ToolBar({ position: { bottom: "30px", right: "28px" } }));
    });
    mapInstance.on("click", handleMapClick);
    setupAutocomplete("origin");
    setupAutocomplete("destination");
  }

  function setupAutocomplete(id) {
    if (!window.AMap || !AMap.AutoComplete) return;
    const input = document.getElementById(id);
    if (!input) return;
    const auto = new AMap.AutoComplete({ city: "武汉" });
    auto.on("select", (event) => {
      if (event && event.poi) {
        input.value = event.poi.name || event.poi.district || "";
      }
    });
    input.addEventListener("input", () => {
      auto.search(input.value);
    });
  }

  function handleMapClick(event) {
    if (!geocoder || !event) {
      return;
    }
    const { lnglat } = event;
    geocoder.getAddress(lnglat, (status, result) => {
      if (status === "complete" && result.regeocode) {
        const address = result.regeocode.formattedAddress;
        const destinationInput = document.getElementById("destination");
        if (destinationInput) {
          destinationInput.value = address;
        }
        setMarker("destination", `${lnglat.lng},${lnglat.lat}`, {
          label: "选定终点",
          type: "destination",
        });
        showToast(`已选取目的地：${address}`);
      } else {
        showToast("无法识别该位置，请尝试手动输入。", true);
      }
    });
  }

  function formatDuration(seconds) {
    if (!seconds && seconds !== 0) return "--";
    const minutes = Math.round(seconds / 60);
    if (minutes < 60) return `${minutes} 分钟`;
    const hours = Math.floor(minutes / 60);
    const remain = minutes % 60;
    return `${hours} 小时 ${remain} 分`;
  }

  function formatDistance(meters) {
    if (!meters && meters !== 0) return "--";
    if (meters < 1000) return `${meters} 米`;
    return `${(meters / 1000).toFixed(2)} 公里`;
  }

  function modeTitle(mode) {
    return {
      transit: "公交/地铁",
      driving: "驾车",
      walking: "步行",
      riding: "骑行",
    }[mode] || "出行";
  }

  function modeEmoji(mode) {
    return {
      transit: "🚌",
      driving: "🚗",
      walking: "🚶",
      riding: "🚴",
    }[mode] || "🧭";
  }

  function modeColor(mode) {
    return {
      transit: "#007aff",
      driving: "#ff9500",
      walking: "#34c759",
      riding: "#af52de",
    }[mode] || "#2d7cff";
  }

  function collectPolylines(route) {
    const paths = [];
    if (!route) return paths;
    const segments = route.segments || route.steps || [];
    segments.forEach((item) => {
      if (item && item.polyline) {
        const coords = decodePolyline(item.polyline);
        if (coords.length) paths.push(coords);
      }
    });
    if (!paths.length && route.polyline) {
      const coords = decodePolyline(route.polyline);
      if (coords.length) paths.push(coords);
    }
    return paths;
  }

  function decodePolyline(polyline) {
    if (!polyline) return [];
    return polyline
      .split(";")
      .map((point) => {
        const [lng, lat] = point.split(",").map(Number);
        if (Number.isFinite(lng) && Number.isFinite(lat)) {
          return [lng, lat];
        }
        return null;
      })
      .filter(Boolean);
  }

  function clearPolylines() {
    if (mapLayers.polylines.length && mapInstance) {
      mapInstance.remove(mapLayers.polylines);
    }
    mapLayers.polylines = [];
    if (animatedMarker) {
      try {
        animatedMarker.stopMove();
      } catch (error) {
        console.warn(error);
      }
      animatedMarker.setMap(null);
      animatedMarker = null;
    }
  }

  function setMarker(id, coord, options = {}) {
    if (!mapInstance || !coord) return;
    const [lng, lat] = coord.split(",").map(Number);
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    const existing = mapLayers.markers.get(id);
    const content = `<div class="marker-dot ${options.type || ""}"></div>`;
    if (existing) {
      existing.setPosition([lng, lat]);
      existing.setContent(content);
      existing.setMap(mapInstance);
    } else {
      const marker = new AMap.Marker({
        position: [lng, lat],
        anchor: "center",
        content,
        zIndex: 320,
      });
      mapInstance.add(marker);
      mapLayers.markers.set(id, marker);
    }
    const marker = mapLayers.markers.get(id);
    if (marker && options.label) {
      marker.setLabel({
        direction: "top",
        offset: new AMap.Pixel(0, -26),
        content: `<div class="marker-label">${options.label}</div>`,
      });
    }
  }

  function highlightRouteCard(routeId) {
    const cards = document.querySelectorAll(".route-card");
    cards.forEach((card) => {
      if (card.dataset.routeId === routeId) {
        card.classList.add("active");
      } else {
        card.classList.remove("active");
      }
    });
  }

  function focusRoute(routeId) {
    if (!latestData || !routeId) return;
    const routes = latestData.routes || {};
    let targetRoute = null;
    let targetMode = null;
    Object.entries(routes).forEach(([mode, options]) => {
      if (targetRoute) return;
      const match = (options || []).find((option) => option.id === routeId);
      if (match) {
        targetRoute = match;
        targetMode = mode;
      }
    });
    if (!targetRoute) {
      showToast("未找到对应路线，可能已过期。", true);
      return;
    }
    activeRouteId = routeId;
    drawRoute(targetRoute, targetMode);
    highlightRouteCard(routeId);
  }

  function drawRoute(route, mode) {
    if (!mapInstance) return;
    clearPolylines();
    const paths = collectPolylines(route);
    if (!paths.length) {
      showToast("当前路线暂无轨迹数据，可参考文字指引。", true);
      return;
    }
    const color = modeColor(mode);
    const polylines = paths.map((path) =>
      new AMap.Polyline({
        path,
        strokeColor: color,
        strokeWeight: 6,
        strokeOpacity: 0.9,
        showDir: mode === "transit",
        lineJoin: "round",
      })
    );
    mapInstance.add(polylines);
    mapLayers.polylines = polylines;
    const flat = paths.flat();
    if (flat.length) {
      mapInstance.setFitView(polylines);
    }
    const start = flat[0];
    if (start) {
      animatedMarker = new AMap.Marker({
        position: start,
        anchor: "center",
        content: '<div class="marker-dot"></div>',
        zIndex: 400,
      });
      mapInstance.add(animatedMarker);
      const durationMs = Math.min(Math.max((route.duration_seconds || 600) * 10, 20000), 600000);
      AMap.plugin(["AMap.MoveAnimation"], () => {
        try {
          animatedMarker.moveAlong(flat, {
            duration: durationMs,
            autoRotation: true,
          });
        } catch (err) {
          console.warn("动画绘制失败", err);
        }
      });
    }
  }

  function appendAiLine(line) {
    if (!aiStream) return;
    const row = document.createElement("div");
    row.className = `ai-line ai-${line.type || "overview"}`;
    row.textContent = line.text;
    if (line.type === "recommend" && line.routeId) {
      row.classList.add("clickable");
      row.addEventListener("click", () => focusRoute(line.routeId));
    }
    aiStream.appendChild(row);
    aiStream.scrollTop = aiStream.scrollHeight;
  }

  function clearAiStream() {
    aiTimers.forEach((timer) => window.clearTimeout(timer));
    aiTimers = [];
    if (aiStream) {
      aiStream.innerHTML = "";
    }
  }

  function setAiLoading() {
    clearAiStream();
    if (!aiStream) return;
    const placeholder = document.createElement("div");
    placeholder.className = "ai-placeholder";
    placeholder.textContent = "武汉街溜子正在召唤 DeepSeek 智能规划，请稍候…";
    aiStream.appendChild(placeholder);
  }

  function renderAI(data) {
    if (!aiStream) return;
    clearAiStream();
    if (!data || !data.analysis) {
      const placeholder = document.createElement("div");
      placeholder.className = "ai-placeholder";
      placeholder.textContent = "等待查询以生成武汉街溜子的专属出行建议。";
      aiStream.appendChild(placeholder);
      aiSource.textContent = "";
      return;
    }
    const { analysis } = data;
    const lines = [];
    if (analysis.overview) {
      lines.push({ type: "overview", text: analysis.overview });
    }
    (analysis.recommended || []).forEach((item) => {
      lines.push({
        type: "recommend",
        text: `${item.title || "AI 推荐"} · ${item.reason || "符合设定偏好"}`,
        routeId: item.route_id,
      });
    });
    if (analysis.suggested_departure) {
      lines.push({ type: "departure", text: `建议出发时间：${analysis.suggested_departure}` });
    }
    if (analysis.cautions) {
      lines.push({ type: "caution", text: analysis.cautions });
    }
    if (!lines.length) {
      lines.push({ type: "overview", text: "暂未获取额外建议，可尝试调整偏好或刷新数据。" });
    }
    const baseDelay = 320;
    let delay = 0;
    lines.forEach((line) => {
      const timer = window.setTimeout(() => appendAiLine(line), delay);
      aiTimers.push(timer);
      delay += baseDelay;
    });
    aiSource.textContent = analysis.llm_source === "deepseek" ? "来自 DeepSeek 智能规划" : "基于实时规则推荐";
  }

  function buildSegmentBadges(route, mode) {
    if (!route) return [];
    const badges = [];
    if (mode === "transit" && Array.isArray(route.segments)) {
      route.segments.forEach((segment) => {
        if (segment.mode === "bus" || segment.mode === "railway") {
          if (segment.name) badges.push(segment.name.replace(/\(.*?\)/g, ""));
        }
      });
    } else if (Array.isArray(route.steps)) {
      route.steps.slice(0, 2).forEach((step) => {
        if (step.instruction) badges.push(step.instruction.replace(/\s+/g, ""));
      });
    }
    if (!badges.length && route.raw && route.raw.segments) {
      badges.push("可查看详情获取完整换乘步骤");
    }
    return badges.slice(0, 3);
  }

  function copyRouteSummary(route, mode) {
    const parts = [];
    parts.push(`${modeTitle(mode)}：${route.title || "路线"}`);
    parts.push(`时长 ${formatDuration(route.duration_seconds)}，距离 ${formatDistance(route.distance_meters)}`);
    const cost = route.cost || route.taxi_cost || route.tolls;
    if (cost) parts.push(`费用约 ${Number(cost).toFixed(1)} 元`);
    const badges = buildSegmentBadges(route, mode);
    if (badges.length) {
      parts.push(`关键节点：${badges.join(" → ")}`);
    }
    const text = parts.join("\n");
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard
        .writeText(text)
        .then(() => showToast("已复制路线摘要，可直接分享给好友"))
        .catch(() => showToast("复制失败，请手动选择文本。", true));
    } else {
      showToast("当前环境不支持自动复制。", true);
    }
  }

  function renderRoutes(data) {
    const container = document.getElementById("routes-container");
    const summary = document.getElementById("routes-summary");
    if (!container) return;
    container.innerHTML = "";
    const routes = data.routes || {};
    const modes = ["transit", "driving", "walking", "riding"];
    let total = 0;
    modes.forEach((mode) => {
      const options = routes[mode] || [];
      if (!options.length) return;
      total += options.length;
      const group = document.createElement("div");
      group.className = "route-group";
      const header = document.createElement("div");
      header.className = "route-group-header";
      const icon = document.createElement("span");
      icon.className = "mode-icon";
      icon.textContent = modeEmoji(mode);
      const title = document.createElement("span");
      title.textContent = modeTitle(mode);
      const count = document.createElement("span");
      count.className = "count";
      count.textContent = `${options.length} 条`;
      header.append(icon, title, count);
      group.appendChild(header);
      options.forEach((option, index) => {
        const card = document.createElement("div");
        card.className = "route-card";
        card.dataset.routeId = option.id;
        card.dataset.mode = mode;
        const headline = document.createElement("div");
        headline.className = "route-headline";
        const textHolder = document.createElement("div");
        const titleEl = document.createElement("div");
        titleEl.className = "route-title";
        titleEl.textContent = option.title || `${modeTitle(mode)}方案 ${index + 1}`;
        const meta = document.createElement("div");
        meta.className = "route-meta";
        const cost = option.cost || option.taxi_cost || option.tolls;
        const costText = cost ? ` · 约 ${Number(cost).toFixed(1)} 元` : "";
        meta.textContent = `${formatDuration(option.duration_seconds)} · ${formatDistance(option.distance_meters)}${costText}`;
        textHolder.append(titleEl, meta);
        const badge = document.createElement("span");
        badge.className = "route-tag alt";
        badge.textContent = modeTitle(mode);
        headline.append(textHolder, badge);
        const tags = document.createElement("div");
        tags.className = "route-tags";
        buildSegmentBadges(option, mode).forEach((highlight) => {
          const pill = document.createElement("span");
          pill.className = "route-tag";
          pill.textContent = highlight;
          tags.appendChild(pill);
        });
        const actions = document.createElement("div");
        actions.className = "cta-row";
        const preview = document.createElement("button");
        preview.type = "button";
        preview.className = "secondary small";
        preview.textContent = "地图预览";
        preview.addEventListener("click", (event) => {
          event.stopPropagation();
          focusRoute(option.id);
        });
        const copy = document.createElement("button");
        copy.type = "button";
        copy.className = "ghost small";
        copy.textContent = "复制摘要";
        copy.addEventListener("click", (event) => {
          event.stopPropagation();
          copyRouteSummary(option, mode);
        });
        actions.append(preview, copy);
        card.append(headline, tags, actions);
        card.addEventListener("click", () => focusRoute(option.id));
        if (option.id === activeRouteId) {
          card.classList.add("active");
        }
        group.appendChild(card);
      });
      container.appendChild(group);
    });
    if (!total) {
      container.innerHTML = '<div class="empty-placeholder">当前无可用路线，尝试更换目的地或刷新后重试。</div>';
      if (summary) summary.textContent = "未获得方案";
    } else if (summary) {
      summary.textContent = `共 ${total} 条方案`;
    }
  }

  function renderInsights(data) {
    const insights = (data && data.insights) || {};
    const weatherCard = document.getElementById("weather-card");
    const weatherOverview = document.getElementById("weather-overview");
    const weatherMeta = document.getElementById("weather-meta");
    const trafficCard = document.getElementById("traffic-card");
    const trafficOverview = document.getElementById("traffic-overview");
    const trafficMeta = document.getElementById("traffic-meta");
    const weather = insights.weather;
    if (weather && weather.summary) {
      weatherCard?.classList.remove("insight-empty");
      weatherOverview.textContent = weather.summary;
      weatherMeta.textContent = weather.report_time ? `更新于 ${formatTime(weather.report_time)}` : "实时更新";
    } else {
      weatherCard?.classList.add("insight-empty");
      weatherOverview.textContent = "--";
      weatherMeta.textContent = "暂未获取";
    }
    const traffic = insights.traffic;
    if (traffic && (traffic.summary || traffic.description)) {
      trafficCard?.classList.remove("insight-empty");
      trafficOverview.textContent = traffic.summary || traffic.description;
      trafficMeta.textContent = traffic.status ? `状态：${traffic.status}` : "高德实时路况";
    } else {
      trafficCard?.classList.add("insight-empty");
      trafficOverview.textContent = "--";
      trafficMeta.textContent = "暂未获取";
    }
    if (insights.summary) {
      setMapHint(insights.summary);
    }
  }

  function formatTime(timestamp) {
    if (!timestamp) return "";
    const date = new Date(timestamp.replace(/-/g, "/"));
    if (Number.isNaN(date.getTime())) return timestamp;
    return `${date.getHours().toString().padStart(2, "0")}:${date.getMinutes().toString().padStart(2, "0")}`;
  }

  function loadSavedPlaces() {
    try {
      const raw = window.localStorage.getItem(storageKey);
      if (raw) {
        const list = JSON.parse(raw);
        if (Array.isArray(list)) return list;
      }
    } catch (error) {
      console.warn("读取常用地点失败", error);
    }
    for (const legacyKey of legacyStorageKeys) {
      try {
        const legacy = window.localStorage.getItem(legacyKey);
        if (!legacy) {
          continue;
        }
        const list = JSON.parse(legacy);
        if (Array.isArray(list)) {
          return list.map((item) => ({
            id: item.id || generateSessionId(),
            label: item.label,
            address: item.address,
            note: item.note || "",
            lnglat: item.lnglat || null,
            created_at: item.created_at || new Date().toISOString(),
          }));
        }
      } catch (error) {
        console.warn("��ȡ�ɳ��õص�ʧ��", error);
      }
    }
    return [];
  }

  function saveSavedPlaces(list) {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(list.slice(0, 30)));
    } catch (error) {
      console.warn("保存常用地点失败", error);
    }
  }

  function renderSavedPlaces() {
    const list = loadSavedPlaces();
    const container = document.getElementById("saved-places-list");
    const counter = document.getElementById("saved-places-count");
    if (!container) return;
    container.innerHTML = "";
    if (counter) counter.textContent = list.length;
    if (!list.length) {
      container.innerHTML = '<div class="empty-placeholder">暂无常用地点，可通过“保存当前”快速收藏喜欢的街区。</div>';
      return;
    }
    list.forEach((place) => {
      const item = document.createElement("div");
      item.className = "saved-item";
      const header = document.createElement("div");
      header.className = "saved-item-header";
      const title = document.createElement("strong");
      title.textContent = place.label || "未命名地点";
      const timestamp = document.createElement("span");
      timestamp.className = "caption";
      timestamp.textContent = formatSavedTime(place.created_at);
      header.append(title, timestamp);
      const address = document.createElement("div");
      address.className = "route-meta";
      address.textContent = place.address || "-";
      const note = document.createElement("div");
      note.className = "route-meta";
      note.textContent = place.note ? `备注：${place.note}` : "";
      const actions = document.createElement("div");
      actions.className = "saved-actions";
      const asOrigin = document.createElement("button");
      asOrigin.type = "button";
      asOrigin.className = "secondary small";
      asOrigin.textContent = "设为起点";
      asOrigin.addEventListener("click", () => {
        const originInput = document.getElementById("origin");
        if (originInput) originInput.value = place.address;
        showToast(`已设为起点：${place.label}`);
        if (place.lnglat) {
          setMarker("origin", place.lnglat, { label: place.label, type: "origin" });
          mapInstance?.setZoomAndCenter(14, place.lnglat.split(",").map(Number));
        }
      });
      const asDest = document.createElement("button");
      asDest.type = "button";
      asDest.className = "secondary small";
      asDest.textContent = "设为终点";
      asDest.addEventListener("click", () => {
        const destinationInput = document.getElementById("destination");
        if (destinationInput) destinationInput.value = place.address;
        showToast(`已设为终点：${place.label}`);
        if (place.lnglat) {
          setMarker("destination", place.lnglat, { label: place.label, type: "destination" });
          mapInstance?.setZoomAndCenter(14, place.lnglat.split(",").map(Number));
        }
      });
      const preview = document.createElement("button");
      preview.type = "button";
      preview.className = "ghost small";
      preview.textContent = "地图定位";
      preview.addEventListener("click", () => {
        if (place.lnglat) {
          const [lng, lat] = place.lnglat.split(",").map(Number);
          mapInstance?.setZoomAndCenter(15, [lng, lat]);
          mapInstance?.setPitch(50);
          setMarker("saved-preview", place.lnglat, { label: place.label, type: "saved" });
          showToast(`已定位：${place.label}`);
        } else if (geocoder) {
          geocoder.getLocation(place.address, (status, result) => {
            if (status === "complete" && result.geocodes?.length) {
              place.lnglat = result.geocodes[0].location;
              savePlace(place);
              const [lng, lat] = place.lnglat.split(",").map(Number);
              mapInstance?.setZoomAndCenter(15, [lng, lat]);
              setMarker("saved-preview", place.lnglat, { label: place.label, type: "saved" });
            }
          });
        }
      });
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost small";
      remove.textContent = "删除";
      remove.addEventListener("click", () => {
        const next = loadSavedPlaces().filter((item) => item.id !== place.id);
        saveSavedPlaces(next);
        renderSavedPlaces();
        showToast(`已移除：${place.label}`);
      });
      actions.append(asOrigin, asDest, preview, remove);
      item.append(header, address, note, actions);
      container.appendChild(item);
    });
  }

  function formatSavedTime(timestamp) {
    if (!timestamp) return "";
    const date = new Date(timestamp);
    if (Number.isNaN(date.getTime())) return "";
    return `${date.getMonth() + 1}月${date.getDate()}日`;
  }

  function savePlace(place) {
    const list = loadSavedPlaces();
    const index = list.findIndex((item) => item.id === place.id || item.address === place.address);
    if (index >= 0) {
      list[index] = place;
    } else {
      list.unshift(place);
    }
    saveSavedPlaces(list);
  }

  function saveCurrentPlace() {
    const destinationInput = document.getElementById("destination");
    const originInput = document.getElementById("origin");
    const address = (destinationInput?.value || "").trim() || (originInput?.value || "").trim();
    if (!address) {
      showToast("请先输入或选定一个地点", true);
      return;
    }
    const label = window.prompt("为地点取个名字", address.slice(0, 12));
    if (!label) return;
    const note = window.prompt("备注（可选）") || "";
    const place = {
      id: generateSessionId(),
      label,
      address,
      note,
      lnglat: latestData?.destination?.coord || null,
      created_at: new Date().toISOString(),
    };
    const commit = () => {
      savePlace(place);
      renderSavedPlaces();
      showToast(`已保存常用地点：${place.label}`);
    };
    if (!place.lnglat && geocoder) {
      geocoder.getLocation(address, (status, result) => {
        if (status === "complete" && result.geocodes?.length) {
          place.lnglat = result.geocodes[0].location;
        }
        commit();
      });
    } else {
      commit();
    }
  }

  async function submitQuery(forceRefresh = false) {
    const queryInput = document.getElementById("query");
    const originInput = document.getElementById("origin");
    const destinationInput = document.getElementById("destination");
    const preferenceSelect = document.getElementById("preference");
    const notesInput = document.getElementById("notes");
    const query = (queryInput?.value || "").trim();
    const origin = (originInput?.value || "").trim();
    const destination = (destinationInput?.value || "").trim();
    if (!query && !(origin && destination)) {
      showToast("请输入自然语言指令，或同时填写起点与终点。", true);
      return;
    }
    updateStatus("规划中…", "loading");
    setStatusDetail("正在调用高德与 DeepSeek");
    setAiLoading();
    const payload = {
      query,
      origin: origin || undefined,
      destination: destination || undefined,
      session_id: sessionId,
      force_refresh: forceRefresh,
      preferences: {
        preference: preferenceSelect?.value || "auto",
        notes: notesInput?.value || "",
      },
    };
    try {
      const response = await fetch(apiUrl("/query_route"), {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data?.error || "查询失败");
      }
      latestData = data;
      renderResult(data);
      updateStatus("规划完成", data.source === "cache" ? "idle" : "live");
      setStatusDetail(data.source === "cache" ? "来自缓存，响应更快" : "实时规划完成");
    } catch (error) {
      console.error(error);
      updateStatus("查询失败", "error");
      setStatusDetail(error.message || "网络请求失败");
      showToast(error.message || "查询失败，请稍后重试。", true);
    }
  }

  function renderResult(data) {
    if (!data) return;
    renderRoutes(data);
    renderInsights(data);
    renderAI(data);
    if (data.origin?.coord) {
      setMarker("origin", data.origin.coord, { label: data.origin.name || "起点", type: "origin" });
    }
    if (data.destination?.coord) {
      setMarker("destination", data.destination.coord, { label: data.destination.name || "终点", type: "destination" });
    }
    if (data.highlights) {
      const highlightRoute = Object.values(data.highlights).find((item) => item && item.route_id);
      if (highlightRoute) {
        focusRoute(highlightRoute.route_id);
      }
    }
  }

  function attachEvents() {
    const form = document.getElementById("query-form");
    const refreshBtn = document.getElementById("refresh-btn");
    const swapBtn = document.getElementById("swap-btn");
    const clearBtn = document.getElementById("clear-btn");
    const saveBtn = document.getElementById("save-place-btn");
    const exampleButtons = document.querySelectorAll(".hint-line .text-button");
    if (form) {
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        submitQuery(false);
      });
    }
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => submitQuery(true));
    }
    if (swapBtn) {
      swapBtn.addEventListener("click", () => {
        const originInput = document.getElementById("origin");
        const destinationInput = document.getElementById("destination");
        const originValue = originInput?.value || "";
        const destinationValue = destinationInput?.value || "";
        if (originInput) originInput.value = destinationValue;
        if (destinationInput) destinationInput.value = originValue;
        showToast("已交换起终点");
      });
    }
    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        const queryEl = document.getElementById("query");
        const destEl = document.getElementById("destination");
        const notesEl = document.getElementById("notes");
        if (queryEl) queryEl.value = "";
        if (destEl) destEl.value = "";
        if (notesEl) notesEl.value = "";
        updateStatus("输入已清空", "idle");
        setStatusDetail("可重新输入指令");
      });
    }
    if (saveBtn) {
      saveBtn.addEventListener("click", saveCurrentPlace);
    }
    exampleButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const example = btn.dataset.example;
        const queryInput = document.getElementById("query");
        if (example && queryInput) {
          queryInput.value = example;
          queryInput.focus();
        }
      });
    });
  }

  window.addEventListener("load", async () => {
    attachEvents();
    renderSavedPlaces();
    try {
      const payload = await fetchConfig();
      const apiKey = payload?.config?.amap_js_api_key;
      await loadAmapScript(apiKey);
      initMap();
    } catch (error) {
      console.error(error);
      updateStatus("地图初始化失败", "error");
      setStatusDetail(error?.message || "无法初始化地图");
    }
  });
})();
