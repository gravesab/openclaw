import Charts
import SwiftUI

/// Read-only Finance report for the living room. The ledger is the one on
/// this Apple TV. There is no file export and no way to change a number.
struct RanchOSTVFinanceReportView: View {
    @State private var store = RanchOSFinanceStore()
    @State private var account = RanchOSFinanceChartAccountFilter.all
    @State private var monthID: String?
    @State private var openCategoryIDs: Set<UUID> = []
    @State private var localSnapshot: RanchOSFinanceReportSnapshot?
    @Environment(\.scenePhase) private var scenePhase

    private var months: [RanchOSFinanceReadyMonth] { store.reportMonths(account: account) }

    private var selectedMonth: RanchOSFinanceReadyMonth? {
        months.first(where: { $0.id == monthID }) ?? months.first
    }

    private var showingLocalSnapshot: Bool {
        store.ledger.charges.isEmpty && localSnapshot != nil
    }

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [.indigo.opacity(0.8), .green.opacity(0.55), .black],
                startPoint: .topLeading,
                endPoint: .bottomTrailing)
                .ignoresSafeArea()

            ScrollView {
                VStack(alignment: .leading, spacing: 36) {
                    header
                    if !showingLocalSnapshot {
                        filters
                    }
                    if let month = selectedMonth {
                        let report = store.summaryReport(month: month, account: account)
                        kpis(report)
                        categoryChart(report)
                        categories(report)
                        trend(store.reportTrend(account: account), label: report.month.label)
                        groups(report)
                        lastYear(report)
                        loans(store.loanBalanceReport(account: account))
                        costs(store.costReport(month: month, account: account))
                    } else if let snapshot = localSnapshot, store.ledger.charges.isEmpty {
                        Label("READ-ONLY SNAPSHOT · LOCAL FILE", systemImage: "lock.doc")
                            .font(.title3.weight(.bold))
                            .foregroundStyle(.mint)
                        kpis(snapshot.summary)
                        categoryChart(snapshot.summary)
                        categories(snapshot.summary)
                        trend(snapshot.trend, label: snapshot.summary.month.label)
                        groups(snapshot.summary)
                        lastYear(snapshot.summary)
                        loans(snapshot.loans)
                        costs(snapshot.costs)
                    } else {
                        Text(store.ledger.charges.isEmpty
                            ? "No transactions yet. Reports appear after a statement or read-only snapshot is on this Apple TV."
                            : "No transactions for this account.")
                            .font(.title2)
                            .foregroundStyle(.white.opacity(0.78))
                    }
                    footer
                }
                .padding(.horizontal, 92)
                .padding(.vertical, 66)
                .frame(maxWidth: 1400, alignment: .leading)
            }
        }
        .onAppear { reloadAll() }
        .onChange(of: scenePhase) { _, phase in
            if phase == .active { reloadAll() }
        }
    }

    private func reloadAll() {
        store.reloadFromDisk()
        localSnapshot = RanchOSFinanceStore.loadLocalSnapshot(from: RanchOSFinanceStore.defaultSnapshotURL())
    }

    private var header: some View {
        VStack(alignment: .leading, spacing: 18) {
            RanchOSDevIdentityBadge(style: .television)
            Label("FINANCE · READ ONLY", systemImage: "lock.fill")
                .font(.title3.weight(.bold))
                .foregroundStyle(.mint)
            Text("Charts and reports")
                .font(.system(size: 54, weight: .bold, design: .serif))
                .foregroundStyle(.white)
        }
    }

    private var filters: some View {
        VStack(alignment: .leading, spacing: 16) {
            Picker("Account", selection: $account) {
                Text("All accounts").tag(RanchOSFinanceChartAccountFilter.all)
                ForEach(store.accountsByName) { account in
                    Text(store.accountLabel(account)).tag(RanchOSFinanceChartAccountFilter.account(account.id))
                }
                if !store.chartMonths(account: .unassigned).isEmpty {
                    Text("No account").tag(RanchOSFinanceChartAccountFilter.unassigned)
                }
            }
            .onChange(of: account) { _, _ in
                monthID = nil
                openCategoryIDs = []
            }
            if !months.isEmpty {
                Picker("Month", selection: monthSelection) {
                    ForEach(months) { month in
                        Text(month.label).tag(month.id)
                    }
                }
            }
            Text("Opens on the latest month.")
                .font(.title3)
                .foregroundStyle(.white.opacity(0.72))
        }
        .foregroundStyle(.white)
    }

    private var monthSelection: Binding<String> {
        Binding(
            get: { selectedMonth?.id ?? "" },
            set: { id in
                monthID = id
                openCategoryIDs = []
            })
    }

    private func kpis(_ report: RanchOSFinanceSummaryReport) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("\(report.month.label) · \(report.accountLabel)")
                .font(.title.weight(.semibold))
                .foregroundStyle(.white)
            Text(report.throughLabel)
                .font(.title3)
                .foregroundStyle(.white.opacity(0.78))
            Text(report.statusLine)
                .font(.title3)
                .foregroundStyle(.white.opacity(0.78))
            HStack(alignment: .top, spacing: 24) {
                kpi("Income", RanchOSFinanceMoney.format(report.income))
                kpi("Expenses", RanchOSFinanceMoney.format(report.expenses))
                kpi("Remaining", RanchOSFinanceMoney.format(report.remaining), alert: report.remaining < 0)
                if report.uncategorizedExpenses > 0 {
                    kpi("Uncategorized", RanchOSFinanceMoney.format(report.uncategorizedExpenses), alert: true)
                }
            }
            Text(RanchOSFinanceSummaryReport.treatment)
                .font(.title3)
                .foregroundStyle(.white.opacity(0.72))
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private func kpi(_ title: String, _ value: String, alert: Bool = false) -> some View {
        RanchOSTVFinanceFocusCard {
            VStack(alignment: .leading, spacing: 8) {
                Text(title)
                    .font(.title3.weight(.semibold))
                Text(value)
                    .font(.title.weight(.bold))
                    .monospacedDigit()
                    .foregroundStyle(alert ? Color.orange : Color.white)
            }
            .accessibilityElement(children: .combine)
        }
    }

    private func categoryChart(_ report: RanchOSFinanceSummaryReport) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Expenses by category")
            if report.categories.isEmpty {
                Text("No expenses this month.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.78))
            } else {
                Chart(report.categories) { category in
                    BarMark(
                        x: .value("Expenses", NSDecimalNumber(decimal: category.total).doubleValue),
                        y: .value("Category", category.name))
                        .foregroundStyle(Color.mint)
                }
                .frame(minHeight: 280)
                .accessibilityLabel("Bar chart of expenses by category for \(report.month.label)")
            }
        }
    }

    private func categories(_ report: RanchOSFinanceSummaryReport) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            ForEach(report.categories) { category in
                Button {
                    if openCategoryIDs.contains(category.categoryID) {
                        openCategoryIDs.remove(category.categoryID)
                    } else {
                        openCategoryIDs.insert(category.categoryID)
                    }
                } label: {
                    RanchOSTVFinanceFocusCard(focusable: false) {
                        VStack(alignment: .leading, spacing: 8) {
                            Text(category.name)
                                .font(.title2.weight(.semibold))
                            Text("\(RanchOSFinanceMoney.format(category.total)) · \(category.percent)")
                                .font(.title3)
                                .monospacedDigit()
                                .foregroundStyle(.white.opacity(0.78))
                            if openCategoryIDs.contains(category.categoryID) {
                                ForEach(category.vendors) { vendor in
                                    Text("\(vendor.name) · \(RanchOSFinanceMoney.format(vendor.total))")
                                        .font(.title3)
                                        .foregroundStyle(.white.opacity(0.78))
                                }
                            }
                        }
                    }
                }
#if os(tvOS)
                .buttonStyle(.card)
#else
                .buttonStyle(.plain)
#endif
                .accessibilityHint("Shows the vendors in this category")
            }
        }
    }

    private func trend(_ trend: [RanchOSFinanceTrendMonth], label: String) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Income and expenses")
            if trend.isEmpty {
                Text("No months to chart yet.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.78))
            } else {
                Chart(trend) { month in
                    BarMark(
                        x: .value("Month", month.label),
                        y: .value("Amount", NSDecimalNumber(decimal: month.income).doubleValue))
                        .foregroundStyle(by: .value("Series", "Income"))
                        .position(by: .value("Series", "Income"))
                    BarMark(
                        x: .value("Month", month.label),
                        y: .value("Amount", NSDecimalNumber(decimal: month.expenses).doubleValue))
                        .foregroundStyle(by: .value("Series", "Expenses"))
                        .position(by: .value("Series", "Expenses"))
                }
                .frame(minHeight: 280)
                .accessibilityLabel("Income and expenses by month, through \(label)")
            }
        }
    }

    private func groups(_ report: RanchOSFinanceSummaryReport) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Expenses by chart filter")
            if report.groups.isEmpty {
                Text("No chart filters yet. Filters are made on the Mac or iPad.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.78))
            } else {
                ForEach(report.groups) { group in
                    line(group.name, RanchOSFinanceMoney.format(group.expenses))
                }
                line("In no chart filter", RanchOSFinanceMoney.format(report.expensesOutsideGroups))
                Text(report.groupsOverlap
                    ? "Some categories are in more than one filter, so they count in each."
                    : "Each category is in at most one filter, so these lines add up to Expenses.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.72))
            }
        }
    }

    private func lastYear(_ report: RanchOSFinanceSummaryReport) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Same month last year")
            Text("\(report.month.label) compared with \(report.lastYear.label)")
                .font(.title2)
                .foregroundStyle(.white)
            line("Income", "\(RanchOSFinanceMoney.format(report.income)) · \(RanchOSFinanceMoney.format(report.lastYear.income))")
            line("Expenses", "\(RanchOSFinanceMoney.format(report.expenses)) · \(RanchOSFinanceMoney.format(report.lastYear.expenses))")
            ForEach(report.lastYear.categories) { row in
                line(row.name, "\(RanchOSFinanceMoney.format(row.total)) · \(RanchOSFinanceMoney.format(row.priorTotal))")
            }
            Text("Each line is this month, then last year.")
                .font(.title3)
                .foregroundStyle(.white.opacity(0.72))
        }
    }

    private func loans(_ loans: [RanchOSFinanceLoanBalanceLine]) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Loan balances")
            if loans.isEmpty {
                Text("No loan payoff is saved for this account filter.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.78))
            }
            ForEach(loans) { loan in
                RanchOSTVFinanceFocusCard {
                    VStack(alignment: .leading, spacing: 8) {
                        Text(loan.name).font(.title2.weight(.semibold))
                        if let purpose = loan.purpose, !purpose.isEmpty {
                            Text(purpose).font(.title3).foregroundStyle(.white.opacity(0.72))
                        }
                        if let amount = loan.latestAmount, let date = loan.latestDate {
                            Text("Payoff \(RanchOSFinanceMoney.dollarsAndCents(amount)) as of \(RanchOSFinanceDates.display(date))")
                                .font(.title3)
                                .monospacedDigit()
                        } else {
                            Text("No payoff saved.")
                                .font(.title3)
                                .foregroundStyle(.white.opacity(0.78))
                        }
                    }
                }
            }
        }
    }

    private func costs(_ costs: RanchOSFinanceCostReport) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            sectionTitle("Cost by thing")
            if costs.targets.isEmpty {
                Text("Nothing is linked to a thing this month.")
                    .font(.title3)
                    .foregroundStyle(.white.opacity(0.78))
            }
            ForEach(costs.targets) { target in
                line("\(target.name) · \(target.kind.label)", RanchOSFinanceMoney.format(target.total))
            }
            line("Unallocated", RanchOSFinanceMoney.format(costs.unallocated))
            Text(RanchOSFinanceCostReport.scopeNote)
                .font(.title3)
                .foregroundStyle(.white.opacity(0.72))
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    private var footer: some View {
        Label(
            showingLocalSnapshot
                ? "Read only. Numbers come from the local snapshot file on this Apple TV. Statements are added on the Mac or iPad."
                : "Read only. Numbers come from the ledger on this Apple TV. Statements are added on the Mac or iPad.",
            systemImage: "lock.shield")
            .font(.title3.weight(.medium))
            .foregroundStyle(.white.opacity(0.76))
            .fixedSize(horizontal: false, vertical: true)
    }

    private func sectionTitle(_ title: String) -> some View {
        Text(title)
            .font(.title.weight(.semibold))
            .foregroundStyle(.white)
            .accessibilityAddTraits(.isHeader)
    }

    private func line(_ title: String, _ value: String) -> some View {
        RanchOSTVFinanceFocusCard {
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.title3.weight(.semibold))
                Text(value).font(.title3).monospacedDigit().foregroundStyle(.white.opacity(0.78))
            }
            .accessibilityElement(children: .combine)
        }
    }
}

private struct RanchOSTVFinanceFocusCard<Content: View>: View {
    var focusable: Bool = true
    @Environment(\.isFocused) private var isFocused
    @ViewBuilder var content: Content

    var body: some View {
        content
            .foregroundStyle(.white)
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(.white.opacity(isFocused ? 0.24 : 0.12), in: RoundedRectangle(cornerRadius: 28))
            .overlay {
                RoundedRectangle(cornerRadius: 28)
                    .stroke(.white.opacity(isFocused ? 0.9 : 0.16), lineWidth: isFocused ? 4 : 1)
            }
            .scaleEffect(isFocused ? 1.04 : 1)
            .animation(.easeOut(duration: 0.18), value: isFocused)
            .focusable(focusable)
    }
}
