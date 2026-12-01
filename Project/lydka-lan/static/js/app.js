const wheel =
    document.getElementById(
        "wheel"
    );
const centerSpin =
    document.getElementById(
        "centerSpin"
    );
const spinButton =
    document.getElementById(
        "spinButton"
    );
const choiceForm =
    document.getElementById(
        "choiceForm"
    );
const choiceInput =
    document.getElementById(
        "choiceInput"
    );
const weightInput =
    document.getElementById(
        "weightInput"
    );
const colorButton =
    document.getElementById(
        "colorButton"
    );
const colorMenu =
    document.getElementById(
        "colorMenu"
    );
const colorGrid =
    document.getElementById(
        "colorGrid"
    );
const customColor =
    document.getElementById(
        "customColor"
    );
const choiceList =
    document.getElementById(
        "choiceList"
    );
const historyList =
    document.getElementById(
        "historyList"
    );
const resultText =
    document.getElementById(
        "resultText"
    );
const wheelTabs =
    document.getElementById(
        "wheelTabs"
    );
const wheelName =
    document.getElementById(
        "wheelName"
    );
const addWheelButton =
    document.getElementById(
        "addWheel"
    );
const deleteWheelButton =
    document.getElementById(
        "deleteWheel"
    );
const prevWheelButton =
    document.getElementById(
        "prevWheel"
    );
const nextWheelButton =
    document.getElementById(
        "nextWheel"
    );
const colorPalette = [
    "#c5891f",
    "#e01818",
    "#12d6bf",
    "#f6f0df",
    "#6f45d8",
    "#2596ff",
    "#36c55f",
    "#f05a28",
    "#e14aaa",
    "#9b7a38",
    "#d8bf45",
    "#495057",
    "#101010",
    "#8cff00",
    "#00ffc8",
    "#ff2d55",
];

const buttonPhrases = [
    "LETS GO GEMBLING",
    "НЕ ЖМИ",
    "НЕ ПРОБУЙ",
    "БЕГИ",
    "НЕ ПОВЕЗЕТ",
    "ТУТ ОСТАЛАСЬ ТОЛЬКО ТЬМА",
    "Я БЫЛ ТУТ",
    "TERYOFF ВСЕГДА В ПЛЮСЕ",
    "КОЛЕСО НЕ ПРОСТИТ",
    "СЕКУНДА ДО КРИНЖА",
    "ШАНСЫ ГОРЯТ",
    "БАНК УЖЕ СМЕЕТСЯ",
    "RUST СКАЗАЛ НЕТ",
    "ПОДУМАЙ ЕЩЕ РАЗ",
    "ЭТО НЕ ИНВЕСТИЦИЯ",
    "ТВОЙ ПРОЦЕНТ ПЛАКАЛ",
    "ТЬМА СМОТРИТ",
    "НЕ ДОВЕРЯЙ КРУГУ",
    "ПОТЕРЯ ПАКЕТА",
    "ВКИНУЛ И ПРОПАЛ",
    "НАЗАД ПУТИ НЕТ",
    "КРУГ ГОЛОДЕН",
    "НЕ СЕГОДНЯ",
    "ТОЛЬКО ПЕПЕЛ",
    "КТО ЗВАЛ РУЛЕТКУ",
    "ВСЕ УЖЕ РЕШЕНО",
    "НЕ СМОТРИ НА МЕНЯ",
    "ЭТО ЛОВУШКА",
    "ШАНС НА ДНЕ",
    "SPIN И МОЛЧИ",
    "GEMBLING TIME",
];

let state = {
    active_wheel_id: "",
    active_wheel: {
        choices: [],
        history: [],
    },
    wheels: [],
};
let spinning = false;
let rotation = 0;
let selectedColor = colorPalette[0];
let phraseTimer = null;
let updateTimer = null;

function activeWheel(){
    return state.active_wheel || {
        id:"",
        name:"",
        choices:[],
        history:[],
    };
}

function activeChoices(){
    return Array.isArray(activeWheel().choices)
        ? activeWheel().choices
        : [];
}

function escapeHtml(value){
    return String(value)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
}

function clampLabel(label){
    return String(label || "").trim();
}

function normalizeColor(value){
    const color =
        String(value || "").trim();

    if(/^#[0-9a-fA-F]{6}$/.test(color)){
        return color.toLowerCase();
    }

    return selectedColor;
}

function parseWeight(value){
    if(
        value === null ||
        value === undefined ||
        value === ""
    ){
        return null;
    }

    const number =
        Number(
            String(value).replace(",", ".")
        );

    if(
        !Number.isFinite(number) ||
        number <= 0
    ){
        return null;
    }

    return Math.min(
        number,
        100
    );
}

async function api(path, options = {}){
    const response =
        await fetch(
            path,
            options
        );

    if(!response.ok){
        ProjectNotice.error(`HTTP ${response.status}`,{key:'wheel-action'});
        return null;
    }

    const data =
        await response.json();

    if(data && data.state){
        applyState(
            data.state
        );
    }

    return data;
}

function applyState(nextState){
    state = nextState || state;
    state.wheels = Array.isArray(state.wheels)
        ? state.wheels
        : [];
    state.active_wheel = state.active_wheel || state.wheels[0] || {
        choices:[],
        history:[],
    };
    render();
}

async function loadState(){
    try {
        const response = await fetch('/api/state');
        if (!response.ok) throw new Error('Не удалось загрузить колесо');
        applyState(await response.json());
        ProjectNotice.clear('wheel-load');
    } catch (error) {
        if (error?.name !== 'AbortError') ProjectNotice.error('Не удалось загрузить колесо',{key:'wheel-load'});
    }
}

function computedSlices(choices){
    const fixed =
        choices.map(choice => parseWeight(choice.weight));
    const fixedTotal =
        fixed.reduce(
            (sum, value) => sum + (value || 0),
            0
        );
    const autoCount =
        fixed.filter(value => value === null).length;

    let sizes;
    if(fixedTotal >= 100 || autoCount === 0){
        const source =
            fixed.map(value => value || 1);
        const total =
            source.reduce(
                (sum, value) => sum + value,
                0
            );
        sizes =
            source.map(value =>
                value / total * 100
            );
    }else{
        const autoSize =
            (100 - fixedTotal) / autoCount;
        sizes =
            fixed.map(value =>
                value === null
                    ? autoSize
                    : value
            );
    }

    let cursor = 0;
    return choices.map((choice, index) => {
        const size =
            Math.max(
                sizes[index] || 0,
                0
            );
        const start =
            cursor;
        const end =
            cursor + size;
        cursor = end;

        return {
            choice,
            percent:size,
            start,
            end,
            center:start + size / 2,
        };
    });
}

function render(){
    renderWheelTabs();
    renderWheel();
    renderChoices();
    renderHistory();

    const choices =
        activeChoices();

    wheelName.value =
        activeWheel().name || "";

    const disabled =
        spinning ||
        choices.length < 2;

    spinButton.disabled =
        disabled;
    centerSpin.disabled =
        disabled;
    deleteWheelButton.disabled =
        state.wheels.length <= 1;
}

function renderWheelTabs(){
    wheelTabs.innerHTML =
        state.wheels.map(wheelItem => `
            <button title="Переключить колесо"
                    class="wheel-tab ${wheelItem.id === state.active_wheel_id ? "active" : ""}"
                    type="button"
                    data-id="${escapeHtml(wheelItem.id)}"
            >
                ${escapeHtml(wheelItem.name)}
            </button>
        `).join("");

    wheelTabs
        .querySelectorAll(
            ".wheel-tab"
        )
        .forEach(button => {
            button.onclick = () => activateWheel(
                button.dataset.id
            );
        });
}

function renderWheel(){
    const choices =
        activeChoices();

    if(choices.length === 0){
        wheel.style.background =
            "#1c1712";
        wheel.innerHTML =
            '<div class="wheel-empty">ADD CHOICES</div>';
        return;
    }

    const slices =
        computedSlices(
            choices
        );

    wheel.style.background =
        "conic-gradient(" +
        slices.map(slice => {
            const start =
                slice.start * 3.6;
            const end =
                slice.end * 3.6;
            const borderEnd =
                Math.max(
                    start,
                    end - 0.45
                );
            return `${slice.choice.color} ${start}deg ${borderEnd}deg, rgba(0,0,0,.72) ${borderEnd}deg ${end}deg`;
        }).join(",") +
        ")";

    const showLabels =
        slices.length <= 8;

    if(!showLabels){
        wheel.innerHTML = "";
        return;
    }

    const labelSize =
        slices.length <= 3
            ? 22
            : slices.length <= 5
                ? 18
                : 15;
    const labelRadius = 32;

    wheel.innerHTML =
        slices.map(slice => {
            const angle =
                slice.center * 3.6;
            const radians =
                angle * Math.PI / 180;
            const left =
                50 + labelRadius * Math.sin(
                    radians
                );
            const top =
                50 - labelRadius * Math.cos(
                    radians
                );
            const chord =
                64 * Math.sin(
                    (slice.percent * 3.6 * Math.PI / 180) / 2
                );
            const width =
                Math.max(
                    20,
                    Math.min(
                        44,
                        chord * .88
                    )
                );

            return `
                <div
                        class="wheel-label"
                        style="left:${left}%; top:${top}%; --label-width:${width}%; --label-size:${labelSize}px;"
                        title="${escapeHtml(slice.choice.label)}"
                >
                    ${escapeHtml(slice.choice.label)}
                </div>
            `;
        }).join("");
}

function renderChoices(){
    const choices =
        activeChoices();

    if(choices.length === 0){
        choiceList.innerHTML =
            '<div class="history-item"><strong>choices empty</strong><span>---</span></div>';
        return;
    }

    const slices =
        computedSlices(
            choices
        );

    choiceList.innerHTML =
        choices.map((choice, index) => {
            const percent =
                slices[index]
                    ? slices[index].percent.toFixed(1)
                    : "0.0";
            return `
                <div class="choice-item" data-id="${escapeHtml(choice.id)}">
                    <button title="Выбрать цвет варианта"
                            class="choice-color"
                            type="button"
                            data-id="${escapeHtml(choice.id)}"
                            style="--choice-color:${choice.color};"
                    ></button>
                    <input
                            class="choice-label-input"
                            value="${escapeHtml(choice.label)}"
                            maxlength="80"
                    >
                    <input
                            class="choice-weight-input"
                            type="number"
                            min="0"
                            max="100"
                            step="0.1"
                            value="${choice.weight || ""}"
                            placeholder="${percent}%"
                    >
                    <button title="Удалить вариант"
                            class="delete-choice"
                            type="button"
                            data-id="${escapeHtml(choice.id)}"
                    >
                        X
                    </button>
                </div>
            `;
        }).join("");

    choiceList
        .querySelectorAll(
            ".delete-choice"
        )
        .forEach(button => {
            button.onclick = () => deleteChoice(
                button.dataset.id
            );
        });

    choiceList
        .querySelectorAll(
            ".choice-color"
        )
        .forEach(button => {
            button.onclick = event => {
                event.stopPropagation();
                const choice =
                    activeChoices().find(item => item.id === button.dataset.id);
                openColorMenu(
                    button,
                    choice ? choice.color : selectedColor,
                    color => updateChoice(
                        button.dataset.id,
                        {
                            color
                        }
                    )
                );
            };
        });

    choiceList
        .querySelectorAll(
            ".choice-label-input, .choice-weight-input"
        )
        .forEach(input => {
            input.onchange = () => {
                const row =
                    input.closest(
                        ".choice-item"
                    );
                updateChoice(
                    row.dataset.id,
                    {
                        label:row.querySelector(".choice-label-input").value,
                        weight:row.querySelector(".choice-weight-input").value,
                    }
                );
            };
        });
}

function renderHistory(){
    const history =
        Array.isArray(activeWheel().history)
            ? activeWheel().history
            : [];

    if(history.length === 0){
        historyList.innerHTML =
            '<div class="history-item"><strong>no spins</strong><span>---</span></div>';
        return;
    }

    historyList.innerHTML =
        history.map(item => `
            <div class="history-item">
                <strong>${escapeHtml(item.label)}</strong>
                <span>${escapeHtml(item.time)}</span>
            </div>
        `).join("");
}

function renderColorGrid(){
    colorGrid.innerHTML =
        colorPalette.map(color => `
            <button title="Выбрать цвет"
                    class="color-swatch"
                    type="button"
                    style="--swatch:${color};"
                    data-color="${color}"
            ></button>
        `).join("");

    colorGrid
        .querySelectorAll(
            ".color-swatch"
        )
        .forEach(button => {
            button.onclick = () => pickMenuColor(
                button.dataset.color
            );
        });
}

let colorCallback = null;

function openColorMenu(anchor, currentColor, callback){
    if(colorMenu.parentElement !== document.body){
        document.body.appendChild(colorMenu);
    }

    selectedColor =
        normalizeColor(
            currentColor
        );
    colorCallback =
        callback;
    customColor.value =
        selectedColor;
    colorButton.style.setProperty(
        "--selected-color",
        selectedColor
    );

    colorMenu.classList.remove(
        "hidden"
    );

    const rect =
        anchor.getBoundingClientRect();
    colorMenu.style.left =
        `${Math.min(window.innerWidth - 238, Math.max(12, rect.left))}px`;
    colorMenu.style.top =
        `${Math.min(window.innerHeight - 230, rect.bottom + 8)}px`;
}

function closeColorMenu(){
    colorMenu.classList.add(
        "hidden"
    );
    colorCallback = null;
}

function pickMenuColor(color){
    selectedColor =
        normalizeColor(
            color
        );
    colorButton.style.setProperty(
        "--selected-color",
        selectedColor
    );

    if(colorCallback){
        colorCallback(
            selectedColor
        );
    }

    closeColorMenu();
}

async function addChoice(label, color, weight){
    await api(
        `/api/wheels/${activeWheel().id}/choices`,
        {
            method:"POST",
            headers:{
                "Content-Type":"application/json"
            },
            body:JSON.stringify({
                label,
                color,
                weight,
            })
        }
    );
}

async function updateChoice(choiceId, patch){
    clearTimeout(
        updateTimer
    );
    updateTimer =
        setTimeout(async () => {
            await api(
                `/api/wheels/${activeWheel().id}/choices/${choiceId}`,
                {
                    method:"PATCH",
                    headers:{
                        "Content-Type":"application/json"
                    },
                    body:JSON.stringify(patch)
                }
            );
        }, 120);
}

async function deleteChoice(choiceId){
    await api(
        `/api/wheels/${activeWheel().id}/choices/${choiceId}`,
        {
            method:"DELETE"
        }
    );
}

async function saveHistory(label){
    try {
        const response = await fetch(`/api/wheels/${activeWheel().id}/history`, {
            method: 'POST',
            headers: {'Content-Type':'application/json'},
            body: JSON.stringify({label})
        });
        if (!response.ok) throw new Error('Не удалось сохранить историю');
        ProjectNotice.clear('wheel-history');
    } catch (error) {
        if (error?.name !== 'AbortError') ProjectNotice.error('Не удалось сохранить историю',{key:'wheel-history'});
    }
}

function pickWinner(){
    const choices =
        activeChoices();
    const slices =
        computedSlices(
            choices
        );
    const roll =
        Math.random() * 100;

    const index =
        Math.max(
            0,
            slices.findIndex(slice =>
                roll >= slice.start &&
                roll < slice.end
            )
        );

    return {
        index,
        slice:slices[index],
        choice:choices[index],
    };
}

function randomButtonPhrase(){
    return buttonPhrases[
        Math.floor(
            Math.random() * buttonPhrases.length
        )
    ];
}

function flashButtonPhrase(){
    if(spinning){
        return;
    }

    clearTimeout(
        phraseTimer
    );
    spinButton.textContent =
        randomButtonPhrase();
    phraseTimer =
        setTimeout(() => {
            spinButton.textContent =
                "LETS GO GEMBLING";
        }, 900);
}

async function spinWheel(){
    const choices =
        activeChoices();

    if(
        spinning ||
        choices.length < 2
    ){
        return;
    }

    spinning = true;
    spinButton.textContent =
        "SPINNING...";
    render();

    const winner =
        pickWinner();
    const winnerCenter =
        winner.slice.center * 3.6;
    const extraSpins =
        7 +
        Math.floor(
            Math.random() * 4
        );
    const target =
        extraSpins * 360 +
        (360 - winnerCenter);

    rotation += target;
    wheel.style.transform =
        `rotate(${rotation}deg)`;

    await new Promise(
        resolve => setTimeout(
            resolve,
            5750
        )
    );

    resultText.textContent =
        winner.choice.label;

    await saveHistory(
        winner.choice.label
    );

    await loadState();

    spinning = false;
    spinButton.textContent =
        "LETS GO GEMBLING";
    render();
}

async function activateWheel(wheelId){
    await api(
        `/api/wheels/${wheelId}/activate`,
        {
            method:"POST"
        }
    );
}

async function addWheel(){
    const name =
        clampLabel(
            prompt(
                "Wheel name",
                "NEW WHEEL"
            ) || ""
        );

    if(!name){
        return;
    }

    await api(
        "/api/wheels",
        {
            method:"POST",
            headers:{
                "Content-Type":"application/json"
            },
            body:JSON.stringify({
                name
            })
        }
    );
}

async function deleteWheel(){
    if(state.wheels.length <= 1){
        return;
    }

    await api(
        `/api/wheels/${activeWheel().id}`,
        {
            method:"DELETE"
        }
    );
}

async function saveWheelName(){
    const name =
        clampLabel(
            wheelName.value
        );

    if(!name){
        wheelName.value =
            activeWheel().name || "";
        return;
    }

    await api(
        `/api/wheels/${activeWheel().id}`,
        {
            method:"PATCH",
            headers:{
                "Content-Type":"application/json"
            },
            body:JSON.stringify({
                name
            })
        }
    );
}

function moveWheel(step){
    const index =
        state.wheels.findIndex(wheelItem =>
            wheelItem.id === state.active_wheel_id
        );
    if(index < 0){
        return;
    }

    const next =
        (index + step + state.wheels.length) %
        state.wheels.length;
    activateWheel(
        state.wheels[next].id
    );
}

choiceForm.onsubmit = async event => {
    event.preventDefault();

    const label =
        clampLabel(
            choiceInput.value
        );

    if(!label){
        return;
    }

    await addChoice(
        label,
        selectedColor,
        weightInput.value
    );

    selectedColor =
        colorPalette[
            activeChoices().length % colorPalette.length
        ];
    colorButton.style.setProperty(
        "--selected-color",
        selectedColor
    );
    choiceInput.value =
        "";
    weightInput.value =
        "";
    choiceInput.focus();
};

spinButton.onclick =
    spinWheel;
centerSpin.onclick =
    spinWheel;
spinButton.onmouseenter =
    flashButtonPhrase;
spinButton.onfocus =
    flashButtonPhrase;
colorButton.onclick = event => {
    event.stopPropagation();
    openColorMenu(
        colorButton,
        selectedColor,
        color => {
            selectedColor = color;
            colorButton.style.setProperty(
                "--selected-color",
                selectedColor
            );
        }
    );
};
customColor.onchange = () => pickMenuColor(
    customColor.value
);
addWheelButton.onclick =
    addWheel;
deleteWheelButton.onclick =
    deleteWheel;
wheelName.onchange =
    saveWheelName;
prevWheelButton.onclick =
    () => moveWheel(-1);
nextWheelButton.onclick =
    () => moveWheel(1);
document.addEventListener(
    "click",
    event => {
        if(
            !colorMenu.contains(event.target) &&
            event.target !== colorButton
        ){
            closeColorMenu();
        }
    }
);

renderColorGrid();
colorButton.style.setProperty(
    "--selected-color",
    selectedColor
);
loadState();
