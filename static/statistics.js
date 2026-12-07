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