const API_URL = (window.location.protocol.startsWith("http"))
    ? `${window.location.origin}/api`
    : "http://127.0.0.1:8000/api";

let scanInterval = null;
let catalogItems = [];
let searchDebounce = null;
let lastRoutes = [];
let lastClothData = null;
let routeSortBy = "profit"; // profit | percent

function renderItemInfo(item) {
    const icon = item.icon_url || `https://render.albiononline.com/v1/item/${item.item_id}.png?size=64`;
    const ruName = item.name_ru || item.name || item.item_id;
    const enName = (item.name_en && item.name_en !== ruName)
        ? item.name_en
        : ((item.item_id && item.item_id !== ruName) ? item.item_id : "");

    return `
        <div class="item-cell">
            <img class="item-icon" loading="lazy" src="${icon}" alt="${ruName}">
            <div class="item-names">
                <span class="item-name-ru">${ruName}</span>
                ${enName ? `<span class="item-name-en">${enName}</span>` : ""}
            </div>
        </div>
    `;
}

function formatEta(seconds) {
    if (seconds == null || Number.isNaN(seconds)) return "—";
    const s = Math.max(0, Math.round(seconds));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return m > 0 ? `${m}м ${r}с` : `${r}с`;
}

function switchTab(tab) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
        b.classList.toggle("active", b.dataset.tab === tab);
    });
    document.querySelectorAll(".tab-content").forEach((c) => c.classList.remove("active"));
    const panel = document.getElementById(`${tab}-tab`);
    if (panel) panel.classList.add("active");

    document.body.classList.toggle("tab-craft", tab === "craft");
    const shared = document.getElementById("sharedResults");
    if (shared) shared.style.display = tab === "craft" ? "none" : "";
}

async function loadLocations() {
    try {
        const res = await fetch(`${API_URL}/locations`);
        if (!res.ok) throw new Error(await res.text() || `HTTP ${res.status}`);
        const data = await res.json();

        const fromSelect = document.getElementById("fromLocation");
        const toSelect = document.getElementById("toLocation");

        fromSelect.innerHTML = '<option value="">Город покупки</option>';
        toSelect.innerHTML = '<option value="">Город продажи</option>';

        const fiberSelect = document.getElementById("fiberCity");
        const sellClothSelect = document.getElementById("sellCity");
        if (fiberSelect) fiberSelect.innerHTML = '<option value="">Город покупки хлопка</option>';
        if (sellClothSelect) sellClothSelect.innerHTML = '<option value="">Город продажи ткани</option>';

        data.locations.forEach((loc) => {
            const text = `${loc.name} (${loc.tax_rate}%)`;
            fromSelect.add(new Option(text, loc.id));
            toSelect.add(new Option(text, loc.id));
            if (fiberSelect && loc.name !== "Black Market") {
                fiberSelect.add(new Option(loc.name, loc.id));
                sellClothSelect.add(new Option(loc.name, loc.id));
            }
        });
        if (fiberSelect) fiberSelect.value = "4";
        if (sellClothSelect) sellClothSelect.value = "7";
    } catch (e) {
        console.error("Ошибка загрузки городов:", e);
    }
}

async function loadStats() {
    try {
        const res = await fetch(`${API_URL}/health`);
        if (!res.ok) throw new Error(await res.text() || `HTTP ${res.status}`);
        const data = await res.json();
        if (data.status === "ok") {
            document.getElementById("totalOrders").textContent = data.orders.toLocaleString();
        }
    } catch (e) {
        console.error("Ошибка статистики:", e);
    }
}

async function searchCatalogSuggestions(query) {
    const q = (query || "").trim();
    const list = document.getElementById("itemCatalogList");
    if (q.length < 2) {
        list.innerHTML = "";
        catalogItems = [];
        return;
    }
    try {
        const res = await fetch(`${API_URL}/items-catalog?q=${encodeURIComponent(q)}&limit=40`);
        const data = await res.json();
        if (!res.ok || !data.items) return;

        catalogItems = data.items;
        list.innerHTML = "";
        data.items.forEach((item) => {
            const option = document.createElement("option");
            option.value = item.name_ru;
            option.label = `${item.name_ru} / ${item.name_en} (${item.item_id})`;
            list.appendChild(option);
        });
    } catch (e) {
        console.error("Ошибка поиска каталога:", e);
    }
}

function onItemSearchInput(event) {
    const value = event.target.value;
    clearTimeout(searchDebounce);
    searchDebounce = setTimeout(() => searchCatalogSuggestions(value), 250);
}

function setRouteSortBy(by) {
    routeSortBy = by === "percent" ? "percent" : "profit";
    renderRoutesTable(lastRoutes);
}

function sortedRoutes(routes) {
    const list = [...(routes || [])];
    if (routeSortBy === "percent") {
        list.sort((a, b) => (b.roi || 0) - (a.roi || 0));
    } else {
        list.sort((a, b) => (b.profit_per_item || 0) - (a.profit_per_item || 0));
    }
    return list;
}

function renderRoutesTable(routes) {
    const resultsDiv = document.getElementById("results");
    if (!routes || routes.length === 0) {
        resultsDiv.innerHTML = '<div class="empty">Маршрутов не найдено. Запустите сканирование на вкладке «Сканирование».</div>';
        return;
    }

    const sorted = sortedRoutes(routes);
    const profitActive = routeSortBy === "profit" ? "active" : "";
    const percentActive = routeSortBy === "percent" ? "active" : "";

    let html = `<h3 class="section-title">Найдено маршрутов: ${sorted.length}</h3>`;
    html += `<div style="overflow-x:auto;"><table><thead><tr>
        <th>Предмет</th>
        <th>Купить в</th>
        <th>Продать в</th>
        <th>Цена покупки</th>
        <th>Цена продажи</th>
        <th class="sortable-col ${profitActive}" onclick="setRouteSortBy('profit')" title="Нажми, чтобы сортировать по прибыли/шт">Прибыль/шт</th>
        <th class="sortable-col col-percent ${percentActive}" onclick="setRouteSortBy('percent')" title="Нажми, чтобы сортировать по %">%</th>
        <th>Режим</th>
    </tr></thead><tbody>`;

    sorted.forEach((route) => {
        const mode = route.mode === "instant" ? "instant" : "listing";
        html += `<tr>
            <td>${renderItemInfo(route)}</td>
            <td><span class="city-badge">${route.from_city}</span></td>
            <td><span class="city-badge">${route.to_city}</span></td>
            <td>${route.buy_price.toLocaleString()}</td>
            <td>${route.sell_price.toLocaleString()}</td>
            <td class="profit">+${route.profit_per_item.toLocaleString()}</td>
            <td class="roi col-percent">${route.roi}%</td>
            <td>${mode}</td>
        </tr>`;
    });

    html += "</tbody></table></div>";
    resultsDiv.innerHTML = html;
}

async function searchRoutes() {
    const from = document.getElementById("fromLocation").value;
    const to = document.getElementById("toLocation").value;
    const resultsDiv = document.getElementById("results");

    if (!from || !to) {
        resultsDiv.innerHTML = '<div class="error">Выберите оба города</div>';
        return;
    }
    if (from === to) {
        resultsDiv.innerHTML = '<div class="error">Города должны быть разными</div>';
        return;
    }

    resultsDiv.innerHTML = '<div class="loading">Поиск маршрутов...</div>';

    try {
        const params = new URLSearchParams({
            from_location: from,
            to_location: to,
            limit: "100",
            sort_by: routeSortBy === "percent" ? "percent" : "profit",
        });
        const res = await fetch(`${API_URL}/transport-routes?${params}`);
        const data = await res.json();

        document.getElementById("totalRoutes").textContent = data.count;
        lastRoutes = data.routes || [];
        renderRoutesTable(lastRoutes);
    } catch (e) {
        resultsDiv.innerHTML = `<div class="error">Ошибка: ${e.message}</div>`;
    }
}

function formatApiDetail(detail) {
    if (detail == null || detail === "") return "Ошибка";
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
        return detail
            .map((d) => (typeof d === "string" ? d : d.msg || JSON.stringify(d)))
            .join("; ");
    }
    if (typeof detail === "object") {
        return detail.msg || detail.message || JSON.stringify(detail);
    }
    return String(detail);
}

function moneyOrDash(value) {
    if (value == null || value === "") return "—";
    return Number(value).toLocaleString();
}

function signedMoney(value) {
    if (value == null) return "—";
    const n = Number(value);
    const text = (n > 0 ? "+" : "") + n.toLocaleString();
    return `<span class="${n >= 0 ? "profit" : "loss"}">${text}</span>`;
}

/** Always round up so raw batch never runs short on lower materials. */
function ceilLowerNeeded(rawQty, rawPerCraft, lowerPerCraft) {
    const qty = Number(rawQty);
    const rawN = Number(rawPerCraft);
    const lowN = Number(lowerPerCraft);
    if (!(qty > 0) || !(rawN > 0) || !(lowN > 0)) return null;
    return Math.ceil((qty * lowN) / rawN);
}

function readRawQty() {
    const el = document.getElementById("rawQty");
    if (!el) return 0;
    const n = Number(el.value);
    return Number.isFinite(n) && n > 0 ? n : 0;
}

const REFINE_TREE_NOTES = {
    cloth: "Станок и ткань тиром ниже — только Lymhurst. Возврат 36.7% / 53.9% с фокусом.",
    planks: "Станок и доски тиром ниже — только Fort Sterling. Возврат 36.7% / 53.9% с фокусом.",
    metalbar: "Станок и слитки тиром ниже — только Thetford. Возврат 36.7% / 53.9% с фокусом.",
    leather: "Станок и кожа тиром ниже — только Martlock. Возврат 36.7% / 53.9% с фокусом.",
    stone: "Станок и блоки тиром ниже — только Bridgewatch. Зачар камня даёт 1/2/4/8 обычных блоков (без .4). Возврат 36.7% / 53.9%.",
};

function onRefineTreeChange() {
    const tree = document.getElementById("refineTree").value;
    const note = document.getElementById("craftNote");
    if (note) note.textContent = REFINE_TREE_NOTES[tree] || REFINE_TREE_NOTES.cloth;
    lastClothData = null;
    const resultsDiv = document.getElementById("craftResults");
    if (resultsDiv) {
        resultsDiv.innerHTML = '<p class="empty">Выбери города и нажми «Посчитать»</p>';
    }
}

async function searchCloth() {
    const tree = document.getElementById("refineTree").value || "cloth";
    const fiber = document.getElementById("fiberCity").value;
    const sell = document.getElementById("sellCity").value;
    const fee = document.getElementById("stationFee").value || "0";
    const resultsDiv = document.getElementById("craftResults");

    if (!fiber || !sell) {
        resultsDiv.innerHTML = '<div class="error">Выбери города покупки сырья и продажи</div>';
        return;
    }

    resultsDiv.innerHTML = '<div class="loading">Считаю переработку...</div>';

    try {
        const params = new URLSearchParams({
            raw_city: fiber,
            fiber_city: fiber,
            sell_city: sell,
            station_fee: fee,
        });
        const res = await fetch(`${API_URL}/refine/${encodeURIComponent(tree)}?${params}`);
        const data = await res.json();
        if (!res.ok) {
            lastClothData = null;
            resultsDiv.innerHTML = `<div class="error">${formatApiDetail(data.detail)}</div>`;
            return;
        }
        lastClothData = data;
        renderClothMatrix(data);
    } catch (e) {
        lastClothData = null;
        resultsDiv.innerHTML = `<div class="error">Ошибка: ${e && e.message ? e.message : String(e)}</div>`;
    }
}

function renderClothMatrix(data) {
    const resultsDiv = document.getElementById("craftResults");
    const rows = data.rows || [];
    if (!rows.length) {
        resultsDiv.innerHTML = '<div class="empty">Нет рецептов</div>';
        return;
    }

    const useFocus = !!document.getElementById("useFocus").checked;
    const rrr = useFocus ? data.rrr_focus : data.rrr_no_focus;
    const byKey = {};
    rows.forEach((row) => {
        byKey[`${row.tier}.${row.enchant}`] = row;
    });

    const tiers = [2, 3, 4, 5, 6, 7, 8];
    const maxEnch = data.max_enchant != null ? data.max_enchant : 4;
    const enchants = [];
    for (let e = 0; e <= maxEnch; e += 1) enchants.push(e);
    const label = data.label_ru || "Переработка";
    const refineCity = data.refine_city || "—";
    const isStone = !!data.is_stone;
    const rawQty = readRawQty();

    let html = `<div class="craft-matrix-head">
        <div>
            <strong>${label}</strong> · ${data.raw_city || data.fiber_city} → ${refineCity} → ${data.sell_city}
        </div>
        <div class="craft-matrix-sub">
            Профит за один крафт${isStone ? " (камень: выход 1/2/4/8 блоков)" : ""}.
            Продажа по листингу (sell), не мгновенка.
            Возврат ${rrr}%${useFocus ? " (фокус)" : ""}.
            Налог ${data.tax_rate}%. Станок ${data.station_fee}/100 питания.
            ${rawQty > 0 ? `Сырьё ${rawQty.toLocaleString()} → в клетках «↓» сколько нужно тиром ниже (ceil).` : ""}
            ${data.history_filled ? `Если живого ордера нет — подставлен средний из history (${data.history_filled}).` : ""}
        </div>
    </div>`;

    html += `<div class="craft-matrix-wrap"><table class="craft-matrix"><thead><tr>
        <th></th>
        ${tiers.map((t) => `<th>T${t}</th>`).join("")}
    </tr></thead><tbody>`;

    enchants.forEach((enchant) => {
        html += `<tr><th class="craft-ench">.${enchant}</th>`;
        tiers.forEach((tier) => {
            const row = byKey[`${tier}.${enchant}`];
            if (!row) {
                html += `<td class="craft-cell empty-cell">—</td>`;
                return;
            }
            const calc = useFocus ? row.focus : row.no_focus;
            const rawPrice = row.raw_price != null ? row.raw_price : row.fiber_price;
            const rawCount = row.raw_count != null ? row.raw_count : row.fiber_count;
            const rawSource = row.raw_source || row.fiber_source;
            const lowerNeed = ceilLowerNeeded(rawQty, rawCount, row.lower_count || 0);
            const lowerNeedHtml = lowerNeed != null
                ? `<div class="craft-lower">↓ ${lowerNeed.toLocaleString()}</div>`
                : "";
            if (!calc) {
                const miss = [];
                if (!rawPrice) miss.push("сырьё");
                if (row.lower_item_id && !row.lower_price) miss.push("ниже");
                if (!row.sell_price) miss.push("продажа");
                const tip = [
                    `Сырьё: ${moneyOrDash(rawPrice)} × ${rawCount}`,
                    row.lower_item_id
                        ? `Ниже ×${row.lower_count || 1}: ${moneyOrDash(row.lower_price)}`
                        : null,
                    lowerNeed != null ? `На ${rawQty.toLocaleString()} сырья нужно ниже: ${lowerNeed.toLocaleString()} (ceil)` : null,
                    `Продажа: ${moneyOrDash(row.sell_price)}${row.output_count > 1 ? ` ×${row.output_count}` : ""}`,
                    miss.length ? `Нет sell: ${miss.join(", ")}` : null,
                ].filter(Boolean).join("\n");
                html += `<td class="craft-cell empty-cell" title="${tip.replace(/"/g, "&quot;")}">
                    нет цены
                    ${miss.length ? `<span class="craft-miss">${miss.join(", ")}</span>` : ""}
                    ${lowerNeedHtml}
                </td>`;
                return;
            }
            const profitClass = calc.profit >= 0 ? "is-profit" : "is-loss";
            const histBits = [
                rawSource === "history" ? "сырьё≈history" : null,
                row.lower_source === "history" ? "ниже≈history" : null,
                row.sell_mode === "history" ? "продажа≈history" : null,
            ].filter(Boolean);
            const tip = [
                `${row.name_ru || row.label}`,
                `Сырьё: ${moneyOrDash(rawPrice)} × ${rawCount}${rawSource === "history" ? " (history)" : ""}`,
                row.lower_item_id
                    ? `Ниже (${refineCity}) ×${row.lower_count || 1}: ${moneyOrDash(row.lower_price)}${row.lower_source === "history" ? " (history)" : ""}`
                    : null,
                lowerNeed != null ? `На ${rawQty.toLocaleString()} сырья нужно ниже: ${lowerNeed.toLocaleString()} (ceil)` : null,
                `Продажа: ${moneyOrDash(row.sell_price)} ×${row.output_count || 1} (${row.sell_mode || "—"})`,
                `Материалы: ${moneyOrDash(calc.material_cost)}`,
                `Станок: ${moneyOrDash(calc.station_fee)}`,
            ].filter(Boolean).join("\n");
            const sign = calc.profit > 0 ? "+" : "";
            const outHint = row.output_count > 1 ? `<div class="craft-out">×${row.output_count}</div>` : "";
            html += `<td class="craft-cell ${profitClass}${histBits.length ? " is-history" : ""}" title="${tip.replace(/"/g, "&quot;")}">
                <div class="craft-profit">${sign}${Number(calc.profit).toLocaleString()}</div>
                <div class="craft-roi">${sign}${calc.roi}%</div>
                ${outHint}
                ${lowerNeedHtml}
                ${histBits.length ? `<div class="craft-hist">≈</div>` : ""}
            </td>`;
        });
        html += "</tr>";
    });

    html += "</tbody></table></div>";
    resultsDiv.innerHTML = html;
}

async function analyzeItem() {
    const searchValue = document.getElementById("itemSearch").value.trim();
    const resultsDiv = document.getElementById("results");

    if (!searchValue) {
        resultsDiv.innerHTML = '<div class="error">Введите название предмета или ID</div>';
        return;
    }

    const normalized = searchValue.toLowerCase();
    const resolved = catalogItems.find((item) =>
        item.item_id.toLowerCase() === normalized ||
        item.name_ru.toLowerCase() === normalized ||
        item.name_en.toLowerCase() === normalized
    );

    let itemId = resolved ? resolved.item_id : searchValue;
    if (!resolved) {
        try {
            const res = await fetch(`${API_URL}/items-resolve?q=${encodeURIComponent(searchValue)}`);
            if (res.ok) {
                const data = await res.json();
                itemId = data.item_id || itemId;
            }
        } catch (_) { /* keep typed value */ }
    }

    resultsDiv.innerHTML = '<div class="loading">Анализ цен...</div>';

    try {
        const res = await fetch(`${API_URL}/analyze-item/${encodeURIComponent(itemId)}`);
        const data = await res.json();

        if (res.ok && data.success) {
            displayItemResults(data);
            loadStats();
        } else {
            resultsDiv.innerHTML = `<div class="error">${data.detail || "Ошибка"}</div>`;
        }
    } catch (e) {
        resultsDiv.innerHTML = `<div class="error">Ошибка: ${e.message}</div>`;
    }
}

function displayItemResults(data) {
    const resultsDiv = document.getElementById("results");

    let html = '<h2 class="section-title">Предмет</h2>';
    html += renderItemInfo({
        item_id: data.item_id,
        name_ru: data.item_name_ru || data.item_name,
        name_en: data.item_name_en || data.item_id,
        icon_url: data.icon_url
    });

    if (data.prices && data.prices.length > 0) {
        html += '<h3 class="section-title">Цены в городах</h3>';
        html += "<div style=\"overflow-x:auto;\"><table><thead><tr><th>Город</th><th>Купить (sell min)</th><th>Продать (buy max)</th></tr></thead><tbody>";

        const sorted = [...data.prices].sort((a, b) => (a.sell_price || 0) - (b.sell_price || 0));
        sorted.forEach((p, i) => {
            const badge = i === 0 ? " best-buy" : "";
            html += `<tr><td>${p.city}${badge ? " *" : ""}</td>
                <td class="profit">${(p.sell_price || 0).toLocaleString()}</td>
                <td>${(p.buy_price || 0).toLocaleString()}</td></tr>`;
        });

        html += "</tbody></table></div>";
    }

    if (data.best_route) {
        const br = data.best_route;
        html += `<div class="best-route">
            <h3>Лучший маршрут</h3>
            <p><strong>${br.from_city}</strong> → <strong>${br.to_city}</strong><br>
            ${br.buy_price.toLocaleString()} → ${br.sell_price.toLocaleString()}<br>
            <span class="profit">+${br.profit_per_item.toLocaleString()}</span> (${br.roi}%)</p>
        </div>`;
    }

    if (data.routes && data.routes.length > 0) {
        html += `<h3 class="section-title">Все маршруты (${data.total_routes})</h3>`;
        html += "<div style=\"overflow-x:auto;\"><table><thead><tr><th>Откуда</th><th>Куда</th><th>Купить</th><th>Продать</th><th>Прибыль</th><th>%</th></tr></thead><tbody>";

        data.routes.forEach((r) => {
            html += `<tr>
                <td>${r.from_city}</td>
                <td>${r.to_city}</td>
                <td>${r.buy_price.toLocaleString()}</td>
                <td>${r.sell_price.toLocaleString()}</td>
                <td class="profit">+${r.profit_per_item.toLocaleString()}</td>
                <td class="roi">${r.roi}%</td>
            </tr>`;
        });

        html += "</tbody></table></div>";
    }

    resultsDiv.innerHTML = html;
    document.getElementById("totalRoutes").textContent = data.total_routes;
}

function renderScanProgress(p) {
    const scanBar = document.getElementById("scanBar");
    const scanText = document.getElementById("scanText");
    const percent = p.total > 0 ? Math.round((p.processed / p.total) * 100) : 0;
    scanBar.style.width = `${percent}%`;

    let errorDetailsHtml = "";
    if (p.errors > 0 && p.last_error) {
        errorDetailsHtml = `<div style="margin-top: 8px; padding: 8px 12px; background: rgba(239, 68, 68, 0.15); border: 1px solid rgba(239, 68, 68, 0.4); border-radius: 6px; color: #fca5a5; font-size: 0.9em; line-height: 1.4;">
            <strong>Последняя ошибка:</strong> ${p.last_error}
        </div>`;
    }

    scanText.innerHTML = `
        Обработано: ${p.processed}/${p.total} (${percent}%)<br>
        Текущий: ${p.current_item || "—"}<br>
        Оставшееся время: ${formatEta(p.eta_seconds)} · статус: ${p.status || "—"}<br>
        Цены пишутся всегда (и без профита перевозки) · 2+ города: ${p.found_routes} · ошибок: ${p.errors}
        ${errorDetailsHtml}
    `;
}

function setScanControls(running, canResume = false) {
    const scanBtn = document.getElementById("scanBtn");
    const freshBtn = document.getElementById("freshBtn");
    const stopBtn = document.getElementById("stopBtn");
    document.getElementById("scanStatus").style.display = "block";
    scanBtn.disabled = running;
    if (freshBtn) freshBtn.disabled = running;
    stopBtn.style.display = running ? "block" : "none";
    scanBtn.textContent = canResume && !running ? "Продолжить" : "Начать / Продолжить";
}

function stopProgressPolling() {
    if (scanInterval) {
        clearInterval(scanInterval);
        scanInterval = null;
    }
}

function startProgressPolling() {
    stopProgressPolling();
    scanInterval = setInterval(async () => {
        try {
            const res = await fetch(`${API_URL}/scan-progress`);
            const p = await res.json();
            renderScanProgress(p);

            const busy = p.running || p.status === "starting" || p.status === "stopping";
            const canResume = !!p.can_resume || (p.status === "stopped" && p.processed > 0 && p.processed < p.total);
            setScanControls(busy, canResume);

            if (p.status === "completed") {
                stopProgressPolling();
                setScanControls(false, false);
                document.getElementById("scanText").innerHTML +=
                    '<br><br><strong style="color:#00d4aa;">Сканирование завершено. Смотрите вкладку «Маршруты».</strong>';
                loadStats();
            } else if (p.status === "stopped" || p.status === "idle") {
                stopProgressPolling();
                setScanControls(false, canResume);
                loadStats();
            }
        } catch (e) {
            console.error("Ошибка прогресса скана:", e);
        }
    }, 1000);
}

async function startScan(fresh = false) {
    setScanControls(true, false);
    document.getElementById("scanText").textContent = fresh
        ? "Очистка кэша и новый скан..."
        : "Запуск / продолжение скана...";

    try {
        const res = await fetch(`${API_URL}/scan/start?fresh=${fresh ? "true" : "false"}`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) {
            throw new Error(data.detail || `HTTP ${res.status}`);
        }
        if (data.status === "already_running") {
            renderScanProgress(data.progress || {});
            startProgressPolling();
            return;
        }
        renderScanProgress(data.progress || {});
        if (data.mode === "resume") {
            document.getElementById("scanText").innerHTML +=
                `<br>Продолжение с позиции ${Number(data.resumed_from || 0).toLocaleString()}.`;
        } else if (data.cleared_orders != null) {
            document.getElementById("scanText").innerHTML +=
                `<br>Старый кэш очищен: ${Number(data.cleared_orders).toLocaleString()} ордеров.`;
        }
        loadStats();
        startProgressPolling();
    } catch (e) {
        setScanControls(false, false);
        document.getElementById("scanText").innerHTML = `<span style="color:#fca5a5;">Не удалось запустить: ${e.message}</span>`;
    }
}

async function stopScan() {
    document.getElementById("scanText").innerHTML +=
        '<br><br><strong style="color:#ff6b6b;">Остановка...</strong>';
    try {
        const res = await fetch(`${API_URL}/scan/stop`, { method: "POST" });
        const data = await res.json();
        renderScanProgress(data.progress || {});
        startProgressPolling();
    } catch (e) {
        console.error(e);
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const itemSearch = document.getElementById("itemSearch");
    itemSearch.addEventListener("keypress", (e) => {
        if (e.key === "Enter") analyzeItem();
    });
    itemSearch.addEventListener("input", onItemSearchInput);

    loadLocations();
    loadStats();

    fetch(`${API_URL}/scan-progress`)
        .then((r) => r.json())
        .then((data) => {
            const busy = data.running || data.status === "running" || data.status === "starting" || data.status === "stopping";
            const canResume = !!data.can_resume || (data.status === "stopped" && data.processed > 0 && data.processed < data.total);
            if (busy || data.processed > 0 || data.status === "stopped" || data.status === "completed") {
                renderScanProgress(data);
                setScanControls(busy, canResume);
            }
            if (busy) startProgressPolling();
        })
        .catch(() => {});

    setInterval(loadStats, 30000);
});
