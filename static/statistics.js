/* =========================================================
   RAYCREST STATISTICS
   PREMIUM OCEAN & GOLD
========================================================= */

"use strict";

document.addEventListener("DOMContentLoaded", function () {

    initializeStatisticsChart();
    initializeDayCards();

});


/* =========================================================
   DAILY PERFORMANCE CHART
========================================================= */

function initializeStatisticsChart() {

    const canvas = document.getElementById("dailyChart");

    const dataElement = document.getElementById(
        "statisticsChartData"
    );

    if (!canvas || !dataElement) {
        return;
    }

    if (typeof Chart === "undefined") {
        console.error("Chart.js is not loaded.");
        return;
    }

    let chartData;

    try {

        chartData = JSON.parse(
            dataElement.textContent
        );

    } catch (error) {

        console.error(
            "Invalid statistics chart data:",
            error
        );

        return;
    }

    const chartLabels = chartData.labels || [];
    const chartPoints = chartData.points || [];
    const chartCombos = chartData.combos || [];

    const ctx = canvas.getContext("2d");

    if (!ctx) {
        return;
    }


    /* GOLD GRADIENT */

    const goldGradient = ctx.createLinearGradient(
        0, 0, 0, 300
    );

    goldGradient.addColorStop(
        0,
        "rgba(243, 217, 158, 0.95)"
    );

    goldGradient.addColorStop(
        1,
        "rgba(181, 138, 67, 0.25)"
    );


    /* DESTROY EXISTING CHART */

    const existingChart = Chart.getChart(canvas);

    if (existingChart) {
        existingChart.destroy();
    }


    /* CREATE CHART */

    new Chart(canvas, {

        type: "bar",

        data: {

            labels: chartLabels,

            datasets: [

                {
                    type: "bar",

                    label: "Điểm",

                    data: chartPoints,

                    backgroundColor: goldGradient,

                    borderColor: "#d9b66f",

                    borderWidth: 1,

                    borderRadius: 7,

                    maxBarThickness: 42,

                    order: 2
                },

                {
                    type: "line",

                    label: "Combo",

                    data: chartCombos,

                    borderColor: "#50d9ae",

                    backgroundColor: "#50d9ae",

                    pointBackgroundColor: "#50d9ae",

                    pointBorderColor: "#d9fff1",

                    pointBorderWidth: 2,

                    pointRadius: 4,

                    pointHoverRadius: 7,

                    borderWidth: 2.5,

                    tension: 0.35,

                    order: 1
                }

            ]

        },


        options: {

            responsive: true,

            maintainAspectRatio: false,

            animation: {

                duration: window.matchMedia(
                    "(prefers-reduced-motion: reduce)"
                ).matches ? 0 : 700

            },

            interaction: {

                mode: "index",

                intersect: false

            },

            plugins: {

                legend: {
                    display: false
                },

                tooltip: {

                    backgroundColor: "#071e29",

                    titleColor: "#f3d99e",

                    bodyColor: "#edf5f7",

                    borderColor:
                        "rgba(217, 182, 111, 0.35)",

                    borderWidth: 1,

                    padding: 14,

                    cornerRadius: 10,

                    displayColors: true,

                    callbacks: {

                        label: function (context) {

                            const value =
                                context.parsed.y ?? 0;

                            return (
                                context.dataset.label
                                + ": "
                                + Number(value).toLocaleString(
                                    "en-US"
                                )
                            );

                        }

                    }

                }

            },

            scales: {

                x: {

                    grid: {
                        display: false
                    },

                    border: {
                        display: false
                    },

                    ticks: {

                        color: "#91adb7",

                        font: {

                            size: 11,

                            weight: "600"

                        }

                    }

                },

                y: {

                    beginAtZero: true,

                    border: {
                        display: false
                    },

                    grid: {

                        color:
                            "rgba(217, 182, 111, 0.08)"

                    },

                    ticks: {

                        color: "#91adb7",

                        precision: 0,

                        padding: 10

                    }

                }

            }

        }

    });

}


/* =========================================================
   DAILY FLIP CARDS
========================================================= */

function initializeDayCards() {

    const cards = document.querySelectorAll(
        ".rc-premium .day-card.is-flippable"
    );

    cards.forEach(function (card) {

        card.setAttribute(
            "aria-pressed",
            "false"
        );

        card.addEventListener(
            "click",
            function () {

                flipDayCard(card);

            }
        );

        card.addEventListener(
            "keydown",
            function (event) {

                flipDayCardKey(event, card);

            }
        );

    });

}


/* =========================================================
   FLIP CARD
========================================================= */

function flipDayCard(card) {

    if (
        !card ||
        !card.classList.contains("is-flippable")
    ) {
        return;
    }

    const isFlipped = card.classList.toggle(
        "flipped"
    );

    card.setAttribute(
        "aria-pressed",
        String(isFlipped)
    );

}


/* =========================================================
   KEYBOARD SUPPORT
========================================================= */

function flipDayCardKey(event, card) {

    if (
        event.key === "Enter" ||
        event.key === " "
    ) {

        event.preventDefault();

        flipDayCard(card);

    }

}