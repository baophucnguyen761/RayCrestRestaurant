
/* ==================================================
   RAYCREST WEEKLY STAFF RECEIPT
================================================== */

document.addEventListener("DOMContentLoaded", function () {

    const modal = document.getElementById("receiptModal");

    if (!modal) return;

    const paper = document.getElementById("receiptPaper");
    const content = document.getElementById("receiptContent");
    const loading = document.getElementById("receiptLoading");
    const errorBox = document.getElementById("receiptError");
    const scrollArea = document.getElementById("receiptScroll");
    const actions = document.getElementById("receiptActions");

    const closeBtn = document.getElementById("receiptClose");
    const refreshBtn = document.getElementById("receiptRefresh");
    const downloadBtn = document.getElementById("receiptDownload");
    const printBtn = document.getElementById("receiptPrint");

    const barcode = document.getElementById("receiptBarcode");
    const barcodeText = document.getElementById("receiptBarcodeText");

    let selectedStaff = null;
    let selectedWeek = null;
    let selectedRank = null;
    let selectedPoints = null;

    let currentReceipt = null;
    let isLoading = false;
    let activeRequest = null;
    let requestVersion = 0;
    let lastTrigger = null;


    /* ==================================================
       NUMBER & CURRENCY FORMATTING
    ================================================== */

    function formatMoney(value) {

        return new Intl.NumberFormat("en-US", {
            style: "currency",
            currency: "USD",
            minimumFractionDigits: 0,
            maximumFractionDigits: 2
        }).format(Number(value) || 0);

    }

    function formatNumber(value) {

        return new Intl.NumberFormat("en-US").format(
            Number(value) || 0
        );

    }


    /* ==================================================
       SAFE HTML
    ================================================== */

    function escapeHTML(value) {

        const div = document.createElement("div");

        div.textContent = String(value ?? "");

        return div.innerHTML;

    }


    /* ==================================================
       RECEIPT COMPONENTS
    ================================================== */

    function receiptRow(label, value, extraClass = "") {

        return `
            <div class="receipt-row ${extraClass}">
                <span>${escapeHTML(label)}</span>
                <span>${escapeHTML(value)}</span>
            </div>
        `;

    }

    function receiptSection(title) {

        return `
            <div class="receipt-divider"></div>
            <div class="receipt-section-title">
                ${escapeHTML(title)}
            </div>
        `;

    }


    /* ==================================================
       RENDER RECEIPT
    ================================================== */

    function renderReceipt(data) {

        const sales = data.sales;
        const finance = data.finance;
        const settlement = data.settlement;

        const weekStatusVN = {
            "IN PROGRESS": "ĐANG DIỄN RA",
            "WEEK ENDED": "ĐÃ KẾT THÚC",
            "UPCOMING": "CHƯA BẮT ĐẦU"
        };

        const paymentStatusVN = {
            "PAID": "ĐÃ THANH TOÁN",
            "UNPAID": "CHƯA THANH TOÁN",
            "NO BALANCE DUE": "KHÔNG CÒN CÔNG NỢ",
            "PARTIALLY SETTLED / ADJUSTED": "ĐÃ THANH TOÁN MỘT PHẦN / ĐIỀU CHỈNH"
        };

        let html = "";


        /* EMPLOYEE INFORMATION */

        html += `
            <div class="receipt-divider"></div>

            <div class="receipt-week-title">
                TUẦN ${escapeHTML(data.week_number)}
            </div>
        `;

        html += receiptRow(
            "NHÂN VIÊN",
            data.staff_name
        );

        html += receiptRow(
            "RECEIPT #",
            data.receipt_id
        );

        html += receiptRow(
            "XẾP HẠNG",
            "#" + String(selectedRank).padStart(2, "0")
        );

        html += receiptRow(
            "NGÀY BẮT ĐẦU",
            data.start_date
        );

        html += receiptRow(
            "NGÀY KẾT THÚC",
            data.end_date
        );

        html += receiptRow(
            "TRẠNG THÁI TUẦN",
            weekStatusVN[data.week_status] ?? data.week_status
        );


        /* SALES SUMMARY */

        html += receiptSection("THỐNG KÊ BÁN HÀNG");

        html += receiptRow(
            "COMBO 1",
            formatNumber(sales.cb1)
        );

        html += receiptRow(
            "COMBO 2",
            formatNumber(sales.cb2)
        );

        html += receiptRow(
            "BÁNH - 300 CAL",
            formatNumber(sales.bread_300)
        );

        html += receiptRow(
            "BÁNH - 400 CAL",
            formatNumber(sales.bread_400)
        );

        html += receiptRow(
            "BÁNH - 600 CAL",
            formatNumber(sales.bread_600)
        );

        html += receiptRow(
            "NƯỚC UỐNG",
            formatNumber(sales.water)
        );

        html += receiptRow(
            "TỔNG COMBO",
            formatNumber(sales.total_combos),
            "receipt-bold"
        );

        html += receiptRow(
            "TỔNG ĐIỂM",
            formatNumber(data.points ?? selectedPoints),
            "receipt-bold"
        );


        /* PAYMENT METHODS */

        html += receiptSection("HÌNH THỨC THANH TOÁN");

        html += receiptRow(
            "COMBO TIỀN MẶT",
            formatNumber(sales.cash_combos)
        );

        html += receiptRow(
            "COMBO GHI BILLS",
            formatNumber(sales.bill_combos)
        );


        /* FINANCIAL SUMMARY */

        html += receiptSection("TỔNG KẾT TÀI CHÍNH");

        html += receiptRow(
            "TỔNG DOANH THU",
            formatMoney(finance.total_sales)
        );

        html += receiptRow(
            "GIẢM GIÁ",
            formatMoney(finance.discount)
        );

        html += receiptRow(
            "NHÀ HÀNG THU",
            formatMoney(finance.restaurant_share)
        );

        html += receiptRow(
            "LỢI NHUẬN NHÂN VIÊN",
            formatMoney(finance.employee_profit)
        );

        html += receiptRow(
            "THƯỞNG",
            formatMoney(finance.bonus)
        );

        html += `
            <div class="receipt-divider"></div>
        `;

        html += receiptRow(
            "TỔNG THU NHẬP",
            formatMoney(finance.total_earnings),
            "receipt-total"
        );


        /* WEEKLY SETTLEMENT */

        html += receiptSection("KIỂM TRA CUỐI TUẦN");

        html += receiptRow(
            "NHÂN VIÊN PHẢI TRẢ NHÀ HÀNG",
            formatMoney(settlement.staff_to_restaurant)
        );

        html += receiptRow(
            "NHÀ HÀNG TRẢ NHÂN VIÊN",
            formatMoney(settlement.restaurant_to_staff)
        );

        html += `
            <div class="receipt-divider"></div>
        `;


        /* AMOUNT DUE */

        html += `
            <div class="receipt-amount-due">

                <div>CÒN PHẢI TRẢ</div>

                <strong>
                    ${formatMoney(settlement.amount_due)}
                </strong>

            </div>
        `;

        let paymentDirection = "";

        if (settlement.staff_to_restaurant > 0) {

            paymentDirection = "NHÂN VIÊN THANH TOÁN NHÀ HÀNG";

        } else if (settlement.restaurant_to_staff > 0) {

            paymentDirection = "NHÀ HÀNG THANH TOÁN CHO NHÂN VIÊN";

        } else {

            paymentDirection = "KHÔNG CÒN NỢ";

        }

        html += `
            <div class="receipt-payment-direction">
                ${paymentDirection}
            </div>

            <div class="receipt-payment-status">
                TRẠNG THÁI THANH TOÁN:
                ${escapeHTML(paymentStatusVN[settlement.payment_status] ?? settlement.payment_status)}
            </div>
        `;


        /* SETTLEMENT INFORMATION */

        if (settlement.settled_at) {

            html += receiptRow(
                "THANH TOÁN VÀO LÚC",
                settlement.settled_at
            );

        }

        if (settlement.settled_by) {

            html += receiptRow(
                "NGƯỜI XÁC NHẬN",
                settlement.settled_by
            );

        }


        /* LAST UPDATED */

        html += `
            <div class="receipt-divider"></div>

            <div class="receipt-updated">
                CẬP NHẬT LẦN CUỐI<br>
                ${escapeHTML(data.updated_at)}
            </div>
        `;

        content.innerHTML = html;

        generateBarcode(data.receipt_id);

    }


    /* ==================================================
       GENERATE BARCODE
    ================================================== */

    function generateBarcode(receiptId) {

        barcodeText.textContent = receiptId;

        barcode.replaceChildren();

        if (typeof window.JsBarcode !== "function") {

            barcode.hidden = true;

            return;

        }

        try {

            barcode.hidden = false;

            window.JsBarcode(barcode, receiptId, {

                format: "CODE128",

                lineColor: "#000000",

                background: "#ffffff",

                width: 1.6,

                height: 48,

                margin: 5,

                displayValue: false

            });

        } catch (error) {

            barcode.hidden = true;

            console.error("Barcode error:", error);

        }

    }


    /* ==================================================
       OPEN RECEIPT MODAL
    ================================================== */

    function openReceipt(button) {

        lastTrigger = button;

        selectedStaff = button.dataset.staff;
        selectedWeek = button.dataset.week;
        selectedRank = button.dataset.rank;
        selectedPoints = button.dataset.points;

        currentReceipt = null;

        modal.hidden = false;

        document.body.classList.add(
            "receipt-modal-open"
        );

        closeBtn.focus();

        loadReceipt();

    }


    /* ==================================================
       CLOSE RECEIPT MODAL
    ================================================== */

    function closeReceipt() {

        requestVersion++;

        if (activeRequest) {

            activeRequest.abort();

            activeRequest = null;

        }

        isLoading = false;

        modal.hidden = true;

        document.body.classList.remove(
            "receipt-modal-open"
        );

        currentReceipt = null;

        if (lastTrigger) {

            lastTrigger.focus();

        }

    }


    /* ==================================================
       LOAD RECEIPT FROM SERVER
    ================================================== */

    async function loadReceipt() {

        if (!selectedStaff || !selectedWeek) return;

        if (activeRequest) {

            activeRequest.abort();

        }

        const controller = new AbortController();

        activeRequest = controller;

        const version = ++requestVersion;

        isLoading = true;

        currentReceipt = null;

        loading.hidden = false;
        errorBox.hidden = true;
        scrollArea.hidden = true;
        actions.hidden = true;

        refreshBtn.disabled = true;

        const params = new URLSearchParams({

            staff: selectedStaff,

            week: selectedWeek

        });

        try {

            const response = await fetch(

                `${modal.dataset.api}?${params.toString()}`,

                {
                    method: "GET",
                    credentials: "same-origin",
                    cache: "no-store",
                    signal: controller.signal
                }

            );

            const data = await response.json();

            if (version !== requestVersion) return;

            if (!response.ok || !data.success) {

                throw new Error(
                    data.error || "Unable to load receipt."
                );

            }

            currentReceipt = data;

            renderReceipt(data);

            loading.hidden = true;
            scrollArea.hidden = false;
            actions.hidden = false;

            scrollArea.scrollTop = 0;

        } catch (error) {

            if (version !== requestVersion) return;

            if (error.name === "AbortError") return;

            loading.hidden = true;

            errorBox.hidden = false;

            errorBox.textContent =
                error.message || "Unable to load receipt.";

        } finally {

            if (version === requestVersion) {

                isLoading = false;

                refreshBtn.disabled = false;

                activeRequest = null;

            }

        }

    }


    /* ==================================================
       DOWNLOAD RECEIPT AS PNG
    ================================================== */

    async function downloadReceipt() {

        if (!currentReceipt || isLoading) return;

        if (typeof window.html2canvas !== "function") {

            alert("Image download is currently unavailable.");

            return;

        }

        const receipt = currentReceipt;

        downloadBtn.disabled = true;

        const originalText = downloadBtn.textContent;

        downloadBtn.textContent = "Downloading...";

        try {

            if (document.fonts && document.fonts.ready) {

                await document.fonts.ready;

            }

            const images = Array.from(
                paper.querySelectorAll("img")
            );

            await Promise.allSettled(
                images.map(img => img.decode())
            );

            const canvas = await window.html2canvas(

                paper,

                {
                    scale: 3,
                    backgroundColor: "#ffffff",
                    useCORS: true,
                    logging: false
                }

            );

            const link = document.createElement("a");

            const safeName = receipt.staff_name.replace(
                /[^a-zA-Z0-9_-]/g,
                "_"
            );

            link.download =
                `RayCrest_Week_${receipt.week_number}_${safeName}.png`;

            link.href = canvas.toDataURL("image/png");

            document.body.appendChild(link);

            link.click();

            link.remove();

        } catch (error) {

            console.error("Receipt download error:", error);

            alert("Unable to download receipt.");

        } finally {

            downloadBtn.disabled = false;

            downloadBtn.textContent = originalText;

        }

    }


    /* ==================================================
       PRINT RECEIPT
    ================================================== */

    function printReceipt() {

        if (!currentReceipt || isLoading) return;

        const printWindow = window.open(
            "",
            "_blank",
            "width=480,height=800"
        );

        if (!printWindow) {

            alert("Please allow pop-ups to print the receipt.");

            return;

        }

        printWindow.document.open();

        printWindow.document.write(`
            <!DOCTYPE html>

            <html lang="en">

            <head>

                <meta charset="UTF-8">

                <title>RayCrest Weekly Staff Receipt</title>

                <style>

                    @page {
                        size: 80mm auto;
                        margin: 3mm;
                    }

                    * {
                        box-sizing: border-box;
                    }

                    body {
                        margin: 0;
                        padding: 0;
                        background: #ffffff;
                        color: #000000;
                        font-family: "Courier New", monospace;
                        font-size: 11px;
                        line-height: 1.5;
                    }

                    .receipt-paper {
                        width: 74mm;
                        max-width: 100%;
                        margin: auto;
                        padding: 2mm;
                    }

                    .receipt-brand,
                    .receipt-footer,
                    .receipt-section-title,
                    .receipt-week-title,
                    .receipt-payment-status,
                    .receipt-payment-direction,
                    .receipt-updated {
                        text-align: center;
                    }

                    .receipt-logo {
                        width: 60px;
                        height: 60px;
                        object-fit: contain;
                        filter: grayscale(100%);
                    }

                    .receipt-brand h1 {
                        font-size: 24px;
                        margin: 0;
                    }

                    .receipt-brand-subtitle {
                        letter-spacing: 4px;
                    }

                    .receipt-divider {
                        border-top: 1px dashed #000;
                        margin: 10px 0;
                    }

                    .receipt-row {
                        display: flex;
                        justify-content: space-between;
                        align-items: baseline;
                        gap: 8px;
                        margin: 4px 0;
                    }

                    .receipt-row span:last-child {
                        text-align: right;
                        overflow-wrap: anywhere;
                    }

                    .receipt-section-title,
                    .receipt-bold,
                    .receipt-total {
                        font-weight: bold;
                    }

                    .receipt-amount-due {
                        text-align: center;
                        font-weight: bold;
                        margin: 12px 0;
                    }

                    .receipt-amount-due strong {
                        display: block;
                        font-size: 23px;
                    }

                    .receipt-footer {
                        margin-top: 15px;
                    }

                    .receipt-footer svg {
                        max-width: 100%;
                        height: auto;
                    }

                    [hidden] {
                        display: none !important;
                    }

                </style>

            </head>

            <body>

                ${paper.outerHTML}

            </body>

            </html>
        `);

        printWindow.document.close();

        const images = Array.from(
            printWindow.document.images
        );

        Promise.allSettled(
            images.map(img => img.decode())
        ).then(function () {

            if (printWindow.closed) return;

            printWindow.focus();

            printWindow.print();

        });

    }


    /* ==================================================
    DASHBOARD RECEIPT SELECTOR
    ================================================== */

    const dashboardReceiptBtn =
        document.getElementById("dashboardReceiptBtn");

    const receiptSelector =
        document.getElementById("dashboardReceiptSelector");

    const receiptWeekSelect =
        document.getElementById("receiptWeekSelect");

    const receiptStaffSelect =
        document.getElementById("receiptStaffSelect");

    const receiptSelectorClose =
        document.getElementById("receiptSelectorClose");

    const receiptSelectorView =
        document.getElementById("receiptSelectorView");

    const receiptSelectorEmpty =
        document.getElementById("receiptSelectorEmpty");

    const dashboardReceiptData =
        document.getElementById("dashboardReceiptData");


    if (
        dashboardReceiptBtn &&
        receiptSelector &&
        receiptWeekSelect &&
        receiptStaffSelect &&
        receiptSelectorClose &&
        receiptSelectorView &&
        receiptSelectorEmpty &&
        dashboardReceiptData
    ) {

        const staffByWeek = JSON.parse(
            dashboardReceiptData.textContent
        );


        function updateReceiptStaffList() {

            const week = receiptWeekSelect.value;

            const staffList = staffByWeek[week] || [];

            receiptStaffSelect.replaceChildren();

            staffList.forEach(function (staff) {

                const option = document.createElement("option");

                option.value = staff.name;

                option.textContent = staff.name;

                option.dataset.rank = staff.rank;

                option.dataset.points = staff.points;

                receiptStaffSelect.appendChild(option);

            });

            const hasStaff = staffList.length > 0;

            receiptStaffSelect.disabled = !hasStaff;

            receiptSelectorView.disabled = !hasStaff;

            receiptSelectorEmpty.hidden = hasStaff;

        }


        dashboardReceiptBtn.addEventListener(
            "click",
            function () {

                updateReceiptStaffList();

                receiptSelector.showModal();

            }
        );


        receiptWeekSelect.addEventListener(
            "change",
            updateReceiptStaffList
        );


        receiptSelectorClose.addEventListener(
            "click",
            function () {

                receiptSelector.close();

            }
        );


        receiptSelectorView.addEventListener(
            "click",
            function () {

                const option =
                    receiptStaffSelect.selectedOptions[0];

                if (!option) return;

                const week = receiptWeekSelect.value;

                receiptSelector.close();

                dashboardReceiptBtn.dataset.staff =
                    option.value;

                dashboardReceiptBtn.dataset.week =
                    week;

                dashboardReceiptBtn.dataset.rank =
                    option.dataset.rank;

                dashboardReceiptBtn.dataset.points =
                    option.dataset.points;

                openReceipt(dashboardReceiptBtn);

            }
        );

    }

    /* ==================================================
       EVENT LISTENERS
    ================================================== */

    document.querySelectorAll(
        ".receipt-trigger"
    ).forEach(function (button) {

        button.addEventListener("click", function () {

            openReceipt(button);

        });

    });

    closeBtn.addEventListener(
        "click",
        closeReceipt
    );

    modal.querySelector(
        ".receipt-backdrop"
    ).addEventListener(
        "click",
        closeReceipt
    );

    refreshBtn.addEventListener(
        "click",
        loadReceipt
    );

    downloadBtn.addEventListener(
        "click",
        downloadReceipt
    );

    printBtn.addEventListener(
        "click",
        printReceipt
    );

    document.addEventListener("keydown", function (event) {

        if (
            event.key === "Escape" &&
            !modal.hidden
        ) {

            closeReceipt();

        }

    });


    /* ==================================================
       AUTO REFRESH EVERY 30 SECONDS
    ================================================== */

    setInterval(function () {

        if (
            !modal.hidden &&
            !isLoading &&
            currentReceipt &&
            !document.hidden &&
            !downloadBtn.disabled
        ) {

            loadReceipt();

        }

    }, 30000);

});
