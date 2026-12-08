"use strict";

document.addEventListener("DOMContentLoaded", () => {
    const root = document.querySelector(".stats-page.rc-premium");
    if (!root) return;

    const canvas = root.querySelector("#dailyChart");
    const source = document.getElementById("statisticsChartData");

    function drawChart() {
        if (!canvas || !source || typeof Chart === "undefined") return;

        try {
            const data = JSON.parse(source.textContent);
            const theme = getComputedStyle(root);

            const color = name =>
                theme.getPropertyValue(name).trim();

            Chart.getChart(canvas)?.destroy();

            new Chart(canvas, {
                type: "bar",

                data: {
                    labels: data.labels,

                    datasets: [
                        {
                            label: "Điểm",
                            data: data.points,

                            backgroundColor: context => {
                                const { ctx, chartArea } = context.chart;

                                if (!chartArea) return "#d9b66f";

                                const gradient = ctx.createLinearGradient(
                                    0,
                                    chartArea.top,
                                    0,
                                    chartArea.bottom
                                );

                                gradient.addColorStop(0, "#f1ce83");
                                gradient.addColorStop(1, "#b58a4340");

                                return gradient;
                            },

                            borderRadius: 4,
                            maxBarThickness: 48,
                            order: 2
                        },

                        {
                            type: "line",
                            label: "Combo",
                            data: data.combos,

                            borderColor: color("--green"),
                            backgroundColor: color("--green"),

                            pointRadius: 3,
                            borderWidth: 2,
                            tension: .25,
                            order: 1
                        }
                    ]
                },

                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    animation: false,

                    interaction: {
                        mode: "index",
                        intersect: false
                    },

                    plugins: {
                        legend: {
                            display: false
                        },

                        tooltip: {
                            callbacks: {
                                label: c =>
                                    `${c.dataset.label}: ${Number(
                                        c.parsed.y ?? 0
                                    ).toLocaleString("en-US")}`
                            }
                        }
                    },

                    scales: {
                        x: {
                            grid: {
                                display: false
                            },

                            ticks: {
                                color: color("--muted"),
                                font: {
                                    size: 10
                                }
                            }
                        },

                        y: {
                            beginAtZero: true,

                            grid: {
                                color: color("--chart-grid")
                            },

                            ticks: {
                                color: color("--muted"),
                                precision: 0,
                                maxTicksLimit: 5,

                                font: {
                                    size: 10
                                }
                            }
                        }
                    }
                }
            });

        } catch (error) {
            console.error("Statistics chart:", error);
        }
    }

    drawChart();

    new MutationObserver(drawChart).observe(
        document.documentElement,
        {
            attributes: true,
            attributeFilter: ["data-theme"]
        }
    );

    root.querySelectorAll(
        ".day-card.is-flippable"
    ).forEach(card => {

        card.setAttribute("aria-pressed", "false");

        const flip = () =>
            card.setAttribute(
                "aria-pressed",
                String(card.classList.toggle("flipped"))
            );

        card.addEventListener("click", flip);

        card.addEventListener("keydown", event => {
            if (
                event.key === "Enter" ||
                event.key === " "
            ) {
                event.preventDefault();
                flip();
            }
        });
    });

    const dialog = root.querySelector("#rcCostDialog");

    root.querySelector("#rcCostOpen")?.addEventListener(
        "click",
        () => dialog?.showModal()
    );
});


/* =========================================================
   WEEKLY STAFF SETTLEMENT
   RAYCREST RESTAURANT
========================================================= */

document.addEventListener("DOMContentLoaded", () => {

    const openButton = document.getElementById(
        "rcSettlementOpen"
    );

    const dialog = document.getElementById(
        "rcSettlementDialog"
    );

    if (!openButton || !dialog) return;


    /* =====================================================
       ELEMENTS
    ===================================================== */

    const loading = document.getElementById(
        "rcSettlementLoading"
    );

    const errorBox = document.getElementById(
        "rcSettlementError"
    );

    const content = document.getElementById(
        "rcSettlementContent"
    );

    const totalElement = document.getElementById(
        "rcCollectionTotal"
    );

    const paidElement = document.getElementById(
        "rcCollectionPaid"
    );

    const remainingElement = document.getElementById(
        "rcCollectionRemaining"
    );

    const progress = document.getElementById(
        "rcCollectionProgress"
    );

    const progressFill = document.getElementById(
        "rcCollectionProgressFill"
    );

    const staffList = document.getElementById(
        "rcCollectionStaffList"
    );

    const emptyState = document.getElementById(
        "rcCollectionEmpty"
    );

    const staffCount = document.getElementById(
        "rcCollectionStaffCount"
    );

    const percentElement = document.getElementById(
        "rcCollectionPercent"
    );

    const copyButton = document.getElementById(
        "rcCollectionCopy"
    );

    const week = dialog.dataset.week;

    let currentData = null;
    let isUpdating = false;
    let isLoading = false;
    let hasChanges = false;
    let copyTimer = null;


    /* =====================================================
       FORMAT HELPERS
    ===================================================== */

    function formatMoney(value) {

        return "$" + Number(value || 0).toLocaleString(
            "en-US",
            {
                maximumFractionDigits: 2
            }
        );
    }


    function escapeHTML(value) {

        const element = document.createElement("div");

        element.textContent = String(value ?? "");

        return element.innerHTML
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }


    function showError(message) {

        errorBox.textContent = message;

        errorBox.hidden = false;
    }


    function clearError() {

        errorBox.textContent = "";

        errorBox.hidden = true;
    }


    /* =====================================================
       API REQUEST
    ===================================================== */

    async function requestJSON(url, options = {}) {

        const response = await fetch(url, {

            credentials: "same-origin",

            cache: "no-store",

            ...options

        });

        let data;

        try {

            data = await response.json();

        } catch {

            throw new Error(
                "Không thể đọc dữ liệu từ máy chủ."
            );
        }

        if (!response.ok || !data.success) {

            throw new Error(
                data.message ||
                "Không thể xử lý yêu cầu."
            );
        }

        return data;
    }


    /* =====================================================
       RENDER STAFF ROW
    ===================================================== */

    function createStaffRow(staff) {

        const row = document.createElement("tr");

        row.className = "rc-collection-row";

        if (staff.is_paid) {

            row.classList.add("is-paid");
        }

        const name = escapeHTML(staff.name);

        const initial = escapeHTML(
            String(staff.name || "?")
                .charAt(0)
                .toUpperCase()
        );

        const manager = escapeHTML(
            staff.settled_by || "—"
        );

        const settledAt = escapeHTML(
            staff.settled_at || ""
        );

        const partialPayment =
            staff.collected > 0 &&
            staff.remaining > 0;

        const displayAmount = staff.is_paid
            ? staff.total_due
            : staff.remaining;


        row.innerHTML = `

            <td>

                <div class="rc-collection-staff">

                    <span class="rc-collection-avatar">
                        ${initial}
                    </span>

                    <span class="rc-collection-name">
                        ${name}
                    </span>

                </div>

            </td>


            <td>

                <strong class="rc-collection-amount">

                    ${formatMoney(displayAmount)}

                </strong>

                ${partialPayment ? `

                    <small class="rc-collection-partial">

                        Đã thu:
                        ${formatMoney(staff.collected)}

                    </small>

                ` : ""}

            </td>


            <td>

                <div class="rc-collection-confirm">

                    <input
                        type="checkbox"
                        class="rc-collection-check"
                        aria-label="Xác nhận thu tiền của ${name}"
                        ${staff.is_paid ? "checked disabled" : ""}
                    >

                    <span
                        class="rc-collection-manager ${
                            staff.settled_by ? "" : "is-empty"
                        }"
                        title="${settledAt}"
                    >

                        ${manager}

                    </span>

                </div>

            </td>

        `;


        const checkbox = row.querySelector(
            ".rc-collection-check"
        );

        checkbox.addEventListener("change", () => {

            updateSettlement(
                staff,
                checkbox
            );

        });

        return row;
    }


    /* =====================================================
       RENDER COLLECTION DATA
    ===================================================== */

    function renderSettlement(data) {

        currentData = data;

        const employees = Array.isArray(data.employees)
            ? data.employees
            : [];

        const total = Number(data.total_due || 0);

        const collected = Number(
            data.total_collected || 0
        );

        const remaining = Number(
            data.total_remaining || 0
        );


        /* SUMMARY */

        totalElement.textContent = formatMoney(total);

        paidElement.textContent = formatMoney(collected);

        remainingElement.textContent =
            formatMoney(remaining);


        /* PROGRESS */

        const percent = total > 0
            ? Math.min(
                100,
                Math.max(
                    0,
                    Math.round(collected / total * 100)
                )
            )
            : 0;

        progressFill.style.width = `${percent}%`;

        progress.setAttribute(
            "aria-valuenow",
            String(percent)
        );

        percentElement.textContent = `${percent}%`;


        /* STAFF TABLE */

        staffList.replaceChildren();

        employees.forEach(staff => {

            staffList.appendChild(
                createStaffRow(staff)
            );

        });

        emptyState.hidden = employees.length !== 0;


        /* FOOTER */

        staffCount.textContent =
            `Đã thu ${data.paid_staff || 0}` +
            `/${data.total_staff || 0} nhân viên`;

        copyButton.disabled = employees.length === 0;

        content.hidden = false;
    }


    /* =====================================================
       LOAD WEEKLY SETTLEMENT
    ===================================================== */

    async function loadSettlement() {

        if (isLoading || isUpdating) return;

        isLoading = true;

        clearError();

        loading.hidden = false;

        content.hidden = true;

        try {

            const url = new URL(
                dialog.dataset.api,
                window.location.origin
            );

            url.searchParams.set(
                "week",
                week
            );

            const data = await requestJSON(
                url.toString()
            );

            renderSettlement(data);

        } catch (error) {

            showError(error.message);

        } finally {

            loading.hidden = true;

            isLoading = false;
        }
    }


    /* =====================================================
       LOCK CHECKBOXES WHILE SAVING
    ===================================================== */

    function lockCheckboxes(locked) {

        staffList.querySelectorAll(
            ".rc-collection-check"
        ).forEach(checkbox => {

            checkbox.disabled =
                locked || checkbox.checked;

        });

        copyButton.disabled =
            locked ||
            !currentData?.employees?.length;
    }


    /* =====================================================
       UPDATE STAFF SETTLEMENT
    ===================================================== */

    async function updateSettlement(staff, checkbox) {

        if (isUpdating || isLoading) {

            checkbox.checked = Boolean(staff.is_paid);

            return;
        }

        const checked = checkbox.checked;


        /* CONFIRM COLLECTION */

        if (!checked) {

            checkbox.checked = Boolean(staff.is_paid);

            return;
        }

        const confirmed = window.confirm(

            `Xác nhận đã thu tiền của ${staff.name}?\n\n` +

            `Số tiền còn phải thu: ` +
            `${formatMoney(staff.remaining)}\n\n` +

            `Tuần: ${week}`

        );

        if (!confirmed) {

            checkbox.checked = Boolean(staff.is_paid);

            return;
        }


        /* SAVE TO DATABASE */

        isUpdating = true;

        clearError();

        lockCheckboxes(true);

        try {

            const data = await requestJSON(

                dialog.dataset.updateApi,

                {
                    method: "POST",

                    headers: {
                        "Content-Type": "application/json"
                    },

                    body: JSON.stringify({

                        staff: staff.name,

                        week: week,

                        checked: true

                    })
                }
            );

            hasChanges = true;

            renderSettlement(data);

        } catch (error) {

            checkbox.checked = Boolean(staff.is_paid);

            showError(error.message);

            hasChanges = true;

        } finally {

            isUpdating = false;

            lockCheckboxes(false);
        }
    }


    /* =====================================================
       COPY COLLECTION LIST
    ===================================================== */

    async function copySettlement() {

        if (!currentData || isUpdating) return;

        const data = currentData;

        const lines = [

            "RAYCREST RESTAURANT",

            `CHỐT CÔNG NỢ - ${week.toUpperCase()}`,

            "",

            "────────────────────",

            ""

        ];

        data.employees.forEach((staff, index) => {

            const status = staff.is_paid
                ? "ĐÃ THU"
                : "CHƯA THU ĐỦ";

            lines.push(

                `${index + 1}. ${staff.name}`,

                `Tổng cần thu: ${formatMoney(staff.total_due)}`,

                `Đã thu: ${formatMoney(staff.collected)}`,

                `Còn lại: ${formatMoney(staff.remaining)}`,

                `Trạng thái: ${status}`

            );

            if (staff.settled_by) {

                lines.push(
                    `Quản lý: ${staff.settled_by}`
                );
            }

            lines.push("");

        });

        lines.push(

            "────────────────────",

            "",

            `Tổng cần thu: ${formatMoney(data.total_due)}`,

            `Đã thu: ${formatMoney(data.total_collected)}`,

            `Còn phải thu: ${formatMoney(data.total_remaining)}`,

            "",

            `Đã thu ${data.paid_staff}/${data.total_staff} nhân viên`

        );

        const text = lines.join("\n");

        try {

            await navigator.clipboard.writeText(text);

            const label = copyButton.querySelector("span");

            copyButton.classList.add("is-copied");

            label.textContent = "Đã sao chép!";

            clearTimeout(copyTimer);

            copyTimer = setTimeout(() => {

                copyButton.classList.remove("is-copied");

                label.textContent = "Sao chép danh sách";

            }, 1800);

        } catch {

            showError(
                "Không thể sao chép danh sách. " +
                "Vui lòng kiểm tra quyền Clipboard."
            );
        }
    }


    /* =====================================================
       OPEN AND CLOSE DIALOG
    ===================================================== */

    openButton.addEventListener("click", () => {

        if (dialog.open || isUpdating) return;

        dialog.showModal();

        loadSettlement();

    });


    dialog.addEventListener("cancel", event => {

        if (isUpdating) {

            event.preventDefault();
        }

    });


    dialog.querySelectorAll(
        'form[method="dialog"]'
    ).forEach(form => {

        form.addEventListener("submit", event => {

            if (isUpdating) {

                event.preventDefault();
            }

        });

    });


    dialog.addEventListener("close", () => {

        if (hasChanges) {

            window.location.reload();
        }

    });


    copyButton.addEventListener(
        "click",
        copySettlement
    );

});
