const state = {
    data: null,
    type: "expense",
    editingId: null,
    editingLoanId: null,
    filters: {
        type: "all",
        category: "all"
    }
};

const money = new Intl.NumberFormat(
    "ru-RU",
    {
        minimumFractionDigits: 0,
        maximumFractionDigits: 2
    }
);

const colors = [
    "#62b589",
    "#d56b73",
    "#6fa7d8",
    "#d5b94f",
    "#a889bc",
    "#cf8a5f",
    "#7cab76",
    "#b77ca8"
];

const elements = {};
let activeDateInput = null;

function $(id) {
    return document.getElementById(id);
}

function initElements() {
    [
        "companyName",
        "balanceValue",
        "incomeValue",
        "expenseValue",
        "monthValue",
        "todayIncome",
        "todayExpense",
        "weekIncome",
        "weekExpense",
        "monthIncome",
        "monthExpense",
        "flowChart",
        "categoryChart",
        "balanceChart",
        "categoryBarsChart",
        "profitChart",
        "categoryLegend",
        "transactionsList",
        "typeFilter",
        "categoryFilter",
        "categoryFilterControl",
        "categoryFilterButton",
        "categoryFilterLabel",
        "categoryFilterMenu",
        "categoryFilterList",
        "entryOverlay",
        "entryForm",
        "entryModeLabel",
        "entryTitle",
        "entryClose",
        "modeIncome",
        "modeExpense",
        "amountInput",
        "categoryInput",
        "titleInput",
        "dateInput",
        "datePickerButton",
        "datePicker",
        "calendarPrev",
        "calendarNext",
        "calendarMonth",
        "calendarGrid",
        "calendarClear",
        "calendarToday",
        "saveEntryBtn",
        "deleteEntryBtn",
        "incomeBtn",
        "expenseBtn",
        "importBtn",
        "importFile",
        "importStatus",
        "loanDebtValue",
        "loanPaymentValue",
        "loanNextValue",
        "loanProgressValue",
        "loanForm",
        "loanTitleInput",
        "loanTypeInput",
        "loanPrincipalInput",
        "loanRemainingInput",
        "loanRateInput",
        "loanMonthsInput",
        "loanPaymentInput",
        "loanDueDayInput",
        "loanStatusInput",
        "loanNoteInput",
        "loanSaveBtn",
        "loanResetBtn",
        "loanDeleteBtn",
        "paymentAmountInput",
        "paymentDateInput",
        "paymentNoteInput",
        "loanPayBtn",
        "loansList",
        "fireworksCanvas"
    ].forEach((id) => {
        elements[id] = $(id);
    });
}

function formatMoney(value) {
    const currency = state.data?.currency || "";

    return `${money.format(Number(value || 0))} ${currency}`.trimEnd();
}

function signedMoney(type, value) {
    const sign = type === "income" ? "+" : "-";

    return `${sign}${formatMoney(value)}`;
}

function toIsoDate(date) {
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, "0");
    const day = String(date.getDate()).padStart(2, "0");

    return `${year}-${month}-${day}`;
}

function today() {
    return toIsoDate(new Date());
}

function parseIsoDate(value) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || "");

    if (!match) return null;

    const date = new Date(
        Number(match[1]),
        Number(match[2]) - 1,
        Number(match[3])
    );

    return Number.isNaN(date.getTime()) ? null : date;
}

function formatEntryDate(value) {
    const date = parseIsoDate(value);

    if (!date) return "";

    return [
        String(date.getDate()).padStart(2, "0"),
        String(date.getMonth() + 1).padStart(2, "0"),
        date.getFullYear()
    ].join(".");
}

function setDateValue(input, value) {
    input.dataset.isoDate = value || "";
    input.value = formatEntryDate(value);
}

function positionDatePicker() {
    if (elements.datePicker.hidden || !activeDateInput) return;

    const anchor = activeDateInput.getBoundingClientRect();
    const picker = elements.datePicker.getBoundingClientRect();
    const edge = 8;
    const left = Math.min(
        Math.max(anchor.left, edge),
        window.innerWidth - picker.width - edge
    );
    const roomBelow = window.innerHeight - anchor.bottom;
    const top = roomBelow >= picker.height + edge
        ? anchor.bottom + 6
        : Math.max(edge, anchor.top - picker.height - 6);

    elements.datePicker.style.left = `${left}px`;
    elements.datePicker.style.top = `${top}px`;
}

function renderDatePicker() {
    const year = Number(elements.datePicker.dataset.year);
    const month = Number(elements.datePicker.dataset.month);
    const selected = activeDateInput?.dataset.isoDate || "";
    const current = today();
    const monthTitle = new Intl.DateTimeFormat(
        "ru-RU",
        {month: "long", year: "numeric"}
    ).format(new Date(year, month, 1));
    const firstWeekday = (new Date(year, month, 1).getDay() + 6) % 7;
    const firstDate = new Date(year, month, 1 - firstWeekday);

    elements.calendarMonth.textContent = monthTitle.toUpperCase();
    elements.calendarGrid.replaceChildren();

    for (let index = 0; index < 42; index += 1) {
        const date = new Date(
            firstDate.getFullYear(),
            firstDate.getMonth(),
            firstDate.getDate() + index
        );
        const value = toIsoDate(date);
        const button = document.createElement("button");

        button.type = "button";
        button.className = "date-picker-day";
        button.textContent = String(date.getDate());
        button.dataset.date = value;
        button.title = "Выбрать дату: " + new Intl.DateTimeFormat("ru-RU", {dateStyle:"long"}).format(date);
        button.setAttribute(
            "aria-label",
            new Intl.DateTimeFormat("ru-RU", {dateStyle: "long"}).format(date)
        );
        button.classList.toggle("outside", date.getMonth() !== month);
        button.classList.toggle("today", value === current);
        button.classList.toggle("selected", value === selected);
        elements.calendarGrid.appendChild(button);
    }
}

function openDatePicker(input) {
    activeDateInput = input;

    const selected = parseIsoDate(activeDateInput.dataset.isoDate)
        || new Date();

    elements.datePicker.dataset.year = String(selected.getFullYear());
    elements.datePicker.dataset.month = String(selected.getMonth());
    elements.datePicker.hidden = false;
    renderDatePicker();
    positionDatePicker();
}

function closeDatePicker() {
    elements.datePicker.hidden = true;
}

function shiftCalendarMonth(offset) {
    const date = new Date(
        Number(elements.datePicker.dataset.year),
        Number(elements.datePicker.dataset.month) + offset,
        1
    );

    elements.datePicker.dataset.year = String(date.getFullYear());
    elements.datePicker.dataset.month = String(date.getMonth());
    renderDatePicker();
    positionDatePicker();
}

async function api(path, options = {}) {
    const response = await fetch(
        path,
        {
            headers: {
                "Content-Type": "application/json"
            },
            ...options
        }
    );

    if (!response.ok) {
        const detail=await response.json().catch(()=>({}));
        throw new Error(detail.error || `HTTP ${response.status}`);
    }

    return response.json();
}

async function loadFinance() {
    state.data = await api("/api/finance");

    render();
}

function render() {
    const data = state.data;

    if (!data) return;

    const periods = data.summary.periods;

    elements.companyName.textContent = data.company_name;
    window.dispatchEvent(new CustomEvent("financelan:transactions", {
        detail: {
            count: data.summary.transactions_count
        }
    }));

    elements.balanceValue.textContent =
        formatMoney(periods.all.balance);
    elements.incomeValue.textContent =
        formatMoney(periods.all.income);
    elements.expenseValue.textContent =
        formatMoney(periods.all.expense);
    elements.monthValue.textContent =
        formatMoney(periods.month.balance);

    elements.todayIncome.textContent =
        signedMoney("income", periods.today.income);
    elements.todayExpense.textContent =
        signedMoney("expense", periods.today.expense);
    elements.weekIncome.textContent =
        signedMoney("income", periods.week.income);
    elements.weekExpense.textContent =
        signedMoney("expense", periods.week.expense);
    elements.monthIncome.textContent =
        signedMoney("income", periods.month.income);
    elements.monthExpense.textContent =
        signedMoney("expense", periods.month.expense);

    renderCategories();
    renderTransactions();
    renderLoans();
    drawFlowChart();
    drawCategoryChart();
    drawBalanceChart();
    drawCategoryBarsChart();
    drawProfitChart();
}

function percent(value) {
    return `${Math.round(Number(value || 0) * 100)}%`;
}

function renderLoans() {
    const summary = state.data.loan_summary || {};
    const loans = state.data.loans || [];

    elements.loanDebtValue.textContent =
        formatMoney(summary.remaining);
    elements.loanPaymentValue.textContent =
        formatMoney(summary.payment);
    elements.loanNextValue.textContent =
        summary.next_due || "-";
    elements.loanProgressValue.textContent =
        percent(summary.progress);

    elements.loansList.innerHTML = "";

    if (!loans.length) {
        elements.loansList.innerHTML =
            `<div class="empty-list">Кредитов пока нет. Добавь ипотеку, кредитку или рассрочку.</div>`;

        return;
    }

    loans.forEach((loan) => {
        const lastPayment =
            Array.isArray(loan.payments) && loan.payments.length
                ? loan.payments[0]
                : null;
        const paidAmount = Math.max(
            0,
            Number(loan.principal || 0) - Number(loan.remaining || 0)
        );
        const paymentCount =
            Array.isArray(loan.payments)
                ? loan.payments.length
                : 0;
        const moneyCells =
            loan.type === "simple"
                ? `
                    <span>Всего<b>${formatMoney(loan.principal)}</b></span>
                    <span>Осталось<b>${formatMoney(loan.remaining)}</b></span>
                    <span>Внесено<b>${formatMoney(paidAmount)}</b></span>
                    <span>Платежей<b>${paymentCount}</b></span>
                `
                : `
                    <span>Осталось<b>${formatMoney(loan.remaining)}</b></span>
                    <span>Платёж<b>${formatMoney(loan.payment)}</b></span>
                    <span>Ставка<b>${Number(loan.annual_rate || 0)}%</b></span>
                    <span>Платежей<b>${loan.payments_left || 0}</b></span>
                `;

        const row = document.createElement("div");
        row.className =
            `loan-row ${loan.status === "closed" ? "closed" : ""}`;
        row.dataset.id = loan.id;

        row.innerHTML = `
            <div class="loan-row-head">
                <div class="loan-title">${escapeText(loan.title)}</div>
                <div class="loan-type">
                    ${
                        loan.type === "mortgage"
                            ? "ИПОТЕКА"
                            : loan.type === "simple"
                                ? "ПРОСТОЙ"
                                : "КРЕДИТ"
                    }
                </div>
            </div>
            <div class="loan-money">
                ${moneyCells}
            </div>
            <div class="loan-progress">
                <span style="width:${percent(loan.progress)}"></span>
            </div>
            <div class="loan-meta">
                <span>next: ${loan.next_due || "-"}</span>
                <span>${loan.status === "closed" ? "closed" : "active"}</span>
                ${
                    lastPayment
                        ? `<span class="loan-last-payment">last: ${lastPayment.date} / ${formatMoney(lastPayment.amount)}</span>`
                        : ""
                }
            </div>
        `;

        row.addEventListener("click", () => {
            openLoanEditor(loan);
        });

        elements.loansList.appendChild(row);
    });
}

function renderCategories() {
    const selected = elements.categoryFilter.value || "all";
    const entrySelected = elements.categoryInput.value || "Прочее";

    elements.categoryFilter.innerHTML =
        `<option value="all">ВСЕ КАТЕГОРИИ</option>`;

    elements.categoryInput.innerHTML = "";

    state.data.categories.forEach((category) => {
        const option = document.createElement("option");
        option.value = category;
        option.textContent = category.toUpperCase();
        elements.categoryFilter.appendChild(option);

        const entryOption = document.createElement("option");
        entryOption.value = category;
        entryOption.textContent = category;
        elements.categoryInput.appendChild(entryOption);
    });

    elements.categoryFilter.value =
        state.data.categories.includes(selected)
            ? selected
            : "all";

    renderCategoryFilterMenu();

    elements.categoryInput.value =
        state.data.categories.includes(entrySelected)
            ? entrySelected
            : "Прочее";
}

function closeCategoryFilterMenu() {
    elements.categoryFilterMenu.hidden = true;
    elements.categoryFilterButton.setAttribute("aria-expanded", "false");
}

function renderCategoryFilterMenu() {
    const selected = elements.categoryFilter.value || "all";
    const selectedOption = Array.from(elements.categoryFilter.options)
        .find((option) => option.value === selected);

    elements.categoryFilterLabel.textContent =
        selectedOption?.textContent || "ВСЕ КАТЕГОРИИ";
    elements.categoryFilterList.innerHTML = "";

    Array.from(elements.categoryFilter.options).forEach((option) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "ui-dropdown__item";
        button.textContent = option.textContent;
        button.dataset.value = option.value;
        button.title = "Категория: " + option.textContent;
        button.setAttribute("role", "option");
        button.setAttribute("aria-selected", String(option.value === selected));
        button.classList.toggle("is-active", option.value === selected);
        button.addEventListener("click", () => {
            elements.categoryFilter.value = option.value;
            elements.categoryFilter.dispatchEvent(new Event("change"));
            renderCategoryFilterMenu();
            closeCategoryFilterMenu();
        });
        elements.categoryFilterList.appendChild(button);
    });
}

function filteredTransactions() {
    return state.data.transactions.filter((item) => {
        const typeOk =
            state.filters.type === "all"
            || item.type === state.filters.type;

        const categoryOk =
            state.filters.category === "all"
            || item.category === state.filters.category;

        return typeOk && categoryOk;
    });
}

function renderTransactions() {
    const list = filteredTransactions();

    elements.transactionsList.innerHTML = "";

    if (!list.length) {
        elements.transactionsList.innerHTML =
            `<div class="empty-list">Пока пусто. Деньги ещё не успели проебаться.</div>`;

        return;
    }

    list.forEach((item) => {
        const row = document.createElement("div");
        row.className = "transaction-row";
        row.dataset.id = item.id;

        row.innerHTML = `
            <div class="tx-date">${item.date}</div>
            <div class="tx-type ${item.type}">
                ${item.type === "income" ? "ДОХОД" : "РАСХОД"}
            </div>
            <div class="tx-title">${escapeText(item.title)}</div>
            <div class="tx-category">${escapeText(item.category)}</div>
            <div class="tx-amount ${item.type}">
                ${signedMoney(item.type, item.amount)}
            </div>
        `;

        row.addEventListener("click", () => {
            openEditor(item);
        });

        elements.transactionsList.appendChild(row);
    });
}

function escapeText(value) {
    return String(value || "")
        .replaceAll("&", "&amp;")
        .replaceAll("<", "&lt;")
        .replaceAll(">", "&gt;")
        .replaceAll("\"", "&quot;");
}

function setupCanvas(canvas) {
    const rect = canvas.getBoundingClientRect();
    const scale = window.devicePixelRatio || 1;

    canvas.width = rect.width * scale;
    canvas.height = rect.height * scale;

    const ctx = canvas.getContext("2d");
    ctx.setTransform(scale, 0, 0, scale, 0, 0);

    return {
        ctx,
        width: rect.width,
        height: rect.height
    };
}

function drawGrid(ctx, width, height, padding) {
    ctx.strokeStyle = "rgba(255,255,255,.06)";
    ctx.lineWidth = 1;

    for (let i = 0; i <= 4; i++) {
        const y = padding + ((height - padding * 2) / 4) * i;

        ctx.beginPath();
        ctx.moveTo(padding, y);
        ctx.lineTo(width - padding, y);
        ctx.stroke();
    }
}

function drawFlowChart() {
    const rows = state.data.summary.by_day;
    const {ctx, width, height} =
        setupCanvas(elements.flowChart);
    const padding = 34;

    ctx.clearRect(0, 0, width, height);
    drawGrid(ctx, width, height, padding);

    if (!rows.length) {
        drawEmptyChart(ctx, width, height, "НЕТ ДАННЫХ");
        return;
    }

    const max = Math.max(
        1,
        ...rows.map((row) => Math.max(row.income, row.expense))
    );

    const step =
        rows.length > 1
            ? (width - padding * 2) / (rows.length - 1)
            : 1;

    drawLine(ctx, rows, "income", "#62b589", max, padding, step, height);
    drawLine(ctx, rows, "expense", "#d56b73", max, padding, step, height);

    ctx.fillStyle = "#6b7280";
    ctx.font = "11px \"Segoe UI\", sans-serif";
    ctx.fillText("+ ДОХОДЫ", padding, 16);
    ctx.fillText("- РАСХОДЫ", padding + 90, 16);
}

function drawLine(ctx, rows, field, color, max, padding, step, height) {
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.shadowColor = color;
    ctx.shadowBlur = 0;
    ctx.beginPath();

    rows.forEach((row, index) => {
        const x = padding + step * index;
        const y =
            height - padding
            - (row[field] / max) * (height - padding * 2);

        if (index === 0) {
            ctx.moveTo(x, y);
        } else {
            ctx.lineTo(x, y);
        }
    });

    ctx.stroke();
    ctx.shadowBlur = 0;

    rows.forEach((row, index) => {
        const x = padding + step * index;
        const y =
            height - padding
            - (row[field] / max) * (height - padding * 2);

        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(x, y, 4, 0, Math.PI * 2);
        ctx.fill();
    });
}

function drawCategoryChart() {
    const rows = state.data.summary.by_category;
    const {ctx, width, height} =
        setupCanvas(elements.categoryChart);

    ctx.clearRect(0, 0, width, height);
    elements.categoryLegend.innerHTML = "";

    if (!rows.length) {
        drawEmptyChart(ctx, width, height, "РАСХОДОВ НЕТ");
        return;
    }

    const total = rows.reduce(
        (sum, row) => sum + row.amount,
        0
    );

    const radius = Math.min(width, height) / 2 - 12;
    const centerX = width / 2;
    const centerY = height / 2;

    let start = -Math.PI / 2;

    rows.forEach((row, index) => {
        const angle = (row.amount / total) * Math.PI * 2;
        const color = colors[index % colors.length];

        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.fillStyle = color;
        ctx.arc(centerX, centerY, radius, start, start + angle);
        ctx.closePath();
        ctx.fill();

        start += angle;

        addLegend(row, color);
    });

    ctx.beginPath();
    ctx.fillStyle = "rgba(5,10,25,.92)";
    ctx.arc(centerX, centerY, radius * .55, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#ffffff";
    ctx.font = "900 20px \"Segoe UI\", sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(formatMoney(total), centerX, centerY + 7);
    ctx.textAlign = "left";
}

function drawBalanceChart() {
    const rows = state.data.summary.by_day;
    const {ctx, width, height} =
        setupCanvas(elements.balanceChart);
    const padding = 34;

    ctx.clearRect(0, 0, width, height);
    drawGrid(ctx, width, height, padding);

    if (!rows.length) {
        drawEmptyChart(ctx, width, height, "НЕТ ДАННЫХ");
        return;
    }

    let balance = 0;
    const points = rows.map((row) => {
        balance += row.income - row.expense;

        return {
            date: row.date,
            value: balance
        };
    });

    const min = Math.min(
        0,
        ...points.map((point) => point.value)
    );
    const max = Math.max(
        1,
        ...points.map((point) => point.value)
    );
    const range = max - min || 1;
    const step =
        points.length > 1
            ? (width - padding * 2) / (points.length - 1)
            : 1;

    const toY = (value) =>
        height - padding
        - ((value - min) / range) * (height - padding * 2);

    const zeroY = toY(0);

    ctx.strokeStyle = "rgba(255,255,255,.18)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padding, zeroY);
    ctx.lineTo(width - padding, zeroY);
    ctx.stroke();

    ctx.beginPath();
    points.forEach((point, index) => {
        const x = padding + step * index;
        const y = toY(point.value);

        if (index === 0) {
            ctx.moveTo(x, y);
        } else {
            ctx.lineTo(x, y);
        }
    });

    ctx.lineTo(width - padding, height - padding);
    ctx.lineTo(padding, height - padding);
    ctx.closePath();

    const gradient = ctx.createLinearGradient(0, padding, 0, height);
    gradient.addColorStop(0, "rgba(0,255,157,.22)");
    gradient.addColorStop(1, "rgba(0,255,157,0)");
    ctx.fillStyle = gradient;
    ctx.fill();

    ctx.beginPath();
    points.forEach((point, index) => {
        const x = padding + step * index;
        const y = toY(point.value);

        if (index === 0) {
            ctx.moveTo(x, y);
        } else {
            ctx.lineTo(x, y);
        }
    });

    ctx.strokeStyle = "#62b589";
    ctx.lineWidth = 3;
    ctx.shadowColor = "#62b589";
    ctx.shadowBlur = 0;
    ctx.stroke();
    ctx.shadowBlur = 0;

    const last = points[points.length - 1];

    ctx.fillStyle = "#ffffff";
    ctx.font = "900 14px \"Segoe UI\", sans-serif";
    ctx.fillText(
        formatMoney(last.value),
        padding,
        18
    );
}

function drawCategoryBarsChart() {
    const rows = state.data.summary.by_category.slice(0, 8);
    const {ctx, width, height} =
        setupCanvas(elements.categoryBarsChart);
    const padding = 20;

    ctx.clearRect(0, 0, width, height);

    if (!rows.length) {
        drawEmptyChart(ctx, width, height, "РАСХОДОВ НЕТ");
        return;
    }

    const max = Math.max(
        1,
        ...rows.map((row) => row.amount)
    );
    const rowHeight = (height - padding * 2) / rows.length;
    const labelWidth = Math.min(128, width * .36);
    const barMax = width - labelWidth - padding * 2;

    rows.forEach((row, index) => {
        const y = padding + rowHeight * index + rowHeight * .22;
        const barHeight = Math.max(10, rowHeight * .48);
        const barWidth = (row.amount / max) * barMax;
        const color = colors[index % colors.length];

        ctx.fillStyle = "#9ca3af";
        ctx.font = "800 11px \"Segoe UI\", sans-serif";
        ctx.fillText(
            trimLabel(row.category, 15),
            padding,
            y + barHeight - 2
        );

        ctx.fillStyle = "rgba(255,255,255,.06)";
        roundedRect(
            ctx,
            labelWidth,
            y,
            barMax,
            barHeight,
            8
        );
        ctx.fill();

        ctx.fillStyle = color;
        ctx.shadowColor = color;
        ctx.shadowBlur = 0;
        roundedRect(
            ctx,
            labelWidth,
            y,
            barWidth,
            barHeight,
            8
        );
        ctx.fill();
        ctx.shadowBlur = 0;

        ctx.fillStyle = "#ffffff";
        ctx.font = "900 11px \"Segoe UI\", sans-serif";
        ctx.textAlign = "right";
        ctx.fillText(
            formatMoney(row.amount),
            width - padding,
            y + barHeight - 2
        );
        ctx.textAlign = "left";
    });
}

function drawProfitChart() {
    const rows = state.data.summary.by_day.slice(-12);
    const {ctx, width, height} =
        setupCanvas(elements.profitChart);
    const padding = 34;

    ctx.clearRect(0, 0, width, height);
    drawGrid(ctx, width, height, padding);

    if (!rows.length) {
        drawEmptyChart(ctx, width, height, "НЕТ ДАННЫХ");
        return;
    }

    const max = Math.max(
        1,
        ...rows.map((row) =>
            Math.max(
                row.income,
                row.expense,
                Math.abs(row.income - row.expense)
            )
        )
    );

    const groupWidth = (width - padding * 2) / rows.length;
    const barWidth = Math.max(4, groupWidth * .18);

    rows.forEach((row, index) => {
        const x = padding + groupWidth * index + groupWidth * .22;
        const base = height - padding;
        const incomeH = (row.income / max) * (height - padding * 2);
        const expenseH = (row.expense / max) * (height - padding * 2);
        const profit = row.income - row.expense;
        const profitH = (Math.abs(profit) / max) * (height - padding * 2);

        drawBar(ctx, x, base - incomeH, barWidth, incomeH, "#62b589");
        drawBar(ctx, x + barWidth + 3, base - expenseH, barWidth, expenseH, "#d56b73");
        drawBar(
            ctx,
            x + (barWidth + 3) * 2,
            base - profitH,
            barWidth,
            profitH,
            profit >= 0 ? "#6fa7d8" : "#d5b94f"
        );
    });

    ctx.fillStyle = "#6b7280";
    ctx.font = "11px \"Segoe UI\", sans-serif";
    ctx.fillText("+ IN", padding, 16);
    ctx.fillText("- OUT", padding + 52, 16);
    ctx.fillText("= LEFT", padding + 112, 16);
}

function drawBar(ctx, x, y, width, height, color) {
    ctx.fillStyle = color;
    ctx.shadowColor = color;
    ctx.shadowBlur = 0;
    roundedRect(ctx, x, y, width, Math.max(2, height), 6);
    ctx.fill();
    ctx.shadowBlur = 0;
}

function roundedRect(ctx, x, y, width, height, radius) {
    const r = Math.min(radius, width / 2, height / 2);

    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + width - r, y);
    ctx.quadraticCurveTo(x + width, y, x + width, y + r);
    ctx.lineTo(x + width, y + height - r);
    ctx.quadraticCurveTo(x + width, y + height, x + width - r, y + height);
    ctx.lineTo(x + r, y + height);
    ctx.quadraticCurveTo(x, y + height, x, y + height - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
}

function trimLabel(text, maxLength) {
    const value = String(text || "");

    if (value.length <= maxLength) {
        return value;
    }

    return `${value.slice(0, maxLength - 1)}…`;
}

function addLegend(row, color) {
    const div = document.createElement("div");
    div.className = "legend-row";
    div.innerHTML = `
        <span class="legend-dot" style="background:${color}"></span>
        <span>${escapeText(row.category)}</span>
        <b>${formatMoney(row.amount)}</b>
    `;

    elements.categoryLegend.appendChild(div);
}

function drawEmptyChart(ctx, width, height, text) {
    ctx.fillStyle = "#6b7280";
    ctx.font = "900 16px \"Segoe UI\", sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(text, width / 2, height / 2);
    ctx.textAlign = "left";
}

function setMode(type) {
    state.type = type;

    elements.modeIncome.classList.toggle(
        "active",
        type === "income"
    );
    elements.modeExpense.classList.toggle(
        "active",
        type === "expense"
    );

    elements.entryModeLabel.textContent =
        type === "income" ? "ДОХОД" : "РАСХОД";

    elements.saveEntryBtn.textContent =
        type === "income"
            ? "ЗАПИСАТЬ ДОХОД"
            : "ЗАПИСАТЬ РАСХОД";
}

function openEditor(item = null, type = "expense") {
    state.editingId = item?.id || null;

    elements.entryForm.classList.toggle(
        "editing",
        Boolean(item)
    );

    elements.entryTitle.textContent =
        item ? "РЕДАКТИРОВАТЬ ОПЕРАЦИЮ" : "НОВАЯ ОПЕРАЦИЯ";

    setMode(item?.type || type);

    elements.amountInput.value = item?.amount || "";
    const fallbackCategory = state.data.categories.includes("Прочее")
        ? "Прочее"
        : state.data.categories[0] || "";
    elements.categoryInput.value = item?.category || fallbackCategory;
    elements.titleInput.value = item?.title || "";
    setDateValue(elements.dateInput, item?.date || today());

    elements.entryOverlay.classList.add("open");
    elements.amountInput.focus();
}

function closeEditor() {
    closeDatePicker();
    elements.entryOverlay.classList.remove("open");
    elements.entryForm.reset();
    setDateValue(elements.dateInput, "");
    state.editingId = null;
}

function syncLoanTypeMode() {
    elements.loanForm.classList.toggle(
        "simple-loan",
        elements.loanTypeInput.value === "simple"
    );
}

function openLoanEditor(loan = null) {
    state.editingLoanId = loan?.id || null;

    elements.loanForm.classList.toggle(
        "editing",
        Boolean(loan)
    );

    elements.loanTitleInput.value = loan?.title || "";
    elements.loanTypeInput.value = loan?.type || "simple";
    elements.loanPrincipalInput.value = loan?.principal || "";
    elements.loanRemainingInput.value = loan?.remaining || "";
    elements.loanRateInput.value = loan?.annual_rate || "";
    elements.loanMonthsInput.value = loan?.months || "";
    elements.loanPaymentInput.value = loan?.payment || "";
    elements.loanDueDayInput.value = loan?.due_day || 1;
    elements.loanStatusInput.value = loan?.status || "active";
    elements.loanNoteInput.value = loan?.note || "";
    elements.paymentAmountInput.value = "";
    setDateValue(elements.paymentDateInput, today());
    elements.paymentNoteInput.value = "";
    syncLoanTypeMode();

    elements.loanSaveBtn.textContent =
        loan ? "UPDATE CREDIT" : "SAVE CREDIT";
}

function resetLoanForm() {
    state.editingLoanId = null;
    elements.loanForm.reset();
    elements.loanTypeInput.value = "simple";
    elements.loanDueDayInput.value = 1;
    elements.loanStatusInput.value = "active";
    elements.paymentAmountInput.value = "";
    setDateValue(elements.paymentDateInput, today());
    elements.paymentNoteInput.value = "";
    elements.loanForm.classList.remove("editing");
    syncLoanTypeMode();
    elements.loanSaveBtn.textContent = "SAVE CREDIT";
}

function launchFireworks() {
    const canvas = elements.fireworksCanvas;
    const ctx = canvas.getContext("2d");
    const scale = window.devicePixelRatio || 1;
    const particles = [];
    const colors = [
        "#00ff9d",
        "#38bdf8",
        "#facc15",
        "#ff4d6d",
        "#c084fc",
        "#ffffff"
    ];

    let start = performance.now();
    let lastBurst = 0;

    function resize() {
        canvas.width = window.innerWidth * scale;
        canvas.height = window.innerHeight * scale;
        ctx.setTransform(scale, 0, 0, scale, 0, 0);
    }

    function burst(x, y) {
        for (let i = 0; i < 72; i += 1) {
            const angle = Math.random() * Math.PI * 2;
            const speed = 2 + Math.random() * 7;

            particles.push({
                x,
                y,
                vx: Math.cos(angle) * speed,
                vy: Math.sin(angle) * speed,
                life: 1,
                decay: .012 + Math.random() * .018,
                size: 2 + Math.random() * 3,
                color: colors[
                    Math.floor(Math.random() * colors.length)
                ]
            });
        }
    }

    function frame(now) {
        const elapsed = now - start;

        ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
        ctx.globalCompositeOperation = "lighter";

        if (now - lastBurst > 260 && elapsed < 2500) {
            lastBurst = now;
            burst(
                window.innerWidth * (.15 + Math.random() * .7),
                window.innerHeight * (.18 + Math.random() * .55)
            );
        }

        particles.forEach((particle) => {
            particle.x += particle.vx;
            particle.y += particle.vy;
            particle.vy += .055;
            particle.vx *= .988;
            particle.vy *= .988;
            particle.life -= particle.decay;

            ctx.globalAlpha = Math.max(0, particle.life);
            ctx.fillStyle = particle.color;
            ctx.beginPath();
            ctx.arc(
                particle.x,
                particle.y,
                particle.size,
                0,
                Math.PI * 2
            );
            ctx.fill();
        });

        for (let i = particles.length - 1; i >= 0; i -= 1) {
            if (particles[i].life <= 0) {
                particles.splice(i, 1);
            }
        }

        ctx.globalAlpha = 1;
        ctx.globalCompositeOperation = "source-over";

        if (elapsed < 4200 || particles.length) {
            requestAnimationFrame(frame);
        } else {
            canvas.classList.remove("active");
            ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
        }
    }

    resize();
    canvas.classList.add("active");
    burst(window.innerWidth / 2, window.innerHeight * .34);
    requestAnimationFrame(frame);
}

async function saveLoan(event) {
    event.preventDefault();

    const payload = {
        title: elements.loanTitleInput.value,
        type: elements.loanTypeInput.value,
        principal: elements.loanPrincipalInput.value,
        remaining: elements.loanRemainingInput.value,
        annual_rate: elements.loanRateInput.value,
        months: elements.loanMonthsInput.value,
        payment: elements.loanPaymentInput.value,
        due_day: elements.loanDueDayInput.value,
        status: elements.loanStatusInput.value,
        note: elements.loanNoteInput.value
    };

    let savedLoan;

    if (state.editingLoanId) {
        savedLoan = await api(
            `/api/loans/${state.editingLoanId}`,
            {
                method: "PUT",
                body: JSON.stringify(payload)
            }
        );
    } else {
        savedLoan = await api(
            "/api/loans",
            {
                method: "POST",
                body: JSON.stringify(payload)
            }
        );
    }

    resetLoanForm();
    await loadFinance();

    if (
        savedLoan.status === "closed"
        || Number(savedLoan.remaining || 0) <= 0
    ) {
        launchFireworks();
    }
}

async function deleteLoan() {
    if (!state.editingLoanId) return;

    await api(
        `/api/loans/${state.editingLoanId}`,
        {
            method: "DELETE"
        }
    );

    resetLoanForm();
    await loadFinance();
}

async function addLoanPayment() {
    if (!state.editingLoanId) return;

    const payload = {
        amount: elements.paymentAmountInput.value,
        date: elements.paymentDateInput.dataset.isoDate || today(),
        note: elements.paymentNoteInput.value
    };

    const result = await api(
        `/api/loans/${state.editingLoanId}/payments`,
        {
            method: "POST",
            body: JSON.stringify(payload)
        }
    );

    await loadFinance();

    const refreshed = (state.data.loans || []).find(
        (loan) => loan.id === state.editingLoanId
    );

    if (refreshed) {
        openLoanEditor(refreshed);
    } else {
        resetLoanForm();
    }

    if (
        result.loan?.status === "closed"
        || Number(result.loan?.remaining || 0) <= 0
    ) {
        launchFireworks();
    }
}

async function saveEntry(event) {
    event.preventDefault();

    const payload = {
        type: state.type,
        amount: elements.amountInput.value,
        category: elements.categoryInput.value,
        title: elements.titleInput.value,
        date: elements.dateInput.dataset.isoDate
    };

    if (state.editingId) {
        await api(
            `/api/transactions/${state.editingId}`,
            {
                method: "PUT",
                body: JSON.stringify(payload)
            }
        );
    } else {
        await api(
            "/api/transactions",
            {
                method: "POST",
                body: JSON.stringify(payload)
            }
        );
    }

    closeEditor();
    await loadFinance();
}

async function deleteEntry() {
    if (!state.editingId) return;

    await api(
        `/api/transactions/${state.editingId}`,
        {
            method: "DELETE"
        }
    );

    closeEditor();
    await loadFinance();
}

function setImportStatus(text, type = "") {
    if (type === "error") { ProjectNotice.report(elements.importStatus,text); return; }
    ProjectNotice.clear("importStatus");
    elements.importStatus.textContent = text;
    elements.importStatus.className = type;
}

async function importFinanceFile(file) {
    if (!file) return;

    const formData = new FormData();
    formData.append("file", file);

    setImportStatus(
        `IMPORT: ${file.name} ...`
    );

    try {
        const response = await fetch(
            "/api/import",
            {
                method: "POST",
                body: formData
            }
        );

        const data = await response.json();

        if (!response.ok) {
            throw new Error(data.error || "import error");
        }

        setImportStatus(
            `IMPORT OK: ДОБАВЛЕНО ${data.imported}, ДУБЛИ ${data.skipped_duplicates}, НАЙДЕНО ${data.parsed}`,
            "ok"
        );

        await loadFinance();

    } catch (error) {
        setImportStatus(
            `IMPORT ERROR: ${error.message}`,
            "error"
        );
    } finally {
        elements.importFile.value = "";
    }
}

function bindEvents() {
    elements.incomeBtn.addEventListener(
        "click",
        () => openEditor(null, "income")
    );
    elements.expenseBtn.addEventListener(
        "click",
        () => openEditor(null, "expense")
    );
    elements.entryClose.addEventListener(
        "click",
        closeEditor
    );
    elements.modeIncome.addEventListener(
        "click",
        () => setMode("income")
    );
    elements.modeExpense.addEventListener(
        "click",
        () => setMode("expense")
    );
    elements.entryForm.addEventListener(
        "submit",
        saveEntry
    );
    document.querySelectorAll(".custom-date-input").forEach((input) => {
        input.addEventListener("click", () => openDatePicker(input));
    });
    document.querySelectorAll(".date-picker-trigger").forEach((button) => {
        button.addEventListener(
            "click",
            () => openDatePicker($(button.dataset.dateTarget))
        );
    });
    elements.calendarPrev.addEventListener(
        "click",
        () => shiftCalendarMonth(-1)
    );
    elements.calendarNext.addEventListener(
        "click",
        () => shiftCalendarMonth(1)
    );
    elements.calendarGrid.addEventListener(
        "click",
        (event) => {
            const button = event.target.closest("[data-date]");

            if (!button) return;

            setDateValue(activeDateInput, button.dataset.date);
            closeDatePicker();
            activeDateInput.focus();
        }
    );
    elements.calendarClear.addEventListener(
        "click",
        () => {
            setDateValue(activeDateInput, "");
            closeDatePicker();
            activeDateInput.focus();
        }
    );
    elements.calendarToday.addEventListener(
        "click",
        () => {
            setDateValue(activeDateInput, today());
            closeDatePicker();
            activeDateInput.focus();
        }
    );
    elements.deleteEntryBtn.addEventListener(
        "click",
        deleteEntry
    );
    elements.importBtn.addEventListener(
        "click",
        () => elements.importFile.click()
    );
    elements.importFile.addEventListener(
        "change",
        () => importFinanceFile(
            elements.importFile.files[0]
        )
    );
    elements.loanForm.addEventListener(
        "submit",
        saveLoan
    );
    elements.loanTypeInput.addEventListener(
        "change",
        syncLoanTypeMode
    );
    elements.loanResetBtn.addEventListener(
        "click",
        resetLoanForm
    );
    elements.loanDeleteBtn.addEventListener(
        "click",
        deleteLoan
    );
    elements.loanPayBtn.addEventListener(
        "click",
        addLoanPayment
    );
    elements.typeFilter.addEventListener(
        "change",
        () => {
            state.filters.type = elements.typeFilter.value;
            renderTransactions();
        }
    );
    elements.categoryFilter.addEventListener(
        "change",
        () => {
            state.filters.category = elements.categoryFilter.value;
            renderTransactions();
        }
    );
    elements.categoryFilterButton.addEventListener(
        "click",
        () => {
            const opening = elements.categoryFilterMenu.hidden;
            elements.categoryFilterMenu.hidden = !opening;
            elements.categoryFilterButton.setAttribute(
                "aria-expanded",
                String(opening)
            );
        }
    );
    document.addEventListener(
        "click",
        (event) => {
            if (!elements.categoryFilterControl.contains(event.target)) {
                closeCategoryFilterMenu();
            }
        }
    );
    document.addEventListener(
        "keydown",
        (event) => {
            if (event.key === "Escape") {
                closeCategoryFilterMenu();
            }
        }
    );
    document.addEventListener(
        "click",
        (event) => {
            if (
                !elements.datePicker.hidden
                && !elements.datePicker.contains(event.target)
                && !event.target.closest(".date-input-wrap")
            ) {
                closeDatePicker();
            }
        }
    );
    document.addEventListener(
        "keydown",
        (event) => {
            if (event.key === "Escape" && !elements.datePicker.hidden) {
                closeDatePicker();
                activeDateInput?.focus();
            }
        }
    );

    window.addEventListener(
        "resize",
        () => {
            positionDatePicker();
            if (state.data) {
                drawFlowChart();
                drawCategoryChart();
                drawBalanceChart();
                drawCategoryBarsChart();
                drawProfitChart();
            }
        }
    );
}

document.addEventListener(
    "DOMContentLoaded",
    async () => {
        initElements();
        bindEvents();
        resetLoanForm();

        try {
            await loadFinance();
        } catch (error) {
            ProjectNotice.error('Не удалось загрузить данные FinanceLAN',{key:'finance-load'});
            elements.transactionsList.replaceChildren();
        }
    }
);
