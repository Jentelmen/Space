/* SpaceMonitor Standalone Frontend Client (подключается к отдельному Backend REST API) */

const API_BASE = (window.SPACEMONITOR_API_BASE || "http://127.0.0.1:8000").replace(/\/+$/, "");

const state = {
  summary: null,
  maWindow: 3,
};

function apiUrl(path) {
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

function fmtNum(val, decimals = 0) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
  return Number(val).toLocaleString("ru-RU", {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(message, type = "info") {
  const stack = document.getElementById("toastStack");
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  stack.appendChild(el);
  setTimeout(() => el.remove(), 4500);
}

/* ---------- Централизованная отправка ошибок Frontend -> Backend logs/errors.log ---------- */
let _reportingError = false;
function reportFrontendError(message, { source = null, stack = null, context = null } = {}) {
  if (_reportingError) return;
  _reportingError = true;
  fetch(apiUrl("/api/client-errors"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message: String(message || "Unknown frontend error").slice(0, 1000),
      source,
      url: window.location.href,
      stack: stack ? String(stack).slice(0, 4000) : null,
      context,
    }),
  })
    .catch(() => {
      // Если сам API недоступен — не зацикливаемся
    })
    .finally(() => {
      _reportingError = false;
    });
}

window.addEventListener("error", (event) => {
  reportFrontendError(event.message || "Unhandled window error", {
    source: event.filename ? `${event.filename}:${event.lineno}` : "window.onerror",
    stack: event.error && event.error.stack ? event.error.stack : null,
    context: "window.error",
  });
});

window.addEventListener("unhandledrejection", (event) => {
  const reason = event.reason;
  reportFrontendError(reason instanceof Error ? reason.message : String(reason), {
    source: "unhandledrejection",
    stack: reason instanceof Error ? reason.stack : null,
    context: "promise.rejection",
  });
});

async function apiFetch(path, options = {}) {
  const url = apiUrl(path);
  let resp;
  try {
    resp = await fetch(url, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
  } catch (netErr) {
    setApiStatus(false);
    throw new Error(`Нет связи с Backend API (${API_BASE}): ${netErr.message}`);
  }

  const text = await resp.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = text;
  }
  if (!resp.ok) {
    const detail = data && data.detail ? data.detail : `HTTP ${resp.status}`;
    const errText = typeof detail === "string" ? detail : JSON.stringify(detail);
    if (resp.status >= 500) {
      reportFrontendError(`API ${resp.status} on ${path}: ${errText}`, {
        source: path,
        context: "apiFetch",
      });
    }
    throw new Error(errText);
  }
  return data;
}

function setApiStatus(online) {
  const pill = document.getElementById("healthPill");
  const dot = document.getElementById("healthDot");
  const txt = document.getElementById("healthText");
  if (online) {
    pill.classList.remove("offline");
    dot.className = "dot dot-online";
    txt.textContent = `API активен (${API_BASE.replace(/^https?:\/\//, "")})`;
  } else {
    pill.classList.add("offline");
    dot.className = "dot dot-offline";
    txt.textContent = `API недоступен (${API_BASE.replace(/^https?:\/\//, "")})`;
  }
}

async function checkApiHealth() {
  try {
    await apiFetch("/api/health");
    setApiStatus(true);
  } catch {
    setApiStatus(false);
  }
}

/* ---------- Tabs & Modals ---------- */
function initTabs() {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.tab;
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${target}`).classList.add("active");

      if (target === "asteroids") loadAsteroids();
      if (target === "launches") loadLaunches();
      if (target === "reports") refreshReportImages();
      if (target === "notify") {
        loadUpdates();
        loadErrorLogs();
      }
    });
  });
}

function openModal(id) {
  document.getElementById(id).hidden = false;
}

function closeAllModals() {
  document.querySelectorAll(".modal-backdrop").forEach((m) => (m.hidden = true));
}

function initModals() {
  document.getElementById("openUpdateModalBtn").addEventListener("click", () => openModal("updateModal"));
  document.getElementById("openAddAsteroidBtn").addEventListener("click", () => openModal("addAsteroidModal"));
  document.getElementById("openAddLaunchBtn").addEventListener("click", () => openModal("addLaunchModal"));

  document.querySelectorAll("[data-close-modal]").forEach((btn) => {
    btn.addEventListener("click", closeAllModals);
  });
  document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
    backdrop.addEventListener("click", (e) => {
      if (e.target === backdrop) closeAllModals();
    });
  });
}

/* ---------- Tooltip ---------- */
const tooltipEl = document.getElementById("chartTooltip");
function showTooltip(evt, html) {
  tooltipEl.innerHTML = html;
  tooltipEl.hidden = false;
  const pad = 14;
  let x = evt.clientX + pad;
  let y = evt.clientY + pad;
  const rect = tooltipEl.getBoundingClientRect();
  if (x + rect.width > window.innerWidth - 10) x = evt.clientX - rect.width - pad;
  if (y + rect.height > window.innerHeight - 10) y = evt.clientY - rect.height - pad;
  tooltipEl.style.left = `${x}px`;
  tooltipEl.style.top = `${y}px`;
}
function hideTooltip() {
  tooltipEl.hidden = true;
}

/* ---------- Interactive SVG Charts ---------- */
function renderAsteroidScatterChart(series) {
  const container = document.getElementById("asteroidScatterChart");
  if (!series || series.length === 0) {
    container.innerHTML = `<div class="empty-state">Нет данных о сближениях. Нажмите «Обновить данные» или добавьте астероид вручную.</div>`;
    return;
  }

  const W = 620;
  const H = 290;
  const pad = { top: 22, right: 48, bottom: 44, left: 58 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const distances = series.map((d) => d.distance_km / 1_000_000);
  const maxY = Math.max(...distances) * 1.12 || 10;
  const minDistIdx = distances.indexOf(Math.min(...distances));

  const xPos = (i) =>
    series.length === 1 ? pad.left + plotW / 2 : pad.left + (i / (series.length - 1)) * plotW;
  const yPos = (val) => pad.top + plotH - (val / maxY) * plotH;

  let gridLines = "";
  for (let step = 0; step <= 4; step++) {
    const v = (maxY / 4) * step;
    const y = yPos(v);
    gridLines += `
      <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="rgba(147,164,199,0.16)" stroke-dasharray="4 4"/>
      <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="#93a4c7" font-size="11">${v.toFixed(1)}</text>
    `;
  }

  const points = series
    .map((item, idx) => {
      const cx = xPos(idx);
      const cy = yPos(item.distance_km / 1_000_000);
      const isMin = idx === minDistIdx;
      const color = item.is_hazardous ? "#f43f5e" : "#38bdf8";
      const glow = isMin
        ? `<circle cx="${cx}" cy="${cy}" r="12" fill="none" stroke="#f59e0b" stroke-width="1.5" stroke-dasharray="3 2" pointer-events="none"/>`
        : "";
      const shape = item.is_hazardous
        ? `<polygon points="${cx},${cy - 7} ${cx - 6.5},${cy + 5.5} ${cx + 6.5},${cy + 5.5}" fill="${color}" stroke="#fff" stroke-width="1"/>`
        : `<circle cx="${cx}" cy="${cy}" r="5.5" fill="${color}" stroke="#060b17" stroke-width="1.4"/>`;
      return `<g class="scatter-pt" data-idx="${idx}" style="cursor:pointer">${glow}${shape}<circle cx="${cx}" cy="${cy}" r="11" fill="transparent"/></g>`;
    })
    .join("");

  const xLabelsIdx =
    series.length <= 5 ? series.map((_, i) => i) : [0, Math.floor(series.length / 2), series.length - 1];
  const xLabels = xLabelsIdx
    .map(
      (i) =>
        `<text x="${xPos(i)}" y="${H - 14}" text-anchor="middle" fill="#93a4c7" font-size="11">${escapeHtml(
          series[i].date
        )}</text>`
    )
    .join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}">
      ${gridLines}
      <line x1="${pad.left}" y1="${pad.top}" x2="${pad.left}" y2="${H - pad.bottom}" stroke="rgba(147,164,199,0.35)"/>
      <line x1="${pad.left}" y1="${H - pad.bottom}" x2="${W - pad.right}" y2="${H - pad.bottom}" stroke="rgba(147,164,199,0.35)"/>
      <text x="14" y="${pad.top + plotH / 2}" transform="rotate(-90 14 ${pad.top + plotH / 2})" text-anchor="middle" fill="#93a4c7" font-size="11">млн км</text>
      ${xLabels}
      ${points}
    </svg>
  `;

  container.querySelectorAll(".scatter-pt").forEach((el) => {
    const item = series[Number(el.dataset.idx)];
    el.addEventListener("mousemove", (evt) => {
      showTooltip(
        evt,
        `<strong>${escapeHtml(item.asteroid_name)}</strong><br/>
         NASA ID: <span class="mono">${escapeHtml(item.nasa_id)}</span><br/>
         Дата: ${escapeHtml(item.date)}<br/>
         Дистанция: <span class="mono">${fmtNum(item.distance_km, 0)} км</span><br/>
         Скорость: <span class="mono">${fmtNum(item.velocity_km_s, 2)} км/с</span><br/>
         Статус: ${item.is_hazardous ? '<span style="color:#fda4af">Опасный (PHA)</span>' : '<span style="color:#6ee7b7">Безопасный</span>'}`
      );
    });
    el.addEventListener("mouseleave", hideTooltip);
  });
}

function renderLaunchesChart(yearly, outlierYears = []) {
  const container = document.getElementById("launchesBarChart");
  if (!yearly || yearly.length === 0) {
    container.innerHTML = `<div class="empty-state">Записей о космических запусках пока нет. Обновите Wikipedia или добавьте запуск во вкладке «Космические запуски».</div>`;
    return;
  }

  const W = 620;
  const H = 290;
  const pad = { top: 22, right: 24, bottom: 44, left: 48 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const maxY = Math.max(...yearly.map((d) => Math.max(d.launch_count, d.moving_average))) * 1.15 || 5;
  const outlierSet = new Set(outlierYears.map((y) => Number(y)));
  const slotW = plotW / yearly.length;
  const barW = Math.max(6, Math.min(34, slotW * 0.65));

  const xCenter = (i) => pad.left + slotW * i + slotW / 2;
  const yPos = (v) => pad.top + plotH - (v / maxY) * plotH;

  let grid = "";
  for (let s = 0; s <= 4; s++) {
    const val = (maxY / 4) * s;
    const y = yPos(val);
    grid += `
      <line x1="${pad.left}" y1="${y}" x2="${W - pad.right}" y2="${y}" stroke="rgba(147,164,199,0.16)" stroke-dasharray="4 4"/>
      <text x="${pad.left - 8}" y="${y + 4}" text-anchor="end" fill="#93a4c7" font-size="11">${Math.round(val)}</text>
    `;
  }

  const bars = yearly
    .map((d, i) => {
      const x = xCenter(i) - barW / 2;
      const y = yPos(d.launch_count);
      const h = H - pad.bottom - y;
      const isOut = outlierSet.has(d.year);
      const fill = isOut ? "#f43f5e" : "url(#barGrad)";
      return `<rect class="launch-bar" data-idx="${i}" x="${x}" y="${y}" width="${barW}" height="${Math.max(2, h)}" rx="4" fill="${fill}" style="cursor:pointer"/>`;
    })
    .join("");

  const maPath = yearly
    .map((d, i) => `${i === 0 ? "M" : "L"} ${xCenter(i)} ${yPos(d.moving_average)}`)
    .join(" ");

  const maDots = yearly
    .map(
      (d, i) =>
        `<circle cx="${xCenter(i)}" cy="${yPos(d.moving_average)}" r="3.5" fill="#f59e0b" stroke="#060b17" stroke-width="1"/>`
    )
    .join("");

  const step = Math.max(1, Math.ceil(yearly.length / 8));
  const xLabels = yearly
    .map((d, i) =>
      i % step === 0 || i === yearly.length - 1
        ? `<text x="${xCenter(i)}" y="${H - 14}" text-anchor="middle" fill="#93a4c7" font-size="11">${d.year}</text>`
        : ""
    )
    .join("");

  container.innerHTML = `
    <svg viewBox="0 0 ${W} ${H}">
      <defs>
        <linearGradient id="barGrad" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#38bdf8"/>
          <stop offset="100%" stop-color="#6366f1"/>
        </linearGradient>
      </defs>
      ${grid}
      <line x1="${pad.left}" y1="${pad.top}" x2="${pad.left}" y2="${H - pad.bottom}" stroke="rgba(147,164,199,0.35)"/>
      <line x1="${pad.left}" y1="${H - pad.bottom}" x2="${W - pad.right}" y2="${H - pad.bottom}" stroke="rgba(147,164,199,0.35)"/>
      ${bars}
      <path d="${maPath}" fill="none" stroke="#f59e0b" stroke-width="2.4" stroke-linecap="round"/>
      ${maDots}
      ${xLabels}
    </svg>
  `;

  container.querySelectorAll(".launch-bar").forEach((el) => {
    const d = yearly[Number(el.dataset.idx)];
    const isOut = outlierSet.has(d.year);
    el.addEventListener("mousemove", (evt) => {
      showTooltip(
        evt,
        `<strong>${d.year} год</strong><br/>
         Запусков: <span class="mono">${d.launch_count}</span><br/>
         Скользящее среднее: <span class="mono">${fmtNum(d.moving_average, 2)}</span>
         ${isOut ? '<br/><span style="color:#fda4af">Статистический выброс (IQR)</span>' : ""}`
      );
    });
    el.addEventListener("mouseleave", hideTooltip);
  });
}

/* ---------- Summary & Overview ---------- */
async function loadSummary() {
  try {
    const data = await apiFetch(`/api/summary?window=${state.maWindow}`);
    setApiStatus(true);
    state.summary = data;

    const counts = data.table_counts || {};
    const ap = data.approaches || {};
    const lch = data.launches || {};

    document.getElementById("kpiAsteroids").textContent = fmtNum(counts.asteroids ?? 0);
    document.getElementById("kpiHazardous").textContent = `Потенциально опасных (PHA): ${fmtNum(
      ap.hazardous_approaches ?? 0
    )}`;

    if (ap.min_distance_km !== null && ap.min_distance_km !== undefined) {
      document.getElementById("kpiMinDistance").textContent = `${fmtNum(ap.min_distance_km / 1_000_000, 2)} млн км`;
      document.getElementById("kpiClosestName").textContent = `Объект: ${
        ap.closest_approach ? ap.closest_approach.asteroid_name : "—"
      }`;
    } else {
      document.getElementById("kpiMinDistance").textContent = "—";
      document.getElementById("kpiClosestName").textContent = "Нет данных о сближениях";
    }

    document.getElementById("kpiLaunches").textContent = fmtNum(lch.total_launches ?? 0);
    document.getElementById("kpiPeakYear").textContent =
      lch.peak_year !== null && lch.peak_year !== undefined
        ? `Пиковый год: ${lch.peak_year} (${lch.peak_count} зап.)`
        : "Нет данных о запусках";

    document.getElementById("kpiApproaches").textContent = fmtNum(counts.approaches ?? 0);
    document.getElementById("kpiUpdatesMeta").textContent = `Записей в журнале: ${fmtNum(
      counts.data_updates ?? 0
    )} • APOD: ${fmtNum(counts.apod_entries ?? 0)}`;

    renderAsteroidScatterChart(data.approaches_series || []);
    renderLaunchesChart(
      data.launches_by_year || [],
      (lch.outliers && lch.outliers.outlier_indices) || []
    );
    renderAnalyticsStats(data);
    renderApod(data.apod_entries || []);

    const tgSub = document.getElementById("telegramStatusSub");
    tgSub.textContent = data.telegram_configured
      ? "Telegram Bot API настроен (переменные окружения найдены)"
      : "Telegram-токен не задан в .env — доступен тестовый режим (dry-run)";
  } catch (err) {
    showToast(`Ошибка загрузки сводки: ${err.message}`, "error");
  }
}

function renderAnalyticsStats(data) {
  const ap = data.approaches || {};
  const lch = data.launches || {};
  const apOut = ap.distance_outliers || {};
  const lchOut = lch.outliers || {};

  const topCountries =
    lch.top_countries && Object.keys(lch.top_countries).length
      ? Object.entries(lch.top_countries)
          .slice(0, 3)
          .map(([k, v]) => `${k} (${v})`)
          .join(", ")
      : "—";

  const tiles = [
    {
      label: "Средняя / медианная дистанция",
      val:
        ap.mean_distance_km != null
          ? `${fmtNum(ap.mean_distance_km / 1e6, 2)} / ${fmtNum(ap.median_distance_km / 1e6, 2)} млн км`
          : "—",
    },
    {
      label: "Выбросы дистанций (IQR)",
      val: `${fmtNum(apOut.outlier_count ?? 0)} (IQR: ${
        apOut.iqr != null ? `${fmtNum(apOut.iqr / 1e6, 2)} млн км` : "—"
      })`,
    },
    {
      label: "Среднее число запусков в год",
      val: lch.years_covered ? `${fmtNum(lch.mean_per_year, 2)} (${lch.min_year}–${lch.max_year})` : "—",
    },
    {
      label: "Выбросы запусков по годам (IQR)",
      val: `${fmtNum(lchOut.outlier_count ?? 0)} ${
        lchOut.lower_bound != null ? `[${fmtNum(lchOut.lower_bound, 1)} .. ${fmtNum(lchOut.upper_bound, 1)}]` : ""
      }`,
    },
    {
      label: "Топ стран / операторов",
      val: topCountries,
    },
    {
      label: "Ближайший пролёт (скорость)",
      val: ap.closest_approach
        ? `${ap.closest_approach.close_approach_date} • ${fmtNum(ap.closest_approach.relative_velocity_km_s, 2)} км/с`
        : "—",
    },
  ];

  document.getElementById("analyticsStatsGrid").innerHTML = tiles
    .map(
      (t) => `
      <div class="stat-tile">
        <div class="label">${escapeHtml(t.label)}</div>
        <div class="val mono">${escapeHtml(t.val)}</div>
      </div>`
    )
    .join("");
}

function renderApod(entries) {
  const box = document.getElementById("apodContainer");
  if (!entries.length) {
    box.innerHTML = `<div class="empty-state">Записей NASA APOD пока нет. Запустите обновление источника <code>nasa_apod</code>.</div>`;
    return;
  }
  box.innerHTML = entries
    .map((e) => {
      const thumb =
        e.media_type === "image"
          ? `<img src="${escapeHtml(e.url)}" alt="${escapeHtml(e.title)}" loading="lazy"/>`
          : `<div class="empty-state">Видео APOD</div>`;
      return `
        <article class="apod-card">
          ${thumb}
          <div>
            <div class="apod-title">${escapeHtml(e.title)}</div>
            <span class="badge badge-cyan">${escapeHtml(e.apod_date)}</span>
            <p class="apod-desc">${escapeHtml(e.explanation.slice(0, 190))}${
        e.explanation.length > 190 ? "..." : ""
      }</p>
            <a href="${escapeHtml(e.hdurl || e.url)}" target="_blank" rel="noopener">Открыть оригинал &rarr;</a>
          </div>
        </article>
      `;
    })
    .join("");
}

/* ---------- Tables ---------- */
async function loadAsteroids() {
  const search = document.getElementById("asteroidSearch").value.trim();
  const minDiam = document.getElementById("asteroidMinDiam").value;
  const hazardous = document.getElementById("asteroidOnlyHazardous").checked;

  const params = new URLSearchParams({ limit: "150" });
  if (search) params.set("search", search);
  if (minDiam) params.set("min_diameter", minDiam);
  if (hazardous) params.set("hazardous", "true");

  try {
    const data = await apiFetch(`/api/asteroids?${params.toString()}`);
    const tbody = document.getElementById("asteroidsTableBody");
    if (!data.items.length) {
      tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;color:var(--text-muted);padding:24px;">Астероиды не найдены.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.items
      .map((a) => {
        const diam =
          a.diameter_min_km != null && a.diameter_max_km != null
            ? `${fmtNum(a.diameter_min_km, 3)} – ${fmtNum(a.diameter_max_km, 3)}`
            : "—";
        const nameCell = a.nasa_jpl_url
          ? `<a href="${escapeHtml(a.nasa_jpl_url)}" target="_blank" rel="noopener">${escapeHtml(a.name)}</a>`
          : escapeHtml(a.name);
        const ap = a.closest_approach;
        return `
          <tr>
            <td class="mono">${escapeHtml(a.nasa_id)}</td>
            <td><strong>${nameCell}</strong></td>
            <td>${
              a.is_potentially_hazardous
                ? '<span class="badge badge-danger">PHA (опасен)</span>'
                : '<span class="badge badge-safe">Безопасный</span>'
            }</td>
            <td class="mono">${diam}</td>
            <td class="mono">${a.absolute_magnitude_h != null ? fmtNum(a.absolute_magnitude_h, 2) : "—"}</td>
            <td class="mono">${ap ? escapeHtml(ap.date) : "—"}</td>
            <td class="mono">${ap ? fmtNum(ap.miss_distance_km, 0) : "—"}</td>
            <td class="mono">${ap ? fmtNum(ap.relative_velocity_km_s, 2) : "—"}</td>
            <td><span class="badge badge-cyan">${escapeHtml(a.source_code || "—")}</span></td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    showToast(`Ошибка загрузки астероидов: ${err.message}`, "error");
  }
}

async function loadLaunches() {
  const search = document.getElementById("launchSearch").value.trim();
  const startYear = document.getElementById("launchStartYear").value;
  const endYear = document.getElementById("launchEndYear").value;

  const params = new URLSearchParams({ limit: "250" });
  if (search) params.set("search", search);
  if (startYear) params.set("start_year", startYear);
  if (endYear) params.set("end_year", endYear);

  try {
    const data = await apiFetch(`/api/launches?${params.toString()}`);
    const tbody = document.getElementById("launchesTableBody");
    if (!data.items.length) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:24px;">Космические запуски не найдены.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.items
      .map(
        (l) => `
        <tr>
          <td class="mono"><strong>${l.launch_year}</strong></td>
          <td class="mono">${escapeHtml(l.launch_date || "—")}</td>
          <td><strong>${escapeHtml(l.mission_name)}</strong></td>
          <td>${escapeHtml(l.country)}</td>
          <td>${escapeHtml(l.rocket || "—")}</td>
          <td>${l.outcome ? `<span class="badge badge-safe">${escapeHtml(l.outcome)}</span>` : "—"}</td>
          <td style="color:var(--text-muted);max-width:280px;">${escapeHtml(l.notes || "—")}</td>
        </tr>
      `
      )
      .join("");
  } catch (err) {
    showToast(`Ошибка загрузки запусков: ${err.message}`, "error");
  }
}

async function loadUpdates() {
  try {
    const data = await apiFetch("/api/updates?limit=30");
    const tbody = document.getElementById("updatesTableBody");
    if (!data.items.length) {
      tbody.innerHTML = `<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:24px;">История обновлений пуста.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.items
      .map((u) => {
        const badge =
          u.status === "success"
            ? '<span class="badge badge-safe">success</span>'
            : u.status === "partial"
            ? '<span class="badge badge-amber">partial</span>'
            : '<span class="badge badge-danger">failed</span>';
        return `
          <tr>
            <td class="mono">${escapeHtml(u.started_at)}</td>
            <td><strong>${escapeHtml(u.source_code)}</strong></td>
            <td>${badge}</td>
            <td class="mono">${u.records_fetched} / ${u.records_saved}</td>
            <td style="color:#fda4af;max-width:260px;word-break:break-word;">${escapeHtml(
              u.error_message || "—"
            )}</td>
          </tr>
        `;
      })
      .join("");
  } catch (err) {
    showToast(`Ошибка загрузки журнала: ${err.message}`, "error");
  }
}

async function loadErrorLogs() {
  const box = document.getElementById("errorLogBox");
  try {
    const data = await apiFetch("/api/errors?limit=40");
    if (!data.lines || !data.lines.length) {
      box.textContent = "Ошибок в logs/errors.log пока не зафиксировано.";
      return;
    }
    box.textContent = data.lines.join("\n");
  } catch (err) {
    box.textContent = `Не удалось загрузить logs/errors.log: ${err.message}`;
  }
}

/* ---------- Reports & Exports ---------- */
function initExportLinks() {
  const entities = [
    { id: "asteroids", title: "Астероиды (asteroids)", sub: "Каталог NEO, диаметры и опасность" },
    { id: "approaches", title: "Сближения (approaches)", sub: "Даты пролётов, дистанции и скорости" },
    { id: "launches", title: "Космические запуски (launches)", sub: "История миссий, ракет и стран" },
    { id: "apod", title: "Фото дня NASA (apod)", sub: "Описания и ссылки на снимки" },
  ];
  document.getElementById("exportGrid").innerHTML = entities
    .map(
      (e) => `
      <div class="export-item">
        <div>
          <strong>${e.title}</strong>
          <p class="card-sub">${e.sub}</p>
        </div>
        <div class="export-actions">
          <a class="btn btn-outline" href="${apiUrl(`/api/export/${e.id}?file_format=csv`)}">CSV</a>
          <a class="btn btn-outline" href="${apiUrl(`/api/export/${e.id}?file_format=json`)}">JSON</a>
        </div>
      </div>`
    )
    .join("");
}

function refreshReportImages() {
  const ts = Date.now();
  const map = [
    ["imgChartLaunches", "linkChartLaunches", "/reports/launches_by_year.png"],
    ["imgChartAsteroids", "linkChartAsteroids", "/reports/asteroid_distances.png"],
    ["imgChartMovingAvg", "linkChartMovingAvg", "/reports/launches_moving_average.png"],
  ];
  map.forEach(([imgId, linkId, path]) => {
    const full = `${apiUrl(path)}?t=${ts}`;
    document.getElementById(imgId).src = full;
    document.getElementById(linkId).href = full;
  });
}

/* ---------- Actions & Forms ---------- */
function initForms() {
  document.getElementById("apiDocsLink").href = apiUrl("/docs");
  document.getElementById("refreshErrorLogsBtn").addEventListener("click", loadErrorLogs);

  document.getElementById("maWindowSelect").addEventListener("change", (e) => {
    state.maWindow = Number(e.target.value);
    loadSummary();
  });

  ["asteroidSearch", "asteroidMinDiam", "asteroidOnlyHazardous"].forEach((id) => {
    document.getElementById(id).addEventListener("input", loadAsteroids);
    document.getElementById(id).addEventListener("change", loadAsteroids);
  });

  ["launchSearch", "launchStartYear", "launchEndYear"].forEach((id) => {
    document.getElementById(id).addEventListener("input", loadLaunches);
  });

  document.getElementById("regenReportsBtn").addEventListener("click", async (e) => {
    const btn = e.currentTarget;
    btn.disabled = true;
    btn.textContent = "Генерация...";
    try {
      await apiFetch("/api/reports/generate", {
        method: "POST",
        body: JSON.stringify({ window: state.maWindow }),
      });
      refreshReportImages();
      showToast("Все 3 графика Matplotlib успешно обновлены!", "success");
    } catch (err) {
      showToast(`Ошибка генерации графиков: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Перестроить все 3 графика";
    }
  });

  document.getElementById("updateForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const sources = fd.getAll("source");
    if (!sources.length) {
      showToast("Выберите хотя бы один источник данных.", "error");
      return;
    }
    const payload = {
      start_date: fd.get("start_date") || null,
      end_date: fd.get("end_date") || null,
      sources,
      use_cache: fd.get("use_cache") === "on",
    };

    const btn = document.getElementById("submitUpdateBtn");
    btn.disabled = true;
    btn.textContent = "Загрузка...";
    try {
      const res = await apiFetch("/api/update", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeAllModals();
      const ok = res.results.filter((r) => r.status === "success");
      const fail = res.results.filter((r) => r.status !== "success");
      if (ok.length) {
        const savedTotal = ok.reduce((acc, r) => acc + r.records_saved, 0);
        showToast(`Обновлено источников: ${ok.length}, новых записей: ${savedTotal}`, "success");
      }
      if (fail.length) {
        showToast(
          `Ошибки (${fail.map((f) => f.source_code).join(", ")}). Подробности в журнале ошибок.`,
          "error"
        );
      }
      await Promise.all([loadSummary(), loadAsteroids(), loadLaunches(), loadUpdates(), loadErrorLogs()]);
    } catch (err) {
      showToast(`Ошибка обновления: ${err.message}`, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Запустить обновление";
    }
  });

  document.getElementById("addAsteroidForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const numOrNull = (key) => {
      const v = fd.get(key);
      return v === null || v === "" ? null : Number(v);
    };
    const payload = {
      nasa_id: String(fd.get("nasa_id") || "").trim(),
      name: String(fd.get("name") || "").trim(),
      diameter_min_km: numOrNull("diameter_min_km"),
      diameter_max_km: numOrNull("diameter_max_km"),
      absolute_magnitude_h: numOrNull("absolute_magnitude_h"),
      is_potentially_hazardous: fd.get("is_potentially_hazardous") === "on",
      approach_date: fd.get("approach_date") || null,
      miss_distance_km: numOrNull("miss_distance_km"),
      relative_velocity_km_s: numOrNull("relative_velocity_km_s"),
    };
    try {
      const res = await apiFetch("/api/asteroids", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      e.target.reset();
      closeAllModals();
      showToast(
        `${res.created ? "Добавлен" : "Обновлён"} астероид «${res.name}»!`,
        "success"
      );
      await Promise.all([loadSummary(), loadAsteroids()]);
    } catch (err) {
      showToast(`Ошибка сохранения: ${err.message}`, "error");
    }
  });

  document.getElementById("addLaunchForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      mission_name: String(fd.get("mission_name") || "").trim(),
      launch_year: Number(fd.get("launch_year")),
      launch_date: fd.get("launch_date") || null,
      country: String(fd.get("country") || "").trim() || "Unknown",
      rocket: String(fd.get("rocket") || "").trim() || null,
      outcome: String(fd.get("outcome") || "").trim() || null,
      notes: String(fd.get("notes") || "").trim() || null,
    };
    try {
      const res = await apiFetch("/api/launches", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      e.target.reset();
      closeAllModals();
      showToast(`Запуск «${res.mission_name}» (${res.launch_year}) сохранён!`, "success");
      await Promise.all([loadSummary(), loadLaunches()]);
    } catch (err) {
      showToast(`Ошибка сохранения: ${err.message}`, "error");
    }
  });

  document.getElementById("notifyForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      max_distance_km: fd.get("max_distance_km") ? Number(fd.get("max_distance_km")) : null,
      min_diameter_km: fd.get("min_diameter_km") ? Number(fd.get("min_diameter_km")) : null,
      only_hazardous: fd.get("only_hazardous") === "on",
      include_notified: fd.get("include_notified") === "on",
      dry_run: fd.get("dry_run") === "on",
      send_telegram: fd.get("send_telegram") === "on",
    };
    const box = document.getElementById("notifyResults");
    try {
      const res = await apiFetch("/api/notify", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      if (!res.matched_count) {
        box.innerHTML = `<div class="empty-state">Сближений, подходящих под выбранные пороги, не найдено.</div>`;
        return;
      }
      const header = `<div class="badge badge-amber">Найдено сближений: ${res.matched_count}${
        res.sent_to_telegram ? ` • Отправлено в Telegram: ${res.sent_to_telegram}` : ""
      }</div>`;
      const errBlock = res.error
        ? `<div class="alert-item">Ошибка Telegram: ${escapeHtml(res.error)}</div>`
        : "";
      box.innerHTML =
        header +
        errBlock +
        res.messages.map((m) => `<div class="alert-item mono">${escapeHtml(m)}</div>`).join("");
    } catch (err) {
      showToast(`Ошибка проверки уведомлений: ${err.message}`, "error");
    }
  });
}

/* ---------- Bootstrap ---------- */
document.addEventListener("DOMContentLoaded", () => {
  initTabs();
  initModals();
  initExportLinks();
  initForms();
  refreshReportImages();
  checkApiHealth();
  loadSummary();
});
