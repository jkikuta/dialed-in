"use strict";

const flavorLabels = ["Aroma", "Acidity", "Sweetness", "Body", "Finish"];

function positiveNumber(text) {
    const normalized = text.trim().replace(",", ".");
    if (!/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i.test(normalized)) return 0;
    const value = Number(normalized);
    return Number.isFinite(value) && value > 0 ? value : 0;
}

function point(axis, level) {
    const angle = axis * 2 * Math.PI / flavorLabels.length - Math.PI / 2;
    return [160 + Math.cos(angle) * 74 * level / 5, 116 + Math.sin(angle) * 74 * level / 5];
}

function polygon(context, points) {
    context.beginPath();
    context.moveTo(...points[0]);
    for (const coordinates of points.slice(1)) context.lineTo(...coordinates);
    context.closePath();
}

function drawChart(figure, ratings) {
    figure.hidden = ratings.every(value => value === 0);
    const summary = ratings.map((value, index) =>
        flavorLabels[index] + (value ? ` ${value} out of 5` : " unrated")
    );
    figure.querySelector("figcaption").textContent = summary.join(", ");
    if (figure.hidden) return;

    const context = figure.querySelector("canvas").getContext("2d");
    if (!context) return;
    context.setTransform(2, 0, 0, 2, 0, 0);
    context.clearRect(0, 0, 320, 240);
    context.lineWidth = 1;
    context.strokeStyle = "#cbb9a7";
    for (let level = 1; level <= 5; level += 1) {
        polygon(context, flavorLabels.map((_, axis) => point(axis, level)));
        context.stroke();
    }
    for (let axis = 0; axis < flavorLabels.length; axis += 1) {
        context.beginPath();
        context.moveTo(...point(axis, 0));
        context.lineTo(...point(axis, 5));
        context.stroke();
    }
    if (ratings.every(value => value > 0)) {
        polygon(context, ratings.map((rating, axis) => point(axis, rating)));
        context.fillStyle = "rgba(135, 61, 39, 0.18)";
        context.fill();
        context.strokeStyle = "#873d27";
        context.lineWidth = 2;
        context.stroke();
    }
    context.fillStyle = "#873d27";
    for (const [axis, rating] of ratings.entries()) {
        if (rating === 0) continue;
        context.beginPath();
        context.arc(...point(axis, rating), 3.5, 0, 2 * Math.PI);
        context.fill();
    }
}

for (const chart of document.querySelectorAll(".flavor-chart")) {
    drawChart(chart, chart.dataset.ratings.split(",").map(Number));
}

const brewForm = document.querySelector(".brew-form");
if (brewForm) {
    const flavorControls = Array.from(brewForm.querySelectorAll("[data-flavor]"));
    const chart = brewForm.querySelector(".flavor-chart");
    for (const control of flavorControls) {
        control.addEventListener("change", () => {
            drawChart(chart, flavorControls.map(item => Number(item.value)));
        });
    }
}

const recipeForm = document.querySelector("[data-recipe-settings]");
if (recipeForm) {
    const method = recipeForm.elements.method;
    const methodFields = recipeForm.querySelectorAll("[data-method]");
    const ratioValue = recipeForm.querySelector("#ratio-value");
    const waterRatio = recipeForm.elements.namedItem("water_ratio");

    function updateRatio() {
        const dose = positiveNumber(recipeForm.elements.dose.value);
        const outputName = method.value === "espresso" ? "yield_grams" : "water_grams";
        const output = positiveNumber(recipeForm.elements[outputName].value);
        const target = method.value === "pour-over" && waterRatio ? waterRatio.value.trim() : "";
        let ratio = output / dose;
        if (target) {
            const parts = target.split(":");
            if (parts.length === 1) ratio = positiveNumber(parts[0]);
            else if (parts.length === 2) ratio = positiveNumber(parts[1]) / positiveNumber(parts[0]);
            else ratio = 0;
        }
        const valid = Boolean(method.value && Number.isFinite(ratio) && ratio > 0);
        ratioValue.parentElement.hidden = !valid;
        ratioValue.textContent = valid ? `1 : ${Number(ratio.toPrecision(4))}` : "";
    }

    function updateMethod() {
        for (const fields of methodFields) {
            const active = method.value === fields.dataset.method;
            fields.hidden = !active;
            for (const field of fields.querySelectorAll("input, select, textarea")) field.disabled = !active;
        }
        updateRatio();
    }

    method.addEventListener("change", updateMethod);
    for (const name of ["dose", "yield_grams", "water_grams"]) {
        recipeForm.elements[name].addEventListener("input", updateRatio);
    }
    if (waterRatio) waterRatio.addEventListener("input", updateRatio);
    updateMethod();
}

const stepEditor = document.querySelector("[data-recipe-steps]");
if (stepEditor) {
    const list = stepEditor.querySelector("[data-step-list]");
    const template = stepEditor.querySelector("[data-step-template]");
    const addButton = stepEditor.querySelector("[data-add-step]");
    const maxSteps = Number(stepEditor.dataset.maxSteps);
    const waterInput = 'input[name="step_water_grams"]';

    function updateWaterTotals(rows) {
        let totalWater = 0;
        for (const row of rows) {
            const input = row.querySelector(waterInput).value.trim();
            const amount = positiveNumber(input);
            totalWater += input && !amount ? NaN : amount;
            const total = row.querySelector("[data-step-total]");
            total.textContent = Number.isFinite(totalWater) ? `${Number(totalWater.toPrecision(12))} g` : "—";
            total.parentElement.hidden = false;
        }
    }

    function updateSteps() {
        const rows = list.querySelectorAll("[data-step]");
        for (const [index, row] of rows.entries()) {
            const number = index + 1;
            row.querySelector("[data-step-number]").textContent = number;
            row.querySelector("[data-remove-step]").setAttribute("aria-label", `Remove step ${number}`);
        }
        addButton.disabled = rows.length >= maxSteps;
        updateWaterTotals(rows);
    }

    addButton.addEventListener("click", () => {
        list.append(template.content.cloneNode(true));
        updateSteps();
        list.lastElementChild.querySelector("input").focus();
    });

    list.addEventListener("click", event => {
        const button = event.target.closest("[data-remove-step]");
        if (!button) return;
        const row = button.closest("[data-step]");
        const neighbor = row.nextElementSibling || row.previousElementSibling;
        row.remove();
        updateSteps();
        (neighbor ? neighbor.querySelector("[data-remove-step]") : addButton).focus();
    });

    list.addEventListener("input", event => {
        if (event.target.matches(waterInput)) updateWaterTotals(list.querySelectorAll("[data-step]"));
    });

    updateSteps();
}
