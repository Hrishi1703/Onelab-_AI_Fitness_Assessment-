let reportData = null;
let impactChart = null;

const TYPE_LABELS = {
    cross_month_settlement: "Cross-Month",
    duplicate_entry: "Duplicate",
    rounding_drift: "Rounding",
    orphan_refund: "Orphan Refund",
    missing_settlement: "Missing",
};

const TYPE_COLORS = {
    cross_month_settlement: "#60a5fa",
    duplicate_entry: "#fb923c",
    rounding_drift: "#fbbf24",
    orphan_refund: "#a78bfa",
    missing_settlement: "#f87171",
};

function fmt(amount) {
    const sign = amount < 0 ? "-" : amount > 0 ? "+" : "";
    return `${sign}$${Math.abs(amount).toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    })}`;
}

function fmtPlain(amount) {
    return `$${amount.toLocaleString("en-US", {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    })}`;
}

async function generateData() {
    const btn = document.getElementById("btnGenerate");
    btn.textContent = "Generating...";
    btn.disabled = true;

    const month = document.getElementById("month").value;
    const monthKey = month.substring(0, 7); // "2026-02"
    const numTxns = parseInt(document.getElementById("txnCount").value);
    const seed = parseInt(document.getElementById("seed").value);

    try {
        const res = await fetch("/api/generate", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                month_key: monthKey,
                num_transactions: numTxns,
                seed: seed,
            }),
        });
        const data = await res.json();
        btn.textContent = `Generated ${data.num_transactions} txns + ${data.num_settlements} settlements`;
        document.getElementById("btnReconcile").disabled = false;
    } catch (e) {
        btn.textContent = "Error — try again";
        console.error(e);
    }

    setTimeout(() => {
        btn.textContent = "1. Generate Data";
        btn.disabled = false;
    }, 2000);
}

async function runReconciliation() {
    const btn = document.getElementById("btnReconcile");
    btn.textContent = "Reconciling...";
    btn.disabled = true;

    const month = document.getElementById("month").value;
    const monthKey = month.substring(0, 7);

    try {
        const res = await fetch("/api/reconcile", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ month_key: monthKey }),
        });
        reportData = await res.json();
        renderReport(reportData);
        btn.textContent = "Done!";
    } catch (e) {
        btn.textContent = "Error — try again";
        console.error(e);
    }

    setTimeout(() => {
        btn.textContent = "2. Run Reconciliation";
        btn.disabled = false;
    }, 2000);
}

function renderReport(r) {
    // Status Banner
    const banner = document.getElementById("statusBanner");
    banner.classList.remove("hidden");

    const badge = document.getElementById("statusBadge");
    badge.textContent = r.status;
    badge.className = "status-badge " + (r.status === "BALANCED" ? "balanced" : "not-balanced");

    document.getElementById("platformTotal").textContent = fmtPlain(r.platform_total);
    document.getElementById("bankTotal").textContent = fmtPlain(r.bank_total);

    const netEl = document.getElementById("netDifference");
    netEl.textContent = fmt(r.net_difference);
    netEl.style.color = Math.abs(r.net_difference) < 0.01 ? "var(--green)" : "var(--red)";

    document.getElementById("pctExplained").textContent = `${r.pct_explained}%`;

    // Summary line
    document.getElementById("summaryLine").textContent = r.summary;

    // WHY Table
    const whySection = document.getElementById("whySection");
    whySection.classList.remove("hidden");

    const tbody = document.getElementById("whyTableBody");
    tbody.innerHTML = "";

    for (const gap of r.gaps_by_cause) {
        const tr = document.createElement("tr");
        const impactClass = gap.impact >= 0 ? "impact-positive" : "impact-negative";
        tr.innerHTML = `
            <td>${gap.priority}</td>
            <td><strong>${gap.cause}</strong></td>
            <td class="${impactClass}"><strong>${fmt(gap.impact)}</strong></td>
            <td>${gap.count}</td>
            <td>${gap.explanation}</td>
            <td><span class="severity-badge severity-${gap.severity}">${gap.severity}</span></td>
        `;
        tbody.appendChild(tr);
    }

    // Totals
    document.getElementById("totalExplained").innerHTML = `<strong>${fmt(r.explained_difference)}</strong>`;
    document.getElementById("totalCount").innerHTML = `<strong>${r.gaps_by_cause.reduce((s, g) => s + g.count, 0)}</strong>`;
    document.getElementById("explanationPct").innerHTML = `<strong>${r.pct_explained}% of difference accounted for</strong>`;

    const unexpRow = document.getElementById("unexplainedRow");
    if (Math.abs(r.unexplained_difference) > 0.01) {
        unexpRow.classList.remove("hidden");
        document.getElementById("unexplainedAmount").innerHTML = `<strong>${fmt(r.unexplained_difference)}</strong>`;
        document.getElementById("unexplainedNote").innerHTML = `<strong>Requires manual investigation</strong>`;
    } else {
        unexpRow.classList.add("hidden");
    }

    // Charts
    renderCharts(r);

    // Stats
    renderStats(r);

    // Details
    renderDetails(r, "all");
}

function renderCharts(r) {
    document.getElementById("chartSection").classList.remove("hidden");

    const ctx = document.getElementById("impactChart").getContext("2d");
    if (impactChart) impactChart.destroy();

    const labels = r.gaps_by_cause.map((g) => g.cause);
    const data = r.gaps_by_cause.map((g) => Math.abs(g.impact));
    const colors = r.gaps_by_cause.map((g) => TYPE_COLORS[g.gap_type] || "#888");

    impactChart = new Chart(ctx, {
        type: "doughnut",
        data: {
            labels: labels,
            datasets: [{
                data: data,
                backgroundColor: colors,
                borderColor: "#1a1d27",
                borderWidth: 3,
            }],
        },
        options: {
            responsive: true,
            plugins: {
                legend: {
                    position: "bottom",
                    labels: { color: "#e4e6eb", padding: 16, font: { size: 12 } },
                },
                tooltip: {
                    callbacks: {
                        label: function (ctx) {
                            const gap = r.gaps_by_cause[ctx.dataIndex];
                            return ` ${gap.cause}: ${fmt(gap.impact)} (${gap.count} items)`;
                        },
                    },
                },
            },
        },
    });
}

function renderStats(r) {
    const grid = document.getElementById("statsGrid");
    grid.innerHTML = "";

    const stats = [
        { label: "Transactions (incl. refunds)", value: r.total_transactions },
        { label: "Settlements (incl. duplicates)", value: r.total_settlements },
        { label: "Matched", value: r.matched_count },
        { label: "Gaps Found", value: r.gaps_by_cause.reduce((s, g) => s + g.count, 0) },
        { label: "Net Difference", value: fmt(r.net_difference) },
        { label: "Explained", value: fmt(r.explained_difference) },
    ];

    for (const s of stats) {
        const div = document.createElement("div");
        div.className = "stat-item";
        div.innerHTML = `
            <div class="stat-label">${s.label}</div>
            <div class="stat-value">${s.value}</div>
        `;
        grid.appendChild(div);
    }
}

function renderDetails(r, filter) {
    document.getElementById("detailSection").classList.remove("hidden");

    const tbody = document.getElementById("detailTableBody");
    tbody.innerHTML = "";

    const allDetails = r.gaps_by_cause.flatMap((g) => g.details);
    const filtered = filter === "all" ? allDetails : allDetails.filter((d) => d.gap_type === filter);

    for (const d of filtered) {
        const tr = document.createElement("tr");
        const typeLabel = TYPE_LABELS[d.gap_type] || d.gap_type;
        tr.innerHTML = `
            <td><span class="type-badge type-${d.gap_type}">${typeLabel}</span></td>
            <td>${d.transaction_ref || "—"}</td>
            <td>${d.settlement_ref || "—"}</td>
            <td>${d.expected_amount != null ? fmtPlain(d.expected_amount) : "—"}</td>
            <td>${d.actual_amount != null ? fmtPlain(d.actual_amount) : "—"}</td>
            <td>${d.difference != null ? fmt(d.difference) : "—"}</td>
            <td>${d.description}</td>
        `;
        tbody.appendChild(tr);
    }

    if (filtered.length === 0) {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td colspan="7" style="text-align:center;color:var(--text-dim);padding:2rem">No gaps of this type</td>`;
        tbody.appendChild(tr);
    }
}

function filterGaps(type) {
    document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
    event.target.classList.add("active");
    if (reportData) renderDetails(reportData, type);
}
