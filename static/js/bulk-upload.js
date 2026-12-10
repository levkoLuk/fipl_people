(function () {
    "use strict";

    const form = document.getElementById("bulk-material-form");
    if (!form) {
        return;
    }

    const prefix = form.dataset.formsetPrefix || "form";
    const totalForms = document.getElementById(`id_${prefix}-TOTAL_FORMS`);
    const rows = document.getElementById("bulk-material-rows");
    const template = document.getElementById("bulk-material-empty-row");
    const addButton = document.getElementById("bulk-material-add-row");
    const globalType = form.querySelector('select[name="material_type"]');

    if (!totalForms || !rows || !template || !addButton) {
        return;
    }

    const rowTypeSelects = () => rows.querySelectorAll('select[name$="-material_type"]');

    const syncRowTypes = (value) => {
        if (!value) {
            return;
        }
        rowTypeSelects().forEach((select) => {
            if (Array.from(select.options).some((option) => option.value === value)) {
                select.value = value;
            }
        });
    };

    const renumber = () => {
        rows.querySelectorAll(".bulk-row").forEach((row, index) => {
            const legend = row.querySelector("legend");
            if (legend) {
                legend.textContent = `Материал ${index + 1}`;
            }
        });
    };

    if (globalType) {
        globalType.addEventListener("change", () => syncRowTypes(globalType.value));
        syncRowTypes(globalType.value);
    }

    addButton.addEventListener("click", () => {
        const index = Number.parseInt(totalForms.value, 10) || 0;
        const wrapper = document.createElement("div");
        wrapper.innerHTML = template.innerHTML.replaceAll("__prefix__", String(index));
        const row = wrapper.firstElementChild;
        if (!row) {
            return;
        }
        rows.appendChild(row);
        totalForms.value = String(index + 1);
        if (globalType && globalType.value) {
            const rowType = row.querySelector('select[name$="-material_type"]');
            if (rowType) {
                rowType.value = globalType.value;
            }
        }
        renumber();
        const titleInput = row.querySelector('input[name$="-title"]');
        if (titleInput) {
            titleInput.focus();
        }
    });

    renumber();
})();
